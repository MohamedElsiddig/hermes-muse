"""Commitments and reminders: explicit user promises or intentions captured from one saved private message.

A commitment payload is {what, quote, kind, due_at, signal_ref, created, reminded_at}; `what` and the optional
`quote` are redacted and clipped, `due_at` is an epoch time or None, and `kind` is commitment or reminder.
Code sets the deadline: due_at + 7 days when dated, else created + 14 days. One message carries at most one
commitment; `commit:<sha256(signal_ref|normalized what)[:24]>` identifies it, so a replayed add returns the row.
The tick step `commitments` drafts one ordinary `tell` notice per open dated commitment at due_at (topic
muse-commitment, notice key commitment:<id>:<due_at>, evidence commitment:<id>, text built from what and quote)
and sets reminded_at, even when the draft already exists or is withdrawn by blocked_topics; invalid preferences
fail the step before anything is marked. Updating due_at clears reminded_at so a new due time reminds again.
"""
import re
from datetime import datetime

from ..host.sessions import redact
from . import notifier
from .common import D, one, patch, preferences
from .store import keys

KINDS = ("commitment", "reminder")
WHAT_MAX, QUOTE_MAX = 300, 500
OPEN_LISTED = 20
KEEP = 7 * D
UNDATED = 14 * D
UNSET = object()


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


def _deadline(due_at, created):
    return due_at + KEEP if due_at is not None else created + UNDATED


def has_time(value):
    """Whether an ISO 8601 due string carries a time of day (code-derived; the model never sets `timed`)."""
    return isinstance(value, str) and re.search(r"[T ]\d", value.strip()) is not None


def _payload(kind, what_clean, quote_clean, due_at, signal_ref, created, reminded_at=None, timed=False):
    return {"what": what_clean, "quote": quote_clean, "kind": kind, "due_at": due_at,
            "signal_ref": signal_ref, "created": created, "reminded_at": reminded_at, "timed": bool(timed and due_at is not None)}


def add(k, signal_ref, *, kind="commitment", what, quote=None, due_at=None, timed=False, now):
    """Create a commitment for one signal: idempotent by natural key, at most one commitment per signal, and
    a forgotten natural key (tombstone) refuses old evidence."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    what_clean = text(what, "what", WHAT_MAX, required=True)
    quote_clean = text(quote, "quote", QUOTE_MAX) if quote is not None else None
    due = _due(due_at)
    if kind == "reminder" and due is None:
        raise ValueError("a reminder needs due_at")
    signal_ref = str(signal_ref)
    key = keys.commitment_key(signal_ref, what_clean)
    payload = _payload(kind, what_clean, quote_clean, due, signal_ref, now, timed=timed)
    deadline = _deadline(due, now)
    with k.store.atomic():
        if one(k.store, "tombstone", key):
            raise ValueError("this commitment was forgotten; old evidence cannot recreate it")
        existing = one(k.store, "commitment", key)
        if existing:
            return existing
        if any(e["payload"].get("signal_ref") == signal_ref for e in k.store.query("commitment")):
            raise ValueError("this message already has a commitment; one per signal")
        return k.store.create("commitment", key, payload, deadline=deadline, now=now, reason="commitment:add")


def update(k, entity_id, *, kind=None, what=None, quote=UNSET, due_at=UNSET, timed=False, now):
    """Change an open commitment; what/kind must stay valid, a reminder needs a due time, and setting due_at
    clears reminded_at so the new time reminds again."""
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
        moved = patch(k.store, entity_id, reason="commitment:update", payload=payload,
                      deadline=_deadline(new_due, created), now=now)
        if moved and changed and due_clean is not UNSET:
            withdraw_notices(k, entity_id, "commitment:updated", now)
        return moved


def close(k, entity_id, state, now):
    """Finish an open commitment as done or dropped; replaying any other state is refused."""
    if state not in ("done", "dropped"):
        raise ValueError("state must be done or dropped")
    with k.store.atomic():
        e = k.store.get(entity_id)
        if e is None or e["kind"] != "commitment":
            raise KeyError(f"unknown commitment {entity_id!r}")
        if e["state"] != "open":
            raise ValueError(f"commitment is {e['state']}, not open")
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
    pending = [e for e in k.store.query("commitment", state="open")
               if e["payload"].get("due_at") is not None and e["payload"]["due_at"] <= now
               and e["payload"].get("reminded_at") is None]
    if not pending:
        return runway(k, now)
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
    return handled + runway(k, now)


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
