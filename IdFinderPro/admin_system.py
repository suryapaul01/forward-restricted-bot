"""Admin tools for bot health: /ping (status) and /restart (no redeploy needed)."""
import asyncio
import time

from pyrogram import Client, filters
from pyrogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ADMINS, is_admin
from utils import downloader, watchdog
from utils.rich import fmt_time

_restart_when_idle = {"task": None}


def _running():
    return [j for j in list(downloader.JOBS.values()) if j.task and not j.task.done()]


@Client.on_message(filters.command(["ping", "health"]) & filters.private & filters.user(ADMINS))
async def ping(client: Client, message: Message):
    started = time.monotonic()
    reply = await message.reply("🏓 Pinging…")
    latency = int((time.monotonic() - started) * 1000)
    s = watchdog.status()
    refresh = f"every {s['auto_restart_hours']:g}h when idle" if s["auto_restart_hours"] else "off"
    pending = "\n⏳ Restart scheduled when downloads finish" if _restart_when_idle["task"] else ""
    await reply.edit_text(
        "🏓 **Pong!**\n<blockquote>"
        f"⚡ Response: {latency} ms\n"
        f"📡 Last Telegram check: {s['last_ping_ms'] if s['last_ping_ms'] is not None else '—'} ms\n"
        f"⏱ Uptime: {fmt_time(s['uptime'])}\n"
        f"🔄 Running downloads: {len(_running())}\n"
        f"🛡 Watchdog: {'on' if s['watchdog'] else 'off'} · refresh {refresh}"
        f"{pending}</blockquote>",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("♻️ Restart", callback_data="sys_restart_ask")]]),
    )


async def _ask_restart(reply_fn):
    jobs = _running()
    if not jobs:
        return await reply_fn(
            "♻️ **Restart the bot?**\n\n> It will be back in about 10 seconds.",
            InlineKeyboardMarkup([[InlineKeyboardButton("♻️ Restart now", callback_data="sys_restart_now"),
                                   InlineKeyboardButton("✖️ Cancel", callback_data="sys_restart_cancel")]]),
        )
    await reply_fn(
        f"♻️ **Restart the bot?**\n\n> ⚠️ {len(jobs)} download(s) are running. They continue "
        "by themselves after the restart.",
        InlineKeyboardMarkup([
            [InlineKeyboardButton("⏳ When downloads finish", callback_data="sys_restart_idle")],
            [InlineKeyboardButton("♻️ Restart now anyway", callback_data="sys_restart_now")],
            [InlineKeyboardButton("✖️ Cancel", callback_data="sys_restart_cancel")],
        ]),
    )


@Client.on_message(filters.command(["restart"]) & filters.private & filters.user(ADMINS))
async def restart_cmd(client: Client, message: Message):
    await _ask_restart(lambda text, markup: message.reply(text, reply_markup=markup))


async def _wait_then_restart(client):
    while _running():
        await asyncio.sleep(10)
    await watchdog.graceful_restart(client, "admin /restart (after downloads finished)")


@Client.on_callback_query(filters.regex(r"^sys_restart_"))
async def restart_buttons(client: Client, query: CallbackQuery):
    if not is_admin(query.from_user.id):
        return await query.answer("❌ Admin only!", show_alert=True)
    action = query.data.removeprefix("sys_restart_")

    if action == "ask":
        await query.answer()
        return await _ask_restart(lambda text, markup: query.message.reply(text, reply_markup=markup))

    if action == "cancel":
        task = _restart_when_idle["task"]
        if task and not task.done():
            task.cancel()
        _restart_when_idle["task"] = None
        await query.answer("Cancelled")
        return await query.message.edit_text("✖️ **Restart cancelled.**")

    if action == "idle":
        if not _restart_when_idle["task"] or _restart_when_idle["task"].done():
            _restart_when_idle["task"] = asyncio.create_task(_wait_then_restart(client))
        await query.answer("Scheduled")
        return await query.message.edit_text(
            "⏳ **Restart scheduled.**\n\n> The bot restarts as soon as all downloads finish. "
            "Send /restart again to cancel or restart now.")

    if action == "now":
        await query.answer("Restarting…")
        await query.message.edit_text("♻️ **Restarting…**\n\n> Send /ping in ~10 seconds to check it's back.")
        await watchdog.graceful_restart(client, "admin /restart")


@Client.on_message(filters.command(["backup"]) & filters.private & filters.user(ADMINS))
async def backup_cmd(client: Client, message: Message):
    """Send a database backup to this chat now. `/backup sessions` also includes login sessions."""
    from utils import backup
    include = len(message.command) > 1 and message.command[1].lower() == "sessions"
    wait = await message.reply("🗄 **Making a backup…**")
    try:
        await backup.send_backup(client, chat_id=message.chat.id, include_sessions=include, reason="Manual backup")
        await wait.delete()
    except Exception as e:
        await wait.edit_text(f"❌ **Backup failed:** <code>{e}</code>")
