"""The Briefing (pref `briefing`, default off): the daily brief and the check-ins as one message per slot, built from the Store.

Slots: morning (`briefing_time`, null = once the waking hours have opened, as the daily brief always was), an optional midday
one (`briefing_midday`, only when a follow-up falls due within 4 hours) and an optional evening one about tomorrow
(`briefing_evening`); `briefing_days` is daily or weekdays. Each slot drafts ONE code-category notice (topic muse-brief, key
briefing:<local day>:<slot>; the morning one is the daily brief it replaced: same key brief:<local day>, title and text), ordinary and exempt from
ordinary_per_day; quiet hours, blocked_topics and the other gates still apply, and `muse-deliver` delivers it unchanged.
The sections are the Store's alone: due and waiting goals, unanswered sent questions, one numbered Follow-ups line (what waits
on the user, from kernel.followups; the payload `followups` lists its refs in number order, so a reply "1 done" can act on
them) and running or waiting assignments. With `briefing_live` (and `proactive`) the check-in job first reads the user's live
sources (kernel.checkins), and its findings are appended; if that run does not answer within 20 minutes, or the job is off,
the code sections go alone. With nothing to say nothing is drafted (`briefing_all_clear` sends a short note instead). Preferences
are read first: a valid `briefing: false` returns 0 without querying the Store, an existing notice key for the slot
or an empty Briefing returns 0 even when metadata is invalid (the error is raised only when there is
something to draft).
"""
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from ..host.sessions import redact
from . import checks, common, followups, meetings, notifier, replies
from .common import D, H, local_day, one
from .store import keys

ASK_DAYS = 7 * D
ASK_LIMIT = 3
LABEL_MAX = 120
FOLLOWUPS = 9  # rows of the numbered Follow-ups line
META, WINDOW, LIVE_WAIT, SOON = "checkins", 3 * H, 20 * 60, 4 * H  # slot rows (live slots only), how long a set-time slot may be drafted, the wait for the live run
SLOTS = {  # name -> (time preference, title, notice life; None = the default)
    "morning": ("briefing_time", "Daily brief", None),
    "midday": ("briefing_midday", "Midday update", 6 * H),
    "evening": ("briefing_evening", "Heads-up for tomorrow", 14 * H),
}


def _label(value, limit=LABEL_MAX):
    return " ".join(redact(str(value or "")).split())[:limit]


def _at(when, today, tz):
    """How a follow-up's time reads after its title: nothing without one, else (overdue), today, tomorrow or in N days."""
    if when is None:
        return ""
    lead = (datetime.fromtimestamp(when, tz).date() - today).days
    return " (overdue)" if lead < 0 else " today" if lead == 0 else " tomorrow" if lead == 1 else f" in {lead} days"


def _sections(k, now, tz, refs=None):
    """The Store-only lines of one brief, in section order; the refs of its numbered Follow-ups are appended to `refs`, in number order."""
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
    rows = followups.items(k, now)[:FOLLOWUPS]
    if refs is not None:
        refs.extend(r["ref"] for r in rows)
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
        ("Follow-ups", [f"{n} {_label(r['title'])}{_at(r['when'], today, tz)}" for n, r in enumerate(rows, 1)]),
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


def _numbered(k, now, tz, refs, keep):
    """One numbered Follow-ups line of the rows `keep` accepts (their refs go to `refs`, in number order), as a section list."""
    rows = [r for r in followups.items(k, now) if keep(r)][:FOLLOWUPS]
    refs.extend(r["ref"] for r in rows)
    today = datetime.fromtimestamp(now, tz).date()
    return [f"Follow-ups: " + "; ".join(f"{n} {_label(r['title'])}{_at(r['when'], today, tz)}" for n, r in enumerate(rows, 1))] if rows else []


def _calendar(k, now, tz, slot):
    """F6: the Calendar line of the evening Briefing (tomorrow), or of the morning one (today) when there is no evening slot."""
    try:
        if slot == "morning" and common.preferences(k.home)["briefing_evening"] is not None:
            return []
    except ValueError:  # invalid preferences hold every notice anyway
        return []
    day = datetime.fromtimestamp(now, tz).date() + timedelta(days=slot == "evening")
    edge = lambda d: local_boundary(datetime.combine(d, time()), tz).timestamp()
    line = meetings.guard(k, max(now, edge(day)) if slot == "morning" else edge(day), edge(day + timedelta(days=1)))
    return [f"Calendar: {_label(line[0].upper() + line[1:], 400)}"] if line else []


def sections(k, now, tz, slot, refs, since=0):
    """The Store's lines of one Briefing slot. Midday: follow-ups falling due within 4 hours (none past the last slot, none a
    detector, question or reminder has already told in the last 2 days); evening: tomorrow's follow-ups. With `calendar_guard`, one
    Calendar line (kernel.meetings.guard) ends the evening sections, or the morning ones when there is no evening slot. The morning ones end with
    the Checks line (kernel.checks) when checks have readings."""
    if slot == "morning":
        lines = _sections(k, now, tz, refs) + _calendar(k, now, tz, slot)
        return lines + checks.line(k, now, bool(lines))
    if slot == "evening":
        day = datetime.fromtimestamp(now, tz).date() + timedelta(days=1)
        return _numbered(k, now, tz, refs, lambda r: r["when"] is not None and datetime.fromtimestamp(r["when"], tz).date() == day) + _calendar(k, now, tz, slot)
    from . import checkins  # checkins imports this module
    seen = checkins.told(k, now)
    return _numbered(k, now, tz, refs, lambda r: r["when"] is not None and since < r["when"] <= now + SOON and r["ref"] not in seen)


def heading(slot, day):
    return "Briefing" if slot == "now" else f"{SLOTS[slot][1]} — {day}"


def rows(k):
    return k.store.meta(META, {}) or {}


def enabled(prefs):
    """Names of the slots that are on: nothing without the master switch."""
    return tuple(name for name, (pref, *_rest) in SLOTS.items() if prefs["briefing"] and (name == "morning" or prefs[pref]))


def live(prefs):
    """Whether the check-in job reads live sources first (it answers to `proactive`, as the check-ins always did)."""
    return bool(prefs["briefing"] and prefs["briefing_live"] and prefs["proactive"])


def started(k, prefs, now):
    """[(name, row key, start)] of the enabled slots, on an active day, whose drafting window is open (yesterday's too, so a
    window that crosses midnight is still served). A set-time slot is open for 3 hours. A morning Briefing without a time is open
    while the user is awake and is keyed by the local day it is drafted on, as the daily brief always was (a window across midnight
    gives one at each end of the night)."""
    tz = k.tz()
    local = datetime.fromtimestamp(now, tz)
    out = []
    for day in (local.date() - timedelta(days=1), local.date()):
        for name in enabled(prefs):
            target = day + timedelta(days=1) if name == "evening" else day  # the night before an active day
            if prefs["briefing_days"] == "weekdays" and target.weekday() > 4:
                continue
            clock = prefs[SLOTS[name][0]]
            if clock is None:
                if day == local.date() and notifier.awake(prefs, local):
                    out.append((name, f"{day.isoformat()}:{name}", (common.opening(prefs, local) - timedelta(days=1)).timestamp()))
                continue
            start = local_boundary(datetime.combine(day, time(int(clock[:2]), int(clock[3:]))), tz).timestamp()
            if start <= now < start + WINDOW:
                out.append((name, f"{day.isoformat()}:{name}", start))
    return out


def next_brief(prefs, now, tz):
    """Profile-local ISO 8601 time of the next morning Briefing (seconds precision), or None when `briefing` is not on.
    Inside the waking window it is now; otherwise the next local window start, matching notifier.awake. A set time is the next
    such time that is not past."""
    if prefs.get("briefing") is not True:
        return None
    local = datetime.fromtimestamp(now, tz)
    if (clock := prefs.get("briefing_time")) is None:
        if not notifier.awake(prefs, local):
            local = common.opening(prefs, local)
        return local.isoformat(timespec="seconds")
    at = local.replace(hour=int(clock[:2]), minute=int(clock[3:]), second=0, microsecond=0)
    return (at if at > local else at + timedelta(days=1)).isoformat(timespec="seconds")


def compose(slot, day, lines, live_lines=()):
    """The notice text: the slot's heading, the code sections, then the live part."""
    return "\n".join([heading(slot, day), *lines, *live_lines])[:notifier.TEXT_MAX]


def draft(k, slot, day, text, refs, now, start, *, key=None, priority="ordinary", evidence=(), expires=None, extra=None):
    """One Briefing notice through the ordinary gates (caller holds the transaction). The morning one is exactly the old daily brief."""
    life = SLOTS.get(slot, (None, None, None))[2]
    return notifier.draft(k, text=text, priority=priority, title=SLOTS.get(slot, (0, "Briefing"))[1], topic=notifier.BRIEF_TOPIC, kind="tell",
                          notice_key=key or keys.briefing_notice_key(day, slot), evidence=evidence, now=now,
                          expires=expires or (max(now, start) + life if life else None),
                          extra={**({"followups": refs} if refs else {}), **(extra or {})} or None)


def since_of(k, day):
    """When the day's morning Briefing last moved (sent, or drafted): the last slot a midday one reports from; 0 without one."""
    e = one(k.store, "notice", keys.briefing_notice_key(day, "morning"))
    return e["state_since"] if e else 0


def _wants_live(k, prefs, now):
    """Whether the check-in job can be asked for the live part now: switched on, job installed and enabled, cost breaker open."""
    from . import checkins, ops  # both import this module
    job = live(prefs) and k.adapter.cron.job(checkins.JOB)
    return bool(job and job.get("enabled", True) and ops.held(k.store, "checkin", now) is None)


def due(k, now):
    """Tick step: draft each open Briefing slot's notice when it has something to say, for a live slot once its run answered or
    20 minutes passed (checkins.submit drafts the answered ones)."""
    tz = k.tz()
    try:
        prefs, prefs_error = common.preferences(k.home), None
    except ValueError as exc:
        prefs, prefs_error = None, exc
    if prefs is not None and not prefs["briefing"]:
        return 0
    # invalid metadata: only today's morning brief, and only once there is something to draft (then the error is raised)
    slots = started(k, prefs, now) if prefs else [("morning", f"{local_day(now, tz)}:morning", now)]
    n = 0
    for name, rowkey, start in slots:
        day = rowkey.split(":")[0]
        if one(k.store, "notice", keys.briefing_notice_key(day, name)):
            continue
        row = rows(k).get(rowkey) or {}
        if row.get("done_at"):
            continue
        if prefs and _wants_live(k, prefs, now) and now < (row.get("offered_at") or start) + LIVE_WAIT:
            continue  # the live run has the slot; its answer (or the 20 minutes) decides
        refs = []
        lines = sections(k, now, tz, name, refs, since_of(k, day) if name == "midday" else 0)
        if not lines and (name == "midday" or not (prefs and prefs["briefing_all_clear"])):
            continue
        if prefs is None:
            raise prefs_error
        if name == "morning" and not notifier.awake(prefs, datetime.fromtimestamp(now, tz)) and prefs["briefing_time"] is None:
            continue
        with k.store.atomic():
            key = keys.briefing_notice_key(day, name)
            if one(k.store, "notice", key) is not None:
                continue
            e = draft(k, name, day, compose(name, day, lines or ["Nothing needs you."]), refs, now, start)
            if not e.get("existing"):
                n += 1
                if rowkey in rows(k):  # a live slot that went out without its run
                    k.store.set_meta(META, {**rows(k), rowkey: {**row, "done_at": now, "fallback": True}})
    return n
