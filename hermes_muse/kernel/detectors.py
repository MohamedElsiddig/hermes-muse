"""Store-state detectors: code watches its own records and only a fire reaches the model, as a patrol item.

A detector is a whitelisted type over one Store row, validated here; a spec holds names and values, never
expressions or code. `ensure` keeps the built-in goal_deadline and goal_field detectors of every open goal; `push`
records an event someone else delivered. Nothing polls an external source.

The baseline is the present: creating or re-arming never fires for what is already so. Every tick compares each
detector with its row and writes only when something differs or the heartbeat (next_check_at) is due, inside one
transaction with the fire, so concurrent ticks evaluate once. A change the user (or Muse itself) just made is
absorbed; one about a goal the user heard of lately, or within 6h of the last fire, waits and keeps the baseline.
A pending fire is offered to patrol, answered with send or skip, and dropped after FIRE_TTL.
"""
import hashlib
import json
import logging
from datetime import datetime

from ..host.sessions import redact
from . import candidates, goals, notifier, sources
from .common import D, H, clip, one, patch, preferences
from .store import keys

log = logging.getLogger(__name__)

GOAL_TYPES = ("goal_deadline", "goal_field")
TYPES = (*GOAL_TYPES, "entity_field")  # a push detector is made only by push()
FIELDS = {  # entity_field whitelist; `status` is the row's state (a waiting goal counts as active)
    "goal": ("status", "deadline", "waiting_user", "no_fade", "title"),
    "commitment": ("status", "due_at"), "interest": ("status",), "assignment": ("status", "expected_end"),
    "notice": ("status",), "suggestion": ("status",)}
NUMERIC = ("deadline", "due_at", "expected_end")
BOOLEAN = ("waiting_user", "no_fade")
OPEN = {"goal": goals.OPEN, "commitment": ("open",), "interest": ("active",), "suggestion": ("pending",),
        "assignment": ("running", "waiting", "stalled", "lost"), "notice": ("drafted", "scheduled", "sending", "unknown")}
OPS = ("change", "equals", "threshold")
STOPS = ("target_closed", "first_fire")
USER_REASONS = ("update:user", "create:user", "commitment:update", "commitment:done", "commitment:dropped",
                "feedback:", "forget")
MUSE_REASONS = ("update:fade", "update:executor", "create:")  # already told, or Muse's own doing
WRITER_REASONS = (*USER_REASONS, *MUSE_REASONS, "sync", "goal_file_removed")
BUILTIN_TTL = 30 * D
COOLDOWN = 6 * H
FIRE_TTL = D
MAX_FIRES = 2          # pending per detector
OFFERS = 2             # a fire whose packet went unanswered is offered once more
PER_PACKET = 2
SEEN_MAX, SEEN_TTL = 200, 7 * D  # the age limit applies to push events only
BACKOFF = 10 * 60


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:24]


def check_spec(detector_type, spec):
    """(target kind, target id, fields) of a valid spec; ValueError for anything outside the whitelist."""
    if detector_type not in TYPES or not isinstance(spec, dict):
        raise ValueError(f"detector type must be one of {', '.join(TYPES)}, with a spec object")
    if detector_type in GOAL_TYPES:
        allowed = {"goal_id"} if detector_type == "goal_deadline" else {"goal_id", "fields"}
        fields = ["deadline"] if detector_type == "goal_deadline" else spec.get("fields")
        if (set(spec) != allowed or not isinstance(spec.get("goal_id"), str) or not isinstance(fields, list)
                or not fields or not set(fields) <= set(FIELDS["goal"])):
            raise ValueError(f"{detector_type} takes {', '.join(sorted(allowed))}; fields are {', '.join(FIELDS['goal'])}")
        return "goal", f"goal:{spec['goal_id']}", fields
    kind, field, op = spec.get("kind"), spec.get("field"), spec.get("op")
    if (set(spec) - {"kind", "id", "field", "op", "value"} or kind not in FIELDS or field not in FIELDS[kind]
            or op not in OPS or not isinstance(spec.get("id"), str)):
        raise ValueError(f"entity_field takes kind, id, field, op ({', '.join(OPS)}) and value, from the whitelist only")
    value = spec.get("value")
    number = type(value) in (int, float) and value == value
    if not (value is None if op == "change" else number and field in NUMERIC if op == "threshold"
            else number if field in NUMERIC else type(value) is bool if field in BOOLEAN else isinstance(value, str)):
        raise ValueError(f"value does not fit op {op} on {field}")
    return kind, spec["id"], [field]


def values(e, fields):
    """The watched values of one row; a malformed time raises, which counts as a failed check."""
    p, out = e["payload"], {}
    for name in fields:
        if name == "status":
            value = "active" if e["kind"] == "goal" and e["state"] == "waiting" else e["state"]
        elif name == "waiting_user":
            value = e["state"] == "waiting"
        elif name == "no_fade":
            value = bool(p.get(name))
        elif name == "title":
            value = clip(redact(str(p.get(name) or "")), 200)
        else:
            value = p.get(name)
            if value is not None and type(value) not in (int, float):
                raise ValueError(f"{name} is not a time")
        out[name] = value
    return out


def baseline(detector_type, fields, target, now):
    """The present as the starting point: a deadline already reached is seen, nothing is pending."""
    snapshot = values(target, fields)
    due = snapshot.get("deadline")
    seen = [[_hash(["deadline", due]), now]] if detector_type == "goal_deadline" and due is not None and due <= now else []
    return {"snapshot": snapshot, "watermark": {"at": now, "key": _hash(snapshot)}, "seen_keys": seen, "fires": [],
            "last_checked_at": now, "last_change_at": None, "consecutive_failures": 0, "cooldown_until": None,
            "stopped_by": None}


def _arm(store, found, natural_key, payload, *, deadline, now):
    """Create the detector, or re-arm the stopped or expired row of the same key."""
    if found is None:
        return store.create("detector", natural_key, payload, deadline=deadline, now=now, reason="detect:create")
    return patch(store, found["id"], "active", reason="detect:arm", payload=payload, deadline=deadline, now=now)


def create(k, detector_type, spec, *, owner, scope, cadence, stop_condition, expires, destination, closing=False, now):
    """A detector over one existing row. cadence is the heartbeat in seconds (1h-1d); a change is seen on any tick."""
    kind, target_id, fields = check_spec(detector_type, spec)
    if owner not in ("system", "user") or not isinstance(scope, str) or not 0 < len(scope) <= 200:
        raise ValueError("a detector needs owner system or user, and a scope")
    if type(cadence) is not int or not H <= cadence <= D:
        raise ValueError("cadence must be 3600 to 86400 seconds")
    if stop_condition not in STOPS or destination != "patrol" or type(expires) not in (int, float) or not expires > now:
        raise ValueError(f"stop_condition is one of {', '.join(STOPS)}, destination is patrol, expires is in the future")
    target = k.store.get(target_id)
    if not target or target["kind"] != kind or target["payload"].get("forgotten"):
        raise KeyError(f"unknown {kind} {target_id!r}")
    name = target_id if detector_type != "entity_field" else f"{target_id}|{fields[0]}|{spec['op']}|{spec.get('value')}"
    natural_key = keys.detector_key(detector_type, name)
    payload = {"detector_type": detector_type, "spec": spec, "owner": owner, "scope": scope, "cadence": cadence,
               "stop_condition": stop_condition, "expires": expires, "destination": destination, "closing": bool(closing),
               "next_check_at": now + cadence, **baseline(detector_type, fields, target, now)}
    with k.store.atomic():
        found = one(k.store, "detector", natural_key)
        if found and found["state"] == "active":
            return found
        return _arm(k.store, found, natural_key, payload, deadline=min(now + cadence, expires), now=now)


def stop(store, entity_id, *, now):
    return patch(store, entity_id, "stopped", expect=("active",), reason="detect:stop",
                 payload={"fires": [], "stopped_by": "stop"}, now=now)


def ensure(k, now):
    """The built-in detectors of every open goal: created at the present, renewed, re-armed when a goal reopens."""
    found = {e["natural_key"]: e for e in k.store.query("detector")}
    made = 0
    for goal in k.store.query("goal", state=goals.OPEN):
        for name in GOAL_TYPES:
            d = found.get(keys.detector_key(name, goal["id"]))
            if d and d["state"] == "active":
                if d["payload"]["expires"] < now + BUILTIN_TTL / 2:
                    patch(k.store, d["id"], reason="detect:renew", payload={"expires": now + BUILTIN_TTL}, now=now)
                continue
            if d and d["payload"].get("stopped_by") == "stop":
                continue
            spec = {"goal_id": goal["natural_key"]}
            if name == "goal_field":
                spec["fields"] = list(FIELDS["goal"])
            try:
                create(k, name, spec, owner="system", scope=goal["natural_key"], cadence=D, stop_condition="target_closed",
                       expires=now + BUILTIN_TTL, destination="patrol", now=now)
                made += 1
            except ValueError as exc:  # one malformed goal does not stop the others
                log.warning("Muse could not watch goal %s: %s", goal["natural_key"], exc)
    return made


def writer(store, target):
    """Who last wrote what can be watched on this row: the latest event that is not Muse's own bookkeeping."""
    reasons = [ev["reason"] for ev in store.events(target["id"]) if ev["reason"].startswith(WRITER_REASONS)
               and ev["reason"] not in ("update:cron", "update:kernel")]
    return reasons[-1] if reasons else ""


def told(k, slug, target, now):
    """The user heard about this goal lately, or has a fade question running."""
    if target["payload"].get("fade_at"):
        return True
    ref = f"goal:{slug}"
    return any(p.get("goal_id") == slug or p.get("upstream_id") == ref or ref in (p.get("evidence") or ())
               for p in (e["payload"] for e in k.store.query(
                   "notice", state=notifier.LIVE | set(notifier.SPENT), since=now - candidates.ENTITY_AFTER)))


def briefed(k):
    """The daily brief lists due goals, so a reached deadline needs no second voice."""
    try:
        prefs = preferences(k.home)
    except ValueError:  # invalid preferences hold every notice anyway
        return False
    return prefs["brief"] and notifier.BRIEF_TOPIC not in prefs["blocked_topics"]


def shown(value, tz):
    return datetime.fromtimestamp(value, tz).isoformat(timespec="minutes") if type(value) is float else value


def live(fires, now):
    return [f for f in fires if now - FIRE_TTL < f["at"]]


def evaluate(k, d, now):
    """(next state or None, payload changes, held) of one detector; reads only."""
    p = d["payload"]
    if p["expires"] <= now:
        return "expired", {"fires": [], "stopped_by": "expired"}, False
    fires = live(p["fires"], now)
    out = {"fires": fires} if fires != p["fires"] else {}
    if p["detector_type"] == "push":
        return None, out, False
    kind, target_id, fields = check_spec(p["detector_type"], p["spec"])
    target = k.store.get(target_id)
    gone = not target or bool(target["payload"].get("forgotten"))
    closed = gone or target["state"] not in OPEN[kind]
    # whoever closed the goal knows it, and nothing more is said about something the user had forgotten
    if closed and (p["owner"] == "system" or target and target["payload"].get("forgotten")):
        return "stopped", {"fires": [], "stopped_by": "closed"}, False
    old, new = p["snapshot"], p["snapshot"] if gone else values(target, fields)
    op = p["spec"].get("op", "change")
    key = None
    if p["detector_type"] == "goal_deadline":
        due = new["deadline"]
        if due is not None and due <= now:
            key = _hash(["deadline", due])
    else:
        changed = [f for f in fields if old[f] != new[f]]
        value = p["spec"].get("value")
        if changed and (op == "change"
                        or op == "equals" and new[fields[0]] == value
                        or op == "threshold" and new[fields[0]] is not None and new[fields[0]] >= value
                        and not (old[fields[0]] is not None and old[fields[0]] >= value)):
            key = _hash([old, new, target["updated"]])
    if key and key in {s[0] for s in p["seen_keys"]}:
        key = None
    fire = held = False
    if key:
        if p["detector_type"] == "goal_deadline":
            # set to a time already past: whoever wrote it knows, nothing was "reached"
            absorbed = old["deadline"] != due and due <= target["updated"] or target["state"] == "active" and briefed(k)
        else:
            absorbed = writer(k.store, target).startswith((*USER_REASONS, *MUSE_REASONS))
        if absorbed:
            out["seen_keys"] = [*p["seen_keys"], [key, now]][-SEEN_MAX:]
        else:
            cooling = p["cooldown_until"] and now < p["cooldown_until"] <= now + COOLDOWN
            held = bool(cooling or kind == "goal" and told(k, target["natural_key"], target, now))
            fire = not held
    if fire:
        title = clip(redact(str(target["payload"].get("title") or "(untitled)")), 200)
        diff = {f: [shown(old[f], k.tz()), shown(new[f], k.tz())] for f in fields if old[f] != new[f]}
        what = "its deadline has been reached" if p["detector_type"] == "goal_deadline" else "changed: " + ", ".join(diff)
        if p["detector_type"] == "goal_deadline":
            diff = {"deadline": shown(due, k.tz())}
        out.update(fires=[*fires, {"key": key, "at": now, "title": title, "summary": f"{kind} “{title}”: {what}",
                                   "diff": diff, "offers": 0}][-MAX_FIRES:],
                   seen_keys=[*p["seen_keys"], [key, now]][-SEEN_MAX:], last_change_at=now, cooldown_until=now + COOLDOWN)
    if not held and new != old:
        out.update(snapshot=new, watermark={"at": now, "key": _hash(new)})
    pending = out.get("fires", fires)
    if closed and not pending and not held:
        if p["closing"] and "closing" not in {s[0] for s in p["seen_keys"]}:
            title = clip(redact(str((target or {}).get("payload", {}).get("title") or "(untitled)")), 200)
            out.update(fires=[{"key": "closing", "at": now, "title": title, "diff": {}, "offers": 0,
                               "summary": f"{kind} “{title}” is closed; this check ends"}],
                       seen_keys=[*out.get("seen_keys", p["seen_keys"]), ["closing", now]][-SEEN_MAX:])
        else:
            return "stopped", {**out, "stopped_by": "closed"}, False
    elif p["stop_condition"] == "first_fire" and p["last_change_at"] and not pending:
        return "stopped", {**out, "stopped_by": "fired"}, False
    return None, out, held


def check(k, d, now):
    """Evaluate one detector and write the outcome; True when it fired."""
    p = d["payload"]
    push = p["detector_type"] == "push"
    failures = p.get("consecutive_failures", 0)
    cap = 6 * H if p["detector_type"] == "goal_deadline" else D
    if failures and now < p["next_check_at"] <= now + 2 * cap:  # a clock set far back does not freeze it
        return False
    try:
        state, out, _ = evaluate(k, d, now)
    except Exception as exc:  # backs off and shows in Health; the other detectors still run
        log.warning("Muse detector %s failed: %s", d["id"], type(exc).__name__)
        delay = min(cap, BACKOFF * 2 ** min(failures + 1, 16))
        retry = now + delay + delay * (int(_hash(d["id"]), 16) % 100) / 1000
        patch(k.store, d["id"], reason="detect:failed", now=now, deadline=retry,
              payload={"consecutive_failures": failures + 1, "next_check_at": retry, "last_error": type(exc).__name__})
        return False
    heartbeat = not push and (failures or not now < p["next_check_at"] <= now + p["cadence"])
    if state is None and not out and not heartbeat:
        return False
    deadline = None
    if state is None:
        deadline = p["expires"]
        if not push:
            deadline = now + p["cadence"]
            out.update(next_check_at=deadline, last_checked_at=now, consecutive_failures=0)
    fired = out.get("last_change_at") == now
    patch(k.store, d["id"], state, reason="detect:fire" if fired else f"detect:{state or 'check'}", payload=out,
          deadline=deadline, now=now)
    return fired


def tick(k, now):
    """Tick step: built-ins, then every active detector, in one transaction with its fires."""
    with k.store.atomic():
        made = ensure(k, now)
        fired = sum(check(k, d, now) for d in k.store.query("detector", state="active"))
    return {"created": made, "fired": fired}


def items(k, now):
    """Patrol items of up to PER_PACKET pending fires, oldest first."""
    rows = sorted(((f["at"], d["id"], f) for d in k.store.query("detector", state="active")
                   for f in live(d["payload"]["fires"], now) if f["offers"] < OFFERS), key=lambda r: r[:2])
    return [{"kind": "detector", "ref": f"{i}/{f['key']}", "title": f["title"], "summary": f["summary"], "diff": f["diff"],
             "at": f["at"]} for _, i, f in rows[:PER_PACKET]]


def offered(k, packet_items, now):
    """Count the hand-out; call inside the transaction that creates the packet."""
    for item in packet_items:
        if item["kind"] == "detector":
            entity_id, _, key = item["ref"].partition("/")
            patch(k.store, entity_id, reason="detect:offered", now=now, payload=lambda d: {
                "fires": [{**f, "offers": f["offers"] + 1} if f["key"] == key else f for f in d["payload"]["fires"]]})


def submit(k, i, r, origin, now):
    """send or skip on one fire; the draft passes the same gates as any other model notice."""
    verdict = r.get("verdict")
    if verdict not in ("send", "skip"):
        raise ValueError("a detector item takes verdict send or skip")
    contract = candidates.contract(r)
    if verdict == "send":
        topic = str(r.get("topic") or "").strip()[:100]
        if not (r.get("priority") and topic and contract.get("type")):
            raise ValueError("a detector send needs text, priority, topic and type")
        if topic in notifier.CODE_TOPICS:
            raise ValueError(f"topic {topic!r} is reserved for Muse's own questions and follow-ups")
        if any(r.get(f) is not None for f in ("about", "options", "recommendation", "prepared")):
            raise ValueError("about, options, recommendation and prepared do not apply to a detector item")
    entity_id, _, key = i["ref"].partition("/")
    with k.store.atomic():
        d = k.store.get(entity_id)
        fire = next((f for f in live(d["payload"]["fires"], now) if f["key"] == key), None) if d and d["state"] == "active" else None
        if not fire:
            return {"result": "not_pending"}
        p, out = d["payload"], {"result": "skipped"}
        if verdict == "skip":
            candidates.record_decision(k.store, d, stage="gate", reason="detector_skip", verdict="withdrawn", now=now, tz=k.tz())
        else:
            target = k.store.get(check_spec(p["detector_type"], p["spec"])[1]) if p["detector_type"] != "push" else None
            made = notifier.draft(
                k, text=r.get("text"), priority=r["priority"], title=fire["title"], topic=topic,
                goal_id=target["natural_key"] if target and target["kind"] == "goal" else None,
                interest_id=target["id"] if target and target["kind"] == "interest" else None,
                sources=[fire["url"]] if fire.get("url") else [], source_id=p["spec"].get("source_id"), evidence=[d["id"]],
                contract=contract, origin=origin, notice_key=keys.detector_notice_key(d["id"], key), now=now)
            out = {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}
        patch(k.store, d["id"], reason=f"detect:{verdict}", now=now,
              payload={"fires": [f for f in p["fires"] if f["key"] != key]})
    return out


def push(store, source_id, event, now):
    """Record one delivered event (a webhook route) as a pending fire: "recorded", "duplicate" (seen within 7 days)
    or "stopped" (the caller must then handle the event itself). Nothing is polled."""
    source_id = sources.check_id(source_id)
    if not isinstance(event, dict):
        raise ValueError("a pushed event is an object")
    text = clip(redact(str(event.get("text") or "").strip()), 2000)
    title = clip(redact(str(event.get("title") or "").strip()), 200) or clip(text, 200)
    if not title:
        raise ValueError("a pushed event needs a title or text")
    url = redact(str(event.get("url") or ""))[:1000]
    route = str(event.get("route_hash") or "")[:200]
    key = _hash(str(event.get("message_id") or "") or [title, text, url, event.get("at")])
    natural_key = keys.detector_key("push", f"{source_id}|{route}")
    with store.atomic():
        d = one(store, "detector", natural_key)
        if d and d["state"] == "stopped":
            return "stopped"
        old = d["payload"] if d else {}
        seen = [s for s in old.get("seen_keys", ()) if s[1] > now - SEEN_TTL]
        if key in {s[0] for s in seen}:
            return "duplicate"
        fire = {"key": key, "at": now, "title": title, "summary": text or title, "diff": {}, "url": url, "offers": 0}
        payload = {"detector_type": "push", "spec": {"source_id": source_id, "route": route}, "owner": "user",
                   "scope": source_id, "stop_condition": "target_closed", "destination": "patrol",
                   "expires": now + BUILTIN_TTL, "seen_keys": [*seen, [key, now]][-SEEN_MAX:], "last_change_at": now,
                   "watermark": {"at": now, "key": key}, "consecutive_failures": 0, "stopped_by": None,
                   "fires": [*live(old.get("fires", []), now), fire][-MAX_FIRES:]}
        if d and d["state"] == "active":
            patch(store, d["id"], reason="detect:push", payload=payload, deadline=payload["expires"], now=now)
        else:  # new, or expired after 30 quiet days: a new event arms it again
            _arm(store, d, natural_key, payload, deadline=payload["expires"], now=now)
    return "recorded"
