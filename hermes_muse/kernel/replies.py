"""Reply debt (F3): mail threads where a reply has been owed for DEBT days, by the user or to the user.

The patrol reports each thread it read (`reply`: who wrote last); this module keeps one row per thread and lists the old
ones as two daily-brief lines and a weekly-digest input. It never drafts a notice: a thread worth a message is the
patrol's own `send` (a draft card comes from kernel.deck). Addresses stay in the packet item and are never stored here.
`open` is due at last seen + SEEN_TTL (a thread the patrol stops seeing expires), `closed` at closed + KEEP.
"""
from . import claims, people
from .common import D, one, patch, preferences
from .store import keys

DEBT, SEEN_TTL, KEEP = 3 * D, 7 * D, 30 * D  # D28: the 3-day threshold is a constant, not a preference
TITLES = 3
HEADINGS = (("you", "Replies you owe"), ("other", "Waiting for replies"))


def observed(k, item, now):
    """Open, refresh, reopen or close the row of one observed thread. A forgotten thread is never rebuilt."""
    if not (r := item.get("reply")):
        return None
    key = keys.reply_key(item["source_id"], r["thread"])
    with k.store.atomic():
        if one(k.store, "tombstone", key):
            return None
        found = next(iter(k.store.query("reply_debt", natural_key=key, state=("open", "closed"), limit=1)), None)
        if r["owed_by"] == "none":
            return found and found["state"] == "open" and patch(
                k.store, found["id"], "closed", reason="reply:answered", deadline=now + KEEP, now=now, payload={"seen_at": now, "title": "", "name": ""})  # a closed thread keeps no words
        payload = {"source_id": item["source_id"], "title": item["title"], "name": r["name"], "owed_by": r["owed_by"],
                   "since": r["last_at"], "seen_at": now}
        if found is None:
            return k.store.create("reply_debt", key, payload, deadline=now + SEEN_TTL, now=now, reason="reply:seen")
        return patch(k.store, found["id"], "open", reason="reply:seen", deadline=now + SEEN_TTL, payload=payload, now=now)


def rows(k, now):
    """The listed threads, oldest first: open, owed for DEBT days, no hidden person or sensitive word in them, and (when the
    other side owes) not already held as a waiting_on loop. Nothing while `reply_debt` is off or the people pages cannot be read."""
    try:
        if not preferences(k.home).get("reply_debt"):
            return []
    except ValueError:  # invalid preferences: the brief and weekly keep their old shape, the Health `preferences` item says why
        return []
    ok = claims.offerable(k)
    held = {people.fold(e["payload"].get("counterparty")) for e in k.store.query("open_loop", state="open")
            if e["payload"].get("kind") == "waiting_on" and e["payload"].get("counterparty")}
    out = []
    for e in k.store.query("reply_debt", state="open"):
        p = e["payload"]
        words = f'{p.get("title", "")} {p.get("name", "")}'.strip()
        if (not words or p.get("forgotten") or p["since"] > now - DEBT or claims.sensitive(words)
                or ok({"payload": {"subject": words, "private": None}}) is not True
                or p["owed_by"] == "other" and p.get("name") and people.fold(p["name"]) in held):
            continue
        out.append(e)
    return sorted(out, key=lambda e: (e["payload"]["since"], e["id"]))


def _line(e, now):
    p = e["payload"]
    who = f'{p["name"]}, ' if p.get("name") else ""
    return f'"{" ".join(p["title"].split())[:100]}" ({who}{int((now - p["since"]) // D)} days)'


def section(k, now):
    """[(heading, items)] for the daily brief: at most TITLES threads per side, then "+N more"."""
    listed = rows(k, now)
    out = []
    for side, heading in HEADINGS:
        mine = [e for e in listed if e["payload"]["owed_by"] == ("user" if side == "you" else "other")]
        if mine:
            out.append((heading, [*(_line(e, now) for e in mine[:TITLES]), *([f"+{len(mine) - TITLES} more"] if len(mine) > TITLES else [])]))
    return out


def week(k, now):
    """Inputs of the weekly digest, or None when there is nothing to say."""
    listed = rows(k, now)
    if not listed:
        return None
    return {"owed_by_you": sum(e["payload"]["owed_by"] == "user" for e in listed),
            "waiting": sum(e["payload"]["owed_by"] == "other" for e in listed),
            "oldest_days": int((now - listed[0]["payload"]["since"]) // D),
            "titles": [" ".join(e["payload"]["title"].split())[:100] for e in listed[:TITLES]]}
