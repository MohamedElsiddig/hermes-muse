"""Final re-check: before a model-written notice goes out, a second model run sees what changed since it was written.

Pref `recheck`: `off` (default) does nothing; `shadow` asks and logs, delivery unchanged; `on` lets claim send a
model-written, non-urgent notice only with a recent approval newer than its evidence. The check can only subtract or
correct: send, revise (no new links), suppress, or defer. Nothing waits for it forever: an unanswered check defers the
notice MAX_DEFERS times at most (not at all when the user is waiting for it) and then lets it through, logged.
The notice and everything in the delta are untrusted data.
"""
import hashlib
import re
import unicodedata
from datetime import datetime

from ..host.sessions import redact
from . import artifacts, candidates, claims, intake, notifier, pacing
from .common import D, H, clip, header, patch, preferences

MODES = ("off", "shadow", "on")
VERDICTS = ("send", "revise", "suppress", "defer")
REASONS = ("still_true", "already_handled", "superseded", "stale_evidence", "duplicate", "not_worth_interrupting",
           "untrusted_instruction", "wrong_channel", "user_active", "other")
LOOKAHEAD = 900     # offered this long before the notice may be sent
TIMEOUT = 300       # after an offer
UNOFFERED = 900     # after the notice became sendable and no run ever took it
APPROVAL_TTL = LOOKAHEAD + UNOFFERED  # asked early, it must outlast a deliver run 10 minutes after the notice is due
TIMEOUT_DEFER = 1800
MAX_DEFERS = 2      # shortcut: then it goes out unchecked, as with recheck off; raise if the check is often slower
LIVE_TURN_TTL, LIVE_DEFER = 600, 600
HOOK_WAIT = 0.05     # the live-turn mark is written inside the user's turn: skipped rather than waited for
DELTA, CLIP = 5, 500
# what Hermes' extract_media turns into an attachment: a quoted or absolute path right after `media:`
MEDIA = re.compile(r"""media:\s*(?:"[^"\n]*"|'[^'\n]*'|`[^`\n]*`|(?:~/|/|[a-z]:[/\\])\S*)""", re.I)
# a phone or account number; shortcut: IBANs only in capitals, lower-case ones rely on their digit runs
NUMBER = re.compile(r"\b[A-Z]{2}\d{2}(?:[\s.\u2010-\u2015-]?[A-Z0-9]){11,30}|\d(?:[\s.\u2010-\u2015\u2212-]*\d)+")
SEPARATORS = re.compile(r"[\s.\u2010-\u2015\u2212-]")
WHEN = re.compile(r"\b\d{4}-\d\d-\d\d\b|\b\d{1,2}[:.]\d\d\b")  # dates and times the notice had may be put side by side
# anything a reader or Hermes could follow: schemes, emails, domains, IPs and absolute paths
# shortcut: a missing space after a full stop reads as a domain and that revision is refused; loosen if real ones fail
LINKS = re.compile(r"""(?:[a-z][a-z0-9+.-]*://|www\.|(?:mailto|tel|data|javascript):)[^\s<>]+
    |(?:[\w.+-]+@)?(?:[\w-]+\.)+[^\W\d_]{2,}(?:[/?\#:][^\s<>]*)?
    |\b\d{1,3}(?:\.\d{1,3}){3}(?:[:/][^\s<>]*)?
    |(?<![\w/.])~?/(?:[\w.-]+/)+[\w.-]*|(?<![\w/.])~?/[\w.-]+\.\w+
    |\b[a-z]:\\[^\s<>]+""", re.I | re.X)


def mode(k):
    try:
        return preferences(k.home)["recheck"]
    except ValueError:  # invalid preferences hold every notice anyway
        return "off"


def applies(p):
    return bool(p.get("model_text")) and p.get("priority") != "urgent" and not p.get("sensitive")  # a sensitive appointment pack is seen by no second run


def edited_at(p):
    """When the edition editor last rewrote the text; an answer about the earlier text does not count."""
    return (p.get("edition_edit") or {}).get("at", 0)


def approved(p, now):
    """A verdict that lets this notice go: newer than its evidence, and recent, however long the notice has waited."""
    r = p.get("recheck") or {}
    since = max(p.get("verified_at") or 0, edited_at(p), max(now, p.get("next_eligible") or 0) - APPROVAL_TTL)
    return not r.get("shadow") and r.get("verdict") in ("send", "revise") and r.get("at", 0) >= since


def answered(p, now, live):
    return approved(p, now) if live else (p.get("recheck") or {}).get("at", 0) >= max(p.get("verified_at") or 0, edited_at(p))


def scheduled(k, now):
    """Scheduled notices the check applies to that are close to being sent and whose evidence is still fresh."""
    return sorted((e for e in k.store.query("notice", state="scheduled")
                   if applies(e["payload"]) and (e["payload"].get("next_eligible") or 0) <= now + LOOKAHEAD
                   and not notifier.stale(e["payload"], now)), key=pacing.order)


def parked(p, open_ask):
    """claim() keeps this model question back while another is open, so checking it now would be wasted."""
    return open_ask is not None and p.get("kind") == "ask" and not p.get("goal_id") and not p.get("assignment_id")


def log(k, e, reason, verdict, now, *, stage="recheck", until=None):
    candidates.record_decision(k.store, e, stage=stage, reason=reason, verdict=verdict, now=now, tz=k.tz(), until=until)


def defer(k, e, until, now, *, reason, record):
    """Hold `e` until `until`; its typed lifetime moves with it, within candidates.extended's bound."""
    with k.store.atomic():
        moved = patch(k.store, e["id"], expect=("scheduled",), reason=f"recheck:{reason}", now=now,
                      payload={"next_eligible": until, "recheck_offered_at": None, **record},
                      deadline=candidates.extended(e, until))
        if moved:
            log(k, moved, reason, "held", now, until=until)
    return moved


def sendable(k, p, at):
    """When a notice deferred to `at` could really go: quiet hours may hold it longer."""
    return notifier.gate(p.get("priority", "ordinary"), preferences(k.home), at, k.tz()) or at


# -- live turn ---------------------------------------------------------------------------------------
def live_key(session_id):
    return hashlib.sha256(session_id.encode()).hexdigest()[:12]


def mark_live(store, key, now, *, on=True):
    """meta.live_turn: a hashed session id and a time, no text. `on` False clears; entries past the TTL go too."""
    with store.atomic(wait=HOOK_WAIT, durable=False):
        marks = {h: m for h, m in (store.meta("live_turn") or {}).items()
                 if now - m.get("at", 0) < LIVE_TURN_TTL and h != key}
        store.set_meta("live_turn", {**marks, **({key: {"at": now}} if on else {})})


# -- packet ------------------------------------------------------------------------------------------
def standing_rules(k):
    try:
        text = (k.home / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""
    return clip(redact(text.partition("\n")[2] if header(text) is not None else text).strip(), 800)


def delta(k, p, now):
    """What happened since the notice was written, bounded and redacted; `delta_refs` is what a verdict may cite."""
    since = p.get("generated_at") or p.get("verified_at") or now

    def newest(rows, at):
        return sorted((e for e in rows if (at(e) or 0) > since), key=at, reverse=True)

    signals = newest(k.store.query("signal", since=since), lambda e: e["payload"].get("created"))[:DELTA]
    sent = newest(k.store.query("notice", state=notifier.SPENT, since=since), lambda e: e["payload"].get("dispatched_at"))
    view = claims.veil(k)  # a title can be private, or carry what a job may not see
    out = {"new_signals": [{"ref": e["natural_key"], "at": e["payload"].get("created"),
                            "text": clip(intake.item(e)["excerpt"], CLIP)} for e in signals],
           "sent_notices": [{"ref": e["id"], "title": view(e)["payload"].get("title"), "at": e["payload"].get("dispatched_at")}
                            for e in sent[:DELTA]],
           "deliveries_since": len(sent)}
    for name, kind in (("goal_changes", "goal"), ("commitment_changes", "commitment")):
        rows = newest(k.store.query(kind), lambda e: e["updated"])[:DELTA]
        out[name] = [{"ref": e["id"], "state": e["state"],
                      "title": clip(e["payload"].get("title") or e["payload"].get("what") or "", 200)} for e in rows]
    try:
        out["settings_changed"] = (k.home / "muse" / "PROACTIVE_PREFERENCES.md").stat().st_mtime > since
    except OSError:
        out["settings_changed"] = False
    out["claims_changed"] = claims.changed_since(k, since)
    tail = k.adapter.sessions.transcript_tail(None, since, DELTA)
    if tail is not None:  # None: the host could not be read, which is not "nothing was said"
        out["transcript_tail"] = tail
    out["delta_refs"] = [x["ref"] for name in ("new_signals", "sent_notices", "goal_changes", "commitment_changes",
                                               "claims_changed", "transcript_tail") for x in out.get(name, ())]
    return out


def item(k, e, prefs, now):
    p, made = e["payload"], e["payload"].get("artifact")
    file = {"artifact": {"path": made["path"], "sha256": made["sha256"], "intact": artifacts.intact(k.home, made)}} if made else {}
    return {**file, "kind": "recheck", "ref": e["id"], "title": p.get("title"), "text": notifier.text_of(p),
            "priority": p.get("priority"), "topic": p.get("topic"), "type": p.get("type"),
            "evidence_refs": p.get("evidence_refs"), "generated_at": p.get("generated_at"), "verified_at": p.get("verified_at"),
            "expires_at": e["deadline"], "offered_at": now, "delta": (seen := delta(k, p, now)), "delta_hash": candidates._hash(seen),
            "prefs": {"blocked_topics": prefs["blocked_topics"]},
            "pacing": {name: prefs[name] for name in ("daily_max", "min_gap_minutes", "start_hour", "end_hour", "start_minute", "end_minute")}}


def items(k, n, now, offered):
    current = mode(k)
    if current == "off":
        return [], {}
    prefs, live = preferences(k.home), current == "on"
    marks = k.store.meta("live_turn", {}) or {}  # written by the live-turn hook (K13-T23)
    busy = any(now - (m.get("at") or 0) < LIVE_TURN_TTL for m in marks.values())
    out, open_ask = [], notifier.open_model_ask(k.store, now)
    for e in scheduled(k, now):
        p = e["payload"]
        if parked(p, open_ask) or answered(p, now, live) or now - (p.get("recheck_offered_at") or 0) < TIMEOUT:
            continue
        waited = p.get("recheck_busy") or 0
        # bounded apart from the model's two defers: a user who chats all day holds a notice twice at most
        if live and busy and p.get("priority") == "ordinary" and waited < MAX_DEFERS:
            defer(k, e, now + LIVE_DEFER, now, reason="active_user", record={"recheck_busy": waited + 1})
            continue
        out.append(item(k, e, prefs, now))
        if len(out) == n:
            break
    return out, {"standing_rules": standing_rules(k)} if out else {}


def stamp(k, offered, packet_id, now):
    for i in offered:
        patch(k.store, i["ref"], expect=("scheduled",), reason="recheck:offered", now=now,
              payload={"recheck_offered_at": now, "recheck_packet": packet_id})


# -- verdict -----------------------------------------------------------------------------------------
def defer_time(k, raw, now):
    try:
        at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("defer_until must be an ISO 8601 time, for example 2026-12-27T09:00 (profile time)") from None
    at = (at if at.tzinfo else at.replace(tzinfo=k.tz())).timestamp()
    if not now <= at <= now + 24 * H:
        raise ValueError("defer_until must be within the next 24 hours")
    return at


def plain(text):
    """As a reader or a client sees it: compatibility forms folded, invisible format characters gone."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return text.replace("\u3002", ".")


def links(text):
    return {m.group().rstrip(".,;:!?)]}'\"`*_") for m in LINKS.finditer(plain(text))}


def directives(text):
    return set(MEDIA.findall(text.replace("[[audio_as_voice]]", "").replace("[[as_document]]", "")))


def new_number(text, known):
    """A run of 7 or more digits, or an IBAN, that `known` does not contain."""
    def runs(s):
        return [SEPARATORS.sub("", n) for n in NUMBER.findall(s)]

    known = plain(known)
    when, had = set(WHEN.findall(known)), runs(known)
    text = WHEN.sub(lambda m: "x" if m[0] in when else m[0], plain(text))
    return any(sum(c.isdigit() for c in n) >= 7 and not any(n in old for old in had) for n in runs(text))


def revised(p, text):
    """The new text, when it is no longer than the old and adds nothing to open or attach."""
    text, old = redact(notifier.check_text(text)), notifier.text_of(p)
    if len(text) > len(old):
        raise ValueError(f"a revision may not be longer than the notice ({len(text)} > {len(old)} characters): shorten it")
    known = " ".join(str(s) for s in (old, p.get("upstream_id"), *(p.get("sources") or ())))
    if directives(text) - directives(old) or links(text) - links(known):
        raise ValueError("a revision may not add a link or attachment the notice did not have")
    if new_number(text, known):
        raise ValueError("a revision may not add a phone or account number the notice did not have")
    return text


def apply(k, i, r, now):
    """One verdict on a packet item; idempotent: the first settled verdict since the offer wins."""
    verdict, reason = r.get("verdict"), r.get("reason")
    if verdict not in VERDICTS or reason not in REASONS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)} and reason one of {', '.join(REASONS)}")
    until = defer_time(k, r.get("defer_until"), now) if verdict == "defer" else None
    if verdict == "revise" and not str(r.get("text") or "").strip():
        raise ValueError("revise needs text")
    current = mode(k)
    if current == "off":
        return {"result": "off"}
    with k.store.atomic():
        e = k.store.get(i["ref"])
        if not e or e["state"] != "scheduled":
            return {"result": "not_pending"}
        p = e["payload"]
        if p.get("verified_at") != i.get("verified_at") or edited_at(p) > i["offered_at"]:
            return {"result": "outdated"}
        if (p.get("recheck") or {}).get("at", 0) >= i["offered_at"]:
            return {"result": "existing"}
        text = revised(p, r["text"]) if verdict == "revise" else None
        done = {"verdict": verdict, "reason": reason, "packet_id": i.get("packet_id"), "at": now,
                "delta_hash": i.get("delta_hash")}
        if current == "shadow":
            patch(k.store, e["id"], reason="recheck:shadow", payload={"recheck": {**done, "shadow": True}}, now=now)
            log(k, e, {"send": "recheck_approved", "revise": "recheck_revised", "suppress": "recheck_suppressed",
                       "defer": "recheck_deferred"}[verdict], "held" if verdict == "defer" else
                "withdrawn" if verdict == "suppress" else "sent", now, stage="shadow")
            return {"result": "logged"}
        why = "recheck_deferred"
        # "already handled", or dropping something the user waits for, needs something that really happened
        awaited = p.get("assignment_id") or p.get("type") == "awaited" or p.get("kind") == "ask" or p.get("due_soon")
        if verdict == "suppress" and (reason == "already_handled" or awaited) and r.get("delta_ref") not in i["delta"]["delta_refs"]:
            verdict, until, why = "defer", now + TIMEOUT_DEFER, "recheck_uncited"
        if verdict == "suppress":
            moved = patch(k.store, e["id"], "withdrawn", expect=("scheduled",), reason=f"recheck:{reason}",
                          payload={"recheck": done}, now=now)
            log(k, moved, "recheck_suppressed", "withdrawn", now)
            return {"result": "suppressed"}
        if verdict == "defer":
            waits = p.get("recheck_defers") or 0
            bound = candidates.extended(e, until) or e["deadline"]
            if waits < MAX_DEFERS and sendable(k, p, until) + UNOFFERED < bound:  # as timeouts: room left to send it
                defer(k, e, until, now, reason=why,
                      record={"recheck": {**done, "verdict": "defer"}, "recheck_defers": waits + 1})
                return {"result": "deferred", "until": until}
            verdict, why = "send", "recheck_fallback"  # deferring again would lose it
        else:
            why = "recheck_revised" if verdict == "revise" else "recheck_approved"
        moved = patch(k.store, e["id"], expect=("scheduled",), reason=why, now=now,
                      payload={"recheck": {**done, "verdict": verdict}, **({"text": text} if text else {})})
        log(k, moved, why, "sent", now)
    return {"result": "revised" if text else "approved"}


def unchecked_rewrite(p):
    """An edition editor's text that no re-check has answered yet (kernel.editions)."""
    edit = p.get("edition_edit") or {}
    return "original" in edit and (p.get("recheck") or {}).get("at", 0) < edit["at"]


def unrewrite(k, now):
    """A rewrite still unchecked in the last minutes of its window goes out as first written."""
    done = 0
    for e in k.store.query("notice", state="scheduled"):
        p = e["payload"]
        if not unchecked_rewrite(p) or now < p["edition_edit"]["until"]:
            continue
        with k.store.atomic():
            moved = patch(k.store, e["id"], expect=("scheduled",), reason="recheck:unrewrite", now=now, payload={
                "text": p["edition_edit"]["original"], "edition_edit": None, "recheck_offered_at": None,
                "recheck": {"verdict": "send", "reason": "timeout_fallback", "at": now}})
            if moved:
                log(k, moved, "recheck_fallback", "sent", now)
                done += 1
    return done


def timeouts(k, now):
    """Tick step (`on` only): a check that did not answer in time defers the notice, or lets it through when the user
    is waiting for it, it was deferred MAX_DEFERS times or it would expire first. Both are logged."""
    if mode(k) != "on":
        return 0
    done, open_ask = unrewrite(k, now), notifier.open_model_ask(k.store, now)
    for e in scheduled(k, now):
        p = e["payload"]
        if unchecked_rewrite(p):  # no timeout may push it past its window: unrewrite() takes over
            continue
        if parked(p, open_ask) != bool(p.get("recheck_parked")):
            # an offer made before it was parked no longer counts; once free, the job's turn starts again
            change = {"recheck_parked": False, "recheck_freed_at": now} if p.get("recheck_parked") else {
                "recheck_parked": True, "recheck_offered_at": None}
            p = patch(k.store, e["id"], expect=("scheduled",), reason="recheck:parked", now=now, payload=change)
            if p is None:
                continue
            e, p = p, p["payload"]
        if p.get("recheck_parked"):
            continue
        offered = p.get("recheck_offered_at") or 0
        # an offer made before the evidence was re-verified, or already answered, no longer counts
        offered = offered if offered >= (p.get("verified_at") or 0) and (p.get("recheck") or {}).get("at", 0) < offered else 0
        if approved(p, now):
            continue
        ne, r = p.get("next_eligible") or 0, p.get("recheck") or {}
        if r.get("verdict") in ("send", "revise") and not r.get("shadow") and "lapsed_at" not in r:
            # the job's turn is counted from when the approval is first seen lapsed, not from when it lapsed
            r = {**r, "lapsed_at": now}
            patch(k.store, e["id"], expect=("scheduled",), reason="recheck:lapsed", now=now, payload={"recheck": r})
        if offered:
            due = offered + TIMEOUT
        else:
            # once let through and then held, it is not made to wait for a silent job again
            freed = p.get("recheck_freed_at") or 0
            held = r.get("reason") == "timeout_fallback" and ne > r.get("at", 0) >= freed
            due = ne if held else max(ne, r.get("lapsed_at", 0), freed) + UNOFFERED
            due = max(ne, min(due, e["deadline"] - UNOFFERED))  # while a deliver run can still send it
        if now < due:
            continue
        waits = p.get("recheck_defers") or 0
        # shortcut: "awaited" is what the notice says it is; a model could claim it to skip the wait, never a gate
        if (p.get("type") == "awaited" or p.get("kind") == "ask" or p.get("due_soon") or waits >= MAX_DEFERS
                or e["deadline"] <= sendable(k, p, now + TIMEOUT_DEFER) + UNOFFERED):
            with k.store.atomic():
                moved = patch(k.store, e["id"], expect=("scheduled",), reason="recheck:fallback", now=now,
                              payload={"recheck": {"verdict": "send", "reason": "timeout_fallback", "at": now}})
                if moved:
                    log(k, moved, "recheck_fallback", "sent", now)
        else:
            defer(k, e, now + TIMEOUT_DEFER, now, reason="recheck_timeout",
                  record={"recheck": {"verdict": "defer", "reason": "timeout", "at": now}, "recheck_defers": waits + 1})
        done += 1
    return done


def clip_item(i):
    """A packet item without notice, signal or conversation text: references, hashes and settings stay."""
    out = {n: v for n, v in i.items() if n not in ("text", "title", "recent_deliveries", "recent_feedback")}
    if "candidates" in out:
        out["candidates"] = [{"ref": c["ref"], "text_hash": c["text_hash"]} for c in out["candidates"]]
    if "delta" in out:
        out["delta"] = {n: v for n, v in out["delta"].items()
                        if n not in ("new_signals", "claims_changed", "transcript_tail", "sent_notices")}
    return out


def clipped(payload):
    """A recheck or edition packet's items as they are stored once answered or expired."""
    return [clip_item(i) for i in payload["items"]]


def forget_copies(k, refs, now):
    """Drop every copy of the forgotten notices `refs` from the edition and re-check packets that still hold one."""
    def without(i):
        if i.get("ref") in refs:
            return clip_item(i)
        out = dict(i)
        if "candidates" in out:
            out["candidates"] = [{"ref": c["ref"], "text_hash": c["text_hash"]} if c["ref"] in refs else c
                                 for c in out["candidates"]]
        for n in ("recent_deliveries", "recent_feedback"):  # titles without a ref: all of them go
            out.pop(n, None)
        if "sent_notices" in out.get("delta", {}):
            out["delta"] = {**out["delta"], "sent_notices": [x for x in out["delta"]["sent_notices"] if x["ref"] not in refs]}
        return out

    for state in ("issued", "submitted", "expired"):
        for e in k.store.query("packet", state=state, since=now - D):
            if e["payload"].get("job") == "checkin":  # a prepared notice's item keeps its text until the packet is answered
                items = [{n: i[n] for n in ("kind", "ref", "commitment", "due", "notice") if n in i} if i.get("notice") in refs else i
                         for i in e["payload"]["items"]]
                if items != e["payload"]["items"]:
                    patch(k.store, e["id"], reason="recheck:forget", payload={"items": items}, now=now)
            if e["payload"].get("job") in ("recheck", "edition"):
                items = [without(i) for i in e["payload"]["items"]]
                if items != e["payload"]["items"]:
                    patch(k.store, e["id"], reason="recheck:forget", payload={"items": items}, now=now)


BLANK = ("text", "message", "title", "claim", "rationale", "novelty_basis", "decision_needed", "urgent_reason")
TEXTLESS = {**dict.fromkeys(BLANK, ""), "sources": [], "options": None, "recommendation": None, "edition_edit": None, "card": None, "price_change": None, "offer_items": None, "taken": None, "nudge_ctx": None}


def forget_notices(k, notices, now):
    """Blank what these notices say, sent ones included, and every stored copy; ids, states and decisions stay.
    Caller holds the Store transaction."""
    if notices:
        forget_copies(k, {e["id"] for e in notices}, now)
    for e in notices:
        p = e["payload"]
        if p.get("forgotten"):
            continue
        if e["state"] in notifier.UNSENT:
            notifier.withdraw(k, e["id"], reason="forget", now=now, by_code=True)
        blank = {**TEXTLESS, "forgotten": True}
        if p.get("topic") not in notifier.TOPIC_CATEGORIES:  # a code topic is Muse's own enum, and names its category
            blank.update(topic="", topic_key="")
        if p.get("answer"):
            blank["answer"] = {"at": p["answer"].get("at")}  # still answered, without the words
        patch(k.store, e["id"], reason="forget", payload=blank, now=now)
