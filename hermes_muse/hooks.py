"""Main-session hooks (design 2.1, 2.7): what a private user turn sees and what it starts.

pre_llm_call injects the Health line while a high finding is open, a one-line Muse summary only when it changed
for this session, failed/staged memory-write receipts once (a staged one again a day later), a read-only line for
open commitments due today or reminded in the last 24 hours and one for active annual dates on a lead day, and one
read-only line per pending suggestion whose notice is live (repeated each turn until the user accepts or dismisses it).
These lines tell the model to offer live replies native clarify quick actions (plain text when clarify is unavailable
or cancelled); passive notices stay plain text.
post_llm_call runs one kernel tick in the background (captures the turn as a signal,
reads delivery receipts; only the muse-deliver job sends) and arms the quiet wake: 5 minutes of silence may wake the intake job early.
post_tool_call records failed/staged results of native memory writes. Saved and unconfirmed writes stay
silent. Only `user` callers count; cron runs, delegated children, turns Hermes injected into the conversation (cron
output, background process and delegation results) and group chats are ignored.
pre_gateway_dispatch takes a webhook delivery instead of a turn (preference `ingest`, default off): it is skipped only
after it is recorded for the patrol, and everything else is left to Hermes.
The one exception is Muse's own intake run (cron key memory-upkeep): pre_tool_call refuses a native memory
write that deletes an entry outright and snapshots the stores, post_tool_call records what changed (upkeep).
"""
import json
import logging
import threading
import time
from datetime import datetime

from . import health
from .host import ingress
from .host.sessions import memory_result, run_of
from .install import migrating, owned
from .kernel import commitments, dates, detectors, intake, receipts, suggestions, upkeep
from .kernel.common import clip

log = logging.getLogger(__name__)
MEMORY_TOOLS = frozenset({"memory", "skill_manage", "hindsight_retain"})
READ_ACTIONS = frozenset({"list", "view", "read", "search", "get"})
SHOWN_TITLES = 3


def _one_line(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _suggestion_instruction(sid, target, choices='["Yes","No"]', change=""):
    return (f'If the user\'s message already answers it, record it now with muse_manage feedback kind="suggestion" '
            f'id="{sid}" value="useful" (yes) or "not_useful" (no); never create the {target} directly. '
            f'Otherwise ask once in this reply with native clarify choices {choices} and record the answer the '
            f"same way at once{change}. If clarify is unavailable or cancelled, ask one plain-text question and record the "
            f"user's reply the same way. Do not ask twice and do not mention the id to the user; ask and record "
            f"without mentioning the id to the user.")


def suggestion_line(row, tz):
    """One injected line for a pending suggestion whose ask notice is live (single line, payload values are redacted)."""
    kind, sid = row.get("kind"), row["id"]
    if kind == "commitment":
        what = _one_line(row.get("what") or row.get("title"), suggestions.WHAT_MAX)
        quote = _one_line(row.get("quote"), suggestions.QUOTE_MAX)
        head = [f'[Muse suggestion {sid}] Commitment: "{what}"']
        due = row.get("due_at")
        if type(due) in (int, float):
            head.append(f"due {datetime.fromtimestamp(due, tz).strftime('%Y-%m-%d %H:%M')} profile time")
        if quote:
            head.append(f'quote: "{quote}"')
        change = (' ("Yes" -> value="useful"; "No" -> value="not_useful"; "Change time" -> value="useful" then '
                  "move the created commitment's due time with muse_manage commitment_update due_at, asking the "
                  "user for the new time first if unknown)")
        return f"{'; '.join(head)}. " + _suggestion_instruction(
            sid, "commitment or reminder", '["Yes","No","Change time"]', change)
    name = _one_line(row.get("name") or row.get("title"), suggestions.NAME_MAX)
    summary = _one_line(row.get("summary"), suggestions.SUMMARY_MAX)
    weekday = row.get("weekday")
    if type(weekday) is not int or not 0 <= weekday <= 6:
        created = row.get("created")
        weekday = datetime.fromtimestamp(created if type(created) in (int, float) else 0, tz).weekday()
    hour = row.get("hour")
    if type(hour) is not int or not 0 <= hour <= 23:
        hour = suggestions.DEFAULT_HOUR
    head = [f'[Muse suggestion {sid}] Project: "{name}" — {summary}',
            f"proposed schedule: weekly {suggestions.WEEKDAYS[weekday]} at {hour:02d}:00 profile time"]
    questions = [q for q in (row.get("questions") or []) if isinstance(q, str) and q.strip()]
    if questions:
        head.append("open questions: " + "; ".join(_one_line(q, suggestions.QUESTION_MAX) for q in questions[:suggestions.QUESTIONS_MAX]))
    return f"{'; '.join(head)}. " + _suggestion_instruction(
        sid, "goal", '["Yes","No"]', ' ("Yes" -> value="useful"; "No" -> value="not_useful")')


def _stamp(at, tz):
    return datetime.fromtimestamp(at, tz).strftime("%Y-%m-%d %H:%M")


def commitments_line(rows, now, tz):
    """One injected line for open commitments due today or reminded in the last 24 hours; read-only."""
    today = datetime.fromtimestamp(now, tz).date()
    picked = []
    for e in rows:
        p = e.get("payload") or {}
        due, reminded = p.get("due_at"), p.get("reminded_at")
        due_today = type(due) in (int, float) and datetime.fromtimestamp(due, tz).date() == today
        reminded_recent = type(reminded) in (int, float) and now - 86400 <= reminded <= now
        if not (due_today or reminded_recent):
            continue
        parts = []
        if due_today:
            parts.append(f"due {_stamp(due, tz)} profile time")
        if reminded_recent:
            parts.append(f"reminded {_stamp(reminded, tz)} profile time")
        what = _one_line(p.get("what"), commitments.WHAT_MAX)
        picked.append((p.get("due_at") is None, p.get("due_at") or 0, e["id"],
                       f'{e["id"]} "{what}" {", ".join(parts)}'))
    if not picked:
        return None
    picked.sort(key=lambda item: item[:3])
    head = "; ".join(item[3] for item in picked[:3]) + (f"; +{len(picked) - 3} more" if len(picked) > 3 else "")
    return (f"[Muse open commitments] {head}. In this reply, for a due reminder or item the user is answering, ask once "
            f'with native clarify choices ["Done","Snooze 1 hour","Snooze until tomorrow 9","Drop"] and apply the answer '
            f'with muse_manage commitment_update: "Done" -> state="done"; "Drop" -> state="dropped"; '
            f'"Snooze 1 hour" -> due_at now + 1 hour in profile time; "Snooze until tomorrow 9" -> due_at tomorrow '
            f'09:00 profile time. If clarify is unavailable or cancelled, ask one plain-text question instead and '
            f'apply the reply the same way. If the user already answered in their message, apply it directly '
            f'without clarify: "done" or "finished" -> state="done", "drop it" or "forget this reminder" -> '
            f'state="dropped", a new time -> due_at in profile time; use forget only when the user asks to delete '
            f'the record.')


def annual_date_line(rows, now, tz):
    """One injected line for active annual dates on an exact lead day; read-only."""
    today = datetime.fromtimestamp(now, tz).date()
    picked = []
    for e in rows:
        p = e.get("payload") or {}
        leads = dates.LEADS.get(p.get("kind"))
        month, day = p.get("month"), p.get("day")
        if not leads or type(month) is not int or type(day) is not int:
            continue
        try:
            occ = next(occ for occ in (dates.occurrence(year, month, day)
                                       for year in (today.year, today.year + 1))
                       if (occ - today).days in leads)
        except (StopIteration, ValueError):
            continue
        lead = (occ - today).days
        when = "today" if lead == 0 else "in 1 day" if lead == 1 else f"in {lead} days"
        label = _one_line(p.get("label"), dates.LABEL_MAX)
        picked.append(((occ, e["id"]),
                       f'{e["id"]} "{label}" ({p.get("kind")}) on {occ.isoformat()} ({when}, {lead}-day lead)'))
    if not picked:
        return None
    picked.sort(key=lambda item: item[0])
    head = "; ".join(item[1] for item in picked[:3]) + (f"; +{len(picked) - 3} more" if len(picked) > 3 else "")
    return (f"[Muse annual dates] {head}. If the user is answering one in this reply, ask once with native clarify "
            f'choices ["Keep","Stop"] and apply the answer with muse_manage feedback kind="annual_date" with its id '
            f'and value="stop" for "Stop" ("Keep" or a cancelled clarify writes nothing; a plain-text keep also '
            f'writes nothing). If clarify is unavailable or cancelled, ask one plain-text question and apply the '
            f'reply the same way; if the user already answered in their message, apply it directly without clarify. '
            f'Otherwise leave it.')


def receipt_of(tool, args, result):
    """What a native memory write that did not save needs the user to know, or None (saved, unconfirmed)."""
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    found = memory_result(text, tool)
    ops = (args or {}).get("operations") or [args or {}]
    return found and {**found, "destructive": any(isinstance(op, dict) and op.get("action") in ("patch", "replace", "remove") for op in ops)}


def titles(goals):
    return "; ".join(clip(g["payload"].get("title") or g["natural_key"], 60) for g in goals[:SHOWN_TITLES]) + \
        (f"; +{len(goals) - SHOWN_TITLES} more" if len(goals) > SHOWN_TITLES else "")


class Hooks:
    def __init__(self, kernel, *, quiet_seconds=intake.QUIET_WAKE_AFTER, clock=time.time):
        self.k, self.quiet, self.clock = kernel, quiet_seconds, clock
        self.lock, self.ticking = threading.Lock(), threading.Lock()
        self.timers, self.shown = {}, {}  # shortcut: per-process memory; a restart re-injects the summary once
        self.snapshots = {}  # tool_call_id -> memory stores before an intake write (pre and post run in one process)
        self.closed = False

    # -- pre_gateway_dispatch --------------------------------------------------------------------------
    def pre_dispatch(self, event=None, **kwargs):
        """Runs inline on the gateway's loop, so it is quick and never raises. None, not "allow", when the event is
        Hermes's: an explicit allow would also overrule other plugins."""
        try:
            item = None if self.closed else ingress.webhook_event(event)
            if item is None or migrating(self.k.home):
                return None
            outcome = detectors.ingest(self.k, item, self.clock())
            log.info("Muse webhook ingest: %s", outcome)
            return {"action": "skip", "reason": "muse_ingest"} if outcome in ("recorded", "duplicate") else None
        except Exception as exc:  # the event must reach Hermes whatever went wrong; no text in the log
            log.warning("Muse left a webhook event to Hermes: %s", type(exc).__name__)
            return None

    # -- pre_llm_call ---------------------------------------------------------------------------------
    def pre_turn(self, session_id="", **kwargs):
        if self.closed or not session_id or self.k.adapter.caller(session_id=session_id, **kwargs) != "user":
            return None
        self._cancel(session_id)
        now = self.clock()
        lines = [health.injection(self.k.home, now), self._changed(session_id, self.summary(now)),
                 self.receipts(session_id, now), self.commitment_hint(now), self.annual_date_hint(now),
                 self.suggestion_hint()]
        lines = [line for line in lines if line]
        return {"context": "\n".join(lines)} if lines else None

    def summary(self, now):
        """One line of what needs attention; empty when nothing does."""
        store, parts = self.k.store, []
        marker = migrating(self.k.home)
        if marker and (marker.get("error") or now - marker.get("at", now) > 600):
            parts.append("installation did not finish (" + clip(marker.get("error") or "still marked as migrating", 160)
                         + "); background jobs stay silent until the plugin loads cleanly")
        due = [g for g in store.due(now, kind="goal") if g["state"] == "active"]
        waiting = store.query("goal", state="waiting")
        findings = store.query("finding", state="open")
        if due:
            parts.append(f"{len(due)} goal(s) due for a check: {titles(due)}")
        if waiting:
            parts.append(f"{len(waiting)} goal(s) waiting on the user: {titles(waiting)}")
        if findings:
            parts.append(f"{len(findings)} open conversation-review finding(s)")
        return "[Muse] " + " · ".join(parts) + ". Use muse_manage for details." if parts else ""

    def _changed(self, session_id, line):
        with self.lock:
            if self.shown.get(session_id) == line:
                return None
            self.shown[session_id] = line
        return line or None

    def receipts(self, session_id, now):
        """Failed/staged receipts of this session (kernel marks each shown once; a staged one once more a day later)."""
        hits = receipts.due(self.k, session_id, now)
        if not hits:
            return None
        return receipts.explain(hits)

    def commitment_hint(self, now):
        """One line for open commitments due today or reminded in the last day; read-only, repeated each turn."""
        return commitments_line(self.k.store.query("commitment", state="open"), now, self.k.tz())

    def annual_date_hint(self, now):
        """One line for active annual dates on a lead day; read-only, repeated each turn."""
        return annual_date_line(self.k.store.query("annual_date", state="active"), now, self.k.tz())

    def suggestion_hint(self):
        """One line per pending suggestion whose ask notice is live; read-only, repeated each turn until resolved."""
        rows = suggestions.live_pending(self.k)
        if not rows:
            return None
        tz = self.k.tz()
        return "\n".join(suggestion_line(r, tz) for r in rows) or None

    # -- pre_tool_call / post_tool_call ---------------------------------------------------------------
    def intake_run(self, task_id):
        """Muse's own intake run, told by the hook's task_id alone: no session-row or schedule heuristics."""
        job = owned(self.k.adapter, "memory-upkeep")
        return bool(job) and run_of(task_id, job["id"])

    def pre_tool(self, tool_name="", args=None, task_id="", tool_call_id="", **kwargs):
        if self.closed or tool_name != "memory" or not tool_call_id or not self.intake_run(task_id):
            return None
        refused = upkeep.guard(args or {})
        if refused:
            return {"action": "block", "message": refused}
        with self.lock:
            self.snapshots[tool_call_id] = self.k.adapter.memory.stores()
        return None

    def post_tool(self, tool_name="", args=None, result=None, session_id="", tool_call_id="", **kwargs):
        with self.lock:
            before = self.snapshots.pop(tool_call_id, None)
        if before is not None:
            upkeep.record(self.k, before, self.k.adapter.memory.stores(), self.clock())
            return None
        if (self.closed or tool_name not in MEMORY_TOOLS or not session_id or not tool_call_id
                or (args or {}).get("action") in READ_ACTIONS or self.k.adapter.caller(session_id=session_id, **kwargs) != "user"):
            return None
        found = receipt_of(tool_name, args, result)
        if found:
            receipts.record(self.k, tool_call_id, session_id=session_id, tool=tool_name, now=self.clock(), **found)
        return None

    # -- post_llm_call --------------------------------------------------------------------------------
    def post_turn(self, session_id="", **kwargs):
        if self.closed or not session_id or self.k.adapter.caller(session_id=session_id, **kwargs) != "user":
            return
        self.tick_soon()
        timer = threading.Timer(self.quiet, self.quiet_wake, args=(session_id, self.clock()))
        timer.daemon = True
        with self.lock:
            old = self.timers.pop(session_id, None)
            if old:
                old.cancel()
            self.timers[session_id] = timer
        timer.start()

    def tick_soon(self):
        """One background tick at a time; a tick already running covers this turn's signal next time."""
        if migrating(self.k.home) or not self.ticking.acquire(blocking=False):
            return

        def run():
            try:
                self.k.tick()
            except Exception as exc:  # a background tick must never surface in the user's turn
                log.warning("Muse background tick failed: %s", exc)
            finally:
                self.ticking.release()
        threading.Thread(target=run, name="muse-tick", daemon=True).start()

    def quiet_wake(self, session_id, last_turn_at):
        with self.lock:
            self.timers.pop(session_id, None)
        if self.closed or migrating(self.k.home):
            return
        try:
            now = self.clock()
            self.k.tick(now)
            if intake.quiet_wake(self.k, last_turn_at, now):
                job = owned(self.k.adapter, "memory-upkeep")
                if job:
                    self.k.adapter.cron.wake(job["id"])
        except Exception as exc:
            log.warning("Muse quiet wake failed: %s", exc)

    def _cancel(self, session_id):
        with self.lock:
            timer = self.timers.pop(session_id, None)
        if timer:
            timer.cancel()

    def close(self):
        self.closed = True
        with self.lock:
            for timer in self.timers.values():
                timer.cancel()
            self.timers.clear()
