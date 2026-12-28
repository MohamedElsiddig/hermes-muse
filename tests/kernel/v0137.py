"""Kernel acceptance part: 1.0.37 (tap cards for the rest of Muse's questions, drafts with Send / Edit / Don't send, the assistant's own offer
instead of ratings). Synthetic data; times relative to the pinned test clock."""
import json as _json

from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()
ASK = "a-1a2b3c4d"


def part_v0137_taps(base):
    from hermes_muse.kernel import cards, commitments, companion, dates, deck, loops, offers, subscriptions

    n = [0]

    def world(prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: NOON)
        k = Kernel(make_home(base / f"w{n[0]}", {"ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None, "bundle_max": 5, **(prefs or {})}),
                   adapter=host, clock=lambda: NOON)
        return k, host

    def delivered(k, host, **fields):
        fields.setdefault("title", "T")
        e = notifier.draft(k, now=NOON, **fields)
        run_deliver(k, host)
        for execution in host.delivered:
            host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
        k.tick()
        return e["id"]

    def convo(k, notice, tap_text, choices, ask=ASK, question="Q"):
        text = notifier.message([k.store.get(notice)])
        call = {"name": "ask_to_act", "arguments": _json.dumps({"question": question, "then": "t", **({"choices": choices} if choices else {})})}
        return [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output \u2014 not the user.]\n\n{text}'},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": call}]},
                {"role": "tool", "tool_call_id": "c1", "content": _json.dumps({"ask": "waiting", "id": ask})},
                {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap_text}]

    def choices(k, notice):
        return k.store.get(notice)["payload"].get("choices")

    def tap(k, notice, label, n_of=None):
        labels = choices(k, notice)
        tap_text = f"[Hermes HQ ask {ASK}: {labels.index(label) + 1}]"
        return companion.tap_label(k, tap_text, convo(k, notice, tap_text, labels), NOON)

    # -- A: the label table in a text delivery, one world per row ------------------------------------------------------------------------
    k, host = world()
    row, _ = subscriptions.add(k, {"name": "Streaming", "amount": "9.99", "currency": "USD", "interval_count": 1, "interval_unit": "month",
                                   "next_date": "2026-11-06"}, source="chat", now=NOON)
    sub = delivered(k, host, text="Streaming renews tomorrow", topic=notifier.SUBSCRIPTIONS_TOPIC, evidence=[row["id"]], notice_key="subscription:t:1")
    check("1.0.37 row 2: a renewal reminder carries Keep it / I cancelled it / Pause it", choices(k, sub) == ["Keep it", "I cancelled it", "Pause it"], choices(k, sub))
    line = tap(k, sub, "Pause it")
    check("1.0.37 row 2: the Pause it tap pauses the subscription by code and says so",
          k.store.get(row["id"])["state"] == "paused" and "Recorded" in line, line)

    k, host = world()
    ad = dates.add(k, "chat:sam", label="Sam birthday", month=11, day=19, kind="birthday", now=NOON)
    nd = delivered(k, host, text="Sam's birthday in 14 days", topic=notifier.DATES_TOPIC, evidence=[f"annual_date:{ad['id']}"], notice_key="annual_date:t:1")
    check("1.0.37 row 4: an annual date reminder carries Keep / Stop", choices(k, nd) == ["Keep", "Stop"], choices(k, nd))
    line = tap(k, nd, "Stop")
    check("1.0.37 row 4: Stop removes the date", k.store.get(ad["id"])["state"] == "removed", line)

    k, host = world()
    lp, _ = loops.add(k, "chat:l1", kind="waiting_on", what="Reply from the landlord", quote="waiting on the landlord", now=NOON)
    nl = delivered(k, host, text="Still waiting on the landlord?", topic=notifier.LOOP_TOPIC, evidence=[f"open_loop:{lp['id']}"], notice_key="loop:t:1")
    tap(k, nl, "Drop")
    check("1.0.37 B: an open loop Drop goes to the open-loop writer (dropped), not commitment_update", k.store.get(lp["id"])["state"] == "dropped", k.store.get(lp["id"])["state"])

    k, host = world()
    cm = commitments.add(k, "chat:c1", what="Call the dentist", due_at=NOON - 60, timed=True, now=NOON - 600)
    commitments.due(k, NOON)
    rem = next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.COMMITMENT_TOPIC)
    run_deliver(k, host)
    check("1.0.37 B: a due reminder's text tap set is Done / Snooze 1 hour / Drop (three, not four)",
          k.store.get(rem["id"])["payload"].get("choices") == ["Done", "Snooze 1 hour", "Drop"], k.store.get(rem["id"])["payload"].get("choices"))
    for execution in host.delivered:
        host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
    k.tick()
    tap(k, rem["id"], "Snooze 1 hour")
    due = k.store.get(cm["id"])["payload"]["due_at"]
    check("1.0.37 B: Snooze 1 hour moves the reminder one hour on and keeps it open", k.store.get(cm["id"])["state"] == "open" and abs(due - (NOON + 3600)) < 5, due)

    k, host = world()
    g = goals.create(k, title="Ship the report", criteria="done", session_id="s1", by="user", now=NOON - 10 * D)["goal_id"]
    k.tick()  # the goal is ten days old with no activity: the code asks
    fade = next(e["id"] for e in k.store.query("notice") if e["payload"].get("topic") == notifier.FADE_TOPIC)
    run_deliver(k, host)
    for execution in host.delivered:
        host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
    k.tick()
    check("1.0.37 row 6: a fade question carries Still on it / Done / Cancel it and no ratings", choices(k, fade) == ["Still on it", "Done", "Cancel it"], choices(k, fade))
    line = tap(k, fade, "Done")
    check("1.0.37 row 6: Done needs evidence, so the model is told the goal_update call and nothing is closed",
          "goal_update" in line and "evidence" in line and "Recorded" not in line and k.store.get(f"goal:{g}")["state"] == "active", line)
    tap(k, fade, "Cancel it")
    check("1.0.37 row 6: Cancel it cancels the goal by code and answers the question",
          k.store.get(f"goal:{g}")["state"] == "cancelled" and k.store.get(fade)["payload"]["answer"]["choice"] == "Cancel it", k.store.get(fade)["payload"].get("answer"))

    k, host = world()
    g = goals.create(k, title="Draft the plan", criteria="done", session_id="s1", by="user", now=NOON - 10 * D)["goal_id"]
    done = delivered(k, host, text="The plan looks complete. Close it?", topic=notifier.DONE_TOPIC, goal_id=g, kind="ask", sources=["notes/plan.md"],
                     notice_key=f"goal:{g}:done:1")
    check("1.0.37 row 7: a done question carries Yes, it's done / Not yet", choices(k, done) == ["Yes, it's done", "Not yet"], choices(k, done))
    tap(k, done, "Yes, it's done")
    check("1.0.37 row 7: Yes closes the goal by code with the question's own evidence",
          k.store.get(f"goal:{g}")["state"] == "done", k.store.get(f"goal:{g}")["state"])
    check("1.0.37 row 7: the Desktop card of a goal question offers no ratings", not any(a["label"] in ("Useful", "Not useful", "Stop") for a in cards._offered(k.store, k.store.get(done)["payload"])), None)

    k, host = world()
    g = goals.create(k, title="Plan the offsite", criteria="done", session_id="s1", by="user", now=NOON - 10 * D, extra={"deadline": NOON - D})["goal_id"]
    dl = delivered(k, host, text="The deadline for the offsite passed.", topic="goal", goal_id=g, kind="tell", extra={"deadline_fire": NOON - D}, notice_key=f"goal:{g}:deadline:1")
    check("1.0.37 row 5: a deadline notice carries Done / Move the deadline / Cancel it, not ratings", choices(k, dl) == ["Done", "Move the deadline", "Cancel it"], choices(k, dl))
    check("1.0.37 row 5: Move the deadline is the model's (it needs a date)", "deadline=<date>" in tap(k, dl, "Move the deadline"), None)

    k, host = world()
    g = goals.create(k, title="Weekly research", criteria="done", session_id="s1", by="user", now=NOON - 10 * D)["goal_id"]
    rs = delivered(k, host, text="Weekly brief", topic=notifier.RESEARCH_TOPIC, evidence=[f"research:{g}:1"], notice_key=f"research:{g}:1")
    check("1.0.37 row 12: a research brief carries Keep them coming / Stop the briefs", choices(k, rs) == ["Keep them coming", "Stop the briefs"], choices(k, rs))

    k, host = world()
    found = [{"do": "remind", "args": {"what": "Client call", "due_at": NOON + 3600, "timed": True}}]
    off = delivered(k, host, text="Client call at 1 PM. Want a reminder?", upstream_id="gmail:message:o1", extra={"offers": True, "offer_items": offers.labeled(found, NOON, k.tz(), "12h")})
    check("1.0.37 row 1: the live offer labels (and Not now) are the Choices", choices(k, off) == ["Remind me today 1 PM", "Not now"], choices(k, off))
    line = tap(k, off, "Remind me today 1 PM")
    check("1.0.37 row 1: the tap goes through offers.take (the offer is recorded taken, a reminder made)",
          "Recorded" in line and k.store.get(off)["payload"]["taken"][0]["label"] == "Remind me today 1 PM" and len(k.store.query("commitment")) == 1, line)
    check("1.0.37 row 1: a second tap of the same card writes nothing more", len(k.store.query("commitment")) == 1, None)

    k, host = world()

    # -- the assistant's own action offer replaces the ratings: no rating is written ------------------------------------------------------
    k, host = world()
    nw = delivered(k, host, text="Task due at 9 PM: pay the invoice", topic="tasks-due-today", upstream_id="gmail:message:t1")
    check("1.0.37 own offer: the delivery still carries the ratings", choices(k, nw) == ["Useful", "Not useful", "Stop"], choices(k, nw))
    tap_text = f"[Hermes HQ ask {ASK}: 1]"
    own = convo(k, nw, tap_text, ["Mark it done", "Leave it"])
    check("1.0.37 own offer: a tap on the assistant's own action card rates nothing",
          companion.tap_rating(k, tap_text, own, NOON) is None and companion.tap_label(k, tap_text, own, NOON) is None
          and not k.store.get(nw)["payload"].get("feedback"), None)

    # -- C: drafts ---------------------------------------------------------------------------------------------------------------------------
    k, host = world()
    to, subject, body = ["ana@example.test"], "Re: Lease", "Hello Ana, yes."
    draft = {"channel": "email", "to": to, "subject": subject, "body": body, "hash": deck.digest("email", to, subject, body)}

    def draft_notice(tag):
        d = delivered(k, host, text=f"Reply ready {tag}", topic="x", upstream_id=f"gmail:message:{tag}")
        patch(k.store, d, payload={"card": {"draft": {**draft}}}, now=NOON, reason="test")
        return d
    dn = draft_notice("d1")
    question = deck.question(draft)
    check("1.0.37 C: the draft's question names the channel, recipient and subject and fits ask_to_act",
          question == "Send by email to ana@example.test? Subject: Re: Lease" and len(question) <= 140 and deck.names(draft, question), question)
    check("1.0.37 C: the text delivery of a ready draft has Send / Edit / Don't send and the code question",
          "Tap card question, word for word: " + question in notifier.message([k.store.get(dn)]) and cards.taps(k.store, k.store.get(dn)["payload"], "", NOON)[2] == ["Send", "Edit", "Don't send"], None)

    def draft_history(ask_choices, ask, q, tap_n):
        call = {"name": "ask_to_act", "arguments": _json.dumps({"question": q, "then": "t", "choices": ask_choices})}
        return [{"role": "assistant", "content": "", "tool_calls": [{"id": "c9", "function": call}]},
                {"role": "tool", "tool_call_id": "c9", "content": _json.dumps({"ask": "waiting", "id": ask})},
                {"role": "user", "content": f"[Hermes HQ ask {ask}: {tap_n}]"}]

    trio = ["Send", "Edit", "Don't send"]
    def send(ask="a-00000001", q=question, n=1, ch=trio, at=NOON, note=True):
        if note:
            deck.note_ask(k, ask, q, NOON)  # what the post_tool hook does when the host answers the ask_to_act call
        return companion.tap_draft(k, f"[Hermes HQ ask {ask}: {n}]", draft_history(ch, ask, q, n), at, "s-user")
    check("1.0.37 C: a Send tap on a card whose question names another recipient grants nothing",
          send(ask="a-00000002", q="Send by email to bob@example.test? Subject: Re: Lease") is None and not k.store.meta("draft_approvals"), k.store.meta("draft_approvals"))
    check("1.0.37 C: a card with other choices (the assistant's own) grants nothing", send(ask="a-00000003", ch=["Yes", "No"]) is None, None)
    check("1.0.37 C: a tap whose card is not in the conversation grants nothing",
          companion.tap_draft(k, f"[Hermes HQ ask a-00000009: 1]", draft_history(trio, "a-00000001", question, 1), NOON, "s-user") is None, None)
    refusal = _refused(lambda: deck.send(k, dn, NOON, "s-user"))
    check("1.0.37 C: before any tap, send with a tap-form latest message is refused", refusal, refusal)
    line = send()
    check("1.0.37 C: Send on the right card records the approval (via tap) and tells the model to call send", line and "value=send" in line and
          (k.store.meta("draft_approvals") or {}).get(dn, {}).get("via") == "tap", line)
    check("1.0.37 C: a second tap of the same card is a no-op", "already handled" in (send() or "") and len((k.store.meta("draft_approvals") or {})) == 1, None)
    got = deck.send(k, dn, NOON, "s-user")
    check("1.0.37 C: deck.send then approves once, with exactly the draft's text", got["result"] == "approved" and got["to"] == to and got["body"] == body, got)

    d2 = draft_notice("d2")
    send(ask="a-00000004", n=2)  # Edit
    check("1.0.37 C: Edit ends the approval (card edited) and a later Send tap on a new card for it grants nothing",
          deck.state(k.store.get(d2), NOON) == "edited" and send(ask="a-00000005") is None and d2 not in (k.store.meta("draft_approvals") or {}), None)

    d3 = draft_notice("d3")
    line = send(ask="a-00000006", n=3)  # Don't send
    check("1.0.37 C: Don't send drops the draft and a Send tap afterwards grants nothing",
          "Send nothing" in line and deck.state(k.store.get(d3), NOON) == "hidden" and send(ask="a-00000007") is None, line)

    d4 = draft_notice("d4")
    late = NOON + deck.LIFE + 60
    check("1.0.37 C: a Send tap after the draft expired grants nothing",
          companion.tap_draft(k, "[Hermes HQ ask a-00000008: 1]", draft_history(trio, "a-00000008", question, 1), late, "s-user") is None and d4 not in (k.store.meta("draft_approvals") or {}), None)

    # -- review fixes: exact question, no guessing, one version ---------------------------------------------------------------------------------
    k, host = world()
    short = {"channel": "email", "to": ["om@example.test"], "subject": "Plan", "body": "Hi", "hash": deck.digest("email", ["om@example.test"], "Plan", "Hi")}
    dm = delivered(k, host, text="Reply ready om", topic="x", upstream_id="gmail:message:om")
    patch(k.store, dm, payload={"card": {"draft": short}}, now=NOON, reason="test")
    tom = "Send by email to tom@example.test? Subject: Plan"
    check("1.0.37 W1: a card naming tom@ does not name a draft to om@ (and a longer address contains the shorter one)",
          not deck.names(short, tom) and not deck.names({**short, "to": ["atom@example.test"]}, deck.question(short)) and deck.names(short, deck.question(short)), None)
    check("1.0.37 W1: an empty subject does not match any question", not deck.names({**short, "subject": ""}, "Send by email to om@example.test? Subject: Plan"), None)
    qs = deck.question(short)
    ok = companion.tap_draft(k, "[Hermes HQ ask a-0000000a: 1]", [{"role": "assistant", "content": "", "tool_calls": [{"id": "c9", "function": {"name": "ask_to_act", "arguments": _json.dumps({"question": qs, "then": "t", "choices": trio})}}]},
                                                                   {"role": "tool", "tool_call_id": "c9", "content": _json.dumps({"ask": "waiting", "id": "a-0000000a"})}], NOON, "s-user") if deck.note_ask(k, "a-0000000a", qs, NOON) else None
    check("1.0.37 W1: the exact question is granted", ok and "approval is recorded" in ok, ok)
    check("1.0.37 W1: the clarify question must be the code's exactly too (a draft to tom@ is not a draft to om@)",
          deck._same(deck.clarify_question(dm, short), deck.clarify_question(dm, short)) and not deck._same(deck.clarify_question(dm, short), deck.clarify_question(dm, {**short, "to": ["tom@example.test"]})), None)

    # W3: the card was asked for v1; the draft is then replaced (same recipients and subject, other body); and a card a day old
    d5 = delivered(k, host, text="Reply ready v1", topic="x", upstream_id="gmail:message:v1")
    patch(k.store, d5, payload={"card": {"draft": {**short, "to": ["pat@example.test"], "hash": deck.digest("email", ["pat@example.test"], "Plan", "v1")}}}, now=NOON, reason="test")
    q5 = deck.question(k.store.get(d5)["payload"]["card"]["draft"])
    deck.note_ask(k, "a-0000000b", q5, NOON)
    deck.note_ask(k, "a-0000000c", q5, NOON)
    patch(k.store, d5, payload={"card": {"draft": {**k.store.get(d5)["payload"]["card"]["draft"], "body": "v2", "hash": deck.digest("email", ["pat@example.test"], "Plan", "v2")}}}, now=NOON, reason="test")
    check("1.0.37 W3: a card asked for v1 does not approve v2 of the same recipients",
          companion.tap_draft(k, "[Hermes HQ ask a-0000000b: 1]", draft_history(trio, "a-0000000b", q5, 1), NOON, "s-user") is None and d5 not in (k.store.meta("draft_approvals") or {}), None)
    patch(k.store, d5, payload={"card": {"draft": {**k.store.get(d5)["payload"]["card"]["draft"], "body": "v1", "hash": deck.digest("email", ["pat@example.test"], "Plan", "v1")}}}, now=NOON, reason="test")
    check("1.0.37 W3: a card older than the ask window approves nothing", companion.tap_draft(k, "[Hermes HQ ask a-0000000c: 1]", draft_history(trio, "a-0000000c", q5, 1), NOON + deck.ASK_LIFE + 1, "s-user") is None, None)
    check("1.0.37 W3: a tap on a card that was never noted (the hook did not see the host answer it) approves nothing",
          companion.tap_draft(k, "[Hermes HQ ask a-0000000d: 1]", draft_history(trio, "a-0000000d", q5, 1), NOON, "s-user") is None, None)

    # W2: no code write on a guess
    k, host = world()
    g = goals.create(k, title="Plan the trip", criteria="done", session_id="s1", by="user", now=NOON - 10 * D)["goal_id"]
    k.tick()
    fade = next(e["id"] for e in k.store.query("notice") if e["payload"].get("topic") == notifier.FADE_TOPIC)
    run_deliver(k, host)
    for execution in host.delivered:
        host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
    k.tick()
    stored = choices(k, fade)
    text = notifier.message([k.store.get(fade)])
    delivery = {"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output \u2014 not the user.]\n\n{text}'}

    def card_call(cid, choices_, question="Q"):
        return {"role": "assistant", "content": "", "tool_calls": [{"id": cid, "function": {"name": "ask_to_act", "arguments": _json.dumps({"question": question, "then": "t", "choices": choices_})}}]}

    def result(cid, ask):
        return {"role": "tool", "tool_call_id": cid, "content": _json.dumps({"ask": "waiting", "id": ask})}
    tap3 = "[Hermes HQ ask a-00000011: 3]"
    unresolved = [delivery, card_call("c1", ["Yes", "No", "Later"]), {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap3}]
    line = companion.tap_label(k, tap3, unresolved, NOON)
    check("1.0.37 W2: the assistant's own Yes / No / Later card that cannot be resolved cancels nothing; the model is told nothing was recorded",
          k.store.get(f"goal:{g}")["state"] == "active" and "nothing was recorded" in (line or "") and "Recorded" not in line, line)
    guess = [delivery, card_call("c1", stored), {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap3}]  # the call has no result carrying the ask id
    line = companion.tap_label(k, tap3, guess, NOON)
    check("1.0.37 W2: a card with the right labels whose ask id cannot be resolved is not written by code: the model gets the id and the calls",
          k.store.get(f"goal:{g}")["state"] == "active" and line and "nothing was recorded" in line and "goal_update" in line, line)
    twin = [delivery, card_call("c1", stored, "About the trip?"), result("c1", "a-00000011"), card_call("c2", stored, "About the move?"), result("c2", "a-00000012"),
            {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap3}]
    check("1.0.37 W2: two cards of identical labels in one reply are ambiguous: no code write",
          "Recorded" not in (companion.tap_label(k, tap3, twin, NOON) or "") and k.store.get(f"goal:{g}")["state"] == "active", None)
    good = [delivery, card_call("c1", stored), result("c1", "a-00000011"), {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap3}]
    from unittest import mock
    with mock.patch.object(cards, "tap", side_effect=__import__("sqlite3").OperationalError("database is locked")):
        busy = companion.tap_label(k, tap3, good, NOON)
    check("1.0.37 nit: a busy Store tells the model the tap was not recorded and which call to make", busy and "recorded nothing" in busy and "goal_update" in busy and k.store.get(f"goal:{g}")["state"] == "active", busy)
    line = companion.tap_label(k, tap3, good, NOON)
    check("1.0.37 W2: the resolved card with the stored choices is written by code", "Recorded" in line and k.store.get(f"goal:{g}")["state"] == "cancelled", line)
    check("1.0.37 nit: a second tap of the same card is a no-op", "already handled" in (companion.tap_label(k, tap3, good, NOON) or ""), None)

    # -- sweep: a text that has a Choices line never also asks the user to type a reply ------------------------------------------------------
    k, host = world()
    plain = {"payload": {"text": "Want a weekly brief?", "reply": "yes_no", "choices": ["Yes", "No"]}}
    bare = {"payload": {"text": "Want a weekly brief?", "reply": "yes_no"}}
    check("1.0.37 sweep: a notice with Choices does not also say Reply yes or no; one without still does",
          "Reply yes or no" not in notifier.message([plain], media_ok=True) and "Choices: Yes" in notifier.message([plain], media_ok=True)
          and "Reply yes or no" in notifier.message([bare], media_ok=True), notifier.message([plain], media_ok=True))
    start = {"payload": {"text": "News", "choices": ["Start", "Hide"], "card": {"prompt": "Draft a recap"}}}
    check("1.0.37 sweep: a Start card with its Start / Hide taps says what Start does and never asks for a typed reply",
          'Reply "start"' not in notifier.message([start]) and "Start: I will Draft a recap" in notifier.message([start]), notifier.message([start]))
    return k


def _refused(call):
    try:
        call()
    except ValueError as exc:
        return str(exc)
    return None
