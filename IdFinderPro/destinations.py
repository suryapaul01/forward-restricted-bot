"""
Upload destinations: every downloaded file is also posted to the user's
channels / groups. Forum groups can use a specific topic.

Free users get 1 destination, Premium users get several (MAX_DESTINATIONS_*).
Opened from /settings → 📤 Upload Destination, or with /destinations.
"""
import os
import re

from pyrogram import Client, enums, filters
from pyrogram.errors import ListenerTimeout, RPCError, UserNotParticipant
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import is_admin
from database.db import db
from utils.rich import esc

MAX_DESTINATIONS_FREE = int(os.environ.get("MAX_DESTINATIONS_FREE", "1"))
MAX_DESTINATIONS_PREMIUM = int(os.environ.get("MAX_DESTINATIONS_PREMIUM", "5"))

_pending_topic = {}  # user_id -> chat info waiting for a topic choice

_LINK_RE = re.compile(r"(?:https?://)?(?:www\.)?(?:t|telegram)\.(?:me|dog)/(c/)?([\w\d_]+)((?:/\d+)*)", re.I)


async def max_destinations(user_id):
    if is_admin(user_id):
        return max(MAX_DESTINATIONS_PREMIUM, 10)
    return MAX_DESTINATIONS_PREMIUM if await db.is_premium(user_id) else MAX_DESTINATIONS_FREE


def _forwarded_chat(message):
    origin = getattr(message, "forward_origin", None)
    return getattr(origin, "chat", None) or getattr(origin, "sender_chat", None)


def parse_chat_input(message: Message):
    """(chat reference, topic id or None, numbers after the chat in a link)."""
    chat = _forwarded_chat(message)
    if chat:
        return chat.id, None, []
    text = (message.text or "").strip()
    match = _LINK_RE.search(text)
    if match:
        private, name, tail = match.groups()
        numbers = [int(n) for n in tail.split("/") if n]
        ref = int("-100" + name) if private and name.isdigit() else name
        return ref, None, numbers
    if re.fullmatch(r"-?\d{5,}", text):
        return int(text), None, []
    if re.fullmatch(r"@?[A-Za-z][\w]{3,}", text):
        return text.lstrip("@"), None, []
    return None, None, []


def _dest_label(dest):
    label = esc(dest.get("title") or str(dest["id"]))
    if dest.get("topic_id"):
        label += f" · 🧵 {esc(dest.get('topic_title') or ('Topic #' + str(dest['topic_id'])))}"
    return label


async def menu(user_id):
    dests = await db.get_destinations(user_id)
    limit = await max_destinations(user_id)
    lines = [f"📤 **Upload destinations** ({len(dests)}/{limit})",
             "<blockquote>Every file you download is also posted to these channels / groups. "
             "Forum groups can use a specific topic.</blockquote>"]
    buttons = []
    if dests:
        for i, d in enumerate(dests, start=1):
            lines.append(f"{i}. {_dest_label(d)}\n    <code>{d['id']}</code>")
            buttons.append([InlineKeyboardButton(f"🗑 Remove {i}. {d.get('title', d['id'])}"[:60],
                                                 callback_data=f"dest_del:{i - 1}")])
    else:
        lines.append("❌ No destination yet: files only come to this chat.")
    row = []
    if len(dests) < limit:
        row.append(InlineKeyboardButton("➕ Add destination", callback_data="dest_add"))
    elif not is_admin(user_id) and not await db.is_premium(user_id):
        row.append(InlineKeyboardButton("💎 More with Premium", callback_data="premium_info"))
    if dests:
        row.append(InlineKeyboardButton("🧪 Send test", callback_data="dest_test"))
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton("« Back to settings", callback_data="back_to_settings")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


@Client.on_message(filters.command(["destinations", "channels"]) & filters.private)
async def destinations_cmd(client: Client, message: Message):
    text, markup = await menu(message.from_user.id)
    await message.reply(text, reply_markup=markup)


ADD_HELP = (
    "➕ **Add an upload destination**\n\n"
    "1️⃣ Add me to your channel or group as **admin** (channels: allow <i>Post Messages</i>).\n"
    "2️⃣ Then send me one of these:\n"
    "<blockquote>• a message forwarded from the channel\n"
    "• <code>@username</code> or the ID <code>-100…</code>\n"
    "• a link to any post in it, e.g. <code>https://t.me/c/123456/10</code>\n"
    "• for a forum topic: the topic link (open topic → ⋮ → Copy link)</blockquote>\n"
    "Send /cancel to stop."
)


async def _resolve(client: Client, user_id, ref, numbers):
    """Validate a destination. Returns (dest dict, error text, chat)."""
    try:
        chat = await client.get_chat(ref)
    except RPCError:
        return None, ("❌ **I can't find that chat.**\n\n> Add me to it first (as admin for channels). "
                      "For private chats use the ID, a post link or a forwarded message."), None

    if chat.type not in (enums.ChatType.CHANNEL, enums.ChatType.SUPERGROUP,
                         enums.ChatType.GROUP, enums.ChatType.FORUM):
        return None, "❌ **Only channels and groups can be destinations.**", None

    # The bot must be able to post there
    try:
        me = await client.get_chat_member(chat.id, "me")
    except UserNotParticipant:
        return None, f"❌ **I'm not in {esc(chat.title)}.** Add me first, then try again.", None
    except RPCError as e:
        return None, f"❌ **I can't check my rights in {esc(chat.title)}:** <code>{esc(e)}</code>", None
    if chat.type == enums.ChatType.CHANNEL:
        privileges = getattr(me, "privileges", None)
        if me.status not in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER) or \
                (privileges and not privileges.can_post_messages):
            return None, (f"❌ **I need to be an admin with “Post Messages” in {esc(chat.title)}.**\n\n"
                          "> Channel → Admins → add me → allow Post Messages."), None
    elif me.status in (enums.ChatMemberStatus.BANNED, enums.ChatMemberStatus.LEFT,
                       enums.ChatMemberStatus.RESTRICTED):
        return None, f"❌ **I can't send messages in {esc(chat.title)}.** Make me admin or remove my restrictions.", None

    # The user must belong to it (so nobody can post into someone else's channel)
    if not is_admin(user_id):
        try:
            member = await client.get_chat_member(chat.id, user_id)
            allowed = member.status in (enums.ChatMemberStatus.OWNER, enums.ChatMemberStatus.ADMINISTRATOR) \
                if chat.type == enums.ChatType.CHANNEL else \
                member.status not in (enums.ChatMemberStatus.BANNED, enums.ChatMemberStatus.LEFT)
        except RPCError:
            allowed = False
        if not allowed:
            return None, (f"❌ **You must be an admin of {esc(chat.title)}** to post there through me."
                          if chat.type == enums.ChatType.CHANNEL else
                          f"❌ **You must be a member of {esc(chat.title)}.**"), None

    dest = {"id": chat.id, "title": chat.title or str(chat.id), "topic_id": None}
    if chat.type == enums.ChatType.FORUM and numbers:
        # Topic link t.me/c/ID/TOPIC or a message inside it t.me/c/ID/TOPIC/MSG
        dest["topic_id"] = numbers[0]
        dest["topic_title"] = await _topic_title(client, chat.id, numbers[0])
    return dest, None, chat


async def _topic_title(client, chat_id, topic_id):
    if topic_id in (None, 1):
        return "General"
    try:
        topic = await client.get_forum_topics_by_id(chat_id, topic_id)
        topic = topic[0] if isinstance(topic, list) else topic
        return getattr(topic, "title", None) or f"Topic #{topic_id}"
    except Exception:
        return f"Topic #{topic_id}"


async def _save(user_id, dest):
    dests = await db.get_destinations(user_id)
    if any(d["id"] == dest["id"] and d.get("topic_id") == dest.get("topic_id") for d in dests):
        return False
    dests.append(dest)
    await db.set_destinations(user_id, dests)
    return True


async def _topic_buttons(client, chat_id):
    rows = [[InlineKeyboardButton("💬 General (no topic)", callback_data="dest_topic:0")]]
    try:
        async for topic in client.get_forum_topics(chat_id, limit=20):
            if getattr(topic, "id", None) in (None, 1):
                continue
            rows.append([InlineKeyboardButton(f"🧵 {topic.title}"[:60], callback_data=f"dest_topic:{topic.id}")])
    except Exception:
        pass  # bots can't always list topics: the user can send the topic link instead
    rows.append([InlineKeyboardButton("✖️ Cancel", callback_data="dest_menu")])
    return InlineKeyboardMarkup(rows)


async def _ask_destination(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    await query.message.edit_text(ADD_HELP)
    try:
        reply = await client.listen(chat_id=user_id, user_id=user_id, filters=filters.private, timeout=300)
    except ListenerTimeout:
        return await client.send_message(user_id, "⌛ **Timed out.** Open /destinations to try again.")
    if reply.text and reply.text.strip().lower() in ("/cancel", "cancel"):
        text, markup = await menu(user_id)
        return await reply.reply(text, reply_markup=markup)

    ref, _, numbers = parse_chat_input(reply)
    if ref is None:
        return await reply.reply("❌ **I couldn't read a channel from that.**\n\n" + ADD_HELP.split("\n\n", 1)[1],
                                 reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔁 Try again", callback_data="dest_add")]]))

    wait = await reply.reply("🔎 Checking…")
    dest, error, chat = await _resolve(client, user_id, ref, numbers)
    if error:
        return await wait.edit_text(error, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔁 Try again", callback_data="dest_add")],
            [InlineKeyboardButton("« Back", callback_data="dest_menu")]]))

    # Forum group without a topic in the link: ask which topic
    if chat.type == enums.ChatType.FORUM and not dest.get("topic_id"):
        _pending_topic[user_id] = dest
        return await wait.edit_text(
            f"🧵 **{esc(chat.title)} has topics.** Where should files go?\n\n"
            "> Tap a topic, or send me the topic link (open topic → ⋮ → Copy link).",
            reply_markup=await _topic_buttons(client, chat.id))

    if len(await db.get_destinations(user_id)) >= await max_destinations(user_id):
        return await wait.edit_text("🚫 **Destination limit reached.** Remove one first, or get more with /premium.")
    added = await _save(user_id, dest)
    text, markup = await menu(user_id)
    await wait.edit_text(("✅ **Added:** " if added else "ℹ️ **Already added:** ") + _dest_label(dest) + "\n\n" + text,
                         reply_markup=markup)


@Client.on_callback_query(filters.regex(r"^dest_"))
async def dest_callbacks(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    data = query.data

    if data == "dest_menu":
        _pending_topic.pop(user_id, None)
        await query.answer()
        text, markup = await menu(user_id)
        return await query.message.edit_text(text, reply_markup=markup)

    if data == "dest_add":
        if len(await db.get_destinations(user_id)) >= await max_destinations(user_id):
            return await query.answer("Destination limit reached. Premium users can add more.", show_alert=True)
        await query.answer()
        return await _ask_destination(client, query)

    if data.startswith("dest_del:"):
        index = int(data.split(":")[1])
        dests = await db.get_destinations(user_id)
        if 0 <= index < len(dests):
            removed = dests.pop(index)
            await db.set_destinations(user_id, dests)
            await query.answer(f"Removed {removed.get('title', '')}"[:60])
        else:
            await query.answer()
        text, markup = await menu(user_id)
        return await query.message.edit_text(text, reply_markup=markup)

    if data.startswith("dest_topic:"):
        dest = _pending_topic.pop(user_id, None)
        if not dest:
            return await query.answer("That choice expired, add the destination again.", show_alert=True)
        topic_id = int(data.split(":")[1]) or None
        dest["topic_id"] = topic_id
        if topic_id:
            dest["topic_title"] = await _topic_title(client, dest["id"], topic_id)
        await _save(user_id, dest)
        await query.answer("Saved")
        text, markup = await menu(user_id)
        return await query.message.edit_text("✅ **Added:** " + _dest_label(dest) + "\n\n" + text, reply_markup=markup)

    if data == "dest_test":
        await query.answer("Sending test messages…")
        results = []
        for d in await db.get_destinations(user_id):
            extra = {"message_thread_id": d["topic_id"]} if d.get("topic_id") else {}
            try:
                await client.send_message(d["id"], "✅ **Test message:** files from the bot will be posted here.", **extra)
                results.append(f"✅ {_dest_label(d)}")
            except RPCError as e:
                results.append(f"❌ {_dest_label(d)}\n    <code>{esc(e)}</code>")
        text, markup = await menu(user_id)
        return await query.message.edit_text("🧪 **Test results**\n<blockquote>" + "\n".join(results) +
                                             "</blockquote>\n\n" + text, reply_markup=markup)


# A topic link sent while choosing a topic (runs before the download-link handler)
@Client.on_message(filters.private & filters.text & filters.regex(r"t\.me/"), group=-1)
async def topic_link_input(client: Client, message: Message):
    user_id = message.from_user.id
    dest = _pending_topic.get(user_id)
    if not dest:
        return
    ref, _, numbers = parse_chat_input(message)
    if not numbers:
        return await message.reply("❌ That isn't a topic link. Open the topic → ⋮ → Copy link, and send it.")
    _pending_topic.pop(user_id, None)
    dest["topic_id"] = numbers[0]
    dest["topic_title"] = await _topic_title(client, dest["id"], numbers[0])
    await _save(user_id, dest)
    text, markup = await menu(user_id)
    await message.reply("✅ **Added:** " + _dest_label(dest) + "\n\n" + text, reply_markup=markup)
    message.stop_propagation()
