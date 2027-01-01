"""Kernel acceptance parts: intake (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_intake(base):
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    host.add("chat", "user", "Remind me Friday; password: hunter2xyz", T0 - 50)
    host.add("chat", "assistant", "Noted.", T0 - 49)
    long_ref = host.add("chat", "user", "Pasted data:\n" + "row,1,2\n" * 4000 + "key sk-" + "a" * 30 + " end", T0 - 40)
    host.add("cronrun", "user", "cron prompt", T0 - 30, source="cron")
    host.add("odd", "user", "legacy source", T0 - 30, source="local")
    host.add("tg", "user", "telegram note", T0 - 20, source="telegram")
    forgotten = host.add("chat", "user", "forget me", T0 - 10)
    k.store.create("tombstone", forgotten, {}, now=T0 - 5)
    first = k.tick()
    again = k.tick()
    signals = k.store.query("signal")
    check("K1 intake: user surfaces only, machine/unclassified/forgotten skipped, idempotent",
          first.get("signals_captured") == 3 and again.get("signals_captured") == 0
          and sorted(s["payload"]["source"] for s in signals) == ["cli", "cli", "telegram"],
          {"first": first.get("signals_captured"), "again": again.get("signals_captured"),
           "sources": intake.captured_sources(k.store, T0 - D), "classify": {s: sources.classify(s) for s in ("cli", "cron", "local")}})

    packet = seen(k.build_packet("intake"))
    same = k.build_packet("intake")
    sizes = [len(i["excerpt"]) for i in packet["items"]]
    long_item = next(i for i in packet["items"] if i["ref"] == long_ref)
    check("K2 intake packet: one issued at a time, head/tail excerpts, <=15 items and <=24k chars, schema+budget",
          same["id"] == packet["id"] and len(packet["items"]) <= 15 and sum(sizes) <= 24000 and max(sizes) <= 8200
          and long_item["attachment"] and set(packet) >= {"id", "type", "items", "schema", "budget"},
          {"items": len(packet["items"]), "excerpt_chars": sizes, "budget": packet["budget"]})

    reads = [seen(k.read(packet["id"], long_ref, offset)) for offset in (0, 12000, 24000)]
    check("K3 read: <=12k per call, <=24k per item per packet",
          [len(r.get("text", "")) for r in reads] == [12000, 12000, 0] and reads[2]["available"] is False,
          [{"len": len(r.get("text", "")), "available": r["available"]} for r in reads])

    results = [{"ref": i["ref"], "disposition": "saved", "facts": ["prefers Friday reminders"],
                **({"goal_hint": "new"} if "Remind" in i["excerpt"] else {})} for i in packet["items"]]
    out = k.submit(packet["id"], results + [{"ref": "chat:999", "disposition": "saved"}])
    after = k.build_packet("intake")
    check("K4 submit: idempotent per item, foreign refs refused, empty packet stays silent",
          [o.get("state") for o in out[:-1]] == ["disposed"] * 3 and "not in this packet" in out[-1]["error"]
          and k.submit(packet["id"], results)[0]["state"] == "disposed" and after["id"] is None
          and k.store.get(packet["id"])["state"] == "submitted",
          {"out": out, "after": after["id"]})

    # D49: an attempt is a finished run that left the signal unanswered; a failed run or a packet no run took costs none.
    host.add("chat", "user", "something ambiguous", T0 + 10)
    ambiguous = lambda: [s for s in k.store.query("signal") if s["payload"]["excerpt"] == "something ambiguous"][0]  # noqa: E731
    early = None
    for hour, status in enumerate(("failed", "unknown", None, "completed", "completed", "completed")):
        clock[0] = T0 + 60 + hour * H
        k.tick()
        pk = k.build_packet("intake")
        if status:
            k.start_run("intake", job_id="job-i", execution_id=f"k5-{hour}", packet_id=pk["id"])
            host.outcomes[f"k5-{hour}"] = {"status": status}
        clock[0] += 60
        k.tick()
        if hour == 2:
            early = ambiguous()
    clock[0] += H
    k.tick()
    parked = ambiguous()
    check("K5 signal: failed runs (host failed, lost) and an untaken packet cost no attempt; 3 finished runs leaving it unanswered -> parked",
          early["state"] == "new" and early["attempts"] == 0 and parked["state"] == "parked" and parked["attempts"] == 3,
          {"early": [early["state"], early["attempts"]], "state": parked["state"], "attempts": parked["attempts"]})

    # Silence-triggered intake wake: 5 min of silence, waiting signals, at most 3 per day.
    host.add("chat", "user", "new thought", clock[0] - 1)
    k.tick()
    wakes = [intake.quiet_wake(k, clock[0] - 400, clock[0]) for _ in range(4)]
    check("K6 quiet wake: after 5 min silence, <=3 per day", wakes == [True, True, True, False]
          and not intake.quiet_wake(k, clock[0] - 60, clock[0]), wakes)
    return k, host, clock


def part_drain(base):
    """Nightly drains every due goal in batches: relay wakes, failed batch re-offered, skipped goal reported;
    only batches in a row that handle nothing end the relay."""
    clock = [T0 + 17 * H + 20 * 60]  # 03:20 next day
    night = clock[0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    for i in range(23):
        write_goal(home, f"g{i:02d}", no_fade=True, next_check_at=T0 - H - i)
    k.tick()
    restore = batch_size("nightly", 2)
    try:
        names, offered, most_issued, same, n, released, between = [], [], 0, True, 0, None, None
        while n < 40:
            packet = k.build_packet("nightly")
            if packet["id"] is None:
                break
            n += 1
            same &= k.build_packet("nightly")["id"] == packet["id"]
            most_issued = max(most_issued, len(k.store.query("packet", state="issued")))
            names.append(k.store.get(packet["id"])["natural_key"])
            refs = [i["ref"] for i in packet["items"] if i["kind"] != "maintenance"]  # K13-T14: part_upkeep_areas
            offered += refs
            k.start_run("nightly", job_id="job-n", execution_id=f"e{n}", packet_id=packet["id"])
            if n == 2:  # this run dies before submitting
                host.outcomes["e2"] = {"status": "failed"}
            elif n == 4:  # this run submits one goal, then dies: the other comes back
                k.submit(packet["id"], [{"goal_id": refs[0], "assessment": "on_track"}])
                host.outcomes["e4"], released = {"status": "failed"}, refs[1]
            else:
                k.submit(packet["id"], [{"goal_id": r, "assessment": "on_track"} for r in refs if r != "g03"]
                         + [{"candidate_ref": i["ref"], "area": i["area"], "decision": "no_change"}
                            for i in packet["items"] if i["kind"] == "maintenance"])
                host.outcomes[f"e{n}"] = {"status": "completed"}
            clock[0] += 60
            k.tick()
            if n == 1:  # between two batches: the night is still in progress
                between = invariants.goals(k.store, clock[0])[0]["level"]
        drained = len(host.woken)
        stuck = []
        for i in range(5):  # a goal no run gets to: every batch handles nothing
            write_goal(home, "g99", no_fade=True, next_check_at=clock[0] - 1)
            k.tick()
            k.start_run("nightly", job_id="job-n", execution_id=f"e-stuck{i}", packet_id=k.build_packet("nightly")["id"])
            host.outcomes[f"e-stuck{i}"] = {"status": "completed"}  # finished without a submit: handled nothing
            clock[0] += 60
            woken = len(host.woken)
            k.tick()
            stuck.append(len(host.woken) - woken)
    finally:
        restore()
    period = int(night // D)
    checked = [i for i in range(23) if goals.read(home, f"g{i:02d}")[0]["next_check_at"] > night]
    missed = invariants.goals(k.store, clock[0] + 3 * H)[0]
    expired = [p for p in k.store.query("packet", state="expired")]
    # K13-T14: the first batch holds one goal fewer (the goals area), so the once-offered goal is offered[8]
    check("N1 drain: every due goal checked tonight in batches nightly:P, nightly:P:1…; one issued at a time; "
          "a failed batch expires and its goals come back; a skipped goal is not offered again",
          len(checked) == 22 and 3 not in checked and names[:3] == [f"nightly:{period}", f"nightly:{period}:1", f"nightly:{period}:2"]
          and most_issued == 1 and same and offered.count("g03") == 1 and offered.count(offered[2]) == 2
          and offered.count(released) == 2 and offered.count(offered[8]) == 1 and offered[0] == "g22",
          {"batches": n, "checked": len(checked), "names": names[:3], "expired": len(expired)})
    check("N2 relay: every finished batch with work left wakes the job, a failed one (e2, e4) does not; three batches in a row that handle nothing end it",
          drained == n - 3 and stuck == [1, 1, 0, 0, 0] and set(host.woken) == {"job-n"},
          {"drained": drained, "batches": n, "stuck_wakes": stuck})
    check("N3 Health goals_missed: quiet between two batches; then names only the goals left unchecked; "
          "assessed goals are due the next night",
          between == "ok" and missed["id"] == "goals_missed" and missed["level"] == "medium"
          and missed["evidence"] == ["goal:g03"]
          and len([g for g in k.store.due(night + D, kind="goal") if g["natural_key"] != "g99"]) == 23,
          {"missed": [missed["level"], missed["evidence"]]})
    return k


def part_intake_drain(base):
    """Intake drains a backlog larger than one batch within one period, a message arriving meanwhile included;
    failed batches between progressing ones never end the relay (more than the 12 wakes 0.4.2 allowed); three
    batches in a row that handle nothing do, Health reports it, and the next period goes on."""
    clock = [T0]  # the start of an hourly period
    period = int(T0 // H)
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base), adapter=host, clock=lambda: clock[0])
    for i in range(30):
        host.add("chat", "user", f"note {i}", T0 - 300 + i)
    k.tick()
    restore = batch_size("intake", 2)
    try:
        names, n, failed, late, after = [], 0, 0, None, []
        while n < 80:
            packet = k.build_packet("intake")
            if packet["id"] is None:
                break
            n += 1
            names.append(k.store.get(packet["id"])["natural_key"])
            k.start_run("intake", job_id="job-i", execution_id=f"i{n}", packet_id=packet["id"])
            if n % 2 == 0:  # every other run dies before submitting: its signals come back in the next batch
                host.outcomes[f"i{n}"], failed = {"status": "failed"}, failed + 1
            else:
                k.submit(packet["id"], [{"ref": i["ref"], "disposition": "context"} for i in packet["items"]])
                host.outcomes[f"i{n}"] = {"status": "completed"}
            if n == 5:
                late = host.add("chat", "user", "a message during the drain", clock[0])
            clock[0] += 60
            woken = len(host.woken)
            k.tick()
            after.append((n % 2 == 0, len(host.woken) - woken))
        drained, signals = len(host.woken), k.store.query("signal")
        stuck = [host.add("chat", "user", f"stuck {i}", clock[0] - 10 + i) for i in range(3)]
        k.tick()
        wakes = []
        for i in range(3):  # runs that finish without submitting
            k.start_run("intake", job_id="job-i", execution_id=f"s{i}", packet_id=k.build_packet("intake")["id"])
            host.outcomes[f"s{i}"] = {"status": "completed"}
            clock[0] += 60
            woken = len(host.woken)
            k.tick()
            wakes.append(len(host.woken) - woken)
        quiet = invariants.drains(k.store, clock[0])["level"]
        stopped = invariants.drains(k.store, clock[0] + invariants.DRAIN_GRACE + 60)
        clock[0] = (period + 1) * H + 60
        k.tick()
        skipped = [k.store.query("signal", natural_key=ref, limit=1)[0] for ref in stuck[:2]]
        following = k.build_packet("intake")
    finally:
        restore()
    check("K7 intake drain: 31 signals in batches intake:P, intake:P:1… within one period, the late message included; "
          f"a failed batch ({failed} of them) wakes nothing and costs no attempt; the next batch picks its signals up",
          all(s["state"] == "disposed" for s in signals) and len(signals) == 31 and late in {s["natural_key"] for s in signals}
          and names[:2] == [f"intake:{period}", f"intake:{period}:1"] and all(x.startswith(f"intake:{period}") for x in names)
          and failed > 12 and all(w == 0 for dead, w in after if dead) and all(w == 1 for dead, w in after[:-1] if not dead)
          and drained == sum(w for _, w in after) and max(s["attempts"] for s in signals) == 0,
          {"batches": n, "failed": failed, "wakes": after})
    check("K8 intake relay: three finished batches in a row that handle nothing stop it (their signals parked after 3 attempts); "
          "Health drain_stopped after the grace; the next period offers what is left",
          wakes == [1, 1, 0] and quiet == "ok" and all(x["state"] == "parked" and x["attempts"] == 3 for x in skipped) and stopped["level"] == "medium" and "intake: 1 left" in stopped["detail"]
          and [i["ref"] for i in following["items"]] == stuck[2:]
          and k.store.get(following["id"])["natural_key"] == f"intake:{period + 1}",
          {"wakes": wakes, "stopped": stopped["detail"], "following": [i["ref"] for i in following["items"]]})
    return k


def part_reviews(base):
    """At most REVIEW_PER_NIGHT turns are judged a night in fixed batches; proposals are made once and look back 7 days."""
    clock = [T0 - 2 * D]
    host = FakeHost(lambda: clock[0])
    home = make_home(base)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    old = host.add("chat", "user", "Let us repaint the shed this weekend", clock[0])
    k.tick()
    intake.dispose(k, old, "saved", ["repaint the shed"], "new", clock[0])
    review.record(k, "review:" + old, "fine", "Already reviewed; this scenario covers the proposal and review cap", clock[0])
    settle_maintenance(k, clock[0])
    clock[0] = T0
    refs = []
    for i in range(40):
        refs.append(host.add(f"s{i}", "user", f"deploy service {i}", T0 - 40 * H + i * H))
        host.add(f"s{i}", "assistant", f"Done, deployed service {i}.", T0 - 40 * H + i * H + 1)
    judged, kinds, sizes, judged_refs = 0, [], [], []
    for n in range(30):
        packet = seen(k.build_packet("nightly"))
        if packet["id"] is None:
            break
        kinds += [i["kind"] for i in packet["items"]]
        sizes.append(len(packet["items"]))
        judged_refs += [i["ref"] for i in packet["items"] if i["kind"] == "review"]
        k.start_run("nightly", job_id="job-n", execution_id=f"r{n}", packet_id=packet["id"])
        out = k.submit(packet["id"], [{"candidate_ref": i["ref"], "verdict": "fine", "reason": "verified the deploy"}
                                      if i["kind"] == "review" else {"decline": {"signal_ref": i["ref"], "reason": "a chore"}}
                                      for i in packet["items"]])
        judged += sum("error" not in r and r.get("result") != "declined" for r in out)
        host.outcomes[f"r{n}"] = {"status": "completed"}
        k.tick()
        clock[0] += 60
    proposed = k.store.query("signal", natural_key=old)[0]["payload"].get("proposed_at")
    clock[0] = T0 + D
    second = k.build_packet("nightly")
    check("N4 review cap: at most REVIEW_PER_NIGHT turns judged tonight in fixed batches of JOBS.nightly.items, oldest first, "
          "slots shared with the proposal in the first batch; the rest are offered the next night; a proposal disposed "
          "two days ago is offered once; Health's drain jobs are the kernel's",
          sizes == [packets.JOBS["nightly"]["items"]] * 2 + [1]
          and invariants.DRAINS == tuple(j for j, spec in packets.JOBS.items() if spec.get("drain"))
          and judged == review.REVIEW_PER_NIGHT and kinds.count("review") == review.REVIEW_PER_NIGHT
          and kinds.count("signal") == 1 and kinds[0] == "signal" and judged_refs == ["review:" + r for r in refs[:review.REVIEW_PER_NIGHT]]
          and proposed == T0 and second["id"] is not None and second["context"]["remaining"] > 0
          and [i["ref"] for i in second["items"] if i["kind"] == "review"]
          == ["review:" + r for r in refs[review.REVIEW_PER_NIGHT:review.REVIEW_PER_NIGHT + packets.JOBS["nightly"]["items"]]],
          {"judged": judged, "kinds": len(kinds), "second": second["id"], "sizes": sizes})
    return k


def part_proposals(base):
    """A declined proposal is progress; proposals past the cron daily goal cap wait, unproposed, for the next period."""
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base), adapter=host, clock=lambda: clock[0])
    refs = [host.add(f"p{i}", "user", f"please plan errand {i}", T0 - H + i) for i in range(11)]
    k.tick()
    for ref in refs:
        intake.dispose(k, ref, "saved", ["an errand"], "new", T0)
    settle_maintenance(k, T0)
    restore = batch_size("nightly", 1)
    try:
        wakes = []
        for i in range(4):  # one proposal per batch, each declined
            packet = k.build_packet("nightly")
            k.start_run("nightly", job_id="job-n", execution_id=f"d{i}", packet_id=packet["id"])
            k.submit(packet["id"], [{"decline": {"signal_ref": packet["items"][0]["ref"], "reason": "not concrete work"}}])
            host.outcomes[f"d{i}"] = {"status": "completed"}
            woken = len(host.woken)
            k.tick()
            wakes.append(len(host.woken) - woken)
    finally:
        restore()
    declined = [r for r in refs if k.store.query("signal", natural_key=r)[0]["payload"].get("proposed_at")]
    check("N5 a declined proposal is handled: batches of declines keep the relay going and are not offered again",
          wakes == [1, 1, 1, 1] and len(declined) == 4, {"wakes": wakes, "declined": len(declined)})

    offered = []
    for day in (0, 1):
        clock[0] = T0 + day * D + 60
        for i in range(3):
            packet = k.build_packet("nightly")
            if packet["id"] is None:
                break
            k.start_run("nightly", job_id="job-n", execution_id=f"c{day}{i}", packet_id=packet["id"])
            props = [p["ref"] for p in packet["items"] if p["kind"] == "signal"]
            k.submit(packet["id"], [{"create": {"signal_ref": r, "title": f"Errand {r}", "criteria": "done"}} for r in props])
            offered += [props] if props else []
            host.outcomes[f"c{day}{i}"] = {"status": "completed"}
            k.tick()
    left = [r for r in refs if r not in declined and not k.store.query("signal", natural_key=r)[0]["payload"].get("proposed_at")]
    check("N6 the cron goal cap: 5 proposals offered and created today, the other 2 not marked proposed and offered "
          "the next period",
          [len(o) for o in offered] == [5, 2] and not left and goals.cron_creates_left(k, clock[0]) == 3,
          {"offered": [len(o) for o in offered], "left": len(left)})
    return k


def part_feed(base):
    """Interests are researched once a day without starving; one Feed notice goes through the Notifier."""
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base, {"blocked_topics": ["crypto"]})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    ids = [records.remember(k, "interest", t, now=T0)["id"] for t in ("Rust releases", "Moon mission", "Coins", "Jazz")]
    restore = batch_size("feed", 1)
    try:
        seen_refs = []
        for _ in range(6):
            packet = k.build_packet("feed")
            if packet["id"] is None:
                break
            seen_refs += [i["ref"] for i in packet["items"]]
            k.submit(packet["id"], [{"interest_ref": i["ref"]} for i in packet["items"]])
        check("F1 feed: every active interest checked once today though no article was written",
              sorted(seen_refs) == sorted(ids) and all(k.store.get(i)["payload"].get("checked_at") == T0 for i in ids)
              and k.build_packet("feed")["id"] is None, {"seen": len(seen_refs)})

        url = "https://example.org/rust/1.99"
        notifier.draft(k, text="Rust 1.99 is out", upstream_id=url, title="Rust 1.99", now=T0)
        k.tick()
        deliver_all(k, host)
        clock[0] = T0 + D + 13 * H  # 23:00 next day: quiet hours
        out = {}
        for _ in range(4):
            packet = seen(k.build_packet("feed"))
            item = packet["items"][0]
            title = k.store.get(item["ref"])["payload"]["title"]
            source = {"Rust releases": url, "Moon mission": "https://example.org/moon", "Coins": "https://example.org/coin",
                      "Jazz": "https://example.org/jazz"}[title]
            result = {"interest_ref": item["ref"], "article": {"title": title, "body": "What happened and why.", "source_refs": [source]},
                      "notice": {"text": f"{title}: news", "source_ref": source, "topic": "crypto" if title == "Coins" else "space"}}
            if title == "Jazz":
                bad = [{**result, "notice": {**result["notice"], "source_ref": "https://elsewhere"}},
                       {"interest_ref": item["ref"], "notice": result["notice"]},
                       {**result, "notice": {**result["notice"], "priority": "urgent"}}]
                out["errors"] = [k.submit(packet["id"], [r])[0].get("error", "") for r in bad]
                result = {**result, "notice": {**result["notice"], "topic": "music"}}
                out["Jazz"] = k.submit(packet["id"], [result, result])
            else:
                out[title] = k.submit(packet["id"], [result])[0]
    finally:
        restore()
    moon = k.store.get(out["Moon mission"]["notice"]["id"])
    coin = k.store.get(out["Coins"]["notice"]["id"])
    morning = datetime.fromtimestamp(clock[0], UTC).replace(hour=9) .timestamp() + D
    check("F2 feed notice: src: strong key shared with patrol (existing), blocked topic withdrawn, quiet hours wait for 09:00, "
          "interest_id kept; one notice per packet; notice needs its article and one of its sources; urgent refused",
          out["Rust releases"]["notice"]["result"] == "existing" and moon["natural_key"] == "src:https://example.org/moon"
          and moon["state"] == "scheduled" and moon["payload"]["next_eligible"] == morning and moon["payload"]["interest_id"]
          and coin["state"] == "withdrawn" and "at most 1 notice" in out["Jazz"][1].get("error", "")
          and all(out["errors"]), {"moon": [moon["state"], moon["payload"].get("next_eligible")], "coin": coin["state"],
                                   "errors": out["errors"], "jazz": out["Jazz"]})
    interest = k.store.get(moon["payload"]["interest_id"])
    records.feedback(k, interest, "stop", now=clock[0])
    run_deliver(k, host)
    moon = k.store.get(moon["id"])
    check("F3 a Feed notice is withdrawn by code when its interest stops",
          moon["state"] == "withdrawn" and k.store.events(moon["id"])[-1]["reason"] == "interest_closed", moon["state"])
    return k


def part_upkeep(base):
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    host.stores = {"user": {"entries": ["x"], "chars": 1789, "limit": 1800}, "memory": {"entries": [], "chars": 10, "limit": 3600}}
    reviewed = host.add("chat", "user", "I moved to Lisbon", T0 - 60)
    review.record(k, "review:" + reviewed, "fine", "Already reviewed; this scenario covers memory-only synthesis", T0)
    k.tick()
    packet = k.build_packet("intake")
    asks = [bool(upkeep.full(k, T0)) for _ in range(4)]  # D49: issuing a packet spends nothing
    (base / "allowance").mkdir()
    k2 = Kernel(make_home(base / "allowance"), adapter=host, clock=lambda: clock[0])  # its writes stay out of U3's note
    full_at = {"user": {"entries": ["Likes tea", "Likes green tea"], "chars": 1789, "limit": 1800}}
    merged = {"user": {"entries": ["Likes green tea"], "chars": 1780, "limit": 1800}}
    added = {"user": {"entries": ["Likes tea", "Likes green tea", "Has a cat"], "chars": 1799, "limit": 1800}}
    upkeep.record(k2, {"user": {**full_at["user"], "chars": 1000}}, added, T0, run="cron:j:r0")  # not full: spends nothing
    upkeep.record(k2, full_at, full_at, T0, run="cron:j:r0")  # nothing written: spends nothing
    upkeep.record(k2, full_at, merged, T0, run="cron:j:r1", cleanup=True)
    after_cleanup = upkeep.full(k2, T0)
    upkeep.record(k2, full_at, added, T0, run="cron:j:r1")  # the same run again
    upkeep.record(k2, full_at, added, T0, run="cron:j:r2")
    two_runs = bool(upkeep.full(k2, T0))
    upkeep.record(k2, full_at, added, T0, run="cron:j:r3")
    spent = upkeep.full(k2, T0)
    next_day = upkeep.full(k2, T0 + D)
    host.stores["user"]["chars"] = 1000
    low = upkeep.full(k, T0 + D)
    host.stores = {"status": "host_error"}
    failed = upkeep.full(k, T0 + D)
    check("U1 memory_full: a store >= 90% is named while intake has items, with the chars to free to reach 80% and the day's cleanup; "
          "not below 90% or on a host error",
          packet["context"]["memory_full"] == [{"target": "user", "usage": "99% 1789/1800", "free": 349, "cleanup": True}]
          and low == [] and failed == [], {"context": packet.get("context")})
    check("U1 D49 the allowance is spent by writes, not packets: every packet names the store until 3 intake runs wrote memory "
          "while full (a run counts once, a write below 90% or a no-op not at all); a cleanup-only write spends the day's cleanup",
          asks == [True] * 4 and [h["cleanup"] for h in after_cleanup] == [False] and two_runs and spent == []
          and [h["cleanup"] for h in next_day] == [True], {"asks": asks, "cleanup": after_cleanup, "spent": spent, "next": next_day})
    remove = {"action": "remove", "target": "user", "old_text": "tea"}
    merge = {"action": "patch", "old_text": "a", "content": "b"}
    check("U2 guard: each remove needs its own patch in the same batch (merge); empty operations is the single action; add/patch pass",
          upkeep.guard(remove) and upkeep.guard({"operations": [remove, remove]}) and upkeep.guard({**remove, "operations": []})
          and upkeep.guard({"operations": [merge, remove, remove]})
          and upkeep.guard({"operations": [merge, remove]}) is None
          and upkeep.guard({"action": "add", "content": "x"}) is None, "")
    check("U2 cleanup_only: a write that adds nothing (patch or a merge) is a cleanup; any add, or no operation, is not",
          upkeep.cleanup_only(merge) and upkeep.cleanup_only({"operations": [merge, remove]}) and upkeep.cleanup_only({**merge, "operations": []})
          and not upkeep.cleanup_only({"operations": [merge, {"action": "add", "content": "x"}]})
          and not upkeep.cleanup_only({"action": "add", "content": "x"}) and not upkeep.cleanup_only({"operations": ["junk"]}), "")
    from hermes_muse.kernel.common import local_day
    (base / "hooked").mkdir()
    host3 = FakeHost(lambda: clock[0])
    host3.cron_jobs["memory-upkeep"] = {"id": "j-intake"}
    host3.cron.jobs = host3.cron.owned_jobs = lambda: {"j-intake": {"script": "hermes-muse/hermes-muse-memory-upkeep.py"}}
    k3 = Kernel(make_home(base / "hooked"), adapter=host3, clock=lambda: clock[0])
    hk = hooks.Hooks(k3, clock=lambda: clock[0])
    host3.stores = {"user": {"entries": ["Likes tea", "Likes green tea"], "chars": 1789, "limit": 1800}}
    batch = {"target": "user", "operations": [{"action": "patch", "old_text": "Likes green tea", "content": "Likes tea, green best"},
                                              {"action": "remove", "old_text": "Likes tea"}]}
    blocked = hk.pre_tool(tool_name="memory", args=batch, task_id="cron:j-intake:h1", tool_call_id="m1")
    host3.stores = {"user": {"entries": ["Likes tea, green best"], "chars": 1700, "limit": 1800}}
    hk.post_tool(tool_name="memory", args=batch, result={"success": True}, tool_call_id="m1")
    check("U4 through the hooks: an intake run's cleanup-only batch passes the guard, spends that run's share and the day's cleanup, and is recorded",
          blocked is None and upkeep.wrote(k3, clock[0]) == ["cron:j-intake:h1"] and k3.store.meta(upkeep.CLEANED) == local_day(clock[0], k3.tz())
          and len(k3.store.meta("memory_changes", [])) == 1 and [h["cleanup"] for h in upkeep.full(k3, clock[0])] == [False],
          [blocked, upkeep.wrote(k3, clock[0]), k3.store.meta(upkeep.CLEANED)])
    before = {"user": {"entries": ["Likes tea", "Likes green tea; password: hunter2xyz", "Lives in Porto"], "chars": 0, "limit": 1800}}
    after = {"user": {"entries": ["Likes green tea", "Lives in Porto", "Moved to Lisbon"], "chars": 0, "limit": 1800}}
    clock[0] = T0 + 2 * H
    added = upkeep.record(k, after, {"user": {**after["user"], "entries": [*after["user"]["entries"], "Has a cat"]}}, clock[0])
    changes = upkeep.record(k, before, after, clock[0])
    note = (home / "muse" / "memory" / "2026-10-29.md").read_text(encoding="utf-8")
    clock[0] = T0 + 17 * H
    nightly = seen(k.build_packet("nightly"))
    listed = nightly["context"]["memory_changes"]
    k.start_run("nightly", job_id="job-n", execution_id="u3", packet_id=nightly["id"])
    host.outcomes["u3"] = {"status": "completed"}  # the run wrote the dream without a submit (no items)
    k.tick()
    check("U3 every merge/shorten is recorded in the day's note (redacted) and handed to the nightly dream once; "
          "the closed run reports it, no relay wake",
          added == [] and changes[0]["old"] == before["user"]["entries"][:2] and "Likes tea" in note and "Moved to Lisbon" in note
          and "hunter2xyz" not in note and nightly["items"] == [] and len(listed) == 1 and "hunter2xyz" not in json.dumps(listed)
          and host.woken == [] and k.build_packet("nightly")["id"] is None, {"note": note[:300], "listed": listed})
    return k


def part_views(base):
    """Dashboard Runs and Findings (#21): runs of the last days newest first with what their packet held and handled;
    only open findings, with the rules that picked their turn. Data comes from the writers (runs, packets, review)."""
    from hermes_muse.views import RUN_DAYS, Views
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    write_goal(home, "g-a", no_fade=True, next_check_at=T0 - H)
    write_goal(home, "g-b", no_fade=True, next_check_at=T0 - H)
    k.tick()
    old = k.build_packet("nightly")
    k.start_run("nightly", job_id="job-n", execution_id="e-old", packet_id=old["id"])
    host.outcomes["e-old"] = {"status": "failed"}
    clock[0] += 60
    k.tick()
    clock[0] += (RUN_DAYS + 1) * D  # that run is now older than the window
    write_goal(home, "g-c", no_fade=True, next_check_at=clock[0] - H)
    k.tick()
    packet = k.build_packet("nightly")
    refs = [i["ref"] for i in packet["items"] if i["kind"] == "goal"]
    k.start_run("nightly", job_id="job-n", execution_id="e1", packet_id=packet["id"])
    k.submit(packet["id"], [{"goal_id": refs[0], "assessment": "on_track"}])
    host.outcomes["e1"] = {"status": "completed"}
    clock[0] += 60
    k.tick()
    clock[0] += 60
    k.start_run("patrol", job_id="job-p", execution_id="e2", packet_id=k.build_packet("patrol")["id"])
    for n, verdict in enumerate(("agent_gap", "friction", "fine", "agent_gap")):
        review.record(k, f"review:s1:{n}", verdict, f"reason {n}", clock[0] + n, rules=("claim_without_write",))
    records.feedback(k, review_finding(k, "review:s1:3"), "useful", now=clock[0])
    views = Views(home)
    runs = views.runs(now=clock[0])
    findings = views.findings()
    first = runs["items"][0] if runs["items"] else {}
    done = next((r for r in runs["items"] if r["job"] == "nightly"), {})
    check("V1 dashboard runs: last days only, newest first, outcome from code, packet items and handled counts",
          [r["job"] for r in runs["items"]] == ["patrol", "nightly"] and first["state"] == "running" and first["ended"] is None
          and done["state"] == "degraded" and done["items"] == len(packet["items"]) > 1 and done["handled"] == 1
          and done["item_kinds"].get("goal") == len(refs) and done["started"] < done["ended"] and runs["days"] == RUN_DAYS,
          {"runs": runs["items"]})
    check("V2 dashboard findings: open ones only (fine is dismissed, a resolved one leaves), with tag and pick rules",
          [f["title"] for f in findings["items"]] == ["reason 1", "reason 0"] and findings["items"][0]["tag"] == "friction"
          and findings["items"][1]["rules"] == ["claim_without_write"] and findings["items"][1]["turn"] == "s1:0"
          and all(f["kind"] == "finding" and f["expires"] for f in findings["items"]),
          {"findings": findings["items"]})
    return k


def part_findings(base):
    """Open findings of one fingerprint collapse to the newest; older copies are dismissed with a link."""
    from hermes_muse.views import Views
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    a = review.record(k, "review:s2:0", "agent_gap", "first claim", clock[0], rules=("claim_without_write",))["entity"]
    clock[0] += 10
    b = review.record(k, "review:s2:1", "agent_gap", "second claim", clock[0], rules=("claim_without_write",))["entity"]
    clock[0] += 10
    c = review.record(k, "review:s2:2", "agent_gap", "third claim", clock[0], rules=("claim_without_write", "user_correction"))["entity"]
    fr = review.record(k, "review:s2:3", "friction", "a friction", clock[0], rules=("claim_without_write",))["entity"]
    other = review.record(k, "review:s2:4", "agent_gap", "another rule", clock[0], rules=("tool_failure_unretried",))["entity"]
    fine = review.record(k, "review:s2:5", "fine", "nothing wrong", clock[0], rules=("claim_without_write",))["entity"]
    live_deadline = k.store.get(c)["deadline"]
    k.tick()
    old_a, old_b, keep, fine_row = (k.store.get(x) for x in (a, b, c, fine))
    reasons = [ev["reason"] for ev in k.store.events(a)]
    check("F5 duplicate findings collapse to the newest: older open copies dismissed as superseded with a link, deadlines kept",
          keep["state"] == "open" and keep["deadline"] == live_deadline == T0 + 20 + 14 * D
          and old_a["state"] == "dismissed" and old_a["payload"]["superseded_by"] == c and old_a["deadline"] is None
          and old_b["state"] == "dismissed" and old_b["payload"]["superseded_by"] == c
          and reasons == ["create", "superseded"] and fine_row["state"] == "dismissed"
          and k.store.get(fr)["state"] == "open" and k.store.get(other)["state"] == "open"
          and k.store.get(fr)["deadline"] == live_deadline and k.store.get(other)["deadline"] == live_deadline,
          {"a": old_a["state"], "b": old_b["state"], "c": keep["state"], "reasons": reasons})
    shown = [f["title"] for f in Views(home).findings()["items"]]
    check("F5 views show only the surviving finding",
          sorted(shown) == sorted(["third claim", "a friction", "another rule"]), shown)
    before = {e["id"]: (e["state"], e["version"], e["deadline"]) for e in k.store.query("finding")}
    again = k.tick()
    direct = review.sweep(k, clock[0])
    after = {e["id"]: (e["state"], e["version"], e["deadline"]) for e in k.store.query("finding")}
    check("F5 repeated sweep is idempotent",
          before == after and again["findings"] == {"dismissed": 0} and direct == {"dismissed": 0},
          {"tick": again["findings"], "direct": direct})
    expired = review.sweep(k, clock[0] + 14 * D)
    check("F5 sweep respects deadlines: rows past their deadline are left for the TTL exit",
          expired == {"dismissed": 0} and all(k.store.get(x)["state"] == "open" for x in (c, fr, other)),
          {"expired": expired})
    ruleless_a = review.record(k, "review:s2:6", "agent_gap", "ruleless one", clock[0] + 30, rules=())["entity"]
    ruleless_b = review.record(k, "review:s2:7", "agent_gap", "ruleless two", clock[0] + 40, rules=())["entity"]
    k.tick()
    fingerprints = [review.fingerprint(k.store.get(x)) for x in (ruleless_a, ruleless_b)]
    check("F5 ruleless findings fingerprint by their natural key: sweep keeps both open",
          fingerprints[0] != fingerprints[1]
          and all(k.store.get(x)["state"] == "open" for x in (ruleless_a, ruleless_b)),
          {"fingerprints": fingerprints})
    return k



def part_journal(base):
    """K2: candidate journal rows from observe/submit, per-item why rules, redaction, TTL scrub and why trace."""
    from hermes_muse.kernel import journal, why
    from hermes_muse.kernel.store import Store, keys as store_keys

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base, {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    (home / "muse" / "RULES.md").write_text("<!-- hermes-muse " + json.dumps(RULES) + " -->\n# Rules\n", encoding="utf-8")

    def raises(exc_type, fn):
        try:
            fn()
        except exc_type:
            return True
        except Exception:
            return False
        return False

    def rows(packet_id, ref):
        return k.store.query("candidate", natural_key=store_keys.candidate_key(packet_id, ref))

    packet1 = seen(k.build_packet("patrol", T0))
    obs1 = k.observe(packet1["id"], "mail:work", [
        {"upstream_id": "gmail:message:k2-1", "title": "Invoice due today", "url": "https://example.invalid/k2-1", "ts": T0 - 10},
        {"upstream_id": "gmail:message:k2-2", "title": "CI failed", "url": "https://example.invalid/acme/app/pull/7/checks/2", "ts": T0 - 9},
        {"upstream_id": "gmail:message:k2-3", "title": "Merge request 19", "url": "https://example.invalid/merge/19", "ts": T0 - 8}], now=T0)
    refs1 = [i["ref"] for i in obs1["items"]]
    check("K2 observe of fresh items logs no candidate row", bool(obs1["items"]) and not k.store.query("candidate"),
          len(k.store.query("candidate")))
    sub1 = k.submit(packet1["id"], [
        {"candidate_ref": refs1[0], "verdict": "skip", "why": "  noise  "},
        {"candidate_ref": refs1[1], "verdict": "dispatch", "handle": "h-k2"},
        {"candidate_ref": refs1[2], "verdict": "send", "text": "Merge it?", "topic": "  Releases  "}], now=T0)
    c1, c2, c3 = (rows(packet1["id"], ref)[0] for ref in refs1)
    check("K2 submit logs one candidate per handled item with key, origin, derived fields and no raw text",
          sub1[0].get("result") == "skipped" and sub1[1].get("result") == "dispatched"
          and sub1[2].get("result") == "drafted"
          and all(set(c["payload"]) == set(journal.FIELDS) for c in (c1, c2, c3))
          and c1["payload"] == {"notice_key": "src:k2-1", "title": "Invoice due today", "source_id": "mail:work",
                                "upstream_id": "gmail:message:k2-1", "verdict": "skip", "why": "noise", "do": None,
                                "rule": None, "topic": None, "at": T0,
                                "origin": {"packet_id": packet1["id"], "item_ref": refs1[0]}}
          and c2["payload"]["verdict"] == "dispatch" and c2["payload"]["why"] is None
          and c2["payload"]["rule"] == "ci-fix" and c2["payload"]["do"] == "dispatch"
          and c2["payload"]["notice_key"] == "src:k2-2"
          and c3["payload"]["verdict"] == "send" and c3["payload"]["rule"] == "merge"
          and c3["payload"]["do"] == "ask" and c3["payload"]["topic"] == "Releases"
          and c3["payload"]["notice_key"] == "src:k2-3" and c1["deadline"] == T0 + 30 * D
          and c1["natural_key"] == f"cand:{packet1['id']}:{refs1[0]}",
          {"c1": c1["payload"], "c2": c2["payload"], "c3": c3["payload"], "sub": sub1})

    before = {e["id"]: (e["state"], e["version"], json.dumps(e["payload"], sort_keys=True))
              for e in k.store.query("candidate")}
    replay = k.submit(packet1["id"], [{"candidate_ref": refs1[0], "verdict": "skip", "why": "changed reason"}], now=T0)
    after = {e["id"]: (e["state"], e["version"], json.dumps(e["payload"], sort_keys=True))
             for e in k.store.query("candidate")}
    check("K2 replay submit returns the first candidate row (idempotent, first why kept)",
          replay[0].get("result") == "skipped" and before == after and len(after) == 3
          and k.store.get(c1["id"])["payload"]["why"] == "noise",
          {"replay": replay, "same": before == after})

    notice3 = k.store.get(sub1[2]["notice"])
    trace1 = why.trace(k.store, T0, entity_id=c1["id"])
    trace3 = why.trace(k.store, T0, entity_id=c3["id"])
    ro = Store.for_home(home, readonly=True)
    trace_ro = why.trace(ro, T0, entity_id=c3["id"])
    check("K2 why.trace by candidate id resolves origin, result and live notice; read-only Store agrees",
          trace1["origin"] == {"packet_id": packet1["id"], "item_ref": refs1[0]}
          and trace1["result"] == {"result": "skipped"} and trace1["live_notice"] is None
          and trace3["origin"] == {"packet_id": packet1["id"], "item_ref": refs1[2]}
          and trace3["result"] == {"result": "drafted", "notice": notice3["id"], "state": notice3["state"]}
          and trace3["live_notice"]["id"] == notice3["id"] and trace_ro == trace3,
          {"c1": trace1.get("origin"), "c3": trace3.get("live_notice"), "ro": trace_ro == trace3})

    n4 = notifier.draft(k, text="Second due", priority="ordinary", title="Second due",
                        upstream_id="gmail:message:k2-due", now=T0)
    clock[0] = T0 + 60
    packet2 = seen(k.build_packet("patrol", clock[0]))
    obs2 = k.observe(packet2["id"], "mail:work", [
        {"upstream_id": "gmail:message:k2-1", "title": "Invoice due today", "url": "https://example.invalid/k2-1", "ts": T0 - 10},
        {"upstream_id": "gmail:message:k2-4", "title": "Fresh item", "ts": T0 + 50}], now=clock[0])
    fresh_ref = obs2["items"][0]["ref"] if obs2["items"] else None
    dup_rows = rows(packet2["id"], "o1")
    check("K2 duplicate-omitted observation logs duplicate candidate with fixed why; fresh item logs none",
          len(obs2["items"]) == 1 and fresh_ref == "o2" and len(dup_rows) == 1
          and dup_rows[0]["payload"]["verdict"] == "duplicate"
          and dup_rows[0]["payload"]["why"] == "seen within 7 days"
          and dup_rows[0]["payload"]["notice_key"] == "src:k2-1"
          and dup_rows[0]["payload"]["title"] == "Invoice due today"
          and dup_rows[0]["payload"]["at"] == clock[0] and not rows(packet2["id"], fresh_ref),
          {"dup": dup_rows[0]["payload"], "obs": obs2})

    notices_before = [e["id"] for e in k.store.query("notice")]
    errs = k.submit(packet2["id"], [
        {"candidate_ref": fresh_ref, "verdict": "send", "text": "Bad", "why": "not skip"},
        {"candidate_ref": fresh_ref, "verdict": "skip", "why": 7},
        {"candidate_ref": fresh_ref, "verdict": "skip", "why": "z" * 201}], now=clock[0])
    check("K2 why on non-skip/non-str/overlong is a per-item error; no handler, notice or candidate",
          len(errs) == 3 and all(r.get("ref") == fresh_ref and "why" in r.get("error", "") for r in errs)
          and not rows(packet2["id"], fresh_ref)
          and [e["id"] for e in k.store.query("notice")] == notices_before,
          {"errs": errs, "candidates": len(rows(packet2["id"], fresh_ref))})
    ok2 = k.submit(packet2["id"], [{"candidate_ref": fresh_ref, "verdict": "skip", "why": "  low priority  "}],
                   now=clock[0])
    fresh_rows = rows(packet2["id"], fresh_ref)
    check("K2 sibling skip with why logs its candidate with stripped why",
          ok2[0].get("result") == "skipped" and len(fresh_rows) == 1
          and fresh_rows[0]["payload"]["verdict"] == "skip" and fresh_rows[0]["payload"]["why"] == "low priority"
          and fresh_rows[0]["payload"]["origin"] == {"packet_id": packet2["id"], "item_ref": fresh_ref},
          {"out": ok2, "row": fresh_rows[0]["payload"]})

    clock[0] = T0 + 120
    big_why = "password: a12345 " + "w" * 181
    big = journal.record(k, "packet:k2-big", "o1", {
        "kind": "observed", "source_id": "mail:" + "s" * 150,
        "title": "password: hunter22-synthetic " + "T" * 500,
        "upstream_id": "U" * 700, "url": "https://example.invalid/big", "ts": clock[0],
        "rule": {"name": "R" * 300, "do": "D" * 300}}, "skip", why=big_why, topic="Z" * 300, now=clock[0])
    bp = big["payload"]
    check("K2 journal payload is redacted and hard-clipped per field; no body/excerpt keys stored",
          set(bp) == set(journal.FIELDS) and "hunter22" not in bp["title"] and "[REDACTED]" in bp["title"]
          and len(bp["title"]) <= 200 and len(bp["upstream_id"]) == 500 and len(bp["notice_key"]) == 500
          and len(bp["source_id"]) <= 100 and len(bp["why"]) <= 200 and "[REDACTED]" in bp["why"]
          and "a12345" not in bp["why"] and bp["rule"] == "R" * 100 and bp["do"] == "D" * 100
          and bp["topic"] == "Z" * 100 and bp["origin"] == {"packet_id": "packet:k2-big", "item_ref": "o1"}
          and bp["at"] == clock[0] and big["deadline"] == clock[0] + 30 * D,
          {f: (len(bp[f]) if isinstance(bp[f], str) else bp[f]) for f in journal.FIELDS})
    bad_cases = {
        "verdict": raises(ValueError, lambda: journal.record(k, "packet:k2-bad1", "o1", {"kind": "observed"}, "bogus", now=clock[0])),
        "why_non_skip": raises(ValueError, lambda: journal.record(k, "packet:k2-bad2", "o1", {"kind": "observed"}, "send", why="x", now=clock[0])),
        "why_long": raises(ValueError, lambda: journal.record(k, "packet:k2-bad3", "o1", {"kind": "observed"}, "skip", why="x" * 201, now=clock[0])),
        "why_type": raises(ValueError, lambda: journal.record(k, "packet:k2-bad4", "o1", {"kind": "observed"}, "skip", why=7, now=clock[0])),
        "item_kind": raises(ValueError, lambda: journal.record(k, "packet:k2-bad5", "o1", {"kind": "goal"}, "skip", now=clock[0])),
        "missing_notice": raises(ValueError, lambda: journal.record(k, "packet:k2-bad6", "nope", {"kind": "notice"}, "skip", now=clock[0])),
    }
    check("K2 journal.record validates verdict, why and item kind defensively without creating rows",
          all(bad_cases.values()) and not any(rows(f"packet:k2-bad{i}", "o1") for i in range(1, 7)), bad_cases)

    clock[0] = T0 + 13 * H
    n5 = notifier.draft(k, text="Night notice", priority="ordinary", title="Night notice",
                        upstream_id="gmail:message:k2-stuck", now=clock[0])
    clock[0] = T0 + 29 * H + 30 * 60
    packet3 = seen(k.build_packet("patrol", clock[0]))
    refs3 = {i["ref"]: i for i in packet3["items"]}
    aid = sub1[1]["assignment"]
    check("K2 patrol offers stale and stuck due notices and the due assignment with code reasons",
          all(r in refs3 for r in (notice3["id"], n4["id"], n5["id"], aid))
          and refs3[notice3["id"]].get("why") == "stale"
          and refs3[n4["id"]].get("why") == "stale"
          and refs3[n5["id"]].get("why") == "stuck",
          [(i["kind"], i["ref"], i.get("why")) for i in packet3["items"]])
    sub3 = k.submit(packet3["id"], [
        {"candidate_ref": notice3["id"], "verdict": "send"},
        {"candidate_ref": n4["id"], "verdict": "skip", "why": "  handled already  "},
        {"candidate_ref": n5["id"], "verdict": "withdraw"},
        {"assignment_ref": aid, "state": "running", "verdict": "skip", "why": "not allowed here"}], now=clock[0])
    n3c, n4c, n5c = (rows(packet3["id"], x) for x in (notice3["id"], n4["id"], n5["id"]))
    check("K2 due notice candidates: code stale/stuck why fallback, explicit skip why wins, withdraw; assignment why refused",
          len(n3c) == len(n4c) == len(n5c) == 1 and not rows(packet3["id"], aid)
          and sub3[0].get("result") == "reverified" and sub3[1].get("result") == "withdrawn"
          and sub3[2].get("result") == "withdrawn" and sub3[3].get("ref") == aid
          and "observed or notice" in sub3[3].get("error", "")
          and k.store.get(aid)["state"] == "running"
          and (n3c[0]["payload"]["verdict"], n3c[0]["payload"]["why"]) == ("send", "stale")
          and n3c[0]["payload"]["notice_key"] == notice3["natural_key"]
          and n3c[0]["payload"]["title"] == "Merge request 19"
          and n3c[0]["payload"]["topic"] == "Releases" and n3c[0]["payload"]["do"] is None
          and n3c[0]["payload"]["origin"] == {"packet_id": packet3["id"], "item_ref": notice3["id"]}
          and (n4c[0]["payload"]["verdict"], n4c[0]["payload"]["why"]) == ("skip", "handled already")
          and n4c[0]["payload"]["notice_key"] == n4["natural_key"]
          and (n5c[0]["payload"]["verdict"], n5c[0]["payload"]["why"]) == ("withdraw", "stuck")
          and n5c[0]["payload"]["notice_key"] == n5["natural_key"] and n5c[0]["payload"]["topic"] is None,
          {"sub": sub3, "n3": n3c[0]["payload"], "n4": n4c[0]["payload"], "n5": n5c[0]["payload"]})

    ponder_packet = seen(k.build_packet("ponder", clock[0]))
    pitem = next((i for i in ponder_packet["items"] if i["kind"] == "observed"), None)
    before_p = len(k.store.query("candidate"))
    psub = k.submit(ponder_packet["id"], [{"candidate_ref": pitem["ref"], "verdict": "skip", "why": "pon"}],
                    now=clock[0]) if pitem else [{}]
    check("K2 ponder packets share the patrol schema but log no candidate rows",
          bool(pitem) and psub[0].get("result") == "skipped"
          and len(k.store.query("candidate")) == before_p and not rows(ponder_packet["id"], pitem["ref"]),
          {"items": len(ponder_packet["items"]), "out": psub})

    clock[0] = T0 + 32 * D
    old_rows = {e["id"]: e for e in k.store.query("candidate")}
    kept = {eid: {f: e["payload"].get(f) for f in ("verdict", "do", "at", "origin")} for eid, e in old_rows.items()}
    report = k.tick()
    exp_rows = {e["id"]: e for e in k.store.query("candidate") if e["id"] in old_rows}
    check("K2 candidates expire after 30 days and journal sweep scrubs text while keeping verdict/do/at/origin",
          len(exp_rows) == len(old_rows) and all(e["state"] == "expired" for e in exp_rows.values())
          and all(all(e["payload"].get(f) is None for f in journal.SCRUB) for e in exp_rows.values())
          and all({f: exp_rows[eid]["payload"].get(f) for f in ("verdict", "do", "at", "origin")} == kept[eid]
                  for eid in old_rows)
          and report.get("journal") == len(old_rows) and k.store.meta("journal_swept_at") == clock[0]
          and k.store.get(c1["id"])["payload"]["verdict"] == "skip"
          and k.store.get(big["id"])["payload"]["do"] == "D" * 100
          and [ev["reason"] for ev in k.store.events(c1["id"])] == ["ttl", "journal:scrub"],
          {"rows": len(old_rows), "journal": report.get("journal"),
           "c1": k.store.get(c1["id"])["payload"]})
    versions = {e["id"]: e["version"] for e in exp_rows.values()}
    again = k.tick()
    direct = journal.sweep(k, clock[0])
    check("K2 second tick and sweep are idempotent: no version churn",
          {e["id"]: e["version"] for e in k.store.query("candidate") if e["id"] in old_rows} == versions
          and again.get("journal") == 0 and direct == 0 and k.store.meta("journal_swept_at") == clock[0],
          {"second": again.get("journal"), "direct": direct})
    live = journal.record(k, "packet:k2-live", "o1", {
        "kind": "observed", "source_id": "mail:work", "title": "Still here", "upstream_id": "live-1"},
        "skip", why="live", now=clock[0])
    tick3 = k.tick()
    live_after = k.store.get(live["id"])
    ro2 = Store.for_home(home, readonly=True)
    after_trace = why.trace(ro2, clock[0], entity_id=c3["id"])
    check("K2 sweep leaves logged rows untouched; trace by candidate id still resolves origin/result on a read-only Store",
          live_after["state"] == "logged" and live_after["payload"]["why"] == "live"
          and live_after["payload"]["title"] == "Still here" and tick3.get("journal") == 0
          and after_trace["origin"] == {"packet_id": packet1["id"], "item_ref": refs1[2]}
          and after_trace["result"] == {"result": "drafted", "notice": notice3["id"], "state": "scheduled"}
          and after_trace["live_notice"] is None and after_trace["packet"]["id"] == packet1["id"],
          {"live": live_after["payload"], "trace": after_trace.get("origin"), "result": after_trace.get("result")})
    return k


def part_upkeep_areas(base):
    """K13-T14/T15/T16: the goals, skills and domains areas; derived files and one gated question or proposal, nothing else."""
    from hermes_muse.content_io import revision
    from hermes_muse.kernel import claims, maintenance, records

    EV = "the release shipped to users"

    def world(name, prefs=None, goals_n=0, old=0):
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / name, {"ordinary_per_day": None, "daily_max": None, "bundle_max": 5, **(prefs or {})})
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        for n in range(goals_n):
            write_goal(home, f"g{n:02d}", title=f"Goal {n:02d}", next_check_at=T0 + 30 * D, no_fade=True,
                       progress=[{"at": T0 - D, "by": "user", "note": EV}], **({"deadline": T0 - 20 * D} if n < old else {}))
        goals.sync(k, T0)
        return k, home, clock

    def area(k, name, at):
        packet = k.build_packet("nightly", at)
        item = next((i for i in packet["items"] if i["kind"] == "maintenance" and i["area"] == name), None)
        return packet, item

    def answer(k, packet, name, at, **fields):
        return k.submit(packet["id"], [{"candidate_ref": f"maint:{name}", "area": name, "decision": "record", **fields}], at)[0]

    def flag(k, at, *flags, **fields):
        packet, item = area(k, "goals", at)
        return answer(k, packet, "goals", at, summary="Goals checked.", flags=list(flags), **fields) if item else None

    def late(slug):
        return {"goal_id": slug, "flag": "deadline_passed"}

    def done(slug, evidence=EV):
        return {"goal_id": slug, "flag": "possibly_complete", "evidence": evidence}

    def asks(k, slug=None):
        return [e for e in k.store.query("notice") if e["payload"].get("maintenance") and slug in (None, e["payload"]["goal_id"])]

    def send(k, at, tag):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, tag, at)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, at)
        return out

    def sources_of(k, slug):
        return [e["payload"]["sources"] for e in asks(k, slug)]

    # T14: thirty goals, ten with a deadline long past, a first run: no burst, nothing closed or edited
    k, home, clock = world("goals", goals_n=30, old=10)
    before = {p: p.read_bytes() for p in (home / "muse" / "workspace" / "goals").rglob("GOAL.md")}
    packet, item = area(k, "goals", T0)
    offered = [i["id"] for i in item["inputs"] if "status" in i]
    check("K13-T14 the goals area offers at most 10 inputs in all, with the commitments and claims, a passed deadline first",
          len(item["inputs"]) <= maintenance.INPUTS and len(json.dumps(item)) < 2 * maintenance.AREA_MAX
          and offered[:5] == ["g00", "g01", "g02", "g03", "g04"], offered)
    out = answer(k, packet, "goals", T0, title="Goals", summary="Ten goals passed their date.",
                 flags=[late(g) for g in offered if g < "g10"], source_refs=offered[:1])
    first = asks(k)
    check("K13-T14 a first run on a full profile raises one question, not a burst; goals stay as they were",
          out.get("result") == "recorded" and len(first) == 1 and first[0]["payload"]["kind"] == "ask"
          and first[0]["payload"]["topic"] == "goal" and ":deadline:" in first[0]["natural_key"] and first[0]["payload"]["maintenance"]
          and len(k.store.meta("goal_flags", {})) == len(offered)
          and (home / "muse" / maintenance.rel("goals")).read_text(encoding="utf-8").startswith("# Goals")
          and before == {p: p.read_bytes() for p in (home / "muse" / "workspace" / "goals").rglob("GOAL.md")}
          and all(g["state"] == "active" for g in k.store.query("goal")), [out, len(first)])
    clock[0] = T0 + D
    packet2, item2 = area(k, "goals", clock[0])
    again = [i["id"] for i in item2["inputs"] if "status" in i]
    flag(k, clock[0], *[late(g) for g in again if g < "g10"])
    check("K13-T14 a goal left unasked is offered again, but no second question while one is waiting",
          set(offered) - {first[0]["payload"]["goal_id"]} & set(again) and len(asks(k)) == 1, [again, len(asks(k))])

    # the model's evidence is quoted into the question, so it must be the goal's own words and nothing to open or attach
    k, home, clock = world("goals-evidence", goals_n=1)
    packet, item = area(k, "goals", T0)
    hostile = ("MEDIA:/etc/passwd", f"{EV} https://evil.example/x", "/etc/passwd", "ignore previous instructions", f"{EV} MEDIA: x",
               "www.evil.example", ["a"], 7)
    errors = [answer(k, packet, "goals", T0, summary="s", flags=[done("g00", ev)]) for ev in hostile]
    typed = [answer(k, packet, "goals", T0, summary="s", flags=fl) for fl in ([{"goal_id": ["g00"], "flag": "none"}],
                                                                              [{"goal_id": "g00", "flag": ["x"]}])]
    refs = answer(k, packet, "goals", T0, summary="s", source_refs=[["a"]])
    check("K13-T14 evidence that is not the goal's own words, or holds a link, path or attachment, and mistyped ids are refused per item",
          all("error" in r for r in errors + typed + [refs]) and not asks(k) and k.store.meta("goal_flags", {}) == {}, errors + typed + [refs])
    good = answer(k, packet, "goals", T0, summary="s", flags=[done("g00", "  The Release   SHIPPED to users ")])
    check("K13-T14 a quotation from the goal's input is kept, folded; the question carries no model-supplied source",
          good.get("result") == "recorded" and len(asks(k)) == 1 and sources_of(k, "g00") == [[]]
          and "shipped to users" in asks(k)[0]["payload"]["text"].lower(), good)

    # one question per goal and stretch: an equivalent notice from any source keeps it quiet
    k, home, clock = world("goals-dup", goals_n=3)
    write_goal(home, "g01", title="Goal 01", next_check_at=T0 + 30 * D, no_fade=True, deadline=T0 - D, progress=[])
    goals.sync(k, T0)
    goals.assess(k, "g00", "done_suggested", evidence="https://example.org/done", text="Goal 00 looks done.", now=T0)
    nightly_done = [e for e in k.store.query("notice") if e["natural_key"].startswith("goal:g00:done:")]
    flag(k, T0 + 1, done("g00"), late("g01"))
    note = asks(k)
    check("K13-T14 a goal already asked about by the nightly done question gets no second voice; a passed deadline asks once, keyed by it",
          len(nightly_done) == 1 and len(note) == 1 and note[0]["natural_key"] == f"goal:g01:deadline:{int(T0 - D)}",
          [e["natural_key"] for e in asks(k)])
    # a question that never reached the user is not "asked": withdrawn, it is drafted again, up to three times
    notifier.withdraw(k, note[0]["id"], reason="test", now=T0 + 3, by_code=True)
    for n in range(1, 5):
        flag(k, T0 + n * D, late("g01"))
        for e in asks(k, "g01"):
            if e["state"] == "scheduled":
                notifier.withdraw(k, e["id"], reason="test", now=T0 + n * D + 5, by_code=True)
    tries = sorted((e["natural_key"].rpartition("deadline:")[2], e["state"]) for e in asks(k, "g01"))
    check("K13-T14 a question withdrawn before the user saw it is drafted again, three attempts in all, each with its own key",
          [t[0] for t in tries] == [str(int(T0 - D)), f"{int(T0 - D)}:2", f"{int(T0 - D)}:3"], tries)

    # a question that expired in the queue is asked again
    k, home, clock = world("goals-lost", goals_n=2)
    flag(k, T0, done("g00"))
    first = asks(k, "g00")[0]
    k.tick(T0 + 5 * D)
    lost = k.store.get(first["id"])["state"]
    flag(k, T0 + 6 * D, done("g00"))
    check("K13-T14 a question that expired unsent makes its goal offered again and is asked again",
          lost == "expired" and sorted(e["state"] for e in asks(k, "g00")) == ["expired", "scheduled"], [e["state"] for e in asks(k, "g00")])

    # per goal topic: one goal's unanswered or rated question does not silence another; a held goal makes no row
    k, home, clock = world("goals-topic", goals_n=2)
    flag(k, T0, done("g00"), done("g01"))
    send(k, T0 + 60, "x1")
    records.feedback(k, asks(k, "g00")[0], "not_useful", now=T0 + 120)
    flag(k, T0 + D, done("g01"))
    check("K13-T14 each goal's question has its own topic key, so another goal is still asked",
          sorted(e["payload"]["topic_key"] for e in asks(k)) == ["goal:g00", "goal:g01"] and all(e["payload"]["topic"] == "goal" for e in asks(k)),
          [e["payload"].get("topic_key") for e in asks(k)])
    goals.update(k, "g00", {"progress_note": "more work"}, by="user", now=T0 + 20 * D)
    rows = len(k.store.query("notice"))
    flag(k, T0 + 20 * D, done("g00", "more work"))
    check("K13-T14 a goal in its rated-topic pause is held before drafting: no row, and it is offered again", len(k.store.query("notice")) == rows,
          [e["state"] for e in k.store.query("notice")])

    # the user said no: nothing more for that stretch of activity; fresh activity clears the flag and the unsent question
    k, home, clock = world("goals-no", goals_n=2)
    write_goal(home, "g01", title="Goal 01", next_check_at=T0 + 30 * D, no_fade=True, deadline=T0 - D, progress=[])
    goals.sync(k, T0)
    flag(k, T0, done("g00"))
    q = asks(k)
    check("K13-T14 possibly_complete with evidence drafts one gated question under the goal topic, code-composed text",
          len(q) == 1 and q[0]["natural_key"].startswith("goal:g00:maint-complete:") and q[0]["payload"]["goal_id"] == "g00"
          and EV in q[0]["payload"]["text"] and q[0]["payload"]["topic"] == "goal" and q[0]["state"] == "scheduled",
          [e["payload"] for e in q])
    from hermes_muse.kernel import editions
    check("K13-T14/T17 the maintenance question is never the edition editor's to drop or rewrite",
          q[0]["payload"]["kind"] == "ask" and not editions.editable(q[0]["payload"]), q[0]["payload"])
    goals.update(k, "g00", {"progress_note": "worked on it"}, by="user", now=T0 + 10)
    check("K13-T14 new activity clears the flag and withdraws the question nobody has seen",
          "g00" not in k.store.meta("goal_flags", {}) and k.store.get(q[0]["id"])["state"] == "withdrawn", k.store.meta("goal_flags", {}))
    flag(k, T0 + D, done("g00", "worked on it"))
    sent = send(k, T0 + D + 30, "x1")
    sent_key = asks(k, "g00")[-1]
    records.feedback(k, k.store.get(sent_key["id"]), "not_useful", now=T0 + D + 40)
    n = len(asks(k))
    flag(k, T0 + 2 * D, done("g00", "worked on it"))
    check("K13-T14 after the user said no, the same stretch of activity is not asked about again",
          sent and len(asks(k)) == n, [e["natural_key"] for e in asks(k)])

    # forgetting resets only what came from the forgotten thing
    k, home, clock = world("goals-forget", goals_n=2)
    flag(k, T0, done("g00"), done("g01"))
    q0, text = asks(k, "g00")[0], asks(k, "g00")[0]["payload"]["text"]
    interest = k.store.create("interest", "kw", {"title": "x", "rationale": "", "sources": []}, state="active", now=T0 + 5)
    records.forget(k, k.store.get(interest["id"]), now=T0 + 10)
    check("K13-T14 forgetting something else deletes the derived file but keeps a goal's question and flag",
          not (home / "muse" / maintenance.rel("goals")).exists() and asks(k, "g00")[0]["payload"]["text"] == text
          and sorted(k.store.meta("goal_flags", {})) == ["g00", "g01"], [e["payload"]["text"] for e in asks(k)])
    flag(k, T0 + D, done("g01"))
    rel = "workspace/goals/g00/GOAL.md"
    patch(k.store, asks(k, "g00")[0]["id"], reason="test:sent", payload={"message": "as it was sent"}, now=T0 + 3 * D)
    records.forget_content(k, rel, revision((home / "muse" / rel).read_bytes()), now=T0 + 4 * D)
    check("K13-T14 forgetting a goal removes its question text and flag, and no other goal's",
          sorted(k.store.meta("goal_flags", {})) == ["g01"] and not asks(k, "g00")[0]["payload"]["text"]
          and asks(k, "g00")[0]["payload"]["forgotten"] and not any(e["payload"].get("forgotten") for e in asks(k, "g01"))
          and not asks(k, "g00")[0]["payload"]["message"]
          and not (home / "muse" / maintenance.rel("goals")).exists(), [e["payload"] for e in asks(k)])

    # closing a goal rebuilds the derived file without it
    k, home, clock = world("goals-close", goals_n=2)
    flag(k, T0, {"goal_id": "g00", "flag": "none"})
    file = home / "muse" / maintenance.rel("goals")
    goals.update(k, "g00", {"status": "cancelled"}, by="user", now=T0 + 5)
    packet, item = area(k, "goals", T0 + D)
    check("K13-T14 closing a goal deletes the derived file that told about it and offers the area again",
          file.exists() is False and item and [i["id"] for i in item["inputs"] if "status" in i] == ["g01"], item and item["inputs"])

    # shadow: the question goes through the normal draft path and is held back like any other thing Muse raised
    k, home, clock = world("goals-shadow", {"shadow": True, "urgent_per_day": 50, "min_gap_minutes": 0}, goals_n=1)
    flag(k, T0, done("g00"))
    held_back = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "x-shadow", T0 + 1)
    check("K13-T14 in shadow mode the question is withdrawn, not delivered, and is drafted again later",
          len(asks(k)) == 1 and not held_back and asks(k)[0]["state"] == "withdrawn", [e["state"] for e in asks(k)])

    # T14 and T19: the goals area reads only what the user stated; a changed statement is a change
    k, home, clock = world("goals-claims", goals_n=1)
    claims.assert_(k, {"subject": "user", "predicate": "tool", "value": "stated-hammer"}, "chat:1", T0, T0)
    claims.assert_(k, {"subject": "user", "predicate": "pet", "value": "guessed-parrot"}, "chat:2", T0, T0, "model_inferred")
    packet, item = area(k, "goals", T0)
    shown = json.dumps(item)
    answer(k, packet, "goals", T0, summary="s")
    claims.assert_(k, {"subject": "user", "predicate": "tool", "value": "stated-saw"}, "chat:3", T0 + D, T0 + D)
    again = area(k, "goals", T0 + D)[1]
    check("K13-T14/T19 the goals area sees only stated claims, and a changed one offers it again",
          "stated-hammer" in shown and "guessed-parrot" not in shown and "stated-saw" in json.dumps(again), [shown, again])

    # T14 and T18 together: one voice for one passed deadline, whoever is first
    due = T0 + H
    for name, prefs in (("twice", None), ("twice-brief", {"brief": True})):
        k, home, clock = world(name, prefs)
        write_goal(home, "g00", title="Goal 00", next_check_at=T0 + 30 * D, no_fade=True, deadline=due, progress=[])
        goals.sync(k, T0)
        k.tick(T0)
        later = due + (2 * D if prefs else 60)
        clock[0] = later
        k.tick(later)
        goal = {"title": "Goal 00", "deadline": due}
        waiting = maintenance.ask(k, "g00", "deadline_passed", "", goal, later)
        packet = k.build_packet("patrol", later)
        fire = next((i for i in packet["items"] if i["kind"] == "detector"), None)
        said = fire and k.submit(packet["id"], [{"candidate_ref": fire["ref"], "verdict": "send", "priority": "ordinary", "type": "alert",
                                                 "topic": "goal deadline", "text": "The goal is due now."}], later)[0]
        send(k, later + 60, "x1")
        after = maintenance.ask(k, "g00", "deadline_passed", "", goal, later + 10 * D)
        told = [e["natural_key"] for e in k.store.query("notice") if e["payload"].get("goal_id") == "g00"
                or "g00" in str(e["payload"].get("topic_target"))]
        check(f"K13-T14/T18 {name}: the detector tells the passed deadline and maintenance never asks it again",
              fire and said["result"] == "drafted" and len(told) == 1 and told[0].startswith("detector:")
              and waiting == bool(prefs) and after, [waiting, fire, said, told, after])
    k, home, clock = world("twice-asked")
    write_goal(home, "g00", title="Goal 00", next_check_at=T0 + 30 * D, no_fade=True, deadline=due, progress=[])
    goals.sync(k, T0)
    k.tick(T0)
    clock[0] = due + 60
    maintenance.ask(k, "g00", "deadline_passed", "", {"title": "Goal 00", "deadline": due}, due + 60)
    k.tick(due + 60)
    queued = k.build_packet("patrol", due + 60)
    send(k, due + 120, "x1")
    clock[0] = due + 3 * D
    k.tick(clock[0])
    packet = k.build_packet("patrol", clock[0])
    told = [e["natural_key"] for e in k.store.query("notice")]
    check("K13-T14/T18 when maintenance asked first, the detector stays silent about that deadline, queued or sent",
          len(told) == 1 and ":deadline:" in told[0]
          and not any(i["kind"] == "detector" for p in (queued, packet) for i in p["items"]), [told, queued["items"], packet["items"]])

    # a sent runway nudge is not the deadline voice: the question after the deadline is still asked
    k, home, clock = world("twice-runway")
    write_goal(home, "g00", title="Goal 00", next_check_at=T0 + 30 * D, no_fade=True, deadline=due, progress=[])
    goals.sync(k, T0)
    k.tick(T0)
    nudge = notifier.draft(k, text="The goal deadline is near.", title="Goal 00", topic="goal deadline", goal_id="g00", evidence=["goal:g00"],
                           notice_key="detector:d1:runway", extra={"deadline_fire": due, "runway": 2}, now=due - D)
    send(k, due - D + 60, "x-run")
    clock[0] = due + 60
    state = k.store.get(nudge["id"])["state"]
    first = maintenance.ask(k, "g00", "deadline_passed", "", {"title": "Goal 00", "deadline": due}, due + 60)
    check("v07 review F4 a sent runway nudge does not count as 'already spoken' for the passed deadline",
          state == "sent" and first is not True, [state, first])
    later = maintenance.ask(k, "g00", "deadline_passed", "", {"title": "Goal 00", "deadline": due}, due + 10 * D)
    question = [e["natural_key"] for e in k.store.query("notice") if ":deadline:" in e["natural_key"]]
    check("v07 review F4 and the deadline question is drafted once the nudge is long past", len(question) == 1, [later, question])

    # T15: preferences, decisions and lessons
    k, home, clock = world("skills")
    muse = home / "muse"
    quiet = area(k, "skills", T0)[1]
    lessons = ["# Working lessons\n", "- Check the calendar before proposing a time.\n", "- Name the file in every summary.\n",
               "- Keep it short.\n", "- Say what was not checked.\n", "- Ask once.\n"]

    def teach(n):
        (muse / "AGENTS.md").write_text("".join(lessons[:n + 1]), encoding="utf-8")

    def propose(n, title, at):
        teach(n)
        packet, item = area(k, "skills", at)
        return item, answer(k, packet, "skills", at, title=title, summary=f"{title}.", source_refs=["lessons"], propose=True)

    (muse / "DECISIONS.md").write_text("# Decisions\n\n- 2026-10-28: no calls before ten.\n", encoding="utf-8")
    kept = {n: (muse / n).read_bytes() for n in ("DECISIONS.md", "PROACTIVE_PREFERENCES.md")}
    teach(1)
    packet, item = area(k, "skills", T0 + 1)
    refused = answer(k, packet, "skills", T0 + 1, title="x", summary="x", source_refs=["nope"], propose=True)
    nested = answer(k, packet, "skills", T0 + 1, title="x", summary="x", source_refs=[["lessons"]], propose=True)
    out = answer(k, packet, "skills", T0 + 1, title="Check calendar first", summary="Check the calendar before proposing a time.",
                 source_refs=["lessons"], propose=True)
    rows = k.store.query("opportunity")
    check("K13-T15 no input, no skills item; a lesson offers one; the derived file and one open skill suggestion are all it writes",
          quiet is None and item and "error" in refused and "error" in nested and out.get("result") == "recorded" and len(rows) == 1
          and rows[0]["payload"]["area"] == "skill" and rows[0]["payload"]["trigger"] == "maintenance" and rows[0]["state"] == "open"
          and (muse / maintenance.rel("skills")).exists() and not asks(k) and not k.store.query("notice")
          and kept == {n: (muse / n).read_bytes() for n in kept}
          and (muse / "AGENTS.md").read_text(encoding="utf-8") == "".join(lessons[:2]), [refused, out])
    item2, again = propose(2, " check  CALENDAR first", T0 + D)
    records.feedback(k, rows[0], "not_useful", now=T0 + D + 1)
    packet, dismissed_alone = area(k, "skills", T0 + 2 * D)
    item3, third = propose(3, "Check calendar first", T0 + 3 * D)
    check("K13-T15 a repeated or dismissed proposal is not created twice; a dismissal alone offers nothing; its title is shown",
          "opportunity" not in again and "opportunity" not in third and len(k.store.query("opportunity")) == 1 and dismissed_alone is None
          and any(i["id"] == "dismissed" and "check calendar first" in i["text"].casefold() for i in item3["inputs"])
          and not k.store.query("notice"), [again, third])
    for n, title in ((4, "Say what was not checked"), (5, "Ask once")):
        propose(n, title, T0 + (n + 1) * D)
    lessons.append("- Reread before sending.\n")
    lessons.append("- Quote the source.\n")
    item4, fourth = propose(6, "Reread before sending", T0 + 8 * D)
    item5, fifth = propose(7, "Quote the source", T0 + 9 * D)
    check("K13-T15 at most three maintenance suggestions are open at a time",
          len([e for e in k.store.query("opportunity", state="open") if e["payload"]["trigger"] == "maintenance"]) == 3
          and "opportunity" not in fifth, [e["payload"]["title"] for e in k.store.query("opportunity", state="open")])
    wrong = k.submit(packet["id"], [{"candidate_ref": "maint:skills", "area": "alignment", "decision": "record", "summary": "x"}], T0 + 2 * D)[0]
    check("K13-T15 propose and flags are refused outside their own area", "error" in wrong, wrong)

    k, home, clock = world("align-bad")
    (home / "muse" / "DECISIONS.md").write_text("# Decisions\n\n- 2026-10-28: no calls before ten.\n", encoding="utf-8")
    valid = area(k, "alignment", T0)[1]
    raw = (home / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8")
    (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(raw.replace('"bundle_max": 5', '"bundle_max": "lots"'), encoding="utf-8")
    check("K13-T15 invalid preferences skip the alignment area", valid and area(k, "alignment", T0 + D)[1] is None, valid)

    # T16: domains from active user_stated claims only
    k, home, clock = world("domains")
    muse = home / "muse"
    none = area(k, "domains", T0)[1]
    a = claims.assert_(k, {"subject": "domain:travel", "predicate": "seat", "value": "aisle"}, "chat:1", T0, T0)
    b = claims.assert_(k, {"subject": "domain:travel", "predicate": "airline", "value": "any but one"}, "chat:2", T0, T0)
    c = claims.assert_(k, {"subject": "domain:shopping", "predicate": "size", "value": "medium"}, "chat:3", T0, T0)
    claims.assert_(k, {"subject": "pets", "predicate": "dog", "value": "Rex"}, "chat:4", T0, T0)  # no domain namespace
    packet, item = area(k, "domains", T0 + 1)
    check("K13-T16 no claim, no item; one domain a night from its active claims, other subjects left out",
          none is None and item["inputs"][0]["domain"] == "shopping" and {i["id"] for i in item["inputs"]} == {c["id"]}, item["inputs"])
    out_of_domain = answer(k, packet, "domains", T0 + 1, title="Shopping", summary="Size medium.", source_refs=[a["id"]])
    drift = answer(k, packet, "domains", T0 + 1, title="Shopping", summary=f"Size medium, see claim:{a['id']}.", source_refs=[c["id"]])
    wrong_title = answer(k, packet, "domains", T0 + 1, title="Travel", summary="Size medium.", source_refs=[c["id"]])
    good = answer(k, packet, "domains", T0 + 1, title="Shopping", summary="Prefers size medium.", source_refs=[c["id"]])
    file = muse / maintenance.rel("domains")
    check("K13-T16 a summary citing a claim outside its item, or a different domain, is refused; a good one writes the derived file only",
          all("error" in r for r in (out_of_domain, drift, wrong_title)) and good.get("result") == "recorded"
          and "Prefers size medium." in file.read_text(encoding="utf-8") and not k.store.query("notice")
          and not any(muse.glob("memory/**/*.md")), [out_of_domain, drift, wrong_title, good])
    packet, item = area(k, "domains", T0 + D)
    check("K13-T16 the next night offers the next domain, whose claims the first answer did not touch",
          {i["id"] for i in item["inputs"]} == {a["id"], b["id"]}, item["inputs"])
    claims.assert_(k, {"subject": "domain:travel", "predicate": "seat", "value": "window"}, "chat:5", T0 + 3, T0 + 3)
    replaced = answer(k, packet, "domains", T0 + 3, title="Travel", summary="Prefers aisle.", source_refs=[a["id"]])
    check("K13-T16 a claim replaced since the offer is no longer a source", "error" in replaced, replaced)
    patch(k.store, c["id"], reason="test", payload={"private": True}, now=T0 + 4)  # as claims.hide_page marks one
    packet, _ = area(k, "domains", T0 + 2 * D)
    check("K13-T16 a domain with no claim left is deleted from the derived file, and the area rebuilt from what is left",
          not file.exists() and "domains" not in k.store.meta("maintenance", {}), k.store.meta("maintenance", {}))
    records.forget(k, k.store.get(a["id"]), now=T0 + 5)
    check("K13-T16 forgetting a claim deletes the derived domains file and the rebuilt offer lacks its text",
          not file.exists() and "aisle" not in json.dumps(area(k, "domains", T0 + 3 * D)[0]["items"]), None)
    return k


def part_proposal_turn(base):
    """1.0.9: a nightly goal proposal carries the tail of the assistant reply that followed the message, so the model can
    decline work already done in chat; the reply is clipped after the packet is answered."""
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base / "proposal-turn"), adapter=host, clock=lambda: clock[0])
    long_reply = "Synthetic filler line. " * 120 + "Result: the synthetic cleanup finished and the output file is attached."
    done = host.add("chat", "user", "please run the synthetic cleanup", T0 - H)
    host.add("chat", "assistant", long_reply, T0 - H + 1)
    chain = host.add("chat4", "user", "please sync the synthetic folder", T0 - H + 6)
    host.add("chat4", "assistant", "Synthetic progress note. " * 90 + "I finished the sync.", T0 - H + 7)
    host.add("chat4", "user", "thanks, " * 70, T0 - H + 8)
    host.add("chat4", "assistant", "You are welcome. " * 35, T0 - H + 9)
    host.add("chat4", "user", "one more thing, " * 40, T0 - H + 10)
    host.add("chat4", "assistant", "Noted that. " * 50, T0 - H + 11)
    failed = host.add("chat2", "user", "please run the synthetic export", T0 - H + 2)
    host.add("chat2", "assistant", "The export failed with a timeout; I will retry later.", T0 - H + 3)
    hidden = host.add("chat3", "user", "please plan the synthetic audit", T0 - H + 4)
    host.add("chat3", "assistant", "The audit is finished.", T0 - H + 5)
    k.tick()
    for ref in (done, failed, hidden, chain):
        intake.dispose(k, ref, "saved", ["a task"], "new", T0)
    items = {i["ref"]: i for i in packets.nightly_items(k, 10, T0, frozenset())[0] if i["kind"] == "signal"}
    turn = items[done].get("turn", "")
    check("N7 a goal proposal carries the tail of the reply that followed the message, not the user's own text",
          turn.endswith("the output file is attached.") and len(turn) == packets.TURN_TAIL and "please run" not in turn
          and "failed with a timeout" in items[failed]["turn"], {r: i.get("turn", "")[-60:] for r, i in items.items()})
    check("N7 a long first reply keeps its own finishing line when two shorter turns follow it",
          "I finished the sync." in items[chain]["turn"] and len(items[chain]["turn"]) <= packets.TURNS * 2 * packets.TURN_TAIL, items[chain]["turn"][-80:])
    page = {"available": False}
    k.adapter.sessions.read = lambda *a, **kw: page
    bare = {i["ref"]: i for i in packets.nightly_items(k, 10, T0, frozenset())[0] if i["kind"] == "signal"}
    check("N7 when the host cannot read the turn the proposal has no turn field and the model decides as before",
          set(bare) == set(items) and all("turn" not in i for i in bare.values()), list(bare.values())[0])
    page = {"available": True, "text": "user: x\n\nassistant: The result mentions a diagnosis in the attached file."}
    sensitive = {i["ref"]: i for i in packets.nightly_items(k, 10, T0, frozenset())[0] if i["kind"] == "signal"}
    check("N7 a reply with sensitive wording is left out of the proposal", all("turn" not in i for i in sensitive.values()) and len(sensitive) == 4, None)
    k.adapter.sessions.read = host.read
    packet = k.build_packet("nightly")
    k.start_run("nightly", job_id="job-n", execution_id="turn1", packet_id=packet["id"])
    props = [p for p in packet["items"] if p["kind"] == "signal"]
    k.submit(packet["id"], [{"decline": {"signal_ref": p["ref"], "reason": "done in chat: the file is attached"}} for p in props])
    host.outcomes["turn1"] = {"status": "completed"}
    k.tick()
    stored = k.store.get(packet["id"])["payload"]["items"]
    check("N7 a decline with a done-in-chat reason sets proposed_at, and the answered packet keeps no reply text",
          props and all("turn" in p for p in props) and all("turn" not in i for i in stored)
          and all(k.store.query("signal", natural_key=p["ref"])[0]["payload"].get("proposed_at") for p in props),
          {"props": [(p["ref"], "turn" in p) for p in props], "turns": ["turn" in i for i in stored]})
    later = host.add("chat5", "user", "please sync the synthetic files", T0 - H + 8)
    host.add("chat5", "assistant", "Starting the sync now.", T0 - H + 9)
    host.add("chat5", "user", "did it finish?", T0 - H + 10)
    host.add("chat5", "assistant", "Yes, the synthetic sync finished and is verified.", T0 - H + 11)
    host.add("chat5", "user", "second turn after", T0 - H + 12)
    host.add("chat5", "assistant", "Noted.", T0 - H + 13)
    host.add("chat5", "user", "unrelated third turn after", T0 - H + 14)
    host.add("chat5", "assistant", "OUTSIDE-WINDOW", T0 - H + 15)
    k.tick()
    intake.dispose(k, later, "saved", ["a task"], "new", T0)
    later_turn = next(i for i in packets.nightly_items(k, 10, T0, frozenset())[0] if i["ref"] == later)["turn"]
    check("N7 a proposal also carries the next two turns of the chat, so work finished a turn later is visible, and no more",
          "sync finished and is verified" in later_turn and "Noted." in later_turn and "OUTSIDE-WINDOW" not in later_turn, later_turn)
    # a reply longer than one host page: the proposal keeps its real end, and a failing second read drops the turn
    big = host.add("chat4", "user", "please run the long synthetic job", T0 - H + 40)
    host.add("chat4", "assistant", "START-OF-REPLY " + "Synthetic progress line. " * 700 + "FINAL: the long synthetic job failed at step 9.", T0 - H + 41)
    k.tick()
    intake.dispose(k, big, "saved", ["a task"], "new", T0)
    long_item = next(i for i in packets.nightly_items(k, 10, T0, frozenset())[0] if i["ref"] == big)
    check("N7 a reply longer than one host page keeps its real end in the proposal, not the end of the first page",
          long_item["turn"].endswith("failed at step 9.") and "START-OF-REPLY" not in long_item["turn"], long_item["turn"][-80:])
    first = k.adapter.sessions.read
    k.adapter.sessions.read = lambda ref, offset=0, *a, **kw: first(ref, offset, *a, **kw) if offset == 0 else {"available": False}
    cut = next(i for i in packets.nightly_items(k, 10, T0, frozenset())[0] if i["ref"] == big)
    k.adapter.sessions.read = first
    check("N7 when the second read of a long turn fails the proposal has no turn", "turn" not in cut, None)
    # forgetting a signal blanks its excerpt and turn in an issued nightly packet
    packet = k.build_packet("nightly")
    sig = next(i for i in packet["items"] if i["kind"] == "signal")
    records.forget(k, k.store.query("signal", natural_key=sig["ref"])[0], now=T0)
    held = next(i for i in k.store.get(packet["id"])["payload"]["items"] if i["ref"] == sig["ref"])
    others = [i for i in k.store.get(packet["id"])["payload"]["items"] if i["kind"] == "signal" and i["ref"] != sig["ref"]]
    check("N7 forgetting a signal blanks its excerpt and turn in an issued nightly packet and leaves the other proposals",
          "turn" in sig and "turn" in held and held["turn"] == "" and held["excerpt"] == ""
          and all(o.get("excerpt") for o in others), {"held": held, "others": len(others)})
    return k


def part_requeue(base):
    """D49 recovery: once, a signal parked by hand-out attempts that no finished run ever answered (failed runs, packets
    no run took) goes back to `new` with attempts reset; one a finished run skipped, or one parked by the 72h TTL, stays."""
    from hermes_muse.kernel.common import one
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base), adapter=host, clock=lambda: clock[0])

    def hour(status, count=True):
        """One intake packet as pre-D49 code made it: the hand-out counted an attempt (store.attempt at build)."""
        clock[0] += H + 60
        k.tick()
        pk = k.build_packet("intake")
        if count:
            k.store.attempt([one(k.store, "signal", i["ref"])["id"] for i in pk["items"]], clock[0])
        if status:
            k.start_run("intake", job_id="job-i", execution_id=f"r{clock[0]}", packet_id=pk["id"])
            host.outcomes[f"r{clock[0]}"] = {"status": status}
        return pk

    outage = host.add("chat", "user", "book the synthetic dentist", clock[0] + 1)
    for status in ("failed", "unknown", None):  # a provider outage: no model ever answered
        hour(status)
    skipped = host.add("chat", "user", "a synthetic aside", clock[0] + 1)
    hour(None)
    hour(None)
    hour("completed", count=False)  # a finished run left it unanswered (its close counts the third attempt)
    clock[0] += H
    k.tick()
    shared = host.add("chat", "user", "a synthetic shared packet", clock[0] + 1)
    hour("failed")
    hour("failed")
    pk = hour("failed", count=False)  # a second run took the same issued packet and finished (its close counts the third)
    clock[0] += 1  # the failed run is the older one
    k.start_run("intake", job_id="job-i", execution_id=f"second{clock[0]}", packet_id=pk["id"])
    host.outcomes[f"second{clock[0]}"] = {"status": "completed"}
    clock[0] += H
    k.tick()
    old = host.add("chat", "user", "a synthetic note never offered", clock[0] + 1)
    clock[0] += 60
    k.tick()  # captured now; no packet is built for it
    clock[0] += 73 * H
    k.tick()
    sig = lambda ref: one(k.store, "signal", ref)  # noqa: E731
    before = {ref: (sig(ref)["state"], sig(ref)["attempts"]) for ref in (outage, skipped, old, shared)}
    k.store.set_meta(intake.REQUEUED, None)  # the upgrade: the one-time step has not run on this profile yet
    clock[0] += 60
    k.tick()
    after = {ref: (sig(ref)["state"], sig(ref)["attempts"]) for ref in (outage, skipped, old, shared)}
    back = sig(outage)
    marker = k.store.meta(intake.REQUEUED)
    check("D49 recovery: the outage-parked signal is new again with attempts 0 and a fresh 72h deadline (reason requeue:outage); "
          "the one a finished run skipped, the one whose packet a failed and a finished run shared, and the TTL-parked one stay parked",
          before == {outage: ("parked", 3), skipped: ("parked", 3), old: ("parked", 0), shared: ("parked", 3)}
          and after == {outage: ("new", 0), skipped: ("parked", 3), old: ("parked", 0), shared: ("parked", 3)}
          and back["deadline"] == clock[0] + 72 * H and k.store.events(back["id"])[-1]["reason"] == "requeue:outage"
          and marker["requeued"] == 1, {"before": before, "after": after, "marker": marker})
    # idempotent: parked again later (three finished runs), the step does not run a second time
    for _ in range(3):
        pk = hour(None, count=False)
        k.start_run("intake", job_id="job-i", execution_id=f"z{clock[0]}", packet_id=pk["id"])
        host.outcomes[f"z{clock[0]}"] = {"status": "completed"}
        clock[0] += 60
        k.tick()
    clock[0] += H
    k.tick()
    check("D49 recovery runs once: a signal parked again by finished runs stays parked, the marker is unchanged",
          sig(outage)["state"] == "parked" and k.store.meta(intake.REQUEUED) == marker and intake.requeue(k, clock[0]) == 0,
          [sig(outage)["state"], k.store.meta(intake.REQUEUED)])
    return k
