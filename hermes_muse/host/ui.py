"""The gateway surfaces the UI worker uses: cards, client presence and a supervised task. Every method answers
plainly and never raises, and on an older Hermes, outside a gateway process or under plugins.isolation: host
there is no gateway loop or card method, so the answer is always "cannot"."""
import asyncio
import contextvars
import logging

from . import profile_scope

log = logging.getLogger(__name__)
PRESENT = 300  # a client with input this recent has its user at it
NAME = "hermes-muse:ui"


class UI:
    def __init__(self, ctx, home):
        self.ctx, self.home = ctx, home

    def loop(self):
        """The running gateway's event loop, else None."""
        try:
            from hermes_cli.plugin_messages import _gateway_loop
            return _gateway_loop()[1]
        except Exception:  # an older or absent gateway
            return None

    def capable(self):
        """This Hermes has cards and the user granted conversation.cards."""
        if not all(callable(getattr(self.ctx, n, None)) for n in ("apost_card", "spawn_task", "has_capability")):
            return False
        try:
            with profile_scope(self.home):
                return bool(self.ctx.has_capability("conversation.cards"))
        except Exception as exc:
            log.warning("Muse cannot read the card grant: %s", exc)
            return False

    def spawn(self, run, done):
        """Start coroutine function `run` as a supervised task on the gateway loop, from any thread; `done()` is
        called once it ends or could not start. False without a gateway or card support."""
        loop = self.loop()
        if loop is None or not callable(getattr(self.ctx, "spawn_task", None)):
            return False

        def start():
            try:
                self.ctx.spawn_task(run(), name=NAME).add_done_callback(lambda _task: done())
            except Exception as exc:
                log.warning("Muse could not start its UI worker: %s", exc)
                done()

        try:  # a fresh context: the worker must not inherit the calling turn's session
            loop.call_soon_threadsafe(start, context=contextvars.Context())
        except RuntimeError:  # the loop is closing
            return False
        return True

    def present(self):
        """Whether the user touched a connected client within PRESENT seconds. Timing only, never authorization;
        unknown is False. `can_alert` is not presence: Desktop reports it however long the user has been away."""
        try:
            with profile_scope(self.home):
                return any(isinstance(c.get("idle_seconds"), (int, float)) and c["idle_seconds"] < PRESENT
                           for c in self.ctx.active_clients())
        except Exception:
            return False

    def card_buttons(self):
        """Whether a client that draws a card's buttons is connected. True with a `desktop` client (Muse's Desktop plugin draws the
        directive). False when Hermes lists its clients and none is one, an empty list included: the phone, web and TUI show a card as
        plain text, and with nobody connected a card would sit unseen, so a question goes out as text the user answers in chat. None when
        Hermes cannot say (older Hermes, no gateway): cards stay. shortcut: the kind is the client's own claim, and a connected Desktop
        may not be the one the user is at."""
        try:
            with profile_scope(self.home):
                return any(c.get("kind") == "desktop" for c in self.ctx.active_clients())
        except Exception:
            return None

    async def card(self, card, session_key):
        try:
            answer = await self.ctx.apost_card(card, session_key=session_key)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Muse card post raised: %s", exc)
            answer = None
        return answer if isinstance(answer, dict) else {"ok": False, "error": "exception", "certain": False}
