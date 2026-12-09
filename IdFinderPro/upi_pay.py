"""UPI payment with UTR verification.

User:  plan → UPI → QR + UPI ID + "Pay with UPI app" button
       → pays → taps "I've paid" → sends the 12-digit UTR
Admin: gets a card with ✅ Approve / ❌ Reject (preset or written reason)
       → Approve adds the Premium days and tells the user
       → Reject tells the user why, with buttons to send the UTR again or get help

Collections:
  upi_requests  one document per submitted UTR (status pending/approved/rejected)
  upi_wait      users who tapped "I've paid" and are about to send a UTR

Buttons: upay_* (users), uadm_* (admins). /addupi keeps the upi_* prefix.
"""
import io
import re
import time
import urllib.parse

from bson import ObjectId
from pyrogram import Client, filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMINS, SUPPORT_HANDLE, WEB_URL, is_admin
from database.db import db
from utils.clock import fmt_dt
from utils.rich import celebrate, esc

PLAN_DAYS = {"1day": 1, "7day": 7, "30day": 30}
PLAN_NAMES = {"1day": "1 Day", "7day": "7 Days", "30day": "30 Days"}
UTR_RE = re.compile(r"(?<!\d)(\d{12})(?!\d)")
LINK_RE = re.compile(r"(?i)(?:t|telegram)\.(?:me|dog)/")
WAIT_TTL = 6 * 3600                 # "I've paid" is valid for 6 hours
REJECT_REASONS = {
    "utr": "The UTR number is wrong or wasn't found.",
    "amt": "The amount paid doesn't match the plan price.",
    "none": "No payment was received.",
    "dup": "This payment was already used for another request.",
}

admin_reason_state = {}             # admin id -> request id (waiting for a written reason)
waiting_users = set()               # users asked for a UTR since this start (the DB has them all)


def support_url():
    return f"https://t.me/{SUPPORT_HANDLE.lstrip('@')}"


def support_button():
    return InlineKeyboardButton("💬 Support", url=support_url())


def money(amount):
    amount = float(amount)
    return str(int(amount)) if amount.is_integer() else f"{amount:.2f}"


async def plan_price(plan):
    return await db.get_global_setting(f"pricing_{plan}", {"1day": 10, "7day": 40, "30day": 100}[plan])


def upi_link(upi_id, receiver, amount, note):
    q = urllib.parse.urlencode({"pa": upi_id, "pn": receiver, "am": money(amount), "cu": "INR", "tn": note},
                               quote_via=urllib.parse.quote)
    return "upi://pay?" + q


def note_for(user_id, plan):
    return f"Premium {PLAN_NAMES[plan]} {user_id}"


def app_button_url(user_id, plan):
    """https link to our web server that opens the UPI app (Telegram buttons can't open upi://)."""
    if not WEB_URL:
        return None
    return f"{WEB_URL}/upi?p={plan}&u={int(user_id)}"


# ---------------------------------------------------------------------------
# Step 1: QR + UPI ID
# ---------------------------------------------------------------------------

async def show_qr(client, query, plan):
    if plan not in PLAN_DAYS:
        return await query.answer("Unknown plan", show_alert=True)
    user_id = query.from_user.id
    upi = await db.get_upi_details()
    upi_id, receiver = upi.get("upi_id"), upi.get("receiver_name")
    if not upi_id or not receiver:
        return await query.answer("❌ UPI payment isn't set up yet. Please contact support.", show_alert=True)

    pending = await db.db.upi_requests.find_one({"user_id": user_id, "status": "pending"})
    amount = await plan_price(plan)
    caption = (
        "🇮🇳 **Pay with UPI**\n"
        f"<blockquote>📅 <b>Plan:</b> {PLAN_NAMES[plan]}\n"
        f"💰 <b>Amount:</b> ₹{money(amount)}\n"
        f"🏦 <b>UPI ID:</b> <code>{esc(upi_id)}</code>\n"
        f"👤 <b>Name:</b> {esc(receiver)}</blockquote>\n"
        "📝 **How to pay**\n<blockquote>"
        "1. Scan the QR, tap <b>Pay with UPI app</b>, or pay to the UPI ID\n"
        f"2. Pay exactly <b>₹{money(amount)}</b>\n"
        "3. Tap <b>I've paid</b> and send the 12-digit UTR\n"
        "4. Premium starts as soon as the payment is checked</blockquote>"
    )
    if pending:
        caption += "\n⏳ <i>You already have a payment under review.</i>"

    rows = []
    url = app_button_url(user_id, plan)
    if url:
        rows.append([InlineKeyboardButton(f"📱 Pay ₹{money(amount)} with UPI app", url=url)])
    rows += [
        [InlineKeyboardButton("📋 Copy UPI ID", copy_text=upi_id),
         InlineKeyboardButton("📋 Copy amount", copy_text=money(amount))],
        [InlineKeyboardButton("✅ I've paid · send UTR", callback_data=f"upay_paid_{plan}")],
        [support_button(), InlineKeyboardButton("🔙 Back", callback_data=f"premium_payment_{plan}")],
    ]
    markup = InlineKeyboardMarkup(rows)

    try:
        import qrcode
        qr = qrcode.QRCode(version=None, box_size=10, border=3)
        qr.add_data(upi_link(upi_id, receiver, amount, note_for(user_id, plan)))
        qr.make(fit=True)
        image = io.BytesIO()
        qr.make_image(fill_color="black", back_color="white").save(image, format="PNG")
        image.name = "upi_qr.png"
        image.seek(0)
        await client.send_photo(user_id, image, caption=caption, reply_markup=markup)
    except Exception as e:
        print(f"[UPI] QR not sent ({e}), sending text")
        await client.send_message(user_id, caption + "\n\n⚠️ QR unavailable, pay to the UPI ID above.",
                                  reply_markup=markup)
    try:
        await query.message.delete()
    except Exception:
        pass
    try:
        await query.answer()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Step 2: "I've paid" → wait for the UTR
# ---------------------------------------------------------------------------

UTR_HELP = ("Open your UPI app → History → this payment. Look for "
            "UTR / UPI Ref No. / Transaction ID: a 12-digit number.")


async def ask_utr(client, user_id, plan, retry=False):
    pending = await db.db.upi_requests.find_one({"user_id": user_id, "status": "pending"})
    if pending:
        return await client.send_message(
            user_id,
            "⏳ **Your payment is already under review**\n"
            f"<blockquote>🧾 UTR: <code>{pending['utr']}</code>\n"
            f"📅 Plan: {PLAN_NAMES.get(pending['plan'], pending['plan'])} · ₹{money(pending['amount'])}\n"
            f"🕒 Sent: {fmt_dt(pending['created'])}</blockquote>\n"
            "You'll get a message here as soon as it's checked.",
            reply_markup=InlineKeyboardMarkup([[support_button()]]))
    amount = await plan_price(plan)
    await db.db.upi_wait.update_one(
        {"_id": user_id}, {"$set": {"plan": plan, "amount": amount, "at": time.time()}}, upsert=True)
    waiting_users.add(user_id)
    head = "🔁 **Send the correct UTR**" if retry else "🧾 **Send your UTR number**"
    await client.send_message(
        user_id,
        f"{head}\n<blockquote>📅 {PLAN_NAMES[plan]} · ₹{money(amount)}</blockquote>\n"
        "Reply with the <b>12-digit UTR</b> (UPI Ref No.) of your payment, e.g. <code>412345678901</code>\n"
        f"<blockquote expandable>❓ {UTR_HELP}</blockquote>",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❓ Where is the UTR?", callback_data="upay_help"),
             InlineKeyboardButton("✖️ Cancel", callback_data="upay_cancel")],
            [support_button()],
        ]))


@Client.on_callback_query(filters.regex(r"^upay_(qr_|paid_|retry_|help$|cancel$)"))
async def user_buttons(client: Client, query: CallbackQuery):
    data = query.data
    user_id = query.from_user.id
    if data == "upay_help":
        return await query.answer(UTR_HELP, show_alert=True)
    if data == "upay_cancel":
        await db.db.upi_wait.delete_one({"_id": user_id})
        waiting_users.discard(user_id)
        try:
            await query.message.edit_text("✖️ **Cancelled.** Tap /premium whenever you're ready.")
        except MessageNotModified:
            pass
        return await query.answer()

    plan = data.rsplit("_", 1)[-1]
    if plan not in PLAN_DAYS:
        return await query.answer("Unknown plan", show_alert=True)
    if data.startswith("upay_qr_"):
        return await show_qr(client, query, plan)
    await query.answer()
    await ask_utr(client, user_id, plan, retry=data.startswith("upay_retry_"))


# ---------------------------------------------------------------------------
# Step 3: UTR received → request for the admin
# ---------------------------------------------------------------------------

def admin_card(req):
    user = req.get("username")
    who = f"@{esc(user)}" if user else esc(req.get("name") or "User")
    status = req.get("status", "pending")
    text = (
        "🧾 **UPI payment to check**\n"
        f"<blockquote>👤 <a href=\"tg://user?id={req['user_id']}\">{who}</a> · <code>{req['user_id']}</code>\n"
        f"📅 Plan: <b>{PLAN_NAMES.get(req['plan'], req['plan'])}</b>\n"
        f"💰 Amount: <b>₹{money(req['amount'])}</b>\n"
        f"🔢 UTR: <code>{req['utr']}</code>\n"
        f"🕒 {fmt_dt(req['created'])}</blockquote>"
    )
    rid = str(req["_id"])
    if status == "pending":
        text += "\nCheck your bank/UPI app for this UTR and amount."
        return text, InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Approve", callback_data=f"uadm_ok:{rid}"),
             InlineKeyboardButton("❌ Reject", callback_data=f"uadm_rj:{rid}")],
        ])
    by = req.get("decided_by_name") or req.get("decided_by")
    if status == "approved":
        text += f"\n✅ **Approved** by {esc(str(by))} · {fmt_dt(req['decided_at'])}"
    else:
        text += (f"\n❌ **Rejected** by {esc(str(by))} · {fmt_dt(req['decided_at'])}\n"
                 f"<blockquote>💬 {esc(req.get('reason') or '')}</blockquote>")
    return text, None


async def _notify_admins(client, req):
    if not ADMINS:
        return
    text, markup = admin_card(req)
    try:
        sent = await client.send_message(ADMINS, text, reply_markup=markup)
        await db.db.upi_requests.update_one(
            {"_id": req["_id"]}, {"$push": {"admin_msgs": [sent.chat.id, sent.id]}})
    except Exception as e:
        print(f"[UPI] Could not notify admin: {e}")


async def submit_utr(client, message, wait, utr):
    user = message.from_user
    if await db.db.upi_requests.find_one({"utr": utr, "status": {"$in": ["pending", "approved"]}}):
        return await message.reply(
            "⚠️ **This UTR was already submitted.**\n"
            "<blockquote>Check the number and send the UTR of your own payment.</blockquote>",
            reply_markup=InlineKeyboardMarkup([[support_button()]]))
    req = {
        "user_id": user.id,
        "name": " ".join(filter(None, [user.first_name, user.last_name])),
        "username": user.username,
        "plan": wait["plan"],
        "days": PLAN_DAYS[wait["plan"]],
        "amount": wait["amount"],
        "utr": utr,
        "status": "pending",
        "created": time.time(),
        "admin_msgs": [],
    }
    result = await db.db.upi_requests.insert_one(req)
    req["_id"] = result.inserted_id
    await db.db.upi_wait.delete_one({"_id": user.id})
    waiting_users.discard(user.id)
    await message.reply(
        "✅ **Payment submitted**\n"
        f"<blockquote>🔢 UTR: <code>{utr}</code>\n"
        f"📅 Plan: {PLAN_NAMES[req['plan']]} · ₹{money(req['amount'])}</blockquote>\n"
        "⏳ The admin will check it shortly. Premium turns on by itself once it's approved, "
        "and you'll get a message here.",
        reply_markup=InlineKeyboardMarkup([[support_button()]]))
    await _notify_admins(client, req)


async def _is_waiting(_, __, message):
    if not message.from_user:
        return False
    uid = message.from_user.id
    if uid in admin_reason_state:
        return True
    # Only touch the database for users we asked, or for messages that hold
    # a 12-digit number (a UTR sent after a restart): not for every message.
    if uid not in waiting_users and not UTR_RE.search((message.text or "").replace(" ", "")):
        return False
    wait = await db.db.upi_wait.find_one({"_id": uid})
    return bool(wait and time.time() - wait.get("at", 0) < WAIT_TTL)


waiting_filter = filters.create(_is_waiting)


@Client.on_message(filters.private & filters.text & waiting_filter, group=24)
async def text_input(client: Client, message: Message):
    uid = message.from_user.id
    text = message.text.strip()

    # Admin writing a rejection reason
    if uid in admin_reason_state and is_admin(uid):
        rid = admin_reason_state.pop(uid)
        if text.startswith("/"):
            if text.split()[0] == "/cancel":
                await message.reply("✖️ **Rejection cancelled.** The request is still pending.")
            return
        return await reject(client, rid, text[:300], message.from_user, reply_to=message)

    if text.startswith("/") or LINK_RE.search(text):
        return  # commands and download links keep working (they're handled elsewhere)
    wait = await db.db.upi_wait.find_one({"_id": uid})
    if not wait:
        return
    match = UTR_RE.search(text.replace(" ", ""))
    if not match:
        return await message.reply(
            "❌ **That doesn't look like a UTR.**\n"
            "<blockquote>Send the 12-digit number only, e.g. <code>412345678901</code></blockquote>",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("❓ Where is the UTR?", callback_data="upay_help"),
                 InlineKeyboardButton("✖️ Cancel", callback_data="upay_cancel")],
            ]))
    await submit_utr(client, message, wait, match.group(1))


# ---------------------------------------------------------------------------
# Step 4: admin decides
# ---------------------------------------------------------------------------

async def _get(rid):
    try:
        return await db.db.upi_requests.find_one({"_id": ObjectId(rid)})
    except Exception:
        return None


async def _refresh_admin_cards(client, req):
    text, markup = admin_card(req)
    for chat_id, msg_id in req.get("admin_msgs", []):
        try:
            await client.edit_message_text(chat_id, msg_id, text, reply_markup=markup)
        except Exception:
            pass


async def _decide(rid, status, admin, reason=None):
    """Atomically move a pending request to approved/rejected (only one admin wins)."""
    fields = {"status": status, "decided_by": admin.id,
              "decided_by_name": f"@{admin.username}" if admin.username else admin.first_name,
              "decided_at": time.time()}
    if reason:
        fields["reason"] = reason
    try:
        oid = ObjectId(rid)
    except Exception:
        return None
    from pymongo import ReturnDocument
    return await db.db.upi_requests.find_one_and_update(
        {"_id": oid, "status": "pending"}, {"$set": fields}, return_document=ReturnDocument.AFTER)


async def approve(client, rid, admin):
    req = await _decide(rid, "approved", admin)
    if not req:
        return None
    expiry = await db.extend_premium(req["user_id"], req["days"])
    until = fmt_dt(expiry) if expiry else "lifetime"
    try:
        await celebrate(
            client, req["user_id"],
            "🎉 **Payment approved, Premium is on!**\n"
            f"<blockquote>📅 Plan: {PLAN_NAMES.get(req['plan'], req['plan'])}\n"
            f"🔢 UTR: <code>{req['utr']}</code>\n"
            f"⏳ Valid till: <b>{until}</b></blockquote>\n"
            "💎 Unlimited downloads are ready. Send a link to start!",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📊 My status", callback_data="my_status"),
                 InlineKeyboardButton("🏠 Home", callback_data="start")],
            ]))
    except Exception as e:
        print(f"[UPI] Could not tell user {req['user_id']}: {e}")
    await _refresh_admin_cards(client, req)
    return req


async def reject(client, rid, reason, admin, reply_to=None):
    req = await _decide(rid, "rejected", admin, reason)
    if not req:
        if reply_to:
            await reply_to.reply("ℹ️ This request was already handled.")
        return None
    try:
        await client.send_message(
            req["user_id"],
            "❌ **Payment not approved**\n"
            f"<blockquote>🔢 UTR: <code>{req['utr']}</code>\n"
            f"📅 Plan: {PLAN_NAMES.get(req['plan'], req['plan'])} · ₹{money(req['amount'])}\n"
            f"💬 <b>Reason:</b> {esc(reason)}</blockquote>\n"
            "If you did pay, send the correct UTR or contact support.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔁 Send UTR again", callback_data=f"upay_retry_{req['plan']}")],
                [InlineKeyboardButton("💳 Pay again", callback_data=f"upay_qr_{req['plan']}"),
                 support_button()],
            ]))
    except Exception as e:
        print(f"[UPI] Could not tell user {req['user_id']}: {e}")
    await _refresh_admin_cards(client, req)
    if reply_to:
        await reply_to.reply(f"❌ **Rejected.** {esc(req.get('name') or req['user_id'])} has been told why.")
    return req


@Client.on_callback_query(filters.regex(r"^uadm_"))
async def admin_buttons(client: Client, query: CallbackQuery):
    if not is_admin(query.from_user.id):
        return await query.answer("❌ Admin only!", show_alert=True)
    action, _, rest = query.data.partition(":")
    rid, _, code = rest.partition(":")

    if action == "uadm_list":
        text, markup = await pending_screen()
        try:
            await query.message.edit_text(text, reply_markup=markup)
        except MessageNotModified:
            pass
        return await query.answer()

    req = await _get(rid)
    if not req:
        return await query.answer("Request not found.", show_alert=True)

    if action == "uadm_view":
        text, markup = admin_card(req)
        sent = await client.send_message(query.from_user.id, text, reply_markup=markup)
        await db.db.upi_requests.update_one({"_id": req["_id"]}, {"$push": {"admin_msgs": [sent.chat.id, sent.id]}})
        return await query.answer()

    if req["status"] != "pending":
        await _refresh_admin_cards(client, req)
        return await query.answer(f"Already {req['status']}.", show_alert=True)

    if action == "uadm_ok":
        done = await approve(client, rid, query.from_user)
        return await query.answer("✅ Approved, Premium activated." if done else "Already handled.",
                                  show_alert=not done)

    if action == "uadm_rj":          # choose a reason
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔢 Wrong UTR", callback_data=f"uadm_rr:{rid}:utr"),
             InlineKeyboardButton("💰 Wrong amount", callback_data=f"uadm_rr:{rid}:amt")],
            [InlineKeyboardButton("🚫 Not received", callback_data=f"uadm_rr:{rid}:none"),
             InlineKeyboardButton("♻️ Already used", callback_data=f"uadm_rr:{rid}:dup")],
            [InlineKeyboardButton("✍️ Write a reason", callback_data=f"uadm_rw:{rid}")],
            [InlineKeyboardButton("🔙 Back", callback_data=f"uadm_bk:{rid}")],
        ])
        try:
            await query.message.edit_reply_markup(markup)
        except MessageNotModified:
            pass
        return await query.answer("Pick a reason")

    if action == "uadm_bk":
        _, markup = admin_card(req)
        try:
            await query.message.edit_reply_markup(markup)
        except MessageNotModified:
            pass
        return await query.answer()

    if action == "uadm_rr" and code in REJECT_REASONS:
        await reject(client, rid, REJECT_REASONS[code], query.from_user)
        return await query.answer("❌ Rejected, user notified.")

    if action == "uadm_rw":
        admin_reason_state[query.from_user.id] = rid
        await client.send_message(
            query.from_user.id,
            f"✍️ **Send the reason** for rejecting UTR <code>{req['utr']}</code>.\n"
            "<blockquote>The user will see it. /cancel to stop.</blockquote>")
        return await query.answer()

    await query.answer()


# ---------------------------------------------------------------------------
# Admin list: /upipending
# ---------------------------------------------------------------------------

async def pending_count():
    return await db.db.upi_requests.count_documents({"status": "pending"})


async def pending_screen():
    reqs = await db.db.upi_requests.find({"status": "pending"}).sort("created", 1).to_list(20)
    if not reqs:
        return ("🧾 **UPI payments**\n<blockquote>✅ Nothing to check right now.</blockquote>",
                InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Refresh", callback_data="uadm_list")]]))
    lines = [f"{i}. ₹{money(r['amount'])} · {PLAN_NAMES.get(r['plan'], r['plan'])} · "
             f"<code>{r['utr']}</code> · <code>{r['user_id']}</code>" for i, r in enumerate(reqs, 1)]
    rows = [[InlineKeyboardButton(f"{i}. ₹{money(r['amount'])} · UTR …{r['utr'][-4:]}",
                                  callback_data=f"uadm_view:{r['_id']}")] for i, r in enumerate(reqs, 1)]
    rows.append([InlineKeyboardButton("🔄 Refresh", callback_data="uadm_list")])
    return ("🧾 **UPI payments to check** (" + str(len(reqs)) + ")\n<blockquote>"
            + "\n".join(lines) + "</blockquote>\nTap one to approve or reject it.", InlineKeyboardMarkup(rows))


@Client.on_message(filters.private & filters.command(["upipending", "payments"]) & filters.user(ADMINS))
async def pending_cmd(client: Client, message: Message):
    text, markup = await pending_screen()
    await message.reply(text, reply_markup=markup)
