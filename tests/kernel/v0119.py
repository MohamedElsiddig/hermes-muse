"""Kernel acceptance part: 1.0.19 (the weekly planning chat: the plan day's morning run gets a 7-day view and the Focus candidates, the
`[Muse week plan]` line for 18 hours or 6 turns, kind=focus feedback, the ignored-plan rule, the weekly note without "what was done").
Synthetic data only; every time is relative to the test clock."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0119(base):
    from hermes_muse import entry
    from hermes_muse.kernel import brief, checkins, commitments, companion, loops, records

    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()  # a Thursday: weekday 3
    n = [0]

    def world(prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        clock = [day + 7 * H]
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / f"w{n[0]}", {"start_hour": 6, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "travel": True, "briefing": True, "briefing_live": True, "briefing_time": "08:00", "briefing_weekly": 3,
                                             "interactive": False, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host, clock

    def at(k, clock, hour, d=0):
        clock[0] = day + d * D + hour * H
        k.tick()

    def fill(k):
        bank = commitments.add(k, "chat:w:2", what="Call the synthetic bank", due_at=day - 2 * D, now=day - 3 * D)
        late = goals.create(k, title="Late synthetic goal", criteria="c", now=day - D, by="user", session_id="s1")["goal_id"]
        goals.update(k, late, {"deadline": day - 3600}, by="user", now=day - D)
        soon = goals.create(k, title="Soon synthetic goal", criteria="c", now=day - D, by="user", session_id="s1")["goal_id"]
        goals.update(k, soon, {"deadline": day + 5 * D}, by="user", now=day - D)
        loops.add(k, "chat:w:4", kind="waiting_on", what="Reply from Pat", quote="waiting on Pat", counterparty="Pat", now=day - D)
        pk = k.build_packet("patrol", day + 6 * H)
        k.observe(pk["id"], "mail:work", [{"title": "Flight to Lisbon", "upstream_id": "t1", "dated": {"type": "departure", "at": day + 4 * D + 7 * H}}], now=day + 6 * H)
        k.submit(pk["id"], [], day + 6 * H)
        return bank

    def morning(k):
        return next((e for e in k.store.query("notice", natural_key=f"brief:{datetime.fromtimestamp(k.clock(), UTC).date().isoformat()}")), None)

    def sent(k, notice, at):
        for e in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{notice['id']}", at):
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, at)

    def answer(k, findings):
        got = k.build_packet("checkin")
        found = findings(got["context"]) if callable(findings) else findings
        return got, k.submit(got["id"], [{"slot_ref": got["items"][0]["ref"], "verdict": "send", "sources": ["mail:work"], "findings": found}])[0]

    # -- the plan day's morning packet ----------------------------------------------------------------------------------------------------
    k, host, clock = world()
    fill(k)
    at(k, clock, 8)
    pk = k.build_packet("checkin")
    ctx = pk["context"]
    week = ctx.get("week", [])
    refs = checkins.refs_of(ctx)
    check("1.0.19 packet: the plan day's morning run has `week`: the Focus candidates (open loops left out), the slipped ones marked, every row a context ref",
          [r["title"] for r in week] == ["Call the synthetic bank", "Late synthetic goal", "Soon synthetic goal"]
          and [bool(r.get("slipped")) for r in week] == [True, True, False] and all(r["ref"] in refs and checkins.live(k, r["ref"]) for r in week), week)
    check("1.0.19 packet: `day` then looks 7 days ahead (the flight 4 days on is in it) and the notice's candidates are the numbers the run saw",
          any(r["title"] == "Flight to Lisbon" for r in ctx["day"]) and "week" in checkins.CONTEXT_LISTS
          and [brief.live_focus(k, c)[1] for c in k.store.meta("week_focus")["cands"]][:3] == [r["title"] for r in week], ctx.get("day"))
    plain = [{"text": "The bank call slipped from last week and the lisbon flight is on Monday, so those two come first.", "category": "overdue", "ref": week[0]["ref"]},
             {"text": "Your late goal is the other thing hanging over the week.", "category": "goal", "ref": week[1]["ref"]}]
    got, out = answer(k, plain)
    note = morning(k)
    text = note["payload"]["text"]
    check("1.0.19 notice: the plan Briefing is the Week block plus the run's words (1.0.29: not the one that only restates a listed follow-up), no id or label in it, and the answered packet keeps refs only",
          out.get("result") == "drafted" and "Focus (reply" in text and "bank call slipped" not in text and "other thing hanging" in text and not re.search(r"[0-9a-f]{12,}|commitment:|goal:", text)
          and all(set(r) == {"ref"} for r in k.store.get(got["id"])["payload"]["context"].get("week", ())), (out, text))

    # -- other days and other settings: the packet is what it always was ------------------------------------------------------------------
    for name, prefs in (("unset", {"briefing_weekly": None}), ("other day", {"briefing_weekly": 4})):
        o, ohost, oclock = world(prefs)
        fill(o)
        at(o, oclock, 8)
        octx = o.build_packet("checkin")["context"]
        check(f"1.0.19 regression ({name}): no `week`, `day` stays the next 36 hours (the flight 4 days on is not in it)",
              "week" not in octx and not any(r["title"] == "Flight to Lisbon" for r in octx.get("day", ())) and not o.store.meta("week_focus"), octx.get("day"))

    # -- the line: from `sent`, 6 turns, 18 hours ---------------------------------------------------------------------------------------------
    room = companion.BUDGET
    check("1.0.19 line: nothing before the plan notice is sent", companion.plan_line(k, "chat", clock[0], room) is None, None)
    locks = []
    real = k.store.atomic
    k.store.atomic = lambda *a, **kw: locks.append(1) or real(*a, **kw)
    unsent = companion.plan_line(k, "chat", clock[0] + 30, room)
    check("1.0.19 line: with the plan not yet sent, or no plan, or a dead window, no write lock is taken (the checks read only)",
          unsent is None and not locks and companion.plan_line(world()[0], "chat", clock[0], room) is None and not locks, locks)
    k.store.atomic = real
    sent(k, note, clock[0])
    first = companion.plan_line(k, "chat", clock[0] + 60, room)
    meta = k.store.meta("week_focus")
    check("1.0.19 line: the first own turn gets it: at most 700 characters, clarify with buttons (Not now first, never typed), the numbered candidates with ids for tools, "
          "the picked starred, the focus action, at most 3 questions, one recap",
          first and len(first) <= companion.PLAN_MAX and first.startswith("[Muse week plan]") and "clarify" in first and '"Not now"' in first
          and "never typed as text" in first and "at most 3 questions" in first and "kind=focus" in first and "Recap once" in first
          and "id its number" in first and '1* "Call the synthetic bank"' in first and '4 "Reply from Pat"' in first and '4 "Reply from Pat" ' not in first and "2* " in first and "3* " in first and meta["cands"][0].split(":", 1)[1] in first
          and meta["chat"]["turns"] == 1 and meta["chat"]["session"] == "chat", first)
    turns = [companion.plan_line(k, "chat", clock[0] + 120 + i, room) for i in range(7)]
    check("1.0.19 line: the turn that shows it records when (the anchor's 10 minutes start there)", k.store.meta("week_focus")["chat"]["last"] == clock[0] + 124 and companion.plan_anchor(k, "chat", clock[0] + 600), k.store.meta("week_focus"))
    check("1.0.19 line: six turns in all, then it stops", all(turns[:5]) and turns[5] is None and k.store.meta("week_focus")["chat"]["turns"] == 6, [bool(t) for t in turns])
    last = k.store.meta("week_focus")["chat"]["last"]
    check("1.0.19 anchor: a bare yes counts within 10 minutes of the last line turn and not at 11 minutes or at hour 10, nor in another conversation",
          companion.plan_anchor(k, "chat", last + 590) and not companion.plan_anchor(k, "chat", last + 601) and not companion.plan_anchor(k, "chat", last + 10 * H)
          and not companion.plan_anchor(k, "other", last + 60), last)
    check("1.0.19 line: a line that does not fit the room is not shown and not counted",
          companion.plan_line(k, "chat", clock[0] + 130, 100) is None and k.store.meta("week_focus")["chat"]["turns"] == 6, None)

    k2, host2, clock2 = world()
    fill(k2)
    at(k2, clock2, 8)
    answer(k2, lambda c: [{"text": "The bank call slipped from last week.", "category": "overdue", "ref": c["week"][0]["ref"]}])
    sent(k2, morning(k2), clock2[0])
    check("1.0.19 line: after 18 hours it is gone", companion.plan_line(k2, "chat", clock2[0] + 18 * H + 60, room) is None
          and companion.plan_line(k2, "chat", clock2[0] + 17 * H, room), None)

    check("1.0.19 line: the companion gives it before a Briefing's offers (the plan chat owns the turn's clarify) and yields to the reply buttons, uncounted",
          companion.lines(k2, "yes but nudge me on the report", [], clock2[0] + 17 * H + 30, [], "chat")[0].startswith("[Muse week plan]")
          and not any("[Muse week plan]" in x for x in companion.lines(k2, "ok", [], clock2[0] + 17 * H + 31, ["[Muse reply buttons] x"], "chat"))
          and k2.store.meta("week_focus")["chat"]["turns"] == 2, k2.store.meta("week_focus"))
    forgotten = k2.store.meta("week_focus")["cands"][0]
    records.forget(k2, k2.store.get(forgotten), now=clock2[0] + 17 * H + 40)
    once_more = companion.plan_line(k2, "chat", clock2[0] + 17 * H + 50, room)
    check("1.0.19 line: a forgotten candidate leaves it", once_more and forgotten.split(":", 1)[1] not in once_more and "Call the synthetic bank" not in once_more and "Late synthetic goal" in once_more, once_more)

    # -- kind=focus ---------------------------------------------------------------------------------------------------------------------
    cands = k.store.meta("week_focus")["cands"]
    ref_of = lambda i: cands[i].split(":", 1)[1]  # an id with or without its kind prefix
    before = k.store.meta("week_focus")["refs"]
    check("1.0.19 focus: useful on a fourth candidate is refused while three are picked (a teaching error), nothing changes",
          not _ok(lambda: brief.pick(k, ref_of(3) if len(cands) > 3 else "x", "useful", clock[0])) and k.store.meta("week_focus")["refs"] == before, None)
    dropped = brief.pick(k, cands[1], "stop", clock[0])
    check("1.0.19 focus: stop takes a pick off, by full id or bare id; the same again is unchanged",
          dropped["result"] == "recorded" and "Late synthetic goal" not in dropped["focus"] and brief.pick(k, ref_of(1), "stop", clock[0])["result"] == "unchanged", dropped)
    byno = brief.pick(k, "2", "useful", clock[0])
    check("1.0.19 focus: the list's number works as the id (as `focus 1 4 5` does); a number past the list is refused",
          byno["result"] == "recorded" and cands[1] in k.store.meta("week_focus")["refs"] and not _ok(lambda: brief.pick(k, "9", "useful", clock[0])), byno)
    brief.pick(k, "2", "stop", clock[0])
    back = brief.pick(k, ref_of(1), "useful", clock[0])
    check("1.0.19 focus: useful puts it back (at most 3), and `focus 1 4 5` still works on the same plan",
          back["result"] == "recorded" and len(k.store.meta("week_focus")["refs"]) == 3 and "Focus set" in (brief.set_focus(k, [1, 2], clock[0]) or ""), back)
    bad = [lambda: brief.pick(k, "nope", "useful", clock[0]), lambda: brief.pick(k, cands[0], "not_useful", clock[0]),
           lambda: brief.pick(k, cands[0], "useful", clock[0] + 8 * D), lambda: brief.pick(world()[0], cands[0], "useful", clock[0])]
    check("1.0.19 focus: an id that is not a candidate, another value, a plan older than a week and no plan at all are refused", not any(_ok(f) for f in bad), None)

    # -- three ignored plans in a row: the line shows once ------------------------------------------------------------------------------------
    g, ghost, gclock = world({"briefing_live": False})
    fill(g)
    def due_task(d):  # something live to plan each week (the goals fade over a month)
        commitments.add(g, f"chat:g:{d}", what=f"Synthetic task {d}", due_at=day + d * D - D, now=day + d * D - 2 * D)

    for week_no in range(3):
        due_task(7 * week_no)
        at(g, gclock, 8, d=7 * week_no)
        sent(g, morning(g), gclock[0])  # delivered, and the user never wrote
    due_task(21)
    at(g, gclock, 8, d=21)
    sent(g, morning(g), gclock[0])
    ignored = g.store.meta("week_focus").get("ignored")
    one_turn, second = companion.plan_line(g, "chat", gclock[0] + 60, room), companion.plan_line(g, "chat", gclock[0] + 120, room)
    check("1.0.19 learning: three plans in a row nobody answered show the line on the first turn only", ignored == 3 and one_turn and second is None, (ignored, second))
    due_task(28)
    at(g, gclock, 8, d=28)
    sent(g, morning(g), gclock[0])
    companion.plan_line(g, "chat", gclock[0] + 60, room)
    due_task(35)
    at(g, gclock, 8, d=35)
    check("1.0.19 learning: an answered plan resets the count", g.store.meta("week_focus")["ignored"] == 0, g.store.meta("week_focus"))

    # -- O6: the weekly note drops "what was done for you" when the plan day is set -------------------------------------------------------------
    check("1.0.19 weekly: with briefing_weekly set the weekly job's input says the plan Briefing has what was done; unset it is the input it always was",
          entry.weekly(k, clock[0]).get("plan_in_briefing") is True and "plan_in_briefing" not in entry.weekly(world({"briefing_weekly": None})[0], clock[0])
          and "plan_in_briefing" in (ROOT / "prompts/jobs/weekly.md").read_text(encoding="utf-8"), None)
    return k


def _ok(call):
    try:
        call()
        return True
    except (ValueError, KeyError):
        return False
