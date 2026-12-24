"""Health: an independent, read-only check of one profile (design 2.8).

Runs as a cron pre-run gate (`health_entry.py`, every 30 minutes). It opens Store v2 read-only, runs the
HostAdapter probes and the invariants, and writes `<home>/muse/health.json`. Alert exits, none of them
through the Muse Notifier:
  1. main-session injection: `injection(home)` returns one line while any high health item is open;
  2. Dashboard: `load(home)` behind the plugin's `/health` route;
  3. cron gate: `run()` returns evidence only when the alert set changes; an agent phrases it for the user;
  4. optional `health_deliver` setting: a second route on the health job for the same phrased message.
Who takes over: an item still open a day later is picked up from health.json by the kernel as one notice for the main
session (`notifier.health_followup`), and the weekly digest lists every open item. Health itself still writes only this file.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from . import invariants as inv

SCHEMA = 1
INTERVAL = 30 * 60
STALE = 4 * INTERVAL
ALERT = ("medium", "high")


def path(home):
    return Path(home) / "muse" / "health.json"


def load(home):
    """The last health.json, or None when Health has not run in this profile."""
    try:
        return json.loads(path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def summary(home):
    """health.json without its passing checks: level, time and `items` (what is wrong and its fix)."""
    report = load(home)
    if not report:
        return None
    return {"level": report.get("level"), "generated_at": report.get("generated_at"),
            "items": [{f: x.get(f) for f in ("id", "level", "detail", "fix", "first_seen")}
                      for x in report.get("invariants", []) if x.get("level") != "ok"]}


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def check(adapter, now=None):
    """All health items for one profile; never writes the Store and never raises on host errors."""
    from ..kernel.store import Store
    now = time.time() if now is None else now
    items, store = [], None
    db = adapter.home / "muse" / "state-v2.db"
    try:
        if not db.is_file():
            raise FileNotFoundError(db)
        store = Store(db, readonly=True)
        store.meta("migration")  # opens the file once so an unreadable db fails here
        items.append(inv.item("store", "ok", "readable", "readable", str(db)))
    except Exception as exc:
        store = None
        items.append(inv.item("store", "high", "unreadable", "readable", f"{type(exc).__name__}: {exc}",
                                    fix="Run the v2 migration, or restore muse/state-v2.db from backup"))
    captured = None
    if store:
        for checker in inv.STORE_CHECKS:
            try:
                if checker is inv.sources:
                    disabled_path = adapter.home / "muse" / "disabled-sources.txt"
                    try:
                        disabled = {line.strip() for line in disabled_path.read_text(encoding="utf-8").splitlines()}
                    except FileNotFoundError:
                        disabled = set()
                    found = checker(store, now, disabled)
                else:
                    found = checker(store, now)
            except Exception as exc:  # one broken invariant must not hide the others
                found = inv.item(checker.__name__, "medium", "error", "computable", f"{type(exc).__name__}: {exc}")
            items += found if isinstance(found, list) else [found]
        captured = {s["payload"].get("source") for s in store.query("signal", since=now - inv.D)} - {None}
    items += inv.probes(adapter.probe(captured_sources=captured, now=now))
    owned = adapter.cron.jobs()
    items += inv.deliveries(store, adapter.cron.executions(now - inv.D), owned, now)
    items += inv.tools(adapter.sessions.tool_results(now - inv.D))
    items += inv.jobs(owned, now)
    items.append(inv.deliver_stalled(store, adapter.cron.job("deliver"), now, readable=bool(owned)))  # Health's own job is owned
    items.append(inv.recheck_stalled(store, adapter.cron.job("deliver-recheck"), now, readable=bool(owned)))
    items.append(inv.checkin_missed(store, adapter.cron.job("daily-checkin"), now, readable=bool(owned)))
    items.append(inv.reminder_prep(store, adapter.cron.job("daily-checkin"), now, readable=bool(owned)))
    items.append(inv.edition_editor_stalled(store, adapter.cron.job("edition-editor"), now, readable=bool(owned)))
    items.append(inv.main_session(store, adapter.sessions.main_sessions(now - inv.MAIN_WINDOW), now))
    items.append(inv.rules_file(adapter.home))
    items.append(inv.fence_commands(adapter.home))
    items.append(inv.fence_off(adapter.home))
    items.append(inv.checks_stale(adapter.home, store, now))
    items.append(inv.preferences_file(adapter.home))
    items.append(inv.dashboard_exposed(adapter.config.webapp()))
    items.append(inv.people_pages(adapter.home))
    items.append(inv.memory(adapter.memory.stores()))
    items.append(inv.plugin_load(adapter.load_failed()))
    items.append(inv.host_faults(list(adapter.faults)))
    return items


def fingerprint(items):
    return hashlib.sha256(json.dumps(sorted((f["id"], f["level"]) for f in items if f["level"] in ALERT))
                          .encode()).hexdigest()[:16]


def message(report):
    alerts = [f for f in report["invariants"] if f["level"] in ALERT]
    if not alerts:
        return f"Muse health ({report['profile']}) recovered: no medium or high health items."
    lines = [f"Muse health ({report['profile']}): {report['level']}"]
    lines += [f"- {f['level']} {f['id']}: {f['detail'][:240]}" + (f" Fix: {f['fix'][:200]}" if f["fix"] else "")
              for f in sorted(alerts, key=lambda f: -inv.LEVELS.index(f["level"]))]
    return "\n".join(lines)


def write(home, report):
    target = path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".health.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, target)


def followup_state(adapter, old, now):
    """Reconcile the exact wording run before starting another follow-up."""
    at, pending = old.get("followup_at", 0), old.get("followup_pending")
    if not pending:
        return at, None
    run = (adapter.cron.outcome(pending["job_id"], pending["execution_id"])
           if pending.get("job_id") and pending.get("execution_id") else None)
    outcome = (run or {}).get("delivery_outcome")
    if outcome in ("failed", "not_configured") or (run and run["status"] == "failed"):
        return at, None
    if run and run["status"] == "completed" and outcome == "delivered":
        return pending["at"], None
    if now - pending["at"] >= 86400:
        return pending["at"], None  # unknown outcome: retain the normal daily reminder cadence
    return at, pending


def run(home=None, *, now=None, adapter=None, cron_run=False):
    """One health pass: write health.json and record followup_at/followup_pending; return evidence when alerts
    changed or an aged follow-up is due (empty otherwise)."""
    from ..host import HostAdapter
    adapter = adapter or HostAdapter(home)
    now = time.time() if now is None else now
    old = load(adapter.home) or {}
    first = {f["id"]: f.get("first_seen") for f in old.get("invariants", []) if f["level"] != "ok"}
    items = check(adapter, now)
    for f in items:
        f["first_seen"] = (first.get(f["id"]) or iso(now)) if f["level"] != "ok" else None
    report = {"schema": SCHEMA, "profile": adapter.home.name, "generated_at": iso(now), "generated_ts": now,
              "level": inv.worst(*(f["level"] for f in items)), "alert_fingerprint": fingerprint(items),
              "invariants": items, "faults": list(adapter.faults)}
    changed = report["alert_fingerprint"] != old.get("alert_fingerprint", fingerprint([]))
    followup_at, pending = followup_state(adapter, old, now)
    overdue = any(f["level"] in ALERT and datetime.fromisoformat(f["first_seen"]).timestamp() <= now - 86400 for f in items)
    followup = cron_run and overdue and not pending and now - followup_at >= 86400
    if followup:
        job = adapter.cron.job("health")
        run = adapter.cron.script_execution(job["id"]) if job else None
        pending = {"job_id": job["id"], "execution_id": run["execution_id"], "at": now} if (
            run and run["status"] in ("claimed", "running")) else {"job_id": "", "execution_id": "", "at": now}
    report["followup_at"] = followup_at
    if pending:
        report["followup_pending"] = pending
    text = message(report) if changed or followup else ""
    write(adapter.home, report)
    return text


def injection(home, now=None):
    """One main-session line while a high health item is open or Health itself stopped; None otherwise."""
    report, now = load(home), time.time() if now is None else now
    if not report:
        return None
    if now - report.get("generated_ts", 0) > STALE:
        return f"[Muse health] The health check has not run since {report.get('generated_at')}; Muse may be failing silently."
    high = [f for f in report.get("invariants", []) if f["level"] == "high"]
    if not high:
        return None
    return "[Muse health] high: " + "; ".join(f"{f['id']} ({f['detail'][:120]})" for f in high) + \
        ". Tell the user once if relevant; details in muse/health.json."


def ensure_cron(adapter, deliver):
    """Create or refresh the health wording job on `deliver` (the profile's main route), plus the optional
    `health_deliver` backup route."""
    root = Path(__file__).resolve().parents[2]
    entry = root / "health_entry.py"
    prompt = (root / "prompts" / "jobs" / "health.md").read_text(encoding="utf-8")
    job = adapter.cron.ensure("health", schedule="every 30m", entry=entry, deliver=deliver,
                              prompt=prompt, skills=["hermes-muse:companion"], no_agent=False)
    if job and job.get("no_agent"):
        migrated = adapter.cron.enable_health_agent(job["id"])
        job = migrated or job
    backup = adapter.config.get().get("health_deliver")
    if job and backup and adapter.cron.add_route(job["id"], str(backup)):
        return adapter.cron.jobs().get(job["id"])
    return job
