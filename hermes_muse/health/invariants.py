"""Health invariants over a read-only Store v2 and the HostAdapter (design 2.8, 7.3).

Each check returns one or more health items `item(id, level, value, threshold, detail, evidence)`; level is
ok | low | medium | high. Checks only read; they never repair, so a kernel bug stays visible.
Payload fields read here are the kernel's contract: signal.source, notice.next_eligible/priority/strong_key,
goal.fade_at/fade_blocked (goals.fade), finding.evidence (review.record), source.health/failing_since (sources.record),
packet.job/issued_at/context.remaining/handled/size (packets.build/submit), run.job (runs.start), interest.checked_at
(packets.feed_result), notice.verified_at/topic (notifier.draft), assignment.opened_at/expected_end (assignments.open).
Tests seed these through the kernel writers, never with hand-written payloads.
"""
from __future__ import annotations

import ipaddress
import json
from collections import Counter, defaultdict

from .. import fence_rules, rules
from ..content_io import Files
from ..host.sessions import redact
from ..kernel.store import MACHINES, paused, stale_after
from ..kernel.store.keys import SOURCE_ID

H, D = 3600, 86400
LEVELS = ("ok", "low", "medium", "high")
PROBE_LEVEL = {"ok": "ok", "degraded": "medium", "missing": "high"}
MINOR_PROBES = {"config_location", "home"}  # degraded here never stops a feature
EVIDENCE = 10
DRAINS = ("intake", "nightly", "feed", "research")  # kernel.packets drain jobs (kernel_acceptance N4 asserts they match)
DRAIN_GRACE = 3 * H  # a drain between two batches is still in progress
MEMORY_NEAR_FULL = 0.98
MAIN_WINDOW = 6 * H


def item(id, level, value, threshold, detail="", evidence=(), fix=""):
    return {"id": id, "level": level, "value": value, "threshold": threshold, "detail": detail,
            "evidence": [str(e) for e in list(evidence)[:EVIDENCE]], "fix": fix if level != "ok" else ""}


def worst(*levels):
    return max(levels, key=LEVELS.index, default="ok")


def ids(rows):
    return [r["id"] for r in rows]


def probes(results):
    out = []
    for p in results:
        level = PROBE_LEVEL.get(p["status"], "high")
        if p["name"] in MINOR_PROBES and level == "medium":
            level = "low"
        out.append(item(f"probe.{p['name']}", level, p["status"], "ok", p["detail"], fix=p["fix"]))
    return out


def host_faults(faults):
    calls = Counter(f["call"] for f in faults)
    return item("host_faults", "medium" if faults else "ok", len(faults), 0,
                   "; ".join(f"{c} x{n}" for c, n in calls.most_common()) or "no host call failed",
                   [f["error"][:200] for f in faults],
                   "A Hermes API or database changed shape; run tests/native_host_contract.py")


def plugin_load(failed):
    """B: Hermes abandoned Muse's load (deadline passed) in the process running its jobs; they stay silent."""
    return item("plugin_load", "high" if failed else "ok", failed, False,
                "Hermes abandoned Muse's plugin load in the process running its jobs: no Muse tools, skill or hooks "
                "there, so the jobs that need the model stay silent" if failed else "loaded where Muse's jobs run",
                fix="Restart the gateway; errors.log names the load error")


# -- Store v2 ---------------------------------------------------------------------------------------
def deadlines(store, now):
    """A3 and the kernel watchdog: every non-terminal entity has a deadline, and tick() applies due exits."""
    missing, stalled = [], []
    for kind, m in MACHINES.items():
        for state, (_, exit_state) in m.ttl.items():
            for e in store.query(kind, state=state):
                if e["deadline"] is None:
                    missing.append(e)
                elif exit_state and e["deadline"] < now - H:
                    stalled.append(e)
    return [item("deadlines", "high" if missing else "ok", len(missing), 0,
                    f"{len(missing)} non-terminal entities without a deadline", ids(missing),
                    "Kernel created a live entity without a deadline; fix the caller (A3)"),
            item("tick_stalled", "high" if stalled else "ok", len(stalled), 0,
                    f"{len(stalled)} entities over 1h past a deadline with a code exit", ids(stalled),
                    "Store.tick() is not running; check the kernel pre-run and its errors")]


def signals(store, now):
    """A7 watermark age (oldest undisposed signal), parked count in 7 days."""
    live = sorted(store.query("signal", state="new"), key=lambda e: e["state_since"])
    age = (now - live[0]["state_since"]) / H if live else 0
    parked = store.query("signal", state="parked", since=now - 7 * D)
    return [item("signal_watermark", "high" if age > 6 else "medium" if age > 2 else "ok", round(age, 2), "<2h",
                    f"{len(live)} signals waiting; oldest {age:.1f}h", ids(live[:1]),
                    "Intake packets are not disposing signals; check packets_idle and intake runs"),
            item("signal_parked", "medium" if len(parked) >= 5 else "ok", len(parked), "<5",
                    f"{len(parked)} signals parked in 7 days (left unanswered by 3 finished runs, or not disposed in 72h)", ids(parked),
                    "Read the parked signals; long pastes may need a smaller intake packet")]


def packets(store, now):
    """A8 expiry rate, and the watchdog: work is queued but the kernel issued no packet for 2 hours."""
    recent = store.query("packet", since=now - 7 * D)
    done = [p for p in recent if p["state"] in ("submitted", "expired")]
    expired = [p for p in done if p["state"] == "expired"]
    rate = len(expired) / len(done) if done else 0.0
    queued = store.query("signal", state="new", limit=1) + store.query("notice", state=("drafted", "scheduled"), limit=1)
    latest = max((p["state_since"] for p in store.query("packet", limit=1)), default=None)
    idle = bool(queued) and (latest is None or latest < now - 2 * H)
    sizes = sorted(p["payload"]["size"] for p in expired if p["payload"].get("size") is not None)
    return [item("packet_expiry", "medium" if rate >= 0.1 else "ok", round(rate, 3), "<0.1",
                    f"{len(expired)}/{len(done)} packets expired in 7 days"
                    + (f"; expired sizes {sizes}" if sizes else ""), ids(expired),
                    "Packets are too large for the job's time budget; check the per-item timing"),
            item("packets_idle", "high" if idle else "ok", int(idle), 0,
                    "work is queued but no packet was issued for 2h" if idle else "packets flowing",
                    ids(queued), "Kernel packet builder is stuck or the Muse cron jobs are not running")]


def notices(store, now):
    """7-day duplicate sends per strong notice key and generation (a supersede is a new generation, not a repeat); hanging drafted/scheduled notices; closed unknowns."""
    groups = defaultdict(list)
    for n in store.query("notice", state="sent", since=now - 7 * D):
        if n["payload"].get("strong_key", n["natural_key"].startswith("src:")):
            groups[n["natural_key"], n["payload"].get("generation", 0)].append(n)
    # only v2 deliveries (delivery_key) make a duplicate: migrated 0.3.x sends alone are history, not a dedupe failure
    dups = {k: g for k, g in groups.items() if len(g) > 1 and any(n["payload"].get("delivery_key") for n in g)}
    urgent = any(n["payload"].get("priority") == "urgent" and n["payload"].get("delivery_key") for g in dups.values() for n in g)
    hanging = [n for n in store.query("notice", state=("drafted", "scheduled"))
               if n["payload"].get("next_eligible", n["state_since"]) < now - 6 * H]
    closed = store.query("notice", state="closed_unknown", since=now - 7 * D)
    return [item("notice_duplicates", ("high" if urgent else "medium") if dups else "ok", len(dups), 0,
                    f"{len(dups)} source keys sent again by v2 within 7 days",
                    [n["id"] for g in dups.values() for n in g], "Notifier dedupe against sent history failed (A5)"),
            item("notice_hanging", "medium" if hanging else "ok", len(hanging), 0,
                    f"{len(hanging)} notices eligible for over 6h but not decided", ids(hanging),
                    "Patrol packets must carry due notices; check packet building"),
            item("notice_unknown", "medium" if closed else "ok", len(closed), 0,
                    f"{len(closed)} notices closed after 48h unknown in 7 days", ids(closed),
                    "Delivery receipts are unreadable; see probe.delivery_semantics")]


def deliveries(store, executions, jobs, now):
    """Delivery failure within one cycle: host executions of Muse jobs, and v2 notices that failed or went unknown."""
    failed = [e for e in executions if e["delivery_outcome"] in ("failed", "not_configured")]
    broken = [e for e in executions if e["status"] in ("failed", "unknown")]
    lost = [n for n in store.query("notice", state=("failed", "unknown"), since=now - D)
            if n["payload"].get("delivery_key")] if store else []  # migrated 0.3.x deliveries have no delivery_key
    errors = sorted({str(e["error"] or jobs.get(e["job_id"], {}).get("last_delivery_error") or e["delivery_outcome"])[:160]
                     for e in failed})
    return [item("delivery", "high" if failed or lost else "ok", len(failed) + len(lost), 0,
                    f"{len(failed)} failed deliveries, {len(lost)} failed/unknown notices in 24h; {errors}",
                    [e["execution_id"] for e in failed] + ids(lost),
                    "Check probe.delivery_target and the job's last_delivery_error; configure health_deliver"),
            item("executions", "medium" if broken else "ok", len(broken), 0,
                    f"{len(broken)} Muse cron executions failed or unknown in 24h",
                    [f"{e['execution_id']}: {str(e['error'])[:120]}" for e in broken],
                    "Read the execution error; a gateway restart explains one isolated failure")]


def runs(store, now):
    """Run results in 24h (ok >= 90%) and runs left running past their deadline."""
    finished = [r for r in store.query("run", since=now - D) if r["state"] != "running"]
    ok = sum(r["state"] == "ok" for r in finished)
    rate = ok / len(finished) if finished else 1.0
    stuck = [r for r in store.query("run", state="running") if r["deadline"] is not None and r["deadline"] < now]
    return [item("runs_ok", "medium" if rate < 0.9 else "ok", round(rate, 3), ">=0.9",
                    f"{ok}/{len(finished)} runs ok in 24h", ids(r for r in finished if r["state"] != "ok"),
                    "Read the degraded/failed runs' reasons; limited sources must not degrade a run"),
            item("runs_unclosed", "low" if stuck else "ok", len(stuck), 0,
                    f"{len(stuck)} runs running past 2h", ids(stuck),
                    "Run closing reads the host execution; check host_faults")]


def last_night(store, now):
    """(start, packets) of the latest finished nightly period: no batch issued, no nightly run running, and not
    between two batches (the latest left work and was issued within DRAIN_GRACE)."""
    nightly = [p for p in store.query("packet", since=now - 3 * D) if p["payload"].get("job") == "nightly"]
    if any(p["state"] == "issued" for p in nightly) or any(r["payload"].get("job") == "nightly" for r in store.query("run", state="running")):
        return None, []
    if not nightly:
        return now - 3 * D, []  # no nightly packet for 3 days: every goal due since then was missed
    latest = max(nightly, key=lambda p: p["payload"]["issued_at"])
    if (latest["payload"].get("context") or {}).get("remaining") and latest["payload"]["issued_at"] > now - DRAIN_GRACE:
        return None, []
    period = latest["natural_key"].split(":")[:2]
    night = [p for p in nightly if p["natural_key"].split(":")[:2] == period]
    return min(p["payload"]["issued_at"] for p in night), night


def goals(store, now):
    """Every active goal due before last night's first batch was checked (two nights missed: high); fade executed
    within 2 days of fade_at."""
    live = store.query("goal", state=("active", "waiting"))
    active = [g for g in live if g["state"] == "active"]
    start, _ = last_night(store, now)
    missed = [] if start is None else [g for g in active if g["deadline"] is not None and g["deadline"] < start]
    twice = [g for g in missed if g["deadline"] < start - D]
    faded = [g for g in live if (g["payload"].get("fade_at") or now) < now - 2 * D]
    stuck = [g for g in live if g["payload"].get("fade_blocked")]
    return [item("goals_missed", "high" if twice else "medium" if missed else "ok", len(missed), 0,
                    f"{len(missed)} active goals due before the last nightly run and still unchecked; {len(twice)} missed two nights",
                    ids(twice + [g for g in missed if g not in twice]),
                    "Read the nightly runs and packets: a result error, a failed batch or a stopped relay leave goals unchecked"),
            item("goal_fade", "medium" if faded or stuck else "ok", len(faded) + len(stuck), 0,
                    f"{len(faded)} goals over 2 days past fade_at and still open; "
                    f"{len(stuck)} whose dormancy question was withdrawn every time", ids(faded + stuck),
                    "Fade ask was not delivered, the code cancel did not run, or the question keeps being withdrawn")]


SOURCE_DOWN = 30 * H  # past the automatic retry of a single rate limit (24h plus up to 10%)


def _refusal_fix(tool, reason):
    if tool in ("read_file", "search_files"):
        return "TOOLS.md is read with muse_manage read kind=tools_note id=current: add a `## ` section naming the source id (the patrol packet then carries it)"
    if tool.startswith("device_"):
        return "turn on fence_hq in the Dashboard (Background job permissions)"
    if tool == "terminal" or tool.startswith("mobile_"):
        return "approve the read in the Dashboard, Background job permissions"
    return "" if reason == "budget" else "a source can only be read through an approved read (DESIGN, the fence)"


def source_causes(store, failing, now):
    """Per failing source its stored error and hours failing, then what the patrol was refused in the last day by tool name,
    its route the fence would refuse (`fence_refuses`, set when the patrol packet was built), and the plain fixes."""
    detail = [f"{s['natural_key']}: {redact(str(s['payload'].get('error') or 'no error stored'))[:120]}"
              f" (failing {max(0, int((now - (s['payload'].get('failing_since') or s['payload'].get('last_checked') or now)) // H))}h)"
              for s in failing]
    rows = [r for r in store.meta("fence_audit") or [] if now - r["at"] < D and r["job"] == "patrol" and r["reason"] != "allowed"]
    count = Counter()
    for r in rows:
        count[(r["tool"], r["reason"])] += r["count"]
    top = count.most_common(5)
    packets_ = [p for p in store.query("packet", since=now - 6 * H) if p["payload"].get("job") == "patrol"][:1]  # newest first
    block = {r["source_id"]: r["fence_refuses"] for p in packets_ for n in ("sources_due", "sources_paused")
             for r in (p["payload"].get("context") or {}).get(n, ()) if r.get("fence_refuses")}
    names = {s["natural_key"] for s in failing}
    notes = [f"{i}: {redact(b)}" for i, b in block.items() if i in names]
    fixes = sorted({f for (t, why), _ in top if (f := _refusal_fix(t, why))})
    text = "; ".join(detail)
    if top:
        text += ". Patrol refused in 24h: " + ", ".join(f"{t} x{c}" for (t, _), c in top)
    if notes:
        text += ". Route the fence refuses: " + "; ".join(notes)
    return text, fixes


def sources(store, now, disabled=()):
    failing = [s for s in store.query("source", state="failing")
               if (s["payload"].get("health")
                   or now - (s["payload"].get("failing_since") or s["payload"].get("last_checked") or now) >= SOURCE_DOWN)
               and SOURCE_ID.fullmatch(s["natural_key"])
               and s["natural_key"] not in disabled]
    head = f"{len(failing)} sources failing 3+ times in a row or for 30h"
    fix = "Check the source's tool or credentials"
    if failing:
        text, fixes = source_causes(store, failing, now)
        head += ". " + text
        fix += ("; " + "; ".join(fixes)) if fixes else ""
    return item("sources_failing", "medium" if failing else "ok", len(failing), 0, head, ids(failing), fix)


def source_coverage(store, now):
    """Discovery is missing only after patrol submitted without registering a source."""
    registered = any(SOURCE_ID.fullmatch(e["natural_key"]) and not e["natural_key"].startswith("check:") for e in store.query("source"))
    patrols = [p for p in store.query("packet", state="submitted") if p["payload"].get("job") == "patrol"]
    missing = not registered and bool(patrols)
    return item("source_coverage", "medium" if missing else "ok", int(missing), 0,
                "patrol submitted with no registered sources" if missing else "no source discovery gap",
                ids(patrols) if missing else (),
                "Verify authorized sources and record their routes in TOOLS.md; see the companion skill sources reference, then read and observe them on patrol")


def findings(store, now):
    recent = store.query("finding", since=now - D)
    bare = [f for f in store.query("finding", state="open") if not f["payload"].get("evidence")]
    return item("review_findings", "low" if bare else "ok", len(recent), "all with evidence",
                f"{len(recent)} findings in 24h; {len(bare)} open without evidence", ids(bare),
                "Review findings must cite evidence")


def detectors(store, now):
    """A detector that keeps failing, or that no tick has checked for an hour past its time. Low: it backs off and
    recovers by itself, and no chat message is made of it."""
    live = store.query("detector", state="active")
    failing = [d for d in live if d["payload"].get("consecutive_failures", 0) >= 3]
    stalled = [d for d in live if (d["deadline"] or now) < now - H]
    return item("detectors", "low" if failing or stalled else "ok", len(failing) + len(stalled), 0,
                f"{len(failing)} detectors failing 3 times or more, {len(stalled)} not checked in time",
                ids(failing + stalled), "Read the detector's last_error; the kernel tick step `detectors` reports failures")


def push_dropped(store, now):
    """Webhook events taken from Hermes that the patrol never reviewed; the user got a notice listing their titles.
    Low: a chat message about it is already on its way."""
    rows = [n for n in store.query("notice", since=now - 7 * D) if n["payload"].get("topic") == "muse-ingest"]
    count = sum(n["payload"].get("events", 1) for n in rows)
    return item("push_dropped", "low" if count else "ok", count, 0, f"{count} webhook events not reviewed in 7 days",
                ids(rows), "Check that the patrol job runs and that proactive is on and shadow off, or set ingest to false")


def drains(store, now):
    """A drain job whose latest batch left work, with no batch issued or run running for DRAIN_GRACE: its relay
    stopped (a failed or abandoned run, batches in a row that handled nothing, or a lost wake) and the rest waits for
    the next period. Left work is the batch's `remaining`, plus its unanswered items when every run that took it failed."""
    recent = store.query("packet", since=now - 3 * D)
    runs = {}
    for r in store.query("run", since=now - 3 * D):
        runs.setdefault(r["payload"].get("packet_id"), []).append(r["state"])
    running = {r["payload"].get("job") for r in store.query("run", state="running")}

    def left(p):
        failed = runs.get(p["id"]) and all(s in ("failed", "abandoned") for s in runs[p["id"]])
        unanswered = len({i["ref"] for i in p["payload"].get("items", ())} - set(p["payload"].get("handled", ()))) if failed else 0
        return ((p["payload"].get("context") or {}).get("remaining") or 0) + unanswered
    stopped = []
    for job in DRAINS:
        latest = max((p for p in recent if p["payload"].get("job") == job), key=lambda p: p["payload"]["issued_at"], default=None)
        if (latest and latest["state"] != "issued" and job not in running and latest["payload"]["issued_at"] < now - DRAIN_GRACE
                and left(latest)):
            stopped.append(latest)
    return item("drain_stopped", "medium" if stopped else "ok", len(stopped), 0,
                "; ".join(f"{p['payload']['job']}: {left(p)} left after the last batch"
                          for p in stopped) or "no drain stopped with work left", ids(stopped),
                "Read the job's last runs: a failed run, or three batches in a row that handled nothing, stop the relay until the next period")


def interests(store, now):
    unchecked = [i for i in store.query("interest", state="active")
                 if (i["payload"].get("checked_at") or i["state_since"]) < now - 2 * D]
    return item("interests_unchecked", "medium" if unchecked else "ok", len(unchecked), 0,
                f"{len(unchecked)} active interests not researched by the Feed for 2 days", ids(unchecked),
                "Check the feed-pulse job and its runs")


def assignments(store, now):
    """Running over twice its expected time (the patrol keeps being told it is fine), and work nobody can see any more."""
    def late(a):
        p = a["payload"]
        return now > p["expected_end"] + max(0, p["expected_end"] - p["opened_at"])
    over = [a for a in store.query("assignment", state="running") if late(a)]
    lost = store.query("assignment", state="lost", since=now - 7 * D)
    return item("assignments", "medium" if over or lost else "ok", len(over) + len(lost), 0,
                f"{len(over)} running over twice their expected time; {len(lost)} lost in 7 days", ids(over + lost),
                "Read the assignment and its goal; the main session checks the executor and stops or resumes it")


def rules_file(home):
    try:
        table = rules.load(home)
    except ValueError as exc:
        return item("rules", "high", "unusable", "parses", str(exc)[:300], fix="Repair muse/RULES.md; until then no rule dispatches anything")
    return item("rules", "ok", len(table["rules"]), "parses", f"{len(table['rules'])} rules, {len(table['executors'])} executors")


def people_pages(home):
    """kernel.people keeps an unreadable page's names private and offers nothing when a folder cannot be listed; say
    so, by count only: a name is not for this report."""
    files, bad = Files(home), 0
    for folder in ("memory/people", "memory/groups"):
        try:
            names = [n for n in files.names(folder) if n.lower().endswith(".md")]
        except (OSError, ValueError):
            bad, names = bad + 1, []
        for name in names:
            try:
                name.encode("utf-8")  # a name that is not UTF-8 counts as unreadable
                files.read(f"{folder}/{name}", listed=True).decode("utf-8")
            except (OSError, ValueError):
                bad += 1
    return item("people_pages", "medium" if bad else "ok", bad, 0, f"{bad} people or group pages or folders cannot be read",
                fix="Make muse/memory/people and groups and their pages plain UTF-8 files under 1 MB; until then their people are left out")


PAUSE = {"failed_runs": ("its last 3 runs failed", "Read the job's last runs and fix the model or provider error"),
         "token_budget": ("daily token budget reached: patrol, nightly, feed, research, ponder, re-check and watch jobs do not "
                          "wake the model; intake, the weekly report, reminders and delivery continue",
                          "Raise the token_daily_max preference or set it to null"),
         "daily_cap": ("daily packet limit reached", "The re-check reached its limit for the day; nothing is broken. "
                       "If this is common, set the recheck preference to shadow or off")}
SHADOW_REMIND = 7 * D


def circuit_breaker(store, now):
    """A cost breaker holds a job back until the next local day (kernel.packets.trip)."""
    held = {job: v for job, v in (store.meta("circuit") or {}).items() if paused(v["until"], now)}
    fixes = sorted({PAUSE[v["why"]][1] for v in held.values()})
    return item("circuit_breaker", "medium" if held else "ok", len(held), 0,
                "; ".join(f"{job} paused until {v['local']}: {PAUSE[v['why']][0]}" for job, v in sorted(held.items()))
                or "no job paused", sorted(held),
                ". ".join(fixes) + ". It resumes by itself then; reminders and delivery are not affected")


def token_cap(store, now):
    """token_daily_max set, but no tokens recorded for 2 days: the cap cannot stop anything."""
    cap = store.meta("token_cap")
    # shortcut: 2 days with the machine off look the same; it clears with the next counted run
    blind = bool(cap) and now - max(cap["since"], store.meta("usage_counted_at") or 0) >= 2 * D
    return item("token_cap", "low" if blind else "ok", int(blind), "<2 days",
                "token_daily_max is set but no tokens were recorded for 2 days, so the cap cannot work"
                if blind else "no blind token cap", (),
                "This Hermes or model provider reports no usage: update Hermes, or set token_daily_max to null")


def background_model(store, now):
    """A background model is in effect (kernel.bgmodel): say when it could not be applied, or when the routine jobs
    began failing on it. Only the first run after it was applied counts, compared with the week before."""
    m = store.meta("background_model")
    if not m or not (m.get("model") or m.get("failed")):
        return []
    jobs, since = set(m.get("jobs") or ()), m.get("since") or now

    def rate(rows):
        rows = [r for r in rows if r["payload"].get("job") in jobs and r["state"] != "running"]
        return len(rows), sum(r["state"] in ("failed", "abandoned") for r in rows)

    n, bad = rate(store.query("run", since=max(since, now - D)))
    n0, bad0 = rate(store.query("run", since=since - 7 * D, before=since))
    worse = n >= 4 and bad / n >= 0.5 and bad / n >= (bad0 / n0 if n0 else 0) + 0.25
    failed = list(m.get("failed") or ())
    level = "low" if worse or failed else "ok"
    detail = f"{m.get('model') or 'background model'}: {bad}/{n} routine runs failed since it was applied ({bad0}/{n0} the week before)"
    if "read" in failed:
        detail += "; the jobs could not be read, so nothing was changed"
    if [f for f in failed if f != "read"]:
        detail += f"; could not be set on {', '.join(f for f in failed if f != 'read')}"
    if m.get("hand"):
        detail += f"; {len(m['hand'])} job(s) have a model set by hand and were left alone"
    if m.get("cleared"):
        detail += f"; {len(m['cleared'])} job(s) were set back to the main model by hand and stay there"
    return [item("background_model", level, f"{bad}/{n}", "<50% failed", detail, failed,
                 "Clear the background model in Settings to go back to the main model, or pick another")]


def fence(store, now):
    """Tools refused to Muse's own cron runs in the last day (kernel.fence): a source the run could not read shows here.
    Approved commands that ran are listed after them, by entry name."""
    rows = [r for r in store.meta("fence_audit") or [] if now - r["at"] < D]
    refused = [r for r in rows if r["reason"] != "allowed"]
    ran = [r for r in rows if r["reason"] == "allowed"]
    detail = "; ".join(f"{r['job']}: {r['tool']} refused ({r['reason']}) x{r['count']}" for r in refused[-10:]) \
        or "no tool refused"
    if ran:
        detail += ". Allowed: " + "; ".join(f"{r['job']}: {r['tool']} x{r['count']}" for r in ran[-10:])
    return item("fence", "low" if refused else "ok", sum(r["count"] for r in refused), 0, detail, (),
                "Muse runs are read-only. A source read through shell or a connector needs an approved read command "
                "(DESIGN, the fence), an MCP server with read-only tools, or drop it from Coverage")


def _fence_prefs(home):
    """The preferences header ({} when the file is missing); raises when it is unreadable."""
    try:
        first = Files(home).read("PROACTIVE_PREFERENCES.md").decode("utf-8").partition("\n")[0].strip()
    except FileNotFoundError:
        return {}
    prefs = json.loads(first[len("<!-- hermes-muse "):-len(" -->")])
    return prefs if isinstance(prefs, dict) else {}


def fence_commands(home):
    """The commands and tools the user added to the fence, by name and job, never their arguments (low while any exists,
    so an added entry is always visible); invalid fence preferences turn every command and tool off until repaired (medium)."""
    try:
        prefs = _fence_prefs(home)
    except Exception:  # unreadable or unparseable: the delivery check and the preferences snapshot say so
        return item("fence_commands", "medium", 1, 0, "preferences unreadable: job runs may run no shell command until they are repaired",
                    (), "Repair the first line of muse/PROACTIVE_PREFERENCES.md")
    wrong = fence_rules.problem(prefs)
    if wrong:
        return item("fence_commands", "medium", 1, 0, f"{wrong[0]} {wrong[1]}", (),
                    "Until PROACTIVE_PREFERENCES.md is repaired, Muse job runs may run no shell command, phone read or added "
                    "tool at all (built-in or yours; web jobs keep their defaults) and notices wait; repair the fence entry "
                    "(or remove it) in the Dashboard or in chat")
    added = [e for e in prefs.get("fence_commands", []) if e.get("enabled", True)] + \
        [{**e, "name": "tool " + e["name"]} for e in prefs.get("fence_tools", [])]
    return item("fence_commands", "low" if added else "ok", len(added), 0,
                "; ".join(f"{e['name']} ({', '.join(e.get('jobs', fence_rules.COMMAND_JOBS)) or 'no job'})" for e in added)
                or "no command or tool added by the user",
                (), "These commands and tools run unattended on mail and web content: remove any you do not recognize")


def checks_stale(home, store, now):
    """Checks (the `checks` preference) with no reading for 3 x `every_hours`, counted from the last reading or, for one never read, from
    when the patrol was first offered it. Low: the patrol may be off, the read may fail (sources_failing says so), or its read may have
    been withdrawn from the patrol since."""
    try:
        todo = _fence_prefs(home).get("checks", [])
    except Exception:  # unreadable: the preferences check says so
        todo = []
    rows = (store.meta("checks", {}) or {}) if store else {}
    late = []
    for c in todo if isinstance(todo, list) else ():
        row = rows.get(c.get("name")) or {}
        every = c.get("every_hours", 24) if type(c.get("every_hours", 24)) is int else 24
        since = row.get("at") or row.get("seen")
        if since is not None and now - since > 3 * every * H:
            late.append(c["name"])
    return item("checks_stale", "low" if late else "ok", len(late), 0,
                f"{len(late)} checks have not been read for 3 times their interval: {', '.join(late)}" if late else "every check is being read on time",
                late, "Check that the patrol job runs, that the check's read still works (see sources_failing) and is still allowed for the patrol "
                      "(fence_allow, fence_jobs, Background job permissions); otherwise remove or change the check")


def preferences_file(home):
    """Invalid or unreadable PROACTIVE_PREFERENCES.md stops every delivery (kernel.common.preferences raises); say which
    field and how to fix it. Uses the read-only snapshot, the one kernel call health makes besides the Store."""
    from ..kernel.preferences import snapshot
    try:
        snap = snapshot(home)
    except Exception as exc:  # unreadable file: still say so
        snap = {"valid": False, "error": f"{type(exc).__name__}: {exc}"}
    bad = not snap["valid"]
    return item("preferences", "high" if bad else "ok", int(bad), 0,
                f"{snap.get('error')}: no notice is delivered while it is invalid" if bad else "valid",
                (), "Edit the first line of muse/PROACTIVE_PREFERENCES.md: set the field named in the detail to a valid value "
                "or delete it (deleted fields take their defaults)")


def dashboard_exposed(web):
    """Hermes serves its Webapp (and the dashboard routes Muse adds) on an address beyond this machine. Hermes puts a
    sign-in in front of any non-loopback bind, so this is a prompt to confirm that, not a finding.
    shortcut: the dashboard's own --host flag is not persisted; only `webapp.host` in the Hermes config is readable."""
    host = str(web.get("host") or "").strip().strip("[]").lower()
    try:
        loopback = host in ("", "localhost") or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False  # a name or a keyword such as `all`: more than this machine
    exposed = bool(web.get("enabled")) and not loopback
    return item("dashboard_exposed", "low" if exposed else "ok", int(exposed), 0,
                f"Hermes serves its Webapp on {host}, not only on this machine; Muse's Dashboard routes rely on Hermes' sign-in"
                if exposed else "not listening beyond this machine", (),
                "Confirm the Hermes dashboard login is on (Hermes requires it for non-loopback binds), or set webapp.host to 127.0.0.1")


def fence_off(home):
    """The fence switched off: Muse's own job runs may use every tool their toolsets give them (medium while off).
    shortcut: reads the header only, so an invalid other field (which keeps the fence on) still shows it off; that file
    already raises its own alert."""
    try:
        prefs = _fence_prefs(home)
    except Exception:  # unreadable: the fence fails closed (on) and fence_commands reports the file
        prefs = {}
    off = prefs.get("fence") is False and not fence_rules.problem(prefs)
    return item("fence_off", "medium" if off else "ok", int(off), 0,
                "the read-only fence is off: Muse's background job runs are not limited to reading" if off else "fence on",
                (), "Turn it back on: Dashboard Manage tab, Background job permissions, \"Keep background jobs read-only\" "
                "(or ask in chat to turn the fence on)")


def capture_skipped(store, now):
    """A user message the host returned but Muse could not parse is never captured (the watermark moves past it)."""
    n = sum(r[1] for r in store.meta("capture_skipped", []) if r[0] > now - D)
    return item("capture_skipped", "low" if n else "ok", n, 0,
                f"{n} user message(s) in the last day could not be read and were skipped" if n else "no message skipped",
                fix="The host's message format may have changed; run tests/native_host_contract.py and check the host_faults item")


def shadow_forgotten(store, now):
    """Shadow mode left on: what Muse raises on its own has not reached the user for a week."""
    state = store.meta("shadow")
    old = bool(state) and now - state["since"] >= SHADOW_REMIND
    return item("shadow_forgotten", "low" if old else "ok", state["withheld"] if state else 0, "<7 days",
                f"shadow mode on for {(now - state['since']) / D:.0f} days; {state['withheld']} notices withheld"
                if state else "shadow mode off", (), "Set the shadow preference to false, or keep it if you meant to")


def native_delivery(store, now):
    """Cards of the gateway's UI worker (kernel.native) whose outcome is missing: they are never sent again."""
    rows = [e for e in store.query("notice", state=("sending", "unknown", "closed_unknown"), since=now - 7 * D)
            if e["payload"].get("ui_claim")]
    stuck = [e for e in rows if e["state"] != "sending" or e["payload"]["ui_claim"] < now - 600]
    seen = store.meta("ui_worker")
    return item("native_delivery", "medium" if stuck else "ok", len(stuck), 0,
                f"{len(stuck)} native cards without a known outcome in 7 days; UI worker "
                + (f"last seen {int(now - seen['at'])}s ago" if seen else "not delivering"), ids(stuck),
                "Read the gateway log for plugin_card lines; set the native_ui preference to false to send text only")


def retention(store, now):
    """Retention (kernel.retention) ran within 3 days of the last full tick. Low: only the history grows meanwhile."""
    ticked, ran = store.meta("last_full_tick"), store.meta("retention")
    late = ticked is not None and (ran is None or ticked - ran["at"] > 3 * D)
    return item("retention", "low" if late else "ok", int(late), 0,
                "the retention step has not run for over 3 days although ticks did" if late else
                (f"last ran {(now - ran['at']) / H:.0f}h ago" if ran else "not run yet"), (),
                "Read the kernel tick's errors for the `retention` step; finished rows pile up until it runs")


STORE_CHECKS = (native_delivery, deadlines, signals, packets, notices, runs, goals, sources, source_coverage, findings, drains, interests,
                assignments, circuit_breaker, token_cap, background_model,
                shadow_forgotten, detectors, push_dropped, fence, retention, capture_skipped)


# -- Host --------------------------------------------------------------------------------------------
def tools(results):
    """A9 tool error rate per job (<3%) and A10 oversized results / credential patterns sent to the model."""
    by_job = defaultdict(Counter)
    for s in results:
        by_job[s["job_id"]].update({k: s[k] for k in ("tools", "failed", "oversized", "secrets")})
    noisy = {j: c["failed"] / c["tools"] for j, c in by_job.items() if c["tools"] and c["failed"] / c["tools"] >= 0.03}
    exposed = [s["session_id"] for s in results if s["oversized"] or s["secrets"]]
    return [item("tool_errors", "medium" if noisy else "ok", round(max(noisy.values(), default=0), 3), "<0.03 per job",
                    "; ".join(f"{j} {r:.0%}" for j, r in noisy.items()) or f"{len(results)} Muse cron sessions in 24h",
                    [s["session_id"] for s in results if s["job_id"] in noisy and s["failed"]],
                    "Repeated tool errors are a schema/prompt contract gap; read the failing calls"),
            item("model_input", "medium" if exposed else "ok", len(exposed), 0,
                    f"oversized (>20k) {sum(s['oversized'] for s in results)}, credential patterns "
                    f"{sum(s['secrets'] for s in results)} in Muse cron tool results", exposed,
                    "A Muse read path skipped redaction or its page limit")]


def main_session(store, chats, now):
    """The main session (Bot Chat) has recent user turns, yet its row is not the user's, a Muse tool call there was refused
    as an unrecognized caller, or intake captured none of them. Nothing else sees what never became a signal. A turn under an hour old may just be waiting for a tick; turns before a
    migration are never captured. shortcut: forgetting every signal of the window also raises this until the window
    passes, acceptable for a rare user action."""
    since = max(now - MAIN_WINDOW, (store.meta("migration") or {}).get("at", 0)) if store else now
    captured = {s["payload"].get("session_id") for s in store.query("signal", since=since)
                if (s["payload"].get("created") or 0) >= since} if store else set()
    refused = [c["id"] for c in chats if c["source"] == "other" or c["refused"]]
    missed = [c["id"] for c in chats if c["id"] not in captured and any(since <= t < now - H for t in c["turns"])]
    lost = sorted({*refused, *missed})
    return item("main_session", "high" if lost else "ok", len(lost), 0,
                f"{len(refused)} main sessions not recognized as the user, {len(missed)} with user turns and no signal in "
                f"{MAIN_WINDOW / H:.0f}h" if lost else f"{len(chats)} main sessions with recent user turns, all captured",
                lost, "Muse tools, injections and intake do not reach the main session: check host.sessions.private_user "
                "against its row, host.sessions.caller against the turn's surface (plugin_session.session_surface) and "
                "the tick's errors, then run tests/native_host_contract.py")


def memory(stores):
    """Native memory stores near their limit: intake can save new facts only by compacting entries."""
    if "status" in stores:
        return item("memory_capacity", "ok", None, f"<{MEMORY_NEAR_FULL:.0%}", "memory usage unreadable; see host_faults")
    near = {t: s for t, s in stores.items() if s["chars"] >= MEMORY_NEAR_FULL * s["limit"]}
    return item("memory_capacity", "medium" if near else "ok", len(near), f"<{MEMORY_NEAR_FULL:.0%}",
                "; ".join(f"{t} {s['chars']}/{s['limit']}" for t, s in stores.items()), list(near),
                "Intake merges or shortens entries toward 80% (with its new facts, or in one cleanup batch a day); ask the assistant to tidy memory in the "
                "main session, or raise memory.memory_char_limit / memory.user_char_limit")


def jobs(owned, now):
    """Scheduled Muse jobs fire on time; a pause carries a reason."""
    scheduled = {j: job for j, job in owned.items() if "-deliver-" not in str(job.get("script")) or str(job.get("script")).endswith("deliver-recheck.py")}
    late = [j for j, job in scheduled.items() if job.get("enabled") and job.get("state") == "scheduled"
            and job.get("next_run_at") and _epoch(job["next_run_at"]) < now - H]
    silent = [j for j, job in scheduled.items() if (job.get("paused_at") or job.get("state") == "paused")
              and not job.get("paused_reason")]
    return [item("jobs_late", "high" if late else "ok", len(late), 0,
                    f"{len(late)} Muse jobs over 1h past next_run_at", late,
                    "The Hermes scheduler is not ticking; check the gateway"),
            item("jobs_paused", "low" if silent else "ok", len(silent), 0,
                    f"{len(silent)} Muse jobs paused without a reason", silent,
                    "Confirm the pause was intended; resume it otherwise")]


def deliver_stalled(store, job, now, readable=True):
    """Notices left unclaimed for three muse-deliver periods (its next_run_at - last_run_at; up to 5 go per run, a
    stale one waits for patrol, see notifier.stale): the job is missing, paused or its runs claim nothing. A job
    that never ran is jobs_late's case; unreadable host jobs are host_faults'."""
    period = job and job.get("enabled") and job.get("last_run_at") and job.get("next_run_at") and \
        _epoch(job["next_run_at"]) - _epoch(job["last_run_at"])
    grace = 3 * period if period and period > 0 else None
    due = [n for n in store.query("notice", state="scheduled") if (n["payload"].get("next_eligible") or now) < now - (grace or 0)
           and (n["payload"].get("topic") in ("goal-fade", "muse-health", "muse-commitment", "muse-dates", "muse-subscriptions", "muse-brief",
                                        "muse-commitment-suggestion", "muse-research", "muse-ingest", "muse-loops", "muse-wins", "muse-learned", "muse-promise")
                or (n["payload"].get("verified_at") or 0) >= now - stale_after(n["payload"]))] if store else []
    state = "unreadable" if not readable else "missing" if not job else "enabled" if job.get("enabled") else "paused"
    quiet = not due or state == "unreadable" or state == "enabled" and not grace
    level = "ok" if quiet else "low" if state == "paused" else "high"
    return item("deliver_stalled", level, len(due), 0,
                f"{len(due)} notices due and not sent" + (f" for over {grace / 60:.0f} min" if grace else "")
                + f"; muse-deliver {state}", ids(due),
                "Resume the muse-deliver job, or reinstall Muse if it is missing; check its last execution error")


def recheck_stalled(store, job, now, readable=True):
    """Final checks that did not answer in 24h (kernel.recheck defers, then sends unchecked): the job is missing,
    paused or failing. Nothing to report while `recheck` is off or in shadow, where no notice waits for it."""
    rows = [d["payload"] for d in store.query("decision", since=now - D)] if store else []
    rows = [p for p in rows if p.get("stage") == "recheck"]
    late = [p for p in rows if p.get("reason") in ("recheck_timeout", "recheck_fallback")]
    state = "unreadable" if not readable else "missing" if not job else "enabled" if job.get("enabled") else "paused"
    bad = late and (state in ("missing", "paused") or len(late) >= 3 and len(late) > 0.2 * len(rows))
    return item("recheck_stalled", "medium" if bad else "ok", len(late), 0,
                f"{len(late)} of {len(rows)} final checks timed out in 24h; muse-deliver-recheck {state}",
                [p.get("subject") for p in late],
                "Resume or reinstall the muse-deliver-recheck job, read its last runs, or set the recheck preference to off")


def checkin_missed(store, job, now, readable=True):
    """Live Briefing slots of the last 2 days that started over 185 minutes ago and were never answered (the rows
    kernel.checkins.tick keeps), and Briefings that expired unsent; nothing is sent late. Rows exist only while
    the Briefing's live part is on. (Id kept from the check-ins it replaced.)"""
    rows = (store.meta("checkins", {}) or {}) if store else {}
    late = sorted(key for key, r in rows.items() if r["start"] <= now - 185 * 60 and not r.get("done_at") and r["start"] > now - 2 * D)
    # a Briefing that expired unsent is one decision-log row (kernel.checkins.unsent); the slot was answered but the user never got it
    late += sorted(f"expired:{e['payload'].get('subject')}" for e in (store.query("decision", since=now - 2 * D) if store else ())
                   if e["payload"].get("category") == "brief" and e["payload"].get("reason") == "expired")
    state = "unreadable" if not readable else "missing" if not job else "enabled" if job.get("enabled") else "paused"
    return item("checkin_missed", "ok" if not late else "medium" if state in ("missing", "paused") else "low", len(late), 0,
                f"{len(late)} Briefings in 2 days were not answered by the check-in job or expired unsent; muse-daily-checkin {state}", late,
                "Resume or reinstall the muse-daily-checkin job and read its last runs, or turn briefing_live off (the Briefing then goes out from the Store alone)")


REMINDER_FIX = {  # by the most common reason a prepared reminder went out plain; the plain reminder always goes out
    "job_off": "Check the instruction and the job's permissions on the Dashboard (Background job permissions); resume or reinstall "
               "muse-daily-checkin. The plain reminder still goes out",
    "cap": "The daily prepare cap was reached; reminders still go out plain",
    "veiled": "A page mentioned in it is Sensitive or unreadable, so it is not prepared; the plain reminder goes out",
    "claim": "The model wrote a done-claim (that something was sent or done) in the prepared answer, so the plain reminder went out; "
             "reword the instruction so it only reads and summarizes",
    "circuit": "The cost breaker or token cap holds the check-in job (see circuit_breaker); prepared runs resume when it lifts",
}
REMINDER_FIX["facts"] = "The model's reworded text dropped or changed a time, date or amount of the plain text, so the plain one went out; nothing to fix unless it keeps happening (then the prepare prompt or model needs a look)"
REMINDER_FIX["not_started"] = "The check-in job had not started on it by the due time (a busy day queues prepared reminders, one per run); the plain reminder went out on time. Run muse-daily-checkin more often or reduce prepared reminders"
REMINDER_FIX["timeout"] = REMINDER_FIX["error"] = REMINDER_FIX["empty"] = REMINDER_FIX["job_off"]


def reminder_prep(store, job, now, readable=True):
    """Prepared reminders (kernel.commitments): a row that fell back 3 times in a row, or one waiting while the check-in job is
    missing or paused, is medium; fallbacks in the last day are low. The plain reminder always goes out."""
    rows = [e for e in store.query("commitment", state="open") if e["payload"].get("prepare")] if store else []
    state = "unreadable" if not readable else "missing" if not job else "enabled" if job.get("enabled") else "paused"
    failing = [e for e in rows if e["payload"].get("prep_fails", 0) >= 3]
    why = Counter(d["payload"]["reason"].split(":", 1)[1] for d in (store.query("decision", since=now - D) if store else ())
                  if d["payload"].get("reason", "").startswith("prep_fallback:"))
    bad = failing or rows and state in ("missing", "paused")
    whys = Counter((e["payload"].get("prep") or {}).get("why") for e in failing) or why
    dominant = "job_off" if state in ("missing", "paused") or not whys else whys.most_common(1)[0][0]
    return item("reminder_prep", "medium" if bad else "low" if why else "ok", len(failing) or sum(why.values()), 0,
                (f"{len(failing)} prepared reminders fell back 3 times in a row ({', '.join((e['id'] + ': ' + str((e['payload'].get('prep') or {}).get('why'))) for e in failing[:5])}); "
                 if failing else "") + f"{sum(why.values())} fell back to the plain reminder in 24h"
                + (f" ({', '.join(f'{w} {n}' for w, n in why.items())})" if why else "") + f"; muse-daily-checkin {state}",
                [e["id"] for e in failing] or [e["id"] for e in rows if state in ("missing", "paused")],
                REMINDER_FIX.get(dominant, REMINDER_FIX["job_off"]))


def edition_editor_stalled(store, job, now, readable=True):
    """Windows the edition editor did not answer in 3 days (they went out whole): the job is missing, paused or failing."""
    rows = [e["payload"] for e in store.query("edition", since=now - 3 * D)
            if e["payload"].get("evaluating_at") and not e["payload"].get("shadow")] if store else []
    late = [p for p in rows if p.get("fallback")]
    state = "unreadable" if not readable else "missing" if not job else "enabled" if job.get("enabled") else "paused"
    bad = late and (state in ("missing", "paused") or len(late) >= 3 and len(late) > 0.2 * len(rows))
    return item("edition_editor_stalled", "medium" if bad else "ok", len(late), 0,
                f"{len(late)} of {len(rows)} windows went out unedited in 3 days; muse-edition-editor {state}", (),
                "Resume or reinstall the muse-edition-editor job, read its last runs, or set the edition_editor preference to off")


def _epoch(stamp):
    from datetime import datetime
    return datetime.fromisoformat(stamp).timestamp()
