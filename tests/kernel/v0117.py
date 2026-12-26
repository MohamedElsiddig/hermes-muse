"""Kernel acceptance part: 1.0.17 (the morning and evening Briefing connect the day: context.day, hints and the user's own messages, findings
without ids that end in an offer, hint_stats offered/cited/acted, button-first offers, ponder with the day minus what the Briefing said).
Synthetic data only; every time is relative to the test clock."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0117(base):
    from hermes_muse.kernel import checkins, commitments, companion, day, packets, records

    n = [0]
    DAY = datetime(2026, 10, 30, tzinfo=UTC).timestamp()  # tomorrow as seen from T0 (a Thursday)
    EVENING = DAY - 3 * H - 10 * 60  # 20:50 the evening before, inside the 20:45 slot's 20-minute wait

    def world(prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        clock = [EVENING]
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "travel": True, "renewals": True, "calendar_guard": True, "subscription_discovery": False, "briefing": True,
                                             "briefing_evening": "20:45", "briefing_live": True, "interactive": False, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host, clock

    def see(k, source, items, at):
        pk = k.build_packet("patrol", at)
        k.observe(pk["id"], source, items, now=at)
        k.submit(pk["id"], [], at)

    def trip(uid, title, kind, at):
        return {"title": title, "upstream_id": uid, "dated": {"type": kind, "at": at}}

    def seed(k):
        """A late return flight tomorrow night, an early meeting the morning after, and a bill falling due while away."""
        bill = commitments.add(k, "chat:bill", what="Pay the electricity bill", due_at=DAY + 14 * H, timed=True, now=EVENING - D)
        see(k, "mail:work", [trip("t1", "Flight to Lisbon", "departure", DAY + 7 * H), trip("t2", "Flight home", "return", DAY + 23 * H + 40 * 60)], EVENING)
        see(k, "calendar:work", [{"title": "Team standup", "upstream_id": "m1@r", "event": {"id": "m1", "start": DAY + D + 8 * H + 30 * 60, "end": DAY + D + 9 * H,
                                                                                            "attendees": 3, "external": 1, "response": "accepted"}}], EVENING)
        return bill

    def packet(k, clock):
        clock[0] = EVENING + 2 * 60
        k.tick()
        got = k.build_packet("checkin")
        return got, (got["items"][0] if got["items"] else None)

    def answer(k, pk, item, findings):
        return k.submit(pk["id"], [{"slot_ref": item["ref"], "verdict": "send", "findings": findings, "sources": ["calendar:work"]}])[0]

    def evening_notice(k):
        return next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC and e["payload"].get("briefing") == "evening")

    # -- the synthetic day, end to end -------------------------------------------------------------------------------------------------------
    k, host, clock = world()
    bill = seed(k)
    host.add("chat", "user", "I land late tomorrow night and I have the standup right after", EVENING - 2 * H)
    pk, item = packet(k, clock)
    ctx = pk["context"]
    rules = {h["rule"]: h for h in ctx.get("hints", ())}
    refs = {r["ref"] for r in ctx.get("day", ())}
    check("1.0.17 packet: the evening Briefing carries the day (tomorrow to the day after at noon), the hints and the user's own recent message",
          item and item["slot"] == "evening" and {"short_night", "away"} <= set(rules) and refs and all(set(h["refs"]) <= refs for h in ctx["hints"])
          and any("standup" in r["title"].casefold() for r in ctx["day"]) and ctx["recent_user_messages"][0]["text"].startswith("I land late"),
          (item, sorted(rules), [r["title"] for r in ctx.get("day", ())]))
    check("1.0.17 packet: the item names the hint rules it carried and the first offer counts them as offered",
          set(item["hint_rules"]) == set(rules) and all(k.store.meta("hint_stats")[r]["offered"] == 1 for r in rules), k.store.meta("hint_stats"))
    sample = {"day": ctx["day"], "hints": [{x: h[x] for x in ("rule", "says")} for h in ctx["hints"]]}
    ride = next(r["ref"] for r in ctx["day"] if r["kind"] == "return")
    due = f"commitment:{bill['id']}"
    plain = [{"text": "Your flight lands at 23:40 and the standup is at 08:30 the next morning, which makes for a short night. Want me to put a reminder in "
                      "for tomorrow evening to pack and sleep early?", "category": "connection", "ref": ride},
             {"text": "The electricity bill is due tomorrow afternoon while you are away. Shall I remind you tonight, before you leave?",
              "category": "connection", "ref": due}]
    out = answer(k, pk, item, plain)
    note = evening_notice(k)
    text = note["payload"]["text"]
    bare = [x for x in (*refs, *rules, "in_brief", "briefing:") if x in text and (":" in x or "_" in x)]
    check("1.0.17 notice: the Briefing is drafted with both findings in plain words, ending in offers, and holds no id, ref or rule name",
          out.get("result") == "drafted" and "short night" in text and "?" in text and not bare and not re.search(r"[0-9a-f]{12,}", text), (out, text, bare))
    check("1.0.17 notice: it is marked as holding offers and remembers which hint rules it cited; hint_stats counts them as cited",
          note["payload"].get("offers") is True and set(note["payload"]["hint_rules"]) >= {"short_night", "away"} and due in note["payload"]["hint_rules"]["away"]
          and all(k.store.meta("hint_stats")[r]["cited"] == 1 for r in ("short_night", "away")), (note["payload"].get("hint_rules"), k.store.meta("hint_stats")))
    kept = k.store.get(pk["id"])["payload"]["context"]
    check("1.0.17 clip: once answered the packet keeps no title, hint line or message of the user",
          "hints" not in kept and "recent_user_messages" not in kept and all(set(r) == {"ref"} for r in kept["day"]), kept)

    # -- what code refuses, and what forget reaches ----------------------------------------------------------------------------------------------
    check("1.0.17 words: a finding that names an id or a rule name is refused with a teaching error",
          bool(checkins.plumbing(f"Your {due} falls then", refs, ctx["hints"])) and bool(checkins.plumbing("a short_night ahead", refs, ctx["hints"]))
          and not checkins.plumbing("a short night and a tight turnaround", refs, ctx["hints"]), None)
    k2, host2, clock2 = world()
    seed(k2)
    pk2, item2 = packet(k2, clock2)
    bad = answer(k2, pk2, item2, [{"text": "Hint short_night says you sleep little. Want a reminder?", "category": "connection"}])
    check("1.0.17 words: submit refuses it and nothing is drafted", "error" in bad and "plain words" in bad["error"]
          and not [e for e in k2.store.query("notice") if e["payload"].get("briefing") == "evening"], bad)
    k3, host3, clock3 = world()
    seed(k3)
    pk3, _ = packet(k3, clock3)
    c = next(e for e in k3.store.query("commitment"))

    records.forget(k3, c, now=clock3[0])
    after = k3.store.get(pk3["id"])["payload"]["context"]
    check("1.0.17 forget: a forgotten commitment leaves the day rows and the hints of an issued packet, and its id is remembered as gone",
          not any(r["ref"] == f"commitment:{c['id']}" for r in after.get("day", ())) and not any(f"commitment:{c['id']}" in h["refs"] for h in after.get("hints", ()))
          and f"commitment:{c['id']}" in after.get("gone", ()), after.get("gone"))

    # -- acted: the user moved a cited reminder within a day of the delivery -----------------------------------------------------------------------
    clock[0] = EVENING + 10 * 60
    for e in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-17", clock[0]):
        notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, clock[0])
    sent = k.store.get(note["id"])
    check("1.0.17 acted setup: the Briefing went out", sent["state"] == "sent", sent["state"])
    commitments.update(k, bill["id"], due_at=DAY + 16 * H, timed=True, now=clock[0] + H)
    commitments.update(k, bill["id"], due_at=DAY + 17 * H, timed=True, now=clock[0] + 2 * H)
    stats = k.store.meta("hint_stats")
    check("1.0.17 acted: changing a cited reminder counts once for the hints that cited it (`away`), not for the one that did not",
          stats["away"]["acted"] == 1 and "acted" not in stats["short_night"], stats)
    check("1.0.17 acted: a change a day later counts for nothing",
          (commitments.update(k, bill["id"], due_at=DAY + 18 * H, timed=True, now=clock[0] + 2 * D), k.store.meta("hint_stats")["away"]["acted"] == 1)[1], None)

    # -- buttons: the first own turn after a Briefing with offers ----------------------------------------------------------------------------------
    body = text
    history = [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{body}'},
               {"role": "assistant", "content": "Two things for tomorrow."}]
    line = companion.offers_line(k, "chat", "ok thanks", history, clock[0] + 20 * 60)
    check("1.0.17 buttons: the next own turn gets a line that tells the model to put the offers with the native clarify tool, never as typed choices",
          line and "clarify" in line and "never write choices as text" in line and "yes or no" not in line.casefold(), line)
    check("1.0.17 buttons: a turn that does not follow a delivery, or follows one without offers, gets none",
          companion.offers_line(k, "chat", "ok thanks", [], clock[0]) is None, None)
    prompt = (ROOT / "prompts" / "jobs" / "checkin.md").read_text(encoding="utf-8")
    check("1.0.17 buttons: the Briefing prompt asks for offers a button can settle, never to send, book or pay, and stays within 15 lines",
          "a button can settle" in prompt and "never offer to send, book or pay" in prompt and len(prompt.splitlines()) <= 15, len(prompt.splitlines()))

    # -- unchanged: a quiet day, midday, and the veil --------------------------------------------------------------------------------------------------
    kq, hq, cq = world()
    pq, iq = packet(kq, cq)
    hq.add("chat", "user", "Something I said tonight", EVENING - H)
    pq, iq = packet(kq, cq)
    check("1.0.17 regression: with an empty day the evening packet holds none of the new keys, even when the user spoke (messages only help connect something)",
          not ({"day", "hints", "recent_user_messages"} & set(pq.get("context") or {})) and (iq is None or "hint_rules" not in iq), pq.get("context"))
    km, hm, cm = world({"briefing_midday": "13:00"})
    seed(km)
    cm[0] = DAY - 11 * H + 5 * 60  # 13:05; a midday slot has no day, hints or messages
    km.tick()
    got = km.build_packet("checkin")
    check("1.0.17 regression: a midday Briefing is as it was (no day, hints or messages)",
          not got["items"] or (got["items"][0]["slot"] == "midday" and not ({"day", "hints", "recent_user_messages"} & set(got["context"]))), got.get("context", {}).keys())
    kv, hv, cv = world()
    (kv.home / "muse" / "memory" / "people").mkdir(parents=True)
    (kv.home / "muse" / "memory" / "people" / "secretia.md").write_text("# Secretia\n\nSensitive: yes\n", encoding="utf-8")
    hv.add("chat", "user", "Lunch with Secretia on Friday", EVENING - H)
    hv.add("chat", "user", "Book nothing", EVENING - H + 60)
    check("1.0.17 veil: one message naming a Sensitive person drops all of the user's recent messages from the Briefing",
          checkins.recent(kv, EVENING) == [], checkins.recent(kv, EVENING))
    hv.rows.clear()
    hv.add("chat", "user", "Pack the blue suitcase", EVENING - H)
    check("1.0.17 veil: without one they are kept", [m["text"] for m in checkins.recent(kv, EVENING)] == ["Pack the blue suitcase"], None)

    # -- forget a message: it leaves a morning packet's recent messages ---------------------------------------------------------------------------------
    from hermes_muse.kernel import intake
    kf, hf, cf = world({"briefing_time": "09:00", "briefing_evening": None})
    seed(kf)
    kf.store.set_meta("intake_since", EVENING - D)
    hf.add("chat", "user", "I land late tomorrow night and I have the standup right after", DAY + 8 * H)
    intake.capture(kf, DAY + 9 * H)
    cf[0] = DAY + 9 * H + 2 * 60
    kf.tick()
    morning = kf.build_packet("checkin")
    kept = (morning.get("context") or {}).get("recent_user_messages")
    check("1.0.17 forget setup: the morning packet carries the message", morning["items"] and morning["items"][0]["slot"] == "morning" and kept, morning["items"])
    records.forget(kf, kf.store.query("signal")[0], now=cf[0])
    after = kf.store.get(morning["id"])["payload"]["context"]
    check("1.0.17 forget: a forgotten message leaves the issued morning packet's recent messages", not after.get("recent_user_messages"), after.get("recent_user_messages"))

    # -- ponder: the day, minus what the Briefing said ---------------------------------------------------------------------------------------------
    kp, hp, cp = world()
    seed(kp)
    goals.create(kp, title="Learn Rust", criteria="Ship a CLI", session_id="chat", by="user", now=EVENING)
    cp[0] = EVENING + 60
    pp = kp.build_packet("ponder", cp[0])
    pc = pp["context"]
    check("1.0.17 ponder: with an open goal its context holds the day and the hints (Store only, bounded) and its items are the goals as before",
          {"short_night", "away"} <= {h["rule"] for h in pc.get("hints", ())} and pc["day"] and [i["kind"] for i in pp["items"]] == ["observed"], list(pc))
    clipped = packets.clip("ponder", kp.store.get(pp["id"])["payload"])
    check("1.0.17 ponder: once answered the packet keeps no day row or hint", "day" not in clipped["context"] and "hints" not in clipped["context"], clipped)
    # a Briefing that cited the return and the bill: ponder leaves those rows and the hints on them out
    pk3, item3 = packet(kp, cp)
    answer(kp, pk3, item3, [{"text": "Your flight lands late and the standup is early. Want a reminder to pack tonight?", "category": "connection",
                             "ref": next(r["ref"] for r in pk3["context"]["day"] if r["kind"] == "return")}])
    cp[0] = EVENING + 20 * 60
    view = day.ponder_view(kp, cp[0])
    check("1.0.17 ponder: what the Briefing cited (the return and the hint on it) is not repeated; what it did not (the bill, `away`) stays",
          not any(r["kind"] == "return" for r in view.get("day", ())) and "short_night" not in {h["rule"] for h in view.get("hints", ())}
          and "away" in {h["rule"] for h in view.get("hints", ())} and any("electricity" in r["title"] for r in view["day"]), view)
    ks, hs, cs = world()
    seed(ks)
    check("1.0.17 ponder: with no Briefing in the last day nothing is left out", {"short_night", "away"} <= {h["rule"] for h in day.ponder_view(ks, EVENING + 60)["hints"]}, None)
    check("1.0.17 ponder: no open goal means no packet and no day work (no extra run)", ks.build_packet("ponder", EVENING + 60)["id"] is None, None)
    return k
