"""Kernel acceptance part: 1.0.16 (calendar_view.span, the day context and its sense checks, the facts guard on prepared text, subscription and
suggestion notices prepared, button-first suggestion texts, answered questions count as engaged). Synthetic data only."""
import hashlib
import re

from kernel._common import *  # noqa: E402,F401,F403

# sha256 of month() for 2026-11 and 2027-01 over the calendar world below, ids normalized, as 1.0.15 (edc6762) produced it: the refactor must not move a byte
GOLDEN = "e4ef9d2550a69402520f55f891785c6f1029c5293dbf1a2de6a0601cb005c3fd"


def part_v0116(base):
    from hermes_muse.kernel import calendar_view, candidates, checkins, claims, commitments, dates, day, loops, meetings, subscriptions as subs, suggestions
    from hermes_muse.kernel.common import one

    n = [0]
    DAY = datetime(2026, 10, 30, tzinfo=UTC).timestamp()  # tomorrow as seen from T0 (a Thursday morning)

    def world(prefs=None, host=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "travel": True, "renewals": True, "calendar_guard": True, "subscription_discovery": False, **(prefs or {})})
        host = host or FakeHost(lambda: T0)
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        return Kernel(home, adapter=host, clock=lambda: T0)

    def see(k, source, items):
        pk = k.build_packet("patrol", T0)
        k.observe(pk["id"], source, items, now=T0)
        k.submit(pk["id"], [], T0)

    def event(eid, title, start, end, external=0):
        return {"title": title, "upstream_id": eid + "@r", "event": {"id": eid, "start": start, "end": end, "attendees": 3, "external": external, "response": "accepted"}}

    def trip(uid, title, kind, at, ends=None):
        return {"title": title, "upstream_id": uid, "dated": {"type": kind, "at": at, **({"ends": ends} if ends else {})}}

    # -- span: month is span over one month, unchanged -----------------------------------------------------------------------------------
    k = world({"subscriptions": True})
    subs.add(k, {"name": "Streaming", "amount": "9.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-15"}, source="chat", now=T0)
    commitments.add(k, "chat:rent", what="Pay rent", due_at=DAY + 3 * D + 9 * H, timed=True, now=T0)
    gym = DAY + 2 * D + 7 * H
    commitments.add(k, "chat:gym", what="Gym", due_at=gym, timed=True, now=T0, extra=commitments.extras({"repeat": "week"}, gym, UTC))
    dates.add(k, "chat:sam", label="Sam birthday", month=1, day=1, kind="birthday", now=T0)
    goals.create(k, title="Ship the report", criteria="done", session_id="s1", by="user", now=T0, extra={"deadline": DAY + 4 * D})
    see(k, "mail:work", [trip("tr1", "Flight to Lisbon", "departure", DAY + 8 * H, DAY + 11 * H), {"title": "Domain", "upstream_id": "ren1",
                                                                                                    "dated": {"type": "renews", "at": DAY + 6 * D}}])
    see(k, "calendar:work", [event("m1", "Standup", DAY + 9 * H, DAY + 10 * H, 1)])
    loops.add(k, "chat:loop", kind="follow_up", what="Ask Ana for the contract", quote="ask Ana for the contract", due_at=DAY + 2 * D, now=T0)
    nov, dec = calendar_view.month(k, "2026-11", T0), calendar_view.month(k, "2027-01", T0)
    kinds = {i["kind"] for m in (nov, dec) for i in m["items"]}
    same = lambda v: hashlib.sha256(re.sub(r"[0-9a-f]{12,}", "ID", json.dumps(v, sort_keys=True, default=str)).encode()).hexdigest()  # ids are random per run
    check("1.0.16 span: month() lists only the five kinds it always did (no meeting, trip or loop), and its items are what span returns plus group and an ISO date",
          kinds <= {"subscription", "renewal", "reminder", "date", "goal"}
          and [i["id"] for i in nov["items"]] == [i["id"] for i in sorted(
              calendar_view.span(k, datetime(2026, 11, 1).date(), datetime(2026, 12, 1).date(), T0), key=lambda i: (i["date"].isoformat(), i["time"] or "", calendar_view.RANK[i["kind"]], i["title"].casefold(), i["id"]))],
          sorted(kinds))
    check("1.0.16 span: month() output is byte for byte what 1.0.15 returned (golden of two months)",
          same([nov, dec]) == GOLDEN, None)

    first, after = datetime(2026, 12, 28).date(), datetime(2027, 1, 3).date()
    k2 = world()
    dates.add(k2, "chat:ny", label="New year party", month=1, day=1, kind="anniversary", now=T0)
    dates.add(k2, "chat:out", label="Out of window", month=1, day=3, kind="anniversary", now=T0)
    wide = calendar_view.span(k2, first, after, T0)
    check("1.0.16 span: a window crossing a year end holds Jan 1 and not Jan 3 (the end date is exclusive)", [i["title"] for i in wide] == ["New year party"], wide)
    plain = calendar_view.span(k, datetime(2026, 10, 30).date(), datetime(2026, 11, 3).date(), T0)
    full = calendar_view.span(k, datetime(2026, 10, 30).date(), datetime(2026, 11, 3).date(), T0, ("meeting", "travel", "loop"))
    check("1.0.16 span: meeting, travel and loop items appear only when asked for, with an epoch `at`",
          {i["kind"] for i in plain} <= {"reminder", "subscription", "renewal", "date", "goal"} and {"meeting", "travel", "loop"} <= {i["kind"] for i in full}
          and all(type(i["at"]) in (int, float) for i in full if i["kind"] in ("meeting", "travel", "loop")), sorted({i["kind"] for i in full}))

    # -- context: bounds, redaction, the veil ---------------------------------------------------------------------------------------------
    k = world({"subscriptions": True})
    for i in range(40):
        commitments.add(k, f"chat:r{i}", what=f"Errand {i:02d}", due_at=DAY + 9 * H + i * 60, timed=True, now=T0)
    ctx = day.context(k, DAY, DAY + D, T0)
    check("1.0.16 day.context: at most 30 rows, in time order, each row {ref, kind, at, title, flags}",
          20 <= len(ctx["rows"]) <= 30 and [r["at"] for r in ctx["rows"]] == sorted(r["at"] for r in ctx["rows"])
          and all(set(r) <= {"ref", "kind", "at", "end", "title", "flags"} for r in ctx["rows"]) and ctx["rows"][0]["ref"].startswith("commitment:"), ctx["rows"][:1])
    k = world()
    for i in range(40):
        commitments.add(k, f"chat:r{i}", what=f"Errand {i:02d} " + "x" * 120, due_at=DAY + 9 * H + i * 60, timed=True, now=T0)
    ctx = day.context(k, DAY, DAY + D, T0)
    check("1.0.16 day.context: at most 4000 characters (fewer rows then), titles at most 80",
          0 < len(ctx["rows"]) < 30 and len(json.dumps(ctx["rows"], ensure_ascii=False)) <= 4000 and all(len(r["title"]) <= 80 for r in ctx["rows"]), len(ctx["rows"]))
    k = world()
    (k.home / "muse" / "memory" / "people").mkdir(parents=True)
    (k.home / "muse" / "memory" / "people" / "secretia.md").write_text("# Secretia\n\nSensitive: yes\n", encoding="utf-8")
    for ref, what in (("a", "Call Secretia about the lease"), ("b", "Send the file to sk-abcdef1234567890xyz"), ("c", "Cancer screening appointment"), ("d", "Buy flowers")):
        commitments.add(k, f"chat:{ref}", what=what, due_at=DAY + 9 * H, timed=True, now=T0)
    rows = day.context(k, DAY, DAY + D, T0)["rows"]
    titles = [r["title"] for r in rows]
    check("1.0.16 day.context: a row naming a Sensitive person, a Sensitive subject or holding a credential is out, the rest stays",
          not any("Secretia" in t or "Cancer" in t or "sk-abcdef" in t or "REDACTED" in t for t in titles) and titles == ["Buy flowers"], titles)
    from unittest import mock
    with mock.patch("hermes_muse.kernel.people.pages", side_effect=OSError("unreadable")):
        blind = day.context(k, DAY, DAY + D, T0)
    check("1.0.16 day.context: while the people pages cannot be read no row is offered at all", blind == {"rows": [], "hints": []}, blind)
    private = world()
    loops.add(private, "chat:l1", kind="follow_up", what="Ask Secretia back", quote="ask Secretia back", due_at=DAY + 9 * H, now=T0)
    check("1.0.16 day.context: a quiet window is empty", day.context(private, DAY + 20 * D, DAY + 21 * D, T0) == {"rows": [], "hints": []}, None)

    # -- the sense checks, one by one, on rows the span produced --------------------------------------------------------------------------
    k = world({"subscriptions": True})
    subs.add(k, {"name": "Streaming", "amount": "9.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-01"}, source="chat", now=T0)
    commitments.add(k, "chat:rent", what="Pay rent", due_at=DAY + 2 * D + 9 * H, timed=True, now=T0)
    dates.add(k, "chat:sam", label="Sam birthday", month=11, day=1, kind="birthday", now=T0)
    see(k, "mail:work", [trip("t1", "Flight to Lisbon", "departure", DAY + 8 * H), trip("t2", "Flight home", "return", DAY + 4 * D + 23 * H + 40 * 60)])
    see(k, "calendar:work", [event("m1", "Team standup", DAY + 5 * D + 8 * H + 30 * 60, DAY + 5 * D + 9 * H, 1)])
    ctx = day.context(k, DAY, DAY + 7 * D, T0)
    by_rule = {}
    for h in ctx["hints"]:
        by_rule.setdefault(h["rule"], []).append(h)
    refs = {r["ref"] for r in ctx["rows"]}
    check("1.0.16 hints: a late landing then an early meeting is `short_night`; a bill and a reminder between departure and return are `away`; three things with a payment on a day are `stacked`; a departure within 36 hours with no notice is `unprepared`",
          {"short_night", "away", "stacked"} <= set(by_rule) and len(by_rule["away"]) == 2 and len(ctx["hints"]) <= 5
          and all(h["refs"] and set(h["refs"]) <= refs for h in ctx["hints"]), ctx["hints"])
    check("1.0.16 hints: each is {rule, refs, says}, says one short plain line that holds no ref and no rule name (they are facts for the model, never user text)",
          all(set(h) <= {"rule", "refs", "says", "in_brief"} and len(h["says"]) <= 240 and "\n" not in h["says"]
              and not any(x in h["says"] for x in h["refs"]) for h in ctx["hints"])
          and "Team standup" in by_rule["short_night"][0]["says"] and "23:40" in by_rule["short_night"][0]["says"], by_rule.get("short_night"))
    check("1.0.16 hints: the rows carry code facts as flags (important, money, timed, away) and a return is its own kind",
          any("away" in r["flags"] and "money" in r["flags"] for r in ctx["rows"]) and any("important" in r["flags"] for r in ctx["rows"])
          and {"departure", "return", "meeting"} <= {r["kind"] for r in ctx["rows"]}, [(r["kind"], r["flags"]) for r in ctx["rows"]])
    dep = next(r for r in ctx["rows"] if r["kind"] == "departure")
    EVE = DAY - 5 * H  # Thursday 19:00, after the departure's 18:00 evening-before time
    check("1.0.16 hints: `unprepared` for a departure waits for its evening-before time (none in the morning, one in the evening)",
          "unprepared" not in by_rule and "unprepared" in {h["rule"] for h in day.context(k, DAY, DAY + 7 * D, EVE)["hints"]}, by_rule.keys())
    notifier.draft(k, text="Departure tomorrow.", topic=notifier.DATES_TOPIC, kind="tell", evidence=[dep["ref"]], notice_key="dated:x:1d:1", now=T0)
    check("1.0.16 hints: a departure that has a live notice is no longer `unprepared`",
          "unprepared" not in {h["rule"] for h in day.context(k, DAY, DAY + 7 * D, EVE)["hints"]}, None)

    kk = world()
    commitments.add(kk, "chat:call", what="Call the plumber", due_at=DAY + 10 * H + 30 * 60, timed=True, now=T0)
    see(kk, "calendar:work", [event("a", "Planning", DAY + 10 * H, DAY + 11 * H, 1), event("b", "Review", DAY + 11 * H + 5 * 60, DAY + 12 * H, 1)])
    near = day.context(kk, DAY, DAY + D, T0)
    check("1.0.16 hints: a timed reminder inside a meeting is `overlap`; a meeting starting 5 minutes after another ends is `tight`; a meeting pair is also marked `in_brief` (the Calendar line says it)",
          {"overlap", "tight"} <= {h["rule"] for h in near["hints"]} and any(h["rule"] == "tight" and h.get("in_brief") for h in near["hints"])
          and not any(h["rule"] == "overlap" and h.get("in_brief") for h in near["hints"]), near["hints"])
    kg = world()
    goals.create(kg, title="File the report", criteria="done", session_id="s1", by="user", now=T0 - 30 * D, extra={"deadline": T0 + D + 3 * H})
    check("1.0.16 hints: a goal due within 2 days with no activity for a week is `deadline_near`; a recent one is not",
          [h["rule"] for h in day.context(kg, T0, T0 + 3 * D, T0)["hints"]] == ["deadline_near"]
          and day.context(kg, T0, T0 + 3 * D, T0 + 25 * D)["hints"] == [], day.context(kg, T0, T0 + 3 * D, T0)["hints"])
    check("1.0.16 hints: no rows, no hints; at most 5 whatever the rows", day.hints([], T0, UTC) == []
          and len(day.hints([{"ref": f"r{i}", "kind": "meeting", "title": "M", "at": DAY + i * 600, "end": DAY + i * 600 + 900, "day": datetime(2026, 10, 30).date(),
                              "flags": {"timed", "important"}, "prepped": True} for i in range(12)], T0, UTC)) == 5, None)

    km = world()
    see(km, "calendar:work", [event("e1", "Board review", DAY + 14 * H, DAY + 15 * H, 1)])
    boardroom = lambda at: {h["rule"] for h in day.context(km, DAY, DAY + D, at)["hints"]}  # noqa: E731
    check("1.0.16 hints: an important meeting is `unprepared` only inside its prep lead window, not hours before",
          "unprepared" not in boardroom(DAY + 9 * H) and "unprepared" in boardroom(DAY + 14 * H - 30 * 60), boardroom(DAY + 14 * H - 30 * 60))
    kn = world()
    see(kn, "mail:work", [trip("a", "Flight out", "departure", DAY + 20 * H), trip("b", "Flight to Rome", "departure", DAY + D + 20 * H), trip("c", "Flight home", "return", DAY + 3 * D + 20 * H)])
    commitments.add(kn, "chat:b1", what="Water the plants", due_at=DAY + D + 8 * H, timed=True, now=T0)  # between the two departures
    commitments.add(kn, "chat:b2", what="Call the florist", due_at=DAY + 2 * D + 8 * H, timed=True, now=T0)  # between the second departure and the return
    aways = [h for h in day.context(kn, DAY, DAY + 5 * D, T0)["hints"] if h["rule"] == "away"]
    check("1.0.16 hints: a departure followed by another departure is not paired with the later return (only the second trip makes `away`)",
          len(aways) == 1 and "Call the florist" in aways[0]["says"] and "Water the plants" not in aways[0]["says"], aways)
    ks = world()
    commitments.add(ks, "chat:late", what="Pay the plumber", due_at=DAY + 23 * H + 30 * 60, timed=True, now=T0)
    see(ks, "calendar:work", [event("s1", "Early standup", DAY + D + 7 * H, DAY + D + 7 * H + 30 * 60, 1)])
    check("1.0.16 hints: `short_night` pairs only meetings and departures, not a late reminder",
          "short_night" not in {h["rule"] for h in day.context(ks, DAY, DAY + 3 * D, T0)["hints"]}, None)

    # -- learning: a rule offered ten times and never cited rests for 30 days, reset_learning clears it ------------------------------------
    off = world()
    sample = [{"rule": "stacked", "refs": ["x"], "says": "s"}]
    for i in range(9):
        day.offered(off, sample, T0 + i * H)
    before = (off.store.meta(day.STATS) or {}).get("stacked", {}).get("off_until", 0)
    day.offered(off, sample, T0 + 9 * H)
    paused = (off.store.meta(day.STATS) or {})["stacked"]["off_until"]
    check("1.0.16 hints: nine offers change nothing; the tenth without a citation leaves the rule out for 30 days", before == 0 and paused == T0 + 9 * H + 30 * D, paused)
    cit = world()
    for i in range(9):
        day.offered(cit, sample, T0 + i * H)
    day.cited(cit, sample, ["x"], T0 + 9 * H)
    day.offered(cit, sample, T0 + 10 * H)
    check("1.0.16 hints: a rule that was cited at least once is never left out", not (cit.store.meta(day.STATS) or {})["stacked"].get("off_until"), cit.store.meta(day.STATS))
    ok_k = world()
    commitments.add(ok_k, "chat:a", what="Pay rent", due_at=DAY + 9 * H, timed=True, now=T0)
    for _ in range(3):
        commitments.add(ok_k, f"chat:b{_}", what=f"Errand {_}", due_at=DAY + 9 * H + 60 * _, timed=True, now=T0)
    subs.add(ok_k, {"name": "Streaming", "amount": "9.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2026-10-30"}, source="chat", now=T0)
    seen_rules = lambda: {h["rule"] for h in day.context(ok_k, DAY, DAY + D, T0)["hints"]}  # noqa: E731
    on = "stacked" in seen_rules()
    ok_k.store.set_meta(day.STATS, {"stacked": {"since": T0, "offered": 0, "cited": 0, "off_until": T0 + D}})
    left_out = "stacked" not in seen_rules()
    notifier.reset_learning(ok_k.store, T0 + 1)
    check("1.0.16 hints: a rule that is left out is not in the context; reset_learning brings it back", on and left_out and "stacked" in seen_rules(), None)

    # -- forget and clip --------------------------------------------------------------------------------------------------------------------
    kf = world()
    rent = commitments.add(kf, "chat:rent", what="Pay rent", due_at=DAY + 9 * H, timed=True, now=T0)
    loops.add(kf, "chat:loop", kind="follow_up", what="Ask Ana for the contract", quote="ask Ana for the contract", due_at=DAY + 9 * H + 600, now=T0)
    subs.add(kf, {"name": "Streaming", "amount": "9.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2026-10-30"}, source="chat", now=T0)
    dates.add(kf, "chat:d", label="Sam birthday", month=10, day=30, kind="birthday", now=T0)
    ctx = day.context(kf, DAY, DAY + D, T0)
    hint = {"rule": "stacked", "refs": [f"commitment:{rent['id']}", ctx["rows"][-1]["ref"]], "says": "two things"}
    pk = kf.store.create("packet", "checkin:forget", {"job": "checkin", "items": [], "context": {"slot": "morning", "local_day": "2026-10-30", "day": ctx["rows"], "hints": [hint]}},
                         state="issued", deadline=T0 + H, now=T0)
    check("1.0.16 forget: day rows use the refs of the forget convention, and live() understands each", {r["kind"] for r in ctx["rows"]} == {"reminder", "subscription", "date"}
          and all(checkins.live(kf, r["ref"]) for r in ctx["rows"]) and {r["ref"].split(":")[0] for r in ctx["rows"]} == {"commitment", "subscription", "annual_date"}
          and not any("Ana" in r["title"] for r in ctx["rows"]),
          [r["ref"] for r in ctx["rows"]])
    clipped = checkins.clipped(kf.store.get(pk["id"])["payload"])
    check("1.0.16 clip: a finished check-in packet keeps only the refs of the day rows and no hint line", clipped.get("day") == [{"ref": r["ref"]} for r in ctx["rows"]] and "hints" not in clipped
          and "Pay rent" not in json.dumps(clipped), clipped)
    checkins.scrub(kf, {f"commitment:{rent['id']}"}, T0)
    left = kf.store.get(pk["id"])["payload"]["context"]
    check("1.0.16 forget: scrub drops the forgotten row and every hint that cites it, and remembers the ref as gone",
          all(r["ref"] != f"commitment:{rent['id']}" for r in left["day"]) and "hints" not in left and f"commitment:{rent['id']}" in left["gone"], left)

    # -- the facts guard -------------------------------------------------------------------------------------------------------------------
    code = "Netflix renews tomorrow (Friday 30 Oct): USD 15.99. Keep it or cancel it, your call; I can't change subscriptions."
    check("1.0.16 facts: a rewrite that keeps the amount and the day passes (leading zeros and a rewritten date are fine)",
          checkins.facts_kept(code, "Netflix renews tomorrow, 30 Oct, for USD 15.99. Want me to remind you tonight?")
          and checkins.facts_kept("Call at 09:00 on 2026-11-03", "Call at 9:00 on Nov 3")
          and checkins.facts_kept("Call at 09:00 on 2026-11-03", "Call at 09:00 on 2026-11-03") and checkins.facts_kept("Hello", "Hi"), None)
    check("1.0.16 facts: a changed or dropped amount, time or date fails",
          not checkins.facts_kept(code, "Netflix renews tomorrow: USD 14.99.") and not checkins.facts_kept(code, "Netflix renews tomorrow for USD 15.90.")
          and not checkins.facts_kept("Call at 09:00 on 2026-11-03", "Call at 10:00 on Nov 3") and not checkins.facts_kept("Call at 09:00 on 2026-11-03", "Call at 9:00 on Nov 4")
          and not checkins.facts_kept("Call at 09:00 on 2026-11-03", "Call at 9:00 on 3 Dec"), None)

    check("1.0.16 facts: slack that keeps the meaning passes (thousands comma, trailing zeros, 9 am for 09:00, one for 1, a weekday or today for a dated day) and an altered amount or time still fails",
          checkins.facts_kept("Pay USD 1,215.50 by 15:30 on Friday 30 Oct", "pay 1215.5 by 3:30 pm tomorrow")
          and checkins.facts_kept("Pay 15.00", "Pay 15") and checkins.facts_kept("Pay 61.5", "Pay 61.50") and checkins.facts_kept("Call at 09:00", "Call at 9 am")
          and checkins.facts_kept("Call in 3 hours", "Call in three hours") and checkins.facts_kept("Meet Friday 30 Oct", "Meet on Friday")
          and checkins.facts_kept("Meet Friday 30 Oct", "Meet on 30 October") and checkins.facts_kept("Meet Friday 30 Oct", "Meet in 2 days")
          and not checkins.facts_kept("Pay USD 1,215.50", "Pay 1215.05") and not checkins.facts_kept("Pay 1,215.50", "Pay 1,000")
          and not checkins.facts_kept("Call at 15:30", "Call at 4:30 pm") and not checkins.facts_kept("Call at 09:00", "Call at 9 pm")
          and not checkins.facts_kept("Meet Friday 30 Oct", "Meet sometime") and not checkins.facts_kept("Pay 15", "Pay sixteen") and not checkins.facts_kept("Pay 15", "Pay fifteen"), None)

    kx = world()
    notifier.draft(kx, text="Departure tomorrow.", topic=notifier.DATES_TOPIC, kind="tell", evidence=["dated:q"], notice_key="dated:q:1d:1", expires=T0 + 600, now=T0)
    notifier.draft(kx, text="Passport expires soon.", topic=notifier.DATES_TOPIC, kind="tell", evidence=["dated:r"], notice_key="dated:r:1d:1", now=T0)
    checkins.prep_tick(kx, T0)
    held = {x["payload"]["text"]: (x["payload"].get("prep") or {}).get("state") for x in kx.store.query("notice")}
    check("1.0.16 prep: a notice that would expire before the wait ends is not held (it goes as written); one with time is requested",
          held == {"Departure tomorrow.": None, "Passport expires soon.": "requested"}, held)

    def prepare_run(k, notice_id, text, at=T0):
        checkins.prep_tick(k, at)
        pk = k.build_packet("checkin", at)
        item = pk["items"][0]
        return k.submit(pk["id"], [{"slot_ref": item["ref"], "verdict": "send", "text": text}], now=at)[0]

    for label, make, topic, good, bad in (
        ("subscription renewal", lambda k: (subs.add(k, {"name": "Netflix", "amount": "15.99", "currency": "USD", "interval_count": 1, "interval_unit": "month",
                                                          "next_date": "2026-10-30"}, source="chat", now=T0), subs.tick(k, T0)),
         notifier.SUBSCRIPTIONS_TOPIC, "Netflix renews tomorrow, Friday 30 Oct, for USD 15.99. Want me to remind you tonight?", "Netflix renews tomorrow for USD 14.99. Keep it?"),
        ("commitment suggestion", lambda k: (suggestions.add(k, "commitment", "s:1", fields={"what": "Send the invoice", "quote": "I should send the invoice", "due_at": DAY + 15 * H + 30 * 60,
                                                                                                 "due_kind": "reminder", "timed": True}, now=T0), suggestions.due(k, T0)),
         notifier.COMMITMENT_SUGGESTION_TOPIC, "You said you should send the invoice. Want a reminder on Fri 30 Oct at 15:30?", "You said you should send the invoice. Want a reminder at 16:30?"),
    ):
        for verdict, text in (("passes", good), ("fails", bad)):
            k = world({"subscriptions": True})
            make(k)
            e = next(x for x in k.store.query("notice") if x["payload"].get("topic") == topic)
            plain = e["payload"]["text"]
            out = prepare_run(k, "", text)
            after = k.store.get(e["id"])["payload"]
            if verdict == "passes":
                check(f"1.0.16 facts: a {label} notice is prepared (topic in PREP_TOPICS) and the reworded text goes when its facts are kept",
                      topic in checkins.PREP_TOPICS and out["result"] == "prepared" and after["text"] == text and after["prepared"] is True, [out, after.get("prep")])
            else:
                shown = notifier.message([k.store.get(e["id"])], media_ok=False)
                check(f"1.0.16 facts: a {label} rewrite that changed a time, date or amount falls back to the plain text, which reads like a person wrote it (no ids, enum names or labels)",
                      out["result"] == "fallback" and out["why"] == "facts" and after["text"] == plain and after["prep"]["why"] == "facts"
                      and "prep_fallback:facts" in [d["reason"] for d in candidates.decisions_of(k.store, e["id"])]
                      and not re.search(r"facts|prep|muse-|suggestion:|[a-z_]+:[0-9a-f]{8,}|yes_no|yes_price|Sources|From your", shown), [out, shown])
    k = world({"subscriptions": True, "interactive": False})
    subs.add(k, {"name": "Netflix", "amount": "15.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2026-10-30"}, source="chat", now=T0)
    subs.tick(k, T0)
    check("1.0.16 facts: with interactive off nothing is requested for the new topics (v0.8.1 behaviour)", checkins.prep_tick(k, T0) == 0 and k.build_packet("checkin", T0)["id"] is None, None)

    # -- button-first suggestion texts --------------------------------------------------------------------------------------------------------
    k = world()
    suggestions.add(k, "commitment", "s:2", fields={"what": "Archive the box", "quote": "I should archive the box"}, now=T0)
    suggestions.add(k, "project", "s:3", fields={"name": "Garden", "summary": "A community garden."}, now=T0)
    suggestions.due(k, T0)
    got = {x["payload"]["topic"]: x for x in k.store.query("notice")}
    com, pro = got[notifier.COMMITMENT_SUGGESTION_TOPIC], got[notifier.RESEARCH_TOPIC]
    check("1.0.16 buttons: a suggestion's text asks the question and no longer tells the user to type yes or no; it records how a plain-text route says it",
          all("Reply" not in x["payload"]["text"] and x["payload"]["text"].endswith("?") and x["payload"]["reply"] == "yes_no" for x in (com, pro)), com["payload"]["text"])
    check("1.0.16 buttons: only a platform text route (no buttons) gets the typed hint; Bot Chat, local and cards get the question alone",
          notifier.message([com], media_ok=False).endswith("?") and notifier.message([com], media_ok=True).endswith("Reply yes or no.")
          and "Reply" not in notifier.message([com], media_ok=False), notifier.message([com], media_ok=True))
    check("1.0.16 buttons: the commitment suggestion says the time as a person would (no ISO date or 24-hour label)",
          "Fri 30 Oct at 15:30" in suggestions.notice_text(k, {"id": "x", "state_since": T0, "payload": {"kind": "commitment", "what": "Send it", "quote": "send it", "due_at": DAY + 15 * H + 30 * 60}})
          and not re.search(r"\d{4}-\d{2}-\d{2}", suggestions.notice_text(k, {"id": "x", "state_since": T0, "payload": {"kind": "commitment", "what": "Send it", "quote": "send it", "due_at": DAY + 15 * H + 30 * 60}})), None)

    lines = [hooks.suggestion_line(r, k.tz()) for r in suggestions.live_pending(k)]
    prompt = (ROOT / "prompts" / "jobs" / "checkin.md").read_text(encoding="utf-8")
    check("1.0.16 buttons: every in-chat suggestion line tells the model to ask with the native clarify tool, never to ask for a typed yes or no, and the prepare prompt says the same",
          len(lines) == 2 and all("clarify" in x and "reply yes or no" not in x.casefold() for x in lines)
          and "a button can answer it" in prompt and 'never "reply yes or no"' in prompt and len(prompt.splitlines()) <= 15, lines)

    # -- E9: an answered question is engagement ---------------------------------------------------------------------------------------------
    ke = world({"topic_pause_after": 3, "topic_pause_days": 14})
    clock = [T0]
    seq = [0]

    def add(topic, kind="tell"):
        seq[0] += 1
        return notifier.draft(ke, text=f"Notice {seq[0]}", title=f"N{seq[0]}", topic=topic, kind=kind, evidence=["o1"], notice_key=f"src:e9-{seq[0]}",
                              contract={"urgent_reason": "synthetic"}, origin={"packet_id": "packet:synthetic", "item_ref": "o1"}, now=clock[0])

    def send():
        for e in notifier.claim(ke, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{clock[0]}-{seq[0]}", clock[0]):
            notifier.apply(ke, e, {"status": "sent", "outcome": "delivered"}, clock[0])

    rule = candidates.topic_rule({"topic_pause_after": 3, "topic_pause_days": 14})
    probe = {"topic_key": "visa", "model_text": True, "priority": "ordinary"}
    ask = None
    for at, kind in ((0, "tell"), (8 * D, "tell"), (16 * D, "ask"), (23 * D + H, "tell")):
        clock[0] = T0 + at
        made = add("visa", kind)
        send()
        ask = made if kind == "ask" else ask
        if kind == "ask":  # the user answers it four days later, after two notices of the topic went unread
            records.feedback(ke, ke.store.get(made["id"]), "answered", choice="Yes", now=clock[0] + 4 * D)
    check("1.0.16 E9 setup: all four were scheduled and sent", all(ke.store.get(x["id"])["state"] == "sent" for x in ke.store.query("notice")) and len(ke.store.query("notice")) == 4,
          [x["state"] for x in ke.store.query("notice")])
    now = T0 + 31 * D
    # the answer came before the third notice: that one and nothing earlier is still unread, so three ignored are not reached
    after = candidates.cooling(candidates.history(ke.store, now), probe, now, rule=rule)
    check("1.0.16 E9: notices ignored before the user answered a question on that topic no longer count towards pausing it", after is None, after)
    reference = candidates.topic_pause([T0, T0 + 8 * D, T0 + 23 * D + H], rule)
    check("1.0.16 E9 (baseline): without the answer the same three ignored notices would have paused the topic", reference is not None and reference > now, reference)
    return ke
