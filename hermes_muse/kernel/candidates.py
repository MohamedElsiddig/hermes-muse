"""Candidate contract: what a model-written notice declares about itself, the hard gates code applies to it, and the
decision log that says why a notice was dropped, held or let through.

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
STAGES = ("gate", "schedule", "claim", "withdraw")
REASONS = (
    "no_evidence", "expired", "duplicate", "below_threshold", "no_decision_value",
    "interest_closed", "learned_quiet", "topic_blocked", "priority_off", "brief_stale",
    "evidence_stale", "quiet_hours", "budget", "cooldown", "withdrawn",
    "private_context_wrong_channel", "daily_max", "reserve", "min_gap", "active_user", "presence_active", "urgent_bypass",
)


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
            **given, "type": kind or DEFAULT_TYPE, "typed": bool(kind), "topic_key": norm(p.get("topic")),
            "entity_keys": entity_keys(p), "generated_at": now, "model_text": True,
            "cooldown_group": norm(p.get("topic")) or kind or DEFAULT_TYPE,
            "generation_run_id": str(origin["packet_id"]) if origin else None}


def expiry(p):
    return TYPE_EXPIRY.get(p["type"], DEFAULT_EXPIRY) if p.get("typed") else DEFAULT_EXPIRY


def extended(e, eligible):
    """The new deadline of model notice `e` first sendable at `eligible`, or None to keep it: its type's lifetime counts
    from then, up to 3 days (or its own longer lifetime) after it was written. An explicit expiry and a delivery
    retry keep theirs."""
    p = e["payload"]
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


def precheck(p, deadline, now):
    """The hard gate a model-written notice fails on its own contract, or None."""
    if deadline <= now:
        return "expired"
    if not p["evidence_refs"]:
        return "no_evidence"
    if p.get("score") is not None and p["score"] < TYPE_THRESHOLD[p["type"]]:
        return "below_threshold"
    # A question (kind=ask) is itself the decision; anything else of these types must name one or bring something ready.
    if p["type"] in NEEDS_DECISION and p.get("kind") != "ask" and not (p.get("decision_needed") or p.get("attachment")):
        return "no_decision_value"
    return None


def record_decision(store, e, *, stage, reason, verdict, now, tz, until=None):
    """Log one decision about notice `e`; call it inside the transaction that applies it. `verdict` is what happened:
    withdrawn, held, sent or duplicate."""
    from .notifier import category
    if stage not in STAGES or reason not in REASONS:
        raise ValueError(f"unknown decision {stage!r}/{reason!r}")
    p, day = e["payload"], local_day(now, tz)
    ages = [round(now - ref["fetched_at"]) for ref in p.get("evidence_refs") or () if ref.get("fetched_at")]
    return store.create("decision", keys.decision_key(stage, e["id"], reason, day), {
        "stage": stage, "subject": e["id"], "reason": reason, "verdict": verdict, "category": category(p), "score": p.get("score"),
        "components": p.get("components"), "evidence_ages": ages, "until": until, "day": day, "at": now}, now=now, reason="decide")


def decisions_of(store, subject):
    """This notice's logged decisions, oldest first."""
    return sorted((e["payload"] for e in store.query("decision") if e["payload"].get("subject") == subject), key=lambda p: p["at"])
