"""
Broadcasts (admins).

Reply /broadcast to any message to open the broadcast panel:
* 👁 preview exactly as users will see it
* 🔘 URL buttons under the message
* 📌 pin it in every chat · 🔕 send silently
* 🚀 send now with a live progress bar and a stop button
* ⏰ schedule it (stored in MongoDB, survives restarts)
/broadcasts lists scheduled broadcasts.

Interrupted broadcasts (restart) continue where they stopped.
Banned users are skipped; users who blocked the bot are counted, never deleted.
"""
import asyncio
import re
import time
from datetime import datetime, timedelta

from pyrogram import Client, filters
from pyrogram.errors import (
    FloodWait, InputUserDeactivated, ListenerTimeout, PeerIdInvalid, RPCError, UserIsBlocked,
)
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMINS, is_admin
from database.db import db
from utils.backup import LOCAL_TZ, now_local
from utils.rich import esc, fmt_time, progress_bar

PROGRESS_EVERY = 5      # seconds between progress edits
SAVE_EVERY = 50         # users between saved checkpoints
SEND_DELAY = 0.05       # ~20 messages / second, under Telegram's limits

_active = {}            # broadcast id -> {"stop": bool}
_lock = asyncio.Lock()  # one broadcast at a time

_URL_RE = re.compile(r"^(https?://|tg://)\S+$", re.I)


# ---------------------------------------------------------------------------
# Panel
# ---------------------------------------------------------------------------
def _buttons_markup(rows):
    if not rows:
        return None
    return InlineKeyboardMarkup([[InlineKeyboardButton(b["text"], url=b["url"]) for b in row] for row in rows])


def parse_buttons(text):
    """'Text - url | Text 2 - url' per line -> rows. Raises ValueError with a hint."""
    rows = []
    for line_no, line in enumerate(text.strip().splitlines(), start=1):
        row = []
        for part in line.split("|"):
            part = part.strip()
            if not part:
                continue
            if " - " not in part:
                raise ValueError(f"Line {line_no}: write it as <code>Text - https://link</code>")
            label, url = (s.strip() for s in part.rsplit(" - ", 1))
            if url.startswith("t.me/") or url.startswith("telegram.me/"):
                url = "https://" + url
            if not label or not _URL_RE.match(url):
                raise ValueError(f"Line {line_no}: “{esc(part)}” needs a text and a link starting with https://")
            row.append({"text": label[:64], "url": url})
        if row:
            if len(row) > 8:
                raise ValueError(f"Line {line_no}: at most 8 buttons per row")
            rows.append(row)
    if not rows:
        raise ValueError("No buttons found")
    return rows


def _panel(b):
    bid = b["_id"]
    when = ""
    if b.get("status") == "scheduled" and b.get("send_at"):
        when = f"\n⏰ <b>Scheduled:</b> {datetime.fromtimestamp(b['send_at'], LOCAL_TZ):%d %b %Y, %H:%M}"
    count = sum(len(r) for r in b.get("buttons") or [])
    text = ("📢 **Broadcast panel**\n<blockquote>"
            f"🔘 Buttons: {count or 'none'}\n"
            f"📌 Pin in chats: {'on' if b.get('pin') else 'off'}\n"
            f"🔕 Silent: {'on' if b.get('silent') else 'off'}{when}</blockquote>\n"
            "The preview above is exactly what users get.")
    rows = [
        [InlineKeyboardButton("🔘 Set buttons", callback_data=f"bc_btn:{bid}"),
         InlineKeyboardButton("🧹 Clear buttons", callback_data=f"bc_clr:{bid}")],
        [InlineKeyboardButton(f"📌 Pin: {'on' if b.get('pin') else 'off'}", callback_data=f"bc_pin:{bid}"),
         InlineKeyboardButton(f"🔕 Silent: {'on' if b.get('silent') else 'off'}", callback_data=f"bc_sil:{bid}")],
        [InlineKeyboardButton("👁 Preview again", callback_data=f"bc_pre:{bid}")],
        [InlineKeyboardButton("🚀 Send now", callback_data=f"bc_go:{bid}"),
         InlineKeyboardButton("⏰ Schedule", callback_data=f"bc_sch:{bid}")],
        [InlineKeyboardButton("✖️ Discard", callback_data=f"bc_del:{bid}")],
    ]
    if b.get("status") == "scheduled":
        rows[-1].insert(0, InlineKeyboardButton("🚫 Unschedule", callback_data=f"bc_uns:{bid}"))
    return text, InlineKeyboardMarkup(rows)


async def _preview(client, b, chat_id):
    try:
        await client.copy_message(chat_id, b["source_chat"], b["source_msg"],
                                  reply_markup=_buttons_markup(b.get("buttons")))
    except RPCError as e:
        await client.send_message(chat_id, f"⚠️ **Preview failed:** <code>{esc(e)}</code>\n"
                                            "> Is the original message still there?")


@Client.on_message(filters.command("broadcast") & filters.user(ADMINS) & filters.private)
async def broadcast_cmd(client: Client, message: Message):
    source = message.reply_to_message
    if not source:
        return await message.reply(
            "📢 **Reply /broadcast to the message you want to send.**\n\n"
            "> Text, photo, video, album caption, anything. You can add buttons, pin it and schedule it next.")
    b = {"source_chat": message.chat.id, "source_msg": source.id, "buttons": [], "pin": False,
         "silent": False, "status": "draft", "created": time.time(), "admin_chat": message.chat.id}
    b["_id"] = await db.add_broadcast(b)
    await _preview(client, b, message.chat.id)
    text, markup = _panel(b)
    await message.reply(text, reply_markup=markup)


@Client.on_message(filters.command("broadcasts") & filters.user(ADMINS) & filters.private)
async def broadcasts_cmd(client: Client, message: Message):
    items = await db.scheduled_broadcasts()
    if not items:
        return await message.reply("⏰ **No scheduled broadcasts.**\n\n> Reply /broadcast to a message to create one.")
    lines, rows = ["⏰ **Scheduled broadcasts**"], []
    for i, b in enumerate(items, start=1):
        lines.append(f"{i}. {datetime.fromtimestamp(b['send_at'], LOCAL_TZ):%d %b, %H:%M} · "
                     f"{'📌 ' if b.get('pin') else ''}{sum(len(r) for r in b.get('buttons') or [])} button(s)")
        rows.append([InlineKeyboardButton(f"⚙️ Open {i}", callback_data=f"bc_open:{b['_id']}"),
                     InlineKeyboardButton(f"🚫 Unschedule {i}", callback_data=f"bc_uns:{b['_id']}")])
    await message.reply("\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


def parse_when(text, now=None):
    """'+2h', '+30m', '+1d', '18:30', 'tomorrow 9:00', '2026-12-25 10:00' (local time) -> datetime."""
    now = now or now_local()
    t = text.strip().lower()
    m = re.fullmatch(r"\+?\s*(\d+)\s*(m|min|mins|minutes?|h|hrs?|hours?|d|days?)", t)
    if m:
        n, unit = int(m.group(1)), m.group(2)[0]
        return now + {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[unit]
    tomorrow = t.startswith("tomorrow")
    t = t.removeprefix("tomorrow").strip()
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", t)
    if m:
        when = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        if tomorrow:
            when += timedelta(days=1)
        elif when <= now:
            when += timedelta(days=1)
        return when
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})[ t]+(\d{1,2})[:.](\d{2})", t)
    if m:
        y, mo, d, h, mi = map(int, m.groups())
        return datetime(y, mo, d, h, mi, tzinfo=LOCAL_TZ)
    raise ValueError("unknown time")


async def _ask(client, chat_id, user_id, prompt):
    await client.send_message(chat_id, prompt)
    try:
        reply = await client.listen(chat_id=chat_id, user_id=user_id, filters=filters.text, timeout=300)
    except ListenerTimeout:
        await client.send_message(chat_id, "⌛ **Timed out.**")
        return None
    if reply.text.strip().lower() in ("/cancel", "cancel"):
        await reply.reply("✖️ Cancelled.")
        return None
    return reply


@Client.on_callback_query(filters.regex(r"^bc_"))
async def broadcast_callbacks(client: Client, query: CallbackQuery):
    if not is_admin(query.from_user.id):
        return await query.answer("❌ Admin only!", show_alert=True)
    action, bid = query.data[3:].split(":", 1)

    if action == "stop":
        if bid in _active:
            _active[bid]["stop"] = True
            return await query.answer("Stopping…")
        return await query.answer("It isn't running.", show_alert=True)

    b = await db.get_broadcast(bid)
    if not b:
        return await query.answer("This broadcast no longer exists.", show_alert=True)
    chat_id = query.message.chat.id

    if action in ("pin", "sil"):
        field = "pin" if action == "pin" else "silent"
        b[field] = not b.get(field)
        await db.update_broadcast(bid, {field: b[field]})
        await query.answer(f"{'Pin' if field == 'pin' else 'Silent'}: {'on' if b[field] else 'off'}")
    elif action == "clr":
        b["buttons"] = []
        await db.update_broadcast(bid, {"buttons": []})
        await query.answer("Buttons cleared")
    elif action in ("pre", "open"):
        await query.answer()
        await _preview(client, b, chat_id)
        text, markup = _panel(b)
        return await client.send_message(chat_id, text, reply_markup=markup)
    elif action == "del":
        if bid in _active:
            return await query.answer("It's sending now. Stop it first.", show_alert=True)
        await db.delete_broadcast(bid)
        await query.answer("Discarded")
        return await query.message.edit_text("🗑 **Broadcast discarded.**")
    elif action == "uns":
        await db.update_broadcast(bid, {"status": "draft", "send_at": None})
        b.update(status="draft", send_at=None)
        await query.answer("Unscheduled")
    elif action == "btn":
        await query.answer()
        reply = await _ask(client, chat_id, query.from_user.id,
                           "🔘 **Send the buttons**, one row per line, buttons in a row separated by <code>|</code>:\n\n"
                           "<code>Join channel - https://t.me/yourchannel\n"
                           "Website - https://example.com | Support - https://t.me/you</code>\n\n"
                           "Send /cancel to stop.")
        if not reply:
            return
        try:
            b["buttons"] = parse_buttons(reply.text)
        except ValueError as e:
            return await reply.reply(f"❌ {e}\n\nTap 🔘 Set buttons to try again.")
        await db.update_broadcast(bid, {"buttons": b["buttons"]})
        await _preview(client, b, chat_id)
        text, markup = _panel(b)
        return await client.send_message(chat_id, text, reply_markup=markup)
    elif action == "sch":
        await query.answer()
        reply = await _ask(client, chat_id, query.from_user.id,
                           f"⏰ **When should it go out?** (your time: {now_local():%H:%M})\n<blockquote>"
                           "<code>+2h</code> · <code>+30m</code> · <code>18:30</code> · "
                           "<code>tomorrow 9:00</code> · <code>2026-12-25 10:00</code></blockquote>\nSend /cancel to stop.")
        if not reply:
            return
        try:
            when = parse_when(reply.text)
        except ValueError:
            return await reply.reply("❌ **I didn't understand that time.** Tap ⏰ Schedule to try again.")
        if when.timestamp() < time.time() + 30:
            return await reply.reply("❌ **That time has already passed.**")
        b.update(status="scheduled", send_at=when.timestamp())
        await db.update_broadcast(bid, {"status": "scheduled", "send_at": b["send_at"], "admin_chat": chat_id})
        text, markup = _panel(b)
        return await reply.reply(f"✅ **Scheduled for {when:%d %b %Y, %H:%M}.**\n\n" + text, reply_markup=markup)
    elif action == "go":
        if bid in _active:
            return await query.answer("Already sending.", show_alert=True)
        await query.answer("Starting…")
        await db.update_broadcast(bid, {"status": "sending", "admin_chat": chat_id})
        await query.message.edit_text("🚀 **Broadcast starting…**")
        asyncio.create_task(run_broadcast(client, bid))
        return
    else:
        await query.answer()

    text, markup = _panel(b)
    try:
        await query.message.edit_text(text, reply_markup=markup)
    except RPCError:
        pass


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------
async def _send_one(client, b, user_id, markup):
    try:
        sent = await client.copy_message(user_id, b["source_chat"], b["source_msg"], reply_markup=markup,
                                         disable_notification=bool(b.get("silent")))
        if b.get("pin"):
            try:
                await client.pin_chat_message(user_id, sent.id, disable_notification=True, both_sides=True)
            except RPCError:
                pass
        return "ok"
    except FloodWait as e:
        await asyncio.sleep(e.value + 1)
        return await _send_one(client, b, user_id, markup)
    except UserIsBlocked:
        return "blocked"
    except (InputUserDeactivated, PeerIdInvalid):
        return "deleted"
    except RPCError:
        return "failed"


def _progress_text(stats, total, started, title="📢 **Broadcasting…**"):
    done = stats["done"]
    elapsed = time.time() - started
    rate = done / elapsed if elapsed > 0 else 0
    eta = (total - done) / rate if rate > 0 else 0
    return (f"{title}\n<blockquote>{progress_bar(done / total if total else 1)} "
            f"<b>{(done / total * 100) if total else 100:.1f}%</b>\n"
            f"👥 {done}/{total}\n✅ Sent: {stats['ok']}\n🚫 Blocked: {stats['blocked']}\n"
            f"👻 Deleted accounts: {stats['deleted']}\n❌ Failed: {stats['failed']}\n"
            f"⏭ Banned (skipped): {stats['banned']}\n"
            f"🧹 Removed from the user list: {stats.get('removed', 0)}\n"
            f"⏱ {fmt_time(elapsed)} · ⏳ {fmt_time(eta)} left</blockquote>")


async def run_broadcast(client, bid):
    if bid in _active:
        return
    _active[bid] = {"stop": False}
    try:
        async with _lock:
            b = await db.get_broadcast(bid)
            if not b:
                return
            markup = _buttons_markup(b.get("buttons"))
            stats = {k: 0 for k in ("done", "ok", "blocked", "deleted", "failed", "banned", "removed")}
            stats.update(b.get("stats") or {})
            banned = {u["user_id"] for u in await db.get_all_banned_users()}
            total = await db.total_users_count()
            started = time.time() - (b.get("elapsed") or 0)
            stop_markup = InlineKeyboardMarkup([[InlineKeyboardButton("⏹ Stop broadcast", callback_data=f"bc_stop:{bid}")]])
            admin_chat = b.get("admin_chat") or ADMINS
            panel = await client.send_message(admin_chat, _progress_text(stats, total, started), reply_markup=stop_markup)
            last_edit = time.time()

            # Users the bot can't reach are skipped. Resume after the last user
            # handled (removed users would shift a skip() count).
            last_id = b.get("last_id")
            query = {"unreachable": {"$ne": True}}
            if last_id is not None:
                query["_id"] = {"$gt": last_id}
                cursor = db.col.find(query, {"id": 1}).sort("_id", 1)
            else:
                cursor = db.col.find(query, {"id": 1}).sort("_id", 1).skip(stats["done"])
            async for user in cursor:
                if _active[bid]["stop"]:
                    break
                user_id = user.get("id")
                if not user_id:
                    stats["failed"] += 1
                elif user_id in banned:
                    stats["banned"] += 1
                else:
                    result = await _send_one(client, b, int(user_id), markup)
                    stats[result] += 1
                    if result in ("blocked", "deleted"):
                        # Blocked the bot or account gone: off the list, no more broadcasts
                        try:
                            await db.remove_unreachable_user(user_id)
                            stats["removed"] += 1
                        except Exception as e:
                            print(f"[BROADCAST] Could not remove {user_id}: {e!r}")
                    await asyncio.sleep(SEND_DELAY)
                stats["done"] += 1
                last_id = user.get("_id")
                if stats["done"] % SAVE_EVERY == 0:
                    await db.update_broadcast(bid, {"stats": stats, "last_id": last_id,
                                                    "elapsed": time.time() - started})
                if time.time() - last_edit > PROGRESS_EVERY:
                    last_edit = time.time()
                    try:
                        await panel.edit_text(_progress_text(stats, total, started), reply_markup=stop_markup)
                    except RPCError:
                        pass

            stopped = _active[bid]["stop"]
            await db.update_broadcast(bid, {"status": "stopped" if stopped else "done", "stats": stats,
                                            "last_id": last_id, "finished": time.time()})
            title = "⏹ **Broadcast stopped**" if stopped else "✅ **Broadcast complete!**"
            try:
                await panel.edit_text(_progress_text(stats, max(stats["done"], 1) if stopped else total, started, title))
            except RPCError:
                await client.send_message(admin_chat, _progress_text(stats, total, started, title))
    except Exception as e:
        print(f"[BROADCAST {bid}] {e!r}")
        try:
            await db.update_broadcast(bid, {"status": "failed", "error": str(e)[:300]})
        except Exception:
            pass
    finally:
        _active.pop(bid, None)


async def run_due_broadcasts(client):
    """Called every 30 s: start scheduled broadcasts that are due and
    continue broadcasts interrupted by a restart."""
    due = await db.due_broadcasts(time.time())
    interrupted = await db.interrupted_broadcasts()
    for b in due + interrupted:
        if b["_id"] in _active:
            continue
        await db.update_broadcast(b["_id"], {"status": "sending"})
        asyncio.create_task(run_broadcast(client, b["_id"]))
