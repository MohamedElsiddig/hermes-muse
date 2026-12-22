"""Why: a read-only trace of a notice, packet item or any entity back to its packet, rule annotation,
stored result and current live notice. Never writes, never reads preferences."""
import json

from . import candidates, notifier
from .store import keys

EVENTS, LIMIT = 20, 12000
CLIPS = ((300, 20), (150, 10), (80, 5), (40, 2), (20, 1), (10, 1), (5, 1), (0, 0))
GATE_FIELDS = ("priority", "requested_priority", "kind", "topic", "next_eligible", "verified_at",
               "dispatched_at", "sent_at", "delivery_key", "job_id", "execution_id", "receipt", "retries", "type", "score", "components",
               "freshness", "claim", "rationale", "novelty_basis", "decision_needed", "urgent_reason")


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


def _live_summary(e):
    p = e["payload"]
    return {"id": e["id"], "natural_key": e["natural_key"], "state": e["state"], "kind": p.get("kind"),
            "topic": p.get("topic"), "title": str(p.get("title") or "")[:200],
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


def _live_by_id(live, store, notice_id):
    if not isinstance(notice_id, str) or not notice_id:
        return None
    return next((_live_summary(e) for e in live if _chain_has(store, e, notice_id)), None)


def _live_by_key(live, key):
    return next((_live_summary(e) for e in live
                 if e["natural_key"] == key or key in (e["payload"].get("keys") or ())), None)


def _live_from_origin(live, store, now, item, result):
    if isinstance(result, dict):
        if result.get("about"):
            return _live_by_id(live, store, result["about"])
        if result.get("notice"):
            notice = result["notice"]
            return _live_by_id(live, store, notice.get("id") if isinstance(notice, dict) else notice)
    if item:
        if item.get("kind") == "observed":
            key, _ = keys.notice_key(item.get("upstream_id"), [item["url"]] if item.get("url") else [],
                                     item.get("title") or "", item.get("ts") or now)
            return _live_by_key(live, key)
        if item.get("kind") == "notice":
            return _live_by_id(live, store, item.get("ref"))
    return None


def _packet_item(packet, ref):
    p = packet["payload"]
    for group in ("observed", "items"):
        for item in p.get(group) or []:
            if isinstance(item, dict) and item.get("ref") == ref:
                return item
    return None


def _entity(store, e, now, live):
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
        live_notice = _live_by_id(live, store, eid)
    else:
        live_notice = _live_from_origin(live, store, now, item, result)
    return {"shell": {f: e[f] for f in ("id", "kind", "natural_key", "state", "state_since", "deadline",
                                       "attempts", "version", "updated")},
            "events": history[-EVENTS:], "events_truncated": len(history) > EVENTS,
            "origin": origin, **{f: p.get(f) for f in GATE_FIELDS},
            "supersedes": p.get("supersedes"), "superseded_by": superseded_by,
            "keys": list(p.get("keys") or []),
            "decisions": candidates.decisions_of(store, eid)[-EVENTS:],
            "packet": _packet_summary(packet) if packet else None,
            "item": _annotation(item) if item else None, "result": result, "live_notice": live_notice}


def _packet(store, packet_id, ref, now, live):
    packet = store.get(packet_id)
    if not packet or packet["kind"] != "packet":
        raise KeyError(f"unknown packet {packet_id!r}")
    item = _packet_item(packet, ref)
    if item is None:
        raise KeyError(f"{ref!r} is not an item of packet {packet_id!r}")
    results = packet["payload"].get("results")
    result = results.get(ref) if isinstance(results, dict) else None
    return {"packet": _packet_summary(packet), "annotation": _annotation(item), "result": result,
            "live_notice": _live_from_origin(live, store, now, item, result)}


def trace(store, now, *, entity_id=None, packet_id=None, ref=None):
    """Read-only trace by entity id, or by a packet and one of its item refs."""
    if entity_id:
        if packet_id or ref:
            raise ValueError("use entity_id alone, or packet_id with ref")
        e = store.get(entity_id)
        if not e:
            raise KeyError(f"unknown entity {entity_id!r}")
        return _bounded(_entity(store, e, now, notifier.events(store, now)))
    if packet_id and ref:
        return _bounded(_packet(store, packet_id, ref, now, notifier.events(store, now)))
    if packet_id or ref:
        raise KeyError("packet_id and ref must be given together")
    raise KeyError("pass entity_id, or packet_id and ref")
