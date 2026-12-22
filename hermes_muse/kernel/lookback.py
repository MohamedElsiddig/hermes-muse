"""Conversation-quiet look-back (pref `lookback`, default off): DEBOUNCE after a private conversation goes quiet,
patrol may review its last turn and raise something concrete the user has not handled.

A slot is one quiet episode (session, last message): armed -> ready -> done/silent. It holds ids and times only; the
turn is read when a patrol packet is built, redacted and bounded, and is clipped from the packet once answered,
expired or forgotten. A new message supersedes the episode and withdraws what was not sent yet. The text is private
user text and untrusted data.
"""
import logging

from ..content_io import DomainError, Files, revision
from ..host.sessions import redact
from . import artifacts, candidates, commitments, goals, notifier, people, recheck, suggestions
from .common import D, H, clip, local_day, one, patch, preferences
from .store import keys

log = logging.getLogger(__name__)

DEBOUNCE = 30 * 60
ARMED_GRACE = 20 * 60   # two muse-deliver periods, so a late tick still sees the slot before it expires
READY_TTL = H
BUSY = 10 * 60          # the user wrote elsewhere this recently
DEFER = 30 * 60
PER_PACKET = 2
EXCERPT = 2000
QUOTE = 80              # a run of the conversation this long in a notice is a quote of it
OPEN_LOOPS, PRIOR_OFFERS = 10, 5
PRIORITIES = ("ordinary", "time_sensitive")
TYPES = ("prepared", "followup", "connection")


def enabled(k):
    try:
        return preferences(k.home)["lookback"]
    except ValueError:  # invalid preferences hold every notice anyway
        return False


def signal_of(session_id, message_id):
    return keys.signal_key(session_id, f"{session_id}:{message_id}")


def forgotten(store, session_id, message_id):
    key = signal_of(session_id, message_id)
    return bool(one(store, "tombstone", key) or one(store, "tombstone", "signal:" + key))


def mine(store, session_id, states=("armed", "ready")):
    return [e for e in store.query("lookback", state=states) if e["payload"].get("session_id") == session_id]


def notices(store, session_id):
    return [e for e in store.query("notice", state=notifier.UNSENT) if e["payload"].get("lookback_session") == session_id]


def clipped(items):
    """Packet items without the conversation text."""
    return [{n: v for n, v in i.items() if n != "excerpt"} if i.get("kind") == "lookback" else i for i in items]


def scrub(store, now, state, keep=lambda item: False):
    """Clip the conversation text from patrol packets in `state`, except items `keep` accepts."""
    for e in store.query("packet", state=state, since=now - D):
        items = [i if keep(i) else clipped([i])[0] for i in e["payload"]["items"]]
        if e["payload"].get("job") == "patrol" and items != e["payload"]["items"]:
            patch(store, e["id"], reason="lookback:scrub", payload={"items": items}, now=now)


def tick(k, now):
    """Tick step: one slot per quiet episode, armed until DEBOUNCE passed, then ready for patrol."""
    scrub(k.store, now, "expired")
    try:
        on = preferences(k.home)["lookback"]
    except ValueError:  # unreadable preferences end nothing
        return 0
    if not on:
        return stop(k, now)
    rows = k.adapter.sessions.conversation_activity(now - D)
    if rows is None:  # unreadable is not quiet: nothing advances
        return 0
    done = 0
    for a in rows:
        session, last = a["session_id"], a["last_at"]
        key = keys.lookback_key(session, a["last_message_id"])
        with k.store.atomic():
            for e in mine(k.store, session):
                if e["natural_key"] != key:
                    patch(k.store, e["id"], "superseded", expect=("armed", "ready"), reason="new_message", now=now)
            for e in notices(k.store, session):
                if (a["last_user_at"] or 0) > e["payload"]["generated_at"]:  # the user came back to it
                    notifier.withdraw(k, e["id"], reason="new_message", now=now, by_code=True)
            if (a["last_user_message_id"] and last + DEBOUNCE + ARMED_GRACE > now
                    and not forgotten(k.store, session, a["last_user_message_id"])):
                made = k.store.create("lookback", key, {
                    "session_id": session, "last_message_id": a["last_message_id"], "last_at": last,
                    "last_user_message_id": a["last_user_message_id"], "last_user_at": a["last_user_at"]},
                    deadline=last + DEBOUNCE + ARMED_GRACE, now=now)
                done += not made["existing"]
    for e in k.store.query("lookback", state="armed"):
        if e["payload"]["last_at"] + DEBOUNCE <= now:
            done += bool(patch(k.store, e["id"], "ready", expect=("armed",), reason="quiet", deadline=now + READY_TTL, now=now))
    return done


def stop(k, now):
    """The pref is off: end the open episodes and withdraw what they have not sent."""
    with k.store.atomic():
        ended = [patch(k.store, e["id"], "superseded", expect=("armed", "ready"), reason="pref_off", now=now)
                 for e in k.store.query("lookback", state=("armed", "ready"))]
        unsent = [notifier.withdraw(k, e["id"], reason="pref_off", now=now, by_code=True)
                  for e in k.store.query("notice", state=notifier.UNSENT) if e["payload"].get("lookback_session")]
    return len(ended) + len(unsent)


def open_loops(k):
    rows = [(g["id"], "goal", g["title"]) for g in goals.open_list(k)]
    rows += [(c["id"], "commitment", c.get("what")) for c in commitments.open_list(k)]
    rows += [(e["id"], "suggestion", e["payload"].get("title")) for e in suggestions.live_pending(k)]
    return [{"ref": ref, "kind": kind, "title": clip(redact(str(title or "")), 200)} for ref, kind, title in rows][:OPEN_LOOPS]


def prior_offers(k, now):
    rows = sorted((e for e in k.store.query("notice", since=now - 7 * D) if e["payload"].get("lookback_session")),
                  key=lambda e: -e["state_since"])
    return [{"title": e["payload"].get("title"), "state": e["state"], "at": e["state_since"]} for e in rows[:PRIOR_OFFERS]]


def turn(k, p, *, hide=True):
    """The episode's last turn, redacted and bounded; '' when it cannot be read. `hide`: a turn naming a Sensitive page's
    person is withheld whole, as it counts for nobody in the ranking; without the pages nobody knows the names."""
    try:
        page = k.adapter.sessions.read(f"{p['session_id']}:{p['last_user_message_id']}", 0, EXCERPT, turn=True)
        text = (page.get("text") or "")[:EXCERPT] if page.get("available") else ""
        return "" if hide and text and people.mentions(people.hidden(people.pages(k)), text) else text
    except Exception as exc:  # the patrol still runs; the slot waits out its hour
        log.warning("Muse look-back could not read a conversation: %s", type(exc).__name__)
        return ""


def items(k, now):
    """(patrol items, context) of up to PER_PACKET ready slots, oldest first; nothing while the pref is off."""
    if not enabled(k):
        return [], {}
    out = []
    for e in sorted(k.store.query("lookback", state="ready"), key=lambda e: (e["payload"]["last_at"], e["id"])):
        p = e["payload"]
        if (p.get("deferred_until") or 0) > now or forgotten(k.store, p["session_id"], p["last_user_message_id"]):
            continue
        if text := turn(k, p):
            out.append({"kind": "lookback", "ref": e["id"], "excerpt": text, "at": p["last_at"]})
        if len(out) == PER_PACKET:
            break
    return out, {"open_loops": open_loops(k), "prior_offers": prior_offers(k, now)} if out else {}


def quotes(text, excerpt):
    said, new = candidates.norm(excerpt), candidates.norm(text)
    return any(said[i:i + QUOTE] in new for i in range(len(said) - QUOTE + 1))


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from strings(v)


def submit(k, i, r, origin, now):
    """One verdict on a look-back item; code decides whether the episode may still say anything."""
    verdict = r.get("verdict")
    if verdict not in ("send", "skip"):
        raise ValueError("a lookback item takes verdict send or skip")
    contract = candidates.contract(r)
    slot = k.store.get(i["ref"])
    said = turn(k, slot["payload"], hide=False) if slot and slot["state"] == "ready" else ""
    if any(quotes(s, said) for s in strings(r)):
        raise ValueError("do not quote the conversation; say what you found in your own words")
    if verdict == "send":
        priority = r.get("priority") or "ordinary"
        if priority not in PRIORITIES:
            raise ValueError(f"a lookback priority must be one of {', '.join(PRIORITIES)}")
        if contract.get("type") not in TYPES:
            raise ValueError(f"a lookback send needs type, one of {', '.join(TYPES)}")
        text = notifier.check_text(r.get("text"))
        topic = str(r.get("topic") or "").strip()[:100]
        if topic in notifier.CODE_TOPICS:
            raise ValueError(f"topic {topic!r} is reserved for Muse's own questions and follow-ups")
        if r.get("options") is not None or r.get("recommendation") is not None or r.get("about"):
            raise ValueError("about, options and recommendation do not apply to a lookback item")
    rows = k.adapter.sessions.conversation_activity(now - D) if verdict == "send" else []
    if rows is None or verdict == "send" and slot and slot["state"] == "ready" and not said:
        raise ValueError("the conversation could not be checked; leave this item unanswered")
    with k.store.atomic():
        e = k.store.get(i["ref"])
        if not e or e["state"] != "ready":
            return {"result": "not_pending"}
        p, tz = e["payload"], k.tz()
        session = p["session_id"]
        if any(a["session_id"] == session and a["last_message_id"] != p["last_message_id"] for a in rows):
            patch(k.store, e["id"], "superseded", expect=("ready",), reason="new_message", now=now)
            return {"result": "not_pending"}
        if verdict == "skip":
            patch(k.store, e["id"], "silent", expect=("ready",), reason="skip", now=now)
            return {"result": "skipped"}
        today = [n for n in k.store.query("notice", state=notifier.LIVE | set(notifier.SPENT), since=now - 2 * D)
                 if n["payload"].get("lookback_session") == session
                 and local_day(n["payload"].get("generated_at") or n["state_since"], tz) == local_day(now, tz)]
        if today:
            candidates.record_decision(k.store, today[0], stage="gate", reason="lookback_daily_cap", verdict="duplicate", now=now, tz=tz)
            patch(k.store, e["id"], "silent", expect=("ready",), reason="lookback_daily_cap", now=now)
            return {"result": "daily_cap"}
        busy = any((s["payload"].get("created") or 0) > now - BUSY and s["payload"].get("session_id") != session
                   for s in k.store.query("signal", since=now - BUSY))
        if busy and not p.get("deferred_until"):
            patch(k.store, e["id"], reason="user_elsewhere", payload={"deferred_until": now + DEFER},
                  deadline=max(e["deadline"], now + DEFER + READY_TTL / 2), now=now)
            return {"result": "deferred"}
        contract["evidence_refs"] = [{"source": "conversation", "ref": e["id"], "fetched_at": p["last_at"], "excerpt_hash": None}]
        notice = dict(text=text, priority=priority, title=topic or "Follow-up", topic=topic, evidence=[e["id"]],
                      contract=contract, origin=origin, notice_key=e["natural_key"], now=now,
                      extra={"lookback_session": session, "private": True,
                             "lookback_signal": signal_of(session, p["last_user_message_id"])})
        if r.get("prepared") is None:
            made = notifier.draft(k, **notice)
        else:
            contract.setdefault("decision_needed", artifacts.clean(r["prepared"])["decision_needed"])
            made = artifacts.draft(k, e["natural_key"], r["prepared"], **notice)
        patch(k.store, e["id"], "done", expect=("ready",), reason="send", now=now)
    return {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}


def forget(k, signal_key, session_id, now):
    """Forgetting a signal ends its conversation's open episodes, clips their text from packets and scrubs the
    notices that came out of that turn. Caller holds the Store transaction."""
    refs = {e["id"] for e in mine(k.store, session_id, states=None)}
    for e in mine(k.store, session_id):
        patch(k.store, e["id"], "superseded", expect=("armed", "ready"), reason="forget", now=now)
    for state in ("issued", "submitted", "expired"):
        scrub(k.store, now, state, keep=lambda i: i.get("ref") not in refs)
    notices = k.store.query("notice")
    if gone := {e["id"] for e in notices if e["payload"].get("lookback_signal") == signal_key}:
        recheck.forget_copies(k, gone, now)
    for e in notices:
        if e["payload"].get("lookback_signal") != signal_key or e["payload"].get("forgotten"):
            continue
        if e["state"] in notifier.UNSENT:
            notifier.withdraw(k, e["id"], reason="forget", now=now, by_code=True)
        patch(k.store, e["id"], reason="forget", now=now, payload={
            "text": "", "title": "", "topic": "", "topic_key": "", "claim": "", "rationale": "", "novelty_basis": "",
            "decision_needed": "", "edition_edit": None, "forgotten": True})


def forget_files(k, signal_key, now):
    """Delete the prepared files of a forgotten signal's look-back notices, delivered ones too. Raises while one cannot
    be removed, so a forget never reports success with the file still there; forgetting again retries."""
    files, stuck = Files(k.home), False
    with artifacts.lock(k):
        for e in k.store.query("notice"):
            meta = e["payload"].get("artifact")
            if e["payload"].get("lookback_signal") != signal_key or not meta:
                continue
            try:
                raw = artifacts.read(k.home, meta["path"])
                if raw is not None:
                    files.unlink(meta["path"], revision(raw))
            except (OSError, DomainError):
                log.warning("prepared file of %s could not be removed", e["id"], exc_info=True)
                stuck = True
                continue
            patch(k.store, e["id"], reason="forget", now=now, payload={"artifact": None, "attachment": None})
    if stuck:
        raise DomainError("host_unavailable", "forgotten, but a prepared file could not be removed; fix the file and forget again")
