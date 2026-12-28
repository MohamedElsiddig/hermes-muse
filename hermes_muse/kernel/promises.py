"""The assistant's own timed promises (1.0.41): a captured "I'll check ... tomorrow" that names a simple time comes back, at that time, as a code
notice "Earlier I said I'd <it>. Want me to do it now?" with two taps (Do it now, Drop). The promises stay rows of meta `bot_promises` (no entity):
`{at, text, id, due?, state?}`, where `state` is asked (the notice was drafted), kept (the user said do it now, or a later turn already covered it)
or dropped. Muse never does the promised thing itself: a tap tells the assistant to do it now, read-only or as a draft.
shortcut: the time words are English and simple (later today, tonight, tomorrow [part of day], on <weekday>, in N hours/days); no time, no reminder.
"""
import logging
import re
from datetime import datetime, timedelta

from . import claims, notifier, recheck
from .common import D, H, preferences
from .store import keys

log = logging.getLogger(__name__)
META, TTL, GRACE, HORIZON = "bot_promises", 3 * D, 12 * H, 7 * D  # GRACE: a promise past its time by more than this is never raised (no catching up)
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
PARTS = {"morning": 9, "afternoon": 14, "evening": 18, "night": 20}
WHEN = re.compile(r"\b(?:(later today)|this (afternoon|evening)|(tonight)|tomorrow(?!')(?: (morning|afternoon|evening|night))?|on (" + "|".join(DAYS) + r")(?!')"
                  r"|in (\d{1,2}|an?|one) (hour|day)s?)(?: at (\d{1,2})(?::(\d{2}))?\s?(am|pm)?(?!\d))?\b", re.I)
START = re.compile(r"\bI(?:'ll| will|'m going to| am going to) ", re.I)
PAST = re.compile(r"\w+ed|sent|made|set|held|got|had|bought|paid|met|given|done|written|taken|built|sold|won|lost", re.I)  # "the call booked on Friday": a time of the object
VALUES = {"useful": "kept", "stop": "dropped", "not_useful": "dropped"}
DO_NOW = ("the promise is marked kept. Now do what you told the user you would, read-only or as a draft, and send, change or buy nothing "
          "outside this chat")


def _hour(hh, ampm):
    """The 24-hour clock hour of "3pm" / "15", or None when it is ambiguous ("at 3") or not a time."""
    hh = int(hh)
    if ampm:
        return hh % 12 + (12 if ampm.lower() == "pm" else 0) if 1 <= hh <= 12 else None
    return hh if 13 <= hh <= 23 else None


def when(text, at, tz):
    """The epoch second a promise sentence names, counted from `at` in profile time, else None (also when it is past or over a week away). A weekday
    right after a past-tense word ("booked on Friday") belongs to the thing, not to the promise; "tomorrow's" never counts; "at 3" without am/pm is not a time."""
    text = str(text).replace("\u2019", "'")
    local = datetime.fromtimestamp(at, tz).replace(minute=0, second=0, microsecond=0)

    def clock(days, hour, minute=0):
        return (local + timedelta(days=days)).replace(hour=hour, minute=minute).timestamp()
    for m in WHEN.finditer(text):
        later, part, tonight, tpart, day, n, unit, hh, mm, ampm = m.groups()
        if day and (before := text[:m.start()].split()[-1:]) and PAST.fullmatch(before[0].strip(",;:")):
            continue
        tomorrow = not (later or part or tonight or day or unit)
        at_time = (_hour(hh, ampm), int(mm or 0)) if hh and (day or tomorrow) else None
        if at_time and at_time[0] is None:
            return None
        if later:
            due = at + 3 * H
        elif part or tonight:  # at least an hour out, so a late "tonight" is not already over
            due = max(clock(0, PARTS.get((part or "").lower(), 20)), at + H)
        elif day:
            due = clock((DAYS.index(day.lower()) - local.weekday()) % 7 or 7, *(at_time or (9, 0)))
        elif unit:
            due = at + (1 if n.lower() in ("a", "an", "one") else int(n)) * (H if unit.lower() == "hour" else D)
        else:
            due = clock(1, *(at_time or (PARTS.get((tpart or "").lower(), 9), 0)))
        return due if at < due <= at + HORIZON else None
    return None


def row(text, at, tz):
    """The stored row of one captured promise sentence."""
    due = when(text, at, tz)
    return {"at": at, "text": text, "id": keys.promise_id(text), **({"due": due} if due else {})}


def kept(store, now):
    """The promises still held: young ones, and a timed one until a day past its time (so its question can be answered)."""
    return [p for p in store.meta(META) or [] if now - p["at"] < TTL or now < (p.get("due") or 0) + D]


def pending(p):
    return bool(p.get("due")) and not p.get("state")


def notice_text(text):
    """"Earlier I said I'd check the venue booking. Want me to do it now?" from the sentence, without its time words."""
    start = START.search(text)
    what = WHEN.sub("", text[start.end():] if start else text)
    what = " ".join(what.split()).strip(" .!,;") or "do something for you"
    return f"Earlier I said I'd {what}. Want me to do it now?"


def due(k, now):
    """Tick step: raise each promise whose time came, once, as a code notice. Invalid preferences raise before anything is marked; a promise
    that is over 12 hours late, or whose words now touch a Sensitive page, is closed without a notice."""
    if not any(pending(p) and p["due"] <= now for p in kept(k.store, now)):
        return 0
    prefs = preferences(k.home)
    offerable, made = claims.offerable(k), 0
    with k.store.atomic():
        rows = k.store.meta(META) or []
        for p in rows:
            if not pending(p) or p["due"] > now:
                continue
            seen = None if claims.sensitive(p["text"]) else offerable({"payload": {"subject": p["text"]}})
            if seen is None and not claims.sensitive(p["text"]):
                continue  # the people pages cannot be read: unknown, so it stays pending for the next tick (the 12 hours still end it)
            if now - p["due"] > GRACE or not seen:
                p["state"] = "dropped"
            elif prefs["proactive"]:
                try:
                    notifier.draft(k, text=notice_text(p["text"]), priority="ordinary", title="A promise I made", topic=notifier.PROMISE_TOPIC, kind="tell",
                                   notice_key=keys.promise_notice_key(p["id"], p["due"]), evidence=[f"promise:{p['id']}"],
                                   extra={"promise_id": p["id"]}, now=now)
                except (ValueError, KeyError) as exc:  # one bad promise must not stop the rest
                    log.warning("Muse promise notice skipped: %s", type(exc).__name__)
                    continue
                p["state"] = "asked"
                made += 1
        k.store.set_meta(META, rows)
    return made


def open_row(store, ref, now):
    """The promise `ref` while its question is live (asked, not answered), else None."""
    return next((p for p in kept(store, now) if p.get("id") == ref and p.get("state") == "asked"), None)


def respond(k, ref, value, now):
    """feedback(kind=promise): useful = do it now (the promise is kept: the assistant does it in this turn), stop or not_useful = drop it. The same
    answer again is `unchanged`; a promise already closed the other way, or one that is gone, is refused."""
    if value not in VALUES:
        raise ValueError("value must be useful (do it now) or stop (drop it) for kind=promise")
    state = VALUES[value]
    asking = k.store.get(ref)  # the delivered question's own id names its promise
    ref = asking["payload"].get("promise_id") or ref if asking and asking["kind"] == "notice" else ref
    with k.store.atomic():
        rows = k.store.meta(META) or []
        p = next((p for p in rows if p.get("id") == ref and p.get("due")), None)
        if p is None:
            raise KeyError(f"no promise {ref!r}: it is gone or was forgotten")
        if p.get("state") == state:
            return {"result": "unchanged", "id": ref, "state": state}
        if p.get("state") not in (None, "asked"):
            raise ValueError(f"this promise is already {p['state']}")
        p["state"] = state
        k.store.set_meta(META, rows)
    return {"result": "recorded", "id": ref, "state": state, "note": DO_NOW if state == "kept" else "the promise is dropped"}


def forget(k, now):
    """Any forget (the queue itself is emptied by companion.forget): the promise notices go too, unsent ones withdrawn, sent ones blanked."""
    with k.store.atomic():
        rows = [e for e in k.store.query("notice", contains="promise_id") if e["payload"].get("topic") == notifier.PROMISE_TOPIC]
        recheck.forget_notices(k, rows, now)
