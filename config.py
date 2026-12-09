import os


def _env_bool(name, default=False):
    """Read a true/false environment variable ("true", "1", "yes", "on" mean True)."""
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


# Bot token @Botfather
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")

# Your API ID from my.telegram.org
API_ID = int(os.environ.get("API_ID", "0") or 0)

# Your API Hash from my.telegram.org
API_HASH = os.environ.get("API_HASH", "")

# Your Owner / Admin Id For Broadcast
ADMINS = int(os.environ.get("ADMINS", "0") or 0)


def is_admin(user_id) -> bool:
    """True when user_id is the bot owner/admin."""
    try:
        return int(user_id) == ADMINS and ADMINS != 0
    except (TypeError, ValueError):
        return False


# Your Mongodb Database Url
# Warning - Give Db uri in deploy server environment variable, don't give in repo.
DB_URI = os.environ.get("DB_URI", "")
DB_NAME = os.environ.get("DB_NAME", "idfinderpro")

# Force Subscription Channel
FORCE_SUB_CHANNEL = os.environ.get("FORCE_SUB_CHANNEL", "idfinderpro")  # Channel username without @
FORCE_SUB_CHANNEL_ID = int(os.environ.get("CHANNEL_ID", "-1002441460670"))

# Log Channel - Set to 0 to disable logging
LOG_CHANNEL_ID = int(os.environ.get("LOG_CHANNEL_ID", "-1003439064088"))

# Show download errors to users (set ERROR_MESSAGE=false to hide them)
ERROR_MESSAGE = _env_bool("ERROR_MESSAGE", True)

# Crypto Pay API Configuration (@CryptoBot / @send)
# Get your API token from https://t.me/CryptoBot?start=pay -> Create App
CRYPTO_PAY_API_TOKEN = os.environ.get("CRYPTO_PAY_API_TOKEN", "")
CRYPTO_PAY_TESTNET = _env_bool("CRYPTO_PAY_TESTNET", False)

# ---------------------------------------------------------------------------
# Large files / splitting
# ---------------------------------------------------------------------------
# Biggest file the bot will download (Telegram's own maximum is 4000 MiB).
MAX_DOWNLOAD_SIZE = int(os.environ.get("MAX_DOWNLOAD_MB", "4000")) * 1024 * 1024
# Free users: files up to this size. Bigger files (up to MAX_DOWNLOAD_SIZE) are Premium only.
FREE_MAX_FILE_SIZE = int(os.environ.get("FREE_MAX_FILE_MB", "2000")) * 1024 * 1024
# Bots can upload at most 2000 MiB per file, so bigger files are sent in parts.
BOT_UPLOAD_LIMIT = 2000 * 1024 * 1024
# Size of each part. Kept a little under the limit for safety.
SPLIT_PART_SIZE = int(os.environ.get("SPLIT_PART_MB", "1990")) * 1024 * 1024

# ---------------------------------------------------------------------------
# Rich UI
# ---------------------------------------------------------------------------
# Premium (custom) emoji in bot messages. Map them with /setemoji (admin).
# Note: Telegram only renders custom emoji sent by bots whose owner bought an
# extra username for the bot on Fragment. Otherwise the normal emoji is shown.
PREMIUM_EMOJI = _env_bool("PREMIUM_EMOJI", True)
# Full-screen message effects (🎉 👍 🔥) on important messages in private chats.
MESSAGE_EFFECTS = _env_bool("MESSAGE_EFFECTS", True)
# Bot reacts to the user's link message (👀 while working, 👍/🎉 when done).
REACTIONS = _env_bool("REACTIONS", True)

# ---------------------------------------------------------------------------
# Self-healing (see utils/watchdog.py)
# ---------------------------------------------------------------------------
# Restart automatically when the bot freezes or loses Telegram.
WATCHDOG = _env_bool("WATCHDOG", True)
# Also refresh the bot every N hours while no download is running (0 = off).
AUTO_RESTART_HOURS = float(os.environ.get("AUTO_RESTART_HOURS", "12") or 0)

# Public links shown in the bot
DEVELOPER_URL = os.environ.get("DEVELOPER_URL", "https://t.me/tataa_sumo")
SUPPORT_HANDLE = os.environ.get("SUPPORT_HANDLE", "@tataa_sumo")

# Public address of this app's web server (for the "Pay with UPI app" button).
# Set WEB_URL, e.g. https://your-app.koyeb.app. Koyeb, Render and Railway
# addresses are picked up automatically. Empty = button hidden (QR still works).
_domain = os.environ.get("KOYEB_PUBLIC_DOMAIN") or os.environ.get("RAILWAY_PUBLIC_DOMAIN")
WEB_URL = (os.environ.get("WEB_URL") or os.environ.get("RENDER_EXTERNAL_URL")
           or (f"https://{_domain}" if _domain else "")).strip().rstrip("/")
if WEB_URL and not WEB_URL.startswith(("http://", "https://")):
    WEB_URL = "https://" + WEB_URL
