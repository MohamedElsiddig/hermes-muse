"""The gateway UI bridge (pref `native_ui`): one supervised task in the gateway process that posts due notices as
cards in the profile's Bot Chat (kernel.native). It starts from the turn hooks, ends when the pref goes off, and
whenever it cannot deliver it drops its heartbeat, so muse-deliver sends the text.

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


class Bridge:
    def __init__(self, kernel, ui):
        self.kernel, self.ui = kernel, ui
        self.owner = f"{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._running, self._closed, self._lock = False, False, threading.Lock()

    def ensure(self):
        """Start the worker when the pref is on and a gateway runs here; cheap, never raises (a turn is waiting)."""
        try:
            if self._running or not preferences(self.kernel.home)["native_ui"]:
                return
            with self._lock:
                if not (self._running or self._closed):
                    self._running = True
                    self._running = self.ui.spawn(self.run, self._ended)
        except Exception as exc:
            self._running = False
            log.warning("Muse UI worker not started: %s", exc)

    def _ended(self):
        self._running = False

    async def run(self):
        delay = POLL
        while not self._closed:
            try:
                ok = await self.step()
                if ok is None:
                    return
            except Exception as exc:  # CancelledError passes: the host is unloading
                log.warning("Muse UI worker step failed: %s", exc)
                ok = False
            if ok:
                delay = POLL
            else:  # stand down, so muse-deliver is not blocked while this worker fails
                await asyncio.to_thread(self._rest)
                delay = min(delay * 2, MAX_BACKOFF)
            await asyncio.sleep(delay)

    async def step(self):
        """One poll: True, False after a failed card (back off), None when the pref is off (stop)."""
        target = await asyncio.to_thread(self._target)
        if not target:
            await asyncio.to_thread(self._rest)
            return None if target is None else True
        job, session_key = target
        claiming = asyncio.ensure_future(asyncio.to_thread(self._claim, job, self.ui.present()))
        try:
            pending = list(await asyncio.shield(claiming))
        except asyncio.CancelledError:  # unload mid-claim: the thread still claims, and nothing was posted
            await self._release(await claiming)
            raise
        ok = True
        try:
            while pending and ok:
                card = await asyncio.to_thread(native.card, self.kernel, pending[0])  # still releasable if it raises
                e = pending.pop(0)
                answer = await self.ui.card(card, session_key)
                await asyncio.to_thread(self._record, e["id"], answer)
                ok = bool(answer.get("ok")) or answer.get("error") == "rate_limited"
        finally:
            await self._release(pending)
        return ok

    async def _release(self, notices):
        """Claimed and never posted: surely not shown, so muse-deliver sends the text."""
        for e in notices:
            await asyncio.to_thread(self._record, e["id"], {"ok": False, "error": "gateway_unavailable"})

    def _target(self):
        """(deliver job, Bot Chat route key) when cards can be delivered now, () when not, None when the pref is off."""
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
        chats = [c["session_key"] for c in k.adapter.sessions.bot_chats()
                 if c.get("session_key") and k.adapter.sessions.user_source_of(c["id"]) in USER_SOURCES]
        return (job, chats[0]) if len(chats) == 1 else ()

    def _claim(self, job, presence):
        k, now = self.kernel, self.kernel.clock()
        native.beat(k.store, self.owner, now)  # before claiming, so muse-deliver leaves these alone
        return notifier.claim(k, job, None, now, presence=presence, native=True)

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
