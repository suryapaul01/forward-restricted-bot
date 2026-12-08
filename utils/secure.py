"""
Encryption for users' login sessions stored in MongoDB (AES-256-GCM).

A leaked database alone no longer gives access to anyone's Telegram account:
the key is not in the database. It comes from SESSION_SECRET, or, when that
isn't set, from API_HASH + the bot's id (the part of BOT_TOKEN before ":",
which stays the same if you revoke the token).

Changing SESSION_SECRET (or API_HASH) makes old sessions unreadable: those
users simply have to /login again.

Old plain-text sessions keep working and are encrypted on startup.
"""
import base64
import hashlib
import os

from config import API_HASH, BOT_TOKEN

PREFIX = "enc1:"

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    AVAILABLE = True
except ImportError:  # old deploy without the new requirement
    AVAILABLE = False
    InvalidTag = ValueError
    print("⚠️  [SESSIONS] 'cryptography' is not installed: login sessions are stored WITHOUT encryption. "
          "Run: pip install -r requirements.txt")


def _key() -> bytes:
    secret = os.environ.get("SESSION_SECRET") or f"{API_HASH}:{BOT_TOKEN.split(':', 1)[0]}"
    return hashlib.sha256(f"idfinderpro-session:{secret}".encode()).digest()


def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(session):
    """Session string -> 'enc1:...' (unchanged if empty, already encrypted or no library)."""
    if not session or is_encrypted(session) or not AVAILABLE:
        return session
    nonce = os.urandom(12)
    data = AESGCM(_key()).encrypt(nonce, session.encode(), b"session")
    return PREFIX + base64.urlsafe_b64encode(nonce + data).decode()


def decrypt(value):
    """'enc1:...' -> session string. Plain (old) sessions are returned as they
    are. None if it can't be decrypted (key changed): the user must /login."""
    if not value or not is_encrypted(value):
        return value
    if not AVAILABLE:
        return None
    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX):].encode())
        return AESGCM(_key()).decrypt(raw[:12], raw[12:], b"session").decode()
    except (InvalidTag, ValueError):
        return None
