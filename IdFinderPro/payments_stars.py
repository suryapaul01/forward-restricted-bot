"""
Telegram Stars payments: users pay inside Telegram and Premium starts at once.

* One-time plans (1 / 7 / 30 days) are sent as Stars invoices.
* Monthly auto-renewing subscription: an invoice link with a 30-day
  subscription period. Telegram charges the user every month and sends the
  bot a new payment each time, which adds another 30 days.
* Every payment is stored once (by its charge id), so a repeated update can
  never add premium twice.
* Admins: /refund <charge id> gives the Stars back and removes the days.
* Users: /subscription shows the auto-renew status with a cancel / resume button.

Prices are set in /globalconfig → Pricing (keys pricing_<plan>_stars and pricing_sub_stars).
"""
import time
from datetime import datetime

from pyrogram import Client, filters, raw
from pyrogram.errors import RPCError
from pyrogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Message, PreCheckoutQuery,
)

from config import ADMINS, LOG_CHANNEL_ID, is_admin
from database.db import db
from utils.rich import celebrate, esc

PLAN_DAYS = {"1day": 1, "7day": 7, "30day": 30}
DEFAULT_STARS = {"1day": 15, "7day": 50, "30day": 120, "sub": 100}
SUBSCRIPTION_PERIOD = 2592000  # 30 days, the only period Telegram allows
SUB_DAYS = 30


def plan_name(plan):
    days = PLAN_DAYS.get(plan, SUB_DAYS)
    return f"{days} Day" + ("s" if days > 1 else "")


async def stars_price(plan):
    key = "pricing_sub_stars" if plan == "sub" else f"pricing_{plan}_stars"
    return int(await db.get_global_setting(key, DEFAULT_STARS[plan]))


def _payload(kind, plan, user_id, amount):
    return f"{kind}:{plan}:{user_id}:{amount}"


def _parse_payload(payload):
    """('prem'|'sub', plan, user_id, amount) or None."""
    if isinstance(payload, bytes):
        payload = payload.decode(errors="ignore")
    try:
        kind, plan, user_id, amount = str(payload).split(":")
        if kind not in ("prem", "sub") or (kind == "prem" and plan not in PLAN_DAYS):
            return None
        return kind, plan, int(user_id), int(amount)
    except (ValueError, AttributeError):
        return None


async def subscription_link(client: Client, user_id: int):
    """Invoice link for the monthly Stars subscription."""
    amount = await stars_price("sub")
    result = await client.invoke(raw.functions.payments.ExportInvoice(
        invoice_media=raw.types.InputMediaInvoice(
            title="Premium · Monthly",
            description=f"Premium renewed automatically every month for {amount} Stars. Cancel anytime.",
            invoice=raw.types.Invoice(
                currency="XTR",
                prices=[raw.types.LabeledPrice(label="Premium (1 month)", amount=amount)],
                subscription_period=SUBSCRIPTION_PERIOD,
            ),
            payload=_payload("sub", "30day", user_id, amount).encode(),
            provider_data=raw.types.DataJSON(data="{}"),
            provider="",
        )
    ))
    return result.url, amount


async def stars_button(plan):
    amount = await stars_price(plan)
    return InlineKeyboardButton(f"⭐ Telegram Stars · {amount} ⭐ (instant)", callback_data=f"stars_buy_{plan}")


async def subscription_button():
    amount = await stars_price("sub")
    return InlineKeyboardButton(f"🔁 Monthly auto-renew — {amount} ⭐", callback_data="stars_sub")


# ---------------------------------------------------------------------------
# Buying
# ---------------------------------------------------------------------------
@Client.on_callback_query(filters.regex(r"^stars_"))
async def stars_callbacks(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    data = query.data

    if data.startswith("stars_buy_"):
        plan = data.removeprefix("stars_buy_")
        if plan not in PLAN_DAYS:
            return await query.answer("Unknown plan", show_alert=True)
        amount = await stars_price(plan)
        await query.answer()
        try:
            await client.send_invoice(
                user_id,
                title=f"Premium · {plan_name(plan)}",
                description=f"Unlimited downloads, big batches and auto-sync for {plan_name(plan).lower()}. "
                            "Activates instantly.",
                currency="XTR",
                prices=[LabeledPrice(f"Premium {plan_name(plan)}", amount)],
                payload=_payload("prem", plan, user_id, amount),
                start_parameter="premium",
                # pyrofork adds the "Pay ⭐️N" button on top automatically
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔙 Other payment methods", callback_data=f"premium_payment_{plan}")],
                ]),
            )
        except RPCError as e:
            await query.message.reply(f"❌ **Couldn't create the Stars invoice.**\n<code>{esc(e)}</code>")
        return

    if data == "stars_sub":
        await query.answer()
        try:
            url, amount = await subscription_link(client, user_id)
        except RPCError as e:
            return await query.message.reply(f"❌ **Couldn't create the subscription.**\n<code>{esc(e)}</code>")
        return await query.message.reply(
            "🔁 **Premium · Monthly subscription**\n"
            f"<blockquote>⭐ {amount} Stars every 30 days\n✅ Premium renews by itself\n"
            "✋ Cancel anytime with /subscription or in Telegram Settings → My Stars</blockquote>",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(f"⭐ Subscribe for {amount} Stars / month", url=url)],
                [InlineKeyboardButton("🔙 Back", callback_data="premium_select_plan")],
            ]))

    if data in ("stars_cancel_sub", "stars_resume_sub"):
        sub = await db.get_stars_subscription(user_id)
        if not sub:
            return await query.answer("You don't have a Stars subscription.", show_alert=True)
        restore = data == "stars_resume_sub"
        try:
            await client.invoke(raw.functions.payments.BotCancelStarsSubscription(
                user_id=await client.resolve_peer(user_id), charge_id=sub["charge_id"], restore=restore or None))
        except RPCError as e:
            return await query.answer(f"Telegram refused: {e.MESSAGE if hasattr(e, 'MESSAGE') else e}"[:190], show_alert=True)
        await db.set_stars_subscription_active(user_id, restore)
        await query.answer("Auto-renew turned on" if restore else "Auto-renew cancelled")
        text, markup = await subscription_screen(user_id)
        return await query.message.edit_text(text, reply_markup=markup)


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------
@Client.on_pre_checkout_query()
async def pre_checkout(client: Client, query: PreCheckoutQuery):
    parsed = _parse_payload(query.payload)
    error = None
    if not parsed or query.currency != "XTR":
        error = "This invoice is no longer valid. Please open /premium again."
    else:
        _, _, user_id, amount = parsed
        if user_id != query.from_user.id:
            error = "This payment link belongs to another user. Open /premium to get your own."
        elif amount != query.total_amount:
            error = "The price changed. Please open /premium again."
    try:
        await client.answer_pre_checkout_query(query.id, success=error is None, error=error)
    except RPCError as e:
        print(f"[STARS] pre-checkout answer failed: {e}")


@Client.on_message(filters.successful_payment)
async def successful_payment(client: Client, message: Message):
    payment = message.successful_payment
    if payment.currency != "XTR":
        return
    parsed = _parse_payload(payment.payload)
    user = message.from_user
    charge_id = payment.telegram_payment_charge_id
    if not parsed:
        print(f"[STARS] Unknown payload {payment.payload!r} (charge {charge_id})")
        return
    kind, plan, payload_user, amount = parsed
    user_id = user.id if user else payload_user
    days = SUB_DAYS if kind == "sub" else PLAN_DAYS[plan]

    first_time = await db.record_stars_payment(charge_id, {
        "user_id": user_id, "kind": kind, "plan": plan, "days": days,
        "amount": payment.total_amount, "time": time.time(), "refunded": False,
    })
    if not first_time:
        return  # already processed

    expiry = await db.extend_premium(user_id, days)
    renewal = False
    if kind == "sub":
        old = await db.get_stars_subscription(user_id)
        renewal = bool(old and old.get("active"))
        await db.set_stars_subscription(user_id, charge_id, expiry)

    until = datetime.fromtimestamp(expiry).strftime("%d %b %Y, %H:%M")
    title = "🔁 **Premium renewed!**" if renewal else "🎉 **Premium activated!**"
    lines = [f"⭐ Paid: {payment.total_amount} Stars", f"📅 Added: {days} days", f"⏳ Premium until: {until}"]
    if kind == "sub":
        lines.append("🔁 Renews every month · /subscription to manage")
    text = f"{title}\n<blockquote>" + "\n".join(lines) + "</blockquote>\nThank you for supporting the bot 💎"
    try:
        await celebrate(client, user_id, text, effect="🎉")
    except Exception as e:
        print(f"[STARS] could not thank {user_id}: {e}")

    report = (f"⭐ <b>Stars payment</b>{' (renewal)' if renewal else ''}\n<blockquote>"
              f"👤 <a href=\"tg://user?id={user_id}\">{esc(user.first_name if user else user_id)}</a> "
              f"<code>{user_id}</code>\n💰 {payment.total_amount} ⭐ · {kind} {plan} (+{days}d)\n"
              f"🧾 <code>{esc(charge_id)}</code></blockquote>")
    for chat in ([LOG_CHANNEL_ID] if LOG_CHANNEL_ID else []) + ([ADMINS] if ADMINS else []):
        try:
            await client.send_message(chat, report)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Subscription status (users)
# ---------------------------------------------------------------------------
async def subscription_screen(user_id):
    sub = await db.get_stars_subscription(user_id)
    if not sub:
        amount = await stars_price("sub")
        return ("🔁 **Monthly subscription**\n\n> You don't have one. Subscribe and Premium renews by itself "
                f"every month for {amount} ⭐."), InlineKeyboardMarkup([[await subscription_button()]])
    until = datetime.fromtimestamp(sub["until"]).strftime("%d %b %Y") if sub.get("until") else "—"
    if sub.get("active"):
        return (f"🔁 **Monthly subscription: active**\n<blockquote>⏳ Next renewal: {until}</blockquote>",
                InlineKeyboardMarkup([[InlineKeyboardButton("✋ Cancel auto-renew", callback_data="stars_cancel_sub")]]))
    return (f"🔁 **Monthly subscription: cancelled**\n<blockquote>Premium stays active until {until}.</blockquote>",
            InlineKeyboardMarkup([[InlineKeyboardButton("▶️ Turn auto-renew back on", callback_data="stars_resume_sub")]]))


@Client.on_message(filters.command(["subscription", "sub"]) & filters.private)
async def subscription_cmd(client: Client, message: Message):
    text, markup = await subscription_screen(message.from_user.id)
    await message.reply(text, reply_markup=markup)


# ---------------------------------------------------------------------------
# Refunds (admins)
# ---------------------------------------------------------------------------
@Client.on_message(filters.command(["refund"]) & filters.private & filters.user(ADMINS))
async def refund_cmd(client: Client, message: Message):
    if len(message.command) < 2:
        return await message.reply("💸 **Usage:** <code>/refund CHARGE_ID</code>\n\n> The charge id is in the "
                                   "payment report in the log channel.")
    charge_id = message.command[1].strip()
    payment = await db.get_stars_payment(charge_id)
    if not payment:
        return await message.reply("❌ **No Stars payment with that charge id.**")
    if payment.get("refunded"):
        return await message.reply("ℹ️ **Already refunded.**")
    try:
        await client.refund_star_payment(payment["user_id"], charge_id)
    except RPCError as e:
        return await message.reply(f"❌ **Refund failed:** <code>{esc(e)}</code>")
    await db.update_stars_payment(charge_id, {"refunded": True, "refunded_at": time.time()})

    # Take back the days that payment added
    user = await db.col.find_one({"id": payment["user_id"]}) or {}
    expiry = user.get("premium_expiry")
    if user.get("is_premium") and expiry:
        new_expiry = expiry - payment.get("days", 0) * 86400
        await db.set_premium(payment["user_id"], new_expiry > time.time(), new_expiry if new_expiry > time.time() else None)
    await message.reply(f"✅ **Refunded {payment.get('amount')} ⭐** to <code>{payment['user_id']}</code> "
                        f"and removed {payment.get('days', 0)} premium days.")
    try:
        await client.send_message(payment["user_id"],
                                  f"💸 **Your payment of {payment.get('amount')} ⭐ was refunded.**")
    except Exception:
        pass
