"""The Briefing (pref `briefing`, default off): the daily brief and the check-ins as one message per slot, built from the Store.

Slots: morning (`briefing_time`, null = once the waking hours have opened, as the daily brief always was), an optional midday
one (`briefing_midday`, only when a follow-up falls due within 4 hours) and an optional evening one about tomorrow
(`briefing_evening`); `briefing_days` is daily or weekdays. Each slot drafts ONE code-category notice (topic muse-brief, key
briefing:<local day>:<slot>; the morning one is the daily brief it replaced: same key brief:<local day>, title and text), ordinary and exempt from
ordinary_per_day; quiet hours, blocked_topics and the other gates still apply, and `muse-deliver` delivers it unchanged.
The sections are the Store's alone: due and waiting goals, unanswered sent questions, one numbered Follow-ups list under "On your list:", a line each (what waits
on the user, from kernel.followups; the payload `followups` lists its refs in number order, so a reply "1 done" can act on
them) and running or waiting assignments. With `briefing_live` (and `proactive`) the check-in job first reads the user's live
sources (kernel.checkins), and its findings are appended; if that run does not answer within 20 minutes, or the job is off,
the code sections go alone. With nothing to say nothing is drafted (`briefing_all_clear` sends a short note instead). Preferences
are read first: a valid `briefing: false` returns 0 without querying the Store, an existing notice key for the slot
or an empty Briefing returns 0 even when metadata is invalid (the error is raised only when there is
something to draft).
"""
import json
import re
import sqlite3
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from ..host.sessions import redact
from . import checks, common, day as daymod, followups, loops, meetings, notifier, offers, replies, routes, subscriptions
from .common import D, H, local_day, one
from .store import keys

ASK_DAYS = 7 * D
ASK_LIMIT = 3
LABEL_MAX = 120
FOLLOWUPS = 9  # rows of the numbered Follow-ups line
META, WINDOW, LIVE_WAIT, SOON = "checkins", 3 * H, 20 * 60, 4 * H  # slot rows (live slots only), how long a set-time slot may be drafted, the wait for the live run
WEEK, AHEAD, SOON_GOAL, CANDIDATES, PICKS, TITLES, FOCUS = 7 * D, 7, 14 * D, 5, 3, 3, "week_focus"  # the F5 Week block; FOCUS is its meta key
FOCUS_OPEN = {"commitment": ("open",), "goal": ("active", "waiting"), "open_loop": loops.OPEN}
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


WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# shortcut: English day and month names only (a title with no Latin letters, or one that writes the ISO date, counts as naming its day, so nothing English is appended to it); add words here when other languages are asked for
WORD_DAY = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|tonight)\b"
                      r"|\b(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\.?\s+\d", re.I)
MONTH_DAY = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b"
                       r"|\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.I)


def names_day(title, due, today):
    """Whether the title names the day it is due (`due`, a date): that day's weekday name, today or tomorrow when it is, or its month and day.
    A title in another script, or with the ISO date written in it, is taken as naming it (the English relative day would only be noise)."""
    if not re.search(r"[A-Za-z]", title) or due.isoformat() in title:
        return True
    for m in WORD_DAY.finditer(title):
        word = (m.group(1) or m.group(2)).lower()
        hit = due == today if word in ("today", "tonight") else due == today + timedelta(days=1) if word == "tomorrow" else word[:3] == WEEKDAYS[due.weekday()][:3]
        if hit:
            return True
    return any(((m.group(1) or m.group(4)).lower(), int(m.group(2) or m.group(3))) == (MONTHS[due.month - 1], due.day) for m in MONTH_DAY.finditer(title))


LEAD_IN = "On your list:"


def _follow_lines(rows, today, tz):
    """The numbered follow-ups, one per line, under a short lead-in. A title that already names its day gets no relative day after it
    (an overdue one still does; a title that names some other day keeps it); a row that carries its own date in the title gets the relative day in parentheses."""
    out = []
    for n, r in enumerate(rows, 1):
        at, title = _at(r["when"], today, tz), _label(r["title"])
        if at and at != " (overdue)":
            due = datetime.fromtimestamp(r["when"], tz).date()
            at = f" ({at.strip()})" if r.get("own_date") else "" if names_day(title, due, today) else at
        out.append(f"{n}. {title}{at}")
    return [LEAD_IN, *out] if out else []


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
        ("Assignments", [line for _, _, _, line in work]),
        *replies.section(k, now),
    ]
    # the numbered list sits after the first three sections (goals, waiting, questions); the rest follow it
    out = [f"{heading}: " + "; ".join(items) for heading, items in lines[:3] if items]
    return [*out, *_follow_lines(rows, today, tz), *(f"{heading}: " + "; ".join(items) for heading, items in lines[3:] if items)]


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
    return _follow_lines(rows, datetime.fromtimestamp(now, tz).date(), tz)


def live_focus(k, ref):
    """(entity, title) of a Focus pick that is still open and not forgotten, else None."""
    e = k.store.get(ref)
    if e is None or e["payload"].get("forgotten") or e["state"] not in FOCUS_OPEN.get(e["kind"], ()):
        return None
    return e, _label(e["payload"].get("what") or e["payload"].get("title") or "(untitled)")


def _tally(heading, titles):
    n = len(titles)
    return [f"{heading}: {n} ({'; '.join(titles[:TITLES])}{f'; +{n - TITLES} more' if n > TITLES else ''})"] if n else []


def _recent(k, kind, state, now):
    return [_label(e["payload"].get("what") or e["payload"].get("title") or "(untitled)")
            for e in k.store.query(kind, state=state, since=now - WEEK) if not e["payload"].get("forgotten") and not e["payload"].get("private")]


def _ahead(k, now, tz, today):
    """"Next 7 days": per day the follow-ups, dated items and annual dates falling on it, and (with meeting rows) the important meetings."""
    days, visible = {}, meetings._visible(k)
    for r in followups.items(k, now):
        if r["when"] is not None:
            days.setdefault(datetime.fromtimestamp(r["when"], tz).date(), []).append(_label(r["title"]))
    for e in sorted(k.store.query("meeting", state="upcoming"), key=lambda e: e["payload"]["start"]):
        p = e["payload"]
        if meetings.important(p) and visible(p):
            days.setdefault(datetime.fromtimestamp(p["start"], tz).date(), []).append(f"{_label(p['title'])} (meeting)")
    rows = [f"{d:%a %d %b}: " + ", ".join(t[:TITLES] + ([f"+{len(t) - TITLES}"] if len(t) > TITLES else []))
            for d, t in sorted(days.items()) if today <= d < today + timedelta(days=AHEAD)]
    return ["Next 7 days: " + "; ".join(rows)] if rows else []


def _candidates(k, now, overdue):
    """Up to 5 refs to focus on, in this order: overdue commitments, goal deadlines within 14 days, waiting goals, open loops."""
    near = sorted((e for e in k.store.query("goal", state=("active", "waiting"))
                   if e["payload"].get("deadline") is not None and e["payload"]["deadline"] <= now + SOON_GOAL),
                  key=lambda e: (e["payload"]["deadline"], e["id"]))
    waiting = sorted(k.store.query("goal", state="waiting"), key=lambda e: e["id"])
    refs = [e["id"] for e in overdue + near + waiting] + [r["ref"] for r in followups.items(k, now) if r["kind"] == "open_loop"]
    return [r for r in dict.fromkeys(refs) if live_focus(k, r)][:CANDIDATES]


def _plan(k, now, today):
    """(meta, overdue) of today's plan: the candidates are written once per plan day however many Briefings are built at once.
    `ignored` counts the plan days in a row whose Briefing went out and was never answered in the chat (the plan line then shows once)."""
    overdue = sorted((e for e in k.store.query("commitment", state="open")
                      if e["payload"].get("due_at") is not None and e["payload"]["due_at"] <= now and not e["payload"].get("forgotten")
                      and not e["payload"].get("private")),
                     key=lambda e: (e["payload"]["due_at"], e["id"]))
    with k.store.atomic():
        meta = k.store.meta(FOCUS) or {}
        if meta.get("week") != today.isoformat():
            cands = _candidates(k, now, overdue)
            note = one(k.store, "notice", keys.briefing_notice_key(meta["week"], "morning")) if meta.get("week") else None
            ignored = meta.get("ignored", 0) if not note or note["state"] != "sent" else 0 if (meta.get("chat") or {}).get("turns") else meta.get("ignored", 0) + 1
            meta = {"week": today.isoformat(), "cands": cands, "refs": cands[:PICKS], "at": now, "ignored": ignored}
            k.store.set_meta(FOCUS, meta)
    return meta, overdue


def week(k, now, tz, weekday):
    """The Week block of the morning Briefing (F5, code only): on `weekday` (Monday = 0) what was done and slipped in the last 7 days,
    the next 7 days and the numbered Focus candidates, the first PICKS pre-picked (*); on the other days of that week only the
    Focus titles. The candidates are written once per plan day to meta `week_focus` {week, cands, refs, at}, so the numbers the
    user answers ("focus 1 4 5", set_focus) are the numbers the notice showed however often the text is built."""
    today = datetime.fromtimestamp(now, tz).date()
    meta = k.store.meta(FOCUS) or {}
    if today.weekday() != weekday:
        picks = [live_focus(k, r) for r in meta.get("refs", ())] if now < meta.get("at", 0) + WEEK else []
        return ["Focus: " + "; ".join(p[1] for p in picks if p)] if any(picks) else []
    meta, overdue = _plan(k, now, today)
    past = [_label(e["payload"].get("title") or "(untitled)") for e in k.store.query("goal", state="active")
            if e["payload"].get("deadline") is not None and e["payload"]["deadline"] <= now]
    focus = [(n, live_focus(k, r)) for n, r in enumerate(meta["cands"], 1)]
    return [*_tally("Done in the last 7 days", _recent(k, "commitment", "done", now) + _recent(k, "goal", "done", now)),
            *_tally("Slipped", _recent(k, "commitment", "expired", now) + [_label(e["payload"].get("what")) for e in overdue] + past),
            *_ahead(k, now, tz, today),
            *(['Focus (reply "focus 1 4 5" to change; * is picked): ' + "; ".join(f"{'*' if r in meta['refs'] else ''}{n} {p[1]}" for (n, p), r
                                                                                  in zip(focus, meta["cands"]) if p)]
              if any(p for _, p in focus) else [])]


def set_focus(k, numbers, now, wait=None):
    """The one [Muse follow-ups] line for "focus 1 4 5" (followups.parse_focus): 1 to PICKS different numbers of the current plan's
    candidates replace the picks (None when there is no plan: the message is not a reply to anything). Applied by code in the user's own turn."""
    try:
        with k.store.atomic(wait=wait):
            meta = k.store.meta(FOCUS) or {}
            if not meta.get("cands") or now >= meta.get("at", 0) + WEEK:
                return None  # no Week block was sent: "focus 2" is only a sentence
            if not 1 <= len(numbers) <= PICKS or len(set(numbers)) != len(numbers) or not all(1 <= n <= len(meta["cands"]) for n in numbers):
                return (f"[Muse follow-ups] A focus is 1 to {PICKS} different numbers from the Week block's list (1 to {len(meta['cands'])}). "
                        "Nothing changed; tell the user in one line.")
            refs = [meta["cands"][n - 1] for n in numbers]
            k.store.set_meta(FOCUS, {**meta, "refs": refs})
    except sqlite3.OperationalError:
        return "[Muse follow-ups] Muse was busy, so nothing was applied. Tell the user in one line and ask them to send it again."
    titles = [p[1] for p in (live_focus(k, r) for r in refs) if p]
    return "[Muse follow-ups] Focus set: " + "; ".join(json.dumps(t[:80], ensure_ascii=False) for t in titles) + ". Confirm in one line; do not call tools for these."


def unfocus(k, ref):
    """Drop a forgotten entity from the Focus picks (IDs only)."""
    with k.store.atomic():
        meta = k.store.meta(FOCUS)
        if meta and ref in meta.get("refs", ()):
            k.store.set_meta(FOCUS, {**meta, "refs": [r for r in meta["refs"] if r != ref]})


def focus_rows(k, now):
    """The live Focus picks as check-in context rows {ref, title}; refs follow checkins.gather (a commitment `commitment:<id>`, a goal its slug).
    An open loop is never offered to a check-in (open loops are the companion's), so it is left out here though the Week block lists it."""
    meta = k.store.meta(FOCUS) or {}
    out = []
    for r in meta.get("refs", ()) if now < meta.get("at", 0) + WEEK else ():
        if (found := live_focus(k, r)) and found[0]["kind"] != "open_loop":
            e, title = found
            out.append({"ref": _ref(e), "title": title})
    return out


def _ref(e):
    """A Focus entity as a check-in context ref (a commitment `commitment:<id>`, a goal its slug)."""
    return f"commitment:{e['id']}" if e["kind"] == "commitment" else e["natural_key"]


def plan_day(now, tz, weekday):
    return weekday is not None and datetime.fromtimestamp(now, tz).weekday() == weekday


def plan_rows(k, now, tz, weekday):
    """The plan day's Focus candidates as check-in context rows {ref, title[, slipped]} for the live run (open loops are never offered to a
    check-in, so they are left out); [] on any other day. It writes the day's plan first, so these are the candidates the notice will show."""
    if not plan_day(now, tz, weekday):
        return []
    meta, overdue = _plan(k, now, datetime.fromtimestamp(now, tz).date())
    late = {e["id"] for e in overdue}
    out = []
    for r in meta["cands"]:
        if (found := live_focus(k, r)) and found[0]["kind"] != "open_loop":
            e, title = found
            out.append({"ref": _ref(e), "title": title,
                        **({"slipped": True} if e["id"] in late or e["kind"] == "goal" and (e["payload"].get("deadline") or now + 1) <= now else {})})
    return out


def pick(k, ref, value, now):
    """feedback(kind=focus): `useful` adds, `stop` removes one of the current plan's candidates (its number in the plan's list, or an entity id with or without its kind prefix)
    in the Focus picks (at most PICKS). Applied by code in the user's own turn."""
    if value not in ("useful", "stop"):
        raise ValueError("value must be useful (focus on it) or stop (take it off the focus) for kind=focus")
    with k.store.atomic():
        meta = k.store.meta(FOCUS) or {}
        if not meta.get("cands") or now >= meta.get("at", 0) + WEEK:
            raise ValueError("there is no week plan to change; the focus is set from the week plan")
        found = (meta["cands"][int(ref) - 1] if ref.isdigit() and 0 < int(ref) <= len(meta["cands"])
                 else next((c for c in meta["cands"] if ref in (c, c.split(":", 1)[-1])), None))  # the list's number, as "focus 1 4 5", or an id
        if not found or not live_focus(k, found):
            raise ValueError("kind=focus takes one of this week's focus candidates (its id from the week plan line)")
        refs = [r for r in meta["refs"] if r != found]
        if value == "useful":
            if found in meta["refs"]:
                return {"result": "unchanged", "focus": _titles(k, refs + [found])}
            if len(refs) >= PICKS:
                raise ValueError(f"the focus holds at most {PICKS}; take one off first (value=stop)")
            refs.append(found)
        elif found not in meta["refs"]:
            return {"result": "unchanged", "focus": _titles(k, refs)}
        k.store.set_meta(FOCUS, {**meta, "refs": refs})
    return {"result": "recorded", "focus": _titles(k, refs)}


def _titles(k, refs):
    return [p[1] for p in (live_focus(k, r) for r in refs) if p]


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


def sections(k, now, tz, slot, refs, since=0, weekday=None, picks=None, more=False):
    """The Store's lines of one Briefing slot. Midday: follow-ups falling due within 4 hours (none past the last slot, none a
    detector, question or reminder has already told in the last 2 days); evening: tomorrow's follow-ups. The morning one adds
    the Week block when `weekday` (`briefing_weekly`) is set. With `calendar_guard`, one Calendar line (kernel.meetings.guard)
    ends the evening sections, or the morning ones when there is no evening slot. The morning ones end with the Checks line
    (kernel.checks) when checks have readings, then (1.0.24) the busy-day line on a packed day, or on a light one a single long-deferred
    item whose buttons go into `picks` (a list; the caller adds them to the notice and calls `day.picked`). Neither is added to an otherwise
    empty Briefing unless `more` (the caller has other content, or sends an all-clear): they never create a Briefing by themselves."""
    if slot == "morning":
        lines = _sections(k, now, tz, refs) + (week(k, now, tz, weekday) if weekday is not None else []) + _calendar(k, now, tz, slot) + subscriptions.brief_line(k, now, tz)
        lines += checks.line(k, now, bool(lines))
        if not (lines or more):
            return lines
        found = daymod.safe_load(k, now)
        if found["level"] == "packed":
            return lines + [daymod.busy_line(found)]
        pick = daymod.light_pick(k, now) if found["level"] == "light" and picks is not None else None
        if pick:
            picks.append(pick)
        return lines + ([pick["line"]] if pick else [])
    if slot == "evening":
        day = datetime.fromtimestamp(now, tz).date() + timedelta(days=1)
        return _numbered(k, now, tz, refs, lambda r: r["when"] is not None and datetime.fromtimestamp(r["when"], tz).date() == day) + _calendar(k, now, tz, slot)
    from . import checkins  # checkins imports this module
    seen = checkins.told(k, now)
    return _numbered(k, now, tz, refs, lambda r: r["when"] is not None and since < r["when"] <= now + SOON and r["ref"] not in seen)


OPENERS = {"now": "Here's your check-in:", "midday": "Midday check-in:", "evening": "Evening check-in:"}
NOTHING = "Nothing needs you {}."


def heading(slot, day, local=None):
    """The opener of the message. The morning one is a greeting by the local hour it is written at (before 12 morning, before 17
    afternoon, else evening) naming the weekday of `local`'s date (a window that crossed midnight is written on the next day), or of
    `day` without it; no date."""
    if slot == "morning":
        said = local.date() if local else datetime.strptime(day, "%Y-%m-%d")
        hour = local.hour if local else 0
        return f"Good {'morning' if hour < 12 else 'afternoon' if hour < 17 else 'evening'}. Here's your {said:%A}:"
    return OPENERS.get(slot) or f"{SLOTS[slot][1]} — {day}"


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
            if prefs["briefing_days"] == "weekdays" and target.weekday() not in prefs["work_days"]:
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


def compose(slot, day, lines, live_lines=(), local=None):
    """The notice text: the slot's heading, the code sections, then the live part."""
    return "\n".join([heading(slot, day, local), *lines, *live_lines])[:notifier.TEXT_MAX]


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
        refs, picks = [], []
        lines = sections(k, now, tz, name, refs, since_of(k, day) if name == "midday" else 0, prefs and prefs["briefing_weekly"], picks,
                         bool(prefs and prefs["briefing_all_clear"]))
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
            e = draft(k, name, day, compose(name, day, lines or [NOTHING.format("today" if name == "morning" else "right now"), *routes.gaps(k, now)],
                                                local=datetime.fromtimestamp(now, tz)), refs, now, start,
                      extra=({"offers": True, "offer_items": offers.merge(now, tz, *(p["items"] for p in picks))} if picks else None))
            if not e.get("existing"):
                daymod.picked(k, picks, now)
                n += 1
                if rowkey in rows(k):  # a live slot that went out without its run
                    k.store.set_meta(META, {**rows(k), rowkey: {**row, "done_at": now, "fallback": True}})
    return n
