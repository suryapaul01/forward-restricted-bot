"""
Download engine: fetches posts (single or ranges) and delivers them to the user.

* One logged-in user client per batch, closed when the batch ends.
* Every batch has its own folder, so /cancel or another batch can never delete
  a file that is still downloading.
* Each batch is a Job object; /cancel stops exactly that job.
* Downloads are checked against the expected size and retried, because
  pyrogram silently stops on network errors and leaves a short file.
* Files up to 4 GB: anything above the 2000 MiB bot upload limit is sent in
  parts (playable video parts with ffmpeg, otherwise .001/.002 volumes).
* Daily limits are counted atomically and failed/skipped files are refunded.
* Batches are saved in MongoDB after every post and continue by themselves
  after a restart (resume_saved_jobs).
* Albums are sent back as albums.
* Files are copied to every upload destination of the user (channels, groups,
  forum topics).
* Comment links (t.me/channel/123?comment=456) read the discussion group.
* The same engine runs auto-sync passes (quiet jobs, see utils/autosync.py).
"""
import asyncio
import contextlib
import heapq
import os
import re
import shutil
import time
import uuid

import pyrogram
from pyrogram import Client, enums, types
from pyrogram.errors import (
    AuthKeyUnregistered, ChannelInvalid, ChannelPrivate, FileReferenceExpired,
    FloodWait, MediaCaptionTooLong, MessageNotModified, PeerIdInvalid, RPCError,
    SessionRevoked, UserDeactivated, UsernameInvalid, UsernameNotOccupied,
)
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import (
    API_HASH, API_ID, BOT_UPLOAD_LIMIT, ERROR_MESSAGE, FREE_MAX_FILE_SIZE, LOG_CHANNEL_ID,
    MAX_DOWNLOAD_SIZE, REACTIONS, SPLIT_PART_SIZE, is_admin,
)
from database.db import db
from utils.links import PostLink
from utils.rich import celebrate, esc, fmt_size, fmt_time, progress_bar, table
from utils import splitter

DOWNLOAD_ROOT = "downloads"
MAX_CONCURRENT_JOBS = int(os.environ.get("MAX_CONCURRENT_JOBS", "5"))
MAX_CONCURRENT_SYNCS = int(os.environ.get("MAX_CONCURRENT_SYNCS", "2"))
STATUS_EDIT_INTERVAL = 5  # seconds between progress edits (Telegram flood limits)
MAX_RESUMES = 3           # a batch that crashes the bot this many times is dropped

QUEUE_FREE = int(os.environ.get("QUEUE_FREE", "3"))          # links waiting per free user
QUEUE_PREMIUM = int(os.environ.get("QUEUE_PREMIUM", "10"))   # links waiting per Premium user

JOBS = {}  # user_id -> Job (one active batch per user, the rest wait in the queue)
_slots = {}


class PrioritySlots:
    """Like a semaphore, but waiting Premium batches get the next free slot
    before free ones (same priority: first come, first served)."""

    def __init__(self, size):
        self.free = size
        self.waiting = []  # heap of (priority, seq, future)
        self._seq = 0

    @property
    def queued(self):
        return sum(1 for *_, fut in self.waiting if not fut.done())

    async def acquire(self, priority, job=None):
        if self.free > 0 and not self.queued:
            self.free -= 1
            return
        fut = asyncio.get_running_loop().create_future()
        self._seq += 1
        heapq.heappush(self.waiting, (priority, self._seq, fut))
        try:
            while True:
                done, _ = await asyncio.wait({fut}, timeout=2)
                if done:
                    return
                if job is not None and job.cancelled:  # /cancel while waiting
                    fut.cancel()
                    raise Cancelled()
        except BaseException:
            if fut.done() and not fut.cancelled():
                self.release()  # got the slot at the last moment: give it back
            else:
                fut.cancel()
            raise

    def release(self):
        while self.waiting:
            _, _, fut = heapq.heappop(self.waiting)
            if not fut.done():
                fut.set_result(True)
                return
        self.free += 1


def _job_slots(kind="batch"):
    if kind not in _slots:
        _slots[kind] = (asyncio.Semaphore(MAX_CONCURRENT_SYNCS) if kind == "sync"
                        else PrioritySlots(MAX_CONCURRENT_JOBS))
    return _slots[kind]


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------
OK, FAILED, SKIPPED = "ok", "failed", "skipped"


class JobAbort(Exception):
    """Stops the whole batch with a message for the user."""


class Cancelled(Exception):
    pass


class FileResult:
    def __init__(self, status, reason="", count=1, last_id=None):
        self.status = status
        self.reason = reason
        self.count = count        # posts covered (an album covers several)
        self.last_id = last_id    # last message id covered (albums)


class _Fail(Exception):
    pass


# ---------------------------------------------------------------------------
# Job
# ---------------------------------------------------------------------------
class Job:
    def __init__(self, bot: Client, *, user_id, chat_id, link: PostLink, reply_to=None,
                 link_text="", user_name="", job_id=None, quiet=False, persist=True,
                 target_chat=None, target_thread=None, copy_to=None, count_limit=True):
        self.id = job_id or uuid.uuid4().hex[:10]
        self.bot = bot
        self.link = link
        self.user_id = user_id
        self.chat_id = chat_id                       # where status / summary go
        self.reply_to = reply_to                     # the user's link message
        self.link_text = link_text
        self.user_name = user_name or str(user_id)
        self.quiet = quiet                           # auto-sync: no status, no summary
        self.persist = persist and not quiet
        self.count_limit = count_limit
        self.target_chat = target_chat or chat_id    # where files are delivered
        self.target_thread = target_thread           # forum topic of target_chat
        self.copy_to = copy_to                       # extra destinations (None = user's settings)
        self.workdir = os.path.join(DOWNLOAD_ROOT, f"{self.user_id}_{self.id}")
        self.cancelled = False
        self.started = time.time()
        self.task = None
        self.finishing = False   # sending the summary: /cancel no longer interrupts
        self.acc = None
        self._dialogs_loaded = False
        self._has_session = None
        self.discussion_chat = None

        # Position (saved to MongoDB)
        self.next_id = link.start
        self.reserved_id = None
        self.resumes = 0
        self.resumed = False
        self.old_status_id = None

        # Progress state
        self.index = 0
        self.stage = "⏳ Waiting for a free slot…"
        self.file_name = ""
        self.done_bytes = 0
        self.total_bytes = 0
        self.transfer_started = 0.0
        self.status_msg = None
        self._last_edit = 0.0
        self._last_text = ""

        # Results
        self.ok = 0
        self.failed = 0
        self.skipped = 0
        self.errors = []  # (message_id, reason)
        self.limit_hit = False
        self.abort_text = None
        self.premium = False      # Premium / admin: files over 2 GB allowed
        self.big_blocked = 0      # files skipped because they need Premium

    # -- delivery -------------------------------------------------------------
    def send_kw(self):
        """chat / reply / topic arguments for every send_* call."""
        kw = {"chat_id": self.target_chat}
        if self.target_chat == self.chat_id and self.reply_to:
            kw["reply_to_message_id"] = self.reply_to
        if self.target_thread:
            kw["message_thread_id"] = self.target_thread
        return kw

    def reply_kw(self):
        return {"reply_to_message_id": self.reply_to} if self.reply_to else {}

    async def react(self, emoji):
        if self.quiet or not REACTIONS or not self.reply_to:
            return
        try:
            await self.bot.send_reaction(self.chat_id, self.reply_to, emoji=emoji)
        except Exception:
            pass

    # -- persistence ----------------------------------------------------------
    def state(self):
        link = self.link
        return {
            "user_id": self.user_id, "chat_id": self.chat_id, "reply_to": self.reply_to,
            "link_text": self.link_text[:500], "user_name": self.user_name,
            "link": {"kind": link.kind, "chat": link.chat, "start": link.start, "end": link.end,
                     "comment_of": link.comment_of},
            "next": self.next_id, "reserved": self.reserved_id,
            "ok": self.ok, "failed": self.failed, "skipped": self.skipped,
            "errors": [list(e) for e in self.errors[-50:]], "started": self.started,
            "resumes": self.resumes,
            "status_msg_id": self.status_msg.id if self.status_msg else None,
            "updated": time.time(),
        }

    async def save_state(self):
        if not self.persist:
            return
        try:
            await db.save_job(self.id, self.state())
        except Exception as e:
            print(f"[JOB {self.id}] could not save progress: {e!r}")

    async def forget(self):
        if not self.persist:
            return
        try:
            await db.delete_job(self.id)
        except Exception:
            pass

    # -- progress -------------------------------------------------------------
    def begin_transfer(self, stage, file_name, total):
        self.stage = stage
        self.file_name = file_name or self.file_name
        self.done_bytes = 0
        self.total_bytes = total or 0
        self.transfer_started = time.time()

    def render(self) -> str:
        link = self.link
        lines = [f"{self.stage}"]
        if link.count > 1:
            lines[0] += f" · <b>post {max(self.index, 1)}/{link.count}</b>"
        quote = []
        if self.file_name:
            quote.append(f"📄 <code>{esc(self.file_name[:80])}</code>")
        if self.total_bytes:
            frac = min(self.done_bytes / self.total_bytes, 1)
            elapsed = max(time.time() - self.transfer_started, 0.001)
            speed = self.done_bytes / elapsed
            eta = (self.total_bytes - self.done_bytes) / speed if speed > 0 else 0
            quote.append(f"{progress_bar(frac)} <b>{frac * 100:.1f}%</b>")
            quote.append(f"💾 {fmt_size(self.done_bytes)} / {fmt_size(self.total_bytes)}")
            quote.append(f"⚡ {fmt_size(speed)}/s · ⏳ {fmt_time(eta)} left" if speed > 0 else "⚡ Calculating speed…")
        if quote:
            lines.append("<blockquote>" + "\n".join(quote) + "</blockquote>")
        if link.count > 1:
            lines.append(f"✅ {self.ok} · ❌ {self.failed} · ⏭ {self.skipped}")
        return "\n".join(lines)

    def cancel_markup(self):
        return InlineKeyboardMarkup([[InlineKeyboardButton("⏹ Cancel", callback_data=f"job_cancel:{self.id}")]])

    async def refresh(self, force=False):
        if self.status_msg is None:
            return
        now = time.time()
        if not force and now - self._last_edit < STATUS_EDIT_INTERVAL:
            return
        text = self.render()
        if text == self._last_text:
            return
        self._last_edit = now
        self._last_text = text
        try:
            await self.status_msg.edit_text(text, reply_markup=self.cancel_markup())
        except MessageNotModified:
            pass
        except FloodWait as e:
            self._last_edit = now + e.value
        except Exception:
            pass

    async def progress(self, current, total):
        """Pyrogram progress callback (download and upload)."""
        if self.cancelled:
            raise pyrogram.StopTransmission()
        self.done_bytes = current
        if total:
            self.total_bytes = total
        await self.refresh()

    # -- user session ---------------------------------------------------------
    async def has_session(self):
        if self._has_session is None:
            self._has_session = bool(await db.get_session(self.user_id))
        return self._has_session

    async def user_client(self) -> Client:
        if self.acc is not None:
            return self.acc
        session = await db.get_session(self.user_id)
        if not session:
            raise JobAbort("🔐 **Login required.**\n\n> This content needs your account. Use /login first, then send the link again.")
        acc = Client(
            name=f"user_{self.user_id}_{self.id}",
            session_string=session,
            api_id=API_ID,
            api_hash=API_HASH,
            in_memory=True,
            no_updates=True,
            sleep_threshold=60,
            max_concurrent_transmissions=4,
        )
        try:
            await acc.start()
        except (AuthKeyUnregistered, SessionRevoked, UserDeactivated):
            await db.set_session(self.user_id, None)
            raise JobAbort("🔐 **Your login session expired.**\n\n> I've logged you out. Use /login again, then resend the link.")
        except Exception as e:
            raise JobAbort(f"🔐 **Couldn't connect with your account.**\n\n<code>{esc(e)}</code>\n\nTry /logout then /login.")
        self.acc = acc
        return acc

    async def load_dialogs(self):
        """Fill the user client's peer cache so private chat ids resolve."""
        if self._dialogs_loaded or self.acc is None:
            return False
        self._dialogs_loaded = True
        try:
            async for _ in self.acc.get_dialogs():
                pass
        except Exception:
            pass
        return True

    async def close(self):
        if self.acc is not None:
            try:
                await self.acc.stop()
            except Exception:
                pass
            self.acc = None
        shutil.rmtree(self.workdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Public API used by the plugins
# ---------------------------------------------------------------------------
def active_job(user_id):
    job = JOBS.get(user_id)
    if job and job.task and not job.task.done():
        return job
    return None


def cancel_job(user_id, job_id=None) -> bool:
    job = active_job(user_id)
    if not job or (job_id and job.id != job_id):
        return False
    first = not job.cancelled
    job.cancelled = True
    # Stop right now. The progress callback alone only runs between 1 MB chunks,
    # so a slow chunk, a reconnect, a flood wait (pyrogram sleeps up to 60s inside
    # download_media) or an ffmpeg split kept going long after /cancel.
    # Cancelling the task interrupts whatever it is waiting on.
    if first and not job.finishing and job.task and not job.task.done():
        job.task.cancel()
    return True


def _uncancel():
    """Clear our own task.cancel() so the summary and cleanup can still run."""
    task = asyncio.current_task()
    if task is not None and hasattr(task, "uncancel") and task.cancelling():
        task.uncancel()


def start_job(bot: Client, link_msg: types.Message, link: PostLink) -> Job:
    user = link_msg.from_user
    job = Job(bot, user_id=user.id, chat_id=link_msg.chat.id, link=link,
              reply_to=link_msg.id, link_text=link_msg.text or "",
              user_name=user.first_name or str(user.id))
    _launch(job)
    return job


def _launch(job: Job):
    JOBS[job.user_id] = job
    job.task = asyncio.create_task(_run_job(job))


# ---------------------------------------------------------------------------
# Queue: links sent while a batch is running wait their turn (saved in MongoDB)
# ---------------------------------------------------------------------------
async def queue_limit(user_id):
    return QUEUE_PREMIUM if is_admin(user_id) or await db.is_premium(user_id) else QUEUE_FREE


async def enqueue(link_msg: types.Message, link: PostLink):
    """Put a link in line behind the user's running batch.
    Returns its position (1 = next), or None when the queue is full."""
    user = link_msg.from_user
    if await db.queue_count(user.id) >= await queue_limit(user.id):
        return None
    await db.queue_add({
        "user_id": user.id, "chat_id": link_msg.chat.id, "reply_to": link_msg.id,
        "link_text": (link_msg.text or "")[:500], "user_name": user.first_name or str(user.id),
        "link": {"kind": link.kind, "chat": link.chat, "start": link.start, "end": link.end,
                 "comment_of": link.comment_of},
    })
    return await db.queue_count(user.id)


async def start_next(bot: Client, user_id):
    """Start the user's next queued link if nothing is running."""
    if active_job(user_id):
        return None
    doc = await db.queue_pop(user_id)
    if not doc:
        return None
    job = Job(bot, user_id=user_id, chat_id=doc["chat_id"], link=PostLink(**doc["link"]),
              reply_to=doc.get("reply_to"), link_text=doc.get("link_text", ""),
              user_name=doc.get("user_name", ""))
    _launch(job)
    return job


async def resume_saved_jobs(bot: Client):
    """Continue the batches that were running when the bot stopped."""
    try:
        saved = await db.get_saved_jobs()
    except Exception as e:
        print(f"[RESUME] Could not read saved batches: {e!r}")
        return
    resumed = 0
    for doc in saved:
        user_id, chat_id = doc.get("user_id"), doc.get("chat_id")
        try:
            if active_job(user_id) or doc.get("next", 0) > doc["link"]["end"]:
                await db.delete_job(doc["_id"])
                continue
            if doc.get("resumes", 0) >= MAX_RESUMES:
                await db.delete_job(doc["_id"])
                await bot.send_message(
                    chat_id,
                    "⚠️ **Your batch was stopped.**\n\n> The bot restarted several times while it was running, "
                    f"so it was stopped to be safe. Resend the link from post <code>{doc['next']}</code> to continue.")
                continue
            link = PostLink(**doc["link"])
            job = Job(bot, user_id=user_id, chat_id=chat_id, link=link, reply_to=doc.get("reply_to"),
                      link_text=doc.get("link_text", ""), user_name=doc.get("user_name", ""),
                      job_id=doc["_id"])
            job.next_id = doc["next"]
            job.reserved_id = doc.get("reserved")
            job.ok, job.failed, job.skipped = doc.get("ok", 0), doc.get("failed", 0), doc.get("skipped", 0)
            job.errors = [tuple(e) for e in doc.get("errors", [])]
            job.started = doc.get("started", time.time())
            job.resumes = doc.get("resumes", 0) + 1
            job.resumed = True
            job.old_status_id = doc.get("status_msg_id")
            _launch(job)
            resumed += 1
            await asyncio.sleep(0.2)
        except Exception as e:
            print(f"[RESUME] {doc.get('_id')}: {e!r}")
    if resumed:
        print(f"[RESUME] Continuing {resumed} batch(es) after restart")
    # Queued links of users whose batch had already finished
    try:
        for user_id in await db.queue_users():
            await start_next(bot, user_id)
    except Exception as e:
        print(f"[QUEUE] Could not start queued links: {e!r}")


def cleanup_download_root():
    """Remove leftovers from a previous run (only call on startup)."""
    if os.path.isdir(DOWNLOAD_ROOT):
        for entry in os.listdir(DOWNLOAD_ROOT):
            path = os.path.join(DOWNLOAD_ROOT, entry)
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                try:
                    os.remove(path)
                except OSError:
                    pass
    os.makedirs(DOWNLOAD_ROOT, exist_ok=True)
    for status_file in os.listdir("."):
        if status_file.endswith("status.txt"):
            try:
                os.remove(status_file)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Batch runner
# ---------------------------------------------------------------------------
@contextlib.asynccontextmanager
async def _slot(job: Job):
    """A transfer slot: syncs share their own pool; batches wait in line with
    Premium users first."""
    if job.quiet:
        async with _job_slots("sync"):
            yield
        return
    slots = _job_slots("batch")
    await slots.acquire(0 if job.premium else 1, job)
    try:
        yield
    finally:
        slots.release()


async def _run_job(job: Job):
    bot, link = job.bot, job.link
    interrupted = False
    try:
        job.premium = is_admin(job.user_id) or await db.is_premium(job.user_id)
        if not job.quiet and not job.premium:
            job.stage = "⏳ Waiting for a free slot… (💎 Premium goes first)"
        if not job.quiet:
            if job.old_status_id:
                try:
                    await bot.delete_messages(job.chat_id, job.old_status_id)
                except Exception:
                    pass
            if job.resumed:
                await bot.send_message(
                    job.chat_id,
                    f"♻️ **The bot restarted. Continuing your batch from post <code>{job.next_id}</code>.**\n"
                    f"> ✅ Already delivered: {job.ok}",
                    **job.reply_kw())
            job.status_msg = await bot.send_message(
                job.chat_id, job.render(), reply_markup=job.cancel_markup(), **job.reply_kw())
            await job.react("👀")
        await job.save_state()

        async with _slot(job):
            if job.cancelled:
                raise Cancelled()
            job.stage = "📥 Starting…"
            await job.refresh(force=True)
            os.makedirs(job.workdir, exist_ok=True)

            if job.copy_to is None:
                job.copy_to = await db.get_destinations(job.user_id)
            limit = None
            if job.count_limit and not is_admin(job.user_id):
                limit = await db.get_daily_limit(job.user_id)

            msg_id = job.next_id
            while msg_id <= link.end:
                if job.cancelled:
                    break
                job.index = msg_id - link.start + 1
                # A post reserved before a restart was not counted twice
                if limit is not None and job.reserved_id != msg_id:
                    if not await db.reserve_download(job.user_id, limit):
                        job.limit_hit = True
                        break
                    job.reserved_id = msg_id
                    await job.save_state()

                try:
                    result = await _process_message(job, msg_id)
                except (Cancelled, pyrogram.StopTransmission, asyncio.CancelledError) as e:
                    if isinstance(e, asyncio.CancelledError) and not job.cancelled:
                        raise  # the bot is shutting down: keep the progress
                    _uncancel()
                    raise Cancelled()
                except JobAbort:
                    if limit is not None:
                        await db.refund_download(job.user_id)
                    raise
                except FloodWait as e:
                    await asyncio.sleep(e.value + 1)
                    result = FileResult(FAILED, f"Telegram flood wait ({e.value}s), try again")
                except Exception as e:  # never let one file kill the batch
                    result = FileResult(FAILED, _friendly_error(e))

                if result.status == OK:
                    job.ok += result.count
                else:
                    if limit is not None:
                        await db.refund_download(job.user_id)
                    if result.status == SKIPPED:
                        job.skipped += 1
                    else:
                        job.failed += 1
                        job.errors.append((msg_id, result.reason))
                        if job.quiet:
                            print(f"[SYNC {job.id}] post {msg_id}: {result.reason}")

                msg_id = max(result.last_id or msg_id, msg_id) + 1
                job.next_id = msg_id
                job.reserved_id = None
                job.file_name = ""
                job.total_bytes = 0
                await job.save_state()
                await job.refresh()
    except asyncio.CancelledError:
        if not job.cancelled:
            # The process is shutting down: keep the saved progress so the batch resumes.
            interrupted = True
            raise
        _uncancel()  # stopped by /cancel
        await _refund_reserved(job)
    except Cancelled:
        job.cancelled = True
        await _refund_reserved(job)
    except JobAbort as e:
        job.abort_text = str(e)
    except Exception as e:
        job.abort_text = f"❌ **Something went wrong.**\n\n<code>{esc(_friendly_error(e))}</code>"
        print(f"[JOB {job.id}] crashed: {e!r}")
    finally:
        if not interrupted:
            job.finishing = True
            await _finish(job)


async def _refund_reserved(job: Job):
    """A post was counted against the daily limit but not delivered (cancelled)."""
    if job.reserved_id is None:
        return
    job.reserved_id = None
    if job.count_limit and not is_admin(job.user_id):
        try:
            await db.refund_download(job.user_id)
        except Exception as e:
            print(f"[JOB {job.id}] refund failed: {e!r}")


async def _finish(job: Job):
    await job.close()
    await job.forget()
    if job.status_msg is not None:
        try:
            await job.status_msg.delete()
        except Exception:
            pass
    if JOBS.get(job.user_id) is job:
        JOBS.pop(job.user_id, None)
    if job.quiet:
        return
    try:
        await _send_summary(job, job.abort_text)
    except Exception as e:
        print(f"[JOB {job.id}] summary failed: {e!r}")
    try:
        await start_next(job.bot, job.user_id)
    except Exception as e:
        print(f"[QUEUE] {job.user_id}: {e!r}")


async def _send_summary(job: Job, abort_text=None):
    bot, link = job.bot, job.link
    reply = job.reply_kw()

    if abort_text:
        await job.react("😢")
        await bot.send_message(job.chat_id, abort_text, **reply)
        return

    processed = job.ok + job.failed + job.skipped
    not_done = max(link.count - processed, 0)

    # Single post: keep it short
    if link.count == 1 and not job.cancelled and not job.limit_hit:
        if job.ok:
            await job.react("👍")
        elif job.skipped:
            await bot.send_message(job.chat_id, (
                "⏭ **This story isn't available.**\n<blockquote>It expired, was deleted, or is hidden "
                "from your account. Only stories your account can open can be saved.</blockquote>"
                if link.kind == "story" else
                "⏭ **Nothing to download in this post.**\n<blockquote>It's empty, deleted or a service message.</blockquote>"),
                **reply)
        elif job.big_blocked:
            await bot.send_message(
                job.chat_id,
                "💎 **This file is over 2 GB.**\n\n"
                f"<blockquote>{esc(job.errors[0][1].split(':')[0]) if job.errors else 'File over 2 GB'}\n"
                "Free plan: files up to 2 GB\nPremium: files up to 4 GB</blockquote>\n"
                "Upgrade to download it 👇",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💎 Get Premium", callback_data="premium_select_plan")]]),
                **reply)
        else:
            await job.react("😢")
            reason = job.errors[0][1] if job.errors else "Unknown error"
            text = "❌ **Couldn't download this post.**"
            if ERROR_MESSAGE:
                text += f"\n\n<blockquote>{esc(reason)}</blockquote>"
            text += "\n\n💡 If this keeps happening, try /logout and /login again."
            await bot.send_message(job.chat_id, text, **reply)
        return

    if job.cancelled:
        title = "⏹ **Batch cancelled**"
    elif job.limit_hit:
        title = "🚫 **Daily limit reached**"
    elif job.failed == 0:
        title = "✅ **Batch complete!**"
    else:
        title = "⚠️ **Batch finished with errors**"

    rows = [("Requested", str(link.count)), ("Delivered", str(job.ok))]
    if job.failed:
        rows.append(("Failed", str(job.failed)))
    if job.skipped:
        rows.append(("Skipped", str(job.skipped)))
    if not_done > 0:
        rows.append(("Not done", str(not_done)))
    rows.append(("Range", f"{link.start}-{link.end}"))
    rows.append(("Time", fmt_time(time.time() - job.started)))
    if job.resumes:
        rows.append(("Restarts", str(job.resumes)))
    text = title + "\n" + table(("", ""), rows, align="lr")
    if job.skipped:
        text += "\n⏭ Skipped = empty, deleted or unsupported posts (not counted)."

    if job.errors and ERROR_MESSAGE:
        shown = job.errors[:25]
        details = "\n".join(f"#{mid}: {esc(reason)[:120]}" for mid, reason in shown)
        if len(job.errors) > len(shown):
            details += f"\n… and {len(job.errors) - len(shown)} more"
        text += "\n<b>Errors</b> (tap to expand)\n<blockquote expandable>" + details + "</blockquote>"

    if job.big_blocked and not job.limit_hit:
        text += f"\n💎 {job.big_blocked} file(s) are over 2 GB. Files up to 4 GB are a Premium feature → /premium"
    if job.limit_hit:
        text += "\n⏰ Resets at midnight. Tap below for more downloads now."
    elif job.failed and not job.cancelled:
        first_failed = job.errors[0][0] if job.errors else link.start
        text += f"\n💡 Resend the link to retry, e.g. start from <code>{first_failed}</code>."

    try:
        waiting = await db.queue_count(job.user_id)
    except Exception:
        waiting = 0
    if waiting:
        text += f"\n📋 Next link in your queue starts now · {waiting} waiting (/queue)"

    if job.ok and job.failed == 0 and not job.cancelled and not job.limit_hit:
        await job.react("🎉")
        await celebrate(bot, job.chat_id, text, effect="🎉", **reply)
    else:
        await job.react("👍" if job.ok else "😢")
        markup = None
        if job.limit_hit:
            try:
                from IdFinderPro.start import limit_buttons
                markup = await limit_buttons(job.user_id)
            except Exception:
                pass
        await bot.send_message(job.chat_id, text, reply_markup=markup, **reply)


# ---------------------------------------------------------------------------
# One message
# ---------------------------------------------------------------------------
def _is_empty(msg):
    return msg is None or getattr(msg, "empty", False)


async def _source_chat(job: Job, client: Client):
    """Chat to read from: the link's chat, or its discussion group for comment links."""
    link = job.link
    if link.comment_of is None:
        return link.chat
    if job.discussion_chat is None and client is job.bot:
        # Bots can't call getDiscussionMessage: use the channel's linked group
        channel = await client.get_chat(link.chat)
        linked = getattr(channel, "linked_chat", None)
        if not linked:
            raise JobAbort("💬 **This channel has no comments section.**")
        job.discussion_chat = linked.id
    if job.discussion_chat is None:
        try:
            post = await client.get_discussion_message(link.chat, link.comment_of)
        except (PeerIdInvalid, ChannelInvalid, KeyError, ValueError):
            if client is job.acc and await job.load_dialogs():
                post = await client.get_discussion_message(link.chat, link.comment_of)
            else:
                raise
        except RPCError as e:
            if "MSG_ID_INVALID" in str(e) or "not found" in str(e).lower():
                raise JobAbort("💬 **This post has no comments section** (or it was deleted).")
            raise
        job.discussion_chat = post.chat.id
    return job.discussion_chat


async def _fetch(job: Job, msg_id):
    """Return (source_client, message). Public channels and groups are read by
    the bot, so they never need /login (protected posts too: the bot downloads
    and re-uploads them). Private chats, bot chats and anything the bot can't
    see use the user's account."""
    link = job.link

    if link.kind == "public":
        try:
            chat = await _source_chat(job, job.bot)
            msg = await job.bot.get_messages(chat, msg_id)
            # Bots get an "empty" message for posts they can't see: ask the
            # user's account before skipping it.
            if not _is_empty(msg) or not await job.has_session():
                return job.bot, msg
        except (UsernameNotOccupied, UsernameInvalid):
            raise JobAbort(f"❌ **@{esc(link.chat)} doesn't exist.** Check the link and try again.")
        except (FloodWait, JobAbort):
            raise
        except RPCError as e:
            # The bot can't read this chat (e.g. a group that blocks bots):
            # only then is the user's account needed.
            if not await job.has_session():
                raise JobAbort(
                    "🔐 **I can't read this chat with the bot.**\n\n"
                    f"> Telegram said: <code>{esc(e)}</code>\n"
                    "Use /login so I can download it with your account.")

    acc = await job.user_client()
    for attempt in range(2):
        try:
            chat = await _source_chat(job, acc)
            return acc, await acc.get_messages(chat, msg_id)
        except (PeerIdInvalid, ChannelInvalid, KeyError, ValueError):
            if attempt == 0 and await job.load_dialogs():
                continue
            raise JobAbort(
                "🔒 **I can't open this chat with your account.**\n\n"
                "> Make sure your logged-in account has joined it. For private chats, "
                "send me the invite link first (t.me/+...), then the post link."
            )
        except ChannelPrivate:
            raise JobAbort("🔒 **Your account isn't a member of this chat** (or was removed). Join it first, then resend the link.")
        except (UsernameNotOccupied, UsernameInvalid):
            raise JobAbort(f"❌ **@{esc(link.chat)} doesn't exist.** Check the link and try again.")


async def _fetch_with_user(job, msg_id):
    acc = await job.user_client()
    try:
        chat = await _source_chat(job, acc)
        return acc, await acc.get_messages(chat, msg_id)
    except RPCError:
        raise JobAbort("🔒 **This post is protected.** Use /login with an account that can see it, then resend the link.")


def _media_of(msg):
    if msg.media is None:
        return None, None
    kind = msg.media.name.lower()
    return kind, getattr(msg, kind, None)


_FILE_KINDS = ("document", "video", "audio", "photo", "voice", "animation", "sticker", "video_note")


async def _fetch_story(job: Job, story_id):
    """Stories can only be read by a user account (bots can't)."""
    acc = await job.user_client()
    for attempt in range(2):
        try:
            return acc, await acc.get_stories(job.link.chat, story_id)
        except (PeerIdInvalid, ChannelInvalid, KeyError, ValueError):
            if attempt == 0 and await job.load_dialogs():
                continue
            raise JobAbort(f"🔒 **I can't open @{esc(job.link.chat)}'s stories with your account.**")
        except (UsernameNotOccupied, UsernameInvalid):
            raise JobAbort(f"❌ **@{esc(job.link.chat)} doesn't exist.** Check the link and try again.")


async def _process_story(job: Job, story_id) -> FileResult:
    acc, story = await _fetch_story(job, story_id)
    media = (getattr(story, "video", None) or getattr(story, "photo", None)) if story else None
    if media is None:
        return FileResult(SKIPPED, "story expired, deleted or hidden from you")
    kind = "video" if getattr(story, "video", None) else "photo"
    if not job.premium and (getattr(media, "file_size", 0) or 0) > FREE_MAX_FILE_SIZE:
        return _premium_size_result(job, story)
    settings = await db.get_user_settings(job.user_id) or {}
    path = await _download(job, acc, story, kind, media)
    try:
        sent = await _upload(job, acc, story, kind, media, path, settings)
    finally:
        _remove(path)
    await _after_send(job, sent, kind, settings, story)
    return FileResult(OK)


async def _process_message(job: Job, msg_id) -> FileResult:
    if job.link.kind == "story":
        return await _process_story(job, msg_id)
    src, msg = await _fetch(job, msg_id)
    if _is_empty(msg) or msg.service:
        return FileResult(SKIPPED, "empty")

    settings = await db.get_user_settings(job.user_id) or {}
    bot = job.bot

    # Albums inside a range are delivered as one album (user setting, off by default)
    if msg.media_group_id and job.link.end > msg_id and settings.get("keep_albums"):
        result = await _process_album(job, src, msg, msg_id, settings)
        if result is not None:
            return result

    if _needs_premium(job, msg):
        return _premium_size_result(job, msg)

    # Fast path: the bot can copy unprotected public posts without downloading
    if src is bot and not msg.has_protected_content:
        try:
            sent = await bot.copy_message(from_chat_id=msg.chat.id, message_id=msg.id, **job.send_kw())
            kind, _ = _media_of(msg)
            await _after_send(job, [sent], kind or "text", settings, msg)
            return FileResult(OK)
        except FloodWait:
            raise
        except RPCError:
            # Forwarding is restricted: the bot downloads and re-uploads it
            # itself below (no login needed for public chats).
            pass

    kind, media = _media_of(msg)

    # Text / link-preview posts
    if kind is None or kind == "web_page_preview":
        if not msg.text:
            return FileResult(SKIPPED, "empty")
        # Copy the text exactly: original formatting entities, never re-parsed
        # (so "<", "**" or "__" in the post can't be mangled).
        sent = await bot.send_message(
            text=str(msg.text), entities=msg.entities or [],
            parse_mode=enums.ParseMode.DISABLED,
            disable_web_page_preview=kind is None, **job.send_kw(),
        )
        await _after_send(job, [sent], "text", settings, msg)
        return FileResult(OK)

    if kind == "poll":
        poll = msg.poll
        sent = await bot.send_poll(
            question=poll.question,
            options=[types.PollOption(text=o.text, entities=getattr(o, "entities", None)) for o in poll.options],
            is_anonymous=True, allows_multiple_answers=bool(getattr(poll, "allows_multiple_answers", False)),
            **job.send_kw(),
        )
        await _after_send(job, [sent], "poll", settings, msg)
        return FileResult(OK)

    if kind not in _FILE_KINDS:
        return FileResult(SKIPPED, f"unsupported type: {kind}")

    try:
        path = await _download(job, src, msg, kind, media)
    except _Fail:
        if src is not bot or not await job.has_session():
            raise
        src, msg = await _fetch_with_user(job, msg_id)  # bot couldn't download: try the user's account
        if _is_empty(msg):
            return FileResult(SKIPPED, "empty")
        kind, media = _media_of(msg)
        path = await _download(job, src, msg, kind, media)
    try:
        sent = await _upload(job, src, msg, kind, media, path, settings)
    finally:
        _remove(path)
    await _after_send(job, sent, kind, settings, msg)
    return FileResult(OK)


def _file_size(msg):
    _, media = _media_of(msg)
    return getattr(media, "file_size", 0) or 0


def _needs_premium(job, msg):
    """Files over 2 GB (up to 4 GB) are a Premium feature."""
    return not job.premium and _file_size(msg) > FREE_MAX_FILE_SIZE


def _premium_size_result(job, msg):
    job.big_blocked += 1
    return FileResult(FAILED, f"File is {fmt_size(_file_size(msg))}: files over "
                              f"{round(FREE_MAX_FILE_SIZE / 1000 ** 3)} GB need Premium (/premium)")


def _remove(path):
    try:
        if path:
            os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Albums
# ---------------------------------------------------------------------------
_ALBUM_KINDS = ("photo", "video", "document", "audio")


async def _process_album(job: Job, src, msg, msg_id, settings):
    """Deliver the album that starts at msg_id as one album.
    Returns None to fall back to sending the post on its own."""
    bot = job.bot
    try:
        group = await src.get_media_group(msg.chat.id, msg.id)
    except FloodWait:
        raise
    except Exception:
        return None
    group = sorted((m for m in group if not _is_empty(m)), key=lambda m: m.id)
    items = [m for m in group if msg_id <= m.id <= job.link.end]
    if len(items) < 2:
        return None
    if any(_needs_premium(job, m) for m in items):
        return None  # sent post by post, so only the too-big file is refused
    last_id = items[-1].id
    kinds = [_media_of(m)[0] for m in items]

    # Fast path: the whole unprotected album, copied by the bot
    if src is bot and len(items) == len(group) and not any(m.has_protected_content for m in items):
        try:
            sent = await bot.copy_media_group(from_chat_id=msg.chat.id, message_id=msg.id, **job.send_kw())
            await _after_send(job, sent, kinds, settings, msg, album=True)
            return FileResult(OK, count=len(items), last_id=last_id)
        except FloodWait:
            raise
        except RPCError:
            pass

    # Protected public album (or only part of it in the range): the bot
    # downloads the items itself, no login needed.

    media_list, paths, separate = [], [], []
    send_as_document = bool(settings.get("send_as_document"))
    try:
        for number, item in enumerate(items, start=1):
            kind, media = _media_of(item)
            if kind not in _ALBUM_KINDS:
                continue
            path = await _download(job, src, item, kind, media, label=f"📥 <b>Downloading album {number}/{len(items)}</b>")
            paths.append(path)
            if os.path.getsize(path) > BOT_UPLOAD_LIMIT:
                separate.append((item, kind, media, path))  # too big for an album: sent in parts
                continue
            caption, final_name = await _build_caption_and_name(job, item, kind, media, settings)
            thumb = await _thumb(job, src, media, settings, kind, suffix=str(item.id))
            if thumb:
                paths.append(thumb)
            name = final_name or _display_name(item, kind, media)
            if kind == "photo" and not send_as_document:
                media_list.append(types.InputMediaPhoto(path, caption=caption))
            elif kind == "video" and not send_as_document:
                media_list.append(types.InputMediaVideo(
                    path, caption=caption, thumb=thumb, file_name=name, supports_streaming=True,
                    duration=media.duration or 0, width=media.width or 0, height=media.height or 0))
            elif kind == "audio":
                media_list.append(types.InputMediaAudio(
                    path, caption=caption, thumb=thumb, file_name=name, duration=media.duration or 0,
                    performer=media.performer, title=media.title))
            else:
                media_list.append(types.InputMediaDocument(path, caption=caption, thumb=thumb, file_name=name))

        sent = []
        if len(media_list) == 1:
            # Only one item left for the album: send it normally
            item = next(m for m in items if _media_of(m)[0] in _ALBUM_KINDS and
                        not any(m is s[0] for s in separate))
            kind, media = _media_of(item)
            sent += await _upload(job, src, item, kind, media, media_list[0].media, settings)
        elif media_list:
            sent += await _send_album(job, media_list)
        album_sent = list(sent)
        for item, kind, media, path in separate:
            sent += await _upload(job, src, item, kind, media, path, settings)
    finally:
        for path in paths:
            _remove(path)

    if album_sent:
        await _after_send(job, album_sent, kinds, settings, msg, album=len(album_sent) > 1)
    extra = sent[len(album_sent):]
    if extra:
        await _after_send(job, extra, kinds, settings, msg)
    return FileResult(OK, count=len(items), last_id=last_id)


async def _send_album(job: Job, media_list):
    total = sum(os.path.getsize(m.media) for m in media_list)
    job.begin_transfer(f"📤 <b>Uploading album</b> ({len(media_list)} files)", f"{len(media_list)} files", total)
    await job.refresh(force=True)
    uploaded = {"done": 0, "file": None, "last": 0}

    async def album_progress(current, _total):
        # pyrogram reports each file separately; add them up
        if job.cancelled:
            raise pyrogram.StopTransmission()
        if current < uploaded["last"]:
            uploaded["done"] += uploaded["last"]
        uploaded["last"] = current
        job.done_bytes = min(uploaded["done"] + current, total)
        await job.refresh()

    last = None
    for attempt in range(1, 4):
        if job.cancelled:
            raise Cancelled()
        uploaded.update(done=0, last=0)
        try:
            return await job.bot.send_media_group(media=media_list, progress=album_progress, **job.send_kw())
        except pyrogram.StopTransmission:
            raise Cancelled()
        except MediaCaptionTooLong:
            for m in media_list:
                if m.caption and len(m.caption) > 1000:
                    m.caption = esc(re.sub(r"<[^>]+>", "", m.caption)[:1000]) + "…"
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
        except (asyncio.TimeoutError, TimeoutError, OSError, ConnectionError) as e:
            last = e
            await asyncio.sleep(3 * attempt)
    raise _Fail(f"Album upload failed after 3 tries: {_friendly_error(last) if last else 'unknown error'}")


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------
def _display_name(msg, kind, media):
    name = getattr(media, "file_name", None)
    if name:
        return name
    ext = {"photo": ".jpg", "voice": ".ogg", "video_note": ".mp4", "sticker": ".webp",
           "video": ".mp4", "animation": ".mp4", "audio": ".mp3"}.get(kind, "")
    return f"{kind}_{msg.id}{ext}"


async def _download(job: Job, src: Client, msg, kind, media, label="📥 <b>Downloading</b>") -> str:
    expected = getattr(media, "file_size", 0) or 0
    name = _safe_name(_display_name(msg, kind, media))

    if expected > MAX_DOWNLOAD_SIZE:
        raise _Fail(f"File is {fmt_size(expected)}, the maximum is {fmt_size(MAX_DOWNLOAD_SIZE)}")
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(job.workdir)) or ".").free
    if expected and free < expected + 300 * 1024 * 1024:
        raise _Fail("The server is low on disk space right now, try again later")

    target = os.path.join(job.workdir, f"{msg.id}_{name}")
    last_error = "download failed"
    for attempt in range(1, 4):
        if job.cancelled:
            raise Cancelled()
        job.begin_transfer(label, name, expected)
        await job.refresh(force=True)
        try:
            path = await src.download_media(msg, file_name=target, progress=job.progress)
        except pyrogram.StopTransmission:
            raise Cancelled()
        except FileReferenceExpired:
            if isinstance(msg, types.Story):
                msg = await src.get_stories(job.link.chat, msg.id)
                media = getattr(msg, kind, None) or media
            else:
                msg = await src.get_messages(msg.chat.id, msg.id)
            last_error = "file reference expired"
            continue
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
            last_error = "flood wait"
            continue
        except (asyncio.TimeoutError, TimeoutError, OSError, ConnectionError) as e:
            last_error = _friendly_error(e)
            await asyncio.sleep(3 * attempt)
            continue

        if job.cancelled:
            raise Cancelled()
        size = os.path.getsize(path) if path and os.path.exists(path) else 0
        if size > 0 and (not expected or size == expected):
            return path
        # pyrogram stops silently on network errors and leaves a short file
        last_error = f"incomplete download ({fmt_size(size)} of {fmt_size(expected)})"
        if path and os.path.exists(path):
            os.remove(path)
        await asyncio.sleep(3 * attempt)

    raise _Fail(f"Download failed after 3 tries: {last_error}")


def _safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "file"
    if len(name.encode("utf-8")) > 200:
        base, ext = os.path.splitext(name)
        name = base.encode("utf-8")[:190].decode("utf-8", "ignore") + ext
    return name


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------
def _caption_html(msg):
    if not msg.caption:
        return ""
    try:
        return msg.caption.html
    except Exception:
        return esc(msg.caption)


def _replace_outside_tags(html_text, pattern, replacer):
    parts = re.split(r"(<[^>]+>)", html_text)
    for i in range(0, len(parts), 2):
        parts[i] = replacer(parts[i], pattern)
    return "".join(parts)


async def _build_caption_and_name(job, msg, kind, media, settings):
    from IdFinderPro.start import apply_custom_caption, add_suffix_to_filename, apply_word_replacements

    original_name = getattr(media, "file_name", None)
    final_name = original_name
    if final_name and settings.get("replace_filename_words"):
        final_name = apply_word_replacements(final_name, settings["replace_filename_words"])
    if final_name and settings.get("filename_suffix") and kind in ("document", "video", "audio"):
        final_name = add_suffix_to_filename(final_name, settings["filename_suffix"])
    if final_name:
        final_name = _safe_name(final_name)

    caption = _caption_html(msg)
    template = settings.get("custom_caption")
    if template and kind in ("document", "video", "audio", "photo"):
        index = await db.increment_index_count(job.user_id)
        caption = apply_custom_caption(template, caption, esc(final_name or kind), index)
    if caption and settings.get("replace_caption_words"):
        caption = _replace_outside_tags(caption, settings["replace_caption_words"], apply_word_replacements)
    return caption, final_name


async def _thumb(job, src, media, settings, kind, suffix=""):
    custom = settings.get("custom_thumbnail")
    try:
        if custom and kind in ("document", "video", "audio"):
            return await job.bot.download_media(custom, file_name=os.path.join(job.workdir, f"custom_thumb{suffix}.jpg"))
        thumbs = getattr(media, "thumbs", None)
        if thumbs:
            return await src.download_media(thumbs[0].file_id, file_name=os.path.join(job.workdir, f"thumb{suffix}.jpg"))
    except Exception:
        pass
    return None


async def _send_with_retry(job, send, caption, **kwargs):
    """Call a send_* method with retries for flood waits, network errors and
    captions that are too long."""
    last = None
    for attempt in range(1, 4):
        if job.cancelled:
            raise Cancelled()
        try:
            return await send(caption=caption, parse_mode=enums.ParseMode.HTML, **kwargs) if caption is not None \
                else await send(**kwargs)
        except pyrogram.StopTransmission:
            raise Cancelled()
        except MediaCaptionTooLong:
            plain = re.sub(r"<[^>]+>", "", caption or "")
            caption = esc(plain[:1000]) + "…"
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
        except (asyncio.TimeoutError, TimeoutError, OSError, ConnectionError) as e:
            last = e
            await asyncio.sleep(3 * attempt)
    raise _Fail(f"Upload failed after 3 tries: {_friendly_error(last) if last else 'unknown error'}")


async def _upload(job: Job, src, msg, kind, media, path, settings):
    bot = job.bot
    size = os.path.getsize(path)
    caption, final_name = await _build_caption_and_name(job, msg, kind, media, settings)
    send_as_document = bool(settings.get("send_as_document")) if "send_as_document" in settings \
        else await db.get_send_as_document(job.user_id)
    thumb = await _thumb(job, src, media, settings, kind)
    file_name = final_name or _display_name(msg, kind, media)
    common = {**job.send_kw(), "progress": job.progress}

    try:
        if size > BOT_UPLOAD_LIMIT:
            return await _upload_parts(job, kind, media, path, file_name, caption, thumb, send_as_document)

        job.begin_transfer("📤 <b>Uploading</b>", file_name, size)
        await job.refresh(force=True)

        if kind == "photo" and not send_as_document:
            return [await _send_with_retry(job, bot.send_photo, caption or None, photo=path, **common)]
        if kind == "video" and not send_as_document:
            return [await _send_with_retry(
                job, bot.send_video, caption or None, video=path, file_name=file_name, thumb=thumb,
                duration=media.duration or 0, width=media.width or 0, height=media.height or 0,
                supports_streaming=True, **common)]
        if kind == "audio" and not send_as_document:
            return [await _send_with_retry(
                job, bot.send_audio, caption or None, audio=path, file_name=file_name, thumb=thumb,
                duration=media.duration or 0, performer=media.performer, title=media.title, **common)]
        if kind == "voice":
            return [await _send_with_retry(job, bot.send_voice, caption or None, voice=path,
                                           duration=media.duration or 0, **common)]
        if kind == "animation":
            return [await _send_with_retry(job, bot.send_animation, caption or None, animation=path,
                                           thumb=thumb, duration=media.duration or 0, **common)]
        if kind == "sticker":
            return [await _send_with_retry(job, bot.send_sticker, None, sticker=path, **common)]
        if kind == "video_note":
            return [await _send_with_retry(job, bot.send_video_note, None, video_note=path,
                                           duration=media.duration or 0, length=media.length or 240, **common)]
        return [await _send_with_retry(job, bot.send_document, caption or None, document=path,
                                       file_name=file_name, thumb=thumb, force_document=True, **common)]
    finally:
        _remove(thumb)


async def _upload_parts(job, kind, media, path, file_name, caption, thumb, send_as_document):
    """Send a file bigger than 2000 MiB in parts."""
    bot = job.bot
    sent = []
    common = {**job.send_kw(), "progress": job.progress}
    header = (f"📦 <b>{esc(file_name)}</b> ({fmt_size(os.path.getsize(path))}) is bigger than "
              f"Telegram's 2 GB bot limit, so it's sent in parts.")

    # Videos: playable parts cut by time (needs ffmpeg)
    if kind == "video" and not send_as_document and splitter.ffmpeg_path():
        await bot.send_message(text=header + "\n> 🎞 Each part is a playable video.", **job.send_kw())
        try:
            async for part_path, number, total, start, length in splitter.video_parts(
                    path, job.workdir, file_name, getattr(media, "duration", 0), SPLIT_PART_SIZE):
                try:
                    label = f"🎞 <b>Part {number}/{total}</b> · {fmt_time(start)} → {fmt_time(start + length)}"
                    part_caption = label + (f"\n\n{caption}" if caption and number == 1 else "")
                    job.begin_transfer(f"📤 <b>Uploading part {number}/{total}</b>",
                                       os.path.basename(part_path), os.path.getsize(part_path))
                    await job.refresh(force=True)
                    sent.append(await _send_with_retry(
                        job, bot.send_video, part_caption, video=part_path,
                        file_name=os.path.basename(part_path), thumb=thumb, duration=int(length),
                        width=media.width or 0, height=media.height or 0, supports_streaming=True, **common))
                finally:
                    _remove(part_path)
            return sent
        except splitter.SplitError as e:
            if sent:
                raise _Fail(f"Video split stopped after {len(sent)} part(s): {e}")
            print(f"[SPLIT] ffmpeg split failed, using binary parts: {e}")
            header = None  # already sent

    # Any file: binary volumes (.001, .002 ...) joined with 7-Zip / copy /b / cat
    total = 0
    for part, number, total in splitter.binary_parts(path, file_name, SPLIT_PART_SIZE):
        try:
            if number == 1 and header:
                await bot.send_message(text=header, **job.send_kw())
            label = f"📦 <b>Part {number}/{total}</b> of <code>{esc(file_name)}</code>"
            part_caption = label + (f"\n\n{caption}" if caption and number == 1 else "")
            job.begin_transfer(f"📤 <b>Uploading part {number}/{total}</b>", part.name, part._length)
            await job.refresh(force=True)
            sent.append(await _send_with_retry(
                job, bot.send_document, part_caption, document=part, file_name=part.name,
                thumb=thumb, force_document=True, **common))
        finally:
            part.close()
    sent.append(await bot.send_message(text=splitter.join_instructions(file_name, total), **job.send_kw()))
    return sent


# ---------------------------------------------------------------------------
# After sending: copy to the user's destinations + log channel
# ---------------------------------------------------------------------------
_FILTER_KEYS = {
    "text": "filter_text", "poll": "filter_poll", "document": "filter_document",
    "video": "filter_video", "video_note": "filter_video", "photo": "filter_photo",
    "audio": "filter_audio", "voice": "filter_voice", "animation": "filter_animation",
    "sticker": "filter_sticker",
}


def _allowed(settings, kind):
    kinds = kind if isinstance(kind, (list, tuple)) else [kind]
    return any(settings.get(_FILTER_KEYS.get(k or "", ""), True) for k in kinds)


async def _copy(bot, dest_chat, from_chat, sent, album, thread=None):
    extra = {"message_thread_id": thread} if thread else {}
    for attempt in range(2):
        try:
            if album:
                await bot.copy_media_group(dest_chat, from_chat, sent[0].id, **extra)
            else:
                for s in sent:
                    await bot.copy_message(dest_chat, from_chat, s.id, **extra)
            return True
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
        except Exception as err:
            print(f"[FORWARD] {dest_chat}: {err}")
            return False
    return False


async def _after_send(job: Job, sent_messages, kind, settings, source_msg, album=False):
    bot = job.bot
    sent = [s for s in (sent_messages or []) if s is not None]
    if not sent:
        return
    if job.copy_to and _allowed(settings, kind):
        for dest in job.copy_to:
            if dest.get("id") == job.target_chat and dest.get("topic_id") == job.target_thread:
                continue
            await _copy(bot, dest["id"], job.target_chat, sent, album, dest.get("topic_id"))
    if LOG_CHANNEL_ID:
        asyncio.create_task(_log(job, sent, kind, source_msg, album))


async def _log(job, sent, kind, source_msg, album):
    bot = job.bot
    try:
        await _copy(bot, LOG_CHANNEL_ID, job.target_chat, sent, album)
        _, media = _media_of(source_msg)
        name = getattr(media, "file_name", None) or (kind if isinstance(kind, str) else "album")
        where = "🔁 Auto-sync" if job.quiet else "📄 File Downloaded"
        await bot.send_message(
            LOG_CHANNEL_ID,
            f"<b>{where}</b>\n"
            f"<blockquote>👤 <a href=\"tg://user?id={job.user_id}\">{esc(job.user_name)}</a>\n"
            f"🆔 <code>{job.user_id}</code>\n"
            f"📝 <code>{esc(name)}</code>{f' (+{len(sent) - 1} in album)' if album else ''}\n"
            f"🔗 {esc(job.link_text[:200])}</blockquote>",
        )
    except Exception as e:
        print(f"[LOG] {e}")


# ---------------------------------------------------------------------------
def _friendly_error(e) -> str:
    if isinstance(e, _Fail):
        return str(e)
    text = str(e) or e.__class__.__name__
    lowered = text.lower()
    if "timed out" in lowered or isinstance(e, (asyncio.TimeoutError, TimeoutError)):
        return "Telegram didn't respond in time (network timeout)"
    if "connection lost" in lowered or "broken pipe" in lowered or "reset by peer" in lowered:
        return "Connection to Telegram dropped"
    if "file size equals to 0" in lowered:
        return "Downloaded file was empty"
    return text
