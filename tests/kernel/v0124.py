"""Kernel acceptance part: 1.0.24 (day load: a packed day holds only the nice-to-know notices to tomorrow and the morning Briefing says so once; a light day
offers one long-deferred item with buttons). Synthetic data; every time is relative to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0124(base):
    from hermes_muse.kernel import brief, candidates, claims, commitments, day, notifier, offers, why
    from hermes_muse.kernel.common import preferences

    n = [0]
    clock = [T0]
    count = [0]

    def world(prefs=None):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, "briefing": True, "briefing_live": False, "clock": "12h", **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host

    def timed(k, count_, private=False, start=2):
        for i in range(count_):
            commitments.add(k, f"chat:t{i}", kind="reminder", what=f"Errand {i}", due_at=T0 + (start + i) * H, timed=True,
                            extra={"private": True} if private else None, now=T0 - D)

    def add(k, kind="delight", *, model=True, topic=None, freshness=None, **extra):
        count[0] += 1
        contract = {"type": kind, "urgent_reason": "synthetic harm", "decision_needed": "choose", **({"freshness": freshness} if freshness else {})}
        return notifier.draft(k, text=f"Notice {count[0]}", title=f"N{count[0]}", notice_key=f"src:load-{count[0]}", topic=topic or f"topic-{count[0]}",
                              **({"contract": contract, "origin": {"packet_id": "packet:synthetic", "item_ref": "o1"}, "evidence": ["o1"]} if model else {"evidence": []}),
                              now=clock[0], **extra)["id"]

    def claim(k, now):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def reasons(k, i):
        return [d["reason"] for d in candidates.decisions_of(k.store, i)]

    # -- load: thresholds, counts only (private rows count, nothing is named) ---------------------------------------------------------------------------------------
    k, _ = world()
    levels = []
    for want in (0, 1, 2, 4, 5):
        k, _ = world()
        timed(k, want)
        levels.append(day.load(k, T0)["level"])
    k, _ = world()
    timed(k, 5, private=True)
    found = day.load(k, T0)
    check("1.0.24 load: 0-1 timed things is light, 2-4 normal, 5 packed; private reminders count as busy",
          levels == ["light", "light", "normal", "normal", "packed"] and found["level"] == "packed" and found["timed"] == 5, [levels, found])
    k, _ = world()
    timed(k, 1)
    commitments.add(k, "chat:late", kind="reminder", what="Tomorrow thing", due_at=T0 + D + 2 * H, timed=True, now=T0 - D)
    check("1.0.24 load: only today counts (a reminder tomorrow does not)",
          day.load(k, T0)["timed"] == 1, day.load(k, T0))
    k, _ = world()
    for i, at in enumerate((T0 + 2 * H, T0 + 5 * H)):
        k.store.create("meeting", f"m{i}", {"title": f"Review {i}", "start": at, "end": at + 2 * H, "response": "accepted", "attendees": 2, "external": 0,
                                           "prep_notice": None}, deadline=at + 3 * H, now=T0)
    check("1.0.24 load: 4 hours of meetings is packed with only two meetings", day.load(k, T0)["level"] == "packed" and round(day.load(k, T0)["hours"]) == 4, day.load(k, T0))

    # -- the hold: only nice-to-know, to tomorrow, logged; every other kind goes out today ---------------------------------------------------------------------------
    k, _ = world()
    timed(k, 5)
    nice = {t: add(k, t) for t in ("delight", "connection")}
    other = {t: add(k, t) for t in ("alert", "prepared", "goal", "followup", "awaited")}
    urgent = add(k, "delight", priority="urgent")
    code = add(k, model=False, topic="muse-commitment")
    sent = claim(k, T0) + claim(k, T0 + 1)
    tomorrow = {t: k.store.get(i)["payload"]["next_eligible"] for t, i in nice.items()}
    check("1.0.24 hold: on a packed day delight and connection wait, logged as busy_day, with their lifetime moved past the new time",
          not set(nice.values()) & set(sent) and all(reasons(k, i)[-1] == "busy_day" for i in nice.values())
          and all(t > T0 + 12 * H for t in tomorrow.values()) and all(k.store.get(i)["deadline"] > tomorrow[t] for t, i in nice.items()),
          [sent, tomorrow, [reasons(k, i) for i in nice.values()]])
    check("1.0.24 hold: alert, prepared, goal, followup, awaited, an urgent one and a code notice are all delivered on the same day",
          set(other.values()) | {urgent, code} <= set(sent), [sent, other, urgent, code])
    check("1.0.24 hold: why-not says it in plain words",
          "full day" in why.SAY["busy_day"].format(at=""), why.SAY["busy_day"])
    next_day = T0 + D
    check("1.0.24 hold: tomorrow, a normal day, delivers them (never lost)", set(claim(k, next_day)) == set(nice.values()), [reasons(k, i) for i in nice.values()])

    k, _ = world()
    timed(k, 5)
    short = add(k, "delight", expires=T0 + 6 * H)
    sent = claim(k, T0)
    check("1.0.24 hold: a nice-to-know notice that would expire before tomorrow is sent today, not lost to a hold", sent == [short], [sent, reasons(k, short)])

    for name, make in (("normal", lambda k: timed(k, 3)), ("light", lambda k: None)):
        k, _ = world()
        make(k)
        i = add(k, "delight")
        check(f"1.0.24 regression: on a {name} day a delight notice is not held", claim(k, T0) == [i] and "busy_day" not in reasons(k, i), reasons(k, i))

    # -- the Briefing: the busy line once, the light pick with buttons ------------------------------------------------------------------------------------------
    k, _ = world()
    timed(k, 5)
    made = brief.due(k, T0)
    text = [e["payload"]["text"] for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC]
    check("1.0.24 Briefing: a packed day's morning Briefing says so, in the assistant's voice, once",
          made == 1 and len(text) == 1 and text[0].count("Busy one today") == 1 and "5 things on" in text[0] and "keep the small stuff for tomorrow" in text[0]
          and brief.due(k, T0 + 60) == 0, text)

    k, _ = world()
    timed(k, 3)
    todos = commitments.add(k, "chat:s1", what="Reorganise the bookshelf", now=T0 - 11 * D)["id"]
    brief.due(k, T0)
    lines = [e["payload"]["text"] for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC]
    check("1.0.24 Briefing: a normal day gets neither the busy line nor a pick (byte-identical lines)",
          not lines or ("Busy one" not in lines[0] and "Quiet day" not in lines[0]), lines)

    k, _ = world()
    due = commitments.add(k, "chat:s1", what="Reorganise the bookshelf", now=T0 - 11 * D)["id"]
    brief.due(k, T0)
    e = next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC)
    p = e["payload"]
    labels = [i["label"] for i in p.get("offer_items") or ()]
    check("1.0.24 Briefing: a light day names one long-deferred item, with only Remind me and Not now (it never offers to close or drop anything)",
          'Quiet day today. "Reorganise the bookshelf" has been waiting 11 days. Want to get it done today?' in p["text"] and p["offers"] is True
          and labels == ["Remind me today 12 PM", "Not now"], [p["text"], labels])
    nid = e["id"]
    patch(k.store, nid, "scheduled", reason="test", now=T0)
    patch(k.store, nid, "sending", reason="test", payload={"ui_chat": "bot"}, now=T0)
    patch(k.store, nid, "sent", reason="test", payload={"sent_at": T0}, now=T0)
    result = offers.take(k, nid, "Remind me today 12 PM", T0)
    c = k.store.get(due)["payload"]
    check("1.0.24 Briefing: Remind me moves that same commitment to today 12:00 (no twin)",
          result == "recorded" and c["due_at"] == T0 + 2 * H and c["timed"] is True and len(k.store.query("commitment", state="open")) == 1, c)

    k, _ = world()
    one = commitments.add(k, "chat:a", what="Reorganise the bookshelf", now=T0 - 11 * D)["id"]
    two = commitments.add(k, "chat:b", what="Sort the garage boxes", now=T0 - 9 * D)["id"]
    brief.due(k, T0)
    nid = next(e["id"] for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC)
    patch(k.store, nid, "scheduled", reason="test", now=T0)
    patch(k.store, nid, "sending", reason="test", payload={"ui_chat": "bot"}, now=T0)
    patch(k.store, nid, "sent", reason="test", payload={"sent_at": T0}, now=T0)
    skipped = offers.take(k, nid, "Not now", T0)
    check("1.0.24 Briefing: Not now only records the answer; the commitment stays open", skipped == "recorded" and k.store.get(one)["state"] == "open", k.store.get(one)["state"])
    check("1.0.24 pick: only one pick in 3 days; after that the next one, never the same ref within 30 days",
          day.light_pick(k, T0 + 2 * D) is None and day.light_pick(k, T0 + 4 * D)["ref"] == two
          and not (k.store.set_meta("light_day", {"at": 0, "refs": {one: T0, two: T0}}) or day.light_pick(k, T0 + 4 * D)), None)

    # -- the pick never uses what is private, Sensitive, too young, or hidden --------------------------------------------------------------------------------------
    sensitive = next(w for w in ("Refill my prescription", "Call my therapist", "Book a doctor appointment") if claims.sensitive(w))
    k, _ = world(prefs=None)
    commitments.add(k, "chat:p", what="Quiet private thing", extra={"private": True}, now=T0 - 11 * D)
    commitments.add(k, "chat:s", what=sensitive, now=T0 - 11 * D)
    commitments.add(k, "chat:y", what="Too young to pick", now=T0 - 3 * D)
    commitments.add(k, "chat:d", what="Has a date", due_at=T0 + 5 * D, now=T0 - 11 * D)
    check("1.0.24 pick: private, Sensitive, younger than 7 days and dated commitments are never picked", day.light_pick(k, T0) is None, day.light_pick(k, T0))
    k.store.create("idea", "old-idea", {"title": "Learn pottery", "created": T0 - 9 * D}, now=T0 - 9 * D)
    got = day.light_pick(k, T0)
    check("1.0.24 pick: with no commitment to pick, the oldest active idea is (remind and let go)",
          got and '"Learn pottery"' in got["line"] and [i["label"] for i in got["items"]] == ["Remind me today 12 PM", "Not now"], got)
    k2, _ = world()
    commitments.add(k2, "chat:p", what="Quiet private thing", extra={"private": True}, now=T0 - 11 * D)
    commitments.add(k2, "chat:o", what="Plain old item", now=T0 - 11 * D)
    got2 = day.light_pick(k2, T0)
    check("1.0.24 pick: a plain one is picked and its line never carries a private title", got2 and "Plain old item" in got2["line"] and "private" not in got2["line"].lower(), got2)
    k3, host3 = world(prefs={"briefing_all_clear": True, "briefing_live": True, "briefing_time": "10:00", "interactive": False})
    host3.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
    k3.store.create("idea", "old-idea", {"title": "Learn pottery", "created": T0 - 9 * D}, now=T0 - 9 * D)
    k3.tick()
    clock[0] = T0 + 60
    k3.tick()
    pk = k3.build_packet("checkin")
    out = k3.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "nothing"}])[0] if pk.get("items") else {}
    p3 = k3.store.get(out["notice"])["payload"] if out.get("notice") else {}
    check("1.0.24 live Briefing: the run's own answer still carries the quiet-day pick and its buttons (verdict nothing from the model)",
          out.get("result") == "drafted" and "Learn pottery" in p3.get("text", "") and [i["label"] for i in p3["offer_items"]] == ["Remind me today 1 PM", "Not now"],
          [out, p3.get("text"), p3.get("offer_items")])
    nid = out["notice"]
    for to, extra in (("scheduled", {}), ("sending", {"ui_chat": "bot"}), ("sent", {"sent_at": T0})):
        patch(k3.store, nid, to, reason="test", payload=extra, now=T0)
    offers.take(k3, nid, "Remind me today 1 PM", T0 + 60)
    made = k3.store.query("commitment", state="open")
    check("1.0.24 pick: Remind me on an idea sets a reminder with its title; the idea itself is untouched",
          [c["payload"]["what"] for c in made] == ["Learn pottery"] and k3.store.query("idea")[0]["state"] == "active", made)
    k4, _ = world(prefs={"briefing_all_clear": True})
    timed(k4, 5, private=True)
    brief.due(k4, T0)
    t4 = next(e["payload"]["text"] for e in k4.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC)
    check("1.0.24 privacy: private reminders count toward a packed day but the Briefing names none of them", "Busy one today" in t4 and "Errand" not in t4, t4)
    # -- review round: once per claim, fail open, merge rules, whole-day load, no lone line, bounded lifetime, DST --------------------------------------------------
    from zoneinfo import ZoneInfo
    k, _ = world()
    timed(k, 5)
    first, second = add(k, "delight"), add(k, "connection")
    calls, real = [0], day.load
    day.load = lambda *a, **kw: calls.__setitem__(0, calls[0] + 1) or real(*a, **kw)
    try:
        claim(k, T0)
    finally:
        day.load = real
    check("1.0.24 claim: the day load is computed once for a whole claim, however many nice-to-know notices wait", calls[0] == 1, calls)

    k, _ = world()
    timed(k, 5)
    early = add(k, "delight")
    day.load = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("calendar read failed"))
    try:
        sent = claim(k, T0)
        lines = brief.sections(k, T0, k.tz(), "morning", [], 0, None, [], True)
    finally:
        day.load = real
    check("1.0.24 fail open: a day load that raises delivers the notice (not packed) and leaves the Briefing without a busy or quiet line",
          sent == [early] and not any("Busy one" in l or "Quiet day" in l for l in lines), [sent, lines])

    tz = UTC
    def item(what, at):
        return {"do": "remind", "args": {"what": what, "due_at": at, "timed": True}}
    model = offers.labeled([item("Pay the rent", T0 + 2 * H)], T0, tz, "12h")
    pick = offers.labeled([item("Sort the boxes", T0 + 2 * H)], T0, tz, "12h")
    both = offers.merge(T0, tz, model, pick)
    same = offers.merge(T0, tz, model, offers.labeled([item("Pay the rent", T0 + 2 * H)], T0, tz, "12h"))
    full = offers.labeled([item("A one", T0 + 2 * H), item("B two", T0 + 3 * H), item("C three", T0 + 4 * H)], T0, tz, "12h")
    crowded = offers.merge(T0, tz, full, pick)
    check("1.0.24 merge: the same label with other args gets the subject on both; identical offers are one; a pick that would make a fourth button is left out",
          [i["label"] for i in both] == ["Pay the rent \u00b7 today 12 PM", "Sort the boxes \u00b7 today 12 PM", "Not now"]
          and [i["label"] for i in same] == ["Remind me today 12 PM", "Not now"]
          and [i["label"] for i in crowded] == [i["label"] for i in full], [both, same, crowded])

    k, _ = world()
    for i, (a, b) in enumerate(((T0 - 6 * H, T0 - 4 * H), (T0 - 3 * H, T0 - H))):  # two meetings already over today, one of them done
        e = k.store.create("meeting", f"over{i}", {"title": f"Review {i}", "start": a, "end": b, "response": "accepted", "attendees": 2, "external": 0,
                                                   "prep_notice": None}, deadline=b + 3 * H, now=T0 - 7 * H)
    patch(k.store, e["id"], "done", reason="test", now=T0)
    check("1.0.24 load: meetings already over count (the whole day), the done one too", day.load(k, T0)["level"] == "packed" and day.load(k, T0)["timed"] == 2, day.load(k, T0))

    k, _ = world()
    mid = T0 - 10 * H
    k.store.create("meeting", "allday", {"title": "Offsite", "start": mid, "end": mid + D, "response": "accepted", "attendees": 2, "external": 0,
                                         "prep_notice": None}, deadline=mid + 2 * D, now=T0)
    found = day.load(k, T0)
    check("1.0.24 load: an all-day event adds neither hours nor a timed thing (the day stays light)", found["level"] == "light" and found["hours"] == 0 and found["timed"] == 0, found)

    k, _ = world()
    timed(k, 4, start=3)
    k.store.create("meeting", "pack", {"title": "Planning", "start": T0 + 6 * H, "end": T0 + 7 * H, "response": "accepted", "attendees": 2, "external": 0,
                                       "prep_notice": None}, deadline=T0 + 9 * H, now=T0)
    commitments.add(k, "offer:n:0", kind="reminder", what="Leave for Planning", due_at=T0 + 5 * H, timed=True, origin="offer", now=T0 - D)
    found = day.load(k, T0)
    check("1.0.24 load: a reminder made from a meeting's own offer is that meeting, not a sixth thing", found["timed"] == 5, found)

    k, _ = world()
    k.store.create("idea", "old-idea", {"title": "Learn pottery", "created": T0 - 9 * D}, now=T0 - 9 * D)
    lone = brief.due(k, T0)
    k5, _ = world(prefs={"briefing_all_clear": True})
    k5.store.create("idea", "old-idea", {"title": "Learn pottery", "created": T0 - 9 * D}, now=T0 - 9 * D)
    kept = brief.due(k5, T0)
    check("1.0.24 Briefing: a quiet-day pick alone never creates a Briefing; with the all-clear on it may", lone == 0 and not k.store.query("notice") and kept == 1, [lone, kept])
    k, _ = world()
    k.store.create("idea", "old-idea", {"title": "Learn pottery", "created": T0 - 9 * D}, now=T0 - 9 * D)
    now_lines = brief.sections(k, T0, k.tz(), "morning", [], 0, None, None, True)
    check("1.0.24 Briefing: Brief me now (no picks) adds no pick and burns no pick memory", not any("Quiet day" in l for l in now_lines) and k.store.meta("light_day") is None, now_lines)

    k, _ = world()
    for d in range(4):  # packed on Thursday to Sunday
        for i in range(5):
            commitments.add(k, f"chat:d{d}-{i}", kind="reminder", what=f"Errand {d}-{i}", due_at=T0 - 10 * H + d * D + (2 + i) * H, timed=True, now=T0 - D)
    held = add(k, "delight", freshness="research")
    sent_at = None
    for at in (T0, T0 + 3 * H, T0 + D, T0 + 2 * D, T0 + 2 * D + 5 * H, T0 + 3 * D - 9 * H):
        if claim(k, at) == [held]:
            sent_at = at
            break
    nights = [d for d in candidates.decisions_of(k.store, held) if d["reason"] == "busy_day"]
    check("1.0.24 hold: packed day after packed day, one busy_day decision per day, and once tomorrow would pass its 3-day lifetime it is sent, not lost",
          sent_at == T0 + 3 * D - 9 * H and len(nights) == 3 and k.store.get(held)["state"] in ("sent", "sending"), [sent_at, len(nights), k.store.get(held)["state"]])

    ny = ZoneInfo("America/New_York")
    k, host = world()
    noon = datetime(2026, 11, 1, 12, tzinfo=ny).timestamp()  # the 25-hour day
    host.now = lambda: datetime.fromtimestamp(noon, ny)
    for i, hour in enumerate((10, 11, 13, 14)):
        commitments.add(k, f"chat:n{i}", kind="reminder", what=f"Errand {i}", due_at=datetime(2026, 11, 1, hour, tzinfo=ny).timestamp(), timed=True, now=noon - D)
    commitments.add(k, "chat:after", kind="reminder", what="After midnight", due_at=datetime(2026, 11, 2, 0, 30, tzinfo=ny).timestamp(), timed=True, now=noon - D)
    before = day.load(k, noon)["level"]
    commitments.add(k, "chat:late", kind="reminder", what="Last hour", due_at=datetime(2026, 11, 1, 23, 30, tzinfo=ny).timestamp(), timed=True, now=noon - D)
    check("1.0.24 load: on a clock-change day the day runs to local midnight (23:30 counts, 00:30 the next day does not)", before == "normal" and day.load(k, noon)["level"] == "packed", [before, day.load(k, noon)])
    return k
