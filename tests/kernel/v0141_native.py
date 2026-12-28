"""Kernel acceptance part: 1.0.41 native cards carry statements only; every notice that asks the user something is left to muse-deliver. Synthetic data."""
import asyncio

from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()


def part_v0141_native(base):
    from hermes_muse.kernel import native

    from hermes_muse.ui import Bridge

    class Surfaces:
        posted = None

        def __init__(self):
            self.posted = []

        def capable(self):
            return True

        def present(self):
            return False

        async def card(self, card, session_key):
            self.posted.append(card)
            return {"ok": True, "card_id": card["id"], "status": "queued"}

    (base / "n").mkdir()
    host = FakeHost(lambda: NOON)
    host.chats = [{"id": "bot", "session_key": "agent:local:bot"}]
    host.sessions.bot_chats = lambda: host.chats
    host.sessions.user_source_of = lambda sid: "desktop"
    host.config = SimpleNamespace(get=lambda: {}, enabled=lambda: True)
    k = Kernel(make_home(base / "n", {"native_ui": True, "ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None}), adapter=host, clock=lambda: NOON)
    ui = Surfaces()
    bridge = Bridge(k, ui)

    def draft(n, text, **extra):
        return notifier.draft(k, text=text, upstream_id=f"gmail:message:nat{n}", title=f"T{n}", now=NOON, **extra)["id"]

    tell = draft(1, "The invoice was paid.")
    asked = draft(2, "Heads up on the contract. Want me to draft a reply?")
    ask = draft(3, "Which one?", kind="ask")
    checkin = draft(4, "Morning summary.", topic=notifier.CHECKIN_TOPIC)
    promise = draft(5, "Checking back.", topic=notifier.PROMISE_TOPIC)
    kinds = {i: native.asks_user(k.store, k.store.get(i)["payload"]) for i in (tell, asked, ask, checkin, promise)}
    check("1.0.41 native: a statement is a tell; a question, an ask, a check-in and a promise are not",
          kinds == {tell: False, asked: True, ask: True, checkin: True, promise: True}, kinds)
    asyncio.run(bridge.step())
    check("1.0.41 native: only the statement is posted as a card; the rest wait for muse-deliver (flagged chat_ask, still scheduled)",
          len(ui.posted) == 1 and ui.posted[0]["text"].startswith("The invoice was paid.") and k.store.get(tell)["state"] == "sent"
          and all(k.store.get(i)["payload"]["chat_ask"] and k.store.get(i)["state"] == "scheduled" for i in (asked, ask, checkin, promise)), ui.posted)
    check("1.0.41 native: muse-deliver is woken for the due questions", "job-deliver" in host.woken, host.woken)
    text = run_deliver(k, host)
    check("1.0.41 native: muse-deliver then sends them as text", "Want me to draft a reply?" in text and "Which one?" in text, text)

    now = draft(6, "Did Session 1 happen? If not, want a reminder today at 6 PM?", topic=notifier.CHECKIN_TOPIC, priority="urgent")
    host.woken.clear()
    asyncio.run(bridge.step())
    check("1.0.41 native: an urgent check-in question is not a card and muse-deliver is woken at once",
          len(ui.posted) == 1 and k.store.get(now)["payload"]["chat_ask"] and "job-deliver" in host.woken, host.woken)

    return k


def part_v0141_native_race(base):
    from hermes_muse.kernel import native
    (base / "r").mkdir()
    host = FakeHost(lambda: NOON)
    k = Kernel(make_home(base / "r", {"native_ui": True, "ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None}), adapter=host, clock=lambda: NOON)
    host.cron.job("deliver")["deliver"] = "bot-chat"
    asking = ("Ready?\u00a0\U0001F642", "All set. Anything to add？", "Notes are in. Let me know if you want a summary.", "Heads up.\nWant me to draft it?\nThanks.")
    for n, text in enumerate(asking):
        draft = notifier.draft(k, text=text, upstream_id=f"gmail:message:race{n}", title=f"R{n}", now=NOON)
        check(f"1.0.41 native: question form {n} is recognised", native.asks_user(k.store, draft["payload"]), text)
    check("1.0.41 native: a statement is not", not native.asks_user(k.store, {"text": "The invoice was paid. See you soon."}), None)
    tell = notifier.draft(k, text="Paid.", upstream_id="gmail:message:race9", title="P", now=NOON)["id"]
    claimed = notifier.claim(k, host.cron.job("deliver"), None, NOON, native="chat")  # no to_chat ran: the claim itself leaves the questions
    check("1.0.41 native: a question drafted after to_chat is never claimed as a card; the statement is",
          [e["id"] for e in claimed] == [tell], [e["payload"].get("text") for e in claimed])
    urgent = notifier.draft(k, text="Did Session 1 happen? Want a reminder?", upstream_id="gmail:message:race10", title="U", now=NOON,
                            topic=notifier.CHECKIN_TOPIC, priority="urgent")["id"]
    check("1.0.41 native: an urgent check-in question wakes muse-deliver when drafted", "job-deliver" in host.woken and k.store.get(urgent)["state"] == "scheduled", host.woken)
    return k
