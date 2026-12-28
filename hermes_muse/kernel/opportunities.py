"""Workflow opportunities: code mines bounded, redacted evidence from the last 30 days and the nightly model decides
whether one is worth recording as a suggestion. Nothing is applied, pushed as a notice or auto-created; the user
accepts or dismisses it in the main conversation. One permanent entity per trigger and normalized subject."""
from ..host.sessions import redact
from .common import D
from .store import keys

WINDOW_DAYS = 30
WINDOW = 30 * D
FINDING_MIN = 2       # recurring review findings of one fingerprint
JOURNAL_MIN = 5       # noisy skipped or duplicate patrol candidates
ASSIGNMENT_MIN = 2    # assignments that ended failed, stalled or lost
MAX = 3               # opportunities offered per night
OPEN_SCAN = 100       # open opportunities the weekly digest ranks (each expires after 30 days)
EVIDENCE_MAX = 8
SAMPLES_MAX = 3
SAMPLE_MAX = 200
TITLE_MAX = 200
SUGGESTION_MAX = 1000
REASON_MAX = 200
AREAS = ("skill", "rule", "automation", "preference")
LEVELS = ("low", "medium", "high")
DECISIONS = ("record", "dismiss")
FIELDS = ("trigger", "subject", "title", "suggestion", "area", "benefit", "effort", "confidence", "evidence",
          "count", "window_days", "created", "origin")
_DECISION_FIELDS = {"candidate_ref", "decision", "title", "suggestion", "area", "benefit", "effort", "reason"}
_RECORD_ONLY = ("title", "suggestion", "area", "benefit", "effort")
_RANK = {"high": 0, "medium": 1, "low": 2}


def _sample(value):
    if value is None:
        return None
    return redact(str(value)).strip()[:SAMPLE_MAX].strip() or None


def _confidence(count, threshold):
    if count >= 2 * threshold:
        return "high"
    if count > threshold:
        return "medium"
    return "low"


def _in_window(e, now, payload_field=None):
    p = e["payload"]
    at = p.get(payload_field) if payload_field else None
    if not isinstance(at, (int, float)):
        at = e["state_since"]
    return at >= now - WINDOW


def _blocked(store, key):
    return bool(store.query("opportunity", natural_key=key, limit=1)
                or store.query("tombstone", natural_key=key, limit=1))


def _norm(subject):
    return " ".join(str(subject).casefold().split())


def _finding_created(store, e):
    """A finding's creation time: its payload `created`, else its create event (from_state None); None when the
    create event was purged (>30 days) so freshness cannot be proven."""
    created = e["payload"].get("created")
    if type(created) in (int, float):
        return created
    events = store.events(e["id"])
    if events and events[0].get("from_state") is None and type(events[0].get("at")) in (int, float):
        return events[0]["at"]
    return None


def _append_ref(refs, ref):
    if ref not in refs and len(refs) < EVIDENCE_MAX:
        refs.append(ref)


def _item(trigger, subject, rows, threshold, evidence, samples):
    count = len(rows)
    return {"kind": "opportunity", "ref": keys.opportunity_key(trigger, subject), "trigger": trigger,
            "subject": subject, "confidence": _confidence(count, threshold), "count": count,
            "window_days": WINDOW_DAYS, "evidence": evidence, "samples": samples}


def _mine_findings(store, now):
    groups = {}
    for e in store.query("finding", since=now - WINDOW):
        created = _finding_created(store, e)
        if created is None or created < now - WINDOW:
            continue
        p = e["payload"]
        verdict = p.get("verdict")
        if verdict not in ("agent_gap", "friction"):
            continue
        evidence = p.get("evidence") or ()
        rule = next((r for r in evidence if isinstance(r, str) and r.startswith("rule:")), "")
        groups.setdefault(_norm(f"{verdict}:{rule}"), []).append(e)
    out = []
    for subject, rows in groups.items():
        if len(rows) < FINDING_MIN:
            continue
        reviews, hidden, samples = [], [], []
        for e in rows:
            turn = e["payload"].get("turn")
            if turn and f"review:{turn}" not in reviews:
                reviews.append(f"review:{turn}")
            if e["id"] not in hidden:
                hidden.append(e["id"])
            sample = _sample(e["payload"].get("reason"))
            if sample and len(samples) < SAMPLES_MAX:
                samples.append(sample)
        refs = []
        for ref in (*reviews, *hidden):
            if len(refs) >= EVIDENCE_MAX:
                break
            _append_ref(refs, ref)
        out.append(_item("finding", subject, rows, FINDING_MIN, refs, samples))
    return out


def _mine_candidates(store, now):
    groups = {}
    for e in store.query("candidate", since=now - WINDOW):
        p = e["payload"]
        if p.get("verdict") not in ("skip", "duplicate") or not _in_window(e, now, "at"):
            continue
        subject = _norm(str(p.get("rule") or "").strip() or str(p.get("source_id") or "").strip()
                        or str(p.get("notice_key") or "").strip())
        if not subject:
            continue
        groups.setdefault(subject, []).append(e)
    out = []
    for subject, rows in groups.items():
        if len(rows) < JOURNAL_MIN:
            continue
        refs, samples = [], []
        for e in rows:
            _append_ref(refs, e["id"])
            sample = _sample(e["payload"].get("why"))
            if sample and len(samples) < SAMPLES_MAX:
                samples.append(sample)
        out.append(_item("candidate", subject, rows, JOURNAL_MIN, refs, samples))
    return out


def _mine_assignments(store, now):
    groups = {}
    for e in store.query("assignment", since=now - WINDOW):
        if e["state"] not in ("failed", "stalled", "lost") or not _in_window(e, now):
            continue
        subject = _norm(str(e["payload"].get("executor") or "").strip())
        if not subject:
            continue
        groups.setdefault(subject, []).append(e)
    out = []
    for subject, rows in groups.items():
        if len(rows) < ASSIGNMENT_MIN:
            continue
        refs, samples = [], []
        for e in rows:
            _append_ref(refs, e["id"])
            p = e["payload"]
            sample = _sample(p.get("conclusion") or p.get("question"))
            if sample and len(samples) < SAMPLES_MAX:
                samples.append(sample)
        out.append(_item("assignment", subject, rows, ASSIGNMENT_MIN, refs, samples))
    return out


def mine(k, now):
    """Bounded opportunity candidates from the last 30 days, priority/count/subject ordered, excluding any
    trigger+subject that already has an opportunity in any state or a tombstone; at most MAX per epoch-day period
    across batches, counting opportunity rows created this period."""
    period_start = int(now // D) * D
    used = sum(type(e["payload"].get("created")) in (int, float)
               and period_start <= e["payload"]["created"] < period_start + D
               for e in k.store.query("opportunity"))
    remaining = max(0, MAX - used)
    if not remaining:
        return []
    candidates, seen = [], set()
    for found in (*_mine_findings(k.store, now), *_mine_candidates(k.store, now), *_mine_assignments(k.store, now)):
        if found["ref"] in seen or _blocked(k.store, found["ref"]):
            continue
        seen.add(found["ref"])
        candidates.append(found)
    candidates.sort(key=lambda c: (_RANK[c["confidence"]], -c["count"], c["subject"], c["trigger"]))
    return candidates[:remaining]


def _text_field(r, name, limit):
    value = r.get(name)
    if not isinstance(value, str):
        raise ValueError(f"{name} is required and must be a string")
    text = redact(value).strip()[:limit].strip()
    if not text:
        raise ValueError(f"{name} must not be empty after redaction")
    return text


def decide(k, item, r, *, origin, now):
    """Judge one mined opportunity. record needs title, suggestion, area, benefit and effort; dismiss records a
    dismissed row that permanently suppresses the fingerprint, with an optional reason. Idempotent by natural key."""
    if not isinstance(item, dict) or item.get("kind") != "opportunity":
        raise ValueError("not an opportunity item")
    trigger, subject = item.get("trigger"), item.get("subject")
    if trigger not in ("finding", "candidate", "assignment") or not isinstance(subject, str) or not subject:
        raise ValueError("opportunity item needs trigger and subject")
    key = keys.opportunity_key(trigger, subject)
    if item.get("ref") != key:
        raise ValueError("item ref does not match its trigger and subject")
    if not isinstance(r, dict):
        raise ValueError("result must be an object")
    extra = sorted(set(r) - _DECISION_FIELDS)
    if extra:
        raise ValueError(f"unexpected field {extra[0]!r} for an opportunity")
    if r.get("candidate_ref") is not None and r["candidate_ref"] != key:
        raise ValueError(f"candidate_ref {r['candidate_ref']!r} is not this item's ref {key!r}")
    decision = r.get("decision")
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
    base = {"trigger": trigger, "subject": subject, "confidence": item.get("confidence"),
            "evidence": list(item.get("evidence") or ()), "count": item.get("count"),
            "window_days": item.get("window_days"), "created": now, "origin": origin}
    if decision == "record":
        if r.get("reason") is not None:
            raise ValueError("reason applies only to decision dismiss")
        area, benefit, effort = r.get("area"), r.get("benefit"), r.get("effort")
        if area not in AREAS:
            raise ValueError(f"area must be one of {', '.join(AREAS)}")
        if benefit not in LEVELS:
            raise ValueError(f"benefit must be one of {', '.join(LEVELS)}")
        if effort not in LEVELS:
            raise ValueError(f"effort must be one of {', '.join(LEVELS)}")
        title, suggestion = _text_field(r, "title", TITLE_MAX), _text_field(r, "suggestion", SUGGESTION_MAX)
        payload = {**base, "title": title, "suggestion": suggestion, "area": area, "benefit": benefit, "effort": effort}
        state = "open"
    else:
        extra_fields = [f for f in _RECORD_ONLY if r.get(f) is not None]
        if extra_fields:
            raise ValueError(f"{extra_fields[0]} applies only to decision record")
        reason = r.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise ValueError("reason must be a string")
        reason = (redact(reason).strip()[:REASON_MAX].strip() or None) if reason is not None else None
        payload = {**base, "title": "", "suggestion": "", "area": None, "benefit": None, "effort": None, "reason": reason}
        state = "dismissed"
    with k.store.atomic():
        if k.store.query("tombstone", natural_key=key, limit=1):
            raise ValueError("this opportunity was forgotten and cannot be recreated")
        e = k.store.create("opportunity", key, payload, state=state, now=now)
    result = "existing" if e["existing"] else ("recorded" if decision == "record" else "dismissed")
    return {"result": result, "opportunity": e["id"], "state": e["state"]}


MAINTENANCE_OPEN = 3  # proposals from nightly maintenance waiting for an answer


def propose(k, title, suggestion, evidence, *, origin, now):
    """A skill suggestion from nightly maintenance: one permanent row per normalized title, so a dismissed or forgotten
    one never returns. Nothing is applied or sent."""
    key = keys.opportunity_key("maintenance", title)
    with k.store.atomic():
        if _blocked(k.store, key) or sum(e["payload"]["trigger"] == "maintenance"
                                         for e in k.store.query("opportunity", state="open")) >= MAINTENANCE_OPEN:
            return None
        return k.store.create("opportunity", key, {
            "trigger": "maintenance", "subject": _norm(title), "title": redact(title).strip()[:TITLE_MAX],
            "suggestion": redact(suggestion).strip()[:SUGGESTION_MAX], "area": "skill", "benefit": None, "effort": None,
            "confidence": "low", "evidence": evidence, "count": len(evidence), "window_days": WINDOW_DAYS,
            "created": now, "origin": origin}, state="open", now=now)["id"]


def open_list(store, limit=5):
    """Open opportunities, most confident first and newest first within a confidence, summaries only, for the weekly digest (the ids are for
    the assistant that delivers the note, who maps a tap on a title to `feedback kind=opportunity`; the note itself shows none)."""
    rank, seen, rows = {"high": 0, "medium": 1}, set(), []
    # stable sort: relies on store.query returning newest first, so within one confidence the newest comes first
    for e in sorted(store.query("opportunity", state="open", limit=OPEN_SCAN), key=lambda e: rank.get(e["payload"].get("confidence"), 2)):
        title = " ".join(str(e["payload"].get("title") or "").split()).casefold()
        if title not in seen:  # a title names one suggestion, so a tap mapped by title is unique; the duplicate stays in the Store
            seen.add(title)
            rows.append(e)
    rows = rows[:limit]
    return [{"id": e["id"], "title": e["payload"].get("title") or "", "area": e["payload"].get("area"),
             "benefit": e["payload"].get("benefit"), "effort": e["payload"].get("effort"),
             "confidence": e["payload"].get("confidence"),
             "evidence_count": len(e["payload"].get("evidence") or ())} for e in rows]
