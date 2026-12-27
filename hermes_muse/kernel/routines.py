"""Routines (1.0.20): habits the code spots in the user's own reminders, offered once as a `suggestion` of kind routine.

Tick step `tick` (full ticks, once per local day, no model, no tokens) reads Store rows only: a reminder the user keeps
setting by hand at a regular rhythm (3+ in 90 days, none a series yet: monthly within 3 days of one day, weekly, or every N
days with a spread under 20%) becomes "make it repeat"; date-only reminders the user keeps moving to the same hour (3+ in
30 days, from meta.due_moves) become "use that hour". At most one new offer a week, none while paused. A no is permanent
for its pattern, two no's in 30 days pause every routine offer for 30 days (`dismissed`), and `reset` forgets all of it.
"""
import statistics
from calendar import day_name, monthrange
from collections import Counter, defaultdict
from datetime import datetime

from . import claims, commitments
from .common import one, preferences
from .store import keys

D = 86400
MIN = 3
WINDOW, RECENT, MOVES = 90 * D, 45 * D, 30 * D
CAP, PAUSE = 7 * D, 30 * D
SPAN = 14  # days a habit must stretch over (or be finished MIN times)
SPREAD = 0.2
DEFAULT_HOUR = 9  # what a date-only reminder gets until a learned hour is accepted


def rhythm(days):
    """{every[, n][, day]} for the sorted local dates of one reminder, or None when they follow no regular rhythm.
    shortcut: a month day that wraps (30th, 1st, 2nd) is not recognised, upgrade when someone's habit needs it."""
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    if all(g == 7 for g in gaps):
        return {"every": "week"}
    if all(26 <= g <= 35 for g in gaps):
        median = int(statistics.median(d.day for d in days))
        if all(abs(d.day - median) <= 3 for d in days):
            return {"every": "month", "day": median}
    mean = statistics.mean(gaps)
    if commitments.EVERY_DAYS[0] <= round(mean) <= commitments.EVERY_DAYS[1] and statistics.pstdev(gaps) < SPREAD * mean:
        return {"every": "days", "n": round(mean)}


def pattern(what, repeat):
    """The text a repeat suggestion's key is made of: the same reminder at the same rhythm is one pattern forever."""
    return f"repeat|{commitments._same(what)}|{repeat['every']}|{repeat.get('n', '')}"


def repeats(k, now):
    """Repeat patterns, most repeated first: [{what, repeat, due_at, timed, times, day?, weekday}] from Store rows."""
    ok, tz, groups = claims.offerable(k), k.tz(), defaultdict(list)
    for e in k.store.query("commitment"):
        p = e["payload"]
        if e["state"] != "dropped" and p.get("what") and not p.get("forgotten") and p.get("due_at") is not None and p["due_at"] >= now - WINDOW:
            groups[commitments._same(p["what"])].append({**p, "_state": e["state"]})  # a dropped reminder was not wanted: it is no habit
    found = []
    for rows in groups.values():
        rows.sort(key=lambda p: p["due_at"])
        days = sorted({datetime.fromtimestamp(p["due_at"], tz).date() for p in rows})
        what = rows[-1]["what"]
        if len(days) < MIN or any(p.get("repeat") for p in rows) or rows[-1]["due_at"] < now - RECENT:
            continue
        if claims.sensitive(what) or not ok(claims.loop_view({"what": what})):
            continue  # a sensitive or hidden-person reminder is never offered (None while the pages cannot be read: no too)
        window = days[-6:]
        if (window[-1] - window[0]).days < SPAN and sum(p["_state"] == "done" for p in rows) < MIN:
            continue  # a few days in a row of re-setting is not a routine, unless the user finished it each time
        repeat = rhythm(window)
        if repeat:
            last = datetime.fromtimestamp(rows[-1]["due_at"], tz)
            day = repeat.pop("day", None)
            if day:
                last = last.replace(day=min(day, monthrange(last.year, last.month)[1]))
            found.append({"what": what, "repeat": repeat, "due_at": last.timestamp(), "timed": bool(rows[-1].get("timed")),
                          "times": len(window), "day": last.day, "weekday": last.weekday()})
    return sorted(found, key=lambda f: (-f["times"], f["what"]))


def hour_habit(k, now, prefs):
    """The local hour (not the default) date-only reminders were moved to 3+ times in 30 days within an hour of each other and that falls
    inside the waking window, or None."""
    hours = [m["hour"] for m in (k.store.meta("due_moves") or []) if m["at"] > now - MOVES]
    near = max(range(24), key=lambda h: (sum(abs(x - h) <= 1 for x in hours), -h))
    close = [x for x in hours if abs(x - near) <= 1]
    if len(close) < MIN:
        return None
    hour = Counter(close).most_common(1)[0][0]
    start, end = prefs["start_hour"], prefs["end_hour"]
    awake = start <= hour < end if start <= end else hour >= start or hour < end
    return None if hour == DEFAULT_HOUR or hour == commitments.learned_hour(k) or not awake else hour


def _offer(k, pattern_text, fields, now):
    key = keys.suggestion_key("routine", pattern_text)
    if one(k.store, "suggestion", key) or one(k.store, "tombstone", key):
        return None
    from . import suggestions  # suggestions imports this module
    return suggestions.add(k, "routine", pattern_text, fields=fields, now=now)


def tick(k, now):
    """Tick step: at most one new routine offer (see the module doc); returns how many it made."""
    try:
        prefs = preferences(k.home)
    except ValueError:  # invalid preferences hold every notice anyway and Health reports them: no offers, no step error
        return 0
    if not (prefs["routines"] and prefs["proactive"]):
        return 0
    state, day = (k.store.meta("routines") or {}), datetime.fromtimestamp(now, k.tz()).date().isoformat()
    if state.get("day") == day or (state.get("paused_until") or 0) > now:
        return 0
    k.store.set_meta("routines", {**state, "day": day})
    if any(e["payload"].get("kind") == "routine" and (e["payload"].get("created") or 0) > now - CAP for e in k.store.query("suggestion")):
        return 0
    for f in repeats(k, now):
        if _offer(k, pattern(f["what"], f["repeat"]), {"what": f["what"], "repeat": f["repeat"], **{x: f[x] for x in ("due_at", "timed", "times", "day", "weekday")}}, now):
            return 1
    hour = hour_habit(k, now, prefs)
    if hour is None:
        return 0
    same = [e for e in k.store.query("suggestion") if e["payload"].get("kind") == "routine" and e["payload"].get("hour") == hour]
    if any(e["state"] != "accepted" for e in same):
        return 0  # asked before and not accepted (no, pending, expired, forgotten): never again
    # an accepted hour that was reset (learned_hour is unset) may be offered again, under a new key
    return 1 if _offer(k, f"hour|{hour}" + (f"|{len(same)}" if same else ""), {"hour": hour}, now) else 0


def dismissed(k, now):
    """A routine offer was answered no: two within 30 days pause every routine offer for 30 days. Inside the caller's transaction."""
    recent = [e for e in k.store.query("suggestion", state="dismissed")
              if e["payload"].get("kind") == "routine" and e["payload"].get("reason") in ("not_useful", "stop") and e["state_since"] >= now - PAUSE]
    if len(recent) >= 2:
        k.store.set_meta("routines", {**(k.store.meta("routines") or {}), "paused_until": now + PAUSE})


def reset(store):
    """Reset learning: forget the learned hour, the moves it came from and any pause (answers already given stay)."""
    for name in ("reminder_hour", "due_moves", "routines"):
        store.set_meta(name, None)


def unhour(store):
    """"Not quite" to the monthly note's learned hour: date-only reminders go back to 09:00, and the moves it was learned from are forgotten
    (a pause or an answer already given stays)."""
    for name in ("reminder_hour", "due_moves"):
        store.set_meta(name, None)


def duplicate(k, p):
    """The open reminder of the same name that is already a series, if a repeat offer would only make a second one."""
    return next((c for c in k.store.query("commitment", state="open") if "repeat" in p and c["payload"].get("repeat")
                 and commitments._same(c["payload"].get("what")) == commitments._same(p["what"])), None)


def accept(k, e, now):
    """The user said yes: a repeat turns the reminder into a series (the open one when there is one, else a new one at its next
    time); an hour becomes the one date-only reminders get. Returns the payload fields the accepted suggestion records."""
    p = e["payload"]
    if "hour" in p:
        k.store.set_meta("reminder_hour", {"hour": p["hour"], "at": now, "suggestion": e["id"]})
        return {}
    every, n, tz = p["repeat"]["every"], p["repeat"].get("n"), k.tz()
    series = {"repeat": every, "every_days": n}
    open_one = next((c for c in k.store.query("commitment", state="open") if commitments._same(c["payload"].get("what")) == commitments._same(p["what"])
                     and not c["payload"].get("repeat") and (c["payload"].get("due_at") or 0) > now), None)
    if open_one:
        commitments.update(k, open_one["id"], **series, now=now)
        return {"commitment_id": open_one["id"]}
    else:
        due = p["due_at"]
        anchor = commitments.extras(series, due, tz)
        if due <= now:
            due = commitments.next_due(due, anchor["repeat"], now, tz)
        made = commitments.add(k, f"routine:{e['id']}", kind="reminder", what=p["what"], due_at=due, timed=bool(p.get("timed")),
                               extra=commitments.extras(series, due, tz), now=now)
    return {"commitment_id": made["id"]}


def _ordinal(n):
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def notice_text(e, tz):
    """What a person would say: no ids, no labels, no field names."""
    p = e["payload"]
    if "hour" in p:
        at = f"{p['hour']:02d}:00"
        return f"You keep moving your date-only reminders to around {at}. Want them to come at {at} from now on?"
    what = (p.get("what") or "").strip()
    count = {3: "three", 4: "four", 5: "five", 6: "six"}.get(p.get("times"), str(p.get("times")))
    every = p["repeat"]["every"]
    if every == "month":
        return f"You've set a reminder for \"{what}\" {count} times now, around the {_ordinal(p['day'])} of the month. Want me to make it monthly?"
    if every == "week":
        return f"You've set a reminder for \"{what}\" {count} weeks in a row, always on a {day_name[p['weekday']]}. Want me to make it weekly?"
    n = p["repeat"]["n"]
    return f"You've set a reminder for \"{what}\" {count} times now, about every {n} days. Want me to repeat it every {n} days?"


def title(p):
    if "hour" in p:
        return f"Reminders with no time at {p['hour']:02d}:00"
    every = p["repeat"]["every"]
    return f"Make \"{p.get('what')}\" repeat " + ("monthly" if every == "month" else "weekly" if every == "week" else f"every {p['repeat']['n']} days")
