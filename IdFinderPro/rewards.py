"""
Rewards that grow the bot:

* /refer  : every user gets an invite link (t.me/bot?start=ref_ID). Every
            `referral_target` people who start the bot through it give the
            inviter `referral_days` days of Premium.
* /gift   : Premium users give some of their remaining days to someone else.
* /token  : free users open a shortlink (ads pay the admin) and get
            `token_bonus` extra downloads for today. Works with AdLinkFly-style
            shorteners (gplinks, shrinkme, ...): https://DOMAIN/api?api=KEY&url=URL

Admin settings for all of it: /rewards.
"""
import secrets
import time
import urllib.parse

import aiohttp
from pyrogram import Client, filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMINS, is_admin
from database.db import db
from utils.rich import celebrate, esc, progress_bar, table
from utils.clock import fmt_dt

TOKEN_TTL = 3600        # a shortlink token must be used within an hour
TOKEN_MIN_AGE = 8       # seconds: opening the bot link instantly means the ad page was skipped

reward_state = {}       # admin id -> setting being edited


def _bot_username(client):
    me = getattr(client, "me", None)
    return getattr(me, "username", None) or "bot"


async def _settings():
    s = await db.get_all_global_settings()
    return {
        "target": max(int(s.get("referral_target", 5) or 5), 1),
        "days": max(int(s.get("referral_days", 1) or 0), 0),
        "token_enabled": bool(s.get("token_enabled")),
        "token_bonus": max(int(s.get("token_bonus", 10) or 0), 0),
        "shortlink_url": (s.get("shortlink_url") or "").strip(),
        "shortlink_api": (s.get("shortlink_api") or "").strip(),
    }


# ---------------------------------------------------------------------------
# Referrals
# ---------------------------------------------------------------------------
async def on_new_user(client, user, payload):
    """Called by /start for a brand-new user. Credits the inviter."""
    if not payload or not payload.startswith("ref_") or not payload[4:].isdigit():
        return
    referrer = int(payload[4:])
    if await db.was_removed(user.id):
        return  # came back after blocking the bot: not a new invite
    count = await db.add_referral(user.id, referrer)
    if count is None:
        return
    cfg = await _settings()
    name = esc(user.first_name or "Someone")
    if cfg["days"] and count % cfg["target"] == 0:
        await db.extend_premium(referrer, cfg["days"])
        await db.col.update_one({"id": referrer}, {"$inc": {"referral_days_earned": cfg["days"]}})
        text = (f"🎁 **You earned {cfg['days']} day{'s' if cfg['days'] != 1 else ''} of Premium!**\n"
                f"<blockquote>👥 {name} joined with your link · {count} invites in total\n"
                f"💎 Premium is active now. Keep inviting: every {cfg['target']} invites = "
                f"{cfg['days']} more day{'s' if cfg['days'] != 1 else ''}.</blockquote>")
        try:
            await celebrate(client, referrer, text, effect="🎉")
        except Exception:
            pass
        return
    left = cfg["target"] - count % cfg["target"]
    try:
        await client.send_message(
            referrer,
            f"👥 **{name} joined with your invite link!**\n"
            f"<blockquote>{progress_bar((count % cfg['target']) / cfg['target'], 10)} "
            f"{count % cfg['target']}/{cfg['target']}\n"
            f"🎁 {left} more invite{'s' if left != 1 else ''} → {cfg['days']} day(s) of Premium</blockquote>")
    except Exception:
        pass


async def refer_screen(client, user_id):
    cfg = await _settings()
    count, earned = await db.referral_stats(user_id)
    link = f"https://t.me/{_bot_username(client)}?start=ref_{user_id}"
    step = count % cfg["target"]
    share = "https://t.me/share/url?" + urllib.parse.urlencode({
        "url": link, "text": "📥 Save restricted Telegram posts, files and stories with this bot!"})
    text = (
        "🎁 **Invite friends, get Premium**\n"
        f"<blockquote>👥 Every <b>{cfg['target']}</b> friends who start the bot with your link = "
        f"<b>{cfg['days']} day{'s' if cfg['days'] != 1 else ''} of 💎 Premium</b></blockquote>\n"
        f"🔗 **Your link**\n<code>{link}</code>\n\n"
        f"📊 **Progress**\n<blockquote>{progress_bar(step / cfg['target'], 12)} {step}/{cfg['target']}\n"
        f"👥 Total invites: <b>{count}</b>\n🎁 Premium earned: <b>{earned} day{'s' if earned != 1 else ''}</b></blockquote>\n"
        "Only new users count, and nobody can be invited twice."
    )
    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Share my link", url=share)],
        [InlineKeyboardButton("📋 Copy link", copy_text=link)],
        [InlineKeyboardButton("🏆 Top inviters", callback_data="rw_top"),
         InlineKeyboardButton("🏠 Home", callback_data="start")],
    ])
    return text, buttons


@Client.on_message(filters.command(["refer", "invite", "referral"]) & filters.private)
async def refer_cmd(client: Client, message: Message):
    text, buttons = await refer_screen(client, message.from_user.id)
    await message.reply(text, reply_markup=buttons)


# ---------------------------------------------------------------------------
# Gift Premium days
# ---------------------------------------------------------------------------
def _days_left(user):
    expiry = (user or {}).get("premium_expiry")
    return int((expiry - time.time()) // 86400) if expiry else 0


@Client.on_message(filters.command(["gift", "transfer"]) & filters.private)
async def gift_cmd(client: Client, message: Message):
    sender = message.from_user.id
    args = message.command[1:]
    usage = ("🎁 **Gift Premium days**\n"
             "<blockquote><code>/gift USER_ID DAYS</code>\ne.g. <code>/gift 123456789 3</code></blockquote>\n"
             "The days move from your Premium to theirs. They must have started this bot once.")
    if len(args) != 2 or not args[0].lstrip("-").isdigit() or not args[1].isdigit():
        return await message.reply(usage)
    target, days = int(args[0]), int(args[1])
    if days < 1:
        return await message.reply(usage)
    if target == sender:
        return await message.reply("😅 **You can't gift Premium to yourself.**")
    if not await db.is_user_exist(target):
        return await message.reply("❌ **That user hasn't started this bot yet.**\n\n> Ask them to send /start first.")
    if not is_admin(sender):
        if not await db.is_premium(sender):
            return await message.reply("💎 **Only Premium users can gift days.** → /premium")
        me = await db.get_user(sender)
        if not me.get("premium_expiry"):
            return await message.reply("♾ **Lifetime Premium can't be split.** Ask the admin for a redeem code instead.")
        left = _days_left(me)
        if days > left:
            return await message.reply(f"❌ **You only have {left} full day{'s' if left != 1 else ''} left to give.**")
    await message.reply(
        "🎁 **Confirm your gift**\n"
        + table(("", ""), [("To", str(target)), ("Days", str(days)),
                           ("From", "admin (free)" if is_admin(sender) else "your Premium")], align="lr")
        + "\nThis can't be undone.",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Send gift", callback_data=f"gift_ok:{target}:{days}"),
            InlineKeyboardButton("❌ Cancel", callback_data="gift_no"),
        ]]))


@Client.on_callback_query(filters.regex(r"^gift_(ok:-?\d+:\d+|no)$"))
async def gift_buttons(client: Client, query: CallbackQuery):
    if query.data == "gift_no":
        await query.message.edit_text("❌ **Gift cancelled.**")
        return await query.answer()
    _, target, days = query.data.split(":")
    target, days = int(target), int(days)
    sender = query.from_user.id
    if not is_admin(sender):
        me = await db.get_user(sender)
        if not await db.is_premium(sender) or not me.get("premium_expiry") or _days_left(me) < days:
            return await query.answer("You don't have enough Premium days any more.", show_alert=True)
        new_expiry = me["premium_expiry"] - days * 86400
        if new_expiry > time.time():
            await db.set_premium(sender, True, new_expiry)
        else:
            await db.set_premium(sender, False, None)
    expiry = await db.extend_premium(target, days)
    await query.message.edit_text(
        f"✅ **Gift sent!** {days} day{'s' if days != 1 else ''} of 💎 Premium → <code>{target}</code>")
    await query.answer("🎁 Sent!")
    try:
        await celebrate(client, target,
                        f"🎁 **You got {days} day{'s' if days != 1 else ''} of 💎 Premium!**\n"
                        f"<blockquote>From: {esc(query.from_user.first_name or 'a friend')}\n"
                        f"⏳ Ends: {fmt_dt(expiry)}</blockquote>",
                        effect="🎉")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Shortlink tokens (free users)
# ---------------------------------------------------------------------------
async def shorten(url, cfg):
    api = (f"https://{cfg['shortlink_url'].removeprefix('https://').removeprefix('http://').strip('/')}/api?"
           + urllib.parse.urlencode({"api": cfg["shortlink_api"], "url": url}))
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(api) as response:
            data = await response.json(content_type=None)
    short = data.get("shortenedUrl") or data.get("shortened_url") or data.get("short_url")
    if not short or str(data.get("status", "success")).lower() not in ("success", "ok", "true"):
        raise RuntimeError(data.get("message") or data.get("status") or "no link returned")
    return short


async def token_available():
    cfg = await _settings()
    return cfg["token_enabled"] and cfg["shortlink_url"] and cfg["shortlink_api"] and cfg["token_bonus"] > 0


async def token_screen(client, user_id):
    cfg = await _settings()
    home = [InlineKeyboardButton("🏠 Home", callback_data="start")]
    if is_admin(user_id) or await db.is_premium(user_id):
        return "💎 **You have Premium**: no limits, no tokens needed.", InlineKeyboardMarkup([home])
    if not await token_available():
        return ("🎁 **Free downloads aren't available right now.**\n\n"
                "> Invite friends for Premium days instead → /refer"), InlineKeyboardMarkup([home])
    if await db.get_bonus_today(user_id):
        return ("✅ **You already used today's token.**\n"
                f"<blockquote>Your +{cfg['token_bonus']} downloads are active until midnight.\n"
                "Come back tomorrow for a new one, or get unlimited with 💎 Premium.</blockquote>"), \
            InlineKeyboardMarkup([[InlineKeyboardButton("💎 Premium", callback_data="premium_info")], home])
    token = secrets.token_urlsafe(9)
    await db.create_token(token, user_id)
    try:
        short = await shorten(f"https://t.me/{_bot_username(client)}?start=verify_{token}", cfg)
    except Exception as e:
        print(f"[TOKEN] shortlink failed: {e!r}")
        return "⚠️ **The link service is down right now.** Try again in a few minutes.", InlineKeyboardMarkup([home])
    text = ("🎁 **Get +{n} downloads for today**\n"
            "<blockquote>1. Tap <b>Open link</b> below\n2. Go through the short ad page\n"
            "3. It brings you back here: tap <b>Start</b>\n✅ +{n} downloads until midnight</blockquote>\n"
            "⏳ The link works for 1 hour.").format(n=cfg["token_bonus"])
    return text, InlineKeyboardMarkup([
        [InlineKeyboardButton("🔗 Open link", url=short)],
        [InlineKeyboardButton("💎 Skip ads: Premium", callback_data="premium_info")],
        home,
    ])


@Client.on_message(filters.command(["token", "verify", "free"]) & filters.private)
async def token_cmd(client: Client, message: Message):
    text, buttons = await token_screen(client, message.from_user.id)
    await message.reply(text, reply_markup=buttons)


async def verify_token(client, message, token):
    """/start verify_TOKEN: the user came back from the shortlink."""
    user_id = message.from_user.id
    cfg = await _settings()
    doc = await db.use_token(token, user_id, TOKEN_TTL)
    if not doc:
        return await message.reply("❌ **This link is invalid, expired or already used.**\n\n> Get a new one with /token.")
    if time.time() - doc["created"] < TOKEN_MIN_AGE:
        return await message.reply("⚠️ **Please open the link and go through the page first.**\n\n> Get a new one with /token.")
    if await db.get_bonus_today(user_id):
        return await message.reply("✅ **You already got today's bonus.** Come back tomorrow!")
    total = await db.add_bonus_today(user_id, cfg["token_bonus"])
    limit = await db.get_daily_limit(user_id)
    used = await db.get_download_count(user_id)
    await celebrate(client, message.chat.id,
                    f"🎉 **Verified! +{cfg['token_bonus']} downloads for today**\n"
                    f"<blockquote>📥 Today: {used}/{limit}\n⏳ Bonus ends at midnight</blockquote>\n"
                    "Send me a link to start 👇", effect="🎉")
    return total


# ---------------------------------------------------------------------------
# Buttons
# ---------------------------------------------------------------------------
@Client.on_callback_query(filters.regex(r"^rw_(refer|token|top)$"))
async def reward_buttons(client: Client, query: CallbackQuery):
    if query.data == "rw_refer":
        text, buttons = await refer_screen(client, query.from_user.id)
    elif query.data == "rw_token":
        text, buttons = await token_screen(client, query.from_user.id)
    else:
        top = await db.top_referrers(10)
        rows = [(str(n), (u.get("name") or str(u["id"]))[:14], str(u.get("referrals", 0)))
                for n, u in enumerate(top, start=1)]
        text = "🏆 **Top inviters**\n" + (table(("#", "Name", "Invites"), rows, align="llr")
                                         if rows else "<blockquote>Nobody yet. Be the first! → /refer</blockquote>")
        buttons = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="rw_refer")]])
    try:
        await query.message.edit_text(text, reply_markup=buttons)
    except MessageNotModified:
        pass
    await query.answer()


# ---------------------------------------------------------------------------
# Admin: /rewards
# ---------------------------------------------------------------------------
async def admin_screen():
    cfg = await _settings()
    key = cfg["shortlink_api"]
    rows = [
        ("Invites/reward", str(cfg["target"])),
        ("Days/reward", str(cfg["days"])),
        ("Token", "ON" if cfg["token_enabled"] else "OFF"),
        ("Token bonus", f"+{cfg['token_bonus']}"),
        ("Shortener", cfg["shortlink_url"] or "-"),
        ("API key", (key[:4] + "…" + key[-3:]) if len(key) > 8 else ("set" if key else "-")),
    ]
    text = ("🎁 **Rewards settings**\n" + table(("Setting", "Value"), rows) +
            "\n<blockquote expandable>• Referral: every N invites give the inviter D days of Premium (D = 0 turns it off)\n"
            "• Token: free users open your shortlink and get extra downloads for today\n"
            "• Shortener: any AdLinkFly-style site (gplinks.com, shrinkme.io, …), "
            "API key from its dashboard</blockquote>")
    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("👥 Invites per reward", callback_data="rwa_set:referral_target"),
         InlineKeyboardButton("📅 Days per reward", callback_data="rwa_set:referral_days")],
        [InlineKeyboardButton(f"🎟 Token: {'ON ✅' if cfg['token_enabled'] else 'OFF ❌'}", callback_data="rwa_toggle"),
         InlineKeyboardButton("➕ Token bonus", callback_data="rwa_set:token_bonus")],
        [InlineKeyboardButton("🔗 Shortener site", callback_data="rwa_set:shortlink_url"),
         InlineKeyboardButton("🔑 API key", callback_data="rwa_set:shortlink_api")],
        [InlineKeyboardButton("🧪 Test shortener", callback_data="rwa_test")],
        [InlineKeyboardButton("🔙 Admin Panel", callback_data="admin_panel")],
    ])
    return text, buttons


@Client.on_message(filters.command(["rewards"]) & filters.private & filters.user(ADMINS))
async def rewards_admin_cmd(client: Client, message: Message):
    text, buttons = await admin_screen()
    await message.reply(text, reply_markup=buttons)


_PROMPTS = {
    "referral_target": "👥 Send how many invites earn one reward (e.g. <code>5</code>).",
    "referral_days": "📅 Send how many Premium days one reward gives (<code>0</code> = referral rewards off).",
    "token_bonus": "➕ Send how many extra downloads one token gives (e.g. <code>10</code>).",
    "shortlink_url": "🔗 Send the shortener's domain, e.g. <code>gplinks.com</code>.",
    "shortlink_api": "🔑 Send your shortener API key (from its dashboard).",
}


@Client.on_callback_query(filters.regex(r"^rwa_"))
async def rewards_admin_buttons(client: Client, query: CallbackQuery):
    if not is_admin(query.from_user.id):
        return await query.answer("❌ Admin only!", show_alert=True)
    data = query.data
    if data == "rwa_menu":
        reward_state.pop(query.from_user.id, None)
    elif data == "rwa_toggle":
        cfg = await _settings()
        if not cfg["token_enabled"] and not (cfg["shortlink_url"] and cfg["shortlink_api"]):
            return await query.answer("Set the shortener site and API key first.", show_alert=True)
        await db.set_global_setting("token_enabled", not cfg["token_enabled"])
    elif data == "rwa_test":
        cfg = await _settings()
        try:
            short = await shorten(f"https://t.me/{_bot_username(client)}", cfg)
            return await query.answer(f"✅ Works: {short}"[:190], show_alert=True)
        except Exception as e:
            return await query.answer(f"❌ {e}"[:190], show_alert=True)
    elif data.startswith("rwa_set:"):
        key = data.split(":", 1)[1]
        reward_state[query.from_user.id] = key
        await query.message.edit_text(
            f"{_PROMPTS[key]}\n\nSend /cancel to stop.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="rwa_menu")]]))
        return await query.answer()
    text, buttons = await admin_screen()
    try:
        await query.message.edit_text(text, reply_markup=buttons)
    except MessageNotModified:
        pass
    await query.answer()


@Client.on_message(filters.private & filters.text & filters.user(ADMINS), group=23)
async def rewards_admin_input(client: Client, message: Message):
    key = reward_state.get(message.from_user.id)
    if not key:
        return
    value = message.text.strip()
    if value.startswith("/"):
        reward_state.pop(message.from_user.id, None)
        if value.split()[0] == "/cancel":
            await message.reply("❌ **Cancelled.**")
        return
    if key in ("referral_target", "referral_days", "token_bonus"):
        if not value.isdigit() or (key == "referral_target" and int(value) < 1) or int(value) > 100000:
            return await message.reply("❌ **Send a whole number.**")
        value = int(value)
    elif key == "shortlink_url":
        value = value.removeprefix("https://").removeprefix("http://").split("/")[0].lower()
        if "." not in value:
            return await message.reply("❌ **Send a domain like <code>gplinks.com</code>.**")
    reward_state.pop(message.from_user.id, None)
    await db.set_global_setting(key, value)
    if key == "shortlink_api":
        try:
            await message.delete()  # don't leave the key in the chat
        except Exception:
            pass
    text, buttons = await admin_screen()
    await client.send_message(message.chat.id, "✅ **Saved.**\n\n" + text, reply_markup=buttons)
