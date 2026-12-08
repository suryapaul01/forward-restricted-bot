import time

from pyrogram import Client, filters
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery

from config import ADMINS, is_admin
from database.db import db
from utils import downloader
from utils.rich import esc, fmt_size, fmt_time


@Client.on_message(filters.command(["processes"]) & filters.user(ADMINS))
async def show_active_processes(client: Client, message: Message):
    """Admin command to view (and stop) running downloads."""
    jobs = [job for job in list(downloader.JOBS.values()) if job.task and not job.task.done()]
    if not jobs:
        return await message.reply("📭 **No active downloads.**")

    blocks, buttons = [], []
    for job in jobs:
        user = await db.col.find_one({'id': job.user_id}) or {}
        progress = ""
        if job.total_bytes:
            progress = f" · {fmt_size(job.done_bytes)}/{fmt_size(job.total_bytes)}"
        blocks.append(
            "<blockquote>"
            f"👤 {esc(user.get('name', 'Unknown'))} (<code>{job.user_id}</code>)\n"
            f"📦 Post {max(job.index, 1)}/{job.link.count} · ✅ {job.ok} ❌ {job.failed}\n"
            f"📄 <code>{esc(job.file_name or '-')}</code>{progress}\n"
            f"⏱ Running {fmt_time(time.time() - job.started)}"
            "</blockquote>"
        )
        buttons.append([InlineKeyboardButton(f"⏹ Stop {job.user_id}", callback_data=f"admin_stopjob:{job.user_id}")])

    await message.reply(
        f"🔄 **Active Downloads ({len(jobs)})**\n" + "\n".join(blocks),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


@Client.on_callback_query(filters.regex(r"^admin_stopjob:"))
async def stop_job_button(client: Client, query: CallbackQuery):
    if not is_admin(query.from_user.id):
        return await query.answer("❌ Admin only!", show_alert=True)
    user_id = int(query.data.split(":", 1)[1])
    if downloader.cancel_job(user_id):
        await query.answer("⏹ Stopping that download…", show_alert=True)
    else:
        await query.answer("It already finished.", show_alert=True)
