"""/sync: Premium users let the bot watch a channel and copy every new post."""
import time

from pyrogram import Client, filters
from pyrogram.errors import ListenerTimeout
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import is_admin
from database.db import db
from IdFinderPro.destinations import parse_chat_input, _dest_label
from utils import syncer
from utils.downloader import JobAbort
from utils.rich import esc, fmt_time

_pending = {}  # user_id -> source waiting for a destination


async def _menu(user_id):
    syncs = await db.get_syncs(user_id)
    lines = [f"🔁 **Auto-sync** ({len(syncs)}/{syncer.MAX_SYNCS})",
             "<blockquote>I watch a channel or group with your account and copy every new post to "
             f"your channel or to this chat, checking every {syncer.SYNC_INTERVAL // 60} min.</blockquote>"]
    buttons = []
    for i, s in enumerate(syncs, start=1):
        dest = _dest_label(s["dest"]) if s.get("dest") else "📥 this chat"
        state = "▶️ running" if s.get("active") else "⏸ paused"
        ago = f" · checked {fmt_time(time.time() - s['last_run'])} ago" if s.get("last_run") else ""
        lines.append(f"{i}. <b>{esc(s['source'].get('title'))}</b> → {dest}\n"
                     f"    {state} · {s.get('copied', 0)} copied{ago}")
        if not s.get("active") and s.get("paused_reason"):
            lines.append(f"    <i>{esc(s['paused_reason'][:150])}</i>")
        buttons.append([
            InlineKeyboardButton(f"{'⏸ Pause' if s.get('active') else '▶️ Resume'} {i}", callback_data=f"sync_toggle:{s['_id']}"),
            InlineKeyboardButton(f"🗑 Delete {i}", callback_data=f"sync_del:{s['_id']}"),
        ])
    if not syncs:
        lines.append("No syncs yet.")
    if len(syncs) < syncer.MAX_SYNCS:
        buttons.append([InlineKeyboardButton("➕ New auto-sync", callback_data="sync_add")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def _premium_gate(user_id):
    return is_admin(user_id) or await db.is_premium(user_id)


PREMIUM_ONLY = ("💎 **Auto-sync is a Premium feature.**\n\n"
                "> Get Premium and I'll copy every new post from any channel you follow, automatically.")


@Client.on_message(filters.command(["sync", "autosync"]) & filters.private)
async def sync_cmd(client: Client, message: Message):
    user_id = message.from_user.id
    if not await _premium_gate(user_id) and not await db.get_syncs(user_id):
        return await message.reply(PREMIUM_ONLY, reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("💎 Get Premium", callback_data="premium_select_plan")]]))
    text, markup = await _menu(user_id)
    await message.reply(text, reply_markup=markup)


async def _add(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    if not await _premium_gate(user_id):
        return await query.message.edit_text(PREMIUM_ONLY, reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("💎 Get Premium", callback_data="premium_select_plan")]]))
    if not await db.get_session(user_id):
        return await query.message.edit_text("🔐 **Login first.**\n\n> Auto-sync reads the source with your account. Use /login.")
    if len(await db.get_syncs(user_id)) >= syncer.MAX_SYNCS:
        return await query.answer("You reached the auto-sync limit.", show_alert=True)

    await query.message.edit_text(
        "📡 **Which channel or group should I watch?**\n\n"
        "<blockquote>• a link to any post in it\n• <code>@username</code> or <code>-100…</code> ID\n"
        "• or forward me a message from it</blockquote>\n"
        "Your logged-in account must be a member. Send /cancel to stop.")
    try:
        reply = await client.listen(chat_id=user_id, user_id=user_id, filters=filters.private, timeout=300)
    except ListenerTimeout:
        return await client.send_message(user_id, "⌛ **Timed out.** Send /sync to try again.")
    if reply.text and reply.text.strip().lower() in ("/cancel", "cancel"):
        return await reply.reply("✖️ Cancelled.")

    ref, _, _ = parse_chat_input(reply)
    if ref is None:
        return await reply.reply("❌ **I couldn't read a channel from that.** Send /sync to try again.")
    wait = await reply.reply("🔎 Checking with your account…")
    try:
        source, newest = await syncer.resolve_source(client, user_id, ref)
    except JobAbort as e:
        return await wait.edit_text(f"❌ {e}")

    if any(s["source"].get("id") == source["id"] for s in await db.get_syncs(user_id)):
        return await wait.edit_text("ℹ️ **You already sync this chat.** Manage it in /sync.")

    source["newest"] = newest
    _pending[user_id] = source
    dests = await db.get_destinations(user_id)
    rows = [[InlineKeyboardButton(f"📤 {d.get('title', d['id'])}"[:60] + (" · topic" if d.get("topic_id") else ""),
                                  callback_data=f"sync_dest:{i}")] for i, d in enumerate(dests)]
    rows.append([InlineKeyboardButton("📥 This chat", callback_data="sync_dest:pm")])
    rows.append([InlineKeyboardButton("➕ Add a channel first", callback_data="dest_menu")])
    await wait.edit_text(f"✅ **Source:** {esc(source['title'])}\n\nWhere should new posts go?",
                         reply_markup=InlineKeyboardMarkup(rows))


@Client.on_callback_query(filters.regex(r"^sync_"))
async def sync_callbacks(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    data = query.data

    if data == "sync_add":
        await query.answer()
        return await _add(client, query)

    if data.startswith("sync_dest:"):
        source = _pending.pop(user_id, None)
        if not source:
            return await query.answer("That choice expired. Start again with /sync.", show_alert=True)
        choice = data.split(":", 1)[1]
        dest = None
        if choice != "pm":
            dests = await db.get_destinations(user_id)
            index = int(choice)
            if not 0 <= index < len(dests):
                return await query.answer("Destination not found.", show_alert=True)
            dest = dests[index]
        newest = source.pop("newest", 0)
        await db.add_sync({"user_id": user_id, "source": source, "dest": dest, "last_id": newest,
                           "active": True, "created": time.time(), "copied": 0})
        await query.answer("Auto-sync started")
        text, markup = await _menu(user_id)
        where = _dest_label(dest) if dest else "this chat"
        return await query.message.edit_text(
            f"✅ **Auto-sync on!** New posts in <b>{esc(source['title'])}</b> will be copied to {where}.\n\n" + text,
            reply_markup=markup)

    sync_id = data.split(":", 1)[1] if ":" in data else None
    sync = await db.get_sync(sync_id) if sync_id else None
    if sync_id and (not sync or sync["user_id"] != user_id):
        return await query.answer("Sync not found.", show_alert=True)

    if data.startswith("sync_toggle:"):
        if sync.get("active"):
            await db.update_sync(sync_id, {"active": False, "paused_reason": "Paused by you."})
            await query.answer("Paused")
        else:
            if not await _premium_gate(user_id):
                return await query.answer("Auto-sync needs Premium. Renew with /premium.", show_alert=True)
            # Only new posts from now on (don't flood the channel with the backlog)
            await db.update_sync(sync_id, {"active": True, "paused_reason": None, "skip_to_newest": True})
            await query.answer("Resumed")
    elif data.startswith("sync_del:"):
        await db.delete_sync(sync_id)
        await query.answer("Deleted")
    else:
        await query.answer()
    text, markup = await _menu(user_id)
    await query.message.edit_text(text, reply_markup=markup)
