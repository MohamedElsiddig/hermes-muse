"""Annual dates: birthdays, anniversaries, renewals and deadlines the user stated in one saved private message.

An annual_date payload is {label, month, day, kind, quote, signal_ref, created}; `label` (<=120) and the optional
`quote` (<=500) are redacted and clipped, `month` and `day` are a real calendar date (Feb 29 allowed), and `kind`
is birthday, anniversary, renewal or deadline. One signal carries at most one annual date. The natural key is
`annual:<sha256(normalized label|month|day|kind)[:24]>`, so a repeat mention returns the existing row (a removed
row stays removed) and a tombstone refuses old evidence. The tick step `dates` drafts one ordinary tell notice per
active date on each exact lead local day (birthday/anniversary 14/1/0 days, renewal/deadline 7/1/0; Feb 29 is
Feb 28 in non-leap years; local dates wrap across years), key `annual_date:<id>:<occurrence_year>:<lead>`, topic
`muse-dates`, evidence `annual_date:<id>`, with deterministic English text; there is no missed-day catch-up, one
notice per lead per occurrence year, and blocked_topics withdraws the draft like any other code notice.
"""
import re
from datetime import date, datetime

from ..host.sessions import redact
from . import notifier
from .common import one
from .store import keys

KINDS = ("birthday", "anniversary", "renewal", "deadline")
LEADS = {"birthday": (14, 1, 0), "anniversary": (14, 1, 0), "renewal": (7, 1, 0), "deadline": (7, 1, 0)}
LABEL_MAX, QUOTE_MAX = 120, 500
FIELDS = ("label", "month", "day", "kind", "quote", "signal_ref", "created")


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


def _month_day(month, day):
    if type(month) is not int or type(day) is not int:
        raise ValueError("month_day must be MM-DD with a real calendar date (Feb 29 allowed)")
    try:
        date(2024, month, day)
    except ValueError:
        raise ValueError("month_day must be MM-DD with a real calendar date (Feb 29 allowed)") from None
    return month, day


def add(k, signal_ref, *, label, month, day, kind, quote=None, now):
    """Create one annual date for a signal: idempotent by natural key, one per signal, tombstone refuses old evidence."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    label_clean = text(label, "label", LABEL_MAX, required=True)
    quote_clean = text(quote, "quote", QUOTE_MAX) if quote is not None else None
    month, day = _month_day(month, day)
    signal_ref = str(signal_ref)
    key = keys.annual_date_key(label_clean, month, day, kind)
    payload = {"label": label_clean, "month": month, "day": day, "kind": kind, "quote": quote_clean,
               "signal_ref": signal_ref, "created": now}
    with k.store.atomic():
        if one(k.store, "tombstone", key):
            raise ValueError("this annual date was forgotten; old evidence cannot recreate it")
        existing = one(k.store, "annual_date", key)
        if existing:
            return existing
        if any(e["payload"].get("signal_ref") == signal_ref for e in k.store.query("annual_date")):
            raise ValueError("this message already has an annual date; one per signal")
        return k.store.create("annual_date", key, payload, now=now, reason="annual_date:add")


def occurrence(year, month, day):
    """The date of one occurrence; Feb 29 falls on Feb 28 in non-leap years."""
    try:
        return date(year, month, day)
    except ValueError:
        if (month, day) == (2, 29):
            return date(year, 2, 28)
        raise


KIND_TAIL = re.compile(r"[\s:,\u2013\u2014-]*\b(?:deadline|due(?:\s+date)?|renewal(?:\s+date)?|renews?)s?\W*$", re.I)


def bare(label):
    """A deadline or renewal label without its trailing kind word ("Passport form deadline" -> "Passport form")."""
    return KIND_TAIL.sub("", label or "").strip()


def goal_of(k, label, states=None):
    """The goal (in `states`, default any) whose title is this label with its trailing kind word stripped: the same words, folded as
    people and claims are matched, in any order. Exact, not a substring: a goal "Rent" does not own "Parent-teacher deadline".
    A goal owns its deadline, so setting it is not a separate annual date."""
    from . import people  # people imports this module
    words = lambda text: frozenset(re.findall(r"\w+", people.fold(text)))  # noqa: E731
    said = words(bare(label))
    if said:
        for g in k.store.query("goal", state=states):
            if words(g["payload"].get("title") or "") == said:
                return g
    return None


def stray(k, p):
    """A deadline row that belongs only to goals that are done or cancelled: it stays in the Store but is no longer shown or reminded."""
    label = p.get("label") or ""
    return (p.get("kind") == "deadline" and goal_of(k, label, ("done", "cancelled")) is not None
            and goal_of(k, label, ("active", "waiting")) is None)


def _notice_text(label, kind, lead, occ):
    when = "today" if lead == 0 else "tomorrow" if lead == 1 else f"in {lead} days"
    return f"{label}: {kind} {when} ({occ.isoformat()})"[:notifier.TEXT_MAX]


def due(k, now):
    """Tick step: draft one ordinary tell notice per active annual date on each exact lead local day."""
    today = datetime.fromtimestamp(now, k.tz()).date()
    pending = []
    for e in k.store.query("annual_date", state="active"):
        p = e["payload"]
        leads = LEADS.get(p.get("kind"))
        if leads is None or stray(k, p):
            continue
        for year in (today.year, today.year + 1):
            occ = occurrence(year, p["month"], p["day"])
            lead = (occ - today).days
            if lead in leads and p.get("acked") != year:  # Done in Follow-ups: no more nudges for this occurrence
                pending.append((e["id"], year, lead, occ))
    if not pending:
        return 0
    handled = 0
    for entity_id, year, lead, occ in pending:
        key = keys.annual_date_notice_key(entity_id, year, lead)
        with k.store.atomic():
            e = k.store.get(entity_id)
            if e is None or e["state"] != "active":
                continue
            if one(k.store, "notice", key) is not None:
                continue
            p = e["payload"]
            notifier.draft(k, text=_notice_text(p.get("label") or "", p.get("kind") or "", lead, occ),
                           priority="ordinary", title=(p.get("label") or "")[:200], notice_key=key,
                           topic=notifier.DATES_TOPIC, kind="tell",
                           evidence=[f"annual_date:{e['id']}"], now=now)
            handled += 1
    return handled


def withdraw_notices(k, entity_id, reason, now):
    """Withdraw unsent notices naming an annual date (evidence annual_date:<id>); returns how many withdrew."""
    evidence = f"annual_date:{entity_id}"
    removed = 0
    for n in k.store.query("notice", state=notifier.UNSENT):
        if evidence in (n["payload"].get("evidence") or ()):
            if notifier.withdraw(k, n["id"], reason=reason, now=now):
                removed += 1
    return removed
