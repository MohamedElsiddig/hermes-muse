"""Pre-run script of every Muse cron job (cron_entry.py): decides whether the model wakes and with what.

Prints one JSON line. `{"wakeAgent": false, ...}` keeps the run silent (Hermes wakes the model on empty
stdout): plugin disabled, migration marker present, Muse not loaded in the Hermes process running the job
(its agent would have no Muse tools or skill), empty packet, unknown key or a watch whose goal is no
longer open. Otherwise the line carries the job's packet from build_packet (ids, refs, schema and budget
filled in by code), which Hermes hands to the model as Script Output, and the run is registered with
start_run so its outcome is computed later.
The no-agent `deliver` key prints plain text instead: the notices it claimed, or nothing (silent).
A launcher that finds a killed install's marker installs again first: with every job silent nothing else may ever
load the plugin (a running gateway does not load it per job).
"""
from pathlib import Path

from . import health
from .host import HostAdapter
from .host.sessions import clean
from .install import JOBS, migrating, owned, upgrade
from .kernel import Kernel, assignments, buttons, goals, notifier, opportunities, recap, replies, usage
from .kernel.common import D, preferences

ROOT = Path(__file__).resolve().parents[1]
WEEK = 7 * D
WEEKLY_KINDS = ("signal", "notice", "goal", "assignment", "feed", "finding", "interest", "idea", "run")


def silent(reason):
    return {"wakeAgent": False, "reason": reason}


def weekly(k, now):
    """Inputs of the weekly digest: the failing Health checks, 7-day counts by kind and state, and how assignments went."""
    week = {}
    for kind in WEEKLY_KINDS:
        for e in k.store.query(kind, since=now - WEEK):
            week.setdefault(kind, {}).setdefault(e["state"], 0)
            week[kind][e["state"]] += 1
    try:
        planned = preferences(k.home)["briefing_weekly"] is not None  # the plan day's Briefing already says what was done for them
    except ValueError:  # invalid preferences hold every notice anyway: the note is what it always was
        planned = False
    asked = buttons.week(k.store, now)
    return {"health": health.summary(k.home), "last_7_days": week, "assignments": assignments.week(k.store, now - WEEK),
            "opportunities": opportunities.open_list(k.store, 5), **({"replies": owed} if (owed := replies.week(k, now)) else {}),
            **({"plan_in_briefing": True} if planned else {}), **({"buttons": asked} if any(asked.values()) else {}),
            **({"recap": done} if (done := recap.week(k, now)) else {})}


def watch(k, key):
    job = owned(k.adapter, key)
    w = next((w for w in k.store.query("watch", state="active")
              if w["payload"].get("key") == key or job and w["payload"].get("job_id") == job["id"]), None)
    goal = w and k.store.get(f"goal:{w['payload'].get('goal_id')}")
    if not goal or goal["state"] not in goals.OPEN:
        return silent("no active watch for an open goal")
    return {"wakeAgent": True, "job": "watch", "goal": goals.item(k, goal),
            "watch": {"id": w["id"], "stop_condition": w["payload"].get("stop_condition"), "expires": w["deadline"]}}


ROUTE_SET = "route_set"


def follow(k, want):
    """The other profile-route jobs (patrol, weekly, ponder) move to `want` on every deliver run while they sit on the route
    muse-deliver was moved off (`meta.route_set`, written before the move), so a failed or interrupted move is retried. A route
    the user set on one of them is neither that route nor `want` and stays. The marker clears once none is left behind."""
    old = k.store.meta(ROUTE_SET)
    if not old:
        return
    left = False
    for key, (_, _, on_profile_route) in JOBS.items():
        other = on_profile_route is True and key != notifier.DELIVER and owned(k.adapter, key)
        if other and other.get("deliver") == old and old != want:
            left = not k.adapter.cron.set_route(other["id"], want) or left
    if not left:
        with k.store.atomic():
            k.store.set_meta(ROUTE_SET, None)


def deliver(k, now):
    """The muse-deliver run (no model): settled 0.4.1 one-shots removed, then the notices due now are claimed for
    this execution and returned as one message, which Hermes delivers to the job's route. A `deliver` preference
    becomes that route first; this run then stays silent, since Hermes delivers it on the route it started with."""
    notifier.sweep(k)
    job = owned(k.adapter, notifier.DELIVER)
    want = job and preferences(k.home).get("deliver")
    if want and want != job.get("deliver"):
        with k.store.atomic():
            k.store.set_meta(ROUTE_SET, job.get("deliver"))
        if k.adapter.cron.set_route(job["id"], want):
            follow(k, want)
            return ""
    elif want:
        follow(k, want)
    if job:
        notifier.sync_attach(k, job)
    execution = k.adapter.cron.outcome(job["id"]) if job else None
    if not execution or execution["status"] not in ("claimed", "running"):
        return ""  # a claim must name this run's execution, or its receipt could never be read
    claimed = notifier.claim(k, job, execution["execution_id"], now)
    # a Start card's instruction is the user's own to read: only on a private route (None: the host could not say)
    deck = not any(e["payload"].get("card") for e in claimed) or bool(k.adapter.cron.private_route(job))
    return notifier.message(claimed, home=k.home, media_ok=bool(job and notifier.media_route(job.get("deliver"))), deck=deck)


def run(home, key, now=None):
    adapter = HostAdapter(home)
    if not adapter.config.enabled():
        return silent("plugin absent or disabled")
    marker = migrating(adapter.home)
    if marker and marker.get("stale"):
        upgrade(adapter, ROOT)
        marker = migrating(adapter.home)
    if marker:
        return silent("migration in progress")
    if key != notifier.DELIVER and adapter.load_failed():  # muse-deliver needs no model and no Muse tool
        return silent("Hermes abandoned Muse's plugin load in this process; restart the gateway (Health: plugin_load)")
    return clean(output(Kernel(adapter.home, adapter=adapter), key, now))  # Script Output or the delivered message


def output(k, key, now=None):
    now = k.clock() if now is None else now
    k.tick(now, logos=JOBS.get(key, ("",))[0] == "intake")  # the one run that may fetch service icons (the hourly intake)
    # the budget keeps a new agent turn from starting; a running one and users' own turns are never touched
    if JOBS.get(key, ("watch",))[0] not in usage.EXEMPT and usage.over(k, now):
        return silent("daily token budget reached")
    if key not in JOBS:
        return watch(k, key) if key.startswith("watch-") else silent(f"no Muse job {key!r}")
    job = JOBS[key][0]
    if job == "deliver":
        return deliver(k, now)
    if job == "weekly":
        return {"wakeAgent": True, "job": job, **weekly(k, now)}
    packet = k.build_packet(job, now)
    if packet["id"] is None:
        return silent("nothing to do")
    cron_job = owned(k.adapter, key)
    execution = k.adapter.cron.outcome(cron_job["id"]) if cron_job else None
    if execution and execution["status"] in ("claimed", "running"):
        k.start_run(job, job_id=cron_job["id"], execution_id=execution["execution_id"], packet_id=packet["id"], now=now)
    return {"wakeAgent": True, "job": job, "packet": packet}
