"""Kernel acceptance part: 1.0.36 (rating taps in a text delivery). Synthetic data; times relative to the pinned test clock."""
from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()
RATE = "Choices: Useful \u00b7 Not useful \u00b7 Stop"


def part_v0136_ratings(base):
    from hermes_muse.kernel import cards, companion, records

    (base / "r").mkdir()
    host = FakeHost(lambda: NOON)
    k = Kernel(make_home(base / "r", {"native_ui": False, "ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None, "bundle_max": 5}),
               adapter=host, clock=lambda: NOON)

    def draft(n, **extra):
        return notifier.draft(k, text=f"Item {n}", upstream_id=f"gmail:message:rate{n}", title=f"T{n}", now=NOON, **extra)["id"]

    def sent():
        for execution in host.delivered:
            host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
        k.tick()

    one = draft(1)
    text = run_deliver(k, host)
    check("1.0.36 ratings: a model notice alone in a text delivery ends with the card's own rating labels",
          RATE in text and text.count("Choices:") == 1 and k.store.get(one)["payload"]["choices"] == [l for _, l in cards.RATINGS], text)
    sent()

    a, b = draft(2), draft(3)
    text = run_deliver(k, host)
    check("1.0.36 ratings: two notices in one message offer no rating taps (one tap set per message)",
          "Item 2" in text and "Item 3" in text and "Choices:" not in text
          and not k.store.get(a)["payload"].get("choices") and not k.store.get(b)["payload"].get("choices"), text)
    sent()

    rated = draft(4)
    patch(k.store, rated, payload={"feedback": {"value": "useful", "at": NOON}}, now=NOON, reason="test")
    check("1.0.36 ratings: an already rated notice gets none", cards.chat_ratings(k.store, k.store.get(rated)["payload"]) == [], None)
    check("1.0.36 ratings: a question without options gets none", cards.chat_ratings(k.store, {"kind": "ask", "topic": "x"}) == [], None)
    code = notifier.draft(k, text="Brief", title="Daily brief", topic="muse-brief", notice_key="brief:2026-11-05", now=NOON)["id"]
    check("1.0.36 ratings: a code topic notice gets none", cards.chat_ratings(k.store, k.store.get(code)["payload"]) == [], None)
    ask = draft(5, kind="ask", options=["Merge", "Wait"])
    check("1.0.36 ratings: a question with options keeps its asks and never mixes",
          cards.chat_choices(k.store, k.store.get(ask)["payload"]) == ["Merge", "Wait"] and cards.chat_ratings(k.store, k.store.get(ask)["payload"]) == [], None)
    sent()
    for e in k.store.query("notice", state=("scheduled", "drafted")):
        patch(k.store, e["id"], "withdrawn", reason="test", now=NOON)
    card = draft(6)
    got = notifier.claim(k, host.cron.job("deliver"), "exec-native", NOON, native="bot-chat")
    check("1.0.36 ratings: the native card path claims no choices and the card is unchanged",
          [e["id"] for e in got] == [card] and not got[0]["payload"].get("choices") and "Choices:" not in notifier.message(got), got)

    # -- a tap on the assistant's own offer after a heads-up: the notice anchors it, commitment_create accepts the choice label ---------------------
    from hermes_muse.surface import Surface
    (base / "tap").mkdir()
    host = FakeHost(lambda: NOON)
    k = Kernel(make_home(base / "tap", {"ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None}), adapter=host, clock=lambda: NOON)
    heads = notifier.draft(k, text="Heads-up for tomorrow: client call at 11:00", title="Heads-up for tomorrow", topic="muse-brief",
                           notice_key="briefing:2026-11-05:evening", now=NOON)["id"]
    run_deliver(k, host)
    for execution in host.delivered:
        host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
    k.tick()
    shown = k.store.get(heads)["payload"]["text"]
    tap = "[Hermes HQ ask a-1a2b3c4d: 1]"
    history = [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output \u2014 not the user.]\n\n{shown}'},
               {"role": "assistant", "content": "Want a reminder?"}, {"role": "user", "content": tap}]
    check("1.0.36 tap: the line anchors a tap after a heads-up that carries no offers, and a plain message gets none",
          companion.offers_line(k, "bot", "thanks", history[:2] + [{"role": "user", "content": "thanks"}], NOON) is None
          and companion.offers_line(k, "bot", tap, history, NOON) is not None, None)
    host.sessions.live_turn = lambda sid: {"ref": "chat:tap1", "text": tap, "machinery": False}
    made = Surface(k).handle("muse_manage", {"action": "commitment_create", "data": {
        "what": "Client call", "quote": "Remind me at 10:45", "due_at": "2026-11-06T10:45:00", "kind": "reminder"}}, {"kind": "user", "session_id": "bot"})
    row = k.store.get(made["result"]["id"]) if made.get("ok") else None
    check("1.0.36 tap: commitment_create with the choice label as quote succeeds via briefing_anchor on the tap turn",
          made.get("ok") and made["result"]["result"] == "created" and row["payload"].get("quote") is None, made)
    host.sessions.live_turn = lambda sid: {"ref": "chat:tap2", "text": "[Hermes HQ ask a-5e6f7a8b: 1]", "machinery": False}
    second = Surface(k).handle("muse_manage", {"action": "commitment_create", "data": {
        "what": "Dentist", "quote": "Remind me at 11:15", "due_at": "2026-11-06T11:15:00", "kind": "reminder"}}, {"kind": "user", "session_id": "bot"})
    check("1.0.36 tap: a second tap (another offer of the same heads-up) makes its own reminder, not the first returned as existing",
          second.get("ok") and second["result"]["result"] == "created" and second["result"]["id"] != made["result"]["id"]
          and len(k.store.query("commitment")) == 2, second)

    # -- forget with an issued check-in packet holding a notice item (no `commitment` key) ------------------------------------------------------------
    from hermes_muse.kernel import checkins, recheck
    pk = k.store.get(k.store.query("packet")[0]["id"]) if k.store.query("packet") else None
    notice = notifier.draft(k, text="Gym at 7", title="Gym", topic="muse-commitment", notice_key="commitment:x:1", now=NOON)["id"]
    made = k.store.create("packet", natural_key="checkin:forgetprobe", state="issued", deadline=NOON + 3600, now=NOON, payload={
        "job": "checkin", "context": {}, "items": [{"kind": "reminder", "ref": "r1", "notice": notice, "subject": "meeting:z", "title": "Gym", "text": "Gym at 7", "prepare": None}]})
    packet = made["id"] if isinstance(made, dict) else made
    items = lambda: k.store.get(packet)["payload"]["items"]
    try:
        checkins.scrub(k, {"commitment:other", "meeting:other"}, NOON)
        err = None
    except KeyError as exc:
        err = exc
    check("1.0.36 forget: an unrelated forget leaves an issued packet's notice item intact and raises nothing", err is None and items()[0]["text"] == "Gym at 7", err)
    recheck.forget_copies(k, {notice}, NOON)
    check("1.0.36 forget: forgetting the notice clips its item to refs only", items()[0] == {"kind": "reminder", "ref": "r1", "notice": notice}, items())

    # -- W1/W2/W3 ------------------------------------------------------------------------------------------------------------------------------------------
    import json as _json
    from hermes_muse.kernel import cards as _cards

    def delivered(kernel, host_, **fields):
        n = notifier.draft(kernel, now=NOON, **fields)["id"]
        run_deliver(kernel, host_)
        for execution in host_.delivered:
            host_.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
        kernel.tick()
        return n

    def convo(kernel, n, tap_text, choices, ask="a-1a2b3c4d"):
        shown = kernel.store.get(n)["payload"]
        text = notifier.message([kernel.store.get(n)])
        call = {"name": "ask_to_act", "arguments": _json.dumps({"question": "Q", "then": "t", **({"choices": choices} if choices else {})})}
        return [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output \u2014 not the user.]\n\n{text}'},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": call}]},
                {"role": "tool", "tool_call_id": "c1", "content": _json.dumps({"ask": "waiting", "id": ask})},
                {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap_text}]

    (base / "w1").mkdir()
    host = FakeHost(lambda: NOON)
    k = Kernel(make_home(base / "w1", {"ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None}), adapter=host, clock=lambda: NOON)
    other = delivered(k, host, text="Other news", upstream_id="gmail:message:w1o", title="Other")
    rated = delivered(k, host, text="Rate me", upstream_id="gmail:message:w1", title="Rate")
    tap = "[Hermes HQ ask a-1a2b3c4d: 3]"
    history = convo(k, rated, tap, ["Useful", "Not useful", "Stop"])
    line = companion.tap_rating(k, tap, history, NOON)
    check("1.0.36 W1: tap 3 on the ratings card rates that notice stop by code, and only it",
          line and rated in line and k.store.get(rated)["payload"]["feedback"]["value"] == "stop"
          and not k.store.get(other)["payload"].get("feedback"), line)
    check("1.0.36 W1: a second tap changes nothing", companion.tap_rating(k, tap, history, NOON) is None, None)
    check("1.0.36 W1: a label that is not a rating (the assistant offered something else as N) writes nothing",
          companion.tap_rating(k, "[Hermes HQ ask a-1a2b3c4d: 2]", convo(k, other, "[Hermes HQ ask a-1a2b3c4d: 2]", ["Yes", "No thanks"]), NOON) is None
          and not k.store.get(other)["payload"].get("feedback"), None)
    unread = convo(k, other, "[Hermes HQ ask a-1a2b3c4d: 2]", None)
    unread = [unread[0], {"role": "assistant", "content": "x"}, unread[-1]]
    check("1.0.36 W1 (1.0.37 W2): an unreadable assistant call is never replaced by the stored Choices order: nothing is rated",
          companion.tap_rating(k, "[Hermes HQ ask a-1a2b3c4d: 2]", unread, NOON) is None and not k.store.get(other)["payload"].get("feedback"), None)

    (base / "w2").mkdir()
    host = FakeHost(lambda: NOON)
    k = Kernel(make_home(base / "w2", {"ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None}), adapter=host, clock=lambda: NOON)
    heads = delivered(k, host, text="Heads-up for tomorrow: client call", title="Heads-up for tomorrow", topic="muse-brief", notice_key="briefing:2026-11-05:evening")
    no = "[Hermes HQ ask a-1a2b3c4d: 2]"
    check("1.0.36 W2: a tap on the last choice of two (No thanks) anchors nothing",
          companion.offers_line(k, "bot", no, convo(k, heads, no, ["Remind me at 10:45", "No thanks"]), NOON) is None
          and companion.briefing_anchor(k, "bot", NOON) is None, None)
    yes = "[Hermes HQ ask a-1a2b3c4d: 1]"
    line = companion.offers_line(k, "bot", yes, convo(k, heads, yes, ["Remind me at 10:45", "No thanks"]), NOON)
    check("1.0.36 W2: the accepting tap anchors, and the line says a tap accepts only the accepting label", line and "accepting one" in line, line)

    # W3: a Start card notice offers no ratings; the Choices line is the last content line, after the hint and a file line
    check("1.0.36 W3: a notice with a Start card gets no rating choices", _cards.chat_ratings(k.store, {"topic": "", "card": {"prompt": "Draft a recap"}}) == [], None)
    fake = {"payload": {"text": "News", "choices": ["Useful", "Not useful", "Stop"], "reply_hint": True, "attachment": "a/b.md"}}
    out = notifier.message([fake])
    check("1.0.36 W3: Choices is the last line, after the reply hint and the file line", out.endswith("Choices: Useful \u00b7 Not useful \u00b7 Stop")
          and out.index(notifier.REPLY_HINT) < out.index("File: a/b.md") < out.index("Choices:") and out.count("Choices:") == 1, out)
    return k
