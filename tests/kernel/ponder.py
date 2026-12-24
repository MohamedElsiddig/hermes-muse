"""Kernel acceptance parts: ponder (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_ponder(base):
    """Ponder packets come only from Muse state: open goals, live notices and recent signals, patrol result schema."""
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    empty_packet = k.build_packet("ponder", T0)
    check("P1 ponder: no open goals means no packet (id None)", empty_packet["id"] is None, empty_packet)
    a = goals.create(k, title="Learn Rust", criteria="Ship a CLI", session_id="chat", by="user", now=T0)["goal_id"]
    b = goals.create(k, title="Plan trip", criteria="Pick dates", session_id="chat", by="user", now=T0)["goal_id"]
    c = goals.create(k, title="Old goal", criteria="Done", session_id="chat", by="user", now=T0)["goal_id"]
    goals.update(k, c, {"status": "cancelled"}, by="user", now=T0)
    k.store.set_meta("intake_since", T0 - 4 * D)
    host.add("chat", "user", "Ancient message", T0 - 3 * D)
    intake.capture(k, T0)  # created 3d ago, state_since T0: must not look recent
    host.add("chat", "user", "I started the Rust book", T0 - 100)
    host.add("chat", "user", "Fresh follow-up", T0 - 50)
    intake.capture(k, T0)
    packet = seen(k.build_packet("ponder", T0))
    entity = k.store.get(packet["id"]) if packet["id"] else None
    ctx = packet.get("context") or {}
    check("P2 ponder packet: open goals only as observed items, bounded state-only context, patrol schema, 1h lease",
          bool(packet["id"]) and packet["type"] == "ponder" and set(packet["schema"]) == {"patrol"}
          and packet["schema"]["patrol"] == packets.SCHEMAS["patrol"]
          and packet["items"] and len(packet["items"]) <= 4
          and {i["ref"] for i in packet["items"]} == {a, b}
          and all(i["kind"] == "observed" and i["upstream_id"] == f"goal:{i['ref']}" for i in packet["items"])
          and c not in {i["ref"] for i in packet["items"]}
          and {"goals", "notices", "signals", "send_limit", "blocked_topics"} <= set(ctx)
          and not ({"sources_due", "sources_registered", "rules", "recent_user_messages", "memory_changes"} & set(ctx))
          and any("Rust book" in s["excerpt"] for s in ctx["signals"])
          and len(json.dumps(packet, ensure_ascii=False)) < 16000
          and entity["deadline"] == T0 + H,
          {"keys": sorted(ctx), "items": len(packet["items"]), "deadline": entity and entity["deadline"]})
    excerpts = [s["excerpt"] for s in ctx.get("signals", [])]
    check("P6 ponder signals: old message captured recently is excluded; newest-created first",
          len(excerpts) == 2 and "Rust book" not in excerpts[0] and "Fresh follow-up" in excerpts[0]
          and "Rust book" in excerpts[1] and not any("Ancient" in x for x in excerpts), excerpts)
    try:
        k.observe(packet["id"], "mail:work", [{"title": "x"}], now=T0)
        refused = False
    except ValueError:
        refused = True
    out = k.submit(packet["id"], [
        {"candidate_ref": a, "verdict": "send", "text": "How is the Rust CLI going?", "priority": "ordinary", "topic": "goals"},
        {"candidate_ref": b, "verdict": "skip"},
    ], now=T0)
    sent = next(r for r in out if r["ref"] == a)
    skipped = next(r for r in out if r["ref"] == b)
    notice = k.store.get(sent["notice"]) if sent.get("notice") else None
    check("P3 ponder submit: send drafts a strong goal-keyed notice inside awake hours; skip is silent; no sources; observe refused",
          refused and sent.get("result") in ("drafted", "existing") and not sent.get("error")
          and notice and notice["natural_key"] == f"src:goal:{a}" and notice["state"] in ("drafted", "scheduled")
          and skipped == {"ref": b, "result": "skipped"}
          and not k.store.query("source"), {"sent": sent, "skipped": skipped, "refused": refused})
    later = k.build_packet("ponder", T0 + 6 * H)
    again = k.submit(later["id"], [{"candidate_ref": a, "verdict": "send", "text": "Ping again", "priority": "ordinary", "topic": "goals"}],
                     now=T0 + 6 * H)[0]
    check("P4 ponder dedupe: same goal in a later period returns the existing notice",
          later["id"] != packet["id"] and again.get("result") == "existing"
          and len(k.store.query("notice", natural_key=f"src:goal:{a}")) == 1,
          {"result": again, "notices": len(k.store.query("notice", natural_key=f"src:goal:{a}"))})
    third = k.build_packet("ponder", T0 + 18 * H)
    refs = [e["ref"] for e in third["context"]["notices"]]
    ok = k.submit(third["id"], [{"candidate_ref": a, "verdict": "skip", "about": notice["id"]}], now=T0 + 18 * H)[0]
    bad = k.submit(third["id"], [{"candidate_ref": a, "verdict": "skip", "about": "nope"}], now=T0 + 18 * H)[0]
    check("P5 ponder about: a context.notices ref is accepted; an unknown about is refused",
          notice["id"] in refs and ok.get("result") == "skipped" and ok.get("about") == notice["id"]
          and "context.notified or context.notices" in bad.get("error", ""), {"ok": ok, "bad": bad, "refs": refs})
    return k


def part_ponder_times(base):
    """F6: per-profile daily randomised ponder schedules via the kernel tick step."""
    import secrets
    from hermes_muse import install

    def seed(host, overrides=None):
        exprs = {**ponder.DEFAULTS, **(overrides or {})}
        host.cron_jobs.update({
            key: {"id": f"job-{key}", "enabled": True, "deliver": "bot-chat", "failure_deliver": "local",
                  "prompt": "Ponder.", "schedule": {"kind": "cron", "expr": expr}}
            for key, expr in exprs.items()})

    def expr_offset(expr, start):
        minute, hour, dom, month, dow = expr.split()
        assert dom == month == dow == "*" and 0 <= int(minute) <= 59 and 0 <= int(hour) <= 23, expr
        return (int(hour) * 60 + int(minute) - start * 60) % 1440

    def valid_pair(pair, start=9, length=780):
        offsets = [expr_offset(pair[key], start) for key in ponder.PONDER_KEYS]
        return all(0 <= o < length for o in offsets) and offsets[1] - offsets[0] >= ponder.MIN_GAP, offsets

    check("F6 defaults: ponder DEFAULTS equal install.JOBS schedules, unchanged",
          {k: install.JOBS[k][1] for k in ponder.PONDER_KEYS} == ponder.DEFAULTS
          and ponder.PONDER_KEYS == ("ponder-1", "ponder-2")
          and ponder.DEFAULTS == {"ponder-1": "17 9 * * *", "ponder-2": "42 15 * * *"}, ponder.DEFAULTS)

    # pick: format, window (circular and full), separation, deterministic and sampled rng, invalid prefs.
    prefs = {"start_hour": 9, "end_hour": 22}
    det = True
    details = []
    for p, const in ((prefs, 0), (prefs, -1), ({"start_hour": 22, "end_hour": 6}, 0),
                     ({"start_hour": 22, "end_hour": 6}, -1), ({"start_hour": 0, "end_hour": 24}, 0),
                     ({"start_hour": 0, "end_hour": 24}, -1)):
        rng = (lambda n: 0) if const == 0 else (lambda n: n - 1)
        pair = ponder.pick(p, rng=rng)
        start, length = p["start_hour"], ((p["end_hour"] - p["start_hour"]) * 60 if p["end_hour"] > p["start_hour"]
                                          else (24 - p["start_hour"] + p["end_hour"]) * 60)
        good, offsets = valid_pair(pair, start, length)
        det = det and good
        details.append({"pair": pair, "offsets": offsets})
    check("F6 pick: deterministic rng gives two valid cron exprs in the waking window >=180 min apart",
          det and ponder.pick(prefs, rng=lambda n: 0) == {"ponder-1": "0 9 * * *", "ponder-2": "0 12 * * *"}
          and ponder.pick({"start_hour": 22, "end_hour": 6}, rng=lambda n: 0)
          == {"ponder-1": "0 22 * * *", "ponder-2": "0 1 * * *"}
          and ponder.pick({"start_hour": 0, "end_hour": 24}, rng=lambda n: 0)
          == {"ponder-1": "0 0 * * *", "ponder-2": "0 3 * * *"}, details)
    sampled = True
    for p, start, length in ((prefs, 9, 780), ({"start_hour": 22, "end_hour": 6}, 22, 480)):
        for _ in range(200):
            good, _ = valid_pair(ponder.pick(p), start, length)
            sampled = sampled and good
    check("F6 pick: sampled default rng stays inside the window and keeps the gap (200 runs each)", sampled)
    short = [{"start_hour": 9, "end_hour": 13}, {"start_hour": 9, "end_hour": 14}, {"start_hour": 9, "end_hour": 9},
             None, {}, {"start_hour": 9}, {"start_hour": True, "end_hour": 22}, {"start_hour": "9", "end_hour": 22},
             {"start_hour": 24, "end_hour": 22}, {"start_hour": 9, "end_hour": 25}, {"start_hour": -1, "end_hour": 22}]
    check("F6 pick: short windows (<360 min, start==end) and invalid prefs return None",
          all(ponder.pick(p) is None for p in short), [str(p) for p in short])

    # Fresh profile: first tick reschedules both owned jobs once; same-day later tick is a no-op.
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    seed(host)
    home = make_home(base / "fresh")
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    holder = {"rng": lambda n: 0, "calls": []}
    original_pick = ponder.pick

    def patched_pick(p, rng=secrets.randbelow):
        def recorded(n):
            holder["calls"].append(n)
            return holder["rng"](n)
        return original_pick(p, rng=recorded)

    ponder.pick = patched_pick
    try:
        report = k.tick(T0)
        meta = k.store.meta(ponder.META, {})
        pair = {key: meta[key]["expr"] for key in ponder.PONDER_KEYS}
        day = "2026-10-29"
        good, offsets = valid_pair(pair)
        check("F6 first tick: both jobs rescheduled to one valid pair; meta applied with day and from defaults",
              "errors" not in report and report.get("ponder_times") == {"applied": 2}
              and len(host.schedule_calls) == 2
              and sorted(host.schedule_calls) == [("job-ponder-1", pair["ponder-1"]), ("job-ponder-2", pair["ponder-2"])]
              and all(host.cron_jobs[key]["schedule"]["expr"] == pair[key] and meta[key]["status"] == "applied"
                      and meta[key]["day"] == day and meta[key]["from"] == ponder.DEFAULTS[key] for key in ponder.PONDER_KEYS)
              and good and bool(holder["calls"]),
              {"meta": meta, "calls": host.schedule_calls, "offsets": offsets})
        snapshot = json.dumps(meta, sort_keys=True)
        clock[0] = T0 + 4 * H
        holder["calls"].clear()
        again = k.tick()
        check("F6 same-day tick: no schedule calls, no pick, meta unchanged",
              "errors" not in again and len(host.schedule_calls) == 2 and not holder["calls"]
              and json.dumps(k.store.meta(ponder.META), sort_keys=True) == snapshot,
              {"calls": host.schedule_calls, "pick_calls": holder["calls"]})

        # Next day with another controlled rng: new pair, from = yesterday's generated exprs.
        clock[0] = T0 + D
        holder["rng"] = lambda n: 100
        holder["calls"].clear()
        report2 = k.tick()
        meta2 = k.store.meta(ponder.META, {})
        yesterday = {key: meta[key]["expr"] for key in ponder.PONDER_KEYS}
        today = {key: meta2[key]["expr"] for key in ponder.PONDER_KEYS}
        good2, offsets2 = valid_pair(today)
        check("F6 next day: new pair generated and applied with from = yesterday's exprs, rng used",
              "errors" not in report2 and len(holder["calls"]) >= 2 and len(host.schedule_calls) == 4
              and all(meta2[key]["day"] == "2026-10-30" and meta2[key]["status"] == "applied"
                      and meta2[key]["from"] == yesterday[key] for key in ponder.PONDER_KEYS)
              and today != yesterday and good2
              and host.cron_jobs["ponder-1"]["schedule"]["expr"] == today["ponder-1"]
              and host.cron_jobs["ponder-2"]["schedule"]["expr"] == today["ponder-2"],
              {"today": today, "yesterday": yesterday, "offsets": offsets2, "calls": host.schedule_calls[2:]})

        # User-modified on a new day: nothing changes for either job.
        host.cron_jobs["ponder-1"]["schedule"]["expr"] = "5 5 * * *"
        clock[0] = T0 + 2 * D
        holder["calls"].clear()
        before_meta = json.dumps(k.store.meta(ponder.META), sort_keys=True)
        before_schedules = {key: host.cron_jobs[key]["schedule"]["expr"] for key in ponder.PONDER_KEYS}
        report3 = k.tick()
        check("F6 user-modified on a new day: no calls, no pick, both schedules and meta untouched",
              "errors" not in report3 and len(host.schedule_calls) == 4 and not holder["calls"]
              and json.dumps(k.store.meta(ponder.META), sort_keys=True) == before_meta
              and {key: host.cron_jobs[key]["schedule"]["expr"] for key in ponder.PONDER_KEYS} == before_schedules,
              {"calls": host.schedule_calls[4:], "pick_calls": holder["calls"]})
    finally:
        ponder.pick = original_pick

    # Fresh profile with one job already user-modified: no-op for both.
    host_mod = FakeHost(lambda: T0)
    seed(host_mod, {"ponder-2": "5 5 * * *"})
    kmod = Kernel(make_home(base / "premodified"), adapter=host_mod, clock=lambda: T0)
    kmod.tick(T0)
    check("F6 fresh profile with one pre-modified job: no-op, no meta, no calls",
          not host_mod.schedule_calls and kmod.store.meta(ponder.META) is None
          and host_mod.cron_jobs["ponder-1"]["schedule"]["expr"] == ponder.DEFAULTS["ponder-1"],
          {"calls": host_mod.schedule_calls, "meta": kmod.store.meta(ponder.META)})

    # Missing jobs: none or only one -> no-op.
    for label, one in (("none", False), ("one", True)):
        h = FakeHost(lambda: T0)
        if one:
            seed(h)
            h.cron_jobs.pop("ponder-2")
        km = Kernel(make_home(base / f"missing-{label}"), adapter=h, clock=lambda: T0)
        km.tick(T0)
        check(f"F6 missing jobs ({label}): no-op, no meta, no calls",
              not h.schedule_calls and km.store.meta(ponder.META) is None,
              {"calls": h.schedule_calls, "meta": km.store.meta(ponder.META)})

    # Invalid prefs and short window: skip without error.
    for label, prefs_changed in (("invalid", {"start_hour": 25}), ("short", {"start_hour": 9, "end_hour": 14})):
        h = FakeHost(lambda: T0)
        seed(h)
        kb = Kernel(make_home(base / f"prefs-{label}", prefs_changed), adapter=h, clock=lambda: T0)
        rep = kb.tick(T0)
        other_errors = set((rep.get("errors") or {})) - ({"fade"} if label == "invalid" else set())
        check(f"F6 {label} prefs/window: tick does not raise, no calls, meta unchanged, no ponder_times error",
              not other_errors and rep.get("ponder_times") == {"applied": 0}
              and not h.schedule_calls and kb.store.meta(ponder.META) is None,
              {"report": rep, "calls": h.schedule_calls})

    # Failure retry: one key fails -> pending; same-day retry applies only that key with the same expr, no pick.
    h = FakeHost(lambda: T0)
    seed(h)
    h.fail_schedule = {"job-ponder-1"}
    kf = Kernel(make_home(base / "fail"), adapter=h, clock=lambda: T0)
    calls, original_pick = [], ponder.pick

    def fixed_pick(p, rng=secrets.randbelow):
        calls.append(1)
        return original_pick(p, rng=lambda n: 0)

    ponder.pick = fixed_pick
    try:
        kf.tick(T0)
        meta = kf.store.meta(ponder.META, {})
        check("F6 failure: failed key reverts to pending, other stays applied, from preserved",
              len(h.schedule_calls) == 2 and meta["ponder-1"]["status"] == "pending"
              and meta["ponder-2"]["status"] == "applied" and meta["ponder-1"]["from"] == ponder.DEFAULTS["ponder-1"]
              and meta["ponder-2"]["from"] == ponder.DEFAULTS["ponder-2"],
              {"meta": meta, "calls": h.schedule_calls})
        h.fail_schedule.clear()
        calls.clear()
        kf.tick(T0 + H)
        meta2 = kf.store.meta(ponder.META, {})
        check("F6 retry: only the failed key is set again with the same expr, no new pick, now applied",
              not calls and len(h.schedule_calls) == 3 and h.schedule_calls[-1][0] == "job-ponder-1"
              and h.schedule_calls[-1][1] == meta["ponder-1"]["expr"]
              and meta2["ponder-1"]["status"] == "applied" and meta2["ponder-2"]["status"] == "applied"
              and meta2["ponder-1"]["expr"] == meta["ponder-1"]["expr"]
              and meta2["ponder-2"]["expr"] == meta["ponder-2"]["expr"]
              and meta2["ponder-1"]["from"] == ponder.DEFAULTS["ponder-1"]
              and meta2["ponder-1"]["day"] == meta["ponder-1"]["day"],
              {"meta": meta2, "calls": h.schedule_calls, "pick_calls": calls})
    finally:
        ponder.pick = original_pick

    # Pending retry with one applied key user-modified: no calls, meta unchanged.
    h = FakeHost(lambda: T0)
    seed(h)
    h.fail_schedule = {"job-ponder-1"}
    kr = Kernel(make_home(base / "retry-modified"), adapter=h, clock=lambda: T0)
    kr.tick(T0)
    before_meta = json.dumps(kr.store.meta(ponder.META), sort_keys=True)
    h.fail_schedule.clear()
    h.cron_jobs["ponder-2"]["schedule"]["expr"] = "5 5 * * *"
    kr.tick(T0 + H)
    check("F6 pending retry with one key user-modified: no calls and meta unchanged",
          len(h.schedule_calls) == 2 and json.dumps(kr.store.meta(ponder.META), sort_keys=True) == before_meta,
          {"calls": h.schedule_calls, "meta": kr.store.meta(ponder.META)})

    # Both fail then retry both.
    h = FakeHost(lambda: T0)
    seed(h)
    h.fail_schedule = {"job-ponder-1", "job-ponder-2"}
    kboth = Kernel(make_home(base / "fail-both"), adapter=h, clock=lambda: T0)
    kboth.tick(T0)
    meta_both = kboth.store.meta(ponder.META, {})
    h.fail_schedule.clear()
    kboth.tick(T0 + H)
    meta_both2 = kboth.store.meta(ponder.META, {})
    check("F6 both keys fail then retry: both pending, then both applied with the same pair",
          len(h.schedule_calls) == 4 and all(meta_both[k]["status"] == "pending" for k in ponder.PONDER_KEYS)
          and all(meta_both2[k]["status"] == "applied" for k in ponder.PONDER_KEYS)
          and all(meta_both2[k]["expr"] == meta_both[k]["expr"] and meta_both2[k]["from"] == ponder.DEFAULTS[k]
                  for k in ponder.PONDER_KEYS),
          {"meta": meta_both2, "calls": h.schedule_calls})

    # Day-2 failed apply recovers on day 3: allowed current includes the prior record's from.
    h = FakeHost(lambda: T0)
    seed(h)
    kd = Kernel(make_home(base / "day3"), adapter=h, clock=lambda: T0)
    original_pick = ponder.pick
    holder = {"rng": lambda n: 0, "calls": []}

    def patched_day3(p, rng=secrets.randbelow):
        def recorded(n):
            holder["calls"].append(n)
            return holder["rng"](n)
        return original_pick(p, rng=recorded)

    ponder.pick = patched_day3
    try:
        kd.tick(T0)
        day1 = {key: h.cron_jobs[key]["schedule"]["expr"] for key in ponder.PONDER_KEYS}
        h.fail_schedule = {"job-ponder-1"}
        holder["rng"] = lambda n: 100
        kd.tick(T0 + D)
        meta2 = kd.store.meta(ponder.META, {})
        day2_jobs = {key: h.cron_jobs[key]["schedule"]["expr"] for key in ponder.PONDER_KEYS}
        calls_day3 = len(h.schedule_calls)
        h.fail_schedule.clear()
        holder["rng"] = lambda n: 50
        rep3 = kd.tick(T0 + 2 * D)
        meta3 = kd.store.meta(ponder.META, {})
        jobs3 = {key: h.cron_jobs[key]["schedule"]["expr"] for key in ponder.PONDER_KEYS}
        check("F6 day-3 recovery: a day-2 pending apply still allows a new pair on day 3, not a freeze",
              len(h.schedule_calls) == calls_day3 + 2 and meta2["ponder-1"]["status"] == "pending"
              and meta2["ponder-1"]["from"] == day1["ponder-1"] and day2_jobs["ponder-1"] == day1["ponder-1"]
              and meta2["ponder-2"]["status"] == "applied" and meta2["ponder-2"]["expr"] == day2_jobs["ponder-2"]
              and all(meta3[key]["day"] == "2026-10-31" and meta3[key]["status"] == "applied" for key in ponder.PONDER_KEYS)
              and jobs3 == {key: meta3[key]["expr"] for key in ponder.PONDER_KEYS}
              and jobs3 != day2_jobs
              and meta3["ponder-1"]["from"] == day1["ponder-1"]
              and meta3["ponder-2"]["from"] == day2_jobs["ponder-2"],
              {"day1": day1, "day2": day2_jobs, "day3": jobs3, "meta3": meta3, "report": rep3.get("ponder_times")})
    finally:
        ponder.pick = original_pick

    # Crash after the atomic claim (meta applied, host schedule still from): same-day tick re-applies only that key.
    h = FakeHost(lambda: T0)
    seed(h)
    kc = Kernel(make_home(base / "crash"), adapter=h, clock=lambda: T0)
    original_pick = ponder.pick
    holder = {"rng": lambda n: 0, "calls": []}

    def patched_crash(p, rng=secrets.randbelow):
        def recorded(n):
            holder["calls"].append(n)
            return holder["rng"](n)
        return original_pick(p, rng=recorded)

    ponder.pick = patched_crash
    try:
        kc.tick(T0)
        meta_c = kc.store.meta(ponder.META, {})
        h.cron_jobs["ponder-1"]["schedule"]["expr"] = ponder.DEFAULTS["ponder-1"]  # claim written, host write lost
        holder["calls"].clear()
        before_calls = len(h.schedule_calls)
        rep_c = kc.tick(T0 + 60)
        check("F6 crash reconciliation: meta applied with host still at from -> re-applies only the missing key, no pick",
              len(h.schedule_calls) == before_calls + 1
              and h.schedule_calls[-1] == ("job-ponder-1", meta_c["ponder-1"]["expr"])
              and not holder["calls"] and rep_c.get("ponder_times") == {"applied": 1}
              and h.cron_jobs["ponder-1"]["schedule"]["expr"] == meta_c["ponder-1"]["expr"]
              and kc.store.meta(ponder.META) == meta_c,
              {"calls": h.schedule_calls[-1], "pick": holder["calls"], "meta": kc.store.meta(ponder.META)})
        hm = FakeHost(lambda: T0)
        seed(hm)
        km = Kernel(make_home(base / "crash-modified"), adapter=hm, clock=lambda: T0)
        holder["rng"] = lambda n: 0
        km.tick(T0)
        meta_m = km.store.meta(ponder.META, {})
        hm.cron_jobs["ponder-1"]["schedule"]["expr"] = "5 5 * * *"
        holder["calls"].clear()
        km.tick(T0 + 60)
        check("F6 crash reconciliation with user-modified schedule: no calls and meta unchanged",
              len(hm.schedule_calls) == 2 and not holder["calls"]
              and hm.cron_jobs["ponder-1"]["schedule"]["expr"] == "5 5 * * *"
              and km.store.meta(ponder.META) == meta_m,
              {"calls": hm.schedule_calls, "meta": km.store.meta(ponder.META)})
    finally:
        ponder.pick = original_pick

    # A second tick that arrives between the first one's two host writes; ponder-1 keeps its default expression,
    # which looks to a stale reader like one write done and one missing.
    pair = {"ponder-1": ponder.DEFAULTS["ponder-1"], "ponder-2": "53 14 * * *"}
    hmid = [FakeHost(lambda: T0), FakeHost(lambda: T0)]
    for hh in hmid:
        seed(hh)
    hmid[1].cron_jobs = hmid[0].cron_jobs  # one jobs.json
    home_mid = make_home(base / "race-mid")
    first, second = (Kernel(home_mid, adapter=hh, clock=lambda: T0) for hh in hmid)
    first.store, second.store
    other = threading.Thread(target=second.tick, args=(T0,))
    write = hmid[0].cron.set_schedule

    def interrupted_write(job_id, schedule):
        done = write(job_id, schedule)
        if not other.ident:
            other.start()
            other.join(0.5)  # without the lock it finishes here; with it, it waits for this tick
        return done

    hmid[0].cron.set_schedule = interrupted_write
    original_pick = ponder.pick
    ponder.pick = lambda prefs: dict(pair)
    try:
        first.tick(T0)
        other.join(10)
    finally:
        ponder.pick = original_pick
    mid_calls = hmid[0].schedule_calls + hmid[1].schedule_calls
    check("F6 a tick arriving mid-apply waits and writes nothing: each job is set once",
          mid_calls == [("job-ponder-1", pair["ponder-1"]), ("job-ponder-2", pair["ponder-2"])]
          and {key: hmid[0].cron_jobs[key]["schedule"]["expr"] for key in ponder.PONDER_KEYS} == pair, mid_calls)

    # Concurrent ticks on the same store file: only one pair is applied.
    race_ok, race_detail = True, []
    for round_no in range(3):
        hrace = [FakeHost(lambda: T0), FakeHost(lambda: T0)]
        for hh in hrace:
            seed(hh)
        hrace[1].cron_jobs = hrace[0].cron_jobs  # one jobs.json: each process sees the other's writes
        home_race = make_home(base / f"race-{round_no}")
        kernels = [Kernel(home_race, adapter=hh, clock=lambda: T0) for hh in hrace]
        for kk in kernels:
            kk.store
        barrier = threading.Barrier(2)
        errors = []

        def worker(kk):
            try:
                barrier.wait()
                kk.tick(T0)
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=worker, args=(kk,)) for kk in kernels]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        all_calls = [call for hh in hrace for call in hh.schedule_calls]
        meta_race = kernels[0].store.meta(ponder.META, {})
        good = (not errors and len(all_calls) == 2
                and sorted(call[0] for call in all_calls) == ["job-ponder-1", "job-ponder-2"]
                and all(meta_race[k]["day"] == "2026-10-29" and meta_race[k]["status"] == "applied"
                        for k in ponder.PONDER_KEYS)
                and valid_pair({k: meta_race[k]["expr"] for k in ponder.PONDER_KEYS})[0]
                and all(call[1] == meta_race[call[0].removeprefix("job-")]["expr"] for call in all_calls))
        race_ok = race_ok and good
        race_detail.append({"round": round_no, "calls": all_calls, "errors": errors})
    check("F6 concurrent ticks: only one pair applied, total set_schedule calls = 2, meta consistent", race_ok, race_detail)
    return k
