"""Kernel acceptance part: 1.0.33 (questions as chat when the phone can answer with taps, a receipt's first renewal after today, one offer for
several subscriptions read from a screenshot). Synthetic data; every time is relative to the pinned test clock (2026-11-05 12:00 UTC)."""
import asyncio
import sqlite3
from contextlib import closing

from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()


def part_v0133_chat(base):
    from hermes_muse.kernel import cards, commitments, native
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
    check("1.0.33 chat: an ask with options is left to muse-deliver (flagged with its labels, no card); news is still a card",
          a["payload"]["chat_ask"] and a["payload"]["choices"] == ["Merge", "Wait"] and a["state"] == "scheduled"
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
    lines = [h.open_ask_hint(NOON, []) for _ in range(3)]
    check("1.0.33 chat: a delivered question still open is put to the user with clarify in their next own turns, twice at most, with its own options",
          k.store.get(ask)["state"] == "sent" and all("Merge" in lines[i][0] and "clarify" in lines[i][0] and "[Muse open question]" in lines[i][0] for i in (0, 1))
          and lines[2] == [], lines)
    k.store.set_meta("open_ask_shown", None)
    patch(k.store, ask, payload={"answer": {"choice": "Merge", "note": None, "at": NOON}}, now=NOON, reason="test")
    check("1.0.33 chat: an answered question is not raised again", h.open_ask_hint(NOON, []) == [], None)

    # -- code notices: a reminder's Done/Drop and a suggestion's Yes/No, never only ratings ---------------------------------
    k, host, ui, bridge = world("code", False)
    cid = commitments.add(k, "chat:a:1", what="Call the vet", due_at=NOON - 60, now=NOON - D)["id"]
    commitments.due(k, NOON)
    reminder = next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.COMMITMENT_TOPIC)
    check("1.0.33 chat: a commitment reminder asks Done / Drop; a model notice only rates",
          cards.asks(k.store, reminder["payload"]) == ["Done", "Drop"] and cards.asks(k.store, k.store.get(draft(k, 3))["payload"]) == [], cid)
    asyncio.run(bridge.step())
    flagged = k.store.get(reminder["id"])["payload"]
    check("1.0.33 chat: the reminder is flagged for text with its two choices, no card posted for it",
          flagged["chat_ask"] and flagged["choices"] == ["Done", "Drop"] and all("Call the vet" not in c["text"] for c in ui.posted), ui.posted)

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
