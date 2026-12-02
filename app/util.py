"""Small helpers shared by the server. No Futu imports."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone


def parse_time_key(value) -> int:
    """Exchange wall-clock time, stored as if it were UTC seconds."""
    text = str(value).strip()
    if len(text) >= 19:
        dt = datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
    else:
        dt = datetime.strptime(text[:10], "%Y-%m-%d")
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def date_str(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")


def days_ago(n: int) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=n)
    return dt.strftime("%Y-%m-%d")


def week_start(ts: int) -> int:
    dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    monday = (dt - timedelta(days=dt.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(monday.timestamp())


def month_start(ts: int) -> int:
    dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    first = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return int(first.timestamp())


def json_safe(value):
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if hasattr(value, "item") and not isinstance(value, (bytes, str)):
        try:
            return json_safe(value.item())
        except Exception:
            return str(value)
    return value


def as_float(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number
