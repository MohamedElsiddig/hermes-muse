"""Kernel acceptance part: a skipped patrol item comes back once when its time is near (packets.DUE_LEAD), and the heads-up
it earns is awaited work for pacing. Synthetic data only; every row comes from observe and submit."""
from kernel._common import *  # noqa: E402,F401,F403


def part_due_soon(base):
    from hermes_muse.kernel import pacing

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
    return k
