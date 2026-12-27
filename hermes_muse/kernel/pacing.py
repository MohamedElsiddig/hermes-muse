"""Pacing: how often notices a model wrote may interrupt, on top of each notice's own gate.

Model-category notices share a daily cap (`daily_max`, one kept back until RESERVE_HOUR), a minimum gap between
messages, a bundle size, and wait while the user is in a conversation. Urgent notices skip all of it within
`urgent_per_day`; one sent past the cap borrows from tomorrow's (`meta.pacing_debt`). Code topics (reminders, dates,
the brief, health) neither wait nor count. A scheduled check-in counts toward `daily_max` but is not held by it, by
`min_gap_minutes` or by the evening reserve; only the typing delay still applies to it. On a packed day (kernel.day.load) the
nice-to-know ones (`nice`: delight, connection) wait for tomorrow, within their lifetime.
"""
from datetime import datetime, timedelta

from . import candidates, notifier
from .common import local_day, local_midnight

DEBT = "pacing_debt"  # {local day: model notices already borrowed from that day}
RESERVE_HOUR = 18
ACTIVE, PRESENCE_DEFER = 600, 900
PRESENCE_HOLDS = 4  # then presence no longer holds that notice: someone always at a client still hears it
NICE = ("delight", "connection")  # the only types a packed day holds (1.0.24): nice to know, never needed today
DELIVERED = (*notifier.SPENT, "closed_unknown")


def code(p):
    return notifier.category(p) not in notifier.PACED


def awaited(p):
    """Work the user is waiting on: an assignment, an `awaited` notice, a question tied to a goal or assignment. A
    scheduled check-in is typed `awaited` only for its place in a bundle: it is not work someone asked for (Check In
    Now is urgent and asked)."""
    return (notifier.category(p) == "assignment" or p.get("type") == "awaited" and notifier.category(p) != "checkin"
            or p.get("kind") == "ask" and bool(p.get("goal_id") or p.get("assignment_id")) or bool(p.get("due_soon")))


def exempt(p):
    """Skips the daily cap, gap, reserve, typing delay and cooldowns. Awaited work still fills a bundle (`code` is the
    one that does not)."""
    return code(p) or awaited(p)


def nudge(p):
    """A people nudge (kernel.touch): a code note, so no cap, gap or cooldown, but nice to know all the same."""
    return bool(p.get("nudge")) and code(p) and p.get("priority") != "urgent"


def nice(p):
    """A notice that is only nice to know: a people nudge, or a model one of type delight or connection, not urgent, not a scheduled check-in or meeting prep."""
    return nudge(p) or (not exempt(p) and bool(p.get("typed")) and p.get("type") in NICE and p.get("priority") != "urgent"
            and notifier.category(p) != "checkin" and p.get("meeting") != "prep")


def order(e):
    """Queue order: model notices by urgency, type and priority, then code notices; the longest waiting first."""
    p = e["payload"]
    rank = notifier.PRIORITIES.index(p["priority"]) if p.get("priority") in notifier.PRIORITIES else 2
    if code(p):
        return 9, rank, 0, e["state_since"], e["id"]
    kind = p.get("type") if p.get("typed") else {"assignment": "awaited", "goal": "goal"}.get(notifier.category(p), "alert")
    group = 0 if rank == 0 else candidates.TYPE_INTERRUPTION[kind]
    return group, rank, -(p.get("score") or 0), e["state_since"], e["id"]


def tomorrow(now, tz):
    return (datetime.fromtimestamp(now, tz) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def snapshot(store, prefs, now, tz):
    """Read once per claim: model notices delivered today (with today's debt), the last one's time, the last user message."""
    midnight = local_midnight(now, tz)
    rows = [e for e in store.query("notice", state=DELIVERED, since=min(midnight, now - prefs["min_gap_minutes"] * 60))
            if not exempt(e["payload"])]
    signals = store.query("signal", since=now - ACTIVE)
    # by the day it was sent: a late receipt or closed_unknown settles later (old rows have no dispatched_at)
    return {"count": sum((e["payload"].get("dispatched_at") or e["state_since"]) >= midnight for e in rows) + (store.meta(DEBT, {}) or {}).get(local_day(now, tz), 0),
            "last": max((e["payload"].get("dispatched_at") or 0 for e in rows), default=0),
            "signal": max((e["payload"].get("created") or 0 for e in signals), default=0)}


def hold(snap, p, prefs, now, tz, *, claimed=0, opened=False, presence=False, packed=False):
    """(reason, until) when this notice must wait, else None. `claimed`: model notices already in this message; they
    count against the cap. `opened`: one of them was not urgent, so it already passed the presence, gap and active-user
    holds for the message (an urgent one skips those and opens nothing). `packed`: today is a full day (kernel.day.load) and this is a `nice` one."""
    if p.get("priority") == "urgent":
        return None
    if exempt(p):  # code notices wait for nothing, but a nudge keeps a full day quiet
        return ("busy_day", tomorrow(now, tz).timestamp()) if packed else None
    scheduled = notifier.category(p) == "checkin" or p.get("meeting") == "prep"  # counted in daily_max, but its time is fixed (the user's check-in, the meeting): no cap, reserve or gap
    cap, used = prefs["daily_max"], snap["count"] + claimed
    if cap and not scheduled:
        if used >= cap:
            return "daily_max", tomorrow(now, tz).timestamp()
        evening = datetime.fromtimestamp(now, tz).replace(hour=RESERVE_HOUR, minute=0, second=0, microsecond=0)
        # nothing is kept back for an evening outside the waking window
        if cap >= 2 and used >= cap - 1 and now < evening.timestamp() and notifier.awake(prefs, evening):
            return "reserve", evening.timestamp()
    if packed:  # the caller checked `nice` and that tomorrow still falls inside its lifetime
        return "busy_day", tomorrow(now, tz).timestamp()
    if opened:
        return None
    if presence:
        return "presence_active", now + PRESENCE_DEFER
    if prefs["min_gap_minutes"] and not scheduled and snap["last"] + prefs["min_gap_minutes"] * 60 > now:
        return "min_gap", snap["last"] + prefs["min_gap_minutes"] * 60
    if snap["signal"] > now - ACTIVE:
        return "active_user", now + ACTIVE
    return None


def borrow(store, snap, prefs, claimed, now, tz):
    """An urgent notice past today's cap is paid for from tomorrow's, at most urgent_per_day of them."""
    if not prefs["daily_max"] or snap["count"] + claimed < prefs["daily_max"]:
        return
    today, day = local_day(now, tz), tomorrow(now, tz).date().isoformat()
    debt = {d: n for d, n in (store.meta(DEBT, {}) or {}).items() if d >= today}
    if debt.get(day, 0) >= prefs["urgent_per_day"]:
        return
    store.set_meta(DEBT, {**debt, day: debt.get(day, 0) + 1})
    return True
