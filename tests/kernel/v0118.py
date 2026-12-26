"""Kernel acceptance part: 1.0.18 (ready packs: `in_person` on observed events, the in-person lead, `related`, the trip and bill packs on the existing
prep paths, the facts guard and the plain fallback on each, PACK_DAILY, pack_depth). Synthetic data only; every time is relative to the test clock."""
import re

from kernel._common import *  # noqa: E402,F401,F403


def part_v0118(base):
    from hermes_muse.kernel import checkins, commitments, companion, day, loops, meetings, packs, subscriptions as subs
    from hermes_muse.kernel.common import one

    n = [0]
    DAY = datetime(2026, 10, 30, tzinfo=UTC).timestamp()  # tomorrow as seen from T0 (a Thursday)
    clock = [T0]
    LEAK = re.compile(r"facts|prep|muse-|pack|depth|Sources|From your|[a-z_]+:[0-9a-f]{8,}|\b[0-9a-f]{12,}\b|^\w+:", re.M)  # ids, enum names, labels, stiff headers

    def world(prefs=None, tools=None):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, "travel": True, "renewals": True, "subscriptions": True, "subscription_discovery": False,
                                             "meeting_prep": True, "meeting_capture": True, "interactive": True, **(prefs or {})})
        if tools:
            (home / "muse" / "TOOLS.md").write_text(tools, encoding="utf-8")
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host

    def packet(k, job="patrol"):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], clock[0])
        return k.build_packet(job, clock[0])

    def see(k, items, source="calendar:work"):
        pk = packet(k)
        k.observe(pk["id"], source, items, now=clock[0])
        return pk

    def event(eid, title, start, mins=45, **more):
        return {"title": title, "upstream_id": eid + "@r1", "event": {"id": eid, "start": start, "end": start + mins * 60, "attendees": 1, "external": 0, "response": "accepted", **more}}

    def meeting_item(k):
        got = packet(k)
        return got, next((i for i in got["items"] if i["kind"] == "meeting"), None)

    def at(t):
        clock[0] = t
        return t

    # -- in_person is a boolean on the observed event, kept only when true --------------------------------------------------------------------------
    k, host = world()
    see(k, [event("e1", "Dentist", T0 + 5 * H, in_person=True), event("e2", "Call with Sam", T0 + 6 * H), event("e3", "Lunch", T0 + 7 * H, in_person=False)])
    rows = {e["payload"]["title"]: e["payload"] for e in k.store.query("meeting")}
    check("1.0.18 in_person: kept as true only (a place is never asked for or kept); absent or false leaves the row as before",
          rows["Dentist"].get("in_person") is True and "in_person" not in rows["Call with Sam"] and "in_person" not in rows["Lunch"], rows)
    try:
        see(k, [event("e4", "Bad", T0 + 8 * H, in_person="yes")])
        bad = None
    except ValueError as exc:
        bad = str(exc)
    check("1.0.18 in_person: a non-boolean is an error that names the field", bad and "in_person" in bad and "true or false" in bad, bad)
    see(k, [event("e1", "Dentist", T0 + 5 * H, in_person=False)])
    check("1.0.18 in_person: a later read that says it is not in person clears it", one(k.store, "meeting", store_key(k, "e1"))["payload"].get("in_person") is False, None)

    # -- the lead: 3 hours to 90 minutes before, plus the evening before an early start -------------------------------------------------------------
    def offered_at(events, t):
        k, host = world()
        see(k, events)
        at(t)
        return [i["title"] for i in packet(k)["items"] if i["kind"] == "meeting"]

    start = T0 + 5 * H  # 15:00 today; a 20-minute meeting with no guest is not important, so only its pack lead can offer it
    clinic = [event("e1", "Dr. Ruiz at Elm Street", start, mins=20, in_person=True), event("e2", "Quick call", start + H, mins=20)]
    seen = {label: offered_at(clinic, start - off) for label, off in (("4h", 4 * H), ("3h", 3 * H), ("2h", 2 * H), ("90m", 90 * 60), ("80m", 80 * 60))}
    check("1.0.18 lead: an in-person meeting is offered from 3 h to 90 min before the start, not at 4 h or 80 min; a short call that is not in person never",
          seen == {"4h": [], "3h": ["Dr. Ruiz at Elm Street"], "2h": ["Dr. Ruiz at Elm Street"], "90m": ["Dr. Ruiz at Elm Street"], "80m": []}, seen)
    early = [event("e1", "Notary on Elm Street", DAY + 9 * H, mins=20, in_person=True), event("e2", "Noon visit", DAY + 12 * H, mins=20, in_person=True)]
    evening = {label: offered_at(early, T0 + off) for label, off in (("17:00", 7 * H), ("19:00", 9 * H), ("23:30", 13 * H + 30 * 60))}
    check("1.0.18 lead: a start before 10:00 is also offered in the evening before (18:00 to 23:00); a later start is not",
          evening == {"17:00": [], "19:00": ["Notary on Elm Street"], "23:30": []}, evening)

    # -- the pack item: related, depth, maps; one end to end per path ---------------------------------------------------------------------------------
    def related_world(tools=None):
        k, host = world(tools=tools)
        host.add("chat", "user", "Dr. Ruiz said to bring the insurance card to Elm Street", T0 - H)
        host.add("chat", "user", "What a nice day", T0 - H)
        commitments.add(k, "chat:r", what="Send the forms to Dr. Ruiz at Elm Street", due_at=DAY + 15 * H, now=T0 - H)
        see(k, [event("e1", "Dr. Ruiz at Elm Street", T0 + 5 * H, mins=20, in_person=True)])
        return k, host

    k, host = related_world()
    at(T0 + 2 * H)
    got, item = meeting_item(k)
    texts = [r["text"] for r in item["related"]]
    check("1.0.18 pack: the item says it is a pack with its depth, a maps flag (no route in TOOLS.md, so false) and the day around it",
          item["pack"] == "meeting" and item["depth"] == "full" and item["maps"] is False and "day" in got["context"]["pack"] and "weather_context" in got["context"]["pack"], item)
    check("1.0.18 related: what the user already holds about the same thing (own message, open reminder) is listed, ranked only, at most 5; an unrelated message is not",
          any("insurance card" in t for t in texts) and any("forms" in t for t in texts) and not any("nice day" in t for t in texts) and len(texts) <= 5, texts)
    k2, _ = related_world(tools="## Maps\nUse the maps app for the drive time and traffic.\n")
    at(T0 + 2 * H)
    check("1.0.18 maps: a route named in TOOLS.md turns the flag on (without one a drive time is never offered)", meeting_item(k2)[1]["maps"] is True, None)
    k, host = related_world()
    at(T0 + 2 * H)
    pk = packet(k)
    item = next(i for i in pk["items"] if i["kind"] == "meeting")
    held = bool(item["related"]) and "pack" in pk["context"]
    k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": "skip"}], clock[0])
    left = k.store.get(pk["id"])["payload"]
    check("1.0.18 clip: related text and the pack's day are in the issued packet and gone from it once it is answered",
          held and not any("related" in i for i in left["items"]) and "pack" not in left["context"], left["items"])

    # meeting pack end to end: the pack goes with its time; one that lost it, or shows an id, is the plain heads-up
    def meeting_answer(k, got, item, text, **r):
        return k.submit(got["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "text": text, **r}])[0]

    good = "Your 3:00 pm with Dr. Ruiz at Elm Street: leave by 2:30 and bring your insurance card, they asked for it last time. Want a reminder at 2:15?"
    k, host = related_world()
    at(T0 + 2 * H + 40 * 60)  # 12:40, an in-person start at 15:00 is 140 minutes away
    got, item = meeting_item(k)
    out = meeting_answer(k, got, item, good)
    note = k.store.get(out["notice"])["payload"]
    check("1.0.18 meeting pack: a reworded pack that keeps the start time goes as the model wrote it, marked a pack and as holding an offer for the buttons",
          out["result"] == "drafted" and note["text"].startswith("Your 3:00 pm with Dr. Ruiz") and note["pack"] == "meeting" and note["offers"] is True and packs.room(k, clock[0]), out)
    k, host = related_world()
    at(T0 + 2 * H + 40 * 60)
    got, item = meeting_item(k)
    out = meeting_answer(k, got, item, "Leave early, parking is hard there. Want a reminder?")
    note = k.store.get(out["notice"])["payload"]
    plain = note["text"]
    check("1.0.18 meeting pack fallback: a pack that lost the start time is replaced by a plain line with the title, the day and the time, no id or label, and the reason is logged",
          note["text"] == "\u201cDr. Ruiz at Elm Street\u201d is today at 15:00." and not LEAK.search(plain) and "pack" not in note and "offers" not in note
          and "prep_fallback:facts" in [d["reason"] for d in candidates_of(k, item["ref"])], [out, note.get("text")])
    k, host = related_world()
    at(T0 + 2 * H + 40 * 60)
    got, item = meeting_item(k)
    out = meeting_answer(k, got, item, f"At 15:00 ({item['ref']}) leave by 14:30. Want a reminder?")
    check("1.0.18 meeting pack fallback: an id of the packet in the text also sends the plain heads-up", k.store.get(out["notice"])["payload"]["text"].startswith("\u201cDr. Ruiz"), out)
    k, host = related_world()
    at(T0 + 2 * H + 40 * 60)
    got, item = meeting_item(k)
    out = meeting_answer(k, got, item, "At 15:00 I've already booked you a cab. Want a reminder?")
    check("1.0.18 meeting pack fallback: a claim to have done something is refused (read-only) and the plain heads-up goes", k.store.get(out["notice"])["payload"]["text"].startswith("\u201cDr. Ruiz"), out)

    # a meeting that is not a pack keeps its old text rules: no time needed, no window change
    k, host = world()
    see(k, [{"title": "Board sync", "upstream_id": "b@r1", "event": {"id": "b", "start": T0 + 3 * H, "end": T0 + 4 * H, "attendees": 4, "external": 1, "response": "accepted"}}])
    at(T0 + 3 * H - 60 * 60)
    got, item = meeting_item(k)
    out = meeting_answer(k, got, item, "Agenda: the numbers and hiring.")
    check("1.0.18 regression: an important meeting that is not in person is prepped in its 75 to 20 minute window with no pack fields and no time required",
          item and "pack" not in item and out["result"] == "drafted" and k.store.get(out["notice"])["payload"]["text"] == "Agenda: the numbers and hiring.", [item, out])

    k, host = world()
    for i in range(60):
        host.add("chat", "user", f"Message {i:02d} about Dr. Ruiz at Elm Street", T0 - 2 * H + i * 60)
    check("1.0.18 related: with more than 50 matching messages the five returned are the newest",
          [r["text"][:10] for r in packs.related(k, "Dr. Ruiz at Elm Street", T0)] == [f"Message {i}" for i in (59, 58, 57, 56, 55)], packs.related(k, "Dr. Ruiz at Elm Street", T0))
    # an in-person meeting that came in late is prepped the old way; the cap is a number of slots, not a switch
    for label, ext, expect in (("important", 1, True), ("not important", 0, False)):
        k, host = world()
        see(k, [event("l1", "Dr. Ruiz at Elm Street", T0 + 5 * H, mins=20, in_person=True, external=ext)])
        at(T0 + 5 * H - 70 * 60)  # added at 80 minutes: the pack lead is over, the old window opens at 75
        got = meeting_item(k)[1]
        check(f"1.0.18 late: an in-person meeting ({label}) added 80 min before is " + ("prepped in the old 75 to 20 minute window with no pack fields" if expect else "not offered (no pack window, not important)"),
              bool(got) is expect and (not got or "pack" not in got), got)
    k, host = world()
    see(k, [event("s0", "Dr. Ruiz at Elm Street", T0 + 5 * H, mins=20, in_person=True), event("s1", "Board visit", T0 + 5 * H + 60, mins=20, in_person=True, external=1),
            event("s2", "Quick visit", T0 + 5 * H + 120, mins=20, in_person=True)])
    for _ in range(2):
        packs.count(k, T0)
    at(T0 + 2 * H + 10 * 60)
    got, got_item = meeting_item(k)
    items = {i["title"]: i for i in got["items"] if i["kind"] == "meeting"}
    check("1.0.18 cap: with one pack left the first meeting gets it (full, max_reads 8); the others get none (an important one waits for its old window, an unimportant one is dropped)",
          set(items) == {"Dr. Ruiz at Elm Street"} and items["Dr. Ruiz at Elm Street"]["pack"] == "meeting" and items["Dr. Ruiz at Elm Street"]["max_reads"] == 8
          and got["context"]["pack"]["max_reads"] == 8 and k.store.meta(packs.COUNTS) == {"2026-10-29": 3}, [sorted(items), k.store.meta(packs.COUNTS)])
    at(T0 + 5 * H + 60 - 70 * 60)
    later = {i["title"]: i for i in packet(k)["items"] if i["kind"] == "meeting"}
    check("1.0.18 cap: the important one is then the plain important-meeting prep in its 75 to 20 minute window, still no pack", set(later) == {"Board visit"} and "pack" not in later["Board visit"], later)

    # -- PACK_DAILY: three full packs a day, then the lighter path it was --------------------------------------------------------------------------------
    k, host = world()
    see(k, [event(f"p{i}", f"Visit number {i}", T0 + 5 * H + i * 60, mins=20, in_person=True) for i in range(4)])
    at(T0 + 2 * H + 10 * 60)
    first = [i for i in packet(k)["items"] if i["kind"] == "meeting"]
    second = [i for i in packet(k)["items"] if i["kind"] == "meeting"]
    check("1.0.18 cap: three full packs a day (the packet takes three), and a fourth in-person meeting that is not important gets none (the three keep their second offer)",
          len(first) == 3 and all(i["pack"] == "meeting" and i["depth"] == "full" for i in first) and not packs.room(k, clock[0]) and "Visit number 3" not in [i["title"] for i in second], [len(first), [i["title"] for i in second]])
    k, host = world()
    for _ in range(3):
        packs.count(k, T0)
    see(k, [event("g1", "Board visit", T0 + 5 * H, mins=60, external=1, in_person=True)])
    at(T0 + 5 * H - 60 * 60)
    item = meeting_item(k)[1]
    check("1.0.18 cap: with the day's packs spent an important in-person meeting is prepped the old way (75 to 20 minutes before, no pack fields)", item and "pack" not in item, item)

    # -- the trip pack: the evening before a departure, on the existing dated reminder ------------------------------------------------------------------
    def trip_world(spent=0):
        k, host = world()
        for _ in range(spent):
            packs.count(k, DAY - 6 * H)
        host.add("chat", "user", "Remember the Lisbon flight boarding pass", T0 - H)
        see(k, [{"title": "Flight to Lisbon", "upstream_id": "t1", "dated": {"type": "departure", "at": DAY + 7 * H}}], source="mail:work")
        at(DAY - 6 * H + 5 * 60)  # 18:05 the evening before
        k.tick()
        notice = next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.DATES_TOPIC)
        return k, host, notice

    def run(k, text=None, verdict="send"):
        checkins.prep_tick(k, clock[0])
        got = k.build_packet("checkin", clock[0])
        item = got["items"][0]
        return got, item, k.submit(got["id"], [{"slot_ref": item["ref"], "verdict": verdict, **({"text": text} if text else {})}], now=clock[0])[0]

    k, host, notice = trip_world()
    plain = notice["payload"]["text"]
    checkins.prep_tick(k, clock[0])
    got = k.build_packet("checkin", clock[0])
    item, ctx = got["items"][0], got["context"]
    check("1.0.18 trip pack: the evening-before departure notice is requested as a full trip pack: depth, related, the day around it, maps and weather flags, up to 10 reads; one pack is counted",
          item["pack"] == "trip" and item["depth"] == "full" and "related" in item and ctx["max_reads"] == 10 and "day" in ctx and ctx["maps"] is False and "weather_context" in ctx
          and any(r["kind"] == "departure" for r in ctx["day"]) and k.store.meta(packs.COUNTS) == {"2026-10-29": 1}, [item, ctx.get("max_reads"), k.store.meta(packs.COUNTS)])
    pack_text = "Tomorrow you fly to Lisbon at 07:00, so leave for the airport by 05:00. Take your passport and the boarding pass from the mail. Want a reminder at 04:30?"
    out = k.submit(got["id"], [{"slot_ref": item["ref"], "verdict": "send", "text": pack_text}], now=clock[0])[0]
    after = k.store.get(notice["id"])["payload"]
    check("1.0.18 trip pack: a reworded pack that keeps the departure time replaces the plain text, is marked a trip pack and holds an offer for the buttons",
          out["result"] == "prepared" and after["text"] == pack_text and after["pack"] == "trip" and after["offers"] is True and not LEAK.search(after["text"]), [out, after.get("prep")])
    k, host, notice = trip_world()
    plain = notice["payload"]["text"]
    got, item, out = run(k, "Your flight to Lisbon is next week, so no rush. Take your passport. Want a reminder?")
    after = k.store.get(notice["id"])["payload"]
    check("1.0.18 trip pack fallback: a pack that lost the 07:00 departure goes as the plain reminder, which reads plainly (no id, enum name or label), and the reason is `facts`",
          out["result"] == "fallback" and out["why"] == "facts" and after["text"] == plain and not LEAK.search(plain) and "pack" not in after
          and "prep_fallback:facts" in [d["reason"] for d in candidates_of(k, notice["id"])], [out, plain])
    k, host, notice = trip_world()
    check("1.0.18 trip: the reminder names the departure clock time (a pack must keep it), and a pack that drops it falls back",
          "at 07:00:" in plain and not checkins.facts_kept(plain, "Your flight to Lisbon is tomorrow, so leave early. Want a reminder?")
          and checkins.facts_kept(plain, "Tomorrow's flight to Lisbon leaves at 7 am. Want a reminder?"), plain)
    k, host, notice = trip_world()
    got, item, out = run(k, f"Leave by 05:00 for the 07:00 flight ({item_id(k, notice)}). Want a reminder?")
    check("1.0.18 trip pack fallback: an id in the pack text sends the plain reminder too", out["result"] == "fallback" and out["why"] == "facts", out)
    k, host, notice = trip_world(spent=3)
    got = k.build_packet("checkin", clock[0])
    check("1.0.18 cap: with the day's packs spent a trip is the light prep (one read, no day or related), and it spends no pack",
          got["items"][0]["depth"] == "light" and got["context"]["max_reads"] == 1 and "related" not in got["items"][0] and "day" not in got["context"]
          and k.store.meta(packs.COUNTS) == {"2026-10-29": 3}, [got["items"][0], got["context"].get("max_reads")])
    k, host = world({"interactive": False})
    host.add("chat", "user", "x", T0)
    see(k, [{"title": "Flight to Lisbon", "upstream_id": "t1", "dated": {"type": "departure", "at": DAY + 7 * H}}], source="mail:work")
    at(DAY - 6 * H + 5 * 60)
    k.tick()
    check("1.0.18 regression: with interactive off no pack is requested and the plain reminder stays", checkins.prep_tick(k, clock[0]) == 0, None)
    k, host, notice = trip_world()
    at(DAY - 6 * H + 5 * 60)
    at(DAY + 4 * H + 5 * 60)
    k.tick()
    ontime = [e for e in k.store.query("notice") if e["payload"].get("on_time") and e["payload"].get("topic") == notifier.DATES_TOPIC]
    check("1.0.18 trip pack: the exact-time departure reminder (3 h before) is not a pack (one pack per trip, the evening before)",
          ontime and _pack_of(k, ontime[0]) is None, [e["payload"].get("text") for e in ontime])

    # -- the bill pack: a subscription renewal, one light read ----------------------------------------------------------------------------------------------
    def bill_world():
        k, host = world()
        subs.add(k, {"name": "Netflix", "amount": "15.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2026-10-30"}, source="chat", now=T0)
        subs.tick(k, T0)
        return k, next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.SUBSCRIPTIONS_TOPIC)

    k, notice = bill_world()
    checkins.prep_tick(k, T0)
    got = k.build_packet("checkin", T0)
    item = got["items"][0]
    check("1.0.18 bill pack: a renewal notice is a bill pack of depth light: one read, no day, related or pack count",
          item["pack"] == "bill" and item["depth"] == "light" and got["context"]["max_reads"] == 1 and "day" not in got["context"] and "related" not in item
          and k.store.meta(packs.COUNTS) is None, [item, got["context"].get("max_reads")])
    text = "Netflix renews tomorrow for USD 15.99 and the card ends 4242 as before. Want me to remind you tonight?"
    out = k.submit(got["id"], [{"slot_ref": item["ref"], "verdict": "send", "text": text}], now=T0)[0]
    after = k.store.get(notice["id"])["payload"]
    check("1.0.18 bill pack: a reworded bill that keeps the amount and the day goes, holding an offer for the buttons (a bill is not rated into depth)",
          out["result"] == "prepared" and after["text"] == text and after["offers"] is True and "pack" not in after, [out, after.get("prep")])
    k, notice = bill_world()
    plain = notice["payload"]["text"]
    checkins.prep_tick(k, T0)
    got = k.build_packet("checkin", T0)
    out = k.submit(got["id"], [{"slot_ref": got["items"][0]["ref"], "verdict": "send", "text": "Netflix renews tomorrow for USD 14.99. Keep it?"}], now=T0)[0]
    check("1.0.18 bill pack fallback: a changed amount sends the plain renewal text, which reads plainly",
          out["result"] == "fallback" and out["why"] == "facts" and k.store.get(notice["id"])["payload"]["text"] == plain and not LEAK.search(plain), [out, plain])

    # -- pack_depth: two bad ratings on one kind in 30 days make it a light prep for 30 days ---------------------------------------------------------------------
    def rate(k, kind, i, value, t):
        made = notifier.draft(k, text=f"A heads-up {kind} {i}.", priority="ordinary", title="t", topic=notifier.DATES_TOPIC, kind="tell",
                              notice_key=f"x:{kind}:{i}", extra={"pack": kind}, now=t)
        records.feedback(k, k.store.get(made["id"]), value, now=t)

    k, host = world()
    rate(k, "trip", 1, "not_useful", T0)
    check("1.0.18 depth: one bad rating does not change the depth", packs.depth(k, "trip", T0) == "full", k.store.meta(packs.DEPTH))
    rate(k, "trip", 2, "stop", T0 + 60)
    check("1.0.18 depth: a second one makes trips a light prep for 30 days, then full again; meetings are their own kind",
          packs.depth(k, "trip", T0 + 120) == "light" and packs.depth(k, "trip", T0 + 31 * D) == "full" and packs.depth(k, "meeting", T0 + 120) == "full", k.store.meta(packs.DEPTH))
    rate(k, "meeting", 1, "useful", T0 + 70)
    check("1.0.18 depth: a useful rating counts for nothing", packs.depth(k, "meeting", T0 + 120) == "full", k.store.meta(packs.RATED))
    rate(k, "trip", 3, "not_useful", T0 + 40 * D)
    check("1.0.18 depth: ratings older than 30 days do not add up (one new bad rating after 40 days leaves full)", packs.depth(k, "trip", T0 + 40 * D + 1) == "full", k.store.meta(packs.RATED))
    rate(k, "trip", 4, "not_useful", T0 + 41 * D)
    notifier.reset_learning(k.store, T0 + 42 * D)
    check("1.0.18 depth: reset_learning clears the ratings and the step-down", packs.depth(k, "trip", T0 + 42 * D + 1) == "full" and not k.store.meta(packs.RATED) and not k.store.meta(packs.DEPTH), None)
    k, host = world()
    rate(k, "meeting", 1, "not_useful", T0)
    rate(k, "meeting", 2, "not_useful", T0 + 1)
    see(k, [event("e1", "Dr. Ruiz at Elm Street", T0 + 5 * H, mins=20, in_person=True)])
    at(T0 + 2 * H)
    check("1.0.18 depth: two bad ratings on meeting packs make the next meeting pack a light one (the item says so)", meeting_item(k)[1]["depth"] == "light", k.store.meta(packs.DEPTH))

    # S4: forgetting a meeting also drops what its packet held about the user
    k, host = related_world()
    at(T0 + 2 * H)
    pk = packet(k)
    row = k.store.query("meeting")[0]
    with k.store.atomic():
        meetings.scrub_packets(k, row, clock[0])
    left = k.store.get(pk["id"])["payload"]["items"]
    check("1.0.18 forget: scrubbing a meeting drops its related rows and title from an issued patrol packet", left and "related" not in left[0] and left[0]["title"] == "", left)

    # -- hints, buttons, forget -----------------------------------------------------------------------------------------------------------------------------------
    k, host = world()
    see(k, [event("h1", "Notary on Elm Street", DAY + 9 * H, mins=20, in_person=True)])
    rows = day.context(k, DAY, DAY + D, DAY - 3 * H)
    check("1.0.18 hints: an in-person meeting is a row with the in_person flag and is `unprepared` once its lead has begun",
          rows["rows"] and "in_person" in rows["rows"][0]["flags"] and any(h["rule"] == "unprepared" for h in rows["hints"]), rows)
    check("1.0.18 buttons: the offers line tells the assistant to put offers as buttons for a heads-up too", "heads-up" in companion.BRIEFING_OFFERS and "clarify" in companion.BRIEFING_OFFERS, None)
    prompts = {n: (ROOT / "prompts" / "jobs" / f"{n}.md").read_text(encoding="utf-8") for n in ("checkin", "patrol")}
    check("1.0.18 prompts: the pack lines say no ids, no guessed drive time, one question a button can settle; each job prompt stays within 15 lines",
          all(len(t.splitlines()) <= 15 for t in prompts.values()) and "never guess" in prompts["checkin"] and "never guessed" in prompts["patrol"] and "button" in prompts["patrol"], None)
    k, host = related_world()
    commitments.add(k, "chat:d", what="Pick up the parcel", due_at=T0 + 4 * H, timed=True, now=T0)
    at(T0 + 2 * H)
    pk = packet(k)
    rows = pk["context"]["pack"]["day"]
    gone = rows[0]["ref"]
    checkins.scrub(k, {gone}, clock[0])
    check("1.0.18 forget: a forgotten row is dropped from an issued patrol packet's pack",
          rows and "pack" not in k.store.get(pk["id"])["payload"]["context"], rows)
    return k


def store_key(k, eid):
    from hermes_muse.kernel.store import keys
    return keys.meeting_key("calendar:work", eid)


def candidates_of(k, entity_id):
    from hermes_muse.kernel import candidates
    return candidates.decisions_of(k.store, entity_id)


def item_id(k, notice):
    return notice["payload"]["evidence"][0]


def _pack_of(k, e):
    from hermes_muse.kernel import checkins
    return checkins._pack(k, e["payload"], e["state_since"])
