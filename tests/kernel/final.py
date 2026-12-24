"""Kernel acceptance parts: final (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def a3_a10(kernels):
    missing = []
    for k in kernels:
        db = sqlite3.connect(k.store.path)
        from hermes_muse.kernel.store import MACHINES
        for kind, m in MACHINES.items():
            for state in m.ttl:
                missing += db.execute("SELECT id FROM entity WHERE kind=? AND state=? AND deadline IS NULL", (kind, state)).fetchall()
        db.close()
    check("A3 every non-terminal entity has a deadline", not missing, {"missing": missing})
    hits = sum(len(p.findall(text)) for text in SEEN_TEXT for p, _ in SECRETS[1:])
    hits += sum(len(re.findall(r"(?:hunter2xyz)", text)) for text in SEEN_TEXT)
    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, (list, dict)):
            for v in value.values() if isinstance(value, dict) else value:
                yield from strings(v)
    biggest = max(len(x) for text in SEEN_TEXT for x in strings(json.loads(text)))
    check("A10 nothing handed to the model holds a credential pattern; no single text field > 12k chars",
          hits == 0 and biggest <= 12000, {"credential_hits": hits, "largest_item_chars": biggest, "payloads": len(SEEN_TEXT)})

def part_native(base):
    try:
        from hermes_state import SessionDB
    except ImportError:
        print("NATIVE SKIP hermes-agent not importable (set PYTHONPATH to hermes-agent)")
        return
    home = base / "native"
    (home / "workspace").mkdir(parents=True)
    (home / "config.yaml").write_text("timezone: UTC\nplugins:\n  enabled: [hermes-muse]\n")
    # Newer runtimes skip the fixture's plugin config when user config is ignored, so do not set it here.
    os.environ.pop("HERMES_IGNORE_USER_CONFIG", None)
    os.environ.update(HERMES_HOME=str(home))
    SessionDB(db_path=home / "state.db").close()
    import time
    now = time.time()
    db = sqlite3.connect(home / "state.db")
    for sid, source in (("chat", "cli"), ("once", "oneshot"), ("odd", "local")):
        db.execute("INSERT INTO sessions (id, source, chat_type, title, started_at) VALUES (?,?,?,?,?)", (sid, source, "dm", None, now - 60))
    for i, (sid, text) in enumerate((("chat", "Plan the trip; token: zq81kd0"), ("once", "Reply only OK"), ("odd", "legacy"))):
        db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid) VALUES (?,?,?,?,?)",
                   (sid, "user", text, now - 30 + i, f"u{i}"))
    db.commit()
    db.close()
    k = Kernel(home)
    db = sqlite3.connect(home / "state.db")
    db.execute("INSERT INTO sessions (id, source, chat_type, title, session_key, started_at) VALUES (?,?,?,?,?,?)",
               ("bot", "cli", "dm", "Bot Chat", "agent:local:bot", now - 90))
    db.commit()
    db.close()
    check("NATIVE Bot Chat carries its gateway route key",
          [(c["id"], c["session_key"], c["superseded"]) for c in k.adapter.sessions.bot_chats()] == [("bot", "agent:local:bot", 0)],
          list(k.adapter.faults)[-2:])
    db = sqlite3.connect(home / "state.db")  # an older row of the same route, then a newer conversation on it
    for (index,) in db.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='sessions' "
                               "AND sql LIKE '%UNIQUE%title%'").fetchall():
        db.execute(f"DROP INDEX {index}")  # Hermes keeps titles unique today; the dedupe does not lean on it
    db.execute("INSERT INTO sessions (id, source, chat_type, title, session_key, started_at) VALUES (?,?,?,?,?,?)",
               ("bot-old", "cli", "dm", "Bot Chat", "agent:local:bot", now - 900))
    db.commit()
    deduped = [(c["id"], c["superseded"]) for c in k.adapter.sessions.bot_chats()]
    db.execute("INSERT INTO sessions (id, source, chat_type, title, session_key, started_at) VALUES (?,?,?,?,?,?)",
               ("after-new", "cli", "dm", None, "agent:local:bot", now - 30))
    db.commit()
    moved = [(c["id"], c["superseded"]) for c in k.adapter.sessions.bot_chats()]
    db.execute("DELETE FROM sessions WHERE id IN ('bot-old', 'after-new')")
    db.commit()
    db.close()
    check("NATIVE Bot Chat rows are one per route key, and a newer conversation on the route is told",
          deduped == [("bot", 0)] and moved == [("bot", 1)], (deduped, moved))
    from gateway.plugin_cards import DISPLAY_KIND, model_line
    db = sqlite3.connect(home / "state.db")  # a posted card is stored as a user row nobody typed
    db.execute("INSERT INTO messages (session_id, role, content, timestamp, message_uid, display_kind) VALUES (?,?,?,?,?,?)",
               ("bot", "user", model_line("hermes-muse", "notice-1"), now - 5, "card", DISPLAY_KIND))
    db.commit()
    db.close()
    k.tick()
    signals = k.store.query("signal")
    packet = k.build_packet("intake")
    page = k.read(packet["id"], packet["items"][0]["ref"]) if packet["items"] else {}
    probe = {p["name"]: p for p in k.adapter.probe(captured_sources=intake.captured_sources(k.store, now - D))}
    check("NATIVE intake via HostAdapter: only the cli turn, redacted; unclassified 'local' reported by probe",
          [s["payload"]["source"] for s in signals] == ["cli"] and "zq81kd0" not in json.dumps(packet) + json.dumps(page)
          and page.get("available") and probe["signal_purity"]["status"] == "degraded" and "local" in probe["signal_purity"]["detail"],
          {"signals": len(signals), "purity": probe["signal_purity"]["detail"]})
    notice = notifier.draft(k, text="Native delivery check", priority="urgent", upstream_id="gmail:message:native1",
                            title="Native", now=now)
    job = k.adapter.cron.ensure("deliver", schedule="*/10 * * * *", entry=ROOT / "cron_entry.py", deliver="bot-chat", no_agent=True)
    claimed = notifier.claim(k, job, "native-run", now)
    sent = k.store.get(notice["id"])
    check("NATIVE delivery: claimed for the muse-deliver run; its receipt is read from that job (not run: sending)",
          [e["id"] for e in claimed] == [notice["id"]] and sent["state"] == "sending" and sent["payload"]["job_id"] == job["id"]
          and k.adapter.deliver.receipt(job["id"], "native-run")["status"] == "sending",
          {"state": sent["state"], "faults": list(k.adapter.faults)[-2:]})
