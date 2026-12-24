"""Kernel acceptance part: v0.9.8 F12 Spaced review (1/3/7/21 days, Done advances, silence keeps the step, forgot restarts)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v098_spaced(base):
    from hermes_muse.kernel import commitments, followups

    clock = [T0]
    k = Kernel(make_home(base / "home", {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "daily_max": None}),
               adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])
    tz = k.tz()
    first = datetime(2026, 10, 30, 9, 0, tzinfo=UTC).timestamp()

    def make(ref, due=first):
        return commitments.add(k, ref, kind="reminder", what=f"Review {ref}", due_at=due,
                               extra=commitments.extras({"repeat": "spaced"}, due, tz), now=clock[0])
    row = lambda e: k.store.get(e["id"])["payload"]  # noqa: E731

    e = make("chat:sp:1")
    check("v098 spaced: the repeat is code-derived at step 0 and anchored at the due time, no every_days allowed",
          row(e)["repeat"]["every"] == "spaced" and row(e)["repeat"]["step"] == 0 and row(e)["occurrence"] == first
          and "n" not in row(e)["repeat"], row(e))
    try:
        commitments.extras({"repeat": "spaced", "every_days": 3}, first, tz)
        bad = False
    except ValueError:
        bad = True
    check("v098 spaced: every_days is refused", bad, None)

    # Done at each step moves on: 3, 7 then 21 days from the day it was marked, the step counted by code
    gaps = []
    for want in (1, 2, 3):
        at = row(e)["occurrence"]
        clock[0] = at + H
        commitments.close(k, e["id"], "done", clock[0])
        gaps.append((row(e)["repeat"]["step"], round((row(e)["occurrence"] - clock[0]) / D)))
    check("v098 spaced: Done steps 1 -> 3 -> 7 -> 21 days (from the day it was marked)",
          gaps == [(1, 3), (2, 7), (3, 21)] and k.store.get(e["id"])["state"] == "open", gaps)

    # not due yet: a second tap changes nothing
    before = row(e)
    commitments.close(k, e["id"], "done", clock[0])
    check("v098 spaced: Done before the occurrence is due leaves the step alone", row(e)["repeat"]["step"] == 3 and row(e)["occurrence"] == before["occurrence"], row(e))

    clock[0] = row(e)["occurrence"] + H
    commitments.close(k, e["id"], "done", clock[0])
    check("v098 spaced: Done after the 21-day step closes the series as done", k.store.get(e["id"])["state"] == "done", k.store.get(e["id"])["state"])

    # silence keeps the step and re-asks after the same interval, never late
    clock[0] = T0
    s = make("chat:sp:2")
    commitments.close(k, s["id"], "done", first + H)  # step 1 (3-day gap)
    clock[0] = row(s)["occurrence"] + 2 * H
    commitments.due(k, clock[0])
    occ = row(s)["occurrence"]
    clock[0] = occ + 3 * D + H  # the 7-day step would be 7 days away, silence keeps gap 3
    commitments.rollover(k, clock[0])
    check("v098 spaced: an unanswered review keeps its step and asks again after the same gap (no skipped late send)",
          row(s)["repeat"]["step"] == 1 and row(s)["occurrence"] == occ + 3 * D, [row(s)["repeat"], occ])
    commitments.due(k, clock[0])
    clock[0] = row(s)["occurrence"] + 30 * D  # long silence: lands on a future occurrence, still step 1
    commitments.due(k, row(s)["occurrence"] + H)
    commitments.rollover(k, clock[0])
    check("v098 spaced: a long silence still keeps step 1", row(s)["repeat"]["step"] == 1 and row(s)["occurrence"] > clock[0] - 3 * D, row(s))

    # Undo restores the step
    u = make("chat:sp:3", first + 40 * D)
    clock[0] = first + 40 * D + H
    followups.act(k, u["id"], "done", clock[0])
    after = row(u)["repeat"]["step"]
    followups.act(k, u["id"], "undo", clock[0] + 60)
    check("v098 spaced: Undo of Done puts the step and the occurrence back",
          after == 1 and row(u)["repeat"]["step"] == 0 and row(u)["occurrence"] == first + 40 * D, row(u))

    # "forgot it": repeat=spaced with a new due restarts at step 0
    clock[0] = first + 50 * D
    f = make("chat:sp:4", first + 50 * D - D)
    commitments.close(k, f["id"], "done", clock[0])
    new_due = clock[0] + D
    commitments.update(k, f["id"], due_at=new_due, repeat="spaced", now=clock[0])
    check("v098 spaced: 'forgot it' (repeat=spaced and a new due) restarts at step 0 on the new time",
          row(f)["repeat"]["step"] == 0 and row(f)["occurrence"] == new_due and row(f)["due_at"] == new_due, row(f))

    # views and the intake enum
    from hermes_muse import views
    label = next(r for r in views.Views(k.home).commitments("open", None, 50)["items"] if r["id"] == f["id"])
    check("v098 spaced: the intake enum lists it and the Dashboard row reads 'spaced review, step 1 of 4'",
          "spaced" in packets.SCHEMAS["intake"]["properties"]["commitment"]["properties"]["repeat"]["enum"]
          and label.get("repeat_label") == "spaced review, step 1 of 4", label)
    return k
