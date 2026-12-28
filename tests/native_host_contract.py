"""Native contract test for hermes_muse/host (acceptance A13) and probe self-check (A4).

Synthetic temporary homes only; no model calls, no live channels, no user data.
Run with a Hermes interpreter: HERMES_SOURCE=/path/to/hermes-agent python tests/native_host_contract.py
Runs from a deleted cwd on POSIX, or an unrelated cwd on Windows (which cannot delete it).
"""
import importlib
import inspect
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from contextlib import ExitStack, closing
from types import SimpleNamespace
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
if os.environ.get("HERMES_SOURCE"):
    sys.path.insert(0, os.environ["HERMES_SOURCE"])
STATUSES = {"ok", "degraded", "missing"}


def seed_state(home, job_id):
    from hermes_state import SessionDB
    SessionDB(db_path=home / "state.db").close()  # native schema
    now = time.time()
    db = sqlite3.connect(home / "state.db")
    sessions = [("chat", "cli", "dm", "Plans", str(home)), ("bot", "cli", "dm", "Bot Chat", "/workspace"),
                ("local-run", "cron", "dm", "muse-patrol · Oct 29 20:36", None), (f"cron_{job_id}_20261029_120000", "cron", None, None, None),
                ("other-run", "cron", "dm", "someone-else · Oct 29 20:36", None), ("once", "oneshot", "dm", None, None),
                ("room", "telegram", "group", None, None), ("odd", "local", "dm", None, None)]
    for sid, source, chat_type, title, cwd in sessions:
        db.execute("INSERT INTO sessions (id, source, chat_type, title, cwd, started_at) VALUES (?,?,?,?,?,?)",
                   (sid, source, chat_type, title, cwd, now))
    long_text = "Attachment:\n" + "x" * 20000 + "\nkey sk-abcdefghijklmnopqrstuvwx end"
    appended = "\n\n--- Context Warnings ---\n- @file:b.txt: file not found\n\n--- Attached Context ---\n\n📄 @file:a.txt\n\nBody"
    messages = [("chat", "user", "Remind me Friday @file:a.txt; password: hunter2xyz" + appended), ("chat", "assistant", "Done, saved."),
                ("chat", "user", '[Cronjob "muse-deliver-k" output — scheduled job, not the user.]\n\nhi'),
                ("chat", "user", long_text), ("chat", "user", b"\xff"), ("once", "user", "Reply only OK"),
                ("room", "user", "group chatter"), ("local-run", "user", "cron prompt")]
    for i, (sid, role, content) in enumerate(messages):
        db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid) VALUES (?,?,?,?,?)",
                   (sid, role, content, now + i * 0.001, f"uid-{i}"))
    db.commit()
    db.close()


def finish(job_id, outcome, success=True, error=None):
    from cron.executions import create_execution, finish_execution, mark_execution_running
    execution = create_execution(job_id, source="test")
    mark_execution_running(execution["id"])
    finish_execution(execution["id"], success=success, error=error, delivery_outcome=outcome)
    return execution["id"]


def lifecycle_hooks():
    """K13-T23: the hook payload names and calls the live-turn mark, usage counting and the probe rely on."""
    from agent import account_usage, turn_context, turn_finalizer, turn_response_intake
    from agent.api_request_hooks import ApiRequestHooksMixin
    from hermes_cli.plugins import PluginContext
    from hermes_muse.hooks import TOKENS
    source = lambda module: Path(module.__file__).read_text(encoding="utf-8")
    assert "conversation_history=" in source(turn_context) and '"pre_llm_call"' in source(turn_context)
    assert '"on_session_end"' in source(turn_finalizer) and "session_id=agent.session_id" in source(turn_finalizer)
    assert all(f"{name}=" in source(turn_response_intake) for name in ("usage", "provider", "base_url"))
    agent = SimpleNamespace(provider="openai", api_mode="chat_completions")
    response = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15))
    summary = ApiRequestHooksMixin._usage_summary_for_api_request_hook(agent, response)
    assert set(TOKENS.values()) <= set(summary) and summary["total_tokens"] == 15, summary
    assert callable(PluginContext.current_cron_execution)
    assert {"base_url", "read_only", "on_error"} <= set(inspect.signature(account_usage.fetch_account_usage).parameters)
    from agent.account_usage_cache import has_account_usage
    assert callable(has_account_usage)


def main():
    with tempfile.TemporaryDirectory(prefix="muse-host-contract-") as temporary, ExitStack() as cleanup:
        base = Path(temporary).resolve()
        home = base / "profile"
        (home / "workspace").mkdir(parents=True)
        (home / "config.yaml").write_text(
            "timezone: UTC\nplugins:\n  enabled: [hermes-muse]\n  hermes-muse: {quiet: legacy, budget: 1}\n"
            "  entries:\n    hermes-muse:\n      settings: {budget: 2}\n")
        # Newer runtimes skip the fixture's plugin config when user config is ignored, so do not set it here.
        os.environ.pop("HERMES_IGNORE_USER_CONFIG", None)
        os.environ.update(HERMES_HOME=str(home))
        gone = base / "gone"
        gone.mkdir()
        cleanup.callback(os.chdir, os.getcwd())
        os.chdir(gone)
        if os.name != "nt":
            gone.rmdir()  # from here on os.getcwd() raises
        # Windows keeps an unrelated cwd: ntpath.realpath requires getcwd even for absolute paths.

        from cron.executions import create_execution
        from cron.jobs import list_jobs, pause_job, update_job
        from hermes_muse.host import HostAdapter, profile_scope, resolve_home
        from hermes_muse.host import sessions as host_sessions

        for bad, error in ((Path.home, TypeError), ("relative/home", ValueError)):
            try:
                resolve_home(bad)
                raise AssertionError(f"accepted home {bad!r}")
            except error:
                pass
        host = HostAdapter(home)
        assert host.cwd() == home / "workspace"
        assert host.config.enabled() is True
        assert host.config.get() == {"quiet": "legacy", "budget": 2}, host.config.get()

        # cron.ensure: owned launcher with absolute paths, no workdir, idempotent, user pause survives.
        entry = base / "entry.py"
        entry.write_text("import json\nprint(json.dumps({'home': MUSE_HOME, 'job': MUSE_JOB}))\n")
        job = host.cron.ensure("patrol", schedule="every 30m", entry=entry, prompt="Patrol.", deliver="bot-chat")
        assert job and job["name"] == "muse-patrol" and job.get("workdir") is None, job
        with profile_scope(home):
            pause_job(job["id"], reason="user pause")
        again = host.cron.ensure("patrol", schedule="every 1h", entry=entry, prompt="Patrol v2.")
        assert again["id"] == job["id"] and not again["enabled"] and again["prompt"] == "Patrol v2.", again
        script = home / "scripts" / "hermes-muse" / "hermes-muse-patrol.py"
        ran = subprocess.run([sys.executable, str(script)], cwd=base, capture_output=True, text=True, check=True)
        assert json.loads(ran.stdout) == {"home": str(home), "job": "patrol"}, ran.stdout
        assert set(host.cron.jobs()) == {job["id"]}
        assert host.cron.wake(job["id"]) is False  # a user pause is never undone by a wake
        ponder = host.cron.ensure("ponder-1", schedule="17 9 * * *", entry=entry, prompt="Ponder.", deliver="bot-chat",
                                  failure_deliver="local")
        assert ponder and ponder.get("deliver") == "bot-chat" and ponder.get("failure_deliver") == "local", ponder
        ponder_again = host.cron.ensure("ponder-1", schedule="17 9 * * *", entry=entry, prompt="Ponder v2.",
                                        deliver="bot-chat", failure_deliver="local")
        assert ponder_again["id"] == ponder["id"] and ponder_again.get("deliver") == "bot-chat" \
            and ponder_again.get("failure_deliver") == "local" and ponder_again["prompt"] == "Ponder v2.", ponder_again
        # cron.ensure toolsets: set on create, preserved when a refresh omits them (Hermes clears on explicit null).
        with_tools = host.cron.ensure("toolsets", schedule="every 1h", entry=entry, prompt="Tools.", toolsets=["web"])
        assert with_tools and with_tools.get("enabled_toolsets") == ["web"], with_tools
        kept_tools = host.cron.ensure("toolsets", schedule="every 1h", entry=entry, prompt="Tools v2.")
        assert kept_tools["id"] == with_tools["id"] and kept_tools.get("enabled_toolsets") == ["web"] \
            and kept_tools["prompt"] == "Tools v2.", kept_tools
        set_tools = host.cron.ensure("toolsets", schedule="every 1h", entry=entry, prompt="Tools v3.",
                                     toolsets=["muse", "web"])
        assert set_tools["id"] == with_tools["id"] and set_tools.get("enabled_toolsets") == ["muse", "web"], set_tools
        assert host.cron.remove(with_tools["id"])
        # cron.set_schedule: owned jobs only; schedule and next_run_at follow the new expression, the rest stays.
        from cron.jobs import compute_next_run, create_job as create_user_job, get_job, remove_job
        before = host.cron.jobs()[ponder["id"]]
        assert host.cron.set_schedule(ponder["id"], "7 10 * * *") is True
        updated = host.cron.jobs()[ponder["id"]]
        assert updated["schedule"].get("expr") == "7 10 * * *", updated["schedule"]
        assert updated["next_run_at"] == compute_next_run(updated["schedule"]), updated
        assert updated.get("deliver") == "bot-chat" and updated.get("failure_deliver") == "local" \
            and updated["prompt"] == "Ponder v2." and updated["enabled"] == before["enabled"] \
            and updated["state"] == before["state"], updated
        ponder2 = host.cron.ensure("ponder-2", schedule="42 15 * * *", entry=entry, prompt="Ponder.",
                                   deliver="bot-chat", failure_deliver="local")
        with profile_scope(home):
            pause_job(ponder2["id"], reason="user pause")
        assert host.cron.set_schedule(ponder2["id"], "9 11 * * *") is True
        paused_updated = host.cron.jobs()[ponder2["id"]]
        assert not paused_updated["enabled"] and paused_updated["state"] == "paused" \
            and paused_updated["paused_reason"] == "user pause" and paused_updated["schedule"].get("expr") == "9 11 * * *", paused_updated
        assert host.cron.remove(ponder2["id"])
        with profile_scope(home):
            user_job = create_user_job(prompt="User job", schedule="0 12 * * *", name="user-keep", deliver="local")
        assert host.cron.set_schedule(user_job["id"], "7 10 * * *") is False
        assert get_job(user_job["id"])["schedule"].get("expr") == "0 12 * * *"
        assert host.cron.set_schedule("no-such-job", "7 10 * * *") is False
        with profile_scope(home):
            remove_job(user_job["id"])
        intake = host.cron.ensure("intake", schedule="every 1h", entry=entry, prompt="Intake.")
        assert host.cron.wake(intake["id"]) and host.cron.pause(intake["id"], "test")
        assert not host.cron.jobs()[intake["id"]]["enabled"] and host.cron.wake(intake["id"]) is False
        # Drain relay: every wake fires once, then the job is back on its own schedule.
        from cron.jobs import claim_job_for_fire, compute_next_run, get_due_jobs, get_job, mark_job_run
        nightly = host.cron.ensure("nightly-review", schedule="20 3 * * *", entry=entry, prompt="Nightly.")
        for _ in range(3):
            assert host.cron.wake(nightly["id"])
            with profile_scope(home):
                assert nightly["id"] in [j["id"] for j in get_due_jobs()]
                assert claim_job_for_fire(nightly["id"]) and mark_job_run(nightly["id"], True)
                after = get_job(nightly["id"])
                assert "manual_run_at" not in after and after["next_run_at"] == compute_next_run(after["schedule"]), after

        # memory: Hermes' own loader, limits and delimiter; a broken host is host_error, not "empty".
        (home / "memories").mkdir(exist_ok=True)
        (home / "memories" / "USER.md").write_text("Prefers tea\n§\nLives in Porto", encoding="utf-8")
        stores = host.memory.stores()
        assert stores["user"] == {"entries": ["Prefers tea", "Lives in Porto"], "chars": 28, "limit": 1375}, stores
        assert stores["memory"]["chars"] == 0 and stores["memory"]["limit"] == 2200, stores
        with mock.patch("tools.memory_tool.load_on_disk_store", side_effect=OSError("disk")):
            assert host.memory.stores() == {"status": "host_error"}

        # sessions: user surfaces only, redacted, bounded; cron session attribution.
        seed_state(home, job["id"])
        with profile_scope(home):
            run_id = finish(job["id"], "delivered")
        turns = host.sessions.user_turns(0)
        assert [t["session_id"] for t in turns] == ["chat"] * 2, turns
        assert turns[0]["text"] == "Remind me Friday @file:a.txt; password: [REDACTED]", turns[0]  # no appended section
        assert host.sessions.read(turns[0]["ref"])["total"] == turns[0]["chars"] == len(turns[0]["text"])
        attachment = turns[1]
        assert attachment["attachment"] and len(attachment["text"]) < 8200 and "sk-abc" not in attachment["text"]
        assert any(f["call"] == "sessions.user_turns.row" for f in host.faults), "bad row must be skipped, not fatal"
        with_replies = host.sessions.user_turns(0, roles=("user", "assistant"))
        assert [t["role"] for t in with_replies] == ["user", "assistant", "user"]
        page = host.sessions.read(attachment["ref"], offset=attachment["chars"] - 100, length=50000)
        assert page["available"] and page["total"] == attachment["chars"] and "[REDACTED]" in page["text"] and not page["more"]
        assert len(host.sessions.read(attachment["ref"], length=50000)["text"]) == 12000
        with closing(sqlite3.connect(home / "state.db")) as db:
            once = db.execute("SELECT id FROM messages WHERE session_id='once'").fetchone()[0]
            first_user = db.execute("SELECT id FROM messages WHERE session_id='chat' AND role='user' "
                                    "ORDER BY timestamp, id LIMIT 1").fetchone()[0]
            assistant_row = db.execute("SELECT id FROM messages WHERE session_id='chat' AND role='assistant' "
                                       "ORDER BY timestamp, id LIMIT 1").fetchone()[0]
        assert host.sessions.read(f"once:{once}") == {"ref": f"once:{once}", "available": False}
        turn = host.sessions.read(f"chat:{first_user}", turn=True)
        assert turn["available"] and "Remind me Friday" in turn["text"] and "Done, saved." in turn["text"], turn
        assert "hunter2xyz" not in turn["text"] and "[Cronjob" not in turn["text"] and "Attachment:" not in turn["text"], turn
        assert host.sessions.read(f"chat:{assistant_row}", turn=True)["available"] is False
        assert host.sessions.job_of("local-run") == job["id"]
        assert host.sessions.job_of(f"cron_{job['id']}_20261029_120000") == job["id"]
        assert host.sessions.job_of("other-run") is None and host.sessions.job_of("chat") is None

        # Scheduler ownership remains authoritative when untitled cron windows overlap.
        from hermes_muse.host import sessions as host_sessions
        with profile_scope(home):
            intake_run = finish(intake["id"], None)
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            for sid, principal, request in (
                    ("local-owned", "cron-owner", f"cron:{job['id']}:{run_id}"),
                    ("local-intake", "cron-owner", f"cron:{intake['id']}:{intake_run}"),
                    ("local-foreign", "cron-owner", "cron:unowned:other-execution"),
                    ("local-spoof", "not-scheduler", f"cron:{job['id']}:{run_id}")):
                db.execute("INSERT INTO sessions (id, source, title, started_at) VALUES (?, 'cron', ?, ?)",
                           (sid, "muse-patrol" if sid == "local-foreign" else None, time.time()))
                db.execute("INSERT INTO session_admissions (target_session_id, principal_id, request_id, "
                           "admission_id, lineage_json, payload_json, payload_digest, intent, status) "
                           "VALUES (?,?,?,?,?,'{}','synthetic','queue','terminal')",
                           (sid, principal, request, sid, json.dumps([sid])))
        assert host.sessions.job_of("local-owned") == job["id"]
        assert host.sessions.job_of("local-intake") == intake["id"]
        assert host.sessions.job_of("local-foreign") is None
        assert host.sessions.job_of("local-spoof") is None
        with closing(sqlite3.connect(":memory:")) as legacy:
            assert host_sessions.cron_admissions(legacy, [{"id": "legacy", "source": "cron"}]) == [
                {"id": "legacy", "source": "cron"}]
        for requests in ([f"cron:{job['id']}:{run_id}", f"cron:{intake['id']}:{intake_run}"],
                         [f"cron:{job['id']}:"], [], ["invalid"]):
            assert host_sessions.match_job({"id": "x", "source": "cron", "cron_requests": requests},
                                           host.cron.jobs(), []) is None
        mapped = {s["id"]: s["job_id"] for s in host.sessions.cron_sessions(0)}
        assert mapped["local-owned"] == job["id"] and mapped["local-foreign"] is None
        by_id = {s["id"]: s for s in host.sessions.cron_sessions(0)}
        assert by_id["local-owned"]["execution_id"] == run_id and by_id["local-intake"]["execution_id"] == intake_run
        assert by_id["local-foreign"]["execution_id"] is None and by_id["local-spoof"]["execution_id"] is None  # not ours
        for requests in ([f"cron:{job['id']}:{run_id}", f"cron:{job['id']}:other"], [f"cron:{job['id']}:"], ["invalid"], []):
            assert host_sessions.execution_of({"cron_requests": requests}, job["id"]) is None, requests
        # Probe: a concurrent session admitted for another job is not a woken Muse run; a legacy row still matches by window.
        from types import SimpleNamespace
        from hermes_muse.host import probe as host_probe
        now = time.time()
        def ratio(sessions):
            fake = SimpleNamespace(
                cron=SimpleNamespace(jobs=lambda: {"m": {}}, executions=lambda since: [
                    {"job_id": "m", "execution_id": "e1", "start": now - 60, "end": now - 30}]),
                sessions=SimpleNamespace(cron_sessions=lambda since: sessions))
            return host_probe.cron_sessions(fake, now)["detail"]
        mine = {"started_at": now - 50, "job_id": "m", "execution_id": "e1"}
        foreign = {"started_at": now - 50, "job_id": None, "execution_id": "x9"}
        assert ratio([foreign]).startswith("none") or "none woke" in ratio([foreign]), ratio([foreign])
        assert ratio([mine, foreign]).startswith("1/1"), ratio([mine, foreign])
        assert ratio([{"started_at": now - 50, "job_id": "m"}]).startswith("1/1")  # legacy host
        assert ratio([{**mine, "execution_id": None, "job_id": None}]).startswith("none") or "none woke" in ratio([{**mine, "execution_id": None, "job_id": None}])

        # The canonical Bot Chat is born hidden and is the main session; any other hidden row stays excluded. The query
        # must reach messages through sessions(source), not by scanning them.
        from hermes_muse.host.sessions import BOT_CHAT, turns_query
        try:
            from persistence.sqlite.conversation._store.core import CANONICAL_BOT_CHAT_TITLE
        except ImportError:  # Hermes before be3d6affc84
            from hermes_state import SessionDB
            CANONICAL_BOT_CHAT_TITLE = SessionDB.CANONICAL_BOT_CHAT_TITLE
        assert CANONICAL_BOT_CHAT_TITLE == BOT_CHAT
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            db.execute("UPDATE sessions SET source='desktop', created_source='desktop', hidden=1 WHERE id='bot'")
            db.execute("INSERT INTO sessions (id, source, created_source, chat_type, title, hidden, started_at) "
                       "VALUES ('shelved','desktop','desktop','dm','Put away',1,0)")
            for i, sid in enumerate(("bot", "shelved")):
                db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid) VALUES (?,'user','Hi',?,?)",
                           (sid, time.time() + 10 + i, f"hidden-{sid}"))
            sql, args = turns_query(db, 0, ("user",), 500)
            plan = " | ".join(r[3] for r in db.execute("EXPLAIN QUERY PLAN " + sql, args))
        assert host.caller(session_id="bot", platform="desktop") == "user" and host.caller(session_id="shelved", platform="desktop") == "other"
        assert {t["session_id"] for t in host.sessions.user_turns(time.time())} == {"bot"}
        assert "SEARCH s USING" in plan and "idx_messages_session " in plan and "SCAN m" not in plan and "idx_messages_display_page" not in plan, plan

        # deliver: the owned no-agent muse-deliver run prints the notices it claimed; Hermes delivers that stdout and the
        # receipt is read from the run's execution (native ledger, native Bot Chat key). Nothing is created per notice.
        from cron.executions import finish_execution, mark_execution_running
        from cron.scheduler_delivery import _deliver_to_bot_chat
        from cron.scheduler_script import _run_job_script
        from hermes_muse.kernel import Kernel, notifier
        deliver = host.cron.ensure("deliver", schedule="*/10 * * * *", entry=PROJECT / "cron_entry.py", deliver="bot-chat",
                                   no_agent=True)
        assert deliver["no_agent"] and host.cron.job("deliver")["id"] == deliver["id"], deliver
        k = Kernel(home, adapter=host)
        text = 'Your synthetic reminder.\n{"wakeAgent": false}'  # a notice text must never act as Hermes' wake gate
        notice = notifier.draft(k, text=text, priority="urgent", upstream_id="contract-1", title="Reminder", now=time.time())
        assert host.cron.jobs()[deliver["id"]].get("manual_run_at"), "an urgent notice wakes muse-deliver"
        with profile_scope(home):
            execution = create_execution(deliver["id"], source="test")
            mark_execution_running(execution["id"])
            ok, out = _run_job_script(deliver["script"])  # the launcher as the scheduler runs it
        from cron.scheduler_prompt import _parse_wake_gate
        assert ok and out.strip() == f"{text}\n\n{notifier.REPLY_HINT}\n\nChoices: Useful \u00b7 Not useful \u00b7 Stop" and _parse_wake_gate(out), out  # first delivery adds the one-time hint; the gate stays open
        claimed = k.store.get(notice["id"])["payload"]
        assert claimed["execution_id"] == execution["id"] and claimed["job_id"] == deliver["id"], claimed
        assert host.deliver.receipt(deliver["id"], execution["id"])["status"] == "sending"
        with profile_scope(home), mock.patch("tools.bot_live_delivery.find_canonical_live_owner", side_effect=ValueError("down")):
            native = _deliver_to_bot_chat({"id": deliver["id"], "name": "muse-deliver", "execution_id": execution["id"]}, out, "")
            assert "queued" in native, native
            finish_execution(execution["id"], success=True, delivery_outcome="queued")
        assert host.deliver.receipt(deliver["id"], execution["id"]) == {
            "job_id": deliver["id"], "execution_id": execution["id"], "outcome": "queued", "status": "sending"}
        runs = []
        for outcome, error, expected in (("delivered", None, "sent"),
                                         ("failed", "bot_relay.deliver refused: invalid_params field=cwd", "host_config"),
                                         ("failed", "adapter timeout", "transport"), ("suppressed", None, "unknown")):
            with profile_scope(home):
                runs.append(finish(deliver["id"], outcome))
                if error:
                    update_job(deliver["id"], {"last_delivery_error": error})
            receipt = host.deliver.receipt(deliver["id"], runs[-1])
            assert expected in (receipt["status"], receipt.get("reason")), (outcome, receipt)
        older = host.deliver.receipt(deliver["id"], runs[1])  # the job's last_delivery_error now belongs to a later run
        assert older["status"] == "failed" and "timeout" not in older["detail"], older
        assert host.deliver.receipt(deliver["id"], "no-such-run")["status"] == "sending"  # never a terminal guess

        # 0.4.1 one-shot deliveries: still read by key until settled, then removed with their launcher.
        from cron.jobs import create_job
        legacy = host.cron.write_script("hermes-muse/hermes-muse-deliver-k1.py", "print('old')\n")
        with profile_scope(home):
            k1 = create_job(prompt=None, schedule="2099-01-01T00:00:00+00:00", name="muse-deliver-k1", deliver="telegram",
                            script=legacy, no_agent=True)["id"]
            finish(k1, "delivered")
        assert host.deliver.legacy_receipt("k1")["status"] == "sent" and host.deliver.legacy_jobs() == {}
        assert host.deliver.legacy_receipt("never") == {"status": "unknown", "reason": "no_delivery_job"}
        with profile_scope(home):
            update_job(k1, {"enabled": False, "state": "completed"})
        assert list(host.deliver.legacy_jobs()) == ["k1"] and host.cron.remove(k1)
        assert k1 not in host.cron.jobs() and not (home / "scripts" / legacy).exists() and host.cron.remove(k1) is False
        assert host.cron.add_route(deliver["id"], "telegram") and host.cron.jobs()[deliver["id"]]["deliver"] == "bot-chat,telegram"
        assert host.cron.add_route(deliver["id"], "telegram") is False
        assert host.cron.set_route(deliver["id"], "bot-chat") and host.cron.jobs()[deliver["id"]]["deliver"] == "bot-chat"
        assert host.owners.status("no-such-delegation")["state"] == "unknown"
        try:
            delegation = importlib.import_module("agent.subagents.background")
        except ImportError:
            delegation = importlib.import_module("tools.async_delegation")
        with mock.patch.object(delegation, "get_durable_delegation", side_effect=[
                {"state": "running"}, {"state": "completed", "completed_at": 123}]):
            assert host.owners.status("delegation")["state"] == "running"
            assert host.owners.status("delegation") == {
                "state": "done", "host_state": "completed", "completed_at": 123}

        # 1.0.10: Hermes' image forms still match what sessions.attachments strips (skipped when the symbol is gone).
        from hermes_muse.host import sessions as muse_sessions
        try:
            routing = importlib.import_module("agent.image_routing")
            display = importlib.import_module("gateway.session_display")
            captions, ref_for = routing._DEFAULT_CAPTIONS, display._attachment_ref_for_media
        except (ImportError, AttributeError):
            captions = ref_for = None
        if ref_for:
            assert set(captions) <= set(muse_sessions.DEFAULT_CAPTIONS), captions
            assert muse_sessions.attachments(ref_for("/x.png"))[1], ref_for("/x.png")
        # A4: a healthy profile probes all ok; the seeded faults are each caught; a fixed Bot Chat cwd clears.
        clean = base / "clean"
        clean.mkdir()
        (clean / "config.yaml").write_text("plugins:\n  enabled: [hermes-muse]\n")
        assert [r["status"] for r in HostAdapter(clean).probe(captured_sources=["cli"])] == ["ok"] * 8
        # Desktop local sessions store source='local' with created_source='desktop' (the mapped surface).
        from hermes_state import SessionDB
        SessionDB(db_path=clean / "state.db").close()
        with closing(sqlite3.connect(clean / "state.db")) as db, db:
            now = time.time()
            db.execute("INSERT INTO sessions (id, source, created_source, chat_type, started_at) VALUES (?,?,?,?,?)",
                       ("desk-local", "local", "desktop", "dm", now))
            db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid) VALUES (?,?,?,?,?)",
                       ("desk-local", "user", "TEST ONLY desktop hello", now, "desk-0"))
        adapter = HostAdapter(clean)
        assert adapter.sessions.user_source_of("desk-local") == "desktop"
        assert adapter.caller(session_id="desk-local", platform="desktop") == "user"
        desk_turns = adapter.sessions.user_turns(0)
        assert [(t["session_id"], t["source"]) for t in desk_turns] == [("desk-local", "desktop")], desk_turns
        assert adapter.sessions.read(desk_turns[0]["ref"])["available"]
        assert dict(adapter.sessions.sources(-1)) == {"desktop": 1}
        assert [r["status"] for r in adapter.probe(captured_sources=["cli"])] == ["ok"] * 8
        with closing(sqlite3.connect(clean / "state.db")) as db, db:
            db.execute("INSERT INTO sessions (id, source, chat_type, started_at) VALUES (?,?,?,?)",
                       ("bare-local", "local", "dm", time.time()))
        assert adapter.sessions.user_source_of("bare-local") == "other"
        assert dict(adapter.sessions.sources(-1)) == {"desktop": 1, "local": 1}
        purity = next(r for r in adapter.probe(captured_sources=["cli"]) if r["name"] == "signal_purity")
        assert purity["status"] == "degraded" and "['local']" in purity["detail"], purity
        (home / "muse" / "bound method Path.home").mkdir(parents=True)
        results = {r["name"]: r for r in host.probe(captured_sources=["cli", "oneshot"])}
        for r in results.values():
            assert set(r) == {"name", "status", "detail", "fix"} and r["status"] in STATUSES, r
            assert (r["status"] == "ok") == (r["fix"] == ""), r
        assert len(results) == 8
        expected = {"symbols": "ok", "cron_sessions": "ok", "delivery_semantics": "degraded",
                    "delivery_target": "missing", "signal_purity": "missing", "config_location": "degraded", "home": "degraded",
                    "tool_fence": "ok"}
        assert {n: r["status"] for n, r in results.items()} == expected, results
        assert "'local'" in results["signal_purity"]["detail"], results["signal_purity"]
        print(json.dumps(list(results.values()), ensure_ascii=False, indent=1))
        from hermes_muse.host import probe  # a fallback import is absent only when every alternative is
        assert any(len(g) == 2 and g[0][1] == "POLICY_PREFIX" for g in probe.host_imports())
        assert (("agent.subagents.background", "get_durable_delegation"),
                ("tools.async_delegation", "get_durable_delegation")) in probe.host_imports()
        assert (("hermes_cli.plugin_messages", "_gateway_loop"),) in probe.host_imports()  # the UI worker's loop
        from hermes_cli.plugin_messages import _gateway_loop
        assert _gateway_loop() == (None, None)  # no gateway in this process
        with mock.patch.object(probe, "host_imports", return_value=[(("no_new", "X"), ("no_old", "X"))]):
            gone = probe.symbols(host)
        assert gone["status"] == "missing" and "no_new" in gone["detail"] and " or no_old" in gone["detail"], gone
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            db.execute("UPDATE sessions SET cwd=? WHERE id='bot'", (str(home),))
        assert host.probe()[3]["status"] == "ok"

        # Per-call tolerance: a broken host degrades to empty answers and faults, never raises or resends.
        faults = host.fault_count
        with mock.patch("cron.jobs.list_jobs", side_effect=RuntimeError("host down")):
            assert host.cron.jobs() == {}
            assert host.deliver.legacy_receipt("k1") == {"status": "unknown", "reason": "host_error"}
            assert host.deliver.receipt(deliver["id"]) == {"status": "unknown", "reason": "host_error"}
            assert host.cron.remove(deliver["id"]) is False and host.cron.job("deliver") is None
            assert host.cron.ensure("patrol", schedule="every 30m", entry=entry) is None
            assert host.probe()[1]["status"] != "ok"
        # memory_result reads Hermes' real write results: a full store and bad arguments are told apart.
        from tools.memory_tool import MemoryStore
        with profile_scope(home):
            small = MemoryStore(memory_char_limit=20, user_char_limit=20)
            small.load_from_disk()
            full = host_sessions.memory_result(json.dumps(small.add("memory", "x" * 50)))
            missing = host_sessions.memory_result(json.dumps(small.remove("memory", "no such entry")))
            batch = host_sessions.memory_result(json.dumps(small.apply_batch("memory", [{"action": "add", "content": "x" * 50}])))
        assert full["reason"] == "capacity" and full["usage"] and missing["reason"] == "invalid", (full, missing)
        assert batch["reason"] == "capacity", batch

        with mock.patch.object(host_sessions, "reader", side_effect=sqlite3.OperationalError("locked")):
            assert host.sessions.user_turns(0) == [] and host.sessions.job_of("local-run") is None \
                and host.sessions.recent_outcomes(0) == []
        assert host.fault_count > faults
        with profile_scope(home):
            assert len(list_jobs(include_disabled=True)) == 5  # patrol, intake, nightly, deliver, ponder-1: no duplicates

        # K5: bounded outcomes from private user sessions and Muse-owned cron only, identifiers only, newest first.
        from hermes_muse.host.sessions import activity_query, outcomes_query
        t = time.time() + 10
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            db.execute("INSERT INTO sessions (id, source, chat_type, title, started_at) VALUES ('sub-run','subagent','dm',NULL,?)", (t,))
            rows = [
                ("chat", "sk-abcdefghijklmnopqrstuvwx", json.dumps({
                    "ok": False, "error": "x",
                    "note": "https://user:secret123@example.invalid/run?token=abc123#frag password: hunter2xyz id abcdef123456"}), t),
                ("bot", "terminal", " ".join(["https://example.invalid/" + c * 300 for c in "abcdef"]), t - 1),
                ("chat", "read_file", "Read /home/user/notes.md and C:\\Users\\me\\doc.txt", t - 2),
                ("local-owned", "web_search", json.dumps({"success": False, "id": "123e4567-e89b-12d3-a456-426614174000"}), t - 3),
                ("other-run", "terminal", "https://example.invalid/other", t - 4),
                ("room", "terminal", "https://example.invalid/room", t - 5),
                ("sub-run", "terminal", "https://example.invalid/sub", t - 6),
                ("shelved", "terminal", "https://example.invalid/shelved", t - 7),
                ("once", "terminal", "https://example.invalid/once", t - 8),
                ("local-foreign", "terminal", "https://example.invalid/foreign", t - 9),
                ("chat", "terminal", "https://example.invalid/old", t - 172800),
            ]
            for i, (sid, tool, content, ts) in enumerate(rows):
                db.execute("INSERT INTO messages (session_id, role, content, timestamp, tool_name, message_uid) "
                           "VALUES (?,?,?,?,?,?)", (sid, "tool", content, ts, tool, f"outcome-{i}"))
        state_before = (home / "state.db").read_bytes()
        outcomes = host.sessions.recent_outcomes(t - 3600)
        assert [o["tool"] for o in outcomes] == ["[REDACTED]", "terminal", "read_file", "web_search"], outcomes
        assert all(set(o) == {"at", "tool", "ok", "refs"} for o in outcomes), outcomes
        assert [o["at"] for o in outcomes] == [t, t - 1, t - 2, t - 3], outcomes
        assert outcomes[0]["ok"] is False and outcomes[0]["refs"] == [
            "https://user:[REDACTED]@example.invalid/run", "abcdef123456"], outcomes[0]
        dumped = json.dumps(outcomes)
        assert all(secret not in dumped for secret in ("secret123", "hunter2xyz", "sk-abcdef", "token=abc123", "#frag")), dumped
        assert outcomes[1]["ok"] is True and len(outcomes[1]["refs"]) == 5 \
            and all(len(ref) <= 200 for ref in outcomes[1]["refs"]), outcomes[1]
        assert outcomes[2]["ok"] is True and outcomes[2]["refs"] == [
            "/home/user/notes.md", "C:\\Users\\me\\doc.txt"], outcomes[2]
        assert outcomes[3]["ok"] is False and outcomes[3]["refs"] == ["123e4567-e89b-12d3-a456-426614174000"], outcomes[3]
        assert [o["tool"] for o in host.sessions.recent_outcomes(t - 2.5)] == ["[REDACTED]", "terminal", "read_file"]
        assert [o["tool"] for o in host.sessions.recent_outcomes(t - 3600, limit=2)] == ["[REDACTED]", "terminal"]
        assert host.sessions.recent_outcomes(t - 3600, limit=0) == []
        assert (home / "state.db").read_bytes() == state_before, "recent_outcomes must stay read-only"
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            for i, (sid, role, content, ts) in enumerate((("chat", "user", "I booked it, password: hunter2xyz", t + 1),
                                                          ("chat", "assistant", "n" * 900, t + 2),
                                                          ("room", "user", "group talk", t + 3))):
                db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid) VALUES (?,?,?,?,?)",
                           (sid, role, content, ts, f"tail-{i}"))
        state_before = (home / "state.db").read_bytes()
        tail = host.sessions.transcript_tail(None, t)
        assert [x["role"] for x in tail] == ["user", "assistant"] and "hunter2xyz" not in json.dumps(tail) \
            and len(tail[1]["text"]) == 500, tail
        assert host.sessions.transcript_tail("chat", t, limit=1)[0]["role"] == "assistant" \
            and host.sessions.transcript_tail("room", t) == []
        with mock.patch.object(host_sessions, "reader", side_effect=sqlite3.OperationalError("locked")):
            assert host.sessions.transcript_tail(None, 0) is None, "a read error is not an empty tail"
        assert (home / "state.db").read_bytes() == state_before, "transcript_tail must stay read-only"
        # K13-T7: ids and times per private session; injected turns and their replies, silent and hidden rows are not activity.
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            for i, (sid, role, content, ts, kind) in enumerate((
                    ("chat", "user", "[Cronjob \"muse-deliver\" output]", t + 4, None),
                    ("chat", "assistant", "Here is what arrived.", t + 5, None),
                    ("chat", "assistant", "[SILENT]", t + 6, None),
                    ("shelved", "user", "hidden words", t + 7, None))):
                db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid, display_kind) "
                           "VALUES (?,?,?,?,?,?)", (sid, role, content, ts, f"activity-{i}", kind))
        state_before = (home / "state.db").read_bytes()
        activity = {a["session_id"]: a for a in host.sessions.conversation_activity(t)}
        assert set(activity) == {"chat"} and set(activity["chat"]) == {
            "session_id", "last_at", "last_message_id", "last_role", "last_user_message_id", "last_user_at"}, activity
        assert activity["chat"]["last_at"] == t + 2 and activity["chat"]["last_role"] == "assistant" \
            and activity["chat"]["last_user_at"] == t + 1, activity
        assert "hunter2xyz" not in json.dumps(activity) and "booked" not in json.dumps(activity)
        with mock.patch.object(host_sessions, "reader", side_effect=sqlite3.OperationalError("locked")):
            assert host.sessions.conversation_activity(0) is None, "a read error is not a quiet profile"
        assert (home / "state.db").read_bytes() == state_before, "conversation_activity must stay read-only"
        # K13 review: replies to injected or hidden-kind rows are not the user's conversation; shared and thread chats are out.
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            for sid, source, chat_type, chat_id, origin in (
                    ("r-dm", "telegram", "dm", "111", '{"chat_id": "111"}'), ("r-group", "telegram", "group", "-100222", None),
                    ("r-thread", "discord", "thread", "333", None), ("r-shared", "slack", "dm", "G444", '{"shared_session": true}'),
                    ("r-mixed-a", "telegram", "dm", "555", None), ("r-mixed-b", "telegram", "group", "555", None),
                    ("r-inj", "cli", "dm", None, None)):
                db.execute("INSERT INTO sessions (id, source, chat_type, chat_id, origin_json, started_at) VALUES (?,?,?,?,?,?)",
                           (sid, source, chat_type, chat_id, origin, t))
            for i, (sid, role, content, ts, kind) in enumerate((
                    ("r-inj", "user", "a real synthetic question", t + 20, None), ("r-inj", "assistant", "a real answer", t + 21, None),
                    ("r-inj", "user", '[Cronjob "muse-deliver" output]', t + 22, "internal_notification"),
                    ("r-inj", "assistant", "REPLY TO CRON", t + 23, None),
                    ("r-inj", "user", "process finished", t + 24, "process_complete"), ("r-inj", "assistant", "REPLY TO PROCESS", t + 25, None),
                    ("r-thread", "user", "thread words", t + 26, None), ("r-shared", "user", "shared words", t + 27, None),
                    ("r-dm", "user", "direct words", t + 28, None))):
                db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid, display_kind) "
                           "VALUES (?,?,?,?,?,?)", (sid, role, content, ts, f"review-{i}", kind))
        recent = {a["session_id"]: a for a in host.sessions.conversation_activity(t + 19)}
        assert set(recent) == {"r-inj", "r-dm"} and recent["r-inj"]["last_at"] == t + 21, recent
        first = host.sessions.read(f"r-inj:{recent['r-inj']['last_user_message_id']}", turn=True)
        assert first["text"] == "user: a real synthetic question\n\nassistant: a real answer", first
        # Shared chats (`shared_session` in the origin) and threads are group chats: no authority, never read. A direct chat
        # with only the user, the CLI, the TUI and the Bot Chat stay the user's.
        from hermes_muse.kernel import Kernel
        from hermes_muse.surface import Surface
        surface_ = Surface(Kernel(home, adapter=host))
        with closing(sqlite3.connect(home / "state.db")) as db, db:
            for sid, source, origin in (("ok-discord", "discord", None), ("ok-slack", "slack", '{"chat_id": "D1"}'),
                                        ("ok-matrix", "matrix", '{"shared_session": false}'), ("ok-tui", "tui", None), ("ok-cli", "cli", None),
                                        ("r-matrix", "matrix", '{"shared_session": true}')):
                db.execute("INSERT INTO sessions (id, source, chat_type, origin_json, started_at) VALUES (?,?,'dm',?,?)",
                           (sid, source, origin, t))
                db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid) VALUES (?,'user',?,?,?)",
                           (sid, f"words in {sid}", t + 29, f"chats-{sid}"))
        private = (("ok-discord", "discord"), ("ok-slack", "slack"), ("r-dm", "telegram"), ("ok-matrix", "matrix"),
                   ("ok-cli", "cli"), ("ok-tui", "tui"), ("bot", "desktop"))
        refused = (("r-shared", "slack"), ("r-matrix", "matrix"), ("r-thread", "discord"))
        for sid, platform in private + refused:
            ok = (sid, platform) in private
            caller = {"kind": host.caller(session_id=sid, platform=platform), "session_id": sid}
            got = surface_.handle("muse_manage", {"action": "read", "data": {"kind": "status"}}, caller)
            assert (caller["kind"] == "user") is ok and got["ok"] is ok and (ok or got["code"] == "permission_denied"), \
                (sid, caller, got)
        # 1.0.31: Hermes's own deferred-call validator takes a good call and names field and legal values on a bad one.
        from tools.deferral import validate_deferred_call_args
        from hermes_muse.surface import tool_schema
        from tools.registry import registry
        registry.register(name="muse_manage", toolset="muse", schema=tool_schema("muse_manage"), handler=lambda a, **kw: "{}")
        assert validate_deferred_call_args("muse_manage", {"action": "read", "data": {"kind": "goal"}}) is None
        refused_kind = validate_deferred_call_args("muse_manage", {"action": "read", "data": {"kind": "review"}})
        refused_nested = validate_deferred_call_args("muse_manage", {"action": "goal_create", "data": {"title": "t", "criteria": "c", "research": "weekly"}})
        assert refused_nested and "arguments.data.research (type)" in refused_nested, refused_nested
        assert validate_deferred_call_args("muse_manage", {"action": "goal_create", "data": {"title": "t", "criteria": "c", "research": {"weekday": 1}}}) is None
        assert refused_kind and "arguments.data.kind (enum)" in refused_kind and "'review' is not one of ['status'" in refused_kind, refused_kind
        read_from = {t_["session_id"] for t_ in host.sessions.user_turns(t + 19)}
        assert {"ok-discord", "ok-slack", "ok-matrix", "ok-cli", "ok-tui", "r-dm"} <= read_from \
            and not {sid for sid, _ in refused} & read_from, read_from
        assert all(host.sessions.transcript_tail(sid, t) == [] for sid, _ in refused)
        for since in (t + 19, t + 22.5):  # the second starts between the injected prompt and its reply
            tail = [x["text"] for x in host.sessions.transcript_tail(None, since)]
            assert not {"REPLY TO CRON", "REPLY TO PROCESS", "shared words", "thread words"} & set(tail), (since, tail)
        assert [x["text"] for x in host.sessions.transcript_tail("r-inj", t + 19)] == ["a real synthetic question", "a real answer"]
        route = host.cron.private_route
        job = {"id": "j", "name": "muse-deliver"}
        with mock.patch.dict(os.environ, {"TELEGRAM_HOME_CHANNEL": "111", "DISCORD_HOME_CHANNEL": "333"}):
            for deliver, private in (
                    ("local", True), ("bot-chat", True), (["bot-chat", "local"], True), ("telegram:111", True), ("telegram", True),
                    ("bot-chat:otherprofile", False), ("telegram:-100222", False), ("telegram:555", False), ("telegram:999", False),
                    ("slack:G444", False), ("discord:333", False), ("discord", False), ("discord:#general", False),
                    ("room:team", False), ("all", False), ("origin", False), ("inbox", False), ("", False), (None, False),
                    ("bot-chat,telegram:-100222", False), ("unknownplatform", False)):
                assert route({**job, "deliver": deliver}) is private, (deliver, route({**job, "deliver": deliver}))
            with mock.patch.object(host_sessions, "reader", side_effect=sqlite3.OperationalError("locked")):
                assert route({**job, "deliver": "telegram:111"}) is None, "an unreadable host is not private and not a verdict"
        assert (("cron.scheduler_delivery", "_resolve_delivery_targets"),) in probe.host_imports(), "symbols probe must see it"
        # the two header formats companion._delivery recognises (the wrapper text is Hermes', so a reword must fail here, not quietly)
        import cron.scheduler_delivery as hermes_delivery
        wrapper = open(hermes_delivery.__file__, encoding="utf-8").read()
        assert '[Cronjob "{job_name}" output' in wrapper and '[Cron delivery: {_cron_display_name(job)}]' in wrapper, "delivery wrapper text changed"
        with closing(sqlite3.connect(home / "state.db")) as db:
            sql, args = activity_query(db, 0)
            columns = [column[0] for column in db.execute(sql, args).description]
            plan = " | ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, args))
        assert columns == ["id", "session_id", "role", "content", "timestamp", "display_kind"], columns
        assert "SEARCH s USING" in plan and "SCAN m" not in plan, plan
        empty = base / "empty-home"
        empty.mkdir()
        assert HostAdapter(empty).sessions.recent_outcomes(0) == [] and HostAdapter(empty).sessions.transcript_tail(None, 0) == []
        with closing(sqlite3.connect(home / "state.db")) as db:
            sql, args = outcomes_query(db, 0, 40)
            columns = [column[0] for column in db.execute(sql, args).description]
            plan = " | ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, args))
        assert columns == ["id", "content", "timestamp", "tool_name", "session_id"], columns
        assert "SEARCH s USING" in plan and "idx_messages_session " in plan and "SCAN m" not in plan, plan
        count = host.fault_count
        with mock.patch.object(host_sessions, "reader", side_effect=sqlite3.OperationalError("locked")):
            assert host.sessions.recent_outcomes(t - 3600) == []
        assert host.fault_count == count + 1 and host.faults[-1]["call"] == "sessions.recent_outcomes"
        ingress_contract()
        fence_contract()
        models_contract()
    lifecycle_hooks()
    print("PASS native_host_contract")


def ingress_contract():
    """K13-T24: the hook's call, the webhook event and route table as the installed Hermes builds them, and no handler
    at all while `ingest` is off (any handler changes Hermes's relay admission for everyone)."""
    import asyncio
    from hermes_cli.plugins import VALID_HOOKS
    from gateway.config import PlatformConfig
    from gateway.platforms.event import MessageEvent
    from gateway.platforms.webhook import WebhookAdapter
    from gateway.relay.ws_transport import _event_from_wire
    from gateway import run_inbound_hooks
    from hermes_muse import runtime
    from hermes_muse.host import ingress, resolve_home

    assert "pre_gateway_dispatch" in VALID_HOOKS
    # read, not imported: importing gateway.run starts the runtime's dependency bootstrap
    assert "def _adapter_for_source(self, source)" in Path(run_inbound_hooks.__file__).with_name("run.py").read_text(encoding="utf-8")
    adapter = WebhookAdapter(PlatformConfig(enabled=True, extra={"routes": {"ci": {}, "skilled": {"skills": ["x"]}}}))
    gateway = SimpleNamespace(_adapter_for_source=lambda source: adapter)

    def delivery(route, delivery_id):
        return MessageEvent(text="Synthetic build failed", source=adapter._admission_source(route, None, delivery_id),
                            message_id=delivery_id, allow_gateway_control=False)

    event = delivery("ci", "d1")
    seen = []

    async def invoke(name, **kwargs):
        seen.append((name, sorted(kwargs), kwargs["event"] is event))
        return [{"action": "skip", "reason": "muse_ingest"}]

    with mock.patch("hermes_cli.lifecycle.ainvoke_hook", invoke):
        hooks = run_inbound_hooks.GatewayInboundHooksMixin()
        assert asyncio.run(hooks._hm_pre_gateway_dispatch_hook(event, event.source)) is None, "skip must drop"
    assert seen == [("pre_gateway_dispatch", ["event", "gateway", "session_store"], True)], seen
    item = ingress.webhook_event(event, gateway)
    assert item and item["message_id"] == "d1" and item["platform"] == "webhook" and item["route_name"] == "ci", item
    assert ingress.webhook_event(delivery("ci", "d2"), gateway)["route_hash"] == item["route_hash"], "the chat id changes"
    assert ingress.webhook_event(delivery("skilled", "d3"), gateway) is None, "a route with skills stays Hermes's"
    relayed = _event_from_wire({"text": "hi", "source": {"platform": "telegram", "chat_id": "1", "chat_type": "dm"}})
    assert ingress.webhook_event(relayed, gateway) is None, "a relayed chat stays Hermes's"

    preferences = resolve_home() / "muse" / "PROACTIVE_PREFERENCES.md"
    preferences.parent.mkdir(parents=True, exist_ok=True)
    before = preferences.read_text() if preferences.exists() else None
    for header, on in (('{"ingest": false}', False), ('{"ingest": "yes"}', False), ('{"ingest": true}', True)):
        preferences.write_text(f"<!-- hermes-muse {header} -->\n")
        ctx = mock.MagicMock()
        ctx._load_abandoned = False
        with mock.patch.object(runtime, "upgrade"):  # registration only
            runtime.register(ctx, plugin_root=Path(__file__).resolve().parents[1])
        registered = [c.args[0] for c in ctx.register_hook.call_args_list]
        assert ("pre_gateway_dispatch" in registered) is on and "pre_llm_call" in registered, (header, registered)
    preferences.write_text(before) if before is not None else preferences.unlink()

def models_contract():
    """The model picker's source: Hermes still builds the picker payload with the arguments the Dashboard route passes."""
    from hermes_cli.inventory import build_models_payload, load_picker_context
    from hermes_muse.host import dashboard
    assert not inspect.signature(load_picker_context).parameters.keys() - {"config"}
    assert {"for_picker", "non_blocking_catalogs", "probe_custom_providers", "probe_current_custom_provider"} \
        <= set(inspect.signature(build_models_payload).parameters)
    seen = {}
    with mock.patch("hermes_cli.inventory.build_models_payload", lambda ctx, **kw: seen.update(kw) or {
            "providers": [{"slug": "p", "name": "P", "models": ["m"], "total_models": 1, "api_url": "x"}], "provider": "p", "model": "m"}):
        out = dashboard.model_options("native-contract-home")
    assert seen == {"for_picker": True, "non_blocking_catalogs": True, "probe_custom_providers": False,
                    "probe_current_custom_provider": False}, seen
    assert out == {"providers": [{"id": "p", "label": "P", "current": False, "models": ["m"], "total": 1}],
                   "main": {"provider": "p", "model": "m"}}, out


def fence_contract():
    """K13-T25: the host honours a pre_tool_call block, gives a cron run the task id and identity the fence reads,
    names its read tools as the fence does, and an MCP readOnlyHint is proof only from a trusted server."""
    from cron.execution_identity import CronExecution
    from cron import scheduler
    from hermes_cli import plugins
    from tools.mcp.models import _store
    from tools.mcp.schema import mcp_prefixed_tool_name
    from hermes_muse.host import HostAdapter, resolve_home
    from hermes_muse.host.probe import tool_fence
    from hermes_muse.host.sessions import job_of_task
    from hermes_muse.kernel import fence

    assert {"job_id", "job_name", "execution_id"} <= set(CronExecution.__dataclass_fields__)
    source = Path(scheduler.__file__).read_text(encoding="utf-8")
    assert 'f"cron:{job_id}:{' in source and job_of_task("cron:abc:def") == "abc"
    registered = "".join(p.read_text(encoding="utf-8") for p in Path(plugins.__file__).parents[1].glob("tools/**/*.py"))
    assert all(f'"{name}"' in registered for name in fence.READ | fence.WEB | fence.LOOKUP), sorted(
        name for name in fence.READ | fence.WEB | fence.LOOKUP if f'"{name}"' not in registered)
    block = lambda *a, **kw: [{"action": "block", "message": "synthetic refusal"}]
    with mock.patch("hermes_cli.lifecycle.invoke_hook", block):
        assert plugins.get_pre_tool_call_block_message("terminal", {}, task_id="cron:a:b") == "synthetic refusal"

    adapter = HostAdapter(resolve_home())
    name = mcp_prefixed_tool_name("mail-server", "search_mail")
    write = mcp_prefixed_tool_name("mail-server", "send_mail")
    hints = {("mail-server", None): {"search_mail": True, "send_mail": False}}
    with mock.patch.dict(_store.tool_server_names, {name: "mail-server", write: "mail-server"}), \
            mock.patch.dict(_store.tool_read_only_hints, hints), \
            mock.patch.object(_policy_module(), "_resolve_server_key", lambda server, *a, **kw: (server, None)):
        with mock.patch.object(_policy_module(), "_untrusted", lambda server: False):
            assert adapter.tool_info.read_only(name) is True and adapter.tool_info.read_only(write) is False
        with mock.patch.object(_policy_module(), "_untrusted", lambda server: True):
            assert adapter.tool_info.read_only(name) is False, "an untrusted server's hint proves nothing"
    assert adapter.tool_info.read_only("mcp__unknown__tool") is False and adapter.tool_info.read_only("terminal") is False
    assert tool_fence(adapter)["status"] == "ok", tool_fence(adapter)


def _policy_module():
    from tools.mcp import policy
    return policy

if __name__ == "__main__":
    main()
