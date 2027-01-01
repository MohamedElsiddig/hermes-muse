"""Kernel: one profile's Store v2 and HostAdapter behind the calls the judgment layer and hooks need."""
import logging
import time

from ..host import resolve_home
from .common import D
from . import artifacts, bgmodel, assignments, brief, checkins, claims, commitments, companion, dated, dates, deck, detectors, editions, funnel, goals, intake, journal, learned, logofetch, lookback, loops, meetings, notifier, packets, ponder, promises, recheck, retention, review, reviews, routines, runs, subscriptions, suggestions, touch, usage, wins
from .store import Store

log = logging.getLogger(__name__)
FULL_TICK, FULL_EVERY = "last_full_tick", 60  # a tick within this many seconds of a full one skips the heavy steps
HEAVY = {"artifacts", "journal", "packet_clips", "retention", "funnel", "logos"}


class Kernel:
    def __init__(self, home, *, adapter=None, store=None, clock=time.time):
        # Resolved: content_io walks the path with O_NOFOLLOW, so a symlinked prefix (/var -> /private/var) must go.
        self.home, self.clock = resolve_home(home), clock
        if adapter is None:
            from ..host import HostAdapter
            adapter = HostAdapter(home)
        self.adapter = adapter
        (self.home / "muse").mkdir(parents=True, exist_ok=True)
        self._store = store

    @property
    def store(self):
        """Opened on first use: opening writes (schema check), so plugin registration must not do it."""
        if self._store is None:
            self._store = Store.for_home(self.home, clock=self.clock)
        return self._store

    def tz(self):
        return self.adapter.now().tzinfo

    def settings(self):
        return self.adapter.config.get()

    def _now(self, now):
        return self.clock() if now is None else now

    # -- judgment layer ----------------------------------------------------------------------------
    def build_packet(self, job, now=None):
        """{id, type, items, schema, budget[, context]}; id None means nothing to do (stay silent)."""
        return packets.build(self, job, self._now(now))

    def read(self, packet_id, ref, offset=0, now=None):
        return packets.read(self, packet_id, ref, offset, self._now(now))

    def observe(self, packet_id, source_id, items, limitation_code=None, error=None, now=None, measure=None):
        return packets.observe(self, packet_id, source_id, items, limitation_code, error, self._now(now), measure)

    def submit(self, packet_id, results, now=None):
        return packets.submit(self, packet_id, results, self._now(now))

    def start_run(self, job, *, job_id, execution_id, packet_id=None, now=None):
        return runs.start(self, job, job_id=job_id, execution_id=execution_id, packet_id=packet_id, now=self._now(now))

    # -- clock ---------------------------------------------------------------------------------------
    def tick(self, now=None, *, logos=False):
        """One tick (see _tick) over a single read connection. `logos` lets this tick fetch missing subscription icons from the
        services' own websites: only the hourly intake run passes it, never delivery, hooks or the Dashboard."""
        with self.store.reading():
            return self._tick(now, logos)

    def _tick(self, now, logos=False):
        """Every due business exit once, in dependency order; idempotent and safe from concurrent processes.

        Receipts are read before store TTLs move `sending` to `unknown`; watches renew before they expire.
        Nothing is sent here: only the muse-deliver run claims and prints notices (entry.deliver).
        One failing step is reported and does not stop the others. The steps that read the history (packet clips, journal,
        artifacts, retention, funnel, logos) run only when no full tick ran in the last FULL_EVERY seconds: every cron
        run ticks, and several start together. Receipts, deadlines, reminders and detectors run every time.
        """
        now = self._now(now)
        try:
            ticked = self.store.meta(FULL_TICK)
        except Exception as exc:  # an unreadable store fails the steps below, which report it
            log.warning("Muse kernel tick could not read %s: %s", FULL_TICK, exc)
            ticked = None
        full = ticked is None or not 0 < now - ticked < FULL_EVERY
        report, errors = {}, {}
        moved = []

        def step(name, fn):
            try:
                report[name] = fn()
            except Exception as exc:  # reported for Health; the remaining steps still run
                log.warning("Muse kernel tick step %s failed: %s", name, exc)
                errors[name] = f"{type(exc).__name__}: {exc}"

        def heavy(name, fn):
            if full:
                step(name, fn)

        step("goals_synced", lambda: goals.sync(self, now))
        step("signals_captured", lambda: intake.capture(self, now))
        step("signals_requeued", lambda: intake.requeue(self, now))
        step("receipts", lambda: notifier.reconcile(self, now))
        step("watches", lambda: self._watches(goals.watches(self, now)))
        step("expired", lambda: moved.extend(self.store.tick(now)) or len(moved))
        step("claims", lambda: claims.expire(self, now))
        step("lookback", lambda: lookback.tick(self, now))
        step("editions", lambda: editions.tick(self, now))
        heavy("artifacts", lambda: artifacts.sweep(self, now))
        heavy("cards", lambda: deck.sweep(self, now))
        heavy("routines", lambda: routines.tick(self, now))
        heavy("learned", lambda: learned.tick(self, now))
        if logos:  # a network wait belongs in one regular background run, not in every tick
            heavy("logos", lambda: logofetch.tick(self, now))
        step("suggestions", lambda: suggestions.due(self, now))
        heavy("journal", lambda: journal.sweep(self, now))
        step("commitments", lambda: commitments.due(self, now))
        step("dates", lambda: dates.due(self, now))
        step("dated", lambda: dated.tick(self, now))
        step("subscriptions", lambda: subscriptions.tick(self, now))
        step("loops", lambda: loops.due(self, now))
        step("touch", lambda: touch.tick(self, now))
        heavy("wins", lambda: wins.tick(self, now))
        step("reviews", lambda: reviews.tick(self, now))
        step("meetings", lambda: meetings.tick(self, now))
        step("promise_notices", lambda: promises.due(self, now))  # before expire: a promise a little past its time is still raised
        step("promises", lambda: companion.expire(self, now))
        step("brief", lambda: brief.due(self, now))
        step("prep", lambda: checkins.prep_tick(self, now))
        step("checkins", lambda: checkins.tick(self, now))
        step("rechecks", lambda: recheck.timeouts(self, now))
        heavy("packet_clips", lambda: packets.clip_expired(self, now - D, now))
        step("watch_jobs_paused", lambda: sum(self._pause(self.store.get(m["id"]), "watch expired")
                                              for m in moved if m["kind"] == "watch"))
        step("assignments", lambda: assignments.sweep(self, now))
        step("detectors", lambda: detectors.tick(self, now))
        step("fade", lambda: goals.fade(self, now))  # after detectors, so a reached deadline is heard first
        step("findings", lambda: review.sweep(self, now))
        step("ponder_times", lambda: ponder.tick(self, now))
        step("background_model", lambda: bgmodel.tick(self, now))
        step("health_followup", lambda: notifier.health_followup(self, now))
        step("runs_closed", lambda: runs.check(self, now))
        step("shadow", lambda: packets.shadow_tick(self, now))
        step("usage", lambda: usage.tick(self, now))
        heavy("retention", lambda: retention.run(self, now))
        heavy("funnel", lambda: funnel.rollup(self, now))
        if full and not errors.keys() & HEAVY:  # a failed heavy step is tried again on the next tick, not in a minute's time
            step("full_tick", lambda: self.store.set_meta(FULL_TICK, now))
        return {**report, **({"errors": errors} if errors else {})}

    def _pause(self, watch, reason):
        job_id = watch["payload"].get("job_id")
        return bool(job_id) and bool(self.adapter.cron.pause(job_id, reason))

    def _watches(self, result):
        for watch in result["stopped"]:
            self._pause(watch, "goal closed")
        return {"renewed": result["renewed"], "stopped": len(result["stopped"])}
