"""
Self-healing for the bot process.

The bot restarts itself (the process exits; start.sh / Docker / systemd start
it again within seconds) when:

1. The event loop freezes: a background thread checks that the loop is still
   ticking. A frozen loop can't detect itself, so this must be a thread.
2. Telegram stops answering: the bot pings Telegram every minute; after
   several failures in a row it restarts with fresh connections.
3. Scheduled refresh: after AUTO_RESTART_HOURS of uptime it restarts, but only
   while no downloads are running, which clears any slow-down that builds up.
4. An admin sends /restart.

Before exiting it saves who had a download running, and after the restart it
tells those users (and the admin) what happened.
"""
import asyncio
import json
import os
import threading
import time

from config import ADMINS, AUTO_RESTART_HOURS, WATCHDOG

HEARTBEAT_FILE = "heartbeat.txt"      # read by app.py /health
RESTART_FILE = "restart_info.json"    # reason + interrupted downloads

PING_INTERVAL = 60        # seconds between Telegram pings
PING_TIMEOUT = 30         # a ping slower than this counts as failed
MAX_PING_FAILURES = 4     # ~4-5 minutes without Telegram -> restart
LOOP_FREEZE_LIMIT = 180   # event loop stuck this long -> restart

STARTED_AT = time.time()
_loop_tick = time.monotonic()
_state = {"last_ping_ms": None, "last_ok": None, "failures": 0, "restarting": False}


def status():
    """Numbers for the /ping command."""
    return {
        "uptime": time.time() - STARTED_AT,
        "last_ping_ms": _state["last_ping_ms"],
        "failures": _state["failures"],
        "auto_restart_hours": AUTO_RESTART_HOURS,
        "watchdog": WATCHDOG,
    }


# ---------------------------------------------------------------------------
# Restart helpers
# ---------------------------------------------------------------------------
def _running_jobs():
    try:
        from utils.downloader import JOBS
        jobs = []
        for job in list(JOBS.values()):
            if job.task and not job.task.done():
                next_post = job.link.start + max(job.index - 1, 0)
                jobs.append({"user_id": job.user_id, "chat_id": job.chat_id,
                             "next_post": next_post, "end": job.link.end, "delivered": job.ok})
        return jobs
    except Exception:
        return []


def _save_restart_info(reason):
    try:
        with open(RESTART_FILE, "w", encoding="utf-8") as f:
            json.dump({"reason": reason, "time": time.time(), "jobs": _running_jobs()}, f)
    except Exception as e:
        print(f"[WATCHDOG] Could not save restart info: {e}")


def hard_restart(reason):
    """Exit immediately (used when the event loop is frozen)."""
    if _state["restarting"]:
        return
    _state["restarting"] = True
    print(f"[WATCHDOG] Restarting: {reason}", flush=True)
    _save_restart_info(reason)
    os._exit(1)


async def graceful_restart(client, reason):
    """Save the session cleanly, then exit so the launcher starts us again."""
    if _state["restarting"]:
        return
    _state["restarting"] = True
    print(f"[WATCHDOG] Restarting: {reason}", flush=True)
    _save_restart_info(reason)
    try:
        await asyncio.wait_for(client.storage.save(), 10)
    except Exception:
        pass
    await asyncio.sleep(0.5)  # let the last replies go out
    os._exit(1)


# ---------------------------------------------------------------------------
# Background checks
# ---------------------------------------------------------------------------
def _freeze_guard():
    while True:
        time.sleep(15)
        stuck = time.monotonic() - _loop_tick
        if stuck > LOOP_FREEZE_LIMIT:
            hard_restart(f"bot was frozen for {int(stuck)}s")


async def _ticker():
    global _loop_tick
    while True:
        _loop_tick = time.monotonic()
        await asyncio.sleep(5)


def _write_heartbeat():
    try:
        with open(HEARTBEAT_FILE, "w") as f:
            f.write(str(time.time()))
    except Exception:
        pass


async def _health_loop(client):
    from utils.downloader import JOBS
    while True:
        await asyncio.sleep(PING_INTERVAL)
        started = time.monotonic()
        try:
            await asyncio.wait_for(client.get_me(), PING_TIMEOUT)
            _state["last_ping_ms"] = int((time.monotonic() - started) * 1000)
            _state["last_ok"] = time.time()
            _state["failures"] = 0
            _write_heartbeat()
        except Exception as e:
            _state["failures"] += 1
            print(f"[WATCHDOG] Telegram ping failed ({_state['failures']}/{MAX_PING_FAILURES}): {e!r}")
            if _state["failures"] >= MAX_PING_FAILURES:
                await graceful_restart(client, "lost connection to Telegram")

        if AUTO_RESTART_HOURS > 0 and time.time() - STARTED_AT > AUTO_RESTART_HOURS * 3600:
            if not any(j.task and not j.task.done() for j in list(JOBS.values())):
                await graceful_restart(client, f"scheduled refresh (every {AUTO_RESTART_HOURS}h)")


async def _announce_restart(client):
    """Tell the admin and interrupted users that the bot restarted."""
    if not os.path.exists(RESTART_FILE):
        return
    try:
        with open(RESTART_FILE, encoding="utf-8") as f:
            info = json.load(f)
        os.remove(RESTART_FILE)
    except Exception:
        return

    reason = info.get("reason", "unknown")
    jobs = info.get("jobs", [])
    scheduled = reason.startswith("scheduled")
    # Interrupted batches are saved in MongoDB and continue by themselves
    # (utils.downloader.resume_saved_jobs), so users don't need to resend links.
    if ADMINS and not scheduled:
        try:
            await client.send_message(
                ADMINS,
                f"♻️ **Bot restarted automatically**\n<blockquote>Reason: {reason}\n"
                f"Downloads resumed automatically: {len(jobs)}</blockquote>",
            )
        except Exception:
            pass


def start(client):
    """Call once after the bot has started."""
    _write_heartbeat()
    asyncio.create_task(_announce_restart(client))
    if not WATCHDOG:
        print("[WATCHDOG] Disabled (WATCHDOG=false)")
        return
    asyncio.create_task(_ticker())
    asyncio.create_task(_health_loop(client))
    threading.Thread(target=_freeze_guard, name="freeze-guard", daemon=True).start()
    print(f"[WATCHDOG] On · auto refresh every {AUTO_RESTART_HOURS}h when idle" if AUTO_RESTART_HOURS
          else "[WATCHDOG] On · scheduled refresh off")
