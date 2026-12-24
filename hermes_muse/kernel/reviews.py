"""Decision review (F8): once a day at most, one note asking whether a decision the user wrote in DECISIONS.md still holds. `tick` is the
tick step; `items`, `act` and `undo` are the Follow-ups provider (kernel.followups.SOURCES). Switch `decision_review`, default off: with
it off nothing here runs or is stored. Code only reads the file and never edits it; changing it stays the user's turn.

An entry is a list item, or a `##` heading block with no list items under it. It is due on its `Review: YYYY-MM-DD` line, or, with no
such line, 30 days after its first date when that date is on or after the day the switch was first seen on (`meta.reviews.since`),
so old entries are never asked about all at once. The entry's hash is its normalised text: editing it makes it a new entry.
State is `meta.reviews = {since, day, rows: {<hash>: {done_at, snooze_until, stopped, nudged_at, undo}}}`.
shortcut: dates are read as ISO `YYYY-MM-DD` only, and an entry in prose with no date and no `Review:` line is never asked."""
import hashlib
import logging
import re
from datetime import date, datetime, timedelta

from ..content_io import Files
from ..host.sessions import redact
from . import claims, notifier, people, touch
from .common import clip, local_day
from .store import keys

log = logging.getLogger(__name__)

META, SUB, SNOOZE_DAYS, DEFAULT_DAYS = "reviews", "rows", 30, 30
DATE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")
REVIEW = re.compile(people.LINE.format("review"), re.I)
ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
HEAD = re.compile(r"^#{2,6}\s")


def _date(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def entries(text):
    """The entries of DECISIONS.md: {h, text, date, review, show}."""
    sections, head, body = [], None, []
    for line in text.splitlines():
        if HEAD.match(line) or line.startswith("# "):
            sections.append((head, body))
            head, body = (line if HEAD.match(line) else None), []
        else:
            body.append(line)
    sections.append((head, body))
    blocks = []
    for head, body in sections:
        items = []
        for line in body:
            if ITEM.match(line):
                items.append([line])
            elif items:
                items[-1].append(line)
        blocks += items or ([[head, *body]] if head else [])
    out = []
    for lines in blocks:
        raw = "\n".join(lines).strip()
        norm = " ".join(raw.split()).casefold()
        kept = [line for line in lines if not REVIEW.match(line)]
        review = next((d for line in lines if (m := REVIEW.match(line)) and (found := DATE.search(m[1])) and (d := _date(found[1]))), None)
        first = DATE.search("\n".join(kept))
        shown = ITEM.sub("", " ".join("\n".join(kept).split()).lstrip("# ").strip())
        out.append({"h": hashlib.sha256(norm.encode()).hexdigest()[:24], "text": raw, "date": first and _date(first[1]), "review": review, "show": shown})
    return out


def due(entry, since):
    """The day this entry is to be reviewed, or None."""
    if entry["review"]:
        return entry["review"]
    if entry["date"] and since and entry["date"] >= since:
        return entry["date"] + timedelta(days=DEFAULT_DAYS)


def due_list(k, today, since):
    """Entries due on or before `today` that a Sensitive page or word does not cover, oldest due first. Raises when the pages cannot be listed."""
    try:
        text = Files(k.home).read("DECISIONS.md").decode("utf-8-sig", "replace")
    except FileNotFoundError:
        return []
    secret = people.hidden(people.pages(k))
    found = [(d, e) for e in entries(text) if (d := due(e, since)) and d <= today
             and not claims.sensitive(e["text"]) and not people.search(secret, people.fold(e["text"]))]
    return [e for d, e in sorted(found, key=lambda x: x[0])]


def _since(k, now):
    """The day the switch was first seen on, written once."""
    with k.store.atomic():
        data = k.store.meta(META, {})
        if "since" not in data:
            data["since"] = local_day(now, k.tz())
            k.store.set_meta(META, data)
        return _date(data["since"])


def _text(e):
    said = f'"{clip(redact(e["show"]), 160)}"'
    return (f"On {e['date'].isoformat()} you decided: {said}. Still right?" if e["date"] else f"You decided: {said}. Still right?")


def tick(k, now):
    if not touch.on(k, "decision_review"):
        return 0
    day = local_day(now, k.tz())
    since = _since(k, now)
    if k.store.meta(META, {}).get("day") == day:
        return 0
    try:
        found = due_list(k, _date(day), since)
    except (OSError, ValueError) as exc:
        log.warning("Muse cannot review decisions while the people pages cannot be read: %s", exc)
        return 0
    saved = k.store.meta(META, {}).get(SUB, {})
    live = {ev for n in k.store.query("notice", state=("drafted", "scheduled", "sending")) for ev in n["payload"].get("evidence") or ()}
    pick = next((e for e in found if not (row := saved.get(e["h"]) or {}).get("done_at") and not touch.resting(row, now)
                 and f"decision:{e['h']}" not in live), None)
    if pick:
        notifier.draft(k, text=_text(pick), priority="ordinary", title="Decision review", notice_key=keys.decision_notice_key(pick["h"], day),
                       topic=notifier.LOOP_TOPIC, kind="tell", evidence=[f"decision:{pick['h']}"], now=now)
        touch.edit(k, META, SUB, pick["h"], lambda row: row.update(nudged_at=now))
    with k.store.atomic():
        data = k.store.meta(META, {})
        k.store.set_meta(META, {**data, "day": day})
    return int(bool(pick))


def _listed(k, now):
    if not touch.on(k, "decision_review"):
        return []
    saved = touch.rows_of(k, META, SUB)
    try:
        found = due_list(k, _date(local_day(now, k.tz())), _since(k, now))
    except (OSError, ValueError) as exc:
        log.warning("Muse lists no decisions to review: %s", exc)
        return []
    return [e for e in found if not (row := saved.get(e["h"]) or {}).get("done_at") and not row.get("stopped") and (row.get("snooze_until") or 0) <= now]


def _at(k, e, since):
    d = due(e, since)
    return datetime(d.year, d.month, d.day, tzinfo=k.tz()).timestamp()


def items(k, now):
    since = _since(k, now) if touch.on(k, "decision_review") else None
    return [{"ref": f"decision:{e['h']}", "kind": "decision", "title": f"Decision: {clip(redact(e['show']), 80)}", "when": _at(k, e, since),
             "state": "due", "verbs": ["done", "snooze", "drop"]} for e in _listed(k, now)]


def act(k, entity_id, verb, now):
    if entity_id not in {e["h"] for e in _listed(k, now)}:
        raise ValueError("there is no such decision to review")
    return touch.apply(k, META, SUB, entity_id, verb, now, SNOOZE_DAYS)


def undo(k, entity_id, now):
    if not touch.on(k, "decision_review"):
        raise ValueError("there is no such decision to review")
    return touch.revert(k, META, SUB, entity_id, now)


def forget(k, now):
    """DECISIONS.md was forgotten: its review state goes and every note drafted from it is blanked."""
    from . import records
    with k.store.atomic():
        k.store.set_meta(META, {key: v for key, v in k.store.meta(META, {}).items() if key != SUB})
        for h in {ev[9:] for n in k.store.query("notice") for ev in n["payload"].get("evidence") or () if ev.startswith("decision:")}:
            records._forget_drawn(k, f"decision:{h}", now)
