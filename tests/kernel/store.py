"""Kernel acceptance parts: store (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_store_concurrency(base):
    """A WAL reader must not reserve the writer slot (runs_closed and deliver.sweep)."""
    k = Kernel(make_home(base), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    store = k.store
    run = k.start_run("patrol", job_id="patrol", execution_id="live", now=T0)
    store.set_meta("reader_probe", "committed")
    locked, release, finished = threading.Event(), threading.Event(), threading.Event()
    errors, result = [], {}

    def writer():
        try:
            with store.atomic():
                store.set_meta("reader_probe", "uncommitted")
                locked.set()
                if not release.wait(25):
                    raise TimeoutError("reader did not release the test writer")
        except Exception as exc:
            errors.append(f"writer: {type(exc).__name__}: {exc}")
            locked.set()

    def reader():
        try:
            result["runs_closed"] = runs.check(k, T0)
            result["swept"] = notifier.sweep(k)
            current = store.get(run["id"])
            assert current is not None
            result["get"] = current["id"]
            result["due"] = [e["id"] for e in store.due(T0 + 3 * H)]
            result["events"] = len(store.events(run["id"]))
            result["meta"] = store.meta("reader_probe")
        except Exception as exc:
            errors.append(f"reader: {type(exc).__name__}: {exc}")
        finally:
            finished.set()

    a, b = threading.Thread(target=writer), threading.Thread(target=reader)
    a.start()
    try:
        assert locked.wait(5), "writer did not acquire transaction"
        b.start()
        completed_while_locked = finished.wait(18)
    finally:
        release.set()
        a.join(5)
        if b.ident is not None:
            b.join(5)
    check("SQL1 WAL reads and runs_closed/deliver sweep proceed during a write",
          completed_while_locked and not errors and result == {
              "runs_closed": 0, "swept": 0, "get": run["id"], "due": [run["id"]],
              "events": 1, "meta": "committed"} and store.meta("reader_probe") == "uncommitted",
          json.dumps({"result": result, "errors": errors, "completed_while_locked": completed_while_locked}))

    # A read must not leak its snapshot into the next write. Nested reads must instead
    # see their own uncommitted writes, and rollback must include entities AND events.
    stale = store.get(run["id"])
    assert stale is not None
    other = Kernel(k.home, adapter=k.adapter, clock=lambda: T0).store
    patch(other, run["id"], reason="competitor", payload={"counter": 1}, now=T0)
    rejected = store.transition(run["id"], "running", state=stale["state"], version=stale["version"],
                                reason="stale", payload={"counter": -1}, now=T0)
    before = store.events(run["id"])
    try:
        with store.atomic():
            patch(store, run["id"], reason="rollback", payload={"counter": -1}, now=T0)
            current = store.get(run["id"])
            assert current is not None and current["payload"]["counter"] == -1
            assert store.events(run["id"])[-1]["reason"] == "rollback"
            raise ValueError("rollback probe")
    except ValueError as exc:
        assert str(exc) == "rollback probe"
    current = store.get(run["id"])
    check("SQL2 nested reads see writes; rollback and stale CAS preserve entity/event state",
          rejected is None and current is not None and current["payload"]["counter"] == 1
          and store.events(run["id"]) == before)

    barrier = threading.Barrier(2)
    failures = []

    def increment(s):
        try:
            barrier.wait(5)
            for _ in range(20):
                patch(s, run["id"], reason="increment", now=T0,
                      payload=lambda e: {"counter": e["payload"]["counter"] + 1})
        except Exception as exc:
            failures.append(f"{type(exc).__name__}: {exc}")

    workers = [threading.Thread(target=increment, args=(s,)) for s in (store, other)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(20)
    current = store.get(run["id"])
    check("SQL3 concurrent read-modify-write keeps BEGIN IMMEDIATE, no upgrade race or lost updates",
          not failures and not any(worker.is_alive() for worker in workers)
          and current is not None and current["payload"]["counter"] == 41
          and len(store.events(run["id"])) == len(before) + 40, json.dumps(failures))
    return k


def part_speed(base):
    """R1-R4: the tick throttle, packet clips, bounded history reads and retention give the answers they gave before."""
    from hermes_muse.kernel import candidates, commitments, funnel, retention, why
    from hermes_muse.kernel.core import FULL_EVERY
    from hermes_muse.health import invariants as inv
    day = datetime(2026, 11, 9, tzinfo=UTC).timestamp()
    clock = [day + 10 * H]
    host = FakeHost(lambda: clock[0])
    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "daily_max": None, "min_gap_minutes": 0, "bundle_max": 5}
    k = Kernel(make_home(base, off), adapter=host, clock=lambda: clock[0])
    now = clock[0]

    def add(name, at, *, model=True, **extra):
        return notifier.draft(k, text=f"Synthetic {name}", title=f"Title {name}", notice_key=f"src:speed-{name}", evidence=["o1"],
                              topic=f"speed-{name}", model_text=model, now=at, **extra)

    def finish(e, state, at):
        if state == "withdrawn":
            return notifier.withdraw(k, e["id"], reason="test", now=at, by_code=True)
        patch(k.store, e["id"], "sending", expect=("scheduled",), reason="test", now=at)
        return notifier.apply(k, k.store.get(e["id"]), {"status": "sent", "outcome": "delivered"}, at)

    # -- R1 throttle: heavy steps wait, everything a user can see does not ----------------------------------
    first = k.tick(now)
    soon = add("soon", now, expires=now + 20)
    throttled = k.tick(now + 30)
    check("R1 a tick within 60s of a full one skips the heavy steps and still runs the deadlines",
          "funnel" in first and "retention" in first and not {"funnel", "retention", "journal", "artifacts", "packet_clips"} & set(throttled)
          and k.store.get(soon["id"])["state"] == "expired", [sorted(first), sorted(throttled)])
    again = k.tick(now + 30)
    same = k.tick(now + 30 + FULL_EVERY + 1)
    twice = (k.tick(now + 200), k.tick(now + 200))
    check("R1 the mark stays at the last full tick, a later tick is full, and two ticks at one instant are both full",
          "funnel" not in again and "funnel" in same and all("funnel" in r for r in twice), None)
    live = add("live", now + 400)
    k.tick(now + 400)
    out = notifier.claim(k, host.cron.job("deliver"), "exec-r1", now + 401)
    check("R1 a notice drafted right after a full tick is claimed on the next throttled run", [e["id"] for e in out] == [live["id"]], None)

    # -- R1 clip: an expired packet loses its conversation text once, whichever way it expired --------------------
    clock[0] = now + 1000
    k.tick(clock[0])
    packet = k.build_packet("patrol", clock[0])
    leaky = {"kind": "lookback", "ref": "l1", "excerpt": "synthetic conversation text"}
    patch(k.store, packet["id"], reason="test", payload=lambda e: {"items": [*e["payload"]["items"], leaky]}, now=clock[0])
    patch(k.store, packet["id"], "expired", expect=("issued",), reason="test", now=clock[0] + 10)  # as a lease runs out
    k.tick(clock[0] + 30)  # throttled: the clip waits
    waiting = "excerpt" in json.dumps(k.store.get(packet["id"])["payload"]["items"])
    k.tick(clock[0] + 100)
    stored = k.store.get(packet["id"])["payload"]["items"]
    check("R1 an expired packet is clipped by the next full tick, never missed by a throttled one",
          waiting and "excerpt" not in json.dumps(stored) and any(i.get("ref") == "l1" for i in stored), stored)
    check("R1 packets.clip keeps refs and drops text for the jobs that carry it, and nothing for the others",
          packets.clip("patrol", {"items": [leaky]}) == {"items": [{"kind": "lookback", "ref": "l1"}]}
          and packets.clip("intake", {"items": [leaky]}) == {} and "synthetic notice text" not in json.dumps(packets.clip("recheck", {"items": [
              {"ref": "n1", "text": "synthetic notice text", "title": "t", "candidates": [{"ref": "n1", "text_hash": "h", "text": "x"}]}]})), None)

    # a clip step that fails must not be skipped for good, and another process's mark must not hide a packet
    def expired_with_text(at):
        made = k.build_packet("patrol", at)
        patch(k.store, made["id"], reason="test", payload=lambda e: {"items": [*e["payload"]["items"], leaky]}, now=at)
        patch(k.store, made["id"], "expired", expect=("issued",), reason="test", now=at)
        return made["id"]
    held = lambda pid: "excerpt" in json.dumps(k.store.get(pid)["payload"]["items"])
    clock[0] += 1000
    marked = k.store.meta("last_full_tick")
    pid = expired_with_text(clock[0])
    with mock.patch.object(packets, "clip_expired", side_effect=RuntimeError("synthetic failure")):
        failed = k.tick(clock[0] + 100)
    check("R1 a failed clip step leaves the packet and the full-tick mark where they were",
          "packet_clips" in failed.get("errors", {}) and held(pid) and k.store.meta("last_full_tick") == marked, failed.get("errors"))
    k.tick(clock[0] + 101)
    check("R1 the next tick clips what the failed one could not", not held(pid), None)
    clock[0] += 1000
    k.tick(clock[0])
    pid = expired_with_text(clock[0] - 30)
    k.store.set_meta("last_full_tick", clock[0])  # another process ticked after the packet expired
    k.tick(clock[0] + 70)
    check("R1 a packet that expired just before another process's mark is still clipped", not held(pid), None)

    # -- R2 the bounded reads answer as the unbounded ones did -------------------------------------------------
    clock[0] = now + 2000
    ages = {"ancient": 300, "old": 230, "recent": 10, "fresh": 1}
    rows = {}
    for name, days in ages.items():
        made = add(name, clock[0] - days * D)
        rows[name] = finish(made, "sent", clock[0] - days * D)
    rated = add("rated", clock[0] - 120 * D)
    finish(rated, "sent", clock[0] - 120 * D)
    p = k.store.get(rows["fresh"]["id"])["payload"]
    rule = candidates.topic_rule({"topic_pause_after": 2, "topic_pause_days": 14})

    def old_history(store, at):
        return [e for e in store.query("notice") if candidates.learns(e["payload"])
                and (e["state"] in (*notifier.SPENT, "closed_unknown") or e["payload"].get("feedback"))]
    new, old = candidates.history(k.store, clock[0]), old_history(k.store, clock[0])
    inside = [e for e in old if e["updated"] >= clock[0] - candidates.HISTORY]
    check("R2 history reads the notices of its window (217 days) and every one of them, newest first",
          [e["id"] for e in new] == [e["id"] for e in sorted(inside, key=lambda e: (-e["state_since"], e["id"]))]
          and {rows["recent"]["id"], rows["fresh"]["id"]} <= {e["id"] for e in new}
          and not {rows["old"]["id"], rows["ancient"]["id"]} & {e["id"] for e in new}, [e["id"] for e in new])
    for name in ("fresh", "recent", "old", "ancient"):
        probe = {**k.store.get(rows[name]["id"])["payload"], "priority": "ordinary"}
        a, b = candidates.cooling(new, probe, clock[0], rule=rule), candidates.cooling(old, probe, clock[0], rule=rule)
        check(f"R2 cooldown answer for a {name} topic is the one the full history gave (a rest only for the fresh one)",
              a == b and (a is not None) == (name == "fresh"), [a, b])
    # a 90-day pause that rests on a notice 99 days old (the later one was sent 85 days ago, the earlier 14 days before it)
    pause_rule = candidates.topic_rule({"topic_pause_after": 2, "topic_pause_days": 90})
    later_at = clock[0] - 85 * D
    sent = [finish(notifier.draft(k, text=f"Synthetic pause {n}", title="Pause", notice_key=f"src:speed-pause-{n}", evidence=["o1"],
                                  topic="speed-pause", model_text=True, now=at), "sent", at)
            for n, at in enumerate((later_at - 14 * D, later_at))]
    probe = {**k.store.get(sent[0]["id"])["payload"], "priority": "ordinary"}
    pause = candidates.cooling(candidates.history(k.store, clock[0]), probe, clock[0], rule=pause_rule)
    check("R2 a 90-day topic pause stays on at day 85 although it rests on a notice 99 days old",
          pause == ("cooldown_active", candidates.sent_at(k.store.get(sent[1]["id"])) + 90 * D), pause)
    rate = records.feedback(k, k.store.get(rated["id"]), "not_useful", now=clock[0])
    check("R2 a rating written today on a notice sent 120 days ago is still read",
          rated["id"] in {e["id"] for e in candidates.history(k.store, clock[0])}, None)

    # events/known: a supersede chain that starts before the 7-day window lends its aliases
    root = add("chain", clock[0] - 20 * D)
    finish(root, "sent", clock[0] - 20 * D)
    notifier.alias(k, root["id"], "src:speed-chain-alias", clock[0] - 19 * D)
    newer = notifier.supersede(k, root["id"], text="Synthetic development", evidence=["o2"], now=clock[0] - 2 * D)
    finish(newer, "sent", clock[0] - 2 * D)

    def old_events(store, at):
        history = store.query("notice")
        by_id = {e["id"]: e for e in history}
        current, aliases = {}, {}
        for e in history:
            top = e
            while top["payload"].get("supersedes") in by_id:
                top = by_id[top["payload"]["supersedes"]]
            aliases.setdefault(top["id"], set()).update(e["payload"].get("keys", ()))
            if e["state"] in notifier.LIVE and e["state_since"] >= at - 7 * D:
                if top["id"] not in current or e["payload"].get("generation", 0) > current[top["id"]]["payload"].get("generation", 0):
                    current[top["id"]] = e
        result = [{**e, "payload": {**e["payload"], "keys": sorted(aliases[key])}} for key, e in current.items()]
        return sorted(result, key=lambda e: (-e["state_since"], -e["payload"].get("generation", 0), e["id"]))
    seen = lambda found: [(e["id"], e["payload"]["keys"]) for e in found]
    check("R2 notified events, with the aliases of a chain that began before the window, are the full history's",
          seen(notifier.events(k.store, clock[0])) == seen(old_events(k.store, clock[0]))
          and any("src:speed-chain-alias" in keys_ for _, keys_ in seen(notifier.events(k.store, clock[0])))
          and notifier.known(k.store, "src:speed-chain-alias", clock[0])["id"] == notifier.known(
              k.store, "src:speed-chain-alias", clock[0], notifier.events(k.store, clock[0]))["id"], seen(notifier.events(k.store, clock[0])))

    # open model ask, the funnel window and the decisions of one notice
    ask = add("ask", clock[0] - 5 * D, kind="ask")
    finish(ask, "sent", clock[0] - 5 * D)
    check("R2 a question sent 5 days ago no longer blocks, as before", notifier.open_model_ask(k.store, clock[0]) is None, None)
    midnight = datetime.fromtimestamp(clock[0], UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start = (midnight - timedelta(days=funnel.REDO_DAYS - 1)).timestamp()
    check("R2 the funnel counts the last 4 days alike from bounded and unbounded rows",
          funnel.count(funnel.load(k.store, start), start, clock[0] + 1, clock[0]) == funnel.count(funnel.load(k.store), start, clock[0] + 1, clock[0]), None)
    candidates.record_decision(k.store, k.store.get(rows["fresh"]["id"]), stage="withdraw", reason="withdrawn", verdict="withdrawn", now=clock[0], tz=UTC)
    check("R2 decisions_of finds one notice's decisions among the others",
          [d["reason"] for d in candidates.decisions_of(k.store, rows["fresh"]["id"])] == ["withdrawn"]
          and candidates.decisions_of(k.store, rows["recent"]["id"]) == [], None)

    # -- R3 retention -----------------------------------------------------------------------------------------
    long_ago = clock[0] - 100 * D
    old_packet = k.build_packet("intake", long_ago)
    patch(k.store, old_packet["id"], "expired", expect=("issued",), reason="test", now=long_ago)
    live_packet = k.build_packet("patrol", clock[0])
    run = k.start_run("patrol", job_id="job-x", execution_id="e-old", now=long_ago)
    patch(k.store, run["id"], "ok", expect=("running",), reason="test", now=long_ago)
    running = k.start_run("patrol", job_id="job-x", execution_id="e-live", now=clock[0])
    withdrawn = add("withdrawn-old", long_ago)
    notifier.withdraw(k, withdrawn["id"], reason="test", now=long_ago, by_code=True)
    fresh_withdrawn = add("withdrawn-new", clock[0] - D)
    notifier.withdraw(k, fresh_withdrawn["id"], reason="test", now=clock[0] - D, by_code=True)
    sent_old = add("sent-old", long_ago)
    finish(sent_old, "sent", long_ago)
    goal = goals.create(k, by="user", title="Synthetic goal", criteria="done when done", session_id="s-r3", now=long_ago)
    commit = commitments.add(k, "sig-r3", what="Synthetic thing", due_at=clock[0] + 5 * D, now=long_ago)
    rec = k.store.create("tombstone", "tomb-r3", {"kind": "signal"}, now=long_ago)
    gone = candidates.record_decision(k.store, k.store.get(withdrawn["id"]), stage="withdraw", reason="withdrawn", verdict="withdrawn", now=long_ago - 91 * D, tz=UTC)
    k.store.set_meta(retention.META, {})  # these rows finished in the past: as on the first run after an upgrade
    clock[0] += 2 * H
    k.tick(clock[0])  # the decision expires
    clock[0] += 2 * H
    report = k.tick(clock[0])
    get = k.store.get
    blank = get(withdrawn["id"])
    check("R3 finished packets, runs and expired decisions are deleted; issued packets and running runs stay",
          get(old_packet["id"]) is None and get(run["id"]) is None and get(gone["id"]) is None
          and get(live_packet["id"]) and get(running["id"]) and report["retention"] > 0, report.get("retention"))
    check("R3 an old withdrawn notice keeps its row, state and decisions but not its words; a recent one and a sent one keep theirs",
          blank["state"] == "withdrawn" and blank["payload"]["text"] == "" and blank["payload"]["title"] == "" and blank["payload"]["retired"]
          and get(fresh_withdrawn["id"])["payload"]["text"] and get(sent_old["id"])["payload"]["text"], blank["payload"].get("text"))
    check("R3 goals, commitments and tombstones are never touched", get(f"goal:{goal['goal_id']}")["state"] == "active"
          and get(commit["id"])["state"] == "open" and get(rec["id"])["state"] == "forgotten", None)
    check("R3 why.trace and forget still work on what remains",
          why.trace(k.store, clock[0], entity_id=withdrawn["id"])["shell"]["id"] == withdrawn["id"]
          and why.trace(k.store, clock[0], entity_id=sent_old["id"])["shell"]["state"] == "sent"
          and records.forget(k, get(commit["id"]), now=clock[0])["result"] == "forgotten" and get(commit["id"])["payload"]["what"] == "", None)
    check("R3 a repeat inside the hour does nothing and the run is on record for Health",
          k.tick(clock[0] + 120)["retention"] == 0 and k.store.meta(retention.META)["at"] == clock[0]
          and inv.retention(k.store, clock[0])["level"] == "ok", k.store.meta(retention.META))
    k.store.set_meta("last_full_tick", clock[0] + 5 * D)
    check("R3 Health notes a retention step that has not run although ticks did", inv.retention(k.store, clock[0] + 5 * D)["level"] == "low", None)
    def refused(*args):
        try:
            k.store.purge(*args)
        except ValueError:
            return True
        return False
    check("R3 purge takes only end states: not a live one, not one with a way out",
          refused("packet", ("issued",), clock[0]) and refused("signal", ("parked",), clock[0]) and refused("notice", ("failed",), clock[0])
          and refused("run", ("running",), clock[0]) and refused("run", (), clock[0]) and not refused("run", ("ok",), 0), None)
    ancient = clock[0] - 400 * D
    for n in range(5):
        old = k.start_run("patrol", job_id="job-x", execution_id=f"e-chunk-{n}", now=ancient)
        patch(k.store, old["id"], "ok", expect=("running",), reason="test", now=ancient)
        text = add(f"chunk-{n}", ancient)
        notifier.withdraw(k, text["id"], reason="test", now=ancient, by_code=True)
    k.store.set_meta(retention.META, {})
    with mock.patch.object(retention, "CHUNK", 2):
        done = retention.run(k, clock[0])
    check("R3 the catch-up works through chunks and leaves nothing behind",
          done >= 10 and not [r for r in k.store.query("run", state="ok") if r["state_since"] == ancient]
          and all(e["payload"].get("retired") for e in k.store.query("notice", state="withdrawn", before=clock[0] - 90 * D)), done)
    k.store.create("run", "run:far", {"job": "patrol", "execution_id": "e-far"}, state="ok", now=clock[0] - 100 * D)
    funnel.rollup(k, clock[0])
    wide, narrow = funnel.report(k.store, clock[0], days=120), funnel.report(k.store, clock[0], days=30)
    daily_runs = sum(sum(v.get("runs", {}).values()) for v in wide["daily"].values())
    check("R4 a funnel over more than 90 days takes runs, packets and candidates from the daily rollup and says so",
          wide["from_daily"] == ["runs", "packets", "candidates"] and sum(wide["runs"].values()) == daily_runs > 0
          and "from_daily" not in narrow, [wide["runs"], wide["daily"].keys()])
    with k.store.reading():
        before = len(k.store.query("run"))
        k.store.create("run", "run:r4", {"job": "patrol"}, now=clock[0])
        after = len(k.store.query("run"))
    check("R4 reads over the shared connection see a write made between them, and the connection is gone after", after == before + 1
          and getattr(k.store._local, "shared", None) is None, [before, after])
    return k


def part_growth(base):
    """R1-R4 acceptance: at ~6 months of data (5k notices, 3k packets, 20k decisions, runs and candidates) a tick, a claim
    and a patrol observe stay inside a budget. Measured on a Raspberry Pi 5 before the change: tick 450 ms, claim 250 ms,
    observe of 10 items 1500 ms; after: about 150, 90 and 25 ms. The budgets leave about 2x for a busy machine; the best of
    three runs counts. Rows are bulk-created from a payload a writer made (this test only)."""
    import random
    day = datetime(2026, 11, 9, tzinfo=UTC).timestamp()
    clock = [day]
    host = FakeHost(lambda: clock[0])
    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    k = Kernel(make_home(base, {"ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None}), adapter=host, clock=lambda: clock[0])
    template = notifier.draft(k, text="Synthetic template notice.", title="Template", topic="news", model_text=True, evidence=["o1"], now=day)["payload"]
    rnd, n = random.Random(7), 5000
    with k.store.atomic():
        for i in range(n):
            at = day - rnd.random() * 180 * D
            k.store.create("notice", f"src:grow-{i}", {**template, "text": f"Synthetic notice {i}", "topic_key": f"news t{i % 40}", "sent_at": at,
                           "dispatched_at": at, "generated_at": at - 60}, state=rnd.choice(["sent"] * 5 + ["withdrawn"] * 2 + ["expired"] * 2 + ["superseded"]),
                           now=at, dedupe=False)
        for i in range(3 * n // 5):
            at = day - rnd.random() * 180 * D
            items = [{"kind": "observed", "ref": f"o{j}", "title": "x" * 80, "text": "y" * 200} for j in range(8)]
            k.store.create("packet", f"patrol:grow-{i}", {"job": "patrol", "issued_at": at, "items": items, "observed": items,
                           "context": {"a": "b" * 400}, "reads": {}, "handled": []}, state=rnd.choice(["expired", "submitted"]), now=at, dedupe=False)
        for i in range(4 * n):
            at = day - rnd.random() * 180 * D
            alive = at > day - 90 * D  # an older decision has expired by now: its row is stamped with the day it expired
            k.store.create("decision", f"dec:grow-{i}", {"stage": "claim", "subject": f"notice:grow-{rnd.randrange(n)}", "reason": "budget", "verdict": "held",
                           "category": "patrol", "score": 0.5, "components": None, "evidence_ages": [10], "until": None, "day": "2026-05-01", "at": at},
                           state="logged" if alive else "expired", now=at if alive else at + 90 * D, dedupe=False)
        for i in range(n // 2):
            at = day - rnd.random() * 180 * D
            k.store.create("run", f"run:grow-{i}", {"job": "patrol", "execution_id": f"e{i}"}, state="ok", now=at, dedupe=False)
    clock[0] = day + 10 * H
    warm = k.tick(clock[0])  # the first tick after an upgrade: retention clears what is already past its 90 days
    gone = k.store.meta("retention")
    packet = k.build_packet("patrol", clock[0] + 1)
    best = {}
    for round_ in range(3):
        clock[0] += 5 * 60
        for name, call in (("tick", lambda: k.tick(clock[0])),
                           ("claim", lambda: notifier.claim(k, host.cron.job("deliver"), f"exec-g{round_}", clock[0])),
                           ("observe", lambda: k.observe(packet["id"], "mail:work", [{"title": f"Item {round_}-{i}", "upstream_id": f"u{round_}-{i}"} for i in range(10)], now=clock[0]))):
            t = time.perf_counter()
            call()
            best[name] = min(best.get(name, 99), time.perf_counter() - t)
    print("growth timings (s):", {name: round(v, 3) for name, v in best.items()})
    check("R4 a tick over 5k notices, 3k packets and 20k decisions stays under 0.3 s", best["tick"] < 0.3, best)
    check("R4 a claim stays under 0.15 s", best["claim"] < 0.15, best)
    check("R4 observing 10 items stays under 0.5 s", best["observe"] < 0.5, best)
    check("R4 the first tick after an upgrade applied retention to the 90-day-old rows",
          gone["removed"].get("packet", 0) > 500 and gone["removed"].get("run", 0) > 500 and gone["blanked"] > 300
          and len(k.store.query("packet")) < 3000 * 0.6, gone)
    return k
