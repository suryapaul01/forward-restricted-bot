"""
Premium (custom) emoji for every bot message.

How it works: send the bot a message with your premium emoji (you have
Telegram Premium, so you can), reply to it with /setemoji. Each premium emoji
is mapped to the normal emoji it stands for (e.g. your animated ✅ replaces
every ✅ the bot sends). The mapping is stored in MongoDB and applied to all
messages in Bot.send_message / Bot.edit_message_text.
"""
from pyrogram import Client, filters, enums
from pyrogram.types import Message

from config import ADMINS
from database.db import db
from utils.rich import set_emoji_map, get_emoji_map, normalize_emoji, esc


def _utf16_slice(text: str, offset: int, length: int) -> str:
    """Telegram entity offsets count UTF-16 code units."""
    raw = text.encode("utf-16-le")
    return raw[offset * 2:(offset + length) * 2].decode("utf-16-le")


def _custom_emojis(message: Message):
    """(normal_emoji, custom_emoji_id) pairs found in a message."""
    text = message.text or message.caption or ""
    entities = message.entities or message.caption_entities or []
    found = []
    for entity in entities:
        if entity.type == enums.MessageEntityType.CUSTOM_EMOJI and entity.custom_emoji_id:
            fallback = _utf16_slice(text, entity.offset, entity.length)
            if fallback:
                found.append((normalize_emoji(fallback), str(entity.custom_emoji_id)))
    return found


@Client.on_message(filters.command(["setemoji"]) & filters.private & filters.user(ADMINS))
async def set_emoji(client: Client, message: Message):
    source = message.reply_to_message or message
    pairs = _custom_emojis(source)
    if not pairs:
        return await message.reply(
            "✨ **Map premium emoji**\n\n"
            "1. Send me a message containing your premium emoji\n"
            "   (e.g. animated ✅ ❌ 📥 📤 💎 🔥 ⚡ 📦 🎉)\n"
            "2. Reply to it with /setemoji\n\n"
            "> Each premium emoji replaces the normal emoji it's based on, in every bot message.\n\n"
            "⚠️ Telegram only shows custom emoji from bots whose owner bought an extra "
            "username for the bot on Fragment. Otherwise users simply see the normal emoji — "
            "nothing breaks."
        )

    mapping = await db.get_custom_emoji_map()
    for emoji, emoji_id in pairs:
        mapping[emoji] = emoji_id
    await db.set_custom_emoji_map(mapping)
    set_emoji_map(mapping)

    lines = "\n".join(f"{emoji} → <code>{emoji_id}</code>" for emoji, emoji_id in pairs)
    await message.reply(
        f"✅ **Mapped {len(pairs)} premium emoji** ({len(mapping)} total)\n"
        f"<blockquote expandable>{lines}</blockquote>\n"
        "This message itself should now use them. See all with /emojis."
    )


@Client.on_message(filters.command(["emojis"]) & filters.private & filters.user(ADMINS))
async def list_emojis(client: Client, message: Message):
    mapping = get_emoji_map()
    if not mapping:
        return await message.reply("✨ **No premium emoji mapped yet.** Use /setemoji (reply to a message with premium emoji).")
    preview = " ".join(f'<emoji id="{eid}">{emoji}</emoji>' for emoji, eid in mapping.items())
    lines = "\n".join(f"{emoji} → <code>{eid}</code>" for emoji, eid in mapping.items())
    await message.reply(
        f"✨ **Premium emoji ({len(mapping)})**\n\n{preview}\n"
        f"<blockquote expandable>{lines}</blockquote>\n"
        "Built-in set: <code>assets/premium_emojis.json</code> · your /setemoji choices win.\n"
        "Remove one: <code>/delemoji ✅</code> · Remove all: <code>/delemoji all</code>"
    )


@Client.on_message(filters.command(["delemoji"]) & filters.private & filters.user(ADMINS))
async def delete_emoji(client: Client, message: Message):
    if len(message.command) < 2:
        return await message.reply("Usage: <code>/delemoji ✅</code> or <code>/delemoji all</code>")
    mapping = await db.get_custom_emoji_map()
    arg = message.text.split(maxsplit=1)[1].strip()
    if arg.lower() == "all":
        mapping = {}
        removed = "all"
    else:
        removed = []
        for ch in {normalize_emoji(arg)} | {normalize_emoji(c) for c in arg.split()}:
            if mapping.pop(ch, None):
                removed.append(ch)
        removed = " ".join(removed) or "nothing"
    await db.set_custom_emoji_map(mapping)
    set_emoji_map(mapping)
    await message.reply(f"🗑 Removed: {esc(removed)}\n\n> Built-in emoji from <code>assets/premium_emojis.json</code> stay on. "
                        "Edit that file to change them.")
