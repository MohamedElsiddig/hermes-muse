"""Native delivery (pref `native_ui`, default off): the gateway's UI worker (hermes_muse.ui) posts notices as
cards in the profile's Bot Chat instead of muse-deliver sending them as text.

`meta.ui_worker` is the worker's heartbeat, written only while it can deliver. While it is fresh, notifier.claim
leaves every notice to the worker except the ones a card could not show (`text_only`). A card Hermes surely did not
show goes back to muse-deliver; one that may have landed is `unknown` and never sent again.
"""
from . import candidates, notifier
from .common import H, patch
from .store import keys

WORKER = "ui_worker"
STALE = 120                # seconds a heartbeat counts; the worker beats every 30
RATE_BACKOFF = 600
CLAIM_KEPT = 2 * H         # a released notice keeps at least this much life for muse-deliver
ROUTE = "bot-chat"
# Result codes of ctx.apost_card that mean nothing was shown (hermes_cli/plugin_cards.py, gateway/plugin_cards.py).
# Anything else that is not ok or rate_limited may have landed.
NOT_SHOWN = ("invalid_card", "consent_required", "invalid_target", "no_conversation", "gateway_unavailable",
             "on_event_loop", "group_not_allowed", "refused")


def beat(store, owner, now):
    store.set_meta(WORKER, {"at": now, "owner": owner})


def rest(store, owner):
    """Drop this worker's own heartbeat, so muse-deliver sends again at once."""
    with store.atomic():
        if (store.meta(WORKER) or {}).get("owner") == owner:
            store.set_meta(WORKER, None)


def holds(store, prefs, job, now):
    """Whether a live worker is the sender of `job`'s notices. abs: a heartbeat from a clock that was ahead must not
    hold delivery until the clock catches up."""
    seen = store.meta(WORKER)
    return bool(prefs["native_ui"] and seen and abs(now - seen["at"]) < STALE and job.get("deliver") == ROUTE)


def result(k, notice_id, answer, now):
    """Record what Hermes answered for one claimed notice's card; None when the notice no longer waits for it."""
    with k.store.atomic():
        e = k.store.get(notice_id)
        if not e or e["state"] != "sending" or not e["payload"].get("ui_claim"):
            return None
        code = None if answer.get("ok") else str(answer.get("error"))[:40]
        receipt = {"reason": answer.get("status") if code is None else code}
        log = None
        if code is None:
            moved = patch(k.store, notice_id, "sent", reason="native:sent", now=now,
                          payload={"sent_at": now, "ui_receipt": answer.get("card_id"), "receipt": receipt})
            if answer.get("status") == "duplicate":
                log = "native_duplicate", "duplicate"
        elif answer.get("certain") is False or code not in (*NOT_SHOWN, "rate_limited"):
            moved = patch(k.store, notice_id, "unknown", reason=f"native:{code}", payload={"receipt": receipt}, now=now)
            log = "native_unknown", "held"
        else:
            patch(k.store, notice_id, "failed", reason=f"native:{code}", payload={"receipt": receipt}, now=now)
            limited = code == "rate_limited"
            moved = patch(k.store, notice_id, "scheduled", expect=("failed",), reason="native:released", now=now,
                          payload={"ui_claim": None, "next_eligible": now + RATE_BACKOFF if limited else now,
                                   "text_only": not limited},
                          deadline=max(e["payload"].get("expires_at") or 0, now + CLAIM_KEPT))
            log = "native_unavailable", "held"
        if log:
            candidates.record_decision(k.store, moved, stage="claim", reason=log[0], verdict=log[1], now=now, tz=k.tz())
    if moved["payload"].get("text_only"):
        k.adapter.cron.wake(moved["payload"]["job_id"])
    return moved


def card(k, e):
    """The card of one claimed notice: the same text muse-deliver would print."""
    return {"id": keys.card_id(e["id"]), "text": notifier.message([e], home=k.home)}
