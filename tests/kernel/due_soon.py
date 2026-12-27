"""Kernel acceptance part: a skipped patrol item comes back once when its time is near (packets.DUE_LEAD), and the heads-up
it earns is awaited work for pacing. Synthetic data only; every row comes from observe and submit."""
from kernel._common import *  # noqa: E402,F401,F403


def part_due_soon(base):
    from hermes_muse.kernel import candidates, pacing

    clock = [T0]
    home = make_home(base, {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "time_sensitive_per_day": None})
    k = Kernel(home, adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])

    def look(now, item, verdict=None, **more):
        """Observe `item` in a fresh patrol packet at `now`; answer it if asked. Returns (entries, submit result)."""
        clock[0] = now
        pk = seen(k.build_packet("patrol", now))
        got = k.observe(pk["id"], "tasks:home", [item], now=now)["items"]
        out = k.submit(pk["id"], [{"candidate_ref": got[0]["ref"], "verdict": verdict, **more}], now=now) if got and verdict else None
        return got, out

    task = {"upstream_id": "t1", "title": "Collect the order", "ts": T0 + 5 * H}
    got, _ = look(T0, task, "skip")
    check("DS1 a first sight is offered, no due_soon", len(got) == 1 and "due_soon" not in got[0], got)
    got, _ = look(T0 + 1800, task)
    check("DS1 5h ahead, 30 min later: plain duplicate", got == [], got)
    got, _ = look(T0 + 3.5 * H, task)
    check("DS1 90 min before its time: offered once with due_soon", len(got) == 1 and got[0].get("due_soon") is True, got)
    got, out = look(T0 + 3.5 * H + 60, task, "skip")
    check("DS1 offered again until answered; the skip is recorded", len(got) == 1 and out[0]["result"] == "skipped", out)
    got, _ = look(T0 + 3.5 * H + 1800, task)
    check("DS1 after the answer: duplicate again", got == [], got)

    past = {"upstream_id": "t2", "title": "Past task", "ts": T0 - H}
    look(T0 - 3 * H, past, "skip")
    got, _ = look(T0, past)
    check("DS2 a past ts is never re-offered", got == [], got)
    none = {"upstream_id": "t3", "title": "No time"}
    look(T0, none, "skip")
    got, _ = look(T0 + 6 * H, none)
    check("DS2 a missing ts is never re-offered", got == [], got)

    inside = {"upstream_id": "t4", "title": "Soon anyway", "ts": T0 + 6 * H + H}
    look(T0 + 6 * H, inside, "skip")  # first seen 1h ahead, already inside the window
    got, _ = look(T0 + 6 * H + 1800, inside)
    check("DS3 first seen inside the window: no second offer", got == [], got)

    # a send on a due_soon item: awaited work, short life
    far = {"upstream_id": "t5", "title": "Fetch the parcel", "ts": T0 + 20 * H}
    look(T0, far, "skip")
    now = T0 + 18.5 * H
    got, out = look(now, far, "send", text="Fetch the parcel by 20:00 today.", priority="ordinary", topic="errands", type="alert", claim="due at 20:00")
    n = k.store.get(out[0]["notice"]) if out else None
    p = n["payload"] if n else {}
    check("DS4 a send on a due_soon item drafts a notice marked due_soon and awaited", bool(n) and p.get("due_soon") is True
          and pacing.awaited(p) and pacing.exempt(p), out)
    check("DS4 its deadline is at most an hour after the item's time", bool(n) and n["deadline"] <= far["ts"] + H and p.get("fixed_expiry"),
          n and n["deadline"] - far["ts"])

    # regression: a notice from a plain item is paced as before
    plain = {"upstream_id": "t6", "title": "Read the memo", "ts": T0 + 30 * H}
    got, out = look(T0 + 19 * H, plain, "send", text="Read the memo.", priority="ordinary", topic="work", type="alert", claim="memo")
    q = k.store.get(out[0]["notice"])["payload"] if out else {}
    check("DS5 regression: a plain notice has no due_soon and is not awaited", bool(q) and "due_soon" not in q and not pacing.awaited(q) and not pacing.exempt(q), q.get("state"))

    # DS6-DS9 each get their own profile, so no other notice colours the count or the cooldowns
    scenes = [0]

    def scene():
        scenes[0] += 1
        (base / f"s{scenes[0]}").mkdir()
        c = [T0]
        h = make_home(base / f"s{scenes[0]}", {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "time_sensitive_per_day": None})
        w = Kernel(h, adapter=FakeHost(lambda: c[0]), clock=lambda: c[0])

        def go(now, item, verdict=None, **more):
            c[0] = now
            pk = seen(w.build_packet("patrol", now))
            got = w.observe(pk["id"], "tasks:home", [item], now=now)["items"]
            out = w.submit(pk["id"], [{"candidate_ref": got[0]["ref"], "verdict": verdict, **more}], now=now) if got and verdict else None
            return got, out
        return w, go

    send = dict(priority="ordinary", topic="tasks-due-today", type="alert")

    def heads_up(go, n, hour=20, **more):  # an item skipped at T0, sent 90 minutes before its time (hour hours after T0)
        item = {"upstream_id": f"u{n}", "title": f"Task {n}", "ts": T0 + hour * H}
        go(T0, item, "skip")
        _, out = go(T0 + (hour - 1.5) * H, item, "send", text=f"Task {n} is due soon.", claim=f"task {n}", **{**send, **more})
        return out[0]["notice"]

    def mark_sent(w, nid, at, **payload):
        patch(w.store, nid, "sending", reason="test", now=at)
        patch(w.store, nid, "sent", reason="test", payload={"dispatched_at": at, "sent_at": at, **payload}, now=at)

    # DS6: the topic spoke this morning; the heads-up is still drafted, a plain notice on that topic is not
    w, go = scene()
    plain_item = {"upstream_id": "m1", "title": "Morning list", "ts": None}
    _, out = go(T0, plain_item, "send", text="Today: two tasks.", claim="list", **send)
    mark_sent(w, out[0]["notice"], T0)
    n = w.store.get(heads_up(go, 1))
    _, out = go(T0 + 1, {"upstream_id": "m2", "title": "Another list"}, "send", text="More tasks.", claim="more", **send)
    check("DS6 same topic sent earlier: a due_soon heads-up is still drafted and exempt, a plain notice is held",
          n["state"] == "scheduled" and n["payload"]["due_soon"] is True and w.store.get(out[0]["notice"])["state"] == "withdrawn", [n["state"], out])

    # DS7: the user rated the topic not_useful: the heads-up is withdrawn
    w, go = scene()
    _, out = go(T0, plain_item, "send", text="Today: two tasks.", claim="list", **send)
    mark_sent(w, out[0]["notice"], T0, feedback={"value": "not_useful", "at": T0 + 60})
    n = w.store.get(heads_up(go, 2))
    check("DS7 topic rated not_useful: the heads-up is withdrawn", n["state"] == "withdrawn", n["state"])

    # DS8: at most 3 a local day keep the exemption; the 4th is drafted, paced, and still short-lived
    w, go = scene()
    rows = [w.store.get(heads_up(go, i, hour=13.5 + i / 60, topic=f"t{i}")) for i in range(4)]
    flags = [bool(r["payload"].get("due_soon")) for r in rows]
    check("DS8 the 4th due_soon notice of the day is drafted but no longer exempt from pacing",
          flags == [True, True, True, False] and rows[3]["state"] != "withdrawn" and not pacing.exempt(rows[3]["payload"])
          and rows[3]["payload"].get("fixed_expiry"), [flags, [r["state"] for r in rows]])

    # DS9: a superseding notice is an ordinary one
    w, go = scene()
    old = w.store.get(heads_up(go, 5))
    new = notifier.supersede(w, old["id"], text="Task 5 moved to 21:00.", evidence=["o1"], now=T0 + 19 * H)
    check("DS9 a superseded heads-up becomes an ordinary notice", "due_soon" not in new["payload"] and not new["payload"].get("fixed_expiry")
          and not pacing.exempt(new["payload"]), new["payload"].get("due_soon"))

    # DS10: a ts on local midnight is a dated task, never re-offered
    w, go = scene()
    midnight = {"upstream_id": "d1", "title": "File the form", "ts": T0 + 14 * H}  # 00:00 the next day
    go(T0, midnight, "skip")
    got, _ = go(midnight["ts"] - 1.5 * H, midnight)
    check("DS10 a date-only (midnight) task is not re-offered", got == [], got)

    # DS11-DS12: quiet hours hold a heads-up past its own life (the live case: due 06:00, quiet until 07:00)
    def quiet(name, start_hour):
        (base / name).mkdir()
        c = [T0 - 10 * H]  # 00:00
        host = FakeHost(lambda: c[0])
        w = Kernel(make_home(base / name, {"start_hour": start_hour, "end_hour": 22, "ordinary_per_day": None, "time_sensitive_per_day": None}),
                   adapter=host, clock=lambda: c[0])
        item = {"upstream_id": "q1", "title": "Refill the drum", "ts": c[0] + 6 * H}  # due 06:00

        def go(now, verdict=None, **more):
            c[0] = now
            pk = seen(w.build_packet("patrol", now))
            got = w.observe(pk["id"], "tasks:home", [item], now=now)["items"]
            return w.submit(pk["id"], [{"candidate_ref": got[0]["ref"], "verdict": verdict, **more}], now=now) if got and verdict else None
        go(c[0] + H, "skip")
        out = go(c[0] + 3.5 * H, "send", text="Refill the drum, due at 06:00.", claim="due 06:00", priority="time_sensitive", topic="tasks-due-today", type="alert")
        return w, host, c, w.store.get(out[0]["notice"]), item

    w, host, c, n, item = quiet("q1", 7)
    eligible = n["payload"]["next_eligible"]
    check("DS11 held by quiet hours until 07:00 it keeps a grace past that, not a deadline equal to the opening",
          n["state"] == "scheduled" and eligible == item["ts"] + H and n["deadline"] == eligible + 1800, [n["state"], n["deadline"] - eligible])
    c[0] = eligible + 16  # the 07:00 deliver run: tick first, then claim
    text = run_deliver(w, host)
    check("DS11 the 07:00 deliver run claims it before anything expires it", "Refill the drum" in text and w.store.get(n["id"])["state"] == "sending", [text, w.store.get(n["id"])["state"]])
    w, host, c, n, item = quiet("q2", 9)  # 09:00 is 3h late: past its use
    log = candidates.decisions_of(w.store, n["id"])
    check("DS12 held past its use: withdrawn at once with a logged reason, never a silent expiry",
          n["state"] == "withdrawn" and [d["reason"] for d in log] == ["expired"], [n["state"], log])

    # DS13: awaited work under one generic topic rests per item, not per topic (the live case: two different tasks, one topic)
    w, go = scene()
    awaited = dict(priority="time_sensitive", topic="tasks-due-today", type="awaited")

    def task_notice(n, day, uid):
        item = {"upstream_id": uid, "title": f"Task {n}", "ts": None}
        _, out = go(T0 + day * 24 * H, item, "send", text=f"Task {n}.", claim=f"task {n}", **awaited)
        return w.store.get(out[0]["notice"])
    first = task_notice(1, 0, "laundry-1")
    mark_sent(w, first["id"], T0)
    second = task_notice(2, 1, "laundry-2")
    check("DS13 a different awaited task on the same topic the next day is drafted", second["state"] == "scheduled", second["state"])
    now = T0 + 25 * H
    probe = {**first["payload"], "priority": "time_sensitive"}
    other = {**second["payload"], "priority": "time_sensitive"}
    rule = candidates.topic_rule({"topic_pause_after": 0, "topic_pause_days": 14})
    rest = candidates.cooling(candidates.history(w.store, now), probe, now, rule=rule)
    check("DS13 the same task again is rested", rest is not None and rest[0] == "cooldown_active"
          and candidates.cooling(candidates.history(w.store, now), other, now, rule=rule) is None, rest)
    return k
