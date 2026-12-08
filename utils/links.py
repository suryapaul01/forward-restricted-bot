"""Parse Telegram post links (single posts, ranges, topics, private/bot chats)."""
import re
from dataclasses import dataclass
from typing import Optional, Union

_LINK_RE = re.compile(r"(?:https?://)?(?:www\.)?(?:t|telegram)\.(?:me|dog)/([^\n]+)", re.I)
_INVITE_RE = re.compile(r"(?:https?://)?(?:www\.)?(?:t|telegram)\.(?:me|dog)/(?:\+|joinchat/)[\w-]+", re.I)
_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,}$")


@dataclass
class PostLink:
    kind: str                 # "private" (t.me/c/...), "bot" (t.me/b/...), "story" (t.me/user/s/...), "public"
    chat: Union[int, str]     # -100... id for private, username otherwise
    start: int
    end: int
    comment_of: Optional[int] = None  # t.me/channel/POST?comment=ID -> message ID in the discussion group

    @property
    def count(self) -> int:
        return self.end - self.start + 1


class LinkError(ValueError):
    """The text looks like a Telegram link but can't be used."""


def find_invite_link(text: str) -> Optional[str]:
    match = _INVITE_RE.search(text or "")
    return match.group(0) if match else None


def parse_post_link(text: str) -> Optional[PostLink]:
    """Return a PostLink, None if the text has no Telegram link,
    or raise LinkError if the link is malformed."""
    match = _LINK_RE.search(text or "")
    if not match:
        return None

    rest = match.group(1).strip()
    comment = re.search(r"[?&]comment=(\d+)(?:-(\d+))?", rest)
    rest = re.split(r"[?#]", rest, 1)[0]           # drop ?single, ?thread=..., #...
    parts = [p.strip() for p in rest.split("/") if p.strip()]
    if parts and parts[0].lower() == "s":           # t.me/s/username/123 (web preview)
        parts = parts[1:]
    if len(parts) < 2:
        raise LinkError("This link doesn't point to a post. Send a link like `https://t.me/channel/123`.")

    # Last segment is the message id or a range: "123" or "100-150" or "100 - 150"
    last = parts[-1].replace(" ", "")
    range_match = re.match(r"(\d+)(?:-(\d+))?", last)
    if not range_match:
        raise LinkError("I couldn't find a message number at the end of this link.")
    start = int(range_match.group(1))
    end = int(range_match.group(2) or start)
    if end < start:
        start, end = end, start
    if start <= 0:
        raise LinkError("Message numbers start at 1.")

    comment_of = None
    if comment:
        # A comment under a channel post lives in the channel's discussion group
        comment_of = start
        start = int(comment.group(1))
        end = int(comment.group(2) or start)
        if end < start:
            start, end = end, start

    first = parts[0].lower()
    if len(parts) >= 3 and parts[1].lower() == "s":  # t.me/username/s/123 (story)
        if not _USERNAME_RE.match(parts[0]):
            raise LinkError("Story links look like `https://t.me/username/s/123`.")
        return PostLink("story", parts[0], start, end)
    if first == "c":
        if len(parts) < 3 or not parts[1].isdigit():
            raise LinkError("Private links look like `https://t.me/c/1234567890/123`.")
        return PostLink("private", int("-100" + parts[1]), start, end, comment_of)
    if first == "b":
        if len(parts) < 3:
            raise LinkError("Bot links look like `https://t.me/b/botusername/123`.")
        return PostLink("bot", parts[1], start, end)

    username = parts[0]
    if not _USERNAME_RE.match(username):
        raise LinkError("That doesn't look like a valid channel username.")
    return PostLink("public", username, start, end, comment_of)
