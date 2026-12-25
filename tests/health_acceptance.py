"""WP3 Health acceptance and contract check on synthetic temporary homes (design 2.8, 7.3 A3/A4/A7–A10).

Reproduces the audited failures on a native Hermes + Store v2 home, re-checks a migrated 0.3.16 store,
and verifies health.json, the four alert exits, read-only Store access and the agent wake gate.
Run with a Hermes interpreter: PYTHONPATH=/path/to/hermes-agent python tests/health_acceptance.py
"""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "tests"))
H, D = 3600, 86400
FAILED = []


def check(name, ok, detail):
    print(f"{name} {'PASS' if ok else 'FAIL'} {json.dumps(detail, ensure_ascii=False, sort_keys=True)}")
    if not ok:
        FAILED.append(name)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seed_store(home, now, host):
    """Store v2 holding today's failure patterns (synthetic ids only). Fields Health reads come from the kernel
    writers; raw creates only reproduce states the kernel prevents (oneshot captured, duplicate sends, stuck rows)."""
    from hermes_muse.kernel import Kernel, commitments, goals, notifier, packets, review, sources
    from hermes_muse.kernel.store import Store
    s = Store.for_home(home, clock=lambda: now)
    k = Kernel(home, adapter=host, store=s, clock=lambda: now)
    s.create("signal", "chat:long", {"source": "cli"}, now=now - 80 * H)          # watermark stuck, tick not run
    s.create("signal", "once:1", {"source": "oneshot"}, now=now - H)               # E16 oneshot captured
    for i in range(2):  # urgent sent twice by v2, before the local day of the draft below (not its urgent_per_day)
        s.create("notice", "src:msgaaa", {"priority": "urgent", "strong_key": True,
                 "delivery_key": notifier.delivery_key("src:msgaaa", i)}, state="sent", now=now - (3 - i) * D, dedupe=False)
    for i in range(2):                                                             # migrated 0.3.x history: not counted
        s.create("notice", "src:msgold", {"priority": "urgent", "strong_key": True, "v1_id": f"old{i}"}, state="sent",
                 now=now - (2 - i) * D, dedupe=False)
    notifier.draft(k, text="Thread bbb", priority="urgent", upstream_id="thr-bbb", now=now - 10 * H)  # eligible, unsent
    s.create("notice", "src:ccc", {"delivery_key": notifier.delivery_key("src:ccc")}, state="unknown",
             now=now - 3 * H)                                                      # a v2 send went unknown
    s.create("notice", "src:oldq", {"v1_id": "oldq"}, state="unknown", now=now - 3 * H)  # migrated 0.3.x: not counted
    s.create("goal", "stale-goal", {}, deadline=now - 12 * D, now=now - 20 * D)  # next_check 12 days old
    goals.create(k, title="Learn piano", criteria="Play one piece", by="user", session_id="chat", now=now - 20 * D)
    goals.fade(k, now - 8 * D)                                                     # dormant: asked 8 days ago
    ask = next(n for n in s.query("notice") if n["payload"].get("topic") == notifier.FADE_TOPIC)
    at = ask["payload"]["next_eligible"]
    delivered = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-fade", at)
    notifier.apply(k, next(n for n in delivered if n["id"] == ask["id"]), {"status": "sent"}, at)
    goals.fade(k, at + 1)                                                          # delivered: fade_at 5 days ago
    s.create("run", "exec-stuck", {}, now=now - 3 * H)
    s.create("run", "exec-ok", {}, state="ok", now=now - 2 * H)
    s.create("run", "exec-bad", {}, state="degraded", now=now - H)
    patrol = k.build_packet("patrol", now - 6 * H)
    packets.close(k, patrol["id"], "ok", now - 6 * H)                              # real expired packet, sized by build
    s.create("packet", "intake:legacy", {}, state="expired", now=now - 7 * H)       # old packet without size
    s.create("packet", "intake:2", {}, state="submitted", now=now - 5 * H)
    for _ in range(3):
        sources.record(s, "calendar:home", error="timeout", now=now - H)           # 3 in a row: Health
    sources.record(s, "mail:work", error="timeout", now=now - H)                   # 1: not yet
    review.record(k, "review:chat:8", "agent_gap", "claimed sent without a send", now - H, rules=["claim_without_write"])
    s.create("finding", "review:chat:9", {}, now=now - H)                          # migrated 0.3.x finding, no evidence
    commitments.add(k, "seed:commit-dated", kind="reminder", what="Synthetic dated commitment",
                    quote="synthetic quote", due_at=now + D, now=now - H)          # deadline due+7d
    commitments.add(k, "seed:commit-undated", kind="commitment", what="Synthetic undated commitment", now=now - H)
    return s


def main():
    from native_host_contract import finish, seed_state
    from hermes_muse import health
    from hermes_muse.health import invariants
    from hermes_muse.host import HostAdapter, profile_scope
    from hermes_muse.kernel.store import Store

    from contextlib import ExitStack, closing

    with tempfile.TemporaryDirectory(prefix="muse-health-") as temporary, ExitStack() as cleanup:
        base = Path(temporary).resolve()
        home = base / "profile"
        (home / "workspace").mkdir(parents=True)
        (home / "config.yaml").write_text("timezone: UTC\nplugins:\n  enabled: [hermes-muse]\n  entries:\n"
                                          "    hermes-muse:\n      settings: {health_deliver: telegram}\n")
        # Newer runtimes skip the fixture's plugin config when user config is ignored, so do not set it here.
        os.environ.pop("HERMES_IGNORE_USER_CONFIG", None)
        os.environ.update(HERMES_HOME=str(home))
        gone = base / "gone"
        gone.mkdir()
        cleanup.callback(os.chdir, os.getcwd())
        os.chdir(gone)
        if os.name != "nt":
            gone.rmdir()  # Health must never need the process cwd
        # Windows keeps an unrelated cwd: ntpath.realpath requires getcwd even for absolute paths.

        # -- today's failures on the current Hermes ------------------------------------------------
        host = HostAdapter(home)
        entry = base / "entry.py"
        entry.write_text("print('')\n")
        job = host.cron.ensure("patrol", schedule="every 30m", entry=entry, prompt="Patrol.", deliver="bot-chat")
        seed_state(home, job["id"])  # Bot Chat cwd=/workspace, local-* cron session, oneshot, unknown 'local' source
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            for tool, content in (("muse_job", '{"ok": true}'), ("muse_job", '{"error": "missing request_id"}'),
                                  ("muse_manage", "x" * 25000), ("muse_job", "token sk-" + "a1b2c3d4" * 3),
                                  ("muse_job", '{"success": true}'), ("terminal", "y" * 25000 + " token=abc123def456")):
                db.execute("INSERT INTO messages (session_id, role, content, timestamp, tool_name) "
                           "VALUES ('local-run','tool',?,?,?)", (content, time.time(), tool))
        with profile_scope(home):
            execution_id = finish(job["id"], "failed")
            from cron.jobs import update_job
            update_job(job["id"], {"last_delivery_error": "bot_relay.deliver refused: invalid_params field=cwd"})
        execution = host.cron.outcome(job["id"], execution_id)
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            db.execute("UPDATE sessions SET started_at=? WHERE id='local-run'", (execution["start"],))
        now = time.time()
        store = seed_store(home, now, host)
        db_file = store.path
        before = digest(db_file)

        def failing_item():
            return next(f for f in health.check(host, now) if f["id"] == "sources_failing")
        disabled_path = home / "muse" / "disabled-sources.txt"
        item = failing_item()
        check("sources_failing reports calendar:home when no disabled-sources.txt exists",
              item["level"] == "medium" and item["value"] == 1, {"level": item["level"], "value": item["value"]})
        try:
            disabled_path.write_text("calendar:home\n", encoding="utf-8")
            item = failing_item()
            check("disabled-sources.txt excludes a listed source from sources_failing",
                  item["level"] == "ok" and item["value"] == 0, {"level": item["level"], "value": item["value"]})
            disabled_path.unlink()
            item = failing_item()
            check("removing disabled-sources.txt restores sources_failing",
                  item["level"] == "medium" and item["value"] == 1, {"level": item["level"], "value": item["value"]})
            disabled_path.write_text("\n  calendar:home  \n\n   \n", encoding="utf-8")
            item = failing_item()
            check("disabled-sources.txt ignores blank lines and surrounding whitespace",
                  item["level"] == "ok" and item["value"] == 0, {"level": item["level"], "value": item["value"]})
        finally:
            disabled_path.unlink(missing_ok=True)

        text = health.run(home, now=now)
        report = health.load(home)
        levels = {f["id"]: f["level"] for f in report["invariants"]}
        expected = {
            "store": "ok", "deadlines": "ok", "tick_stalled": "high", "signal_watermark": "high", "signal_parked": "ok",
            "packet_expiry": "medium", "packets_idle": "high", "notice_duplicates": "high", "notice_hanging": "medium",
            "notice_unknown": "ok", "runs_ok": "medium", "runs_unclosed": "low", "goals_missed": "high",
            "goal_fade": "medium", "sources_failing": "medium", "source_coverage": "ok", "review_findings": "low", "drain_stopped": "ok",
            "interests_unchecked": "ok", "memory_capacity": "ok", "assignments": "ok", "detectors": "ok", "push_dropped": "ok", "fence": "ok", "retention": "ok", "fence_commands": "ok", "fence_off": "ok", "checks_stale": "ok", "preferences": "ok", "dashboard_exposed": "ok", "capture_skipped": "ok", "main_session": "ok", "rules": "ok", "people_pages": "ok",
            "probe.symbols": "ok", "probe.cron_sessions": "ok", "probe.delivery_semantics": "medium",
            "probe.delivery_target": "high", "probe.signal_purity": "high", "probe.config_location": "ok",
            "probe.home": "ok", "probe.tool_fence": "ok", "delivery": "high", "executions": "ok", "tool_errors": "medium",
            "model_input": "medium", "jobs_late": "ok", "jobs_paused": "ok", "deliver_stalled": "high", "recheck_stalled": "ok", "native_delivery": "ok", "edition_editor_stalled": "ok", "checkin_missed": "ok", "reminder_prep": "ok", "plugin_load": "ok", "circuit_breaker": "ok", "token_cap": "ok", "shadow_forgotten": "ok",
            "host_faults": "ok"}
        by = {f["id"]: f for f in report["invariants"]}
        check("H1 delivery failure is high within one run", levels["delivery"] == "high"
              and "invalid_params field=cwd" in by["delivery"]["detail"],
              {"delivery": levels["delivery"]})
        check("H1b model_input counts only Muse's own tool results (another tool's large or token-like output is not a Muse read)",
              "oversized (>20k) 1, credential patterns 1" in by["model_input"]["detail"], by["model_input"]["detail"])
        size = next(p["payload"]["size"] for p in store.query("packet", state="expired") if p["payload"].get("size") is not None)
        check("packet_expiry detail lists known expired packet sizes and tolerates old packets without size",
              f"expired sizes [{size}]" in by["packet_expiry"]["detail"] and by["packet_expiry"]["level"] == "medium",
              by["packet_expiry"]["detail"])
        check("only v2 deliveries count: migrated 0.3.x duplicate sends and unknowns are not reported",
              by["notice_duplicates"]["value"] == 1 and "1 failed/unknown notices" in by["delivery"]["detail"],
              {k: [by[k]["value"], by[k]["detail"]] for k in ("notice_duplicates", "delivery")})
        check("A4 probe->level mapping (missing=high, degraded=medium)",
              all(levels[k] == expected[k] for k in expected if k.startswith("probe.")),
              {k: levels[k] for k in levels if k.startswith("probe.")})
        check("kernel-written fields: fade_at from goals.fade, fail_streak/health from sources.record (3 in a row only), "
              "evidence from review.record (only the migrated finding is bare)",
              by["goal_fade"]["value"] == 1 and by["goal_fade"]["evidence"][0].startswith("goal:g")
              and by["sources_failing"]["value"] == 1
              and "1 open without evidence" in by["review_findings"]["detail"],
              {k: [by[k]["value"], by[k]["evidence"], by[k]["detail"]] for k in ("goal_fade", "sources_failing", "review_findings")})
        purity = by["probe.signal_purity"]["detail"]
        check("signal_purity gets 24h captured sources from Store; unknown 'local' reported unclassified",
              "['oneshot']" in purity and "'local'" in purity, {"detail": purity})
        check("A7/A8/A9/A10 and kernel watchdogs reproduce today's issues", levels == expected,
              {k: [levels.get(k), v] for k, v in expected.items() if levels.get(k) != v} or {"invariants": len(levels)})
        shape = set(report) >= {"schema", "profile", "generated_at", "generated_ts", "level", "alert_fingerprint",
                                "invariants", "faults"} and all(
            set(f) == {"id", "level", "value", "threshold", "detail", "evidence", "fix", "first_seen"}
            and (f["level"] == "ok") == (f["first_seen"] is None) for f in report["invariants"])
        check("health.json schema", shape and report["level"] == "high", {"keys": sorted(report), "level": report["level"]})
        check("Store opened read-only (state-v2.db bytes unchanged)", digest(db_file) == before, {})
        check("stdout exit: alert text on first change", text.startswith("Muse health (profile): high") and "delivery" in text,
              {"first_line": text.splitlines()[0]})
        stamp = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
        ran = {"enabled": True, "last_run_at": stamp(now - 600), "next_run_at": stamp(now)}  # a 10-minute period
        stalled = {name: invariants.deliver_stalled(store, job, now, readable)["level"] for name, job, readable in (
            ("ran", ran, True), ("four_hourly", {**ran, "last_run_at": stamp(now - 4 * H)}, True),
            ("never_ran", {"enabled": True, "next_run_at": stamp(now)}, True), ("paused", {**ran, "enabled": False}, True),
            ("unreadable", None, False))}
        check("deliver_stalled: a notice due for 10h is high with no muse-deliver job or past 3 of its periods (next_run_at - "
              "last_run_at); ok within them, before its first run or when host jobs are unreadable; low while paused",
              "missing" in by["deliver_stalled"]["detail"] and by["deliver_stalled"]["value"] == 1
              and stalled == {"ran": "high", "four_hourly": "ok", "never_ran": "ok", "paused": "low", "unreadable": "ok"},
              {"detail": by["deliver_stalled"]["detail"], "levels": stalled})

        # K1: a stale code-topic commitment reminder is due even when its evidence is older than a day
        from hermes_muse.kernel import Kernel, commitments, dates, notifier
        from hermes_muse.kernel.store import keys as stale_keys
        stale_home = base / "k1-stale"
        (stale_home / "muse").mkdir(parents=True)
        (stale_home / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        (stale_home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            '<!-- hermes-muse {"start_hour": 0, "end_hour": 24, "blocked_topics": []} -->\n# Preferences\n',
            encoding="utf-8")
        sstore = Store.for_home(stale_home, clock=lambda: now)
        sk = Kernel(stale_home, store=sstore, adapter=HostAdapter(stale_home), clock=lambda: now)
        when = now - 20 * H
        commitments.add(sk, "seed:stale-reminder", kind="reminder", what="Stale synthetic reminder",
                        due_at=when, now=when - H)
        commitments.due(sk, when)
        stale_level = invariants.deliver_stalled(sstore, ran, now, True)
        check("deliver_stalled: a stale muse-commitment reminder counts as due despite old verified_at",
              stale_level["level"] == "high" and stale_level["value"] == 1
              and any(e.startswith("notice:") for e in stale_level["evidence"]),
              {"level": stale_level["level"], "detail": stale_level["detail"], "evidence": stale_level["evidence"]})

        # K3: a stale muse-dates annual-date lead is also a code topic due; untimed rows do not violate A3
        occ_day = datetime.fromtimestamp(when, sk.tz())
        annual = dates.add(sk, "seed:stale-birthday", label="Stale synthetic birthday",
                           month=occ_day.month, day=occ_day.day, kind="birthday", now=when - H)
        drafts = dates.due(sk, when)
        stale_dates = invariants.deliver_stalled(sstore, ran, now, True)
        check("deliver_stalled: a stale muse-dates lead notice counts as due despite old verified_at",
              drafts == 1 and stale_dates["level"] == "high" and stale_dates["value"] == 2
              and any(e.startswith("notice:") for e in stale_dates["evidence"]),
              {"drafts": drafts, "level": stale_dates["level"], "value": stale_dates["value"],
               "detail": stale_dates["detail"], "evidence": stale_dates["evidence"]})

        # K4: a stale muse-brief daily brief is also a code topic due even with old verified_at
        brief_day = datetime.fromtimestamp(when, sk.tz()).date().isoformat()
        stale_brief_notice = notifier.draft(sk, text="Daily brief — synthetic", priority="ordinary", title="Daily brief",
                                            topic=notifier.BRIEF_TOPIC, kind="tell",
                                            notice_key=stale_keys.brief_notice_key(brief_day), now=when)
        stale_brief = invariants.deliver_stalled(sstore, ran, now, True)
        check("deliver_stalled: a stale muse-brief daily brief counts as due despite old verified_at",
              stale_brief_notice["state"] == "scheduled" and stale_brief["level"] == "high"
              and stale_brief["value"] == 3 and any(e.startswith("notice:") for e in stale_brief["evidence"]),
              {"state": stale_brief_notice["state"], "level": stale_brief["level"], "value": stale_brief["value"],
               "detail": stale_brief["detail"], "evidence": stale_brief["evidence"]})

        # K9/T29: the two new code topics count as due despite old verified_at and map to code categories
        stale_sug_notice = notifier.draft(sk, text="You mentioned synthetic commitment; reply yes or no.",
                                          priority="ordinary", title="Synthetic suggestion",
                                          topic=notifier.COMMITMENT_SUGGESTION_TOPIC, kind="tell",
                                          notice_key=stale_keys.suggestion_notice_key("suggestion:synthetic-sug-1"), now=when)
        stale_sug = invariants.deliver_stalled(sstore, ran, now, True)
        check("deliver_stalled: a stale muse-commitment-suggestion notice counts as due despite old verified_at",
              stale_sug_notice["state"] == "scheduled" and stale_sug["level"] == "high"
              and stale_sug["value"] == 4
              and any(e.startswith("notice:") for e in stale_sug["evidence"])
              and stale_sug_notice["id"] in stale_sug["evidence"],
              {"state": stale_sug_notice["state"], "level": stale_sug["level"], "value": stale_sug["value"],
               "detail": stale_sug["detail"], "evidence": stale_sug["evidence"]})
        stale_research_notice = notifier.draft(sk, text="You mentioned Synthetic project; reply yes or no.",
                                               priority="ordinary", title="Synthetic project",
                                               topic=notifier.RESEARCH_TOPIC, kind="tell",
                                               notice_key=stale_keys.suggestion_notice_key("suggestion:synthetic-proj-1"), now=when)
        stale_research = invariants.deliver_stalled(sstore, ran, now, True)
        check("deliver_stalled: a stale muse-research notice counts as due; both new topics are code topics with categories",
              stale_research_notice["state"] == "scheduled" and stale_research["level"] == "high"
              and stale_research["value"] == 5
              and stale_research_notice["id"] in stale_research["evidence"]
              and stale_sug_notice["id"] in stale_research["evidence"]
              and notifier.COMMITMENT_SUGGESTION_TOPIC in notifier.CODE_TOPICS
              and notifier.RESEARCH_TOPIC in notifier.CODE_TOPICS
              and notifier.TOPIC_CATEGORIES.get(notifier.COMMITMENT_SUGGESTION_TOPIC) == "commitment_suggestion"
              and notifier.TOPIC_CATEGORIES.get(notifier.RESEARCH_TOPIC) == "research"
              and notifier.category({"topic": notifier.COMMITMENT_SUGGESTION_TOPIC}) == "commitment_suggestion"
              and notifier.category({"topic": notifier.RESEARCH_TOPIC}) == "research",
              {"state": stale_research_notice["state"], "level": stale_research["level"], "value": stale_research["value"],
               "detail": stale_research["detail"], "evidence": stale_research["evidence"]})
        # 1.0.3: a stuck muse-subscriptions reminder counts as due despite old verified_at
        before_subs = invariants.deliver_stalled(sstore, ran, now, True)["value"]
        subs_notice = notifier.draft(sk, text="Netflix renews tomorrow.", priority="ordinary", title="Renewal",
                                     topic=notifier.SUBSCRIPTIONS_TOPIC, kind="tell",
                                     notice_key=stale_keys.subscription_notice_key("subscription:synthetic", "2026-11-15", 1), now=when)
        stale_subs = invariants.deliver_stalled(sstore, ran, now, True)
        check("deliver_stalled: a stale muse-subscriptions reminder counts as due; the topic is a code topic with its own category",
              subs_notice["state"] == "scheduled" and stale_subs["value"] == before_subs + 1 and stale_subs["level"] == "high"
              and notifier.SUBSCRIPTIONS_TOPIC in notifier.CODE_TOPICS and notifier.TOPIC_CATEGORIES[notifier.SUBSCRIPTIONS_TOPIC] == "subscription",
              {"before": before_subs, "after": stale_subs["value"]})

        from hermes_muse.kernel import packets as drain_packets
        drain_jobs = tuple(job for job, spec in drain_packets.JOBS.items() if spec.get("drain"))
        check("drain jobs: invariants.DRAINS matches the drain entries of packets.JOBS in order and includes research",
              invariants.DRAINS == drain_jobs == ("intake", "nightly", "feed", "research"),
              {"drains": invariants.DRAINS, "packets": drain_jobs})

        deadline_items = invariants.deadlines(sstore, now)
        annual_live = sstore.get(annual["id"])
        check("annual_date is untimed (deadline None) and deadlines invariant ignores it with zero missing deadlines",
              annual_live["state"] == "active" and annual_live["deadline"] is None
              and deadline_items[0]["id"] == "deadlines" and deadline_items[0]["value"] == 0
              and deadline_items[0]["level"] == "ok",
              {"deadline": annual_live["deadline"], "deadlines": deadline_items[0]})

        again = health.run(home, now=now + 60)
        report2 = health.load(home)
        first = {f["id"]: f["first_seen"] for f in report["invariants"]}
        check("stdout exit silent when nothing changed; first_seen kept",
              again == "" and all(f["first_seen"] == first[f["id"]] for f in report2["invariants"]),
              {"stdout": again})
        line = health.injection(home, now=now + 60)
        check("injection exit: one line naming high findings", bool(line) and "\n" not in line and "delivery" in line,
              {"line": (line or "")[:120]})
        stale = health.injection(home, now=now + 3 * H)
        check("injection exit: stale health.json is itself an alert", "has not run since" in (stale or ""), {"line": stale})

        import importlib.util
        spec = importlib.util.spec_from_file_location("muse_dashboard_api", PROJECT / "dashboard" / "plugin_api.py")
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        api.home = lambda selected_profile=None: home  # skip the host install lookup
        served = api.health()
        check("dashboard exit: /health serves health.json", served == health.load(home)
              and any(r.path.endswith("/health") for r in api.router.routes), {"level": served.get("level")})

        # Health must wake a wording agent, including an upgrade from the old raw-output job.
        legacy = host.cron.ensure("health", schedule="every 30m", entry=PROJECT / "health_entry.py",
                                  deliver="bot-chat", no_agent=True)
        from cron.jobs import pause_job, update_job
        from hermes_muse.host import profile_scope
        with profile_scope(home):
            update_job(legacy["id"], {"model": "custom-model", "provider": "custom-provider", "reasoning": {"effort": "low"}})
            pause_job(legacy["id"], reason="user pause")
        legacy = host.cron.job("health")
        cron_job = health.ensure_cron(host, "bot-chat")
        check("health refresh removes raw-output mode and loads companion wording",
              cron_job["id"] == legacy["id"] and not cron_job["no_agent"]
              and "hermes-muse:companion" in cron_job["skills"]
              and cron_job["prompt"] == (PROJECT / "prompts" / "jobs" / "health.md").read_text(encoding="utf-8"),
              cron_job["id"])
        check("health migration preserves job settings",
              all(cron_job.get(field) == legacy.get(field) for field in
                  ("id", "schedule", "enabled", "model", "provider", "reasoning"))
              and legacy.get("deliver") == "bot-chat" and cron_job.get("deliver") == "bot-chat,telegram",
              {field: [legacy.get(field), cron_job.get(field)] for field in
               ("id", "schedule", "deliver", "enabled", "model", "provider", "reasoning")})
        launcher = home / "scripts" / "hermes-muse" / "hermes-muse-health.py"
        ran = subprocess.run([sys.executable, str(launcher)], cwd=base, capture_output=True, text=True,
                             env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)})
        report3 = health.load(home)
        check("health entry runs the check and rewrites health.json",
              not cron_job["no_agent"] and cron_job["schedule_display"] == "every 30m" and ran.returncode == 0
              and report3["generated_ts"] > now + 60 - 120 and report3["generated_ts"] != report2["generated_ts"],
              {"rc": ran.returncode, "stderr": ran.stderr[-300:]})
        unchanged = subprocess.run([sys.executable, str(launcher)], cwd=base, capture_output=True, text=True,
                                   env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)})
        check("unchanged health explicitly suppresses agent wake (empty stdout would wake it)",
              unchanged.returncode == 0 and json.loads(unchanged.stdout)["wakeAgent"] is False, unchanged.stdout)
        again = health.ensure_cron(host, "bot-chat")
        check("backup exit: health_deliver is a second route of the health job (Hermes delivers its stdout to both); "
              "no job per alert", cron_job["deliver"] == again["deliver"] == "bot-chat,telegram"
              and not [j for j in host.cron.jobs().values() if "-deliver-" in j["script"]],
              {"deliver": [cron_job["deliver"], again["deliver"]]})

        keep = base / "keep-id"
        keep.mkdir()
        (keep / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        kadapter = HostAdapter(keep)
        klegacy = kadapter.cron.ensure("health", schedule="every 30m", entry=PROJECT / "health_entry.py",
                                       deliver="bot-chat", no_agent=True)
        original_enable = kadapter.cron.enable_health_agent
        kadapter.cron.enable_health_agent = lambda job_id: None
        try:
            kept_job = health.ensure_cron(kadapter, "bot-chat")
        finally:
            kadapter.cron.enable_health_agent = original_enable
        check("T19 failed health migration keeps the existing job and its route",
              kept_job and kept_job["id"] == klegacy["id"] and kept_job["deliver"] == "bot-chat",
              {"legacy": klegacy["id"], "kept": kept_job and kept_job["id"]})

        from cron.executions import create_execution, finish_execution, mark_execution_running
        from cron.jobs import create_job
        guard = base / "guard"
        guard.mkdir()
        (guard / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        g = HostAdapter(guard)
        gh = g.cron.ensure("health", schedule="every 30m", entry=PROJECT / "health_entry.py",
                           deliver="bot-chat", no_agent=True)
        gd = g.cron.ensure("deliver", schedule="*/10 * * * *", entry=PROJECT / "cron_entry.py",
                           deliver="bot-chat", no_agent=True)
        with profile_scope(guard):
            other = create_job(prompt="User", schedule="every 1h", name="user-job")
            run = create_execution(gh["id"], source="tick")
            mark_execution_running(run["id"])
        wrong = g.cron.enable_health_agent(gd["id"])
        foreign = g.cron.enable_health_agent(other["id"])
        child_code = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
                      "from hermes_muse.host import HostAdapter; a = HostAdapter(sys.argv[2]); "
                      "print(json.dumps(a.cron.script_execution(sys.argv[3])))")
        child_env = {**os.environ, "HERMES_HOME": str(guard),
                     "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}

        def child_exec():
            done = subprocess.run([sys.executable, "-c", child_code, str(PROJECT), str(guard), gh["id"]],
                                  capture_output=True, text=True, env=child_env, cwd=str(guard))
            return json.loads(done.stdout) if done.returncode == 0 else done.stderr[-200:]

        sole = child_exec()
        with profile_scope(guard):
            run2 = create_execution(gh["id"], source="tick")
            mark_execution_running(run2["id"])
        ambiguous = child_exec()
        with profile_scope(guard):
            finish_execution(run2["id"], success=True)
        restored = child_exec()
        migrated = g.cron.enable_health_agent(gh["id"])
        check("T19 enable_health_agent migrates only the owned health job and refuses other jobs",
              wrong is None and foreign is None and g.cron.job("deliver").get("no_agent")
              and not [j for j in g.cron.jobs().values() if j["id"] == other["id"]]
              and bool(migrated) and migrated["id"] == gh["id"] and not migrated.get("no_agent"),
              {"wrong": wrong, "foreign": foreign, "deliver_no_agent": g.cron.job("deliver").get("no_agent")})
        check("T19 script_execution matches only the parent process's sole running execution; ambiguity is None",
              isinstance(sole, dict) and sole.get("execution_id") == run["id"]
              and ambiguous is None and isinstance(restored, dict) and restored.get("execution_id") == run["id"],
              {"sole": sole and sole.get("execution_id"), "ambiguous": ambiguous,
               "restored": restored and restored.get("execution_id")})

        # -- a healthy profile is silent; recovery is announced --------------------------------------
        clean = base / "clean"
        (clean / "muse").mkdir(parents=True)
        (clean / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        Store.for_home(clean)
        quiet = health.run(clean)
        check("healthy profile: level ok and silent", quiet == "" and health.load(clean)["level"] == "ok",
              {f["id"]: f["level"] for f in health.load(clean)["invariants"] if f["level"] != "ok"})
        cs = Store.for_home(clean)
        sig = cs.create("signal", "chat:2", {"source": "cli"}, now=time.time() - 3 * H)
        alert = health.run(clean)
        cs.transition(sig["id"], "disposed", state="new", version=sig["version"], reason="test")
        recovered = health.run(clean)
        check("alert then recovery message", "signal_watermark" in alert and "recovered" in recovered,
              {"alert": alert.splitlines()[-1:], "recovered": recovered})
        # -- F2: a retried run_failed delivery is rescheduled with a deadline over a legal edge ---
        from hermes_muse.kernel import Kernel, notifier
        from hermes_muse.kernel.store import MACHINES
        retry_home = base / "retry"
        (retry_home / "muse").mkdir(parents=True)
        (retry_home / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        rstore = Store.for_home(retry_home)
        rk = Kernel(retry_home, store=rstore, adapter=HostAdapter(retry_home))
        at = time.time()
        rn = notifier.draft(rk, text="Retry me", priority="urgent", upstream_id="synthetic-retry", now=at)
        claimed = notifier.claim(rk, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-retry", at)
        notifier.apply(rk, claimed[0], {"status": "failed", "reason": "run_failed"}, at)
        retried = rstore.get(rn["id"])
        check("F2 retry: a run_failed delivery is rescheduled with a deadline (A3) over a legal failed->scheduled edge",
              len(claimed) == 1 and retried["state"] == "scheduled"
              and retried["deadline"] == at + notifier.RETRY_TTL
              and retried["payload"].get("retries") == 1 and invariants.deadlines(rstore, at)[0]["value"] == 0
              and ("failed", "scheduled") in MACHINES["notice"].edges,
              {"state": retried["state"], "deadline": retried["deadline"], "retries": retried["payload"].get("retries")})
        none = base / "none"
        none.mkdir()
        check("missing Store v2 is high, never a crash", invariants.worst(
            *(f["level"] for f in health.check(HostAdapter(none)) if f["id"] == "store")) == "high", {})

        # -- T19: wording-run gating and delivery-result-aware follow-ups ----------------------------
        from types import SimpleNamespace
        from hermes_muse.kernel import notifier as ntf
        fh = base / "followup"
        fh.mkdir()
        clear_at = datetime(2026, 12, 3, 23, 30, tzinfo=timezone.utc).timestamp()
        original_check = health.check
        health.check = lambda adapter, now: [invariants.item("retry", "high", 1, 0, "broken", fix="fix it")]
        try:
            runs = {"current": {"execution_id": "one", "status": "running", "delivery_outcome": None}}
            cron = SimpleNamespace(job=lambda key: {"id": "health"},
                                   outcome=lambda job, execution_id=None: runs.get(execution_id or "current"),
                                   script_execution=lambda job: runs.get("current"))
            fadapter = SimpleNamespace(home=fh, faults=[], cron=cron)
            health.write(fh, {"invariants": [], "alert_fingerprint": health.fingerprint([])})
            first = health.run(adapter=fadapter, now=clear_at)
            early = health.run(adapter=fadapter, now=clear_at + D - 1)
            retry = health.run(adapter=fadapter, now=clear_at + D, cron_run=True)
            runs["one"] = {"execution_id": "one", "status": "completed", "delivery_outcome": "queued"}
            queued = health.run(adapter=fadapter, now=clear_at + D + 1)
            runs["one"]["delivery_outcome"] = "failed"
            runs["current"] = {"execution_id": "two", "status": "running", "delivery_outcome": None}
            failed_retry = health.run(adapter=fadapter, now=clear_at + D + 2, cron_run=True)
            runs["two"] = {"execution_id": "two", "status": "completed", "delivery_outcome": "suppressed"}
            silent = health.run(adapter=fadapter, now=clear_at + D + 3)
            check("T19 health wording waits for delivery, retries failure, and keeps uncertain results quiet",
                  bool(first) and not early and bool(retry) and not queued and bool(failed_retry) and not silent
                  and health.load(fh)["followup_pending"]["execution_id"] == "two",
                  {"first": bool(first), "early": bool(early), "retry": bool(retry), "queued": bool(queued),
                   "failed_retry": bool(failed_retry), "silent": bool(silent), "pending": health.load(fh).get("followup_pending")})
            manual = health.run(adapter=fadapter, now=clear_at + 2 * D + 2)
            runs["current"] = {"execution_id": "three", "status": "running", "delivery_outcome": None}
            daily = health.run(adapter=fadapter, now=clear_at + 2 * D + 3, cron_run=True)
            runs["three"] = {"execution_id": "three", "status": "completed", "delivery_outcome": "delivered"}
            delivered = health.run(adapter=fadapter, now=clear_at + 2 * D + 4)
            check("T19 manual health does not send a follow-up; uncertain outcomes expire and delivered starts cooldown",
                  not manual and bool(daily) and not delivered and health.load(fh)["followup_at"] == clear_at + 2 * D + 3,
                  {"manual": bool(manual), "daily": bool(daily), "delivered": bool(delivered),
                   "followup_at": health.load(fh).get("followup_at")})
            health.write(fh, {**health.load(fh), "followup_at": 0,
                              "followup_pending": {"job_id": "health", "execution_id": "missing", "at": clear_at}})
            missing = health.run(adapter=fadapter, now=clear_at + D, cron_run=True)
            check("T19 missing execution returns to daily reminders", bool(missing), {"missing": bool(missing)})
            runs["three"] = {"execution_id": "three", "status": "failed", "delivery_outcome": "delivered"}
            error_notice = health.run(adapter=fadapter, now=clear_at + D + 1, cron_run=True)
            check("T19 delivered failure notice does not count as a delivered health report", bool(error_notice),
                  {"error_notice": bool(error_notice)})
        finally:
            health.check = original_check

        def fstate(run, now):
            fake = SimpleNamespace(cron=SimpleNamespace(outcome=lambda job, execution_id=None: run))
            return health.followup_state(fake, {"followup_at": 10, "followup_pending": {
                "job_id": "j", "execution_id": "e", "at": now}}, now)
        not_configured = fstate({"execution_id": "e", "status": "completed", "delivery_outcome": "not_configured"}, clear_at)
        host_error = fstate({"execution_id": None, "status": "host_error"}, clear_at)
        missing_run = fstate(None, clear_at)
        check("T19 followup_state retries not_configured and keeps host_error or missing-run results pending",
              not_configured == (10, None)
              and host_error == (10, {"job_id": "j", "execution_id": "e", "at": clear_at})
              and missing_run == (10, {"job_id": "j", "execution_id": "e", "at": clear_at}),
              {"not_configured": not_configured, "host_error": host_error, "none": missing_run})

        word_home = base / "wording"
        (word_home / "muse").mkdir(parents=True)
        (word_home / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        wnow = time.time()
        wstore = Store.for_home(word_home, clock=lambda: wnow)
        wadapter = HostAdapter(word_home)
        wkernel = Kernel(word_home, adapter=wadapter, store=wstore, clock=lambda: wnow)
        original_job = wadapter.cron.job

        def wreport(item_id):
            health.write(word_home, {"generated_ts": wnow, "invariants": [
                {**invariants.item(item_id, "high", 1, 0, f"{item_id} is broken", fix=f"fix {item_id}"),
                 "first_seen": datetime.fromtimestamp(wnow - 2 * D, timezone.utc).isoformat()}]})

        def wpending():
            return [n for n in wstore.query("notice", state=ntf.UNSENT)
                    if n["payload"].get("topic") == ntf.HEALTH_TOPIC]
        try:
            wadapter.cron.job = lambda key: None if key == "health" else original_job(key)
            wreport("wording.one")
            drafted = ntf.health_followup(wkernel, wnow)
            pending = wpending()
            agent_job = {"id": "health", "enabled": True, "no_agent": False}
            wadapter.cron.job = lambda key: agent_job if key == "health" else original_job(key)
            result = ntf.health_followup(wkernel, wnow + 1)
            check("T19 agent-enabled health job withdraws a pending raw follow-up with reason health_wording",
                  drafted == 1 and len(pending) == 1 and result == 0
                  and wstore.get(pending[0]["id"])["state"] == "withdrawn"
                  and any(e.get("reason") == "health_wording" for e in wstore.events(pending[0]["id"]))
                  and wstore.meta("health_followed", []) == [],
                  {"drafted": drafted, "result": result, "followed": wstore.meta("health_followed", [])})
            fallbacks = {}
            for label, job in (("missing", None), ("disabled", {"id": "health", "enabled": False, "no_agent": False}),
                               ("no_agent", {"id": "health", "enabled": True, "no_agent": True})):
                wadapter.cron.job = lambda key, job=job: job if key == "health" else original_job(key)
                wreport(f"wording.{label}")
                made = ntf.health_followup(wkernel, wnow + 2)
                live = [n for n in wpending() if f"wording.{label} is broken" in n["payload"].get("text", "")]
                fallbacks[label] = made == 1 and len(live) == 1
            check("T19 raw follow-up falls back when the health job is missing, disabled or no_agent",
                  all(fallbacks.values()), fallbacks)
            wadapter.cron.job = lambda key: agent_job if key == "health" else original_job(key)
            ntf.health_followup(wkernel, wnow + 3)
            wreport("wording.fresh")
            fresh_result = ntf.health_followup(wkernel, wnow + 4)
            fresh_live = [n for n in wpending() if "wording.fresh is broken" in n["payload"].get("text", "")]
            check("T19 agent-enabled health job drafts no raw follow-up when nothing is pending",
                  fresh_result == 0 and not fresh_live, {"result": fresh_result, "live": len(fresh_live)})
        finally:
            wadapter.cron.job = original_job

        # -- the main session: its turns against the intake signals, read past private_user ------------
        from hermes_muse.kernel import Kernel, intake
        from hermes_state import SessionDB
        chat = base / "chat"
        (chat / "muse").mkdir(parents=True)
        (chat / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        SessionDB(db_path=chat / "state.db").close()
        adapter, at = HostAdapter(chat), time.time()
        Store.for_home(chat).set_meta("intake_since", at - D)

        def turn(text, age):
            with closing(sqlite3.connect(chat / "state.db")) as db, db:
                db.execute("INSERT OR IGNORE INTO sessions (id, source, created_source, chat_type, title, hidden, started_at) "
                           "VALUES ('main','desktop','desktop','dm','Bot Chat',1,0)")
                db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('main','user',?,?)", (text, at - age))

        def main_item():
            return next(f for f in health.check(adapter, at) if f["id"] == "main_session")
        turn('[Cronjob "muse-deliver" output — scheduled job, not the user.] hi', 2 * H)  # a delivery is not the user
        turn("Just now", 600)                                                               # waits for the next tick
        quiet = main_item()
        turn("Earlier", 2 * H)
        lost = main_item()
        intake.capture(Kernel(chat, adapter=adapter), at)
        found = main_item()
        # A Muse tool call there refused as an unrecognized caller, as the tool handler stores it
        from hermes_muse.surface import Surface
        result = Surface(Kernel(chat, adapter=adapter)).handle("muse_manage", {"action": "read", "data": {"kind": "goal"}},
                                                                {"kind": "other", "session_id": "main"})
        with closing(sqlite3.connect(chat / "state.db")) as db, db:
            db.execute("INSERT INTO messages (session_id, role, content, tool_name, timestamp) VALUES ('main','tool',?,'muse_manage',?)",
                       (json.dumps(result, ensure_ascii=False), at - 60))
        denied = main_item()
        with closing(sqlite3.connect(chat / "state.db")) as db, db:
            db.execute("UPDATE sessions SET chat_type='group'")
        refused = main_item()
        check("main_session: turns with no signal, a refused row or a refused tool call are high; deliveries and fresh turns are not",
              [f["level"] for f in (quiet, lost, found, denied, refused)] == ["ok", "high", "ok", "high", "high"]
              and lost["evidence"] == ["main"] and "1 main sessions not recognized" in denied["detail"]
              and "1 main sessions not recognized" in refused["detail"],
              {"lost": lost["detail"], "denied": denied["detail"], "refused": refused["detail"]})

        # -- the fence switched off is a medium warning that says where to turn it back on -----
        fenced = base / "fenced"
        (fenced / "muse").mkdir(parents=True)
        prefs = fenced / "muse" / "PROACTIVE_PREFERENCES.md"
        levels = []
        for header in ({}, {"fence": False}, {"fence": True}, {"fence": False, "fence_tools": [{"name": "shell_run"}]}, "{\"fence\": false"):
            raw = header if isinstance(header, str) else json.dumps(header)
            prefs.write_text(f"<!-- hermes-muse {raw} -->\n", encoding="utf-8")
            levels.append(invariants.fence_off(fenced))
        prefs.write_text("<!-- hermes-muse {\"fence\": false} -->\n", encoding="utf-8")
        off = health.check(HostAdapter(fenced), now=now)
        off = next(f for f in off if f["id"] == "fence_off")
        check("fence_off: medium only while the fence is validly off (invalid or unreadable preferences keep it on), "
              "with the Dashboard as the fix",
              [f["level"] for f in levels] == ["ok", "medium", "ok", "ok", "ok"] and off["level"] == "medium"
              and "Dashboard" in off["fix"] and "Background job permissions" in off["fix"], [levels, off])

        # -- v0.8.1 reminder_prep: medium at 3 fallbacks in a row or a paused job, low for a fallback in 24h, silent otherwise ----
        from types import SimpleNamespace
        from hermes_muse.kernel import Kernel, commitments
        rp_home = base / "rp"
        (rp_home / "muse").mkdir(parents=True)
        (rp_home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"ordinary_per_day": null} -->\n', encoding="utf-8")
        t0 = 1793268000.0
        rp_host = SimpleNamespace(now=lambda: datetime.fromtimestamp(1793268000.0, timezone.utc), cron=SimpleNamespace(job=lambda key: {"id": "j", "enabled": True}, wake=lambda job_id: True))
        rk = Kernel(rp_home, adapter=rp_host, clock=lambda: t0)

        def prepared_row(ref):
            return commitments.add(rk, ref, kind="reminder", what=f"Digest {ref}", due_at=t0 - 60, timed=True,
                                   extra=commitments.extras({"prepare": "list my goals"}, t0 - 60, rk.tz()), now=t0 - D)
        quiet = invariants.reminder_prep(rk.store, {"enabled": True}, t0)
        row = prepared_row("r1")
        waiting = invariants.reminder_prep(rk.store, None, t0)
        paused = invariants.reminder_prep(rk.store, {"enabled": False}, t0)
        for _ in range(3):  # three fallbacks in a row, the writers' way
            commitments.due(rk, t0)
            commitments.due(rk, t0 + 21 * 60)
            commitments.update(rk, row["id"], due_at=t0 + 2 * H, timed=True, now=t0 + 22 * 60)
            t0 += 2 * H
        fails = invariants.reminder_prep(rk.store, {"enabled": True}, t0 + 1)
        one = prepared_row("r2")
        commitments.close(rk, row["id"], "dropped", t0)
        commitments.due(rk, t0)
        commitments.due(rk, t0 + 21 * 60)
        low = invariants.reminder_prep(rk.store, {"enabled": True}, t0 + 22 * 60)
        check("H v0.8.1 reminder_prep: silent with nothing prepared; medium when a prepared row waits and the job is missing or paused; "
              "medium at 3 fallbacks in a row naming the commitment; low for a fallback in the last day, counted by why",
              quiet["level"] == "ok" and waiting["level"] == "medium" and paused["level"] == "medium" and fails["level"] == "medium"
              and row["id"] in fails["evidence"] and low["level"] == "low" and "not_started" in low["detail"] and low["fix"], [quiet, waiting, fails, low])

        # -- an old 0.3.16 store, migrated, reproduces its stuck watermark and duplicate sends -----
        from store_v2_acceptance import NOW, sample
        from hermes_muse.kernel.store.migrate import migrate
        old = base / "old"
        sample(old, "0.3.16")
        migrate(old, now=NOW)
        found = {f["id"]: f for f in health.check(HostAdapter(old), now=NOW)}
        check("migrated 0.3.16 store: stuck watermark found; its 0.3.x duplicate sends are history, not a v2 failure",
              found["signal_watermark"]["level"] == "high" and found["notice_duplicates"]["level"] == "ok",
              {k: [found[k]["level"], found[k]["value"]] for k in ("signal_watermark", "notice_duplicates")})

    print("FAIL " + ", ".join(FAILED) if FAILED else "PASS health_acceptance")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
