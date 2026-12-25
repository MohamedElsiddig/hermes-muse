"""Kernel acceptance part: v0.9.9 F6 calendar guard (the three rules, declined and private meetings, the Calendar line of the
evening or morning Briefing, the switch). Synthetic data only; rows come from patrol `observe`."""
from kernel._common import *  # noqa: E402,F401,F403


def part_calendar_guard(base):
    from hermes_muse import surface
    from hermes_muse.kernel import brief, meetings
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES

    day = datetime(2026, 10, 30, tzinfo=UTC).timestamp()  # tomorrow, as seen from T0 (a Thursday morning)
    n = [0]

    def world(prefs=None):
        n[0] += 1
        clock = [T0]
        (base / f"w{n[0]}").mkdir()
        home = make_home(base / f"w{n[0]}", {"start_hour": 7, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None,
                                             "urgent_per_day": 5, "calendar_guard": True, "subscription_discovery": False, **(prefs or {})})  # on by default since 1.0.5
        return Kernel(home, adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0]), clock

    def see(k, events, source="calendar:work"):
        pk = k.build_packet("patrol", T0)
        items = [{"title": t, "upstream_id": eid + "@r", "event": {"id": eid, "start": day + s * 60, "end": day + e * 60, "attendees": 3,
                                                                     "external": ext, "response": resp}}
                 for eid, t, s, e, ext, resp in events]
        k.observe(pk["id"], source, items, now=T0)
        k.submit(pk["id"], [], T0)

    def guard(k, d=0):
        return meetings.guard(k, day + d * D, day + (d + 1) * D)

    def ev(eid, start, end, ext=0, resp="accepted", title=None):  # start and end in minutes after midnight
        return (eid, title or f"Meeting {eid}", start, end, ext, resp)

    def scene(*events, **prefs):
        k, _ = world(prefs)
        see(k, list(events))
        return k, guard(k)

    # -- the switch: nothing is asked for, kept or said while it is off ---------------------------------------------------------
    off = Kernel(make_home(base / "off", {"subscription_discovery": False}), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    on = world()[0]
    check("F6 default off: `calendar_guard` is a preference (default false, Dashboard-editable, in the chat schema) and the patrol context lists `event` only with it on",
          DEFAULT_PREFERENCES["calendar_guard"] is False and "calendar_guard" in surface.PREFERENCES_UI
          and "calendar_guard" in surface.MAIN["preferences"][2]["properties"]
          and "capture" not in off.build_packet("patrol", T0)["context"] and on.build_packet("patrol", T0)["context"]["capture"] == ["event"], None)
    k_off, _ = world({"calendar_guard": False})
    see(k_off, [ev("a", 600, 660, ext=1), ev("b", 630, 690)])
    check("F6 off: no row is kept and guard says nothing", k_off.store.query("meeting") == [] and guard(k_off) is None, None)
    k_prep, _ = world({"calendar_guard": False, "meeting_prep": True})
    see(k_prep, [ev("a", 600, 660, ext=1), ev("b", 630, 690)])
    check("F6 off with rows kept for meeting prep: guard still says nothing, and the evening Briefing has no Calendar line",
          len(k_prep.store.query("meeting")) == 2 and guard(k_prep) is None
          and not any(s.startswith("Calendar") for s in brief.sections(k_prep, day - 4 * H, k_prep.tz(), "evening", [])), None)

    # -- the rules -------------------------------------------------------------------------------------------------------------
    k, line = scene(ev("a", 840, 900, title="Budget"), ev("b", 870, 930, title="Hiring"))
    check("F6 overlap of 5 minutes or more: names both meetings and the time the second starts",
          line == "two meetings overlap at 14:30: \u201cBudget\u201d and \u201cHiring\u201d", line)
    check("F6 an overlap of 4 minutes is not one (25-minute meetings are not important); neither is a pair with a 10-minute gap",
          scene(ev("a", 840, 865), ev("b", 861, 886))[1] is None and scene(ev("a", 840, 860), ev("b", 870, 890))[1] is None, None)
    line = scene(ev("a", 540, 595), ev("b", 600, 655), ev("c", 659, 690))[1]
    check("F6 three meetings with gaps under 10 minutes: one line with the span", line == "3 meetings back to back from 09:00 to 11:30", line)
    check("F6 a gap of exactly 10 minutes breaks the run", scene(ev("a", 540, 560), ev("b", 565, 585), ev("c", 595, 615))[1] is None, None)
    line = scene(ev("a", 540, 630), ev("b", 635, 725))[1]
    check("F6 two meetings that leave no break for 3 hours or more: the hours and the start", line == "3 hours of meetings without a break from 09:00", line)
    line = scene(ev("a", 540, 600), ev("b", 605, 700))[1]
    check("F6 two meetings under 3 hours are no long run (only the prep rule speaks, as b is important)", line == "only 5 min free before \u201cMeeting b\u201d at 10:05", line)
    line = scene(ev("a", 780, 800, title="Standup"), ev("b", 810, 870, title="Board"))[1]
    check("F6 an important meeting (60 internal minutes) that another ends 10 minutes before: no time to prepare",
          line == "only 10 min free before \u201cBoard\u201d at 13:30", line)
    check("F6 15 minutes free is enough, and a short internal meeting is not important so nothing is said",
          scene(ev("a", 780, 795), ev("b", 810, 870))[1] is None and scene(ev("a", 780, 800), ev("b", 810, 830))[1] is None, None)
    check("F6 an outside guest makes even a 20-minute meeting important", "only 5 min free before" in scene(ev("a", 780, 805), ev("b", 810, 830, ext=2))[1], None)
    line = scene(ev("a", 540, 600), ev("b", 600, 660), ev("c", 660, 720), ev("d", 840, 900), ev("e", 850, 910))[1]
    check("F6 findings join with semicolons: the overlap, then the run (whose later meetings are not also told they leave no time)",
          line == "two meetings overlap at 14:10: \u201cMeeting d\u201d and \u201cMeeting e\u201d; 3 meetings back to back from 09:00 to 12:00", line)
    line = scene(ev("p", 540, 600), ev("q", 570, 630), ev("r", 700, 760), ev("s", 730, 790), ev("t", 840, 900), ev("u", 870, 930),
                 ev("v", 1000, 1060), ev("w", 1030, 1090))[1]
    check("F6 at most three findings are told, then a count of the rest", line.count("; ") == 3 and line.endswith("; +1 more"), line)

    # -- who is left out --------------------------------------------------------------------------------------------------------
    k, _ = world()
    see(k, [ev("a", 840, 900), ev("b", 870, 930)])
    check("F6 two overlapping meetings are found", guard(k) is not None, None)
    see(k, [ev("b", 870, 930, resp="declined")])
    check("F6 declining one removes the finding (its row is cancelled)", guard(k) is None and sorted(r["state"] for r in k.store.query("meeting")) == ["cancelled", "upcoming"], None)
    k, _ = world()
    see(k, [ev("a", 840, 900), ev("b", 870, 930)])
    k2, _ = world()
    see(k2, [ev("a", 840, 900, title="Lunch with Secretia Voss"), ev("b", 870, 930, title="Sync")])
    (k2.home / "muse" / "memory" / "people").mkdir(parents=True)
    (k2.home / "muse" / "memory" / "people" / "secretia.md").write_text("# Secretia Voss\nSensitive: yes\n", encoding="utf-8")
    check("F6 a meeting whose title names a person on a Sensitive page is never named, even when the page became Sensitive after it was kept",
          guard(k2) is None, guard(k2))
    k3 = world()[0]
    see(k3, [ev("a", 840, 900), ev("b", 870, 930)])
    check("F6 only the meetings of the asked day count: tomorrow's pair is not today's, and the next day is empty",
          guard(k3, -1) is None and guard(k3, 1) is None and guard(k3) is not None, None)
    rows = k3.store.query("meeting")
    check("F6 the rows hold counts and times only: no attendee names, no location", all(set(r["payload"]) >= {"attendees", "external"}
          and not {"location", "names", "attendee_names"} & set(r["payload"]) for r in rows), rows[0]["payload"])
    before = [(r["id"], r["version"]) for r in rows]
    guard(k3)
    check("F6 guard writes nothing", before == [(r["id"], r["version"]) for r in k3.store.query("meeting")], None)

    # -- the Briefing -----------------------------------------------------------------------------------------------------------
    pair = [ev("a", 840, 900, title="Budget"), ev("b", 870, 930, title="Hiring")]
    k, clock = world({"briefing": True, "briefing_live": False, "briefing_evening": "20:00"})
    see(k, pair)
    clock[0] = T0 + 10 * H  # 20:00 the evening before
    k.tick()
    notes = [e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC]
    text = notes[0]["payload"]["text"] if notes else ""
    check("F6 the evening Briefing is made of the Calendar line alone when nothing else is due; it is a plain Briefing notice",
          len(notes) == 1 and notes[0]["natural_key"] == "briefing:2026-10-29:evening"
          and text == "Heads-up for tomorrow — 2026-10-29\nCalendar: Two meetings overlap at 14:30: \u201cBudget\u201d and \u201cHiring\u201d", text)
    k, clock = world({"briefing": True, "briefing_live": False, "briefing_evening": "20:00", "calendar_guard": False, "meeting_prep": True})
    see(k, pair)
    clock[0] = T0 + 10 * H
    k.tick()
    check("F6 with the switch off the same evening has nothing to say and sends nothing", not [e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC], None)
    k, clock = world({"briefing": True, "briefing_live": False})
    pk = k.build_packet("patrol", T0)
    k.observe(pk["id"], "calendar:work", [{"title": "Standup", "upstream_id": "s@r", "event": {"id": "s", "start": T0 + 2 * H, "end": T0 + 3 * H, "attendees": 2,
                                                                                         "external": 0, "response": "accepted"}},
                                          {"title": "Review", "upstream_id": "r@r", "event": {"id": "r", "start": T0 + 150 * 60, "end": T0 + 4 * H, "attendees": 2,
                                                                                         "external": 0, "response": "accepted"}}], now=T0)
    lines = brief.sections(k, T0, k.tz(), "morning", [])
    check("F6 without an evening slot the morning Briefing carries today's Calendar line (meetings from now on)",
          lines and lines[-1] == "Calendar: Two meetings overlap at 12:30: \u201cStandup\u201d and \u201cReview\u201d", lines)
    k, clock = world({"briefing": True, "briefing_live": False, "briefing_evening": "20:00"})
    pk = k.build_packet("patrol", T0)
    k.observe(pk["id"], "calendar:work", [{"title": "Standup", "upstream_id": "s@r", "event": {"id": "s", "start": T0 + 2 * H, "end": T0 + 3 * H, "attendees": 2,
                                                                                         "external": 0, "response": "accepted"}},
                                          {"title": "Review", "upstream_id": "r@r", "event": {"id": "r", "start": T0 + 150 * 60, "end": T0 + 4 * H, "attendees": 2,
                                                                                         "external": 0, "response": "accepted"}}], now=T0)
    check("F6 with an evening slot the morning Briefing leaves the Calendar to it", not any(s.startswith("Calendar") for s in brief.sections(k, T0, k.tz(), "morning", [])), None)
    return k
