"""Store-state detectors: code watches its own records and only a fire reaches the model, as a patrol item.

A detector is a whitelisted type over one Store row, validated here; a spec holds names and values, never
expressions or code. `ensure` keeps the built-in goal_deadline and goal_field detectors of every open goal; `push`
records an event someone else delivered. Nothing polls an external source.

The baseline is the present: creating or re-arming never fires for what is already so. Every tick compares each
detector with its row and writes only when something differs or the heartbeat (next_check_at) is due, inside one
transaction with the fire, so concurrent ticks evaluate once. A change the user (or Muse itself) just made is
absorbed; one about a goal the user heard of lately, or within 6h of the last fire, waits and keeps the baseline.
With the daily brief on, a reached deadline waits a day for a sent brief that lists the goal.
A pending fire is offered to patrol until answered with send or skip; an unanswered one is dropped after FIRE_TTL
(LONG_TTL for a deadline or a pushed event) with a logged decision, and a deadline that moved drops its old fire.
A pushed event is held by nobody else: one dropped unreviewed (expired, or `proactive` off or `shadow` on) is listed by
title in one code notice.
"""
import hashlib
import json
import logging
from datetime import datetime

from ..host.sessions import redact
from . import brief, candidates, goals, notifier, recheck, sources
from .common import D, H, clip, one, patch, preferences
from .store import Store, keys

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
LONG_TTL = 3 * D       # deadlines and pushed events (nobody else holds them): outlasts a paused or failing patrol
INGEST_WAIT = 0.2      # seconds the gateway hook waits for another writer, per transaction
PATROL_SEEN = 3 * H    # shortcut: a patrol scheduled rarer than this leaves every webhook event to Hermes
NOTICE_LIFE = 3 * D
MAX_FIRES = 2          # pending per detector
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


def baseline(detector_type, fields, target, now, seen_until=None):
    """The present as the starting point: a deadline reached by `seen_until` (now) is seen, nothing is pending."""
    snapshot = values(target, fields)
    due = snapshot.get("deadline")
    seen = [[_hash(["deadline", due]), now]] if detector_type == "goal_deadline" and due is not None and due <= (seen_until or now) else []
    if detector_type == "goal_deadline" and due is not None and 0 < due - now <= 7 * D:  # a lead window already open is known
        seen += [[_hash(["runway", lead, due]), now] for lead in (7, 2) if due - now <= lead * D]
    return {"snapshot": snapshot, "watermark": {"at": now, "key": _hash(snapshot)}, "seen_keys": seen, "fires": [],
            "last_checked_at": now, "last_change_at": None, "consecutive_failures": 0, "cooldown_until": None,
            "stopped_by": None}


def _arm(store, found, natural_key, payload, *, deadline, now):
    """Create the detector, or re-arm the stopped or expired row of the same key."""
    if found is None:
        return store.create("detector", natural_key, payload, deadline=deadline, now=now, reason="detect:create")
    return patch(store, found["id"], "active", reason="detect:arm", payload=payload, deadline=deadline, now=now)


def create(k, detector_type, spec, *, owner, scope, cadence, stop_condition, expires, destination, closing=False, seen_until=None, now):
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
               "next_check_at": now + cadence, **baseline(detector_type, fields, target, now, seen_until)}
    with k.store.atomic():
        found = one(k.store, "detector", natural_key)
        if found and found["state"] == "active":
            return found
        return _arm(k.store, found, natural_key, payload, deadline=min(now + cadence, expires), now=now)


def stop(store, entity_id, *, now):
    return patch(store, entity_id, "stopped", expect=("active",), reason="detect:stop",
                 payload={"fires": [], "stopped_by": "stop"}, now=now)


def ensure(k, now):
    """The built-in detectors of every open goal: created at the present, renewed, re-armed when a goal reopens. A goal
    made since the first tick still hears a deadline that passed before its detector existed."""
    since = k.store.meta("detectors_since")
    if since is None:
        since = now - H  # an upgrade stays silent about the past; a goal made just before this tick is still heard
        k.store.set_meta("detectors_since", since)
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
            born = goal["payload"].get("created")
            born = max(since, born) if d is None and type(born) in (int, float) else None
            try:
                create(k, name, spec, owner="system", scope=goal["natural_key"], cadence=D, stop_condition="target_closed",
                       expires=now + BUILTIN_TTL, destination="patrol", seen_until=born, now=now)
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


def briefing(k):
    try:
        return preferences(k.home)["briefing"]
    except ValueError:  # invalid preferences hold every notice anyway
        return False


def runway(k):
    try:
        return preferences(k.home)["runway"]
    except ValueError:  # an invalid file means off
        return False


def shown(value, tz):
    return datetime.fromtimestamp(value, tz).isoformat(timespec="minutes") if type(value) is float else value


def ttl(p):
    return LONG_TTL if p["detector_type"] in ("goal_deadline", "push") else FIRE_TTL


def live(fires, now, life=FIRE_TTL):
    return [f for f in fires if now - life < f["at"]]


def current(k, d, now):
    """The fires still worth telling: young enough, and about the deadline the goal has now."""
    p = d["payload"]
    fires = live(p["fires"], now, ttl(p))
    if p["detector_type"] != "goal_deadline":
        return fires
    goal = k.store.get(f"goal:{p['spec']['goal_id']}")
    due = goal["payload"].get("deadline") if goal else None
    # the closing note has no `due`; a runway nudge is moot once the deadline is reached
    return [f for f in fires if f.get("due") in (None, due) and not (f.get("runway") and due <= now)]


def evaluate(k, d, now):
    """(next state or None, payload changes, held) of one detector; reads only."""
    p = d["payload"]
    push = p["detector_type"] == "push"
    if push:
        try:
            told_at_all = wanted(preferences(k.home))
        except ValueError:  # no notice can be drafted: nothing is dropped meanwhile
            return None, {}, False
    if p["expires"] <= now:
        return "expired", {"fires": [], "stopped_by": "expired"}, False
    fires = current(k, d, now)
    if push and not told_at_all:
        fires = []
    out = {"fires": fires} if fires != p["fires"] else {}
    if push:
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
        elif due is not None and (lead := 2 if due - now <= 2 * D else 7 if due - now <= 7 * D else None) and runway(k):
            key = _hash(["runway", lead, due])  # the nudge before the deadline; at the deadline the fire above speaks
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
    fire = held = wait = False
    if key:
        if p["detector_type"] == "goal_deadline" and due > now:
            # a deadline set inside a lead window is known to the user: that lead is absorbed
            absorbed = old["deadline"] != due
            if absorbed:
                candidates.record_decision(k.store, d, stage="gate", reason="runway_absorbed", verdict="withdrawn", now=now,
                                           tz=k.tz())
        elif p["detector_type"] == "goal_deadline":
            # set to a time already past: whoever wrote it knows, nothing was "reached"
            absorbed = old["deadline"] != due and due <= target["updated"]
            if not absorbed and briefing(k):
                absorbed = brief.mentioned(k, target, due)
                wait = not absorbed and now < due + D
            # one voice per passed deadline: maintenance may have asked already, or its question is on its way
            asked = goals.deadline_asks(k.store, target["natural_key"], due)
            absorbed = absorbed or bool(asked & set(notifier.SPENT))
            wait = not absorbed and (wait or bool(asked & notifier.UNSENT))
        else:
            absorbed = writer(k.store, target).startswith((*USER_REASONS, *MUSE_REASONS))
        if absorbed:
            out["seen_keys"] = [*p["seen_keys"], [key, now]][-SEEN_MAX:]
        else:
            cooling = p["cooldown_until"] and now < p["cooldown_until"] <= now + COOLDOWN
            held = bool(wait or cooling or kind == "goal" and told(k, target["natural_key"], target, now))
            fire = not held
    if fire:
        title = clip(redact(str(target["payload"].get("title") or "(untitled)")), 200)
        diff = {f: [shown(old[f], k.tz()), shown(new[f], k.tz())] for f in fields if old[f] != new[f]}
        what = "its deadline has been reached" if p["detector_type"] == "goal_deadline" else "changed: " + ", ".join(diff)
        if p["detector_type"] == "goal_deadline":
            diff = {"deadline": shown(due, k.tz())}
            if due > now:
                what = f"deadline in {int(-(-(due - now) // D))} days ({datetime.fromtimestamp(due, k.tz()).date().isoformat()})"
        out.update(fires=[*fires, {"key": key, "at": now, "title": title, "summary": f"{kind} “{title}”: {what}",
                                   "diff": diff, "offers": 0,
                                   **({"due": due} if p["detector_type"] == "goal_deadline" else {}),
                                   **({"runway": lead} if p["detector_type"] == "goal_deadline" and due > now else {})}][-MAX_FIRES:],
                   seen_keys=[*p["seen_keys"], [key, now]][-SEEN_MAX:], last_change_at=now, cooldown_until=now + COOLDOWN)
    # a deadline's key does not depend on the baseline; keeping it would read a held one as "set to the past" later
    if (not held or p["detector_type"] == "goal_deadline") and new != old:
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
    gone = [f for f in p["fires"] if f["at"] <= now - ttl(p) or push and f not in out.get("fires", p["fires"])]
    for f in gone:
        candidates.record_decision(k.store, d, stage="gate", reason="detector_dropped", verdict="withdrawn", now=now,
                                   tz=k.tz())
    if push and gone:
        unreviewed(k, d, gone, now)
    return fired


def wanted(prefs):
    """Whether what the patrol would draft from a pushed event could reach the user at all."""
    return prefs["proactive"] and not prefs["shadow"]


def unreviewed(k, d, fires, now):
    """Code text, titles only (redacted when pushed): the user hears that events went unread, not what they said."""
    spec = d["payload"]["spec"]
    n = len(fires)
    what = (f"check reading{'s' if n > 1 else ''} from {spec['source_id'][len(sources.CHECK):]}" if spec.get("source_id", "").startswith(sources.CHECK)
            else f"webhook event{'s' if n > 1 else ''} from {spec.get('route_name') or 'a webhook route'}")
    text = (f"{n} {what} {'were' if n > 1 else 'was'} not reviewed:\n"
            + "\n".join(f"- {f['title']}" for f in fires))
    notifier.draft(k, text=clip(text, notifier.TEXT_MAX - 40), title="Check readings not reviewed" if what.startswith("check") else "Webhook events not reviewed", kind="tell",
                   topic=notifier.INGEST_TOPIC, notice_key=keys.ingest_dropped_notice_key(d["id"], [f["key"] for f in fires]),
                   evidence=[d["id"]], extra={"events": n}, now=now)


def retract(k, now):
    """Unsent deadline notices whose goal closed or moved its deadline: they can queue for days."""
    for e in k.store.query("notice", state=notifier.UNSENT):
        if due := e["payload"].get("deadline_fire"):
            goal = k.store.get(e["payload"]["topic_target"])
            if (not goal or goal["state"] not in goals.OPEN or goal["payload"].get("deadline") != due
                    or e["payload"].get("runway") and due <= now):
                notifier.drop(k, e, "withdrawn", now)


def tick(k, now):
    """Tick step: built-ins, then every active detector, in one transaction with its fires."""
    with k.store.atomic():
        retract(k, now)
        made = ensure(k, now)
        fired = sum(check(k, d, now) for d in k.store.query("detector", state="active"))
    return {"created": made, "fired": fired}


def items(k, now):
    """Patrol items of up to PER_PACKET pending fires, least offered then oldest first."""
    rows = sorted(((f["offers"], f["at"], d["id"], f) for d in k.store.query("detector", state="active")
                   for f in current(k, d, now)), key=lambda r: r[:3])
    return [{"kind": "detector", "ref": f"{i}/{f['key']}", "title": f["title"], "summary": f["summary"], "diff": f["diff"],
             "at": f["at"], **{n: f[n] for n in ("source_id", "untrusted") if n in f}} for _, _, i, f in rows[:PER_PACKET]]


def offered(k, packet_items, now):
    """Count the hand-out; call inside the transaction that creates the packet."""
    for item in packet_items:
        if item["kind"] == "detector":
            entity_id, _, key = item["ref"].partition("/")
            patch(k.store, entity_id, reason="detect:offered", now=now, payload=lambda d: {
                "fires": [{**f, "offers": f["offers"] + 1} if f["key"] == key else f for f in d["payload"]["fires"]]})


def notice_life(k, priority, now):
    """NOTICE_LIFE, longer when the daily caps cannot deliver the detector notices already queued within it."""
    prefs = preferences(k.home)
    caps = [c for c in (prefs["daily_max"], prefs.get(f"{priority}_per_day")) if c]
    if not caps:
        return NOTICE_LIFE
    ahead = sum(bool(e["payload"].get("topic_target")) for e in k.store.query("notice", state=notifier.UNSENT))
    return max(NOTICE_LIFE, (ahead // min(caps) + 2) * D)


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
        if topic in notifier.RESERVED_TOPICS:
            raise ValueError(f"topic {topic!r} is reserved for Muse's own questions and follow-ups")
        if any(r.get(f) is not None for f in ("about", "options", "recommendation", "prepared")):
            raise ValueError("about, options, recommendation and prepared do not apply to a detector item")
    entity_id, _, key = i["ref"].partition("/")
    with k.store.atomic():
        d = k.store.get(entity_id)
        fire = next((f for f in current(k, d, now) if f["key"] == key), None) if d and d["state"] == "active" else None
        if not fire:
            return {"result": "not_pending"}
        p, out = d["payload"], {"result": "skipped"}
        if verdict == "send" and p["detector_type"] == "push" and not wanted(preferences(k.home)):
            return {"result": "held"}  # its draft would be withdrawn; the next tick tells it as unreviewed
        if verdict == "skip":
            candidates.record_decision(k.store, d, stage="gate", reason="detector_skip", verdict="withdrawn", now=now, tz=k.tz())
        else:
            target = k.store.get(check_spec(p["detector_type"], p["spec"])[1]) if p["detector_type"] != "push" else None
            made = notifier.draft(
                k, text=r.get("text"), priority=r["priority"], title=fire["title"], topic=topic,
                goal_id=target["natural_key"] if target and target["kind"] == "goal" else None,
                interest_id=target["id"] if target and target["kind"] == "interest" else None,
                sources=[fire["url"]] if fire.get("url") else [], source_id=p["spec"].get("source_id"), evidence=[d["id"]],
                contract=contract, origin=origin, notice_key=keys.detector_notice_key(d["id"], key),
                expires=now + notice_life(k, r["priority"], now), now=now,
                # one target's notice never pauses another's; a deadline the user set is not paused for being ignored
                extra={"topic_target": target["id"] if target else d["id"], "deadline_fire": fire.get("due"),
                       **({"runway": fire["runway"]} if fire.get("runway") else {})})
            out = {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}
        patch(k.store, d["id"], reason=f"detect:{verdict}", now=now,
              payload={"fires": [f for f in p["fires"] if f["key"] != key]})
    return out


def identify(source_id, event):
    """(source id, detector key, event hash, title, text, url, route) of a pushed event, redacted."""
    source_id = sources.check_id(source_id)
    if not isinstance(event, dict):
        raise ValueError("a pushed event is an object")
    text = clip(redact(str(event.get("text") or "").strip()), 1960)  # 2000 with the omission mark
    title = clip(redact(str(event.get("title") or "").strip()), 200) or clip(text, 200)
    if not title:
        raise ValueError("a pushed event needs a title or text")
    url = redact(str(event.get("url") or ""))[:1000]
    route = str(event.get("route_hash") or "")[:200]
    key = _hash(str(event.get("message_id") or "") or [title, text, url, event.get("at")])
    return source_id, keys.detector_key("push", f"{source_id}|{route}"), key, title, text, url, route


def seen(found, key, now):
    """The event hashes of a push detector still remembered, and whether `key` is one of them."""
    kept = [s for s in (found["payload"] if found else {}).get("seen_keys", ()) if s[1] > now - SEEN_TTL]
    return kept, key in {s[0] for s in kept}


def push(store, source_id, event, now):
    """Record one delivered event (a webhook route) as a pending fire: "recorded", "duplicate" (seen within 7 days),
    "full" (MAX_FIRES pending; not marked seen, so it can come again) or "stopped" (the caller must then handle the
    event itself). Nothing is polled."""
    source_id, natural_key, key, title, text, url, route = identify(source_id, event)
    name = clip(redact(str(event.get("route_name") or "")), 100)
    with store.atomic():
        d = one(store, "detector", natural_key)
        if d and d["state"] == "stopped":
            return "stopped"
        old = d["payload"] if d else {}
        hashes, again = seen(d, key, now)
        if again:
            return "duplicate"
        fires = old.get("fires", [])  # expired ones too: the tick reports them
        if len(live(fires, now, LONG_TTL)) >= MAX_FIRES:
            return "full"
        fire = {"key": key, "at": now, "title": title, "summary": text or title, "diff": {}, "url": url, "offers": 0,
                "source_id": source_id, "untrusted": True}
        payload = {"detector_type": "push", "spec": {"source_id": source_id, "route": route, "route_name": name}, "owner": "user",
                   "scope": source_id, "stop_condition": "target_closed", "destination": "patrol",
                   "expires": now + BUILTIN_TTL, "seen_keys": [*hashes, [key, now]][-SEEN_MAX:], "last_change_at": now,
                   "watermark": {"at": now, "key": key}, "consecutive_failures": 0, "stopped_by": None,
                   "fires": [*fires, fire]}
        if d and d["state"] == "active":
            patch(store, d["id"], reason="detect:push", payload=payload, deadline=payload["expires"], now=now)
        else:  # new, or expired after 30 quiet days: a new event arms it again
            _arm(store, d, natural_key, payload, deadline=payload["expires"], now=now)
    return "recorded"


def ingest(k, event, now):
    """push() for the gateway hook, which may skip the event only on "recorded" or "duplicate". "off" or "no_patrol"
    when nobody would tell the user about it. A busy Store raises after INGEST_WAIT.

    A delivery already recorded is a "duplicate" before anything else is asked: it must not also run as a turn.
    shortcut: the last SEEN_MAX (200) hashes of a route for SEEN_TTL (7 days); a route whose provider sends no
    stable delivery id cannot be deduplicated at all."""
    path = k.home / "muse" / "state-v2.db"
    if not path.exists():
        return "off"
    source_id = f"{event['platform']}:{event['route_hash']}"
    natural_key, key = identify(source_id, event)[1:3]
    with Store(path, readonly=True).atomic(wait=INGEST_WAIT) as reader:
        if seen(one(reader, "detector", natural_key), key, now)[1]:
            return "duplicate"
    prefs = preferences(k.home)
    if not (prefs["ingest"] and wanted(prefs)):
        return "off"
    with k.store.atomic(wait=INGEST_WAIT):
        if not any(p["natural_key"].startswith("patrol:") for p in k.store.query("packet", since=now - PATROL_SEEN)):
            return "no_patrol"
        return push(k.store, source_id, event, now)


def forget(k, e, now):
    """Drop the text a detector holds: its pending fires, the notices drafted from them and the copies of both in packets.
    `seen_keys` (hashes) stay, so a retried delivery is not recorded again. Caller holds the Store transaction."""
    patch(k.store, e["id"], reason="forget", payload={"fires": []}, now=now)
    notes = [n for n in k.store.query("notice")
             if e["id"] == n["payload"].get("topic_target") or e["id"] in (n["payload"].get("evidence") or ())]
    recheck.forget_notices(k, notes, now)
    refs = {n["id"] for n in notes}

    def blank(row):
        ref = str(row.get("ref"))
        if ref not in refs and not ref.startswith(f"{e['id']}/"):
            return row
        return {**row, **{n: "" for n in ("title", "summary", "text") if n in row}}

    for packet in k.store.query("packet"):
        p = packet["payload"]
        context = p.get("context") or {}
        changed = {"items": [blank(i) for i in p.get("items", ())],
                   "context": {**context, **{n: [blank(r) for r in context[n]] for n in ("notified", "notices") if n in context}}}
        if changed != {"items": list(p.get("items", ())), "context": context}:
            patch(k.store, packet["id"], reason="forget", payload=changed, now=now)
