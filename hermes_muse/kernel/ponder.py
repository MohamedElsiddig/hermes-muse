"""Randomised daily ponder times: one pair of cron expressions per day and profile, in the waking window.

The pair is drawn from `PROACTIVE_PREFERENCES.md` (`[start_hour, end_hour)`, circular) at least 3 hours apart;
windows shorter than 6 hours keep the default schedule. Only the two owned ponder jobs' schedules change, and a
user-edited schedule stops randomisation for both. Meta `ponder_times` records the pair for the local day.
"""
import secrets

from ..locks import file_lock
from . import common

PONDER_KEYS = ("ponder-1", "ponder-2")
DEFAULTS = {"ponder-1": "17 9 * * *", "ponder-2": "42 15 * * *"}
META = "ponder_times"
MIN_GAP = 180  # minutes between the two runs
MIN_WINDOW = 360  # minutes; shorter windows keep the default schedule


def _window(prefs):
    if not isinstance(prefs, dict):
        return None
    hours = prefs.get("start_hour"), prefs.get("end_hour")
    if any(type(h) is not int for h in hours):
        return None
    if not (0 <= hours[0] <= 23 and 0 <= hours[1] <= 24):
        return None
    start, end = common.window(prefs)
    if start == end:
        return None
    return start, end - start if end > start else end - start + 1440


def pick(prefs, rng=secrets.randbelow):
    """Two cron expressions in the waking window at least MIN_GAP apart, earlier first; None when the window is too short."""
    window = _window(prefs)
    if window is None or window[1] < MIN_WINDOW:
        return None
    start, length = window
    # Separation is measured linearly within the waking window (not across midnight).
    first = rng(length - MIN_GAP)
    second = first + MIN_GAP + rng(length - first - MIN_GAP)
    out = []
    for offset in (first, second):
        hour, minute = divmod((start + offset) % 1440, 60)
        out.append(f"{minute} {hour} * * *")
    return dict(zip(PONDER_KEYS, out))


def _expr(job):
    schedule = (job or {}).get("schedule")
    return schedule.get("expr") if isinstance(schedule, dict) and schedule.get("kind") == "cron" else None


def _retry_plan(today, current):
    """Pending keys to claim from today's records, or None when either job no longer matches them."""
    if len(today) != len(PONDER_KEYS):
        return None
    meta, calls, marked = {}, [], 0
    for key in PONDER_KEYS:
        rec = today[key]
        expr = rec.get("expr")
        if not expr:
            return None
        status = rec.get("status")
        if status not in ("applied", "pending"):
            return None
        if current[key] == expr:
            meta[key] = rec if status == "applied" else {**rec, "status": "applied"}
            if status == "pending":
                marked += 1
        elif current[key] == rec.get("from"):
            meta[key] = rec if status == "applied" else {**rec, "status": "applied"}
            calls.append((key, expr))
        else:
            return None
    return {"meta": meta, "calls": calls, "marked": marked}


def _revert(k, key, day, expr):
    """Put one failed apply back to pending so the next tick retries the same pair."""
    with k.store.atomic():
        meta = k.store.meta(META, {})
        rec = meta.get(key) if isinstance(meta, dict) else None
        if isinstance(rec, dict) and rec.get("day") == day and rec.get("expr") == expr and rec.get("status") == "applied":
            k.store.set_meta(META, {**meta, key: {**rec, "status": "pending"}})


def tick(k, now):
    """Daily reschedule of the owned ponder jobs; one atomic claim, then host writes outside the transaction."""
    # reading the jobs, claiming and writing them is one step: a tick that saw half of another's writes repeats them
    with file_lock(k.home / "muse" / "mutations.lock"):
        return _reschedule(k, now)


def _reschedule(k, now):
    jobs = {key: k.adapter.cron.job(key) for key in PONDER_KEYS}
    if not all(jobs.values()):
        return {"applied": 0}
    current = {key: _expr(jobs[key]) for key in PONDER_KEYS}
    try:
        prefs = common.preferences(k.home)
    except ValueError:
        return {"applied": 0}
    day = common.local_day(now, k.tz())
    with k.store.atomic():
        meta = k.store.meta(META, {})
        records = {key: meta.get(key) if isinstance(meta, dict) and isinstance(meta.get(key), dict) else None
                   for key in PONDER_KEYS}
        today = {key: rec for key, rec in records.items() if rec and rec.get("day") == day}
        all_applied = len(today) == len(PONDER_KEYS) and all(rec.get("status") == "applied" for rec in today.values())
        if all_applied:
            applied_now = [current[key] == today[key]["expr"] for key in PONDER_KEYS]
            if all(applied_now) or not any(applied_now):
                # all equal: today is done; none equal: a concurrent claim has not written the host yet
                # (or both writes were lost; the next day's allowed `from` recovers that)
                return {"applied": 0}
        if all_applied or any(rec.get("status") == "pending" for rec in today.values()):
            plan = _retry_plan(today, current)
            if plan is None:
                return {"applied": 0}
            k.store.set_meta(META, plan["meta"])
            calls, applied = plan["calls"], plan["marked"]
        else:
            allowed = {key: {DEFAULTS[key]}
                       | ({rec["expr"]} if rec and rec.get("expr") else set())
                       | ({rec["from"]} if rec and rec.get("from") else set())
                       for key, rec in records.items()}
            if any(current[key] not in allowed[key] for key in PONDER_KEYS):
                return {"applied": 0}
            pair = pick(prefs)
            if pair is None:
                return {"applied": 0}
            k.store.set_meta(META, {key: {"day": day, "expr": pair[key], "status": "applied", "from": current[key]}
                                     for key in PONDER_KEYS})
            calls, applied = list(zip(PONDER_KEYS, (pair[key] for key in PONDER_KEYS))), 0
    for key, expr in calls:
        if k.adapter.cron.set_schedule(jobs[key]["id"], expr):
            applied += 1
        else:
            _revert(k, key, day, expr)
    return {"applied": applied}
