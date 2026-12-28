"""Commitments and reminders: explicit user promises or intentions captured from one saved private message.

A commitment payload is {what, quote, kind, due_at, signal_ref, created, reminded_at}; `what` and the optional
`quote` are redacted and clipped, `due_at` is an epoch time or None, and `kind` is commitment or reminder.
Code sets the deadline: due_at + 7 days when dated, else created + 14 days. One message carries at most one
commitment; `commit:<sha256(signal_ref|normalized what)[:24]>` identifies it, so a replayed add returns the row.
The tick step `commitments` drafts one ordinary `tell` notice per open dated commitment at due_at (topic
muse-commitment, notice key commitment:<id>:<due_at>, evidence commitment:<id>, text built from what and quote)
and sets reminded_at, even when the draft already exists or is withdrawn by blocked_topics; invalid preferences
fail the step before anything is marked. Updating due_at clears reminded_at so a new due time reminds again.

Optional extras (v0.8, all absent on a plain row): `prepare` (the user's own instruction, redacted), `output`, and
`repeat` {every, n, weekday, day, at} with `occurrence` (the scheduled time, apart from a snoozed due_at) and
`occurrences`. One row is one series: done advances it to the next occurrence (`advance`), dropped ends it, a due_at
change alone moves only the current occurrence. `origin: chat` marks a row made in the live turn (commitment_create).

Prepared reminders (v0.8.1): a due row with `prepare` records `prep` (requested) and wakes the check-in job; its packet
offers one `reminder` item and `prepared` turns the run's answer into the reminder text. Every path (answer, nothing,
timeout, job off, the cost breaker, the daily cap, a Sensitive person, a late answer) ends in the same notifier.draft with
key commitment:<id>:<due_at>, and reminded_at is set in that same transaction: never silent, never twice.
"""
import re
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from ..calendar import local_boundary
from ..host.sessions import redact
from . import candidates, notifier
from .common import D, H, clock_text, local_day, local_midnight, one, patch, preferences, work_days
from .store import keys

KINDS = ("commitment", "reminder")
WHAT_MAX, QUOTE_MAX = 300, 500
OPEN_LISTED = 20
KEEP = 7 * D
UNDATED = 14 * D
UNSET = object()
PREPARE_MAX = 500
REPEATS = ("day", "weekdays", "week", "month", "days", "spaced")
SPACED = (1, 3, 7, 21)  # spaced review: days between reviews; repeat.step (code-derived, from 0) indexes the gap that led to the current one
OUTPUTS = ("answer", "file", "draft")
EVERY_DAYS = (2, 30)
GRACE = 12 * H  # a due occurrence still fires this late (min(half the period, 12h): every period is a day or more)
EXTRA_FIELDS = ("prepare", "repeat", "every_days", "output")
# The prepared run at fire time (v0.8.1): the check-in job runs `prepare` and its answer becomes the reminder text.
PREP_JOB, PREP_TIMEOUT, PREP_DAILY, PREP_COUNTS = "daily-checkin", 20 * 60, 12, "prep_counts"
PREP_QUEUE, PREP_ON_TIME_GRACE = 60 * 60, 120  # a request not yet offered waits up to an hour; an exact-time reminder never waits for a run that has not started, and at most 2 minutes for one that has
NOTICE_LEAD = 15 * 60  # an exact-time reminder is drafted this long before it is due (held until then), so prep can start early
PREP_LEAD = 20 * 60  # the run is requested this long before the due time, so an answer is ready when it is due
PREP_LEASE, PREP_TRIES = 15 * 60, 2
PREP_TEXT, BLOCKED_MAX, LINKS_MAX = 1500, 200, 5
WHYS = candidates.PREP_WHY
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def text(value, field, limit, *, required=False):
    """Validated redacted text: stripped 1–limit characters (required) or None when empty."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    raw = value.strip()
    if len(raw) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    if required and not raw:
        raise ValueError(f"{field} must not be empty")
    clean = redact(raw).strip()[:limit]
    if required and not clean:
        raise ValueError(f"{field} must not be empty")
    return clean or None


def _due(value, field="due_at"):
    if value is None:
        return None
    if type(value) not in (int, float) or value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{field} must be epoch seconds or None")
    return float(value)


def _deadline(due_at, created, repeat=None, occurrence=None, tz=None):
    if repeat:  # a series lives until a week after its next occurrence
        return next_due(occurrence, repeat, max(due_at, occurrence), tz) + KEEP
    return due_at + KEEP if due_at is not None else created + UNDATED


def _step(day, repeat):
    every = repeat["every"]
    if every == "month":
        year, month = day.year + day.month // 12, day.month % 12 + 1
        return date(year, month, min(repeat["day"], monthrange(year, month)[1]))
    day += timedelta(days=SPACED[repeat["step"]] if every == "spaced" else repeat["n"] if every == "days" else 7 if every == "week" else 1)
    while every == "weekdays" and day.weekday() not in repeat.get("work", (0, 1, 2, 3, 4)):  # the working days kept when the series was made
        day += timedelta(days=1)
    return day


def next_due(occurrence, repeat, after, tz):
    """The first occurrence after `after` (epoch) of a series anchored at `occurrence`, at the series' local time of
    day; a time in a DST gap moves forward and an ambiguous one takes its first occurrence (calendar.local_boundary)."""
    day = datetime.fromtimestamp(occurrence, tz).date()
    clock = time.fromisoformat(repeat["at"]) if repeat.get("at") else datetime.fromtimestamp(occurrence, tz).time()
    for _ in range(5000):  # a guard only: a daily rule 13 years behind still lands
        day = _step(day, repeat)
        at = local_boundary(datetime.combine(day, clock), tz).timestamp()
        if at > after:
            return at
    raise ValueError("repeat has no next occurrence")


def extras(raw, due_at, tz, work=(0, 1, 2, 3, 4)):
    """Validated payload fields for the optional extras prepare, output, repeat and every_days of `raw`; {} when none is
    given. A repeat is anchored at due_at: code derives its weekday, day and time of day, never the model."""
    out = {}
    if raw.get("prepare") is not None:
        if due_at is None:
            raise ValueError("prepare needs a due time")
        out["prepare"] = text(raw["prepare"], "prepare", PREPARE_MAX, required=True)
    if raw.get("output") is not None:
        if raw["output"] not in OUTPUTS:
            raise ValueError(f"output must be one of {', '.join(OUTPUTS)}")
        if "prepare" not in out:
            raise ValueError("output needs prepare")
        out["output"] = raw["output"]
    every, n = raw.get("repeat"), raw.get("every_days")
    if every is None:
        if n is not None:
            raise ValueError("every_days needs repeat=days")
    else:
        if every not in REPEATS:
            raise ValueError(f"repeat must be one of {', '.join(REPEATS)}")
        if due_at is None:
            raise ValueError("repeat needs a due time")
        if every == "days" and not (type(n) is int and EVERY_DAYS[0] <= n <= EVERY_DAYS[1]):
            raise ValueError(f"every_days must be an integer {EVERY_DAYS[0]}-{EVERY_DAYS[1]} for repeat=days")
        if every != "days" and n is not None:
            raise ValueError("every_days applies only to repeat=days")
        local = datetime.fromtimestamp(due_at, tz)
        out["repeat"] = {"every": every, **({"n": n} if every == "days" else {}), "weekday": local.weekday(),
                         "day": local.day, "at": local.strftime("%H:%M"), **({"step": 0} if every == "spaced" else {}),
                         **({"work": list(work)} if every == "weekdays" and tuple(work) != (0, 1, 2, 3, 4) else {})}
        out["occurrence"], out["occurrences"] = due_at, 0
    return out


def has_time(value):
    """Whether an ISO 8601 due string carries a time of day (code-derived; the model never sets `timed`)."""
    return isinstance(value, str) and re.search(r"[T ]\d", value.strip()) is not None


def _payload(kind, what_clean, quote_clean, due_at, signal_ref, created, reminded_at=None, timed=False):
    return {"what": what_clean, "quote": quote_clean, "kind": kind, "due_at": due_at,
            "signal_ref": signal_ref, "created": created, "reminded_at": reminded_at, "timed": bool(timed and due_at is not None)}


def add(k, signal_ref, *, kind="commitment", what, quote=None, due_at=None, timed=False, extra=None, origin=None, now):
    """Create a commitment for one signal: idempotent by natural key, at most one commitment per signal, and
    a forgotten natural key (tombstone) refuses old evidence. `extra` is `extras()` output; a signal that already
    holds a commitment made in the live turn (origin chat) returns it with existing=True instead of an error."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    what_clean = text(what, "what", WHAT_MAX, required=True)
    quote_clean = text(quote, "quote", QUOTE_MAX) if quote is not None else None
    due = _due(due_at)
    if kind == "reminder" and due is None:
        raise ValueError("a reminder needs due_at")
    signal_ref = str(signal_ref)
    key = keys.commitment_key(signal_ref, what_clean)
    payload = {**_payload(kind, what_clean, quote_clean, due, signal_ref, now, timed=timed), **(extra or {}),
               **({"origin": origin} if origin else {})}
    deadline = _deadline(due, now, payload.get("repeat"), payload.get("occurrence"), k.tz())
    with k.store.atomic():
        if one(k.store, "tombstone", key):
            raise ValueError("this commitment was forgotten; old evidence cannot recreate it")
        existing = one(k.store, "commitment", key)
        if existing:
            return existing
        same = [e for e in k.store.query("commitment") if e["payload"].get("signal_ref") == signal_ref]
        if same:
            chat = next((e for e in same if e["payload"].get("origin") == "chat"), None)
            if chat:
                return {**chat, "existing": True}
            raise ValueError("this message already has a commitment; one per signal")
        return k.store.create("commitment", key, payload, deadline=deadline, now=now, reason="commitment:add")


def update(k, entity_id, *, kind=None, what=None, quote=UNSET, due_at=UNSET, timed=False, prepare=UNSET, repeat=UNSET,
           every_days=None, output=UNSET, now):
    """Change an open commitment; what/kind must stay valid, a reminder needs a due time, and setting due_at
    clears reminded_at so the new time reminds again. `prepare` "" clears it (and the output); `repeat` starts a new
    series anchored at the resulting due time, "none" ends it; due_at alone on a series moves only this occurrence."""
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    what_clean = text(what, "what", WHAT_MAX, required=True) if what is not None else None
    quote_clean = UNSET if quote is UNSET else (None if quote is None else text(quote, "quote", QUOTE_MAX))
    due_clean = _due(due_at) if due_at is not UNSET else UNSET
    with k.store.atomic():
        e = k.store.get(entity_id)
        if e is None or e["kind"] != "commitment":
            raise KeyError(f"unknown commitment {entity_id!r}")
        if e["state"] != "open":
            raise ValueError(f"commitment is {e['state']}, not open")
        p = e["payload"]
        new_kind = kind if kind is not None else p.get("kind", "commitment")
        new_what = what_clean if what_clean is not None else p.get("what")
        new_quote = quote_clean if quote_clean is not UNSET else p.get("quote")
        new_due = due_clean if due_clean is not UNSET else p.get("due_at")
        if new_kind == "reminder" and new_due is None:
            raise ValueError("a reminder needs due_at")
        reminded = None if due_clean is not UNSET else p.get("reminded_at")
        created = p.get("created", now)
        changed = (new_kind != p.get("kind", "commitment")
                   or (what_clean is not None and new_what != p.get("what"))
                   or (quote_clean is not UNSET and new_quote != p.get("quote"))
                   or (due_clean is not UNSET and new_due != p.get("due_at")))
        if changed and due_clean is UNSET and withdraw_notices(k, entity_id, "commitment:updated", now):
            reminded = None  # the old reminder was withdrawn; let the next tick redraft with the new text
        payload = {"what": new_what, "quote": new_quote, "kind": new_kind, "due_at": new_due, "reminded_at": reminded}
        if changed:  # an edit made with under NOTICE_LEAD left leaves no time to prepare: it goes out at the due time; a far-ahead edit keeps its prep
            payload["no_prep"] = True if new_due is not None and new_due - now < NOTICE_LEAD else None
        if due_clean is not UNSET:
            payload["timed"] = bool(timed and new_due is not None)  # a new due replaces the old one's flag
        payload.update(extras_update(k, p, new_due, prepare, repeat, every_days, output))
        if "prep" in p and (changed or reminded is None and p.get("reminded_at") is not None):
            payload["prep"] = None  # new wording or time, or the reminder fires again: a new prepared run, not the old one
        if due_clean is not UNSET and "prep" in p:
            payload["prep"] = None  # a new time runs the prepared run again
        series = payload.get("repeat", p.get("repeat"))
        moved = patch(k.store, entity_id, reason="commitment:update", payload=payload,
                      deadline=_deadline(new_due, created, series, payload.get("occurrence", p.get("occurrence")), k.tz()), now=now)
        if moved and changed and due_clean is not UNSET:
            withdraw_notices(k, entity_id, "commitment:updated", now)
        if moved and due_clean is not UNSET and payload["timed"] and not p.get("timed") and not series and p.get("due_at") is not None:
            _moved(k, entity_id, p["due_at"], new_due, now)
        if moved:
            _acted(k, entity_id, now)
        return moved


def _acted(k, entity_id, now):
    """The user acted on this commitment: a Briefing finding that cited it was acted on (day.acted)."""
    from . import day  # day imports the calendar, which imports this module
    day.acted(k, f"commitment:{entity_id}", now)


def extras_update(k, p, due, prepare, repeat, every_days, output):
    """Payload fields an update's extras change (none when it gives none). Validated on the resulting state."""
    if (prepare, repeat, output) == (UNSET, UNSET, UNSET) and every_days is None:
        return {}
    kept = p.get("prepare") if prepare is UNSET else (prepare.strip() or None) if isinstance(prepare, str) else prepare
    if kept is None and output not in (UNSET, None):
        raise ValueError("output needs prepare")
    raw = {"prepare": kept, "output": (p.get("output") if output is UNSET else output) if kept else None}
    anchor = repeat not in (UNSET, "none")
    if anchor:
        raw.update(repeat=repeat, every_days=every_days)
    elif every_days is not None:
        raise ValueError("every_days needs repeat=days")
    got = extras(raw, due, k.tz(), work_days(k.home))
    fields = {"prepare": got.get("prepare"), "output": got.get("output")}
    if repeat == "none":
        fields.update(repeat=None, occurrence=None)
    elif anchor:
        fields.update(repeat=got["repeat"], occurrence=got["occurrence"], occurrences=p.get("occurrences", 0))
    return {f: v for f, v in fields.items() if p.get(f) != v}


def last_step(repeat):
    return repeat["every"] == "spaced" and repeat["step"] >= len(SPACED) - 1


def advance(k, e, after, reason, now, at=None, *, remembered=False):
    """Move a repeating commitment to `at`, else its next occurrence after `after` (inside the caller's transaction):
    the reminder and prepared run are re-armed, the old occurrence's unsent notices are withdrawn. `remembered` (a spaced
    review marked Done) moves to the next step and counts the gap from now; silence keeps the step."""
    p, tz, repeat = e["payload"], k.tz(), e["payload"]["repeat"]
    if remembered:
        repeat = {**repeat, "step": repeat["step"] + 1}
        at = next_due(now, repeat, now, tz)
    at = at or next_due(p["occurrence"], repeat, max(after, p["occurrence"]), tz)
    moved = patch(k.store, e["id"], reason=reason, now=now, deadline=_deadline(at, p["created"], repeat, at, tz),
                  payload={"occurrence": at, "due_at": at, "reminded_at": None, "prep": None, "no_prep": None,
                           "occurrences": p.get("occurrences", 0) + 1, **({"repeat": repeat} if remembered else {})})
    withdraw_notices(k, e["id"], reason, now)
    return moved


def rollover(k, now):
    """Tick: a repeating commitment whose current occurrence was reminded moves on once the next one is due: to the latest
    occurrence due by now when it is within GRACE (so an unanswered daily reminder still fires every day and `due` fires
    it), else, the series having lapsed, to the next future one without firing; a series never reminded and lapsed past
    GRACE moves on the same way. One bad row cannot stop the step."""
    moved = 0
    for e in k.store.query("commitment", state="open"):
        p, at = e["payload"], None
        if not p.get("repeat"):
            continue
        horizon = now + (PREP_LEAD if p.get("prepare") else 0)  # a prepared series moves on early enough to be requested early
        try:
            if p.get("reminded_at") is None:  # never reminded and lapsed past GRACE: move on without a late fire
                if p.get("due_at") is None or now - p["due_at"] <= GRACE:
                    continue
            else:
                at = next_due(p["occurrence"], p["repeat"], p["occurrence"], k.tz())
                if at > horizon:
                    continue
                while (later := next_due(at, p["repeat"], at, k.tz())) <= horizon:
                    at = later
                if now - at > GRACE:
                    at = later  # missed: the first occurrence after now, never a late fire
        except ValueError:
            continue
        with k.store.atomic():
            cur = k.store.get(e["id"])
            q = cur["payload"]
            if cur["state"] == "open" and q.get("occurrence") == p["occurrence"] and (q.get("reminded_at") is None) == (p.get("reminded_at") is None):
                moved += bool(advance(k, cur, now, "commitment:next", now, at))
    return moved


def close(k, entity_id, state, now):
    """Finish an open commitment as done or dropped; replaying any other state is refused. Done on a repeating one
    schedules its next occurrence and leaves it open; dropped ends the series."""
    if state not in ("done", "dropped"):
        raise ValueError("state must be done or dropped")
    with k.store.atomic():
        e = k.store.get(entity_id)
        if e is None or e["kind"] != "commitment":
            raise KeyError(f"unknown commitment {entity_id!r}")
        if e["state"] != "open":
            raise ValueError(f"commitment is {e['state']}, not open")
        repeat = e["payload"].get("repeat")
        if state == "done" and repeat and e["payload"]["occurrence"] > now:
            return e  # an occurrence that is not due yet stays: a second tap or a replay must not skip a reminder
        if state == "done" and repeat and not last_step(repeat):  # the last spaced review closes the series like a plain Done
            moved = advance(k, e, now, "commitment:done", now, remembered=repeat["every"] == "spaced")
            _acted(k, entity_id, now)
            return moved
        moved = patch(k.store, entity_id, state, expect=("open",), reason=f"commitment:{state}", now=now)
        if moved:
            withdraw_notices(k, entity_id, f"commitment:{state}", now)
            _acted(k, entity_id, now)
        return moved


def listed(p, now, tz):
    """Whether a commitment payload belongs on the open-commitments line: due today or reminded in the last 24 hours."""
    due, reminded = p.get("due_at"), p.get("reminded_at")
    return (type(due) in (int, float) and datetime.fromtimestamp(due, tz).date() == datetime.fromtimestamp(now, tz).date()
            or reminded_lately(p, now))


def reminded_lately(p, now):
    """Reminded in the last 24 hours and the notice is out (an exact-time one drafted ahead is held until it is due)."""
    reminded, due = p.get("reminded_at"), p.get("due_at")
    return type(reminded) in (int, float) and now - D <= reminded <= now and not (type(due) in (int, float) and due > now and due - reminded <= NOTICE_LEAD)


CHOICES = {"yes at the time", "yes 1 hour before", "yes track it", "yes ill tell you when", "change time",
           "not now", "change details"}  # the offers' own choice labels, folded
BARE_YES = {"yes", "yeah", "yep", "sure", "ok", "okay", "please", "yes please", "do it", "go ahead"} | CHOICES


def fold(text):
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").replace("\u2019", "'").replace("'", "")).casefold().split())


def bare(quote):
    """Whether a quote is only an affirmative or a choice label ("Yes."): it says nothing about the reminder, so no row keeps it."""
    return fold(quote) in BARE_YES


def answer_like(what):
    """Whether a `what`/`name` is the user's answer to an offer ("Yes at the time"), not the thing itself."""
    # shortcut: a real item starting with "Yes " (e.g. a title) is refused, upgrade = match only choice labels + bare yes/no prefixes followed by a comma or time word
    f = fold(what)
    return f in BARE_YES or f == "no" or f.startswith(("yes ", "not now "))


MIDNIGHT = re.compile(r"midnight|\b12(?::00)?\s*a\.?m\b|(?<![\d:])00:00(?![\d:])|minuit|medianoche|mitternacht|mezzanotte|meia[- ]noite|polnoc|gece yar[iı]s[iı]", re.I)
REQUEST_STARTS = ("remind me", "please remind", "can you remind", "could you remind", "reminder to", "dont let me forget",
                  "set a reminder", "set reminder")


def request_like(what):
    """Whether a `what` is the user's request sentence ("remind me tomorrow to ..."), not the thing itself."""
    # shortcut: English request phrases only, upgrade = a model-side check once other languages need it
    f = fold(what)
    return any(f == s or f.startswith(s + " ") for s in REQUEST_STARTS)


REQUEST_STRIP = re.compile(r"^(?:please\s+remind(?:\s+me)?|(?:can|could)\s+you\s+remind(?:\s+me)?|remind\s+me|reminder\s+to|"
                           r"don['\u2019]?t\s+let\s+me\s+forget|set\s+(?:a\s+)?reminder)\s*(?:to\s+)?", re.I)


def clean_title(what):
    """`what` without a leading request phrase and an immediate "to" ("remind me to call the bank" -> "Call the bank"); unchanged
    when nothing is left. Intake uses it instead of refusing: a refused item would park the user's request."""
    # shortcut: strips only the phrase and "to", time words stay, upgrade = reword with the model if titles come out odd
    if not request_like(what):
        return what
    rest = REQUEST_STRIP.sub("", what.strip(), count=1).strip()
    return rest[:1].upper() + rest[1:] if rest else what


def settle(due, iso, tz, said, hour=None):
    """(due_at, timed) for a parsed due: a time of exactly local 00:00 is a date with no time (09:00, not timed) unless the
    user's own `said` words name midnight (English, or the midnight words of seven more languages below) or contain letters of
    another script (Arabic, Cyrillic, CJK: the model's explicit time is trusted, never guessed away); code-derived, the model never sets `timed`. A date with no time takes the
    learned `hour` (learned_hour, only after the user said yes to it) instead of its default."""
    # shortcut: Latin-script text (accents, smart quotes, emoji included) in a language outside the midnight list still reads a model's T00:00 as a bare date (09:00), upgrade = add its word to MIDNIGHT
    timed = has_time(iso)
    if due is None:
        return due, timed
    local = datetime.fromtimestamp(due, tz)
    if timed and local.time() == time(0) and not MIDNIGHT.search(said or "") and not any(c > "\u024f" and c.isalpha() for c in said or ""):
        timed, due = False, local_boundary(datetime.combine(local.date(), time(9)), tz).timestamp()
    if not timed and hour is not None:
        due = local_boundary(datetime.combine(local.date(), time(hour)), tz).timestamp()
    return due, timed


def learned_hour(k):
    """The hour a date-only reminder comes at once the user said yes to it (meta.reminder_hour), else None."""
    return (k.store.meta("reminder_hour") or {}).get("hour")


def _moved(k, entity_id, old, due, now):
    """A date-only reminder was moved to a time of day: keep its id and local hour (nothing else) for 30 days, so routines can see a habit.
    Only a move within the same day and more than 2 hours ahead counts (a snooze or a move to another day is not a habit), and nothing is kept while the routines switch is off."""
    day = lambda t: datetime.fromtimestamp(t, k.tz()).date()  # noqa: E731
    try:
        if not preferences(k.home)["routines"] or day(old) != day(due) or due - now <= 2 * H:
            return
    except ValueError:
        return
    kept = [m for m in (k.store.meta("due_moves") or []) if m["at"] > now - 30 * D][-49:]
    k.store.set_meta("due_moves", [*kept, {"at": now, "id": entity_id, "hour": datetime.fromtimestamp(due, k.tz()).hour}])


PAST_GRACE = 5 * 60  # a chat due this far behind now still counts as "now"


def check_due(due, timed, now, tz):
    """Refuse a chat due that is in the past (a date alone: before today) or over a year ahead, saying what to do."""
    if due is None:
        return
    here = datetime.fromtimestamp(now, tz)
    if due < (now - PAST_GRACE if timed else local_midnight(now, tz)) or due > now + 365 * D:
        raise ValueError(f"due_at {datetime.fromtimestamp(due, tz):%Y-%m-%d %H:%M} looks wrong: now is {here:%Y-%m-%d %H:%M %z}; it must be "
                         "from now to one year ahead. Ask the user for the right date, or use the next occurrence")


def _same(what):
    return " ".join(str(what or "").casefold().split())


def similar(k, what, due_at, timed, tz):
    """The open commitment that is the same reminder: same normalized `what`, the same local day (both undated counts) and either
    both untimed or due times within a minute, so "Call the bank" at 14:30 and at 16:00 are two reminders."""
    day = lambda t: None if t is None else datetime.fromtimestamp(t, tz).date()  # noqa: E731

    def alike(p):
        if day(p.get("due_at")) != day(due_at):
            return False
        return abs(p["due_at"] - due_at) <= 60 if p.get("timed") and timed else not p.get("timed") and not timed
    return next((e for e in k.store.query("commitment", state="open")
                 if _same(e["payload"].get("what")) == _same(what) and alike(e["payload"])), None)


def confirm(p, tz, now, style=None):
    """A plain-words line for the user: what and when (with the year when it is not this one), never an id."""
    at = datetime.fromtimestamp(p["due_at"], tz) if p.get("due_at") is not None else None
    year = f" {at.year}" if at and at.year != datetime.fromtimestamp(now, tz).year else ""
    when = f" on {at:%a} {at.day} {at:%b}{year}" + (f" at {clock_text(at, style)}" if p.get("timed") else "") if at else ""
    every = (p.get("repeat") or {}).get("every")
    return f"{p.get('what')}{when}" + (f", repeating ({every})" if every else "")


def _notice_text(what, quote):
    body = f"Reminder: {what}"
    if quote and not bare(quote):
        body += f'\nYou wrote: "{quote}"'
    return body[:notifier.TEXT_MAX]


def due(k, now):
    """Tick step: draft one ordinary reminder notice per open dated commitment due at or before now that has
    not been reminded yet, then set reminded_at. Invalid preferences raise before anything is marked."""
    rolled = rollover(k, now)
    rows = [e for e in k.store.query("commitment", state="open")
            if e["payload"].get("due_at") is not None and e["payload"].get("reminded_at") is None]
    pending = [e for e in rows if e["payload"]["due_at"] <= now
               or e["payload"].get("timed") and not e["payload"].get("prepare") and e["payload"]["due_at"] <= now + NOTICE_LEAD]
    early = [e for e in rows if e["payload"].get("prepare") and now < e["payload"]["due_at"] <= now + PREP_LEAD
             and (e["payload"].get("prep") or {}).get("due") != e["payload"]["due_at"]]
    if not pending and not early:
        wake_due(k, now)
        return rolled + runway(k, now)
    preferences(k.home)  # invalid metadata fails the step and leaves every commitment unmarked
    handled, woke, sent = 0, None, 0
    for candidate in early:  # request the prepared run ahead of the due time; a refusal waits for the due time's fallback
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            p = e["payload"]
            if e["state"] == "open" and p.get("reminded_at") is None and now < p["due_at"] <= now + PREP_LEAD \
                    and (p.get("prep") or {}).get("due") != p["due_at"]:
                job = k.adapter.cron.job(PREP_JOB)
                if _refusal(k, e, job, now) is None:
                    _record(k, e, now)
                    woke = woke or job
    for candidate in pending:
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            p = e["payload"]
            ahead = p.get("timed") and not p.get("prepare") and p.get("due_at") is not None and p["due_at"] <= now + NOTICE_LEAD
            if (e["state"] != "open" or p.get("due_at") is None or p["due_at"] > now and not ahead
                    or p.get("reminded_at") is not None):
                continue
            if p.get("prepare"):
                done, job = fire(k, e, now)
                handled, woke, sent = handled + done, woke or job, sent + done
                continue
            notifier.draft(k, text=_notice_text(p.get("what") or "", p.get("quote")), priority="ordinary",
                           title="Reminder", notice_key=keys.commitment_notice_key(e["id"], p["due_at"]),
                           topic=notifier.COMMITMENT_TOPIC, kind="tell", evidence=[f"commitment:{e['id']}"],
                           extra={**({"on_time": True, "not_before": p["due_at"], **({"prep": {"state": "skipped", "why": "edited", "at": now}} if p.get("no_prep") else {})}
                                     if p.get("timed") else {}), **({"private": True} if p.get("private") else {})} or None, now=now)
            patch(k.store, e["id"], reason="commitment:reminded", payload={"reminded_at": now}, now=now)
            handled += 1
    if woke:  # once per tick, outside the transaction; a lost wake is covered by the 20-minute timeout
        k.adapter.cron.wake(woke["id"])
    if sent:  # a fallback or ready answer drafted now goes out now, not at the next 10-minute delivery cycle
        wake_deliver(k)
    wake_due(k, now)
    return rolled + handled + runway(k, now)


def wake_due(k, now):
    """An exact-time reminder drafted ahead (`not_before`) that has just become eligible wakes the deliver job once (marker `due_woken`), so it goes out
    at its time instead of at the next 10-minute cycle."""
    marked = 0
    for e in k.store.query("notice", state="scheduled"):
        p = e["payload"]
        if p.get("not_before") and not p.get("due_woken") and (p.get("next_eligible") or 0) <= now:
            with k.store.atomic():
                cur = k.store.get(e["id"])
                if cur["state"] == "scheduled" and not cur["payload"].get("due_woken"):
                    patch(k.store, cur["id"], reason="due:woken", payload={"due_woken": now}, now=now)
                    marked += 1
    if marked:
        wake_deliver(k)  # outside the transactions


# -- prepared reminders ---------------------------------------------------------------------------------
def _cleared(k, p):
    """Whether a job run may see this row: it names no person on a Sensitive page (None while the pages cannot be read)."""
    from . import claims
    return claims.offerable(k)({"payload": {"subject": " ".join(str(p.get(f) or "") for f in ("what", "quote", "prepare"))}}) is True


def _refusal(k, e, job, now, counts=PREP_COUNTS, cap=PREP_DAILY):
    """Why a row cannot be prepared now (a PREP_WHY value), else None. `counts`/`cap`: the daily counter this run is charged to."""
    from . import ops
    if not job or not job.get("enabled", True):
        return "job_off"
    if ops.held(k.store, "checkin", now) is not None:
        return "circuit"
    if not _cleared(k, e["payload"]):
        return "veiled"
    if (k.store.meta(counts) or {}).get(local_day(now, k.tz()), 0) >= cap:
        return "cap"
    return None


def _expired(p, prep, now):
    """Whether the wait for a prepared run is over. Exact-time reminder: at the due time if no packet has taken it (state
    `requested`), PREP_ON_TIME_GRACE after it once offered. Any other: PREP_TIMEOUT after the packet offered it, or PREP_QUEUE
    after the request while none has (several prepared reminders queue, one per period)."""
    if p.get("timed"):
        return now - p["due_at"] >= (PREP_ON_TIME_GRACE if prep.get("state") == "offered" else 0)
    return now - prep["offered_at"] >= PREP_TIMEOUT if prep.get("offered_at") else now - prep["at"] >= PREP_QUEUE


def fire(k, e, now):
    """A due, un-reminded row with `prepare` (caller holds the transaction): (1 when it was reminded now, the job to wake).
    It requests the run once per due time, waits for it, and falls back at the timeout or when the run cannot be had."""
    p, prep = e["payload"], e["payload"].get("prep")
    if prep and prep.get("due") == p["due_at"]:
        if prep.get("state") == "ready":  # answered before the due time: the held outcome goes out now
            return int(bool(_finish(k, e, prep["outcome"], now))), None
        if prep.get("state") in ("requested", "offered") and not _expired(p, prep, now):
            return 0, None
        why = ("not_started" if p.get("timed") and prep["state"] == "requested" else "timeout") if prep.get("state") in ("requested", "offered") else "error"
        return int(bool(fallback(k, e, why, None, now))), None
    job = k.adapter.cron.job(PREP_JOB)
    if (why := _refusal(k, e, job, now)):
        return int(bool(fallback(k, e, why, None, now))), None
    if p.get("timed") and p["due_at"] <= now:  # first seen at or past an exact time: no run can start before it, so the plain reminder goes now
        return int(bool(fallback(k, e, "not_started", None, now))), None
    _record(k, e, now)
    return 0, job


def wake_deliver(k):
    job = k.adapter.cron.job(notifier.DELIVER)
    if job:
        k.adapter.cron.wake(job["id"])


def count(k, now, name=PREP_COUNTS):
    """Count one prepared run for today in the counter `name`."""
    day = local_day(now, k.tz())
    counts = {d: n for d, n in (k.store.meta(name) or {}).items() if d >= local_day(now - 7 * D, k.tz())}
    k.store.set_meta(name, {**counts, day: counts.get(day, 0) + 1})


def _record(k, e, now):
    """Count one prepared run for today and mark this occurrence's request."""
    count(k, now)
    patch(k.store, e["id"], reason="commitment:prepare", now=now,
          payload={"prep": {"due": e["payload"]["due_at"], "state": "requested", "at": now, "tries": 0}})


def reoffer(k, prep, now):
    # a submitted-but-rejected item (its prep still `offered`) can be offered again, bounded by PREP_TRIES
    """Whether an offered, unanswered reminder may be offered again: its packet's lease ran out, or the packet is no longer issued
    (its run ended: a failed run frees it at once, so a short exact-time window still gets its second try)."""
    return now >= prep.get("offered_at", 0) + PREP_LEASE or not any(
        e["payload"].get("job") == "checkin" for e in k.store.query("packet", state="issued"))


def prep_item(k, now):
    """The packet item of the oldest row whose prepared run is requested (or was offered and its lease ran out, once more),
    else None. A row that turned Sensitive meanwhile falls back instead."""
    rows = []
    for e in k.store.query("commitment", state="open"):
        p, prep = e["payload"], e["payload"].get("prep") or {}
        if (p.get("prepare") and p.get("reminded_at") is None and prep.get("due") == p.get("due_at")
                and not (p.get("timed") and _expired(p, prep, now))
                and (prep["state"] == "requested" or prep["state"] == "offered" and prep["tries"] < PREP_TRIES
                     and reoffer(k, prep, now))):
            rows.append(e)
    for e in sorted(rows, key=lambda e: (e["payload"]["prep"]["at"], e["id"])):
        if not _cleared(k, e["payload"]):
            with k.store.atomic():
                cur = k.store.get(e["id"])
                if cur["payload"].get("reminded_at") is None:
                    fallback(k, cur, "veiled", None, now)
            continue
        p = e["payload"]
        return {"kind": "reminder", "ref": "r1", "commitment": e["id"], "due": p["due_at"], "title": p.get("what") or "",
                "prepare": p["prepare"], "output": p.get("output") or "answer",
                "due_local": datetime.fromtimestamp(p["due_at"], k.tz()).isoformat(timespec="minutes")}
    return None


def offered(k, i, now):
    """Packet built with this reminder item: count the try."""
    with k.store.atomic():
        e = k.store.get(i["commitment"])
        prep = (e or {"payload": {}})["payload"].get("prep")
        if prep and prep.get("due") == i["due"] and prep["state"] in ("requested", "offered"):
            patch(k.store, e["id"], reason="commitment:offered", now=now,
                  payload={"prep": {**prep, "state": "offered", "tries": prep["tries"] + 1, "offered_at": now}})


def _clean(value, limit, budget):
    """What a run wrote, redacted and bounded: no attachment directive, no absolute path or address, and only links that
    pass rules.LINK, at most `budget[0]` of them in all (a link the model built from a source is still one the user clicks)."""
    from .. import rules
    from . import recheck

    def keep(m):
        found = m.group().rstrip(".,;:!?)]}'\"`*_")
        if budget[0] > 0 and rules.link({"url": found}):
            budget[0] -= 1
            return m.group()
        return m.group()[len(found):]

    text = recheck.MEDIA.sub("", recheck.plain(str(value or "")))
    text = recheck.LINKS.sub(keep, text)
    return "\n".join(" ".join(redact(row).split()) for row in text.splitlines()).strip()[:limit]


def _scrub(value, budget):
    """`_clean` over every string of a prepared result (a link or directive in any field would reach the file)."""
    if isinstance(value, str):
        from . import artifacts
        return _clean(value, artifacts.BODY_MAX, budget)
    if isinstance(value, list):
        return [_scrub(v, budget) for v in value]
    return {f: _scrub(v, budget) for f, v in value.items()} if isinstance(value, dict) else value


def _strings(value):
    if isinstance(value, str):
        return [value]
    rows = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [s for v in rows for s in _strings(v)]


def _notify(k, e, text, flag, now, *, prepared=None, extra=None):
    """The reminder notice of this occurrence, always under the v0.7 key, and reminded_at with it (caller's transaction)."""
    p = e["payload"]
    key = keys.commitment_notice_key(e["id"], p["due_at"])
    args = dict(text=text, priority="ordinary", title="Reminder", notice_key=key, topic=notifier.COMMITMENT_TOPIC, kind="tell",
                evidence=[f"commitment:{e['id']}"], now=now,
                extra={**({"on_time": True} if p.get("timed") else {}), **({"private": True} if p.get("private") else {}), "prepared": flag, **(extra or {})})
    if prepared is None:
        return notifier.draft(k, **args)
    from . import artifacts
    return artifacts.draft(k, key, prepared, **args)


def _settle(k, e, made, state, why, now, **fields):
    prep = {**{f: v for f, v in (e["payload"].get("prep") or {"due": e["payload"]["due_at"], "at": now, "tries": 0}).items() if f != "outcome"},
            "state": state, "notice": made["id"], **({"why": why} if why else {})}
    fails = 0 if state == "done" else e["payload"].get("prep_fails", 0) + 1
    patch(k.store, e["id"], reason="commitment:reminded", now=now, payload={"reminded_at": now, "prep": prep, "prep_fails": fails, **fields})


def fallback(k, e, why, blocked, now):
    """The v0.7 reminder, plus what the run could not read: the prepared run is over (caller's transaction)."""
    if why not in WHYS:
        raise ValueError(f"why must be one of {', '.join(WHYS)}")
    p = e["payload"]
    text = _notice_text(p.get("what") or "", p.get("quote"))
    if blocked:
        text = f"{text}\nCould not prepare: {blocked}"[:notifier.TEXT_MAX]
    made = _notify(k, e, text, "fallback", now)
    candidates.record_decision(k.store, k.store.get(made["id"]), stage="prepare", reason=f"prep_fallback:{why}", verdict="fallback", now=now, tz=k.tz())
    _settle(k, e, made, "fallback", why, now)
    return {"result": "fallback", "why": why, "notice": made["id"], "state": made["state"]}


def _late(k, e, i, now):
    """A late or repeated answer: the reminder already went out (or the row is closed, changed or forgotten). Logged once."""
    made = one(k.store, "notice", keys.commitment_notice_key(i["commitment"], i["due"]))
    if made:
        candidates.record_decision(k.store, made, stage="prepare", reason="prep_late", verdict="duplicate", now=now, tz=k.tz())
    return {"result": "existing"}


def prepared(k, i, r, now):
    """Answer to one reminder item (see `_prepared`); a reminder drafted by it wakes the deliver job once."""
    out = _prepared(k, i, r, now)
    if out.get("result") in ("prepared", "fallback") and "notice" not in i:
        wake_deliver(k)
    return out


def _prepared(k, i, r, now):
    """The check-in run's answer (send or nothing) to one reminder item. The answer replaces the reminder text; anything that
    cannot be sent as written (nothing, empty, a done-claim, a closed row) still ends in exactly one reminder notice.
    An item that names a `notice` (a code reminder, loop or date prepared under `interactive`) is checkins.prepared's."""
    if "notice" in i:
        from . import checkins
        return checkins.prepared(k, i, r, now)
    verdict = r.get("verdict")
    if verdict not in ("send", "nothing"):
        raise ValueError("a reminder item takes verdict send or nothing")
    if r.get("findings"):
        raise ValueError("findings belong to a check-in item, not a reminder")
    if verdict == "nothing" and (r.get("text") is not None or r.get("prepared") is not None):
        raise ValueError("text and prepared belong to verdict send")
    budget = [LINKS_MAX]
    blocked = _clean(r.get("blocked"), BLOCKED_MAX, [0]) or None
    with k.store.atomic():
        e = k.store.get(i["commitment"])
        held = (e or {"payload": {}})["payload"].get("prep") or {}
        if (e is None or e["state"] != "open" or e["payload"].get("forgotten") or e["payload"].get("due_at") != i["due"]
                or e["payload"].get("reminded_at") is not None or held.get("state") == "ready" and held.get("due") == i["due"]):
            return _late(k, e, i, now) if e else {"result": "existing"}
        p = e["payload"]
        if p.get("timed") and now - p["due_at"] >= PREP_ON_TIME_GRACE:  # too late for an exact-time reminder: the plain one goes now
            return fallback(k, e, "timeout", blocked, now)
        output = p.get("output") or "answer"
        text = _clean(r.get("text"), PREP_TEXT, budget) if verdict == "send" else ""
        pr = r.get("prepared")
        if verdict == "send" and pr is not None:
            if output == "answer":
                raise ValueError("prepared needs the reminder's output to be file or draft")
            from . import artifacts
            want = ("draft",) if output == "draft" else ("finding", "brief", "plan")
            if not isinstance(pr, dict) or pr.get("kind") not in want:
                raise ValueError(f"prepared.kind must be {' or '.join(want)} for output {output}")
            pr = {**_scrub({f: v for f, v in pr.items() if f != "send"}, budget), **({"send": pr["send"]} if "send" in pr else {})}
        if not text and not (pr and pr.get("body")):
            out = {"fallback": "empty", "blocked": blocked}
        else:
            from . import deck
            if deck.DONE_CLAIM.search("\n".join([text, *_strings({f: v for f, v in (pr or {}).items() if f != "send"})])):
                out = {"fallback": "claim", "blocked": blocked}
            else:
                head = f"Reminder: {p.get('what') or ''}"
                out = {"text": (f"{head}\n{text}" if text else head)[:notifier.TEXT_MAX], "prepared": pr}
        if now < p["due_at"]:  # answered early: held until the due time, then drafted by the tick step
            patch(k.store, e["id"], reason="commitment:ready", now=now,
                  payload={"prep": {**(p.get("prep") or {"due": p["due_at"], "at": now, "tries": 0}), "state": "ready", "outcome": out}})
            return {"result": "held"}
        return _finish(k, e, out, now)


def _finish(k, e, out, now):
    """Draft the outcome of a prepared run (the caller's transaction): the answer with its file or draft card, or the plain
    fallback. This is the only place a prepared reminder's notice is made."""
    if "fallback" in out:
        return fallback(k, e, out["fallback"], out.get("blocked"), now)
    pr, card, extra = out.get("prepared"), None, {}
    if pr is not None and pr["kind"] == "draft":
        card, shown = _draft_card(k, e, pr, out["text"], now)
        extra = {"card": card} if card else {}
    made = _notify(k, e, out["text"], True, now, prepared=pr, extra=extra)
    _settle(k, e, made, "done", None, now)
    return {"result": "prepared", "notice": made["id"], "state": made["state"], **({"card": shown} if pr and pr["kind"] == "draft" else {})}


def _draft_card(k, e, pr, text, now):
    """(card or None, what happened): an F14 draft card, only while `drafts` is on and every recipient is an address the
    user wrote in this reminder (its quote or instruction); a refused one leaves the file and no card."""
    from . import artifacts, deck
    p = e["payload"]
    known = sorted(set(ADDRESS.findall(f"{p.get('quote') or ''} {p.get('prepare') or ''}")))
    try:
        if not preferences(k.home).get("drafts"):
            raise ValueError("drafts is off")
        card, why = deck.attach(k.store, {"draft": deck.check_draft(pr.get("send"), artifacts.clean(pr)["body"], {"reply": {"with": known}}, text)},
                                keys.commitment_notice_key(e["id"], p["due_at"]), "prepared-reminder", now)
    except ValueError as exc:
        return None, f"refused: {exc}"
    return card, why or "attached"


def runway(k, now):
    """Under the `runway` switch: one code reminder 7 and one 2 days before a dated commitment, each only while
    its window is open and when the commitment was created at least lead+1 days ahead of due_at. Invalid
    preferences mean off; a key that ever had a notice (even withdrawn) is not drafted again."""
    try:
        if not preferences(k.home)["runway"]:
            return 0
    except ValueError:
        return 0
    tz, handled = k.tz(), 0
    for e in k.store.query("commitment", state="open"):
        p = e["payload"]
        due_at = p.get("due_at")
        if due_at is None or due_at <= now:
            continue
        for lead, inside in ((7, 2), (2, 1)):  # the 7-day window closes once the 2-day one opens
            if not due_at - lead * D <= now < due_at - inside * D or due_at - p.get("created", now) < (lead + 1) * D:
                continue
            key = keys.runway_notice_key(e["id"], due_at, lead)
            if one(k.store, "notice", key):
                continue
            when = datetime.fromtimestamp(due_at, tz).strftime("%Y-%m-%d")
            days = int(-(-(due_at - now) // D))
            notifier.draft(k, text=f"Coming up in {days} days ({when}): {p.get('what') or ''}"[:notifier.TEXT_MAX],
                           priority="ordinary", title="Coming up", notice_key=key, topic=notifier.COMMITMENT_TOPIC,
                           kind="tell", evidence=[f"commitment:{e['id']}"], extra={"private": True} if p.get("private") else None, now=now)
            handled += 1
    return handled


def expire(k, now):
    """Expire open commitments whose deadline passed (also done by Store.tick); returns how many moved."""
    moved = 0
    for e in k.store.query("commitment", state="open"):
        if e["deadline"] is not None and e["deadline"] <= now:
            if patch(k.store, e["id"], "expired", expect=("open",), reason="ttl", now=now):
                moved += 1
    return moved


def shared(e):
    """Whether a job run, or a text that may go to a shared route, may name this commitment: not a private one (1.0.23, a reminder made from a
    sensitive appointment). The one predicate every such reader uses."""
    return not e["payload"].get("private")


def open_list(k):
    """Open commitments for the intake packet context: id, what and due_at as profile-local ISO 8601 (or None)."""
    rows = sorted((e for e in k.store.query("commitment", state="open") if shared(e)),
                  key=lambda e: (e["payload"].get("due_at") is None, e["payload"].get("due_at") or 0, e["id"]))
    tz = k.tz()
    return [{"id": e["id"], "what": (e["payload"].get("what") or "")[:WHAT_MAX],
             "due_at": datetime.fromtimestamp(e["payload"]["due_at"], tz).isoformat()
             if e["payload"].get("due_at") is not None else None}
            for e in rows[:OPEN_LISTED]]


def withdraw_notices(k, entity_id, reason, now):
    """Withdraw unsent notices naming a commitment (evidence commitment:<id>); returns how many withdrew."""
    evidence = f"commitment:{entity_id}"
    removed = 0
    for n in k.store.query("notice", state=notifier.UNSENT):
        if evidence in (n["payload"].get("evidence") or ()):
            if notifier.withdraw(k, n["id"], reason=reason, now=now):
                removed += 1
    return removed
