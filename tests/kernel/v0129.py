"""Kernel acceptance part: 1.0.29 (the morning brief reads like a person: a weekday opener, one follow-up per line, dates said once, a goal owns its
deadline, findings that restate a listed follow-up dropped, first-person source lines). Synthetic data; times are relative to T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0129(base):
    from hermes_muse.kernel import brief, checkins, commitments, dates, followups, intake, routes

    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()  # a Thursday
    n = [0]

    def world(prefs=None, now=T0):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        clock = [now]
        host = FakeHost(lambda: clock[0])
        home = make_home(base / f"w{n[0]}", {"start_hour": 7, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 5, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), clock, host

    def md(ts):
        d = datetime.fromtimestamp(ts, UTC)
        return {"month": d.month, "day": d.day}

    # -- the shape: one follow-up a line, the day said once, the kind said once -----------------------------------------------------------------
    k, clock, host = world()
    sync = commitments.add(k, "chat:a:1", what="Team sync \u2014 Friday Oct 30, 2:00 PM, Google Meet (30 min reminder)", due_at=T0 + D + 3.5 * H, timed=True, now=T0)["id"]
    vet = commitments.add(k, "chat:a:2", what="Call the vet", due_at=T0 + D + H, now=T0)["id"]
    late = commitments.add(k, "chat:a:3", what="Send the form on Wednesday", due_at=T0 - D, now=T0 - 2 * D)["id"]
    dates.add(k, "chat:a:4", label="Passport form deadline", **md(T0 + 14 * D), kind="deadline", now=T0)
    dates.add(k, "chat:a:5", label="Sam", **md(T0 + D), kind="birthday", now=T0)
    dates.add(k, "chat:a:6", label="Lee's anniversary", **md(T0 + 3 * D), kind="anniversary", now=T0)
    dates.add(k, "chat:a:7", label="Gym renewal", **md(T0 + 5 * D), kind="renewal", now=T0)
    refs = []
    text = "\n".join(brief._sections(k, T0, k.tz(), refs))
    lines = text.split("\n")
    check("1.0.29 follow-ups: one per line under a short lead-in, numbered 1. 2. ..., refs in the same order",
          lines[0] == "On your list:" and [ln.split(". ")[0] for ln in lines[1:]] == [str(i) for i in range(1, len(lines))] and len(refs) == len(lines) - 1 == 7
          and "; " not in text, [text, refs])
    check("1.0.29 follow-ups: a title naming its day gets no relative day; an overdue one keeps it; others get today/tomorrow/in N days",
          "1. Send the form on Wednesday (overdue)" in lines and "3. Call the vet tomorrow" in lines
          and "4. Team sync \u2014 Friday Oct 30, 2:00 PM, Google Meet (30 min reminder)" in lines, lines)
    check("1.0.29 follow-ups: annual dates never say their kind twice: a possessive birthday, a date and the relative day in parentheses for a deadline or renewal",
          "Sam's birthday tomorrow" in text and "Lee's anniversary in 3 days" in text and "Passport form \u2014 due Thu 12 Nov (in 14 days)" in text
          and "Gym \u2014 renews Tue 3 Nov (in 5 days)" in text and ": deadline" not in text and ": birthday" not in text, text)
    check("1.0.29 follow-ups: the replies still reach the same rows (the ids are the ones the text numbers) and the Dashboard rows keep their shape",
          refs[0] == late and refs[2] == vet and refs[3] == sync and all(set(r) >= {"ref", "kind", "title", "when", "state", "verbs"} for r in followups.items(k, T0)), refs)

    # -- the opener ----------------------------------------------------------------------------------------------------------------------------
    check("1.0.29 opener: the morning one names the weekday of the local day and no date; the others keep their openers",
          brief.heading("morning", "2026-12-27") == "Good morning. Here's your Sunday:" and "2026" not in brief.heading("morning", "2026-12-27")
          and brief.heading("now", "d") == "Here's your check-in:" and brief.heading("evening", "d") == "Evening check-in:", None)

    # -- a goal owns its deadline --------------------------------------------------------------------------------------------------------------
    k, clock, host = world()
    goal = goals.create(k, title="Continue v2 live tests", criteria="c", now=T0 - D, by="user", session_id="s1")["goal_id"]
    m1 = host.add("chat", "user", "Set the deadline of my goal to 10 January.", T0 - 100)
    m2 = host.add("chat", "user", "The passport form is due 11-20.", T0 - 90)
    m3 = host.add("chat", "user", "Continue v2 live tests, a birthday thing 03-04.", T0 - 80)
    k.tick()
    a = {"label": "Continue v2 live tests deadline", "month_day": "01-10", "kind": "deadline"}
    out1 = intake.dispose(k, m1, "saved", annual_date=a, now=T0)
    check("1.0.29 intake: a deadline whose label names a goal is refused with a reason, the signal is still disposed and nothing is stored",
          out1["state"] == "disposed" and out1.get("note_annual_date") == "skipped" and out1.get("note_annual_date_reason") == "goal_deadline"
          and out1.get("note_annual_date_goal") == "Continue v2 live tests" and not k.store.query("annual_date"), out1)
    out2 = intake.dispose(k, m2, "saved", annual_date={"label": "Passport form deadline", "month_day": "11-20", "kind": "deadline"}, now=T0)
    out3 = intake.dispose(k, m3, "saved", annual_date={"label": "Continue v2 live tests party", "month_day": "03-04", "kind": "birthday"}, now=T0)
    check("1.0.29 intake: a deadline that names no goal, and a non-deadline kind that does, are kept as before",
          out2["state"] == "disposed" and "note_annual_date" not in out2 and out3["state"] == "disposed" and len(k.store.query("annual_date")) == 2, [out2, out3])
    goals.update(k, goal, {"status": "cancelled"}, by="user", now=T0)
    m4 = host.add("chat", "user", "Move the deadline of my goal to 12 January.", T0 + 1)
    m6 = host.add("chat", "user", "The deadline of my other goal is 02-01.", T0 + 2)
    k.tick()
    out4 = intake.dispose(k, m4, "saved", annual_date={**a, "month_day": "01-12"}, now=T0 + 2)
    check("1.0.29 intake: only an open goal owns its deadline: a cancelled one no longer refuses (the row is kept, and hidden as a stray)",
          "note_annual_date" not in out4 and len(k.store.query("annual_date")) == 3, out4)
    goals.create(k, title="Other goal", criteria="c", now=T0, by="user", session_id="s4")
    out6 = intake.dispose(k, m6, "saved", annual_date={"label": "Other goal deadline", "month_day": "02-01", "kind": "deadline"}, now=T0 + 3)
    check("1.0.29 intake: an active goal refuses", out6.get("note_annual_date_reason") == "goal_deadline" and out6.get("note_annual_date_goal") == "Other goal"
          and len(k.store.query("annual_date")) == 3, out6)

    # -- a stray deadline row of a finished goal is neither shown nor reminded ----------------------------------------------------------------
    k, clock, host = world()
    goal = goals.create(k, title="Continue v2 live tests", criteria="c", now=T0 - D, by="user", session_id="s1")["goal_id"]
    stray = dates.add(k, "chat:s:1", label="Continue v2 live tests deadline", month=11, day=10, kind="deadline", now=T0)
    shown = lambda: [r for r in followups.items(k, T0) if r["kind"] == "annual_date"]  # noqa: E731
    live = bool(shown())
    goals.update(k, goal, {"status": "cancelled"}, by="user", now=T0)
    check("1.0.29 follow-ups: a deadline row whose goal is open is listed; once the goal is cancelled it is not (the row stays in the Store)",
          live and not shown() and k.store.get(stray["id"])["state"] == "active", None)
    check("1.0.29 follow-ups: and the date step drafts no reminder for it on its lead days",
          dates.due(k, datetime(2026, 11, 3, 10, tzinfo=UTC).timestamp()) == 0, None)

    # -- findings that restate a listed follow-up are dropped ------------------------------------------------------------------------------------
    def briefing(findings):
        kk, cc, hh = world({"brief": True, "checkin_enabled": True, "checkin_time": "08:00"}, now=day + 7 * H)
        hh.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        commitments.add(kk, "chat:f:1", what="Team sync \u2014 Friday Nov 6, 2:00 PM, Google Meet", due_at=day + 10 * H, timed=True, now=day)
        cc[0] = day + 8 * H + 120
        kk.tick()
        pk = kk.build_packet("checkin")
        refs = [r["ref"] for lst in ("overdue", "soon") for r in pk["context"].get(lst, ())]
        fs = [{**f, **({"ref": refs[0]} if f.get("ref") == "@sync" and refs else {})} for f in findings]
        out = kk.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": ["mail:work"], "findings": fs}])[0]
        notes = [e for e in kk.store.query("notice") if e["payload"].get("topic") == "muse-brief"]
        briefing.k = kk
        return out, (notes[0]["payload"]["text"] if notes else ""), refs

    out, got, refs = briefing([{"text": "Your Team sync is at 1:30 PM.", "category": "overdue", "ref": "@sync"}, {"text": "The synthetic report is ready.", "category": "goal"}])
    check("1.0.29 findings: one citing a follow-up the brief lists is dropped, the other stays; the text keeps the code part",
          refs and out["result"] == "drafted" and "Team sync" in got and "1:30" not in got and "- The synthetic report is ready." in got and "On your list:" in got, [out, got, refs])
    out, got, refs = briefing([{"text": "Heads up: the team sync with Google Meet is on.", "category": "goal"}, {"text": "The synthetic report is ready.", "category": "goal"}])
    check("1.0.29 findings: one sharing two meaningful words with a follow-up title is dropped too", "is on" not in got and "- The synthetic report is ready." in got, got)
    real = routes.gaps
    routes.gaps = lambda k, now: ["I couldn't check Mail (not connected)."]
    try:
        out, got, refs = briefing([{"text": "Your Team sync is at 1:30 PM.", "category": "overdue", "ref": "@sync"}])
    finally:
        routes.gaps = real
    why = [e["payload"] for e in briefing.k.store.query("decision") if e["payload"]["reason"] == "restated"]
    check("1.0.29 findings: a failing source is still said when every finding was dropped, and the drop is in the decision log (ids only)",
          "I couldn't check Mail (not connected)." in got and "I also checked" not in got and len(why) == 1 and why[0]["stage"] == "gate" and why[0]["verdict"] == "duplicate" and why[0]["subject"].startswith("notice:")
          and "1:30" not in json.dumps(why), [got, why])
    check("1.0.29 findings: when every finding is dropped the brief is the code part alone, with no `I also checked` line",
          out["result"] == "drafted" and "1:30" not in got and "I also checked" not in got and got.startswith("Good morning. Here's your Thursday:\nOn your list:\n1. Team sync"), [out, got])
    k2, c2, h2 = world(now=day + 7 * H)
    cm = commitments.add(k2, "chat:g:1", what="Pay the nursery invoice", due_at=day + 10 * H, now=day)["id"]
    keep = {"text": "Weather looks fine", "ref": "other-goal"}
    check("1.0.29 findings: a `connection` finding (it ties the day together) is kept even when it cites a listed follow-up",
          checkins.restated(k2, [{"text": "Pay the nursery invoice before you leave", "ref": cm, "category": "connection"}], [cm], day + 7 * H)
          == [{"text": "Pay the nursery invoice before you leave", "ref": cm, "category": "connection"}], None)
    check("1.0.29 findings: a ref is compared by its last part, so one with the kind in front (or twice) is the same follow-up; a finding about something else stays",
          checkins.restated(k2, [{"text": "Something else entirely", "ref": f"commitment:{cm}"}, keep], [cm], day + 7 * H) == [keep], None)

    # -- the source lines, in the first person --------------------------------------------------------------------------------------------------
    got = checkins.tail_lines(k2, ["home:assistant", "tasks:opentodo"], day)
    check("1.0.29 sources: `I also checked A and B.` in friendly names; a list reads with commas and `and`",
          got == ["I also checked Home and Tasks."] and routes.joined(["A", "B", "C"]) == "A, B and C" and routes.joined(["A"]) == "A" and routes.joined(["A", "B"], "or") == "A or B", got)

    # -- precise ownership: the same words as the goal title, not a substring --------------------------------------------------------------------
    k, clock, host = world()
    for t in ("Rent", "Plan the move"):
        goals.create(k, title=t, criteria="c", now=T0 - D, by="user", session_id="s1")
    old = goals.create(k, title="File taxes 2025", criteria="c", now=T0 - D, by="user", session_id="s2")["goal_id"]
    goals.update(k, old, {"status": "cancelled"}, by="user", now=T0)
    owner = lambda label: (dates.goal_of(k, label) or {}).get("payload", {}).get("title")  # noqa: E731
    check("1.0.29 ownership: the label without its kind word must be the goal's words (any order, any case); a substring owns nothing",
          owner("Parent-teacher deadline") is None and owner("Rent due date") == "Rent" and owner("PLAN the MOVE deadline") == "Plan the move"
          and owner("Taxes deadline") is None and owner("File taxes 2025 deadline") == "File taxes 2025" and owner("Plan deadline") is None,
          [owner("Parent-teacher deadline"), owner("Rent due date"), owner("Taxes deadline")])
    yearly = dates.add(k, "chat:y:1", label="Taxes deadline", month=11, day=10, kind="deadline", now=T0)
    gone = dates.add(k, "chat:y:2", label="File taxes 2025 deadline", month=11, day=11, kind="deadline", now=T0)
    pt = dates.add(k, "chat:y:3", label="Parent-teacher deadline", month=11, day=12, kind="deadline", now=T0)
    seen = " | ".join(r["title"] for r in followups.items(k, T0) if r["kind"] == "annual_date")
    check("1.0.29 ownership: a row is stray only when its words equal a finished goal's: a yearly Taxes deadline and a Parent-teacher one stay, the finished goal's own row goes",
          not dates.stray(k, k.store.get(yearly["id"])["payload"]) and not dates.stray(k, k.store.get(pt["id"])["payload"])
          and dates.stray(k, k.store.get(gone["id"])["payload"]) and "Taxes \u2014 due" in seen and "Parent-teacher \u2014 due" in seen and "File taxes 2025" not in seen, seen)
    m5 = host.add("chat", "user", "The parent-teacher deadline is 11-12.", T0 - 50)
    k.tick()
    out5 = intake.dispose(k, m5, "saved", annual_date={"label": "Parent-teacher deadline", "month_day": "11-12", "kind": "deadline"}, now=T0)
    check("1.0.29 ownership: intake keeps a deadline that only contains a goal's word", out5["state"] == "disposed" and "note_annual_date" not in out5, out5)

    # -- the day a title names must be the day it is due; the greeting follows the hour ------------------------------------------------------------
    today, due = datetime(2026, 10, 29).date(), datetime(2026, 10, 30).date()  # Thursday, Friday
    check("1.0.29 day words: only the due day's own name, date, today or tomorrow suppresses the relative day (not any day word)",
          brief.names_day("Team sync Friday", due, today) and brief.names_day("Lunch Oct 30", due, today) and brief.names_day("Call tomorrow", due, today)
          and brief.names_day("Fri 30th", due, today) and not brief.names_day("Ring back, not Monday", due, today) and not brief.names_day("Pay on 3 Nov", due, today)
          and not brief.names_day("Plan Thursday", due, today) and brief.names_day("Plan today", today, today), None)
    at = lambda h: datetime(2026, 12, 28, h, tzinfo=UTC)  # noqa: E731  a Monday
    check("1.0.29 greeting: by the local hour it is written at, naming the weekday of that local day (a window that crossed midnight is written on the next day)",
          brief.heading("morning", "2026-12-27", at(8)) == "Good morning. Here's your Monday:" and brief.heading("morning", "2026-12-27", at(13)) == "Good afternoon. Here's your Monday:"
          and brief.heading("morning", "2026-12-27", at(18)) == "Good evening. Here's your Monday:" and brief.heading("morning", "2026-12-27") == "Good morning. Here's your Sunday:", None)

    # -- the rest of the findings rules ---------------------------------------------------------------------------------------------------------
    k3, c3, h3 = world(now=day + 7 * H)
    sync = commitments.add(k3, "chat:h:1", what="Team sync with Google Meet on Friday", due_at=day + D + 10 * H, timed=True, now=day)["id"]
    f = lambda text, **kw: {"text": text, "category": "goal", **kw}  # noqa: E731
    got = checkins.restated(k3, [f("The meet link moved"), f("Passport photo due Friday"), f("Team sync moved to 3 PM"), f("Team sync with Google Meet is happening"), f("Google today tomorrow tonight"), f("Team sync with Google Meet was cancelled"),
                                 f("Something new", ref=sync)], [sync], day + 7 * H)
    check("1.0.29 findings: with a ref it is a repeat; with none only two shared words apart from date words and no new number make it one (news survives)",
          [x["text"] for x in got] == ["The meet link moved", "Passport photo due Friday", "Team sync moved to 3 PM", "Google today tomorrow tonight", "Team sync with Google Meet was cancelled"], [x["text"] for x in got])
    return k
