"""Dated items from sources (F9 travel, F10 renewals and trials): one engine, two switches (`travel`, `renewals`, default off; with both
off nothing here runs or is stored).

With a switch on, the patrol adds `dated = {type, at, ends?}` to the mail items it already reads (`packets.capture_extras` validates it:
only the types of the switches that are on, `at` within a year, nothing else: no amounts, codes or addresses). `observed` keeps one
`dated` row per source, upstream item and type; a later mail about the same booking patches `at` and withdraws the unsent reminders.
The tick step `dated` drafts one code `tell` per lead (`LEADS`, `TIMED`) under topic `muse-dates`, key `dated:<id>:<lead>:<at>`; a lead
that was missed is never sent late. Muse only reminds: it never pays, cancels, books or checks in. `items`/`act`/`undo` are the
Follow-ups provider (`kernel.followups.SOURCES`): done, dropped (snooze is not offered) and Undo within 10 minutes.
"""
import re
from datetime import datetime

from . import candidates, meetings, notifier, subscriptions
from .common import D, H, MONEY_CODE, MONEY_SYMBOL, clock_style, clock_text, money_code_first, one, patch, preferences
from .store import keys

# dated.type by the switch that keeps it
TYPES = {"travel": ("departure", "check_in_opens", "hotel_check_in", "return"),
         "renewals": ("trial_ends", "renews", "expires")}
ALL = tuple(t for types in TYPES.values() for t in types)
# per type: (days before the local day of `at`, hour from which it is drafted that day or None); a day lead is only ever drafted on its own day
LEADS = {"trial_ends": ((2, None), (0, None)), "renews": ((7, None), (1, None)), "expires": ((14, None), (1, None)),
         "departure": ((1, 18),), "hotel_check_in": ((0, None),), "return": ((0, None),), "check_in_opens": ()}
TIMED = {"departure": -3 * H, "check_in_opens": 0}  # exact-time reminders: seconds from `at`; drafted from then until GRACE later
GRACE, AHEAD, WITHIN, TITLE_MAX = H, 400 * D, 14 * D, 120
AFTER_FROM, AFTER_UNTIL = 6 * H, 48 * H  # 1.0.22: the question after a trip is asked from 6 h to 48 h after the return (`at`)
AFTER = "Welcome back! Anything to sort out from \u201c{}\u201d: expenses, a thank-you, photos to send?"
KEEP = {"return": AFTER_UNTIL + D}  # a return row stays until its question can no longer be asked
SAYS = {"trial_ends": "Trial ends", "renews": "Renews", "expires": "Expires", "departure": "Departure", "hotel_check_in": "Hotel check-in", "return": "Return"}
ENDING = {"trial_ends": "Keep it or cancel it, your call; I can't change subscriptions.", "renews": "Keep it or cancel it, your call; I can't change subscriptions.",
          "expires": "Renew it if you want to; that part's yours.", "departure": "Worth a quick check of your times; I can't change bookings."}
# the title keeps no amount and no booking or confirmation code (a mixed upper-case letters-and-digits word of 5-10 characters)
_CODE_FIRST = money_code_first(r"\d[\d.,]*", "(?!)")
PRIVATE = re.compile(rf"{MONEY_SYMBOL}\s?\d[\d.,]*|\d[\d.,]*\s?{MONEY_SYMBOL}|\b\d[\d.,]*\s?{MONEY_CODE}\b|{_CODE_FIRST}|\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{{5,10}}\b")


def allowed(on):
    """The dated types the switches in `on` keep."""
    return {t for switch, types in TYPES.items() if switch in on for t in types}


def _time(raw, path):
    if type(raw) not in (int, float):
        raise ValueError(f"{path} must be a number (epoch seconds)")
    return float(raw)


def capture(raw, path, now, on):
    """The kept form of an observed `dated`, None when its type is not switched on or `at` is out of range (a malformed one is an error)."""
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be an object")
    if set(raw) - {"type", "at", "ends"}:
        raise ValueError(f"{path} takes only type, at and ends: no amounts, codes or addresses")
    if raw.get("type") not in ALL:
        raise ValueError(f"{path}.type must be one of {', '.join(ALL)}")
    at = _time(raw.get("at"), f"{path}.at")
    ends = None if raw.get("ends") is None else _time(raw["ends"], f"{path}.ends")
    if ends is not None and ends < at:
        raise ValueError(f"{path}.ends must not be before at")
    if raw["type"] not in allowed(on) or not now <= at <= now + AHEAD:
        return None
    return {"type": raw["type"], "at": at, **({"ends": ends} if ends is not None else {})}


def plain(title):
    return " ".join(PRIVATE.sub("", title).split())[:TITLE_MAX]


def observed(k, item, now):
    """Upsert the row of one observed `dated` (the caller holds the Store transaction and has validated and filtered it)."""
    d = item.get("dated")
    if not d:
        return None
    key = keys.dated_key(item["source_id"], item["upstream_id"], d["type"])
    p = {"title": plain(item["title"]), "at": d["at"], "ends": d.get("ends")}
    if one(k.store, "tombstone", key):
        return None
    row = one(k.store, "dated", key)
    if row is None:
        return k.store.create("dated", key, {"source_id": item["source_id"], "upstream_id": item["upstream_id"], "type": d["type"], **p},
                              deadline=d["at"] + KEEP.get(d["type"], D), now=now, reason="dated:seen")
    if row["state"] != "upcoming" or all(row["payload"].get(f) == v for f, v in p.items()):
        return row  # shortcut: an ended row is not revived by a later mail; a new booking of the same item needs a new upstream id
    if row["payload"]["at"] != p["at"]:
        withdraw_notices(k, row["id"], "dated_moved", now)
    return patch(k.store, row["id"], reason="dated:moved", payload=p, deadline=d["at"] + KEEP.get(d["type"], D), now=now)


def withdraw_notices(k, entity_id, reason, now):
    """Withdraw the unsent reminders of a dated row (evidence is its id); returns how many."""
    return sum(1 for n in k.store.query("notice", state=notifier.UNSENT)
               if entity_id in (n["payload"].get("evidence") or ()) and notifier.withdraw(k, n["id"], reason=reason, now=now, by_code=True))


def _when(day, today):
    gap = (day - today).days
    return ("today" if gap == 0 else "tomorrow" if gap == 1 else f"in {gap} days") + f" ({day.strftime('%A')} {day.day} {day.strftime('%b')})"


def _text(p, day, today, lead, tz, style=None):
    kind, title, at = p["type"], p["title"], datetime.fromtimestamp(p["at"], tz)
    if kind == "check_in_opens":
        return f"Check-in opens now: {title}. I never check in for you."
    if lead is None:  # the exact-time reminder of a departure
        return f"Departure in 3 hours: {title}. {ENDING['departure']}"
    # shortcut: a departure at exactly local midnight is taken as date-only and says no time; one that really leaves at 00:00 loses it, upgrade when `dated` keeps a has-time flag
    clock = f" at {clock_text(at, style)}" if kind == "departure" and (at.hour or at.minute) else ""
    return f"{SAYS[kind]} {_when(day, today)}{clock}: {title}. {ENDING.get(kind, '')}".strip()[:notifier.TEXT_MAX]


def _due(p, now, tz, style=None):
    """[(lead name, text, extra, expires)] of the leads of this row that are due right now (none once missed)."""
    local, today = datetime.fromtimestamp(now, tz), datetime.fromtimestamp(now, tz).date()
    day, found = datetime.fromtimestamp(p["at"], tz).date(), []
    for days, hour in LEADS[p["type"]]:
        if (day - today).days == days and (hour is None or local.hour >= hour):
            midnight = datetime.combine(today, datetime.min.time(), tz).timestamp() + D  # a day lead is of its own day only
            found.append((f"{days}d", _text(p, day, today, days, tz, style), {}, midnight))
    fire = p["at"] + TIMED[p["type"]] if p["type"] in TIMED else None
    if fire is not None and fire <= now < fire + GRACE:
        found.append(("t", _text(p, day, today, None, tz, style), {"on_time": True}, fire + GRACE))
    return found


def _rows(k, now, log=False):
    """Upcoming, unhandled rows of the types whose switch is on, that a job run may name. `log` (the tick only) records a decision for
    each renewal an active subscription covers."""
    prefs = preferences(k.home)
    types = allowed({s for s in TYPES if prefs[s]})
    rows = [e for e in k.store.query("dated", state="upcoming") if e["payload"]["type"] in types and not e["payload"].get("handled")]
    subs = [e["payload"] for e in subscriptions.active(k)] if rows and prefs["subscriptions"] else ()
    if subs:  # a renewal an active subscription covers is said once, by the subscription (a trial end is a different event)
        tz, kept = k.tz(), []
        for e in rows:
            if e["payload"]["type"] == "renews" and subscriptions.covers(subs, e["payload"]["title"], datetime.fromtimestamp(e["payload"]["at"], tz).date()):
                if log:
                    with k.store.atomic():
                        candidates.record_decision(k.store, e, stage="gate", reason="subscription_covered", verdict="duplicate", now=now, tz=tz)
                continue
            kept.append(e)
        rows = kept
    visible = meetings._visible(k) if rows else None  # a Sensitive title, or one naming a hidden person, is never listed
    return [e for e in rows if visible(e["payload"])]


def _settle(k, now):
    """Rows the user handled more than UNDO ago become done or dismissed (until then Undo only clears the mark: done and dismissed are end states)."""
    from .followups import UNDO  # followups imports this module
    count = 0
    for e in k.store.query("dated", state="upcoming"):
        mark = e["payload"].get("handled")
        if mark and now - mark["at"] > UNDO and patch(k.store, e["id"], {"done": "done", "drop": "dismissed"}[mark["verb"]], expect=("upcoming",),
                                                     reason=f"dated:{mark['verb']}", now=now):
            count += 1
    return count


def tick(k, now):
    """Tick step: settle handled rows, then one code reminder per due lead of each upcoming row, and the question after a trip (with its buttons,
    `meetings.ask_after`) for a return that is 6 to 48 hours behind. Invalid preferences raise before any notice."""
    if not k.store.query("dated", state="upcoming", limit=1):
        return 0
    handled, tz = _settle(k, now), k.tz()
    for row in _rows(k, now, log=True):
        for name, text, extra, expires in _due(row["payload"], now, tz, clock_style(k.home)):
            key = keys.dated_notice_key(row["id"], f"{name}:{int(row['payload']['at'])}")
            with k.store.atomic():
                if k.store.get(row["id"])["state"] != "upcoming" or one(k.store, "notice", key) is not None:
                    continue
                notifier.draft(k, text=text, priority="ordinary", title=row["payload"]["title"], notice_key=key, topic=notifier.DATES_TOPIC,
                               kind="tell", evidence=[row["id"]], expires=expires, extra=extra, now=now)
                handled += 1
        p = row["payload"]
        # shortcut: two return rows of one trip (separate mails) are asked twice, no trip key exists; upgrade when `dated` keeps one
        if p["type"] == "return" and p["at"] + AFTER_FROM <= now < p["at"] + AFTER_UNTIL:
            key = keys.dated_notice_key(row["id"], "after")
            with k.store.atomic():
                if k.store.get(row["id"])["state"] == "upcoming" and one(k.store, "notice", key) is None and meetings.after_open(k, now):
                    meetings.ask_after(k, AFTER.format(p["title"]), "After the trip", p["title"], key, row["id"], p["at"] + AFTER_UNTIL,
                                       notifier.DATES_TOPIC, now)
                    handled += 1
    return handled


def items(k, now):
    """Follow-ups rows: upcoming items within 14 days; the ref is the entity id (`dated:<hex>`)."""
    try:
        rows = _rows(k, now)
    except ValueError:  # invalid preferences hold every notice anyway
        return []
    return [{"ref": e["id"], "kind": "dated", "title": e["payload"]["title"], "when": e["payload"]["at"], "state": "upcoming",
             "verbs": ["done", "drop"]} for e in sorted(rows, key=lambda e: (e["payload"]["at"], e["id"])) if e["payload"]["at"] <= now + WITHIN]


def _row(k, entity_id):
    e = k.store.get(entity_id)
    if e is None or e["kind"] != "dated" or e["payload"].get("forgotten"):
        raise KeyError(f"unknown dated item {entity_id!r}")
    return e


def act(k, entity_id, verb, now):
    """Done (handled) or drop (dismissed): the row is marked and its unsent reminders withdrawn; it settles into done or dismissed
    after the Undo window (shortcut: those end states have no way back, so the mark is the Undo snapshot)."""
    if verb not in ("done", "drop"):
        raise ValueError("a trip or renewal can be marked done or dropped; snooze is not offered")
    with k.store.atomic():
        e = _row(k, entity_id)
        if e["state"] != "upcoming" or e["payload"].get("handled"):
            raise ValueError("this item is already handled")
        patch(k.store, entity_id, reason=f"dated:{verb}", payload={"handled": {"verb": verb, "at": now}}, now=now)
        withdraw_notices(k, entity_id, f"dated:{verb}", now)
    return {"result": "recorded", "id": entity_id, "verb": verb, "title": e["payload"]["title"]}


def undo(k, entity_id, now):
    """Take back a Done or Drop made in the last 10 minutes (the withdrawn reminders stay withdrawn: later leads still come)."""
    from .followups import UNDO  # followups imports this module
    with k.store.atomic():
        e = _row(k, entity_id)
        mark = e["payload"].get("handled")
        if e["state"] != "upcoming" or not mark or not 0 <= now - mark["at"] <= UNDO:
            raise ValueError("there is no change from the last 10 minutes to undo")
        patch(k.store, entity_id, reason="dated:undo", payload={"handled": None}, now=now)
    return {"result": "restored", "id": entity_id, "state": "upcoming", "title": e["payload"]["title"]}


def scrub_packets(k, e, now):
    """Blank this row's title, upstream id and `dated` in the patrol packets that still hold them; caller holds the Store transaction."""
    for pk in k.store.query("packet", since=now - 31 * D, contains='"dated"'):
        p = pk["payload"]
        observed = [{**i, "title": "", "upstream_id": None, "dated": None} if i.get("dated") and i.get("upstream_id")
                    and keys.dated_key(i["source_id"], i["upstream_id"], i["dated"]["type"]) == e["natural_key"] else i
                    for i in p.get("observed") or ()]
        if p.get("job") == "patrol" and observed != p["observed"]:
            patch(k.store, pk["id"], reason="dated:forget", payload={"observed": observed}, now=now)
