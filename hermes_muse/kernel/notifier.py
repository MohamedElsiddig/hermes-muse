"""Notifier: code-derived keys, 7-day sent-history dedupe, quiet hours, daily budget, delivery by the owned
no-agent `muse-deliver` run (claim, then its stdout is the message) and reconcile from that run's receipt.
The model only says send / skip / withdraw / supersede.

Keys come from kernel.store.notice_key (upstream ID; weak title+day key when there is none). A strong
key with a drafted/scheduled/sending/sent notice in the last 7 days returns that notice; a weak key only
meets unsent ones. Only supersede with a new observation makes a second notice for the same key.

One real event reaches Muse through several sources (a mail, a PR comment, a news item), each with its own
upstream ID, so the key alone cannot tell they are one event. Patrol sees the notified events of 7 days
(`recent`) and answers an item about one of them with `about` (a ref): `skip` or `supersede` of that event.
Code then records the item's key as an alias (`keys`) of the event, and an aliased key never drafts a new
notice for 7 days (`draft`, `known`). Updates of one event are at least COOLDOWN apart, except a question for the user
(kind `ask`) or an urgent one; an update that waits absorbs the next, since a supersede replaces what is still unsent.

kind `tell` tells the user something; `ask` needs their decision (assignments, dormancy, a suggested completion).
A question may carry structured `options` (2–4 short strings) and a `recommendation`; only code validates and stores them,
only on `kind=ask`. `muse-deliver` claims at most one question per message, and while a model question (no goal or
assignment) is unanswered and sending/unknown or sent within 3 days, another model question waits; code questions are
exempt. The main session records the user's answer on a sent question with `records.feedback(..., value="answered")`.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from ..content_io import DomainError, parts
from . import candidates, common
from .common import D, H, awake, clip, local_day, local_midnight, patch, preferences
from .store import keys

PRIORITIES = ("urgent", "time_sensitive", "ordinary")
VERDICTS = ("send", "skip", "withdraw", "supersede")
UNSENT = frozenset({"drafted", "scheduled"})
LIVE = frozenset({"drafted", "scheduled", "sending", "sent"})
SPENT = ("sending", "sent", "unknown")
COUNTED = LIVE | {"unknown"}  # states in which a question has reached, or is on its way to, the user
STUCK_AFTER = 6 * H   # eligible this long and still unsent: forced into the next patrol packet
RETRY_REASONS = ("run_failed",)  # a failed delivery run may be retried; host_config, transport and unknown are final
MAX_DELIVERY_RETRIES = 2
RETRY_BACKOFF = (600, 1800)  # seconds before each retry
RETRY_TTL = D
COOLDOWN = 6 * H      # between updates of one event
FADE_TOPIC = "goal-fade"
HEALTH_TOPIC = "muse-health"
COMMITMENT_TOPIC = "muse-commitment"
LOOP_TOPIC = "muse-loops"
DATES_TOPIC = "muse-dates"
SUBSCRIPTIONS_TOPIC = "muse-subscriptions"
BRIEF_TOPIC = "muse-brief"
COMMITMENT_SUGGESTION_TOPIC = "muse-commitment-suggestion"
RESEARCH_TOPIC = "muse-research"
CHECKIN_TOPIC = "checkin"  # check-ins (kernel.checkins): a code category for ratings and learned quieting, but still a model-text notice for every gate
INGEST_TOPIC = "muse-ingest"  # pushed events nobody reviewed (kernel.detectors)
DONE_TOPIC = "goal-done"  # every suggested completion (kernel.goals)
LEARNED_TOPIC = "muse-learned"  # the monthly "what I've learned" note (kernel.learned): private code text, blockable, never quieted by ratings
WINS_TOPIC = "muse-wins"  # a quiet win (kernel.wins): code text, but it learns from ratings and is paced like a model notice
PROMISE_TOPIC = "muse-promise"  # the assistant's own timed promise coming back as a question (kernel.promises): code text, blockable, never quieted by ratings
MEETING_TOPIC = "meeting"  # meeting prep (patrol, model text) and the after-event note (code text): paced like a check-in, not a code topic
CODE_TOPICS = (FADE_TOPIC, HEALTH_TOPIC, COMMITMENT_TOPIC, DATES_TOPIC, SUBSCRIPTIONS_TOPIC, BRIEF_TOPIC, COMMITMENT_SUGGESTION_TOPIC, RESEARCH_TOPIC, INGEST_TOPIC, LOOP_TOPIC, WINS_TOPIC, LEARNED_TOPIC, PROMISE_TOPIC)  # written and withdrawn by code; the patrol neither re-checks nor reuses them
FEEDBACK_VALUES = ("useful", "not_useful", "stop")
FEEDBACK_CAP = 100     # ratings kept per category in meta.notice_feedback
LEARN_WINDOW = 30 * D  # ratings older than this expire from the learned counts
TOPIC_CATEGORIES = {HEALTH_TOPIC: "health", FADE_TOPIC: "fade", BRIEF_TOPIC: "brief", DATES_TOPIC: "dates", SUBSCRIPTIONS_TOPIC: "subscription", COMMITMENT_TOPIC: "commitment", LOOP_TOPIC: "open_loop",
                    COMMITMENT_SUGGESTION_TOPIC: "commitment_suggestion", RESEARCH_TOPIC: "research", INGEST_TOPIC: "ingest", CHECKIN_TOPIC: "checkin",
                    MEETING_TOPIC: "meeting", WINS_TOPIC: "win", LEARNED_TOPIC: "learned", PROMISE_TOPIC: "promise"}
CODE_CATEGORIES = tuple(c for c in TOPIC_CATEGORIES.values() if c != "win")  # a win is code text, yet ratings quiet it
MODEL_CATEGORIES = ("assignment", "goal", "feed", "lookback", "patrol")
RESERVED_TOPICS = (*CODE_TOPICS, CHECKIN_TOPIC, MEETING_TOPIC)  # what a model-written notice may never use or supersede
PACED = (*MODEL_CATEGORIES, "checkin", "meeting", "win")  # what pacing, cooldowns and shadow apply to: a check-in is model text, though ratings never move it
LOOKBACK_OFFSET = 0.15  # a finished conversation is interrupted only for something well above the usual bar
HEALTH_AFTER = D      # a health item still open after this becomes a notice for the main session
KINDS = ("tell", "ask")
OPTIONS_MIN, OPTIONS_MAX, OPTION_MAX = 2, 4, 120
RECOMMENDATION_MAX = 300
OPEN_ASK_AGE = 3 * D   # an unanswered model question blocks other model questions this long after it was sent
TEXT_MAX = 2000
DELIVER = "deliver"   # cron key of the owned no-agent job that prints claimed notices
PER_MESSAGE = 5       # notices in one delivered message; the rest go in the next run
DUE_SOON_DAILY = 3   # heads-ups for a skipped item that pacing and cooldowns let through per local day
SEPARATOR = "\n\n---\n\n"
REPLIES = {"yes_no": "Reply yes or no.", "yes_price": "Reply yes, or tell me the right price."}  # a plain-text route has no buttons; cards and chats do
REPLY_HINT = 'Reply in chat to act on a notice ("done", "snooze 1h", "stop") or ask "What can Muse do?".'
NOTIFIED = 20         # notified events shown to patrol, newest first
ARTIFACT_NAME = re.compile(r"[0-9a-f]{16}\.md")


def delivery_key(key, generation=0):
    """Host delivery key ([a-z0-9][a-z0-9_-]{0,63}): a digest of the notice key, stable across retries."""
    return "n" + hashlib.sha256(f"{key}#{generation}".encode()).hexdigest()[:40]


def check_text(text):
    text = str(text or "").strip()
    if not text or len(text) > TEXT_MAX:
        raise ValueError(f"notice text must be 1–{TEXT_MAX} characters")
    return text


def check_attachment(rel):
    """A notice attachment: a relative path under workspace/goals/, or a prepared file (kernel.artifacts)."""
    bad = "attachment must be a relative path under workspace/goals/, or artifacts/<hex>.md"
    if not isinstance(rel, str) or not rel:
        raise ValueError(bad)
    try:
        segs = parts(rel)
    except DomainError:
        raise ValueError(bad) from None
    if len(segs) == 2 and segs[0] == "artifacts" and ARTIFACT_NAME.fullmatch(segs[1]):
        return rel
    if segs[:2] != ["workspace", "goals"] or len(segs) < 3:
        raise ValueError(bad)
    return rel


def check_ask(options=None, recommendation=None):
    """Normalize structured decision fields for a question: 2–4 non-empty options (<=120 chars) and an optional
    recommendation (<=300 chars, stripped; empty becomes None)."""
    if options is not None:
        if not isinstance(options, (list, tuple)) or not OPTIONS_MIN <= len(options) <= OPTIONS_MAX:
            raise ValueError(f"options must be a list of {OPTIONS_MIN}–{OPTIONS_MAX} strings")
        clean = []
        for option in options:
            if not isinstance(option, str):
                raise ValueError("options must be strings")
            option = option.strip()
            if not option or len(option) > OPTION_MAX:
                raise ValueError(f"each option must be 1–{OPTION_MAX} characters")
            clean.append(option)
        options = clean
    if recommendation is not None:
        if not isinstance(recommendation, str):
            raise ValueError("recommendation must be a string")
        recommendation = recommendation.strip()
        if len(recommendation) > RECOMMENDATION_MAX:
            raise ValueError(f"recommendation must be at most {RECOMMENDATION_MAX} characters")
        recommendation = recommendation or None
    return options, recommendation


def topic_prefs(prefs, topic, on_time=False):
    """A code-owned topic may be exempt from a budget: the daily brief and a renewal reminder (it expires at the end of its day, so a
    held one would be lost) ignore ordinary_per_day (even 0).
    `on_time` (a reminder the user gave an exact time) opens the waking window: quiet hours do not hold it."""
    if topic in (BRIEF_TOPIC, SUBSCRIPTIONS_TOPIC) and prefs.get("ordinary_per_day") is not None:
        prefs = {**prefs, "ordinary_per_day": None}
    if on_time and topic in (COMMITMENT_TOPIC, DATES_TOPIC) and prefs.get("timed_reminders_quiet_hours", True):
        prefs = {**prefs, "start_hour": 0, "end_hour": 24, "start_minute": 0, "end_minute": 0}
    return prefs


def category(p):
    """Notice category for ratings: code topics by topic, otherwise assignment/goal/feed/lookback/patrol."""
    if p.get("topic") in TOPIC_CATEGORIES:
        return TOPIC_CATEGORIES[p["topic"]]
    if p.get("assignment_id"):
        return "assignment"
    if p.get("goal_id"):
        return "goal"
    if p.get("interest_id"):
        return "feed"
    return "lookback" if p.get("lookback_session") else "patrol"


def learned(store, now, name):
    """Learned ceiling for one notice category: 'quiet', 'cap' or None; code categories never learn."""
    if name in CODE_CATEGORIES:
        return None
    data = store.meta("notice_feedback", {}) or {}
    entries = data.get(name, ()) if isinstance(data, dict) else ()
    entries = entries if isinstance(entries, (list, tuple)) else ()
    counts = {"not_useful": 0, "stop": 0}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float)) and entry["at"] >= now - LEARN_WINDOW and entry.get("value") in counts:
            counts[entry["value"]] += 1
    if counts["not_useful"] >= 3 or counts["stop"] >= 2:
        return "quiet"
    if counts["stop"] >= 1 or counts["not_useful"] >= 2:
        return "cap"
    return None


def learned_summary(store, now):
    """Per-category 30-day rating counts and learned ceiling/quiet state for read(kind=status); model categories add
    their score offset, how many were ignored and until when repeated ignoring pauses one of their types."""
    data = store.meta("notice_feedback", {}) or {}
    data = data if isinstance(data, dict) else {}
    out = {}
    rows, reset = candidates.history(store, now), store.meta(candidates.RESET_AT) or 0
    paused = candidates.type_cooldowns(rows, now, reset, store.meta(candidates.IGNORE_RESET))
    for name in (*MODEL_CATEGORIES, *(c for c in (*CODE_CATEGORIES, "win") if c in data)):
        counts = {value: 0 for value in FEEDBACK_VALUES}
        entries = data.get(name, ()) or ()
        entries = entries if isinstance(entries, (list, tuple)) else ()
        for entry in entries:
            if isinstance(entry, dict) and entry.get("value") in FEEDBACK_VALUES and isinstance(entry.get("at"), (int, float)) and entry["at"] >= now - LEARN_WINDOW:
                counts[entry["value"]] += 1
        level = learned(store, now, name)
        out[name] = {**counts, "ceiling": "ordinary" if level in ("cap", "quiet") else None, "quiet": level == "quiet"}
        if name in MODEL_CATEGORIES:
            out[name].update(offset=candidates.learned_offset(store, now, name, rows),
                             ignored=sum(category(e["payload"]) == name and candidates.ignored(e, now, reset) for e in rows),
                             cooldown_until=max((end for (cat, _), end in paused.items() if cat == name), default=None))
    return out


def record_feedback(store, p, value, now):
    """Append one rating to meta.notice_feedback[category], pruning the 30-day window and keeping the last FEEDBACK_CAP."""
    if value not in FEEDBACK_VALUES:
        raise ValueError(f"feedback value must be one of {', '.join(FEEDBACK_VALUES)}")
    with store.atomic():
        data = store.meta("notice_feedback", {}) or {}
        data = data if isinstance(data, dict) else {}
        clean = {}
        for name, entries in data.items():
            entries = entries if isinstance(entries, (list, tuple)) else ()
            kept = [e for e in entries if isinstance(e, dict) and isinstance(e.get("at"), (int, float)) and e["at"] >= now - LEARN_WINDOW]
            if kept:
                clean[name] = kept[-FEEDBACK_CAP:]
        name = category(p)
        clean[name] = [*clean.get(name, []), {"at": now, "value": value}][-FEEDBACK_CAP:]
        store.set_meta("notice_feedback", clean)


def reset_learning(store, now):
    """Clear the learned ratings history and stop counting what was ignored or rated before now."""
    with store.atomic():
        store.set_meta("notice_feedback", {})
        store.set_meta("hint_stats", {})
        store.set_meta("pack_rated", {})
        store.set_meta("pack_depth", {})
        store.set_meta("learned_seen", {})
        store.set_meta("style_off", None)
        store.set_meta(candidates.IGNORE_RESET, {})
        store.set_meta(candidates.RESET_AT, now)


def unlearn(store, name):
    """The user said "Not quite" to a learned ceiling: forget the ratings of category `name` (the others and the ignore counts stay)."""
    with store.atomic():
        data = dict(store.meta("notice_feedback", {}) or {})
        if data.pop(name, None) is not None:
            store.set_meta("notice_feedback", data)


def stopped(prefs, p):
    """proactive: false stops what Muse raises on its own; answers about work the user is waiting for still come."""
    return not prefs["proactive"] and candidates.unprompted(p)


def gate(priority, prefs, at, tz, spent=0):
    """Earliest send time for `priority` from `at` (see `effective` for urgent): urgent at once; others wait for waking hours and the
    daily allowance (tomorrow when spent). None when the allowance is 0 (this priority is off)."""
    if priority == "urgent":
        return at
    limit = prefs.get(f"{priority}_per_day")
    local = opened = datetime.fromtimestamp(at, tz)
    if limit is not None and spent >= limit:
        if limit == 0:
            return None
        local = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    if not awake(prefs, local):
        local = common.opening(prefs, local)
    return at if local is opened else local.timestamp()  # a datetime holds microseconds: converting `at` back can shift it


def effective(store, priority, prefs, now, tz):
    """urgent passes quiet hours and budgets only within urgent_per_day; past it, it is gated as time_sensitive.
    A model-given priority or verdict never opens a gate by itself."""
    if priority == "urgent" and spent_today(store, "urgent", now, tz) >= prefs["urgent_per_day"]:
        return "time_sensitive"
    return priority


def cooled(store, p, key, priority, at):
    """`at`, or later when this is an update of an event the user heard about less than COOLDOWN ago."""
    if at is None or not p.get("supersedes") or p.get("kind") == "ask" or priority == "urgent":
        return at
    told = (e["payload"].get("dispatched_at") or 0 for e in store.query("notice", natural_key=key, state=SPENT))
    return max(at, max(told, default=0) + COOLDOWN)


def spent_today(store, priority, now, tz):
    return sum(1 for e in store.query("notice", state=SPENT, since=local_midnight(now, tz))
               if e["payload"].get("priority", "ordinary") == priority and not e["payload"].get("asked"))


def text_of(p):
    return p.get("text") or p.get("message") or ""  # v1 notices carry `message`


def choices_of(p):
    return [c for c in p.get("choices") or [] if c]  # set only when claimed for a text delivery


def choices_line(choices, platform=False):
    """The assistant's cue in a Bot Chat delivery; on a platform route a person reads it, so it is a plain reply hint."""
    return ("Reply: " if platform else "Choices: ") + " \u00b7 ".join(choices) if len(choices) > 1 else ""


def render(p, choices=True, platform=False):
    sources = [s for s in p.get("sources") or [] if s][:5]
    line = choices_line(choices_of(p), platform) if choices else ""
    return text_of(p) + ("\n\nSources: " + ", ".join(sources) if sources else "") + ("\n\n" + line if line else "")


def stale(p, now):
    """Evidence older than its freshness class (a day unless the model said otherwise) goes back to patrol."""
    return p.get("topic") not in CODE_TOPICS and (p.get("verified_at") or 0) < now - candidates.stale_after(p)


def events(store, now):
    """Live notices of the last 7 days, newest first: what the user was told or is about to be."""
    by_id = {e["id"]: e for e in store.query("notice", since=now - 7 * D)}
    for e in list(by_id.values()):  # a supersede chain reaches back past the window; its older notices lend their aliases
        while (up := e["payload"].get("supersedes")) and up not in by_id and (e := store.get(up)):
            by_id[up] = e
    current, aliases = {}, {}
    for e in by_id.values():
        root = e
        while root["payload"].get("supersedes") in by_id:
            root = by_id[root["payload"]["supersedes"]]
        key = root["id"]
        aliases.setdefault(key, set()).update(e["payload"].get("keys", ()))
        if e["state"] in LIVE and e["state_since"] >= now - 7 * D:
            if key not in current or e["payload"].get("generation", 0) > current[key]["payload"].get("generation", 0):
                current[key] = e
    result = [{**e, "payload": {**e["payload"], "keys": sorted(aliases[key])}} for key, e in current.items()]
    return sorted(result, key=lambda e: (-e["state_since"], -e["payload"].get("generation", 0), e["id"]))


def known(store, key, now, found=None):
    """The notified event this notice key belongs to (its own key or an alias), or None. `found`: events() already read."""
    return next((e for e in (events(store, now) if found is None else found)
                 if e["natural_key"] == key or key in e["payload"].get("keys", ())), None)


def recent(store, now, view=lambda e: e):
    """Patrol's `context.notified`: refs to the notified events, so an item about one of them can name it.
    `view` (claims.veil) strips what a job run may not read."""
    return [{"ref": e["id"], "state": e["state"], "title": e["payload"].get("title"), "topic": e["payload"].get("topic"),
             "text": clip(text_of(e["payload"]), 200)}
            for e in map(view, [e for e in events(store, now) if e["payload"].get("topic") not in CODE_TOPICS][:NOTIFIED])]


def alias(k, notice_id, key, now):
    """Record `key` as one more upstream identity of the event `notice_id`; a key it already has changes nothing."""
    with k.store.atomic():
        e = k.store.get(notice_id)
        if e is None or key == e["natural_key"] or key in e["payload"].get("keys", ()):
            return e
        return patch(k.store, notice_id, reason="alias", now=now, payload={"keys": sorted({*e["payload"].get("keys", ()), key})})


def draft(k, *, text, priority="ordinary", title="", upstream_id=None, sources=(), source_id=None, topic="",
          goal_id=None, interest_id=None, evidence=(), expires=None, observed_at=None, notice_key=None, kind="tell",
          assignment_id=None, origin=None, options=None, recommendation=None, attachment=None, artifact=None, contract=None, model_text=False, extra=None, now):
    """Create (or return the live) notice for this notice key and schedule it. A notice a model wrote (`origin`, or
    `model_text`) carries its candidate contract and must pass the hard gates (kernel.candidates): one that fails is
    withdrawn at once with a logged reason."""
    if priority not in PRIORITIES:
        raise ValueError(f"priority must be one of {', '.join(PRIORITIES)}")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    options, recommendation = check_ask(options, recommendation)
    if attachment is not None:
        attachment = check_attachment(attachment)
    if (options is not None or recommendation is not None) and kind != "ask":
        raise ValueError("options and recommendation apply only to a question (kind=ask)")
    if notice_key:
        key, strong = notice_key, True
    else:
        key, strong = keys.notice_key(upstream_id, sources, title, now if observed_at is None else observed_at)
    with k.store.atomic():  # a gated notice is never visible to another process as drafted
        event = next((e for e in events(k.store, now) if key in e["payload"].get("keys", ())), None)
        if event:  # this item was tied to an event already notified
            if origin or model_text:
                candidates.record_decision(k.store, event, stage="gate", reason="duplicate", verdict="duplicate", now=now, tz=k.tz())
            return {**event, "existing": True}
        payload = {"text": check_text(text), "priority": priority, "title": str(title or "")[:200], "upstream_id": upstream_id,
                   "sources": [str(s)[:500] for s in sources or ()][:20], "source_id": source_id, "topic": topic or "",
                   "goal_id": goal_id, "interest_id": interest_id, "evidence": list(evidence)[:20], "strong_key": strong, "generation": 0, "verified_at": now,
                   "kind": kind, "assignment_id": assignment_id, **(extra or {})}
        if origin:
            payload["origin"] = {"packet_id": str(origin["packet_id"]), "item_ref": str(origin["item_ref"])}
        if options is not None:
            payload["options"] = options
        if recommendation is not None:
            payload["recommendation"] = recommendation
        if attachment is not None:
            payload["attachment"] = attachment
        if artifact is not None:
            payload["artifact"] = artifact
        if expires:
            payload["fixed_expiry"] = True
        deadline, failed = expires or now + candidates.DEFAULT_EXPIRY, None
        if origin or model_text:
            payload.update(candidates.fields(payload, contract, now, origin=origin))
            deadline = expires or now + candidates.expiry(payload)
            if payload.get("due_soon"):
                spent = sum(1 for n in k.store.query("notice", since=local_midnight(now, k.tz()))
                            if n["payload"].get("due_soon") and n["payload"]["generated_at"] >= local_midnight(now, k.tz())
                            and n["state"] != "withdrawn")
                if spent >= DUE_SOON_DAILY:  # past the cap it is paced like any model notice
                    payload["due_soon"], payload["due_soon_late"] = False, True
            if (payload.get("due_soon") or payload.get("due_soon_late")) and observed_at:  # useless once that time has passed
                deadline, payload["fixed_expiry"] = min(deadline, observed_at + H), True
            told = None if notice_key else candidates.same_event(payload, [
                e for e in k.store.query("notice", state=LIVE | set(SPENT), since=now - 7 * D) if e["natural_key"] != key])
            if told:  # the same topic about the same thing: a real development is a supersede
                candidates.record_decision(k.store, told, stage="gate", reason="duplicate", verdict="duplicate", now=now, tz=k.tz())
                return {**told, "existing": True}
            failed = gates(k, payload, deadline, now)
        e = k.store.create("notice", key, payload, deadline=max(deadline, now + 1), now=now,
                           dedupe=(LIVE, 7 * D) if strong else (UNSENT, None))
        if e["existing"]:
            if origin or model_text:
                candidates.record_decision(k.store, e, stage="gate", reason="duplicate", verdict="duplicate", now=now, tz=k.tz())
            return e
        if failed:
            return {**drop(k, e, failed, now, stage="gate"), "existing": False}
    return {**schedule(k, e, now), "existing": False}  # outside: it may wake the deliver job


def gates(k, p, deadline, now):
    """candidates.precheck with what the history says about this notice."""
    try:
        rule = candidates.topic_rule(preferences(k.home))
    except ValueError:  # delivery is blocked anyway and claim applies the rule once repaired; drop nothing on a guess
        rule = [0, 0]
    store = k.store
    rows = candidates.history(store, now)
    higher = LOOKBACK_OFFSET if category(p) == "lookback" else 0.0
    return candidates.precheck(p, deadline, now, offset=higher + candidates.learned_offset(store, now, category(p), rows),
                               cooldown=candidates.cooling(rows, p, now, rule=rule, reset=store.meta(candidates.RESET_AT) or 0, resets=store.meta(candidates.IGNORE_RESET),
                                                           lifted=store.meta(candidates.ALLOWED)))


def drop(k, e, why, now, stage="schedule"):
    """Withdraw an unsent notice for a code reason and log the decision."""
    with k.store.atomic():
        moved = patch(k.store, e["id"], "withdrawn", expect=UNSENT, reason=why, now=now)
        if moved:
            candidates.record_decision(k.store, moved, stage=stage, reason=why, verdict="withdrawn", now=now, tz=k.tz())
    return moved or k.store.get(e["id"])


def shadowed(prefs, p):
    """Shadow mode holds back only what Muse raised on its own: never a code notice, or a question or result about work
    the user handed out. Withdrawn for good, so turning it off releases nothing old."""
    return bool(prefs.get("shadow")) and candidates.learns(p)


def interest_closed(k, p):
    """A Feed notice lives only while its interest is active (expired, stopped or forgotten withdraws it)."""
    return bool(p.get("interest_id")) and (k.store.get(p["interest_id"]) or {}).get("state") != "active"


def schedule(k, e, now, prefs=None):
    """drafted/scheduled -> scheduled with next_eligible; withdrawn when its topic or priority is turned off,
    its interest closed or its category is learned quiet."""
    prefs = prefs or preferences(k.home)
    p, tz = e["payload"], k.tz()
    prefs = topic_prefs(prefs, p.get("topic"), p.get("on_time"))
    if interest_closed(k, p):
        return drop(k, e, "interest_closed", now)
    if stopped(prefs, p):
        return drop(k, e, "proactive_off", now)
    level = learned(k.store, now, category(p))
    if level == "quiet":
        return drop(k, e, "learned_quiet", now)
    requested = p.get("priority", "ordinary")
    capped = "ordinary" if level == "cap" and requested != "ordinary" else requested
    priority = capped if p.get("asked") else effective(k.store, capped, prefs, now, tz)  # a Check In Now is not rationed
    spent = spent_today(k.store, priority, now, tz)
    opens = gate(priority, prefs, max(now, p.get("not_before") or 0), tz, spent)  # not_before: an exact-time reminder drafted ahead
    eligible = cooled(k.store, p, e["natural_key"], priority, opens)
    if p.get("topic") and p["topic"] in prefs["blocked_topics"] or eligible is None:
        return drop(k, e, "topic_blocked" if eligible is not None else "priority_off", now)
    if shadowed(prefs, p):
        with k.store.atomic():
            if k.store.get(e["id"])["state"] in UNSENT:
                state = k.store.meta("shadow") or {"since": now, "withheld": 0}
                k.store.set_meta("shadow", {**state, "withheld": state["withheld"] + 1})
            return drop(k, e, "shadow", now, stage="shadow")
    over = {"priority": priority, "requested_priority": requested} if priority != requested else {}
    later = candidates.extended(e, eligible) if eligible > now else None
    if p.get("due_soon") and eligible > now and (later or e["deadline"]) <= eligible:  # a heads-up held past its use: say so now, not as a silent ttl at the very minute it opens
        return drop(k, e, "expired", now)
    with k.store.atomic():
        moved = patch(k.store, e["id"], "scheduled", expect=UNSENT, reason="schedule" + (":urgent_cap" if priority != capped else ""),
                      payload={"next_eligible": eligible, **over}, now=now, deadline=later)
        if moved and eligible > max(now, p.get("not_before") or 0):
            limit = prefs.get(f"{priority}_per_day")
            why = "cooldown" if eligible > opens else "budget" if limit is not None and spent >= limit else "quiet_hours"
            candidates.record_decision(k.store, moved, stage="schedule", reason=why, verdict="held", now=now, tz=tz, until=eligible)
    if moved and priority == "urgent" and eligible <= now:
        job = k.adapter.cron.job(DELIVER)  # urgent does not wait for the next muse-deliver run
        if job:
            k.adapter.cron.wake(job["id"])
    return moved or k.store.get(e["id"])


def withdraw(k, notice_id, *, reason, now, by_code=False):
    e = k.store.get(notice_id)
    if e is None:
        raise KeyError(f"unknown notice {notice_id!r}")
    if e["payload"].get("topic") == FADE_TOPIC and not by_code:
        raise PermissionError("a dormancy question is withdrawn only by Muse, when its goal revives or closes")
    with k.store.atomic():
        moved = patch(k.store, notice_id, "withdrawn", expect=UNSENT, reason=reason, now=now)
        if moved:  # the event log keeps `reason`
            candidates.record_decision(k.store, moved, stage="withdraw", reason="withdrawn", verdict="withdrawn", now=now, tz=k.tz())
    return moved


def replaced(store, old):
    """Whether a newer generation of this notice is live, or may have reached the user."""
    descendants = {old["id"]}
    for e in sorted(store.query("notice", natural_key=old["natural_key"]), key=lambda e: e["payload"].get("generation", 0)):
        if e["payload"].get("supersedes") in descendants:
            descendants.add(e["id"])
            if e["state"] in LIVE | {"unknown", "closed_unknown"}:
                return True
    return False


def supersede(k, old_id, *, text, evidence, now, origin=None, contract=None, expires=None):
    """A new notice for the same source key with new evidence; the old one is superseded if still unsent. `expires` is only for Muse's own
    code reminders (a subscription whose wording changed): they may be superseded and keep their fixed expiry."""
    if not evidence:
        raise ValueError("supersede needs new evidence (an observed item)")
    told, seen = k.store.get(old_id), contract or {}
    if (origin and seen.get("development_hash") and seen["development_hash"] == told["payload"].get("development_hash")
            and seen.get("observed_ts") == told["payload"].get("observed_ts")
            and candidates.norm(text) == candidates.norm(text_of(told["payload"]))):
        candidates.record_decision(k.store, told, stage="gate", reason="duplicate", verdict="duplicate", now=now, tz=k.tz())
        raise ValueError("this item says what the user was already told; skip it with `about`")
    with k.store.atomic():
        old = k.store.get(old_id)
        history = k.store.query("notice", natural_key=old["natural_key"])
        if replaced(k.store, old):
            raise ValueError("this notice has already been superseded; use the latest notice for a new development")
        if old["payload"].get("topic") in RESERVED_TOPICS and not (expires and old["payload"].get("topic") == SUBSCRIPTIONS_TOPIC):
            raise PermissionError("a dormancy question or health follow-up cannot be superseded")
        if old["state"] in ("sending", "unknown"):
            raise ValueError("the previous notice is still being delivered; decide after its receipt")
        drop = {"delivery_key", "job_id", "execution_id", "dispatched_at", "sent_at", "receipt", "target", "next_eligible", "message", "origin", "answer", "feedback", "attachment", "artifact", "bundle_key", "fixed_expiry", "borrowed",
                "ui_claim", "ui_chat", "ui_card", "ui_probes", "ui_receipt", "text_only", "chat_ask", "choices", "presence_holds", "expires_at", "recheck", "recheck_offered_at", "recheck_packet", "recheck_defers", "recheck_busy", "recheck_parked", "recheck_freed_at", "card", "edition", "edition_hold", "edition_edit", "topic_rule", "claim", "rationale", "novelty_basis", "decision_needed", "components", "score", "evidence_refs", "urgent_reason", "due_soon", "due_soon_late"}
        payload = {**{f: v for f, v in old["payload"].items() if f not in drop}, "text": check_text(text),
                   "evidence": list(evidence)[:20], "generation": max(e["payload"].get("generation", 0) for e in history) + 1,
                   "supersedes": old_id, "verified_at": now}
        deadline = expires or now + 3 * D
        if expires:
            payload["fixed_expiry"] = True
        if origin:
            given = contract or {}
            payload["origin"] = {"packet_id": str(origin["packet_id"]), "item_ref": str(origin["item_ref"])}
            if payload["priority"] == "urgent" and not given.get("urgent_reason"):
                payload["priority"] = "time_sensitive"  # an update does not inherit the old notice's urgency
            inherited = {"type": old["payload"]["type"]} if old["payload"].get("typed") else {}
            payload.update(candidates.fields(payload, {**inherited, **given}, now, origin=origin))
            deadline = now + candidates.expiry(payload)
            failed = gates(k, payload, deadline, now)
            if failed:  # before the old notice is touched
                raise ValueError(f"this update fails the {failed} gate, so the earlier notice stays as it is")
        if old["state"] in UNSENT:
            patch(k.store, old_id, "superseded", reason="superseded", now=now)
        new = k.store.create("notice", old["natural_key"], payload, deadline=deadline, now=now, dedupe=False, reason="supersede")
    return schedule(k, new, now)


def decide(k, item, verdict, *, text=None, priority=None, topic=None, about=None, kind="tell", assignment_id=None,
           origin=None, options=None, recommendation=None, contract=None, prepared=None, start=None, send=None, now):
    """One patrol verdict on an observed item (send/skip/supersede, `about` a notified event) or a due notice
    (send/skip/withdraw). Options and a recommendation belong only to a question being created."""
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")
    options, recommendation = check_ask(options, recommendation)
    fields = options is not None or recommendation is not None
    if item["kind"] == "observed":
        if verdict == "withdraw":
            raise ValueError("withdraw applies to a due notice; skip an observed item instead")
        if fields and verdict in ("skip", "supersede"):
            raise ValueError("options and recommendation apply only to a question (send with do=ask)")
        sources = [item["url"]] if item.get("url") else []
        key, _ = keys.notice_key(item.get("upstream_id"), sources, item["title"], item.get("ts") or now)
        contract = {**(contract or {}), **candidates.of_item(item, now)}
        if about and verdict == "send":
            raise ValueError("an item about a notified event is `skip`, or `supersede` for a real development")
        if verdict == "skip":
            if about:
                alias(k, about, key, now)
            return {"result": "skipped", **({"about": about} if about else {})}
        if verdict == "supersede":
            live = k.store.get(about) if about else known(k.store, key, now)
            if not live or live["state"] not in LIVE:
                raise ValueError("nothing was notified for this item; use send, or `about` a context.notified ref")
            e = supersede(k, live["id"], text=text, evidence=[item["ref"]], now=now, origin=origin, contract=contract)
            alias(k, e["id"], key, now)
            return {"result": "superseded", "notice": e["id"], "state": e["state"]}
        if topic in RESERVED_TOPICS:
            raise ValueError(f"topic {topic!r} is reserved for Muse's own questions and follow-ups")
        notice = dict(text=text, priority=priority or "ordinary", contract=contract, title=item["title"], upstream_id=item.get("upstream_id"),
                      extra={"due_soon": True} if item.get("due_soon") else None,
                      topic=str(topic or "").strip()[:100], kind=kind, assignment_id=assignment_id,
                      sources=sources, source_id=item.get("source_id"), observed_at=item.get("ts"), evidence=[item["ref"]],
                      origin=origin, options=options, recommendation=recommendation, now=now)
        with k.store.atomic():  # the 3-card cap is read and the notice written in one transaction
            offered = {}
            if start is not None:
                from . import deck
                card, why = deck.attach(k.store, {"prompt": deck.check(start, text, topic)}, key, contract["development_hash"], now)
                offered = {"card": why or "attached"}
                if card:
                    notice["extra"] = {**(notice["extra"] or {}), "card": card}
            elif send is not None:  # a draft card; a refused one leaves the notice and its file, as deck_full does
                from . import artifacts, deck
                try:
                    if not preferences(k.home).get("drafts"):
                        raise ValueError("drafts is off")
                    card, why = deck.attach(k.store, {"draft": deck.check_draft(send, artifacts.clean(prepared)["body"], item, text)},
                                            key, contract["development_hash"], now)
                except ValueError as exc:
                    card, why = None, f"refused: {exc}"
                offered = {"card": why or "attached"}
                if card:
                    notice["extra"] = {**(notice["extra"] or {}), "card": card}
            if prepared is None:
                e = draft(k, **notice)
            else:
                from . import artifacts
                contract.setdefault("decision_needed", artifacts.clean(prepared)["decision_needed"])
                e = artifacts.draft(k, key, prepared, **notice)
        return {"result": "existing" if e["existing"] else "drafted", "notice": e["id"], "state": e["state"],
                **({} if e["existing"] else offered)}
    if fields:
        raise ValueError("options and recommendation apply only to a new question, not a due notice")
    if verdict == "supersede":
        raise ValueError("supersede needs a new observation: observe the item and supersede its ref")
    if verdict == "send":
        e = patch(k.store, item["ref"], expect=UNSENT, reason="reverified", payload={"verified_at": now}, now=now)
        if e is None:
            return {"result": "not_pending"}
        e = schedule(k, e, now)
        return {"result": "reverified", "notice": e["id"], "state": e["state"]}
    e = withdraw(k, item["ref"], reason=f"patrol:{verdict}", now=now)
    return {"result": "withdrawn" if e else "not_pending", "notice": item["ref"]}


def due_items(k, now):
    """Scheduled notices that need the model again: stale evidence, or eligible for 6h and still unsent."""
    rows = [e for e in reversed(k.store.query("notice", state="scheduled"))
            if e["payload"].get("topic") not in CODE_TOPICS and (e["payload"].get("next_eligible") or 0) <= now
            and (stale(e["payload"], now) or (e["payload"].get("next_eligible") or 0) <= now - STUCK_AFTER)]
    return [{"kind": "notice", "ref": e["id"], "text": text_of(e["payload"])[:TEXT_MAX], "title": e["payload"].get("title"),
             "priority": e["payload"].get("priority", "ordinary"), "verified_at": e["payload"].get("verified_at"),
             "why": "stale" if stale(e["payload"], now) else "stuck"} for e in rows]


def open_model_ask(store, now):
    """A model question still waiting for the user: kind ask, no goal or assignment, unanswered, and sending/unknown
    or sent within OPEN_ASK_AGE. Code questions (goal or assignment) are never returned."""
    rows = [*store.query("notice", state=("sending", "unknown")), *store.query("notice", state="sent", touched=now - OPEN_ASK_AGE)]
    for e in sorted(rows, key=lambda e: (-e["state_since"], e["id"])):
        p = e["payload"]
        if (p.get("kind") == "ask" and not p.get("goal_id") and not p.get("assignment_id") and not p.get("answer")
                and (e["state"] in ("sending", "unknown")
                     or (p.get("sent_at") or e["state_since"]) >= now - OPEN_ASK_AGE)):
            return e
    return None


def hold_until(k, e, reason, until, now, **record):
    """Claim's hold: the notice stays scheduled until `until`, its typed lifetime moving with it."""
    held = patch(k.store, e["id"], expect=("scheduled",), reason=f"hold:{reason}", now=now, payload={"next_eligible": until, **record},
                 deadline=candidates.extended(e, until))
    candidates.record_decision(k.store, held, stage="claim", reason=reason, verdict="held", now=now, tz=k.tz(), until=until)


def claim(k, job, execution_id, now, presence=False, native=None, message=None):
    """Claim for one muse-deliver run (`job`, its host `execution_id`) the scheduled notices whose gate is open
    now, in pacing.order, at most PER_MESSAGE; kernel.pacing holds or bundles the ones a model raised. Budgets are checked and notices claimed in one write
    transaction, so two runs cannot both spend a budget, claim a notice or use an edition slot (kernel.editions, which
    also defines the order of the holds). At most one question (kind=ask) goes in a
    message, and another model question waits while an earlier one is unanswered and open.
    `native`: the claim of the gateway's UI worker (kernel.native), whose cards have no execution receipt, as the id of
    the conversation they go to. `message` (a dict, empty at first) claims one notice per call for the same message."""
    from . import artifacts, cards, day, editions, native as ui, pacing, recheck, touch
    store = k.store
    for e in reversed(store.query("notice", state="drafted")):
        schedule(k, e, now)
    prefs, tz = preferences(k.home), k.tz()
    # asked once and outside the write transaction: the host resolves the route and reads its sessions
    private = (any(e["payload"].get("private") for e in store.query("notice", state="scheduled"))
               and k.adapter.cron.private_route(job))
    claimed = []
    m = {} if message is None else message
    with store.atomic():
        if not m:
            m.update(snap=pacing.snapshot(store, prefs, now, tz), paced=0, opened=False, ask=False, count=0,
                     slot=editions.next_slot(k, prefs, now, tz) if prefs["editions"] else None)
        limit = PER_MESSAGE - m["count"] if message is None else min(1, PER_MESSAGE - m["count"])
        open_ask = open_model_ask(store, now)
        ask_claimed = m["ask"]
        hint = store.meta("reply_hint") is None
        snap, paced, opened = m["snap"], m["paced"], m["opened"]
        told, reset = candidates.history(store, now), store.meta(candidates.RESET_AT) or 0
        lifted = store.meta(candidates.ALLOWED)
        slot, slot_used = m["slot"], False
        rule = candidates.topic_rule(prefs)
        held = not native and ui.holds(store, prefs, job, now)
        for e in editions.reorder(sorted(store.query("notice", state="scheduled"), key=pacing.order), slot, prefs):
            p = e["payload"]
            own = p.get("text_only") or p.get("chat_ask") or ui.asks_user(store, p)  # muse-deliver's, not the card worker's (a question drafted after native.to_chat too)
            if own if native else held and not own:
                continue  # the other sender's
            stale_hold = p.get("topic_rule") not in (None, rule) or p.get("edition_hold") and not prefs["editions"]
            if stale_hold and (p.get("next_eligible") or 0) > now:
                # the settings behind the hold changed: judge the notice again instead of waiting out the old ones
                e = patch(store, e["id"], expect=("scheduled",), reason="hold:released", now=now,
                          payload={"next_eligible": now, "topic_rule": None, "edition_hold": None})
                p = e["payload"]
            if p.get("topic") == BRIEF_TOPIC and keys.briefing_day(e["natural_key"]) not in (None, local_day(now, tz)):
                drop(k, e, "brief_stale", now, stage="claim")
                continue
            if len(claimed) >= limit:
                break
            if (p.get("prep") or {}).get("state") in ("requested", "offered") and now < p["prep"]["until"]:
                continue  # a prepared run is filling this notice (kernel.checkins.prep_tick); at `until` it goes as it is
            if p.get("private") and private is not True:
                if private is False:
                    drop(k, e, "private_context_wrong_channel", now, stage="claim")
                continue  # the host could not tell: held, never sent on a guess
            level = learned(store, now, category(p))
            if stopped(prefs, p) or shadowed(prefs, p) or level == "quiet" or (level == "cap" and p.get("priority", "ordinary") != "ordinary"):
                schedule(k, e, now, prefs)
                continue
            if p.get("kind") == "ask":
                if ask_claimed:
                    continue  # one question per message; the rest stay scheduled untouched
                if not p.get("goal_id") and not p.get("assignment_id") and open_ask is not None:
                    if (p.get("next_eligible") or 0) <= now:  # logged once a day, so an expiry has a reason
                        candidates.record_decision(store, e, stage="claim", reason="open_question", verdict="held", now=now, tz=tz)
                    continue  # a model question waits for the open one; code questions are exempt
            if interest_closed(k, p):
                schedule(k, e, now, prefs)
                continue
            if (p.get("next_eligible") or 0) > now:
                if not p.get("on_time") or p.get("retries"):
                    continue
                e = schedule(k, e, now, prefs)  # the quiet-hours preference may have changed since it was held (not a retry backoff)
                p = e["payload"]
                if e["state"] != "scheduled" or (p.get("next_eligible") or 0) > now:
                    continue
            if stale(p, now):
                candidates.record_decision(store, e, stage="claim", reason="evidence_stale", verdict="held", now=now, tz=tz)
                continue
            priority = p.get("priority", "ordinary")
            item_prefs = topic_prefs(prefs, p.get("topic"), p.get("on_time"))
            eligible = gate(priority, item_prefs, now, tz, spent_today(store, priority, now, tz))
            if (eligible is None or eligible > now or p.get("topic") in item_prefs["blocked_topics"]
                    or not p.get("asked") and effective(store, priority, item_prefs, now, tz) != priority):
                schedule(k, e, now, prefs)
                continue
            if until := editions.hold(slot, e, now):
                hold_until(k, e, "edition_window", until, now, edition_hold=True)
                continue
            editor = editions.edited(k, prefs, slot, e, now, tz)  # the only reader of `evaluated` slots
            if editor == "skip":
                continue
            if editor not in (None, "outside"):
                hold_until(k, e, "edition_window", editor, now, edition_hold=True)
                continue
            if prefs["recheck"] == "on" and recheck.applies(p) and not recheck.approved(p, now):
                candidates.record_decision(store, e, stage="claim", reason="recheck_pending", verdict="held", now=now, tz=tz)
                continue  # the recheck job answers, or recheck.timeouts decides
            if not pacing.code(p) and priority != "urgent" and paced >= prefs["bundle_max"]:
                continue  # the next run gates it again; awaited work fills a bundle but is never held by the pacing below
            if not pacing.exempt(p) or p.get("due_soon") or pacing.nudge(p):  # a heads-up still answers to the user's rating of its topic
                wait = None if pacing.nudge(p) else candidates.cooling(told, p, now, rule=rule, reset=reset, own=e["id"], soft=True, lifted=lifted, resets=store.meta(candidates.IGNORE_RESET))
                if not wait and not p.get("text_only"):  # one a card could not show passed pacing when it was claimed
                    packed = False
                    if pacing.nice(p):  # a full day keeps the nice-to-know for tomorrow, unless that would be past its lifetime
                        if "packed" not in m:
                            m["packed"] = day.safe_load(k, now)["level"] == "packed"
                        opens = pacing.tomorrow(now, tz).timestamp()
                        opens = max(opens, gate(priority, item_prefs, opens, tz) or opens)
                        packed = m["packed"] and (candidates.extended(e, opens) or e["deadline"]) > opens
                    wait = pacing.hold(snap, p, prefs, now, tz, claimed=paced, opened=opened, packed=packed,
                                       presence=presence and p.get("presence_holds", 0) < pacing.PRESENCE_HOLDS)
                if wait:
                    until = max(wait[1], gate(priority, item_prefs, wait[1], tz) or wait[1])
                    record = ({"topic_rule": rule} if wait[0] == "cooldown_active" else
                              {"presence_holds": p.get("presence_holds", 0) + 1} if wait[0] == "presence_active" else {})
                    hold_until(k, e, wait[0], until, now, **record)
                    continue
            extra = touch.refreshed(k, p, now) if pacing.nudge(p) else {}  # a held or late nudge must not offer a time that has passed
            made = p.get("artifact")
            if made and p.get("attachment") == made.get("path") and not artifacts.intact(k.home, made):
                # never announced as ready: the notice still goes, without the file and saying so
                extra = {"attachment": None, "artifact": {**made, "state": "missing"},
                         **({"card": None} if "draft" in (p.get("card") or {}) else {}),  # a draft nobody can read is not offered
                         "text": text_of(p)[:TEXT_MAX - len(artifacts.UNVERIFIED)] + artifacts.UNVERIFIED}
                candidates.record_decision(store, e, stage="claim", reason="artifact_missing", verdict="sent", now=now, tz=tz)
            if native:
                extra.update(ui_claim=now, ui_chat=native, ui_card=2, expires_at=e["deadline"], choices=None)
            elif choices := cards.chat_choices(store, p, e["natural_key"], now, k):  # text delivery: the question carries its choices, whichever sender routed it
                extra["choices"] = choices
            elif choices := cards.chat_ratings(store, p):  # news of a model category: tap to rate it (cut below when it shares the message)
                extra["choices"] = choices
            if hint and not claimed:
                extra["reply_hint"] = True
            if not pacing.exempt(p) and priority == "urgent" and not p.get("borrowed"):  # a retry does not borrow again
                if pacing.borrow(store, snap, prefs, paced, now, tz):
                    extra["borrowed"] = True
            if slot and slot["opens"] <= now and editions.waits(p) and editor != "outside":
                extra["edition"] = slot["key"]
            if p.get("edition_hold"):
                extra["edition_hold"] = None  # a delivery retry must not look held
            moved = patch(store, e["id"], "sending", reason="claim", now=now, payload={
                "delivery_key": delivery_key(e["natural_key"], p.get("generation", 0)), "target": job.get("deliver"),
                "job_id": job["id"], "execution_id": execution_id, "dispatched_at": now, **extra})
            if moved:
                claimed.append(moved)
                if candidates.learns(p):
                    told.append(moved)
                if not pacing.code(p):
                    if priority == "urgent" and not pacing.exempt(p):  # it skipped pacing: log that, with its urgent_reason on the notice
                        candidates.record_decision(store, moved, stage="claim", reason="urgent_bypass", verdict="sent", now=now, tz=tz)
                    paced += 1
                    opened = opened or priority != "urgent" and not pacing.exempt(p)
                if hint and len(claimed) == 1:
                    store.set_meta("reply_hint", now)
                if p.get("kind") == "ask":
                    ask_claimed = True
                slot_used = slot_used or "edition" in extra and not editions.spares(k, prefs, slot, p, now)
        if slot_used:
            editions.use(k, slot, now)
        m.update(paced=paced, opened=opened, ask=ask_claimed, count=m["count"] + len(claimed))
        bundle = "b:" + hashlib.sha256("|".join([str(execution_id), *sorted(e["payload"]["delivery_key"] for e in claimed)]).encode()).hexdigest()
        # one tap set per message: ratings are offered only when the message carries exactly one notice
        lone = len(claimed) == 1
        return [patch(store, e["id"], reason="bundle", now=now, payload={
            "bundle_key": bundle, **({} if lone or e["payload"].get("choices") != [l for _, l in cards.RATINGS] else {"choices": None})})
            for e in claimed]


def health_followup(k, now):
    """Tick step: a medium or high health item still open after HEALTH_AFTER becomes one notice for the main session, the
    only place that can act on it; once per incident (`first_seen`), withdrawn if it clears before delivery. Health
    stays read-only and keeps its own exits, so a broken Notifier cannot hide itself: this only reads health.json."""
    try:
        report = json.loads((k.home / "muse" / "health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    items = {(f["id"], f["first_seen"]): f for f in report.get("invariants", ())
             if f.get("level") in ("medium", "high") and f.get("first_seen")}
    job = k.adapter.cron.job("health")
    wording = job and job.get("enabled") and not job.get("no_agent")
    returned = set()
    for e in k.store.query("notice", state=UNSENT):
        p = e["payload"]
        if p.get("topic") == HEALTH_TOPIC and (wording or not all(tuple(pair) in items for pair in p.get("health_items", ()))):
            if withdraw(k, e["id"], reason="health_wording" if wording else "health_cleared", now=now, by_code=True) and wording:
                returned.update(tuple(pair) for pair in p.get("health_items", ()))
    if wording:
        if returned:
            with k.store.atomic():
                k.store.set_meta("health_followed", sorted({tuple(pair) for pair in k.store.meta("health_followed", [])} - returned))
        return 0
    told = {tuple(pair) for pair in k.store.meta("health_followed", [])} & set(items)
    fresh = [(key, f) for key, f in sorted(items.items()) if key not in told
             and datetime.fromisoformat(key[1]).timestamp() <= now - HEALTH_AFTER]
    if not fresh:
        k.store.set_meta("health_followed", sorted(told))
        return 0
    pairs = [list(key) for key, _ in fresh]
    text = "\n".join(f"- {clip(f['detail'], 300)}" + (f" Next step: {clip(f['fix'], 200)}" if f.get("fix") else "") for _, f in fresh)
    high = any(f["level"] == "high" for _, f in fresh)
    with k.store.atomic():
        k.store.set_meta("health_followed", sorted(told | {key for key, _ in fresh}))
        e = draft(k, text=clip("Not working for over a day:\n" + text, TEXT_MAX), priority="time_sensitive" if high else "ordinary",
                  title="Open health problems", topic=HEALTH_TOPIC, notice_key=keys.health_notice_key(pairs), now=now)
        patch(k.store, e["id"], reason="health_items", payload={"health_items": pairs}, now=now)
    return len(fresh)


def sync_attach(k, job):
    """Deliver run: with `interactive` on and a route of explicit platform targets, have Hermes mirror what this job delivers
    into the chat's transcript, so the user's reply there is a conversation (kernel.companion). Muse resets the switch only
    when it set it (`meta.attach_set`), never a user's own setting; once the user turns it off it is never set again for that job (`meta.attach_user_off`); a failed host call is tried again next run."""
    mine, off = bool(k.store.meta("attach_set")), set(k.store.meta("attach_user_off") or [])
    want = bool(preferences(k.home)["interactive"] and media_route(job.get("deliver")))
    have = bool(job.get("attach_to_session"))
    attach = getattr(k.adapter.cron, "set_attach", None)  # an adapter without it simply never mirrors
    if mine and not have:  # Muse set it and it now reads off: the user turned it off, for good (per job)
        with k.store.atomic():
            k.store.set_meta("attach_user_off", sorted(off | {job["id"]}))
            k.store.set_meta("attach_set", False)
    elif want and not have and job["id"] not in off and attach and attach(job["id"], True):
        with k.store.atomic():
            k.store.set_meta("attach_set", True)
    elif not want and mine and attach and attach(job["id"], False):
        with k.store.atomic():
            k.store.set_meta("attach_set", False)


def media_route(deliver):
    """True only when a job's deliver route is one or more explicit platform targets (not local, origin, all, inbox,
    bot-chat or room:*): only then is a notice attachment sent as a MEDIA: line. Anything uncertain is False."""
    if isinstance(deliver, (list, tuple)):
        deliver = ",".join(str(t) for t in deliver)
    if not isinstance(deliver, str):
        return False
    return all(t and t not in ("local", "origin", "all", "inbox") and not t.startswith("bot-chat") and not t.startswith("room:")
               for t in (t.strip().lower() for t in deliver.split(",")))


def _card_line(p):
    """The plain-text form of a Start card or draft: what each choice would do. With the tap `Choices:` line the choices are named, never typed
    as replies."""
    card = p.get("card") or {}
    if not card or card.get("hidden") or card.get("started") or card.get("edited") or "to" not in card.get("draft", {"to": 1}):
        return ""
    tap = len(choices_of(p)) > 1
    if draft := card.get("draft"):
        from . import deck
        ask = deck.question(draft)  # the question a tap card must carry: its recipients and subject come from code
        now = ('\nSend: I will send this draft by {c} to {to}, exactly as written, once (good for 72 hours). Edit changes it, Don\'t send drops it.' if tap else
               '\nReply "send" and I will send this draft by {c} to {to}, exactly as written, once (good for 72 hours). Reply "edit" to change it or "no" to drop it.')
        return now.format(c=draft["channel"], to=", ".join(draft["to"])) + (f'\nTap card question, word for word: {ask}' if ask and tap else "")
    return (f'\nStart: I will {card["prompt"]} (preparation only; nothing is sent or changed outside Muse). Hide drops it.' if tap else
            f'\nReply "start" and I will: {card["prompt"]} (preparation only; nothing is sent or changed outside Muse). Reply "hide" to drop it.')


def message(notices, *, home=None, media_ok=False, deck=True):
    """The run's stdout: each claimed notice's own text and sources, separated by a rule ('' is silent). It is the
    assistant speaking, so there is no signature; the first delivery carries a one-time reply hint line, and a
    last line that could parse as Hermes' {"wakeAgent": false} gate gets a closing rule, so no notice text can
    silence its own delivery. A notice with an attachment adds a MEDIA: line on an explicit platform route and a
    File: line elsewhere. `deck` False (the route is not the user's private surface) leaves out the Start card's reply line.
    shortcut: Hermes' strict media policy may drop an attachment older than its recency window or under a denylisted
    root; the File: fallback covers bot-chat and any route not known to accept media."""
    last = [choices_line(choices_of(e["payload"]), media_ok) for e in notices if choices_line(choices_of(e["payload"]))]
    last = last[0] if len(last) == 1 else ""  # one tap set closes the message (after the hint and any file line); several stay with their notices
    text = SEPARATOR.join(render(e["payload"], choices=not last, platform=media_ok) + (f" {REPLIES[e['payload']['reply']]}" if media_ok and e["payload"].get("reply") in REPLIES and len(choices_of(e["payload"])) < 2 else "")  # a Choices line is the answer
                          + (_card_line(e["payload"]) if deck else "") for e in notices)
    if not text:
        return ""
    if any(e["payload"].get("reply_hint") for e in notices):
        text += "\n\n" + REPLY_HINT
    lines = [f"MEDIA:{Path(home) / 'muse' / att}" if media_ok and home is not None else f"File: {att}"
             for att in (e["payload"].get("attachment") for e in notices) if att]
    if lines:
        text += "\n\n" + "\n".join(lines)
    text += "\n\n" + last if last else ""
    return text + ("\n\n—" if text.rstrip().rsplit("\n", 1)[-1].lstrip().startswith("{") else "")


def apply(k, e, receipt, now):
    """Move a sending/unknown notice by a host receipt; transient host errors leave it for the next tick.
    A v2 notice whose delivery run failed (`run_failed`) is rescheduled up to MAX_DELIVERY_RETRIES times with
    backoff, keeping its delivery_key; one transaction records the failure and the retry."""
    status, reason = receipt.get("status"), receipt.get("reason")
    to = {"sent": "sent", "failed": "failed"}.get(status)
    if status == "unknown" and reason != "host_error":
        to = "unknown"
    if reason == "host_error":
        to = None
    payload = {"job_id": receipt.get("job_id") or e["payload"].get("job_id"),
               "receipt": {f: receipt[f] for f in ("outcome", "reason", "detail") if receipt.get(f)}}
    if to == "sent":
        payload["sent_at"] = now
    if to is None or to == e["state"]:
        if payload["job_id"] == e["payload"].get("job_id"):
            return e
        to = e["state"]
    if to == "failed" and reason in RETRY_REASONS:
        with k.store.atomic():
            current = k.store.get(e["id"])
            p = current["payload"] if current else {}
            retries = (p.get("retries") or 0) + 1
            if (current and current["state"] == e["state"] and current["state"] in ("sending", "unknown")
                    and not p.get("forgotten")  # nothing left to resend
                    and p.get("delivery_key") and p.get("execution_id")
                    and retries <= MAX_DELIVERY_RETRIES
                    and (current["deadline"] is None or current["deadline"] > now)):
                failed = patch(k.store, e["id"], "failed", expect=(e["state"],), reason=f"receipt:failed:{reason}",
                               payload=payload, now=now)
                if failed:
                    return patch(k.store, e["id"], "scheduled", expect=("failed",), reason=f"retry:{retries}",
                                 payload={**payload, "retries": retries, "next_eligible": now + RETRY_BACKOFF[retries - 1]},
                                 deadline=now + RETRY_TTL, now=now) or k.store.get(e["id"])
    return patch(k.store, e["id"], to, expect=(e["state"],), reason=f"receipt:{status}:{reason or ''}", payload=payload, now=now)


def reconcile(k, now):
    """Read receipts of sending/unknown notices: the muse-deliver run that printed them, or (0.4.1) their one-shot
    job by delivery key. Nothing is ever resent: a notice whose run is unreadable stays until its TTL."""
    for e in k.store.query("notice", state=("sending", "unknown")):
        p = e["payload"]
        if not p.get("delivery_key") or p.get("ui_claim"):
            continue  # migrated v1 delivery, or a card (no host receipt to read): its TTL closes it
        if p.get("execution_id"):
            receipt = k.adapter.deliver.receipt(p["job_id"], p["execution_id"])
        else:
            receipt = k.adapter.deliver.legacy_receipt(p["delivery_key"])
        apply(k, e, receipt, now)


def sweep(k):
    """Remove the finished 0.4.1 one-shot delivery jobs whose notice no longer waits for a receipt; idempotent."""
    waiting = {e["payload"].get("delivery_key") for e in k.store.query("notice", state=("sending", "unknown"))}
    return sum(bool(k.adapter.cron.remove(job["id"]))
               for key, job in k.adapter.deliver.legacy_jobs().items() if key not in waiting)
