"""Ops controls (K13-T30, decision D22): wake a Muse job by hand, let a rested topic be raised again, and read what
Muse did as ids, enums and times. Nothing here builds or issues a packet, sends anything or touches a job's schedule,
route or pause state: `wake` only asks the host to run an enabled Muse-owned job now (host/cron.py), and every write
is logged in meta.ops_log. The read functions take a read-only Store.
"""
from . import candidates, fence, packets, sources, usage, why
from .common import D, clip, local_day
from ..host.sessions import redact
from .store import paused
from .store.keys import SOURCE_ID

LOG, WAKE_AT, COUNTS = "ops_log", "ops_wake", "ops_counts"  # counts: {action: {local day: wakes}}, like packet_counts
WAKES_PER_DAY = 6
GAP, KEEP, LOG_MAX = 300, 90 * D, 200
WAKE = {"scan": ("intake", "memory-upkeep")}  # action: (packet job, cron key); Check In Now is kernel/checkins.request
TOPIC_MAX = 100
ACTIVITY_MAX = 400


def log(store, action, target, result, now):
    rows = [r for r in store.meta(LOG) or [] if r["at"] >= now - KEEP][-(LOG_MAX - 1):]
    store.set_meta(LOG, [*rows, {"at": now, "action": action, "target": target, "result": result}])


def held(store, job, now):
    """When the cost breaker (packets.trip, or the token cap's `agent jobs`) stops packet job `job`, else None."""
    circuit = store.meta(packets.CIRCUIT) or {}
    ends = [(circuit.get(name) or {}).get("until", 0) for name in (job, *(() if job in usage.EXEMPT else (usage.BLOCKED,)))]
    return next((until for until in ends if paused(until, now)), None)


def wake(k, action, now):
    """Run the intake (scan) job now. `busy` when it was woken in the last GAP seconds or its packet is still out,
    `limit` after WAKES_PER_DAY, `paused` when the job is disabled (a pause is the user's: it stays). The cost breaker
    and the token cap never hold intake, so there is no `blocked`. The slot is reserved in one transaction, the host is called outside it,
    and a refusal gives the slot back in a second one; only a wake that happened is logged."""
    if action not in WAKE:
        raise ValueError(f"action must be one of {', '.join(WAKE)}")
    job, cron_key = WAKE[action]
    row = k.adapter.cron.job(cron_key)
    if row is None:
        raise ValueError(f"the {cron_key} job is not installed, or the host could not be read")
    day = local_day(now, k.tz())
    with k.store.atomic():
        last = (k.store.meta(WAKE_AT) or {}).get(action, 0)
        counts = k.store.meta(COUNTS) or {}
        used = (counts.get(action) or {}).get(day, 0)
        if not row.get("enabled"):
            return {"result": "paused", "job": cron_key}
        if used >= WAKES_PER_DAY:
            return {"result": "limit", "job": cron_key}
        if now - last < GAP or any(e["payload"].get("job") == job for e in k.store.query("packet", state="issued")):
            return {"result": "busy", "job": cron_key}
        k.store.set_meta(WAKE_AT, {**(k.store.meta(WAKE_AT) or {}), action: now})
        k.store.set_meta(COUNTS, {**counts, action: {day: used + 1}})
    try:
        started = k.adapter.cron.wake(row["id"])
    except BaseException:
        started = False
        raise
    finally:
        with k.store.atomic():
            if started:
                log(k.store, action, cron_key, "woken", now)
            else:
                k.store.set_meta(WAKE_AT, {**(k.store.meta(WAKE_AT) or {}), action: last})
                counts = k.store.meta(COUNTS) or {}
                k.store.set_meta(COUNTS, {**counts, action: {day: max(0, (counts.get(action) or {}).get(day, 1) - 1)}})
    if not started:
        raise ValueError("the host did not start the job; try again")
    return {"result": "woken", "job": cron_key}


def rated(rows, now, reset):
    """Whether a not_useful or stop rating on one of `rows` (a topic's notices) still rests the topic."""
    return any((r := e["payload"].get("feedback") or {}).get("value") in ("not_useful", "stop")
               and r.get("at", 0) >= max(reset, now - candidates.TOPIC_RATED) for e in rows)


def allow_again(k, topic, now):
    """Let a topic that is resting after a send or ignored notices be raised again: what was sent on it so far stops
    counting. A rating (not_useful, stop) is the user's word and keeps holding; the category and type pauses and what
    other topics learned stay as they are."""
    topic = " ".join(str(topic or "").split())
    if not topic or len(topic) > TOPIC_MAX:
        raise ValueError(f"topic must be 1 to {TOPIC_MAX} characters")
    with k.store.atomic():
        rows = [e for e in candidates.history(k.store, now) if e["payload"].get("topic_key") == topic]
        if not rows:
            raise KeyError(f"no recent notice on topic {topic!r}")
        if rated(rows, now, k.store.meta(candidates.RESET_AT) or 0):
            raise ValueError("you rated this topic not useful or stopped it; reset learning to lift that")
        lifted = k.store.meta(candidates.ALLOWED) or {}
        if lifted.get(topic, -1) >= max(candidates.sent_at(e) for e in rows):
            return {"result": "unchanged", "topic": topic}
        k.store.set_meta(candidates.ALLOWED, {**lifted, topic: now})
        log(k.store, "allow_again", topic, "allowed", now)
    return {"result": "allowed", "topic": topic}


def topics(store, now, rule):
    """Topics resting now, soonest to end first: {topic, reason, until, rated}; `rated` is true when the user's own rating
    holds the topic (Allow again refuses it). Only what the topic's own notices cause."""
    rows = candidates.history(store, now)
    reset, lifted = store.meta(candidates.RESET_AT) or 0, store.meta(candidates.ALLOWED)
    out = []
    for topic in sorted({e["payload"].get("topic_key") for e in rows} - {None, ""}):
        mine = [e for e in rows if e["payload"].get("topic_key") == topic]
        if hold := candidates.cooling(mine, {"topic_key": topic, "model_text": True, "priority": "ordinary"}, now,
                                      rule=rule, reset=reset, lifted=lifted, resets=store.meta(candidates.IGNORE_RESET)):
            out.append({"topic": topic[:TOPIC_MAX], "reason": hold[0], "until": hold[1], "rated": rated(mine, now, reset)})
    return sorted(out, key=lambda r: (r["until"], r["topic"]))


def preview(store, now):
    """What each packet job holds and what waits for it, read from Store rows: counts, refs and kinds only. It builds
    nothing and issues nothing (a builder records offers and attempts), so it shows the packet already out and the
    queues behind the next one; no text from messages, notices or people is included."""
    out = {}
    issued = store.query("packet", state="issued")
    for job in packets.JOBS:
        mine = next((e for e in issued if e["payload"].get("job") == job), None)
        row = {"issued": None, "paused_until": held(store, job, now)}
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
    """What happened in the last `days` days, newest first: runs, sources checked, deliveries, ratings,
    decisions (skipped and held reasons), the tool calls a job run was refused or allowed (names and counts only) and the
    controls used. Ids, enums and times only."""
    start = now - days * D
    rows = []

    def add(at, row_type, **fields):
        if at is not None and start <= at <= now:
            rows.append({"at": at, "type": row_type, **fields})

    for e in store.query("run", since=start):
        add(e["state_since"], "run", id=e["id"], job=e["payload"].get("job"), state=e["state"])
    for e in store.query("source"):  # the kind only (mail, calendar), never the account; migrated rows and forgotten ones are skipped
        if SOURCE_ID.fullmatch(e["natural_key"]) and not e["payload"].get("forgotten"):
            add(e["payload"].get("last_checked"), "source", kind=e["natural_key"].partition(":")[0], state=e["state"])
    from .notifier import category
    # shortcut: a rating older than 14 days on a notice that has not moved since is not listed; no index on feedback time
    for e in store.query("notice", since=start - 14 * D):
        p = e["payload"]
        if p.get("forgotten"):
            continue
        if e["state"] == "sent":
            add(p.get("sent_at") or e["state_since"], "delivery", id=e["id"], category=category(p), priority=p.get("priority"))
        if isinstance(p.get("feedback"), dict):
            add(p["feedback"].get("at"), "feedback", id=e["id"], value=p["feedback"].get("value"))
    for r in why.decisions(store, start, tz):
        add(r["at"], "decision", id=r["id"], stage=r["stage"], reason=r["reason"], verdict=r["verdict"], category=r["category"], line=r["line"])
    for r in store.meta(fence.AUDIT) or []:  # what a job run was allowed or refused (T25): job, tool name, reason, count
        add(r["at"], "fence", job=r["job"], tool=r["tool"], reason=r["reason"], count=r["count"])
    for r in store.meta(LOG) or []:
        add(r["at"], "ops", action=r["action"], target=clip(redact(str(r["target"])), TOPIC_MAX), result=r["result"])
    rows = sorted(rows, key=lambda r: (-r["at"], r["type"], str(r.get("id") or "")))[:ACTIVITY_MAX]
    from datetime import datetime
    return [{**r, "day": datetime.fromtimestamp(r["at"], tz).date().isoformat()} for r in rows]
