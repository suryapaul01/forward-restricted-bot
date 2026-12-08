"""
Rich-text helpers: HTML escaping, sizes/times, progress bars, premium (custom)
emoji, message effects and reactions.

Every bot message goes through Bot.send_message / Bot.edit_message_text
(see bot.py), which call apply_premium_emoji() so premium emoji show up
everywhere without touching each message.
"""
import html
import re
import time

from pyrogram import enums
from pyrogram.errors import FloodWait, RPCError

from config import PREMIUM_EMOJI, MESSAGE_EFFECTS, REACTIONS

# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def esc(value) -> str:
    """Escape text for HTML/default parse mode (names, file names, errors)."""
    return html.escape(str(value), quote=False)


def fmt_size(size) -> str:
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} TB"


def fmt_time(seconds) -> str:
    seconds = int(max(0, seconds or 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


def progress_bar(fraction, length=14) -> str:
    fraction = min(max(fraction or 0, 0), 1)
    filled = int(round(length * fraction))
    return "▰" * filled + "▱" * (length - filled)


# ---------------------------------------------------------------------------
# Premium (custom) emoji
# ---------------------------------------------------------------------------
# Map of normal emoji -> custom emoji document id, set by the admin with
# /setemoji and loaded from the database on startup.
_emoji_map = {}
_emoji_re = None

# Parts of a message we must not touch: code, existing tags, links.
_SKIP_RE = re.compile(
    r"(```.*?```|`[^`\n]*`|<pre[^>]*>.*?</pre>|<code[^>]*>.*?</code>"
    r"|<emoji[^>]*>.*?</emoji>|<[^>]+>|\[[^\]]*\]\([^)]*\))",
    re.S,
)


def normalize_emoji(ch: str) -> str:
    return ch.replace("️", "")


def set_emoji_map(mapping: dict):
    """Replace the active premium emoji map ({emoji: custom_emoji_id})."""
    global _emoji_map, _emoji_re
    _emoji_map = {normalize_emoji(k): str(v) for k, v in (mapping or {}).items() if k and v}
    if _emoji_map:
        keys = sorted(_emoji_map, key=len, reverse=True)
        _emoji_re = re.compile("|".join(re.escape(k) + "️?" for k in keys))
    else:
        _emoji_re = None


def get_emoji_map() -> dict:
    return dict(_emoji_map)


def premium_emoji_active() -> bool:
    return PREMIUM_EMOJI and _emoji_re is not None


def _wrap(match):
    found = match.group(0)
    emoji_id = _emoji_map.get(normalize_emoji(found))
    if not emoji_id:
        return found
    return f'<emoji id="{emoji_id}">{found}</emoji>'


def apply_premium_emoji(text, parse_mode=None):
    """Swap normal emoji for the admin's premium emoji (HTML/default mode only)."""
    if not premium_emoji_active() or not text or not isinstance(text, str):
        return text
    if parse_mode not in (None, enums.ParseMode.DEFAULT, enums.ParseMode.HTML):
        return text
    parts = _SKIP_RE.split(text)
    # split() with one capture group: even indexes are normal text,
    # odd indexes are protected segments.
    for i in range(0, len(parts), 2):
        if parts[i]:
            parts[i] = _emoji_re.sub(_wrap, parts[i])
    return "".join(parts)


# ---------------------------------------------------------------------------
# Message effects (full-screen animations, private chats only)
# ---------------------------------------------------------------------------
# Public effect ids used by Telegram; refreshed from the server on startup.
EFFECTS = {
    "🔥": 5104841245755180586,
    "👍": 5107584321108051014,
    "👎": 5104858069142078462,
    "❤️": 5159385139981059251,
    "🎉": 5046509860389126442,
    "💩": 5046589136895476101,
}


async def load_effects(client):
    """Refresh effect ids from Telegram (keeps the defaults if not allowed)."""
    try:
        effects = await client.get_available_effects()
        for effect in effects or []:
            if getattr(effect, "emoji", None) and not getattr(effect, "is_premium", False):
                EFFECTS[effect.emoji] = effect.id
    except Exception as e:
        print(f"[EFFECTS] Using built-in effect ids ({e.__class__.__name__})")


def effect_id(emoji):
    if not MESSAGE_EFFECTS or not emoji:
        return None
    return EFFECTS.get(emoji) or EFFECTS.get(normalize_emoji(emoji))


async def celebrate(client, chat_id, text, effect="🎉", **kwargs):
    """Send a message with a full-screen effect; falls back to a plain message."""
    eid = effect_id(effect)
    if eid:
        try:
            return await client.send_message(chat_id, text, message_effect_id=eid, **kwargs)
        except FloodWait:
            raise
        except RPCError as e:
            print(f"[EFFECTS] Effect not sent ({e.__class__.__name__}), sending plain message")
    return await client.send_message(chat_id, text, **kwargs)


# ---------------------------------------------------------------------------
# Reactions
# ---------------------------------------------------------------------------
async def react(client, message, emoji):
    """React to a user's message (👀 working, 👍 done...). Never raises."""
    if not REACTIONS or message is None:
        return
    try:
        await client.send_reaction(message.chat.id, message.id, emoji=emoji)
    except Exception:
        pass
