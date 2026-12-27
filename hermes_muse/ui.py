"""The gateway UI bridge (pref `native_ui`): one supervised task in the gateway process that posts due notices as
cards in the profile's Bot Chat (kernel.native). It starts from the turn hooks, ends when the pref goes off, and
whenever it cannot deliver it drops its heartbeat, so muse-deliver sends the text. It claims one notice at a time,
and after a failure backs off until a card succeeds, first re-posting any card without a known outcome.

shortcut: Bot Chat only. A messaging route keeps text delivery, since a Hermes card sends nothing to a messaging
platform; give those a native send when Muse has platform handlers. A gateway restart leaves delivery to
muse-deliver until the next turn (a cron agent turn counts) starts the worker again.
"""
import asyncio
import logging
import os
import threading
import uuid

from .host.sessions import USER_SOURCES
from .install import migrating
from .kernel import native, notifier
from .kernel.common import preferences

log = logging.getLogger(__name__)
POLL, MAX_BACKOFF = 30, 600
CARD_TIMEOUT = 35  # past the 30 s Hermes waits in the sync post_card; apost_card has no limit of its own


class Bridge:
    def __init__(self, kernel, ui):
        self.kernel, self.ui = kernel, ui
        self.owner = f"{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._running, self._closed, self._lock = False, False, threading.Lock()
        self.delay, self._recovering, self._warned = POLL, True, False
        self._calls = set()  # card posts that outlived their timeout

    def ensure(self):
        """Start the worker when the pref is on and a gateway runs here; cheap, never raises (a turn is waiting)."""
        try:
            if self._running or not preferences(self.kernel.home)["native_ui"]:
                return
            with self._lock:
                if not (self._running or self._closed):
                    self._running = True
                    self._running = self.ui.spawn(self.run, self._ended)
        except Exception as exc:  # every turn comes here, so once is enough
            self._running = False
            if not self._warned:
                self._warned = True
                log.warning("Muse UI worker not started: %s", exc)

    def _ended(self):
        self._running = False

    async def run(self):
        self.delay, self._recovering = POLL, True
        while not self._closed:
            try:
                ok = await self.step()
                if ok is None:
                    return
            except Exception as exc:  # CancelledError passes: the host is unloading
                log.warning("Muse UI worker step failed: %s", exc)
                ok = self._failed()
            if not ok:  # stand down, so muse-deliver is not blocked while this worker fails
                await asyncio.to_thread(self._rest)
            await asyncio.sleep(self.delay)

    def _failed(self):
        self.delay = min(self.delay * 2, MAX_BACKOFF)
        return False

    async def step(self):
        """One poll: True, False after a failure (backed off), None when the pref is off (stop)."""
        target = await asyncio.to_thread(self._target)
        if not target:
            await asyncio.to_thread(self._rest)
            return None if target is None else True
        job, chat = target
        if self._recovering or self.delay > POLL:
            if not await self._recover(chat):
                return self._failed()
            self._recovering = False
        message, now, presence = {}, self.kernel.clock(), self.ui.present()
        while True:  # one at a time, so a post that hangs or a crash strands only one notice
            claiming = asyncio.ensure_future(asyncio.to_thread(self._claim, job, chat["id"], now, presence, message))
            try:
                claimed = await asyncio.shield(claiming)
            except asyncio.CancelledError:  # unload mid-claim: the thread still claims, and nothing was posted
                await self._release(await claiming)
                raise
            if not claimed:
                return True
            outcome = await self._post(claimed[0], chat)
            if outcome != "next":
                return True if outcome == "limited" else self._failed()

    async def _post(self, e, chat):
        """Post one claimed notice: "next", "limited" (the rest wait for the next poll) or "failed"."""
        try:
            card = await asyncio.to_thread(native.card, self.kernel, e)
        except BaseException:
            await self._release([e])
            raise
        answer = await self._send(card, chat["session_key"])
        await asyncio.to_thread(self._record, e["id"], answer)
        if answer.get("ok") or answer.get("error") == "invalid_card":  # the latter is about this notice only
            return "next"
        return "limited" if answer.get("error") == "rate_limited" else "failed"

    async def _send(self, card, session_key):
        if len(card["text"]) > native.CARD_MAX:  # Hermes would refuse it; muse-deliver has no such limit
            return {"ok": False, "error": "invalid_card"}
        call = asyncio.ensure_future(self.ui.card(card, session_key))
        self._calls.add(call)
        call.add_done_callback(self._calls.discard)
        try:  # shielded: cancelling it would not tell whether the card landed
            answer = await asyncio.wait_for(asyncio.shield(call), CARD_TIMEOUT)
        except asyncio.TimeoutError:
            return {"ok": False, "error": "timeout", "certain": False}
        if answer.get("ok"):
            self.delay = POLL  # only a card that landed shows the worker works again
        return answer

    async def _recover(self, chat):
        """Re-post the cards without a known outcome; False when none of those left could be settled now."""
        settled = False
        pending = await asyncio.to_thread(native.uncertain, self.kernel, chat, self.kernel.clock())
        for e, ready in sorted(pending, key=lambda item: not item[1]):
            if not ready:
                return settled
            if not await asyncio.to_thread(native.probe, self.kernel, e["id"]):
                continue
            card = await asyncio.to_thread(native.card, self.kernel, e)
            answer = await self._send(card, chat["session_key"])
            await asyncio.to_thread(native.probed, self.kernel, e["id"], answer, self.kernel.clock())
            if not answer.get("ok") and answer.get("error") != "card_conflict":
                return False
            settled = settled or bool(answer.get("ok"))
        return True

    async def _release(self, notices):
        """Claimed and never posted: surely not shown, so muse-deliver sends the text."""
        for e in notices:
            await asyncio.to_thread(self._record, e["id"], {"ok": False, "error": "gateway_unavailable"})

    def _target(self):
        """(deliver job, Bot Chat row) when cards can be delivered now, () when not, None when the pref is off."""
        k = self.kernel
        prefs = preferences(k.home)
        if not prefs["native_ui"]:
            return None
        if not k.adapter.config.enabled() or migrating(k.home) or not self.ui.capable():
            return ()
        k.tick()
        job = k.adapter.cron.job(notifier.DELIVER)
        # a paused job means the user paused delivery; any other route is not Bot Chat's to take
        if not job or not job.get("enabled") or job.get("deliver") != native.ROUTE \
                or prefs.get("deliver") not in (None, native.ROUTE):
            return ()
        chats = [c for c in k.adapter.sessions.bot_chats()
                 if c.get("session_key") and k.adapter.sessions.user_source_of(c["id"]) in USER_SOURCES]
        return (job, chats[0]) if len(chats) == 1 else ()

    def _claim(self, job, chat_id, now, presence, message):
        k = self.kernel
        if self.delay == POLL:  # a failing worker holds nothing back from muse-deliver
            native.beat(k.store, self.owner, k.clock())  # before claiming, so muse-deliver leaves these alone
        native.to_chat(k, job, now, self.ui.card_buttons())
        return notifier.claim(k, job, None, now, presence=presence, native=chat_id, message=message)

    def _record(self, notice_id, answer):
        native.result(self.kernel, notice_id, answer, self.kernel.clock())

    def _rest(self):
        try:
            native.rest(self.kernel.store, self.owner)
        except Exception as exc:  # it goes stale by itself
            log.warning("Muse UI heartbeat not cleared: %s", exc)

    def close(self):
        self._closed = True
        if self._running:
            self._rest()
