"""Kernel acceptance parts: delivery (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_recheck(base):
    """K13-T4: the final check before a model-written notice is sent: off, shadow, on, and every timeout path."""
    from hermes_muse.health import invariants as inv
    from hermes_muse.kernel import candidates, recheck
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    seq = [0]

    def world(name, mode="on", tail=()):
        (base / name).mkdir()
        clock = [day + 10 * H]
        host = FakeHost(lambda: clock[0])
        host.sessions.transcript_tail = lambda session_id, since, limit=5: None if tail is None else list(tail)
        off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "recheck": mode}
        return Kernel(make_home(base / name, off), adapter=host, clock=lambda: clock[0]), clock

    def add(k, now, model=True, kind="tell", contract=None, **extra):
        seq[0] += 1
        extra.setdefault("notice_key", f"src:check-{seq[0]}")
        extra.setdefault("sources", [f"https://example.org/{seq[0]}"])
        return notifier.draft(k, text=f"Gate notice {seq[0]}: it has been closed all morning https://example.org/{seq[0]}", title=f"N{seq[0]}", kind=kind,
                              contract={"urgent_reason": "synthetic harm", **(contract or {})}, evidence=["o1"],
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"} if model else None, now=now, **extra)

    def claim(k, now):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}-{seq[0]}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def reasons(k, e):
        return [d["reason"] for d in candidates.decisions_of(k.store, e["id"])]

    def verdict(k, packet, e, verdict="send", reason="still_true", **extra):
        return k.submit(packet["id"], [{"notice_ref": e["id"], "verdict": verdict, "reason": reason, **extra}])[0]

    def p(k, e):
        return k.store.get(e["id"])["payload"]

    k, clock = world("off", "off")
    plain = add(k, clock[0])
    before = k.store.get(plain["id"])
    off_packet, off_tick = k.build_packet("recheck"), k.tick()
    unchanged = k.store.get(plain["id"]) == before
    check("K13-T4 off: no packet, no model, no decision, and delivery as before",
          off_packet["id"] is None and unchanged and off_tick.get("rechecks") == 0 and claim(k, clock[0]) == [plain["id"]]
          and not [r for r in reasons(k, plain) if r.startswith("recheck")], [off_packet["id"], off_tick.get("rechecks")])

    k, clock = world("shadow", "shadow")
    a = add(k, clock[0])
    packet = k.build_packet("recheck")
    result = verdict(k, packet, a, "suppress", "not_worth_interrupting")
    k.submit(packet["id"], [])
    check("K13-T4 shadow logs the verdict and changes nothing that is delivered",
          result["result"] == "logged" and k.store.get(a["id"])["state"] == "scheduled" and reasons(k, a) == ["recheck_suppressed"]
          and candidates.decisions_of(k.store, a["id"])[0]["stage"] == "shadow" and k.build_packet("recheck")["id"] is None
          and claim(k, clock[0]) == [a["id"]], [result, reasons(k, a)])

    k, clock = world("on", tail=[{"ref": "s1:1", "role": "user", "at": day + 11 * H, "text": "Already booked it"}])
    a, urgent, code = add(k, clock[0]), add(k, clock[0], priority="urgent"), add(k, clock[0], model=False)
    clock[0] += 60
    first = claim(k, clock[0])
    packet = k.build_packet("recheck")
    entry = packet["items"][0]
    check("K13-T4 on: urgent and code notices go at once; a model notice waits and is offered with its delta",
          sorted(first) == sorted([urgent["id"], code["id"]]) and "recheck_pending" in reasons(k, a)
          and [i["ref"] for i in packet["items"]] == [a["id"]] and entry["delta"]["transcript_tail"][0]["ref"] == "s1:1"
          and "s1:1" in entry["delta"]["delta_refs"] and urgent["id"] in entry["delta"]["delta_refs"]
          and set(packet["schema"]) == {"recheck"} and p(k, a)["recheck_packet"] == packet["id"]
          and k.build_packet("recheck")["id"] == packet["id"], {"first": first, "items": packet["items"]})
    bad = verdict(k, packet, a, "revise", text="See https://evil.example.org/x")
    bad_media = verdict(k, packet, a, "revise", text="Gate notice\nMEDIA:/etc/passwd")
    bad_time = verdict(k, packet, a, "defer", defer_until="2030-01-01T00:00:00Z")
    revised_ = verdict(k, packet, a, "revise", text="Gate closed, token: abc123456 " + p(k, a)["sources"][0])
    again = verdict(k, packet, a, "suppress", "duplicate")
    check("K13-T4 revise cannot add a link or attachment; the first settled verdict wins and delivers the redacted text",
          "error" in bad and "error" in bad_media and "error" in bad_time and revised_["result"] == "revised"
          and again["result"] == "existing" and "abc123456" not in p(k, a)["text"] and claim(k, clock[0]) == [a["id"]]
          and "recheck_revised" in reasons(k, a), [bad, bad_media, bad_time, revised_, again])

    k, clock = world("handled", tail=[{"ref": "s1:1", "role": "user", "at": day + 11 * H, "text": "Done"}])
    a, b, c = add(k, clock[0]), add(k, clock[0] + 1), add(k, clock[0] + 2)
    packet = k.build_packet("recheck")
    uncited = verdict(k, packet, a, "suppress", "already_handled", delta_ref="made-up")
    cited = verdict(k, packet, b, "suppress", "already_handled", delta_ref="s1:1")
    injected = verdict(k, packet, c, "suppress", "untrusted_instruction")
    check("K13-T4 already_handled needs a real delta ref, else it only defers; a cited one and an injection withdraw",
          uncited["result"] == "deferred" and reasons(k, a)[-1] == "recheck_uncited" and k.store.get(a["id"])["state"] == "scheduled"
          and cited["result"] == injected["result"] == "suppressed" and k.store.get(b["id"])["state"] == "withdrawn"
          and reasons(k, c) == ["recheck_suppressed"], [uncited, cited, injected])

    k, clock = world("timeout")
    news, ask = add(k, clock[0]), add(k, clock[0], kind="ask")
    packet = k.build_packet("recheck")
    clock[0] += recheck.TIMEOUT - 1
    early = k.tick()["rechecks"]
    clock[0] += 1
    fired = k.tick()["rechecks"]
    deferred, late = p(k, news), verdict(k, packet, news, "suppress", "duplicate")
    check("K13-T4 timeout: the awaited question goes out unchecked and logged, news is deferred, a late verdict is ignored",
          early == 0 and fired == 2 and reasons(k, ask)[-1] == "recheck_fallback" and claim(k, clock[0]) == [ask["id"]]
          and deferred["next_eligible"] == clock[0] + recheck.TIMEOUT_DEFER and reasons(k, news)[-1] == "recheck_timeout"
          and late["result"] == "existing" and k.store.get(news["id"])["state"] == "scheduled", [early, fired, late])
    sent = []
    for _ in range(40):  # the job never answers
        clock[0] += 300
        k.tick()
        k.build_packet("recheck")
        sent += claim(k, clock[0])
    check("K13-T4 a job that never answers delays a notice but cannot lose it or hold it forever",
          sent == [news["id"]] and "recheck_fallback" in reasons(k, news), [sent, reasons(k, news), clock[0] - day])

    k, clock = world("missing")
    a = add(k, clock[0])
    sent, at = [], None
    for _ in range(40):  # no recheck job at all: nothing is ever offered
        clock[0] += 600
        k.tick()
        got = claim(k, clock[0])
        sent, at = sent + got, at or (got and clock[0])
    stalled = inv.recheck_stalled(k.store, None, clock[0])
    check("K13-T4 without the job the notice is still sent, logged, and Health reports recheck_stalled",
          sent == [a["id"]] and at - (day + 10 * H) <= 2 * H and stalled["level"] == "medium"
          and inv.recheck_stalled(k.store, {"enabled": True}, clock[0] + 2 * D)["level"] == "ok"
          and "recheck_fallback" in reasons(k, a), [sent, stalled])

    k, clock = world("defers")
    a = add(k, clock[0], contract={"type": "alert"})
    outcomes = []
    for _ in range(3):
        packet = k.build_packet("recheck")
        until = datetime.fromtimestamp(clock[0] + H, UTC).isoformat()
        outcomes.append(verdict(k, packet, a, "defer", "user_active", defer_until=until)["result"])
        clock[0] += H if outcomes[-1] == "deferred" else 600  # the next deliver run; an old approval no longer counts
    check("K13-T4 a model cannot defer forever: after two defers the notice is let through",
          outcomes == ["deferred", "deferred", "approved"] and claim(k, clock[0]) == [a["id"]], outcomes)

    k, clock = world("again")
    a = add(k, clock[0])
    packet = k.build_packet("recheck")
    verdict(k, packet, a)
    clock[0] += D + H  # evidence stale: patrol re-verifies it, so the approval no longer covers it
    notifier.decide(k, {"kind": "notice", "ref": a["id"]}, "send", now=clock[0])
    fired = k.tick()["rechecks"]  # the old offer says nothing about the new evidence
    held = claim(k, clock[0])
    second = k.build_packet("recheck")
    check("K13-T4 a re-verified notice is checked again, and an unreadable transcript only leaves its field out",
          fired == 0 and held == [] and [i["ref"] for i in second["items"]] == [a["id"]], [fired, held, second["items"]])
    k, clock = world("unreadable", tail=None)
    a = add(k, clock[0])
    k.store.set_meta("live_turn", {"abc": {"at": clock[0]}})
    busy = k.build_packet("recheck")
    later = p(k, a)["next_eligible"]
    clock[0] += 601
    free = k.build_packet("recheck")
    check("K13-T4 a live turn defers an ordinary notice; an unreadable host omits the transcript",
          busy["id"] is None and later == clock[0] - 601 + 600 and reasons(k, a) == ["active_user"]
          and "transcript_tail" not in free["items"][0]["delta"], [busy["id"], reasons(k, a)])

    k, clock = world("chatting")
    a = add(k, clock[0])
    offered = []
    for _ in range(3):  # the user is in a turn whenever the job runs
        k.store.set_meta("live_turn", {"abc": {"at": clock[0]}})
        offered.append(bool(k.build_packet("recheck")["id"]))
        clock[0] += 601
    check("K13-T23 a user who chats all day holds a notice twice at most; the model's two defers are untouched",
          offered == [False, False, True] and p(k, a)["recheck_busy"] == 2 and not p(k, a).get("recheck_defers"),
          [offered, reasons(k, a)])
    return k


def part_usage(base):
    """K13-T23: the live-turn mark, what Muse's own cron runs cost, the daily token budget and the usage probe."""
    from hermes_muse import entry
    from hermes_muse.kernel import funnel, recheck, usage
    from hermes_muse.kernel.store import Store
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    host.caller = lambda session_id="", **kw: {"c": "cron", "g": "group"}.get(session_id[0], "user")
    owned_job = {"j-patrol": {"script": "hermes-muse/hermes-muse-proactive-watch.py"}, "j-intake": {"script": "hermes-muse/hermes-muse-memory-upkeep.py"}}
    host.cron.jobs = lambda: dict(owned_job)
    asked, answer = [], [None]
    host.account = SimpleNamespace(windows=lambda *a: asked.append(a) or answer[0])
    k = Kernel(base / "usage", adapter=host, clock=lambda: clock[0])
    k.store.meta("x")  # opened
    running = [None]
    hk = hooks.Hooks(k, clock=lambda: clock[0], execution=lambda: running[0])
    hk.tick_soon = lambda: None
    marks = lambda: k.store.meta("live_turn") or {}

    hk.pre_turn(session_id="s-one", platform="cli")
    hk.pre_turn(session_id="s-two", platform="cli")
    hk.pre_turn(session_id="c-run", platform="cli")
    hk.pre_turn(session_id="g-room", platform="cli")
    two = marks()
    hk.turn_end(session_id="s-one", turn_id="t1", interrupted=True)
    one_left = marks()
    hk.post_turn(session_id="s-two", platform="cli")
    hk.close()
    check("K13-T23 only the user's own turns are marked, by hash and time; each clears its own mark",
          sorted(two) == sorted(map(recheck.live_key, ("s-one", "s-two"))) and all(set(m) == {"at"} for m in two.values())
          and list(one_left) == [recheck.live_key("s-two")] and marks() == {}, [two, one_left, marks()])
    hk = hooks.Hooks(k, clock=lambda: clock[0], execution=lambda: running[0])
    hk.pre_turn(session_id="s-crash", platform="cli")
    clock[0] += recheck.LIVE_TURN_TTL + 1
    hk.pre_turn(session_id="s-next", platform="cli")
    check("K13-T23 a crashed turn's mark expires and is dropped by the next write",
          list(marks()) == [recheck.live_key("s-next")], marks())

    blocker = sqlite3.connect(k.store.path, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        fresh = hooks.Hooks(Kernel(base / "usage", adapter=host, clock=lambda: clock[0]), clock=lambda: clock[0])
        started = time.monotonic()
        fresh.pre_turn(session_id="s-busy", platform="cli")
        fresh.turn_end(session_id="s-busy")
        took = time.monotonic() - started
    finally:
        blocker.rollback()
    check("K13-T23 a busy Store writer neither breaks nor stalls a turn, even the first of a process", took < 1, took)

    say = {"input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 100, "cache_write_tokens": 1, "total_tokens": 116,
           "raw_usage": "SECRET"}
    hk.post_api(usage=say, provider="p")  # a user's turn: no cron execution
    running[0] = SimpleNamespace(job_id="someone-else", execution_id="e0")
    hk.post_api(usage=say, provider="p")
    check("K13-T23 users' turns and other cron jobs are not counted", k.store.meta("usage") is None, k.store.meta("usage"))
    running[0] = SimpleNamespace(job_id="j-patrol", execution_id="e1")
    hk.post_api(usage=say, provider="p", response={"content": "SECRET"}, assistant_message="SECRET")
    blocker.execute("BEGIN IMMEDIATE")
    hk.post_api(usage=None, provider="p")  # kept while the Store is busy
    blocker.rollback()
    blocker.close()
    hk.turn_end(session_id="c-run")
    hk.turn_end(session_id="c-run")
    day = k.store.meta("usage")[datetime.fromtimestamp(clock[0], UTC).date().isoformat()]
    check("K13-T23 a Muse run's requests are counted once, numbers only, with no probe unless opted in",
          day == {"patrol": {"requests": 2, "input": 10, "output": 5, "cache_read": 100, "cache_write": 1, "total": 116}}
          and "SECRET" not in json.dumps(k.store.meta("usage")) and asked == [], [day, asked])
    k.store.set_meta("usage", {**k.store.meta("usage"), "2026-01-01": {"patrol": {"total": 1}}})
    hk.post_api(usage=say)
    hk.turn_end()
    funnel.rollup(k, clock[0])
    r = funnel.report(k.store, clock[0], 7)
    check("K13-T23 counts older than 90 days are pruned; the funnel shows requests and tokens per job",
          "2026-01-01" not in k.store.meta("usage") and r["usage"]["patrol"]["total"] == 232
          and r["usage"]["patrol"]["requests"] == 3 and any("usage" in v for v in r["daily"].values()), r.get("usage"))

    prefs = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
    prefs.write_bytes(render({"token_daily_max": 200, "usage_probe": True}, ""))
    k.tick()
    blocked = {key: entry.output(k, key).get("reason") for key in ("proactive-watch", "weekly-governance-review", "watch-x",
                                                                   "memory-upkeep")}
    held = invariants.circuit_breaker(k.store, clock[0])
    check("K13-T23 over the daily budget no new agent run starts, except intake and weekly, and Health says which",
          all(blocked[n] == "daily token budget reached" for n in ("proactive-watch", "watch-x"))
          and all(blocked[n] != "daily token budget reached" for n in ("memory-upkeep", "weekly-governance-review"))
          and held["level"] == "medium" and "daily token budget reached" in held["detail"] and "patrol" in held["detail"]
          and "intake, the weekly report, reminders and delivery continue" in held["detail"], [blocked, held])
    clock[0] += D
    k.tick()
    check("K13-T23 the budget resets at local midnight",
          not usage.over(k, clock[0]) and invariants.circuit_breaker(k.store, clock[0])["level"] == "ok"
          and "agent jobs" not in k.store.meta("circuit"), k.store.meta("circuit"))

    def run(execution_id):
        running[0] = SimpleNamespace(job_id="j-patrol", execution_id=execution_id)
        hk.post_api(usage=say, provider="openrouter", base_url="https://example.invalid/v1")
        hk.turn_end()
        [t.join() for t in threading.enumerate() if t.name == "muse-usage-probe"]
        return k.store.meta("usage_probe")

    unknown = run("e2")
    throttled = run("e3")
    clock[0] += usage.PROBE_EVERY + 1
    wins = [{"label": "Session", "used_percent": 100.0, "reset_at": None}]
    answer[0] = {"windows": wins}
    known = run("e4")
    check("K13-T23 the probe asks at most once in 6 hours, from a Muse run only, and a failure is unknown",
          len(asked) == 2 and asked[0] == ("openrouter", "https://example.invalid/v1") and unknown == throttled
          and unknown["available"] is None and known["available"] is True and known["windows"] == wins, [asked, unknown, known])

    k.store.set_meta("usage_probe", None)
    owned_job.clear()
    old = hooks.Hooks(k)  # a Hermes without current_cron_execution
    old.post_api(usage=say)
    old.turn_end(session_id="c-run")
    check("K13-T23 without the host's cron identity nothing is counted and nothing fails", not old.pending, old.pending)

    answer[0] = {"error": "ConnectError"}
    owned_job["j-patrol"] = {"script": "hermes-muse/hermes-muse-proactive-watch.py"}
    clock[0] += usage.PROBE_EVERY + 1
    k.store.set_meta("usage_probe", known)
    failed = run("e5")
    check("K13-T23 a failed probe keeps the last good windows and records the attempt and the failure",
          failed == {**known, "at": clock[0], "failed": True, "reason": "ConnectError"}, [known, failed])
    answer[0] = {"unsupported": True}
    clock[0] += usage.PROBE_EVERY + 1
    plain = run("e6")
    check("S12 a provider Hermes has no usage source for is recorded as not available, with no failure and no windows",
          plain == {"at": clock[0], "available": False, "provider": "openrouter", "windows": []}, plain)

    import sys
    import types
    from hermes_muse.host import HostAdapter
    from hermes_muse.host.usage import Account
    saved = {n: sys.modules.get(n) for n in ("agent", "agent.account_usage", "agent.account_usage_cache")}
    old_fetch = types.ModuleType("agent.account_usage")  # an older Hermes: no has_account_usage, no on_error
    old_fetch.fetch_account_usage = lambda provider, base_url=None, read_only=False: types.SimpleNamespace(
        unavailable_reason=None, windows=[types.SimpleNamespace(label="5h", used_percent=7, reset_at=None)])
    sys.modules.update({"agent": types.ModuleType("agent"), "agent.account_usage": old_fetch})
    sys.modules.pop("agent.account_usage_cache", None)
    try:
        older = Account(HostAdapter(k.home)).windows("openrouter")
    finally:
        for n, m in saved.items():
            sys.modules.pop(n, None)
            if m:
                sys.modules[n] = m
    check("S12 an older Hermes without has_account_usage or on_error still reads the windows instead of a host_error",
          older == {"windows": [{"label": "5h", "used_percent": 7, "reset_at": None}]}, older)

    raised, host.caller = [], lambda session_id="", **kw: "user"
    for sid in (5, b"x", ["a"]):
        try:
            hk.pre_turn(session_id=sid, platform="cli")
        except Exception as exc:
            raised.append(repr(exc))
    check("K13-T23 a session id of the wrong type never raises out of pre_llm_call", not raised, raised)

    (k.home / "muse" / "migrating.json").write_text(json.dumps({"at": clock[0]}))
    hk.pending = {("2026-01-01", "patrol"): {"requests": 3}}
    hk.flush(1)
    (k.home / "muse" / "migrating.json").unlink()
    check("K13-T23 counts are kept while a migration marker exists", hk.pending == {("2026-01-01", "patrol"): {"requests": 3}},
          str(hk.pending))

    cap = lambda: invariants.token_cap(k.store, clock[0])["level"]
    k.tick()
    clock[0] += 2 * D + 1
    k.tick()
    silent_cap = cap()
    usage.record(k.store, {("2026-01-01", "patrol"): {"total": 0, "requests": 1}}, clock[0], UTC, 1)
    zero = cap()
    usage.record(k.store, {("2026-01-01", "patrol"): {"total": 5}}, clock[0], UTC, 1)
    counted = cap()
    clock[0] += 2 * D + 1
    prefs.write_bytes(render({"token_daily_max": None}, ""))
    k.tick()
    check("K13-T23 a cap with nothing counted for 2 days is a low Health item; counting or no cap clears it",
          [silent_cap, zero, counted, cap()] == ["low", "low", "ok", "ok"] and invariants.token_cap in invariants.STORE_CHECKS,
          [silent_cap, zero, counted, cap()])

    fresh_db = base / "race.db"
    other = sqlite3.connect(fresh_db, isolation_level=None, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")  # another process creating the same new file
    release = threading.Timer(0.3, other.rollback)
    release.start()
    try:
        Store(fresh_db).set_meta("x", 1)
        outcome = "opened"
    except sqlite3.OperationalError as exc:
        outcome = str(exc)
    release.join()
    other.close()
    check("K13-T23 first creation waits for another creator instead of failing", outcome == "opened", outcome)
    return k


def part_artifacts(base):
    """K13-T6: prepared files: written and hashed by code, announced only while intact, removed when never sent."""
    from hermes_muse.kernel import artifacts, candidates, records
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    k = Kernel(make_home(base, {"ordinary_per_day": None, "time_sensitive_per_day": None, "blocked_topics": ["crypto"]}),
               adapter=host, clock=lambda: clock[0])
    ready = {"kind": "options", "title": "Flights", "body": "Two fares. password: hunter2xyz", "decision_needed": "Pick a fare",
             "options": [{"label": "Morning", "verification": "checked on the airline page"},
                         {"label": "Evening", "verification": "unverified"}]}

    def submit(upstream, verdict="send", **result):
        packet = k.build_packet("patrol")
        ref = k.observe(packet["id"], "mail:work", [{"upstream_id": upstream, "title": upstream, "url": f"https://example.org/{upstream}"}])["items"][0]["ref"]
        return k.submit(packet["id"], [{"candidate_ref": ref, "verdict": verdict, "text": f"Prepared {upstream}", **result}])[0]

    def files():
        return sorted((k.home / "muse" / "artifacts").glob("*.md"))

    def claim():
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{clock[0]}", clock[0])
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, clock[0])
        return {e["id"]: e for e in out}

    bad = [submit(f"bad-{i}", prepared=value) for i, value in enumerate((
        {**ready, "kind": "purchase"}, {**ready, "body": "x" * 8001}, {**ready, "options": ready["options"][:1]},
        {**ready, "decision_needed": ""}, "text"))] + [submit("bad-skip", "skip", prepared=ready)]
    check("K13-T6 a malformed prepared result, or one on a skip, is a per-item error that writes no file and no notice",
          all("error" in r for r in bad) and not files() and not k.store.query("notice"), bad)

    first = submit("trip", type="prepared", prepared=ready)
    n = k.store.get(first["notice"])
    meta = n["payload"]["artifact"]
    raw = (k.home / "muse" / meta["path"]).read_bytes()
    check("K13-T6 the file is written once, redacted and hashed, and goes with the notice as its attachment",
          n["state"] == "scheduled" and n["payload"]["attachment"] == meta["path"] == artifacts.path(n["natural_key"])
          and meta["sha256"] == __import__("hashlib").sha256(raw).hexdigest() and meta["bytes"] == len(raw)
          and meta["state"] == "attached" and b"hunter2xyz" not in raw and b"Nothing has been sent" in raw
          and n["payload"]["decision_needed"] == "Pick a fare"
          and notifier.message([n]).endswith("File: " + meta["path"])
          and notifier.message([n], home=k.home, media_ok=True).endswith(f"MEDIA:{k.home / 'muse' / meta['path']}"), meta)
    again = submit("trip", prepared={**ready, "body": "Something else"})
    check("K13-T6 the same event again keeps the notice and its file unchanged",
          again["notice"] == n["id"] and (k.home / "muse" / meta["path"]).read_bytes() == raw and len(files()) == 1, again)
    sent = claim()
    k.tick()
    records.feedback(k, k.store.get(n["id"]), "useful", now=clock[0])
    check("K13-T6 a delivered file stays and is marked acted_on when the user finds it useful",
          n["id"] in sent and (k.home / "muse" / meta["path"]).exists() and k.store.get(n["id"])["payload"]["artifact"]["state"] == "acted_on")

    gated = submit("coin", prepared=ready, topic="crypto")
    k.tick()
    check("K13-T6 the file of a notice that will never be sent is removed; a delivered one is not",
          gated["state"] == "withdrawn" and len(files()) == 1 and k.store.get(gated["notice"])["payload"]["artifact"]["state"] == "expired",
          [gated, [f.name for f in files()]])

    clock[0] += 60
    changed, gone = submit("hotel", prepared=ready), submit("train", prepared=ready)
    paths = [k.store.get(r["notice"])["payload"]["artifact"]["path"] for r in (changed, gone)]
    (k.home / "muse" / paths[0]).write_text("edited", encoding="utf-8")
    (k.home / "muse" / paths[1]).unlink()
    out = claim()
    told = [out.get(r["notice"]) for r in (changed, gone)]
    check("K13-T6 a changed or missing file is not announced: the notice still goes, without it, saying so, and logged",
          all(e and e["payload"]["attachment"] is None and e["payload"]["artifact"]["state"] == "missing"
              and artifacts.UNVERIFIED in e["payload"]["text"] and "File:" not in notifier.message([e])
              and "artifact_missing" in [d["reason"] for d in candidates.decisions_of(k.store, e["id"])] for e in told),
          [e and e["payload"].get("artifact") for e in told])

    (base / "surface").mkdir()
    from hermes_muse import surface as s, views
    s_ = s.Surface(k)
    hex_ = Path(meta["path"]).stem
    shown = s_.muse_manage_read({"kind": "artifact", "id": hex_}, {})
    page = views.Views(k.home).article("artifact", hex_)
    refused = []
    for wrong in ("../AGENTS", "zz"):
        for fn in (lambda: s.content_path("artifact", wrong), lambda: views.Views(k.home).article("artifact", wrong)):
            try:
                fn()
            except (ValueError, views.NotFound):
                refused.append(wrong)
    gone_ = s_.muse_manage_forget({"kind": "artifact", "id": hex_, "expected_revision": shown["revision"]}, {})
    check("K13-T6 the user reads and forgets a prepared file; it cannot be written and no other path is readable",
          "Two fares" in shown["body"] and "Two fares" in page["body"] and len(refused) == 4 and "artifact" not in s.WRITABLE
          and gone_["result"] == "deleted" and not (k.home / "muse" / meta["path"]).exists(), [refused, gone_])
    return k


def part_funnel(base):
    """K13-T11: the funnel, its daily rollup, shadow mode and the cost breaker."""
    from hermes_muse.kernel import candidates, funnel
    day = datetime(2026, 11, 9, tzinfo=UTC).timestamp()
    clock = [day + 10 * H]
    host = FakeHost(lambda: clock[0])
    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    on = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "daily_max": None, "min_gap_minutes": 0, "bundle_max": 5}
    k = Kernel(make_home(base, {**on, "shadow": True}), adapter=host, clock=lambda: clock[0])
    secret = "Zebra-marker text"

    def add(name, model=True, **extra):
        return notifier.draft(k, text=f"{secret} {name}", title=f"{secret} {name}", notice_key=f"src:{name}", evidence=["o1"],
                              sources=[f"https://example.org/{name}"], contract={"urgent_reason": "synthetic harm"},
                              model_text=model, now=clock[0], **extra)

    def claim():
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{clock[0]}", clock[0])
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, clock[0])
        return sorted(e["id"] for e in out)

    news, urgent = add("news"), add("urgent", priority="urgent")
    code = add("code", model=False, topic="muse-commitment")
    plain = add("older", model=False)  # an older or code-written notice carries no model_text
    question = add("question", kind="ask", assignment_id="assignment:synthetic")
    states = {n: e["state"] for n, e in (("news", news), ("urgent", urgent), ("code", code), ("plain", plain), ("question", question))}
    delivered = claim()
    check("K13-T11 shadow withdraws what Muse raised on its own, urgent too, and nothing else",
          states == {"news": "withdrawn", "urgent": "withdrawn", "code": "scheduled", "plain": "scheduled", "question": "scheduled"}
          and delivered == sorted([code["id"], plain["id"], question["id"]])
          and [d["reason"] for d in candidates.decisions_of(k.store, news["id"])] == ["shadow"], [states, delivered])

    make_home_prefs = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
    clock[0] = day + 3 * H  # quiet hours
    make_home_prefs.write_text("<!-- hermes-muse " + json.dumps(on) + " -->\n", encoding="utf-8")
    held = add("held")
    make_home_prefs.write_text("<!-- hermes-muse " + json.dumps({**on, "shadow": True}) + " -->\n", encoding="utf-8")
    clock[0] = day + 10 * H + 60
    at_claim = claim()
    make_home_prefs.write_text("<!-- hermes-muse " + json.dumps(on) + " -->\n", encoding="utf-8")
    after = claim()
    check("K13-T11 a notice scheduled before shadow is withdrawn at claim, and turning shadow off releases nothing old",
          at_claim == [] and after == [] and k.store.get(held["id"])["state"] == "withdrawn"
          and k.store.get(news["id"])["state"] == "withdrawn", [at_claim, after])

    sent = add("later")
    claim()
    records.feedback(k, k.store.get(sent["id"]), "useful", now=clock[0] + 100)
    quiet = add("unread")
    claim()
    clock[0] += 2 * D + 60
    k.tick()
    first = k.store.meta("funnel")
    k.tick()
    r = funnel.report(k.store, clock[0], 7)
    today = first[datetime.fromtimestamp(day, UTC).date().isoformat()]
    check("K13-T11 funnel: counts, rates and the day rollup from the Store, with no notice text",
          r["would_send_at_most"] == 3 and r["delivered"] == {"assignment": 1, "commitment": 1, "patrol": 3} and r["feedback"] == {"useful": 1}
          and r["ignored"] == 1 and r["delivered_unprompted"] == 2 and r["rates"]["ignored"] == 0.5 and r["seconds_to_act"] == 100
          and r["decisions"]["shadow/shadow"] == 3 and today["ignored"] == 1 and today["would_send_at_most"] == 3
          and k.store.meta("funnel") == first and r["daily"] == first
          and quiet["id"] not in json.dumps(r) and secret not in json.dumps([r, first]), {"report": r, "today": today})

    k.store.set_meta("funnel", {**first, "2020-01-01": {"ignored": 1}})
    funnel.rollup(k, clock[0])
    check("K13-T11 rollup prunes days over a year old", "2020-01-01" not in k.store.meta("funnel"), list(k.store.meta("funnel")))

    def fail_run(job, n, status="failed"):
        execution = f"{job}-{n}-{clock[0]}"
        host.outcomes[execution] = {"status": status}
        k.start_run(job, job_id=f"job-{job}", execution_id=execution, now=clock[0])
        clock[0] += 60
        runs.check(k, clock[0])

    def paused():
        return sorted(k.store.meta("circuit") or {})

    clock[0] = day + 4 * D + 10 * H
    fail_run("patrol", 1), fail_run("patrol", 2), fail_run("patrol", 3, "host_error")
    unread = paused()
    fail_run("patrol", 4)
    for n in range(3):
        fail_run("intake", n)
    blocked = k.build_packet("patrol")
    reminder = add("reminder", model=False, topic="muse-commitment")
    approved = claim()
    reported = invariants.circuit_breaker(k.store, clock[0])
    clock[0] = day + 5 * D + 10 * H
    resumed = k.build_packet("patrol")
    check("K13-T11 three failed runs pause that job for the local day; never intake or delivery, and it resumes by itself",
          unread == [] and paused() == ["patrol"] and blocked["id"] is None and reminder["id"] in approved
          and reported["level"] == "medium" and reported["evidence"] == ["patrol"] and resumed["id"] is not None
          and invariants.circuit_breaker(k.store, clock[0])["level"] == "ok", [unread, paused(), blocked["id"], reported])

    for n in range(packets.PACKET_CAPS["recheck"]):
        packets.count_packet(k, "recheck", clock[0])
    check("K13-T11 the daily packet cap trips the same breaker",
          k.store.meta("circuit")["recheck"]["why"] == "daily_cap"
          and invariants.circuit_breaker(k.store, clock[0])["evidence"] == ["recheck"]
          and k.store.meta("packet_counts")["recheck"] == {datetime.fromtimestamp(clock[0], UTC).date().isoformat(): 48},
          k.store.meta("circuit"))
    return k


def part_funnel_review(base):
    """K13-T11 review: breaker across midnight, DST and a wrong clock; visible shadow mode; re-check timeouts."""
    from zoneinfo import ZoneInfo
    from hermes_muse import surface
    from hermes_muse.kernel import funnel
    berlin = ZoneInfo("Europe/Berlin")
    on = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "daily_max": None, "min_gap_minutes": 0, "bundle_max": 5}

    def at(*when):
        return datetime(*when, tzinfo=berlin).timestamp()

    def world(name, start, **prefs):
        (base / name).mkdir()
        clock = [start]
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], berlin)
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        return Kernel(make_home(base / name, {**on, **prefs}), adapter=host, clock=lambda: clock[0]), clock, host

    def run(k, clock, host, status="failed", job="patrol"):
        execution = f"{job}-{clock[0]}"
        host.outcomes[execution] = {"status": status}
        k.start_run(job, job_id=f"job-{job}", execution_id=execution, now=clock[0])
        clock[0] += 60
        runs.check(k, clock[0])

    def until(k, job="patrol"):
        return ((k.store.meta("circuit") or {}).get(job) or {}).get("until")

    k, clock, host = world("dst", at(2026, 10, 24, 20))
    for _ in range(3):
        run(k, clock, host)
    first = until(k)
    clock[0] = at(2026, 10, 25, 0, 1)
    run(k, clock, host)
    one = until(k), k.build_packet("patrol")["id"]
    run(k, clock, host)
    run(k, clock, host)
    again = until(k)
    check("K13-T11 after a pause only new failures count: one does not pause the next day, three do, also across a DST change",
          first == at(2026, 10, 25) and one[0] == first and one[1] is not None and again == at(2026, 10, 26)
          and again - first == 25 * H, [first, one, again])

    k, clock, host = world("skew", at(2027, 11, 9, 10))
    for _ in range(3):
        run(k, clock, host)
    clock[0] = at(2026, 11, 9, 10)
    issued = k.build_packet("patrol")["id"]
    wrong = invariants.circuit_breaker(k.store, clock[0])["level"]
    run(k, clock, host)
    check("K13-T11 a pause or run dated by a wrong clock is ignored",
          issued is not None and wrong == "ok" and until(k) > clock[0] + 300 * D, [issued, wrong])

    k, clock, host = world("health", at(2026, 11, 9, 10))
    for n in range(packets.PACKET_CAPS["recheck"]):
        packets.count_packet(k, "recheck", clock[0])
    capped = invariants.circuit_breaker(k.store, clock[0])
    for _ in range(3):
        run(k, clock, host)
    both = invariants.circuit_breaker(k.store, clock[0])
    check("K13-T11 Health says when each pause ends and why, and a daily cap is not blamed on the model",
          "2026-11-10T00:00:00+01:00" in capped["detail"] and "daily packet limit" in capped["detail"]
          and "model" not in capped["fix"] and "failed" in both["detail"] and "model" in both["fix"], [capped, both])

    k, clock, host = world("status", at(2026, 11, 9, 10), shadow=True, daily_max=1)
    prefs = k.home / "muse" / "PROACTIVE_PREFERENCES.md"

    def switch(shadow):
        prefs.write_text("<!-- hermes-muse " + json.dumps({**on, "daily_max": 1, "shadow": shadow}) + " -->\n", encoding="utf-8")

    def patrol(*names):
        packet = k.build_packet("patrol")
        seen = k.observe(packet["id"], "mail:work", [{"upstream_id": n, "title": f"Sign {n}", "url": f"https://example.org/{n}"} for n in names])
        return packet, seen["items"]

    packet, items = patrol("one", "two", "skipped")
    k.submit(packet["id"], [{"ref": i["ref"], "verdict": "send", "text": f"Sign {i['ref']}", "type": "alert"} for i in items[:2]]
             + [{"ref": items[2]["ref"], "verdict": "skip"}])
    k.tick()
    status = surface.Surface(k).status().get("shadow")
    early = invariants.shadow_forgotten(k.store, clock[0] + 6 * D)["level"]
    late = invariants.shadow_forgotten(k.store, clock[0] + 7 * D)
    check("K13-T11 status says shadow is on, since when and how many it withheld; Health reminds after 7 days",
          status == {"on": True, "since": "2026-11-09T10:00:00+01:00", "withheld": 2} and early == "ok"
          and late["level"] == "low" and late["value"] == 2, [status, late])

    r = funnel.report(k.store, clock[0], 7)
    check("K13-T11 the shadow count is named as an upper bound",
          r.get("would_send_at_most") == 2 and "would_send" not in r, sorted(r))

    switch(False)
    clock[0] += H
    k.tick()
    packet, items = patrol("one", "two", "skipped")
    for i in items:
        k.submit(packet["id"], [{"ref": i["ref"], "verdict": "send", "text": f"Sign {i['ref']}", "type": "alert"}])
    sent = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-off", clock[0])
    check("K13-T11 shadow off: what it withheld can be raised again, under the normal caps; other seen items stay seen",
          len(items) == 2 and len(sent) == 1 and "shadow" not in surface.Surface(k).status()
          and invariants.shadow_forgotten(k.store, clock[0] + 30 * D)["level"] == "ok", [items, len(sent)])

    k, clock, host = world("timeouts", at(2026, 11, 9, 10), recheck="on")
    e = notifier.draft(k, text="news", title="t", sources=["https://example.org/r"], evidence=["o1"], model_text=True,
                       notice_key="src:r", now=clock[0])
    k.build_packet("recheck")
    clock[0] += 301
    k.tick()
    clock[0] = k.store.get(e["id"])["payload"]["next_eligible"]
    packet = k.build_packet("recheck")
    k.submit(packet["id"], [{"notice_ref": e["id"], "verdict": "send", "reason": "still_true"}])
    r = funnel.report(k.store, clock[0], 7, berlin)
    check("K13-T11 a timeout is still counted after a later verdict replaced it",
          r["recheck_timeouts"] == 1 and r["rechecked"] == {"send": 1} and r["rates"]["recheck_timeout"] == 0.5
          and r["recheck_fallbacks"] == 0, r)

    k.store.set_meta("funnel", {"2026-11-08": {}, "2026-11-09": {}})
    r = funnel.report(k.store, at(2026, 11, 10, 0, 30), 1, berlin)
    check("K13-T11 the stored days are cut by the local date", list(r["daily"]) == ["2026-11-09"], list(r["daily"]))
    return k


def part_editions(base):
    """K13-T5: three local windows, one message each; what waits, grace, DST, travel and the order of the holds."""
    from zoneinfo import ZoneInfo
    from hermes_muse.kernel import candidates, editions
    seq = [0]

    def at(hour, minute=0, days=0, zone=UTC):
        return datetime(2026, 11, 5 + days, hour, minute, tzinfo=zone).timestamp()

    def world(name, now=None, zone=ZoneInfo("UTC"), on=True, **prefs):
        (base / name).mkdir()
        clock = [now or at(8)]
        host = FakeHost(lambda: clock[0])
        where = [zone]
        host.now = lambda: datetime.fromtimestamp(clock[0], where[0])
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "editions": on}
        k = Kernel(make_home(base / name, {**off, **prefs}), adapter=host, clock=lambda: clock[0])
        k.zone = where
        return k, clock

    def add(k, now, model=True, priority="ordinary", contract=None, **extra):
        seq[0] += 1
        extra.setdefault("notice_key", f"src:edition-{seq[0]}")
        return notifier.draft(k, text=f"Edition notice {seq[0]}", title=f"E{seq[0]}", priority=priority, evidence=["o1"],
                              contract={"urgent_reason": "synthetic harm", **(contract or {})},
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"} if model else None, now=now, **extra)

    def claim(k, now, done=True):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}-{seq[0]}", now)
        if done:
            for e in out:
                notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def get(k, e):
        return k.store.get(e["id"])

    def slots(k):
        return {e["natural_key"]: e["state"] for e in k.store.query("edition")}

    def reasons(k, e):
        return [d["reason"] for d in candidates.decisions_of(k.store, e["id"])]

    def opens(k, name, days=0):
        d = datetime(2026, 11, 5 + days).date()
        start = next(s for n, _, s, _ in editions.windows(k, d, k.clock()) if n == name)
        return max(start + editions.jitter(k.home, d, name), at(9, days=days, zone=k.zone[0]))

    k, clock = world("off", on=False, now=at(11))
    a = add(k, clock[0])
    report = k.tick()
    check("K13-T5 off: no slot, nothing held, delivery and payload as before",
          report["editions"] == 0 and claim(k, clock[0]) == [a["id"]] and slots(k) == {}
          and "edition" not in get(k, a)["payload"], [report["editions"], slots(k)])

    k, clock = world("claim", now=at(7), start_hour=7)
    spread = {editions.jitter(k.home, datetime(2026, 11, n).date(), name) for n in range(1, 20) for name in editions.WINDOWS}
    k.tick()
    a = add(k, clock[0], contract={"type": "alert"})
    drafted = a["deadline"]
    early, held = claim(k, clock[0]), get(k, a)
    morning = max(at(7) + editions.jitter(k.home, datetime(2026, 11, 5).date(), "morning"), at(7))
    check("K13-T5 a notice waits for the window's jitter inside waking hours and its lifetime moves with it",
          early == [] and held["payload"]["next_eligible"] == morning and held["deadline"] == drafted + morning - at(7)
          and reasons(k, a)[-1] == "edition_window" and list(slots(k).values()) == ["pending"]
          and min(spread) >= 0 and max(spread) <= editions.JITTER and len(spread) > 20,
          [early, held["payload"]["next_eligible"], morning, held["deadline"], reasons(k, a), slots(k), len(spread)])
    clock[0] = morning
    b = add(k, clock[0])
    out = claim(k, clock[0])
    key = get(k, a)["payload"].get("edition")
    later = add(k, clock[0])
    again = claim(k, clock[0] + 600)
    check("K13-T5 one message per slot: claimed once, later notices wait for the next window",
          sorted(out) == sorted([a["id"], b["id"]]) and key == "edition:2026-11-05:morning:UTC" and slots(k)[key] == "delivered"
          and again == [] and get(k, later)["payload"]["next_eligible"] == opens(k, "afternoon"), [out, slots(k), again])
    urgent = add(k, clock[0], priority="urgent")
    reminder = add(k, clock[0], model=False, topic=notifier.DATES_TOPIC)
    question = add(k, clock[0], assignment_id="assignment:x", kind="ask", options=["Yes", "No"])
    awaited = add(k, clock[0], contract={"type": "awaited"})
    free = [urgent, reminder, question, awaited]
    out = claim(k, clock[0])
    check("K13-T5 urgent, reminders, assignment questions and awaited answers never wait, and use no slot",
          sorted(out) == sorted(e["id"] for e in free) and not any("edition" in get(k, e)["payload"] for e in free), [out])

    k, clock = world("grace")
    k.tick()
    clock[0] = at(10, 30)
    a = add(k, clock[0])
    k.tick()
    out = claim(k, clock[0])
    check("K13-T5 a late run in the grace hour still gets the slot",
          out == [a["id"]] and slots(k) == {"edition:2026-11-05:morning:UTC": "delivered"}, [out, slots(k)])
    k, clock = world("silent")
    k.tick()
    clock[0] = at(10, 1)
    k.tick()
    quiet = slots(k)
    clock[0] = at(12, 40)
    k.tick()
    a = add(k, clock[0])
    clock[0] = at(17, 1)  # nothing delivered: the deliver job was paused
    k.tick()
    check("K13-T5 an empty window ends silent, a missed one skipped_missed, never caught up",
          quiet == {"edition:2026-11-05:morning:UTC": "silent"}
          and slots(k)["edition:2026-11-05:afternoon:UTC"] == "skipped_missed"
          and claim(k, clock[0]) == [] and get(k, a)["state"] == "scheduled", [quiet, slots(k)])
    clock[0] = opens(k, "evening")
    check("K13-T5 the notice of a missed slot goes in the next one", claim(k, clock[0]) == [a["id"]], reasons(k, a))

    k, clock = world("asleep", now=at(6))
    a = add(k, clock[0])
    clock[0] = at(19)
    k.tick()
    check("K13-T5 a host down from 07 to 19 gets one evening slot",
          claim(k, clock[0]) == [a["id"]] and list(slots(k)) == ["edition:2026-11-05:evening:UTC"], slots(k))

    k, clock = world("night", now=at(19))
    first = add(k, clock[0])
    claim(k, clock[0])
    clock[0] = at(21, 40)
    a = add(k, clock[0], contract={"freshness": "volatile"})
    claim(k, clock[0])
    held = get(k, a)
    clock[0] = held["payload"]["next_eligible"]
    k.tick()
    stale_out, due = claim(k, clock[0]), [i["ref"] for i in notifier.due_items(k, clock[0])]
    notifier.decide(k, {"kind": "notice", "ref": a["id"]}, "send", now=clock[0])
    out = claim(k, clock[0])
    check("K13-T5 held overnight: not expired, stale evidence goes to patrol at the opening and then into the window",
          held["payload"]["next_eligible"] == opens(k, "morning", 1) and held["deadline"] > clock[0]
          and stale_out == [] and due == [a["id"]] and out == [a["id"]] and get(k, first)["state"] == "sent",
          [held["payload"]["next_eligible"], held["deadline"], stale_out, due, out, reasons(k, a)])

    k, clock = world("expiry", now=at(10, 30))
    fixed = add(k, clock[0], expires=at(11, 30))
    k.store.create("edition", "edition:2026-11-05:morning:UTC", {}, deadline=at(11), state="delivered", now=clock[0])
    check("K13-T5 a notice that would expire before the window goes now", claim(k, clock[0]) == [fixed["id"]], reasons(k, fixed))
    k, clock = world("owl", now=at(23, 30), start_hour=23, end_hour=6)
    a = add(k, clock[0])
    check("K13-T5 waking hours that meet no window hold nothing", claim(k, clock[0]) == [a["id"]], reasons(k, a))

    k, clock = world("twice")
    add(k, clock[0]), add(k, clock[0])
    clock[0] = at(9, 50)
    other = Kernel(k.home, adapter=k.adapter, clock=k.clock)
    results, gate = [], threading.Barrier(2)

    def run(kernel, n):
        kernel.store  # each thread opens its own connection
        gate.wait()
        results.append(notifier.claim(kernel, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{n}", clock[0]))

    threads = [threading.Thread(target=run, args=(each, n)) for n, each in enumerate((k, other))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    check("K13-T5 two deliver runs at once claim the slot once",
          sorted(len(r) for r in results) == [0, 2] and list(slots(k).values()) == ["delivered"], [list(map(len, results)), slots(k)])

    london = ZoneInfo("Europe/London")
    k, clock = world("dst", zone=london, now=datetime(2027, 3, 28, 6, tzinfo=london).timestamp())

    def local(year, month, d):
        return [(key, datetime.fromtimestamp(s, london).strftime("%H:%M %Z"))
                for _, key, s, _ in editions.windows(k, datetime(year, month, d).date(), clock[0])]

    spring = [when for d in (27, 28) for _, when in local(2027, 3, d)]
    autumn = [pair for d in (24, 25) for pair in local(2026, 10, d)]
    check("K13-T5 windows keep their local times across both DST changes, one key per day and name",
          spring == [f"{t} GMT" for t in ("07:00", "12:30", "18:00")] + [f"{t} BST" for t in ("07:00", "12:30", "18:00")]
          and [when for _, when in autumn] == [f"{t} {z}" for z in ("BST", "GMT") for t in ("07:00", "12:30", "18:00")]
          and len({key for key, _ in autumn}) == 6, [spring, autumn])

    k, clock = world("travel", now=at(9, 50), daily_max=1)
    a = add(k, clock[0])
    first = claim(k, clock[0])
    k.zone[0] = timezone(timedelta(hours=2))
    b = add(k, clock[0])
    clock[0] = at(11, 30)  # 13:30 there: the afternoon window is open
    k.tick()
    second = claim(k, clock[0])
    check("K13-T5 travel: a new zone has its own slot key, the delivered one stays and the daily cap still holds",
          first == [a["id"]] and second == [] and slots(k)["edition:2026-11-05:morning:UTC"] == "delivered"
          and slots(k)["edition:2026-11-05:afternoon:fixed:7200"] == "pending" and reasons(k, b)[-1] == "daily_max",
          [first, second, slots(k), reasons(k, b)])

    k, clock = world("order", now=at(9, 50), min_gap_minutes=240)
    add(k, clock[0])
    claim(k, clock[0])
    b = add(k, clock[0])
    times, sent = [], None
    for minutes in range(0, 900, 10):
        clock[0] = at(9, 50) + minutes * 60
        k.tick()
        got = claim(k, clock[0])
        for i in notifier.due_items(k, clock[0]):
            notifier.decide(k, i, "send", now=clock[0])
        times.append(get(k, b)["payload"].get("next_eligible") or 0)
        if got:
            sent = (got, clock[0])
            break
    check("K13-T5 the holds only move a notice later, and it goes once in the window after the gap",
          sent and sent[0] == [b["id"]] and times == sorted(times) and sent[1] >= at(13, 50)
          and get(k, b)["payload"]["edition"] == "edition:2026-11-05:afternoon:UTC", [sent, sorted(set(times)), reasons(k, b)])

    k, clock = world("checked", recheck="on")
    a = add(k, clock[0])
    claim(k, clock[0])
    clock[0] = get(k, a)["payload"]["next_eligible"] - 600
    packet = k.build_packet("recheck")
    k.submit(packet["id"], [{"notice_ref": a["id"], "verdict": "send", "reason": "still_true"}])
    clock[0] += 600
    k.tick()
    check("K13-T5 with the final check on, it is asked shortly before the window and the notice goes in it",
          [i["ref"] for i in packet["items"]] == [a["id"]] and claim(k, clock[0]) == [a["id"]], reasons(k, a))

    k, clock = world("retry", now=at(9, 50))
    a = add(k, clock[0])
    claim(k, clock[0], done=False)
    notifier.apply(k, get(k, a), {"status": "failed", "reason": "run_failed"}, clock[0])
    clock[0] += 700
    check("K13-T5 a delivery retry does not wait for another window", claim(k, clock[0]) == [a["id"]], reasons(k, a))

    k, clock = world("invalid")
    (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"editions": "yes"} -->\n', encoding="utf-8")
    check("K13-T5 invalid preferences: the slot step does nothing", editions.tick(k, at(8)) == 0 and slots(k) == {}, [slots(k)])
    return k


def part_editions_off(base):
    """K13-T5 review: switching editions off releases held notices at the next claim."""
    (base / "off").mkdir()
    clock = [datetime(2026, 11, 5, 11, tzinfo=UTC).timestamp()]
    k = Kernel(make_home(base / "off", {"editions": True}), adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])
    e = notifier.draft(k, text="The synthetic export finished.", priority="ordinary", title="Export", topic="export",
                       notice_key="weak:export", evidence=["synthetic:1"], model_text=True, now=clock[0])
    held = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "x1", clock[0])
    until = k.store.get(e["id"])["payload"]["next_eligible"]
    path = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
    path.write_text(path.read_text().replace('"editions": true', '"editions": false'))
    out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "x2", clock[0] + 600)
    check("K13-T5 switching editions off releases a held notice at the next deliver run",
          held == [] and until > clock[0] + 600 and [n["id"] for n in out] == [e["id"]], [held, until - clock[0], len(out)])
    return k


def part_editor(base):
    """K13-T17: the edition editor may only drop, order or shorten what a window holds, and never loses the window."""
    from hermes_muse.health import invariants as inv
    from hermes_muse.kernel import candidates, editions, lookback, recheck
    seq = [0]

    def at(hour, minute=0):
        return datetime(2026, 11, 5, hour, minute, tzinfo=UTC).timestamp()

    def world(name, mode="on", job=True, **prefs):
        (base / name).mkdir()
        clock = [at(8)]
        host = FakeHost(lambda: clock[0])
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        if job:
            host.cron_jobs["edition-editor"] = {"id": "job-editor", "enabled": True}
        off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "editions": True,
               "edition_editor": mode}
        return Kernel(make_home(base / name, {**off, **prefs}), adapter=host, clock=lambda: clock[0]), clock, host

    def add(k, now, priority="ordinary", model=True, **extra):
        seq[0] += 1
        extra.setdefault("notice_key", f"src:editor-{seq[0]}")
        return notifier.draft(k, text=f"Editor notice {seq[0]} about the synthetic export", title=f"E{seq[0]}",
                              priority=priority, evidence=["o1"], contract={"urgent_reason": "synthetic harm", **extra.pop("contract", {})},
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"} if model else None, now=now, **extra)

    def claim(k, now):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}-{seq[0]}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def opening(k, clock):
        """Hold three notices for the morning window, then stand at its opening with the tick run."""
        made = [add(k, clock[0]) for _ in range(3)]
        claim(k, clock[0])
        clock[0] = k.store.get(made[0]["id"])["payload"]["next_eligible"]
        k.tick(clock[0])
        return made

    def slot(k):
        return k.store.query("edition")[-1]

    def state(k, e):
        return k.store.get(e["id"])["state"]

    k, clock, host = world("off", mode="off")
    made = opening(k, clock)
    check("K13-T17 off: no editor step, no packet, the window delivers as before",
          slot(k)["state"] == "pending" and slot(k)["payload"] == {} and k.build_packet("edition", clock[0])["id"] is None
          and sorted(claim(k, clock[0])) == sorted(e["id"] for e in made) and host.woken == [], [slot(k), host.woken])

    k, clock, host = world("on")
    a, b, c = opening(k, clock)
    held = claim(k, clock[0])
    packet, again = k.build_packet("edition", clock[0]), k.build_packet("edition", clock[0])
    item = packet["items"][0]
    check("K13-T17 on: the window waits for the editor, which is woken and gets one packet with the candidates",
          held == [] and slot(k)["state"] == "evaluating" and host.woken == ["job-editor"] and packet["id"] == again["id"]
          and sorted(x["ref"] for x in item["candidates"]) == sorted([a["id"], b["id"], c["id"]])
          and list(packet["schema"]) == ["edition"] and packet["context"]["bundle_max"] == 5,
          [held, slot(k)["state"], host.woken, packet["id"]])
    urgent = add(k, clock[0], priority="urgent")
    code = add(k, clock[0], model=False)
    awaited = add(k, clock[0], contract={"type": "awaited"})
    free = claim(k, clock[0])
    check("K13-T17 urgent, code and awaited notices never wait for the editor, and do not use up the window",
          sorted(free) == sorted([urgent["id"], code["id"], awaited["id"]]) and slot(k)["state"] == "evaluating",
          [free, slot(k)["state"]])

    answer = {"slot_ref": item["ref"], "verdict": "deliver"}
    short = "Synthetic export note"
    bad = [{**answer, "drop": [{"ref": "notice:invented", "reason": "wrong"}]},
           {**answer, "order": [a["id"], a["id"]]},
           {**answer, "rewrite": [{"ref": a["id"], "text": "See https://example.org/new"}]},
           {**answer, "drop": [{"ref": c["id"], "reason": "stale"}], "rewrite": [{"ref": a["id"], "text": "x" * 900}]},
           {**answer, "drop": [{"ref": a["id"], "reason": "bored"}]},
           {**answer, "drop": [{"ref": a["id"], "reason": "stale"}], "order": [a["id"]]}]
    errors = [k.submit(packet["id"], [r], clock[0])[0].get("error") for r in bad]
    check("K13-T17 an invented ref, a new link, a longer text or a bad reason refuses the whole answer",
          all(errors) and [state(k, e) for e in (a, b, c)] == ["scheduled"] * 3 and slot(k)["state"] == "evaluating"
          and k.store.get(a["id"])["payload"]["text"] == a["payload"]["text"], errors)
    done = k.submit(packet["id"], [{**answer, "order": [c["id"], a["id"]], "drop": [{"ref": b["id"], "reason": "duplicate"}],
                                    "rewrite": [{"ref": a["id"], "text": short}]}], clock[0])[0]
    late = add(k, clock[0])
    out = claim(k, clock[0])
    edited = k.store.get(a["id"])["payload"]
    check("K13-T17 keep, drop, rewrite and order apply; claim sends what was kept in the editor's order",
          done["result"] == "deliver" and out == [c["id"], a["id"]] and state(k, b) == "withdrawn" and edited["text"] == short
          and edited["edition_edit"]["at"] == clock[0] and slot(k)["state"] == "delivered"
          and "edition_drop" in [d["reason"] for d in candidates.decisions_of(k.store, b["id"])], [done, out, slot(k)])
    check("K13-T17 a notice that came after the edit waits for the next window",
          state(k, late) == "scheduled" and k.store.get(late["id"])["payload"]["next_eligible"] > at(12),
          k.store.get(late["id"])["payload"])
    repeat = k.submit(packet["id"], [answer], clock[0])[0]
    stored = k.store.get(packet["id"])["payload"]["items"][0]["delta"]
    check("K13-T17 a repeated answer changes nothing and the stored packet keeps no message text",
          repeat["result"] == "not_pending" and not {"new_signals", "claims_changed", "transcript_tail"} & set(stored),
          [repeat, sorted(stored)])

    k, clock, host = world("silent")
    made = opening(k, clock)
    packet = k.build_packet("edition", clock[0])
    k.submit(packet["id"], [{"slot_ref": packet["items"][0]["ref"], "verdict": "silent"}], clock[0])
    check("K13-T17 silent withdraws every candidate and closes the window",
          [state(k, e) for e in made] == ["withdrawn"] * 3 and slot(k)["state"] == "silent" and claim(k, clock[0]) == [],
          [slot(k)["state"]])

    def fallback(name, wait, offer=True, job=True, prepare=None, reason="timeout"):
        k, clock, host = world(name, job=job)
        if prepare:
            prepare(k, clock)
        made = opening(k, clock)
        packet = k.build_packet("edition", clock[0]) if offer else None
        if wait:
            early = (k.tick(clock[0] + wait - 60), slot(k)["state"])[1]
            clock[0] += wait
            k.tick(clock[0])
        else:
            early = "evaluating"
        row = slot(k)
        after = packet and k.submit(packet["id"], [{"slot_ref": row["id"], "verdict": "silent"}], clock[0])[0]["result"]
        out = claim(k, clock[0])
        check(f"K13-T17 keep-all when the editor {name}: the whole window still goes",
              early == "evaluating" and row["state"] == "evaluated" and row["payload"]["fallback"] == reason
              and sorted(out) == sorted(e["id"] for e in made) and after in (None, "not_pending")
              and "edition_editor_fallback" in [d["reason"] for d in candidates.decisions_of(k.store, made[0]["id"])],
              [early, row, out, after])
        return k, clock

    fallback("does not answer", editions.TIMEOUT)
    fallback("is never run", editions.UNOFFERED, offer=False)
    fallback("job is missing", 0, offer=False, job=False, reason="unavailable")
    k2, clock2 = fallback("is stopped by the breaker", 0, offer=False, reason="unavailable",
                          prepare=lambda k, clock: k.store.set_meta("circuit", {"edition": {"until": clock[0] + D, "why": "failed_runs"}}))

    def spent(k, clock):
        from hermes_muse.kernel import usage
        pref = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
        pref.write_text(pref.read_text().replace('"edition_editor": "on"', '"edition_editor": "on", "token_daily_max": 1'))
        usage.record(k.store, {(datetime.fromtimestamp(clock[0], UTC).date().isoformat(), "patrol"): {"total": 5}}, clock[0], UTC, 1)

    fallback("is over the daily token budget", 0, offer=False, reason="unavailable", prepare=spent)
    stalled = inv.edition_editor_stalled(k2.store, {"enabled": False}, clock2[0])
    fine = inv.edition_editor_stalled(k2.store, {"enabled": True}, clock2[0])
    check("K13-T17 health reports windows that went out unedited while the job is paused",
          stalled["level"] == "medium" and fine["level"] == "ok", [stalled, fine])

    k, clock, host = world("end")
    a = add(k, clock[0])
    clock[0] = at(9, 50)
    k.tick(clock[0])
    check("K13-T17 near the window's end there is no waiting for an editor",
          slot(k)["state"] == "evaluated" and claim(k, clock[0]) == [a["id"]], slot(k))

    k, clock, host = world("shadow", mode="shadow")
    made = opening(k, clock)
    out = claim(k, clock[0])
    packet = k.build_packet("edition", clock[0])
    got = k.submit(packet["id"], [{"slot_ref": packet["items"][0]["ref"], "verdict": "silent"}], clock[0])[0]
    check("K13-T17 shadow delivers at once, changes nothing and records the verdict and its decisions",
          sorted(out) == sorted(e["id"] for e in made) and got["result"] == "logged" and slot(k)["state"] == "delivered"
          and slot(k)["payload"]["verdict"] == "silent" and slot(k)["payload"]["shadow"] is True
          and [state(k, e) for e in made] == ["sent"] * 3
          and "edition_drop" in [d["reason"] for d in candidates.decisions_of(k.store, made[0]["id"])], [out, got, slot(k)])

    k, clock, host = world("recheck", recheck="on")
    a = add(k, clock[0])
    claim(k, clock[0])
    clock[0] = k.store.get(a["id"])["payload"]["next_eligible"]
    k.tick(clock[0])
    checked = k.build_packet("recheck", clock[0])
    k.submit(checked["id"], [{"notice_ref": a["id"], "verdict": "send", "reason": "still_true"}], clock[0])
    before = recheck.approved(k.store.get(a["id"])["payload"], clock[0])
    packet = k.build_packet("edition", clock[0])
    clock[0] += 60
    k.submit(packet["id"], [{"slot_ref": packet["items"][0]["ref"], "verdict": "deliver",
                             "rewrite": [{"ref": a["id"], "text": "Synthetic export note"}]}], clock[0])
    voided = recheck.approved(k.store.get(a["id"])["payload"], clock[0])
    held = claim(k, clock[0])
    clock[0] += 300
    second = k.build_packet("recheck", clock[0])
    k.submit(second["id"], [{"notice_ref": a["id"], "verdict": "send", "reason": "still_true"}], clock[0])
    check("K13-T17 with recheck on, a rewrite voids the earlier approval and is checked again before it goes",
          before and not voided and held == [] and second["items"][0]["text"] == "Synthetic export note"
          and claim(k, clock[0]) == [a["id"]], [before, voided, held])

    # review fixes: questions never reach the editor
    k, clock, host = world("ask")
    q = add(k, clock[0], kind="ask", options=["yes", "no"])
    done_q = add(k, clock[0], kind="ask", goal_id="gsynthetic", contract={"type": "goal", "decision_needed": "close it?"})
    made = opening(k, clock)
    packet = k.build_packet("edition", clock[0])
    shown = [c["ref"] for c in packet["items"][0]["candidates"]]
    asked = claim(k, clock[0])
    during = slot(k)["state"]
    k.submit(packet["id"], [{"slot_ref": packet["items"][0]["ref"], "verdict": "silent"}], clock[0])
    check("K13-T17 questions are never shown to the editor, go at once and leave the window to the rest",
          not {q["id"], done_q["id"]} & set(shown) and len(asked) == 1 and asked[0] in (q["id"], done_q["id"])
          and during == "evaluating" and "withdrawn" not in (state(k, q), state(k, done_q))
          and [state(k, e) for e in made] == ["withdrawn"] * 3, [shown, asked, during, state(k, q), state(k, done_q)])

    for name, answered in (("switch", False), ("switched", True)):
        k, clock, host = world(name, mode="shadow")
        made = [add(k, clock[0]) for _ in range(3)]
        claim(k, clock[0])
        clock[0] = k.store.get(made[0]["id"])["payload"]["next_eligible"]
        k.tick(clock[0])
        if answered:
            packet = k.build_packet("edition", clock[0])
            k.submit(packet["id"], [{"slot_ref": packet["items"][0]["ref"], "verdict": "silent"}], clock[0])
        offered = slot(k)["state"] == "pending" and bool(slot(k)["payload"].get("evaluating_at"))
        pref = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
        pref.write_text(pref.read_text().replace('"edition_editor": "shadow"', '"edition_editor": "on"'))
        out = claim(k, clock[0])
        check(f"K13-T17 shadow to on mid-window (verdict {answered}) does not hold the window",
              offered and sorted(out) == sorted(e["id"] for e in made), [offered, out, slot(k)])

    k, clock, host = world("after")
    a = add(k, clock[0])
    claim(k, clock[0])
    clock[0] = k.store.get(a["id"])["payload"]["next_eligible"]
    k.tick(clock[0])
    clock[0] += editions.UNOFFERED
    k.tick(clock[0])
    late = add(k, clock[0])
    out = claim(k, clock[0])
    check("K13-T17 after a fallback nothing waits for the editor", sorted(out) == sorted([a["id"], late["id"]]), [out, slot(k)])

    k, clock, host = world("shadowhealth", mode="shadow")
    opening(k, clock)
    k.build_packet("edition", clock[0])
    clock[0] += editions.TIMEOUT
    k.tick(clock[0])
    quiet = inv.edition_editor_stalled(k.store, {"enabled": False}, clock[0])
    check("K13-T17 health ignores shadow-mode fallbacks",
          slot(k)["payload"].get("fallback") == "timeout" and quiet["level"] == "ok", [slot(k), quiet])

    # stored packets keep only hashes of notice text
    def kept_text(k, packet):
        return json.dumps(k.store.get(packet["id"])["payload"]["items"])

    k, clock, host = world("clip", recheck="on")
    a = add(k, clock[0])
    claim(k, clock[0])
    clock[0] = k.store.get(a["id"])["payload"]["next_eligible"]
    k.tick(clock[0])
    checked, packet = k.build_packet("recheck", clock[0]), k.build_packet("edition", clock[0])
    k.submit(checked["id"], [{"notice_ref": a["id"], "verdict": "send", "reason": "still_true"}], clock[0])
    k.submit(packet["id"], [{"slot_ref": packet["items"][0]["ref"], "verdict": "deliver"}], clock[0])
    stored = k.store.get(packet["id"])["payload"]["items"][0]["candidates"]
    check("K13-T17 submitted edition and recheck packets keep no notice text",
          "synthetic export" not in kept_text(k, packet) + kept_text(k, checked)
          and [sorted(c) for c in stored] == [["ref", "text_hash"]], [kept_text(k, packet), kept_text(k, checked)])

    k, clock, host = world("expiry", recheck="on")
    a = add(k, clock[0])
    claim(k, clock[0])
    clock[0] = k.store.get(a["id"])["payload"]["next_eligible"]
    k.tick(clock[0])
    checked, packet = k.build_packet("recheck", clock[0]), k.build_packet("edition", clock[0])
    clock[0] += 1000
    k.tick(clock[0])
    check("K13-T17 expired edition and recheck packets keep no notice text",
          "synthetic export" not in kept_text(k, packet) + kept_text(k, checked), kept_text(k, packet))

    k, clock, host = world("forgot", recheck="on", lookback=True)
    host.sessions.conversation_activity = lambda since: []
    a = add(k, clock[0], extra={"lookback_signal": "s1:m1", "lookback_session": "s1"})
    b = add(k, clock[0])
    claim(k, clock[0])
    clock[0] = k.store.get(b["id"])["payload"]["next_eligible"]
    k.tick(clock[0])
    checked, packet = k.build_packet("recheck", clock[0]), k.build_packet("edition", clock[0])
    before = kept_text(k, packet) + kept_text(k, checked)
    with k.store.atomic():
        lookback.forget(k, "s1:m1", "s1", clock[0])
    text = kept_text(k, packet) + kept_text(k, checked)
    check("K13-T17 forgetting clears the notice's copies from issued packets and no other's",
          before.count(a["payload"]["text"]) == 2 and a["payload"]["text"] not in text and a["payload"]["title"] + '"' not in text and b["payload"]["text"] in text,
          [a["payload"]["text"], text])

    def rewritten(name):
        k, clock, host = world(name, recheck="on")
        a = add(k, clock[0])
        claim(k, clock[0])
        clock[0] = k.store.get(a["id"])["payload"]["next_eligible"]
        k.tick(clock[0])
        packet = k.build_packet("edition", clock[0])
        k.submit(packet["id"], [{"slot_ref": packet["items"][0]["ref"], "verdict": "deliver",
                                 "rewrite": [{"ref": a["id"], "text": "Synthetic export note"}]}], clock[0])
        return k, clock, a

    for name, offered in (("silentcheck", True), ("nocheck", False)):
        k, clock, a = rewritten(name)
        row = slot(k)
        last = row["payload"]["deadline"] - editions.GRACE - editions.BEFORE_END
        early = []
        while clock[0] + 300 < last:
            if offered:
                k.build_packet("recheck", clock[0])
            clock[0] += 300
            k.tick(clock[0])
            early += claim(k, clock[0])
        clock[0] = last
        k.tick(clock[0])
        out = claim(k, clock[0])
        check(f"K13-T17 a rewrite the recheck never answers (offered {offered}) goes unrewritten in the same window",
              early == [] and out == [a["id"]] and k.store.get(a["id"])["payload"]["text"] == a["payload"]["text"]
              and slot(k)["natural_key"] == row["natural_key"] and slot(k)["state"] == "delivered",
              [early, out, k.store.get(a["id"])["payload"], slot(k)])
    return k


def part_lookback(base):
    """K13-T7: one slot per quiet episode, what patrol sees, what it may say, and forgetting."""
    from hermes_muse.kernel import candidates, lookback
    seq = [0]
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()

    def world(name, on=True, **prefs):
        (base / name).mkdir()
        clock = [day + 10 * H]
        host = FakeHost(lambda: clock[0])
        host.down = False

        host.sessions.conversation_activity = quiet_activity(host)
        off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "lookback": on}
        return Kernel(make_home(base / name, {**off, **prefs}), adapter=host, clock=lambda: clock[0]), clock, host

    def chat(host, clock, session="s1", text="Can you find why the synthetic build of the quarterly widget report keeps failing on the runner?"):
        ref = host.add(session, "user", text, clock[0])
        host.add(session, "assistant", "I will look at the runner later.", clock[0] + 1)
        return ref

    def slots(k):
        return sorted((e["state"] for e in k.store.query("lookback")))

    def ready(k, clock, host, **kw):
        ref = chat(host, clock, **kw)
        k.tick()
        clock[0] += 31 * 60
        k.tick()
        return ref

    def packet(k):
        got = k.build_packet("patrol")
        return got, [i for i in got["items"] if i["kind"] == "lookback"]

    def send(k, pk, item, **extra):
        seq[0] += 1
        given = {"verdict": "send", "type": "followup", "decision_needed": "rerun or drop it", "topic": f"widget report {seq[0]}",
                 "text": f"The runner behind your report ran out of disk; freeing it is the next step ({seq[0]}).", **extra}
        return k.submit(pk["id"], [{"candidate_ref": item["ref"], **given}])[0]

    def notices(k):
        return [e for e in k.store.query("notice") if e["payload"].get("lookback_session")]

    k, clock, host = world("off", on=False)
    ready(k, clock, host)
    got, items = packet(k)
    check("K13-T7 off: no slot, no item and no new packet context",
          slots(k) == [] and items == [] and not {"open_loops", "prior_offers"} & set(got["context"]) and k.tick()["lookback"] == 0,
          [slots(k), sorted(got["context"])])

    k, clock, host = world("cycle")
    chat(host, clock)
    k.tick()
    first = slots(k)
    clock[0] += 10 * 60
    chat(host, clock, text="Also check the synthetic dashboard token: abcd1234efgh")
    k.tick()
    k.tick()
    replaced = slots(k)
    clock[0] += 31 * 60
    k.tick()
    quiet = slots(k)
    check("K13-T7 a new message supersedes, the debounce readies one slot, a replay adds none and no text is stored",
          first == ["armed"] and replaced == ["armed", "superseded"] and quiet == ["ready", "superseded"]
          and "synthetic" not in json.dumps([e["payload"] for e in k.store.query("lookback")]), [first, replaced, quiet])
    clock[0] += 30 * 60  # one patrol period later
    k.tick()
    got, items = packet(k)
    check("K13-T7 a ready slot survives a patrol period and reaches patrol redacted and bounded, with what is open",
          len(items) == 1 and "dashboard" in items[0]["excerpt"] and "abcd1234efgh" not in items[0]["excerpt"]
          and len(items[0]["excerpt"]) <= lookback.EXCERPT and got["context"]["open_loops"] == [] and got["context"]["prior_offers"] == [],
          [items, got["context"].get("open_loops")])
    bad = [send(k, got, items[0], **extra).get("error") for extra in (
        {"verdict": "supersede"}, {"priority": "urgent", "urgent_reason": "harm"}, {"type": "alert"})]
    quoted = k.submit(got["id"], [{"candidate_ref": items[0]["ref"], "verdict": "send", "type": "followup", "decision_needed": "x",
                                   "text": "You said: " + items[0]["excerpt"][:120]}])[0]
    result = send(k, got, items[0])
    stored = k.store.get(got["id"])["payload"]["items"]
    made = notices(k)
    check("K13-T7 only send or skip, ordinary or time_sensitive, three types and no quote; a send drafts one private notice",
          all(bad) and "quote" in quoted.get("error", "") and result["result"] == "drafted" and slots(k) == ["done", "superseded"]
          and len(made) == 1 and made[0]["state"] == "scheduled" and made[0]["payload"]["private"]
          and notifier.category(made[0]["payload"]) == "lookback"
          and not any("excerpt" in i for i in stored if i["kind"] == "lookback"), [bad, quoted, result])
    host.private["unreadable"] = None
    unknown = notifier.claim(k, {"id": "job-deliver", "deliver": "unreadable"}, "exec-unknown", clock[0])
    check("K13-T7 while the host cannot tell whether a route is private the notice is held, not sent and not dropped",
          unknown == [] and k.store.get(made[0]["id"])["state"] == "scheduled", [unknown, k.store.get(made[0]["id"])["state"]])
    out = notifier.claim(k, {"id": "job-deliver", "deliver": "room:team"}, "exec-room", clock[0])
    check("K13-T7 on a shared route it is withdrawn with a logged reason",
          out == [] and k.store.get(made[0]["id"])["state"] == "withdrawn"
          and candidates.decisions_of(k.store, made[0]["id"])[-1]["reason"] == "private_context_wrong_channel")

    k, clock, host = world("daily")
    ready(k, clock, host)
    got, items = packet(k)
    send(k, got, items[0])
    out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-1", clock[0])
    pacing_counts = __import__("hermes_muse.kernel.pacing", fromlist=["x"]).snapshot(k.store, notifier.preferences(k.home), clock[0], UTC)["count"]
    clock[0] += H
    ready(k, clock, host)
    got, items = packet(k)
    again = send(k, got, items[0])
    check("K13-T7 one per conversation a day, counting a sent one, and it counts toward daily_max",
          len(out) == 1 and pacing_counts == 1 and again["result"] == "daily_cap" and len(notices(k)) == 1
          and "silent" in slots(k), [len(out), pacing_counts, again, slots(k)])

    k, clock, host = world("skip")
    ready(k, clock, host)
    got, items = packet(k)
    skipped = k.submit(got["id"], [{"candidate_ref": items[0]["ref"], "verdict": "skip", "why": "nothing to add"}])[0]
    check("K13-T7 skip leaves the slot silent and drafts nothing", skipped["result"] == "skipped" and slots(k) == ["silent"] and not notices(k),
          [skipped, slots(k)])

    k, clock, host = world("elsewhere")
    ready(k, clock, host)
    got, items = packet(k)
    host.add("s2", "user", "Another synthetic chat", clock[0])
    k.tick()
    first_try = send(k, got, items[0])
    clock[0] += 20 * 60
    waiting = packet(k)[1]
    clock[0] += 15 * 60
    host.add("s2", "user", "Still chatting elsewhere", clock[0])
    k.tick()
    got, items = packet(k)
    second = send(k, got, items[0]) if items else None
    check("K13-T7 the user active in another private chat defers once, by 30 minutes",
          first_try["result"] == "deferred" and waiting == [] and second and second["result"] == "drafted", [first_try, waiting, second])

    k, clock, host = world("back")
    ready(k, clock, host)
    got, items = packet(k)
    send(k, got, items[0])
    clock[0] += 60
    host.add("s1", "user", "Never mind, I fixed the runner", clock[0])
    stale = send(k, got, items[0])
    k.tick()
    check("K13-T7 when the user returns to the conversation the unsent notice is withdrawn",
          stale["result"] == "not_pending" and [e["state"] for e in notices(k)] == ["withdrawn"], [stale, [e["state"] for e in notices(k)]])
    ready(k, clock, host, session="s3", text="Which synthetic venue did we shortlist for the offsite?")
    got, items = packet(k)
    items = [i for i in items if "venue" in i["excerpt"]]
    clock[0] += 60
    host.add("s3", "user", "Solved already", clock[0])
    late = send(k, got, items[0])
    check("K13-T7 a verdict after a new message says nothing, even before the next tick",
          late["result"] == "not_pending" and len(notices(k)) == 1, [late])

    k, clock, host = world("down")
    chat(host, clock)
    k.tick()
    clock[0] += 31 * 60
    host.down = True
    k.tick()
    held = slots(k)
    check("K13-T7 an unreadable host advances nothing and creates no item", held == ["armed"] and packet(k)[1] == [], [held])

    k, clock, host = world("forget")
    ref = ready(k, clock, host)
    got, items = packet(k)
    signal = k.store.query("signal", natural_key=lookback.signal_of("s1", int(ref.split(":")[1])))[0]
    send(k, got, items[0])
    chat(host, clock, session="s4")
    k.tick()
    clock[0] += 31 * 60
    k.tick()
    pending, waiting = packet(k)
    other = k.store.query("signal", natural_key=lookback.signal_of("s4", int(host.rows[-2]["id"])))[0]
    records.forget(k, other, now=clock[0])
    issued = k.store.get(pending["id"])["payload"]["items"]
    records.forget(k, signal, now=clock[0])
    note = notices(k)[0]
    clock[0] += 30 * 60
    check("K13-T7 forgetting a signal ends its episode, clips the packet and scrubs what came of it",
          len(waiting) == 1 and not any("excerpt" in i for i in issued if i["kind"] == "lookback")
          and note["state"] == "withdrawn" and note["payload"]["text"] == "" and "ready" not in slots(k) and "armed" not in slots(k)
          and packet(k)[1] == [], [len(waiting), note["state"], slots(k)])

    def switch(k, name, value):
        path = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
        path.write_text(path.read_text().replace(f'"{name}": {json.dumps(not value)}', f'"{name}": {json.dumps(value)}'))

    k, clock, host = world("switched-off")
    ready(k, clock, host)
    got, items = packet(k)
    send(k, got, items[0])
    chat(host, clock, session="s5")
    k.tick()
    clock[0] += 31 * 60
    k.tick()
    chat(host, clock, session="s6")
    k.tick()
    before = slots(k)
    switch(k, "lookback", False)
    k.tick()
    out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-off", clock[0])
    check("K13-T7 switching lookback off withdraws what was not sent and ends armed and ready slots",
          before == ["armed", "done", "ready"] and slots(k) == ["done", "superseded", "superseded"] and out == []
          and [e["state"] for e in notices(k)] == ["withdrawn"], [before, slots(k), [e["state"] for e in notices(k)]])

    k, clock, host = world("late")
    chat(host, clock)
    k.tick()
    clock[0] += 45 * 60
    k.tick()
    check("K13-T7 a tick 15 minutes after the debounce still readies the slot", slots(k) == ["ready"], slots(k))

    k, clock, host = world("quoted")
    said = "My synthetic private remark: the placeholder diagnosis is something I have not told anyone at the office yet, keep it."
    ready(k, clock, host, text=said)
    got, items = packet(k)
    option = {"label": "a", "verification": said[:120]}
    prepared = {"kind": "options", "title": "t", "body": "Nothing copied.", "decision_needed": "rerun?",
                "options": [option, {"label": "b", "verification": "x"}]}
    refused = [send(k, got, items[0], **extra).get("error", "") for extra in (
        {"topic": said[:100]}, {"decision_needed": said[:120]}, {"claim": said[:120]}, {"prepared": prepared},
        {"prepared": {**prepared, "options": None, "title": said[:100]}})]
    refused.append(k.submit(got["id"], [{"candidate_ref": items[0]["ref"], "verdict": "skip", "why": said[:120]}])[0].get("error", ""))
    check("K13-T7 no string the model supplies may quote the conversation", all("quote" in e for e in refused) and not notices(k), refused)

    k, clock, host = world("delivered")
    ref = ready(k, clock, host)
    got, items = packet(k)
    send(k, got, items[0], prepared={"kind": "draft", "title": "Runner notes", "body": "synthetic runner notes", "decision_needed": "rerun?"})
    out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-d", clock[0])
    notifier.apply(k, out[0], {"status": "sent", "outcome": "delivered"}, clock[0])
    signal = k.store.query("signal", natural_key=lookback.signal_of("s1", int(ref.split(":")[1])))[0]
    kept = k.home / "muse" / notices(k)[0]["payload"]["attachment"]
    original = kept.read_bytes()
    target = kept.with_name("elsewhere")
    target.write_bytes(original)
    kept.unlink()
    kept.symlink_to(target)
    try:
        refused = records.forget(k, signal, now=clock[0])
    except Exception as exc:
        refused = type(exc).__name__
    check("K13-T7 forget does not report success while the prepared file cannot be removed",
          refused == "DomainError" and notices(k)[0]["payload"]["text"] == "" and notices(k)[0]["payload"]["artifact"], refused)
    kept.unlink()
    kept.write_bytes(original)
    done = records.forget(k, k.store.get(signal["id"]), now=clock[0])
    note = notices(k)[0]["payload"]
    check("K13-T7 forget deletes the prepared file of a delivered look-back and clears artifact and attachment",
          done["result"] == "forgotten" and not kept.exists() and note["artifact"] is None and note["attachment"] is None,
          [done, kept.exists(), note.get("artifact"), note.get("attachment")])

    k, clock, host = world("edition", editions=True, lookback=True)
    ready(k, clock, host)
    got, items = packet(k)
    send(k, got, items[0])
    note = notices(k)[0]
    out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-e", clock[0])
    check("K13-T7 with editions on a look-back waits for its window",
          out == [] and candidates.decisions_of(k.store, note["id"])[-1]["reason"] == "edition_window",
          [out, candidates.decisions_of(k.store, note["id"])[-1]])
    return k


def part_cards_gates(base):
    """K13 merge: the card sender obeys what text delivery obeys, and a forgotten notice leaves its card."""
    from hermes_muse.kernel import cards, detectors, native, recheck
    from hermes_muse.kernel.store import keys
    noon = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()
    host = FakeHost(lambda: noon)
    host.sessions.user_source_of = lambda sid: "desktop"
    host.sessions.source_of = lambda sid: "desktop"
    job = {"id": "j", "deliver": "bot-chat"}

    homes = []

    def world(**prefs):
        homes.append(base / f"w{len(homes)}")
        homes[-1].mkdir()
        home = make_home(homes[-1], {"ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None, "native_ui": True, **prefs})
        return Kernel(home, adapter=host, clock=lambda: noon)

    def draft(k, **extra):
        return notifier.draft(k, text="Cardword", title="Cardword", upstream_id="gmail:message:gate", evidence=["o1"], now=noon, **extra)

    def claim(k, at=noon):
        return notifier.claim(k, job, None, at, native="bot", message={})

    def shadow(k):
        (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"native_ui": true, "shadow": true} -->\n')

    def proactive_off(k):
        (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"native_ui": true, "proactive": false} -->\n')

    for name, prefs, after, then in (("an edition not yet open", {"editions": True, "start_hour": 15}, None, "scheduled"),
                                     ("a re-check not yet answered", {"recheck": "on"}, None, "scheduled"),
                                     ("an edition editor that has not answered", {"editions": True, "edition_editor": "on", "start_hour": 15}, None, "scheduled"),
                                     ("proactive switched off since the draft", {}, proactive_off, "withdrawn"),
                                     ("shadow mode switched on since the draft", {}, shadow, "withdrawn")):
        k = world(**prefs)
        e = draft(k, model_text=True)
        if after:
            after(k)
        check(f"CARD no card goes out past {name}",
              e["state"] == "scheduled" and claim(k) == [] and k.store.get(e["id"])["state"] == then, k.store.get(e["id"]))

    k = world()
    e = draft(k, model_text=True)
    claim(k)
    check("CARD an unconfirmed card may be re-posted", len(native.uncertain(k, {"id": "bot"}, noon)) == 1)
    shadow(k)
    check("CARD shadow mode stops the re-post of a card it would hold back", native.uncertain(k, {"id": "bot"}, noon) == [])
    with k.store.atomic():
        recheck.forget_notices(k, [k.store.get(e["id"])], noon)
    moved = native.result(k, e["id"], {"ok": False, "error": "no_conversation"}, noon)
    check("CARD a forgotten card Hermes refused is not rescheduled as empty text", moved["state"] == "failed", moved)

    k = world()
    detectors.unreviewed(k, {"id": "detector:x", "payload": {"spec": {}}}, [{"key": "a", "title": "Cardword"}], noon)
    note = claim(k)[0]
    native.result(k, note["id"], {"ok": True, "card_id": keys.card_id(note["id"]), "status": "posted"}, noon)
    seen = cards.view(k.store, k.adapter, keys.card_id(note["id"]), home=k.home)
    check("CARD a code notice posts as a card without rating buttons", "Cardword" in seen["text"] and seen["actions"] == [], seen)
    hinted = hooks.Hooks(k).card_hint(noon)
    with k.store.atomic():
        recheck.forget_notices(k, [k.store.get(note["id"])], noon)
    seen = cards.view(k.store, k.adapter, keys.card_id(note["id"]), home=k.home)
    try:
        pressed = cards.press(k, keys.card_id(note["id"]), action="useful", now=noon)
    except KeyError:
        pressed = None
    check("CARD a forgotten notice shows no text, takes no press and leaves the model's card list",
          "Cardword" in hinted and seen["forgotten"] and "Cardword" not in json.dumps(seen) and seen["actions"] == []
          and pressed is None and hooks.Hooks(k).card_hint(noon) == "", [hinted, seen, pressed])
    return k


def part_cards(base):
    """K13-T22: what a delivered card offers, and that a press changes only what it offers."""
    from hermes_muse.content_io import DomainError
    from gateway import plugin_cards
    from hermes_muse.kernel import cards, commitments, native, suggestions
    from hermes_muse.kernel.store import keys
    noon = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()
    host = FakeHost(lambda: noon)
    host.sessions.user_source_of = lambda sid: {"bot": "desktop", "other-bot": "desktop"}.get(sid, "other")
    host.sessions.source_of = lambda sid: "desktop"
    home = make_home(base, {"ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None})
    k = Kernel(home, adapter=host, clock=lambda: noon)
    seq = [0]

    def sent(chat="bot", **draft):
        seq[0] += 1
        draft.setdefault("upstream_id", f"gmail:message:card{seq[0]}")
        e = notifier.draft(k, text=f"Card {seq[0]}", now=noon, **draft)
        return mark_sent(k.store.get(e["id"]), chat)

    def mark_sent(e, chat="bot"):
        if e["state"] == "drafted":
            e = patch(k.store, e["id"], "scheduled", reason="test", now=noon)
        patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": chat} if chat else {}, now=noon)
        return patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": noon}, now=noon)["id"]

    def view(n):
        return cards.view(k.store, k.adapter, keys.card_id(n), home=home, now=noon)

    def bodies(n):
        return [a["body"] for a in view(n)["actions"]]

    def press(n, **body):
        try:
            return cards.press(k, keys.card_id(n), now=noon, **body)["result"]
        except (PermissionError, cards.Refused, DomainError) as exc:
            return f"{type(exc).__name__}: {exc}"

    def row(n):
        e = k.store.get(n)
        return e["state"], e["version"], e["payload"].get("answer"), e["payload"].get("feedback")

    ratings = [{"action": v} for v in ("useful", "not_useful", "stop")]
    ask = sent(kind="ask", options=["Merge", "Wait"], recommendation="Merge")
    bare = native.card(k, k.store.get(ask))
    check("CARD a card claimed before the directive existed is rebuilt without one, so a re-post stays identical",
          set(bare) == {"id", "text"}, bare)
    patch(k.store, ask, reason="test", payload={"ui_card": 2}, now=noon)
    card = native.card(k, k.store.get(ask))
    check("CARD the posted card is one Hermes admits, its directive carrying the card id and the card's own text",
          plugin_cards.validate(card, "hermes-muse")[1] is None
          and card["directive"]["attrs"] == {"notice_id": keys.card_id(ask), "text": card["text"]}, card)
    for label, filler in (("newlines", "a\n" * 990), ("quotes", '"' * 1990), ("control characters", "\x01" * 1990)):
        long = {**k.store.get(ask), "payload": {**k.store.get(ask)["payload"], "text": filler}}
        card = native.card(k, long)
        attrs = card["directive"]["attrs"]
        check(f"CARD long {label} are clipped in the attributes only, to what Hermes admits",
              plugin_cards.validate(card, "hermes-muse")[1] is None and attrs["text"].endswith("…")
              and card["text"].startswith(attrs["text"][:-1]) and len(card["text"]) > len(attrs["text"]),
              (len(card["text"]), len(attrs["text"])))
    v = view(ask)
    check("CARD an open question offers its options and the ratings, with the card's own text",
          bodies(ask) == [{"choice": "Merge"}, {"choice": "Wait"}, *ratings] and v["text"].startswith("Card 1")
          and v["recommendation"] == "Merge" and v["status"] == "sent" and v["note"] is None, v)
    before = row(ask)
    check("CARD a choice the notice does not offer changes nothing",
          press(ask, choice="Delete").startswith("DomainError") and press(ask, action="done").startswith("Refused")
          and row(ask) == before)
    first = press(ask, choice="Merge")
    answered = row(ask)
    check("CARD an answer is recorded once; a replay is unchanged and another choice is refused",
          first == "recorded" and answered[2]["choice"] == "Merge" and press(ask, choice="Merge") == "unchanged"
          and "already answered" in press(ask, choice="Wait") and row(ask) == answered
          and bodies(ask) == ratings and view(ask)["answer"] == "Merge", (first, answered))
    check("CARD a rating is recorded once and not changed from the card",
          press(ask, action="useful") == "recorded" and press(ask, action="useful") == "unchanged"
          and "already rated" in press(ask, action="stop") and bodies(ask) == [] and row(ask)[3]["value"] == "useful")

    for label, chat in (("no card", None), ("a machine session's row", "machine")):
        stray = sent(chat=chat)
        before = row(stray)
        check(f"CARD a notice with {label} has no buttons and a press writes nothing",
              bodies(stray) == [] and view(stray)["note"] and press(stray, action="useful").startswith("PermissionError")
              and row(stray) == before, view(stray))
    try:
        cards.press(k, "notice-" + "0" * 16, action="useful", now=noon)
        forged = "pressed"
    except KeyError:
        forged = "unknown"
    check("CARD a forged id is unknown", forged == "unknown"
          and cards.view(k.store, k.adapter, "notice-" + "0" * 16, home=home) is None
          and cards.view(k.store, k.adapter, "goal-x", home=home) is None, forged)

    pending = notifier.draft(k, text="Not delivered yet", upstream_id="gmail:message:pending", now=noon)["id"]
    check("CARD an unconfirmed delivery offers nothing", bodies(pending) == []
          and press(pending, action="useful").startswith(("Refused", "PermissionError")) and row(pending)[3] is None)

    started = sent(extra={"card": {"prompt": "Draft a short reply"}})
    posted = native.card(k, k.store.get(started))["text"]
    check("CARD a Start card's posted text carries the deck line, and the card offers Hide beside the ratings",
          'Reply "start"' in posted and "Draft a short reply" in posted and bodies(started) == [*ratings, {"action": "hide"}]
          and 'Reply "start"' in view(started)["text"], (posted, bodies(started)))
    hid = press(started, action="hide")
    check("CARD Hide goes through deck.hide once, drops the deck line and offers Undo; a repeat is unchanged",
          hid == "recorded" and press(started, action="hide") == "unchanged"
          and k.store.get(started)["payload"]["card"].get("hidden") == noon
          and bodies(started) == [*ratings, {"action": "undo"}] and 'Reply "start"' not in view(started)["text"], (hid, bodies(started)))
    back = press(started, action="undo")
    check("CARD Undo restores exactly what Hide wrote; a second Undo, or Hide on a notice without a card, is refused",
          back == "recorded" and "hidden" not in k.store.get(started)["payload"]["card"] and bodies(started) == [*ratings, {"action": "hide"}]
          and press(started, action="undo").startswith("Refused") and press(ask, action="hide").startswith("Refused"),
          (back, k.store.get(started)["payload"]["card"]))

    old = sent(kind="ask", options=["Yes", "No"])
    supersede = notifier.supersede(k, old, text="A new development", evidence=["mail:2"], now=noon)
    before = row(old)
    check("CARD a press on a replaced notice changes nothing and says why",
          supersede["state"] != "withdrawn" and bodies(old) == [] and "newer update" in view(old)["note"]
          and "newer update" in press(old, choice="Yes") and row(old) == before, (supersede["state"], view(old)))

    due = commitments.add(k, "signal:c1", what="send the report", due_at=noon - 60, now=noon)
    commitments.due(k, noon)
    reminder = next(n for n in k.store.query("notice") if f"commitment:{due['id']}" in (n["payload"].get("evidence") or ()))
    reminder = mark_sent(reminder)
    offered = bodies(reminder)
    done = press(reminder, action="done")
    check("CARD a reminder offers Done and Drop, closes the commitment once and refuses the other after",
          offered == [{"action": "done"}, {"action": "dropped"}] and done == "recorded"
          and k.store.get(due["id"])["state"] == "done" and press(reminder, action="done") == "unchanged"
          and press(reminder, action="dropped").startswith("Refused") and k.store.get(due["id"])["state"] == "done",
          (offered, done))

    for action, state_after in (("accept", "accepted"), ("dismiss", "dismissed")):
        suggestions.add(k, "commitment", f"signal:s-{action}", now=noon, fields={"what": f"call the bank ({action})",
                                                  "quote": "maybe", "due_at": None, "due_kind": "commitment"})
        suggestions.due(k, noon)
        row_ = next(e for e in k.store.query("suggestion", state="pending"))
        note_ = next(n for n in k.store.query("notice") if f"suggestion:{row_['id']}" in (n["payload"].get("evidence") or ()))
        note_ = mark_sent(note_)
        offered = bodies(note_)
        result = press(note_, action=action)
        check(f"CARD a suggestion's {action} button goes through the suggestion writer once",
              offered == [{"action": "accept"}, {"action": "dismiss"}] and result == "recorded"
              and k.store.get(row_["id"])["state"] == state_after and press(note_, action=action) == "unchanged",
              (offered, result, k.store.get(row_["id"])["state"]))
    return k


def part_ui(base):
    """K13-T21: the gateway UI worker claims for Bot Chat, classifies every card answer and yields to text delivery."""
    import asyncio
    import time
    from hermes_muse.health import invariants
    from hermes_muse.host.ui import UI
    from hermes_muse.kernel import native
    from hermes_muse.kernel.store import keys
    from hermes_muse.ui import Bridge
    noon = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()

    class Surfaces:
        def __init__(self):
            self.answers, self.posted, self.here, self.grant = [], [], False, True

        def capable(self):
            return self.grant

        def card_buttons(self):
            return None  # unknown: cards stay cards

        def present(self):
            return self.here

        async def card(self, card, session_key):
            self.posted.append((card, session_key))
            answer = self.answers.pop(0) if self.answers else {"ok": True, "card_id": card["id"], "status": "queued"}
            if isinstance(answer, BaseException):
                raise answer
            return answer

    def world(name, **prefs):
        (base / name).mkdir()
        clock = [noon]
        host = FakeHost(lambda: clock[0])
        host.chats = [{"id": "bot", "session_key": "agent:local:bot"}]
        host.sessions.bot_chats = lambda: host.chats
        host.sessions.user_source_of = lambda sid: "other" if sid == "machine" else "desktop"
        host.config = SimpleNamespace(get=lambda: {}, enabled=lambda: True)
        home = make_home(base / name, {"native_ui": True, "ordinary_per_day": None, **prefs})
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        ui = Surfaces()
        return k, host, ui, Bridge(k, ui), clock

    def note(k, n, priority="ordinary"):
        return notifier.draft(k, text=f"Card check {n}", priority=priority, upstream_id=f"gmail:message:ui{n}", title=f"T{n}",
                              now=k.clock())["id"]

    def step(bridge):
        return asyncio.run(bridge.step())

    def state(k, notice):
        e = k.store.get(notice)
        return e["state"], e["payload"]

    def text_run(k, host):
        return run_deliver(k, host)

    # delivered once; the heartbeat hands every other notice to the worker
    k, host, ui, bridge, clock = world("sent")
    one = note(k, 1)
    ok = step(bridge)
    s, p = state(k, one)
    card = ui.posted[0][0]
    check("UI card: posted to the Bot Chat route with the delivered text, sent with its receipt",
          ok is True and s == "sent" and p["sent_at"] == noon and p["ui_receipt"] == card["id"] and ui.posted[0][1] == "agent:local:bot"
          and card["text"].startswith("Card check 1") and set(card) == {"id", "text", "directive"} and p["ui_card"] == 2
          and card["directive"] == {"name": "muse-notice", "attrs": {"notice_id": card["id"], "text": card["text"]}}
          and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", card["id"]) and keys.notice_of_card(card["id"]) == one, (s, card))
    two = note(k, 2)
    silent = text_run(k, host)
    hint = hooks.Hooks(k, clock=k.clock).card_hint(k.clock())
    check("UI the next turn is told what the card said (Hermes never gives the model a card's text)",
          one in hint and "Card check 1" in hint and hooks.Hooks(k, clock=k.clock).card_hint(k.clock() + D + 1) == "", hint)
    check("UI one sender: muse-deliver skips while the heartbeat is fresh", silent == "" and state(k, two)[0] == "scheduled")
    step(bridge)
    step(bridge)
    check("UI sent cards are never posted again", [c["id"] for c, _ in ui.posted] == [keys.card_id(one), keys.card_id(two)])
    three = note(k, 3)
    clock[0] = noon + native.STALE
    late = text_run(k, host)
    check("UI stale heartbeat (worker gone, gateway restarted): text delivery takes over", "Card check 3" in late, late)
    four = note(k, 4)
    k.store.set_meta(native.WORKER, {"at": clock[0] + 3600, "owner": "dead"})
    check("UI wrong clock: a heartbeat from the future does not hold delivery", "Card check 4" in text_run(k, host))
    five = note(k, 5)
    native.beat(k.store, "dead", clock[0])
    bridge2 = Bridge(k, ui)
    native.rest(k.store, bridge2.owner)
    check("UI two processes: one cannot clear the other's heartbeat", k.store.meta(native.WORKER)["owner"] == "dead")

    # cannot deliver: no grant, not exactly one Bot Chat, another route, paused job, host switch
    for name, break_it in (("no_grant", lambda h, u: setattr(u, "grant", False)), ("no_chat", lambda h, u: h.chats.clear()),
                           ("two_chats", lambda h, u: h.chats.append({"id": "bot2", "session_key": "agent:local:bot2"})),
                           ("no_route_key", lambda h, u: h.chats[0].update(session_key="")),
                           ("machine_chat", lambda h, u: h.chats[0].update(id="machine")),
                           ("other_route", lambda h, u: h.cron_jobs.update(deliver={"id": "job-deliver", "deliver": "telegram", "enabled": True})),
                           ("paused", lambda h, u: h.cron_jobs.update(deliver={"id": "job-deliver", "deliver": "bot-chat", "enabled": False}))):
        k, host, ui, bridge, clock = world(name)
        native.beat(k.store, bridge.owner, clock[0])
        break_it(host, ui)
        n = note(k, name)
        ok = step(bridge)
        check(f"UI cannot deliver ({name}): no claim, no heartbeat, text still goes",
              ok is True and not ui.posted and k.store.meta(native.WORKER) is None
              and (name == "paused" or "Card check" in text_run(k, host)), state(k, n)[0])

    # a definite refusal goes back to text, whatever else the worker is doing
    for code in native.NOT_SHOWN:
        k, host, ui, bridge, clock = world(f"refused_{code}")
        n = note(k, code, "urgent")
        host.woken.clear()
        ui.answers = [{"ok": False, "error": code}]
        ok = step(bridge)
        s, p = state(k, n)
        first = (s == "scheduled" and p["text_only"] and p["ui_claim"] is None and host.woken == ["job-deliver"]
                 and ok is (code == "invalid_card"))  # one bad card does not stand the worker down
        step(bridge)  # a healthy poll must not take it again
        sent_as_text = text_run(k, host)
        host.receipts["exec-1"] = {"status": "sent", "outcome": "delivered"}
        k.tick()
        check(f"UI refusal {code}: scheduled for text only, sent once by muse-deliver under a fresh heartbeat",
              first and len(ui.posted) == 1 and k.store.meta(native.WORKER) is not None and "Card check" in sent_as_text
              and state(k, n)[0] == "sent" and text_run(k, host) == "", (first, s, state(k, n)[0]))

    k, host, ui, bridge, clock = world("limited")
    n = note(k, "rl")
    ui.answers = [{"ok": False, "error": "rate_limited"}]
    ok = step(bridge)
    s, p = state(k, n)
    held = ok is True and s == "scheduled" and p["next_eligible"] == noon + native.RATE_BACKOFF and not p["text_only"]
    clock[0] = noon + native.RATE_BACKOFF
    step(bridge)
    check("UI rate_limited: kept for the worker and retried after a backoff", held and state(k, n)[0] == "sent" and len(ui.posted) == 2, s)

    for label, answer in (("cancelled", {"ok": False, "error": "cancelled", "certain": False}),
                          ("post_failed", {"ok": False, "error": "post_failed", "certain": False}),
                          ("timeout", {"ok": False, "error": "timeout", "certain": False}),
                          ("card_conflict", {"ok": False, "error": "card_conflict"}), ("new_code", {"ok": False, "error": "brand_new"}),
                          ("garbage", {})):
        k, host, ui, bridge, clock = world(f"unsure_{label}")
        first, second = note(k, f"{label}a"), note(k, f"{label}b")
        ui.answers = [answer]
        ok = step(bridge)
        states = sorted(state(k, x)[0] for x in (first, second))
        check(f"UI uncertain {label}: unknown and never resent; the untried one goes to text",
              ok is False and states == ["scheduled", "unknown"] and len(ui.posted) == 1, states)
        native.rest(k.store, bridge.owner)
        again = text_run(k, host)
        check(f"UI uncertain {label}: text delivery carries only the untried notice",
              again.count("Card check") == 1 and sorted(state(k, x)[0] for x in (first, second)) == ["sending", "unknown"], again)

    k, host, ui, bridge, clock = world("crash")
    first, second = note(k, "c1"), note(k, "c2")
    ui.answers = [asyncio.CancelledError()]
    try:
        step(bridge)
        cancelled = False
    except asyncio.CancelledError:
        cancelled = True
    states = sorted(state(k, x)[0] for x in (first, second))
    check("UI unload mid-post: the posted one waits for its answer, the untried one is released",
          cancelled and states == ["scheduled", "sending"], states)
    hung = next(x for x in (first, second) if state(k, x)[0] == "sending")
    clock[0] = noon + 601
    stuck = invariants.native_delivery(k.store, clock[0])
    k.tick()
    waiting = state(k, hung)[0]
    clock[0] = noon + 2 * H + 1
    k.tick()
    again = text_run(k, host)
    check("UI crash between claim and answer: no receipt is read, sending -> unknown, never resent, Health reports it",
          waiting == "sending" and state(k, hung)[0] == "unknown" and stuck["level"] == "medium"
          and invariants.native_delivery(k.store, clock[0])["level"] == "medium" and again.count("Card check") == 1,
          (waiting, state(k, hung)[0], stuck))

    k, host, ui, bridge, clock = world("cancel_claim")
    n = note(k, "cc")
    claim_now = bridge._claim
    import threading
    in_claim = threading.Event()  # cancel only once the claim thread runs: the poll's own tick may take longer than any fixed wait
    bridge._claim = lambda *a: in_claim.set() or time.sleep(0.2) or claim_now(*a)

    async def unload():
        task = asyncio.ensure_future(bridge.step())
        while not in_claim.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return task.cancelled()

    cancelled = asyncio.run(unload())
    s, p = state(k, n)
    check("UI unload mid-claim: nothing was posted, so the claim goes back to text", cancelled and not ui.posted
          and s == "scheduled" and p["text_only"], (cancelled, s))
    k, host, ui, bridge, clock = world("render")
    n = note(k, "r")
    original, native.card = native.card, lambda *a: (_ for _ in ()).throw(OSError("attachment"))
    try:
        step(bridge)
    except OSError:
        pass
    finally:
        native.card = original
    check("UI a card that cannot be built goes to text, not to unknown", state(k, n)[0] == "scheduled", state(k, n)[0])

    k, host, ui, bridge, clock = world("presence")
    ui.here = True
    later, now_ = note(k, "p1"), note(k, "p2", "urgent")
    step(bridge)
    s, p = state(k, later)
    reasons = [d["payload"]["reason"] for d in k.store.query("decision")]
    held = s == "scheduled" and p["next_eligible"] == noon + 900 and state(k, now_)[0] == "sent" and "presence_active" in reasons
    ui.here, clock[0] = False, noon + 900
    step(bridge)
    check("UI presence: a non-urgent notice waits 15 minutes, urgent does not, and nobody there means no hold",
          held and state(k, later)[0] == "sent", (s, reasons))

    k, host, ui, bridge, clock = world("quiet")
    clock[0] = noon + 11 * H  # 23:00, outside waking hours
    n = note(k, "q")
    step(bridge)
    check("UI the worker claims through the same gates: quiet hours hold a card too", not ui.posted and state(k, n)[0] == "scheduled")

    k, host, ui, bridge, clock = world("off", native_ui=False)
    note(k, "off")
    native.beat(k.store, "old", clock[0])
    stopped = step(bridge)
    check("UI pref off: the worker ends, and a leftover heartbeat holds nothing",
          stopped is None and not ui.posted and "Card check" in text_run(k, host))

    # the Dashboard flips native_ui off while the worker runs: the next poll ends it, and muse-deliver sends the text at once
    from hermes_muse.kernel import preferences as prefs_mod
    k, host, ui, bridge, clock = world("flip")
    note(k, "flip")
    native.beat(k.store, bridge.owner, clock[0])
    held = "Card check" not in text_run(k, host)  # fresh heartbeat and pref on: the worker's to send
    prefs_mod.update(k.home, {"native_ui": False}, expected_revision=prefs_mod.snapshot(k.home)["revision"])
    sent_text = "Card check" in text_run(k, host)  # no wait for the heartbeat to go stale
    stopped = step(bridge)
    check("UI pref flipped off: muse-deliver sends text on its next run, and the worker ends on its next poll and drops its heartbeat",
          held and sent_text and stopped is None and k.store.meta(native.WORKER) is None, (held, sent_text, stopped))

    # the supervised task: started once from a hook, not at all with the pref off, cleared on unload
    spawned = []
    k, host, ui, bridge, clock = world("start")
    ui.spawn = lambda run, done: spawned.append((run, done)) or True
    bridge.ensure()
    bridge.ensure()
    once = len(spawned) == 1
    spawned[0][1]()
    bridge.ensure()
    native.beat(k.store, bridge.owner, clock[0])
    bridge.close()
    bridge.ensure()
    check("UI one worker; restarted after it ends; unload clears the heartbeat and stops starts",
          once and len(spawned) == 2 and k.store.meta(native.WORKER) is None)
    k, host, ui, bridge, clock = world("start_off", native_ui=False)
    ui.spawn = lambda run, done: spawned.append(run)
    before = len(spawned)
    bridge.ensure()
    check("UI pref off: no task and no heartbeat", len(spawned) == before and k.store.meta(native.WORKER) is None)
    check("UI invalid preferences: ensure never raises into a turn",
          (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse {bad -->\n") > 0 and bridge.ensure() is None)

    # -- review fixes: backoff, one notice at a time, recovery of uncertain cards --
    from hermes_muse import ui as bridge_module
    from hermes_muse.host.sessions import clean

    uncertain = {"ok": False, "error": "post_failed", "certain": False}
    k, host, ui, bridge, clock = world("probe")
    one = note(k, "pr1")
    ui.answers = [uncertain, uncertain]
    step(bridge)
    two = note(k, "pr2")
    clock[0] += 60
    second = step(bridge)
    blocked = second is False and state(k, two)[0] == "scheduled" and bridge.delay == 120 and ui.posted[1] == ui.posted[0]
    ui.answers = [{"ok": True, "card_id": keys.card_id(one), "status": "duplicate"}]
    clock[0] += 120
    third = step(bridge)
    check("UI after an uncertain card nothing new is claimed until the same card, re-posted, succeeds",
          blocked and third is True and state(k, one)[0] == "sent" and state(k, one)[1]["sent_at"] == noon
          and state(k, two)[0] == "sent" and bridge.delay == bridge_module.POLL and len(ui.posted) == 4,
          (blocked, third, state(k, one)[0], state(k, two)[0], bridge.delay, len(ui.posted)))

    k, host, ui, bridge, clock = world("cap")
    one = note(k, "cap1")
    ui.answers = [uncertain] * (1 + native.PROBES)
    for _ in range(1 + native.PROBES):
        step(bridge)
        clock[0] += 600
    two = note(k, "cap2")
    idle_delay = bridge.delay
    step(bridge)
    check("UI probes are capped: an unresolved card stays unknown and new notices are claimed again",
          idle_delay == bridge_module.MAX_BACKOFF and state(k, one)[0] == "unknown" and state(k, two)[0] == "sent"
          and len(ui.posted) == 2 + native.PROBES, (idle_delay, state(k, one)[0], state(k, two)[0], len(ui.posted)))

    k, host, ui, bridge, clock = world("idle")
    note(k, "idle")
    ui.answers = [{"ok": False, "error": "no_conversation"}]
    step(bridge)
    native.rest(k.store, bridge.owner)
    step(bridge)
    check("UI an idle poll does not reset the backoff, and a failing worker writes no heartbeat",
          bridge.delay == 60 and k.store.meta(native.WORKER) is None, (bridge.delay, k.store.meta(native.WORKER)))

    k, host, ui, bridge, clock = world("one_card")
    long = notifier.draft(k, text="x" * 1990, priority="urgent", upstream_id="gmail:message:long", title="L", now=noon)["id"]
    two = note(k, "after-long")
    host.woken.clear()
    ok = step(bridge)
    s, p = state(k, long)
    check("UI a card over 2000 characters goes to text unposted and is not a worker failure",
          ok is True and bridge.delay == bridge_module.POLL and s == "scheduled" and p["text_only"]
          and state(k, two)[0] == "sent" and len(ui.posted) == 1 and host.woken == ["job-deliver"]
          and k.store.meta(native.WORKER) is not None, (ok, s, state(k, two)[0], len(ui.posted)))
    three = note(k, "refused-one")
    ui.answers = [{"ok": False, "error": "invalid_card"}]
    check("UI invalid_card for one notice does not stand the worker down",
          step(bridge) is True and bridge.delay == bridge_module.POLL and state(k, three)[1]["text_only"])

    k, host, ui, bridge, clock = world("secret")
    notifier.draft(k, text="Deploy failed; token: sk-abcdefghijklmnopqrstuvwxyz0123456789 password=hunter2abc",
                   priority="urgent", upstream_id="gmail:message:sec", title="S", now=noon)
    step(bridge)
    sent = k.store.query("notice", state="sent")
    text = ui.posted[0][0]["text"]
    check("UI card text leaves through the same redaction as text delivery",
          "sk-abc" not in text and "hunter2abc" not in text and text == clean(notifier.message(sent, home=k.home)), text)

    k, host, ui, bridge, clock = world("hang", min_gap_minutes=0)
    ids = [note(k, f"h{i}", "urgent") for i in range(3)]

    async def hung():
        gate = asyncio.Event()

        async def card(card, session_key):
            ui.posted.append((card, session_key))
            await gate.wait()
            return {"ok": True, "card_id": card["id"], "status": "queued"}

        ui.card = card
        task = asyncio.ensure_future(bridge.step())
        for _ in range(500):  # the tick and the claim run in a thread: wait for the post, not for a fixed time
            if ui.posted:
                break
            await asyncio.sleep(0.01)
        during = sorted(state(k, i)[0] for i in ids)
        await asyncio.wait({task}, timeout=2)
        done = task.done()
        gate.set()
        await asyncio.sleep(0.05)
        return during, done

    limit, bridge_module.CARD_TIMEOUT = getattr(bridge_module, "CARD_TIMEOUT", None), 0.2
    try:
        during, done = asyncio.run(hung())
    finally:
        bridge_module.CARD_TIMEOUT = limit
    check("UI one claim at a time: a hung post strands one notice, and times out as uncertain",
          during == ["scheduled", "scheduled", "sending"] and done and len(ui.posted) == 1
          and sorted(state(k, i)[0] for i in ids) == ["scheduled", "scheduled", "unknown"], (during, done))

    k, host, ui, bridge, clock = world("bundle", min_gap_minutes=180, bundle_max=3, daily_max=10)
    ids = [note(k, f"b{i}") for i in range(4)]
    step(bridge)
    check("UI cards claimed one by one still pace as one message (bundle_max, not min_gap between them)",
          sorted(state(k, i)[0] for i in ids) == ["scheduled", "sent", "sent", "sent"] and len(ui.posted) == 3,
          [state(k, i)[0] for i in ids])

    k, host, ui, bridge, clock = world("released_paced", min_gap_minutes=180)
    first, second = note(k, "rp1"), note(k, "rp2")
    ui.answers = [{"ok": True, "status": "queued", "card_id": "a"}, {"ok": False, "error": "consent_required"}]
    step(bridge)
    clock[0] += 30
    out = text_run(k, host)
    check("UI a notice released to text does not wait for min_gap again", "Card check" in out,
          (out, state(k, first)[0], state(k, second)))

    for status in ("duplicate", "queued"):
        k, host, ui, bridge, clock = world(f"restart_{status}")
        n = note(k, status)
        notifier.claim(k, host.cron.job("deliver"), None, noon, native="bot", message={})  # posted or not: unknown
        clock[0] += 3 * H
        k.tick()
        was = state(k, n)[0]
        ui.answers = [{"ok": True, "card_id": keys.card_id(n), "status": status}]
        step(bridge)
        check(f"UI a restarted worker re-posts an uncertain card with the same id ({status} -> sent)",
              was == "unknown" and state(k, n)[0] == "sent" and ui.posted[0][0]["id"] == keys.card_id(n)
              and ui.posted[0][0]["text"] == "Card check " + status + ui.posted[0][0]["text"][len("Card check " + status):],
              (was, state(k, n)[0]))

    for name, chats in (("moved_chat", [{"id": "bot9", "session_key": "agent:local:bot"}]),
                        ("superseded_chat", [{"id": "bot", "session_key": "agent:local:bot", "superseded": 1}])):
        k, host, ui, bridge, clock = world(name)
        n = note(k, name)
        notifier.claim(k, host.cron.job("deliver"), None, noon, native="bot", message={})
        host.chats[:] = chats
        step(bridge)
        check(f"UI no re-post into another conversation ({name}): Hermes would show the card twice",
              not ui.posted and state(k, n)[0] == "sending", state(k, n)[0])

    k, host, ui, bridge, clock = world("blocked_probe")
    notifier.draft(k, text="Card check bl", priority="ordinary", upstream_id="gmail:message:bl", title="B", topic="noise", now=noon)
    notifier.claim(k, host.cron.job("deliver"), None, noon, native="bot", message={})
    (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
        (k.home / "muse" / "PROACTIVE_PREFERENCES.md").read_text().replace('"native_ui": true', '"native_ui": true, "blocked_topics": ["noise"]')
        .replace('"blocked_topics": [], ', "", 1))
    two = note(k, "after-blocked")
    step(bridge)
    check("UI a blocked topic is not re-posted and does not keep the worker from new notices",
          len(ui.posted) == 1 and state(k, two)[0] == "sent", (len(ui.posted), state(k, two)[0]))

    k, host, ui, bridge, clock = world("probe_refused")
    n = note(k, "prf")
    ui.answers = [uncertain, {"ok": False, "error": "no_conversation"}, {"ok": False, "error": "card_conflict"}]
    step(bridge)
    step(bridge)
    kept = state(k, n)[0]
    step(bridge)
    step(bridge)
    check("UI a refused re-post proves nothing: the card is never released, and a conflict ends probing",
          kept == "unknown" and state(k, n)[0] == "unknown" and len(ui.posted) == 3 and text_run(k, host) == "",
          (kept, state(k, n)[0], len(ui.posted)))

    k, host, ui, bridge, clock = world("held_presence")
    ui.here = True
    n = note(k, "hp")
    for i in range(5):
        step(bridge)
        if i < 4:
            assert state(k, n)[0] == "scheduled", i
            clock[0] += 900
    check("UI presence stops holding a notice after four holds", state(k, n)[0] == "sent"
          and state(k, n)[1]["presence_holds"] == 4, state(k, n))

    k, host, ui, bridge, clock = world("warn_once")
    (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse {bad -->\n")
    with mock.patch.object(bridge_module.log, "warning") as warned:
        bridge.ensure()
        bridge.ensure()
    check("UI invalid preferences are logged once", warned.call_count == 1, warned.call_count)

    # host wrapper: plain answers on a Hermes without any of it, and presence by idle time only
    bare = UI(SimpleNamespace(), base)
    clients = [{"idle_seconds": None, "can_alert": True}, {"idle_seconds": 7200, "can_alert": True}]
    idle = UI(SimpleNamespace(active_clients=lambda: clients), base)

    async def boom(card, session_key=None):
        raise RuntimeError("no")

    broken = asyncio.run(UI(SimpleNamespace(apost_card=boom), base).card({"id": "a", "text": "t"}, "k"))
    absent = bare.capable(), bare.present(), bare.spawn(None, None), broken
    try:
        import hermes_cli.plugins_capability_ctx  # noqa: F401
    except ImportError:
        print("UI SKIP hermes-agent not importable: host wrapper contract")
        return k
    away = idle.present()
    clients.append({"idle_seconds": 12, "can_alert": None})
    check("UI host: a Hermes without cards cannot; a raising post is uncertain; only recent input is presence",
          absent == (False, False, False, {"ok": False, "error": "exception", "certain": False})
          and not away and idle.present(), (absent, away))

    # the worker really runs as a task on the gateway loop, started from another thread
    from hermes_cli import plugin_messages
    original, ran, ended = plugin_messages._gateway_loop, [], []

    async def main():
        loop = asyncio.get_running_loop()
        plugin_messages._gateway_loop = lambda: (object(), loop)
        ctx = SimpleNamespace(spawn_task=lambda coro, name=None: loop.create_task(coro, name=name))

        async def work():
            ran.append(asyncio.get_running_loop() is loop)

        ok = await asyncio.to_thread(UI(ctx, base).spawn, work, lambda: ended.append(True))
        for _ in range(100):
            if ended:
                break
            await asyncio.sleep(0.01)
        return ok

    try:
        started = asyncio.run(main())
    finally:
        plugin_messages._gateway_loop = original
    check("UI host: spawn starts the task on the gateway loop from a hook thread and reports its end",
          started and ran == [True] and ended == [True], (started, ran, ended))

    # contract with the installed Hermes: every result code has a class, the ctx calls exist, the grant is known
    import inspect
    from gateway import plugin_cards as admit
    from hermes_cli import plugin_capabilities, plugin_cards, plugin_session
    from hermes_cli.plugins_context import PluginContext
    codes = set(re.findall(r'_err\("([a-z_]+)"', inspect.getsource(admit) + inspect.getsource(plugin_cards)))
    unsure = {"cancelled", "post_failed", "timeout", "card_conflict"}
    check("UI contract: every post_card refusal of this Hermes is classified",
          codes == set(native.NOT_SHOWN) | unsure | {"rate_limited"}, sorted(codes ^ (set(native.NOT_SHOWN) | unsure | {"rate_limited"})))
    check("UI contract: ctx methods, active_clients idle_seconds and the conversation.cards capability exist",
          all(callable(getattr(PluginContext, n, None)) for n in ("apost_card", "spawn_task", "has_capability", "active_clients"))
          and "session_key" in inspect.signature(PluginContext.apost_card).parameters
          and "idle_seconds" in inspect.getsource(plugin_session.active_clients)
          and plugin_capabilities.parse_declared_capabilities(["conversation.cards"]) == ["conversation.cards"]
          and "capabilities: [conversation.cards]" in (ROOT / "plugin.yaml").read_text())
    check("UI contract: a notice card id passes Hermes' own card validation",
          admit.validate({"id": keys.card_id("notice:0123456789abcdef"), "text": "x"}, "hermes-muse")[1] is None)
    return k


def part_ops(base):
    """K13-T30: scan wake, packet preview without side effects, Allow Again and the activity timeline."""
    from hermes_muse.kernel import candidates, ops, records
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    clock = [day + 10 * H]
    host = FakeHost(lambda: clock[0])
    (base / "ops").mkdir()
    off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "min_gap_minutes": 0, "daily_max": None}
    k = Kernel(make_home(base / "ops", off), adapter=host, clock=lambda: clock[0])
    seq = [0]

    def raised(call):
        try:
            call()
        except (KeyError, ValueError) as exc:
            return str(exc)
        return None

    host.cron_jobs["memory-upkeep"] = {"id": "job-intake", "enabled": True}
    first = ops.wake(k, "scan", clock[0])
    again = ops.wake(k, "scan", clock[0] + 60)
    clock[0] += ops.GAP + 1
    later = ops.wake(k, "scan", clock[0])
    check("K13-T30 Scan wakes the intake job once; a repeat inside the gap is busy and wakes nothing",
          first == {"result": "woken", "job": "memory-upkeep"} and again["result"] == "busy" and later["result"] == "woken"
          and host.woken == ["job-intake", "job-intake"], [first, again, later, host.woken])
    check("K13-T30 Check In Now is not an ops action: it is kernel.checkins.request, with one button", "check_in" not in ops.WAKE
          and raised(lambda: ops.wake(k, "check_in", clock[0])), list(ops.WAKE))
    host.cron_jobs["memory-upkeep"]["enabled"] = False
    check("K13-T30 a paused job is not woken, an absent job or an unknown action is an error, and only a wake that happened is logged",
          ops.wake(k, "scan", clock[0])["result"] == "paused" and host.woken == ["job-intake", "job-intake"]
          and raised(lambda: ops.wake(k, "other", clock[0])) and host.cron_jobs.pop("memory-upkeep")
          and raised(lambda: ops.wake(k, "scan", clock[0])) and [r["result"] for r in k.store.meta(ops.LOG)] == ["woken", "woken"],
          k.store.meta(ops.LOG))
    host.cron_jobs["memory-upkeep"] = {"id": "job-intake", "enabled": True}
    clock[0] += ops.GAP + 1
    k.build_packet("patrol", clock[0])
    host.add("chat", "user", "A synthetic note for the scan check", clock[0] - 5)
    k.tick()
    out = k.build_packet("intake")
    clock[0] += ops.GAP + 1
    check("K13-T30 a wake is busy while the job's packet is still out", ops.wake(k, "scan", clock[0])["result"] == "busy", None)
    patch(k.store, out["id"], "expired", reason="test", now=clock[0])

    def snapshot():
        return (len(k.store.query("packet")), [(e["id"], e["version"]) for e in k.store.query("signal")], k.store.meta("packet_counts"),
                k.store.meta(ops.LOG), len(host.woken))

    before = snapshot()
    shown = ops.preview(k.store, clock[0])
    raw = json.dumps(shown)
    check("K13-T30 a packet preview builds and issues nothing, wakes nothing and carries ids, counts and kinds only",
          snapshot() == before and shown["patrol"]["issued"] and shown["patrol"]["issued"]["id"].startswith("packet:")
          and "intake" in shown and shown["waiting"]["signals"] == 1 and "text" not in raw and "excerpt" not in raw, shown["patrol"])

    def add(topic, **extra):
        seq[0] += 1
        return notifier.draft(k, text=f"Notice {seq[0]}", title=f"N{seq[0]}", topic=topic, kind="tell", evidence=["o1"],
                              notice_key=f"src:ops-{seq[0]}", contract={"urgent_reason": "synthetic"},
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"}, now=clock[0], **extra)

    def send():
        for e in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{clock[0]}-{seq[0]}", clock[0]):
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, clock[0])

    clock[0] = day + 10 * H + D
    told = add("Visa")
    send()
    clock[0] += 2 * H
    held = add("visa")
    rule = candidates.topic_rule({"topic_pause_after": 2, "topic_pause_days": 14})
    listed = ops.topics(k.store, clock[0], rule)
    check("K13-T30 a topic resting after a send is listed and holds a new notice",
          held["state"] == "withdrawn" and [t["topic"] for t in listed] == ["visa"] and listed[0]["reason"] == "cooldown_active", listed)
    before_rows = [(e["id"], e["state"], e["version"]) for e in k.store.query("notice")]
    out = ops.allow_again(k, "visa", clock[0])
    after_rows = [(e["id"], e["state"], e["version"]) for e in k.store.query("notice")]
    clock[0] += 60
    free = add("visa")
    check("K13-T30 Allow Again lifts only that topic: no notice row changes, a new one is scheduled, other topics keep resting",
          out["result"] == "allowed" and before_rows == after_rows and free["state"] == "scheduled"
          and not ops.topics(k.store, clock[0], rule), [out, free["state"]])
    send()
    clock[0] += 60
    again = add("visa")
    check("K13-T30 what is sent after Allow Again rests the topic as usual; a repeat or an unknown topic is refused or unchanged",
          again["state"] == "withdrawn" and ops.allow_again(k, "visa", clock[0])["result"] == "allowed"
          and ops.allow_again(k, "visa", clock[0])["result"] == "unchanged"
          and raised(lambda: ops.allow_again(k, "never sent", clock[0])) and raised(lambda: ops.allow_again(k, "", clock[0])),
          [again["state"]])
    # a rating is the user's word: Allow again refuses it, and what other topics learned does not move
    clock[0] += D
    sent_cool = add("passport")
    send()
    stopped = add("rated topic")
    send()
    clock[0] += 60
    records.feedback(k, k.store.get(stopped["id"]), "stop", now=clock[0])
    offset_before = candidates.learned_offset(k.store, clock[0], "patrol")
    hold_before = ops.topics(k.store, clock[0], rule)
    refused = raised(lambda: ops.allow_again(k, "rated topic", clock[0]))
    probe = {"topic_key": "passport", "model_text": True, "priority": "ordinary"}
    cooled = candidates.cooling(candidates.history(k.store, clock[0]), probe, clock[0], rule=rule,
                                lifted=k.store.meta(candidates.ALLOWED))
    check("K13-T30 a stopped topic stays held (Allow again refuses it and says rated); other topics' rests and learned offsets are unchanged",
          refused and {t["topic"]: t["rated"] for t in hold_before} == {"rated topic": True, "passport": False}
          and ops.topics(k.store, clock[0], rule) == hold_before and cooled and cooled[0] == "cooldown_active"
          and candidates.learned_offset(k.store, clock[0], "patrol") == offset_before
          and ops.allow_again(k, "passport", clock[0])["result"] == "allowed"
          and [t["topic"] for t in ops.topics(k.store, clock[0], rule)] == ["rated topic"], [refused, hold_before])

    # the host refusing a wake gives the slot back; the daily cap stops a wake
    host.cron_jobs["memory-upkeep"] = {"id": "job-intake", "enabled": True}
    saved = host.cron.wake
    host.cron.wake = lambda job_id: False
    clock[0] += D
    was = (k.store.meta(ops.WAKE_AT) or {}).get("scan")
    failed = raised(lambda: ops.wake(k, "scan", clock[0]))
    host.cron.wake = saved
    reserved = (k.store.meta(ops.WAKE_AT) or {}).get("scan"), k.store.meta(ops.COUNTS)
    got = []
    for _ in range(ops.WAKES_PER_DAY + 1):
        clock[0] += ops.GAP + 1
        got.append(ops.wake(k, "scan", clock[0])["result"])
    check("K13-T30 a refused wake releases its slot; at most six wakes a day, then limit",
          failed and reserved[0] == was and got == ["woken"] * ops.WAKES_PER_DAY + ["limit"], [failed, reserved, got])
    clock[0] += D
    k.store.set_meta("circuit", {"patrol": {"until": clock[0] + H, "why": "failed"}})
    check("K13-T30 the cost breaker and the token cap are shown for the jobs they hold and never stop the scan wake",
          ops.held(k.store, "patrol", clock[0]) == clock[0] + H and ops.held(k.store, "intake", clock[0]) is None
          and (k.store.set_meta("circuit", {"agent jobs": {"until": clock[0] + H}}) or True)
          and ops.held(k.store, "patrol", clock[0]) == clock[0] + H and ops.held(k.store, "intake", clock[0]) is None
          and ops.wake(k, "scan", clock[0])["result"] == "woken", k.store.meta("circuit"))
    k.store.set_meta("circuit", {})
    # a writer-made rating shows in the timeline; the topic target is clipped
    rows = ops.activity(k.store, clock[0], 7, UTC)
    check("K13-T30 ratings appear in the timeline as feedback with the id and value only",
          any(r["type"] == "feedback" and r["id"] == stopped["id"] and r["value"] == "stop" and not r.get("text") for r in rows), None)
    rows = ops.activity(k.store, clock[0], 7, UTC)
    kinds = {r["type"] for r in rows}
    check("K13-T30 the activity timeline has days, runs-side decisions, deliveries and the controls used, ids and enums only",
          {"delivery", "decision", "ops"} <= kinds and all(r["day"] == datetime.fromtimestamp(r["at"], UTC).date().isoformat() for r in rows)
          and [r["at"] for r in rows] == sorted((r["at"] for r in rows), reverse=True)
          and not any(w in json.dumps(rows) for w in ("Notice 1", "N1", "Visa")) and {"allow_again"} <= {r.get("action") for r in rows},
          sorted(kinds))
    from hermes_muse.kernel import sources
    sources.record(k.store, "mail:synthacct", now=clock[0])
    rows = ops.activity(k.store, clock[0], 7, UTC)
    check("K13-T30 a checked source is in the timeline with its kind and state, never its account",
          [(r["kind"], r["state"]) for r in rows if r["type"] == "source"] == [("mail", "ok")] and "synthacct" not in json.dumps(rows), rows[:3])
    from hermes_muse.kernel import fence
    fence.audit(k.store, "patrol", "terminal", "denied", clock[0], UTC)
    fence.audit(k.store, "patrol", "terminal", "denied", clock[0], UTC)
    fence.audit(k.store, "patrol", "rm -rf /tmp/secret path", "denied", clock[0], UTC)
    rows = [r for r in ops.activity(k.store, clock[0], 7, UTC) if r["type"] == "fence"]
    check("K13-T30 the fence audit is in the timeline as job, tool name, reason and count only; a bad name is not echoed",
          {(r["job"], r["tool"], r["reason"], r["count"]) for r in rows} == {("patrol", "terminal", "denied", 2), ("patrol", "invalid", "denied", 1)}
          and "secret" not in json.dumps(rows), rows)
    return k
