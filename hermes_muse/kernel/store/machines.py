"""State machines of every Store v2 entity kind: the single table behind create/transition/tick.

`ttl` lists the non-terminal states: state -> (seconds, exit). seconds=None means the caller must
supply the deadline (expires, lease, next_check); exit=None means the deadline only makes the
entity due for its owner (Goals/Health decide, e.g. a run needs the host's execution status).
Any state not in `ttl` is terminal and carries no deadline.
"""
from dataclasses import dataclass

H, D = 3600, 86400
ANY = None


# How long a notice's evidence stays fresh, by the class it declares. Here so that Health can read it too.
FRESHNESS = {"volatile": 6 * H, "schedule": 24 * H, "research": 7 * D, "standard": 24 * H}


def paused(until, now):
    """Whether a cost-breaker pause (kernel.packets.trip) holds; one ending over 2 days ahead came from a wrong clock."""
    return now < until <= now + 2 * 86400


def stale_after(p):
    return FRESHNESS.get(p.get("freshness"), FRESHNESS["standard"])


@dataclass(frozen=True)
class Machine:
    initial: str
    ttl: dict
    edges: frozenset
    max_attempts: int | None = None
    # (states, window seconds) an existing natural_key must match for create() to return it.
    dedupe: tuple = (ANY, ANY)

    @property
    def states(self):
        return {self.initial, *self.ttl, *(s for edge in self.edges for s in edge)}

    def terminal(self, state):
        return state not in self.ttl


def edges(spec):
    return frozenset((a, b) for a, targets in spec.items() for b in targets.split())


MACHINES = {
    "signal": Machine("new", {"new": (72 * H, "parked")},
                      edges({"new": "disposed parked", "parked": "disposed new"}), max_attempts=3),  # parked -> new: intake.requeue only
    "goal": Machine("active", {"active": (None, None), "waiting": (None, None)},
                    edges({"active": "waiting done cancelled", "waiting": "active done cancelled",
                           "done": "active", "cancelled": "active"})),
    "notice": Machine("drafted", {"drafted": (None, "expired"), "scheduled": (None, "expired"),
                                  "sending": (2 * H, "unknown"), "unknown": (48 * H, "closed_unknown")},
                      edges({"drafted": "scheduled withdrawn expired superseded",
                             "scheduled": "drafted sending withdrawn expired superseded",
                             "sending": "sent failed unknown", "unknown": "sent failed closed_unknown",
                             "failed": "scheduled"}),
                      dedupe=(frozenset({"drafted", "scheduled", "sending", "sent"}), 7 * D)),
    "watch": Machine("active", {"active": (None, "expired")}, edges({"active": "stopped expired"})),
    "interest": Machine("active", {"active": (14 * D, "expired")},
                        edges({"active": "expired stopped", "expired": "active stopped", "stopped": "active"})),
    "idea": Machine("active", {"active": (14 * D, "expired")},
                    edges({"active": "expired stopped", "expired": "active stopped", "stopped": "active"})),
    "feed": Machine("published", {}, edges({"published": "deleted"})),
    "source": Machine("ok", {}, edges({s: "ok limited failing unavailable" for s in ("ok", "limited", "failing", "unavailable")})),
    "finding": Machine("open", {"open": (14 * D, "dismissed")}, edges({"open": "resolved dismissed"})),
    # One judged or duplicate-omitted patrol item; its payload text is scrubbed 30 days later by journal.sweep.
    "candidate": Machine("logged", {"logged": (30 * D, "expired")}, edges({"logged": "expired"})),
    # Why a notice was held, dropped or claimed (kernel.candidates); ids, enums and numbers only.
    "decision": Machine("logged", {"logged": (90 * D, "expired")}, edges({"logged": "expired"})),
    # A user commitment or reminder from an intake message; deadline is code-set (due + 7d, else created + 14d).
    # done/dropped -> open exist only for followups.reopen (Undo within 10 minutes, reason `undo`).
    "commitment": Machine("open", {"open": (None, "expired")}, edges({"open": "done dropped expired", "done": "open", "dropped": "open"})),
    # Something still hanging (kernel.loops); open is dropped by its code-set deadline, snoozed reopens by its own.
    "open_loop": Machine("open", {"open": (30 * D, "dropped"), "snoozed": (None, "open")},
                         edges({"open": "snoozed resolved dropped", "snoozed": "open resolved dropped",
                                "resolved": "open", "dropped": "open"})),
    # What is known about the user (kernel.claims): one value per (subject, predicate) counts, replaced ones stay as
    # history; a guess that contradicts the user stays active beside it, flagged. Guesses expire by payload stale_after.
    "claim": Machine("active", {}, edges({"active": "superseded retracted", "superseded": "active retracted",
                                          "retracted": "active"})),
    # An annual date the user stated (birthday, anniversary, renewal, deadline); untimed, never expires.
    # removed -> active exists only for followups.reopen (Undo within 10 minutes).
    "annual_date": Machine("active", {}, edges({"active": "removed", "removed": "active"})),
    # A subscription the user stated (kernel.subscriptions): one rule, every renewal is worked out from it; untimed, never expires.
    "subscription": Machine("active", {}, edges({"active": "paused cancelled", "paused": "active cancelled", "cancelled": "active"})),
    # A soft commitment or described project awaiting the user's yes/no; one notice, 7 days, then expired.
    "suggestion": Machine("pending", {"pending": (7 * D, "expired")}, edges({"pending": "accepted dismissed expired"})),
    # A code-mined workflow improvement suggestion judged in nightly; expires after 30 days if left open.
    "opportunity": Machine("open", {"open": (30 * D, "expired")}, edges({"open": "accepted dismissed expired"})),
    "memory_receipt": Machine("pending_notice", {"pending_notice": (24 * H, "noticed")},
                       edges({"pending_notice": "noticed", "noticed": "pending_notice"})),
    # One delivery window of one day (kernel.editions); deadline = window end + grace.
    "edition": Machine("pending", {s: (None, "skipped_missed") for s in ("pending", "evaluating", "evaluated")},
                       edges({"pending": "evaluating delivered silent skipped_missed",
                              "evaluating": "evaluated delivered silent skipped_missed",
                              "evaluated": "delivered silent skipped_missed"})),
    # One quiet episode of a private conversation (kernel.lookback): armed until the debounce passed, then ready.
    "lookback": Machine("armed", {"armed": (None, "expired"), "ready": (None, "expired")},
                        edges({"armed": "ready superseded expired", "ready": "done silent superseded expired"})),
    # A calendar event the patrol saw (kernel.meetings): deadline = end + 12h (code-set, moved on every upsert); a declined
    # one is `cancelled` until the same deadline, then `done` too, so only `done` (an end state) is ever purged.
    "meeting": Machine("upcoming", {"upcoming": (None, "done"), "cancelled": (None, "done")},
                       edges({"upcoming": "done cancelled", "cancelled": "upcoming done"})),
    # A dated item a source mentioned: a trip leg, a trial end, a renewal or an expiry (kernel.dated); deadline = at + 1d (code-set,
    # moved when a later mail reschedules it). The ended states are purged after 30 days.
    "dated": Machine("upcoming", {"upcoming": (None, "expired")}, edges({"upcoming": "done dismissed expired"})),
    # A mail thread someone owes a reply on (kernel.replies): `open` is code-set to last seen + 7d (a thread the patrol stops seeing
    # expires), `closed` (answered) to closed + 30d. `expired` is an end state: a thread seen again after it is a new row.
    "reply_debt": Machine("open", {"open": (None, "expired"), "closed": (None, "expired")},
                          edges({"open": "closed expired", "closed": "open expired"}),
                          dedupe=(frozenset({"open", "closed"}), ANY)),
    # A code-checked condition over Store rows, or pushed events (kernel.detectors); deadline = next check or expiry.
    "detector": Machine("active", {"active": (None, None)},
                        edges({"active": "stopped expired", "stopped": "active", "expired": "active"})),
    "packet": Machine("issued", {"issued": (None, "expired")}, edges({"issued": "submitted expired"})),
    "run": Machine("running", {"running": (2 * H, None)}, edges({"running": "ok degraded failed abandoned"})),
    # One piece of work handed to an executor. `running` is due at min(expected end, last check + 2h) and the patrol or
    # kernel.assignments decides; `stalled` and `lost` wait for the user, whose goal keeps its own fade clock.
    "assignment": Machine("running", {"running": (None, None), "waiting": (3 * D, "stalled")},
                          edges({"running": "waiting done failed stalled stopped lost",
                                 "waiting": "running done failed stalled stopped lost",
                                 "stalled": "running done failed stopped", "lost": "running done failed stopped"})),
    # Forgotten keys: old evidence must not recreate what the user deleted.
    "tombstone": Machine("forgotten", {}, frozenset()),
}


def machine(kind):
    try:
        return MACHINES[kind]
    except KeyError:
        raise ValueError(f"Unknown entity kind {kind!r}") from None
