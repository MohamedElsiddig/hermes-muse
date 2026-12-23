"""Commitments and reminders: explicit user promises or intentions captured from one saved private message.

A commitment payload is {what, quote, kind, due_at, signal_ref, created, reminded_at}; `what` and the optional
`quote` are redacted and clipped, `due_at` is an epoch time or None, and `kind` is commitment or reminder.
Code sets the deadline: due_at + 7 days when dated, else created + 14 days. One message carries at most one
commitment; `commit:<sha256(signal_ref|normalized what)[:24]>` identifies it, so a replayed add returns the row.
The tick step `commitments` drafts one ordinary `tell` notice per open dated commitment at due_at (topic
muse-commitment, notice key commitment:<id>:<due_at>, evidence commitment:<id>, text built from what and quote)
and sets reminded_at, even when the draft already exists or is withdrawn by blocked_topics; invalid preferences
fail the step before anything is marked. Updating due_at clears reminded_at so a new due time reminds again.

Optional extras (v0.8, all absent on a plain row): `prepare` (the user's own instruction, redacted), `output`, and
`repeat` {every, n, weekday, day, at} with `occurrence` (the scheduled time, apart from a snoozed due_at) and
`occurrences`. One row is one series: done advances it to the next occurrence (`advance`), dropped ends it, a due_at
change alone moves only the current occurrence. `origin: chat` marks a row made in the live turn (commitment_create).
"""
import re
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from ..calendar import local_boundary
from ..host.sessions import redact
from . import notifier
from .common import D, H, one, patch, preferences
from .store import keys

KINDS = ("commitment", "reminder")
WHAT_MAX, QUOTE_MAX = 300, 500
OPEN_LISTED = 20
KEEP = 7 * D
UNDATED = 14 * D
UNSET = object()
PREPARE_MAX = 500
REPEATS = ("day", "weekdays", "week", "month", "days")
OUTPUTS = ("answer", "file", "draft")
EVERY_DAYS = (2, 30)
GRACE = 12 * H  # a due occurrence still fires this late (min(half the period, 12h): every period is a day or more)
EXTRA_FIELDS = ("prepare", "repeat", "every_days", "output")


def text(value, field, limit, *, required=False):
    """Validated redacted text: stripped 1–limit characters (required) or None when empty."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    raw = value.strip()
    if len(raw) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    if required and not raw:
        raise ValueError(f"{field} must not be empty")
    clean = redact(raw).strip()[:limit]
    if required and not clean:
        raise ValueError(f"{field} must not be empty")
    return clean or None


def _due(value, field="due_at"):
    if value is None:
        return None
    if type(value) not in (int, float) or value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{field} must be epoch seconds or None")
    return float(value)


def _deadline(due_at, created, repeat=None, occurrence=None, tz=None):
    if repeat:  # a series lives until a week after its next occurrence
        return next_due(occurrence, repeat, max(due_at, occurrence), tz) + KEEP
    return due_at + KEEP if due_at is not None else created + UNDATED


def _step(day, repeat):
    every = repeat["every"]
    if every == "month":
        year, month = day.year + day.month // 12, day.month % 12 + 1
        return date(year, month, min(repeat["day"], monthrange(year, month)[1]))
    day += timedelta(days=repeat["n"] if every == "days" else 7 if every == "week" else 1)
    while every == "weekdays" and day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def next_due(occurrence, repeat, after, tz):
    """The first occurrence after `after` (epoch) of a series anchored at `occurrence`, at the series' local time of
    day; a time in a DST gap moves forward and an ambiguous one takes its first occurrence (calendar.local_boundary)."""
    day = datetime.fromtimestamp(occurrence, tz).date()
    clock = time.fromisoformat(repeat["at"]) if repeat.get("at") else datetime.fromtimestamp(occurrence, tz).time()
    for _ in range(5000):  # a guard only: a daily rule 13 years behind still lands
        day = _step(day, repeat)
        at = local_boundary(datetime.combine(day, clock), tz).timestamp()
        if at > after:
            return at
    raise ValueError("repeat has no next occurrence")


def extras(raw, due_at, tz):
    """Validated payload fields for the optional extras prepare, output, repeat and every_days of `raw`; {} when none is
    given. A repeat is anchored at due_at: code derives its weekday, day and time of day, never the model."""
    out = {}
    if raw.get("prepare") is not None:
        if due_at is None:
            raise ValueError("prepare needs a due time")
        out["prepare"] = text(raw["prepare"], "prepare", PREPARE_MAX, required=True)
    if raw.get("output") is not None:
        if raw["output"] not in OUTPUTS:
            raise ValueError(f"output must be one of {', '.join(OUTPUTS)}")
        if "prepare" not in out:
            raise ValueError("output needs prepare")
        out["output"] = raw["output"]
    every, n = raw.get("repeat"), raw.get("every_days")
    if every is None:
        if n is not None:
            raise ValueError("every_days needs repeat=days")
    else:
        if every not in REPEATS:
            raise ValueError(f"repeat must be one of {', '.join(REPEATS)}")
        if due_at is None:
            raise ValueError("repeat needs a due time")
        if every == "days" and not (type(n) is int and EVERY_DAYS[0] <= n <= EVERY_DAYS[1]):
            raise ValueError(f"every_days must be an integer {EVERY_DAYS[0]}-{EVERY_DAYS[1]} for repeat=days")
        if every != "days" and n is not None:
            raise ValueError("every_days applies only to repeat=days")
        local = datetime.fromtimestamp(due_at, tz)
        out["repeat"] = {"every": every, **({"n": n} if every == "days" else {}), "weekday": local.weekday(),
                         "day": local.day, "at": local.strftime("%H:%M")}
        out["occurrence"], out["occurrences"] = due_at, 0
    return out


def has_time(value):
    """Whether an ISO 8601 due string carries a time of day (code-derived; the model never sets `timed`)."""
    return isinstance(value, str) and re.search(r"[T ]\d", value.strip()) is not None


def _payload(kind, what_clean, quote_clean, due_at, signal_ref, created, reminded_at=None, timed=False):
    return {"what": what_clean, "quote": quote_clean, "kind": kind, "due_at": due_at,
            "signal_ref": signal_ref, "created": created, "reminded_at": reminded_at, "timed": bool(timed and due_at is not None)}


def add(k, signal_ref, *, kind="commitment", what, quote=None, due_at=None, timed=False, extra=None, origin=None, now):
    """Create a commitment for one signal: idempotent by natural key, at most one commitment per signal, and
    a forgotten natural key (tombstone) refuses old evidence. `extra` is `extras()` output; a signal that already
    holds a commitment made in the live turn (origin chat) returns it with existing=True instead of an error."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    what_clean = text(what, "what", WHAT_MAX, required=True)
    quote_clean = text(quote, "quote", QUOTE_MAX) if quote is not None else None
    due = _due(due_at)
    if kind == "reminder" and due is None:
        raise ValueError("a reminder needs due_at")
    signal_ref = str(signal_ref)
    key = keys.commitment_key(signal_ref, what_clean)
    payload = {**_payload(kind, what_clean, quote_clean, due, signal_ref, now, timed=timed), **(extra or {}),
               **({"origin": origin} if origin else {})}
    deadline = _deadline(due, now, payload.get("repeat"), payload.get("occurrence"), k.tz())
    with k.store.atomic():
        if one(k.store, "tombstone", key):
            raise ValueError("this commitment was forgotten; old evidence cannot recreate it")
        existing = one(k.store, "commitment", key)
        if existing:
            return existing
        same = [e for e in k.store.query("commitment") if e["payload"].get("signal_ref") == signal_ref]
        if same:
            chat = next((e for e in same if e["payload"].get("origin") == "chat"), None)
            if chat:
                return {**chat, "existing": True}
            raise ValueError("this message already has a commitment; one per signal")
        return k.store.create("commitment", key, payload, deadline=deadline, now=now, reason="commitment:add")


def update(k, entity_id, *, kind=None, what=None, quote=UNSET, due_at=UNSET, timed=False, prepare=UNSET, repeat=UNSET,
           every_days=None, output=UNSET, now):
    """Change an open commitment; what/kind must stay valid, a reminder needs a due time, and setting due_at
    clears reminded_at so the new time reminds again. `prepare` "" clears it (and the output); `repeat` starts a new
    series anchored at the resulting due time, "none" ends it; due_at alone on a series moves only this occurrence."""
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    what_clean = text(what, "what", WHAT_MAX, required=True) if what is not None else None
    quote_clean = UNSET if quote is UNSET else (None if quote is None else text(quote, "quote", QUOTE_MAX))
    due_clean = _due(due_at) if due_at is not UNSET else UNSET
    with k.store.atomic():
        e = k.store.get(entity_id)
        if e is None or e["kind"] != "commitment":
            raise KeyError(f"unknown commitment {entity_id!r}")
        if e["state"] != "open":
            raise ValueError(f"commitment is {e['state']}, not open")
        p = e["payload"]
        new_kind = kind if kind is not None else p.get("kind", "commitment")
        new_what = what_clean if what_clean is not None else p.get("what")
        new_quote = quote_clean if quote_clean is not UNSET else p.get("quote")
        new_due = due_clean if due_clean is not UNSET else p.get("due_at")
        if new_kind == "reminder" and new_due is None:
            raise ValueError("a reminder needs due_at")
        reminded = None if due_clean is not UNSET else p.get("reminded_at")
        created = p.get("created", now)
        changed = (new_kind != p.get("kind", "commitment")
                   or (what_clean is not None and new_what != p.get("what"))
                   or (quote_clean is not UNSET and new_quote != p.get("quote"))
                   or (due_clean is not UNSET and new_due != p.get("due_at")))
        if changed and due_clean is UNSET and withdraw_notices(k, entity_id, "commitment:updated", now):
            reminded = None  # the old reminder was withdrawn; let the next tick redraft with the new text
        payload = {"what": new_what, "quote": new_quote, "kind": new_kind, "due_at": new_due, "reminded_at": reminded}
        if due_clean is not UNSET:
            payload["timed"] = bool(timed and new_due is not None)  # a new due replaces the old one's flag
        payload.update(extras_update(k, p, new_due, prepare, repeat, every_days, output))
        if due_clean is not UNSET and "prep" in p:
            payload["prep"] = None  # a new time runs the prepared run again
        series = payload.get("repeat", p.get("repeat"))
        moved = patch(k.store, entity_id, reason="commitment:update", payload=payload,
                      deadline=_deadline(new_due, created, series, payload.get("occurrence", p.get("occurrence")), k.tz()), now=now)
        if moved and changed and due_clean is not UNSET:
            withdraw_notices(k, entity_id, "commitment:updated", now)
        return moved


def extras_update(k, p, due, prepare, repeat, every_days, output):
    """Payload fields an update's extras change (none when it gives none). Validated on the resulting state."""
    if (prepare, repeat, output) == (UNSET, UNSET, UNSET) and every_days is None:
        return {}
    kept = p.get("prepare") if prepare is UNSET else (prepare.strip() or None) if isinstance(prepare, str) else prepare
    if kept is None and output not in (UNSET, None):
        raise ValueError("output needs prepare")
    raw = {"prepare": kept, "output": (p.get("output") if output is UNSET else output) if kept else None}
    anchor = repeat not in (UNSET, "none")
    if anchor:
        raw.update(repeat=repeat, every_days=every_days)
    elif every_days is not None:
        raise ValueError("every_days needs repeat=days")
    got = extras(raw, due, k.tz())
    fields = {"prepare": got.get("prepare"), "output": got.get("output")}
    if repeat == "none":
        fields.update(repeat=None, occurrence=None)
    elif anchor:
        fields.update(repeat=got["repeat"], occurrence=got["occurrence"], occurrences=p.get("occurrences", 0))
    return {f: v for f, v in fields.items() if p.get(f) != v}


def advance(k, e, after, reason, now, at=None):
    """Move a repeating commitment to `at`, else its next occurrence after `after` (inside the caller's transaction):
    the reminder and prepared run are re-armed, the old occurrence's unsent notices are withdrawn."""
    p, tz = e["payload"], k.tz()
    at = at or next_due(p["occurrence"], p["repeat"], max(after, p["occurrence"]), tz)
    moved = patch(k.store, e["id"], reason=reason, now=now, deadline=_deadline(at, p["created"], p["repeat"], at, tz),
                  payload={"occurrence": at, "due_at": at, "reminded_at": None, "prep": None,
                           "occurrences": p.get("occurrences", 0) + 1})
    withdraw_notices(k, e["id"], reason, now)
    return moved


def rollover(k, now):
    """Tick: a repeating commitment whose current occurrence was reminded moves on once the next one is due: to the latest
    occurrence due by now when it is within GRACE (so an unanswered daily reminder still fires every day and `due` fires
    it), else, the series having lapsed, to the next future one without firing; a series never reminded and lapsed past
    GRACE moves on the same way. One bad row cannot stop the step."""
    moved = 0
    for e in k.store.query("commitment", state="open"):
        p, at = e["payload"], None
        if not p.get("repeat"):
            continue
        try:
            if p.get("reminded_at") is None:  # never reminded and lapsed past GRACE: move on without a late fire
                if p.get("due_at") is None or now - p["due_at"] <= GRACE:
                    continue
            else:
                at = next_due(p["occurrence"], p["repeat"], p["occurrence"], k.tz())
                if at > now:
                    continue
                while (later := next_due(at, p["repeat"], at, k.tz())) <= now:
                    at = later
                if now - at > GRACE:
                    at = later  # missed: the first occurrence after now, never a late fire
        except ValueError:
            continue
        with k.store.atomic():
            cur = k.store.get(e["id"])
            q = cur["payload"]
            if cur["state"] == "open" and q.get("occurrence") == p["occurrence"] and (q.get("reminded_at") is None) == (p.get("reminded_at") is None):
                moved += bool(advance(k, cur, now, "commitment:next", now, at))
    return moved


def close(k, entity_id, state, now):
    """Finish an open commitment as done or dropped; replaying any other state is refused. Done on a repeating one
    schedules its next occurrence and leaves it open; dropped ends the series."""
    if state not in ("done", "dropped"):
        raise ValueError("state must be done or dropped")
    with k.store.atomic():
        e = k.store.get(entity_id)
        if e is None or e["kind"] != "commitment":
            raise KeyError(f"unknown commitment {entity_id!r}")
        if e["state"] != "open":
            raise ValueError(f"commitment is {e['state']}, not open")
        if state == "done" and e["payload"].get("repeat"):
            # an occurrence that is not due yet stays: a second tap or a replay must not skip a reminder
            return e if e["payload"]["occurrence"] > now else advance(k, e, now, "commitment:done", now)
        moved = patch(k.store, entity_id, state, expect=("open",), reason=f"commitment:{state}", now=now)
        if moved:
            withdraw_notices(k, entity_id, f"commitment:{state}", now)
        return moved


def _notice_text(what, quote):
    body = f"Reminder: {what}"
    if quote:
        body += f'\nYou wrote: "{quote}"'
    return body[:notifier.TEXT_MAX]


def due(k, now):
    """Tick step: draft one ordinary reminder notice per open dated commitment due at or before now that has
    not been reminded yet, then set reminded_at. Invalid preferences raise before anything is marked."""
    rolled = rollover(k, now)
    pending = [e for e in k.store.query("commitment", state="open")
               if e["payload"].get("due_at") is not None and e["payload"]["due_at"] <= now
               and e["payload"].get("reminded_at") is None]
    if not pending:
        return rolled + runway(k, now)
    preferences(k.home)  # invalid metadata fails the step and leaves every commitment unmarked
    handled = 0
    for candidate in pending:
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            p = e["payload"]
            if (e["state"] != "open" or p.get("due_at") is None or p["due_at"] > now
                    or p.get("reminded_at") is not None):
                continue
            notifier.draft(k, text=_notice_text(p.get("what") or "", p.get("quote")), priority="ordinary",
                           title="Reminder", notice_key=keys.commitment_notice_key(e["id"], p["due_at"]),
                           topic=notifier.COMMITMENT_TOPIC, kind="tell", evidence=[f"commitment:{e['id']}"],
                           extra={"on_time": True} if p.get("timed") else None, now=now)
            patch(k.store, e["id"], reason="commitment:reminded", payload={"reminded_at": now}, now=now)
            handled += 1
    return rolled + handled + runway(k, now)


def runway(k, now):
    """Under the `runway` switch: one code reminder 7 and one 2 days before a dated commitment, each only while
    its window is open and when the commitment was created at least lead+1 days ahead of due_at. Invalid
    preferences mean off; a key that ever had a notice (even withdrawn) is not drafted again."""
    try:
        if not preferences(k.home)["runway"]:
            return 0
    except ValueError:
        return 0
    tz, handled = k.tz(), 0
    for e in k.store.query("commitment", state="open"):
        p = e["payload"]
        due_at = p.get("due_at")
        if due_at is None or due_at <= now:
            continue
        for lead, inside in ((7, 2), (2, 1)):  # the 7-day window closes once the 2-day one opens
            if not due_at - lead * D <= now < due_at - inside * D or due_at - p.get("created", now) < (lead + 1) * D:
                continue
            key = keys.runway_notice_key(e["id"], due_at, lead)
            if one(k.store, "notice", key):
                continue
            when = datetime.fromtimestamp(due_at, tz).strftime("%Y-%m-%d")
            days = int(-(-(due_at - now) // D))
            notifier.draft(k, text=f"Coming up in {days} days ({when}): {p.get('what') or ''}"[:notifier.TEXT_MAX],
                           priority="ordinary", title="Coming up", notice_key=key, topic=notifier.COMMITMENT_TOPIC,
                           kind="tell", evidence=[f"commitment:{e['id']}"], now=now)
            handled += 1
    return handled


def expire(k, now):
    """Expire open commitments whose deadline passed (also done by Store.tick); returns how many moved."""
    moved = 0
    for e in k.store.query("commitment", state="open"):
        if e["deadline"] is not None and e["deadline"] <= now:
            if patch(k.store, e["id"], "expired", expect=("open",), reason="ttl", now=now):
                moved += 1
    return moved


def open_list(k):
    """Open commitments for the intake packet context: id, what and due_at as profile-local ISO 8601 (or None)."""
    rows = sorted(k.store.query("commitment", state="open"),
                  key=lambda e: (e["payload"].get("due_at") is None, e["payload"].get("due_at") or 0, e["id"]))
    tz = k.tz()
    return [{"id": e["id"], "what": (e["payload"].get("what") or "")[:WHAT_MAX],
             "due_at": datetime.fromtimestamp(e["payload"]["due_at"], tz).isoformat()
             if e["payload"].get("due_at") is not None else None}
            for e in rows[:OPEN_LISTED]]


def withdraw_notices(k, entity_id, reason, now):
    """Withdraw unsent notices naming a commitment (evidence commitment:<id>); returns how many withdrew."""
    evidence = f"commitment:{entity_id}"
    removed = 0
    for n in k.store.query("notice", state=notifier.UNSENT):
        if evidence in (n["payload"].get("evidence") or ()):
            if notifier.withdraw(k, n["id"], reason=reason, now=now):
                removed += 1
    return removed
