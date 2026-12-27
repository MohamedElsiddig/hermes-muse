"""Kernel acceptance part: 1.0.33 (questions as chat when the phone can answer with taps, a receipt's first renewal after today, one offer for
several subscriptions read from a screenshot). Synthetic data; every time is relative to the pinned test clock (2026-11-05 12:00 UTC)."""
import asyncio
import sqlite3
from contextlib import closing

from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()


def part_v0133_chat(base):
    from hermes_muse.kernel import cards, commitments, companion, native
    from hermes_muse.ui import Bridge

    class Surfaces:
        def __init__(self, buttons):
            self.posted, self.buttons = [], buttons

        def capable(self):
            return True

        def present(self):
            return False

        def card_buttons(self):
            return self.buttons

        async def card(self, card, session_key):
            self.posted.append(card)
            return {"ok": True, "card_id": card["id"], "status": "queued"}

    def world(name, buttons):
        (base / name).mkdir()
        host = FakeHost(lambda: NOON)
        host.chats = [{"id": "bot", "session_key": "agent:local:bot"}]
        host.sessions.bot_chats = lambda: host.chats
        host.sessions.user_source_of = lambda sid: "desktop"
        host.config = SimpleNamespace(get=lambda: {}, enabled=lambda: True)
        k = Kernel(make_home(base / name, {"native_ui": True, "ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None}),
                   adapter=host, clock=lambda: NOON)
        ui = Surfaces(buttons)
        return k, host, ui, Bridge(k, ui)

    def draft(k, n, **extra):
        return notifier.draft(k, text=f"Item {n}", upstream_id=f"gmail:message:chat{n}", title=f"T{n}", now=NOON, **extra)["id"]

    # -- a question goes to chat when no client draws card buttons --------------------------------------------------------------------
    k, host, ui, bridge = world("with", False)
    ask, news = draft(k, 1, kind="ask", options=["Merge", "Wait"]), draft(k, 2)
    asyncio.run(bridge.step())
    a, n = k.store.get(ask), k.store.get(news)
    check("1.0.33 chat: an ask with options is left to muse-deliver (flagged, no card); news is still a card",
          a["payload"]["chat_ask"] and a["state"] == "scheduled"
          and len(ui.posted) == 1 and ui.posted[0]["text"].startswith("Item 2") and n["state"] == "sent" and "chat_ask" not in n["payload"], (a, ui.posted))
    check("1.0.33 chat: muse-deliver is woken for a due one", host.woken == ["job-deliver"], host.woken)
    text = run_deliver(k, host)
    check("1.0.33 chat: the delivery text names the choices in plain words, once, after the notice",
          text.startswith("Item 1") and text.endswith("Choices: Merge \u00b7 Wait") and text.count("Choices:") == 1, text)
    check("1.0.33 chat: the worker never posts it afterwards", asyncio.run(bridge.step()) is True and len(ui.posted) == 1, ui.posted)

    for execution in host.delivered:
        host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
    k.tick()
    h = hooks.Hooks(k)
    lines = [h.open_ask_hint({"user_message": "hello"}, NOON, []) for _ in range(3)]
    check("1.0.33 chat: a delivered question still open is put to the user with clarify in their next own turns, twice at most, with its own options",
          k.store.get(ask)["state"] == "sent" and all("Merge" in lines[i][0] and "clarify" in lines[i][0] and "[Muse open question]" in lines[i][0] for i in (0, 1))
          and lines[2] == [], lines)
    k.store.set_meta("open_ask_shown", None)
    tap = {"user_message": "[Hermes HQ ask a-1a2b3c4d: 1]\nMerge?"}
    check("1.0.33 chat: a tap is the answer: no open-question line and nothing counted", h.open_ask_hint(tap, NOON, []) == [] and k.store.meta("open_ask_shown") is None, None)
    full = ["x" * (companion.BUDGET - 10)]
    check("1.0.33 chat: a line the budget drops does not spend one of the two raisings",
          h.open_ask_hint({"user_message": "hi"}, NOON, full) == [] and k.store.meta("open_ask_shown") is None
          and len(h.open_ask_hint({"user_message": "hi"}, NOON, [])) == 1, k.store.meta("open_ask_shown"))
    k.store.set_meta("open_ask_shown", None)
    patch(k.store, ask, payload={"answer": {"choice": "Merge", "note": None, "at": NOON}}, now=NOON, reason="test")
    check("1.0.33 chat: an answered question is not raised again", h.open_ask_hint({"user_message": "hi"}, NOON, []) == [], None)

    # -- code notices: a reminder's Done/Drop and a suggestion's Yes/No, never only ratings ---------------------------------
    k, host, ui, bridge = world("code", False)
    cid = commitments.add(k, "chat:a:1", what="Call the vet", due_at=NOON - 60, now=NOON - D)["id"]
    commitments.due(k, NOON)
    reminder = next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.COMMITMENT_TOPIC)
    check("1.0.33 chat: a commitment reminder asks Done / Drop; a model notice only rates",
          cards.asks(k.store, reminder["payload"]) == ["Done", "Drop"] and cards.asks(k.store, k.store.get(draft(k, 3))["payload"]) == [], cid)
    asyncio.run(bridge.step())
    flagged = k.store.get(reminder["id"])["payload"]
    said = run_deliver(k, host)
    check("1.0.33 chat: the reminder is flagged for text, no card posted for it, and its delivery names the three tap choices (1.0.37)",
          flagged["chat_ask"] and all("Call the vet" not in c["text"] for c in ui.posted) and said.endswith("Choices: Done \u00b7 Snooze 1 hour \u00b7 Drop"), said)

    # -- with a Desktop client connected, or when Hermes cannot say, nothing changes ----------------------------------------------------
    k, host, ui, bridge = world("without", True)
    ask = draft(k, 1, kind="ask", options=["Merge", "Wait"])
    asyncio.run(bridge.step())
    p = k.store.get(ask)["payload"]
    check("1.0.33 chat: a Desktop client draws card buttons: the question is a card as before, no flag, no Choices line",
          len(ui.posted) == 1 and "chat_ask" not in p and "Choices:" not in notifier.message([k.store.get(ask)]), p)
    k, host, ui, bridge = world("unknown", None)
    unknown = draft(k, 1, kind="ask", options=["Merge", "Wait"])
    asyncio.run(bridge.step())
    check("1.0.33 chat: when Hermes cannot say who is connected the question stays a card",
          len(ui.posted) == 1 and "chat_ask" not in k.store.get(unknown)["payload"], ui.posted)

    from hermes_muse.host.ui import UI

    def buttons(clients):
        def listed():
            if isinstance(clients, Exception):
                raise clients
            return clients
        return UI(SimpleNamespace(active_clients=listed), base).card_buttons()

    check("1.0.33 chat: card buttons are drawn only while a desktop client is connected (a phone or browser alone is not one; unreadable is unknown)",
          buttons([{"kind": "desktop"}, {"kind": "phone"}]) is True and buttons([{"kind": "phone"}, {"kind": None}]) is False
          and buttons([]) is False and buttons(OSError("no gateway")) is None, None)

    # -- native_ui off: the same text delivery carries the choices; choices that do not fit a tap card are left out ------------------
    (base / "off").mkdir()
    host = FakeHost(lambda: NOON)
    k = Kernel(make_home(base / "off", {"native_ui": False, "ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None}), adapter=host, clock=lambda: NOON)
    cases = (("fits", ["Merge", "Wait"]), ("four", ["One", "Two", "Three", "Four"]), ("long", ["Yes please do that now", "A" * 41]))
    for number, (label, options) in enumerate(cases, 1):
        n = draft(k, number, kind="ask", options=options)
        text = run_deliver(k, host)
        check(f"1.0.33 chat: native_ui off, {label} options: the Choices line only when 2-3 choices of at most 40 characters",
              ("Choices: Merge \u00b7 Wait" in text) == (label == "fits") and (label == "fits" or "Choices:" not in text), text)
        for execution in host.delivered:
            host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
        k.tick()
        check(f"1.0.33 chat: the {label} ask is raised again in the user's next turn, with or without the line (clarify takes any number)",
              [e["id"] for e in companion.open_asks(k, NOON)] == [n], [e["id"] for e in companion.open_asks(k, NOON)])
        patch(k.store, n, payload={"answer": {"choice": "x", "note": None, "at": NOON}}, now=NOON, reason="test")  # a model question waits for the open one

    # -- the tap is the user's own message ---------------------------------------------------------------------------------
    tap = "[Hermes HQ ask a-1a2b3c4d: 1]\nQuestion: Call the vet?\nThen: mark it done"
    check("1.0.33 tap: a tap line is not machinery, so the user's caller kind holds",
          not host_sessions.machinery(None, tap) and host_sessions.caller(platform="desktop", stored_source=lambda: "desktop",
                                                                          latest_turn=lambda: {"display_kind": None, "content": tap}) == "user", None)
    from hermes_state import SessionDB
    home = base / "db"
    home.mkdir()
    SessionDB(db_path=home / "state.db").close()
    with closing(sqlite3.connect(home / "state.db")) as db, db:
        db.execute("INSERT INTO sessions(id,source,chat_type,started_at) VALUES('s','desktop','dm',0)")
        for i, text in enumerate((tap, "[Hermes HQ ask a-1a2b3c4d: 2 send]\nx", "[Hermes HQ ask a-1a2b3c4d: other]\nremind me on Friday", "plain words")):
            db.execute("INSERT INTO messages(session_id,role,content,timestamp,message_uid) VALUES('s','user',?,?,?)", (text, i + 1, f"u{i}"))
    kept = [t["text"] for t in HostAdapter(home).sessions.user_turns(0)]
    check("1.0.33 tap: intake never sees a numbered tap (the bot's own question), but a typed answer and plain words stay",
          kept == ["[Hermes HQ ask a-1a2b3c4d: other]\nremind me on Friday", "plain words"], kept)
    return k


def part_v0133_screenshot(base):
    from hermes_muse import surface

    (base / "w").mkdir()
    clock = [NOON]
    host = FakeHost(lambda: clock[0])
    turn = [7]  # the user's latest message id in the conversation
    host.sessions.live_turn = lambda sid: {"ref": f"{sid}:{turn[0]}", "text": "", "image": True, "machinery": False}
    host.sessions.recent_image = lambda sid, since: None
    k = Kernel(make_home(base / "w", {"subscriptions": True, "start_hour": 0, "end_hour": 24}), adapter=host, clock=lambda: clock[0])
    ui, who = surface.Surface(k), {"kind": "user", "session_id": "shot"}
    items = [("Netflix", "15.49"), ("Spotify", "10.99"), ("Gym", "40.00"), ("iCloud", "2.99"), ("Hulu", "7.99"), ("News", "5.00")]

    def call(name, amount, **extra):
        data = {"name": name, "amount": amount, "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-01", "quote": "image", **extra}
        return ui.handle("muse_manage", {"action": "subscription_create", "data": data}, who)

    # no offer: the refusal says how to offer with buttons and never to ask for typed prices
    refused = call("Netflix", "15.49")
    check("1.0.33 shot: create with no offer is refused with what to do (preview, buttons, then save), never 'type the price'",
          not refused["ok"] and refused["code"] == "invalid_argument" and "preview=true" in refused["error"] and "buttons" in refused["error"]
          and "do not ask the user to type" in refused["error"] and not k.store.query("subscription"), refused)

    # one offer listing everything read; nothing is saved by it
    lines = [call(n, a, preview=True) for n, a in items]
    check("1.0.33 shot: preview saves nothing and returns the code-made line of each item",
          all(r["ok"] and r["result"]["result"] == "offered" for r in lines) and lines[0]["result"]["line"].startswith("Netflix: ")
          and lines[-1]["result"]["items"] == 6 and not k.store.query("subscription"), lines[0])
    stored = k.store.meta("subscription_items")
    check("1.0.33 shot: the offer holds ids, minor-unit numbers and short names only",
          len(stored) == 1 and {i["n"] for v in stored.values() for i in v["items"]} == {n for n, _ in items}
          and all(set(i) == {"n", "a", "c"} for v in stored.values() for i in v["items"]), stored)

    # the same turn that previewed cannot save: the user has not answered yet
    same = call("Netflix", "15.49")
    check("1.0.33 shot: a save in the turn that previewed is refused and says to ask first", not same["ok"] and "same turn" in same["error"]
          and not k.store.query("subscription"), same)

    # add all: after the user's next message every offered item saves, with no quote kept
    turn[0] = 8
    done = [call(n, a) for n, a in items[:4]]
    rows = k.store.query("subscription")
    check("1.0.33 shot: after the tap each offered item saves once with quote 'image' (several calls, one image offer)",
          all(r["ok"] and r["result"]["result"] == "created" for r in done) and len(rows) == 4 and not any(r["payload"].get("quote") for r in rows), done[-1])

    # pick some: only the chosen ones; an item not in the offer, or with another amount, is refused
    extra = call("Disney", "9.99")
    price = call("Hulu", "1.00")
    check("1.0.33 shot: an item that was not in the offer, or whose amount differs from the offer, is refused and saves nothing",
          not extra["ok"] and not price["ok"] and "not in the offer" in extra["error"] and len(k.store.query("subscription")) == 4, [extra, price])

    # an already tracked name is a duplicate, not a second row
    again = call("Netflix Premium", "15.49")  # a related name, not previewed: refused first
    typed = call("Netflix", "15.49")
    check("1.0.33 shot: a name already tracked is reported as a duplicate and not added again",
          typed["ok"] and typed["result"]["result"] == "duplicate" and len(k.store.query("subscription")) == 4 and not again["ok"], [typed, again])
    pick = [call(n, a) for n, a in items[4:5]]
    check("1.0.33 shot: pick some: a later chosen item from the same offer still saves", pick[0]["ok"] and len(k.store.query("subscription")) == 5, pick)

    # a new preview forgets the earlier confirmation; a clarify the user answered counts as one, a cancelled one does not
    turn[0] = 9
    call("Zed", "1.00", preview=True)
    host.caller = lambda session_id="", **kw: "user"
    h = hooks.Hooks(k, clock=lambda: clock[0])
    h.clarified({"questions": [{"question": "Add all?", "choices": ["None", "Add all"]}]}, json.dumps({"responses": [{"status": "cancelled"}]}), "shot", {"platform": "desktop"})
    cancelled = call("Zed", "1.00")
    h.clarified({"questions": [{"question": "Add all?", "choices": ["None", "Add all"]}]}, json.dumps({"responses": [{"status": "answered", "user_response": "Add all"}]}), "shot", {"platform": "desktop"})
    answered = call("Zed", "1.00")
    check("1.0.33 shot: in one turn a cancelled clarify confirms nothing, an answered one does (the tap is not read, turn order is)",
          not cancelled["ok"] and "same turn" in cancelled["error"] and answered["ok"] and answered["result"]["result"] == "created", [cancelled, answered])

    # forgetting anything drops the previews, so a forgotten subscription cannot be saved from an old one
    from hermes_muse.kernel import records
    call("Quux", "3.00", preview=True)
    check("1.0.33 shot: a preview is on record", bool(k.store.meta("subscription_items")), None)
    records.forget(k, k.store.query("subscription")[0], now=clock[0])
    revived = call("Quux", "3.00")
    check("1.0.33 shot: forget clears the previews and a save from one is refused", not k.store.meta("subscription_items") and not revived["ok"], revived)

    # the offer lasts two hours, belongs to its conversation, and a text message is no image
    other = ui.handle("muse_manage", {"action": "subscription_create", "data": {"name": "Hulu", "amount": "7.99", "interval_count": 1,
                      "interval_unit": "month", "next_date": "2026-12-01", "quote": "image"}}, {"kind": "user", "session_id": "elsewhere"})
    turn[0] = 12
    call("News", "5.00", preview=True)
    turn[0] = 13
    clock[0] += 3 * H
    late = call("News", "5.00")
    host.sessions.live_turn = lambda sid: {"ref": f"{sid}:8", "text": "hello", "image": False, "machinery": False}
    plain = call("Zed", "1.00", preview=True)
    check("1.0.33 shot: another conversation, an offer older than two hours, and a preview with no image are all refused",
          not other["ok"] and not late["ok"] and "preview=true" in late["error"] and not plain["ok"] and plain.get("field") == "data.preview", [other, late, plain])
    return k
