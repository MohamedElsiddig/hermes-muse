"""Run: one woken job execution. Its outcome comes from the host execution status and the packet's
dispositions, never from a model self-report. A closed run of a drain job relays: its batch is closed
(packets.close) and, after a finished (ok/degraded) run, the job is woken again while work remains, however many
batches that takes. A failed or abandoned run wakes nothing (D49): the next cron period picks the work up. STALLS
batches in a row that handled nothing also end the relay until the next period."""
from . import checkins, commitments, packets
from .common import D, H, patch

LEASE = 2 * H
STALLS = 3
BROKEN = 3  # runs of a job in a row, within a day, that failed: its breaker trips (packets.trip)


def start(k, job, *, job_id, execution_id, packet_id=None, now):
    return k.store.create("run", str(execution_id), {"job": job, "job_id": job_id, "execution_id": execution_id,
                                                     "packet_id": packet_id}, deadline=now + LEASE, now=now)


def outcome(k, host, packet_id):
    if host["status"] in ("failed", "error", "unknown"):  # unknown: the host lost the process; its unanswered refs come back
        return "failed"
    packet = k.store.get(packet_id) if packet_id else None
    if packet is None or not packet["payload"].get("items"):
        return "ok"
    refs = {i["ref"] for i in packet["payload"]["items"]}
    return "ok" if refs <= set(packet["payload"].get("handled", [])) else "degraded"


def check(k, now):
    """Close runs whose host execution ended; extend a still-running one; abandon one the host has no record of
    (a host read error is neither)."""
    closed = []
    for run in k.store.query("run", state="running"):
        p = run["payload"]
        host = k.adapter.cron.outcome(p["job_id"], p["execution_id"]) if p.get("job_id") else None
        if host and host["status"] == "host_error":
            continue  # the host could not be read: not "no record"; the next tick asks again
        if host and host["status"] not in ("claimed", "running"):
            closed.append(patch(k.store, run["id"], outcome(k, host, p.get("packet_id")), expect=("running",),
                                reason=f"host:{host['status']}", now=now))
        elif run["deadline"] <= now:
            if host:
                patch(k.store, run["id"], reason="host_still_running", deadline=now + LEASE, now=now)
            else:
                closed.append(patch(k.store, run["id"], "abandoned", expect=("running",), reason="host_execution_unknown", now=now))
    closed = [run for run in closed if run]
    for run in closed:
        breaker(k, run["payload"].get("job"), now)
        relay(k, run, now)
    return len(closed)


def breaker(k, job, now):
    """Only runs the host confirmed count: an unreadable host never closes one. After a pause only the runs since it
    ended count, so one failure does not pause the next day too."""
    if job not in packets.JOBS:
        return
    until = ((k.store.meta(packets.CIRCUIT) or {}).get(job) or {}).get("until", 0)
    since = max(now - D, until) if until <= now else now - D
    last = [r for r in k.store.query("run", state=("ok", "degraded", "failed", "abandoned"), since=since)
            if r["payload"].get("job") == job and r["state_since"] <= now][:BROKEN]  # later: a wrong clock
    if len(last) == BROKEN and all(r["state"] in ("failed", "abandoned") for r in last):
        packets.trip(k, job, "failed_runs", now)


def relay(k, run, now):
    p = run["payload"]
    if p.get("job") == "checkin" and p.get("packet_id"):  # not a drain, but a failed run must not hold its reminder for the lease
        patch(k.store, p["packet_id"], "expired", expect=("issued",), reason=f"run:{run['state']}", now=now)
        if run["state"] in ("failed", "abandoned") and (commitments.prep_item(k, now) or checkins.notice_item(k, now) or checkins.slot_wanted(k, now)):
            k.adapter.cron.wake(p["job_id"])  # the unanswered reminder is offered again now, not at the next 15-minute cycle
    if not packets.JOBS.get(p.get("job"), {}).get("drain"):
        return
    if p.get("packet_id"):
        packets.close(k, p["packet_id"], run["state"], now)
    # D49: only a finished run relays; after a failed or abandoned one the next cron period picks the work up
    if run["state"] in ("ok", "degraded") and packets.pending(k, p["job"], now) and packets.stalls(k, p["job"], now) < STALLS:
        k.adapter.cron.wake(p["job_id"])
