"""Kernel acceptance part: 1.0.22 (the question after an event: a meeting, an in-person appointment or a trip's return ends, one warm question with
All good / Need a follow-up / Not now, answered by a card button or in chat; the follow-up is a date-only reminder for tomorrow at the learned hour or
09:00, named in chat; one a meeting or trip, two a day, a pause when nobody answers; forget clears it). Synthetic data; every time is relative to the
pinned test clock T0 (2026-10-29 10:00 UTC), never to the wall clock."""
import re

from kernel._common import *  # noqa: E402,F401,F403


def part_v0122(base):
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import cards, commitments, companion, meetings, notifier, records
    from hermes_muse.kernel.store import keys

    n = [0]
    clock = [T0]
    LEAK = re.compile(r"[a-z_]+:[0-9a-f]{8,}|\b[0-9a-f]{12,}\b|muse-|\bwhich|reply (yes|no)|meeting_capture|\{|offer", re.I)  # ids, enum names, "reply yes/no"

    def world(prefs=None, hour=None):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.user_source_of = lambda sid: {"bot": "desktop"}.get(sid, "other")
        host.sessions.source_of = lambda sid: "desktop"
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, "meeting_capture": True, "travel": True, "interactive": False, **(prefs or {})})
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        if hour:
            with k.store.atomic():
                k.store.set_meta("reminder_hour", {"hour": hour})
        return k, home

    def see(k, items, source="calendar:work"):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], clock[0])
        pk = k.build_packet("patrol", clock[0])
        k.observe(pk["id"], source, items, now=clock[0])

    def event(eid, title, start, mins=45, **more):
        return {"title": title, "upstream_id": eid + "@r1", "event": {"id": eid, "start": start, "end": start + mins * 60, "attendees": 4, "external": 1,
                                                                    "response": "accepted", **more}}

    def asks(k):
        return sorted((e for e in k.store.query("notice") if e["payload"].get("after")), key=lambda e: e["natural_key"])

    def sent(k, e, t=None):
        if e["state"] == "drafted":
            e = patch(k.store, e["id"], "scheduled", reason="test", now=clock[0])
        patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": "bot"}, now=clock[0])
        return patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": t or clock[0]}, now=clock[0])["id"]

    def view(k, home, nid):
        return cards.view(k.store, k.adapter, keys.card_id(nid), home=home, now=clock[0])

    def press(k, nid, **body):
        try:
            return cards.press(k, keys.card_id(nid), now=clock[0], **body)["result"]
        except (PermissionError, cards.Refused, DomainError) as exc:
            return f"{type(exc).__name__}: {exc}"

    def labels(v):
        return [a["label"] for a in v["actions"]]

    def made(k):
        return [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]

    start, end = T0 + H, T0 + 2 * H  # 11:00-12:00 today (a Thursday); tomorrow is the 30th
    TOMORROW = datetime(2026, 10, 30, tzinfo=UTC).timestamp()

    # -- a meeting ends: one warm question, three buttons, tap Need a follow-up -----------------------------------------------------------------------------
    k, home = world()
    see(k, [event("e1", "Q3 planning with Acme", start)])
    clock[0] = end + 60
    check("1.0.22 meeting: nothing before it ends", not asks(k), None)
    k.tick()
    got = asks(k)
    p = got[0]["payload"] if got else {}
    check("1.0.22 meeting: one question after it ends, in a person's words, with its three buttons and no ids or enum names",
          len(got) == 1 and p["text"] == "How did \u201cQ3 planning with Acme\u201d go? Anything I should keep track of?" and not LEAK.search(p["text"])
          and [i["label"] for i in p["offer_items"]] == ["All good", "Need a follow-up", "Not now"] and p["topic"] == "meeting", p)
    k.tick()
    check("1.0.22 meeting: a second tick adds nothing (one per event)", len(asks(k)) == 1, None)
    nid = sent(k, got[0])
    v = view(k, home, nid)
    check("1.0.22 card: All good, Need a follow-up, Not now as choice buttons, in that order, no note yet",
          labels(v) == ["All good", "Need a follow-up", "Not now"] and v["actions"][1]["body"] == {"choice": "Need a follow-up"} and v["note"] is None, v)
    clock[0] += 5 * 60
    first = press(k, nid, choice="Need a follow-up")
    c = made(k)
    due = datetime.fromtimestamp(c[0]["payload"]["due_at"], UTC) if c else None
    v = view(k, home, nid)
    check("1.0.22 Need a follow-up: exactly one date-only reminder for tomorrow 09:00, named after the meeting; the buttons go and the card says so (12-hour)",
          first == "recorded" and len(c) == 1 and c[0]["payload"]["what"] == 'Follow up on "Q3 planning with Acme"' and c[0]["payload"]["timed"] is False
          and c[0]["payload"]["kind"] == "reminder" and due == datetime(2026, 10, 30, 9, 0, tzinfo=UTC) and v["actions"] == []
          and v["note"] == "Reminder set for tomorrow 9 AM.", (first, c and c[0]["payload"], v))
    check("1.0.22 settled: All good, Not now and a second tap are all unchanged and write nothing more",
          [press(k, nid, choice=x) for x in ("Need a follow-up", "All good", "Not now")] == ["unchanged"] * 3 and len(made(k)) == 1, None)

    # -- in chat: the same answer, the reminder id comes back for the rename, no quote needed ----------------------------------------------------------------
    k, home = world()
    see(k, [event("e1", "Q3 planning with Acme", start)])
    clock[0] = end + 60
    k.tick()
    e = asks(k)[0]
    nid = sent(k, e)
    history = [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{e["payload"]["text"]}'}]
    line = companion.offers_line(k, "bot", "hm", history, clock[0] + 60)
    check("1.0.22 chat line: one clarify with exactly the three labels, never 'reply yes', and it fits the turn's budget",
          line and all(f'"{x}"' in line for x in ("All good", "Need a follow-up", "Not now")) and nid in line and "clarify" in line
          and "commitment_update" in line and "reply yes" not in line.lower() and len(line) < companion.BUDGET, line)
    got = records.feedback(k, k.store.get(nid), "answered", choice="Need a follow-up", now=clock[0])
    rid = got.get("reminder")
    check("1.0.22 chat answer: the reminder is made once and its id comes back for the rename; a repeat is unchanged without one",
          got["result"] == "recorded" and rid == made(k)[0]["id"]
          and records.feedback(k, k.store.get(nid), "answered", choice="Need a follow-up", now=clock[0])["result"] == "unchanged" and len(made(k)) == 1, got)
    check("1.0.22 anchor: an after-question is never offered as a Briefing anchor, but the line still shows only once",
          companion.briefing_anchor(k, "bot", clock[0] + 70) is None and companion.offers_line(k, "bot", "hm", history, clock[0] + 80) is None, None)
    commitments.update(k, rid, what="Send Acme the revised quote", now=clock[0])
    r = k.store.get(rid)["payload"]
    check("1.0.22 rename: the model names the follow-up with no quote; the day and the date-only time stay", r["what"] == "Send Acme the revised quote"
          and r["due_at"] == TOMORROW + 9 * H and r["timed"] is False, r)

    # -- a twin is not a new reminder: no `reminder` id comes back for it ------------------------------------------------------------------------------------------
    k, home = world()
    see(k, [event("e1", "Q3 planning with Acme", start)])
    clock[0] = end + 60
    commitments.add(k, "chat:twin", kind="reminder", what='Follow up on "Q3 planning with Acme"', due_at=TOMORROW + 9 * H, now=clock[0])
    k.tick()
    nid = sent(k, asks(k)[0])
    got = records.feedback(k, k.store.get(nid), "answered", choice="Need a follow-up", now=clock[0])
    check("1.0.22 twin: a reminder you already have is not made again and no reminder id is returned for renaming", got["result"] == "recorded" and "reminder" not in got and not made(k), got)

    # -- important meetings come first under the daily cap -----------------------------------------------------------------------------------------------------
    k, home = world()
    see(k, [event("a", "Standup", start, mins=20, attendees=3, external=0, in_person=True), event("b", "Lunch", start + 600, mins=20, attendees=1, external=0, in_person=True),
            event("c", "Board review", start + 1200, mins=20)])
    clock[0] = end + 60
    k.tick()
    check("1.0.22 cap order: the important meeting is asked before the in-person ones when only two fit a day",
          any("Board review" in a["payload"]["text"] for a in asks(k)) and len(asks(k)) == 2, [a["payload"]["text"] for a in asks(k)])

    # -- the learned hour, All good and Not now ---------------------------------------------------------------------------------------------------------------
    k, home = world(hour=8)
    see(k, [event("e1", "Board review", start)])
    clock[0] = end + 60
    k.tick()
    nid = sent(k, asks(k)[0])
    press(k, nid, choice="Need a follow-up")
    check("1.0.22 learned hour: the follow-up comes at the hour the user said yes to, 08:00", made(k)[0]["payload"]["due_at"] == TOMORROW + 8 * H, made(k)[0]["payload"])
    k, home = world()
    see(k, [event("e1", "Board review", start), event("e2", "Vendor call", start + 2 * H)])
    clock[0] = end + 2 * H + 60
    k.tick()
    a, b = asks(k)
    na, nb = sent(k, a), sent(k, b)
    r1, r2 = press(k, na, choice="All good"), press(k, nb, choice="Not now")
    check("1.0.22 All good and Not now write nothing extra: no reminder, no note, no buttons, the other answer is unchanged",
          r1 == "recorded" and r2 == "recorded" and not made(k) and view(k, home, na)["actions"] == [] and view(k, home, na)["note"] is None
          and press(k, na, choice="Not now") == "unchanged" and press(k, nb, choice="All good") == "unchanged"
          and not [c for c in k.store.query("commitment")], (r1, r2))

    # -- an in-person appointment, even a short one that is not important, gets its own wording -----------------------------------------------------------------
    k, home = world()
    see(k, [event("d1", "Dentist \u2014 Dr Rossi", start, mins=20, attendees=1, external=0, in_person=True), event("c1", "Quick sync", start, mins=20, attendees=2, external=0)])
    clock[0] = start + 20 * 60 + 60
    k.tick()
    got = asks(k)
    check("1.0.22 appointment: the in-person one is asked, in its own words; a short call that is not in person is not",
          len(got) == 1 and got[0]["payload"]["text"] == "Hope \u201cDentist \u2014 Dr Rossi\u201d went well. Anything to follow up, like booking the next visit?"
          and not LEAK.search(got[0]["payload"]["text"]), [g["payload"]["text"] for g in got])
    nid = sent(k, got[0])
    press(k, nid, choice="Need a follow-up")
    check("1.0.22 appointment: the follow-up is the same date-only reminder", made(k)[0]["payload"]["what"] == 'Follow up on "Dentist \u2014 Dr Rossi"'
          and made(k)[0]["payload"]["due_at"] == TOMORROW + 9 * H, made(k))
    k, _ = world({"meeting_capture": False, "meeting_prep": True})
    see(k, [event("d1", "Dentist", start, attendees=1, external=0, in_person=True)])
    clock[0] = end + 60
    k.tick()
    check("1.0.22 meeting_capture off: no question, the row is untouched (no new setting)", not asks(k) and k.store.query("meeting")[0]["state"] == "upcoming", None)

    # -- a trip: the return row, from 6 h to 48 h after, one question, tomorrow's reminder -------------------------------------------------------------------------
    k, home = world()
    back = T0 + H
    see(k, [{"title": "Flight home from Lisbon", "upstream_id": "t1", "dated": {"type": "return", "at": back}}], source="mail:work")
    row = k.store.query("dated")[0]
    clock[0] = back + 6 * H - 60
    k.tick()
    early = len(asks(k))
    clock[0] = back + 6 * H + 60
    k.tick()
    k.tick()
    got = asks(k)
    p = got[0]["payload"] if got else {}
    check("1.0.22 trip: nothing before 6 hours after the return, then one question in a person's words with the same three buttons, topic dates, once",
          early == 0 and len(got) == 1 and p["text"] == "Welcome back! Anything to sort out from \u201cFlight home from Lisbon\u201d: expenses, a thank-you, photos to send?"
          and p["topic"] == "muse-dates" and got[0]["natural_key"] == keys.dated_notice_key(row["id"], "after") and not LEAK.search(p["text"])
          and [i["label"] for i in p["offer_items"]] == ["All good", "Need a follow-up", "Not now"] and got[0]["deadline"] <= back + 48 * H, p)
    nid = sent(k, got[0])
    press(k, nid, choice="Need a follow-up")
    d = datetime.fromtimestamp(made(k)[0]["payload"]["due_at"], UTC)
    check("1.0.22 trip: Need a follow-up is tomorrow 09:00 as seen from the answer, date-only", d == datetime(2026, 10, 30, 9, tzinfo=UTC) and made(k)[0]["payload"]["timed"] is False, d)
    k, _ = world()
    see(k, [{"title": "Flight home from Lisbon", "upstream_id": "t1", "dated": {"type": "return", "at": back}}], source="mail:work")
    clock[0] = back + 48 * H + 60
    k.tick()
    check("1.0.22 trip: after 48 hours it is too late to ask, and the return row was still there to be asked until then", not asks(k), None)

    # -- quiet hours and budgets still hold --------------------------------------------------------------------------------------------------------------------
    k, home = world({"start_hour": 9, "end_hour": 22})
    late = T0 + 11 * H  # 21:00, a meeting until 22:30
    see(k, [event("e1", "Late review", late, mins=90)])
    clock[0] = late + 90 * 60 + 600
    k.tick()
    held = asks(k)
    check("1.0.22 quiet hours: the question is drafted but waits for the morning, and is still good then",
          len(held) == 1 and held[0]["state"] == "scheduled" and held[0]["payload"]["next_eligible"] >= TOMORROW + 9 * H and held[0]["deadline"] > TOMORROW + 9 * H,
          [(h["state"], h["payload"].get("next_eligible"), h["deadline"]) for h in held])

    # -- at most two a day; the rest wait; the next meeting is asked once the day turns -----------------------------------------------------------------------------
    k, home = world()
    see(k, [event(f"m{i}", f"Review {i}", start + i * 600) for i in range(3)])
    clock[0] = end + 60
    k.tick()
    rest = [e for e in k.store.query("meeting") if e["state"] == "upcoming"]
    check("1.0.22 daily cap: two questions a local day, the third waits (its row is still upcoming)", len(asks(k)) == 2 and len(rest) == 1, (len(asks(k)), len(rest)))

    # -- nobody answers: the last five got no follow-up and three no answer, so it pauses 14 days -----------------------------------------------------------------------
    k, home = world()
    for i in range(5):
        at = T0 - 20 * D + i * D
        with k.store.atomic():
            made_ = meetings.ask_after(k, "Question", "After the meeting", "Standup", f"seed:{i}", f"meeting:seed{i}", at + 12 * H, notifier.MEETING_TOPIC, at)
        if i == 4:  # an All good is an answer, not a follow-up
            patch(k.store, made_["id"], payload={"taken": [{"label": "All good", "at": at, "result": "none"}]}, reason="test", now=at)
    for e in k.store.query("notice"):
        patch(k.store, e["id"], "scheduled", reason="test", now=T0 - 15 * D)
        patch(k.store, e["id"], "sending", reason="test", now=T0 - 15 * D)
        patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": T0 - 9 * D + int(e["natural_key"][-1]) * 60}, now=T0 - 9 * D)
    check("1.0.22 pause: five unanswered-or-all-good questions, none with a follow-up, three without any answer: no new question for 14 days",
          not meetings.after_open(k, T0) and not meetings.after_open(k, T0 + 4 * D) and meetings.after_open(k, T0 + 6 * D), [meetings.after_open(k, T0 + x * D) for x in (0, 4, 6)])
    for e in k.store.query("notice"):
        if e["natural_key"] == "seed:0":
            patch(k.store, e["id"], payload={"taken": [{"label": "Need a follow-up", "at": 1, "result": "set"}]}, reason="test", now=T0)
    check("1.0.22 pause: one follow-up among the last five and nothing is paused", meetings.after_open(k, T0), None)

    # -- forget: the question, the file of words and the follow-up reminder all go ---------------------------------------------------------------------------------
    k, home = world()
    see(k, [event("e1", "Quarterly numbers with Ana", start)])
    clock[0] = end + 60
    k.tick()
    nid = sent(k, asks(k)[0])
    press(k, nid, choice="Need a follow-up")
    m = k.store.query("meeting")[0]
    records.forget(k, m, now=clock[0])
    q = k.store.get(nid)["payload"]
    rem = made(k)[0]
    blob = json.dumps([e["payload"] for e in k.store.query("notice")] + [rem["payload"]], ensure_ascii=False)
    check("1.0.22 forget: the question's words and buttons are gone, the follow-up reminder is forgotten with them, the card shows nothing",
          q["offer_items"] is None and q["text"] == "" and rem["payload"]["forgotten"] is True and "Quarterly" not in blob
          and view(k, home, nid)["actions"] == [] and view(k, home, nid).get("forgotten") is True, [q.get("text"), rem["payload"]])
    # -- forget keeps a follow-up you renamed, and goes with one that still names the event --------------------------------------------------------------------
    k, home = world()
    see(k, [event("e1", "Quarterly numbers with Ana", start), event("e2", "Hiring sync", start + 2 * H)])
    clock[0] = end + 2 * H + 60
    k.tick()
    for a in asks(k):
        press(k, sent(k, a), choice="Need a follow-up")
    rows = {m["payload"]["title"]: m for m in k.store.query("meeting")}
    rem = {r["payload"]["what"]: r["id"] for r in made(k)}
    commitments.update(k, rem['Follow up on "Hiring sync"'], what="Send the offer letter", now=clock[0])
    records.forget(k, rows["Quarterly numbers with Ana"], now=clock[0])
    records.forget(k, rows["Hiring sync"], now=clock[0])
    after = {r["id"]: r["payload"] for r in made(k)}
    from hermes_muse.surface import REMAINS
    check("1.0.22 forget: a follow-up that still names the event goes with it; a renamed one stays, and the reply says so",
          after[rem['Follow up on "Quarterly numbers with Ana"']]["forgotten"] is True and after[rem['Follow up on "Hiring sync"']]["what"] == "Send the offer letter"
          and not after[rem['Follow up on "Hiring sync"']].get("forgotten") and "renamed" in REMAINS, after)
    return k
