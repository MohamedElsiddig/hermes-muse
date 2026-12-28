"""Kernel acceptance part: 1.0.21 (buttons on what Muse sends: structured offers on a Briefing finding or a bill pack, checked by code, answered by a
card button or in chat through the existing writers; 12-hour labels, subject on a collision, one Not now, too late, twin, forget, the offers line).
Synthetic data only; every time is relative to the test clock."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0121(base):
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import cards, checkins, commitments, companion, offers, packets, records, recheck
    from hermes_muse.kernel import subscriptions as subs
    from hermes_muse.kernel.store import keys

    n = [0]
    DAY = datetime(2026, 10, 30, tzinfo=UTC).timestamp()  # tomorrow as seen from the evening below (a Friday)
    EVENING = DAY - 3 * H - 10 * 60  # 20:50 on the 29th

    def world(prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        clock = [EVENING]
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.user_source_of = lambda sid: {"bot": "desktop"}.get(sid, "other")
        host.sessions.source_of = lambda sid: "desktop"
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "briefing": True, "briefing_evening": "20:45", "briefing_live": True, "interactive": False, "clock": "12h", **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host, clock, home

    def sent(k, out, chat="bot"):
        e = k.store.get(out["notice"])
        if e["state"] == "drafted":
            e = patch(k.store, e["id"], "scheduled", reason="test", now=EVENING)
        patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": chat}, now=EVENING)
        return patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": EVENING}, now=EVENING)["id"]

    def view(k, home, nid, t):
        return cards.view(k.store, k.adapter, keys.card_id(nid), home=home, now=t)

    def press(k, nid, t, **body):
        try:
            return cards.press(k, keys.card_id(nid), now=t, **body)["result"]
        except (PermissionError, cards.Refused, DomainError) as exc:
            return f"{type(exc).__name__}: {exc}"

    def labels(v):
        return [a["label"] for a in v["actions"]]

    # -- labels: 12-hour clock, noon and midnight, the day word --------------------------------------------------------------------------------------------
    tz = UTC
    at = lambda h, m=0, d=0: DAY + d * D + h * H + m * 60  # noqa: E731
    now = at(9, 0, -1)  # 09:00 on the 29th
    check("1.0.21 clock: 12-hour, on the hour without minutes, noon is 12 PM and midnight is 12 AM",
          [offers.clock(datetime.fromtimestamp(t, tz), "12h") for t in (at(20), at(7, 45), at(12), at(0), at(0, 5), at(13, 30))]
          == ["8 PM", "7:45 AM", "12 PM", "12 AM", "12:05 AM", "1:30 PM"], None)
    check("1.0.21 when: today before 6 PM, tonight from 6 PM, tomorrow, a weekday within 6 days, then the date; plain drops today and tonight",
          [offers.when(t, now, tz, style="12h") for t in (at(17, 59, -1), at(18, 0, -1), at(5), at(18, 0, 2), at(18, 0, 7))]
          == ["today 5:59 PM", "tonight 6 PM", "tomorrow 5 AM", "Sun 6 PM", "Fri 6 Nov 6 PM"]
          and offers.when(at(20, 0, -1), now, tz, plain=True, style="12h") == "8 PM" and offers.when(at(5), now, tz, plain=True, style="12h") == "tomorrow 5 AM",
          [offers.when(t, now, tz, style="12h") for t in (at(17, 59, -1), at(18, 0, -1), at(5), at(18, 0, 2), at(18, 0, 7))])

    def item(do, what, due, **more):
        return {"do": do, "args": {"what": what, "due_at": due, "timed": True, **more}}

    # -- a collision puts the subject in front of the time; a repeat is dropped; at most 3 offers then Not now ---------------------------------------------------
    same = offers.labeled([item("remind", "Pack the bag for the trip", at(20, 0, -1)), item("remind", "Pay the bill", at(20, 0, -1))], now, tz, "12h")
    check("1.0.21 collision: two offers that would read alike get the subject in front, short, and every label is its own",
          [i["label"] for i in same] == ["Pack the bag · tonight 8 PM", "Pay the bill · tonight 8 PM", "Not now"], [i["label"] for i in same])
    alone = offers.labeled([item("remind", "Pack", at(20, 0, -1)), item("remind", "Pay", at(5))], now, tz, "12h")
    check("1.0.21 labels: offers with different times keep the plain wording, Not now is always last and one",
          [i["label"] for i in alone] == ["Remind me tonight 8 PM", "Remind me tomorrow 5 AM", "Not now"], [i["label"] for i in alone])
    many = offers.labeled([item("remind", f"Thing {i}", at(9 + i, 0, -1)) for i in range(5)] + [item("remind", "Thing 0", at(9, 0, -1))], now, tz, "12h")
    check("1.0.21 labels: at most 3 offers plus Not now, each label at most 40 characters",
          len(many) == 4 and many[-1]["label"] == "Not now" and all(len(i["label"]) <= 40 for i in many), [i["label"] for i in many])
    moved = offers.labeled([item("move", "Gym session", at(7, 45), commitment="x", was=at(7))], now, tz, "12h")
    check("1.0.21 labels: a move on the same day names only the new time", moved[0]["label"] == "Move to 7:45 AM", moved[0]["label"])

    # -- the end to end: a Briefing with two offers, buttons, taps -----------------------------------------------------------------------------------------------
    k, host, clock, home = world()
    gym = commitments.add(k, "chat:gym", kind="reminder", what="Gym session", due_at=DAY + 7 * H, timed=True, now=EVENING - D)
    k.tick()
    clock[0] = EVENING + 60
    k.tick()
    pk = k.build_packet("checkin")
    refs = {r["ref"] for name in checkins.CONTEXT_LISTS for r in pk["context"].get(name, ())}
    ref = f"commitment:{gym['id']}"
    plain = [{"text": "Your flight lands late and the standup is early. Move the gym reminder to 7:45?", "category": "connection", "ref": ref,
              "offer": {"action": "move", "ref": ref, "due": "2026-10-30T07:45"}},
             {"text": "The electricity bill is due while you are away. Want a reminder tomorrow evening?", "category": "connection",
              "offer": {"action": "remind", "what": "Pay the electricity bill", "due": "2026-10-30T18:00"}}]
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "findings": plain, "sources": []}])[0]
    nid = sent(k, out)
    p = k.store.get(nid)["payload"]
    check("1.0.21 draft: the Briefing carries its offers as items (labels by code), then Not now; the old offers flag stays",
          ref in refs and out["result"] == "drafted" and [i["label"] for i in p["offer_items"]] == ["Move to 7:45 AM", "Remind me tomorrow 6 PM", "Not now"]
          and p["offers"] is True and "offer_mode" not in p, (out, p.get("offer_items")))
    v = view(k, home, nid, clock[0])
    check("1.0.21 card: the offers in the order of the findings, then Not now last, as choice buttons; no note yet",
          labels(v) == ["Move to 7:45 AM", "Remind me tomorrow 6 PM", "Not now"] and v["actions"][0]["body"] == {"choice": "Move to 7:45 AM"}
          and v["note"] is None, v)
    first = press(k, nid, clock[0], choice="Remind me tomorrow 6 PM")
    made = [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]
    local = datetime.fromtimestamp(made[0]["payload"]["due_at"], UTC) if made else None
    v = view(k, home, nid, clock[0])
    check("1.0.21 tap: one reminder at the exact local time, origin offer; the button leaves and the card says so in words (12-hour)",
          first == "recorded" and len(made) == 1 and made[0]["payload"]["what"] == "Pay the electricity bill" and made[0]["payload"]["kind"] == "reminder"
          and local == datetime(2026, 10, 30, 18, 0, tzinfo=UTC) and made[0]["payload"]["timed"] is True
          and labels(v) == ["Move to 7:45 AM", "Not now"] and v["note"] == "Reminder set for tomorrow 6 PM.", (first, v, local))
    again = press(k, nid, clock[0], choice="Remind me tomorrow 6 PM")
    check("1.0.21 re-tap: unchanged, nothing created twice", again == "unchanged"
          and len([e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]) == 1, again)
    clock[0] += 5 * 60
    moved_now = press(k, nid, clock[0], choice="Move to 7:45 AM")
    gym_now = k.store.get(gym["id"])["payload"]
    v = view(k, home, nid, clock[0])
    check("1.0.21 tap: a move changes only the due time of that reminder and clears its reminded_at; the note says Moved to",
          moved_now == "recorded" and gym_now["due_at"] == DAY + 7 * H + 45 * 60 and gym_now["what"] == "Gym session" and gym_now["reminded_at"] is None
          and v["note"].splitlines() == ["Reminder set for tomorrow 6 PM.", "Moved to tomorrow 7:45 AM."] and labels(v) == [], v)
    check("1.0.21 settled: with nothing left there is no Not now either, and a replay of Not now is unchanged",
          press(k, nid, clock[0], choice="Not now") == "unchanged", None)

    # -- Not now settles every remaining offer, writes nothing else, and the chat line stops ---------------------------------------------------------------
    k, host, clock, home = world()
    gym = commitments.add(k, "chat:gym", kind="reminder", what="Gym session", due_at=DAY + 7 * H, timed=True, now=EVENING - D)
    clock[0] = EVENING + 60
    k.tick()
    pk = k.build_packet("checkin")
    ref = f"commitment:{gym['id']}"
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": [], "findings": [
        {"text": "Move the gym reminder to 7:45?", "category": "connection", "ref": ref, "offer": {"action": "move", "ref": ref, "due": "2026-10-30T07:45"}},
        {"text": "Want a reminder tomorrow evening for the bill?", "category": "connection",
         "offer": {"action": "remind", "what": "Pay the bill", "due": "2026-10-30T18:00"}}]}])[0]
    nid = sent(k, out)
    before = (k.store.get(gym["id"])["version"], len(k.store.query("commitment")))
    history = [{"role": "user", "display_kind": "internal_notification",
                "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{k.store.get(nid)["payload"]["text"]}'}, {"role": "assistant", "content": "Two things."}]
    line = companion.offers_line(k, "bot", "ok thanks", history, clock[0] + 60)
    check("1.0.21 chat line: it lists the offers' exact labels and the id for the tool, asks for one clarify and says not to also create the reminder",
          line and '"Move to 7:45 AM"' in line and '"Remind me tomorrow 6 PM"' in line and nid in line and "value=answered" in line
          and "never also commitment_create" in line and len(line) < companion.BUDGET, line)
    done = press(k, nid, clock[0], choice="Not now")
    v = view(k, home, nid, clock[0])
    check("1.0.21 Not now: it closes all remaining offers, writes nothing else, and the note says so in words",
          done == "recorded" and (k.store.get(gym["id"])["version"], len(k.store.query("commitment"))) == before and labels(v) == []
          and v["note"].splitlines() == ["Okay, leaving that reminder where it is.", "Okay, no reminder tomorrow 6 PM."], v)
    k.store.set_meta(companion.BRIEFING_ANCHORS, {})
    check("1.0.21 chat line: once the card settled every offer the line is gone", companion.offers_line(k, "bot", "ok thanks", history, clock[0] + 120) is None, None)

    # -- the same answer from chat is the same as a card press (records.feedback answered) ---------------------------------------------------------------------------
    k, host, clock, home = world()
    clock[0] = EVENING + 60
    k.tick()
    pk = k.build_packet("checkin")
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": [], "findings": [
        {"text": "Want a reminder tomorrow evening for the bill?", "category": "connection",
         "offer": {"action": "remind", "what": "Pay the bill", "due": "2026-10-30T18:00"}}]}])[0]
    nid = sent(k, out)
    res = records.feedback(k, k.store.get(nid), "answered", now=clock[0], choice="Remind me tomorrow 6 PM")
    res2 = records.feedback(k, k.store.get(nid), "answered", now=clock[0], choice="Remind me tomorrow 6 PM")
    check("1.0.21 chat: answered with a label makes the reminder once (the second is unchanged); the notice never becomes an open model ask",
          res["result"] == "recorded" and res2["result"] == "unchanged"
          and len([e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]) == 1
          and "answer" not in k.store.get(nid)["payload"] and not notifier.open_model_ask(k.store, clock[0]), (res, res2))
    bad = [lambda: records.feedback(k, k.store.get(nid), "answered", now=clock[0], choice="Remind me never"),
           lambda: records.feedback(k, k.store.get(nid), "answered", now=clock[0], note="yes")]
    errors = []
    for call in bad:
        try:
            call()
            errors.append(None)
        except (ValueError, DomainError) as exc:
            errors.append(type(exc).__name__)
    check("1.0.21 chat: a label the notice does not offer, or a free note on a notice with offers, is refused", all(errors), errors)

    # -- a twin made in chat first: no second reminder; the card says so ---------------------------------------------------------------------------------------------
    k, host, clock, home = world()
    commitments.add(k, "chat:bill", kind="reminder", what="Pay the bill", due_at=DAY + 18 * H, timed=True, now=EVENING - H, origin="chat")
    clock[0] = EVENING + 60
    k.tick()
    pk = k.build_packet("checkin")
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": [], "findings": [
        {"text": "Pay the bill?", "category": "connection", "offer": {"action": "remind", "what": "Pay the bill", "due": "2026-10-30T18:00"}},
        {"text": "Water the plants?", "category": "connection", "offer": {"action": "remind", "what": "Water the plants", "due": "2026-10-30T18:00"}}]}])[0]
    check("1.0.21 twin at draft: an offer for a reminder the user already has is dropped, the finding stays, and the result says why",
          out["result"] == "drafted" and out.get("offer") == "dropped" and out["why"] == ["twin"]
          and [i["label"] for i in k.store.get(out["notice"])["payload"]["offer_items"]] == ["Remind me tomorrow 6 PM", "Not now"], out)
    nid = sent(k, out)
    commitments.add(k, "chat:plants", kind="reminder", what="Water the plants", due_at=DAY + 18 * H, timed=True, now=EVENING, origin="chat")  # chat got there first
    check("1.0.21 twin at tap: a reminder made in chat meanwhile is not duplicated, and the note says you already have it",
          press(k, nid, clock[0], choice="Remind me tomorrow 6 PM") == "recorded"
          and not [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]
          and view(k, home, nid, clock[0])["note"] == "You already have this reminder.", view(k, home, nid, clock[0]))

    # -- too late, stale target, authority, forged -----------------------------------------------------------------------------------------------------------------------
    k, host, clock, home = world()
    gym = commitments.add(k, "chat:gym", kind="reminder", what="Gym session", due_at=DAY + 7 * H, timed=True, now=EVENING - D)
    clock[0] = EVENING + 60
    k.tick()
    pk = k.build_packet("checkin")
    ref = f"commitment:{gym['id']}"
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": [], "findings": [
        {"text": "Remind you tonight at 9?", "category": "connection", "offer": {"action": "remind", "what": "Stretch", "due": "2026-10-29T21:30"}},
        {"text": "Move the gym?", "category": "connection", "ref": ref, "offer": {"action": "move", "ref": ref, "due": "2026-10-30T07:45"}}]}])[0]
    nid = sent(k, out)
    check("1.0.21 label: today after 6 PM reads tonight", labels(view(k, home, nid, clock[0]))[0] == "Remind me tonight 9:30 PM", labels(view(k, home, nid, clock[0])))
    late = DAY - 2 * H  # 22:00, past 9:30 PM
    clock[0] = late
    v = view(k, home, nid, late)
    check("1.0.21 too late: an offer whose time has passed has no button and the card names it; the rest stay",
          labels(v) == ["Move to 7:45 AM", "Not now"] and v["note"] == "Too late for the 9:30 PM reminder.", v)
    check("1.0.21 too late: pressing it anyway is refused and writes nothing",
          press(k, nid, late, choice="Remind me tonight 9:30 PM").startswith("Refused") and not [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"], None)
    commitments.close(k, gym["id"], "done", late)
    check("1.0.21 stale target: a move of a reminder that was closed meanwhile is refused with words, not an id",
          "already closed" in press(k, nid, late, choice="Move to 7:45 AM"), press(k, nid, late, choice="Move to 7:45 AM"))
    # an unauthorized session: the notice was posted to a chat the host does not call the user's
    n2 = notifier.draft(k, text="Offers", now=late, upstream_id="gmail:message:o1", extra={"offer_items": offers.labeled([item("remind", "X", late + H)], late, tz, "12h")})
    patch(k.store, n2["id"], "scheduled", reason="test", now=late)
    patch(k.store, n2["id"], "sending", reason="test", payload={"ui_chat": "machine"}, now=late)
    patch(k.store, n2["id"], "sent", reason="test", now=late)
    check("1.0.21 authority: no buttons, and a press is a PermissionError that writes nothing",
          labels(view(k, home, n2["id"], late)) == [] and press(k, n2["id"], late, choice="Remind me tonight 11 PM").startswith("PermissionError")
          and not [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"], None)

    # -- validation: what code refuses (teaching error) or drops ------------------------------------------------------------------------------------------------------
    k, host, clock, home = world()
    commitments.add(k, "chat:z", kind="reminder", what="Zed", due_at=DAY + 9 * H, timed=True, now=EVENING - D)
    zed = next(iter(k.store.query("commitment")))
    zref = f"commitment:{zed['id']}"

    def verdict(offer, refs=(zref,)):
        try:
            got, why = offers.check(k, offer, set(refs), EVENING)
            return "ok" if got else why
        except ValueError as exc:
            return str(exc)

    check("1.0.21 validate: a good remind and a good move are accepted",
          verdict({"action": "remind", "what": "Stretch", "due": "2026-10-30T07:00"}) == "ok" and verdict({"action": "move", "ref": zref, "due": "2026-10-30T10:00"}) == "ok", None)
    cases = {"an action other than remind or move": {"action": "done", "due": "2026-10-30T07:00"},
             "send is not an offer": {"action": "send", "what": "x", "due": "2026-10-30T07:00"},
             "a due in the past": {"action": "remind", "what": "Stretch", "due": "2026-10-29T08:00"},
             "a due more than a year ahead": {"action": "remind", "what": "Stretch", "due": "2028-10-30T07:00"},
             "a due that is not a time": {"action": "remind", "what": "Stretch", "due": "tomorrow evening"},
             "a request sentence as the subject": {"action": "remind", "what": "Remind me to stretch", "due": "2026-10-30T07:00"},
             "a move of a ref the packet did not hold": {"action": "move", "ref": "commitment:other", "due": "2026-10-30T10:00"},
             "a move without a ref": {"action": "move", "due": "2026-10-30T10:00"}}
    bad = {name: verdict(o) for name, o in cases.items()}
    check("1.0.21 validate: each malformed offer is a teaching error that names the field", all(v not in ("ok", None) and "offer" in v for v in bad.values()), bad)
    check("1.0.21 validate: a sensitive subject is dropped (the finding stays); a move of a reminder that is gone is dropped",
          verdict({"action": "remind", "what": "Pick up my medical test results", "due": "2026-10-30T07:00"}) == "sensitive"
          and verdict({"action": "move", "ref": zref, "due": "2026-10-30T10:00"}, refs=(zref,)) == "ok" and (commitments.close(k, zed["id"], "done", EVENING) or True)
          and verdict({"action": "move", "ref": zref, "due": "2026-10-30T10:00"}) == "gone", None)
    dated, _ = offers.check(k, {"action": "remind", "what": "Renew the library card", "due": "2026-10-31"}, set(), EVENING)
    check("1.0.21 validate: an offer with a date alone is date-only at 9 AM (a reminder with no exact time), never a made-up hour",
          dated and dated["args"]["due_at"] == DAY + D + 9 * H and dated["args"]["timed"] is False, dated)

    # -- the bill pack: one remind offer on the reminder item -----------------------------------------------------------------------------------------------------
    def bill_world():
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, "renewals": True, "subscriptions": True, "subscription_discovery": False, "interactive": True, "clock": "12h"})
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        subs.add(k, {"name": "Netflix", "amount": "15.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2026-10-30"}, source="chat", now=T0)
        subs.tick(k, T0)
        bill = next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.SUBSCRIPTIONS_TOPIC)
        checkins.prep_tick(k, T0)
        return k, bill, k.build_packet("checkin", T0)

    text = "Netflix renews tomorrow for USD 15.99 and the card ends 4242 as before. Want a reminder tonight?"
    k, bill, got = bill_world()
    out = k.submit(got["id"], [{"slot_ref": got["items"][0]["ref"], "verdict": "send", "text": text,
                                "offer": {"action": "remind", "what": "Check Netflix", "due": "2026-10-29T20:00"}}], now=T0)[0]
    after = k.store.get(bill["id"])["payload"]
    check("1.0.21 bill pack: the reworded bill holds one remind offer, labeled by code, with Not now; the offers flag is set",
          out["result"] == "prepared" and after["text"] == text and after["offers"] is True
          and [i["label"] for i in after["offer_items"]] == ["Remind me tonight 8 PM", "Not now"], (out, after.get("offer_items")))
    k, bill, got = bill_world()
    out = k.submit(got["id"], [{"slot_ref": got["items"][0]["ref"], "verdict": "send", "text": text,
                                "offer": {"action": "move", "ref": "commitment:x", "due": "2026-10-29T20:00"}}], now=T0)[0]
    check("1.0.21 bill pack: a move offer is refused (remind only), nothing is written and the plain reminder stays",
          "error" in out and "offer.action" in out["error"] and "offer_items" not in k.store.get(bill["id"])["payload"]
          and k.store.get(bill["id"])["payload"]["text"] != text, out)

    # -- words follow the clock; a moved reminder is not moved again; an offer that passed while the run worked drops alone ------------------------------------
    k, host, clock, home = world()
    late_night = DAY - 10 * 60  # 23:50 on the 29th
    made = notifier.draft(k, text="Offers", now=late_night, upstream_id="gmail:message:w1",
                          extra={"offer_items": offers.labeled([item("remind", "Pay the bill", DAY + 18 * H), item("remind", "Pack", DAY + 20 * H)], late_night, tz, "12h")})
    patch(k.store, made["id"], "scheduled", reason="test", now=late_night)
    patch(k.store, made["id"], "sending", reason="test", payload={"ui_chat": "bot"}, now=late_night)
    patch(k.store, made["id"], "sent", reason="test", now=late_night)
    stored = [i["label"] for i in k.store.get(made["id"])["payload"]["offer_items"]]
    seen = view(k, home, made["id"], DAY + 10 * 60)
    check("1.0.21 words follow the clock: delivered at 23:50 as tomorrow, read at 00:10 it says tonight; a press still sends the stored label",
          stored[:2] == ["Remind me tomorrow 6 PM", "Remind me tomorrow 8 PM"] and labels(seen)[:2] == ["Remind me tonight 6 PM", "Remind me tonight 8 PM"]
          and [a["body"]["choice"] for a in seen["actions"][:2]] == stored[:2], (stored, labels(seen)))
    clock[0] = DAY + 10 * 60
    check("1.0.21 words follow the clock: the stored label still presses", press(k, made["id"], DAY + 10 * 60, choice=stored[0]) == "recorded", None)
    gym = commitments.add(k, "chat:gym2", kind="reminder", what="Gym session", due_at=DAY + 7 * H, timed=True, now=EVENING - D)
    mv, _ = offers.check(k, {"action": "move", "ref": f"commitment:{gym['id']}", "due": "2026-10-30T07:45"}, {f"commitment:{gym['id']}"}, EVENING)
    made = notifier.draft(k, text="Move", now=EVENING, upstream_id="gmail:message:s1", extra={"offer_items": offers.labeled([mv], EVENING, tz, "12h")})
    patch(k.store, made["id"], "scheduled", reason="test", now=EVENING)
    patch(k.store, made["id"], "sending", reason="test", payload={"ui_chat": "bot"}, now=EVENING)
    patch(k.store, made["id"], "sent", reason="test", now=EVENING)
    commitments.update(k, gym["id"], due_at=DAY + 9 * H, timed=True, now=EVENING + 60)  # the user moved it themselves
    before = k.store.get(gym["id"])["version"]
    out = press(k, made["id"], EVENING + 120, choice="Move to 7:45 AM")
    check("1.0.21 a reminder that changed since the offer is not moved again: a human refusal and no write",
          out == "Refused: That reminder has already changed." and k.store.get(gym["id"])["version"] == before
          and not k.store.get(made["id"])["payload"].get("taken"), out)
    just_now, why = offers.check(k, {"action": "remind", "what": "Stretch", "due": f"{datetime.fromtimestamp(EVENING - 60, tz):%Y-%m-%dT%H:%M}"}, set(), EVENING)
    k, host, clock, home = world()
    clock[0] = EVENING + 2 * 60
    k.tick()
    pk = k.build_packet("checkin")
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": [], "findings": [
        {"text": "Want a reminder in a minute?", "category": "connection", "offer": {"action": "remind", "what": "Stretch", "due": f"{datetime.fromtimestamp(EVENING - 60, tz):%Y-%m-%dT%H:%M}"}}]}])[0]
    check("1.0.21 an offer whose time passed while the run worked drops alone: the Briefing is drafted without it and the result says why",
          just_now is None and why == "passed" and out["result"] == "drafted" and out.get("offer") == "dropped" and out["why"] == ["passed"]
          and "offer_items" not in k.store.get(out["notice"])["payload"], (why, out))

    # -- schema, forget, no regression ---------------------------------------------------------------------------------------------------------------------------------
    props = packets.SCHEMAS["checkin"]["properties"]
    check("1.0.21 schema: the checkin schema gets one optional `offer` (finding and reminder), remind or move; the schema count and Not now are code's",
          props["findings"]["items"]["properties"]["offer"]["properties"]["action"]["enum"] == ["remind", "move"] and "offer" in props
          and "offer" not in packets.SCHEMAS["checkin"]["required"] and len(packets.SCHEMAS) == 12, None)
    check("1.0.21 forget: offer items and what was taken are blanked with the notice's words (TEXTLESS)",
          recheck.TEXTLESS["offer_items"] is None and recheck.TEXTLESS["taken"] is None, None)
    k, host, clock, home = world()
    clock[0] = EVENING + 60
    k.tick()
    pk = k.build_packet("checkin")
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": [], "findings": [
        {"text": "Want a reminder tomorrow evening for the bill?", "category": "connection", "offer": {"action": "remind", "what": "Pay the bill", "due": "2026-10-30T18:00"}}]}])[0]
    nid = sent(k, out)
    with k.store.atomic():
        recheck.forget_notices(k, [k.store.get(nid)], clock[0])
    v = view(k, home, nid, clock[0])
    check("1.0.21 forget: the card of a forgotten Briefing has no buttons and no words, and the offers are gone",
          v["forgotten"] is True and v["actions"] == [] and k.store.get(nid)["payload"]["offer_items"] is None, v)
    k, host, clock, home = world()
    clock[0] = EVENING + 60
    k.tick()
    pk = k.build_packet("checkin")
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": [], "findings": [
        {"text": "A plain finding that ends in a question. Want a reminder?", "category": "connection"}]}])[0]
    nid = sent(k, out)
    q = k.store.get(nid)["payload"]
    v = view(k, home, nid, clock[0])
    check("1.0.21 no regression: a Briefing without an offer has no offer items, no taken, no note and no buttons; its chat line is the old one",
          "offer_items" not in q and "taken" not in q and v["actions"] == [] and v["note"] is None and "offer" not in out
          and companion.offers_line(k, "bot", "ok", [{"role": "user", "display_kind": "internal_notification",
                                                       "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{q["text"]}'}], clock[0] + 60) == companion.BRIEFING_OFFERS, v)
    check("1.0.21 prompt: the Briefing job prompt stays within 15 lines, still never offers to send, book or pay, and names the offer",
          len((ROOT / "prompts" / "jobs" / "checkin.md").read_text(encoding="utf-8").splitlines()) <= 15
          and "never offer to send, book or pay" in (ROOT / "prompts" / "jobs" / "checkin.md").read_text(encoding="utf-8")
          and "`offer`" in (ROOT / "prompts" / "jobs" / "checkin.md").read_text(encoding="utf-8"), None)
    return k
