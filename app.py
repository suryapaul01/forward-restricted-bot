from flask import Flask, request, jsonify
import os
import hashlib
import hmac
import asyncio
import threading

app = Flask(__name__)

PLAN_DAYS = {"1day": 1, "7day": 7, "30day": 30}

# ---------------------------------------------------------------------------
# One long-lived asyncio loop in a background thread.
# Motor (MongoDB) clients are bound to the loop they first run on, so creating
# and closing a new loop per request breaks every request after the first.
# ---------------------------------------------------------------------------
_loop = asyncio.new_event_loop()
threading.Thread(target=_loop.run_forever, name="webhook-loop", daemon=True).start()
_db = None


def run_async(coro, timeout=30):
    """Run a coroutine on the background loop and wait for its result."""
    return asyncio.run_coroutine_threadsafe(coro, _loop).result(timeout)


async def _get_db():
    global _db
    if _db is None:
        from database.db import Database
        from config import DB_URI, DB_NAME
        _db = Database(DB_URI, DB_NAME)
    return _db


@app.route('/')
def hello_world():
    return 'Bot is running! Restricted Content Download Bot by @idfinderpro'


WEB_STARTED = __import__("time").time()
HEARTBEAT_FILE = "heartbeat.txt"   # written by the bot's watchdog every minute
HEARTBEAT_MAX_AGE = 600            # no heartbeat for 10 min -> unhealthy


@app.route('/health')
def health_check():
    """Healthy only while the bot itself is alive and talking to Telegram,
    so the hosting platform can restart the container if the bot is stuck."""
    import time
    try:
        age = time.time() - float(open(HEARTBEAT_FILE).read().strip())
    except Exception:
        age = None

    if age is not None and age <= HEARTBEAT_MAX_AGE:
        return {'status': 'healthy', 'bot_heartbeat_age_s': int(age)}, 200
    if age is None and time.time() - WEB_STARTED < HEARTBEAT_MAX_AGE:
        return {'status': 'starting'}, 200  # bot still booting
    return {'status': 'unhealthy', 'bot_heartbeat_age_s': int(age) if age else None}, 503


# ---------------------------------------------------------------------------
# UPI: Telegram buttons can only open https:// links, so the bot's
# "Pay with UPI app" button points here and this page opens upi://pay.
# The UPI ID and price come from the database, never from the URL.
# ---------------------------------------------------------------------------
UPI_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pay with UPI</title>
<style>
 body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f4f6fb;margin:0;
      display:flex;min-height:100vh;align-items:center;justify-content:center;color:#1c2333}}
 .card{{background:#fff;border-radius:18px;box-shadow:0 6px 24px rgba(0,0,0,.08);padding:28px 24px;
       width:min(92vw,380px);text-align:center}}
 h1{{font-size:20px;margin:0 0 4px}} .amt{{font-size:34px;font-weight:700;margin:14px 0 4px}}
 .muted{{color:#6b7385;font-size:14px}} .id{{font-family:ui-monospace,monospace;background:#f0f2f7;
       border-radius:10px;padding:10px;margin:14px 0;word-break:break-all}}
 a.btn{{display:block;background:#0b8a4a;color:#fff;text-decoration:none;font-weight:600;
       border-radius:12px;padding:14px;margin-top:10px;font-size:16px}}
 button{{border:0;background:#e8ebf3;border-radius:10px;padding:10px 14px;font-size:14px;cursor:pointer}}
 ol{{text-align:left;font-size:14px;color:#3a4255;padding-left:20px}}
</style></head><body><div class="card">
<h1>Premium · {plan}</h1>
<div class="muted">Pay to {name}</div>
<div class="amt">&#8377;{amount}</div>
<div class="id" id="vpa">{vpa}</div>
<button onclick="navigator.clipboard.writeText(document.getElementById('vpa').textContent);this.textContent='Copied'">Copy UPI ID</button>
<a class="btn" href="{link}">Open UPI app</a>
<ol><li>Pay exactly &#8377;{amount}</li><li>Go back to the bot and tap <b>I've paid</b></li>
<li>Send the 12-digit UTR from your UPI app</li></ol>
<div class="muted">If the app doesn't open, scan the QR in the bot or pay to the UPI ID above.</div>
</div><script>setTimeout(function(){{location.href="{link_js}";}},400);</script></body></html>"""


def _money(amount):
    amount = float(amount)
    return str(int(amount)) if amount.is_integer() else f"{amount:.2f}"


async def _upi_details(plan):
    db = await _get_db()
    upi = await db.get_upi_details()
    price = await db.get_global_setting(f"pricing_{plan}", {"1day": 10, "7day": 40, "30day": 100}[plan])
    return upi, price


@app.route('/upi')
def upi_redirect():
    import html
    import json
    import urllib.parse
    plan = request.args.get('p', '')
    user = request.args.get('u', '')
    if plan not in PLAN_DAYS or not user.isdigit():
        return 'Invalid payment link', 400
    try:
        upi, price = run_async(_upi_details(plan))
    except Exception as e:
        print(f"[UPI PAGE] {e}")
        return 'Payment page unavailable, please use the QR in the bot.', 503
    if not upi.get('upi_id') or not upi.get('receiver_name'):
        return 'UPI payment is not set up. Please contact support in the bot.', 503
    names = {"1day": "1 Day", "7day": "7 Days", "30day": "30 Days"}
    amount = _money(price)
    query = urllib.parse.urlencode({
        "pa": upi['upi_id'], "pn": upi['receiver_name'], "am": amount, "cu": "INR",
        "tn": f"Premium {names[plan]} {user}"}, quote_via=urllib.parse.quote)
    link = "upi://pay?" + query
    page = UPI_PAGE.format(
        plan=names[plan], name=html.escape(upi['receiver_name']), amount=amount,
        vpa=html.escape(upi['upi_id']), link=html.escape(link),
        link_js=json.dumps(link)[1:-1].replace("<", "\\u003c").replace(">", "\\u003e"))
    return page, 200, {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}


def _valid_signature(token: str, raw_body: bytes, signature: str) -> bool:
    secret = hashlib.sha256(token.encode()).digest()
    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature or "", expected)


# Crypto Pay webhook endpoint
@app.route('/webhook/cryptopay', methods=['POST'])
def crypto_pay_webhook():
    """Receive payment confirmations from Crypto Pay API."""
    from config import CRYPTO_PAY_API_TOKEN

    # Never accept unsigned payment notifications.
    if not CRYPTO_PAY_API_TOKEN:
        return jsonify({'error': 'Crypto Pay not configured'}), 503

    raw_body = request.get_data()
    signature = request.headers.get('crypto-pay-api-signature', '')
    if not _valid_signature(CRYPTO_PAY_API_TOKEN, raw_body, signature):
        print("[WEBHOOK] Rejected request with invalid signature")
        return jsonify({'error': 'Invalid signature'}), 401

    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'No data'}), 400

    if data.get('update_type') != 'invoice_paid':
        return jsonify({'ok': True}), 200

    payload = data.get('payload', {}) or {}
    invoice_id = payload.get('invoice_id')
    try:
        result = run_async(activate_premium_from_webhook(
            invoice_id,
            payload.get('paid_amount') or payload.get('amount'),
            payload.get('paid_asset', 'crypto'),
        ))
    except Exception as e:
        print(f"[WEBHOOK] Error: {e}")
        return jsonify({'error': 'internal error'}), 500

    return jsonify({'ok': True, 'result': result}), 200


async def activate_premium_from_webhook(invoice_id, paid_amount, paid_asset):
    """Activate premium for a paid invoice. Safe to call more than once."""
    db = await _get_db()

    # The invoice must be one we created, and it is only processed once
    # (the "Check Payment" button uses the same atomic claim).
    invoice = await db.claim_crypto_invoice(invoice_id)
    if not invoice:
        print(f"[WEBHOOK] Invoice {invoice_id} unknown or already processed")
        return 'already_processed'

    user_id = invoice['user_id']
    days = PLAN_DAYS.get(invoice.get('plan'), 1)
    expiry = await db.extend_premium(user_id, days)
    print(f"[WEBHOOK] Premium +{days}d for {user_id} (paid {paid_amount} {paid_asset}), expires {expiry}")
    return 'activated'


if __name__ == "__main__":
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port, debug=False)
