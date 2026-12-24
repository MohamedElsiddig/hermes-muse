"""Retention (D23): finished rows leave the Store 90 days after they finished, so a tick and a claim do not slow down
month by month. Deleted: packets, runs, candidates, editions and lookbacks; a decision goes when its own 90 days end
(its `expired` state is the end of its life). Blanked, not deleted: the text of withdrawn and expired notices (they stay
as ids, states and decisions). Kept: goals, claims, commitments, annual dates, open loops, tombstones, sent notices,
signals and every row that has not finished (an issued packet, a running run).

Each run handles only the rows that finished since the last one (meta.retention.at), so it costs the same on day 1 and
day 300. forget and why/trace work on what remains: a missing packet or origin only shows as absent.
"""
from .common import D, H, patch
from .recheck import TEXTLESS

META = "retention"
KEEP = 90 * D
EVERY = H
CHUNK = 500  # rows per transaction
PURGE = {"packet": ("submitted", "expired"), "run": ("ok", "degraded", "failed", "abandoned"), "candidate": ("expired",),
         "edition": ("delivered", "silent", "skipped_missed"), "lookback": ("done", "silent", "superseded", "expired"),
         "decision": ("expired",), "meeting": ("done",), "reply_debt": ("expired",),
         "dated": ("done", "dismissed", "expired")}
# seconds an ended row stays; the rest wait KEEP. meeting, reply_debt and dated hold titles, so they go sooner
AFTER = {"decision": 0, "meeting": 30 * D, "reply_debt": 30 * D, "dated": 30 * D}
BLANKED = ("withdrawn", "expired")  # notice states whose text goes


def run(k, now):
    """Tick step: purge what finished before now - KEEP (a decision: when it expired) and blank the notices that did so since
    the last run."""
    last = (k.store.meta(META) or {}).get("at")
    if last is not None and now < last + EVERY:
        return 0
    removed = {}
    for kind, states in PURGE.items():  # a chunk per transaction: the first run after an upgrade must not hold the write lock
        while True:
            done = k.store.purge(kind, states, now - AFTER.get(kind, KEEP), limit=CHUNK)
            removed[kind] = removed.get(kind, 0) + done
            if done < CHUNK:
                break
    todo = [e for e in k.store.query("notice", state=BLANKED, since=last - KEEP if last is not None else 0, before=now - KEEP)
            if not e["payload"].get("retired")]
    for i in range(0, len(todo), CHUNK):
        with k.store.atomic():
            for e in todo[i:i + CHUNK]:
                patch(k.store, e["id"], reason="retention", payload={**TEXTLESS, "retired": True}, now=now)
    # written last: a run that stopped halfway starts the same window again, and what it did is not done twice
    k.store.set_meta(META, {"at": now, "removed": {name: n for name, n in removed.items() if n}, "blanked": len(todo)})
    return sum(removed.values()) + len(todo)
