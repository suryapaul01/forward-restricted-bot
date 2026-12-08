import asyncio
import io
import re
import urllib.parse
from datetime import datetime, timedelta

from pyrogram import Client, filters, enums
from pyrogram.errors import (
    InviteHashExpired, InviteHashInvalid, UserAlreadyParticipant, UserNotParticipant,
    FloodWait, MessageNotModified,
)
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Message, CallbackQuery

from config import (
    API_ID, API_HASH, FORCE_SUB_CHANNEL, FORCE_SUB_CHANNEL_ID, DEVELOPER_URL, is_admin,
)
from database.db import db
from IdFinderPro.strings import HELP_TXT, DOWNLOAD_HELP, PREMIUM_HELP, COMMANDS_HELP
from utils.links import parse_post_link, find_invite_link, LinkError
from utils.rich import esc, celebrate, fmt_time, table
from utils import downloader

PLAN_DAYS = {"1day": 1, "7day": 7, "30day": 30}


# ---------------------------------------------------------------------------
# Force subscription
# ---------------------------------------------------------------------------
_LEFT = (enums.ChatMemberStatus.LEFT, enums.ChatMemberStatus.BANNED)


async def _is_member(client, chat_id, user_id):
    try:
        member = await client.get_chat_member(chat_id, user_id)
        return member.status not in _LEFT
    except UserNotParticipant:
        return False


async def check_force_sub(client: Client, user_id: int):
    """True if the user joined every force-subscribe channel."""
    if is_admin(user_id):
        return True
    channels = await db.get_force_sub_channels()
    if not channels:
        try:
            return await _is_member(client, FORCE_SUB_CHANNEL_ID, user_id)
        except Exception:
            return True  # bot can't check (not admin there) -> don't block users
    for channel in channels:
        try:
            if not await _is_member(client, channel['id'], user_id):
                return False
        except Exception as e:
            print(f"Force sub check error for channel {channel['id']}: {e}")
    return True


_invite_cache = {}


async def force_sub_buttons(client):
    """One Join button per required channel (username or bot-made invite link)."""
    rows = []
    channels = await db.get_force_sub_channels()
    if not channels:
        rows.append([InlineKeyboardButton("📢 Join Channel", url=f"https://t.me/{FORCE_SUB_CHANNEL}")])
    for n, channel in enumerate(channels, start=1):
        url = f"https://t.me/{channel['username']}" if channel.get('username') else _invite_cache.get(channel['id'])
        if not url:
            try:
                url = await client.export_chat_invite_link(channel['id'])
                _invite_cache[channel['id']] = url
            except Exception:
                continue
        rows.append([InlineKeyboardButton(f"📢 Join Channel {n}", url=url)])
    rows.append([InlineKeyboardButton("✅ I've Joined", callback_data="check_joined")])
    return InlineKeyboardMarkup(rows)


# ---------------------------------------------------------------------------
# Caption / filename helpers (also used by utils/downloader.py)
# ---------------------------------------------------------------------------
def apply_custom_caption(template, original_caption, filename, index_count):
    """Apply custom caption template with variables"""
    if not template:
        return original_caption
    caption = template
    caption = caption.replace("{caption}", original_caption or "")
    caption = caption.replace("{filename}", filename or "")
    caption = caption.replace("{IndexCount}", str(index_count))
    return caption


def add_suffix_to_filename(filename, suffix):
    """Add suffix to filename before extension with space"""
    if not suffix or not filename:
        return filename
    if "." in filename:
        name, ext = filename.rsplit(".", 1)
        return f"{name} {suffix}.{ext}"
    return f"{filename} {suffix}"


# Characters that count as word boundaries for replace-words: whitespace,
# punctuation, symbols, arrows, shapes and emoji.
_SEPARATORS = (
    r"[\s,.;:!?'\"`~@#$%^&*()\[\]{}|/\\+=•·‣°÷×±¶§©®™†‡…¤¦¨¯¸ºª–—―‚„“”‘’‹›«»"
    r"≠≈≡≤≥∞∈∉∋∑∏√∂∆∇∫∴∵⊕⊗⊂⊃⊆⊇€£¥₩₽₹→←↑↓⇒⇐⇑⇓⇔★☆◆◇■□▲△▼▽"
    "\U0001F300-\U0001F9FF☀-⛿✀-➿︀-️"
    r"\-_]"
)


def apply_word_replacements(text, replacement_pattern):
    """
    Apply word replacements. Pattern: "find1:change1|find2:change2|find3"
    (a rule without ":" removes the word). Matches whole words separated by
    spaces, punctuation, symbols or emoji; case-insensitive.
    """
    if not replacement_pattern or not text:
        return text
    result = text
    for rule in replacement_pattern.split('|'):
        rule = rule.strip()
        if not rule:
            continue
        if ':' in rule:
            find, replace = rule.split(':', 1)
            find, replace = find.strip(), replace.strip()
        else:
            find, replace = rule, ''
        if not find:
            continue
        pattern = r'(?:^|(?<=' + _SEPARATORS + r'))' + re.escape(find) + r'(?=' + _SEPARATORS + r'|$)'
        result = re.sub(pattern, lambda _m: replace, result, flags=re.IGNORECASE)
    return result


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------
async def _plan_info(user_id):
    is_premium_user = await db.is_premium(user_id)
    used = await db.get_download_count(user_id)
    limit = await db.get_daily_limit(user_id)
    logged_in = await db.get_session(user_id) is not None
    limit_text = "∞" if is_premium_user and limit >= 999999 else str(limit)
    return is_premium_user, used, limit_text, logged_in


def _premium_left(user):
    expiry = (user or {}).get('premium_expiry')
    if not expiry:
        return "lifetime"
    left = expiry - datetime.now().timestamp()
    return f"{int(left // 86400)}d {int(left % 86400 // 3600)}h left" if left > 86400 else f"{fmt_time(left)} left"


async def start_screen(user):
    is_premium_user, used, limit_text, logged_in = await _plan_info(user.id)
    record = await db.get_user(user.id) or {}
    if is_premium_user:
        plan = f"💎 <b>Premium</b> · {_premium_left(record)}"
    else:
        plan = "🆓 <b>Free</b> · upgrade anytime with /premium"
    text = (
        f"👋 **Hey {esc(user.first_name or 'there')}, welcome!**\n"
        "<blockquote>⚡ I save posts, files and stories from any Telegram channel, group or bot, "
        "even when forwarding and saving are restricted.</blockquote>\n"
        "🆔 **Your account**\n"
        "<blockquote>"
        f"{plan}\n"
        f"📥 Today: <b>{used}</b> / {limit_text} downloads\n"
        + ("✅ Login: <b>connected</b>" if logged_in else "❌ Login: <b>not connected</b> · /login for private chats")
        + "</blockquote>\n"
        "🚀 **Send me a link**\n"
        "<blockquote expandable>"
        "📝 Post: <code>t.me/channel/123</code>\n"
        "📦 Batch: <code>t.me/channel/100-150</code>\n"
        "🔒 Private: <code>t.me/c/1234567890/55</code>\n"
        "📖 Story: <code>t.me/username/s/7</code>\n"
        "💬 Comment: <code>t.me/channel/123?comment=4</code>\n"
        "📋 Send more while one runs: they wait in /queue"
        "</blockquote>"
    )
    rows = [
        [InlineKeyboardButton("💎 Premium", callback_data="premium_info"),
         InlineKeyboardButton("📊 My status", callback_data="my_status")],
        [InlineKeyboardButton("⚙️ Settings", callback_data="open_settings"),
         InlineKeyboardButton("📖 Help", callback_data="help")],
        [InlineKeyboardButton("🎁 Invite & earn", callback_data="rw_refer")],
    ]
    if not is_premium_user:
        from IdFinderPro.rewards import token_available
        if await token_available():
            rows[-1].append(InlineKeyboardButton("🎟 Free downloads", callback_data="rw_token"))
    rows.append([InlineKeyboardButton("📢 Channel", url=f"https://t.me/{FORCE_SUB_CHANNEL}"),
                 InlineKeyboardButton("👨‍💻 Developer", url=DEVELOPER_URL)])
    return text, InlineKeyboardMarkup(rows)


async def status_screen(user_id):
    is_premium_user, used, limit_text, logged_in = await _plan_info(user_id)
    record = await db.get_user(user_id) or {}
    reset_in = (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                + timedelta(days=1) - datetime.now()).total_seconds()
    referrals = int(record.get('referrals') or 0)
    queued = await db.queue_count(user_id)
    rows = [("Plan", "Premium" if is_premium_user else "Free")]
    if is_premium_user:
        expiry = record.get('premium_expiry')
        rows.append(("Ends", f"{datetime.fromtimestamp(expiry):%d %b %Y}" if expiry else "Never"))
    rows += [
        ("Today", f"{used} / {limit_text}"),
        ("Resets in", fmt_time(reset_in)),
        ("Login", "Connected" if logged_in else "No"),
        ("Queue", str(queued)),
        ("Invites", str(referrals)),
    ]
    job = downloader.active_job(user_id)
    running = (f"🔄 <b>Running:</b> post {max(job.index, 1)}/{job.link.count} · ✅ {job.ok} done"
               if job else "💤 <b>No download running</b>")
    text = ("📊 **Your status**\n"
            + table(("", ""), rows)
            + f"\n<blockquote>{running}</blockquote>")
    buttons = [
        [InlineKeyboardButton("💎 Premium", callback_data="premium_info"),
         InlineKeyboardButton("📋 Queue", callback_data="queue_view")],
        [InlineKeyboardButton("🔄 Refresh", callback_data="my_status"),
         InlineKeyboardButton("🏠 Home", callback_data="start")],
    ]
    return text, InlineKeyboardMarkup(buttons)


async def premium_screen(user_id):
    """Premium page: free vs Premium table, your plan, upgrade buttons."""
    is_premium_user, used, limit_text, _ = await _plan_info(user_id)
    free_limit = await db.get_global_setting('free_daily_limit', 10)
    compare = table(("", "Free", "Premium"), [
        ("Downloads/day", str(free_limit), "Unlimited"),
        ("Batch size", str(free_limit), "20,000"),
        ("File size", "2 GB", "4 GB"),
        ("Queue", str(downloader.QUEUE_FREE), str(downloader.QUEUE_PREMIUM)),
        ("Slot priority", "-", "First"),
        ("Destinations", "1", "5"),
        ("Auto-sync", "-", "Yes"),
        ("Gift days", "-", "Yes"),
    ], align="lrr")
    if is_premium_user:
        record = await db.get_user(user_id) or {}
        expiry = record.get('premium_expiry')
        ends = f"{datetime.fromtimestamp(expiry):%d %b %Y, %H:%M}" if expiry else "never (lifetime)"
        text = ("💎 **You have Premium!**\n"
                f"<blockquote>⏳ Ends: <b>{ends}</b>\n📥 Today: {used} downloads (unlimited)\n"
                "🎁 Share days with a friend: <code>/gift USER_ID DAYS</code></blockquote>\n"
                + compare + "\nExtending adds days on top, nothing is lost.")
        label = "⏰ Extend Premium"
    else:
        text = ("💎 **Go Premium**\n"
                f"<blockquote>🆓 You're on Free · 📥 today {used}/{limit_text}</blockquote>\n"
                + compare +
                "\n⭐ Pay with Telegram Stars, UPI or crypto. Stars and crypto activate instantly.")
        label = "⬆️ Upgrade to Premium"
    return text, InlineKeyboardMarkup([
        [InlineKeyboardButton(label, callback_data="premium_select_plan")],
        [InlineKeyboardButton("🎁 Earn it free: invite friends", callback_data="rw_refer")],
        [InlineKeyboardButton("🏠 Home", callback_data="start")],
    ])


HELP_BUTTONS = InlineKeyboardMarkup([
    [InlineKeyboardButton("📥 Download guide", callback_data="download_help"),
     InlineKeyboardButton("💎 Premium", callback_data="premium_help")],
    [InlineKeyboardButton("📋 All commands", callback_data="commands_help"),
     InlineKeyboardButton("🏠 Home", callback_data="start")],
])


async def limit_buttons(user_id):
    """Ways to get more downloads: token (if on), invites, Premium."""
    from IdFinderPro.rewards import token_available
    rows = []
    if not await db.get_bonus_today(user_id) and await token_available():
        bonus = await db.get_global_setting('token_bonus', 10)
        rows.append([InlineKeyboardButton(f"🎟 +{bonus} free downloads", callback_data="rw_token")])
    rows.append([InlineKeyboardButton("🎁 Invite friends → Premium", callback_data="rw_refer")])
    rows.append([InlineKeyboardButton("💎 Unlimited with Premium", callback_data="premium_select_plan")])
    return InlineKeyboardMarkup(rows)


async def _ensure_user(user):
    if not await db.is_user_exist(user.id):
        await db.add_user(user.id, user.first_name)
        return True
    return False


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
@Client.on_message(filters.command(["start"]) & filters.private)
async def send_start(client: Client, message: Message):
    from IdFinderPro import rewards
    is_new = await _ensure_user(message.from_user)
    payload = message.command[1] if len(message.command) > 1 else ""
    if is_new and payload.startswith("ref_"):
        try:
            await rewards.on_new_user(client, message.from_user, payload)
        except Exception as e:
            print(f"[REFERRAL] {e!r}")
    if payload.startswith("verify_"):
        await rewards.verify_token(client, message, payload[len("verify_"):])
        return
    text, buttons = await start_screen(message.from_user)
    if is_new:
        await celebrate(client, message.chat.id, text, effect="🎉", reply_markup=buttons)
    else:
        await message.reply(text, reply_markup=buttons, quote=True)


@Client.on_message(filters.command(["help"]) & filters.private)
async def send_help(client: Client, message: Message):
    await message.reply(HELP_TXT, reply_markup=HELP_BUTTONS)


@Client.on_message(filters.command(["status", "me"]) & filters.private)
async def send_status(client: Client, message: Message):
    await _ensure_user(message.from_user)
    text, buttons = await status_screen(message.from_user.id)
    await message.reply(text, reply_markup=buttons)


@Client.on_message(filters.command(["batch"]) & filters.private)
async def send_batch_help(client: Client, message: Message):
    free_limit = await db.get_global_setting('free_daily_limit', 10)
    text = (
        "📦 **Batch Download**\n\n"
        "Add a range to the end of any post link:\n"
        "<blockquote>"
        "<code>https://t.me/channel/100-150</code>\n"
        "<code>https://t.me/c/1234567890/500-550</code>\n"
        "<code>https://t.me/c/1234567890/117/437-442</code> (topic)"
        "</blockquote>\n"
        "📝 **Good to know**\n"
        "<blockquote expandable>"
        "• Posts are processed one by one with a live progress bar\n"
        "• Tap ⏹ Cancel or send /cancel to stop\n"
        "• Spaces are fine: <code>1 - 10</code>\n"
        "• Empty/deleted posts are skipped and don't use your limit\n"
        "• Failed posts don't use your limit either — resend to retry\n"
        f"• Free: up to {free_limit} posts per batch & per day · Premium: 20,000 per batch, unlimited per day"
        "</blockquote>"
    )
    await message.reply(text, reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("📖 Full Help", callback_data="help"),
         InlineKeyboardButton("🏠 Home", callback_data="start")]
    ]))


@Client.on_message(filters.command(["cancel"]) & filters.private)
async def send_cancel(client: Client, message: Message):
    user_id = message.from_user.id
    queued = await db.queue_count(user_id)
    markup = InlineKeyboardMarkup([[InlineKeyboardButton(f"🧹 Clear queue ({queued})", callback_data="queue_clear")]]) \
        if queued else None
    if downloader.cancel_job(user_id):
        note = f"\n📋 {queued} queued link(s) continue after it." if queued else ""
        await message.reply("⏹ **Cancelling…**\n<blockquote>The current file stops within a few seconds. "
                            f"You'll get a summary when it's done.{note}</blockquote>", reply_markup=markup)
    elif queued:
        await message.reply(f"📋 **Nothing is running, but {queued} link(s) are queued.**", reply_markup=markup)
    else:
        await message.reply("ℹ️ **No active download.**\n<blockquote>Send me a Telegram post link to start.</blockquote>")


@Client.on_message(filters.command(["admin"]) & filters.private)
async def admin_panel(client: Client, message: Message):
    if not is_admin(message.from_user.id):
        return
    text, buttons = await _admin_screen()
    await message.reply(text, reply_markup=buttons)


async def _admin_screen():
    total_users = await db.total_users_count()
    premium_users = len(await db.get_all_premium_users())
    codes = await db.count_redeem_codes()
    queued = await db.db.queue.count_documents({})
    rows = [
        ("Users", str(total_users)),
        ("Premium", str(premium_users)),
        ("Free", str(total_users - premium_users)),
        ("Running now", str(len(downloader.JOBS))),
        ("Queued links", str(queued)),
        ("Unused codes", str(codes)),
    ]
    text = (
        "🛠 **Admin panel**\n"
        + table(("", ""), rows, align="lr") + "\n"
        "📋 **Commands**\n"
        "<blockquote expandable>"
        "💎 /generate · /premiumlist · /refund\n"
        "⚙️ /globalconfig · /rewards · /forcesub · /addupi\n"
        "📢 /broadcast · /broadcasts\n"
        "🔄 /processes · /ping · /restart · /backup\n"
        "🚫 /ban · /unban · /banlist\n"
        "✨ /setemoji · /emojis · /delemoji\n"
        "💰 /cryptostatus · /cryptopayments"
        "</blockquote>"
    )
    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Statistics", callback_data="admin_stats"),
         InlineKeyboardButton("⚙️ Global config", callback_data="admin_globalconfig")],
        [InlineKeyboardButton("🎁 Rewards", callback_data="rwa_menu"),
         InlineKeyboardButton("📢 Force sub", callback_data="admin_forcesub")],
        [InlineKeyboardButton("💳 UPI", callback_data="admin_upi"),
         InlineKeyboardButton("🏠 Home", callback_data="start")],
    ])
    return text, buttons


# ---------------------------------------------------------------------------
# Callback buttons
# ---------------------------------------------------------------------------
@Client.on_callback_query(filters.regex(r"^job_cancel:"))
async def job_cancel_button(client: Client, query: CallbackQuery):
    job_id = query.data.split(":", 1)[1]
    if downloader.cancel_job(query.from_user.id, job_id):
        await query.answer("⏹ Cancelling… you'll get a summary in a moment.")
    else:
        await query.answer("This download already finished.", show_alert=True)


async def _edit(query, text, buttons=None):
    """Edit the button's message; if it's a photo (UPI QR) send a new one."""
    try:
        if query.message.photo:
            await query.message.delete()
            await query._client.send_message(query.from_user.id, text, reply_markup=buttons)
        else:
            await query.message.edit_text(text, reply_markup=buttons)
    except MessageNotModified:
        pass


def _plan_name(plan):
    days = PLAN_DAYS.get(plan, 1)
    return f"{days} Day" + ("s" if days > 1 else "")


async def _admin_only(query):
    if is_admin(query.from_user.id):
        return True
    await query.answer("❌ Admin only!", show_alert=True)
    return False


# Only the buttons handled below. Never use a catch-all here: pyrofork loads
# plugin files in file-system order (random on Linux), and a catch-all would
# swallow the buttons of every plugin loaded after this one.
START_BUTTONS = (
    r"^(?:(?:check_joined|start|my_status|open_settings|help|download_help|premium_help|"
    r"commands_help|login_info|premium_info|premium_select_plan|admin_panel|admin_globalconfig|"
    r"admin_forcesub|admin_upi|admin_stats)$|premium_payment_|premium_inr_|premium_plan_|"
    r"premium_usd_|copy_amount_)"
)


@Client.on_callback_query(filters.regex(START_BUTTONS))
async def callback_handler(client: Client, query: CallbackQuery):
    data = query.data or ""
    user_id = query.from_user.id

    # Handled by settings.py / other plugins
    if data.startswith(("set_", "reset_", "clear_", "back_to_settings", "toggle_filter_")) or data == "reset_index_to_zero":
        return

    if data == "check_joined":
        if await check_force_sub(client, user_id):
            await query.answer("✅ Thanks for joining! Now send me a link.", show_alert=True)
        else:
            await query.answer("❌ You haven't joined all channels yet.", show_alert=True)
        return

    if data == "start":
        text, buttons = await start_screen(query.from_user)
        await _edit(query, text, buttons)

    elif data == "my_status":
        text, buttons = await status_screen(user_id)
        await _edit(query, text, buttons)

    elif data == "open_settings":
        from IdFinderPro.settings import settings_view
        text, buttons = await settings_view(user_id)
        await _edit(query, text, buttons)

    elif data == "help":
        await _edit(query, HELP_TXT, HELP_BUTTONS)

    elif data in ("download_help", "premium_help", "commands_help"):
        text = {"download_help": DOWNLOAD_HELP, "premium_help": PREMIUM_HELP, "commands_help": COMMANDS_HELP}[data]
        await _edit(query, text, InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="help")]]))

    elif data == "login_info":
        await _edit(query,
                    "🔐 **How to Login**\n<blockquote>1. Send /login\n2. Send your phone number with country code\n"
                    "3. Send the OTP as <code>1 2 3 4 5</code>\n4. Send your 2FA password if you have one</blockquote>\n"
                    "🛡 Your session is stored only for downloading. Use /logout anytime.",
                    InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Home", callback_data="start")]]))

    elif data == "premium_info":
        text, buttons = await premium_screen(user_id)
        await _edit(query, text, buttons)

    elif data == "premium_select_plan":
        from IdFinderPro.payments_stars import stars_price, subscription_button
        rows, prices = [], []
        for plan, days in PLAN_DAYS.items():
            inr = await db.get_global_setting(f'pricing_{plan}', 10)
            usd = await db.get_global_setting(f'pricing_{plan}_usd', 0.15)
            stars = await stars_price(plan)
            prices.append((_plan_name(plan), f"Rs {inr}", f"${usd}", f"{stars}"))
            tag = " 🔥 Best value" if plan == "30day" else ""
            rows.append([InlineKeyboardButton(f"📅 {_plan_name(plan)} · ₹{inr}{tag}",
                                              callback_data=f"premium_payment_{plan}")])
        prices.append(("Monthly auto", "-", "-", f"{await stars_price('sub')}"))
        rows.append([await subscription_button()])
        rows.append([InlineKeyboardButton("🔙 Back", callback_data="premium_info")])
        await _edit(query, "💎 **Choose your plan**\n"
                    + table(("Plan", "UPI", "USD", "Stars"), prices, align="lrrr")
                    + "\n<blockquote>Payments extend your current plan, so they stack.</blockquote>",
                    InlineKeyboardMarkup(rows))

    elif data.startswith("premium_payment_"):
        plan = data.rsplit("_", 1)[-1]
        if plan not in PLAN_DAYS:
            return await query.answer("Unknown plan", show_alert=True)
        inr = await db.get_global_setting(f'pricing_{plan}', 10)
        usd = await db.get_global_setting(f'pricing_{plan}_usd', 0.15)
        text = ("💳 **Select Payment Method**\n"
                f"<blockquote>📅 <b>Plan:</b> {_plan_name(plan)}\n💰 <b>Price:</b> ₹{inr} / ${usd}</blockquote>")
        from IdFinderPro.payments_stars import stars_button
        await _edit(query, text, InlineKeyboardMarkup([
            [await stars_button(plan)],
            [InlineKeyboardButton("🇮🇳 UPI (INR)", callback_data=f"premium_inr_{plan}")],
            [InlineKeyboardButton("💰 Crypto (instant)", callback_data=f"crypto_pay_{plan}")],
            [InlineKeyboardButton("🌍 USD (manual)", callback_data=f"premium_usd_{plan}")],
            [InlineKeyboardButton("🔙 Back", callback_data="premium_select_plan")],
        ]))

    elif data.startswith(("premium_inr_", "premium_plan_")):
        await _upi_payment(client, query, data.rsplit("_", 1)[-1])
        return

    elif data.startswith("premium_usd_"):
        plan = data.rsplit("_", 1)[-1]
        if plan not in PLAN_DAYS:
            return await query.answer("Unknown plan", show_alert=True)
        usd = await db.get_global_setting(f"pricing_{plan}_usd", 0.15)
        admin_handle = await db.get_global_setting('admin_telegram_handle', '@tataa_sumo')
        note = (f"Hello! I want to purchase Premium\n\nPlan: {_plan_name(plan)}\nAmount: ${usd}\n"
                f"User ID: {user_id}\n\nPlease share payment details for USD/USDT.")
        contact_url = f"https://t.me/{admin_handle.lstrip('@')}?text={urllib.parse.quote(note)}"
        text = ("💵 **USD / USDT Payment**\n"
                f"<blockquote>📅 <b>Plan:</b> {_plan_name(plan)}\n💰 <b>Amount:</b> ${usd}\n"
                f"🆔 <b>Your ID:</b> <code>{user_id}</code></blockquote>\n"
                "📝 **Steps**\n<blockquote expandable>1. Tap Contact Admin (message is pre-filled)\n"
                "2. Pay with USDT, PayPal or another method the admin shares\n3. Send proof of payment\n"
                "4. Get a redeem code → <code>/redeem CODE</code></blockquote>")
        await _edit(query, text, InlineKeyboardMarkup([
            [InlineKeyboardButton("💬 Contact Admin", url=contact_url)],
            [InlineKeyboardButton("📋 Copy My ID", copy_text=str(user_id))],
            [InlineKeyboardButton("🔙 Back", callback_data=f"premium_payment_{plan}")],
        ]))

    elif data.startswith("copy_amount_"):
        # Old buttons from before copy-text buttons existed
        await query.answer(f"Amount: ₹{data.rsplit('_', 1)[-1]}", show_alert=True)
        return

    # ---- admin ----
    elif data == "admin_panel":
        if not await _admin_only(query):
            return
        text, buttons = await _admin_screen()
        await _edit(query, text, buttons)

    elif data in ("admin_globalconfig", "admin_forcesub", "admin_upi", "admin_stats"):
        if not await _admin_only(query):
            return
        back = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Admin Panel", callback_data="admin_panel")]])
        if data == "admin_globalconfig":
            s = await db.get_all_global_settings()
            prices = table(("Plan", "UPI", "USD", "Stars"), [
                (_plan_name(p), f"Rs {s.get(f'pricing_{p}', '-')}", f"${s.get(f'pricing_{p}_usd', '-')}",
                 str(s.get(f'pricing_{p}_stars', '-'))) for p in PLAN_DAYS
            ] + [("Monthly auto", "-", "-", str(s.get('pricing_sub_stars', '-')))], align="lrrr")
            limits = table(("", ""), [
                ("Free/day", str(s.get('free_daily_limit', 10))),
                ("Premium/day", str(s.get('premium_daily_limit', 999999))),
                ("Admin", str(s.get('admin_telegram_handle', '@tataa_sumo'))),
            ])
            text = ("⚙️ **Global configuration**\n💰 **Prices**\n" + prices
                    + "\n📊 **Limits**\n" + limits + "\nUse /globalconfig to change these.")
        elif data == "admin_forcesub":
            channels = await db.get_force_sub_channels()
            text = f"📢 **Force Subscribe**\n<blockquote>Channels: {len(channels)}/4</blockquote>\nUse /forcesub to manage them."
        elif data == "admin_upi":
            upi = await db.get_upi_details()
            text = ("💳 **UPI Payments**\n<blockquote>"
                    f"🏦 UPI ID: {'<code>' + esc(upi['upi_id']) + '</code>' if upi['upi_id'] else 'Not set'}\n"
                    f"👤 Receiver: {esc(upi['receiver_name']) if upi['receiver_name'] else 'Not set'}</blockquote>\n"
                    "Use /addupi to change them.")
        else:
            total = await db.total_users_count()
            premium = len(await db.get_all_premium_users())
            logged_in = await db.col.count_documents({'session': {'$nin': [None, '']}})
            referred = await db.col.count_documents({'referred_by': {'$ne': None}})
            today = str(datetime.now().date())
            active_today = await db.col.count_documents({'last_download_date': today, 'downloads_today': {'$gt': 0}})
            pct = f"{premium * 100 / total:.1f}%" if total else "0%"
            text = ("📊 **Statistics**\n" + table(("", ""), [
                ("Users", str(total)),
                ("Premium", f"{premium} ({pct})"),
                ("Free", str(total - premium)),
                ("Logged in", str(logged_in)),
                ("Active today", str(active_today)),
                ("Joined by invite", str(referred)),
                ("Running now", str(len(downloader.JOBS))),
                ("Queued links", str(await db.db.queue.count_documents({}))),
                ("Force-sub", f"{len(await db.get_force_sub_channels())}/4"),
            ], align="lr"))
        await _edit(query, text, back)

    else:
        # Not ours (other plugins answer their own buttons)
        return

    try:
        await query.answer()
    except Exception:
        pass


async def _upi_payment(client, query, plan):
    if plan not in PLAN_DAYS:
        return await query.answer("Unknown plan", show_alert=True)
    user_id = query.from_user.id
    amount = await db.get_global_setting(f"pricing_{plan}", 10)
    upi = await db.get_upi_details()
    upi_id, receiver = upi['upi_id'], upi['receiver_name']
    if not upi_id or not receiver:
        return await query.answer("❌ UPI payment isn't set up yet. Contact the admin.", show_alert=True)

    admin_handle = await db.get_global_setting('admin_telegram_handle', '@tataa_sumo')
    upi_url = (f"upi://pay?pa={urllib.parse.quote(upi_id)}&pn={urllib.parse.quote(receiver)}"
               f"&am={amount}&cu=INR&tn={user_id}")
    note = f"User ID: {user_id}\nPlan: {_plan_name(plan)}\nAmount Paid: Rs {amount}"
    submit_url = f"https://t.me/{admin_handle.lstrip('@')}?text={urllib.parse.quote(note)}"

    text = ("💳 **UPI Payment (INR)**\n"
            f"<blockquote>📅 <b>Plan:</b> {_plan_name(plan)}\n💰 <b>Amount:</b> ₹{amount}\n"
            f"🏦 <b>UPI ID:</b> <code>{esc(upi_id)}</code>\n👤 <b>Receiver:</b> {esc(receiver)}\n"
            f"🆔 <b>Reference:</b> <code>{user_id}</code></blockquote>\n"
            "📝 **Steps**\n<blockquote expandable>1. Scan the QR or pay to the UPI ID\n"
            f"2. Pay exactly ₹{amount}\n3. Tap Submit Payment and send the screenshot\n"
            "4. You'll receive a redeem code → <code>/redeem CODE</code></blockquote>")
    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("📋 Copy UPI ID", copy_text=upi_id),
         InlineKeyboardButton("📋 Copy Amount", copy_text=str(amount))],
        [InlineKeyboardButton("✅ Submit Payment", url=submit_url)],
        [InlineKeyboardButton("🔙 Back", callback_data=f"premium_payment_{plan}")],
    ])

    try:
        import qrcode
        qr = qrcode.QRCode(version=1, box_size=10, border=4)
        qr.add_data(upi_url)
        qr.make(fit=True)
        image = io.BytesIO()
        qr.make_image(fill_color="black", back_color="white").save(image, format="PNG")
        image.name = "upi_qr.png"
        image.seek(0)
        await query.message.delete()
        await client.send_photo(user_id, image, caption=text, reply_markup=buttons)
    except Exception as e:
        print(f"QR generation error: {e}")
        await _edit(query, text + "\n\n⚠️ QR code unavailable, please use the UPI ID above.", buttons)
    try:
        await query.answer()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------
async def _join_invite(client, message, invite_link):
    session = await db.get_session(message.from_user.id)
    if session is None:
        return await message.reply("🔐 **Please /login first** so I can join with your account.")
    acc = Client(f"join_{message.from_user.id}", session_string=session, api_id=API_ID,
                 api_hash=API_HASH, in_memory=True, no_updates=True)
    try:
        await acc.start()
        try:
            chat = await acc.join_chat(invite_link)
            await message.reply(f"✅ **Joined {esc(chat.title)}!**\n\n> Now send me post links from this chat.")
        except UserAlreadyParticipant:
            await message.reply("✅ **You're already a member** of this chat.\n\n> Send me the post link.")
        except (InviteHashExpired, InviteHashInvalid):
            await message.reply("❌ **This invite link is invalid or expired.** Get a fresh link and try again.")
        except FloodWait as e:
            await message.reply(f"⏳ Telegram asks to wait {e.value}s before joining. Try again later.")
        except Exception as e:
            await message.reply(f"❌ **Couldn't join:** <code>{esc(e)}</code>")
    except Exception as e:
        await message.reply(f"❌ **Couldn't use your session:** <code>{esc(e)}</code>\n\nTry /logout then /login.")
    finally:
        try:
            await acc.stop()
        except Exception:
            pass


# Only messages with a Telegram link and never commands, so this handler can't
# swallow the commands of other plugins (plugin load order is random on Linux).
LINK_FILTER = filters.regex(r"(?i)(?:t|telegram)\.(?:me|dog)/") & ~filters.regex(r"^/")


@Client.on_message(filters.text & filters.private & filters.incoming & LINK_FILTER)
async def save(client: Client, message: Message):
    text = message.text or ""
    if text.startswith("/"):
        return  # commands are handled elsewhere
    if "t.me/" not in text and "telegram.me/" not in text and "telegram.dog/" not in text:
        return

    user_id = message.from_user.id
    await _ensure_user(message.from_user)

    invite = find_invite_link(text)
    if invite:
        return await _join_invite(client, message, invite)

    try:
        link = parse_post_link(text)
    except LinkError as e:
        return await message.reply(f"⚠️ **That link won't work.**\n\n> {e}")
    if link is None:
        return

    if not await check_force_sub(client, user_id):
        return await message.reply(
            "⚠️ **Please join our channel(s) first!**\n\n> Then tap ✅ I've Joined and send the link again.",
            reply_markup=await force_sub_buttons(client),
        )

    if not is_admin(user_id):
        premium = await db.is_premium(user_id)
        max_batch = 20000 if premium else int(await db.get_global_setting('free_daily_limit', 10))
        if link.count > max_batch:
            return await message.reply(
                "❌ **Batch too large!**\n"
                f"<blockquote>📦 Your request: {link.count} posts ({link.start}-{link.end})\n"
                f"⚠️ Your limit: {max_batch} posts per batch</blockquote>\n"
                + ("💎 Premium allows up to 20,000 per batch → /premium" if not premium else "Please use a smaller range."),
            )
        if not premium:
            limit = await db.get_daily_limit(user_id)
            if await db.get_download_count(user_id) >= limit:
                return await message.reply(
                    f"🚫 **Daily limit reached** ({limit}/{limit})\n"
                    "<blockquote>⏰ Resets at midnight. Want more right now?</blockquote>",
                    reply_markup=await limit_buttons(user_id))

    if downloader.active_job(user_id) or await db.queue_count(user_id):
        from IdFinderPro.queue import queued_text
        position = await downloader.enqueue(message, link)
        if position is None:
            limit = await downloader.queue_limit(user_id)
            more = (f"\n💎 Premium can queue up to {downloader.QUEUE_PREMIUM} links."
                    if limit < downloader.QUEUE_PREMIUM else "")
            return await message.reply(
                f"📋 **Your queue is full** ({limit}/{limit}).\n"
                f"<blockquote>Wait for a download to finish, or remove one in /queue.{more}</blockquote>")
        if not downloader.active_job(user_id):
            await downloader.start_next(client, user_id)  # nothing running: start the oldest now
            return
        return await message.reply(queued_text(position, link), reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("📋 View queue", callback_data="queue_view")]]))

    downloader.start_job(client, message, link)
