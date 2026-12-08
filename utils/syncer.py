"""
Auto-sync engine (Premium): watches a source channel / group with the user's
logged-in account and copies every new post to the chosen destination.

Each pass reads the newest message id, then runs a quiet download job over
the new ids (same engine as normal downloads: albums, big files, captions,
filters all work). Progress is stored per sync (last_id), so nothing is
copied twice and nothing is missed after a restart.
"""
import asyncio
import os
import time

from pyrogram.errors import ChannelInvalid, ChannelPrivate, PeerIdInvalid, RPCError

from config import is_admin
from database.db import db
from utils import downloader
from utils.links import PostLink
from utils.rich import esc

SYNC_INTERVAL = max(int(os.environ.get("SYNC_INTERVAL_MINUTES", "5")), 1) * 60
MAX_SYNCS = int(os.environ.get("MAX_SYNCS_PER_USER", "3"))
SYNC_BATCH = 50  # most posts copied per sync per pass

_running = set()


def _new_job(bot, user_id, target=None, link=None, text=""):
    target = target or {}
    return downloader.Job(
        bot, user_id=user_id, chat_id=user_id, link=link or PostLink("private", 0, 1, 1),
        quiet=True, persist=False, count_limit=False, copy_to=[],
        target_chat=target.get("id") or user_id, target_thread=target.get("topic_id"),
        link_text=text,
    )


async def _newest_id(job, acc, chat):
    for attempt in range(2):
        try:
            async for message in acc.get_chat_history(chat, limit=1):
                return message.id
            return 0
        except (PeerIdInvalid, ChannelInvalid, KeyError, ValueError):
            if attempt == 0 and await job.load_dialogs():
                continue
            raise downloader.JobAbort("Your account can't open the source chat any more (did it leave?).")
        except ChannelPrivate:
            raise downloader.JobAbort("Your account is no longer a member of the source chat.")


async def resolve_source(bot, user_id, ref):
    """Check the user's account can read `ref`. Returns a source dict + newest id."""
    job = _new_job(bot, user_id)
    try:
        acc = await job.user_client()
        chat = None
        for attempt in range(2):
            try:
                chat = await acc.get_chat(ref)
                break
            except (PeerIdInvalid, ChannelInvalid, KeyError, ValueError):
                if attempt == 0 and await job.load_dialogs():
                    continue
                raise downloader.JobAbort("Your account can't open that chat. Join it first.")
            except RPCError as e:
                raise downloader.JobAbort(f"Can't open that chat: {e}")
        newest = await _newest_id(job, acc, chat.id)
        source = {"kind": "public" if chat.username else "private",
                  "chat": chat.username or chat.id, "id": chat.id,
                  "title": chat.title or chat.first_name or str(chat.id)}
        return source, newest
    finally:
        await job.close()


async def run_sync(bot, sync):
    """One pass for one sync. Copies at most SYNC_BATCH new posts."""
    if sync["_id"] in _running:
        return
    _running.add(sync["_id"])
    user_id = sync["user_id"]
    source = sync["source"]
    job = _new_job(bot, user_id, sync.get("dest"), text=f"auto-sync: {source.get('title')}")
    try:
        acc = await job.user_client()
        newest = await _newest_id(job, acc, source["id"] if source["kind"] == "private" else source["chat"])
        last = int(sync.get("last_id") or 0)
        if sync.get("skip_to_newest"):
            await db.update_sync(sync["_id"], {"last_id": newest, "skip_to_newest": False})
            return
        if newest <= last:
            await db.update_sync(sync["_id"], {"last_run": time.time()})
            return

        start, end = last + 1, min(newest, last + SYNC_BATCH)
        job.link = PostLink(source["kind"], source["chat"], start, end)
        job.next_id = start
        await downloader._run_job(job)  # quiet job: no status messages, closes itself

        done_until = job.next_id - 1
        fields = {"last_id": max(done_until, last), "last_run": time.time(),
                  "copied": int(sync.get("copied", 0)) + job.ok}
        if job.failed:
            fields["last_error"] = job.errors[-1][1] if job.errors else "failed"
        await db.update_sync(sync["_id"], fields)
        if job.abort_text:
            await pause(bot, sync, job.abort_text)
    except downloader.JobAbort as e:
        await pause(bot, sync, str(e))
    except Exception as e:
        print(f"[SYNC {sync['_id']}] {e!r}")
        await db.update_sync(sync["_id"], {"last_error": str(e)[:200], "last_run": time.time()})
    finally:
        _running.discard(sync["_id"])
        await job.close()


async def pause(bot, sync, reason):
    await db.update_sync(sync["_id"], {"active": False, "paused_reason": reason[:300]})
    try:
        await bot.send_message(
            sync["user_id"],
            f"⏸ **Auto-sync paused:** {esc(sync['source'].get('title'))}\n<blockquote>{reason}</blockquote>\n"
            "Fix it, then resume it in /sync.")
    except Exception:
        pass


async def sync_loop(bot):
    await asyncio.sleep(45)
    while True:
        started = time.time()
        try:
            premium_cache = {}
            for sync in await db.get_syncs():
                if not sync.get("active"):
                    continue
                user_id = sync["user_id"]
                if user_id not in premium_cache:
                    premium_cache[user_id] = is_admin(user_id) or await db.is_premium(user_id)
                if not premium_cache[user_id]:
                    await pause(bot, sync, "Your Premium ended. Auto-sync is a Premium feature: renew with /premium.")
                    continue
                await run_sync(bot, sync)
        except Exception as e:
            print(f"[SYNC] loop error: {e!r}")
        await asyncio.sleep(max(SYNC_INTERVAL - (time.time() - started), 30))
