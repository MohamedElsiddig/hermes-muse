"""Kernel acceptance part: v0.9.9 F5 Weekly plan (the code-only Week block of the morning Briefing, the Focus candidates and picks,
"focus 1 4 5", the Focus line through the week, the focus context of the live run)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v099_weekly(base):
    from hermes_muse.kernel import brief, checkins, commitments, companion, followups, loops

    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()  # a Thursday: weekday 3

    def world(name, prefs=None, job=False):
        (base / name).mkdir()
        clock = [day + 7 * H]
        host = FakeHost(lambda: clock[0])
        if job:
            host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        home = make_home(base / name, {"start_hour": 7, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None,
                                       "urgent_per_day": 5, "briefing": True, "briefing_live": False, "interactive": False, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), clock, host

    def at(k, clock, hour, d=0):
        clock[0] = day + d * D + hour * H
        k.tick()

    def morning(k, d):
        found = k.store.query("notice", natural_key=f"brief:{(datetime.fromtimestamp(day + d * D, UTC)).date().isoformat()}")
        return found[0]["payload"]["text"] if found else ""

    def fill(k):
        paid = commitments.add(k, "chat:w:1", what="Pay the synthetic rent", due_at=day - 2 * D, now=day - 3 * D)
        commitments.close(k, paid["id"], "done", day - D)
        bank = commitments.add(k, "chat:w:2", what="Call the synthetic bank", due_at=day - 2 * D, now=day - 3 * D)
        commitments.add(k, "chat:w:3", what="Book the synthetic dentist", due_at=day + D + 10 * H, now=day - D)
        late = goals.create(k, title="Late synthetic goal", criteria="c", now=day - D, by="user", session_id="s1")["goal_id"]
        goals.update(k, late, {"deadline": day - 3600}, by="user", now=day - D)
        soon = goals.create(k, title="Soon synthetic goal", criteria="c", now=day - D, by="user", session_id="s1")["goal_id"]
        goals.update(k, soon, {"deadline": day + 5 * D}, by="user", now=day - D)
        wait = goals.create(k, title="Waiting synthetic goal", criteria="c", now=day - D, by="user", session_id="s1")["goal_id"]
        goals.update(k, wait, {"waiting_user": True, "next_check_at": day + D}, by="user", now=day - D)
        loop, _ = loops.add(k, "chat:w:4", kind="waiting_on", what="Reply from Pat", quote="waiting on Pat", counterparty="Pat", now=day - D)
        return bank

    # -- the grammar -------------------------------------------------------------------------------------------------
    good = {"focus 1 4 5": [1, 4, 5], " Focus 2, 3 and 5. ": [2, 3, 5], "focus 1": [1], "FOCUS 1,2": [1, 2]}
    bad = ("focus", "focus please", "I will focus 1 4", "focus 1 4 5 then done", "1 done", "focus one", "", None, "focus " + "1 " * 40)
    check("v099 weekly parse: only a whole-message `focus` and numbers", all(followups.parse_focus(t) == v for t, v in good.items())
          and all(followups.parse_focus(t) == [] for t in bad), {str(t): followups.parse_focus(t) for t in (*good, *bad)})

    # -- the Week block on the plan day ----------------------------------------------------------------------------------
    k, clock, host = world("plan", {"briefing_weekly": 3})
    bank = fill(k)
    at(k, clock, 8)
    text = morning(k, 0)
    meta = k.store.meta("week_focus")
    titles = [brief.live_focus(k, r)[1] for r in meta["cands"]]
    check("v099 weekly: the plan day's morning Briefing has the Week block after the Store's sections, one notice, no model run",
          text.startswith("Good morning. Here's your Thursday:\n") and len([e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC]) == 1 and k.build_packet("checkin")["id"] is None
          and "\nDone in the last 7 days: 1 (Pay the synthetic rent)\n" in text and "\nSlipped: 2 (Call the synthetic bank; Late synthetic goal)\n" in text
          and "\nNext 7 days: " in text and "Fri 06 Nov: Book the synthetic dentist" in text, text)
    check("v099 weekly: up to 5 candidates in the design order (overdue commitment, goal deadlines, waiting goal, open loop); the first 3 are pre-picked and starred",
          titles == ["Call the synthetic bank", "Late synthetic goal", "Soon synthetic goal", "Waiting synthetic goal", "Reply from Pat"]
          and meta["refs"] == meta["cands"][:3] and meta["week"] == "2026-11-05" and meta["at"] == day + 8 * H
          and '\nFocus (reply "focus 1 4 5" to change; * is picked): *1 Call the synthetic bank; *2 Late synthetic goal; *3 Soon synthetic goal; '
              "4 Waiting synthetic goal; 5 Reply from Pat" in text, [titles, text])
    same = brief.week(k, day + 9 * H, k.tz(), 3)
    check("v099 weekly: building the text again the same day keeps the candidates and their numbers", k.store.meta("week_focus") == meta and same[-1].endswith("5 Reply from Pat"), same)

    # -- "focus 1 4 5" -------------------------------------------------------------------------------------------------------
    line = companion.numbered(k, "focus 1 4 5", day + 10 * H)
    after = k.store.meta("week_focus")
    check("v099 weekly: `focus 1 4 5` sets the picks by code (cands 1, 4, 5), keeps the candidates and the week, and answers one confirmation line",
          after["refs"] == [meta["cands"][i] for i in (0, 3, 4)] and after["cands"] == meta["cands"] and after["week"] == meta["week"]
          and line.startswith("[Muse follow-ups] Focus set: ") and '"Waiting synthetic goal"' in line and "Soon synthetic goal" not in line, line)
    refused = [companion.numbered(k, t, day + 10 * H) for t in ("focus 9", "focus 1 1", "focus 1 2 3 4", "focus 0")]
    check("v099 weekly: numbers out of range, repeated or more than 3 are refused with nothing changed", all("Nothing changed" in r for r in refused)
          and k.store.meta("week_focus") == after, refused)
    check("v099 weekly: a reply that is not whole-message `focus` is not handled here, and `1 done` still goes to the Follow-ups list",
          companion.numbered(k, "I will focus 1 4 5", day + 10 * H) is None and companion.numbered(k, "1 done", day + 10 * H) is None, None)
    fresh, fclock, fhost = world("noplan", {"briefing_weekly": 3})
    check("v099 weekly: with no plan `focus` is only a sentence (no hint) and writes nothing", companion.numbered(fresh, "focus 1", day + 8 * H) is None
          and fresh.store.meta("week_focus") is None, None)

    # -- the rest of the week ------------------------------------------------------------------------------------------------
    commitments.close(k, bank["id"], "done", day + 10 * H)
    at(k, clock, 8, d=1)
    friday = morning(k, 1)
    check("v099 weekly: the next day's morning Briefing has only `Focus:` with the picked titles still open (the closed one is dropped), no Week block",
          "\nFocus: Waiting synthetic goal; Reply from Pat" in friday and "Soon synthetic goal" not in friday and "Done in the last" not in friday
          and "Next 7 days" not in friday, friday)
    rows = brief.focus_rows(k, day + 2 * D)
    check("v099 weekly: the live run's context rows carry the live picks as checkin refs (a goal's slug) with titles; an open loop is never offered to a check-in",
          [r["title"] for r in rows] == ["Waiting synthetic goal"] and rows[0]["ref"] == k.store.get(after["refs"][1])["natural_key"]
          and not brief.focus_rows(k, day + 8 * D), rows)
    at(k, clock, 8, d=7)
    next_plan = k.store.meta("week_focus")
    check("v099 weekly: the same weekday a week on starts a new plan (new week id, new candidates, new pre-picks)",
          next_plan["week"] == "2026-11-12" and next_plan["at"] == day + 7 * D + 8 * H and "Late synthetic goal" in morning(k, 7), next_plan)

    # -- nothing changes when the weekday is not set (or not today) --------------------------------------------------------------
    for name, prefs in (("off", {}), ("other_day", {"briefing_weekly": 4})):
        o, oclock, ohost = world(name, prefs)
        fill(o)
        at(o, oclock, 8)
        got = morning(o, 0)
        check(f"v099 weekly {name}: the morning Briefing is the Store's sections only and no plan is kept", got.startswith("Good morning. Here's your Thursday:\n")
              and "On your list:" in got and "Next 7 days" not in got and "Focus" not in got and o.store.meta("week_focus") is None, got)

    # -- the live run: focus in its context, the Week block in the answered notice -------------------------------------------------
    lv, lclock, lhost = world("live", {"briefing_weekly": 3, "briefing_live": True, "briefing_time": "08:00"}, job=True)
    fill(lv)
    at(lv, lclock, 8)
    got = lv.build_packet("checkin")
    lv.submit(got["id"], [{"slot_ref": got["items"][0]["ref"], "verdict": "send", "sources": ["mail:work"],
                           "findings": [{"text": "The synthetic report is ready.", "category": "goal"}]}])
    note = lv.store.query("notice", natural_key="brief:2026-11-05")
    lv_text = note[0]["payload"]["text"] if note else ""
    check("v099 weekly live: the answered Briefing carries the Week block before the live part, once", len(note) == 1 and "\nNext 7 days: " in lv_text
          and lv_text.index("Focus (reply") < lv_text.index("I also checked") and lv_text.count("Focus (reply") == 1, lv_text)
    lclock[0] = day + 1 * D + 8 * H
    lv.tick()
    nxt = lv.build_packet("checkin")
    ctx = nxt.get("context") or {}
    check("v099 weekly live: the next day's live packet has `focus` rows (ref, title) for the picks, and the context lists include it for forget/clip",
          [r["title"] for r in ctx.get("focus", ())] == ["Call the synthetic bank", "Late synthetic goal", "Soon synthetic goal"]
          and "focus" in checkins.CONTEXT_LISTS and checkins.clipped({"context": ctx})["focus"] == [{"ref": r["ref"]} for r in ctx["focus"]], ctx)
    check("v099 weekly live: a focus ref is a context ref a finding may cite and `live` knows (commitment, goal)",
          ctx.get("focus") and all(checkins.live(lv, r["ref"]) for r in ctx["focus"]), None)
    # -- review fixes: a Sensitive title never reaches the run, forget drops the pick -----------------------------------------------
    from hermes_muse.kernel import records
    now = day + 1 * D + 9 * H
    sv, sclock, _ = world("sens", {"briefing_weekly": 3, "briefing_live": True, "briefing_time": "08:00"}, job=True)
    fill(sv)
    at(sv, sclock, 8)
    sv.submit((g := sv.build_packet("checkin"))["id"], [{"slot_ref": g["items"][0]["ref"], "verdict": "nothing"}])
    page = sv.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "bank.md").write_text("# Bank Teller\nSensitive: yes\n", encoding="utf-8")
    sclock[0] = day + 1 * D + 8 * H
    sv.tick()
    rows = (sv.build_packet("checkin").get("context") or {}).get("focus", [])
    check("v099 weekly live: a focus title naming a Sensitive page's person is left out of the run's context",
          len(rows) == 2 and all("bank" not in r["title"].lower() for r in rows), rows)
    ref = next(r["ref"] for r in brief.focus_rows(lv, now) if r["ref"].startswith("commitment:"))
    gone = ref.split(":", 1)[1]
    records.forget(lv, lv.store.get(gone), now=now)
    check("v099 weekly forget: the forgotten commitment is no longer a Focus pick (IDs only) and the other picks stay",
          gone not in lv.store.meta("week_focus")["refs"] and len(lv.store.meta("week_focus")["refs"]) == 2
          and all(r["ref"] != ref for r in brief.focus_rows(lv, now)), lv.store.meta("week_focus"))
    return lv
