"""The Dashboard Calendar (1.0.4): one read-only function per screen. `span` is the merge over a window of local dates (1.0.16: also the
source of `day.context`); `month(k, ym, now)` merges what Muse already knows into one list
for a local month: subscription renewals (the only items with money, and the only source of the totals), F10 renewals and trials found
in mail (hidden when the `renewals` switch is off or an active subscription covers them), open reminders, annual dates and the Goal
`deadline` of open goals. Nothing is stored and nothing is written; the browser never computes a total, a date or a match.

An item is {id, kind, group, ref, title, date, time, state, overdue, actions, ...}. `ref` is the id the existing write routes take
(a follow-up ref, a goal slug or a subscription id); `kind` is subscription, renewal, reminder, date or goal; `group` is the filter chip
(money, reminders, goals). A reminder series gets one item per occurrence; only the first (current) one has actions. A day outside
the month never has items except open goals past their deadline, which the current month lists first in `upcoming`.
"""
import re
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timedelta

from .. import logos
from . import dated, dates, goals, logofetch, loops, meetings, subscriptions
from .common import D, clock_style, clock_text, preferences
from .commitments import next_due

RANK = {"subscription": 0, "renewal": 1, "goal": 2, "reminder": 3, "date": 4}  # which item a busy day shows first
GROUP = {"subscription": "money", "renewal": "reminders", "reminder": "reminders", "date": "reminders", "goal": "goals"}
SAYS = {**dated.SAYS, "expires": "Expires"}
STEPS = 800  # a guard on one series: a daily one is followed for over two years


def parse_month(text):
    """(year, month) of "YYYY-MM"; ValueError otherwise."""
    m = re.fullmatch(r"(\d{4})-(\d{2})", str(text or ""))
    if not m or not 1900 <= int(m[1]) <= 2200 or not 1 <= int(m[2]) <= 12:
        raise ValueError("month must be YYYY-MM, for example 2026-12")
    return int(m[1]), int(m[2])


def _local(epoch, tz, k=None):
    at = datetime.fromtimestamp(epoch, tz)
    return at.date(), clock_text(at, clock_style(k.home) if k else None)


def _lines(by, currencies, default):
    order = sorted(currencies, key=lambda c: (c != default, c))  # the profile's currency is the headline, the rest follow
    return [{"currency": c, "minor": by.get(c, 0), "text": subscriptions.money(by.get(c, 0), c)} for c in order]


def _file(cache, name):
    """{"logo_file": name} when an icon fetched from the service's own site is on this device, else nothing (the item keeps its old shape)."""
    found = logofetch.file_for(cache, name)
    return {"logo_file": found} if found else {}


def _subscription_items(k, ps_rows, first, after, today):
    out, cache = [], logofetch.files(k.store)
    for e in ps_rows:
        p = e["payload"]
        for day in subscriptions.occurrences(p, first, after):
            out.append({"id": f"{e['id']}@{day}", "kind": "subscription", "ref": e["id"], "title": p["name"], "date": day, "time": None,
                        "amount": subscriptions.amount_text(p["amount_minor"], p["currency"]), "amount_minor": p["amount_minor"],
                        "currency": p["currency"], "price": subscriptions.money(p["amount_minor"], p["currency"]), "state": e["state"],
                        "paid": day < today, "overdue": False, "logo": logos.slug(p["name"]), "color": p["color"] or None,
                        "category": p["category"] or None, "actions": ["edit"], **_file(cache, p["name"])})
    return out


def _renewal_items(k, ps, first, after, now, tz):
    try:
        prefs = preferences(k.home)
        if not prefs["renewals"]:
            return []
        rows = dated._rows(k, now)
    except ValueError:  # invalid preferences: the rest of the calendar still shows
        return []
    out = []
    for e in rows:
        p = e["payload"]
        day, clock = _local(p["at"], tz, k)
        if p["type"] not in dated.TYPES["renewals"] or not first <= day < after or prefs["subscriptions"] and subscriptions.covers(ps, p["title"], day):  # as the tick: off means no covering
            continue
        out.append({"id": e["id"], "kind": "renewal", "ref": e["id"], "title": p["title"], "date": day, "time": None, "state": e["state"],
                    "renewal": p["type"], "says": SAYS[p["type"]], "overdue": False, "logo": logos.slug(p["title"]),
                    "actions": ["done", "drop", "track"], "track": {"name": p["title"], "next_date": day.isoformat()}})
    return out


def _reminder_items(k, first, after, now, tz):
    out = []
    for e in k.store.query("commitment", state="open"):
        p = e["payload"]
        at = p.get("due_at")
        if p.get("forgotten") or p.get("private") or type(at) not in (int, float):
            continue
        repeat, series = p.get("repeat"), []
        while len(series) < STEPS and datetime.fromtimestamp(at, tz).date() < after:
            series.append(at)
            if not repeat or isinstance(repeat, dict) and repeat.get("every") == "spaced":  # a spaced review is one reminder, not a series
                break
            try:
                at = next_due(p.get("occurrence") or at, repeat, at, tz)
            except (ValueError, KeyError, TypeError):  # a malformed repeat shows its current occurrence only
                break
        for i, at in enumerate(series):
            day, clock = _local(at, tz, k)
            if first <= day < after:
                out.append({"id": f"{e['id']}@{day}", "kind": "reminder", "ref": e["id"], "title": p.get("what") or "(untitled)", "date": day,
                            "time": clock if p.get("timed") else None, "at": at if p.get("timed") else None, "state": e["state"], "overdue": at < now, "series": bool(repeat),
                            "actions": ["done", "snooze", "drop"] if i == 0 else []})
    return out


def _date_items(k, first, after):
    out = []
    for e in k.store.query("annual_date", state="active"):
        p = e["payload"]
        if (p.get("forgotten") or p.get("kind") not in dates.LEADS or type(p.get("month")) is not int or type(p.get("day")) is not int
                or dates.stray(k, p)):  # a deadline of a done or cancelled goal is not an upcoming date
            continue
        for year in range(first.year, after.year + 1):  # a window may cross a year end
            day = dates.occurrence(year, p["month"], p["day"])
            if first <= day < after:
                out.append({"id": f"{e['id']}@{day}", "kind": "date", "ref": e["id"], "title": p.get("label") or "(untitled)", "date": day, "time": None,
                            "state": e["state"], "date_kind": p["kind"], "overdue": False, "actions": ["drop"]})
    return out


def _goal_items(k, first, after, today, tz):
    out, current = [], first <= today < after
    for e in k.store.query("goal", state=goals.OPEN):
        p = e["payload"]
        if type(p.get("deadline")) not in (int, float):
            continue
        day, _ = _local(p["deadline"], tz, k)
        if first <= day < after or current and day < today:
            out.append({"id": e["id"], "kind": "goal", "ref": e["id"].removeprefix("goal:"), "title": p.get("title") or "(untitled)", "date": day,
                        "time": None, "state": e["state"], "overdue": day < today, "actions": ["open", "done", "cancel"]})
    return out


def _epoch(day, tz):
    return datetime.combine(day, datetime.min.time(), tz).timestamp()


def _meeting_items(k, first, after, tz):
    """Visible upcoming meetings starting in the window (`at`/`end` are epochs; no attendee names or places are kept)."""
    visible, lo, hi = meetings._visible(k), _epoch(first, tz), _epoch(after, tz)
    out = []
    for e in k.store.query("meeting", state="upcoming"):
        p = e["payload"]
        if lo <= p["start"] < hi and visible(p):
            day, clock = _local(p["start"], tz, k)
            out.append({"id": e["id"], "kind": "meeting", "ref": e["id"], "title": p["title"], "date": day, "time": clock, "at": p["start"], "end": p["end"],
                        "state": e["state"], "overdue": False, "important": meetings.important(p), "in_person": bool(p.get("in_person")), "prepped": p["prep_notice"] is not None})
    return out


def travel_items(k, first, after, now, tz):
    """Departures, check-ins, hotel stays and returns (dated rows of the `travel` switch) in the window."""
    try:
        rows = dated._rows(k, now) if preferences(k.home)["travel"] else []
    except ValueError:  # invalid preferences: the rest still shows
        return []
    out = []
    for e in rows:
        p = e["payload"]
        day, clock = _local(p["at"], tz, k)
        if p["type"] in dated.TYPES["travel"] and first <= day < after:
            out.append({"id": e["id"], "kind": "travel", "ref": e["id"], "title": p["title"], "date": day, "time": clock, "at": p["at"],
                        "end": p.get("ends"), "state": e["state"], "overdue": False, "travel": p["type"]})
    return out


def _loop_items(k, first, after, tz):
    """Open loops whose own check time falls in the window (only those a job run may see)."""
    shown, lo, hi = loops.shown(k), _epoch(first, tz), _epoch(after, tz)
    out = []
    for e in loops.live(k):
        p = e["payload"]
        if type(p.get("check_at")) in (int, float) and lo <= p["check_at"] < hi and shown(p):
            day, clock = _local(p["check_at"], tz, k)
            out.append({"id": e["id"], "kind": "loop", "ref": e["id"], "title": p["what"], "date": day, "time": clock, "at": p["check_at"],
                        "state": e["state"], "overdue": False})
    return out


def span(k, first, after, now, kinds=()):
    """The unsorted items of the local dates [first, after) (dates still `date` objects, no `group`). `month` is this over one month.
    `kinds` adds what the Dashboard month does not show: "meeting", "travel", "loop" (those items also carry an epoch `at`)."""
    tz, today = k.tz(), subscriptions.today_of(k, now)
    rows = subscriptions.active(k)
    out = (_subscription_items(k, rows, first, after, today) + _renewal_items(k, [e["payload"] for e in rows], first, after, now, tz)
           + _reminder_items(k, first, after, now, tz) + _date_items(k, first, after) + _goal_items(k, first, after, today, tz))
    if "meeting" in kinds:
        out += _meeting_items(k, first, after, tz)
    if "travel" in kinds:
        out += travel_items(k, first, after, now, tz)
    if "loop" in kinds:
        out += _loop_items(k, first, after, tz)
    return out


def month(k, text, now):
    """The merged calendar of the local month `text` ("YYYY-MM"): totals of the subscriptions only, every item, and `upcoming` (item
    ids: open goals past their deadline first, then today onward in the current month, the whole month otherwise)."""
    year, mon = parse_month(text)
    today = subscriptions.today_of(k, now)
    first, after = date(year, mon, 1), date(year + (mon == 12), mon % 12 + 1, 1)
    rows = subscriptions.active(k)
    ps = [e["payload"] for e in rows]
    default = preferences(k.home)["subscription_currency"]
    label, totals = subscriptions.month_total(ps, year, mon, today)
    currencies = {p["currency"] for p in ps} or {default}
    items = span(k, first, after, now)
    for i in items:
        i.pop("at", None)  # the month view never carried it; only day.py reads `at`
        i["group"] = GROUP[i["kind"]]
        i["date"] = i["date"].isoformat()
    items.sort(key=lambda i: (i["date"], i["time"] or "", RANK[i["kind"]], i["title"].casefold(), i["id"]))
    here = first <= today < after
    late = [i["id"] for i in items if here and i["kind"] == "goal" and i["overdue"]]
    rest = [i["id"] for i in items if i["id"] not in late and (not here or i["date"] >= today.isoformat())]
    return {"month": f"{year}-{mon:02d}", "today": today.isoformat(), "current": here, "label": label,
            "totals": _lines(totals, currencies, default), "monthly_equivalent": _lines(subscriptions.monthly_equivalent(ps), currencies, default),
            "items": items, "upcoming": late + rest, "empty": not rows and not items}


def subscription_list(k, now):
    """The Manage sheet: every subscription that was not forgotten (active first), with its code-made facts and logo, and the summary."""
    today, default = subscriptions.today_of(k, now), preferences(k.home)["subscription_currency"]
    out, cache = [], logofetch.files(k.store)
    for e in k.store.query("subscription"):
        p = e["payload"]
        if p.get("forgotten"):
            continue
        row = {"id": e["id"], "state": e["state"], "logo": logos.slug(p["name"]), **_file(cache, p["name"]), "amount": subscriptions.amount_text(p["amount_minor"], p["currency"]),
               **{f: p[f] for f in ("name", "amount_minor", "currency", "interval_count", "interval_unit", "category", "color", "payment_label",
                                    "notes", "auto_renew", "heads_up_days", "source")}}
        out.append({**row, **subscriptions.facts(p, today)} if e["state"] == "active" else {**row, "price": subscriptions.money(p["amount_minor"], p["currency"])})
    out.sort(key=lambda r: (subscriptions.STATES.index(r["state"]), r["name"].casefold(), r["id"]))
    summary = subscriptions.summary(k, now)
    for f in ("totals", "monthly_equivalent"):
        summary[f].sort(key=lambda line: line["currency"] != default)
    for m in summary["next_12_months"]:
        m["totals"].sort(key=lambda line: line["currency"] != default)
    return {"items": out, "summary": {**summary, "active": sum(r["state"] == "active" for r in out)}}


SPEND_DAYS = 30


def spend(k, now):
    """The Calendar's spend card: the monthly equivalent (as `month` gives it, the profile's currency first), the renewals of the next
    SPEND_DAYS days with their sum per currency, and the price changes a mail showed in the last 30 days that still wait for the user's tap (each with
    the tracked and the mail's price). Read only; amounts are the code's own formatting."""
    today, rows = subscriptions.today_of(k, now), subscriptions.active(k)
    ps, default = [e["payload"] for e in rows], preferences(k.home)["subscription_currency"]
    currencies, by, coming, cache = {p["currency"] for p in ps} or {default}, Counter(), [], logofetch.files(k.store)
    for e in rows:
        p = e["payload"]
        for day in subscriptions.occurrences(p, today, today + timedelta(days=SPEND_DAYS)):
            by[p["currency"]] += p["amount_minor"]
            coming.append({"id": f"{e['id']}@{day}", "ref": e["id"], "name": p["name"], "date": day.isoformat(), "price": subscriptions.money(p["amount_minor"], p["currency"]),
                           "logo": logos.slug(p["name"]), **_file(cache, p["name"])})
    coming.sort(key=lambda i: (i["date"], i["name"].casefold(), i["id"]))
    names, changes = {e["id"]: e for e in rows}, {}
    for n in k.store.query("notice", state=("drafted", "scheduled", "sending", "sent"), since=now - 30 * D, contains='"price_change": {'):
        c = n["payload"].get("price_change") or {}
        e = names.get(c.get("sub")) if not c.get("answer") else None
        if e and c.get("amount_minor") != e["payload"]["amount_minor"] and c.get("currency") == e["payload"]["currency"]:
            changes[e["id"]] = {"ref": e["id"], "name": e["payload"]["name"], "tracked": subscriptions.money(e["payload"]["amount_minor"], e["payload"]["currency"]),
                                "email": subscriptions.money(c["amount_minor"], c["currency"])}
    return {"monthly_equivalent": _lines(subscriptions.monthly_equivalent(ps), currencies, default), "days": SPEND_DAYS,
            "next": {"items": coming, "totals": _lines(by, currencies, default)}, "price_changes": sorted(changes.values(), key=lambda c: c["name"].casefold())}
