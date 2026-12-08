"""
Database backup: every collection exported as MongoDB Extended JSON
(one document per line) inside a .zip, sent to the log channel.

Restore one collection with:
    mongoimport --uri "MONGO_URI/DB_NAME" --collection users --file users.json
or everything at once:
    for f in *.json; do mongoimport --uri "MONGO_URI/DB_NAME" --collection "${f%.json}" --file "$f"; done

Login sessions are left out unless include_sessions=True, because anyone
holding them can use those Telegram accounts.
"""
import io
import os
import time
import zipfile
from datetime import datetime, timedelta, timezone

from bson import json_util

from config import ADMINS, DB_NAME, LOG_CHANNEL_ID
from database.db import db
from utils.rich import fmt_size

TZ_OFFSET_MINUTES = int(os.environ.get("TZ_OFFSET_MINUTES", "330"))  # 330 = India (UTC+5:30)
LOCAL_TZ = timezone(timedelta(minutes=TZ_OFFSET_MINUTES))
DAILY_BACKUP = os.environ.get("DAILY_BACKUP", "true").lower() in ("1", "true", "yes", "on")
BACKUP_HOUR = int(os.environ.get("BACKUP_HOUR", "3"))  # local time
BACKUP_INCLUDE_SESSIONS = os.environ.get("BACKUP_INCLUDE_SESSIONS", "false").lower() in ("1", "true", "yes", "on")


def now_local():
    return datetime.now(LOCAL_TZ)


async def build_backup(include_sessions=False):
    """Return (zip bytes as BytesIO with .name, {collection: count})."""
    buffer = io.BytesIO()
    counts = {}
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(await db.db.list_collection_names()):
            lines = []
            async for doc in db.db[name].find({}):
                if name == "users" and not include_sessions and doc.get("session"):
                    doc["session"] = None
                lines.append(json_util.dumps(doc, json_options=json_util.CANONICAL_JSON_OPTIONS))
            counts[name] = len(lines)
            archive.writestr(f"{name}.json", "\n".join(lines) + ("\n" if lines else ""))
        archive.writestr("README.txt", (
            f"Backup of database '{DB_NAME}' made {now_local():%Y-%m-%d %H:%M %Z}\n"
            f"Login sessions included: {'yes' if include_sessions else 'no'}\n\n"
            "Restore a collection:\n"
            '  mongoimport --uri "MONGO_URI/DB_NAME" --collection users --file users.json\n'
            "Restore everything (bash):\n"
            '  for f in *.json; do mongoimport --uri "MONGO_URI/DB_NAME" --collection "${f%.json}" --file "$f"; done\n'
        ))
    buffer.seek(0)
    buffer.name = f"backup_{DB_NAME}_{now_local():%Y-%m-%d_%H%M}.zip"
    return buffer, counts


async def send_backup(client, chat_id=None, include_sessions=False, reason="Daily backup"):
    chat_id = chat_id or LOG_CHANNEL_ID or ADMINS
    started = time.time()
    data, counts = await build_backup(include_sessions)
    size = data.getbuffer().nbytes
    summary = "\n".join(f"• {name}: {count}" for name, count in counts.items())
    caption = (f"🗄 <b>{reason}</b> · {now_local():%d %b %Y, %H:%M}\n"
               f"<blockquote expandable>{summary}\n\n📦 {fmt_size(size)} · ⏱ {time.time() - started:.1f}s\n"
               f"🔐 Sessions: {'included ⚠️ keep this file private' if include_sessions else 'not included'}\n"
               f"♻️ Restore: unzip, then <code>mongoimport --uri URI/DB --collection NAME --file NAME.json</code>"
               "</blockquote>")
    return await client.send_document(chat_id, data, file_name=data.name, caption=caption)


async def daily_backup_due():
    if not DAILY_BACKUP:
        return False
    local = now_local()
    if local.hour < BACKUP_HOUR:
        return False
    return await db.get_global_setting("last_backup_date") != local.strftime("%Y-%m-%d")


async def mark_backup_done():
    await db.set_global_setting("last_backup_date", now_local().strftime("%Y-%m-%d"))
