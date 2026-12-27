"""Ready packs (1.0.18): what code decides about the three prep paths that write a "pack" (an in-person meeting, a trip's evening before,
a bill's one light read). The model words the pack; code only bounds it.

- `room`/`count`: at most PACK_DAILY full packs a local day (an in-person meeting or a trip); past it the item is the lighter prep it was.
- `depth`/`rated`: two `not_useful` or `stop` on packs of one kind in 30 days make that kind a light prep (one read) for 30 days
  (`meta.pack_depth`; `reset_learning` clears it). Delivery never changes, only how much is read first.
- `related`: at most 5 redacted rows of what the user already has about the same thing (own messages, open commitments and loops, reply
  threads) that share a person-page name with the title or two words of it. It ranks; the model judges.
- `maps`: whether the user's TOOLS.md names a maps or traffic route. Without one a drive time is never offered, never guessed.
Nothing here stores an address, a code or an amount.
"""
import re

from ..host.sessions import redact
from . import claims, commitments, loops, people, replies, routes
from .common import D, local_day

PACK_DAILY, COUNTS, KINDS = 3, "pack_counts", ("meeting", "trip")
DEPTH, RATED, RATINGS, REST = "pack_depth", "pack_rated", 2, 30 * D
RELATED, RELATED_CHARS, MESSAGES = 5, 120, 3 * D
MAPS = re.compile(r"\b(maps?|traffic|directions|waze|commute|route planner)\b", re.I)
SKIP = {"with", "from", "meeting", "call", "visit", "appointment", "this", "that", "your", "about", "review", "weekly", "sync"}


def used(k, now):
    return (k.store.meta(COUNTS) or {}).get(local_day(now, k.tz()), 0)


def room(k, now):
    return used(k, now) < PACK_DAILY


def count(k, now):
    commitments.count(k, now, COUNTS)


def depth(k, kind, now):
    """`full` (up to 8 reads) or `light` (one read): the user's ratings step a kind down for REST."""
    return "light" if (k.store.meta(DEPTH) or {}).get(kind, 0) > now else "full"


def rated(k, payload, value, now):
    """A rating of a delivered pack (caller holds the Store transaction)."""
    kind = payload.get("pack")
    if kind not in KINDS or value == "useful":
        return
    log = [t for t in (k.store.meta(RATED) or {}).get(kind, []) if now - t < REST] + [now]
    k.store.set_meta(RATED, {**(k.store.meta(RATED) or {}), kind: log})
    if len(log) >= RATINGS:
        k.store.set_meta(DEPTH, {**(k.store.meta(DEPTH) or {}), kind: now + REST})


def unlearn(k, kind):
    """"Not quite" to the monthly note's "packs of this kind work best short": back to full depth, and the ratings that stepped it down are forgotten."""
    with k.store.atomic():
        for name in (DEPTH, RATED):
            k.store.set_meta(name, {x: v for x, v in (k.store.meta(name) or {}).items() if x != kind})


def maps(k):
    return bool(MAPS.search(routes.tools_text(k.home)))


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]{4,}", people.fold(text)) if w not in SKIP}


def related(k, title, now, safe=False):
    """[{kind, text}] of what the user already holds about `title` (see the module note); none while the people pages cannot be read.
    `safe` (a private sensitive appointment, 1.0.23): a row that is itself Sensitive is left out, so health words come from nowhere but the title."""
    try:
        names = {n for p in people.pages(k) if not p["private"] for n in p["names"] if people.mentions([n], title)}
    except OSError:
        return []
    mine = _words(title)
    # shortcut: user_turns is oldest first with the host default cap of 500, so past 500 messages in 3 days the newest are missed; narrow the window if that happens
    pool = [("message", t["text"]) for t in k.adapter.sessions.user_turns(now - MESSAGES) or ()]
    pool += [("reminder", e["payload"].get("what") or "") for e in k.store.query("commitment", state="open") if commitments.shared(e)]
    pool += [("loop", i["what"]) for i in loops.open_list(k)]
    pool += [("thread", e["payload"].get("title") or "") for e in replies.rows(k, now)]
    out = []
    for kind, text in reversed(pool):  # newest messages first
        if (people.mentions(names, text) if names else False) or len(mine & _words(text)) >= 2:
            if commitments._cleared(k, {"what": text}) and not (safe and claims.sensitive(text)):
                row = {"kind": kind, "text": " ".join(redact(text).split())[:RELATED_CHARS]}
                if row["text"] and row not in out:
                    out.append(row)
    return out[:RELATED]
