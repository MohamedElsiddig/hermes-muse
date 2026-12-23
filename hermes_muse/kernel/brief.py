"""Opt-in daily brief: one code-built notice per local day from the Store only.

No model, no host reads and no calendar: the sections are due and waiting goals, unanswered sent questions, open
commitments due today or overdue, active annual dates on a lead day, and running or waiting assignments. The notice
(topic muse-brief, key brief:<local day>) is ordinary and exempt from ordinary_per_day, but quiet hours,
blocked_topics and the other gates still apply; `muse-deliver` delivers it unchanged. With `brief` off, outside the
waking window, or nothing to report, nothing is drafted. Preferences are read first: a valid `brief: false` returns 0
without querying the Store, and an existing notice key for the day (any state) or an empty brief returns 0 even when
metadata is invalid (the error is raised only when there is something to draft).
"""
from datetime import datetime, time, timedelta

from ..host.sessions import redact
from . import common, dates, notifier, replies
from .common import D, one
from .store import keys

ASK_DAYS = 7 * D
ASK_LIMIT = 3
LABEL_MAX = 120


def _label(value, limit=LABEL_MAX):
    return " ".join(redact(str(value or "")).split())[:limit]


def _when(lead):
    return "today" if lead == 0 else "tomorrow" if lead == 1 else f"in {lead} days"


def _sections(k, now, tz):
    """The Store-only lines of one brief, in section order."""
    due_goals = sorted((e for e in k.store.query("goal", state="active")
                        if e["payload"].get("deadline") is not None and e["payload"]["deadline"] <= now),
                       key=lambda e: (e["payload"]["deadline"], e["natural_key"]))
    waiting = sorted(k.store.query("goal", state="waiting"), key=lambda e: e["natural_key"])
    asks = []
    for e in k.store.query("notice", state="sent", since=now - ASK_DAYS):
        p = e["payload"]
        if p.get("kind") != "ask" or p.get("answer"):
            continue
        sent_at = p.get("sent_at") or e["state_since"]
        if sent_at >= now - ASK_DAYS:
            asks.append((sent_at, e["id"], _label(p.get("title") or p.get("text"), 100),
                         datetime.fromtimestamp(sent_at, tz).date().isoformat()))
    asks.sort(key=lambda row: (row[0], row[1]))
    asks = asks[:ASK_LIMIT]
    today = datetime.fromtimestamp(now, tz).date()
    today_midnight = datetime.combine(today, time.min, tzinfo=tz).timestamp()
    tomorrow_midnight = datetime.combine(today + timedelta(days=1), time.min, tzinfo=tz).timestamp()
    commitments = []
    for e in k.store.query("commitment", state="open"):
        p = e["payload"]
        due_at = p.get("due_at")
        if due_at is None or due_at >= tomorrow_midnight:
            continue
        commitments.append((due_at, e["id"], _label(p.get("what")), due_at < today_midnight))
    commitments.sort(key=lambda row: (row[0], row[1]))
    dated = []
    for e in k.store.query("annual_date", state="active"):
        p = e["payload"]
        leads = dates.LEADS.get(p.get("kind"))
        if leads is None:
            continue
        for year in (today.year, today.year + 1):
            occ = dates.occurrence(year, p["month"], p["day"])
            lead = (occ - today).days
            if lead in leads:
                dated.append((lead, _label(p.get("label")), e["id"], p.get("kind")))
                break
    dated.sort(key=lambda row: (row[0], row[1], row[2]))
    work = []
    for e in k.store.query("assignment", state=("running", "waiting")):
        p = e["payload"]
        goal = k.store.get(f"goal:{p.get('goal_id')}")
        title = (goal["payload"].get("title") if goal else None) or "(untitled)"
        line = f'{_label(p.get("executor"), 60)} for "{_label(title, 100)}" ({e["state"]})'
        work.append((e["state"], p.get("opened_at") or 0, e["id"], line))
    work.sort(key=lambda row: (row[0], row[1], row[2]))
    lines = [
        ("Goals due", [_label(e["payload"].get("title") or "(untitled)") for e in due_goals]),
        ("Waiting on you", [_label(e["payload"].get("title") or "(untitled)") for e in waiting]),
        ("Open questions", [f'"{label}" (sent {day})' for _, _, label, day in asks]),
        ("Commitments due", [what + (" (overdue)" if overdue else "") for _, _, what, overdue in commitments]),
        ("Dates", [f"{label}: {kind} {_when(lead)}" for lead, label, _, kind in dated]),
        ("Assignments", [line for _, _, _, line in work]),
        *replies.section(k, now),
    ]
    return [f"{heading}: " + "; ".join(items) for heading, items in lines if items]


def mentioned(k, goal, since):
    """Whether a brief written and sent at or after `since` listed this goal as due or waiting."""
    label = _label(goal["payload"].get("title") or "(untitled)")
    for e in k.store.query("notice", state="sent", since=since):
        p = e["payload"]
        if p.get("topic") != notifier.BRIEF_TOPIC or (p.get("verified_at") or 0) < since:
            continue
        for line in p["text"].split("\n"):
            heading, _, listed = line.partition(": ")
            if heading in ("Goals due", "Waiting on you") and label in listed.split("; "):
                return True
    return False


def next_brief(prefs, now, tz):
    """Profile-local ISO 8601 time of the next brief (seconds precision), or None when `brief` is not on.
    Inside the waking window it is now; otherwise the next local start_hour:00, matching notifier.awake."""
    if prefs.get("brief") is not True:
        return None
    local = datetime.fromtimestamp(now, tz)
    if not notifier.awake(prefs, local):
        opening = local.replace(hour=prefs["start_hour"], minute=0, second=0, microsecond=0)
        local = opening if opening > local else opening + timedelta(days=1)
    return local.isoformat(timespec="seconds")


def due(k, now):
    """Tick step: draft today's brief notice when enabled inside the waking window and there is something to say."""
    tz = k.tz()
    day = common.local_day(now, tz)
    try:
        prefs = common.preferences(k.home)
    except ValueError as exc:
        prefs, prefs_error = None, exc
    else:
        prefs_error = None
    if prefs is not None and prefs.get("brief") is not True:
        return 0
    key = keys.brief_notice_key(day)
    if one(k.store, "notice", key) is not None:
        return 0
    sections = _sections(k, now, tz)
    if not sections:
        return 0
    if prefs is None:
        raise prefs_error
    if not notifier.awake(prefs, datetime.fromtimestamp(now, tz)):
        return 0
    text = "\n".join([f"Daily brief — {day}", *sections])[:notifier.TEXT_MAX]
    with k.store.atomic():
        if one(k.store, "notice", key) is not None:
            return 0
        e = notifier.draft(k, text=text, priority="ordinary", title="Daily brief", topic=notifier.BRIEF_TOPIC,
                           kind="tell", notice_key=key, now=now)
        return 0 if e.get("existing") else 1
