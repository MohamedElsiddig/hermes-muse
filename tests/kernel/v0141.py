"""Kernel acceptance part: 1.0.41 (the button check, the assistant keeping its timed promises, the weekly recap). Synthetic data."""
import json as _json

from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()  # a Thursday


def _world(base, name, prefs=None, tools=None):
    (base / name).mkdir()
    host = FakeHost(lambda: NOON)
    host.caller = lambda session_id="", **kw: {"c": "cron", "g": "group", "a": "automation"}.get(session_id[0], "user")
    host.tool_info = SimpleNamespace(toolset=lambda n: "x" if n in (tools if tools is not None else ("clarify", "ask_to_act")) else None)
    k = Kernel(make_home(base / name, {"ordinary_per_day": None, "daily_max": None, "min_gap_minutes": 0, **(prefs or {})}), adapter=host, clock=lambda: NOON)
    return k, host


def _convo(k, notice, tap_text, labels, ask="a-1a2b3c4d"):
    text = notifier.message([k.store.get(notice)])
    call = {"name": "ask_to_act", "arguments": _json.dumps({"question": "Q", "then": "t", "choices": labels})}
    return [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output \u2014 not the user.]\n\n{text}'},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": call}]},
            {"role": "tool", "tool_call_id": "c1", "content": _json.dumps({"ask": "waiting", "id": ask})},
            {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap_text}]


def part_v0141_buttons(base):
    from hermes_muse import entry
    from hermes_muse.kernel import buttons

    yes = ("Leave it as is, mark it done, or snooze it?", "Do you want to keep it or drop it?", "Want me to check the invoice?",
           "Should I send the draft now or tomorrow?")
    no = ("What time works for you?", "Which one do you prefer, A or B?", "Is there anything else, or something I missed?", "Does that look right?",
          "Do you want the long explanation, the whole history of the contract, the pricing, or the dates?")
    check("1.0.41 buttons: a question with two or three clear answers is seen", all(buttons.clear_answers(buttons.last_question(f"Done. {q}")) for q in yes),
          [q for q in yes if not buttons.clear_answers(buttons.last_question(f"Done. {q}"))])
    check("1.0.41 buttons: an open question, a wh-question and a reply not ending in ? are not", not any(buttons.clear_answers(buttons.last_question(q)) for q in no)
          and buttons.last_question("Want me to check? Tell me when.") == "" and buttons.last_question("```\nA or B?\n```\nOkay.") == "", None)

    k, host = _world(base, "b")
    hk = hooks.Hooks(k, clock=lambda: NOON)
    hk.tick_soon = lambda: None
    hk.quiet_wake = lambda *a: None
    asked = "Leave it as is, mark it done, or snooze it?"
    call = {"name": "clarify", "arguments": "{}"}
    earlier = [{"role": "user", "content": "before"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "e", "function": call}]}]  # buttons worked in this session

    def reply(text, session="s1", history=None, turn="t1"):
        hk.post_turn(session_id=session, user_message="ok", assistant_response=text, turn_id=turn,
                     conversation_history=history if history is not None else [*earlier, {"role": "user", "content": "ok"}, {"role": "assistant", "content": text}])
        return k.store.meta("buttons") or []

    rows = reply(f"Here is the status. {asked}")
    check("1.0.41 buttons: a plain-words miss is counted with the turn id and no text", len(rows) == 1 and rows[0]["plain"] == 1 and rows[0]["buttons"] == 0
          and rows[0]["turn"] == "t1" and "snooze" not in _json.dumps(rows), rows)
    with_call = [{"role": "user", "content": "ok"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "c", "function": call}]},
                 {"role": "assistant", "content": asked}]
    rows = reply(asked, history=with_call, turn="t2")
    check("1.0.41 buttons: the same question after a clarify call is a button turn, not a miss", rows[-1]["buttons"] == 1 and rows[-1]["plain"] == 0, rows[-1])
    old_turn = [{"role": "user", "content": "before"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "c", "function": call}]},
                {"role": "user", "content": "ok"}, {"role": "assistant", "content": asked}]
    check("1.0.41 buttons: a call from an earlier turn does not count", reply(asked, history=old_turn, turn="t3")[-1]["plain"] == 1, None)
    for have, name in (((), "nb0"), (("clarify",), "nb1")):
        kb, _ = _world(base, name, tools=have)
        hb = hooks.Hooks(kb, clock=lambda: NOON)
        hb.tick_soon = lambda: None
        hb.quiet_wake = lambda *a: None
        hb.post_turn(session_id="s1", user_message="ok", assistant_response=asked, turn_id="t1", conversation_history=[*earlier, {"role": "user", "content": "ok"}])
        line = (hb.pre_turn(session_id="s2", user_message="hello there", conversation_history=[]) or {}).get("context", "")
        if have:
            check("1.0.41 buttons: with only clarify the miss is counted and the nudge names clarify alone",
                  len(kb.store.meta("buttons")) == 1 and "use buttons: clarify here." in line and "ask_to_act" not in line, line)
        else:
            check("1.0.41 buttons: no button tool available (no ask_to_act, no clarify) records no miss and says nothing",
                  not kb.store.meta("buttons") and "[Muse buttons]" not in line, kb.store.meta("buttons"))
    ka, _ = _world(base, "nb2")
    fresh = [{"role": "user", "content": "ok"}]
    check("1.0.41 buttons: registered but never used in this session is not counted (Hermes passes no tool list)",
          buttons.available(ka, fresh) == [] and buttons.available(ka, earlier) == ["clarify"], None)
    check("1.0.41 buttons: an unreadable tool registry counts as none", (setattr(ka.adapter, "tool_info", None), buttons.available(ka, earlier))[1] == [], None)
    n = len(rows)
    reply(asked, session="c1")
    reply(asked, session="g1")
    check("1.0.41 buttons: cron and group turns are not counted", len(k.store.meta("buttons")) == n + 1, len(k.store.meta("buttons")))
    n = len(k.store.meta("buttons"))
    delivery = [*earlier, {"role": "user", "display_kind": "internal_notification", "content": '[Cronjob "muse-deliver" output \u2014 not the user.]\n\nHi'},
                {"role": "assistant", "content": asked}]
    check("1.0.41 buttons: an automation turn that is not a Muse delivery is not counted", len(reply(asked, session="a1", turn="t4")) == n, None)
    check("1.0.41 buttons: a delivery (automation) turn is counted", len(reply(asked, session="a1", history=delivery, turn="t4")) == n + 1, None)

    def context(session="s2"):
        return (hk.pre_turn(session_id=session, user_message="hello there", conversation_history=[{"role": "user", "content": "hello there"}]) or {}).get("context", "")
    first = context()
    check("1.0.41 buttons: the next user turn is told once, naming the tool this session used", first.count("[Muse buttons]") == 1 and "use buttons: clarify here" in first, first)
    check("1.0.41 buttons: and not again", "[Muse buttons]" not in context(), None)
    reply(asked, turn="t5")
    k.clock = lambda: NOON + 2 * D
    check("1.0.41 buttons: a miss older than a day is not raised", "[Muse buttons]" not in (hooks.Hooks(k, clock=lambda: NOON + 2 * D).pre_turn(
        session_id="s2", user_message="hello", conversation_history=[]) or {}).get("context", ""), None)
    week = buttons.week(k.store, NOON)
    check("1.0.41 buttons: the weekly counts are turns with buttons and turns in plain words", week == {"asked_with_buttons": 1, "plain_words": 4}, week)
    out = entry.weekly(k, NOON)
    check("1.0.41 buttons: the weekly digest input carries them (and the recap lists them)", out["buttons"] == week and out["recap"]["buttons_plain_words"] == 4, out.get("recap"))
    check("1.0.41 buttons: the rows are bounded and expire", all(set(r) <= {"at", "turn", "buttons", "plain", "notice", "told", "tools"} for r in k.store.meta("buttons"))
          and not [r for r in k.store.meta("buttons") if NOON + 40 * D - r["at"] < buttons.WINDOW], None)
    return k


def part_v0141_promises(base):
    from hermes_muse import surface
    from hermes_muse.kernel import cards, companion, promises, records

    check("1.0.41 promises: the new topic is a code topic with its own category", notifier.PROMISE_TOPIC in notifier.CODE_TOPICS and notifier.PROMISE_TOPIC in notifier.RESERVED_TOPICS
          and notifier.TOPIC_CATEGORIES[notifier.PROMISE_TOPIC] == "promise" and "muse-promise" in (ROOT / "hermes_muse/health/invariants.py").read_text(encoding="utf-8"), None)
    at = NOON  # Thursday 12:00 UTC
    stamp = lambda y, m, d, h: datetime(y, m, d, h, tzinfo=UTC).timestamp()  # noqa: E731
    cases = {"I'll check it later today.": at + 3 * H, "I'll check it tonight.": stamp(2026, 11, 5, 20), "I'll check it tomorrow.": stamp(2026, 11, 6, 9),
             "I'll check it tomorrow afternoon.": stamp(2026, 11, 6, 14), "I'll check it on Monday.": stamp(2026, 11, 9, 9), "I'll check it on Thursday.": stamp(2026, 11, 12, 9),
             "I'll check it in 2 hours.": at + 2 * H, "I'll check it in an hour.": at + H, "I'll check it in 3 days.": at + 3 * D,
             "I'll check it this evening.": stamp(2026, 11, 5, 18), "I'll check Monday's invoice.": None, "I'll check it.": None, "I'll check it in 3 weeks.": None,
             "I'll check it in 30 days.": None, "I'll check it tomorrow night.": stamp(2026, 11, 6, 20), "I'll check it tomorrow at 3pm.": stamp(2026, 11, 6, 15),
             "I'll check it tomorrow at 15:30.": stamp(2026, 11, 6, 15) + 1800, "I'll check it tomorrow at 3.": None, "I'll check tomorrow's numbers.": None,
             "I'll check the call booked on Friday.": None, "I'll check the call and ring them on Friday at 4 pm.": stamp(2026, 11, 6, 16),
             "I'll check the call scheduled on Friday, then ring on Monday.": stamp(2026, 11, 9, 9)}
    got = {t: promises.when(t, at, UTC) for t in cases}
    check("1.0.41 promises: simple English times parse into profile time, anything else does not remind", got == cases, {t: (v, cases[t]) for t, v in got.items() if v != cases[t]})
    check("1.0.41 promises: a late tonight is at least an hour out", promises.when("I'll check it tonight.", stamp(2026, 11, 5, 21), UTC) == stamp(2026, 11, 5, 22), None)

    k, host = _world(base, "p")
    companion.capture(k, "Sure. I'll check the venue booking tomorrow morning. I'll draft the budget note.", "please", NOON)
    rows = k.store.meta("bot_promises")
    timed = [p for p in rows if p.get("due")]
    check("1.0.41 promises: a promise with a time gets an id and a due time; one without keeps only its text",
          len(rows) == 2 and len(timed) == 1 and timed[0]["due"] == stamp(2026, 11, 6, 9) and timed[0]["id"] == keys_id(timed[0]["text"]) and "due" not in rows[1], rows)
    due = timed[0]["due"]
    check("1.0.41 promises: nothing is raised before its time", promises.due(k, due - 60) == 0 and not k.store.query("notice"), None)

    def sent(kk, hh):
        run_deliver(kk, hh)
        for execution in hh.delivered:
            hh.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
        kk.tick()

    k.clock = lambda: due + 60
    host.clock = lambda: due + 60
    check("1.0.41 promises: at its time the tick drafts one question", promises.due(k, due + 60) == 1 and promises.due(k, due + 120) == 0, None)
    notice = next(e for e in k.store.query("notice") if e["payload"]["topic"] == notifier.PROMISE_TOPIC)
    p = notice["payload"]
    check("1.0.41 promises: the notice is code text with the key from keys and its two taps",
          p["text"] == "Earlier I said I'd check the venue booking. Want me to do it now?" and notice["natural_key"] == keys_notice(timed[0]["id"], due)
          and cards.taps(k.store, p, notice["natural_key"], due + 60)[2] == ["Do it now", "Drop"] and notifier.category(p) == "promise", [p["text"], notice["natural_key"]])
    check("1.0.41 promises: the row is marked asked", k.store.meta("bot_promises")[0]["state"] == "asked", k.store.meta("bot_promises"))
    sent(k, host)
    sent_notice = k.store.get(notice["id"])
    check("1.0.41 promises: delivery shows the Choices line", sent_notice["state"] == "sent" and notifier.choices_of(sent_notice["payload"]) == ["Do it now", "Drop"], sent_notice["state"])

    def tap(kk, nid, label, now):
        labels = notifier.choices_of(kk.store.get(nid)["payload"])
        text = f"[Hermes HQ ask a-1a2b3c4d: {labels.index(label) + 1}]"
        return companion.tap_label(kk, text, _convo(kk, nid, text, labels), now)

    line = tap(k, notice["id"], "Do it now", due + 60)
    check("1.0.41 promises: Do it now is recorded by code and tells the assistant to do it read-only",
          "Recorded" in line and "read-only or as a draft" in line and k.store.meta("bot_promises")[0]["state"] == "kept", line)
    check("1.0.41 promises: the same tap again writes nothing more", "already handled" in (tap(k, notice["id"], "Do it now", due + 70) or ""), None)
    check("1.0.41 promises: a kept promise no longer shows buttons", cards.taps(k.store, k.store.get(notice["id"])["payload"], "", due + 80) is None, None)

    k2, host2 = _world(base, "p2")
    companion.capture(k2, "I'll check the venue booking tomorrow.", "please", NOON)
    due2 = k2.store.meta("bot_promises")[0]["due"]
    k2.tick(due2 + 60)
    host2.clock = lambda: due2 + 60
    k2.clock = lambda: due2 + 60
    sent(k2, host2)
    nid = next(e["id"] for e in k2.store.query("notice") if e["payload"]["topic"] == notifier.PROMISE_TOPIC)
    check("1.0.41 promises: Drop closes it", "Recorded" in tap(k2, nid, "Drop", due2 + 120) and k2.store.meta("bot_promises")[0]["state"] == "dropped", k2.store.meta("bot_promises"))

    def feedback(kk, ident, value):
        return surface.Surface(kk).handle("muse_manage", {"action": "feedback", "data": {"kind": "promise", "id": ident, "value": value}}, {"kind": "user", "session_id": "s"})
    k3, host3 = _world(base, "p3")
    companion.capture(k3, "I'll check the venue booking tomorrow.", "please", NOON)
    k3.tick(k3.store.meta("bot_promises")[0]["due"] + 60)
    nid3 = next(e["id"] for e in k3.store.query("notice") if e["payload"]["topic"] == notifier.PROMISE_TOPIC)
    r = feedback(k3, nid3, "stop")
    check("1.0.41 promises: feedback kind=promise by the notice id drops it; again is unchanged; the other answer is refused",
          r["ok"] and r["result"]["state"] == "dropped" and feedback(k3, nid3, "stop")["result"]["result"] == "unchanged" and not feedback(k3, nid3, "useful")["ok"], r)
    bad = feedback(k3, nid3, "answered")
    nope = surface.Surface(k3).handle("muse_manage", {"action": "feedback", "data": {"kind": "promise", "id": nid3, "value": "stop"}}, {"kind": "cron", "session_id": "s"})
    check("1.0.41 promises: a wrong value names the field and only the user may write", not bad["ok"] and bad.get("field") == "data.value" and not nope["ok"] and nope["code"] == "permission_denied", [bad, nope])
    check("1.0.41 promises: an unknown promise is not found", feedback(k3, "0" * 16, "stop")["code"] == "not_found", None)

    k4, _ = _world(base, "p4")
    companion.capture(k4, "I'll check the venue booking tomorrow.", "please", NOON)
    due4 = k4.store.meta("bot_promises")[0]["due"]
    k4.clock = lambda: due4 + 13 * H
    check("1.0.41 promises: more than 12 hours late nothing is raised and the promise closes", promises.due(k4, due4 + 13 * H) == 0
          and k4.store.meta("bot_promises")[0]["state"] == "dropped" and not k4.store.query("notice"), k4.store.meta("bot_promises"))

    k5, _ = _world(base, "p5")
    companion.capture(k5, "I'll check the venue booking tomorrow.", "please", NOON)
    companion.capture(k5, "I checked the venue booking and it is confirmed.", "what about the venue booking?", NOON + H)
    check("1.0.41 promises: a later turn that covers it settles it, so no question comes back",
          k5.store.meta("bot_promises")[0]["state"] == "kept" and promises.due(k5, NOON + 2 * D) == 0 and not k5.store.query("notice"), k5.store.meta("bot_promises"))
    companion.capture(k5, "I'll check the venue booking tomorrow.", "unrelated", NOON + 2 * H)
    check("1.0.41 promises: saying the same promise again makes a fresh pending one", [p.get("state") for p in k5.store.meta("bot_promises")] == [None], k5.store.meta("bot_promises"))

    k6, _ = _world(base, "p6", {"blocked_topics": ["muse-promise"]})
    companion.capture(k6, "I'll check the venue booking tomorrow.", "please", NOON)
    k6.tick(k6.store.meta("bot_promises")[0]["due"] + 60)
    check("1.0.41 promises: a blocked topic withdraws it", all(e["state"] == "withdrawn" for e in k6.store.query("notice")) and k6.store.query("notice"), [e["state"] for e in k6.store.query("notice")])

    k7, _ = _world(base, "p7")
    companion.capture(k7, "I'll check the venue booking tomorrow.", "please", NOON)
    k7.tick(k7.store.meta("bot_promises")[0]["due"] + 60)
    idea = k7.store.create("idea", "idea-x", {"title": "x"}, deadline=NOON + D, now=NOON)
    records.forget(k7, idea, now=NOON)
    gone = [e for e in k7.store.query("notice") if e["payload"].get("topic") == notifier.PROMISE_TOPIC or e["payload"].get("forgotten")]
    check("1.0.41 promises: forget empties the queue and the question's text", not k7.store.meta("bot_promises") and gone and all(e["payload"].get("forgotten") and not e["payload"].get("text") for e in gone)
          and all(e["state"] != "scheduled" for e in gone), [e["state"] for e in gone])

    k8, _ = _world(base, "p8")
    companion.capture(k8, "I'll check the venue booking tomorrow.", "please", NOON)
    due8 = k8.store.meta("bot_promises")[0]["due"]
    with mock.patch("hermes_muse.kernel.people.pages", side_effect=OSError("unreadable")):
        none = promises.due(k8, due8 + 60)
    check("1.0.41 W1: while the people pages cannot be read the promise stays pending", none == 0 and k8.store.meta("bot_promises")[0].get("state") is None, k8.store.meta("bot_promises"))
    check("1.0.41 W1: and is raised once they can", promises.due(k8, due8 + 120) == 1, None)

    k9, _ = _world(base, "p9")
    companion.capture(k9, "I'll check the venue booking tomorrow. I'll draft the invoice tomorrow.", "please", NOON)
    state = lambda: [p.get("state") for p in k9.store.meta("bot_promises")]  # noqa: E731
    companion.capture(k9, "Not yet.", "I checked the venue booking, the venue booking is fine and the invoice is drafted", NOON + H)
    check("1.0.41 W2: what the user says never settles a promise", state() == [None, None], state())
    companion.capture(k9, "I looked at the venue and the weather.", "ok", NOON + H)
    check("1.0.41 W2: a reply without two shared key words, or without a done-verb, settles nothing",
          state() == [None, None] and (companion.capture(k9, "Still the venue booking, the plan.", "ok", NOON + H) or state() == [None, None]), state())
    companion.capture(k9, "I drafted the invoice and sent the invoice.", "ok", NOON + H)
    check("1.0.41 W2: a promise with one key word is never settled by words", state() == [None, None], state())
    companion.capture(k9, "I checked the venue booking: it is confirmed.", "ok", NOON + H)
    check("1.0.41 W2: the assistant's own done-reply with two key words settles it", state() == ["kept", None], state())

    kb_, _ = _world(base, "p10")
    companion.capture(kb_, "I'll check the venue booking in 2 hours.", "x", NOON)
    first = kb_.store.meta("bot_promises")[0]
    companion.capture(kb_, "I'll check the venue booking in 2 hours.", "x", NOON + H)
    check("1.0.41 nit: the same promise said again keeps its first due time", kb_.store.meta("bot_promises") == [first], kb_.store.meta("bot_promises"))

    kc, _ = _world(base, "p11")
    companion.capture(kc, "I'll check alpha report tomorrow. I'll draft beta summary tomorrow.", "x", NOON)
    real = notifier.draft

    def flaky(kk, **kw):
        if "alpha" in kw["text"]:
            raise ValueError("boom")
        return real(kk, **kw)
    with mock.patch("hermes_muse.kernel.notifier.draft", flaky):
        made = promises.due(kc, kc.store.meta("bot_promises")[0]["due"] + 60)
    check("1.0.41 nit: one promise that fails to draft is skipped and the other is raised", made == 1
          and [p.get("state") for p in kc.store.meta("bot_promises")] == [None, "asked"], kc.store.meta("bot_promises"))
    return k


def keys_id(text):
    from hermes_muse.kernel.store import keys
    return keys.promise_id(text)


def keys_notice(ident, due):
    from hermes_muse.kernel.store import keys
    return keys.promise_notice_key(ident, due)


def part_v0141_recap(base):
    from hermes_muse import entry
    from hermes_muse.kernel import commitments, recap, suggestions

    k, host = _world(base, "r")
    check("1.0.41 recap: an empty week has no recap and the weekly input keeps its old keys", recap.week(k, NOON) == {}
          and set(entry.weekly(k, NOON)) == {"health", "last_7_days", "assignments", "opportunities"}, entry.weekly(k, NOON).keys())
    ontime = commitments.add(k, "chat:a", what="Call the dentist", due_at=NOON + H, timed=True, now=NOON)
    late = commitments.add(k, "chat:b", what="Pay the rent", due_at=NOON + 2 * H, timed=True, now=NOON)

    def deliver(at):
        host.clock = lambda: at
        k.clock = lambda: at
        run_deliver(k, host)
        for execution in host.delivered:
            host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
        k.tick(at)
    deliver(NOON + H + 60)
    deliver(NOON + 3 * H)
    got = recap.week(k, NOON + 3 * H + 60)
    check("1.0.41 recap: reminders are counted as delivered, on time and late", got.get("reminders_delivered") == 2 and got.get("reminders_on_time") == 1
          and got.get("reminders_late") == 1, got)
    notice = next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.COMMITMENT_TOPIC)
    records.feedback(k, notice, "useful", now=NOON + 3 * H + 120)
    s1 = suggestions.add(k, "commitment", "chat:s1", fields={"what": "Water the plants"}, now=NOON)
    s2 = suggestions.add(k, "commitment", "chat:s2", fields={"what": "Call the bank"}, now=NOON)
    suggestions.accept(k, s1["id"], now=NOON + 3 * H)
    suggestions.dismiss(k, s2["id"], "not_useful", NOON + 3 * H, mark={"feedback": {"value": "not_useful", "note": "", "at": NOON + 3 * H}})
    got = recap.week(k, NOON + 3 * H + 180)
    check("1.0.41 recap: ratings and offers accepted or declined are counted, zeros are left out",
          got.get("rated_useful") == 1 and got.get("offers_accepted") == 1 and got.get("offers_declined") == 1 and "briefs_sent" not in got and "rated_stop" not in got, got)
    check("1.0.41 recap: the week window ends the count", recap.week(k, NOON + 9 * D).get("reminders_delivered") is None, recap.week(k, NOON + 9 * D))
    check("1.0.41 recap: the weekly input carries it and the prompt says how to use it", entry.weekly(k, NOON + 3 * H + 180)["recap"]["reminders_delivered"] == 2
          and "`recap`" in (ROOT / "prompts/jobs/weekly.md").read_text(encoding="utf-8"), None)
    return k
