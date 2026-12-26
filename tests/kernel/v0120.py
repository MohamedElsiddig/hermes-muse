"""Kernel acceptance part: 1.0.20 (routines: repeat and hour habits the code spots in the user's own reminders, one offer a week, a no is final, two
no's pause for 30 days, a learned hour only after a yes, Reset learning, the `routines` switch). Synthetic data only; the clock is fixed and the rows are
dated relative to it."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0120(base):
    from hermes_muse.kernel import cards, claims, commitments, routines, suggestions
    from hermes_muse.kernel.common import one

    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()  # a Thursday
    n = [0]

    def world(prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        clock = [day + 7 * H]
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        home = make_home(base / f"w{n[0]}", {"start_hour": 6, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None,
                                             "daily_max": None, "interactive": False, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), clock

    def at(y, m, d, hour=9):
        return datetime(y, m, d, hour, tzinfo=UTC).timestamp()

    def rows(k, what, dues, *, timed=False, **extra):
        for i, due in enumerate(dues):
            commitments.add(k, f"chat:{what}:{i}", kind="reminder", what=what, due_at=due, timed=timed, now=due - 2 * D, **extra)

    def offers(k, state=None):
        return [e for e in k.store.query("suggestion", **({"state": state} if state else {})) if e["payload"].get("kind") == "routine"]

    def rent(k):
        rows(k, "Pay rent", [at(2026, 9, 1), at(2026, 10, 1), at(2026, 11, 1)])

    def advance(k, clock, days):
        clock[0] += days * D
        k.tick()

    # -- the repeat offer, end to end ---------------------------------------------------------------
    k, clock = world()
    rent(k)
    k.tick()
    k.tick()
    pending = offers(k, "pending")
    notice = one(k.store, "notice", f"suggestion:{pending[0]['id']}") if pending else None
    text = notifier.text_of(notice["payload"]) if notice else ""
    check("routines: three monthly rent reminders become one routine offer, in plain words with the thing and the rhythm",
          len(pending) == 1 and pending[0]["natural_key"].startswith("suggest:routine:") and len(pending[0]["natural_key"]) == len("suggest:routine:") + 24
          and notice["state"] in notifier.LIVE and notice["payload"]["topic"] == notifier.COMMITMENT_SUGGESTION_TOPIC
          and 'Pay rent' in text and 'monthly' in text and '1st' in text and text.endswith("Want me to make it monthly?"), text)
    check("routines: the offer text has no id, label, field name or typed-reply instruction",
          not re.search(r"suggest|routine|repeat|payload|kind|\bid\b|yes or no|reply", text, re.I) and pending[0]["id"] not in text and pending[0]["natural_key"] not in text
          and "reply" not in notifier.message([notice], media_ok=True).lower().split("pay rent")[1], text)
    buttons = [b["label"] for b in cards._offered(k.store, notice["payload"])]
    check("routines: the card has Yes and No buttons", buttons[:2] == ["Yes", "No"], buttons)
    check("routines: the chat line asks with native choices and never shows the id to the user",
          "clarify" in hooks.suggestion_line(suggestions.live_pending(k)[0], k.tz()) and "monthly" in hooks.suggestion_line(suggestions.live_pending(k)[0], k.tz()), None)
    k.tick()
    check("routines: a second tick the same day does not make a second offer", len(offers(k)) == 1, len(offers(k)))
    records.feedback(k, pending[0], "useful", now=clock[0])
    made = [c for c in k.store.query("commitment", state="open") if c["payload"].get("repeat")]
    series = made[0]["payload"] if made else {}
    check("routines: yes makes one repeating reminder on the 1st at the same time of day, next on the 1st of December",
          len(made) == 1 and series["what"] == "Pay rent" and series["repeat"]["every"] == "month" and series["repeat"]["day"] == 1
          and series["due_at"] == at(2026, 12, 1) and series["repeat"]["at"] == "09:00" and series["kind"] == "reminder"
          and one(k.store, "suggestion", pending[0]["natural_key"])["state"] == "accepted", series)
    advance(k, clock, 40)
    check("routines: an accepted pattern is a series now, so it is never offered again", not offers(k, "pending"), len(offers(k)))

    # -- yes on a pattern that has an open future reminder: that one becomes the series ----------------
    k, clock = world()
    rent(k)
    for c in k.store.query("commitment"):
        commitments.close(k, c["id"], "done", clock[0])
    nxt = commitments.add(k, "chat:rent:next", kind="reminder", what="Pay rent", due_at=at(2026, 12, 1), now=day)
    k.tick(); k.tick()
    offer = offers(k, "pending")[0]
    records.feedback(k, offer, "useful", now=clock[0])
    open_rows = [c for c in k.store.query("commitment", state="open") if c["payload"]["what"] == "Pay rent"]
    check("routines: yes with an open future reminder turns that reminder into the series, no second row",
          len(open_rows) == 1 and open_rows[0]["id"] == nxt["id"] and open_rows[0]["payload"]["repeat"]["every"] == "month", [c["payload"].get("repeat") for c in open_rows])

    # -- the other rhythms and the near-misses -------------------------------------------------------
    k, clock = world()
    rows(k, "Water the plants", [at(2026, 10, 19), at(2026, 10, 26), at(2026, 11, 2)])
    rows(k, "Change the filter", [at(2026, 10, 8), at(2026, 10, 22), at(2026, 11, 5)])
    rows(k, "Call the garage", [at(2026, 10, 2), at(2026, 10, 14), at(2026, 11, 15)])     # gaps 12 and 32 days: no rhythm
    rows(k, "Send the form", [at(2026, 10, 12), at(2026, 11, 2)])                           # only two
    found = {f["what"]: f["repeat"] for f in routines.repeats(k, clock[0])}
    check("routines: weekly and every-N-days rhythms are found; no rhythm, two rows and an old habit are not",
          found == {"Water the plants": {"every": "week"}, "Change the filter": {"every": "days", "n": 14}}, found)
    k2, clock2 = world()
    rows(k2, "Pay the club", [at(2026, 9, 1), at(2026, 10, 1)])
    commitments.add(k2, "chat:club:2", kind="reminder", what="Pay the club", due_at=at(2026, 11, 1), now=day,
                    extra=commitments.extras({"repeat": "month"}, at(2026, 11, 1), k2.tz()))
    rows(k2, "Old habit", [at(2026, 5, 1), at(2026, 6, 1), at(2026, 7, 1)])
    check("routines: a reminder that is already a series, or whose habit stopped long ago, is not offered", routines.repeats(k2, clock2[0]) == [], routines.repeats(k2, clock2[0]))
    k3, clock3 = world()
    forgotten = [commitments.add(k3, f"chat:f:{i}", kind="reminder", what="Pay the vet", due_at=due, now=due - D)
                 for i, due in enumerate([at(2026, 9, 1), at(2026, 10, 1), at(2026, 11, 1)])]
    records.forget(k3, forgotten[0], now=clock3[0])
    check("routines: a forgotten reminder does not count toward a habit", routines.repeats(k3, clock3[0]) == [], routines.repeats(k3, clock3[0]))
    check("routines: a sensitive subject is never offered", claims.sensitive("Pay the therapist") and
          (lambda kk: (rows(kk, "Pay the therapist", [at(2026, 9, 1), at(2026, 10, 1), at(2026, 11, 1)]), routines.repeats(kk, clock3[0]))[1] == [])(world()[0]), None)

    # -- at most one offer a week; a no is final; two no's pause for 30 days -------------------------
    k, clock = world()
    rows(k, "Water the plants", [at(2026, 10, 19), at(2026, 10, 26), at(2026, 11, 2)])
    rows(k, "Change the filter", [at(2026, 10, 8), at(2026, 10, 22), at(2026, 11, 5)])
    rent(k)
    k.tick()
    first = offers(k)
    check("routines: only one offer is made even with three habits waiting (the most repeated first)",
          len(first) == 1 and first[0]["payload"]["what"] == "Change the filter", [e["payload"].get("what") for e in first])
    advance(k, clock, 3)
    check("routines: no second offer inside a week", len(offers(k)) == 1, len(offers(k)))
    records.feedback(k, first[0], "not_useful", now=clock[0])
    advance(k, clock, 5)
    second = offers(k, "pending")
    check("routines: a week after the first offer the next habit is offered; the declined one is never offered again",
          len(second) == 1 and second[0]["payload"]["what"] != first[0]["payload"]["what"] and len(offers(k)) == 2, [e["payload"].get("what") for e in offers(k)])
    records.feedback(k, second[0], "stop", now=clock[0])
    check("routines: two no's in 30 days pause routine offers for 30 days", (k.store.meta("routines") or {}).get("paused_until") == clock[0] + 30 * D, k.store.meta("routines"))
    rows(k, "Take out the bins", [at(2026, 10, 22), at(2026, 10, 29), at(2026, 11, 5)])
    advance(k, clock, 9)
    check("routines: nothing is offered while paused", len(offers(k)) == 2, len(offers(k)))
    advance(k, clock, 25)
    check("routines: offers resume once the pause is over", len(offers(k, "pending")) == 1 and len(offers(k)) == 3, len(offers(k)))

    # -- forgetting the reminder removes its pending offer -------------------------------------------
    k, clock = world()
    rent(k)
    k.tick(); k.tick()
    rid = next(e for e in k.store.query("commitment") if e["payload"]["what"] == "Pay rent")
    records.forget(k, rid, now=clock[0])
    check("routines: forgetting one of the reminders forgets the pending offer made from it",
          not offers(k, "pending") and offers(k)[0]["payload"].get("forgotten") and not offers(k)[0]["payload"].get("what"), [e["payload"] for e in offers(k)])

    # -- the switches ---------------------------------------------------------------------------------
    for prefs in ({"routines": False}, {"proactive": False}):
        k, clock = world(prefs)
        rent(k)
        k.tick(); k.tick()
        check(f"routines: {list(prefs)[0]}: false means no offer at all", not offers(k), prefs)
    k, clock = world()
    rent(k)
    k.tick()
    k.tick()
    common_update = __import__("hermes_muse.kernel.preferences", fromlist=["update"])
    snap = common_update.snapshot(k.home)
    common_update.update(k.home, {"routines": False}, expected_revision=snap["revision"])
    k.tick(); k.tick()
    check("routines: switching it off after an offer was made stops the question being sent",
          not any(n["state"] in notifier.LIVE for n in k.store.query("notice") if n["payload"].get("topic") == notifier.COMMITMENT_SUGGESTION_TOPIC)
          and not suggestions.live_pending(k), [n["state"] for n in k.store.query("notice")])

    # -- the hour habit ---------------------------------------------------------------------------------
    k, clock = world()
    moved = []
    for i, hour in enumerate((18, 18, 19)):
        c = commitments.add(k, f"chat:h:{i}", kind="reminder", what=f"Synthetic errand {i}", due_at=at(2026, 11, 20 + i, 9), now=day)
        commitments.update(k, c["id"], due_at=at(2026, 11, 20 + i, hour), timed=True, now=day + 6 * H + i)
        moved.append(c["id"])
    check("routines: a date-only reminder moved to a time is remembered by id and hour only",
          sorted(m["hour"] for m in k.store.meta("due_moves")) == [18, 18, 19] and all(set(m) == {"at", "id", "hour"} for m in k.store.meta("due_moves")), k.store.meta("due_moves"))
    plain = commitments.add(k, "chat:t", kind="reminder", what="Timed already", due_at=at(2026, 11, 25, 15), timed=True, now=day)
    commitments.update(k, plain["id"], due_at=at(2026, 11, 25, 17), timed=True, now=day + 6 * H)
    check("routines: moving a reminder that already had a time is not a habit signal", len(k.store.meta("due_moves")) == 3, len(k.store.meta("due_moves")))
    k.tick(); k.tick()
    pending = offers(k, "pending")
    notice = one(k.store, "notice", f"suggestion:{pending[0]['id']}") if pending else None
    text = notifier.text_of(notice["payload"]) if notice else ""
    check("routines: three moves to about the same hour become one offer in plain words", len(pending) == 1 and pending[0]["payload"]["hour"] == 18
          and text == "You keep moving your date-only reminders to around 18:00. Want them to come at 18:00 from now on?"
          and [b["label"] for b in cards._offered(k.store, notice["payload"])][:2] == ["Yes", "No"], text)
    midnight = at(2026, 12, 3, 0)
    check("routines: until the user says yes a date-only reminder still comes at 09:00",
          commitments.settle(midnight, "2026-12-03T00:00", k.tz(), "", commitments.learned_hour(k)) == (at(2026, 12, 3, 9), False)
          and commitments.learned_hour(k) is None, None)
    records.feedback(k, pending[0], "useful", now=clock[0])
    check("routines: after yes, a reminder with a date and no time takes the learned hour; one with a time keeps it",
          commitments.learned_hour(k) == 18
          and commitments.settle(midnight, "2026-12-03T00:00", k.tz(), "", 18) == (at(2026, 12, 3, 18), False)
          and commitments.settle(at(2026, 12, 3, 0), "2026-12-03", k.tz(), "", commitments.learned_hour(k)) == (at(2026, 12, 3, 18), False)
          and commitments.settle(at(2026, 12, 3, 14), "2026-12-03T14:00", k.tz(), "", commitments.learned_hour(k)) == (at(2026, 12, 3, 14), True)
          and Surface_status_hour(k) == 18, k.store.meta("reminder_hour"))
    advance(k, clock, 40)
    check("routines: the same hour is not offered again", len(offers(k)) == 1, len(offers(k)))
    records.reset_learning(k)
    check("routines: Reset learning forgets the learned hour, the moves and any pause",
          commitments.learned_hour(k) is None and not k.store.meta("due_moves") and not k.store.meta("routines"), None)

    # -- the chat path uses the learned hour too (one place: settle) -----------------------------------------
    k, clock = world()
    k.store.set_meta("reminder_hour", {"hour": 18, "at": clock[0], "suggestion": "x"})
    intake_due = intake._parse_due(k, "2026-12-03", clock[0])
    check("routines: intake's date-only due goes through the same settle, so the learned hour applies there", commitments.settle(intake_due, "2026-12-03", k.tz(), "", commitments.learned_hour(k))[0] == at(2026, 12, 3, 18), None)

    # -- review fixes: snoozes, dropped rows, span, duplicates, forgetting, reset, waking window ------------------
    def move(k, clock, name, i, to_day, hour, *, now=None):
        c = commitments.add(k, f"chat:{name}:{i}", kind="reminder", what=f"{name} {i}", due_at=at(2026, 11, to_day, 9), now=day)
        commitments.update(k, c["id"], due_at=at(2026, 11, to_day, hour), timed=True, now=now or clock[0])

    k, clock = world()
    for i in range(3):  # "Snooze 1 hour": the same day, under two hours ahead
        move(k, clock, "Snz", i, 5, 8)
    far = commitments.add(k, "chat:far", kind="reminder", what="Far", due_at=at(2026, 11, 12, 9), now=day)
    commitments.update(k, far["id"], due_at=at(2026, 11, 13, 18), timed=True, now=clock[0])  # another day is no habit either
    k.tick(); k.tick()
    check("routines fix: snoozes and moves to another day leave no trace and make no hour offer", not k.store.meta("due_moves") and not offers(k), k.store.meta("due_moves"))
    k, clock = world({"routines": False})
    move(k, clock, "Off", 0, 20, 18, now=clock[0])
    check("routines fix: with the switch off nothing is recorded", not k.store.meta("due_moves"), k.store.meta("due_moves"))

    k, clock = world()
    gym = [commitments.add(k, f"chat:gym:{i}", kind="reminder", what="Gym", due_at=due, now=due - D) for i, due in enumerate([at(2026, 11, 2), at(2026, 11, 4), at(2026, 11, 6)])]
    for c in gym:
        commitments.close(k, c["id"], "dropped", clock[0])
    rows(k, "Walk", [at(2026, 11, 1), at(2026, 11, 3), at(2026, 11, 5)])
    check("routines fix: dropped reminders and a few close days that were never finished are no habit", routines.repeats(k, clock[0]) == [], routines.repeats(k, clock[0]))
    for c in k.store.query("commitment"):
        if c["payload"]["what"] == "Walk":
            commitments.close(k, c["id"], "done", clock[0])
    check("routines fix: the same days finished three times are a habit", [f["what"] for f in routines.repeats(k, clock[0])] == ["Walk"], routines.repeats(k, clock[0]))
    k, clock = world()
    rows(k, "Long weekly", [at(2026, 9, d) for d in (7, 14, 21, 28)] + [at(2026, 10, d) for d in (5, 12, 19, 26)] + [at(2026, 11, 2)])
    check("routines fix: times counts the rhythm window, not every row", routines.repeats(k, clock[0])[0]["times"] == 6, routines.repeats(k, clock[0]))

    k, clock = world()
    rent(k)
    k.tick(); k.tick()
    offer = offers(k, "pending")[0]
    commitments.add(k, "chat:rent:series", kind="reminder", what="pay  RENT", due_at=at(2026, 12, 1), now=day,
                    extra=commitments.extras({"repeat": "month"}, at(2026, 12, 1), k.tz()))
    records.feedback(k, offer, "useful", now=clock[0])
    again = one(k.store, "suggestion", offer["natural_key"])
    check("routines fix: yes when the reminder is already a series dismisses the offer as a duplicate, no second series",
          again["state"] == "dismissed" and again["payload"]["reason"] == "duplicate_commitment"
          and len([c for c in k.store.query("commitment", state="open") if c["payload"].get("repeat")]) == 1, again["payload"])

    k, clock = world()
    rent(k)
    k.tick(); k.tick()
    offer = offers(k, "pending")[0]
    records.feedback(k, offer, "useful", now=clock[0])
    sent_id = f"suggestion:{offer['id']}"
    source = next(c for c in k.store.query("commitment") if c["payload"]["what"] == "Pay rent" and not c["payload"].get("repeat"))
    records.forget(k, source, now=clock[0])
    gone = one(k.store, "suggestion", offer["natural_key"])
    notes = [n for n in k.store.query("notice") if sent_id in (n["payload"].get("evidence") or ())]
    check("routines fix: forgetting a reminder blanks its routine offer even after it was accepted, and the question's text",
          gone["payload"]["forgotten"] and not gone["payload"]["what"] and not gone["payload"]["title"]
          and notes and all(not notifier.text_of(n["payload"]) for n in notes), [n["payload"].get("text") for n in notes])

    def hour_world(start=6):
        kk, cl = world({"start_hour": start})
        for i, h in enumerate((18, 18, 19)):
            move(kk, cl, "Hr", i, 20 + i, h)
        return kk, cl
    k, clock = hour_world()
    k.tick(); k.tick()
    offer = offers(k, "pending")[0]
    records.feedback(k, offer, "useful", now=clock[0])
    records.reset_learning(k)
    for i, h in enumerate((18, 18, 19)):
        move(k, clock, "Hr", 10 + i, 20 + i, h)
    advance(k, clock, 8)
    check("routines fix: an hour accepted and then reset can be offered again", len(offers(k, "pending")) == 1 and len(offers(k)) == 2
          and offers(k, "pending")[0]["natural_key"] != offer["natural_key"], len(offers(k)))
    records.feedback(k, offers(k, "pending")[0], "not_useful", now=clock[0])
    for i, h in enumerate((18, 18, 19)):
        move(k, clock, "Hr", 20 + i, 25 + i, h)
    advance(k, clock, 8)
    check("routines fix: a declined hour is still never offered again", len(offers(k)) == 2, len(offers(k)))
    k, clock = hour_world(start=19)  # waking window opens at 19:00: 18:00 is outside it
    k.tick(); k.tick()
    check("routines fix: an hour outside the waking window is not offered", not offers(k), k.store.meta("due_moves"))
    return k


def Surface_status_hour(k):
    from hermes_muse.surface import Surface
    return Surface(k).status()["reminder_hour"]
