"""
/queue: links waiting behind the running download. Free users can queue
QUEUE_FREE links, Premium users QUEUE_PREMIUM; Premium batches also get the
next free download slot first (see utils/downloader.PrioritySlots).
"""
from pyrogram import Client, filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from database.db import db
from utils import downloader
from utils.rich import esc, table


def _where(link):
    chat = link.get("chat")
    if link.get("kind") == "private":
        name = f"c/{str(chat).removeprefix('-100')}"
    elif link.get("kind") == "story":
        name = f"@{chat} story"
    else:
        name = f"@{chat}"
    posts = str(link["start"]) if link["start"] == link["end"] else f"{link['start']}-{link['end']}"
    return name, posts, link["end"] - link["start"] + 1


async def queue_screen(user_id):
    items = await db.queue_list(user_id)
    limit = await downloader.queue_limit(user_id)
    job = downloader.active_job(user_id)
    running = (f"🔄 <b>Running:</b> post {max(job.index, 1)}/{job.link.count} · ✅ {job.ok}"
               if job else "💤 <b>Nothing running</b>")
    text = f"📋 **Your download queue** ({len(items)}/{limit})\n<blockquote>{running}</blockquote>\n"
    rows = []
    if items:
        data = []
        for n, item in enumerate(items, start=1):
            name, posts, count = _where(item["link"])
            data.append((str(n), name[:22], posts, str(count)))
            rows.append([InlineKeyboardButton(f"🗑 Remove #{n} · {name[:20]} {posts}",
                                              callback_data=f"queue_del:{item['_id']}")])
        text += table(("#", "Chat", "Posts", "Files"), data, align="lllr") + "\n"
        text += "▶️ They start one after another, by themselves."
        rows.append([InlineKeyboardButton("🧹 Clear queue", callback_data="queue_clear")])
    else:
        text += ("Send more links while a download is running and they wait here.\n"
                 f"<blockquote>🆓 Free: {downloader.QUEUE_FREE} waiting links\n"
                 f"💎 Premium: {downloader.QUEUE_PREMIUM} waiting links + first in line for a slot</blockquote>")
    rows.append([InlineKeyboardButton("🔄 Refresh", callback_data="queue_view"),
                 InlineKeyboardButton("🏠 Home", callback_data="start")])
    return text, InlineKeyboardMarkup(rows)


@Client.on_message(filters.command(["queue", "q"]) & filters.private)
async def queue_cmd(client: Client, message: Message):
    text, markup = await queue_screen(message.from_user.id)
    await message.reply(text, reply_markup=markup)


@Client.on_callback_query(filters.regex(r"^queue_(view|clear|del:)"))
async def queue_buttons(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    data = query.data
    note = None
    if data == "queue_clear":
        removed = await db.queue_clear(user_id)
        note = f"🧹 Removed {removed} waiting link(s)"
    elif data.startswith("queue_del:"):
        ok = await db.queue_remove(user_id, data.split(":", 1)[1])
        note = "🗑 Removed" if ok else "It already started or was removed"
    text, markup = await queue_screen(user_id)
    try:
        await query.message.edit_text(text, reply_markup=markup)
    except MessageNotModified:
        pass
    await query.answer(note or "")


def queued_text(position, link):
    name, posts, count = _where({"kind": link.kind, "chat": link.chat, "start": link.start, "end": link.end})
    return (f"📋 **Added to your queue** · #{position}\n"
            f"<blockquote>🔗 {esc(name)} · {posts} ({count} post{'s' if count != 1 else ''})\n"
            "▶️ Starts by itself when the current download ends.</blockquote>")
