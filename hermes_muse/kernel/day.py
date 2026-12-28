"""The day context (1.0.16): one bounded, veiled timeline of what Muse knows between two times, and deterministic sense checks over it.

`context(k, start, end, now)` is for job runs only. It merges, through `calendar_view.span`, subscription renewals, renewals and trials from
mail, reminders (each occurrence of a series), annual dates, goal deadlines, visible meetings and trips into at most 30 rows
and 4000 characters of redacted titles. The veil is the check-ins': a row that names a Sensitive person or is private is out, and while the people
pages cannot be read every row is. Refs are the ids `checkins.scrub` and `checkins.live` reach, so forget works.

`hints` are facts for the model, never user text: each is {rule, refs, says}, `says` one plain line, and the model judges them, words
what it finds itself and may ignore them. A rule offered 10 times in 30 days and never cited is left out for 30 days (`meta.hint_stats`;
`reset_learning` clears it). Nothing is stored about the timeline itself.

`ponder_view` (1.0.17) is the same timeline for the ponder run, minus what a Briefing already said.
"""
import json
import logging
from datetime import datetime, time, timedelta

from ..host.sessions import redact
from . import calendar_view, claims, commitments, dated, goals, meetings, notifier, offers, pacing
from .common import D, H, clock_style, clock_text, local_midnight, patch

log = logging.getLogger(__name__)
ROWS, CHARS, TITLE, HINTS = 30, 4000, 80, 5
ALL_DAY = 12 * 3600
PACKED_TIMED, PACKED_HOURS, LIGHT_TIMED, LIGHT_HOURS = 5, 4, 1, 1  # a packed day: 5 timed things or 4 h of meetings; a light one: at most 1, under 1 h, no payment
PICK_AFTER, PICK_GAP, PICK_REPEAT, LIGHT = 7 * D, 3 * D, 30 * D, "light_day"  # a long-deferred item: waiting 7 days, one pick per 3 days, a ref once per 30
LATE_HOUR, SHORT_GAP, SOON, DEADLINE, IDLE, TRIP = 21, 10 * H, 36 * H, 2, 7, 30 * D
AWAY_KINDS = ("subscription", "renewal", "reminder", "meeting")  # what "falls while you are away" is about
STATS, STAT_WINDOW, STAT_OFFERED, STAT_PAUSE = "hint_stats", 30 * D, 10, 30 * D
RULES = ("short_night", "away", "overlap", "tight", "stacked", "unprepared", "deadline_near")


def _line(value, limit=TITLE):
    return " ".join(redact(str(value or "")).split())[:limit]


def _ref(i):
    prefix = {"reminder": "commitment:", "date": "annual_date:"}.get(i["kind"], "")
    return prefix + i["ref"]


def _gather(k, start, end, now, tz):
    """The veiled, sorted internal rows of [start, end) plus the trip rows around it (for `away`)."""
    first = datetime.fromtimestamp(start, tz).date()
    after = datetime.fromtimestamp(end - 1, tz).date() + timedelta(days=1)
    ok = claims.offerable(k)
    visible = lambda i: not claims.sensitive(i["title"]) and ok({"payload": {"subject": i["title"]}}) is True
    rows = []
    for i in calendar_view.span(k, first, after, now, ("meeting", "travel")):  # no open loops: a check-in never lists them (T29)
        at = i.get("at")
        if at is None and i["time"]:
            at = datetime.combine(i["date"], datetime.strptime(i["time"], "%H:%M").time(), tz).timestamp()
        if (at is not None and not start <= at < end) or not visible(i):
            continue
        flags = {"timed"} if at is not None else set()
        flags |= {"important"} if i.get("important") else set()
        flags |= {"in_person"} if i.get("in_person") else set()
        flags |= {"money"} if i["kind"] in ("subscription", "renewal") else set()
        rows.append({"ref": _ref(i), "kind": i.get("travel") or i["kind"], "title": _line(i["title"]), "at": at, "end": i.get("end"), "day": i["date"],
                     "flags": flags, "prepped": i.get("prepped"), "src": i})
    rows.sort(key=lambda r: (r["day"], r["at"] or 0, r["title"].casefold(), r["ref"]))
    trips = sorted((i for i in calendar_view.travel_items(k, first - timedelta(days=30), after + timedelta(days=30), now, tz) if visible(i)),
                   key=lambda i: i["at"])
    return rows, trips


def _mark(k, rows, trips, now, tz):
    """Facts only code knows: `away` (between a departure and its return), whether a departure has a notice, idle days of a goal deadline."""
    for d in (t for t in trips if t["travel"] == "departure"):
        back = next((t for t in trips if t["travel"] == "return" and d["at"] < t["at"] <= d["at"] + TRIP), None)
        if not back or any(t["travel"] == "departure" and d["at"] < t["at"] < back["at"] for t in trips):  # another departure between: the pairing is unclear
            continue
        for r in rows:
            if r["kind"] not in AWAY_KINDS:
                continue
            inside = d["at"] < r["at"] < back["at"] if r["at"] is not None else d["date"] < r["day"] < back["date"]
            if inside:
                r["flags"].add("away")
                r["trip"] = f"{d['date'].strftime('%a %d %b')} to {back['date'].strftime('%a %d %b')}"
    if any(r["kind"] == "departure" for r in rows):
        told = {e for n in k.store.query("notice", since=now - 3 * D) if n["state"] in notifier.LIVE for e in n["payload"].get("evidence") or ()}
        for r in rows:
            if r["kind"] == "departure":
                r["prepped"] = r["ref"] in told
    for r in rows:
        if r["kind"] == "goal":
            try:
                r["idle"] = (now - goals.activity(goals.read(k.home, r["ref"])[0])) / D
            except (OSError, ValueError, TypeError):  # an unreadable or missing goal file is no idle claim
                r["idle"] = None


def _clock(t, tz, style=None):
    return clock_text(datetime.fromtimestamp(t, tz), style)


def _name(r):
    return f'"{r["title"][:50]}"'


def _prep_due(r, now, tz):
    """Whether a prep should already exist: an important meeting inside its prep lead window, an in-person one inside its pack lead (the evening
    before, 18:00, when it starts before 10:00), a departure once its evening-before notice time (18:00) is past."""
    eve = lambda hour: datetime.combine(datetime.fromtimestamp(r["at"], tz).date() - timedelta(days=1), time(hour), tz).timestamp()
    if r["kind"] != "meeting":
        return now >= eve(dated.LEADS["departure"][0][1])
    if "in_person" in r["flags"] and now >= (eve(meetings.EVENING[0]) if datetime.fromtimestamp(r["at"], tz).hour < meetings.EARLY else r["at"] - meetings.PACK_LEAD):
        return True
    return "important" in r["flags"] and now >= r["at"] - meetings.LEAD


def hints(rows, now, tz, skip=(), style=None):
    """Sense checks over internal rows (see `_gather`), at most 5, as [{rule, refs, says}]. They point; they never word a finding."""
    found, timed = [], [r for r in rows if r["at"] is not None]

    def add(rule, refs, says):
        if rule not in skip:
            found.append({"rule": rule, "refs": list(dict.fromkeys(refs)), "says": says[:240]})

    for a in timed:  # something ends late, then a timed item the next morning under 10 hours on
        stop = a["end"] or (a["at"] if a["kind"] == "return" else None)
        if stop and datetime.fromtimestamp(stop, tz).hour >= LATE_HOUR:
            b = next((b for b in timed if b is not a and b["kind"] in ("meeting", "departure") and stop < b["at"] < stop + SHORT_GAP
                      and datetime.fromtimestamp(b["at"], tz).date() > datetime.fromtimestamp(stop, tz).date()), None)
            if b:
                add("short_night", [a["ref"], b["ref"]], f"{_name(a)} ends {_clock(stop, tz, style)} and {_name(b)} is at {_clock(b['at'], tz, style)} the next day: "
                    f"{int((b['at'] - stop) // H)}h{int((b['at'] - stop) % H // 60):02d} between")
    for r in rows:
        if "away" in r["flags"]:
            add("away", [r["ref"]], f"{_name(r)} falls on {r['day'].strftime('%a %d %b')}, while the user is away ({r['trip']})")
    point = [r for r in timed if r["kind"] in ("meeting", "reminder", "departure")]
    for i, b in enumerate(point):
        for a in point[:i]:
            stop = a["end"] or a["at"]
            if b["at"] < stop and (not b["end"] or min(stop, b["end"]) - b["at"] >= meetings.OVERLAP):
                add("overlap", [a["ref"], b["ref"]], f"{_name(b)} at {_clock(b['at'], tz, style)} falls inside {_name(a)} ({_clock(a['at'], tz, style)}-{_clock(stop, tz, style)})")
            elif a["end"] and 0 <= b["at"] - a["end"] < meetings.PREP_GAP and ("important" in b["flags"] or b["kind"] == "reminder"):
                add("tight", [a["ref"], b["ref"]], f"only {int((b['at'] - a['end']) // 60)} min between {_name(a)} and {_name(b)} at {_clock(b['at'], tz, style)}")
    days = {}
    for r in rows:
        days.setdefault(r["day"], []).append(r)
    for day, rs in sorted(days.items()):
        if len(rs) >= 3 and any("money" in r["flags"] for r in rs):
            add("stacked", [r["ref"] for r in rs][:6], f"{len(rs)} things on {day.strftime('%a %d %b')}, at least one of them a payment")
    for r in timed:
        if r["kind"] in ("meeting", "departure") and r["prepped"] is False and now <= r["at"] <= now + SOON and _prep_due(r, now, tz):
            add("unprepared", [r["ref"]], f"{_name(r)} is at {_clock(r['at'], tz, style)} on {r['day'].strftime('%a %d %b')} and nothing is prepared for it yet")
    today = datetime.fromtimestamp(now, tz).date()
    for r in rows:
        if r["kind"] == "goal" and 0 <= (r["day"] - today).days <= DEADLINE and (r.get("idle") or 0) >= IDLE:
            add("deadline_near", [r["ref"]], f"the deadline of {_name(r)} is {r['day'].strftime('%a %d %b')} and there has been no activity for {int(r['idle'])} days")
    order = {rule: n for n, rule in enumerate(RULES)}
    return sorted(found, key=lambda h: order[h["rule"]])[:HINTS]


def _off(k, now):
    return {rule for rule, s in (k.store.meta(STATS, {}) or {}).items() if s.get("off_until", 0) > now}


def _public(r, tz):
    at = datetime.fromtimestamp(r["at"], tz).isoformat(timespec="minutes") if r["at"] is not None else r["day"].isoformat()
    end = {"end": datetime.fromtimestamp(r["end"], tz).isoformat(timespec="minutes")} if r["end"] else {}
    return {"ref": r["ref"], "kind": r["kind"], "at": at, **end, "title": r["title"], "flags": sorted(r["flags"])}


def context(k, start, end, now):
    """{rows, hints} of the veiled timeline in [start, end) (epoch seconds) for a job run. Rows are the first 30 in time order that fit
    4000 characters; each hint cites refs that are among them."""
    tz = k.tz()
    rows, trips = _gather(k, start, end, now, tz)
    _mark(k, rows, trips, now, tz)
    kept, size = [], 0
    for r in rows[:ROWS]:
        size += len(json.dumps(_public(r, tz), ensure_ascii=False))
        if size > CHARS:
            break
        kept.append(r)
    kinds = {r["ref"]: r["kind"] for r in kept}
    # shortcut: "in_brief" is true for any meeting-to-meeting hint while the Calendar line has something to say, not pair by pair
    told = meetings.guard(k, start, end) is not None
    out = []
    for h in hints(kept, now, tz, _off(k, now), clock_style(k.home)):
        refs = [x for x in h["refs"] if x in kinds]
        if refs:
            out.append({**h, "refs": refs, **({"in_brief": True} if told and h["rule"] in ("overlap", "tight") and {kinds[x] for x in refs} == {"meeting"} else {})})
    return {"rows": [_public(r, tz) for r in kept], "hints": out}


def ponder_view(k, now):
    """{day, hints} for the ponder run (Store only, no model run of its own): the next 36 hours, minus what a Briefing of the last 24 h already
    said: rows and hints on a ref its findings cited or its numbered follow-ups listed, and, while one is out, the hints its Calendar line covers."""
    said, told = set(), False
    for e in k.store.query("notice", since=now - D):
        p = e["payload"]
        if p.get("topic") == notifier.BRIEF_TOPIC and e["state"] in notifier.LIVE:
            told = True
            said |= {x for x in (*(p.get("evidence") or ()), *(p.get("followups") or ())) if not x.startswith("briefing:")}
    found = context(k, now, now + 36 * H, now)
    rows = [r for r in found["rows"] if r["ref"] not in said]
    out = [h for h in found["hints"] if not said & set(h["refs"]) and not (told and h.get("in_brief"))]
    return {name: v for name, v in (("day", rows), ("hints", out)) if v}


def offered(k, found, now):
    """A packet carried these hints (call inside its transaction): a rule offered STAT_OFFERED times in 30 days and never cited rests 30 days."""
    with k.store.atomic():
        stats = dict(k.store.meta(STATS, {}) or {})
        for rule in {h["rule"] for h in found}:
            s = stats.get(rule) or {}
            if now - s.get("since", 0) > STAT_WINDOW:
                s = {"since": now, "offered": 0, "cited": 0, "off_until": s.get("off_until", 0)}
            s = {**s, "offered": s.get("offered", 0) + 1}
            if s["offered"] >= STAT_OFFERED and not s.get("cited"):
                s = {"since": now, "offered": 0, "cited": 0, "off_until": now + STAT_PAUSE}
            stats[rule] = s
        k.store.set_meta(STATS, stats)


def acted(k, ref, now):
    """The user changed or finished `ref` (a commitment): count it once, for the hints that cited it in a Briefing delivered in the last 24 h.
    shortcut: only a commitment that already existed can be tied to a finding; a new one made on an offer cannot, so it is not counted."""
    with k.store.atomic():
        for e in k.store.query("notice", state="sent", since=now - D):
            p = e["payload"]
            todo = [r for r, refs in (p.get("hint_rules") or {}).items() if ref in refs and r not in (p.get("hint_acted") or ())]
            if todo and (p.get("sent_at") or e["state_since"]) >= now - D:
                patch(k.store, e["id"], reason="hint_acted", now=now, payload={"hint_acted": [*(p.get("hint_acted") or ()), *todo]})
                stats = dict(k.store.meta(STATS, {}) or {})
                for rule in todo:
                    s = stats.get(rule) or {"since": now, "offered": 0, "cited": 0}
                    stats[rule] = {**s, "acted": s.get("acted", 0) + 1}
                k.store.set_meta(STATS, stats)


def cited(k, found, refs, now):
    """A run's findings cited `refs`: count it for each rule whose hint shares one."""
    with k.store.atomic():
        stats = dict(k.store.meta(STATS, {}) or {})
        for rule in {h["rule"] for h in found if set(h["refs"]) & set(refs)}:
            s = stats.get(rule) or {"since": now, "offered": 0, "cited": 0}
            stats[rule] = {**s, "cited": s.get("cited", 0) + 1}
        k.store.set_meta(STATS, stats)


def load(k, now):
    """{level: packed|normal|light, timed, hours} of the whole local day (1.0.24), meetings already over included: meetings, timed reminders due
    and departures, counted from Store rows and never named, so private and Sensitive ones count as busy. packed: 5 timed things or 4 h of
    meetings; light: at most 1, under 1 h and no payment. An event of 12 h or more is an all-day one (rows do not keep the flag) and counts for
    nothing; a reminder made from a meeting's own offer (origin offer, due up to 2 h before it) is that meeting, not a second thing.
    shortcut: a series counts by its current occurrence only and overlapping meetings add up, upgrade if packed fires too often."""
    tz = k.tz()
    lo = local_midnight(now, tz)
    hi = pacing.tomorrow(now, tz).timestamp()
    seen = [p for e in k.store.query("meeting", state=("upcoming", "done")) if lo <= (p := e["payload"])["start"] < hi and (p["end"] or p["start"]) - p["start"] < ALL_DAY]
    hours = sum(max(0, (p["end"] or p["start"]) - p["start"]) for p in seen) / H
    prep = lambda c: c["payload"].get("origin") == "offer" and any(0 <= p["start"] - c["payload"]["due_at"] <= 2 * H for p in seen)
    due = [e for e in k.store.query("commitment", state="open")
           if e["payload"].get("timed") and not e["payload"].get("forgotten") and lo <= (e["payload"].get("due_at") or -1) < hi and not prep(e)]
    day = datetime.fromtimestamp(lo, tz).date()
    left = [t for t in calendar_view.travel_items(k, day, day + timedelta(days=1), now, tz) if t["travel"] == "departure"]
    timed = len(seen) + len(due) + len(left)
    money = any(i["kind"] in ("subscription", "renewal") for i in calendar_view.span(k, day, day + timedelta(days=1), now))
    level = "packed" if timed >= PACKED_TIMED or hours >= PACKED_HOURS else "light" if timed <= LIGHT_TIMED and hours < LIGHT_HOURS and not money else "normal"
    return {"level": level, "timed": timed, "hours": hours}


def safe_load(k, now):
    """`load`, failing open: any error is logged and the day counts as normal (nothing is held or added)."""
    try:
        return load(k, now)
    except Exception as exc:  # a calendar or store read must never stop a delivery or a Briefing
        log.warning("Muse day load skipped: %s", type(exc).__name__)
        return {"level": "normal", "timed": 0, "hours": 0.0}


def busy_line(found):
    return f"Busy one today \u2014 {found['timed']} things on, so I'll keep the small stuff for tomorrow."


def _next_hour(k, now, tz):
    """The time offered on a quiet day: the next full hour at least 2 h ahead inside the waking window, or the learned hour when that is later
    today; None when today has no such time left."""
    from .common import preferences
    prefs = preferences(k.home)
    at = datetime.fromtimestamp(now + 2 * H, tz)
    at = (at + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0) if at.minute or at.second else at.replace(microsecond=0)
    learned = commitments.learned_hour(k)
    if learned is not None and datetime.fromtimestamp(now, tz).hour < learned:
        at = max(at, at.replace(hour=learned, minute=0))
    if at.date() != datetime.fromtimestamp(now, tz).date() or not notifier.awake(prefs, at):
        return None
    return at.timestamp()


def light_pick(k, now):
    """On a light day, {line, items, ref} for the oldest open undated commitment (else the oldest active idea) that has waited 7 days:
    a last chance, since these expire at 14. Not Sensitive, private or naming a hidden person; one pick per 3 days, a ref once per 30
    (`meta.light_day`, written by `picked` once the Briefing exists). None when there is nothing to pick."""
    memo = k.store.meta(LIGHT, {}) or {}
    if now - memo.get("at", 0) < PICK_GAP:
        return None
    recent, ok, tz = {r for r, at in (memo.get("refs") or {}).items() if now - at < PICK_REPEAT}, claims.offerable(k), k.tz()

    def pool(kind, state, field, undated=False):
        rows = [e for e in k.store.query(kind, state=state) if e["id"] not in recent and not e["payload"].get("forgotten") and not e["payload"].get("private")
                and now - e["payload"].get("created", now) >= PICK_AFTER and not (undated and e["payload"].get("due_at") is not None)
                and not claims.sensitive(e["payload"].get(field) or "") and ok({"payload": {"subject": e["payload"].get(field) or ""}}) is True]
        return sorted(rows, key=lambda e: (e["payload"]["created"], e["id"]))
    for kind, state, field in (("commitment", "open", "what"), ("idea", "active", "title")):
        for e in pool(kind, state, field, kind == "commitment")[:1]:
            p, title = e["payload"], _line(e["payload"].get(field), 60)
            days, at = int((now - p["created"]) // D), _next_hour(k, now, tz)
            if not title:
                continue
            items = [{"do": "move" if kind == "commitment" else "remind", "args": {"what": title, "due_at": at, "timed": True, **({"commitment": e["id"], "was": None} if kind == "commitment" else {})}}] if at else []
            items = offers.labeled(items, now, tz, clock_style(k.home))[:-1] if items else []
            line = f'Quiet day today. "{title}" has been waiting {days} days.' + (" Want to get it done today?" if at else "")
            return {"line": line, "items": [*items, offers.NONE], "ref": e["id"]}
    return None


def picked(k, picks, now):
    """The Briefing carrying these picks exists: remember them (the 3-day and 30-day rules)."""
    if picks:
        with k.store.atomic():
            memo = k.store.meta(LIGHT, {}) or {}
            refs = {r: at for r, at in (memo.get("refs") or {}).items() if now - at < PICK_REPEAT}
            k.store.set_meta(LIGHT, {"at": now, "refs": {**refs, **{p["ref"]: now for p in picks}}})
