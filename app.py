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
