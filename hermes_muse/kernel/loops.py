"""Open loops (K13-T29): what is still hanging, stated by the user in a private message, that no other record owns.

Kinds, and who has the ball: waiting_on (someone owes the user), follow_up (the user wants to get back to it),
pre_event (something to have ready before a dated event), bot_followup (the user asked Muse to come back to it).
An explicit promise or "remind me" is a commitment, a hedged intention or project a suggestion, a birthday or renewal
an annual date: a loop is never added for a message, or a wording, one of those (or an open goal) already holds.

open -> snoozed (back by its deadline) -> resolved or dropped, both reopenable. An open loop raises one code notice
(topic muse-loops) at check_at (its due time, else 3 days; a day before an event), then waits passively until its
deadline drops it; a passed event resolves by itself. Privacy as claims: only the user's own words are quoted, sensitive
topics and people on Sensitive pages are never stored, and a page that turns Sensitive later hides its loops from job
runs and stops their reminders.
"""
from datetime import datetime

from . import claims, commitments, notifier
from .common import D, local_midnight, one, patch, preferences
from .store import keys

KINDS = {"waiting_on": "external", "follow_up": "user", "pre_event": "user", "bot_followup": "bot"}
OPEN = ("open", "snoozed")
WHAT_MAX, QUOTE_MAX, WHO_MAX = commitments.WHAT_MAX, commitments.QUOTE_MAX, 120
STALE = 3 * D    # no due time: raised after this
EVE = D          # an event is raised this long before it
PASSIVE = 14 * D  # kept, silently, this long past its reminder
SNOOZE_MAX = 366 * D
LISTED = 20
DAILY = 3        # reminders raised per local day; the rest wait for the next day
UNSET = commitments.UNSET


def shown(k):
    """A test for "may this loop go to a job run or into a notice": False for a hidden person, None (also no) while the
    people pages cannot be read."""
    ok = claims.offerable(k)
    return lambda p: ok(claims.loop_view(p))


def _private(k, p):
    """Why these words may not be kept, or None."""
    if claims.sensitive(claims.loop_view(p)["payload"]["subject"]):
        return "sensitive"
    return None if shown(k)(p) else "private"


def _norm(text):
    return " ".join(str(text or "").casefold().split())


def elsewhere(store, what, signal_ref=None):
    """True when a commitment, suggestion, annual date or open goal already holds this message or these words.
    shortcut: a reworded duplicate from another message is not detected; match on meaning if that doubles reminders."""
    said = _norm(what)
    return (any((signal_ref and e["payload"].get("signal_ref") == signal_ref)
                or (e["state"] in states and _norm(e["payload"].get(field)) == said)
                for kind, states, field in (("commitment", ("open",), "what"), ("suggestion", ("pending",), "title"),
                                            ("annual_date", ("active",), "label"))
                for e in store.query(kind))
            or any(_norm(e["payload"].get("title")) == said for e in store.query("goal", state=("active", "waiting"))))


def _check_at(kind, due_at, now):
    if due_at is None:
        return now + STALE
    return due_at - EVE if kind == "pre_event" else due_at


def _deadline(check_at, due_at):
    return max(check_at, due_at or 0) + PASSIVE


def _wake_check(kind, due_at, until):
    """When a loop snoozed until `until` is raised: then, or for an event still on its eve."""
    return max(until, due_at - EVE) if kind == "pre_event" else until


def add(k, signal_ref, *, kind, what, quote, counterparty=None, due_at=None, now):
    """(entity, None), or (None, why it is not kept). Idempotent; one loop per message and per wording."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    due = commitments._due(due_at)
    if kind == "pre_event" and due is None:
        raise ValueError("a pre_event loop needs due_at")
    p = {"kind": kind, "owner": KINDS[kind], "what": commitments.text(what, "what", WHAT_MAX, required=True),
         "quote": commitments.text(quote, "quote", QUOTE_MAX, required=True),
         "counterparty": None if counterparty is None else commitments.text(counterparty, "counterparty", WHO_MAX),
         "due_at": due, "check_at": _check_at(kind, due, now), "reminded_at": None,
         "signal_ref": str(signal_ref), "created": now}
    key = keys.loop_key(p["signal_ref"], p["what"])
    with k.store.atomic():
        if one(k.store, "tombstone", key):
            return None, "forgotten"
        existing = one(k.store, "open_loop", key)
        if existing:
            return existing, None
        if refused := _private(k, p):
            return None, refused
        if kind == "pre_event" and due <= now:
            return None, "event_passed"
        if elsewhere(k.store, p["what"], p["signal_ref"]):
            return None, "tracked_elsewhere"
        for e in k.store.query("open_loop"):
            if e["payload"].get("signal_ref") == p["signal_ref"]:
                return None, "one_per_message"
            if e["state"] in OPEN and _norm(e["payload"].get("what")) == _norm(p["what"]):
                return e, None
        return k.store.create("open_loop", key, p, deadline=_deadline(p["check_at"], due), now=now, reason="loop:add"), None


def _get(store, entity_id, states):
    e = store.get(entity_id)
    if e is None or e["kind"] != "open_loop" or e["payload"].get("forgotten"):
        raise KeyError(f"unknown open loop {entity_id!r}")
    if e["state"] not in states:
        raise ValueError(f"open loop is {e['state']}, not {' or '.join(states)}")
    return e


def withdraw_notices(k, entity_id, reason, now):
    evidence = f"open_loop:{entity_id}"
    for n in k.store.query("notice", state=notifier.UNSENT):
        if evidence in (n["payload"].get("evidence") or ()):
            notifier.withdraw(k, n["id"], reason=reason, now=now)


def close(k, entity_id, state, now):
    """resolved or dropped; replaying the state it already has is a no-op."""
    if state not in ("resolved", "dropped"):
        raise ValueError("state must be resolved or dropped")
    with k.store.atomic():
        e = _get(k.store, entity_id, (*OPEN, state))
        if e["state"] == state:
            return e
        withdraw_notices(k, entity_id, f"loop:{state}", now)
        return patch(k.store, entity_id, state, reason=f"loop:{state}", now=now)


def snooze(k, entity_id, until, now):
    until = commitments._due(until)
    with k.store.atomic():
        e = _get(k.store, entity_id, OPEN)
        due = e["payload"].get("due_at")
        if until is None or not now < until <= now + SNOOZE_MAX:
            raise ValueError("snooze_until must be in the future, within a year")
        if e["payload"]["kind"] == "pre_event" and until >= due:
            raise ValueError("snooze_until must be before the event")
        withdraw_notices(k, entity_id, "loop:snoozed", now)
        return patch(k.store, entity_id, "snoozed", reason="loop:snooze", deadline=until, now=now,
                     payload={"check_at": _wake_check(e["payload"]["kind"], due, until), "reminded_at": None})


def reopen(k, entity_id, now):
    with k.store.atomic():
        e = _get(k.store, entity_id, ("resolved", "dropped"))
        p = e["payload"]
        if p["kind"] == "pre_event" and p["due_at"] <= now:
            raise ValueError("the event has passed; it cannot be reopened")
        due = p.get("due_at") if (p.get("due_at") or 0) > now else None
        check_at = _check_at(p["kind"], due, now)
        return patch(k.store, entity_id, "open", reason="loop:reopen", deadline=_deadline(check_at, due), now=now,
                     payload={"due_at": due, "check_at": check_at, "reminded_at": None})


def edit(k, entity_id, *, what=None, due_at=UNSET, now):
    """New words or due time of a live loop; the unsent reminder is withdrawn and drafted again when due."""
    with k.store.atomic():
        e = _get(k.store, entity_id, OPEN)
        p = dict(e["payload"])
        if what is not None:
            p["what"] = commitments.text(what, "what", WHAT_MAX, required=True)
            if refused := _private(k, {**p, "private": None}):  # the user rewording their own; the flag stays
                raise ValueError(f"not kept: {refused} words")
        check_at, deadline = p["check_at"], None
        if due_at is not UNSET:
            p["due_at"] = commitments._due(due_at)
            if p["kind"] == "pre_event" and (p["due_at"] is None or p["due_at"] <= now):
                raise ValueError("a pre_event loop needs a due_at in the future")
            if e["state"] == "open":
                check_at = _check_at(p["kind"], p["due_at"], now)
                deadline = _deadline(check_at, p["due_at"])
            else:  # a snoozed one keeps its wake time, unless the event now comes first
                wake = e["deadline"]
                if p["kind"] == "pre_event" and wake >= p["due_at"]:
                    wake = deadline = max(now, p["due_at"] - EVE)
                check_at = _wake_check(p["kind"], p["due_at"], wake)
        withdraw_notices(k, entity_id, "loop:edited", now)
        return patch(k.store, entity_id, reason="loop:edit", deadline=deadline, now=now,
                     payload={"what": p["what"], "due_at": p["due_at"], "check_at": check_at, "reminded_at": None})


def _notice_text(k, p):
    who, what = p.get("counterparty") or "someone", p.get("what") or ""
    head = {"waiting_on": f"Still waiting on {who}: {what}", "follow_up": f"To follow up: {what}",
            "bot_followup": f"You asked me to come back to this: {what}"}.get(p["kind"])
    if head is None:
        head = f"Coming up {datetime.fromtimestamp(p['due_at'], k.tz()).strftime('%Y-%m-%d %H:%M')}: {what}"
    return f'{head}\nYou wrote: "{p.get("quote") or ""}"'[:notifier.TEXT_MAX]


def due(k, now):
    """Tick step: resolve passed events and raise each due open loop once. A loop another record has since taken over,
    or that names a Sensitive person, is marked without a notice; while the people pages cannot be read it is left for a
    later tick. Invalid preferences raise before anything is marked."""
    handled, visible = 0, None
    midnight = local_midnight(now, k.tz())
    today = sum((e["payload"].get("reminded_at") or 0) >= midnight for e in k.store.query("open_loop"))
    for candidate in k.store.query("open_loop", state="open"):
        p = candidate["payload"]
        passed = p["kind"] == "pre_event" and p["due_at"] <= now
        deadline = _deadline(p["check_at"], p.get("due_at"))
        if not passed and candidate["deadline"] != deadline:  # just woken: the Store gave it the default window
            candidate = patch(k.store, candidate["id"], expect=("open",), reason="loop:woken", deadline=deadline,
                              now=now) or candidate
        if not passed and (p.get("reminded_at") is not None or p["check_at"] > now):
            continue
        if not passed and today >= DAILY:
            continue
        if visible is None:
            preferences(k.home)
            visible = shown(k)
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            if e["state"] != "open" or e["version"] != candidate["version"]:
                continue
            if passed:
                close(k, e["id"], "resolved", now)
                continue
            seen = visible(p)
            if seen is None:
                continue
            if seen and not elsewhere(k.store, p["what"], p["signal_ref"]):
                notifier.draft(k, text=_notice_text(k, p), priority="ordinary", title="Open loop",
                               notice_key=keys.loop_notice_key(e["id"], p["check_at"]), topic=notifier.LOOP_TOPIC,
                               kind="tell", evidence=[f"open_loop:{e['id']}"], now=now)
                handled += 1
            patch(k.store, e["id"], reason="loop:reminded", payload={"reminded_at": now}, now=now)
            today += 1
    return handled


def live(k):
    """Open and snoozed loops, soonest first."""
    return sorted(k.store.query("open_loop", state=OPEN), key=lambda e: (e["payload"].get("check_at") or 0, e["id"]))


def open_list(k):
    """Live loops a job run may see, for packet context."""
    visible, tz = shown(k), k.tz()
    return [{"id": e["id"], "kind": p["kind"], "what": p["what"], "counterparty": p.get("counterparty"),
             "due_at": p.get("due_at") and datetime.fromtimestamp(p["due_at"], tz).isoformat()}
            for e in live(k) for p in (e["payload"],) if visible(p)][:LISTED]
