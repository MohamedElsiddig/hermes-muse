"""The in-turn companion (K13-T27, decision D19), for the user's own ordinary turns only (hooks decides who that is).

Before a turn: up to TOP open items the message touches, and, when the user plainly dismisses or praises the one
heads-up this conversation just showed, that rating. After a turn: Muse's own plain promises, kept PROMISE_TTL in
meta `bot_promises` as short redacted sentences (no new entity) and offered back the same way; any forget empties them.
The user's promises and asks are intake's job (commitments), so they are not captured twice.
shortcut: relevance is shared words and the patterns are English; match on meaning if items are missed.
"""
import re

from ..host.sessions import redact
from . import claims, commitments, goals, notifier, people, recheck
from .common import D, H, clip, preferences

TOP, BUDGET = 3, 1500  # BUDGET: all of Muse's in-turn context stays within this many characters
PROMISES, PROMISE_TTL, PROMISE_MAX, PER_TURN, META = 20, 3 * D, 200, 2, "bot_promises"
RAISED_FOR, RAISED_TURNS = 48 * H, 5
STOP = frozenset("about after again also been before being call check could does draft done email from have help into just "
                 "know like make meeting more need news next only other over plan please report send some than that them "
                 "then there these they thing this today tomorrow update very want week were what when where which will "
                 "with would your yours".split())
NUDGE = ("If one obvious read-only check or draft would move one of these on, offer it in one line; otherwise do not "
         "mention them. Never send or change anything for them unasked.")
PROMISE = re.compile(r"\bI(?:'ll| will|'m going to| am going to) (?:check|follow up|get back|look into|draft|prepare|"
                     r"keep an eye|watch|find out|confirm|update you)\b", re.I)
HEDGED = re.compile(r"\b(?:if|would|can|could|unless|should|might|may|once you|when you)\b|\?", re.I)
REPLIES = {  # the whole message, and nothing else
    "not_useful": r"(?:that(?:'s| is| was)? |this is )?(?:not (?:this(?: one)?|useful|helpful|relevant|interested)|isn't useful)",
    "stop": r"(?:please )?(?:stop (?:telling|reminding) me about (?:this|that)|don't tell me about (?:this|that) again|no more of these)",
    "useful": r"(?:that(?:'s| was| is)? |this is )?(?:very |really )?(?:useful|helpful)",
}
REPLIES = {value: re.compile(rf"(?:{said})(?:[,.! ]+(?:thanks|thank you))?[.! ]*", re.I) for value, said in REPLIES.items()}


def _words(text):
    return {w for w in re.findall(r"\w{4,}", people.fold(text))} - STOP


def _kept(store, now):
    return [p for p in store.meta(META) or [] if now - p["at"] < PROMISE_TTL]


def _plain(text, offerable):
    """May this sentence or title be shown or kept: nothing sensitive, nobody on a Sensitive page."""
    return not claims.sensitive(text) and offerable({"payload": {"subject": text}})


def relevant(k, message, now, taken):
    """Up to TOP open goals, commitments and promises that share words with `message` and are not already in `taken`."""
    said = _words(message)
    if not said:
        return []
    # pending suggestions are left out: their own line is in every turn
    rows = [{"ref": g["id"], "kind": "goal", "title": redact(str(g["title"] or ""))} for g in goals.open_list(k)]
    rows += [{"ref": c["id"], "kind": "commitment", "title": redact(c["what"])} for c in commitments.open_list(k)]
    rows += [{"ref": "", "kind": "you said you would", "title": p["text"]} for p in _kept(k.store, now)]
    scored = sorted(((len(said & _words(r["title"])), n, r) for n, r in enumerate(rows)), key=lambda x: (-x[0], x[1]))
    if not scored or not scored[0][0]:
        return []  # the common turn: no file is read
    prefs = preferences(k.home)
    if not prefs["proactive"]:
        return []
    offerable, blocked = claims.offerable(k), [people.fold(t) for t in prefs["blocked_topics"]]
    out = []
    for score, _, r in scored:
        title = r["title"]
        if not score or len(out) == TOP:
            break
        if title in taken or (r["ref"] and r["ref"] in taken) or any(t in people.fold(title) for t in blocked if t):
            continue
        if _plain(title, offerable):
            out.append(r)
    return out


def raised(k, history, now):
    """The delivered model notices whose text this conversation showed in its last few messages."""
    shown = " ".join(m["content"] for m in (history or [])[-RAISED_TURNS:]
                     if isinstance(m, dict) and isinstance(m.get("content"), str))
    if not shown:
        return []
    offerable = claims.offerable(k)
    return [e for e in k.store.query("notice", state="sent")
            if (e["payload"].get("sent_at") or e["state_since"]) >= now - RAISED_FOR
            and e["payload"].get("text") and e["payload"]["text"][:80] in shown
            and notifier.category(e["payload"]) not in notifier.CODE_CATEGORIES
            and _plain(str(e["payload"].get("title") or ""), offerable)]


def reply_line(k, message, history, now):
    """"not this" and friends: recorded by code only when exactly one heads-up is in view and it is still unrated."""
    message = " ".join(str(message).replace("’", "'").split())
    value = next((v for v, said in REPLIES.items() if said.fullmatch(message)), None)
    found = value and [e for e in raised(k, history, now) if not e["payload"].get("feedback")]
    if not found:
        return None
    names = "; ".join(f'"{clip(" ".join(str(e["payload"].get("title") or "").split()), 80)}" ({e["id"]})' for e in found[:TOP])
    if len(found) > 1:
        return (f"[Muse companion] The user's reply may rate one of these heads-ups: {names}. If it is clear which, record "
                f"it with muse_manage feedback kind=notice value={value}; if not, ask.")
    from . import records  # records empties the promise queue on forget
    with k.store.atomic(wait=recheck.HOOK_WAIT):
        records.feedback(k, found[0], value, now=now)
    return f"[Muse companion] Recorded the user's reply as {value} for the heads-up {names}; do not record it again."


def lines(k, message, history, now, taken):
    """The companion's lines for one turn, within what `taken` (the other lines) leaves of BUDGET."""
    if not isinstance(message, str) or not message.strip():
        return []
    taken = "\n".join(taken)
    out = [line for line in (reply_line(k, message, history, now),) if line]
    rows = relevant(k, message, now, taken)
    while rows:
        block = "[Muse companion] Open items this message touches: " + "; ".join(
            f'{r["kind"]} "{r["title"]}"' + (f' ({r["ref"]})' if r["ref"] else "") for r in rows) + f". {NUDGE}"
        if len(taken) + len("\n".join([*out, block])) < BUDGET:
            return [*out, block]
        rows = rows[:-1]
    return out


def promises(text):
    """The sentences in which Muse plainly says it will do something; quotes and code are not its own words."""
    text = re.sub(r"```.*?(?:```|\Z)", " ", str(text or "").replace("’", "'"), flags=re.S)
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(">"))
    found = (" ".join(s.split()) for s in re.split(r"(?<=[.!?])\s+|\n", text))
    return [s for s in found if len(s) <= PROMISE_MAX and PROMISE.search(s) and not HEDGED.search(s)]


def capture(k, response, message, now):
    said = promises(response)
    if not said or claims.sensitive(str(message or "")):
        return
    offerable = claims.offerable(k)
    said = [s for s in (redact(s) for s in said) if _plain(s, offerable)][:PER_TURN]
    if not said:
        return
    with k.store.atomic(wait=recheck.HOOK_WAIT):
        kept = [p for p in _kept(k.store, now) if people.fold(p["text"]) not in {people.fold(s) for s in said}]
        k.store.set_meta(META, [*kept, *({"at": now, "text": s} for s in said)][-PROMISES:])


def expire(k, now):
    """Tick step: promises past PROMISE_TTL leave the Store."""
    with k.store.atomic():
        rows = k.store.meta(META) or []
        kept = _kept(k.store, now)
        if len(kept) != len(rows):
            k.store.set_meta(META, kept)
        return len(rows) - len(kept)


def forget(store):
    """Any forget empties the queue: a sentence cannot be traced to what was forgotten, and it lives three days."""
    if store.meta(META):
        store.set_meta(META, [])
