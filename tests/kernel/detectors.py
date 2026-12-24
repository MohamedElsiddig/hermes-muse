"""Kernel acceptance parts: detectors (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_detectors(base):
    """K13-T18: the present is the baseline, one voice per change, one evaluation, backoff, offers and push."""
    import time as _time
    from hermes_muse.health import invariants
    from hermes_muse.kernel import detectors
    from hermes_muse.kernel.store import keys
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()

    def world(name, **prefs):
        (base / name).mkdir()
        clock = [day + 10 * H]
        host = FakeHost(lambda: clock[0])
        home = make_home(base / name, {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, **prefs})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), clock, host

    def goal(k, clock, n, deadline=None, title=None):
        return goals.create(k, title=title or f"Synthetic goal {n}", criteria="done when checked", now=clock[0], by="user",
                            session_id=f"s{n}", extra={"deadline": deadline})["goal_id"]

    def det(k, name, slug):
        return k.store.query("detector", natural_key=keys.detector_key(name, f"goal:{slug}"))[0]

    def pending(k):
        return [f["summary"] for e in k.store.query("detector") for f in e["payload"].get("fires", ())]

    def own(k):
        return [e for e in k.store.query("notice") if e["natural_key"].startswith("detector:")]

    def tick(k):
        report = k.tick()
        assert "detectors" in report and "detectors" not in report.get("errors", {}), report
        return report["detectors"]

    def patrol(k):
        got = k.build_packet("patrol")
        return got, [i for i in got["items"] if i["kind"] == "detector"]

    def answer(k, pk, item, verdict="send", **extra):
        given = {"priority": "ordinary", "topic": "synthetic deadline", "type": "alert", "text": "The synthetic goal is due now."} if verdict == "send" else {}
        return k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": verdict, **given, **extra}])[0]

    # -- upgrade: 30 open goals, several overdue, past field changes --------------------------------
    k, clock, host = world("upgrade")
    slugs = [goal(k, clock, n, clock[0] - (n + 1) * D if n < 7 else clock[0] + (n + 1) * D) for n in range(30)]
    for slug in slugs[:5]:
        goals.update(k, slug, {"title": "Renamed " + slug, "waiting_user": True}, now=clock[0])
    first = tick(k)
    again = [tick(k) for _ in range(3)]
    clock[0] += 2 * D + H
    tick(k)
    check("K13-T18 upgrade: built-ins start at the present, 30 open goals raise nothing, now or days later",
          first == {"created": 60, "fired": 0} and all(r == {"created": 0, "fired": 0} for r in again)
          and pending(k) == [] and own(k) == [] and patrol(k)[1] == [], [first, again, pending(k)])
    events = sum(len(k.store.events(e["id"])) for e in k.store.query("detector"))
    tick(k)
    check("K13-T18 an unchanged detector writes only its daily heartbeat",
          sum(len(k.store.events(e["id"])) for e in k.store.query("detector")) == events, events)

    # -- a deadline is reached once, offered, sent through the gates ----------------------------------
    k, clock, host = world("deadline", goal_dormant_days=None)
    slug = goal(k, clock, 1, clock[0] + H)
    tick(k)
    clock[0] += 2 * H
    fired = tick(k)
    replay = [tick(k), tick(k)]
    pk, items = patrol(k)
    shown = seen(items)
    check("K13-T18 a reached deadline fires once and is one bounded patrol item with the existing schema",
          fired["fired"] == 1 and all(r["fired"] == 0 for r in replay) and len(items) == 1
          and items[0]["diff"]["deadline"].startswith("2026-11-05T11:00") and "patrol" in pk["schema"]
          and patrol(k)[0]["id"] == pk["id"], [fired, shown])
    bad = k.submit(pk["id"], [{"candidate_ref": items[0]["ref"], "verdict": "send", "text": "x"}])[0]
    sent = answer(k, pk, items[0])
    note = own(k)[0]
    check("K13-T18 send drafts an ordinary model notice keyed by the fire, and clears it",
          "error" in bad and sent["result"] == "drafted" and note["natural_key"] == f"{det(k, 'goal_deadline', slug)['id']}:{items[0]['ref'].split('/')[1]}"
          and note["payload"]["model_text"] and note["payload"]["goal_id"] == slug and note["payload"]["origin"]["packet_id"] == pk["id"]
          and pending(k) == [] and answer(k, pk, items[0])["result"] == "not_pending" and len(own(k)) == 1, [bad, sent, note["payload"]])

    # -- the user's own change, Muse's own telling, and an outside change ------------------------------
    k, clock, host = world("voices", goal_dormant_days=None)
    slug, other = goal(k, clock, 1), goal(k, clock, 2, clock[0] + H)
    tick(k)
    clock[0] += H / 2
    goals.update(k, slug, {"title": "Renamed in chat", "deadline": clock[0] - D}, now=clock[0])
    mine = tick(k)
    check("K13-T18 a change the user just made in chat, even a deadline in the past, raises nothing",
          mine["fired"] == 0 and pending(k) == [] and det(k, "goal_field", slug)["payload"]["snapshot"]["title"] == "Renamed in chat", pending(k))
    notifier.draft(k, text="Synthetic progress", goal_id=other, title="t", now=clock[0])
    clock[0] += H
    held = tick(k)
    waiting = det(k, "goal_deadline", other)
    clock[0] += 2 * D + H
    later = tick(k)
    check("K13-T18 a goal the user heard of lately waits, and fires after the cooldown",
          held["fired"] == 0 and waiting["payload"]["fires"] == [] and later["fired"] == 1, [held, later, pending(k)])

    def outside(k, slug, clock, **changes):
        from hermes_muse.content_io import Files, revision
        rel = f"workspace/goals/{slug}/GOAL.md"
        raw = Files(k.home).read(rel)
        record, body = goals.header(raw.decode()), raw.decode().partition("\n")[2]
        Files(k.home).replace(rel, goals.render({**record, **changes}, body), revision(raw))

    third = goal(k, clock, 3)
    tick(k)
    clock[0] += H
    outside(k, third, clock, title="Edited outside chat")
    one_fire = tick(k)
    fire = det(k, "goal_field", third)["payload"]["fires"]
    clock[0] += H
    outside(k, third, clock, title="Edited again")
    cooled = tick(k)
    clock[0] += 6 * H
    after = tick(k)
    check("K13-T18 an outside change fires with its diff; the next one waits out the 6h cooldown, not lost",
          one_fire["fired"] == 1 and fire[0]["diff"] == {"title": ["Synthetic goal 3", "Edited outside chat"]}
          and cooled["fired"] == 0 and after["fired"] == 1, [fire, cooled, after])

    # -- offers, the cap, due notices stay ------------------------------------------------------------
    k, clock, host = world("offers", goal_dormant_days=None)
    for n in range(3):
        goal(k, clock, n, clock[0] + H + n)
    tick(k)
    due = notifier.draft(k, text="An old synthetic notice", title="old", now=clock[0])
    clock[0] += D / 3 + H
    tick(k)
    pk, items = patrol(k)
    rounds = [items]
    for _ in range(5):
        clock[0] += 31 * 60
        tick(k)
        rounds.append(patrol(k)[1])
    offered = sorted(f["offers"] for e in k.store.query("detector") for f in e["payload"]["fires"])
    check("K13-T18 at most 2 fires per packet beside due notices; the least offered go first, and none is used up",
          [len(r) for r in rounds] == [2] * 6 and len({i["title"] for i in rounds[0] + rounds[1]}) == 3
          and offered == [4, 4, 4] and any(i["ref"] == due["id"] for i in pk["items"]), [offered, rounds[:2]])
    pk, items = patrol(k)
    refused = answer(k, pk, items[0], "skip", why="not worth it")
    skipped = answer(k, pk, items[0], "skip")
    clock[0] += 3 * D
    tick(k)
    reasons = [d["payload"]["reason"] for d in k.store.query("decision")]
    check("K13-T18 why is refused on a detector item; skip logs; a deadline fire unanswered for 3 days is logged when dropped",
          "detector item" in refused.get("error", "") and skipped["result"] == "skipped" and pending(k) == []
          and reasons.count("detector_skip") == 1 and reasons.count("detector_dropped") == 2, [refused, skipped, reasons])

    # -- closed, reopened, stopped ---------------------------------------------------------------------
    k, clock, host = world("reopen", goal_dormant_days=None)
    slug = goal(k, clock, 1, clock[0] + H)
    tick(k)
    goals.update(k, slug, {"status": "done", "evidence": "checked"}, now=clock[0])
    tick(k)
    closed = [det(k, name, slug)["state"] for name in detectors.GOAL_TYPES]
    clock[0] += 2 * H
    goals.update(k, slug, {"status": "active"}, now=clock[0])
    back = tick(k)
    check("K13-T18 a closed goal stops both; reopening re-arms them at the present",
          closed == ["stopped", "stopped"] and back["fired"] == 0 and pending(k) == []
          and [det(k, name, slug)["state"] for name in detectors.GOAL_TYPES] == ["active", "active"], [closed, back])

    # -- entity_field: whitelist, equals with a closing item, expiry ------------------------------------
    k, clock, host = world("manual", goal_dormant_days=None)
    slug = goal(k, clock, 1)
    given = dict(owner="user", scope=slug, cadence=H, stop_condition="target_closed", expires=clock[0] + D, destination="patrol", now=clock[0])
    spec = {"kind": "goal", "id": f"goal:{slug}", "field": "status", "op": "equals", "value": "done"}
    refused = []
    for wrong in ({**spec, "field": "revision"}, {**spec, "op": "eval"}, {**spec, "code": "1"}, {**spec, "kind": "signal"},
                  {**spec, "op": "threshold", "value": 1}):
        try:
            detectors.create(k, "entity_field", wrong, **given)
        except ValueError:
            refused.append(wrong)
    for wrong in ({"cadence": 5}, {"destination": "bot-chat"}, {"owner": ""}, {"expires": clock[0]}):
        try:
            detectors.create(k, "entity_field", spec, **{**given, **wrong})
        except ValueError:
            refused.append(wrong)
    d = detectors.create(k, "entity_field", spec, closing=True, **given)
    goals.update(k, slug, {"status": "done", "evidence": "checked"}, by="executor", now=clock[0])
    tick(k)
    quiet = k.store.get(d["id"])
    check("K13-T18 only whitelisted types, fields and ops; Muse's own change is not repeated",
          len(refused) == 9 and [f["key"] for f in quiet["payload"]["fires"]] == ["closing"], [len(refused), quiet["payload"]["fires"]])
    pk, items = patrol(k)
    answer(k, pk, items[0], "skip")
    tick(k)
    tick(k)
    ended = k.store.get(d["id"])
    other = detectors.create(k, "entity_field", {**spec, "id": f"goal:{goal(k, clock, 2)}"}, **given)
    clock[0] += 2 * D
    tick(k)
    check("K13-T18 a closing item is said once, then the detector stops; an expired one expires",
          ended["state"] == "stopped" and ended["payload"]["fires"] == [] and k.store.get(other["id"])["state"] == "expired", ended)

    # -- failure, backoff, health, recovery -----------------------------------------------------------
    k, clock, host = world("failing", goal_dormant_days=None)
    slug = goal(k, clock, 1, clock[0] + 10 * D)
    tick(k)
    mark = det(k, "goal_deadline", slug)["payload"]["watermark"]
    outside(k, slug, clock, deadline="soon")
    goals.sync(k, clock[0])
    delays, levels = [], []
    for _ in range(8):
        detectors.tick(k, clock[0])
        e = det(k, "goal_deadline", slug)
        delays.append(e["deadline"] - clock[0])
        levels.append(invariants.detectors(k.store, clock[0])["level"])
        detectors.tick(k, clock[0] + 60)  # inside the backoff: not evaluated again
        clock[0] = e["deadline"]
    broken = det(k, "goal_deadline", slug)
    clock[0] += 2 * D  # past goal_field's longer backoff too
    outside(k, slug, clock, deadline=clock[0] + 10 * D)
    goals.sync(k, clock[0])
    detectors.tick(k, clock[0])
    fine = det(k, "goal_deadline", slug)
    check("K13-T18 a failing detector backs off to its cap, shows in Health at low only, keeps its watermark and recovers",
          delays[0] < delays[1] < delays[2] and 6 * H <= delays[-1] <= 6.6 * H and broken["payload"]["consecutive_failures"] == 8
          and broken["payload"]["watermark"] == mark and levels[0] == "ok" and levels[-1] == "low" and own(k) == []
          and fine["payload"]["consecutive_failures"] == 0 and invariants.detectors(k.store, clock[0])["level"] == "ok",
          [delays, levels, broken["payload"]])

    # -- clocks ----------------------------------------------------------------------------------------
    k, clock, host = world("clock", goal_dormant_days=None)
    goal(k, clock, 1, clock[0] + H)
    tick(k)
    start, fired = clock[0], []
    for jump in (30 * D, -60 * D, 30 * D, 30 * D + H):
        clock[0] = start + jump
        fired.append(detectors.tick(k, clock[0])["fired"])
    check("K13-T18 clock jumps forward and back fire a deadline once and leave it checked",
          fired == [1, 0, 0, 0] and all(e["state"] == "active" for e in k.store.query("detector")), fired)

    # -- two concurrent ticks --------------------------------------------------------------------------
    k, clock, host = world("race", goal_dormant_days=None)
    for n in range(20):
        goal(k, clock, n, clock[0] + H)
    detectors.tick(k, clock[0])
    clock[0] += 2 * H
    reports = []
    threads = [threading.Thread(target=lambda: reports.append(detectors.tick(
        Kernel(k.home, adapter=host, clock=lambda: clock[0]), clock[0]))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    check("K13-T18 concurrent ticks evaluate once", sorted(r["fired"] for r in reports) == [0, 0, 0, 20]
          and len(pending(k)) == 20, reports)

    # -- push helper -------------------------------------------------------------------------------------
    k, clock, host = world("push")
    def event(n, **extra):
        return {"platform": "webhook", "route_hash": "r1", "message_id": f"m{n}", "title": f"Synthetic build {n} failed",
                "text": "token: abcd1234efgh", "url": "https://example.com/b", "at": clock[0], **extra}
    results = [detectors.push(k.store, "webhook:ci", event(1), clock[0]), detectors.push(k.store, "webhook:ci", event(1), clock[0])]
    for n in (2, 3, 3):
        results.append(detectors.push(k.store, "webhook:ci", event(n), clock[0] + n))
    d = k.store.query("detector")[0]
    clock[0] += 60
    before = len(k.store.events(d["id"]))
    detectors.tick(k, clock[0])
    polled = len(k.store.events(d["id"])) - before
    pk, items = patrol(k)
    check("K13-T18 push: deduped, two pending at most, redacted, no polling, offered as a detector item",
          results == ["recorded", "duplicate", "recorded", "full", "full"] and d["natural_key"].startswith("detector:push:")
          and [i["title"] for i in items] == ["Synthetic build 1 failed", "Synthetic build 2 failed"]
          and "abcd1234" not in seen(json.dumps(items)) and "next_check_at" not in d["payload"]
          and polled == 0, [results, items])
    out = answer(k, pk, items[1])
    detectors.stop(k.store, d["id"], now=clock[0])
    stopped = detectors.push(k.store, "webhook:ci", event(9), clock[0])
    late = detectors.push(k.store, "webhook:cd", event(1), clock[0])
    clock[0] += 31 * D
    detectors.tick(k, clock[0])
    expired = [e["state"] for e in k.store.query("detector") if e["id"] != d["id"]]
    armed = detectors.push(k.store, "webhook:cd", event(5), clock[0])
    check("K13-T18 push: its notice carries the source; a stopped one refuses; expiry, then a new event re-arms",
          out["result"] == "drafted" and own(k)[0]["payload"]["source_id"] == "webhook:ci" and stopped == "stopped" and late == "recorded"
          and expired == ["expired"] and armed == "recorded", [out, stopped, expired, armed])

    # -- review: default preferences -------------------------------------------------------------------
    def default(name, **prefs):
        k, clock, host = world(name)
        (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse " + json.dumps(prefs) + " -->\n", encoding="utf-8")
        return k, clock, host

    def run(k, clock, host, until, step=H, answering=True):
        """Ticks, patrol and delivery until `until`; returns when detector items were offered."""
        offered = []
        while clock[0] < until:
            clock[0] += step
            k.tick()
            pk, items = patrol(k)
            if items and answering:
                offered.append(clock[0])
                for i in items:
                    answer(k, pk, i, topic="goal deadline")
            for i in pk["items"]:
                if i["kind"] == "notice" and answering:
                    k.submit(pk["id"], [{"candidate_ref": i["ref"], "verdict": "send"}])
            if not items:
                k.submit(pk["id"], [])
            deliver_all(k, host)
        return offered

    def told_of(k):
        return [e["state"] for e in own(k)]

    k, clock, host = default("fade")
    due_at = clock[0] + 7 * D
    slug = goal(k, clock, 1, due_at)
    tick(k)
    run(k, clock, host, due_at + 2 * D - H)
    asked = [e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.FADE_TOPIC]
    check("K13-T18 default preferences: a passed deadline is told before the dormant question, and the goal lives",
          told_of(k) == ["sent"] and not asked and k.store.get("goal:" + slug)["state"] == "active", [told_of(k), len(asked)])
    run(k, clock, host, due_at + 3 * D)
    check("K13-T18 the dormant question starts 2 days after the deadline",
          [e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.FADE_TOPIC] != [], None)

    k, clock, host = default("moved", goal_dormant_days=None)
    slug = goal(k, clock, 1, clock[0] + H)
    tick(k)
    clock[0] += 2 * H
    tick(k)
    pk, items = patrol(k)
    goals.update(k, slug, {"deadline": clock[0] + 30 * D}, now=clock[0])
    late = answer(k, pk, items[0])
    clock[0] += 31 * 60
    check("K13-T18 a moved deadline drops the old fire: at submit while its packet is out, and before the next offer",
          late["result"] == "not_pending" and own(k) == [] and patrol(k)[1] == [], [late, pending(k)])
    goals.update(k, slug, {"deadline": clock[0] + H}, now=clock[0])
    clock[0] += 2 * H
    tick(k)
    goals.update(k, slug, {"deadline": clock[0] + 30 * D}, now=clock[0])
    unticked = patrol(k)[1]
    tick(k)
    check("K13-T18 even before a tick the old fire is not offered, and the tick removes it",
          unticked == [] and pending(k) == [], [unticked, pending(k)])

    k, clock, host = default("retract", goal_dormant_days=None)
    moved, done = goal(k, clock, 1, clock[0] + H), goal(k, clock, 2, clock[0] + H)
    tick(k)
    clock[0] += 2 * H
    tick(k)
    pk, items = patrol(k)
    for i in items:
        answer(k, pk, i)
    goals.update(k, moved, {"deadline": clock[0] + 30 * D}, now=clock[0])
    goals.update(k, done, {"status": "done", "evidence": "checked"}, now=clock[0])
    tick(k)
    check("K13-T18 a queued deadline notice is withdrawn when the deadline moves or the goal closes",
          [e["state"] for e in own(k)] == ["withdrawn", "withdrawn"], [e["state"] for e in own(k)])

    k, clock, host = default("fresh", goal_dormant_days=None)
    goal(k, clock, 1, clock[0] + 5 * 60)
    clock[0] += 20 * 60
    check("K13-T18 on a new profile a deadline passed just before the first tick fires", tick(k)["fired"] == 1, pending(k))

    k, clock, host = default("offline")
    for n in range(10):
        goal(k, clock, n, clock[0] + D + n * H)
    tick(k)
    back = clock[0] + 7 * D
    clock[0] = back
    run(k, clock, host, back + 5 * D, step=30 * 60)
    check("K13-T18 ten deadlines passed during a week offline are all told, at the default pacing",
          told_of(k) == ["sent"] * 10 and len({e["payload"]["topic_key"] for e in own(k)}) == 10
          and {e["payload"]["topic"] for e in own(k)} == {"goal deadline"}, told_of(k))

    k, clock, host = default("early", goal_dormant_days=None)
    tick(k)
    slug = goal(k, clock, 1, clock[0] + 5 * 60)
    past = goal(k, clock, 2, clock[0] - H)
    clock[0] += 20 * 60
    check("K13-T18 a new goal whose deadline passed before its first check fires; one written already past does not",
          tick(k)["fired"] == 1 and det(k, "goal_deadline", slug)["payload"]["fires"] != [], pending(k))

    k, clock, host = default("brief", brief=True)
    slug, held = goal(k, clock, 1, clock[0] + H), goal(k, clock, 2, clock[0] + H)
    goals.update(k, held, {"waiting_user": True}, now=clock[0])
    tick(k)
    due_at = clock[0] + H
    run(k, clock, host, due_at + D + 6 * H)
    briefs = [e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC]
    check("K13-T18 a due or waiting goal shown in a sent brief gets no second notice",
          own(k) == [] and pending(k) == [] and any(e["state"] == "sent" for e in briefs), [told_of(k), len(briefs)])

    k, clock, host = default("nobrief", brief=True, blocked_topics=[notifier.BRIEF_TOPIC])
    slug = goal(k, clock, 1, clock[0] + H)
    tick(k)
    due_at = clock[0] + H
    early = run(k, clock, host, due_at + D - H)
    later = run(k, clock, host, due_at + D + 2 * H)
    check("K13-T18 with the brief on but none sent, the detector speaks after a day",
          early == [] and len(later) == 1 and told_of(k) == ["sent"], [early, later, told_of(k)])

    # -- clocks, DST, a reopened goal, Health -----------------------------------------------------------
    from zoneinfo import ZoneInfo
    k, clock, host = world("dst", goal_dormant_days=None)
    zone = ZoneInfo("Europe/Berlin")
    host.now = lambda: datetime.fromtimestamp(clock[0], zone)
    clock[0] = datetime(2026, 10, 24, 12, tzinfo=zone).timestamp()
    due_at = datetime(2026, 10, 25, 2, 30, fold=1, tzinfo=zone).timestamp()  # the repeated hour
    slug = goal(k, clock, 1, due_at)
    tick(k)
    clock[0] = due_at - H  # the first 02:30
    early = tick(k)["fired"]
    clock[0] = due_at
    fired = tick(k)["fired"]
    check("K13-T18 DST: a deadline in the repeated hour fires once, at its own instant, with its offset shown",
          early == 0 and fired == 1 and patrol(k)[1][0]["diff"]["deadline"] == "2026-10-25T02:30+01:00", [early, fired])
    clock[0] -= 2 * D
    detectors.tick(k, clock[0])
    back = [pending(k), det(k, "goal_deadline", slug)["state"], invariants.detectors(k.store, clock[0])["level"]]
    clock[0] += 10 * D
    stale_level = invariants.detectors(k.store, clock[0])["level"]
    detectors.tick(k, clock[0])
    check("K13-T18 clock back keeps the fire; forward past 3 days drops it once, logged; Health is low until a tick",
          len(back[0]) == 1 and back[1:] == ["active", "ok"] and stale_level == "low" and pending(k) == []
          and invariants.detectors(k.store, clock[0])["level"] == "ok"
          and [d["payload"]["reason"] for d in k.store.query("decision")].count("detector_dropped") == 1,
          [back, stale_level, pending(k)])
    goals.update(k, slug, {"status": "done", "evidence": "checked"}, now=clock[0])
    tick(k)
    clock[0] += H
    goals.update(k, slug, {"status": "active"}, now=clock[0])
    silent = tick(k)["fired"]
    goals.update(k, slug, {"deadline": clock[0] + H}, now=clock[0])
    tick(k)
    clock[0] += 7 * H
    check("K13-T18 a reopened done goal is silent about its old deadline and speaks for a new one",
          silent == 0 and tick(k)["fired"] == 1, [silent, pending(k)])

    # -- cost ----------------------------------------------------------------------------------------------
    k, clock, host = world("cost", goal_dormant_days=None)
    for n in range(200):
        goal(k, clock, n, clock[0] + 30 * D)
    for n in range(1000):
        k.store.create("finding", f"synthetic:{n}", {"reason": "x" * 200}, now=clock[0])
    times = []
    for _ in range(4):
        start = _time.perf_counter()
        detectors.tick(k, clock[0])
        times.append(round(_time.perf_counter() - start, 3))
    print(f"INFO K13-T18 detectors step, 200 goals + 1000 other rows: create {times[0]}s, idle {times[1:]}s")
    check("K13-T18 an idle step over 400 detectors stays under 1s", min(times[1:]) < 1, times)
    return k, clock, host


def part_ingest(base):
    """K13-T24: a webhook delivery is skipped only once it is recorded; every other message is Hermes's."""
    import asyncio
    import logging
    import sqlite3
    import time as _time
    from types import SimpleNamespace as NS
    from hermes_muse.hooks import Hooks
    from hermes_muse.health import invariants
    from hermes_muse.kernel import detectors, records
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()

    def world(name, patrolled=True, **prefs):
        (base / name).mkdir()
        clock = [day + 10 * H]
        host = FakeHost(lambda: clock[0])
        k = Kernel(make_home(base / name, {"urgent_per_day": 50, **prefs}), adapter=host, clock=lambda: clock[0])
        if patrolled:
            k.build_packet("patrol")
        return k, clock, Hooks(k, clock=lambda: clock[0])

    routes = {"ci-route": {}, "skill-route": {"skills": ["synthetic-skill"]}}
    gateway = NS(_adapter_for_source=lambda source: NS(_routes=routes))

    def send(hooks, e, through=gateway):
        return asyncio.run(hooks.pre_dispatch(event=e, gateway=through))

    def event(n=1, platform="webhook", chat_type="webhook", text=None, relay=False, route="ci-route", **extra):
        source = NS(platform=NS(value=platform), chat_type=chat_type, chat_id=f"webhook:v2:secretchat{n}",
                    user_id=f"webhook:{route}", user_name=route, delivered_via_upstream_relay=relay)
        fields = {"source": source, "text": text or f"Synthetic build {n} failed\ntoken: abcd1234efgh", "message_id": f"d{n}",
                  "internal": False, "media_urls": [], **extra}
        return NS(**fields)

    def rows(k):
        return k.store.query("detector")

    def dump(k):
        with sqlite3.connect(k.home / "muse" / "state-v2.db") as db:
            return json.dumps([db.execute(f"SELECT * FROM {t}").fetchall() for t in ("entity", "event", "meta")])

    skip = {"action": "skip", "reason": "muse_ingest"}
    k, clock, hooks = world("off")
    check("K13-T24 ingest is off by default: the event is left to Hermes and nothing is written",
          send(hooks, event()) is None and rows(k) == [], rows(k))

    k, clock, hooks = world("on", ingest=True)
    seen_log = []
    handler = logging.Handler()
    handler.emit = lambda r: seen_log.append(r.getMessage())
    logging.getLogger("hermes_muse").addHandler(handler)
    logging.getLogger("hermes_muse").setLevel(logging.INFO)
    first, replay = send(hooks, event()), send(hooks, event())
    logging.getLogger("hermes_muse").removeHandler(handler)
    pk = k.build_packet("patrol") if not k.store.query("packet", state="issued") else None
    clock[0] += 31 * 60
    pk = k.build_packet("patrol")
    items = [i for i in pk["items"] if i["kind"] == "detector"]
    check("K13-T24 a webhook delivery is recorded once and skipped, its replay too",
          first == skip and replay == skip and len(rows(k)) == 1 and len(rows(k)[0]["payload"]["fires"]) == 1, [first, replay])
    check("K13-T24 patrol sees it as untrusted pushed text, redacted; no chat id is stored and logs hold no text",
          len(items) == 1 and items[0]["untrusted"] is True and items[0]["source_id"].startswith("webhook:")
          and "ci-route" in items[0]["title"] and "Synthetic build 1 failed" in items[0]["summary"]
          and "abcd1234" not in dump(k) and "secretchat" not in dump(k) and "Synthetic build" not in "".join(seen_log),
          [items, seen_log])
    long = send(hooks, event(2, text="word " * 2000))
    check("K13-T24 pushed text is at most 2000 characters",
          long == skip and max(len(f["summary"]) for f in rows(k)[0]["payload"]["fires"]) <= 2000, long)
    check("K13-T24 a third pending event of one route is full: left to Hermes", send(hooks, event(3)) is None, None)

    k, clock, hooks = world("others", ingest=True)
    foreign = [event(platform="telegram", chat_type="dm"), event(platform="telegram", chat_type="group"),
               event(platform="telegram", chat_type="dm", relay=True), event(platform="relay", chat_type="dm", relay=True),
               event(platform="relay", relay=False), event(platform="local", chat_type="dm"), event(internal=True),
               event(media_urls=["/tmp/synthetic.png"]), event(text="   "), NS(source=None), None,
               event(relay=True), event(platform="relay", relay=True), event(route="skill-route"), event(route="unknown-route")]
    check("K13-T24 chats, groups, other platforms, internal, media, empty and malformed messages pass untouched",
          [send(hooks, e) for e in foreign] == [None] * len(foreign) and rows(k) == [], rows(k))
    check("K13-T24 without the gateway's route table the route cannot be checked for skills: left to Hermes",
          send(hooks, event(), through=None) is None and rows(k) == [], rows(k))

    for name, kwargs in (("proactive", {"ingest": True, "proactive": False}), ("invalid", {"ingest": "yes"}),
                         ("nopatrol", {"ingest": True, "patrolled": False})):
        k, clock, hooks = world(name, **kwargs)
        check(f"K13-T24 {name}: the event is left to Hermes and nothing is written",
              send(hooks, event()) is None and rows(k) == [], rows(k))
    k, clock, hooks = world("stale", ingest=True)
    clock[0] += 4 * H
    check("K13-T24 with no patrol for 3 hours nobody would read it: left to Hermes",
          send(hooks, event()) is None and rows(k) == [], rows(k))

    k, clock, hooks = world("stopped", ingest=True)
    send(hooks, event())
    detectors.stop(k.store, rows(k)[0]["id"], now=clock[0])
    check("K13-T24 a stopped route's events are Hermes's", send(hooks, event(2)) is None, rows(k))

    k, clock, hooks = world("busy", ingest=True)
    started = _time.monotonic()
    ok = send(hooks, event())
    free = _time.monotonic() - started
    writer = sqlite3.connect(k.home / "muse" / "state-v2.db", isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    started = _time.monotonic()
    held = send(hooks, event(2))
    waited = _time.monotonic() - started
    writer.execute("ROLLBACK")
    writer.close()
    print(f"INFO K13-T24 hook: {free * 1000:.0f}ms free, {waited * 1000:.0f}ms with another writer")
    check("K13-T24 with another writer holding the Store the hook gives up fast and leaves the event to Hermes",
          ok == skip and held is None and waited < 1 and len(rows(k)[0]["payload"]["fires"]) == 1, [ok, held, waited])
    async def beat():
        ticks = [0]

        async def tick():
            while True:
                await asyncio.sleep(0.01)
                ticks[0] += 1

        other = asyncio.create_task(tick())
        out = await hooks.pre_dispatch(event=event(2), gateway=gateway)
        other.cancel()
        return out, ticks[0]

    writer = sqlite3.connect(k.home / "muse" / "state-v2.db", isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    held, ticks = asyncio.run(beat())
    writer.execute("ROLLBACK")
    writer.close()
    check("K13-T24 a busy Store never stalls the gateway loop", held is None and ticks >= 5, [held, ticks])
    real = detectors.push
    detectors.push = lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O error"))
    try:
        failed = send(hooks, event(3))
    finally:
        detectors.push = real
    check("K13-T24 a failed write never raises and leaves the event to Hermes", failed is None, failed)

    k, clock, hooks = world("forget", ingest=True)
    send(hooks, event(1))
    clock[0] += 31 * 60
    pk = k.build_packet("patrol")
    item = next(i for i in pk["items"] if i["kind"] == "detector")
    k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "topic": "ci",
                         "type": "alert", "text": "Synthetic build 1 failed"}])
    send(hooks, event(2))
    clock[0] += 31 * 60
    k.build_packet("patrol")
    out = records.forget(k, rows(k)[0], now=clock[0])
    note = next(e for e in k.store.query("notice") if e["natural_key"].startswith("detector:"))
    check("K13-T24 forgetting a detector clears its pushed text from fires, packets and the unsent notice",
          out["result"] == "forgotten" and rows(k)[0]["payload"]["fires"] == [] and "Synthetic build" not in dump(k)
          and note["payload"]["message"] == ""
          and note["state"] == "withdrawn" and note["payload"]["text"] == "", [out, note["state"], [x[-700:] for x in dump(k).split("Synthetic build")[:-1]]])
    check("K13-T24 the forgotten delivery, retried, is not recorded again",
          send(hooks, event(2)) == skip and rows(k)[0]["payload"]["fires"] == [], rows(k))
    k, clock, hooks = world("replay", ingest=True)
    send(hooks, event(1))
    gates = []
    for prefs in ({"ingest": False}, {"ingest": True, "proactive": False}, {"ingest": "yes"}, {"ingest": True}):
        k.home.joinpath("muse/PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse " + json.dumps(prefs) + " -->\n")
        clock[0] += 4 * H  # and the patrol is stale
        gates.append([send(hooks, event(1)), send(hooks, event(2))])
    check("K13-T24 a delivery already recorded is skipped whatever the preference and patrol say now",
          gates == [[skip, None]] * 4, gates)

    def dropped(k):
        return [n for n in k.store.query("notice") if n["payload"].get("topic") == "muse-ingest"]

    k, clock, hooks = world("unread", ingest=True)
    send(hooks, event(1, text="Synthetic build 1 failed\nsecond line stays out, token: abcd1234efgh"))
    clock[0] += 3 * D + 60
    k.build_packet("patrol")
    send(hooks, event(2))  # a new event arrives before the tick: the expired one is not swallowed
    k.tick()
    note = dropped(k)
    check("K13-T24 an unanswered event ends in one code notice with its title only",
          len(note) == 1 and note[0]["payload"]["text"].startswith("1 webhook event from ci-route was not reviewed")
          and "Synthetic build 1 failed" in note[0]["payload"]["text"] and "second line" not in note[0]["payload"]["text"]
          and note[0]["state"] != "withdrawn" and len(rows(k)[0]["payload"]["fires"]) == 1,
          [n["payload"] for n in note])
    k.tick()
    health = invariants.push_dropped(k.store, clock[0])
    check("K13-T24 told once, and Health counts the dropped events",
          len(dropped(k)) == 1 and health["level"] == "low" and health["value"] == 1, [dropped(k), health])
    records.forget(k, rows(k)[0], now=clock[0])
    check("K13-T24 forgetting the route clears the titles in that notice too", "Synthetic build" not in dump(k), None)

    for name, off in (("turnedoff", {"proactive": False}), ("shadowed", {"shadow": True})):
        k, clock, hooks = world(name, ingest=True)
        send(hooks, event(1))
        clock[0] += 31 * 60
        pk = k.build_packet("patrol")
        item = next(i for i in pk["items"] if i["kind"] == "detector")
        k.home.joinpath("muse/PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps({"ingest": True, **off}) + " -->\n")
        k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "topic": "ci",
                             "type": "alert", "text": "Synthetic build 1 failed"}])
        k.tick()
        note = dropped(k)
        check(f"K13-T24 {name} after recording: the event is told by code, not lost",
              len(note) == 1 and note[0]["state"] != "withdrawn" and rows(k)[0]["payload"]["fires"] == [], note)
        check(f"K13-T24 {name}: a new event is left to Hermes", send(hooks, event(2)) is None, rows(k))

    k, clock, hooks = world("unreadable", ingest=True)
    send(hooks, event(1))
    k.home.joinpath("muse/PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"ingest": "yes"} -->\n')
    clock[0] += 3 * D + 60
    k.tick()
    check("K13-T24 while no notice can be drafted nothing is dropped",
          len(rows(k)[0]["payload"]["fires"]) == 1 and dropped(k) == [], rows(k))

    seen = []
    for kwargs in ({}, {"wait": 1}, {"wait": 1, "durable": False}):
        with mock.patch.dict(os.environ, {"HERMES_MUSE_TEST_FAST_DB": "0"}), k.store.atomic(**kwargs) as store:  # this check is about production durability
            seen.append(store._db.execute("PRAGMA synchronous").fetchone()[0])
    check("K13-T24 only writes marked not durable skip the fsync", seen == [2, 2, 1], seen)
    return k
