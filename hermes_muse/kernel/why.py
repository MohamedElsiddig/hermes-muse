"""Why: a read-only trace of a notice, packet item or any entity back to its packet, rule annotation,
stored result and current live notice. Never writes, never reads preferences."""
import json
from datetime import datetime, timezone

from . import candidates, notifier
from .common import local_day
from .store import keys

EVENTS, LIMIT = 20, 12000
CLIPS = ((300, 20), (150, 10), (80, 5), (40, 2), (20, 1), (10, 1), (5, 1), (0, 0))
GATE_FIELDS = ("priority", "requested_priority", "kind", "topic", "next_eligible", "verified_at",
               "dispatched_at", "sent_at", "delivery_key", "job_id", "execution_id", "receipt", "retries", "type", "score", "components",
               "freshness", "claim", "rationale", "novelty_basis", "decision_needed", "urgent_reason")
TEXT_FIELDS = ("topic", "claim", "rationale", "novelty_basis", "decision_needed", "urgent_reason")


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# One plain sentence per reason (R11). {at} is " until 18:00" (or "" when the row has no time); no notice text ever goes in.
SAY = {
    "no_evidence": "Not sent: it had no evidence behind it", "expired": "Not sent: it was out of date",
    "duplicate": "Not sent: you already heard about this", "below_threshold": "Not sent: it did not seem important enough",
    "no_decision_value": "Not sent: there was nothing for you to decide", "interest_closed": "Withdrawn: you stopped following that interest",
    "learned_quiet": "Not sent: you rated this kind of notice stop or not useful", "topic_blocked": "Not sent: the topic is blocked in your settings",
    "priority_off": "Not sent: notices of this priority are off in your settings", "brief_stale": "Held back: the daily brief was out of date",
    "evidence_stale": "Held back: its evidence got too old to send as it was", "quiet_hours": "Held for quiet hours{at}",
    "budget": "Held{at}: today's limit for this kind of notice is reached", "cooldown": "Held{at}: a similar notice went out recently",
    "withdrawn": "Withdrawn before it was sent", "private_context_wrong_channel": "Not sent: it is private and this route is not a private chat",
    "daily_max": "Held{at}: today's limit of proactive notices is reached", "reserve": "Held{at}: the rest of today is kept for later",
    "busy_day": "Held{at}: a full day, so this small one waits for tomorrow",
    "min_gap": "Held{at}: too soon after the last notice", "active_user": "Held{at}: you were typing",
    "presence_active": "Held{at}: you were busy in the app", "urgent_bypass": "Sent now: it was urgent",
    "cooldown_active": "Held{at}: this topic is resting after a recent notice", "already_offered_ignored": "Held{at}: a question on this topic is still unanswered",
    "proactive_off": "Not sent: proactive notices are off", "recheck_pending": "Held{at}: being double-checked before sending",
    "recheck_approved": "Checked again and approved", "recheck_revised": "Checked again and reworded", "recheck_suppressed": "Not sent: the last check found it no longer needed",
    "recheck_deferred": "Held{at}: the last check moved it later", "recheck_uncited": "Held{at}: the check had no evidence for dropping it",
    "recheck_timeout": "Held{at}: the last check took too long", "recheck_fallback": "Sent without the last check: it did not finish in time",
    "artifact_missing": "Sent without its attachment: the file was missing or changed", "open_question": "Held{at}: another question is still waiting for your answer",
    "shadow": "Not sent: shadow mode is on", "edition_window": "Held for the next batch window{at}", "lookback_daily_cap": "Not sent: one look-back per chat per day",
    "edition_drop": "Left out of the batch by the editor", "edition_rewrite": "Shortened by the editor",
    "edition_editor_fallback": "Sent unedited: the editor did not answer in time", "detector_skip": "Not sent: judged not worth telling you",
    "detector_dropped": "Dropped: nobody answered it in time", "native_unavailable": "Sent as text: the app card could not be shown",
    "native_duplicate": "The app card had already been shown", "native_unknown": "Unclear whether the app card was shown; not resent",
    "draft_approved": "Draft approved by you", "draft_declined": "Draft declined by you", "draft_edited": "Draft edited by you",
    "draft_expired": "Draft expired unsent", "meeting_skip": "Not sent: you were in a meeting", "runway_absorbed": "Folded into an earlier heads-up",
    "prep_late": "The prepared answer came too late; the plain reminder stood",
    "restated": "Left out of the brief: it only repeated an item the brief already lists",
    "subscription_covered": "A subscription already says this renewal, so it is not listed twice",
    "prep_fallback:timeout": "Sent as the plain reminder: the check took too long", "prep_fallback:not_started": "Sent as the plain reminder: the check never started",
    "prep_fallback:empty": "Sent as the plain reminder: the check found nothing to add", "prep_fallback:job_off": "Sent as the plain reminder: the check-in job is off",
    "prep_fallback:circuit": "Sent as the plain reminder: background jobs are paused for today", "prep_fallback:cap": "Sent as the plain reminder: today's limit of checks is reached",
    "prep_fallback:veiled": "Sent as the plain reminder: it touches a private page", "prep_fallback:claim": "Sent as the plain reminder: the answer claimed something it could not have done",
    "prep_fallback:facts": "Sent as the plain reminder: the reworded one changed a time, date or amount",
    "prep_fallback:error": "Sent as the plain reminder: the check failed",
}


def say(row, tz=timezone.utc):
    """One plain sentence for a decision (a decision row or payload): from `reason` and `until` only, so it can carry no
    notice text and is safe for forgotten and private items. An unknown reason gets a generic line, never an invented one."""
    until, at = row.get("until"), ""
    if _number(until):
        t = datetime.fromtimestamp(until, tz)
        same = _number(row.get("at")) and local_day(until, tz) == local_day(row["at"], tz)
        at = " until " + t.strftime("%H:%M" if same else "%Y-%m-%d %H:%M")
    return SAY.get(row.get("reason"), "Decision recorded; no plain reason is available").format(at=at)


def decisions(store, since=0, tz=timezone.utc):
    """The decision log (kernel.candidates) newest first: ids, enums, numbers and the plain `line`, never notice text."""
    rows = []
    for e in store.query("decision", state="logged", since=since):
        p = e["payload"]
        if p.get("at", 0) < since:
            continue
        row = {"id": e["id"], **{f: p.get(f) for f in ("subject", "stage", "reason", "verdict", "category", "at")}, "line": say(p, tz)}
        if _number(p.get("score")):
            row["score"] = p["score"]
        if parts := {n: v for n, v in (p.get("components") or {}).items() if n in candidates.COMPONENTS and _number(v)}:
            row["components"] = parts
        rows.append(row)
    return sorted(rows, key=lambda r: (-(r["at"] or 0), r["id"]))


def latest_lines(store, since, tz=timezone.utc):
    """{notice id: plain line of its newest decision} for the list of SENT notices, in one pass. A hold or withdrawal is
    stale once the notice went out, so only a decision that describes a send (verdict sent or fallback) is shown."""
    newest = {}
    for r in reversed(decisions(store, since, tz)):  # oldest first, so the newest wins
        newest[r["subject"]] = r
    return {sid: r["line"] for sid, r in newest.items() if r["verdict"] in ("sent", "fallback")}


def _forgotten(store, p):
    """True when the notice, or what it was raised from, was forgotten: its text must not explain anything. A forget
    leaves sent notices as they were, so the source is looked up here."""
    refs = [str(r) for r in (*(p.get("evidence") or ()), p.get("interest_id")) if r]
    # evidence names an entity either by id or as "<kind>:<id>"
    return bool(p.get("forgotten")) or any(
        (e := store.get(ref) or store.get(ref.partition(":")[2])) and e["payload"].get("forgotten") for ref in refs)


def _clip_value(value, text_limit, item_limit):
    if isinstance(value, str):
        return value[:text_limit]
    if isinstance(value, dict):
        kept = sorted(value.items(), key=lambda kv: str(kv[0]))[:item_limit]
        return {str(k)[:max(text_limit, 1)]: _clip_value(v, text_limit, item_limit) for k, v in kept}
    if isinstance(value, (list, tuple)):
        return [_clip_value(v, text_limit, item_limit) for v in value[:item_limit]]
    return value if value is None or isinstance(value, (int, float, bool)) else str(value)[:text_limit]


def _bounded(result):
    raw = json.dumps(result, ensure_ascii=False, sort_keys=True, default=str)
    if len(raw) <= LIMIT:
        return result
    clipped = result
    for text_limit, item_limit in CLIPS:
        clipped = {key: _clip_value(value, text_limit, item_limit) for key, value in result.items()}
        events = result.get("events")
        if isinstance(events, list):
            kept = events[-item_limit:] if item_limit else []
            clipped["events"] = [_clip_value(e, text_limit, item_limit) for e in kept]
            if len(kept) < len(events) and "events_truncated" in clipped:
                clipped["events_truncated"] = True
        raw = json.dumps(clipped, ensure_ascii=False, sort_keys=True, default=str)
        if len(raw) <= LIMIT:
            break
    return clipped


def _packet_summary(packet):
    p = packet["payload"]
    return {"id": packet["id"], "job": p.get("job"), "state": packet["state"], "issued_at": p.get("issued_at")}


def _annotation(item):
    raw = item.get("rule")
    if isinstance(raw, dict):
        name, do = raw.get("name"), raw.get("do")
    else:
        name, do = (raw if isinstance(raw, str) else None), item.get("do")
    return {"rule": name, "do": do, "thread": item.get("thread"), "goal": item.get("goal"),
            "assignment": item.get("assignment")}


def _withheld(store, e, view):
    """{} when the trace may show `e` whole, else the mark saying why its text and keys are left out."""
    if _forgotten(store, e["payload"]):
        return {"forgotten": True}
    return {} if view(e) is e else {"hidden": True}


def _live_summary(store, e, view):
    p = e["payload"]
    shell = {"id": e["id"], "natural_key": e["natural_key"], "state": e["state"], "kind": p.get("kind")}
    if mark := _withheld(store, e, view):
        return {**shell, "natural_key": "", **mark}
    return {**shell, "topic": p.get("topic"), "title": str(p.get("title") or "")[:200],
            "text": str(notifier.text_of(p))[:300]}


def _chain_has(store, e, notice_id):
    seen, current = set(), e
    while current is not None and current["id"] not in seen:
        if current["id"] == notice_id:
            return True
        seen.add(current["id"])
        prev = current["payload"].get("supersedes")
        current = store.get(prev) if isinstance(prev, str) and prev else None
    return False


def _live_by_id(live, store, view, notice_id):
    if not isinstance(notice_id, str) or not notice_id:
        return None
    return next((_live_summary(store, e, view) for e in live if _chain_has(store, e, notice_id)), None)


def _live_by_key(live, store, view, key):
    return next((_live_summary(store, e, view) for e in live
                 if e["natural_key"] == key or key in (e["payload"].get("keys") or ())), None)


def _live_from_origin(live, store, view, now, item, result):
    if isinstance(result, dict):
        if result.get("about"):
            return _live_by_id(live, store, view, result["about"])
        if result.get("notice"):
            notice = result["notice"]
            return _live_by_id(live, store, view, notice.get("id") if isinstance(notice, dict) else notice)
    if item:
        if item.get("kind") == "observed":
            key, _ = keys.notice_key(item.get("upstream_id"), [item["url"]] if item.get("url") else [],
                                     item.get("title") or "", item.get("ts") or now)
            return _live_by_key(live, store, view, key)
        if item.get("kind") == "notice":
            return _live_by_id(live, store, view, item.get("ref"))
    return None


def _packet_item(packet, ref):
    p = packet["payload"]
    for group in ("observed", "items"):
        for item in p.get(group) or []:
            if isinstance(item, dict) and item.get("ref") == ref:
                return item
    return None


def _entity(store, e, now, live, view, tz):
    p, eid = e["payload"], e["id"]
    history = store.events(eid)
    origin = p.get("origin") if isinstance(p.get("origin"), dict) else None
    packet = item = result = None
    if origin:
        pid, iref = origin.get("packet_id"), origin.get("item_ref")
        found = store.get(pid) if isinstance(pid, str) and pid else None
        if found and found["kind"] == "packet":
            packet = found
            if isinstance(iref, str) and iref:
                item = _packet_item(packet, iref)
                results = packet["payload"].get("results")
                result = results.get(iref) if isinstance(results, dict) else None
    superseded_by = p.get("superseded_by")
    if not superseded_by and e["kind"] == "notice":
        newer = [n for n in store.query("notice", natural_key=e["natural_key"])
                 if n["payload"].get("supersedes") == eid]
        if newer:
            superseded_by = max(newer, key=lambda n: (n["payload"].get("generation", 0), n["state_since"], n["id"]))["id"]
    if e["kind"] == "notice":
        live_notice = _live_by_id(live, store, view, eid)
    else:
        live_notice = _live_from_origin(live, store, view, now, item, result)
    gone = _withheld(store, e, view)
    shell = {f: e[f] for f in ("id", "kind", "natural_key", "state", "state_since", "deadline", "attempts", "version", "updated")}
    return {**gone, "shell": {**shell, **({"natural_key": ""} if gone else {})},
            "events": history[-EVENTS:], "events_truncated": len(history) > EVENTS,
            "origin": origin, **{f: p.get(f) for f in GATE_FIELDS if not (gone and f in TEXT_FIELDS)},
            "supersedes": p.get("supersedes"), "superseded_by": superseded_by,
            "keys": [] if gone else list(p.get("keys") or []),
            "decisions": (log := candidates.decisions_of(store, eid)[-EVENTS:]), "lines": [say(d, tz) for d in log],
            "packet": _packet_summary(packet) if packet else None,
            "item": _annotation(item) if item else None, "result": result, "live_notice": live_notice}


def _packet(store, packet_id, ref, now, live, view):
    packet = store.get(packet_id)
    if not packet or packet["kind"] != "packet":
        raise KeyError(f"unknown packet {packet_id!r}")
    item = _packet_item(packet, ref)
    if item is None:
        raise KeyError(f"{ref!r} is not an item of packet {packet_id!r}")
    results = packet["payload"].get("results")
    result = results.get(ref) if isinstance(results, dict) else None
    return {"packet": _packet_summary(packet), "annotation": _annotation(item), "result": result,
            "live_notice": _live_from_origin(live, store, view, now, item, result)}


def trace(store, now, *, entity_id=None, packet_id=None, ref=None, view=lambda e: e, tz=timezone.utc):
    """Read-only trace by entity id, or by a packet and one of its item refs. `view` (claims.veil) for job runs."""
    if entity_id:
        if packet_id or ref:
            raise ValueError("use entity_id alone, or packet_id with ref")
        e = store.get(entity_id)
        if not e:
            raise KeyError(f"unknown entity {entity_id!r}")
        return _bounded(_entity(store, e, now, notifier.events(store, now), view, tz))
    if packet_id and ref:
        return _bounded(_packet(store, packet_id, ref, now, notifier.events(store, now), view))
    if packet_id or ref:
        raise KeyError("packet_id and ref must be given together")
    raise KeyError("pass entity_id, or packet_id and ref")
