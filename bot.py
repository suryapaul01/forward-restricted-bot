import asyncio
import sys

# Fix for Python 3.10+ on Windows/RDP: Create event loop before importing Pyrogram
if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Ensure event loop exists before importing Pyrogram
try:
    loop = asyncio.get_event_loop()
    if loop.is_closed():
        raise RuntimeError("Event loop is closed")
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

import os

from pyrogram import Client, enums
from pyrogram.errors import FloodWait, MessageNotModified, RPCError
from pyrogram.types import BotCommand, BotCommandScopeChat
from config import API_ID, API_HASH, BOT_TOKEN, ADMINS, LOG_CHANNEL_ID
from utils.rich import apply_premium_emoji, set_emoji_map, load_effects, premium_emoji_active


class Bot(Client):

    def __init__(self):
        super().__init__(
            "idfinderpro",
            api_id=API_ID,
            api_hash=API_HASH,
            bot_token=BOT_TOKEN,
            plugins=dict(root="IdFinderPro"),
            workers=100,
            sleep_threshold=10,
            # One transfer slot for every batch / sync that can run at once (+ spare
            # for thumbnails), so parallel downloads never wait for each other.
            max_concurrent_transmissions=int(os.environ.get("MAX_CONCURRENT_JOBS", "5"))
            + int(os.environ.get("MAX_CONCURRENT_SYNCS", "2")) + 3,
            no_updates=False,
            takeout=False,
            parse_mode=enums.ParseMode.DEFAULT,  # Markdown **and** HTML tags
        )

    # ------------------------------------------------------------------
    # Every bot message passes through here: premium emoji are added and
    # link previews are off by default. If Telegram rejects the rich
    # version for any reason, the plain text is sent instead, so a premium
    # emoji can never break a reply.
    # ------------------------------------------------------------------
    async def send_message(self, chat_id, text, *args, **kwargs):
        rich = text
        if not args and kwargs.get("entities") is None:
            kwargs.setdefault("disable_web_page_preview", True)
            rich = apply_premium_emoji(text, kwargs.get("parse_mode"))
        try:
            return await super().send_message(chat_id, rich, *args, **kwargs)
        except (FloodWait, MessageNotModified):
            raise
        except RPCError as e:
            if rich is not text:
                print(f"[EMOJI] Rich message rejected ({e.__class__.__name__}), sent plain")
                return await super().send_message(chat_id, text, *args, **kwargs)
            raise

    async def edit_message_text(self, chat_id, message_id, text, *args, **kwargs):
        rich = text
        if not args and kwargs.get("entities") is None:
            kwargs.setdefault("disable_web_page_preview", True)
            rich = apply_premium_emoji(text, kwargs.get("parse_mode"))
        try:
            return await super().edit_message_text(chat_id, message_id, rich, *args, **kwargs)
        except (FloodWait, MessageNotModified):
            raise
        except RPCError as e:
            if rich is not text:
                print(f"[EMOJI] Rich edit rejected ({e.__class__.__name__}), sent plain")
                return await super().edit_message_text(chat_id, message_id, text, *args, **kwargs)
            raise

    async def start(self):
        await super().start()

        from database.db import db
        from utils.downloader import cleanup_download_root
        from utils.splitter import ffmpeg_path

        cleanup_download_root()
        await db.init_global_settings()
        try:
            migrated = await db.encrypt_old_sessions()
            if migrated:
                print(f'🔐 Encrypted {migrated} old login session(s)')
        except Exception as e:
            print(f'⚠️  Could not encrypt old sessions: {e}')

        # Premium emoji chosen by the admin (/setemoji) + message effects
        set_emoji_map(await db.get_custom_emoji_map())
        await load_effects(self)

        user_commands = [
            BotCommand("start", "🏠 Start the bot"),
            BotCommand("help", "📖 Help guide"),
            BotCommand("login", "🔐 Login with Telegram"),
            BotCommand("logout", "🚪 Logout account"),
            BotCommand("settings", "⚙️ Forward settings"),
            BotCommand("destinations", "📤 Upload channels & topics"),
            BotCommand("sync", "🔁 Auto-sync a channel (Premium)"),
            BotCommand("batch", "📦 Batch download guide"),
            BotCommand("status", "📊 Your plan & usage"),
            BotCommand("premium", "💎 Premium membership"),
            BotCommand("subscription", "⭐ Monthly Stars subscription"),
            BotCommand("redeem", "🎟 Redeem premium code"),
            BotCommand("queue", "📋 Links waiting their turn"),
            BotCommand("refer", "🎁 Invite friends, earn Premium"),
            BotCommand("gift", "💝 Gift Premium days"),
            BotCommand("token", "🎟 Free extra downloads today"),
            BotCommand("cancel", "⏹ Cancel download"),
        ]
        await self.set_bot_commands(user_commands)
        if ADMINS:
            try:
                await self.set_bot_commands(user_commands + [
                    BotCommand("admin", "🛠 Admin panel"),
                    BotCommand("processes", "🔄 Active downloads"),
                    BotCommand("ping", "🏓 Bot health & uptime"),
                    BotCommand("restart", "♻️ Restart the bot"),
                    BotCommand("broadcast", "📢 Broadcast (reply to a message)"),
                    BotCommand("broadcasts", "⏰ Scheduled broadcasts"),
                    BotCommand("backup", "🗄 Database backup now"),
                    BotCommand("refund", "💸 Refund a Stars payment"),
                    BotCommand("generate", "🎟 Generate redeem codes"),
                    BotCommand("premiumlist", "💎 Premium users"),
                    BotCommand("globalconfig", "⚙️ Prices & limits"),
                    BotCommand("rewards", "🎁 Referral & token settings"),
                    BotCommand("forcesub", "📢 Force-subscribe channels"),
                    BotCommand("addupi", "💳 UPI details"),
                    BotCommand("upipending", "🧾 UPI payments to check"),
                    BotCommand("setemoji", "✨ Map premium emoji"),
                    BotCommand("emojis", "✨ List premium emoji"),
                    BotCommand("ban", "🚫 Ban user"),
                    BotCommand("unban", "✅ Unban user"),
                    BotCommand("banlist", "📋 Banned users"),
                    BotCommand("cryptostatus", "💰 Crypto Pay status"),
                    BotCommand("cryptopayments", "💰 Crypto payments"),
                ], scope=BotCommandScopeChat(ADMINS))
            except Exception as e:
                print(f'⚠️  Could not set admin commands: {e}')

        if LOG_CHANNEL_ID != 0:
            try:
                log_chat = await self.get_chat(LOG_CHANNEL_ID)
                print(f'✅ Log channel connected: {log_chat.title}')
            except Exception as e:
                print(f'⚠️  Warning: Could not access log channel {LOG_CHANNEL_ID}: {e}')
                print('   Make sure the bot is added as admin in the log channel')

        # Self-healing: restart on freeze / lost connection / schedule
        from utils import watchdog, scheduler
        from utils.downloader import resume_saved_jobs
        watchdog.start(self)
        scheduler.start(self)                       # reminders, broadcasts, auto-sync
        asyncio.create_task(resume_saved_jobs(self))  # batches interrupted by a restart

        print('=' * 50)
        print('RESTRICTED CONTENT DOWNLOAD BOT STARTED')
        print(f'ffmpeg (playable video parts): {"found" if ffmpeg_path() else "not found - big videos use .001 parts"}')
        print(f'Premium emoji mapped: {"yes" if premium_emoji_active() else "no (use /setemoji)"}')
        try:
            import tgcrypto  # noqa: F401
            print('Fast encryption (TgCrypto): yes')
        except ImportError:
            print('Fast encryption (TgCrypto): NO - downloads will be much slower. Run: pip install TgCrypto')
        print('Made by: Surya (@tataa_sumo)')
        print('Channel: @idfinderpro')
        print('=' * 50)

    async def stop(self, *args):
        await super().stop()
        print('Bot Stopped Bye')


if __name__ == "__main__":
    try:
        print("Initializing bot...")
        bot = Bot()
        print("Starting bot...")
        bot.run()
    except KeyboardInterrupt:
        print("\n[INFO] Bot stopped by user")
    except Exception as e:
        print(f"[ERROR] Bot crashed with error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
