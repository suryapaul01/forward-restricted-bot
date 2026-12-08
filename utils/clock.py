"""
The bot's clock: India time (IST, UTC+5:30) by default, whatever time zone
the server runs in. Daily limits and bonuses reset at local midnight, and
every date users see is local time.

Set TZ_OFFSET_MINUTES to use another time zone (330 = India).
"""
import os
from datetime import datetime, timedelta, timezone

TZ_OFFSET_MINUTES = int(os.environ.get("TZ_OFFSET_MINUTES", "330"))
LOCAL_TZ = timezone(timedelta(minutes=TZ_OFFSET_MINUTES))


def now_local() -> datetime:
    return datetime.now(LOCAL_TZ)


def today_str() -> str:
    """Today's date in local time, as 'YYYY-MM-DD' (key for daily counters)."""
    return now_local().strftime("%Y-%m-%d")


def local_dt(timestamp) -> datetime:
    return datetime.fromtimestamp(timestamp, LOCAL_TZ)


def fmt_dt(timestamp, fmt="%d %b %Y, %H:%M") -> str:
    """A Unix timestamp as local time, e.g. '08 Dec 2026, 21:30'."""
    return local_dt(timestamp).strftime(fmt)


def seconds_to_midnight() -> float:
    now = now_local()
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight - now).total_seconds()
