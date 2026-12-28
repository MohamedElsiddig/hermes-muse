"""Read-only dashboard views of one profile: Feed, ideas, goals, recent runs and open review findings from Store v2
and the content files.

Opens state-v2.db read-only and never repairs or writes. Lists page by a plain offset cursor; an article
or goal body pages by offset and is pinned to the revision of its first page.
"""
import logging
import time
from collections import Counter
from pathlib import Path

from .content_io import Files, revision
from . import install
from .host import HostAdapter, cron as host_cron
from .host.sessions import redact
from .kernel import calendar_view, candidates, fence, cards, checkins, commitments, dates, deck, followups, funnel, goals, journal, loops, notifier, ops, subscriptions, why as kernel_why
from .kernel.common import D, clip, preferences
from .kernel.core import Kernel
from .kernel.records import FEED_DIR
from .kernel.store import Store
from .kernel.store.keys import SOURCE_ID

log = logging.getLogger(__name__)
BODY_MAX = 24000
RUN_DAYS = 7  # runs listed: those that started or ended in this window
NOTICE_DAYS = 14  # sent notices listed: those sent in this window
NOTICE_TITLE_MAX, NOTICE_TEXT_MAX = 160, 400
TITLE_MAX = 200
FOUND = 5  # observed source items named per run
SUMMARY = ("title", "status", "created", "updated", "goal_id", "interest_id", "why", "rationale", "deadline",
           "next_check_at", "waiting_user", "blocked", "no_fade")


class NotFound(LookupError):
    pass


def summary(entity_id, record):
    out = {"id": entity_id, **{k: record[k] for k in SUMMARY if record.get(k) is not None}}
    if isinstance(record.get("sources"), list):
        out["source_count"] = len(record["sources"])
    if record.get("progress"):
        out["latest_progress"] = dict(record["progress"][-1])
    return {k: v[:512] if isinstance(v, str) else v for k, v in out.items()}


def run_summary(store, e):
    """What one run was given and did, from its packet: item kinds, items handled, source items observed."""
    p, events = e["payload"], store.events(e["id"])
    out = {"id": e["id"], "job": p.get("job"), "state": e["state"], "started": events[0]["at"] if events else None,
           "ended": None if e["state"] == "running" else e["state_since"]}
    packet = store.get(p["packet_id"]) if p.get("packet_id") else None
    if packet:
        pp = packet["payload"]
        observed = pp.get("observed") or []
        out.update(items=len(pp.get("items") or []), item_kinds=dict(Counter(i.get("kind") for i in pp.get("items") or [])),
                   handled=len(pp.get("handled") or []), observed=len(observed),
                   found=[clip(str(o.get("title") or ""), 160) for o in observed[:FOUND] if o.get("title")])
    return out


def _clip(value, limit):
    return clip(value, limit) if isinstance(value, str) else value


def page(items, cursor, limit):
    offset = int(cursor) if str(cursor or "").isdigit() else 0
    end = offset + max(1, min(int(limit), 100))
    return {"items": items[offset:end], "next_cursor": str(end) if end < len(items) else None,
            "complete": end >= len(items), "total": len(items)}


class Views:
    def __init__(self, home):
        self.home = Path(home)
        self.files = Files(self.home)

    def store(self):
        path = self.home / "muse" / "state-v2.db"
        return Store(path, readonly=True) if path.is_file() else None

    def entities(self, kind, state):
        store = self.store()
        return store.query(kind, state=state) if store else []

    def feed_path(self, e):
        return e["payload"].get("path") or f"{FEED_DIR}/{e['natural_key']}.md"

    def feed_body(self, e):
        try:
            return self.files.read(self.feed_path(e))
        except FileNotFoundError:
            return b""

    def goal_records(self):
        found = (goals.read(self.home, slug) for slug in self.files.names(goals.ROOT))
        return [f for f in found if f]

    # -- lists ---------------------------------------------------------------------------------------
    def feed(self, query=None, topic=None, cursor=None, limit=25):
        items = []
        for e in self.entities("feed", "published"):
            p = e["payload"]
            if topic and topic not in (p.get("goal_id"), p.get("interest_id")):
                continue
            if query and query.casefold() not in (str(p.get("title")) + " " + self.feed_body(e).decode("utf-8", "replace")).casefold():
                continue
            items.append(summary(e["id"], p))
        items.sort(key=lambda r: (-(r.get("created") or 0), r["id"]))
        return page(items, cursor, limit)

    def ideas(self, cursor=None, limit=25):
        items = sorted((summary(e["id"], e["payload"]) for e in self.entities("idea", "active")),
                       key=lambda r: (-(r.get("created") or 0), r["id"]))
        return page(items, cursor, limit)

    def goals(self, status=None, cursor=None, limit=25):
        rows = []
        for record, _, _ in self.goal_records():
            if status and (record.get("status") == "active") != (status == "open"):
                continue
            rows.append(summary(record["id"], record))

        def order(r):  # needs you, blocked, in progress; closed last, newest first
            if r.get("status") != "active":
                return (3, -(r.get("updated") or 0), r["id"])
            return (0 if r.get("waiting_user") else 1 if r.get("blocked") else 2, r.get("next_check_at") or 0, r["id"])
        return page(sorted(rows, key=order), cursor, limit)

    def runs(self, cursor=None, limit=25, now=None):
        """Job runs of the last RUN_DAYS, newest first. A run is recorded only when its job had work (a packet); the
        outcome is computed by code from the host's execution status and the packet's dispositions."""
        store = self.store()
        if store is None:
            return {**page([], cursor, limit), "days": RUN_DAYS}
        now = time.time() if now is None else now
        listed = page(store.query("run", since=now - RUN_DAYS * D), cursor, limit)
        return {**listed, "days": RUN_DAYS, "items": [run_summary(store, e) for e in listed["items"]]}

    def notices(self, cursor=None, limit=25, now=None):
        """Sent notices of the last NOTICE_DAYS, newest first: rating metadata and clipped title/text only."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        now = time.time() if now is None else now
        items = []
        lines = kernel_why.latest_lines(store, now - NOTICE_DAYS * D, HostAdapter(self.home).now().tzinfo)
        for e in store.query("notice", state="sent"):
            p = e["payload"]
            if p.get("forgotten"):
                continue
            sent_at = p.get("sent_at")
            if not isinstance(sent_at, (int, float)) or isinstance(sent_at, bool):
                sent_at = e["state_since"]
            if sent_at is None or sent_at < now - NOTICE_DAYS * D:
                continue
            cat = notifier.category(p)
            feedback = p.get("feedback")
            rating = feedback.get("value") if isinstance(feedback, dict) and feedback.get("value") in notifier.FEEDBACK_VALUES else None
            items.append({"id": e["id"], "state": e["state"], "kind": p.get("kind"), "priority": p.get("priority"),
                          "topic": p.get("topic") or "", "category": cat,
                          "why_line": lines.get(e["id"]),
                          "rateable": bool(e["state"] == "sent" and cat not in notifier.CODE_CATEGORIES),
                          "rating": rating, "sent_at": sent_at,
                          "title": clip(p.get("title") or "", NOTICE_TITLE_MAX),
                          "text": clip(p.get("text") or "", NOTICE_TEXT_MAX),
                          **({"card": {"state": card, "prompt": p["card"].get("prompt") or "Reply draft",
                                       "undo": card == "hidden" and now - p["card"]["hidden"] <= deck.UNDO,
                                       **({"draft": True} if "draft" in p["card"] else {})}}
                             if (card := deck.state(e, now)) else {})})
        items.sort(key=lambda r: (-(r["sent_at"] or 0), r["id"]))
        return page(items, cursor, limit)

    def decisions(self, stage=None, reason=None, category=None, days=7, cursor=None, limit=25, now=None):
        """Why notices were sent, held or dropped in the last `days` days, newest first (kernel.why.decisions)."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        now = time.time() if now is None else now
        wanted = {f: v for f, v in (("stage", stage), ("reason", reason), ("category", category)) if v}
        return page([r for r in kernel_why.decisions(store, now - days * D, HostAdapter(self.home).now().tzinfo) if wanted.items() <= r.items()], cursor, limit)

    def notice(self, card):
        """One notice card's text and the buttons it offers now (K13-T22)."""
        store = self.store()
        found = cards.view(store, HostAdapter(self.home), card, home=self.home) if store else None
        if found is None:
            raise NotFound("no such notice")
        return found

    def commitments(self, state="open", cursor=None, limit=25):
        """Commitments: open first by due/created, `all` appends terminal rows newest first; forgotten omitted."""
        if state not in ("open", "all"):
            raise ValueError("state must be open or all")
        store = self.store()
        if store is None:
            return page([], cursor, limit)

        def row(e):
            p = e["payload"]
            return {"id": e["id"], "what": clip(p.get("what") or "", commitments.WHAT_MAX), "kind": p.get("kind"),
                    "state": e["state"], "due_at": p.get("due_at"), "created": p.get("created"),
                    "reminded_at": p.get("reminded_at"),
                    # v0.8 extras only when set, so a plain row keeps its v0.7 fields; prepare is whole for the edit form
                    **{f: p[f] for f in ("prepare", "output", "repeat", "occurrences") if p.get(f) is not None},
                    **({"repeat_label": f"spaced review, step {p['repeat']['step'] + 1} of {len(commitments.SPACED)}"}
                       if (p.get("repeat") or {}).get("every") == "spaced" else {}),
                    **({"prep_state": p["prep"].get("state")} if isinstance(p.get("prep"), dict) else {})}
        rows = [e for e in store.query("commitment") if not e["payload"].get("forgotten")]
        opened = sorted((e for e in rows if e["state"] == "open"),
                        key=lambda e: (e["payload"].get("due_at") is None, e["payload"].get("due_at") or 0,
                                       e["payload"].get("created") or 0, e["id"]))
        items = [row(e) for e in opened]
        if state == "all":
            terminal = sorted((e for e in rows if e["state"] != "open"),
                              key=lambda e: (e["state_since"], e["id"]), reverse=True)
            items += [row(e) for e in terminal]
        return page(items, cursor, limit)

    def loops(self, state="open", cursor=None, limit=25):
        """Open loops: open and snoozed by check time, `all` appends closed ones newest first; forgotten omitted."""
        if state not in ("open", "all"):
            raise ValueError("state must be open or all")
        store = self.store()
        if store is None:
            return page([], cursor, limit)

        def row(e):
            p = e["payload"]
            return {"id": e["id"], "state": e["state"], **{f: p.get(f) for f in
                    ("kind", "owner", "what", "counterparty", "due_at", "check_at", "reminded_at", "created")}}
        rows = [e for e in store.query("open_loop") if not e["payload"].get("forgotten")]
        items = [row(e) for e in sorted((e for e in rows if e["state"] in loops.OPEN),
                                        key=lambda e: (e["payload"].get("check_at") or 0, e["id"]))]
        if state == "all":
            items += [row(e) for e in sorted((e for e in rows if e["state"] not in loops.OPEN),
                                             key=lambda e: (e["state_since"], e["id"]), reverse=True)]
        return page(items, cursor, limit)

    def followups(self, cursor=None, limit=25, now=None):
        """What waits on the user (kernel.followups.items): rows {ref, kind, title, when, state, verbs}, soonest first."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        return page(followups.items(Kernel(self.home, store=store), time.time() if now is None else now), cursor, limit)

    def _goal_title(self, slug, cache=None):
        key = slug if slug and "/" not in str(slug) and "\\" not in str(slug) and ".." not in str(slug) else None
        if cache is not None and key in cache:
            return cache[key]
        try:
            found = goals.read(self.home, key) if key else None
        except (OSError, ValueError):  # unreadable or undecodable GOAL.md: show the row without a title
            found = None
        title = clip(found[0].get("title") or "", TITLE_MAX) if found else None
        if cache is not None and key is not None:
            cache[key] = title
        return title

    def candidates(self, query=None, cursor=None, limit=25):
        """Candidate journal rows (logged), newest first; optional casefolded query over title/upstream/notice key/why."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        needle = str(query).casefold() if query else None
        items = []
        for e in store.query("candidate", state="logged"):
            p = e["payload"]
            if p.get("forgotten"):
                continue
            if needle and not any(needle in str(p.get(f) or "").casefold() for f in journal.SEARCH):
                continue
            at = p.get("at")
            at = at if isinstance(at, (int, float)) and not isinstance(at, bool) else e["state_since"]
            items.append({"id": e["id"], "state": e["state"],
                          "title": _clip(p.get("title") or "", journal.LIMITS["title"]),
                          "source_id": _clip(p.get("source_id"), journal.LIMITS["source_id"]),
                          "verdict": p.get("verdict"), "why": _clip(p.get("why"), journal.LIMITS["why"]),
                          "do": _clip(p.get("do"), journal.LIMITS["do"]), "rule": _clip(p.get("rule"), journal.LIMITS["rule"]),
                          "topic": _clip(p.get("topic"), journal.LIMITS["topic"]), "at": at})
        items.sort(key=lambda r: (-(r["at"] or 0), r["id"]))
        return page(items, cursor, limit)

    def assignments(self, cursor=None, limit=25):
        """Assignments in every state, newest first: ledger status without conclusion, evidence, question or handle."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        titles = {}
        items = []
        for e in store.query("assignment"):
            p = e["payload"]
            if p.get("forgotten"):
                continue
            opened = p.get("opened_at")
            opened = opened if isinstance(opened, (int, float)) and not isinstance(opened, bool) else e["state_since"]
            items.append({"id": e["id"], "state": e["state"], "goal_id": p.get("goal_id"),
                          "goal_title": self._goal_title(p.get("goal_id"), titles),
                          "executor": _clip(p.get("executor"), 100), "rule": _clip(p.get("rule"), 100),
                          "tell": p.get("tell"), "opened_at": opened, "expected_end": p.get("expected_end"),
                          "next_check": e["deadline"], "checked_at": p.get("checked_at")})
        items.sort(key=lambda r: (-(r["opened_at"] or 0), r["id"]))
        return page(items, cursor, limit)

    def watches(self, cursor=None, limit=25):
        """Watches in every state, active first then newest: schedule/check only, never the host's job state."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        titles = {}
        rows = []
        for e in store.query("watch"):
            p = e["payload"]
            if p.get("forgotten"):
                continue
            last = p.get("last_checked")
            rows.append((e, {"id": e["id"], "state": e["state"], "goal_id": p.get("goal_id"),
                             "goal_title": self._goal_title(p.get("goal_id"), titles),
                             "key": _clip(p.get("key"), 100), "schedule": _clip(p.get("schedule"), TITLE_MAX),
                             "check": _clip(p.get("check"), TITLE_MAX), "expires": p.get("expires"),
                             "last_checked": last if isinstance(last, (int, float)) and not isinstance(last, bool) else None}))
        rows.sort(key=lambda r: (r[1]["state"] != "active", -r[0]["state_since"], r[1]["id"]))
        return page([r[1] for r in rows], cursor, limit)

    def sources(self, cursor=None, limit=25):
        """External source states newest check first; migrated 0.3.x source-<hex> history rows are skipped."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        items = []
        for e in store.query("source"):
            p = e["payload"]
            if not SOURCE_ID.fullmatch(e["natural_key"]) or p.get("forgotten"):
                continue
            last = p.get("last_checked")
            items.append({"source_id": e["natural_key"], "state": e["state"],
                          "limitation_code": _clip(p.get("limitation_code"), 64),
                          "health": bool(p.get("health")), "gap": bool(p.get("gap")),
                          "last_checked": last if isinstance(last, (int, float)) and not isinstance(last, bool) else None,
                          "last_success": p.get("last_success")})
        items.sort(key=lambda r: (-(r["last_checked"] or 0), r["source_id"]))
        return page(items, cursor, limit)

    def interests(self, cursor=None, limit=25):
        """Interests in every state, newest created first, titles clipped; forgotten rows omitted."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        items = []
        for e in store.query("interest"):
            p = e["payload"]
            if p.get("forgotten"):
                continue
            created = p.get("created")
            created = created if isinstance(created, (int, float)) and not isinstance(created, bool) else e["state_since"]
            items.append({"id": e["id"], "title": clip(p.get("title") or "", TITLE_MAX), "state": e["state"],
                          "created": created, "expires": e["deadline"]})
        items.sort(key=lambda r: (-(r["created"] or 0), r["id"]))
        return page(items, cursor, limit)

    def annual_dates(self, cursor=None, limit=25):
        """Annual dates in every state, active first then label; never quote or signal_ref."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        items = []
        for e in store.query("annual_date"):
            p = e["payload"]
            if p.get("forgotten"):
                continue
            kind = p.get("kind")
            month, day = p.get("month"), p.get("day")
            date_txt = f"{month:02d}-{day:02d}" if type(month) is int and type(day) is int else None
            created = p.get("created")
            created = created if isinstance(created, (int, float)) and not isinstance(created, bool) else e["state_since"]
            items.append({"id": e["id"], "label": clip(p.get("label") or "", dates.LABEL_MAX),
                          "month": month, "day": day, "date": date_txt, "kind": kind, "state": e["state"],
                          "created": created, "lead": list(dates.LEADS.get(kind, ()))})
        items.sort(key=lambda r: (r["state"] != "active", str(r["label"]).casefold(), r["id"]))
        return page(items, cursor, limit)

    def calendar(self, month=None, now=None):
        """One local month merged (kernel.calendar_view.month); `month` is YYYY-MM, default the current one. Without a Store: no items
        and a zero total, nothing created."""
        now = time.time() if now is None else now
        local = HostAdapter(self.home).now()
        today = local.fromtimestamp(now, local.tzinfo).date()
        year, mon = calendar_view.parse_month(month or f"{today.year}-{today.month:02d}")
        store = self.store()
        if store is not None:
            return calendar_view.month(Kernel(self.home, store=store), f"{year}-{mon:02d}", now)
        default = preferences(self.home)["subscription_currency"]
        label = subscriptions.month_total([], year, mon, today)[0]
        zero = [{"currency": default, "minor": 0, "text": subscriptions.money(0, default)}]
        return {"month": f"{year}-{mon:02d}", "today": today.isoformat(), "current": (year, mon) == (today.year, today.month), "label": label,
                "totals": zero, "monthly_equivalent": zero, "items": [], "upcoming": [], "empty": True}

    def spend(self, now=None):
        """The Calendar's spend card (kernel.calendar_view.spend); a zero card without a Store, nothing created."""
        store = self.store()
        if store is None:
            zero = [{"currency": (default := preferences(self.home)["subscription_currency"]), "minor": 0, "text": subscriptions.money(0, default)}]
            return {"monthly_equivalent": zero, "days": calendar_view.SPEND_DAYS, "next": {"items": [], "totals": zero}, "price_changes": []}
        return calendar_view.spend(Kernel(self.home, store=store), time.time() if now is None else now)

    def subscriptions(self, now=None):
        """Every subscription that was not forgotten plus the summary (kernel.calendar_view.subscription_list); empty without a Store."""
        store = self.store()
        if store is None:
            return {"items": [], "summary": None}
        return calendar_view.subscription_list(Kernel(self.home, store=store), time.time() if now is None else now)

    def subscriptions_csv(self, now=None):
        """Every subscription that was not forgotten, in any state, as CSV text (kernel.subscriptions.export_csv); None without a Store."""
        store = self.store()
        if store is None:
            return None
        local = HostAdapter(self.home).now()
        today = (local if now is None else local.fromtimestamp(now, local.tzinfo)).date()
        return subscriptions.export_csv(store.query("subscription"), today)

    def findings(self, cursor=None, limit=25):
        """Open conversation-review findings, newest first; the user resolves or dismisses one in chat (feedback)."""
        items = []
        for e in self.entities("finding", "open"):
            p = e["payload"]
            items.append({"id": e["id"], "kind": "finding", "title": clip(p.get("reason") or "", 512),
                          "verdict": p.get("verdict"), "tag": p.get("tag"), "turn": p.get("turn"),
                          "rules": [r[5:] for r in p.get("evidence", ()) if str(r).startswith("rule:")],
                          "created": e["state_since"], "expires": e["deadline"]})
        items.sort(key=lambda r: (-(r["created"] or 0), r["id"]))
        return page(items, cursor, limit)

    # -- one object ----------------------------------------------------------------------------------
    def funnel(self, days=7, now=None):
        """Counts and enums of the last `days` days (kernel.funnel); empty without a Store."""
        return funnel.report(self.store(), time.time() if now is None else now, days, HostAdapter(self.home).now().tzinfo)

    def checkin(self, now=None):
        """Where Check In Now stands (kernel.checkins.status); idle without a Store."""
        store = self.store()
        return checkins.status(store, time.time() if now is None else now) if store else {"state": "idle"}

    def ops(self, now=None):
        """Muse's jobs (enabled, last execution, breaker) and the topics resting now; ids, enums and times."""
        store = self.store()
        if store is None:
            return {"jobs": [], "topics": []}
        now = time.time() if now is None else now
        cron = HostAdapter(self.home).cron
        jobs = []
        for job_id, job in sorted(cron.jobs().items(), key=lambda kv: str(kv[1].get("script"))):
            last = cron.outcome(job_id) or {}
            key = host_cron.key_of(job.get("script"))
            jobs.append({"key": key, "enabled": bool(job.get("enabled")), "last_status": last.get("status"),
                         "last_end": last.get("end") if last.get("status") != "host_error" else None,
                         "paused_until": ops.held(store, install.JOBS.get(key, ("watch",))[0], now)})
        try:
            rule = candidates.topic_rule(preferences(self.home))
        except ValueError:
            rule = [0, 0]
        rows = [{**r, "topic": clip(redact(r["topic"]), 100)} for r in ops.topics(store, now, rule)]
        return {"jobs": jobs, "topics": rows}

    def fence_refused(self, now=None):
        """Tool names the fence refused in the last 7 days that could still be added as read tools (names and counts)."""
        try:  # an extra on GET /settings: a locked or migrating Store or a malformed audit row must not fail the page
            store = self.store()
            if store is None:
                return []
            return fence.refused(store.meta(fence.AUDIT), fence.settings(self.home), time.time() if now is None else now)
        except Exception:
            log.warning("Muse refused-tools list unavailable", exc_info=True)
            return []

    def preview(self, now=None):
        """The packets out and the work waiting for each job, from Store rows; builds and issues nothing."""
        store = self.store()
        return {} if store is None else ops.preview(store, time.time() if now is None else now)

    def activity(self, days=7, cursor=None, limit=50, now=None):
        """A day-grouped timeline (each row has its local `day`), newest first; ids, enums and times, no text."""
        store = self.store()
        if store is None:
            return page([], cursor, limit)
        now = time.time() if now is None else now
        return page(ops.activity(store, now, days, HostAdapter(self.home).now().tzinfo), cursor, limit)

    def why(self, object_id=None, *, packet_id=None, ref=None, now=None):
        """Read-only trace of a notice, packet item or entity: shell, events, origin, packet, item, result, live notice."""
        store = self.store()
        if store is None:
            raise NotFound("Muse data not available")
        try:
            return kernel_why.trace(store, time.time() if now is None else now, entity_id=object_id,
                                    packet_id=packet_id, ref=ref, tz=HostAdapter(self.home).now().tzinfo)
        except KeyError as exc:
            raise NotFound(str(exc.args[0] if exc.args else exc)) from None

    def article(self, kind, object_id, offset=0, length=12000, pinned=None):
        if kind == "feed":
            e = next((e for e in self.entities("feed", "published") if e["id"] == object_id), None)
            if e is None:
                raise NotFound(f"no Feed article {object_id!r}")
            raw, metadata = self.feed_body(e), e["payload"]
        elif kind == "goal":
            found = goals.read(self.home, object_id) if "/" not in str(object_id) else None
            if not found:
                raise NotFound(f"no goal {object_id!r}")
            metadata, raw = found[0], found[1].encode()
        elif kind == "artifact":
            try:
                raw = self.files.read(f"artifacts/{object_id}.md") if notifier.ARTIFACT_NAME.fullmatch(f"{object_id}.md") else None
            except FileNotFoundError:
                raw = None
            if raw is None:
                raise NotFound(f"no artifact {object_id!r}")
            metadata, raw = {}, redact(raw.decode("utf-8", "replace")).encode()
        else:
            raise NotFound(f"no {kind} view")
        current = revision(raw)
        if offset and pinned != current:
            raise ValueError("content changed since the first page; reopen it")
        body = raw.decode("utf-8", "replace")
        end = offset + max(1, min(int(length), BODY_MAX))
        return {"kind": kind, "id": object_id, "revision": current, "metadata": metadata, "body": body[offset:end],
                "total_chars": len(body), "next_offset": end if end < len(body) else None, "complete": end >= len(body)}
