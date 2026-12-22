"""Ops controls (K13-T30, decision D22): wake a Muse job by hand, let a rested topic be raised again, and read what
Muse did as ids, enums and times. Nothing here builds or issues a packet, sends anything or touches a job's schedule,
route or pause state: `wake` only asks the host to run an enabled Muse-owned job now (host/cron.py), and every write
is logged in meta.ops_log. The read functions take a read-only Store.
"""
from . import candidates, packets, sources, why
from .common import D

LOG, WAKE_AT = "ops_log", "ops_wake"
GAP, KEEP, LOG_MAX = 300, 90 * D, 200
WAKE = {"check_in": ("patrol", "proactive-watch"), "scan": ("intake", "memory-upkeep")}  # action: (packet job, cron key)
TOPIC_MAX = 100
ACTIVITY_MAX = 400


def log(store, action, target, result, now):
    rows = [r for r in store.meta(LOG) or [] if r["at"] >= now - KEEP][-(LOG_MAX - 1):]
    store.set_meta(LOG, [*rows, {"at": now, "action": action, "target": target, "result": result}])


def wake(k, action, now):
    """Run the patrol (check_in) or intake (scan) job now. `busy` when it was woken in the last GAP seconds or its packet
    is still out, `paused` when the job is disabled (a pause is the user's: it stays); nothing else changes."""
    if action not in WAKE:
        raise ValueError(f"action must be one of {', '.join(WAKE)}")
    job, cron_key = WAKE[action]
    row = k.adapter.cron.job(cron_key)
    if row is None:
        raise ValueError(f"the {cron_key} job is not installed, or the host could not be read")
    with k.store.atomic():
        last = (k.store.meta(WAKE_AT) or {}).get(action, 0)
        if not row.get("enabled"):
            result = "paused"
        elif now - last < GAP or any(e["payload"].get("job") == job for e in k.store.query("packet", state="issued")):
            result = "busy"
        elif not k.adapter.cron.wake(row["id"]):
            raise ValueError("the host did not start the job; try again")
        else:
            result = "woken"
            k.store.set_meta(WAKE_AT, {**(k.store.meta(WAKE_AT) or {}), action: now})
        log(k.store, action, cron_key, result, now)
    return {"result": result, "job": cron_key}


def allow_again(k, topic, now):
    """Let a topic that is resting (7/30 days after a send, a rating or ignored notices) be raised again: what was sent
    or rated on it so far stops counting; later notices count as usual."""
    topic = " ".join(str(topic or "").split())
    if not topic or len(topic) > TOPIC_MAX:
        raise ValueError(f"topic must be 1 to {TOPIC_MAX} characters")
    with k.store.atomic():
        rows = [e for e in candidates.history(k.store, now, allowed=False) if e["payload"].get("topic_key") == topic]
        if not rows:
            raise KeyError(f"no recent notice on topic {topic!r}")
        lifted = k.store.meta(candidates.ALLOWED) or {}
        if lifted.get(topic, -1) >= max(candidates.touched(e) for e in rows):
            return {"result": "unchanged", "topic": topic}
        k.store.set_meta(candidates.ALLOWED, {**lifted, topic: now})
        log(k.store, "allow_again", topic, "allowed", now)
    return {"result": "allowed", "topic": topic}


def topics(store, now, rule):
    """Topics resting now, soonest to end first: {topic, reason, until}; only what the topic's own notices cause."""
    rows = candidates.history(store, now)
    reset = store.meta(candidates.RESET_AT) or 0
    out = []
    for topic in sorted({e["payload"].get("topic_key") for e in rows} - {None, ""}):
        mine = [e for e in rows if e["payload"].get("topic_key") == topic]
        if hold := candidates.cooling(mine, {"topic_key": topic, "model_text": True, "priority": "ordinary"}, now,
                                      rule=rule, reset=reset):
            out.append({"topic": topic[:TOPIC_MAX], "reason": hold[0], "until": hold[1]})
    return sorted(out, key=lambda r: (r["until"], r["topic"]))


def preview(store, now):
    """What each packet job holds and what waits for it, read from Store rows: counts, refs and kinds only. It builds
    nothing and issues nothing (a builder records offers and attempts), so it shows the packet already out and the
    queues behind the next one; no text from messages, notices or people is included."""
    out = {}
    circuit = store.meta(packets.CIRCUIT) or {}
    issued = store.query("packet", state="issued")
    for job in packets.JOBS:
        mine = next((e for e in issued if e["payload"].get("job") == job), None)
        row = {"issued": None, "paused_until": (circuit.get(job) or {}).get("until")}
        if mine:
            p = mine["payload"]
            kinds = {}
            for item in p.get("items") or []:
                kinds[str(item.get("kind"))] = kinds.get(str(item.get("kind")), 0) + 1
            row["issued"] = {"id": mine["id"], "until": mine["deadline"], "items": p.get("items_count"), "size": p.get("size"),
                             "kinds": kinds, "refs": [str(i.get("ref")) for i in (p.get("items") or [])][:20]}
        out[job] = row
    out["waiting"] = {"signals": len(store.query("signal", state="new")),
                      "notices": len(store.query("notice", state=("drafted", "scheduled"))),
                      "sources_due": len(sources.due(store, now))}
    return out


def activity(store, now, days, tz):
    """What happened in the last `days` days, newest first: runs, sources checked, deliveries, ratings, card actions,
    decisions (skipped and held reasons) and the controls used. Ids, enums and times only."""
    start = now - days * D
    rows = []

    def add(at, kind, **fields):
        if at is not None and start <= at <= now:
            rows.append({"at": at, "type": kind, **fields})

    for e in store.query("run", since=start):
        add(e["state_since"], "run", id=e["id"], job=e["payload"].get("job"), state=e["state"])
    for e in store.query("source"):
        add(e["payload"].get("last_checked"), "source", source_id=e["natural_key"], state=e["state"])
    from .notifier import category
    for e in store.query("notice"):
        p = e["payload"]
        if p.get("forgotten"):
            continue
        if e["state"] == "sent":
            add(p.get("sent_at") or e["state_since"], "delivery", id=e["id"], category=category(p), priority=p.get("priority"))
        if isinstance(p.get("feedback"), dict):
            add(p["feedback"].get("at"), "feedback", id=e["id"], value=p["feedback"].get("value"))
        if p.get("card"):
            for ev in store.events(e["id"]):
                if str(ev["reason"]).startswith("card:"):
                    add(ev["at"], "card", id=e["id"], action=ev["reason"][5:])
    for r in why.decisions(store, start):
        add(r["at"], "decision", id=r["id"], stage=r["stage"], reason=r["reason"], verdict=r["verdict"], category=r["category"])
    for r in store.meta(LOG) or []:
        add(r["at"], "ops", action=r["action"], target=r["target"], result=r["result"])
    rows = sorted(rows, key=lambda r: (-r["at"], r["type"], str(r.get("id") or "")))[:ACTIVITY_MAX]
    from datetime import datetime
    return [{**r, "day": datetime.fromtimestamp(r["at"], tz).date().isoformat()} for r in rows]
