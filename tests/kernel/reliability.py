"""Kernel acceptance part: job-run reliability fixes (a packet read of a ref without original text answers, a measure on a
non-check source is ignored, note and dream ids take a trailing .md and name the field, a read id takes a `<kind>:` ref prefix,
the fence's file refusal names skill_view, job prompts say to call muse_job directly). Synthetic data only."""
from kernel._common import *  # noqa: E402,F401,F403


def part_reliability(base):
    from hermes_muse.kernel import commitments, fence
    from hermes_muse.surface import JOB_ACTIONS, Surface

    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    clock = [day + 8 * H + 60]
    host = FakeHost(lambda: clock[0])
    host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
    home = make_home(base, {"start_hour": 7, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None,
                            "checkin_enabled": True, "checkin_time": "08:00", "interactive": False})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    ui, cron = Surface(k), {"kind": "cron", "session_id": "cronrun"}
    job = lambda action, data: ui.handle("muse_job", {"action": action, "data": data}, cron)  # noqa: E731
    manage = lambda data, who=cron: ui.handle("muse_manage", {"action": "read", "data": data}, who)  # noqa: E731

    # 1. a ref with no stored text answers available: false, never an error
    late = commitments.add(k, "chat:m1", what="Send the synthetic report", due_at=clock[0] - H, now=clock[0] - 2 * H)  # no tick: its reminder is not drafted
    pk = k.build_packet("checkin", clock[0])
    item_ref, commit_ref = pk["items"][0]["ref"], pk["context"]["overdue"][0]["ref"]
    answers = [job("read", {"packet_id": pk["id"], "ref": ref}) for ref in (item_ref, commit_ref, "mail:work", "sources_due")]
    check("reliability: muse_job read of a check-in item, a context ref, a source id or a context key is ok with available false",
          all(a["ok"] and a["result"]["available"] is False for a in answers)
          and "complete in Script Output" in answers[0]["result"]["reason"] and "only intake and nightly review" in answers[2]["result"]["reason"],
          answers)
    check("reliability: the read action says only intake and nightly review items have original text",
          "intake or nightly review" in JOB_ACTIONS["read"][1], JOB_ACTIONS["read"][1])

    # 4. a read id carrying the packet ref's `<kind>:` prefix
    by_ref, by_id = manage({"kind": "commitment", "id": commit_ref}), manage({"kind": "commitment", "id": late["id"]})
    check("reliability: read kind=commitment takes the packet ref commitment:<id> as well as the id",
          commit_ref == f"commitment:{late['id']}" and by_ref["ok"] and by_id["ok"] and by_ref["result"]["id"] == late["id"], by_ref)
    wrong = manage({"kind": "goal", "id": commit_ref})
    check("reliability: a prefix of another kind is still not found", not wrong["ok"] and wrong["code"] == "not_found", wrong)

    # 2. measure on a non-check source is dropped, the observation recorded
    k.submit(pk["id"], [{"slot_ref": item_ref, "verdict": "nothing"}], clock[0])
    patrol_pk = k.build_packet("patrol", clock[0])
    obs = job("observe", {"packet_id": patrol_pk["id"], "source_id": "mail:work", "measure": {"text": "2 new"},
                          "items": [{"upstream_id": "<r1@example.com>", "title": "Synthetic invoice", "ts": clock[0]}]})
    bare = job("observe", {"packet_id": patrol_pk["id"], "source_id": "calendar:home", "items": [], "measure": {"value": 0}})
    check("reliability: a measure on a non-check source is ignored and said so; the items and the source check are recorded",
          obs["ok"] and "ignored" in obs["result"]["measure"] and obs["result"]["items"][0]["ref"] == "o1"
          and bare["ok"] and "ignored" in bare["result"]["measure"]
          and {e["natural_key"] for e in k.store.query("source")} >= {"mail:work", "calendar:home"}, [obs, bare])
    plain_obs = job("observe", {"packet_id": patrol_pk["id"], "source_id": "mail:home", "items": []})
    o1 = job("read", {"packet_id": patrol_pk["id"], "ref": "o1"})
    check("reliability: no measure, no note; an observed ref reads as available false",
          plain_obs["ok"] and "measure" not in plain_obs["result"] and o1["ok"] and o1["result"]["available"] is False, [plain_obs, o1])

    # 3. note and dream ids: a trailing .md is accepted, a bad date names data.id
    wrote = ui.handle("muse_manage", {"action": "content_write", "data": {"kind": "note", "id": "daily:2026-11-05.md", "body": "Synthetic day.",
                                                                          "expected_revision": "absent"}}, cron)
    dream = ui.handle("muse_manage", {"action": "content_write", "data": {"kind": "dream", "id": "2026-11-05.md", "body": "Synthetic dream.",
                                                                          "expected_revision": "absent"}}, cron)
    read_back = manage({"kind": "note", "id": "daily:2026-11-05"})
    check("reliability: daily:<date>.md and a <date>.md dream write the same files as without .md",
          wrote["ok"] and wrote["result"]["path"] == "memory/2026-11-05.md" and dream["ok"] and dream["result"]["path"] == "dreams/2026-11-05.md"
          and read_back["ok"], [wrote, dream])
    bad_note, bad_dream = manage({"kind": "note", "id": "daily:05-11-2026"}), manage({"kind": "dream", "id": "yesterday"})
    check("reliability: a wrong note or dream date is invalid_argument on data.id with the shape, never a raw parse error",
          all(not r["ok"] and r["code"] == "invalid_argument" and r.get("field") == "data.id" and "unconverted" not in r["error"]
              and "does not match format" not in r["error"] for r in (bad_note, bad_dream))
          and "daily:YYYY-MM-DD" in bad_note["error"] and "YYYY-MM-DD" in bad_dream["error"], [bad_note, bad_dream])

    # 6. the fence's file refusal names skill_view; every job prompt using muse_job says to call it directly
    hint = fence.message("read_file", "not_read_only")
    prompts = {p.stem: p.read_text(encoding="utf-8") for p in (ROOT / "prompts" / "jobs").glob("*.md")}
    using = {n: t for n, t in prompts.items() if "muse_job" in t}
    check("reliability: the read_file refusal names skill_view for skill pages and their references",
          "skill_view name=companion file_path=references/" in hint, hint)
    check("reliability: every job prompt that uses muse_job says never through a tool_call wrapper; patrol and checkin name skill_view; at most 15 lines",
          len(using) >= 9 and all("tool_call` wrapper" in t for t in using.values())
          and all("skill_view" in prompts[n] for n in ("patrol", "checkin"))
          and all(len(t.rstrip("\n").splitlines()) <= 15 for t in prompts.values())
          and "kind=decisions id=current" in prompts["patrol"] and "read(kind=decisions)" not in prompts["patrol"], sorted(using))
    return k


def part_reliability_review(base):
    """Review fixes: Health drain_stopped sees a failed last batch; two runs sharing one packet count one attempt; a late
    message's passed due is dropped with a note (filed without the reminder) while an ordinary item keeps the date check."""
    from hermes_muse.kernel.common import one

    def world(name):
        (base / name).mkdir()
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        return Kernel(make_home(base / name), adapter=host, clock=lambda: clock[0]), clock, host

    # 1. a failed last batch with no work left after it (remaining 0) is still reported, with its unanswered items
    k, clock, host = world("drain")
    for i in range(2):
        host.add("chat", "user", f"synthetic note {i}", clock[0] - 60 + i)
    k.tick()
    pk = k.build_packet("intake")
    k.start_run("intake", job_id="job-i", execution_id="f1", packet_id=pk["id"])
    host.outcomes["f1"] = {"status": "failed"}
    clock[0] += 60
    k.tick()
    quiet = health.invariants.drains(k.store, clock[0])
    stopped = health.invariants.drains(k.store, clock[0] + health.invariants.DRAIN_GRACE + 60)
    check("review: Health drain_stopped reports a failed last batch (remaining 0) by its unanswered items after the grace, and no wake",
          pk["context"]["remaining"] == 0 and quiet["level"] == "ok" and stopped["level"] == "medium"
          and "intake: 2 left" in stopped["detail"] and host.woken == [], [quiet["detail"], stopped["detail"]])

    # 2. two runs that took one issued packet and both finished count one attempt, not two
    k, clock, host = world("shared")
    ref = host.add("chat", "user", "a synthetic shared message", clock[0] - 60)
    k.tick()
    pk = k.build_packet("intake")
    for run in ("a", "b"):
        k.start_run("intake", job_id="job-i", execution_id=run, packet_id=pk["id"])
        host.outcomes[run] = {"status": "completed"}
    clock[0] += 60
    k.tick()
    check("review: two finished runs sharing one packet count one attempt", one(k.store, "signal", ref)["attempts"] == 1,
          one(k.store, "signal", ref)["attempts"])

    # 4. a late message (over a day old when answered): a passed due is dropped with a note; a future one is kept
    k, clock, host = world("late")
    late_ref = host.add("chat", "user", "remind me to call the synthetic plumber tonight", clock[0] - 60)
    soon_ref = host.add("chat", "user", "remind me to pay the synthetic bill next week", clock[0] - 50)
    k.tick()
    clock[0] += 2 * D  # not answered for two days (an outage); still inside the 72h TTL
    pk = k.build_packet("intake")
    items = {i["ref"]: i for i in pk["items"]}
    passed_due = datetime.fromtimestamp(T0 + 12 * H, k.tz()).isoformat(timespec="minutes")
    future_due = datetime.fromtimestamp(clock[0] + 5 * D, k.tz()).isoformat(timespec="minutes")
    out = {r["ref"]: r for r in k.submit(pk["id"], [
        {"ref": late_ref, "disposition": "saved", "facts": ["call the plumber"],
         "commitment": {"action": "add", "kind": "reminder", "what": "Call the plumber", "quote": "call the synthetic plumber", "due": passed_due}},
        {"ref": soon_ref, "disposition": "saved", "facts": ["pay the bill"],
         "commitment": {"action": "add", "kind": "reminder", "what": "Pay the bill", "quote": "pay the synthetic bill", "due": future_due}}])}
    rows = {c["payload"]["signal_ref"]: c for c in k.store.query("commitment")}
    check("review: a late item says so; its passed due is dropped with a note and the message is filed (a commitment, no reminder); "
          "a late item's future due is kept",
          items[late_ref].get("late") is True and out[late_ref].get("state") == "disposed" and "passed" in out[late_ref].get("due", "")
          and rows[late_ref]["payload"]["due_at"] is None and rows[late_ref]["payload"].get("kind", "commitment") == "commitment"
          and rows[soon_ref]["payload"]["due_at"] is not None and "due" not in out[soon_ref], [out, {r: c["payload"] for r, c in rows.items()}])
    fresh = host.add("chat", "user", "remind me to water the synthetic plants", clock[0] - 30)
    k.tick()
    pk = k.build_packet("intake")
    bad = k.submit(pk["id"], [{"ref": fresh, "disposition": "saved", "facts": ["water plants"], "commitment": {
        "action": "add", "kind": "reminder", "what": "Water the plants", "quote": "water the synthetic plants", "due": passed_due}}])[0]
    check("review: an ordinary (fresh) item with a past due still fails the date check and stays new",
          "between yesterday and one year" in bad.get("error", "") and one(k.store, "signal", fresh)["state"] == "new"
          and "late" not in pk["items"][0], bad)
    return k
