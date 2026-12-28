"""Kernel acceptance parts: v07 (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v07_scaffold(base):
    """v0.7 scaffold: tables, the five switches, observe `event`/`reply`, `context.capture`; with every switch off the
    patrol packet and the stored observed items are what v0.6.1 made."""
    from unittest import mock
    from hermes_muse.kernel import candidates, journal, meetings, replies, retention
    from hermes_muse.kernel import preferences as kernel_preferences
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, check_preferences, preferences
    from hermes_muse.kernel.store import MACHINES, keys as store_keys, store as store_module

    switches = ("meeting_prep", "meeting_capture", "reply_debt", "runway", "drafts")
    # -- tables ---------------------------------------------------------------------------------
    kp = Kernel(make_home(base / "purge", {}), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    m, r = MACHINES["meeting"], MACHINES["reply_debt"]
    check("v07 two new Store kinds (27 then; 28 with `dated` in v0.9.8; 29 with `subscription` in 1.0.3), SCHEMA stays 1; each timed state has a deadline owner and an exit",
          len(MACHINES) == 29 and store_module.SCHEMA == 1
          and m.initial == "upcoming" and m.ttl == {"upcoming": (None, "done"), "cancelled": (None, "done")} and ("cancelled", "upcoming") in m.edges
          and r.initial == "open" and r.ttl == {"open": (None, "expired"), "closed": (None, "expired")} and ("closed", "open") in r.edges
          and not any(a == "expired" for a, _ in r.edges), 
          {"kinds": len(MACHINES), "schema": store_module.SCHEMA})
    check("v07 keys: meeting, reply and runway notice keys are code-derived and stable",
          store_keys.meeting_key("calendar:work", "e1") == store_keys.meeting_key("calendar:work", "e1")
          and store_keys.meeting_key("calendar:work", "e1") != store_keys.meeting_key("calendar:home", "e1")
          and store_keys.meeting_key("calendar:work", "e1").startswith("meeting:")
          and store_keys.reply_key("mail:work", "t1").startswith("reply:")
          and store_keys.meeting_notice_key("meeting:ab", "prep") == "meeting:ab:prep"
          and store_keys.runway_notice_key("commitment:ab", 100, 7) == "commitment:commitment:ab:100.0:runway7"
          and store_keys.runway_notice_key("commitment:ab", 100, 7) != store_keys.runway_notice_key("commitment:ab", 100, 2),
          store_keys.runway_notice_key("commitment:ab", 100, 7))
    check("v07 meeting topic is paced like a check-in: a category and reserved, not a code topic; ratings never learn it",
          notifier.MEETING_TOPIC == "meeting" and notifier.TOPIC_CATEGORIES["meeting"] == "meeting"
          and "meeting" in notifier.RESERVED_TOPICS and "meeting" in notifier.PACED and "meeting" not in notifier.CODE_TOPICS
          and "meeting" in notifier.CODE_CATEGORIES, None)
    check("v07 decision stage draft and the six new reasons are known; the decision log accepts them",
          "draft" in candidates.STAGES and all(x in candidates.REASONS for x in (
              "draft_approved", "draft_declined", "draft_edited", "draft_expired", "meeting_skip", "runway_absorbed")), None)
    check("v07 retention purges ended meetings and reply debt after 30 days; the journal blanks event and reply",
          retention.PURGE["meeting"] == ("done",) and retention.PURGE["reply_debt"] == ("expired",)
          and retention.AFTER["meeting"] == retention.AFTER["reply_debt"] == 30 * D
          and {"event", "reply"} <= set(journal.OBSERVED_TEXT) and all(kp.store.purge(kind, retention.PURGE[kind], T0, limit=1) == 0 for kind in ("meeting", "reply_debt")), None)
    # the two machines at work: a declined meeting and a closed thread both leave by their deadline; an expired thread seen again is a new row
    pm = kp.store.create("meeting", store_keys.meeting_key("calendar:w", "e"), {"title": "x"}, deadline=T0 + H, now=T0)
    patch(kp.store, pm["id"], "cancelled", reason="test", deadline=T0 + 2 * H, now=T0 + 60)
    pr = kp.store.create("reply_debt", store_keys.reply_key("mail:w", "t"), {"title": "x"}, deadline=T0 + H, now=T0)
    again = kp.store.create("reply_debt", store_keys.reply_key("mail:w", "t"), {"title": "y"}, deadline=T0 + H, now=T0 + 60)
    kp.store.tick(T0 + 3 * H)
    fresh = kp.store.create("reply_debt", store_keys.reply_key("mail:w", "t"), {"title": "z"}, deadline=T0 + 9 * H, now=T0 + 3 * H)
    check("v07 a cancelled meeting is `done` at its deadline; an open thread dedupes, an expired one is a new row; end states are purgeable",
          kp.store.get(pm["id"])["state"] == "done" and again["existing"] and again["id"] == pr["id"]
          and kp.store.get(pr["id"])["state"] == "expired" and not fresh["existing"] and fresh["id"] != pr["id"]
          and kp.store.purge("meeting", ("done",), T0 + D, limit=5) == 1 and kp.store.purge("reply_debt", ("expired",), T0 + D, limit=5) == 1, None)
    check("v07 the stubs return None", meetings.observed(None, {}, T0) is None and replies.observed(None, {}, T0) is None, None)

    # -- preferences ----------------------------------------------------------------------------
    check("v07 all five switches default to false and are validated as booleans, naming the field",
          all(DEFAULT_PREFERENCES[n] is False for n in switches), None)
    for name in switches:
        try:
            check_preferences({**DEFAULT_PREFERENCES, name: "yes"})
            message = ""
        except ValueError as exc:
            message = str(exc)
        check(f"v07 {name}: 'yes' is refused and named", f"({name})" in message, message)
    host = FakeHost(lambda: T0)
    home = make_home(base / "old", {})  # a file written before v0.7: none of the keys
    old = preferences(home)
    check("v07 an older PROACTIVE_PREFERENCES.md stays valid and reads every switch as false", all(old[n] is False for n in switches), None)
    shipped = common.header((ROOT / "templates" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8"))
    check("v07 the template header carries the five switches as false and is valid",
          all(shipped.get(n) is False for n in switches) and check_preferences({**DEFAULT_PREFERENCES, **shipped}) is not None, None)
    snap = kernel_preferences.snapshot(home)
    kernel_preferences.update(home, {"runway": True, "drafts": True}, expected_revision=snap["revision"])
    after = kernel_preferences.snapshot(home)
    check("v07 preference round trip: update keeps the other keys and switches", after["valid"] and after["values"]["runway"] is True
          and after["values"]["drafts"] is True and after["values"]["meeting_prep"] is False and after["values"]["start_hour"] == 9, after["values"])

    # -- the patrol packet: switches off give the v0.6.1 shape ----------------------------------
    k = Kernel(make_home(base / "off", {"subscription_discovery": False}), adapter=host, clock=lambda: T0)  # on by default since 1.0.5
    packet = k.build_packet("patrol", T0)
    v061 = {"rules", "sources_registered", "sources_due", "sources_paused", "notified", "recent_user_messages", "send_limit",
            "blocked_topics", "recent_outcomes", "now", "tz"}
    check("v07 every switch off: the patrol packet context is exactly the v0.6.1 key set, with no `capture`",
          set(packet["context"]) == v061 and "capture" not in packet["context"] and packet["items"] == [], sorted(packet["context"]))
    ref_item = {"title": "Plain", "upstream_id": "u1", "ts": T0}
    event = {"id": "e1", "start": T0 + 2 * H, "end": T0 + 3 * H, "attendees": 3, "external": 1, "response": "accepted"}
    reply = {"thread": "t1", "owed_by": "user", "last_at": T0 - 4 * D, "name": "Ana", "with": ["ana@example.test"]}
    res = k.observe(packet["id"], "mail:off", [ref_item, {**ref_item, "title": "With extras", "upstream_id": "u2", "event": event, "reply": reply},
                                              {**ref_item, "title": "Malformed", "upstream_id": "u3", "event": "nope", "reply": 7}], now=T0)
    stored = k.store.get(packet["id"])["payload"]["observed"]
    check("v07 switches off: observe drops event and reply silently, even a malformed one, and stores what v0.6.1 stored",
          len(res["items"]) == 3 and all(set(i) == {"kind", "source_id", "title", "upstream_id", "url", "ts", "ref"} for i in stored), [sorted(i) for i in stored])

    def with_prefs(name, **prefs):
        kk = Kernel(make_home(base / name, {"subscription_discovery": False, **prefs}), adapter=host, clock=lambda: T0)  # on by default since 1.0.5
        return kk, kk.build_packet("patrol", T0)

    for name, prefs, expected in (("c_prep", {"meeting_prep": True}, ["event"]), ("c_cap", {"meeting_capture": True}, ["event"]),
                                  ("c_debt", {"reply_debt": True}, ["reply"]), ("c_draft", {"drafts": True}, ["reply"]),
                                  ("c_both", {"meeting_prep": True, "drafts": True}, ["event", "reply"]),
                                  ("c_runway", {"runway": True}, None)):
        kk, pk = with_prefs(name, **prefs)
        got = pk["context"].get("capture")
        check(f"v07 context.capture for {sorted(prefs)}: {expected}", got == expected and set(pk["context"]) - v061 <= ({"capture"} if expected else set()), got)
    bad = make_home(base / "badprefs", {})
    (bad / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"meeting_prep": "yes"} -->\n', encoding="utf-8")
    kb = Kernel(bad, adapter=host, clock=lambda: T0)
    check("v07 invalid preferences: no capture (the packet keeps the v0.6.1 shape)", "capture" not in kb.build_packet("patrol", T0)["context"], None)

    # -- observe with the switches on -----------------------------------------------------------
    k2, p2 = with_prefs("on", meeting_prep=True, reply_debt=True)
    calls = []
    with mock.patch.object(packets.meetings, "observed", lambda kk, item, now: calls.append(("event", item["ref"]))), \
            mock.patch.object(packets.replies, "observed", lambda kk, item, now: calls.append(("reply", item["ref"]))):
        k2.observe(p2["id"], "calendar:work", [{"title": "Board sync", "upstream_id": "ev1", "event": event, "reply": reply}], now=T0)
    kept = k2.store.get(p2["id"])["payload"]["observed"][0]
    check("v07 switches on: observe keeps both objects on the item and calls each hook once",
          kept["event"] == {**event, "start": event["start"], "end": event["end"]} and kept["reply"]["thread"] == "t1"
          and kept["reply"]["with"] == ["ana@example.test"] and calls == [("event", "o1"), ("reply", "o1")], [kept, calls])
    k3, p3 = with_prefs("drafts_only", drafts=True)
    calls.clear()
    with mock.patch.object(packets.replies, "observed", lambda kk, item, now: calls.append(item["ref"])):
        k3.observe(p3["id"], "mail:work", [{"title": "Q", "upstream_id": "m1", "reply": reply}], now=T0)
    check("v07 drafts alone keep `reply` (recipients) but do not feed the reply-debt radar",
          "reply" in k3.store.get(p3["id"])["payload"]["observed"][0] and calls == [], calls)
    k4, p4 = with_prefs("event_only", meeting_prep=True)
    k4.observe(p4["id"], "calendar:work", [{"title": "Q", "upstream_id": "m1", "event": event, "reply": reply}], now=T0)
    check("v07 an object whose switch is off is dropped while the other is kept",
          set(k4.store.get(p4["id"])["payload"]["observed"][0]) >= {"event"} and "reply" not in k4.store.get(p4["id"])["payload"]["observed"][0], None)

    def refused(item):
        try:
            k2.observe(p2["id"], "mail:err", [{"title": "T", "upstream_id": "x", **item}], now=T0)
            return None
        except ValueError as exc:
            return str(exc)
    cases = (({"event": "x"}, "items[0].event"), ({"event": {**event, "id": ""}}, "items[0].event.id"),
             ({"event": {**event, "start": "soon"}}, "items[0].event.start"), ({"event": {**event, "end": True}}, "items[0].event.end"),
             ({"event": {**event, "attendees": 501}}, "items[0].event.attendees"), ({"event": {**event, "external": -1}}, "items[0].event.external"),
             ({"event": {**event, "attendees": 1.5}}, "items[0].event.attendees"), ({"event": {**event, "response": "maybe"}}, "items[0].event.response"),
             ({"reply": 7}, "items[0].reply"), ({"reply": {**reply, "owed_by": "me"}}, "items[0].reply.owed_by"),
             ({"reply": {**reply, "thread": " "}}, "items[0].reply.thread"), ({"reply": {**reply, "last_at": None}}, "items[0].reply.last_at"),
             ({"reply": {**reply, "with": ["a b@x.test"]}}, "items[0].reply.with"), ({"reply": {**reply, "with": ["a@x.test"] * 11}}, "items[0].reply.with"),
             ({"reply": {**reply, "with": ["a" * 321]}}, "items[0].reply.with"), ({"reply": {**reply, "name": 4}}, "items[0].reply.name"))
    got = [(refused(i), w) for i, w in cases]
    check("v07 observe rejects a malformed event or reply with an error that names the field",
          all(e and w in e for e, w in got), [g for g in got if not (g[0] and g[1] in g[0])])
    check("v07 a rejected item writes nothing, not even the source check", len(k2.store.get(p2["id"])["payload"]["observed"]) == 1
          and not any(e["natural_key"] == "mail:err" for e in k2.store.query("source")), None)

    sem = iter(range(100))

    def kept_event(**change):
        kk, pk = with_prefs(f"sem{next(sem)}", meeting_prep=True)
        kk.observe(pk["id"], "calendar:work", [{"title": "Sem", "upstream_id": "s", "event": {**event, **change}}], now=T0)
        return "event" in kk.store.get(pk["id"])["payload"]["observed"][0]
    check("v07 an event failing the code's checks is dropped, not an error: end before start, over 12h, past, far future",
          not kept_event(end=event["start"] - 60) and not kept_event(end=event["start"] + 12 * H + 60)
          and not kept_event(start=T0 - D - 60, end=T0 - D + 60) and not kept_event(start=T0 + 14 * D + 60, end=T0 + 14 * D + 3600)
          and kept_event(end=event["start"] + 12 * H) and kept_event(start=T0 - D, end=T0 - D + 3600) and kept_event(start=T0 + 14 * D, end=T0 + 14 * D + 60),
          None)

    # -- redaction and privacy ------------------------------------------------------------------
    k5, p5 = with_prefs("redact", meeting_prep=True, reply_debt=True)
    k5.observe(p5["id"], "mail:work", [
        {"title": "Plan", "upstream_id": "u", "event": {**event, "id": "evt api_key=abc12345def"},
         "reply": {**reply, "thread": "thr ghp_zz91ab77qqzz91ab77qqzz91ab77qqzz91ab"}},
        {"title": "Other", "upstream_id": "v", "reply": {**reply, "name": "Ana sk-hunter2xyz9hunter2xyz9"}}], now=T0)
    done = k5.store.get(p5["id"])["payload"]["observed"]
    blob = json.dumps(done)
    check("v07 event.id and reply.thread are redacted at rest; a reply whose name held a secret is not kept at all",
          "abc12345" not in blob and "zz91ab77" not in blob and blob.count("[REDACTED]") == 2 and "reply" not in done[1]
          and "hunter2xyz9" not in blob, blob)
    k6, p6 = with_prefs("private", meeting_prep=True, reply_debt=True)
    page = k6.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "secretia.md").write_text("# Secretia Voss\nSensitive: yes\n", encoding="utf-8")
    k6.observe(p6["id"], "mail:work", [
        {"title": "Lunch with Secretia Voss", "upstream_id": "a", "event": event, "reply": reply},
        {"title": "Quarterly numbers", "upstream_id": "b", "event": event, "reply": {**reply, "name": "Secretia Voss"}},
        {"title": "Your diagnosis results", "upstream_id": "c", "event": event, "reply": reply},
        {"title": "Quarterly numbers", "upstream_id": "d", "event": event, "reply": reply}], now=T0)
    flags = [("event" in i, "reply" in i) for i in k6.store.get(p6["id"])["payload"]["observed"]]
    check("v07 a Sensitive person in the title or reply name keeps the item without its extras; a sensitive word does too, except an event (1.0.23, kept flagged)",
          flags == [(False, False), (True, False), (True, False), (True, True)]
          and k6.store.get(p6["id"])["payload"]["observed"][2]["event"].get("sensitive") is True
          and "sensitive" not in k6.store.get(p6["id"])["payload"]["observed"][3]["event"], flags)
    k7, p7 = with_prefs("unlisted", meeting_prep=True)
    (k7.home / "muse" / "memory").mkdir(parents=True)
    (k7.home / "muse" / "memory" / "people").write_text("not a directory", encoding="utf-8")
    k7.observe(p7["id"], "calendar:work", [{"title": "Quarterly numbers", "upstream_id": "d", "event": event}], now=T0)
    check("v07 pages that cannot be listed: the event is not kept", "event" not in k7.store.get(p7["id"])["payload"]["observed"][0], None)

    # -- the 30-day blanking clears the new objects ----------------------------------------------
    k2.observe(p2["id"], "calendar:work", [{"title": "Later", "upstream_id": "z", "event": event, "reply": reply}], now=T0)
    k2.submit(p2["id"], [], T0 + 1)
    n = journal.scrub_observed(k2, T0 + 31 * D + 2 * D)
    blank = k2.store.get(p2["id"])["payload"]["observed"]
    check("v07 journal.scrub_observed blanks event and reply with the title", n == 1 and all(i["event"] is None and i["reply"] is None and i["title"] is None
          for i in blank if "event" in i), blank)
    return k


def part_v07_runway(base):
    """F4: the runway nudges 7 and 2 days before a goal deadline (detector fires) and a dated commitment (code
    reminders); with `runway` off nothing differs, and the reached fire and the due reminder keep key and text."""
    from hermes_muse.kernel import commitments, detectors
    from hermes_muse.kernel.store import keys as store_keys
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    prefs = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "goal_dormant_days": None}

    def world(name, **extra):
        (base / name).mkdir()
        clock = [day + 10 * H]
        k = Kernel(make_home(base / name, {**prefs, **extra}), adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])
        return k, clock

    def goal(k, clock, due):
        return goals.create(k, title="Synthetic runway goal", criteria="done when checked", now=clock[0], by="user",
                            session_id="s1", extra={"deadline": due})["goal_id"]

    def fires(k):
        return [f for e in k.store.query("detector") for f in e["payload"].get("fires", ())]

    def go(k, clock, to):
        clock[0] = to
        r = k.tick()
        assert "detectors" not in r.get("errors", {}), r
        return r["detectors"]["fired"]

    def send(k):
        pk = k.build_packet("patrol")
        item = next(i for i in pk["items"] if i["kind"] == "detector")
        k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "topic": "synthetic deadline",
                             "type": "alert", "text": "The synthetic goal deadline is near."}])
        return item

    def mine(k):
        return [n for n in k.store.query("notice") if n["natural_key"].startswith("detector:")]

    # -- goals: 7 days, 2 days, then the reached fire, each once -------------------------------------
    k, clock = world("on", runway=True)
    due = clock[0] + 30 * D
    slug = goal(k, clock, due)
    go(k, clock, clock[0])
    quiet = [go(k, clock, due - 8 * D)]
    n7 = go(k, clock, due - 7 * D + H)
    f7 = fires(k)
    again = go(k, clock, due - 7 * D + 2 * H)
    item = send(k)
    note = mine(k)[0]
    check("F4 a goal gets one 7-day fire inside the window, once, as an ordinary detector item; nothing before it",
          quiet == [0] and n7 == 1 and again == 0 and len(f7) == 1 and f7[0]["runway"] == 7 and f7[0]["due"] == due
          and f7[0]["summary"].startswith("goal “Synthetic runway goal”: deadline in 7 days (")
          and item["kind"] == "detector" and note["payload"]["runway"] == 7 and note["payload"]["deadline_fire"] == due
          and fires(k) == [], [f7, note["payload"]])
    n2 = go(k, clock, due - 2 * D + H)
    f2 = fires(k)
    send(k)
    check("F4 then one 2-day fire (the 7-day lead is skipped inside 2 days)",
          n2 == 1 and len(f2) == 1 and f2[0]["runway"] == 2 and "in 2 days" in f2[0]["summary"] and go(k, clock, due - 2 * D + 2 * H) == 0, f2)
    reached = go(k, clock, due + 1)
    r = fires(k)
    check("F4 at the deadline the unsent 2-day notice is withdrawn and the reached fire speaks, with its v0.6.1 key and text",
          reached == 1 and len(r) == 1 and "runway" not in r[0] and r[0]["key"] == detectors._hash(["deadline", due])
          and r[0]["summary"] == "goal “Synthetic runway goal”: its deadline has been reached"
          and [n["state"] for n in mine(k) if n["payload"].get("runway") == 2] == ["withdrawn"], [r, [(n["state"], n["payload"].get("runway")) for n in mine(k)]])

    # -- a deadline set inside a window is absorbed for that lead; the next lead still speaks -----------
    k, clock = world("absorbed", runway=True)
    slug = goal(k, clock, clock[0] + 30 * D)
    go(k, clock, clock[0])
    near = clock[0] + 3 * D
    goals.update(k, slug, {"deadline": near}, now=clock[0])
    clock[0] += 60
    a = go(k, clock, clock[0])
    seen_keys = [s[0] for e in k.store.query("detector") for s in e["payload"]["seen_keys"]]
    logged = [e for e in k.store.query("decision") if e["payload"].get("reason") == "runway_absorbed"]
    b = go(k, clock, near - 2 * D + H)
    check("F4 a deadline set 3 days out gives no 7-day fire (absorbed, logged), but the 2-day fire still happens",
          a == 0 and detectors._hash(["runway", 7, near]) in seen_keys and len(logged) == 1 and b == 1 and fires(k)[0]["runway"] == 2,
          [a, b, seen_keys])

    # -- a fresh arm inside an open lead window is not nudged at once; a later lead still is ------------
    k, clock = world("fresh", runway=True)
    goal(k, clock, clock[0] + 5 * D)
    early = [go(k, clock, clock[0]), go(k, clock, clock[0] + 60), go(k, clock, clock[0] + 6 * H)]
    five = [e["payload"]["seen_keys"] for e in k.store.query("detector") if e["payload"]["detector_type"] == "goal_deadline"][0]
    soon = clock[0] + 5 * D
    later = go(k, clock, soon - 2 * D + H)
    check("v07 review F4 a goal that is 5 days from its deadline when it is first watched gets no 7-day nudge; the 2-day lead still fires",
          early == [0, 0, 0] and len(five) == 1 and later == 1 and fires(k)[0]["runway"] == 2, [early, later, fires(k)])
    k, clock = world("fresh2", runway=True)
    goal(k, clock, clock[0] + 36 * H)
    near = [go(k, clock, clock[0]), go(k, clock, clock[0] + H)]
    check("v07 review F4 a goal first watched inside 2 days gets neither runway nudge", near == [0, 0] and fires(k) == [], fires(k))
    k, clock = world("fresh3", runway=True)
    due = clock[0] + 10 * D
    goal(k, clock, due)
    ten = [go(k, clock, clock[0]), go(k, clock, due - 8 * D)]
    cross = go(k, clock, due - 7 * D + H)
    check("v07 review F4 a goal 10 days out crossing the 7-day mark later still gets its nudge", ten == [0, 0] and cross == 1 and fires(k)[0]["runway"] == 7, fires(k))

    # -- moving the deadline drops the fire and withdraws the unsent notice ------------------------------
    k, clock = world("moved", runway=True)
    due = clock[0] + 30 * D
    slug = goal(k, clock, due)
    go(k, clock, clock[0])
    go(k, clock, due - 7 * D + H)
    pending = fires(k)
    go(k, clock, due - 7 * D + 2 * H)
    k2fires = len(pending)
    send(k)
    sent = mine(k)[0]
    clock[0] += 60
    goals.update(k, slug, {"deadline": due + 20 * D}, now=clock[0])
    go(k, clock, clock[0])
    check("F4 moving the deadline withdraws the unsent runway notice", k2fires == 1 and k.store.get(sent["id"])["state"] == "withdrawn", k.store.get(sent["id"])["state"])
    go(k, clock, due + 20 * D - 7 * D + H)
    check("F4 and the new deadline is a new 7-day fire", len(fires(k)) == 1 and fires(k)[0]["due"] == due + 20 * D, fires(k))
    # a pending 2-day nudge is moot once the deadline is reached
    k, clock = world("moot", runway=True)
    due = clock[0] + 30 * D
    goal(k, clock, due)
    go(k, clock, clock[0])
    go(k, clock, due - 2 * D + H)
    send(k)
    unsent = mine(k)[0]
    go(k, clock, due + 1)
    check("F4 an unsent runway notice is withdrawn when the deadline is reached", k.store.get(unsent["id"])["state"] == "withdrawn", k.store.get(unsent["id"])["state"])

    # -- off: nothing of it, the reached fire is what v0.6.1 made --------------------------------------
    for name, extra in (("off", {"runway": False}), ("default", {})):
        k, clock = world(name, **extra)
        due = clock[0] + 30 * D
        goal(k, clock, due)
        go(k, clock, clock[0])
        steps = [go(k, clock, due - 7 * D + H), go(k, clock, due - 2 * D + H), go(k, clock, due - H), go(k, clock, due + H)]
        r = fires(k)
        check(f"F4 runway {name}: no runway fire; the reached fire has the v0.6.1 key, text and fields",
              steps == [0, 0, 0, 1] and len(r) == 1 and set(r[0]) == {"key", "at", "title", "summary", "diff", "offers", "due"}
              and r[0]["key"] == detectors._hash(["deadline", due]) and r[0]["summary"].endswith("its deadline has been reached"), [steps, r])
    (base / "bad").mkdir()
    kb = Kernel(make_home(base / "bad", prefs), adapter=FakeHost(lambda: day), clock=lambda: day)
    (kb.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse {not json -->\n", encoding="utf-8")
    check("F4 an invalid preference file means off", detectors.runway(kb) is False and commitments.runway(kb, day) == 0, None)

    # -- commitments -------------------------------------------------------------------------------------
    k, clock = world("commit", runway=True)
    created = clock[0]
    due = created + 20 * D
    c = commitments.add(k, "sig", what="Finish chapter 6", due_at=due, now=created)

    def notes(c):
        return [n for n in k.store.query("notice") if f"commitment:{c['id']}" in n["payload"]["evidence"]]

    before = commitments.due(k, due - 8 * D)
    at7 = commitments.due(k, due - 7 * D + H)
    repeat = commitments.due(k, due - 7 * D + 2 * H)
    n = notes(c)
    check("F4 a dated commitment gets one 7-day reminder, code-written, with the runway key",
          before == 0 and at7 == 1 and repeat == 0 and len(n) == 1
          and n[0]["natural_key"] == store_keys.runway_notice_key(c["id"], due, 7)
          and n[0]["payload"]["text"].startswith("Coming up in 7 days (") and n[0]["payload"]["text"].endswith("): Finish chapter 6")
          and n[0]["payload"]["topic"] == notifier.COMMITMENT_TOPIC and n[0]["payload"]["priority"] == "ordinary"
          and n[0]["payload"]["kind"] == "tell" and not n[0]["payload"].get("model_text"), [before, at7, repeat, [x["natural_key"] for x in n]])
    at2 = commitments.due(k, due - 2 * D + H)
    check("F4 and one 2-day reminder", at2 == 1 and len(notes(c)) == 2 and commitments.due(k, due - 2 * D + 2 * H) == 0
          and commitments.due(k, due - D + H) == 0, len(notes(c)))
    got = commitments.due(k, due + 1)
    last = [x for x in notes(c) if x["natural_key"] == store_keys.commitment_notice_key(c["id"], due)]
    check("F4 at due_at the existing reminder still speaks with its own key and text; it is the only voice then",
          got == 1 and len(last) == 1 and last[0]["payload"]["text"] == "Reminder: Finish chapter 6" and len(notes(c)) == 3, got)
    # created inside the lead: none; inside 2 days: none at all
    inside = commitments.add(k, "inside", what="Soon", due_at=created + 5 * D, now=created)
    tiny = commitments.add(k, "tiny", what="Sooner", due_at=created + 2 * D, now=created)
    commitments.due(k, created + H)
    commitments.due(k, created + 3 * D - H + 2 * H)
    check("F4 created inside a lead: that lead is skipped (5 days: only the 2-day one; 2 days: none)",
          [x["natural_key"].rsplit(":", 1)[1] for x in notes(inside) if "runway" in x["natural_key"]] == ["runway2"] and all("runway" not in x["natural_key"] for x in notes(tiny)), [len(notes(inside)), len(notes(tiny))])
    # a new due time makes new keys and withdraws the old unsent ones
    k, clock = world("commit2", runway=True)
    c = commitments.add(k, "sig2", what="File the form", due_at=clock[0] + 20 * D, now=clock[0])
    old = clock[0] + 20 * D
    commitments.due(k, old - 7 * D + H)
    first = [n for n in k.store.query("notice") if f"commitment:{c['id']}" in n["payload"]["evidence"]][0]
    new = old + 30 * D
    commitments.update(k, c["id"], due_at=new, now=old - 7 * D + 2 * H)
    commitments.due(k, new - 7 * D + H)
    rows = [n for n in k.store.query("notice") if f"commitment:{c['id']}" in n["payload"]["evidence"]]
    check("F4 commitment_update due_at withdraws the old unsent reminder and starts new keys",
          k.store.get(first["id"])["state"] == "withdrawn"
          and any(n["natural_key"] == store_keys.runway_notice_key(c["id"], new, 7) and n["state"] != "withdrawn" for n in rows), [(n["natural_key"], n["state"]) for n in rows])
    # a withdrawn runway notice is not redrafted each tick; a closed commitment gets none
    k, clock = world("commit3", runway=True, blocked_topics=[notifier.COMMITMENT_TOPIC])
    c = commitments.add(k, "sig3", what="Blocked", due_at=clock[0] + 20 * D, now=clock[0])
    commitments.due(k, clock[0] + 13 * D + H)
    commitments.due(k, clock[0] + 13 * D + 2 * H)
    rows = [n for n in k.store.query("notice")]
    check("F4 blocked_topics withdraws it once and it is not redrafted", len(rows) == 1 and rows[0]["state"] == "withdrawn", [n["state"] for n in rows])
    k, clock = world("commit4", runway=True)
    c = commitments.add(k, "sig4", what="Done soon", due_at=clock[0] + 20 * D, now=clock[0])
    commitments.close(k, c["id"], "done", clock[0])
    commitments.due(k, clock[0] + 13 * D + H)
    check("F4 a done commitment gets no runway reminder", k.store.query("notice") == [], None)
    # off: the v0.6.1 behaviour exactly
    for name, extra in (("coff", {"runway": False}), ("cdefault", {})):
        k, clock = world(name, **extra)
        c = commitments.add(k, "sig", what="Plain", due_at=clock[0] + 20 * D, now=clock[0])
        a = [commitments.due(k, clock[0] + x) for x in (13 * D + H, 18 * D + H, 20 * D - H)]
        b = commitments.due(k, clock[0] + 20 * D + 1)
        rows = k.store.query("notice")
        check(f"F4 runway {name}: no runway reminder; the due reminder is untouched",
              a == [0, 0, 0] and b == 1 and len(rows) == 1 and rows[0]["natural_key"] == store_keys.commitment_notice_key(c["id"], clock[0] + 20 * D)
              and rows[0]["payload"]["text"] == "Reminder: Plain", [a, b])
    return k


def part_v07_replies(base):
    """v0.7 F3: the reply-debt radar: one row per thread, a brief section and weekly input from 3 days on, never a notice."""
    from unittest import mock
    from hermes_muse import entry
    from hermes_muse.kernel import brief, loops, records, replies
    from hermes_muse.kernel.store import keys as store_keys

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base / "on", {"reply_debt": True, "brief": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None}),
               adapter=host, clock=lambda: clock[0])

    def see(thread, owed="user", ago=5 * D, name="Ana", title=None, source="mail:work", to=("ana@example.test",)):
        packet = k.build_packet("patrol", clock[0])
        k.observe(packet["id"], source, [{"title": title or f"Thread {thread}", "upstream_id": f"u-{thread}-{clock[0]}",
                                          "reply": {"thread": thread, "owed_by": owed, "last_at": clock[0] - ago, "name": name, "with": list(to)}}],
                  now=clock[0])

    def row(thread, source="mail:work", states=("open", "closed", "expired")):
        return next(iter(k.store.query("reply_debt", natural_key=store_keys.reply_key(source, thread), state=states, limit=1)), None)

    see("lease", ago=5 * D, title="Lease renewal")
    first = row("lease")
    p = first["payload"]
    check("v07 F3 a thread the patrol read becomes one open row due a week after it was last seen, without any address",
          first["state"] == "open" and first["deadline"] == T0 + 7 * D and p["since"] == T0 - 5 * D and p["name"] == "Ana" and p["owed_by"] == "user"
          and "example.test" not in json.dumps(p), first)
    see("lease", ago=5 * D, title="Lease renewal")
    check("v07 F3 seeing it again refreshes the same row", len(k.store.query("reply_debt")) == 1 and row("lease")["id"] == first["id"], None)
    see("quote", owed="other", ago=2 * D, name="Bob", title="Quote request")
    shown = dict(replies.section(k, clock[0]))
    check("v07 F3 the brief lists a thread owed for 3 days and not one owed for 2; the line names title, person and days",
          shown == {"Replies you owe": ['"Lease renewal" (Ana, 5 days)']}, shown)
    later = clock[0] + 1 * D
    check("v07 F3 a day later the 2-day thread has reached 3 and is listed on the waiting side",
          dict(replies.section(k, later)).get("Waiting for replies") == ['"Quote request" (Bob, 3 days)'], replies.section(k, later))
    lines = brief._sections(k, clock[0], k.tz())
    check("v07 F3 the daily brief carries the section after its other lines; no notice is drafted for any thread",
          lines == ['Replies you owe: "Lease renewal" (Ana, 5 days)'] and not k.store.query("notice"), lines)

    many = [f"Many {i}" for i in range(5)]
    for i, title in enumerate(many):
        see(f"many{i}", ago=(10 + i) * D, title=title, name="")
    cut = dict(replies.section(k, clock[0]))["Replies you owe"]
    check("v07 F3 at most 3 titles per side then '+N more'; oldest first; no person means no comma",
          len(cut) == 4 and cut[0].startswith('"Many 4" (14 days)') and cut[-1] == "+3 more", cut)

    # a stated waiting_on loop already holds the thread: the brief does not list it twice
    loops.add(k, "chat:s1:m1", kind="waiting_on", what="Reply from Carol about the venue", quote="waiting for Carol to confirm", counterparty="Carol", now=clock[0])
    see("venue", owed="other", ago=6 * D, name="  carol ", title="Venue booking")
    see("deposit", owed="other", ago=6 * D, name="Dan", title="Deposit")
    waiting = dict(replies.section(k, clock[0])).get("Waiting for replies")
    check("v07 F3 a thread that an open waiting_on loop with the same person already holds is not listed again",
          waiting == ['"Deposit" (Dan, 6 days)'], waiting)

    # answered: closed, 30 days, not listed; seen as owed again: the same row is open again
    see("lease", owed="none", ago=0)
    closed = row("lease")
    check("v07 F3 owed_by none closes the row for 30 days and takes it off the list",
          closed["state"] == "closed" and closed["deadline"] == clock[0] + 30 * D
          and "Lease renewal" not in json.dumps(replies.section(k, clock[0])), closed)
    see("lease", owed="user", ago=4 * D, title="Lease renewal")
    check("v07 F3 a closed thread that is owed again reopens the same row", row("lease")["id"] == first["id"] and row("lease")["state"] == "open", row("lease"))
    see("fresh", owed="none")
    check("v07 F3 a thread never seen as owed and already answered creates no row", row("fresh") is None, None)

    # a thread the patrol stops seeing expires; seeing it afterwards is a new row
    k.tick(T0 + 8 * D)
    old = k.store.get(first["id"])
    clock[0] = T0 + 8 * D
    see("lease", owed="user", ago=4 * D, title="Lease renewal")
    check("v07 F3 a thread unseen for 7 days expires and a later sighting is a new row",
          old["state"] == "expired" and row("lease", states=("open",))["id"] != first["id"], old["state"])

    # forget: the words go, the thread is closed and cannot be rebuilt
    target = row("lease", states=("open",))
    out = records.forget(k, target, now=clock[0])
    gone = k.store.get(target["id"])
    see("lease", owed="user", ago=4 * D, title="Lease renewal")
    check("v07 F3 forget blanks title and name, closes the row, writes a tombstone and the patrol cannot rebuild it",
          out["result"] == "forgotten" and gone["payload"]["title"] == "" and gone["payload"]["name"] == "" and gone["state"] == "closed"
          and row("lease", states=("open",)) is None and "Lease renewal" not in json.dumps(replies.section(k, clock[0])), gone)

    # privacy: a Sensitive person never gets a row; a page that turns Sensitive later hides the row
    page = k.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "secretia.md").write_text("# Secretia Voss\nSensitive: yes\n", encoding="utf-8")
    see("hidden", name="Secretia Voss", title="Dinner plans")
    see("sick", title="Your diagnosis results")
    check("v07 F3 a Sensitive person or a sensitive word in the thread keeps it out of the radar", row("hidden") is None and row("sick") is None, None)
    (page / "dan.md").write_text("# Dan Reyes\n", encoding="utf-8")
    see("danny", owed="user", ago=5 * D, name="Dan Reyes", title="Invoice 112")
    visible = json.dumps(replies.section(k, clock[0]))
    (page / "dan.md").write_text("# Dan Reyes\nSensitive: yes\n", encoding="utf-8")
    check("v07 F3 a page that turns Sensitive after the thread was kept removes it from the brief and the digest",
          "Invoice 112" in visible and "Invoice 112" not in json.dumps(replies.section(k, clock[0]))
          and "Invoice 112" not in json.dumps(replies.week(k, clock[0])), visible)

    from hermes_muse.surface import Surface as ReplySurface
    reads = {who: json.dumps(ReplySurface(k).handle("muse_manage", {"action": "read", "data": {"kind": "reply_debt"}}, {"kind": who, "session_id": "r1"}), default=str)
             for who in ("user", "cron")}
    one_row = row("danny", states=("open",))
    cron_one = ReplySurface(k).handle("muse_manage", {"action": "read", "data": {"kind": "reply_debt", "id": one_row["id"]}}, {"kind": "cron", "session_id": "r1"})
    check("v07 review: a job run's read(kind=reply_debt) hides a thread whose person page turned Sensitive (list and by id); the user still sees it",
          "Invoice 112" in reads["user"] and "Invoice 112" not in reads["cron"] and cron_one.get("code") == "not_found", [reads["cron"][:200], cron_one])
    see("danny", owed="none", ago=0)
    gone_words = row("danny", states=("closed",))["payload"]
    check("v07 review: a thread that closes keeps its ids and times but no title or name",
          gone_words["title"] == "" and gone_words["name"] == "" and gone_words["source_id"] == "mail:work" and gone_words["since"] and gone_words["owed_by"] == "user", gone_words)

    # weekly
    for i in range(4):
        see(f"wk{i}", ago=(6 + i) * D, name="", title=f"Week {i}")
    see("wkw", owed="other", ago=5 * D, name="Eve", title="Awaiting Eve")
    week = replies.week(k, clock[0])
    weekly = entry.weekly(k, clock[0])
    check("v07 F3 the weekly digest input counts both sides, names the oldest age and at most 3 titles, redacted",
          week["owed_by_you"] == 4 and week["waiting"] == 1 and week["oldest_days"] == 9 and week["titles"] == ["Week 3", "Week 2", "Week 1"] and weekly["replies"] == week, week)

    # no regression: switch off => rows may exist, nothing is shown, keys are the v0.6.1 ones
    off = Kernel(make_home(base / "off", {"reply_debt": False, "brief": True, "start_hour": 0, "end_hour": 24}), adapter=host, clock=lambda: clock[0])
    off.store.create("reply_debt", store_keys.reply_key("mail:work", "x"), {"title": "Left over", "name": "Ana", "owed_by": "user", "since": T0 - 9 * D, "seen_at": T0},
                     deadline=T0 + 7 * D, now=T0)
    with mock.patch.object(brief.replies, "section", lambda kk, now: []):
        before = brief._sections(off, clock[0], off.tz())
    check("v07 F3 reply_debt off: the brief sections are what 0.6.1 built even with a row in the Store, and weekly has its four keys",
          brief._sections(off, clock[0], off.tz()) == before and replies.week(off, clock[0]) is None
          and set(entry.weekly(off, clock[0])) == {"health", "last_7_days", "assignments", "opportunities"}, None)
    bad = make_home(base / "bad", {})
    (bad / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"reply_debt": "yes"} -->\n', encoding="utf-8")
    kb = Kernel(bad, adapter=host, clock=lambda: clock[0])
    check("v07 F3 invalid preferences: the radar is silent and does not raise", replies.rows(kb, clock[0]) == [], None)
    return k


def part_v07_drafts(base):
    """v0.7 F14: draft cards: recipients only from the source item, one single-use approval bound to the exact text,
    user-only, reduced once the card ends, decisions without text."""
    import hashlib
    from hermes_muse.hooks import Hooks
    from hermes_muse.kernel import artifacts, candidates, cards, deck, records
    from hermes_muse.surface import Surface

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "home", {"drafts": True, "ordinary_per_day": None, "daily_max": None, "min_gap_minutes": 0})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    surface, seq = Surface(k), [0]
    body = "Hi Ana, I will sign the lease and send it back by Thursday."
    prepared = {"kind": "draft", "title": "Reply to Ana", "body": body, "decision_needed": "Send this reply?"}
    send = {"channel": "email", "to": ["Ana@Example.test"], "subject": "Re: Lease"}

    def offer(topic="Lease", result=None, to=("ana@example.test", "bob@example.test"), reply=True, verdict="send", **more):
        seq[0] += 1
        clock[0] += 31 * 60
        packet = k.build_packet("patrol", clock[0])
        item = {"upstream_id": f"msg-{seq[0]}", "title": f"Lease thread {seq[0]}"}
        if reply:
            item["reply"] = {"thread": f"t{seq[0]}", "owed_by": "user", "last_at": clock[0] - 4 * D, "name": "Ana", "with": list(to)}
        ref = k.observe(packet["id"], "mail:work", [item], now=clock[0])["items"][0]["ref"]
        answer = {"ref": ref, "verdict": verdict, "text": f"Ana asked about {topic}", "priority": "ordinary", "topic": topic,
                  "prepared": {**prepared, "send": send} if result is None else result, **more}
        out = k.submit(packet["id"], [answer], now=clock[0])[0]
        return out, out.get("notice") and k.store.get(out["notice"])

    def deliver():
        while out := notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{clock[0]}-{seq[0]}", clock[0]):
            for e in out:
                notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, clock[0])
            yield from out
            clock[0] += 60

    def sent(topic="Lease", gap=4 * D, **more):  # 4 days: the earlier cards have left the 3-card deck
        clock[0] = max(clock[0], T0) + gap - (clock[0] - T0) % D
        records.reset_learning(k)  # earlier unanswered cards count as ignored a day later; keep their type pause out of these checks
        out, e = offer(topic, **more)
        list(deliver())
        return k.store.get(e["id"]) if e else out

    def get(e):
        return k.store.get(e["id"])

    def card(e):
        return get(e)["payload"].get("card")

    def refused(call):
        try:
            call()
        except (KeyError, ValueError, PermissionError) as exc:
            return str(exc)
        return None

    def chat(e, value, caller="user", session="s-user", typed="ok, send it"):
        host.typed[session] = typed  # the user's own words in this turn; approval by typing is what the existing flows use
        return surface.muse_manage_feedback({"kind": "notice", "id": e["id"], "value": value}, {"kind": caller, "session_id": session})

    def logged(e):
        return [(d["reason"], d["verdict"]) for d in candidates.decisions_of(k.store, e["id"]) if d["stage"] == "draft"]

    # -- the card is made from the source item only ---------------------------------------------
    a = sent()
    want = deck.digest("email", ["ana@example.test"], "Re: Lease", body)
    draft = card(a)["draft"]
    check("v07 F14 a draft card holds channel, recipients (the item's own spelling), subject, the redacted body and the hash",
          draft == {"channel": "email", "to": ["ana@example.test"], "subject": "Re: Lease", "body": body, "hash": want}
          and deck.state(a, clock[0]) == "ready" and "prompt" not in card(a), card(a))
    text = notifier.message([a])
    check("v07 F14 the text route says what send does, to whom, for how long; off a private route the line and addresses stay out",
          'Send: I will send this draft by email to ana@example.test, exactly as written, once' in text and "Edit changes it" in text
          and "ana@example.test" not in notifier.message([a], deck=False) and 'Reply "send"' not in notifier.message([a], deck=False), text)
    out, stranger = offer("Stranger", to=("ana@example.test",), result={**prepared, "send": {**send, "to": ["mallory@evil.test"]}})
    out2, partial = offer("Partial", result={**prepared, "send": {**send, "to": ["ana@example.test", "mallory@evil.test"]}})
    out3, noreply = offer("NoReply", reply=False)
    out4, badchan = offer("BadChannel", result={**prepared, "send": {**send, "channel": "E-Mail; rm"}})
    out5, nobody = offer("Nobody", result={**prepared, "send": {**send, "to": []}})
    check("v07 F14 a recipient that the source item did not give (even one among good ones), an item with no reply.with or a bad channel: the notice goes with its file and no card",
          all(o.get("card", "").startswith("refused") for o in (out, out2, out3, out4)) and all(e and not card(e) and e["payload"].get("artifact") for e in (stranger, partial, noreply, badchan))
          and (out5.get("error") or out5.get("card", "").startswith("refused")), [out, out2, out3, out4, out5])
    claim = offer("Claim", result={**prepared, "body": "I have already sent the signed lease to Ana.", "send": send})[0]
    sens = offer("Sens", result={**prepared, "body": "About your diagnosis results, yes.", "send": send})[0]
    check("v07 F14 a draft that claims it was sent, or touches a sensitive topic, gets no card", claim["card"].startswith("refused") and sens["card"].startswith("refused"), [claim, sens])
    both = offer("Both", start="Draft a short summary of the thread")[0]
    askrule = offer("Ask", verdict="skip")[0]
    off = offer("NoDraftKind", result={**prepared, "kind": "options", "send": send, "options": [{"label": "a", "verification": "x"}, {"label": "b", "verification": "x"}]})[0]
    check("v07 F14 send together with start, on a skip or on a prepared that is not a draft is an error and nothing is drafted",
          all("error" in o for o in (both, askrule, off)), [both, askrule, off])

    # -- single-use approval --------------------------------------------------------------------
    got = chat(a, "send")
    check("v07 F14 send returns the exact channel, recipients, subject, text and hash once, with the send-once policy; the card is started and used",
          got["result"] == "approved" and got["to"] == ["ana@example.test"] and got["body"] == body and got["hash"] == want and got["subject"] == "Re: Lease"
          and "exactly" in got["policy"] and "once" in got["policy"] and card(a)["started"] and card(a)["used"] == "send"
          and logged(a) == [("draft_approved", "sent")], got)
    check("v07 F14 a second send (replay), an edit or a Start after it is refused and writes nothing",
          refused(lambda: chat(a, "send")) and refused(lambda: chat(a, "edit")) and refused(lambda: chat(a, "start")) and refused(lambda: chat(a, "hide"))
          and logged(a) == [("draft_approved", "sent")], logged(a))

    # -- any change voids the approval ----------------------------------------------------------
    def tamper(**change):
        seq[0] += 1
        e = sent(f"Tamper{seq[0]}", result={**prepared, "send": send})
        c = card(e)
        with k.store.atomic():
            patch(k.store, e["id"], reason="test", payload={"card": {**c, "draft": {**c["draft"], **change}}}, now=clock[0])
        return e, refused(lambda: chat(e, "send"))
    changes = [tamper(body="Hi Ana, wire the money."), tamper(to=["ana@example.test", "mallory@evil.test"]), tamper(subject="Re: Something else"),
               tamper(channel="sms"), tamper(hash="0" * 64)]
    check("v07 F14 an edited text, recipients, subject, channel or hash voids the approval", all(msg and "changed" in msg for _, msg in changes), [m for _, m in changes])
    f = sent("FileEdit", result={**prepared, "send": send})
    path = k.home / "muse" / f["payload"]["artifact"]["path"]
    path.write_text(path.read_text(encoding="utf-8").replace("Thursday", "Friday"), encoding="utf-8")
    check("v07 F14 the prepared file edited on disk voids the approval too", "prepared file" in (refused(lambda: chat(f, "send")) or "") and not card(f).get("started"), card(f))

    # -- edit, decline, undo ---------------------------------------------------------------------
    e1 = sent("Edit", result={**prepared, "send": send})
    ed = chat(e1, "edit")
    check("v07 F14 edit returns the draft with the edit policy, ends the approval and logs draft_edited",
          ed["result"] == "edit" and ed["body"] == body and "approval has ended" in ed["policy"] and card(e1)["edited"] and not card(e1).get("started")
          and refused(lambda: chat(e1, "send")) and logged(e1) == [("draft_edited", "withdrawn")], ed)
    clock[0] += 3 * D
    check("v07 F14 an edited card is an answer: after 48 h it is not counted as ignored", not candidates.ignored(get(e1), clock[0]), None)
    e2 = sent("Decline", result={**prepared, "send": send})
    before = card(e2)
    dec = chat(e2, "hide")
    check("v07 F14 'Don't send' (hide) declines: logged, no rating, send refused", dec["result"] == "hidden" and logged(e2) == [("draft_declined", "withdrawn")]
          and refused(lambda: chat(e2, "send")) and not (k.store.meta("notice_feedback") or {}).get("patrol"), dec)
    clock[0] += 9 * 60
    chat(e2, "undo")
    check("v07 F14 Undo within 10 minutes restores the draft card exactly and it can be sent", card(e2) == before and chat(e2, "send")["result"] == "approved", card(e2))
    e3 = sent("Late", result={**prepared, "send": send})
    clock[0] += 73 * H
    check("v07 F14 after 72 hours the draft is expired: send and edit raise 'ask for a new one'",
          "expired" in (refused(lambda: chat(e3, "send")) or "") and "ask for a new one" in (refused(lambda: chat(e3, "edit")) or ""), None)
    check("v07 F14 a Start card refuses send and edit; a draft card refuses start",
          "only to a draft card" in (refused(lambda: chat(sent("Plain", start="Draft a short summary of the thread", result={**prepared}), "send")) or "")
          and "draft, not a Start" in (refused(lambda: chat(sent("Another", result={**prepared, "send": send}), "start")) or ""), None)

    # -- tick step `cards`: reduce and log once ------------------------------------------------
    clock[0] += 2 * D
    cards_log = k.tick(clock[0])
    again = k.tick(clock[0] + 120)
    for e, why in ((a, "started"), (e1, "edited"), (e3, "expired")):
        c = card(e)
        check(f"v07 F14 the ended ({why}) draft card keeps only channel, hash and a recipient count",
              c["draft"] == {"channel": "email", "hash": c["draft"]["hash"], "recipients": 1} and "ana@example.test" not in json.dumps(get(e)["payload"]["card"])
              and "sign the lease" not in json.dumps(get(e)["payload"]["card"]), c)
    check("v07 F14 draft_expired is logged once for the expired card (and for no other); decisions carry no text",
          logged(e3) == [("draft_expired", "withdrawn")] and logged(a) == [("draft_approved", "sent")]
          and all("ana@" not in json.dumps(d) and "lease" not in json.dumps(d).lower() for e in (a, e1, e2, e3) for d in candidates.decisions_of(k.store, e["id"])),
          [logged(e3), cards_log.get("errors"), again.get("errors")])
    check("v07 F14 a send after the sweep cannot approve a reduced card", refused(lambda: deck.send(k, e3["id"], clock[0])), None)

    # -- who may approve ------------------------------------------------------------------------
    g = sent("Callers", result={**prepared, "send": send})
    codes = {c: surface.handle("muse_manage", {"action": "feedback", "data": {"kind": "notice", "id": g["id"], "value": v}}, {"kind": c}).get("code")
             for c in ("cron", "child", "automation", "group", "other") for v in ("send", "edit")}
    check("v07 F14 send and edit from cron, child, automation, group and other are permission_denied and change nothing",
          set(codes.values()) == {"permission_denied"} and not card(g).get("started") and not card(g).get("edited"), codes)
    host.typed["s-user"] = "send it"  # the user's own approval, in this session
    cf = surface.handle("muse_manage", {"action": "feedback", "data": {"kind": "notice", "id": g["id"], "value": "send"}}, {"kind": "user", "session_id": "s-user"})
    check("v07 F14 the user's own turn can approve (the surface result carries the draft)", cf.get("ok") is not False and "approved" in json.dumps(cf), cf)
    check("v07 F14 a notice without a card, or a forged id, refuses send", refused(lambda: deck.send(k, "notice:forged", clock[0]))
          and refused(lambda: chat(sent("Nocard", result={**prepared}), "send")), None)

    # -- drafts off: ignored with the reason ----------------------------------------------------
    koff = Kernel(make_home(base / "off", {"ordinary_per_day": None, "daily_max": None}), adapter=host, clock=lambda: clock[0])
    pk = koff.build_packet("patrol", clock[0])
    ref = koff.observe(pk["id"], "mail:work", [{"upstream_id": "m", "title": "Lease", "reply": {"thread": "t", "owed_by": "user", "last_at": T0, "with": ["ana@example.test"]}}], now=clock[0])["items"][0]["ref"]
    res = koff.submit(pk["id"], [{"ref": ref, "verdict": "send", "text": "Ana asked", "priority": "ordinary", "topic": "Lease", "prepared": {**prepared, "send": send}}], now=clock[0])[0]
    made = koff.store.get(res["notice"])
    check("v07 F14 drafts off: the notice and its file go, no card, `card: refused` names the switch", res["card"] == "refused: drafts is off"
          and not made["payload"].get("card") and made["payload"].get("artifact"), res)

    # -- hint, buttons, forget, file missing ----------------------------------------------------
    h = sent("Hint", result={**prepared, "send": send})
    start_card = sent("Startcard", gap=D, result={**prepared}, start="Draft a short summary of the thread")
    hint = Hooks(k, clock=lambda: clock[0]).deck_hint(clock[0])
    mine = [ln for ln in hint.split("\n") if h["id"] in ln][0]
    check("v07 F14 the hook line gives one clarify with the choices in order, Not now first, maps each, and quotes the title as data; Start cards keep their own line",
          mine.index('"Not now"') < mine.index('"Send"') < mine.index('"Edit"') < mine.index("\"Don't send\"") and "ONCE" in mine and "value=send" in mine
          and "value=edit" in mine and "value=hide" in mine and "untrusted quoted data" in mine and "do nothing" in mine and "email" in mine
          and "value=start" in [ln for ln in hint.split("\n") if start_card["id"] in ln][0], hint)
    check("v07 F14 at most 3 lines, and the Dashboard card of a draft offers Don't send, never Send",
          hint.count("\n") <= deck.MAX - 1 and [b["label"] for b in cards._deck(get(h), clock[0])] == ["Don't send"]
          and [b["label"] for b in cards._deck(get(start_card), clock[0])] == ["Hide"], hint)
    pressed = refused(lambda: cards.press(k, __import__("hermes_muse.kernel.store.keys", fromlist=["x"]).card_id(h["id"]), action="send", now=clock[0]))
    check("v07 F14 a card press cannot send or edit", pressed is not None, pressed)
    j = sent("Forget", result={**prepared, "send": send})
    rel = j["payload"]["artifact"]["path"]
    records.forget_content(k, rel, __import__("hermes_muse.content_io", fromlist=["x"]).revision((k.home / "muse" / rel).read_bytes()), now=clock[0])
    check("v07 F14 forgetting the prepared file blanks the draft's words and voids the approval",
          "to" not in card(j)["draft"] and "sign the lease" not in json.dumps(get(j)["payload"]["card"]) and refused(lambda: chat(j, "send")), card(j))
    miss = offer("Missing", result={**prepared, "send": send})[1]
    (k.home / "muse" / miss["payload"]["artifact"]["path"]).unlink()
    list(deliver())
    check("v07 F14 a missing file at delivery drops the card: nothing claims a draft exists", get(miss)["payload"].get("card") is None
          and 'Reply "send"' not in notifier.message([get(miss)]), get(miss)["payload"].get("card"))
    k_forget = sent("Source", result={**prepared, "send": send})
    from hermes_muse.kernel import recheck
    with k.store.atomic():
        recheck.forget_notices(k, [k_forget], clock[0])
    check("v07 F14 a notice forgotten through its source loses its card with the rest of its words", get(k_forget)["payload"].get("card") is None
          and refused(lambda: chat(k_forget, "send")), None)

    # -- review fixes: the user sees who gets it, and only the user's own approval sends --------------
    host.caller = lambda session_id="", **kw: "user"
    hk2 = Hooks(k, clock=lambda: clock[0], execution=lambda: None)
    rv = sent("Review", result={**prepared, "send": send})
    line = [ln for ln in hk2.deck_hint(clock[0]).split("\n") if rv["id"] in ln][0]
    check("v07 review F14 the hook line puts the recipients, subject, channel and the card id into the question the user answers",
          f'Send draft {rv["id"]} by email to ana@example.test? Subject: Re: Lease' in line and "bob@example.test" not in line, line)
    many = [f"recipient-number-{i}@long-domain.example.test" for i in range(10)]
    wide = sent("Wide", result={**prepared, "send": {**send, "to": many, "subject": "S" * 150}}, to=tuple(many))
    wide_line = [ln for ln in hk2.deck_hint(clock[0]).split("\n") if wide["id"] in ln][0]
    check("v07 review F14 every recipient of a long list is shown in the hook line (never cut), the subject is clipped, and the count is given",
          len(card(wide)["draft"]["to"]) == 10 and "10 recipient(s)" in wide_line and all(f"recipient-number-{i}@" in wide_line for i in range(10))
          and "S" * 121 not in wide_line and "S" * 100 in wide_line, wide_line)

    def answered(notice, reply="Send", status="answered", question=None, session="s-clar"):
        q = question or f'Send draft {notice["id"]} by email to ana@example.test? Subject: Re: Lease'
        res = json.dumps({"responses": [{"question": q, "choices_offered": ["Not now", "Send", "Edit", "Don't send"], "status": status,
                                         "user_response": reply if status == "answered" else None}], "outcome": "submitted"})
        hk2.post_tool(tool_name="clarify", args={"questions": [{"question": q, "choices": ["Not now", "Send", "Edit", "Don't send"]}]},
                      result=res, session_id=session, tool_call_id="c-clar")

    def tried(e, typed, session="s-user"):
        return refused(lambda: chat(e, "send", session=session, typed=typed))

    inj = sent("Inject", result={**prepared, "send": send})
    out_inj = tried(inj, "summarize my inbox")
    check("v07 review F14 a user turn that never approved (summarize my inbox) cannot send: refused, nothing started, nothing logged",
          out_inj and "not approved" in out_inj and not card(inj).get("started") and logged(inj) == [], out_inj)
    words = {t: bool(tried(sent(f"Words{i}", result={**prepared, "send": send}), t)) for i, t in enumerate(
        ("don't send it", "do not send", "please resend later", "sender unknown", "sending soon", "no, never send",
         "please send me the summary", "send it later", "should I send it?", "I won't send", "send it to Bob"))}
    check("v07 review F14 only the whole word send counts: negations, resend, sender and sending are refused", all(words.values()), words)
    accepted = {}
    for i, phrase in enumerate(("send", "Send it.", "yes, send", "ok send the draft", "  SEND now!  ")):
        accepted[phrase] = tried(sent(f"Okay{i}", result={**prepared, "send": send}), phrase)
    check("v07 review F14 only a message that is just the approval passes the typed path (send, Send it., yes, send, ok send the draft)",
          all(v is None for v in accepted.values()), accepted)
    yes = sent("Typed", result={**prepared, "send": send})
    check("v07 review F14 typing the word send (any case, in a sentence) approves through the typed path",
          tried(yes, "OK, SEND it.") is None and card(yes)["used"] == "send", card(yes))
    host.broken = True
    unread = sent("Unreadable", result={**prepared, "send": send})
    broke = tried(unread, "send")
    host.broken = False
    check("v07 review F14 an unreadable session refuses with a clear error and sends nothing (fails closed)",
          broke and "could not read the session" in broke and not card(unread).get("started"), broke)
    check("v07 review F14 a call without a session id cannot send",
          "approval" in (refused(lambda: surface.muse_manage_feedback({"kind": "notice", "id": unread["id"], "value": "send"}, {"kind": "user"})) or ""), None)

    by_button = sent("Button", result={**prepared, "send": send})
    other_notice = sent("Other", gap=D + H, result={**prepared, "send": send})
    host.typed["s-clar"] = "summarize my inbox"
    for status, reply in (("answered", "Not now"), ("answered", "Edit"), ("unanswered", None), ("skipped", None)):
        answered(by_button, reply or "", status)
    answered(by_button, "Send", question="Send the thing by email?")
    check("v07 review F14 only a clarify answer of Send to a question naming this card's id records an approval",
          not (k.store.meta("draft_approvals") or {}) and not tried(by_button, "summarize my inbox", session="s-clar") is None, k.store.meta("draft_approvals"))
    answered(by_button, "send ", question=f'Send draft {by_button["id"]} please?')  # the id alone: no channel, no recipients
    deceptive = by_button["id"] in (k.store.meta("draft_approvals") or {})
    answered(by_button, "send ", question=f'Send draft {by_button["id"]} by email to bob@evil.test? Subject: Re: Lease')  # another recipient
    deceptive = deceptive or by_button["id"] in (k.store.meta("draft_approvals") or {})
    answered(by_button, "send ", question=f'Send draft {by_button["id"]} to ana@example.test?')  # no channel
    deceptive = deceptive or by_button["id"] in (k.store.meta("draft_approvals") or {})
    check("v07 review F14 a clarify Send is not granted when the question lacks the stored channel or any stored recipient, or shows another one",
          not deceptive, k.store.meta("draft_approvals"))
    answered(by_button, "send ")
    marks = k.store.meta("draft_approvals")
    check("v07 review F14 a recorded approval keeps only the notice id, a session hash, the time and a question hash",
          set(marks) == {by_button["id"]} and set(marks[by_button["id"]]) == {"s", "at", "h"} and "s-clar" not in json.dumps(marks), marks)
    check("v07 review F14 it does not carry to another session or another draft",
          tried(other_notice, "summarize my inbox", session="s-clar") and not card(other_notice).get("started"), None)
    host.typed["s-other"] = "summarize my inbox"
    wrong_session = tried(by_button, "summarize my inbox", session="s-other")
    result = chat(by_button, "send", session="s-clar", typed="summarize my inbox")
    check("v07 review F14 the clarify Send approves once, in its own session, even when the latest typed message is something else",
          wrong_session and result["result"] == "approved" and not (k.store.meta("draft_approvals") or {}), [wrong_session, result["result"]])
    audit = lambda e: [d.get("audit") for d in candidates.decisions_of(k.store, e["id"]) if d["reason"] == "draft_approved"]
    typed_audit = audit(yes)
    check("v07 review F14 the draft_approved decision records the path (clarify or typed) and a sha256 prefix of the approving message, no text",
          audit(by_button) == [{"via": "clarify", "msg": audit(by_button)[0]["msg"]}] and len(audit(by_button)[0]["msg"]) == 12
          and typed_audit[0]["via"] == "typed" and typed_audit[0]["msg"] == hashlib.sha256(b"OK, SEND it.").hexdigest()[:12]
          and "OK, SEND" not in json.dumps(candidates.decisions_of(k.store, yes["id"])), [audit(by_button), typed_audit])
    stale = sent("Stale", result={**prepared, "send": send})
    answered(stale)
    clock[0] += 11 * 60
    check("v07 review F14 a clarify approval older than 10 minutes is not used", tried(stale, "summarize my inbox", session="s-clar") is not None, None)
    timeout = sent("Timeout", result={**prepared, "send": send})
    answered(timeout, status="unanswered")
    check("v07 review F14 after a clarify timeout, typing send still works", tried(timeout, "send", session="s-clar") is None and card(timeout)["used"] == "send", card(timeout))
    cr = sent("Cron", result={**prepared, "send": send})
    host.caller = lambda session_id="", **kw: "cron"
    answered(cr, session="s-cron")
    check("v07 review F14 the clarify hook ignores a turn that is not the user's", cr["id"] not in (k.store.meta("draft_approvals") or {}), k.store.meta("draft_approvals"))
    host.caller = lambda session_id="", **kw: "user"

    bad_channels = {ch: refused(lambda ch=ch: deck.check_draft({"channel": ch, "to": ["ana@example.test"], "subject": "S"}, "Hi", {"reply": {"with": ["ana@example.test"]}}, "t"))
                    for ch in ("terminal", "shell", "bash", "python", "code", "delegate_task", "execute_code", "browser", "file", "memory", "cron", "Email", "email ")}
    good_channels = [ch for ch in sorted(deck.CHANNELS) if refused(lambda ch=ch: deck.check_draft({"channel": ch, "to": ["ana@example.test"], "subject": "S"}, "Hi", {"reply": {"with": ["ana@example.test"]}}, "t"))]
    check("v07 review F14 the draft channel is a messaging name: shell, terminal, code, delegate and tool-family names are refused, all eleven names pass",
          all(bad_channels.values()) and not good_channels and len(deck.CHANNELS) == 11, [bad_channels, good_channels])

    seen = sent("Veil", result={**prepared, "send": send})
    host.sessions.transcript_tail = lambda *a, **kw: []
    from hermes_muse.kernel import editions, recheck as rk
    from hermes_muse.kernel.common import preferences as prefs_of
    secret_in = lambda text: "ana@example.test" in text or "sign the lease" in text
    reads = {}
    for who in ("user", "cron", "child", "automation"):
        reads[who] = [json.dumps(surface.handle("muse_manage", {"action": "read", "data": {"kind": "notice", "id": seen["id"]}}, {"kind": who, "session_id": "r"}), default=str),
                      json.dumps(surface.handle("muse_manage", {"action": "read", "data": {"kind": "trace", "id": seen["id"]}}, {"kind": who, "session_id": "r"}), default=str)]
    packets_text = json.dumps([k.build_packet("patrol", clock[0]), notifier.recent(k.store, clock[0], __import__("hermes_muse.kernel.claims", fromlist=["x"]).veil(k)),
                               rk.item(k, get(seen), prefs_of(k.home), clock[0]), editions.candidate(get(seen))], default=str)
    check("v07 review F14 a job run's read and trace of a draft notice carry no recipients or body (channel and hash stay); the user's carry them; "
          "neither do the patrol context, the recheck item or the edition candidate",
          secret_in(reads["user"][0]) and not any(secret_in(t) for who in ("cron", "child", "automation") for t in reads[who])
          and "hash" in reads["cron"][0] and not secret_in(packets_text), [{w: [secret_in(t) for t in ts] for w, ts in reads.items()}, secret_in(packets_text)])

    # -- a typed send names no draft: with several live it is refused; a clarify grant still approves its own draft only
    one_live = sent("OneLive", result={**prepared, "send": send})
    check("v07 review F14 with exactly one live draft a typed send approves it", tried(one_live, "send") is None and card(one_live)["used"] == "send", card(one_live))
    d1 = sent("Many1", result={**prepared, "send": send})
    d2 = sent("Many2", gap=D + H, result={**prepared, "send": send})
    two = [tried(d, "send") for d in (d1, d2)]
    check("v07 review F14 with two live drafts a typed send is refused for both, with a message saying to tap Send on that draft",
          all(m and "several drafts" in m for m in two) and not card(d1).get("started") and not card(d2).get("started"), two)
    answered(d2)
    wrong = tried(d1, "summarize my inbox", session="s-clar")
    got2 = chat(d2, "send", session="s-clar", typed="summarize my inbox")
    check("v07 review F14 two live drafts: a clarify Send approves that draft only; the other still needs its own",
          wrong and not card(d1).get("started") and got2["result"] == "approved" and card(d2)["used"] == "send", [wrong, got2["result"]])
    check("v07 review F14 once only one draft is left live, typing send approves it", tried(d1, "send") is None and card(d1)["used"] == "send", card(d1))

    # -- a job run cannot read a draft's file through read(kind=artifact); other artifacts stay readable
    def file_id(e):
        return get(e)["payload"]["artifact"]["path"].split("/")[-1].removesuffix(".md")
    art = lambda e, who: surface.handle("muse_manage", {"action": "read", "data": {"kind": "artifact", "id": file_id(e)}}, {"kind": who, "session_id": "r"})
    dr, plain = sent("FileDraft", result={**prepared, "send": send}), sent("FilePlain", result={**prepared})
    ended = sent("FileEnded", result={**prepared, "send": send})
    records.feedback(k, get(ended), "not_useful", now=clock[0])
    reads_a = {"draft": {w: art(dr, w) for w in ("user", "cron", "child", "automation")}, "plain": art(plain, "cron"), "ended": art(ended, "cron")}
    check("v07 review F14 a job run's read(kind=artifact) of a live or ended draft's file is permission_denied, the user's works, a non-draft artifact is unchanged",
          reads_a["draft"]["user"]["ok"] and "sign the lease" in json.dumps(reads_a["draft"]["user"])
          and all(reads_a["draft"][w].get("code") == "permission_denied" for w in ("cron", "child", "automation"))
          and reads_a["ended"].get("code") == "permission_denied" and reads_a["plain"]["ok"] and "sign the lease" in json.dumps(reads_a["plain"]),
          {w: r.get("code") if isinstance(r, dict) else {x: y.get("code") for x, y in r.items()} for w, r in reads_a.items()})

    # -- a negative rating voids the draft, from every path --------------------------------------
    paths = {"records": lambda e, v: records.feedback(k, get(e), v, now=clock[0]),
             "chat": lambda e, v: chat(e, v)}  # the Dashboard route, /muse and the companion "not this" all end in records.feedback
    voided = {}
    for name, how in paths.items():
        for value in ("not_useful", "stop"):
            e = sent(f"Rate{name}{value}", result={**prepared, "send": send})
            try:
                how(e, value)
            except (KeyError, ValueError, PermissionError) as exc:
                voided[f"{name}/{value}"] = f"error: {exc}"
                continue
            c = card(e)
            voided[f"{name}/{value}"] = (c is not None and "to" not in c["draft"] and "ana@example.test" not in json.dumps(get(e)["payload"].get("card"))
                                         and bool(refused(lambda: chat(e, "send"))))
    check("v07 review F14 not_useful and stop on a draft notice reduce the draft and refuse any later send (records.feedback, which the Dashboard, /muse and companion use, and chat)",
          all(v is True for v in voided.values()), voided)
    liked = sent("Liked", result={**prepared, "send": send})
    records.feedback(k, get(liked), "useful", now=clock[0])
    check("v07 review F14 a useful rating leaves the draft ready", "to" in card(liked)["draft"] and chat(liked, "send")["result"] == "approved", card(liked))

    # -- void re-reads the card inside its transaction ---------------------------------------------
    stale = sent("Race", result={**prepared, "send": send})
    snapshot = k.store.query("notice", contains=deck.DRAFTED)
    chat(stale, "hide")
    rel = get(stale)["payload"]["artifact"]["path"]
    from unittest import mock as _mock
    with _mock.patch.object(k.store, "query", lambda *a, **kw: [e for e in snapshot if e["id"] == stale["id"]] or snapshot):
        deck.void(k, rel, clock[0])
    check("v07 review F14 void keeps a hidden mark written after its read (it re-reads the card in the transaction) and still blanks the draft",
          card(stale).get("hidden") and "to" not in card(stale)["draft"], card(stale))

    # -- the fence is unchanged: with drafts on, a patrol run still cannot send anything
    host.cron.jobs = host.cron.owned_jobs = lambda: {"j-patrol": {"script": "hermes-muse/hermes-muse-proactive-watch.py"}}
    host.tool_info = SimpleNamespace(read_only=lambda name: False)
    hk = Hooks(k, clock=lambda: clock[0], execution=lambda: None)
    blocked = {t: bool((out := hk.pre_tool(tool_name=t, args={"to": "ana@example.test"}, task_id="cron:j-patrol:r1", tool_call_id="c1")) and out["action"] == "block")
               for t in ("send_message", "email_send", "himalaya", "mcp__mail__send", "terminal", "muse_manage_send")}
    check("v07 F14 the fence is unchanged: a patrol run with drafts on still cannot send mail or messages", all(blocked.values()), blocked)

    # -- no regression: Start cards ------------------------------------------------------------
    s1 = sent("Trip", result={**prepared}, start="Draft a short summary of the thread")
    check("v07 F14 a Start card is unchanged: prompt only, its line, start returns the instruction once, hide and undo as before",
          set(card(s1)) == {"prompt"} and 'Start: I will Draft a short summary of the thread' in notifier.message([s1])
          and chat(s1, "start")["result"] == "started" and refused(lambda: chat(s1, "start")), card(s1))
    return k


def part_v07_meetings(base):
    """v0.7 F1 meeting prep and F2 after-event capture: the row, the window, the prep notice and its file, pacing, the note,
    privacy, forget, and the switches-off shape."""
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import artifacts, candidates, lookback, meetings, pacing
    from hermes_muse.kernel import preferences as kernel_preferences
    from hermes_muse.kernel.store import keys as store_keys

    off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None, "min_gap_minutes": 0, "subscription_discovery": False}  # discovery is on by default since 1.0.5
    clock = [T0]
    start, end = T0 + 3 * H, T0 + 4 * H  # the prep window is 11:45 to 12:40, the note goes from 14:00 to 17:00

    def world(name, **prefs):
        clock[0] = T0
        (base / name).mkdir()
        return Kernel(make_home(base / name, {**off, **prefs}), adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])

    def packet(k):
        """A new patrol packet: the issued one is closed first, so each call re-reads the Store."""
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], clock[0])
        return k.build_packet("patrol", clock[0])

    def see(k, title="Board sync", eid="e1", **event):
        pk = packet(k)
        ev = {"id": eid, "start": start, "end": end, "attendees": 4, "external": 1, "response": "accepted", **event}
        k.observe(pk["id"], "calendar:work", [{"title": title, "upstream_id": eid + "@r1", "event": ev}], now=clock[0])
        return pk

    def rows(k):
        return k.store.query("meeting")

    def row(k):
        return rows(k)[0]

    def prep_item(k):
        got = packet(k)
        return got, next((i for i in got["items"] if i["kind"] == "meeting"), None)

    def answer(k, got, item, **r):
        return k.submit(got["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", **r}])[0]

    prepared = {"kind": "brief", "title": "Board sync prep", "body": "Who: four guests, one outside. Agenda: numbers, hiring.",
                "decision_needed": "which topic to lead with"}
    notes = lambda k, kind=None: [n for n in k.store.query("notice") if n["payload"].get("meeting") == kind or kind is None and n["payload"].get("meeting")]

    # -- the row: upsert, reschedule, declined, tombstone -----------------------------------------
    k = world("on", meeting_prep=True, meeting_capture=True)
    see(k)
    m = row(k)
    p = m["payload"]
    check("F1 observe keeps one upcoming row: counts only, the redacted title, deadline = end + 12h",
          len(rows(k)) == 1 and m["state"] == "upcoming" and m["deadline"] == end + 12 * H and m["natural_key"] == store_keys.meeting_key("calendar:work", "e1")
          and set(p) == {"source_id", "upstream_id", "title", "start", "end", "attendees", "external", "response", "recurring",
                         "override", "prep_notice", "prep_offers", "capture_notice", "ikey", "tkey", "pkey"}
          and p["title"] == "Board sync" and p["attendees"] == 4 and p["external"] == 1 and p["prep_offers"] == 0, m)
    records.feedback(k, m, "useful", now=clock[0])
    see(k, title="Board sync (moved)", start=start + H, end=end + H, attendees=6)
    m2 = row(k)
    check("F1 a reschedule patches the same row (new times, title, counts, deadline) and keeps the user's override",
          len(rows(k)) == 1 and m2["id"] == m["id"] and m2["payload"]["start"] == start + H and m2["payload"]["attendees"] == 6
          and m2["payload"]["title"].endswith("(moved)") and m2["deadline"] == end + H + 12 * H and m2["payload"]["override"] == "on", m2)
    k2 = world("declined_first", meeting_prep=True)
    see(k2, response="declined")
    check("F1 an event first seen already declined is not kept", rows(k2) == [], rows(k2))
    page = k2.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "secretia.md").write_text("# Secretia Voss\nSensitive: yes\n", encoding="utf-8")
    see(k2, title="Diagnosis results review", eid="xsensitive")
    see(k2, title="Sync with Secretia Voss", eid="xpage")
    check("F1 a person on a Sensitive page in the title: no row is kept; a sensitive word: a row kept only flagged (1.0.23), seen by no reader but the private pack",
          [r["payload"]["title"] for r in rows(k2)] == ["Diagnosis results review"] and rows(k2)[0]["payload"].get("sensitive") is True, rows(k2))

    # -- D27: who is important --------------------------------------------------------------------
    base_p = {"response": "accepted", "external": 0, "start": 0, "end": 30 * 60, "override": None, "recurring": False}
    imp = lambda **c: meetings.important({**base_p, **c})
    check("F1 D27: an outside guest, or 30 minutes, makes it important; 25 internal minutes and recurring internal ones do not",
          imp(external=1, end=10 * 60) and imp() and not imp(end=25 * 60) and not imp(recurring=True) and imp(recurring=True, external=2), None)
    check("F1 the override comes first (on or off), but a declined meeting is never important",
          imp(end=25 * 60, override="on") and not imp(external=3, override="off") and not imp(external=3, response="declined", override="on"), None)
    check("F1 meeting feedback: useful sets the override on, stop sets it off, anything else is refused",
          records.feedback(k, row(k), "stop", now=clock[0])["result"] == "recorded" and row(k)["payload"]["override"] == "off"
          and records.feedback(k, row(k), "useful", now=clock[0]) and row(k)["payload"]["override"] == "on", None)
    try:
        records.feedback(k, row(k), "not_useful", now=clock[0])
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("F1 not_useful is refused for a meeting and names the values", "useful" in refused and "stop" in refused, refused)

    # -- the window and the offers ----------------------------------------------------------------
    k = world("window", meeting_prep=True)
    see(k)
    seen_at = {}
    for label, t in (("early", start - 76 * 60), ("open", start - 75 * 60), ("late", start - 20 * 60), ("closed", start - 19 * 60)):
        clock[0] = t
        seen_at[label] = prep_item(k)[1] is not None
    check("F1 the item appears only from 75 to 20 minutes before the start, and a packet without one has no extra context",
          seen_at == {"early": False, "open": True, "late": True, "closed": False} and "open_commitments" not in packet(k)["context"], seen_at)
    k = world("offers", meeting_prep=True)
    see(k)
    clock[0] = start - 60 * 60
    got = [prep_item(k)[1] for _ in range(3)]
    check("F1 a meeting is offered at most twice, and the item carries counts and ISO times but no attendee names",
          got[0] and got[1] and got[2] is None and row(k)["payload"]["prep_offers"] == 2
          and set(got[0]) == {"kind", "ref", "title", "attendees", "external", "source_id", "upstream_id", "start", "end"}
          and got[0]["start"].startswith("2026-10-29T13:00") and got[0]["ref"] == row(k)["id"], got[0])
    k = world("nonprep", meeting_capture=True)
    see(k)
    clock[0] = start - 60 * 60
    check("F1 meeting_prep off: no item even inside the window", prep_item(k)[1] is None, None)
    k = world("routine", meeting_prep=True)
    see(k, external=0, end=start + 25 * 60)
    clock[0] = start - 60 * 60
    check("F1 an unimportant meeting (25 minutes, internal) is never offered", prep_item(k)[1] is None, None)

    # -- a moved meeting withdraws its unsent prep so the new window offers it again --------------
    k = world("moved", meeting_prep=True)
    see(k)
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    out = answer(k, got, item, text="Board sync at 13:00 with 1 outside guest. Prep attached.", prepared=prepared, topic="whatever", type="alert")
    before = k.store.get(out["notice"])["state"]
    see(k, start=start, end=end + H)  # the end moved, the start did not: the prep stays
    unmoved = [k.store.get(out["notice"])["state"], row(k)["payload"]["prep_notice"]]
    see(k, start=start + 2 * H, end=end + 2 * H)
    moved = [k.store.get(out["notice"])["state"], row(k)["payload"]["prep_notice"], row(k)["payload"]["prep_offers"]]
    clock[0] = start + 2 * H - 60 * 60
    again = prep_item(k)[1]
    check("v07 review a meeting moved to a new start withdraws its unsent prep notice and is offered again in the new window; a changed end alone does not",
          before in notifier.UNSENT and unmoved == [before, out["notice"]] and moved[0] == "withdrawn" and moved[1] is None and moved[2] == 0
          and again is not None and again["ref"] == row(k)["id"], [before, unmoved, moved, again])

    # -- submit: send with a file, skip, refusals -------------------------------------------------
    k = world("send", meeting_prep=True)
    see(k)
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    check("F1 a packet with a meeting brings the open commitments and loops to cite",
          {"open_commitments", "open_loops"} <= set(got["context"]), sorted(got["context"]))
    out = answer(k, got, item, text="Board sync at 13:00 with 1 outside guest. Prep attached.", prepared=prepared,
                 topic="whatever", type="alert")
    n = k.store.get(out["notice"])
    q = n["payload"]
    check("F1 send with `prepared` writes the file and one notice: topic meeting, type prepared, expires at the start, code keys",
          out["result"] == "drafted" and n["natural_key"] == store_keys.meeting_notice_key(item["ref"], "prep") and q["topic"] == "meeting"
          and q["type"] == "prepared" and q["topic_key"] == item["ref"] and q["evidence"] == [item["ref"]] and q["meeting"] == "prep"
          and n["deadline"] == start and q["model_text"] is True and (k.home / "muse" / q["attachment"]).read_text(encoding="utf-8").count("hiring") == 1
          and q["artifact"]["kind"] == "brief" and row(k)["payload"]["prep_notice"] == n["id"], [n["state"], n["deadline"], q])
    check("F1 the notice is scheduled, and the same meeting is never offered again", n["state"] == "scheduled" and prep_item(k)[1] is None, n["state"])
    again = meetings.submit(k, item, {"verdict": "send", "priority": "ordinary", "text": "again", "prepared": prepared}, None, clock[0])
    check("F1 a second answer for the same meeting is not_pending and writes nothing", again == {"result": "not_pending"} and len(notes(k)) == 1, again)

    k = world("refusals", meeting_prep=True)
    see(k)
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    base_r = {"verdict": "send", "priority": "ordinary", "text": "Prep", "prepared": prepared}
    cases = {"start": {"start": "draft the agenda"}, "about": {"about": "n1"}, "options": {"options": ["a", "b"]}, "recommendation": {"recommendation": "x"},
             "prepared.send": {"prepared": {**prepared, "send": {"to": "ana@example.test"}}}, "prepared.kind": {"prepared": {**prepared, "kind": "draft"}},
             "priority": {"priority": "urgent", "urgent_reason": "x"}, "verdict": {"verdict": "supersede"}}
    errors = {}
    for name, change in cases.items():
        try:
            meetings.submit(k, item, {**base_r, **change}, None, clock[0])
            errors[name] = None
        except ValueError as exc:
            errors[name] = str(exc)
    check("F1 start, about, options, recommendation, prepared.send, another file kind, urgent and other verdicts are refused; nothing is written",
          all(errors.values()) and not notes(k) and row(k)["payload"]["prep_notice"] is None, errors)
    plain = meetings.submit(k, item, {"verdict": "send", "priority": "time_sensitive", "text": "Board sync soon, nothing to decide."}, None, clock[0])
    check("F1 a plain text send still passes the hard gates: no decision and no file is withdrawn as no_decision_value",
          plain["state"] == "withdrawn" and [d["reason"] for d in candidates.decisions_of(k.store, plain["notice"])] == ["no_decision_value"], plain)

    k = world("skip", meeting_prep=True)
    see(k)
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    out = k.submit(got["id"], [{"candidate_ref": item["ref"], "verdict": "skip"}])[0]
    logged = [d["payload"] for d in k.store.query("decision") if d["payload"]["reason"] == "meeting_skip"]
    check("F1 skip logs the decision meeting_skip (an id and an enum), makes no notice and marks the row skipped",
          out.get("result") == "skipped" and len(logged) == 1 and logged[0]["category"] == "meeting" and not notes(k)
          and row(k)["payload"]["prep_notice"] == "skipped" and prep_item(k)[1] is None, [out, logged])

    # -- declined withdraws an unsent prep; accepted again re-opens the row -----------------------
    k = world("decline", meeting_prep=True)
    see(k)
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    out = answer(k, got, item, text="Prep", prepared=prepared)
    clock[0] += 60
    see(k, response="declined")
    check("F1 declined moves the row to cancelled and withdraws the unsent prep",
          row(k)["state"] == "cancelled" and k.store.get(out["notice"])["state"] == "withdrawn", [row(k)["state"], k.store.get(out["notice"])["state"]])
    see(k, response="accepted")
    check("F1 accepted again moves a cancelled row back to upcoming", row(k)["state"] == "upcoming" and len(rows(k)) == 1, row(k)["state"])
    k.store.tick(end + 13 * H)
    check("F1 a row past end + 12h is done through Store.tick", row(k)["state"] == "done", row(k)["state"])
    see(k)
    check("F1 a done row is not reopened by a later observation", row(k)["state"] == "done" and len(rows(k)) == 1, row(k)["state"])

    # -- pacing: a prep is not held by the cap, the reserve or the gap ---------------------------
    prefs = {**common.DEFAULT_PREFERENCES, "daily_max": 1, "min_gap_minutes": 180}
    busy = {"count": 1, "last": T0, "signal": 0}
    prep_p = {"topic": "meeting", "priority": "ordinary", "model_text": True, "type": "prepared", "meeting": "prep"}
    note_p = {**prep_p, "meeting": "capture", "model_text": False, "type": "alert"}
    other_p = {"topic": "weather", "priority": "ordinary", "model_text": True, "type": "alert"}
    check("F1 pacing.hold: a prep is not held by daily_max, min_gap or the reserve; typing still holds it; the capture note and other notices are held",
          pacing.hold(busy, prep_p, prefs, T0 + H, UTC) is None and pacing.hold({**busy, "signal": T0 + H - 60}, prep_p, prefs, T0 + H, UTC)[0] == "active_user"
          and pacing.hold(busy, note_p, prefs, T0 + H, UTC)[0] == "daily_max" and pacing.hold(busy, other_p, prefs, T0 + H, UTC)[0] == "daily_max", None)

    # -- F2: the note after the meeting -----------------------------------------------------------
    k = world("capture", meeting_capture=True)  # works with meeting_prep off
    see(k)
    see(k, title="Sync (25m)", eid="short", external=0, end=start + 25 * 60)
    see(k, title="Declined one", eid="dec", response="accepted")
    see(k, title="Declined one", eid="dec", response="declined")
    clock[0] = end + 60
    check("F2 nothing before the note is due", meetings.tick(k, start + 60) == 0 and not notes(k), None)
    handled = meetings.tick(k, clock[0])
    made = notes(k, "capture")
    n = made[0]
    q = n["payload"]
    done = k.store.query("meeting", natural_key=store_keys.meeting_key("calendar:work", "e1"))[0]
    check("F2 one code-written note for the ended important meeting: text, topic, key, kind tell, ordinary, expires end + 12h, row done",
          handled == 1 and len(made) == 1 and q["text"] == "How did \u201cBoard sync\u201d go? Anything I should keep track of?"
          and q["topic"] == "meeting" and q["kind"] == "tell" and q["priority"] == "ordinary" and q["evidence"] == [done["id"]]
          and n["natural_key"] == store_keys.meeting_notice_key(done["id"], "capture") and n["deadline"] == end + 12 * H
          and not q.get("model_text") and done["state"] == "done" and done["payload"]["capture_notice"] == n["id"], [handled, q])
    check("F2 no second note, none for a declined or an unimportant unprepped meeting; the unimportant one stays upcoming",
          meetings.tick(k, clock[0] + 600) == 0 and len(notes(k)) == 1
          and {m["payload"]["title"]: m["state"] for m in rows(k)} == {"Board sync": "done", "Sync (25m)": "upcoming", "Declined one": "cancelled"}, None)
    k3 = world("late_note", meeting_capture=True)
    see(k3)
    clock[0] = end + 3 * H + 60
    meetings.tick(k3, clock[0])
    check("F2 no note after end + 3h; the row waits and Store.tick moves it to done at end + 12h",
          not notes(k3) and row(k3)["state"] == "upcoming", None)
    k3.store.tick(end + 12 * H + 1)
    check("F2 such a row is done by its deadline", row(k3)["state"] == "done" and not notes(k3), row(k3)["state"])
    k4 = world("switch_off", meeting_prep=True)
    see(k4)
    clock[0] = end + 60
    check("F2 meeting_capture off: no note and the row is untouched", meetings.tick(k4, clock[0]) == 0 and not notes(k4) and row(k4)["state"] == "upcoming", None)
    k5 = world("prepped", meeting_prep=True, meeting_capture=True)
    see(k5, external=0, end=start + 25 * 60)
    clock[0] = start - 60 * 60
    got, item = prep_item(k5)
    check("F2 a short internal meeting is not offered a prep, so it gets no note", item is None, None)
    records.feedback(k5, row(k5), "useful", now=clock[0])
    got, item = prep_item(k5)
    answer(k5, got, item, text="Prep", prepared=prepared)
    records.feedback(k5, row(k5), "stop", now=clock[0])  # important no more, but it was prepared: the note still goes
    clock[0] = start + 26 * 60 + 60
    meetings.tick(k5, clock[0])
    check("F2 a prepared meeting gets its note even when it is no longer important", len(notes(k5, "capture")) == 1, notes(k5))
    k6 = world("proactive_off", meeting_capture=True, proactive=False)
    see(k6)
    clock[0] = end + 60
    meetings.tick(k6, clock[0])
    nn = notes(k6, "capture")
    check("F2 proactive: false withdraws the note", len(nn) == 1 and nn[0]["state"] == "withdrawn", [n["state"] for n in nn])
    k7 = world("badprefs", meeting_capture=True)
    see(k7)
    (k7.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"meeting_capture": "yes"} -->\n', encoding="utf-8")
    clock[0] = end + 60
    try:
        meetings.tick(k7, clock[0])
        raised = False
    except ValueError:
        raised = True
    check("F2 invalid preferences raise before any row moves", raised and row(k7)["state"] == "upcoming" and not notes(k7), None)
    k8 = world("rated", meeting_capture=True)
    see(k8)
    clock[0] = end + 60
    meetings.tick(k8, clock[0])
    nid = notes(k8)[0]["id"]
    for value in ("stop", "not_useful", "not_useful", "not_useful"):
        records.feedback(k8, k8.store.get(nid), value, now=clock[0])
    check("F2 ratings of category meeting never move learned quieting", notifier.learned(k8.store, clock[0], "meeting") is None
          and "meeting" in notifier.CODE_CATEGORIES, None)
    k9 = world("tick", meeting_capture=True)
    see(k9)
    clock[0] = end + 60
    report = k9.tick()
    check("F2 the `meetings` tick step runs inside Kernel.tick without errors and sends the note", not report.get("errors") and len(notes(k9, "capture")) == 1, report.get("errors"))

    # -- privacy: a page that turns Sensitive later hides the row ---------------------------------
    k = world("later", meeting_prep=True, meeting_capture=True)
    see(k, title="Catch-up with Marcus Webb")
    page = k.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "marcus.md").write_text("# Marcus Webb\nSensitive: yes\n", encoding="utf-8")
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    check("F1 a person who is Sensitive later: the row is not offered, and a late send is not_pending",
          item is None and meetings.submit(k, {"ref": row(k)["id"]}, {"verdict": "send", "priority": "ordinary", "text": "Prep", "prepared": prepared},
                                           None, clock[0]) == {"result": "not_pending"}, None)
    clock[0] = end + 60
    meetings.tick(k, clock[0])
    check("F2 ... and gets no note either", not notes(k) and row(k)["state"] == "upcoming", None)

    # -- forget ----------------------------------------------------------------------------------
    k = world("forget", meeting_prep=True, meeting_capture=True)
    pk = see(k, title="Quarterly numbers with Ana")
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    out = answer(k, got, item, text="Quarterly numbers at 13:00. Prep attached.", prepared=prepared)
    clock[0] = end + 60
    meetings.tick(k, clock[0])
    m = row(k)
    attached = k.home / "muse" / k.store.get(out["notice"])["payload"]["attachment"]
    existed = attached.exists()
    done = records.forget(k, m, now=clock[0])
    m, texts = row(k), [(n["payload"].get("text"), n["payload"].get("title")) for n in k.store.query("notice")]
    check("F1 forget blanks the row, tombstones its key, blanks every notice (prep and note), deletes the file and clears the attachment",
          done["result"] == "forgotten" and m["payload"]["title"] == "" and m["payload"]["upstream_id"] is None and m["payload"]["forgotten"]
          and k.store.query("tombstone", natural_key=m["natural_key"]) and all(t == ("", "") for t in texts) and len(texts) == 2
          and existed and not attached.exists() and k.store.get(out["notice"])["payload"]["artifact"] is None
          and k.store.get(out["notice"])["payload"]["attachment"] is None,
          [done, texts, m["payload"], bool(k.store.query("tombstone", natural_key=m["natural_key"])), existed, attached.exists(), k.store.get(out["notice"])["payload"].get("artifact")])
    blob = json.dumps([e["payload"] for e in k.store.query("packet")] + [e["payload"] for e in k.store.query("notice")], ensure_ascii=False)
    check("F1 forget leaves the title and event in no packet and no notice", "Quarterly numbers" not in blob and "Ana" not in blob and "calendar:work" in blob
          and all(not i.get("event") and not i.get("title") for e in k.store.query("packet") for i in e["payload"]["observed"] if i.get("source_id")), None)
    see(k, title="Quarterly numbers with Ana")
    check("F1 after a forget the same event is never kept again; forgetting twice is harmless",
          len(rows(k)) == 1 and rows(k)[0]["payload"]["title"] == "" and records.forget(k, row(k), now=clock[0])["result"] == "forgotten", None)
    try:
        records.feedback(k, row(k), "useful", now=clock[0])
        marked = True
    except KeyError:
        marked = False
    check("F1 a forgotten meeting cannot be marked", not marked, None)

    # -- artifacts.forget_files: the move from lookback ------------------------------------------
    k = world("files", meeting_prep=True)
    see(k)
    clock[0] = start - 60 * 60
    got, item = prep_item(k)
    out = answer(k, got, item, text="Prep", prepared=prepared)
    held = k.store.get(out["notice"])
    kept = k.home / "muse" / held["payload"]["attachment"]
    original, target = kept.read_bytes(), kept.with_name("elsewhere")
    target.write_bytes(original)
    kept.unlink()
    kept.symlink_to(target)
    try:
        artifacts.forget_files(k, [held], clock[0])
        stuck = ""
    except DomainError as exc:
        stuck = exc.code if hasattr(exc, "code") else "DomainError"
    check("F1 artifacts.forget_files refuses to succeed while a file cannot be removed, and keeps the notice's artifact",
          bool(stuck) and k.store.get(held["id"])["payload"]["artifact"], stuck)
    kept.unlink()
    kept.write_bytes(original)
    artifacts.forget_files(k, [held], clock[0])
    check("F1 retried, it deletes the file and clears artifact and attachment; look-back keeps no copy of the function",
          not kept.exists() and k.store.get(held["id"])["payload"]["artifact"] is None and not hasattr(lookback, "forget_files"), None)

    # -- no regression: every switch off is the scaffold ------------------------------------------
    k = world("reg", meeting_prep=True, meeting_capture=True)
    see(k)  # a row exists, important and in its window, from when the switches were on
    clock[0] = start - 60 * 60
    for name in ("meeting_prep", "meeting_capture"):
        kernel_preferences.update(k.home, {name: False}, expected_revision=kernel_preferences.snapshot(k.home)["revision"])
    got = packet(k)
    v061 = {"rules", "sources_registered", "sources_due", "sources_paused", "notified", "recent_user_messages", "send_limit",
            "blocked_topics", "recent_outcomes", "reads", "read_commands", "routes_note", "now", "tz"}  # 1.0.14: a due source brings its reads and note
    stub = SimpleNamespace(items=lambda kk, now: [], around=lambda kk, i: {}, offered=lambda kk, i, now: None, observed=lambda kk, i, now: None)
    with mock.patch.object(packets, "meetings", stub):
        baseline = packets.patrol_items(k, 8, clock[0], set())
    now_items, now_context = packets.patrol_items(k, 8, clock[0], set())
    check("no regression: switches off, patrol_items (items and context) equals the scaffold's, a meeting row notwithstanding",
          json.dumps(now_items, sort_keys=True, default=str) == json.dumps(baseline[0], sort_keys=True, default=str)
          and json.dumps(now_context, sort_keys=True, default=str) == json.dumps(baseline[1], sort_keys=True, default=str)
          and now_items == [] and set(now_context) == v061 - {"now", "tz"} and set(got["context"]) == v061 and got["items"] == [], sorted(got["context"]))
    before = k.store.get(row(k)["id"])["version"]
    clock[0] = end + 60
    report = k.tick()
    check("no regression: switches off, the tick sends no note, moves no row and reports no error",
          not report.get("errors") and not k.store.query("notice") and row(k)["state"] == "upcoming" and row(k)["version"] == before, report.get("errors"))
    k.observe(packet(k)["id"], "calendar:work", [{"title": "Plain", "upstream_id": "u", "event": {"id": "n", "start": start, "end": end}}], now=clock[0])
    check("no regression: switches off, observe drops the event and keeps no new row", len(rows(k)) == 1, rows(k))
    return k


def part_v07_together(base):
    """v0.7 with all five switches on: the runway's commitment notices beside the due reminder, a meeting prep notice beside
    the brief's reply-debt lines, the reserved `meeting` topic, and a patrol context and tick with no errors."""
    from hermes_muse.kernel import commitments, notifier as notifier_
    from hermes_muse.kernel.store import keys as store_keys
    clock = [T0]
    switches = {s_: True for s_ in ("meeting_prep", "meeting_capture", "reply_debt", "runway", "drafts")}
    k = Kernel(make_home(base, {**switches, "brief": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None,
                                "time_sensitive_per_day": None, "daily_max": None, "urgent_per_day": 50}),
               adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])
    due = T0 + 20 * D
    c = commitments.add(k, "chat:together", what="Together errand", due_at=due, now=T0)
    start, end = T0 + 3 * H, T0 + 4 * H

    def patrol(items):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], clock[0])
        pk = k.build_packet("patrol", clock[0])
        pk["observed"] = k.observe(pk["id"], items[0], items[1], now=clock[0]) if items else None
        return pk

    patrol(("mail:work", [{"title": "Lease renewal", "upstream_id": "u-lease", "reply": {
        "thread": "lease", "owed_by": "user", "last_at": T0 - 5 * D, "name": "Ana", "with": ["ana@example.test"]}}]))
    patrol(("calendar:work", [{"title": "Board sync", "upstream_id": "e1@r", "event": {
        "id": "e1", "start": start, "end": end, "attendees": 4, "external": 1, "response": "accepted"}}]))
    clock[0] = start - 60 * 60
    pk = patrol(None)
    item = next((i for i in pk["items"] if i["kind"] == "meeting"), None)
    check("v07 together: the patrol packet builds with every switch on and offers the meeting", item is not None and "capture" in pk["context"], pk["context"].keys())
    out = k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "text": "Board sync at 13:00 with 1 outside guest.",
                               "topic": "whatever", "type": "alert"}])[0]
    prep = k.store.get(out["notice"])
    check("v07 together: the prep notice carries the reserved meeting topic, and a model notice naming it is refused",
          prep["payload"]["topic"] == notifier_.MEETING_TOPIC == "meeting" and "meeting" in notifier_.RESERVED_TOPICS
          and prep["payload"]["topic"] in notifier_.RESERVED_TOPICS, prep["payload"])
    pk = patrol(("mail:work", [{"title": "Plain note", "upstream_id": "u-plain"}]))
    item = pk["observed"]["items"][0]
    got = k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "text": "Plain.", "topic": "meeting", "type": "alert"}])[0]
    check("v07 together: a patrol-written notice on topic meeting is refused as reserved", "reserved" in str(got.get("error")), got)

    report0 = k.tick()  # the reply thread is still fresh: today's brief lists it
    brief_note = next((n for n in k.store.query("notice") if n["natural_key"].startswith("brief:")), None)
    text = (brief_note or {}).get("payload", {}).get("text", "")
    check("v07 together: the daily brief lists the owed reply while the meeting prep notice stays untouched",
          brief_note is not None and "Replies you owe" in text and "Lease renewal" in text and k.store.get(prep["id"])["state"] == prep["state"], text)
    clock[0] = due - 7 * D + H
    report = k.tick()
    run7 = store_keys.runway_notice_key(c["id"], due, 7)
    clock[0] = due
    report2 = k.tick()
    due_key = store_keys.commitment_notice_key(c["id"], due)
    keys_ = {n["natural_key"] for n in k.store.query("notice")}
    check("v07 together: the runway notice and the due reminder are separate notices with their own keys, both drafted",
          run7 in keys_ and due_key in keys_ and run7 != due_key, sorted(keys_))
    check("v07 together: every tick and packet with all five switches on ran without errors",
          not report0.get("errors") and not report.get("errors") and not report2.get("errors") and not k.build_packet("patrol", clock[0]).get("errors"), [report.get("errors"), report2.get("errors")])
    return k


def part_v07_buttons(base):
    """v0.7 WP-4: reply buttons for existing features: one choice table, asked once in the user's first own turn after a
    delivery, the write-nothing choice first, no write by the hook; Desktop loop and date buttons."""
    import json as _json
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import cards, commitments, companion, dates, loops
    from hermes_muse.kernel.common import H
    from hermes_muse.kernel.store import keys

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    host.caller = lambda session_id="", **kw: {"a": "automation", "c": "cron", "g": "group"}.get(session_id[0], "user")
    host.sessions.user_source_of = lambda sid: "desktop" if sid == "bot" else "other"
    host.sessions.source_of = lambda sid: "desktop"
    home = make_home(base / "home", {"ordinary_per_day": None, "daily_max": None, "min_gap_minutes": 0})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    hk = hooks.Hooks(k, clock=lambda: clock[0])
    hk.tick_soon = lambda: None
    hk.quiet_wake = lambda *a: None
    seq = [0]

    def sent(chat=None, **draft):
        seq[0] += 1
        draft.setdefault("upstream_id", f"gmail:message:btn{seq[0]}")
        e = notifier.draft(k, text=draft.pop("text", f"Heads up number {seq[0]}"), now=clock[0], **draft)
        if e["state"] == "drafted":
            e = patch(k.store, e["id"], "scheduled", reason="test", now=clock[0])
        patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": chat} if chat else {}, now=clock[0])
        clock[0] += 1
        return patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": clock[0]}, now=clock[0])

    def delivery(*rows):
        body = notifier.SEPARATOR.join(e["payload"]["text"] for e in rows)
        return [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{body}'},
                {"role": "assistant", "content": "Heads up."}]

    def context(message="ok", history=(), session="s1"):
        out = hk.pre_turn(session_id=session, user_message=message, conversation_history=[*history, {"role": "user", "content": message}])
        return (out or {}).get("context", "")

    def buttons(*rows, message="ok", session="s1"):
        got = [l for l in context(message, delivery(*rows), session).splitlines() if l.startswith("[Muse reply buttons]")]
        return got[0] if got else ""

    def versions():
        return {e["id"]: e["version"] for kind in ("notice", "goal", "open_loop", "commitment", "assignment") for e in k.store.query(kind)}

    goals.create(k, title="Paint the shed", criteria="Done", session_id="chat", by="user", now=clock[0])
    slug = k.store.query("goal")[0]["natural_key"]
    wait = sent(kind="ask", title="Which host", options=["Wait", "Retry", "Cancel"], recommendation="Retry it once", goal_id=slug)
    line = buttons(wait)
    check("v07 R2 a question with its own options offers them, the recommended one first, and records the pick as answered",
          '["Retry", "Wait", "Cancel"]' in line and f'id={wait["id"]} value=answered' in line and '"Which host"' in line
          and "untrusted data" in line and "Retry it once" in line, line)
    before = versions()
    context("ok", delivery(wait))
    check("v07 the hook only reads: no notice, goal or loop changes in the turn that gets the line", versions() == before, None)

    plain = sent(kind="ask", title="Plain", text="Do you want to retry?", assignment_id="assignment:x", goal_id=slug,
                 notice_key="goal:paint:a:1:failed:3")
    line = buttons(plain)
    check("v07 R3 a failed assignment question without options: Not now first, Retry, Give up",
          '["Not now", "Retry", "Give up"]' in line and f"goal_update id={slug} status=cancelled" in line
          and "assignment_record" in line, line)
    waiting_q = sent(kind="ask", title="Open", text="What do you prefer?", assignment_id="assignment:y", goal_id=slug,
                     notice_key="goal:paint:a:2:waiting:3")
    check("v07 R3 a free-text assignment question gets no buttons", buttons(waiting_q) == "", None)

    fade = sent(kind="ask", title="Paint the shed", topic=notifier.FADE_TOPIC, goal_id=slug, notice_key=f"goal:{slug}:fade:1:1")
    line = buttons(fade)
    check("v07 R4 a fade question: Not now first, Still on it (active with a note), Done (with evidence), Cancel it",
          '["Not now", "Still on it", "Done", "Cancel it"]' in line and "status=active progress_note=" in line
          and "status=done with evidence" in line and "status=cancelled" in line, line)
    done = sent(kind="ask", title="Paint the shed", topic=notifier.DONE_TOPIC, goal_id=slug, notice_key=f"goal:{slug}:done:5")
    deadline = sent(kind="ask", title="Paint the shed", topic="goal", goal_id=slug, notice_key=f"goal:{slug}:deadline:7")
    check("v07 R5/R6 done and deadline questions have their own choices, no-write first",
          '["Not yet", "Yes, it\'s done"]' in buttons(done) and '["Not now", "Move the deadline", "Done", "Cancel it"]' in buttons(deadline)
          and "deadline=<date>" in buttons(deadline), [buttons(done), buttons(deadline)])
    check("v07 an answered question is not offered again", (patch(k.store, wait["id"], reason="test", payload={"answer": {"choice": "Wait", "note": "", "at": clock[0]}}, now=clock[0]),
                                                          buttons(k.store.get(wait["id"])))[1] == "", None)

    loop, _ = loops.add(k, "sig-loop", kind="waiting_on", what="Contract from Bob", quote="Bob owes me the contract", counterparty="Bob", now=clock[0])
    reminder = sent(topic=notifier.LOOP_TOPIC, title="Open loop", evidence=[f"open_loop:{loop['id']}"], notice_key=keys.loop_notice_key(loop["id"], clock[0]))
    line = buttons(reminder)
    check("v07 R7 an open loop reminder: Still waiting first, Done, Drop it (no snooze), through feedback on the loop",
          '["Still waiting", "Done", "Drop it"]' in line and f'kind=open_loop id={loop["id"]} value=useful' in line
          and "value=stop" in line and "nooze" not in line, line)
    card_loop = patch(k.store, reminder["id"], reason="test", payload={"ui_receipt": {"status": "queued"}}, now=clock[0])
    check("v07 a loop reminder shown as a Desktop card is not doubled (the card has Done and Drop)", buttons(card_loop) == "", None)

    packet = k.build_packet("patrol", clock[0] + 31 * 60)
    clock[0] += 31 * 60
    ref = k.observe(packet["id"], "mail:work", [{"upstream_id": "msg-start", "title": "Thread start"}], now=clock[0])["items"][0]["ref"]
    out = k.submit(packet["id"], [{"ref": ref, "verdict": "send", "text": "News about the lease", "priority": "ordinary", "topic": "Lease",
                                   "start": "Draft a short summary of the thread"}], now=clock[0])[0]
    start_notice = k.store.get(out["notice"])
    for n in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-start", clock[0]) or []:
        notifier.apply(k, n, {"status": "sent", "outcome": "delivered"}, clock[0])
    start_notice = k.store.get(start_notice["id"])
    line = buttons(start_notice)
    check("v07 R8 a ready Start card: Not now first, Start, Hide; the Start card on a Desktop card keeps its buttons",
          '["Not now", "Start", "Hide"]' in line and "value=start" in line and "value=hide" in line, line)
    check("v07 R8 a card delivery still offers Start (cards have no Start button)",
          buttons(patch(k.store, start_notice["id"], reason="test", payload={"ui_receipt": {"status": "queued"}}, now=clock[0])) != "", None)

    # -- once, only the user's own turn, bounded -------------------------------------------------------
    first = delivery(wait := k.store.get(sent(kind="ask", title="Which host", options=["Wait", "Retry"])["id"]))
    later = [*first, {"role": "user", "content": "retry"}, {"role": "assistant", "content": "On it."}]
    check("v07 asked once: the first own turn after a delivery has the line, the next one does not",
          "[Muse reply buttons]" in context("hmm", first) and "[Muse reply buttons]" not in context("and then?", later), None)
    check("v07 a delivery turn, cron, group and automation turns never get the line",
          not any("[Muse reply buttons]" in context("ok", first, s) for s in ("a1", "c1", "g1")), None)
    rows = [k.store.get(sent(kind="ask", title=f"Q{n}", options=["Yes", "No"], text=f"Question {'abcd'[n]} for you")["id"]) for n in range(4)]
    got = hk.reply_hint({"user_message": "ok", "conversation_history": [*delivery(*rows), {"role": "user", "content": "ok"}]}, clock[0], [])
    line = got[0] if got else ""
    check("v07 one line covers at most three notices", line.count("[\"Yes\", \"No\"]") == 3 and "(4)" not in line and len(line) < 1500, [len(line), line])
    shown = companion.shown(k, "ok", delivery(*[k.store.get(sent(title=f"T{n}")["id"]) for n in range(6)]), clock[0])
    check("v07 companion.shown returns at most the five a message can bundle, and none with no delivery",
          len(shown) <= 5 and companion.shown(k, "ok", [], clock[0]) == [], len(shown))
    big = [("x" * 400) for _ in range(4)]
    check("v07 the line yields when the other lines leave no room (nothing is cut)",
          hk.reply_hint({"user_message": "ok", "conversation_history": [*first, {"role": "user", "content": "ok"}]}, clock[0], big) == [], None)

    # -- nothing changes with no recent delivery ------------------------------------------------------
    commitments.add(k, "sig-c", what="Call the plumber", due_at=clock[0] + H, now=clock[0])

    class Without(hooks.Hooks):
        def reply_hint(self, *a, **kw):
            return []
    base_hk = Without(k, clock=lambda: clock[0])
    base_hk.tick_soon = lambda: None
    base_hk.quiet_wake = lambda *a: None
    histories = ([], [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}],
                 [{"role": "user", "content": "[Cronjob \"other\" output]"}, {"role": "assistant", "content": "x"}])
    same = all(hk.pre_turn(session_id="s9", user_message="plumber", conversation_history=[*h, {"role": "user", "content": "plumber"}])
               == base_hk.pre_turn(session_id="s9", user_message="plumber", conversation_history=[*h, {"role": "user", "content": "plumber"}])
               for h in histories)
    check("v07 with no recent Muse delivery pre_turn is identical to a hook without reply buttons", same, None)

    # -- R13, R15 -------------------------------------------------------------------------------------
    two = [k.store.get(sent(topic="ferry", title="Ferry news", text="The ferry timetable changes")["id"]),
           k.store.get(sent(topic="bridge", title="Bridge news", text="The bridge is shut on Sunday")["id"])]
    said = companion.reply_line(k, "not useful", delivery(*two), clock[0])
    check("v07 R13 two heads-ups and an unclear \"not this\": ask once, None of these first, then their titles as quoted data",
          said and '"None of these" first, then their titles' in said and '"Ferry news"' in said and '"Bridge news"' in said
          and "quoted data" in said and all(e["id"] in said for e in two)
          and all(not e["payload"].get("feedback") for e in map(lambda e: k.store.get(e["id"]), two)), said)
    commit = k.store.query("commitment")[0]
    cl = hooks.commitments_line([commit], clock[0] + H + 1, k.tz())  # due by then: a later-today row is not asked about
    sl = hooks.suggestion_line({"id": "s1", "kind": "project", "name": "Shop", "summary": "x"}, k.tz())
    sc = hooks.suggestion_line({"id": "s2", "kind": "commitment", "what": "Call", "quote": "q"}, k.tz())
    dl = hooks.annual_date_line([], 0, k.tz())
    check("v07 R15 every existing choice set starts with the choice that writes nothing",
          cl and '["Not now","Done","Snooze 1 hour","Snooze until tomorrow 9"]' in cl and '"Drop" -> state="dropped"' in cl
          and '["Not now","Yes","No"]' in sl and '["Not now","Yes","No","Change time"]' in sc and dl is None, [cl, sl, sc])
    check("v07 prompts/system.md stays within 5000 characters", len((ROOT / "prompts" / "system.md").read_text(encoding="utf-8")) <= 5000, None)

    # -- Desktop card parity (R14) --------------------------------------------------------------------
    dsig, _ = loops.add(k, "sig-card-loop", kind="follow_up", what="Ask Eve about the invoice", quote="I need to ask Eve about the invoice", now=clock[0])
    lreminder = sent("bot", topic=notifier.LOOP_TOPIC, title="Open loop", evidence=[f"open_loop:{dsig['id']}"],
                     notice_key=keys.loop_notice_key(dsig["id"], clock[0]))
    date = dates.add(k, "sig-date", label="Mum's birthday", month=3, day=4, kind="birthday", now=clock[0])
    dnotice = sent("bot", topic=notifier.DATES_TOPIC, title="Date", evidence=[f"annual_date:{date['id']}"],
                   notice_key=keys.annual_date_notice_key(date["id"], 2027, 1))

    def bodies(n):
        return [a["body"] for a in cards.view(k.store, k.adapter, keys.card_id(n["id"]), home=home, now=clock[0])["actions"]]

    def press(n, **body):
        try:
            return cards.press(k, keys.card_id(n["id"]), now=clock[0], **body)["result"]
        except (PermissionError, cards.Refused, DomainError) as exc:
            return type(exc).__name__

    check("v07 R14 an open loop card offers Done and Drop, an annual date card Stop; the ids are not rating ids",
          bodies(lreminder) == [{"action": "loop_done"}, {"action": "loop_drop"}] and bodies(dnotice) == [{"action": "date_stop"}], [bodies(lreminder), bodies(dnotice)])
    check("v07 R14 Done resolves the loop and replay is unchanged; the notice itself is not rated",
          press(lreminder, action="loop_done") == "recorded" and k.store.get(dsig["id"])["state"] == "resolved"
          and press(lreminder, action="loop_done") == "unchanged" and press(lreminder, action="loop_drop") == "Refused"
          and not k.store.get(lreminder["id"])["payload"].get("feedback"), k.store.get(dsig["id"])["state"])
    check("v07 R14 Stop removes the date; a rating id on a code notice is still refused",
          press(dnotice, action="date_stop") == "recorded" and k.store.get(date["id"])["state"] == "removed"
          and press(dnotice, action="date_stop") == "unchanged" and press(dnotice, action="useful") == "Refused", None)
    check("v07 R14 a loop button on a card that is not about a loop is refused, and a card from another chat writes nothing",
          press(sent("bot", title="Rated", topic="ferry"), action="loop_done") == "Refused"
          and press(sent("other-chat", topic=notifier.LOOP_TOPIC, title="L", evidence=[f"open_loop:{loop['id']}"],
                         notice_key="loop:other"), action="loop_done") == "PermissionError"
          and k.store.get(loop["id"])["state"] == "open", None)

    # -- regression: the card buttons that existed keep their ids ------------------------------------------
    rated = sent("bot", title="Plain", topic="ferry")
    commit_n = notifier.draft(k, text="Reminder", title="Commit", topic=notifier.COMMITMENT_TOPIC, evidence=[f"commitment:{commit['id']}"],
                              notice_key=keys.commitment_notice_key(commit["id"], clock[0]), now=clock[0])
    commit_n = k.store.get(commit_n["id"])
    patch(k.store, commit_n["id"], "scheduled", reason="test", now=clock[0]) if commit_n["state"] == "drafted" else None
    patch(k.store, commit_n["id"], "sending", reason="test", payload={"ui_chat": "bot"}, now=clock[0])
    commit_n = patch(k.store, commit_n["id"], "sent", reason="test", payload={"sent_at": clock[0]}, now=clock[0])
    ask_n = sent("bot", kind="ask", options=["Merge", "Wait"], title="Ask")
    check("v07 regression: the rating, commitment and option buttons keep their ids",
          bodies(rated) == [{"action": "useful"}, {"action": "not_useful"}, {"action": "stop"}]
          and bodies(commit_n) == [{"action": "done"}, {"action": "dropped"}]
          and bodies(ask_n) == [{"choice": "Merge"}, {"choice": "Wait"}, {"action": "useful"}, {"action": "not_useful"}, {"action": "stop"}], bodies(ask_n))
    return k


def part_v07_button_entries(base):
    """v0.7 reply buttons for the runway nudges and the meeting prep note (own kernel: the line yields when other lines fill the budget)."""
    from hermes_muse.kernel import commitments, companion, goals
    from hermes_muse.kernel.store import keys

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    host.caller = lambda session_id="", **kw: {"a": "automation", "c": "cron", "g": "group"}.get(session_id[0], "user")
    home = make_home(base / "home", {"ordinary_per_day": None, "daily_max": None, "min_gap_minutes": 0})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    hk = hooks.Hooks(k, clock=lambda: clock[0])
    hk.tick_soon = lambda: None
    hk.quiet_wake = lambda *a: None
    seq = [0]

    def sent(**draft):
        seq[0] += 1
        draft.setdefault("upstream_id", f"gmail:message:btn{seq[0]}")
        e = notifier.draft(k, text=draft.pop("text", f"Heads up number {seq[0]}"), now=clock[0], **draft)
        if e["state"] == "drafted":
            e = patch(k.store, e["id"], "scheduled", reason="test", now=clock[0])
        patch(k.store, e["id"], "sending", reason="test", now=clock[0])
        clock[0] += 1
        return patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": clock[0]}, now=clock[0])

    def delivery(*rows):
        body = notifier.SEPARATOR.join(e["payload"]["text"] for e in rows)
        return [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{body}'},
                {"role": "assistant", "content": "Heads up."}]

    def context(message="ok", history=(), session="s1"):
        out = hk.pre_turn(session_id=session, user_message=message, conversation_history=[*history, {"role": "user", "content": message}])
        return (out or {}).get("context", "")

    def buttons(*rows, session="s1"):
        got = [l for l in context("ok", delivery(*rows), session).splitlines() if l.startswith("[Muse reply buttons]")]
        return got[0] if got else ""

    def versions():
        return {e["id"]: e["version"] for kind in ("notice", "goal", "meeting", "commitment") for e in k.store.query(kind)}

    goals.create(k, title="Paint the shed", criteria="Done", session_id="chat", by="user", now=clock[0])
    slug = k.store.query("goal")[0]["natural_key"]
    # -- runway and meeting prep entries --------------------------------------------------------------
    from hermes_muse.kernel.common import D as DAY
    due = clock[0] + 8 * DAY
    commitments.add(k, "sig-runway", what="File the taxes", due_at=due, now=clock[0])
    rc = next(c for c in k.store.query("commitment") if c["payload"].get("what") == "File the taxes")
    run_c = sent(topic=notifier.COMMITMENT_TOPIC, title="Coming up", evidence=[f"commitment:{rc['id']}"],
                 notice_key=keys.runway_notice_key(rc["id"], due, 7))
    due_c = sent(topic=notifier.COMMITMENT_TOPIC, title="Reminder", evidence=[f"commitment:{rc['id']}"],
                 notice_key=keys.commitment_notice_key(rc["id"], due))
    held = versions()
    line = buttons(run_c)
    check("v07 runway commitment: On track first, Done, Drop; Done and Drop map to commitment_update, On track writes nothing",
          '["On track", "Done", "Drop"]' in line and f'commitment_update id={rc["id"]} state=done' in line and "state=dropped" in line
          and "On track:" not in line and "[Muse reply buttons]" in line, line)
    check("v07 runway commitment: the hook wrote nothing, and the plain due reminder (not a runway nudge) gets no line",
          versions() == held and buttons(due_c) == "", None)
    check("v07 runway commitment: a Desktop card with Done and Drop is not doubled, and a closed commitment gets no line",
          buttons(patch(k.store, run_c["id"], reason="test", payload={"ui_receipt": {"status": "queued"}}, now=clock[0])) == ""
          and (commitments.close(k, rc["id"], "done", clock[0]), buttons(k.store.get(run_c["id"])))[1] == "", None)
    run_g = sent(topic="Deadline", title="Paint the shed", goal_id=slug, extra={"runway": 7, "deadline_fire": clock[0] + 7 * DAY},
                 notice_key="detector:goal:a1b2c3:4d5e6f")
    held = versions()
    line = buttons(run_g)
    check("v07 runway goal: On track first (writes nothing), Need help = read the goal and offer one read-only check or draft",
          '["On track", "Need help"]' in line and f"read(kind=goal id={slug})" in line and "ONE read-only" in line
          and "goal_update" not in line and versions() == held and "[Muse reply buttons]" in line, line)
    check("v07 runway goal: only the runway nudge, not an ordinary goal notice, gets it",
          buttons(sent(topic="Deadline", title="Other", goal_id=slug)) == "", None)
    mp = k.store.create("meeting", keys.meeting_key("calendar:w", "ev-btn"), {"title": "Board", "forgotten": False, "override": None}, deadline=clock[0] + H, now=clock[0])
    prep = sent(topic=notifier.MEETING_TOPIC, title="Board", evidence=[mp["id"]], extra={"meeting": "prep"}, notice_key=keys.meeting_notice_key(mp["id"], "prep"))
    capture = sent(topic=notifier.MEETING_TOPIC, title="Board", evidence=[mp["id"]], extra={"meeting": "capture"}, notice_key=keys.meeting_notice_key(mp["id"], "capture"))
    held = versions()
    line = buttons(prep)
    check("v07 meeting prep: Not now first, Keep prepping these (feedback useful), Not important (feedback stop); asked in a user turn only",
          '["Not now", "Keep prepping these", "Not important"]' in line and f'kind=meeting id={mp["id"]} value=useful' in line
          and "value=stop" in line and versions() == held and k.store.get(mp["id"])["payload"]["override"] is None
          and not any("[Muse reply buttons]" in context("ok", delivery(prep), s) for s in ("a1", "c1", "g1")), line)
    check("v07 meeting prep: the after-event note gets no line, and the line stays inside the budget",
          buttons(capture) == "" and all(len(buttons(n)) < companion.BUDGET for n in (prep, run_c, run_g)), None)
    first_ctx = context("hmm", delivery(prep))
    check("v07 meeting prep: asked once, the next own turn has no line",
          "[Muse reply buttons]" in first_ctx and "[Muse reply buttons]" not in context("and", [*delivery(prep), {"role": "user", "content": "hmm"}, {"role": "assistant", "content": "ok"}]), None)

    return k
