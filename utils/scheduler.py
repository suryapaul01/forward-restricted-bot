"""
Background tasks started once when the bot starts:

* Premium expiry reminders (a day before, and when it has ended)
* Daily database backup to the log channel
* Scheduled broadcasts
* Auto-sync passes
"""
import asyncio
import os
import time
from datetime import datetime

from pyrogram.errors import FloodWait, InputUserDeactivated, PeerIdInvalid, UserIsBlocked
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import is_admin
from database.db import db
from utils import backup

EXPIRY_REMINDERS = os.environ.get("EXPIRY_REMINDERS", "true").lower() in ("1", "true", "yes", "on")
_tasks = []


async def _renew_markup():
    from IdFinderPro.payments_stars import stars_price
    stars = await stars_price("30day")
    sub = await stars_price("sub")
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"⭐ Renew 30 days · {stars} ⭐", callback_data="stars_buy_30day")],
        [InlineKeyboardButton(f"🔁 Auto-renew monthly · {sub} ⭐", callback_data="stars_sub")],
        [InlineKeyboardButton("💎 All plans & payment methods", callback_data="premium_select_plan")],
    ])


async def _notify(client, user_id, text, markup):
    try:
        await client.send_message(user_id, text, reply_markup=markup)
        return True
    except FloodWait as e:
        await asyncio.sleep(e.value + 1)
        return await _notify(client, user_id, text, markup)
    except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
        return False
    except Exception as e:
        print(f"[REMINDER] {user_id}: {e}")
        return False


async def check_expiry(client):
    now = time.time()
    markup = None
    for user in await db.premium_expiring_between(now, now + 86400):
        user_id = user["id"]
        await db.set_user_flag(user_id, "expiry_reminded")
        sub = user.get("stars_subscription") or {}
        if is_admin(user_id) or sub.get("active"):
            continue  # auto-renews, no need to nag
        markup = markup or await _renew_markup()
        left = user["premium_expiry"] - now
        when = "in less than an hour" if left < 3600 else f"in {int(left // 3600)} hours"
        await _notify(client, user_id,
                      f"⏰ **Your Premium ends tomorrow** ({when}) — renew 💎\n<blockquote>"
                      f"⏳ Ends: {datetime.fromtimestamp(user['premium_expiry']):%d %b %Y, %H:%M}\n"
                      "Renewing now adds the days on top, nothing is lost.</blockquote>", markup)
        await asyncio.sleep(0.1)

    for user in await db.premium_expired_unnotified(now):
        user_id = user["id"]
        await db.set_user_flag(user_id, "expired_notified")
        await db.is_premium(user_id)  # switches the account back to free
        if is_admin(user_id):
            continue
        markup = markup or await _renew_markup()
        await _notify(client, user_id,
                      "💎 **Your Premium has ended.**\n<blockquote>You're back on the free plan "
                      "(daily limit, 1 destination, no auto-sync). Renew in one tap:</blockquote>", markup)
        await asyncio.sleep(0.1)


async def _expiry_loop(client):
    await asyncio.sleep(60)
    while True:
        if EXPIRY_REMINDERS:
            try:
                await check_expiry(client)
            except Exception as e:
                print(f"[REMINDER] loop error: {e!r}")
        await asyncio.sleep(1800)


async def _backup_loop(client):
    await asyncio.sleep(120)
    while True:
        try:
            if await backup.daily_backup_due():
                await backup.mark_backup_done()  # mark first: a failing backup must not retry every 10 min
                await backup.send_backup(client, include_sessions=backup.BACKUP_INCLUDE_SESSIONS)
                print("[BACKUP] Daily backup sent")
        except Exception as e:
            print(f"[BACKUP] failed: {e!r}")
        await asyncio.sleep(600)


async def _broadcast_loop(client):
    from IdFinderPro.broadcast import run_due_broadcasts
    await asyncio.sleep(30)
    while True:
        try:
            await run_due_broadcasts(client)
        except Exception as e:
            print(f"[BROADCAST] scheduler error: {e!r}")
        await asyncio.sleep(30)


def start(client):
    from utils import syncer
    if _tasks:
        return
    for coro in (_expiry_loop(client), _backup_loop(client), _broadcast_loop(client), syncer.sync_loop(client)):
        _tasks.append(asyncio.create_task(coro))
    print(f"[SCHEDULER] Reminders {'on' if EXPIRY_REMINDERS else 'off'} · daily backup "
          f"{f'at {backup.BACKUP_HOUR:02d}:00' if backup.DAILY_BACKUP else 'off'} · auto-sync every "
          f"{syncer.SYNC_INTERVAL // 60} min")
