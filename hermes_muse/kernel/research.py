"""Project research track stored as user-only `research` metadata in the GOAL.md header (no Store migration).

Stored fields: {weekday, every_days, hour, next_at, last_at, last_due, runs, tried_at}. Cadence is either
weekly (`weekday` 0-6, Monday 0) or interval (`every_days` 1-30), never both; `hour` 0-23 defaults to 9 and
all times are local wall-clock times in the profile timezone (built from local date/time components, so DST
changes keep the same local hour). `run_now` sets `next_at` to now without changing the cadence; `None`
stops the track and the goal stays. `normalize` validates and schedules a user update, `advance` records one
finished research run and schedules the next check, `due` tells whether `next_at` has arrived.
"""
from datetime import datetime, timedelta

from .common import H

FIELDS = ("weekday", "every_days", "hour", "run_now")
META_FIELDS = ("weekday", "every_days", "hour", "next_at", "last_at", "last_due", "runs", "tried_at")
DEFAULT_HOUR = 9
MAX_PER_PERIOD = 4
RETRY_GAP = 6 * H


def _valid(value, low, high):
    return type(value) is int and low <= value <= high


def _int(value, field, low, high):
    if value is None:
        return None
    if not _valid(value, low, high):
        raise ValueError(f"research.{field} must be an integer {low}-{high}")
    return value


def _next_after(kind, step, hour, after, tz):
    """Next local wall-clock occurrence of the cadence strictly after `after` (DST-safe)."""
    day = datetime.fromtimestamp(after, tz).date()
    if kind == "weekday":
        day += timedelta(days=(step - day.weekday()) % 7)
    at = datetime(day.year, day.month, day.day, hour, tzinfo=tz).timestamp()
    if at > after:
        return at
    day += timedelta(days=7 if kind == "weekday" else step)
    return datetime(day.year, day.month, day.day, hour, tzinfo=tz).timestamp()


def normalize(value, now, tz, current=None):
    """Validated stored research metadata for a user update; None stops the track (the goal stays)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f"research must be an object; fields: {', '.join(FIELDS)}")
    extra = sorted(set(value) - set(FIELDS))
    if extra:
        raise ValueError(f"research.{extra[0]} is not a field; fields: {', '.join(FIELDS)}")
    weekday = _int(value.get("weekday"), "weekday", 0, 6)
    every_days = _int(value.get("every_days"), "every_days", 1, 30)
    hour = _int(value.get("hour"), "hour", 0, 23)
    run_now = value.get("run_now")
    if run_now is not None and type(run_now) is not bool:
        raise ValueError("research.run_now must be true or false")
    if weekday is not None and every_days is not None:
        raise ValueError("research takes weekday or every_days, not both")
    cur = current if isinstance(current, dict) else {}
    if weekday is not None:
        kind, step = "weekday", weekday
    elif every_days is not None:
        kind, step = "every_days", every_days
    elif _valid(cur.get("weekday"), 0, 6):
        kind, step = "weekday", cur["weekday"]
    elif _valid(cur.get("every_days"), 1, 30):
        kind, step = "every_days", cur["every_days"]
    else:
        raise ValueError("research needs weekday (0-6) or every_days (1-30)")
    if hour is None:
        hour = cur.get("hour") if _valid(cur.get("hour"), 0, 23) else DEFAULT_HOUR
    same = ((kind == "weekday" and cur.get("weekday") == step and cur.get("every_days") is None)
            or (kind == "every_days" and cur.get("every_days") == step and cur.get("weekday") is None))
    kept = cur.get("next_at")
    if run_now is True:
        next_at = now
    elif same and cur.get("hour") == hour and type(kept) in (int, float) and kept > now:
        next_at = kept
    else:
        next_at = _next_after(kind, step, hour, now, tz)
    return {"weekday": step if kind == "weekday" else None,
            "every_days": step if kind == "every_days" else None,
            "hour": hour, "next_at": next_at, "last_at": cur.get("last_at"),
            "last_due": cur.get("last_due"), "runs": cur.get("runs") or 0, "tried_at": cur.get("tried_at")}


def advance(current, now, tz):
    """One finished research run: record it and schedule the next check from the cadence after the due time."""
    if not isinstance(current, dict):
        raise ValueError("research needs weekday (0-6) or every_days (1-30)")
    weekday, every = current.get("weekday"), current.get("every_days")
    if _valid(weekday, 0, 6) and every is None:
        kind, step = "weekday", weekday
    elif _valid(every, 1, 30) and weekday is None:
        kind, step = "every_days", every
    else:
        raise ValueError("research needs weekday (0-6) or every_days (1-30)")
    hour = current.get("hour") if _valid(current.get("hour"), 0, 23) else DEFAULT_HOUR
    due_at = current.get("next_at")
    after = due_at if type(due_at) in (int, float) and due_at == due_at else now
    return {"weekday": step if kind == "weekday" else None,
            "every_days": step if kind == "every_days" else None,
            "hour": hour, "next_at": _next_after(kind, step, hour, after, tz),
            "last_at": now, "last_due": due_at, "runs": (current.get("runs") or 0) + 1, "tried_at": None}


def due(meta, now):
    """True when the research track has a scheduled check at or before now."""
    return (isinstance(meta, dict) and type(meta.get("next_at")) in (int, float)
            and meta["next_at"] <= now)
