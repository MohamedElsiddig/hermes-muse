"""Follow-ups (R14): one list over the things that wait on the user. The Store kinds stay separate; `SOURCES` maps a row's kind
to its provider, and a row's ref reads `<kind>:<id>`.

Scaffold (v0.9.8 WPS): the interface and the stubs. Each provider is `items(k, now) -> [row]` (row: ref, kind, title, when, state,
verbs), `act(k, id, verb, now) -> result` (verb done, snooze or drop) and `undo(k, id, now) -> result`. A verb a kind does not
offer raises ValueError. `act` writes its undo snapshot in the same transaction as the change (`payload.undo = {at, verb, prior}`,
`meta.<name>[h].undo` for meta items); `reopen` below is the only writer of the Undo edges.
WP2 replaces the four stubs below (commitment, open_loop, annual_date, suggestion) and adds the list, `parse` and the numbered
reply; touch (WP4), reviews (WP4) and dated (WP5) fill their own modules, which `SOURCES` already points at.
"""
from typing import Callable, NamedTuple

from . import dated, reviews, touch
from .common import patch

UNDO = 600  # seconds after a Done, Drop, Snooze or Stop in which Undo works
VERBS = ("done", "snooze", "drop", "undo")
# kind -> (state Undo returns to, states it may come from)
REOPEN = {"commitment": ("open", ("done", "dropped")), "annual_date": ("active", ("removed",))}


class Provider(NamedTuple):
    items: Callable
    act: Callable
    undo: Callable


def no_items(k, now):
    return []


def not_offered(k, entity_id, *args):
    raise ValueError("this follow-up is not available yet")


SOURCES = {
    "commitment": Provider(no_items, not_offered, not_offered),
    "open_loop": Provider(no_items, not_offered, not_offered),
    "annual_date": Provider(no_items, not_offered, not_offered),
    "suggestion": Provider(no_items, not_offered, not_offered),
    "touch": Provider(touch.items, touch.act, touch.undo),
    "decision": Provider(reviews.items, reviews.act, reviews.undo),
    "dated": Provider(dated.items, dated.act, dated.undo),
}


def reopen(k, entity_id, now, *, payload, deadline=None):
    """Undo of a Done, Drop or Stop: the commitment back to open, the annual date back to active, inside UNDO seconds of the change
    `payload.undo.at` records, with the restored `payload` (the caller builds it from `undo.prior`; the mark itself is cleared here). The one writer of those
    edges; anything else raises. Call it inside the same Store transaction that reads the row."""
    with k.store.atomic():
        e = k.store.get(entity_id)
        if e is None or e["kind"] not in REOPEN:
            raise ValueError("only a commitment or an annual date can be reopened")
        to, sources = REOPEN[e["kind"]]
        at = (e["payload"].get("undo") or {}).get("at")
        if e["state"] not in sources or at is None or not 0 <= now - at <= UNDO or e["payload"].get("forgotten"):
            raise ValueError("there is no change from the last 10 minutes to undo")
        return patch(k.store, entity_id, to, expect=sources, reason="undo", payload={**payload, "undo": None}, deadline=deadline, now=now)
