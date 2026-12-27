"""Candidate contract: what a model-written notice declares about itself, the hard gates code applies to it, and the
decision log that says why a notice was dropped, held or let through.

Cooldowns and learned offsets are derived on every read from the notices themselves; ignoring a notice writes nothing.
The user's own waiting answers (assignment questions and results) and code notices are outside all of it.

The model supplies free text, enum values and six optional 0-1 score components; every key, hash, time and threshold
here is code's. A component never opens a gate: it can only fail the threshold of its type. Decisions hold ids, enums
and numbers only, never notice text, and repeat at most once per notice, reason and local day.
"""
import hashlib
import json

from ..host.sessions import redact
from .common import D, H, clip, local_day
from .store import keys
from .store.machines import FRESHNESS, stale_after  # noqa: F401  (stale_after is part of the contract)

TYPES = ("awaited", "alert", "prepared", "goal", "delight", "connection", "followup")
COMPONENTS = ("relevance", "actionability", "urgency", "confidence", "novelty", "preparedness")
WEIGHTS = (0.25, 0.20, 0.15, 0.15, 0.15, 0.10)
LOW, MEDIUM, HIGH = 0.35, 0.50, 0.65
TYPE_THRESHOLD = {"awaited": LOW, "alert": LOW, "prepared": MEDIUM, "goal": MEDIUM, "followup": MEDIUM,
                  "delight": HIGH, "connection": HIGH}
DEFAULT_TYPE, DEFAULT_EXPIRY = "alert", 3 * D  # an untyped notice keeps the 3-day life notices always had
TYPE_EXPIRY = {"alert": 6 * H, "followup": 2 * D, "prepared": 7 * D, "delight": 3 * D, "connection": 3 * D}
# Order inside one message: what the user waits for, then what is ready to use, their goals, news, extras.
TYPE_INTERRUPTION = {"awaited": 0, "prepared": 1, "goal": 2, "followup": 2, "alert": 3, "delight": 4, "connection": 4}
NEEDS_DECISION = ("prepared", "goal", "followup")
TEXTS = {"claim": 300, "rationale": 300, "novelty_basis": 300, "decision_needed": 200, "urgent_reason": 200}
FIELDS = ("type", "freshness", "score", *TEXTS)
STAGES = ("gate", "schedule", "claim", "withdraw", "recheck", "shadow", "editor", "draft", "prepare")
PREP_WHY = ("timeout", "not_started", "empty", "job_off", "circuit", "cap", "veiled", "claim", "facts", "error")  # why a prepared reminder went out as the plain one
REASONS = (
    "no_evidence", "expired", "duplicate", "below_threshold", "no_decision_value",
    "interest_closed", "learned_quiet", "topic_blocked", "priority_off", "brief_stale",
    "evidence_stale", "quiet_hours", "budget", "cooldown", "withdrawn",
    "private_context_wrong_channel", "daily_max", "reserve", "busy_day", "min_gap", "active_user", "presence_active", "urgent_bypass",
    "cooldown_active", "already_offered_ignored", "proactive_off",
    "recheck_pending", "recheck_approved", "recheck_revised", "recheck_suppressed", "recheck_deferred", "recheck_uncited",
    "recheck_timeout", "recheck_fallback", "artifact_missing",
    "open_question", "shadow", "edition_window", "lookback_daily_cap",
    "edition_drop", "edition_rewrite", "edition_editor_fallback", "detector_skip", "detector_dropped",
    "native_unavailable", "native_duplicate", "native_unknown",
    "draft_approved", "draft_declined", "draft_edited", "draft_expired", "meeting_skip", "runway_absorbed",
    "prep_late", "subscription_covered", "restated", *(f"prep_fallback:{w}" for w in PREP_WHY),
)
IGNORE_AFTER, IGNORE_WINDOW = 2 * D, 14 * D  # sent, unrated and unanswered this long ago
HIDDEN_AFTER = (7 * D, 30 * D, 30 * D)  # a topic rests after its first, second and later hidden card (K13-T28)
TOPIC_AFTER, TOPIC_IGNORED, TOPIC_RATED = 7 * D, 14 * D, 30 * D  # TOPIC_IGNORED: a question left unanswered
ENTITY_AFTER = 2 * D
IGNORES, IGNORES_AFTER = 3, 7 * D  # this many ignored of one type and category pause it
OFFSET_MAX = 0.10
OFFSETS = {"ignored": 0.02, "not_useful": 0.05, "stop": 0.05, "useful": -0.02, "answered": -0.02}
RESET_AT = "learning_reset_at"
ENTITIES = ("goal_id", "interest_id", "assignment_id")


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def norm(value):
    return " ".join(str(value or "").casefold().split())


def score(components):
    """Weighted 0-1 score; all six components are required, and each is clamped to 0-1."""
    if not isinstance(components, dict) or set(components) != set(COMPONENTS):
        raise ValueError(f"score needs exactly {', '.join(COMPONENTS)}")
    if not all(type(v) in (int, float) and v == v for v in components.values()):
        raise ValueError("every score component must be a number from 0 to 1")
    clean = {name: min(1.0, max(0.0, float(components[name]))) for name in COMPONENTS}
    return clean, round(sum(w * clean[name] for w, name in zip(WEIGHTS, COMPONENTS)), 4)


def contract(r):
    """The validated contract fields of one model result (only those given); raises on a malformed one."""
    out = {}
    for name, allowed in (("type", TYPES), ("freshness", tuple(FRESHNESS))):
        if r.get(name) is not None:
            if r[name] not in allowed:
                raise ValueError(f"{name} must be one of {', '.join(allowed)}")
            out[name] = r[name]
    for name, limit in TEXTS.items():
        if r.get(name) is not None:
            if not isinstance(r[name], str) or len(r[name]) > limit:
                raise ValueError(f"{name} must be a string of at most {limit} characters")
            if r[name].strip():
                out[name] = clip(redact(r[name].strip()), limit)
    if r.get("score") is not None:
        out["components"], out["score"] = score(r["score"])
    return out


def development_hash(item):
    """What the item says, not when it was crawled: the same hash is the same development told again."""
    return _hash([norm(item.get(f)) for f in ("source_id", "upstream_id", "url", "title")])


def evidence_refs(item, now):
    """Where the claim comes from: refs, the check time and a hash of the redacted item, never its text."""
    return [{"source": item.get("source_id"), "ref": item.get("ref"), "fetched_at": now,
             "excerpt_hash": _hash(redact(str(item.get("title") or "")))}]


def of_item(item, now):
    return {"evidence_refs": evidence_refs(item, now), "development_hash": development_hash(item), "observed_ts": item.get("ts")}


def entity_keys(p):
    """Hashed identities a notice is about, derived by code from its links."""
    found = [f"{name}:{p[name]}" for name in ("goal_id", "interest_id", "assignment_id") if p.get(name)]
    refs = [keys.upstream(ref) for ref in (p.get("upstream_id"), *(p.get("sources") or ()))]
    return sorted({*found, *(f"ref:{_hash(ref)}" for ref in refs if ref)})


def fields(p, given, now, *, origin=None):
    """Contract payload of one model-written notice `p` (its ordinary payload), from the validated `given` fields."""
    given = dict(given or {})
    if p["priority"] == "urgent" and not given.get("urgent_reason"):
        raise ValueError("priority=urgent needs urgent_reason: the concrete harm of waiting for the next waking hour")
    kind = given.get("type")
    return {"components": None, "score": None, "freshness": "standard", "development_hash": None, "evidence_refs": [
                {"source": None, "ref": ref, "fetched_at": now, "excerpt_hash": None} for ref in p.get("evidence") or ()],
            **given, "type": kind or DEFAULT_TYPE, "typed": bool(kind),
            "topic_key": given.get("topic_key") or " ".join(filter(None, (norm(p.get("topic")), p.get("topic_target")))),
            "entity_keys": entity_keys(p), "generated_at": now, "model_text": True,
            "cooldown_group": norm(p.get("topic")) or kind or DEFAULT_TYPE,
            "generation_run_id": str(origin["packet_id"]) if origin else None}


def expiry(p):
    return TYPE_EXPIRY.get(p["type"], DEFAULT_EXPIRY) if p.get("typed") else DEFAULT_EXPIRY


DUE_GRACE, DUE_LATE = 1800, 7200  # seconds: a held heads-up keeps this long to be claimed; it is dropped once this late


def extended(e, eligible):
    """The new deadline of model notice `e` first sendable at `eligible`, or None to keep it: its type's lifetime counts
    from then, up to 3 days (or its own longer lifetime) after it was written. An explicit expiry and a delivery
    retry keep theirs, except a heads-up for a time (due_soon, whose life ends an hour after that time) that quiet hours
    or a gate held past it: it still gets DUE_GRACE to be claimed while it is no more than DUE_LATE late."""
    p = e["payload"]
    # shortcut: nothing marks an explicit `expires` apart from the due_soon cap (both set fixed_expiry), so a due_soon notice with its own expires is also held to DUE_LATE; add a marker if one ever needs more
    if (p.get("due_soon") and p.get("observed_ts") and not p.get("retries") and e["deadline"] < eligible + DUE_GRACE
            and eligible + DUE_GRACE <= p["observed_ts"] + DUE_LATE):
        return eligible + DUE_GRACE
    if not p.get("model_text") or p.get("fixed_expiry") or p.get("retries"):
        return None
    life = expiry(p)
    later = min(eligible + life, p["generated_at"] + max(DEFAULT_EXPIRY, life))
    return later if later > e["deadline"] else None


def same_event(p, live):
    """The live notice that already told this topic about the same thing, or None. When both link somewhere, only a
    shared link counts: one goal or interest covers many different things."""
    def linked(found):
        return {key for key in found if key.startswith("ref:")}

    mine = set(p["entity_keys"])
    for e in live:
        theirs = set(e["payload"].get("entity_keys") or ())
        both = linked(mine) and linked(theirs)
        if p["topic_key"] and e["payload"].get("topic_key") == p["topic_key"] and (linked(mine) & theirs if both else mine & theirs):
            return e
    return None


def same_subject(p, q):
    """False when both notices link to something and share none of it: two different items under one topic (used for awaited work). With a link on
    only one side, or none, nothing tells them apart and they count as the same."""
    mine, theirs = ({k for k in x.get("entity_keys") or () if k.startswith("ref:")} for x in (p, q))
    return not (mine and theirs) or bool(mine & theirs)


def unprompted(p):
    """Muse raised it on its own: not a code notice, and not about work the user is waiting for."""
    from .notifier import PACED, category
    return category(p) in PACED and category(p) != "assignment" and not p.get("asked")  # Check In Now was asked for


def learns(p):
    """Whether cooldowns apply: an unprompted notice a model wrote. Older notices carry no `model_text`, so what was
    sent before an upgrade throttles nothing."""
    return unprompted(p) and bool(p.get("model_text"))


IGNORE_RESET = "ignore_reset"  # meta {category: at}: what that category had ignored up to then no longer pauses it (the monthly note, kernel/learned.py)
ALLOWED = "topic_allowed"  # meta {topic_key: at}: sends and ignored notices up to then no longer rest that topic (kernel/ops.py)


# No cooldown rule looks further back: a topic pause (up to 90 days) can rest on the first of up to 10 ignored notices, each
# at most IGNORE_WINDOW (14 days) after the one before.
HISTORY = (90 + 14 * (10 - 1) + 1) * D


def history(store, now):
    """The notices cooldowns are read from: those that may have reached the user, or were rated, in the last HISTORY
    (217 days, the longest any rule can rest on)."""
    from .notifier import SPENT
    since, model = now - HISTORY, '"model_text": true'  # the stored text of the flag, so SQL skips the rest unparsed
    rows = {e["id"]: e for e in (*store.query("notice", state=(*SPENT, "closed_unknown"), touched=since, contains=model),
                                 *store.query("notice", touched=since, contains='"feedback": {'))}
    return sorted((e for e in rows.values() if learns(e["payload"]) and (e["state"] in (*SPENT, "closed_unknown") or e["payload"].get("feedback"))),
                  key=lambda e: (-e["state_since"], e["id"]))


def sent_at(e):
    p = e["payload"]
    return p.get("sent_at") or p.get("dispatched_at") or e["state_since"]


def ignored(e, now, reset=0, window=IGNORE_WINDOW):
    p = e["payload"]
    card = p.get("card") or {}  # starting or hiding a card is an answer
    return (e["state"] == "sent" and not p.get("feedback") and not p.get("answer")
            and not card.get("started") and not card.get("hidden") and not card.get("edited")
            and max(now - window, reset) < sent_at(e) <= now - IGNORE_AFTER)


def topic_rule(prefs):
    """The configurable ignored-topic pause: [how many ignored notices pause a topic (0: never), for how many days]."""
    return [prefs["topic_pause_after"], prefs["topic_pause_days"]]


def topic_pause(times, rule):
    """End of the pause caused by ignored notices of one topic sent at `times`, counted from the latest of them that
    completes the count, or None. They count together within IGNORE_WINDOW per notice after the first: 14 days for
    two, and wide enough for any count although a delivered topic rests TOPIC_AFTER."""
    after, days = rule
    if not after:
        return None
    times, span = sorted(times), max(1, after - 1) * IGNORE_WINDOW
    return max((times[i] + days * D for i in range(after - 1, len(times)) if times[i] - times[i - after + 1] <= span),
               default=None)


def type_cooldowns(rows, now, reset=0, resets=None):
    """{(category, type): end} of the pauses that repeated ignoring caused and that still run; `resets` ({category: at}, meta IGNORE_RESET) ends the
    counting of a category's ignored notices at `at`."""
    from .notifier import category
    groups = {}
    for e in rows:
        name = category(e["payload"])
        if ignored(e, now, max(reset, (resets or {}).get(name, 0))):
            groups.setdefault((name, e["payload"].get("type") or DEFAULT_TYPE), []).append(sent_at(e))
    ends = {key: max(times) + IGNORE_AFTER + IGNORES_AFTER for key, times in groups.items() if len(times) >= IGNORES}
    return {key: end for key, end in ends.items() if end > now}


def cooling(rows, p, now, *, rule, reset=0, own=None, soft=False, lifted=None, resets=None):
    """(reason, until) when notice `p` is in a cooldown against `rows` (see history), else None; the latest end wins.
    A rated topic also stops updates and urgent notices; `soft` adds the per-entity pause, which only holds. `lifted` ({topic:
    at}, meta ALLOWED) lets the topic's own sends and ignored notices up to `at` rest nothing; a rating and the category and
    type pauses are unaffected."""
    lifted = lifted or {}
    from .notifier import DONE_TOPIC, category
    if not learns(p):
        return None
    topic = p.get("topic_key") if p.get("topic") != DONE_TOPIC else None  # one code topic for every goal
    loose = p.get("priority") != "urgent" and not p.get("supersedes") and not p.get("deadline_fire")
    offer = p.get("kind") == "ask" or p.get("decision_needed")
    found, unread, hidden, engaged = [], [], [], 0
    free = bool(p.get("due_soon"))  # a heads-up for a time: only the user's rating on the topic holds it
    for e in rows:
        if e["id"] == own:
            continue
        q = e["payload"]
        same = topic and q.get("topic_key") == topic
        rated = q.get("feedback") or {}
        if same and rated.get("value") in ("not_useful", "stop") and rated["at"] >= max(reset, now - TOPIC_RATED):
            found.append((rated["at"] + TOPIC_RATED, "cooldown_active"))
        if free or not loose or e["state"] not in ("sending", "sent", "unknown", "closed_unknown"):
            continue
        if same and sent_at(e) > lifted.get(topic, -1):
            if at := (q.get("card") or {}).get("hidden"):
                hidden.append(at)
            if p.get("type") != "awaited" or same_subject(p, q):  # for awaited work another item under the same generic topic is not a repeat
                found.append((sent_at(e) + TOPIC_AFTER, "cooldown_active"))
            engaged = max(engaged, (q.get("answer") or {}).get("at") or 0)  # E9: an answered question is the user engaging with this topic
            if ignored(e, now, reset, window=float("inf")):
                unread.append(sent_at(e))
            if offer and q.get("kind") == "ask" and ignored(e, now, reset):  # one unanswered question is enough
                found.append((sent_at(e) + TOPIC_IGNORED, "already_offered_ignored"))
        if soft and any(p.get(name) and p.get(name) == q.get(name) for name in ENTITIES):
            found.append((sent_at(e) + ENTITY_AFTER, "cooldown_active"))
    if hidden:
        found.append((max(hidden) + HIDDEN_AFTER[min(len(hidden), len(HIDDEN_AFTER)) - 1], "cooldown_active"))
    if end := topic_pause([t for t in unread if t > engaged], rule):  # what was ignored before the user last answered no longer counts
        found.append((end, "cooldown_active"))
    if loose and not free and p.get("kind") != "ask":  # a question was asked for (a rule's do=ask); ignored news does not pause it
        end = type_cooldowns(rows, now, reset, resets).get((category(p), p.get("type") or DEFAULT_TYPE))
        if end:
            found.append((end, "cooldown_active"))
    live = [f for f in found if f[0] > now]
    if not live:
        return None
    until, reason = max(live, key=lambda f: (f[1] == "already_offered_ignored", f[0]))
    return reason, until


def learned_offset(store, now, name, rows=None):
    """How much higher (or lower) category `name` must score, within ±OFFSET_MAX; old signals halve every 30 days."""
    from .notifier import LEARN_WINDOW, MODEL_CATEGORIES, category
    if name not in MODEL_CATEGORIES or name == "assignment":
        return 0.0
    rows = history(store, now) if rows is None else rows
    reset = store.meta(RESET_AT) or 0
    data = store.meta("notice_feedback", {}) or {}
    entries = data.get(name) if isinstance(data, dict) else None
    signals = [(x.get("value"), x.get("at")) for x in entries or () if isinstance(x, dict)]
    for e in rows:
        if category(e["payload"]) != name:
            continue
        if ignored(e, now, reset):
            signals.append(("ignored", sent_at(e)))
        elif e["payload"].get("answer"):
            signals.append(("answered", e["payload"]["answer"].get("at")))
    total = sum(OFFSETS.get(value, 0) * 0.5 ** ((now - at) / LEARN_WINDOW) for value, at in signals
                if isinstance(at, (int, float)) and at >= max(reset, now - LEARN_WINDOW)) + 0.0
    return round(min(OFFSET_MAX, max(-OFFSET_MAX, total)), 4)


def precheck(p, deadline, now, *, cooldown=None, offset=0.0):
    """The hard gate a model-written notice fails on its own contract, a cooldown or a learned threshold, or None."""
    if deadline <= now:
        return "expired"
    if not p["evidence_refs"]:
        return "no_evidence"
    if cooldown:
        return cooldown[0]
    if p.get("score") is not None and p["score"] < TYPE_THRESHOLD[p["type"]] + offset:
        return "below_threshold"
    # A question (kind=ask) is itself the decision; anything else of these types must name one or bring something ready.
    if p["type"] in NEEDS_DECISION and p.get("kind") != "ask" and not (p.get("decision_needed") or p.get("attachment")):
        return "no_decision_value"
    return None


def record_decision(store, e, *, stage, reason, verdict, now, tz, until=None, audit=None):
    """Log one decision about notice `e`; call it inside the transaction that applies it. `verdict` is what happened:
    withdrawn, held, sent or duplicate."""
    from .notifier import category
    if stage not in STAGES or reason not in REASONS:
        raise ValueError(f"unknown decision {stage!r}/{reason!r}")
    p, day = e["payload"], local_day(now, tz)
    ages = [round(now - ref["fetched_at"]) for ref in p.get("evidence_refs") or () if ref.get("fetched_at")]
    return store.create("decision", keys.decision_key(stage, e["id"], reason, day), {
        "stage": stage, "subject": e["id"], "reason": reason, "verdict": verdict, "category": category(p), "score": p.get("score"),
        "components": p.get("components"), "evidence_ages": ages, "until": until, "day": day, "at": now,
        **({"audit": audit} if audit else {})}, now=now, reason="decide")


def decisions_of(store, subject):
    """This notice's logged decisions, oldest first."""
    return sorted((e["payload"] for e in store.query("decision", contains=subject) if e["payload"].get("subject") == subject), key=lambda p: p["at"])
