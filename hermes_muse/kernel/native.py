"""Native delivery (pref `native_ui`, default off): the gateway's UI worker (hermes_muse.ui) posts notices as
cards in the profile's Bot Chat instead of muse-deliver sending them as text.

`meta.ui_worker` is the worker's heartbeat, written only while it can deliver. While it is fresh, notifier.claim
leaves every notice to the worker except the ones a card could not show (`text_only`). A card Hermes surely did not
show goes back to muse-deliver. One that may have landed is never sent as text: the worker re-posts the same card into
the same conversation, which Hermes answers `duplicate` rather than showing it twice, and it stays `unknown` otherwise.
"""
import json
import re
from datetime import datetime

from ..host.sessions import clean
from . import candidates, cards, notifier
from .common import H, patch, preferences
from .store import keys

WORKER = "ui_worker"
STALE = 120                # seconds a heartbeat counts; the worker beats every 30
RATE_BACKOFF = 600
CLAIM_KEPT = 2 * H         # a released notice keeps at least this much life for muse-deliver
ROUTE = "bot-chat"
CARD_MAX = 2000            # gateway/plugin_cards.py TEXT_MAX
ATTRS_MAX = 2048           # gateway/plugin_cards.py ATTRS_MAX_CHARS, over json.dumps(attrs, ensure_ascii=False)
PROBES = 5                 # re-posts of one card without a known outcome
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


# Leans toward chat: any line ending in a question mark (full-width too, a trailing emoji or period allowed) or a plain request to answer.
ASKING = re.compile(r"[?\uff1f][^\w\n]*$|\b(?:let me know if you|want me to|would you like|shall i|should i|do you want)\b", re.I | re.M)


def asks_user(store, p):
    """Whether a notice asks the user something, so it needs the assistant's reply (and its buttons): a question, any tap choices, a
    check-in, a promise, a Start or draft card, or text with a question or a request to answer. A pure tell stays a card."""
    return bool(p.get("kind") == "ask" or p.get("card") or p.get("topic") in (notifier.CHECKIN_TOPIC, notifier.PROMISE_TOPIC)
                or cards.asks(store, p) or cards.chat_choices(store, p) or bool(ASKING.search(str(p.get("text") or ""))))


def to_chat(k, job, now):
    """A notice that asks the user something goes out as text on any client, native_ui or not: a card never starts an assistant turn, so
    its buttons and the push notification would be missing, and only Desktop draws the card's own. Marks them `chat_ask`; muse-deliver
    sends them (the worker skips them) and is woken for a due one. The `Choices:` line is set when it claims them."""
    due = False
    for e in k.store.query("notice", state=("drafted", "scheduled")):  # claim schedules a drafted one and may take it in the same call
        p = e["payload"]
        if p.get("chat_ask") or p.get("text_only") or not asks_user(k.store, p):
            continue
        patch(k.store, e["id"], expect=(e["state"],), reason="native:chat_ask", now=now, payload={"chat_ask": True})
        due = due or e["state"] == "scheduled" and (p.get("next_eligible") or 0) <= now
    if due:
        k.adapter.cron.wake(job["id"])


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
            failed = patch(k.store, notice_id, "failed", reason=f"native:{code}", payload={"receipt": receipt}, now=now)
            if e["payload"].get("forgotten"):
                return failed  # nothing left to send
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
    """The card of one claimed notice: the same text muse-deliver would print, through the same redaction. A
    re-post must be identical, or Hermes refuses it as a conflict."""
    card_id = keys.card_id(e["id"])
    out = {"id": card_id, "text": clean(notifier.message([e], home=k.home))}
    if e["payload"].get("ui_card") == 2:  # claimed since the directive: an older card is re-posted as it was
        out["directive"] = {"name": "muse-notice", "attrs": _attrs(card_id, out["text"])}
    return out


def _attrs(card_id, text):
    """Desktop draws the directive instead of the card's text, so the text goes with it."""
    attrs = {"notice_id": card_id, "text": text}
    over = len(json.dumps(attrs, ensure_ascii=False)) - ATTRS_MAX
    if over > 0:
        # shortcut: a long notice is clipped until the buttons' GET answers, until Hermes hands a directive the card text
        attrs["text"] = text[:-(over + 1)] + "…"  # every character dropped frees at least one in the JSON
    return attrs


def uncertain(k, chat, now):
    """[(notice, may go out now)] of the cards a re-post can still settle. Hermes dedupes a card id within one
    conversation only, so a card posted elsewhere, or before a newer conversation took the route, is left alone."""
    if chat.get("superseded"):
        return []
    prefs, tz = preferences(k.home), k.tz()

    found = []
    for e in k.store.query("notice", state=("sending", "unknown")):
        p = e["payload"]
        if not (p.get("ui_claim") and p.get("ui_chat") == chat["id"] and p.get("ui_probes", 0) < PROBES and notifier.text_of(p)):
            continue
        item = notifier.topic_prefs(prefs, p.get("topic"), p.get("on_time"))
        at = notifier.gate(p.get("priority", "ordinary"), item, now, tz)  # None: that priority is off
        if (at is not None and p.get("topic") not in item["blocked_topics"] and not notifier.stopped(prefs, p)
                and not notifier.shadowed(prefs, p)):
            found.append((e, at <= now))  # not yet: quiet hours
    return found


def probe(k, notice_id):
    """Count one re-post before it is made, so a crash counts too; None when the notice no longer waits."""
    return patch(k.store, notice_id, expect=("sending", "unknown"), reason="native:probe",
                 payload=lambda e: {"ui_probes": e["payload"].get("ui_probes", 0) + 1})


def probed(k, notice_id, answer, now):
    """A re-post settles a notice only by landing. A refusal proves nothing about the first post, so it never
    releases the notice to text."""
    if answer.get("ok"):
        with k.store.atomic():
            e = k.store.get(notice_id)
            if e and e["state"] in ("sending", "unknown"):
                posted = e["payload"]["ui_claim"] if answer.get("status") == "duplicate" else now
                patch(k.store, notice_id, "sent", reason="native:recovered", now=now,
                      payload={"sent_at": posted, "ui_receipt": answer.get("card_id"),
                               "receipt": {"reason": answer.get("status")}})
    elif answer.get("error") == "card_conflict":  # it exists with other content: no retry can match it
        patch(k.store, notice_id, expect=("sending", "unknown"), reason="native:card_conflict",
              payload={"ui_probes": PROBES})
