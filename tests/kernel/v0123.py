"""Kernel acceptance part: 1.0.23 (private full pack for a sensitive appointment, owner decision OD-B: the user's own in-person appointment whose title has a
health word keeps its row, flagged, and its patrol pack item carries the title; the notice is private + sensitive, goes only to private routes, is seen by no
recheck, edition or prep run; its reminders are private and generic; every other reader and job run still never sees it; forget and clip blank everything).
Synthetic data (neutral medical-sounding titles); every time is relative to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
import json

from kernel._common import *  # noqa: E402,F401,F403

TITLE = "Clinic visit \u2014 Dr. Rivera"
GOOD = "Your 3:00 PM at the clinic with Dr. Rivera: leave by 2:30 and bring your ID and insurance card, they asked for it last time. Want a reminder before you head out?"


def part_v0123(base):
    from hermes_muse.kernel import calendar_view, candidates, cards, claims, commitments, editions, meetings, notifier, packs, records, recheck
    from hermes_muse.kernel.common import local_day, one
    from hermes_muse.kernel.store import keys

    n = [0]
    clock = [T0]
    start = T0 + 5 * H  # 15:00 today

    def world(prefs=None, pages=None):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.user_source_of = lambda sid: {"bot": "desktop"}.get(sid, "other")
        host.sessions.source_of = lambda sid: "desktop"
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, "meeting_prep": True, "meeting_capture": True, "interactive": True, "clock": "12h", **(prefs or {})})
        for name, text in (pages or {}).items():
            (home / "muse" / "memory" / "people").mkdir(parents=True, exist_ok=True)
            (home / "muse" / "memory" / "people" / name).write_text(text, encoding="utf-8")
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host

    def packet(k, job="patrol"):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], clock[0])
        return k.build_packet(job, clock[0])

    def see(k, items, source="calendar:work"):
        pk = packet(k)
        k.observe(pk["id"], source, items, now=clock[0])

    def event(eid, title, at, mins=30, **more):
        return {"title": title, "upstream_id": eid + "@r1", "event": {"id": eid, "start": at, "end": at + mins * 60, "attendees": 1, "external": 0,
                                                                    "response": "accepted", **more}}

    def rows(k):
        return k.store.query("meeting")

    def pack_item(k):
        got = packet(k)
        return got, next((i for i in got["items"] if i["kind"] == "meeting"), None)

    def send(k, got, item, text=GOOD, **r):
        return k.submit(got["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "text": text,
                                                                  "decision_needed": "whether to set a reminder", **r}])[0]

    def ready(**kw):
        """A world with the sensitive in-person appointment, the clock at 12:40, and its pack item answered: (kernel, host, notice entity)."""
        k, host = world(**kw)
        see(k, [event("e1", TITLE, start, in_person=True)])
        clock[0] = T0 + 2 * H + 40 * 60
        got, item = pack_item(k)
        out = send(k, got, item)
        return k, host, k.store.get(out["notice"]), got, item

    def sent(k, e):
        if e["state"] == "drafted":
            e = patch(k.store, e["id"], "scheduled", reason="test", now=clock[0])
        patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": "bot"}, now=clock[0])
        return patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": clock[0]}, now=clock[0])["id"]

    def press(k, nid, **body):
        return cards.press(k, keys.card_id(nid), now=clock[0], **body)["result"]

    def notes(k, **match):
        return [e for e in k.store.query("notice") if all(e["payload"].get(f) == v for f, v in match.items())]

    # -- capture: a word-sensitive event is kept flagged; a hidden person or unreadable pages still drop it ------------------------------------------------------
    k, host = world()
    see(k, [event("e1", TITLE, start, in_person=True), event("e2", "Quarterly numbers", start + 2 * H)])
    obs = k.store.query("packet", state="issued")[0]["payload"]["observed"]
    flagged = {i["title"]: i.get("event", {}).get("sensitive") for i in obs}
    row = {e["payload"]["title"]: e["payload"] for e in rows(k)}
    check("1.0.23 capture: a title with a health word keeps its event flagged `sensitive` and gets a row; an ordinary title has neither flag",
          flagged == {TITLE: True, "Quarterly numbers": None} and row[TITLE].get("sensitive") is True and row[TITLE]["in_person"] is True
          and "sensitive" not in row["Quarterly numbers"], [flagged, row])
    k2, _ = world(pages={"rivera.md": "# Dr Rivera\nSensitive: yes\n"})
    see(k2, [event("e1", TITLE, start, in_person=True)])
    k3, _ = world()
    (k3.home / "muse" / "memory").mkdir(parents=True)
    (k3.home / "muse" / "memory" / "people").write_text("not a directory", encoding="utf-8")
    see(k3, [event("e1", TITLE, start, in_person=True)])
    check("1.0.23 capture: a title naming a Sensitive people page, or any event while the pages cannot be read, is still dropped (fail closed)",
          rows(k2) == [] and rows(k3) == [], [rows(k2), rows(k3)])
    k4, _ = world()
    see(k4, [{"title": TITLE, "upstream_id": "m1", "event": {**event("e1", TITLE, start)["event"], "sensitive": False}},
             {"title": "Quarterly numbers", "upstream_id": "m2", "event": {**event("e2", "x", start)["event"], "sensitive": True}}])
    by = {e["payload"]["title"]: e["payload"] for e in rows(k4)}
    check("1.0.23 capture: the flag is code-derived; a model-written `sensitive` neither clears nor sets it", by[TITLE].get("sensitive") is True and "sensitive" not in by["Quarterly numbers"], by)

    # -- the pack item: the title goes to this one item, private, with its note; related and the day stay clear ----------------------------------------------------
    k, host = world()
    see(k, [event("e1", TITLE, start, in_person=True), event("e2", "Standup", start + 3 * H, mins=15)])
    clock[0] = T0 + 2 * H + 40 * 60
    got, item = pack_item(k)
    check("1.0.23 pack: the item carries the title, the times, `private` and its note, as any pack does (depth, maps, reads)",
          item and item["title"] == TITLE and item["private"] is True and "private chat" in item["note"] and item["pack"] == "meeting" and item["depth"] == "full"
          and item["max_reads"] == 8 and "day" in got["context"]["pack"], item)
    check("1.0.23 pack: the day around it names neither the appointment nor its title", "Rivera" not in json.dumps(got["context"]["pack"]) and "Clinic" not in json.dumps(got["context"]["pack"]), got["context"]["pack"])
    seen = []
    for job in ("ponder", "checkin", "nightly", "intake", "feed", "recheck", "edition"):
        pk = k.build_packet(job, clock[0])
        seen.append((job, "Rivera" in json.dumps(pk, default=str)))
    cal = calendar_view.span(k, datetime(2026, 10, 29).date(), datetime(2026, 10, 30).date(), clock[0], ("meeting", "travel"))
    check("1.0.23 other readers: no other packet, the calendar view or the guard line ever shows the row",
          not any(hit for _, hit in seen) and "Rivera" not in json.dumps(cal, default=str) and meetings.guard(k, T0, T0 + 2 * D) is None, [seen, cal])

    k, host = world(pages={"rivera.md": "# Dr Rivera\n"})
    host.add("chat", "user", "Clinic visit paperwork for Dr. Rivera is in the blue folder", T0 - H)
    host.add("chat", "user", "Dr. Rivera moved to the new office on Birch Road", T0 - H)
    see(k, [event("e1", TITLE, start, in_person=True)])
    clock[0] = T0 + 2 * H + 40 * 60
    item = pack_item(k)[1]
    check("1.0.23 related: a message with a health word is never listed for the private pack; a plain message about the same person still is",
          [r["text"] for r in item["related"]] == ["Dr. Rivera moved to the new office on Birch Road"], item["related"])

    # -- submit: a private + sensitive notice with the two code offers; no recheck, edition or prep ------------------------------------------------------------------
    k, host, note, got, item = ready()
    p = note["payload"]
    labels = [i["label"] for i in p.get("offer_items") or ()]
    check("1.0.23 notice: the model's own words go, marked private and sensitive, a pack with offers, and two reminder buttons plus Not now with generic private wording",
          p["text"] == GOOD and p["private"] is True and p["sensitive"] is True and p["pack"] == "meeting" and p["offers"] is True and p["model_text"] is True
          and labels == ["Remind me today 2 PM", "Remind me today 2:30 PM", "Not now"] and all(i["args"].get("private") for i in p["offer_items"][:2])
          and all("Rivera" not in i["args"].get("what", "") and "linic" not in i["args"].get("what", "") for i in p["offer_items"])
          and p["offer_items"][0]["args"]["what"] == "Leave for your 3 PM appointment", [labels, p.get("offer_items")])
    lookback_like = {"model_text": True, "private": True, "priority": "ordinary", "kind": "tell"}
    check("1.0.23 second runs: recheck and the edition wait skip a sensitive notice; a private look-back notice is offered as before (regression)",
          not recheck.applies(p) and not editions.waits(p) and recheck.applies(lookback_like) and editions.waits({**lookback_like, "type": "followup"}), p)
    k.tick()
    check("1.0.23 second runs: the check-in prep never takes it", not any(e["payload"].get("prep") for e in notes(k, sensitive=True)), None)
    view = claims.veil(k)(k.store.get(note["id"]))["payload"]
    check("1.0.23 job reads: a job run reading the notice gets ids and enums only", "text" not in view and "title" not in view and view.get("hidden") is True, view)

    # -- delivery: private routes only ----------------------------------------------------------------------------------------------------------------------------
    k, host, note, got, item = ready()
    out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-1", clock[0])
    check("1.0.23 delivery: on a private route (Bot Chat) it goes, with its words", len(out) == 1 and "insurance card" in notifier.message(out), out)
    k, host, note, got, item = ready()
    host.private["unreadable"] = None
    held = notifier.claim(k, {"id": "job-deliver", "deliver": "unreadable"}, "exec-2", clock[0])
    gone = notifier.claim(k, {"id": "job-deliver", "deliver": "room:team"}, "exec-3", clock[0])
    check("1.0.23 delivery: a route the host cannot judge holds it; a shared route withdraws it with a logged reason",
          held == [] and gone == [] and k.store.get(note["id"])["state"] == "withdrawn"
          and candidates.decisions_of(k.store, note["id"])[-1]["reason"] == "private_context_wrong_channel", None)

    # -- the buttons: a private, generic reminder, never prepped, and private on a shared route too ---------------------------------------------------------------
    k, host, note, got, item = ready()
    nid = sent(k, note)
    first = press(k, nid, choice="Remind me today 2 PM")
    c = [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]
    check("1.0.23 buttons: the reminder is private and says only 'Leave for your 3 PM appointment', timed for one hour before",
          first == "recorded" and len(c) == 1 and c[0]["payload"]["private"] is True and c[0]["payload"]["what"] == "Leave for your 3 PM appointment"
          and c[0]["payload"]["due_at"] == start - H and c[0]["payload"]["timed"] is True, c and c[0]["payload"])
    control = commitments.add(k, "chat:control", kind="reminder", what="Call the bank", due_at=start - H, timed=True, now=clock[0])
    clock[0] = start - H - 10 * 60
    k.tick()
    rem = notes(k, topic="muse-commitment")
    mine = next(e for e in rem if "appointment" in e["payload"]["text"])
    plain = next(e for e in rem if "bank" in e["payload"]["text"])
    check("1.0.23 buttons: the due reminder notice is private and generic, and the check-in prep skips it while an ordinary reminder is requested",
          mine["payload"]["private"] is True and "Rivera" not in mine["payload"]["text"] and "linic" not in mine["payload"]["text"] and "prep" not in mine["payload"]
          and "private" not in plain["payload"] and (plain["payload"].get("prep") or {}).get("state") == "requested", [mine["payload"], plain["payload"]])
    shared = notifier.claim(k, {"id": "job-deliver", "deliver": "room:team"}, "exec-4", start - H)
    check("1.0.23 buttons: that reminder is withdrawn on a shared route, like the pack", mine["id"] and k.store.get(mine["id"])["state"] == "withdrawn", shared)

    # -- no room, or not in person: a code-only private heads-up --------------------------------------------------------------------------------------------------
    k, host = world()
    see(k, [event("e1", TITLE, start, in_person=True)])
    with k.store.atomic():
        k.store.set_meta(packs.COUNTS, {local_day(T0, k.tz()): packs.PACK_DAILY})
    clock[0] = T0 + 2 * H + 40 * 60
    check("1.0.23 no room: with the day's packs used there is no model item", pack_item(k)[1] is None, None)
    clock[0] = start - H
    k.tick()
    made = notes(k, sensitive=True)
    check("1.0.23 no room: one private heads-up by code (the title, the day and the time) with the two reminder buttons, and it is the row's prep",
          len(made) == 1 and made[0]["payload"]["private"] is True and made[0]["payload"]["text"] == f"\u201c{TITLE}\u201d is today at 3 PM."
          and [i["label"] for i in made[0]["payload"]["offer_items"]][-1] == "Not now" and not made[0]["payload"].get("model_text")
          and rows(k)[0]["payload"]["prep_notice"] == made[0]["id"], [x["payload"] for x in made])
    k.tick()
    check("1.0.23 no room: a second tick adds nothing", len(notes(k, sensitive=True)) == 1, None)
    k, host = world()
    see(k, [event("e1", "Therapy session", start, mins=50)])
    clock[0] = T0 + 2 * H + 40 * 60
    check("1.0.23 not in person: no pack item", pack_item(k)[1] is None, None)
    clock[0] = start - H
    k.tick()
    made = notes(k, sensitive=True)
    check("1.0.23 not in person: the same private heads-up by code", len(made) == 1 and made[0]["payload"]["private"] is True and not made[0]["payload"].get("model_text"), made)
    k, host = world(prefs={"meeting_prep": False})
    see(k, [event("e1", "Therapy session", start, mins=50)])
    clock[0] = start - H
    k.tick()
    check("1.0.23 meeting_prep off: no heads-up and no pack", not notes(k, sensitive=True) and not meetings.items(k, clock[0]), None)

    # -- the question after: private, generic follow-up ---------------------------------------------------------------------------------------------------------
    k, host = world()
    see(k, [event("e1", TITLE, start, in_person=True)])
    clock[0] = start + 30 * 60 + 60
    k.tick()
    asks = notes(k, after=local_day(clock[0], k.tz()))
    p = asks[0]["payload"] if asks else {}
    check("1.0.23 after: one private question names the appointment in the user's words, with the three buttons; the follow-up is generic and private",
          len(asks) == 1 and p["text"] == f"Hope \u201c{TITLE}\u201d went well. Anything to follow up, like booking the next visit?" and p["private"] is True and p["sensitive"] is True
          and [i["label"] for i in p["offer_items"]] == ["All good", "Need a follow-up", "Not now"]
          and p["offer_items"][1]["args"] == {"what": "Follow up on your appointment", "private": True}, p)
    check("1.0.23 after: the row is done and its title is blanked at once", rows(k)[0]["state"] == "done" and rows(k)[0]["payload"]["title"] == "", rows(k)[0]["payload"])
    k5, _ = world()
    see(k5, [event("e1", TITLE, start, in_person=True)])
    clock[0] = start + 30 * 60 + 60
    k5.tick()
    notifier.claim(k5, {"id": "job-deliver", "deliver": "room:team"}, "exec-5", clock[0])
    check("1.0.23 after: a shared route withdraws the question", notes(k5, after=local_day(clock[0], k5.tz()))[0]["state"] == "withdrawn", None)
    nid = sent(k, asks[0])
    press(k, nid, choice="Need a follow-up")
    c = [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]
    check("1.0.23 after: Need a follow-up makes a private reminder for tomorrow 09:00 that says nothing of the visit",
          len(c) == 1 and c[0]["payload"]["private"] is True and c[0]["payload"]["what"] == "Follow up on your appointment" and c[0]["payload"]["timed"] is False, c)
    rec = records.forget(k, rows(k)[0], now=clock[0])
    check("1.0.23 after: forgetting the appointment blanks the question, its buttons and its answer record",
          k.store.get(asks[0]["id"])["payload"].get("text") == "" and not k.store.get(asks[0]["id"])["payload"].get("offer_items"), rec)

    # a row that never got a question is blanked 12 h after its end
    k, host = world(prefs={"meeting_capture": False})
    see(k, [event("e1", TITLE, start, in_person=True)])
    clock[0] = start + 30 * 60 + 12 * H + 60
    k.tick()
    k.tick()
    check("1.0.23 blank: with no question the row ends 12 h after its end and its title and upstream id go", rows(k)[0]["state"] == "done" and rows(k)[0]["payload"]["title"] == ""
          and rows(k)[0]["payload"]["upstream_id"] is None, rows(k)[0])

    # -- clip and forget ------------------------------------------------------------------------------------------------------------------------------------
    prepared = {"kind": "brief", "title": "Visit notes", "body": "Bring your ID and insurance card.", "decision_needed": "Anything else to bring?"}
    k, host, note, got, item = ready()
    left = k.store.get(got["id"])["payload"]["items"]
    mine = next(i for i in left if i["kind"] == "meeting")
    check("1.0.23 clip: once answered the packet's pack item keeps no title, upstream id or related", mine["title"] == "" and mine["upstream_id"] is None and "related" not in mine, mine)
    k, host = world()
    see(k, [event("e1", TITLE, start, in_person=True)])
    clock[0] = T0 + 2 * H + 40 * 60
    got, item = pack_item(k)
    out = send(k, got, item, prepared=prepared)
    note = k.store.get(out["notice"])
    path = k.home / "muse" / note["payload"]["attachment"]
    held = path.exists() and "insurance card" in path.read_text(encoding="utf-8")
    packet(k)  # a later packet that holds the observed copy
    records.forget(k, rows(k)[0], now=clock[0])
    after = k.store.get(note["id"])["payload"]
    packs_after = [json.dumps(e["payload"]["items"]) for e in k.store.query("packet") if e["payload"].get("job") == "patrol"]
    check("1.0.23 forget: the notice text and buttons, the prepared file and the title in every patrol packet are gone; the row is a tombstone",
          held and after.get("text") == "" and not after.get("offer_items") and not path.exists() and not any("Rivera" in x for x in packs_after)
          and rows(k)[0]["payload"]["title"] == "" and rows(k)[0]["payload"].get("forgotten") is True and one(k.store, "tombstone", rows(k)[0]["natural_key"]) is not None,
          [held, after.get("text"), path.exists(), packs_after])

    # -- W2: a private reminder is in no job input and no text that may go to a shared route -------------------------------------------------------------------
    from hermes_muse.kernel import brief, checkins, followups, people
    k, host = world()
    secret = commitments.add(k, "chat:pv", kind="reminder", what="Leave for your 3 PM appointment", due_at=start - H, timed=True, extra={"private": True}, now=clock[0])
    other = commitments.add(k, "chat:ov", kind="reminder", what="Call the bank", due_at=start - H, timed=True, now=clock[0])
    clock[0] = start - H + 60
    whole = json.dumps([commitments.open_list(k), checkins.gather(k, clock[0]), calendar_view.span(
        k, datetime(2026, 10, 29).date(), datetime(2026, 10, 30).date(), clock[0]), followups.items(k, clock[0]), packs.related(k, "Leave for your appointment", clock[0]),
        [e["payload"]["what"] for e in brief._plan(k, clock[0], datetime(2026, 10, 29).date())[1]]], default=str)
    check("1.0.23 private reminders: open_list, the check-in context, the calendar view, follow-ups, related and the Briefing plan leave a private reminder out and keep an ordinary one",
          "appointment" not in whole and "Call the bank" in whole, whole[:400])
    check("1.0.23 private reminders: the nightly maintenance and people ranking inputs leave it out",
          not any("appointment" in str(x) for x in people.evidence(k, clock[0])) and commitments.shared(other) and not commitments.shared(secret), None)

    # the 7-day runway and a later prepared reminder copy `private` onto their notices, which a shared route withdraws
    k, host = world(prefs={"runway": True})
    pv = commitments.add(k, "chat:rw", kind="reminder", what="Leave for your 3 PM appointment", due_at=T0 + 9 * D, extra={"private": True}, now=T0)
    clock[0] = T0 + 2 * D + 12 * H
    commitments.runway(k, clock[0])
    rw = notes(k, title="Coming up")
    with k.store.atomic():
        made = commitments._notify(k, k.store.get(pv["id"]), "Reminder text", True, clock[0])
    check("1.0.23 private reminders: the runway notice and a _notify notice of a private commitment are private",
          len(rw) == 1 and rw[0]["payload"].get("private") is True and k.store.get(made["id"])["payload"].get("private") is True, [rw and rw[0]["payload"], made])
    notifier.claim(k, {"id": "job-deliver", "deliver": "room:team"}, "exec-rw", clock[0])
    check("1.0.23 private reminders: the runway notice is withdrawn on a shared route, with the decision logged",
          k.store.get(rw[0]["id"])["state"] == "withdrawn" and candidates.decisions_of(k.store, rw[0]["id"])[-1]["reason"] == "private_context_wrong_channel", None)

    # W3: a work event with a health-ish word that is neither in person nor important gets no heads-up
    k, host = world()
    see(k, [event("e1", "Diagnostics review", start, mins=20, recurring=True)])
    clock[0] = start - H
    k.tick()
    check("1.0.23 heads-up: a recurring internal 'Diagnostics review' that is not in person gets none", not notes(k, sensitive=True), None)

    # -- regression: an ordinary appointment is exactly as in 1.0.22 ---------------------------------------------------------------------------------------------
    k, host = world()
    see(k, [event("e1", "Notary on Elm Street", start, in_person=True)])
    clock[0] = T0 + 2 * H + 40 * 60
    got, item = pack_item(k)
    out = send(k, got, item, "Your 3:00 PM at the notary on Elm Street: leave by 2:30 and bring your ID. Want a reminder at 2:15?")
    p = k.store.get(out["notice"])["payload"]
    check("1.0.23 regression: an ordinary in-person appointment has no private, note or sensitive anywhere, and its notice is offered to recheck and prepared as before",
          "private" not in item and "note" not in item and "sensitive" not in rows(k)[0]["payload"] and "private" not in p and "sensitive" not in p
          and p["offers"] is True and "offer_items" not in p and recheck.applies(p), [item, p])
    return k
