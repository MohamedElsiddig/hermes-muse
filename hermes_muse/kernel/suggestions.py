"""Suggestions: soft commitments, described projects and subscriptions the user mentioned (or the patrol saw in a mail), confirmed before anything is created.

A suggestion payload is {kind, title, signal_ref, created, notified_at, outcome?, ...}: `kind` is commitment
(adds what, quote, due_at, due_kind) or project (adds name, summary, questions, weekday, hour); every stored text
is redacted and clipped. Natural keys are `suggest:commitment:<sha256(signal_ref)[:24]>` (one per signal) and
`suggest:project:<sha256(normalized name)[:24]>` (one per name forever; a tombstone blocks recreation), deduped
permanently. `add` never creates a commitment or goal; it returns None when the signal was forgotten, an explicit
commitment for the signal exists, a goal with the same normalized title exists (project), or PENDING_MAX pending
suggestions are waiting. The tick step `due` drafts one gated ordinary tell notice per pending un-notified
suggestion (key suggestion:<id>, evidence suggestion:<id>, topic muse-commitment-suggestion or muse-research,
deterministic redacted text) and marks notified_at even when the notice is withdrawn by preferences or
blocked_topics (invalid preferences fail the step first); non-pending suggestions have their unsent notices
withdrawn. `accept` (the user said yes) creates the commitment or goal + research metadata + files/BRIEF.md in
one transaction (duplicate commitment: dismissed with duplicate_of); `dismiss` (no) is permanent. `from_mail` (1.0.5) adds a subscription
suggestion found in a charge mail (source email, key per service name, price only proposed); `tracked` closes it when the user adds the subscription.
`routine` (1.0.20, kernel/routines.py) is a habit the code spotted in the user's own reminders ("make it repeat" with {what, repeat, due_at, timed,
times, day, weekday}, or "use this hour for reminders with no time" with {hour}); key per pattern, forever; yes makes the series or stores the hour.
"""
from datetime import date, datetime, time, timedelta

from ..content_io import DomainError, Files
from ..locks import file_lock
from . import commitments, goals, notifier, routines, subscriptions
from .common import clock_style, clock_text, one, one_line, patch, preferences
from .store import keys

KINDS = ("commitment", "project", "subscription", "routine")
PENDING_MAX = 3
WHAT_MAX, QUOTE_MAX = 300, 500
NAME_MAX, SUMMARY_MAX = 120, 1000
QUESTION_MAX, QUESTIONS_MAX = 200, 5
TITLE_MAX = 200
DEFAULT_HOUR = 9
RESEARCH_CRITERIA = "A research brief with cited sources, a summary and one concrete next step, saved in this goal's files."
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
COMMITMENT_FIELDS = ("what", "quote", "due_at", "due_kind", "timed")
PROJECT_FIELDS = ("name", "summary", "questions", "weekday", "hour")
BLANK = {"amount_minor": None, "currency": None}  # a price read from mail is not kept once the suggestion is over
SUBSCRIPTION_FIELDS = ("name", "amount_minor", "currency", "interval_count", "interval_unit", "next_date", "quote")


def text(value, field, limit, *, required=False):
    """Validated redacted text: stripped 1–limit characters (required) or None when empty."""
    return commitments.text(value, field, limit, required=required)


def _due(value):
    if value is None:
        return None
    if type(value) not in (int, float) or value != value or value in (float("inf"), float("-inf")):
        raise ValueError("due_at must be epoch seconds or None")
    return float(value)


def _normalized(name):
    return " ".join(str(name or "").casefold().split())


def _fields(kind, fields):
    """Validate one suggestion's fields before any write; returns its payload."""
    if not isinstance(fields, dict):
        raise ValueError("fields must be an object")
    if kind == "commitment":
        extra = sorted(set(fields) - set(COMMITMENT_FIELDS))
        if extra:
            raise ValueError(f"commitment.{extra[0]} is not a field; fields: {', '.join(COMMITMENT_FIELDS)}")
        if "what" not in fields:
            raise ValueError("commitment.what is required")
        what = text(fields["what"], "commitment.what", WHAT_MAX, required=True)
        quote = text(fields["quote"], "commitment.quote", QUOTE_MAX) if fields.get("quote") is not None else None
        due = _due(fields.get("due_at"))
        due_kind = fields.get("due_kind", "commitment")
        if due_kind not in commitments.KINDS:
            raise ValueError(f"commitment.due_kind must be one of {', '.join(commitments.KINDS)}")
        if due_kind == "reminder" and due is None:
            raise ValueError("a reminder needs due_at")
        return {"kind": "commitment", "title": what, "what": what, "quote": quote, "due_at": due, "due_kind": due_kind,
                "timed": fields.get("timed") is True and due is not None}
    if kind == "routine":  # built by kernel.routines from Store rows: {what, repeat, due_at, timed, times, day, weekday} or {hour}
        keep = ("what", "repeat", "due_at", "timed", "times", "day", "weekday") if "what" in fields else ("hour",)
        if set(fields) != set(keep):
            raise ValueError(f"routine fields must be: {', '.join(keep)}")
        return {"kind": "routine", **fields, "title": routines.title(fields)}
    if kind == "subscription":  # already validated by subscriptions.check (intake); only the redacted quote is kept here
        extra = sorted(set(fields) - set(SUBSCRIPTION_FIELDS))
        if extra:
            raise ValueError(f"subscription.{extra[0]} is not a field; fields: {', '.join(SUBSCRIPTION_FIELDS)}")
        return {"kind": "subscription", "title": fields["name"], **{f: fields[f] for f in SUBSCRIPTION_FIELDS[:-1]},
                "quote": text(fields.get("quote"), "subscription.quote", QUOTE_MAX, required=True)}
    extra = sorted(set(fields) - set(PROJECT_FIELDS))
    if extra:
        raise ValueError(f"project.{extra[0]} is not a field; fields: {', '.join(PROJECT_FIELDS)}")
    if "name" not in fields:
        raise ValueError("project.name is required")
    name = text(fields["name"], "project.name", NAME_MAX, required=True)
    if "summary" not in fields:
        raise ValueError("project.summary is required")
    summary = text(fields["summary"], "project.summary", SUMMARY_MAX, required=True)
    raw_questions = fields.get("questions", [])
    if not isinstance(raw_questions, list) or len(raw_questions) > QUESTIONS_MAX:
        raise ValueError(f"project.questions must be a list of at most {QUESTIONS_MAX} strings")
    questions = [text(q, f"project.questions[{i}]", QUESTION_MAX, required=True) for i, q in enumerate(raw_questions)]
    weekday = fields.get("weekday")
    if weekday is not None and (type(weekday) is not int or not 0 <= weekday <= 6):
        raise ValueError("project.weekday must be an integer 0-6 (Monday is 0)")
    hour = fields.get("hour")
    if hour is not None and (type(hour) is not int or not 0 <= hour <= 23):
        raise ValueError("project.hour must be an integer 0-23")
    return {"kind": "project", "title": name, "name": name, "summary": summary, "questions": questions,
            "weekday": weekday, "hour": hour}


def add(k, kind, signal_ref, *, fields, now):
    """Record one pending suggestion for a saved signal; None skips (forgotten, duplicate, cap) without error."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    signal_ref = str(signal_ref)
    payload = {**_fields(kind, fields), "signal_ref": signal_ref, "created": now, "notified_at": None}
    if kind == "routine":
        payload["signal_ref"] = None  # no message started it: the key is the pattern itself
    key = keys.suggestion_key(kind, payload["name"] if kind == "project" else signal_ref)
    with k.store.atomic():
        store = k.store
        if one(store, "tombstone", key):
            return None
        existing = one(store, "suggestion", key)
        if existing:
            return existing
        if kind != "routine" and (one(store, "tombstone", signal_ref) or one(store, "tombstone", "signal:" + signal_ref)):
            return None
        if kind == "commitment" and any(c["payload"].get("signal_ref") == signal_ref for c in store.query("commitment")):
            return None
        if kind == "project" and any(_normalized(g["payload"].get("title")) == _normalized(payload["name"])
                                     for g in store.query("goal")):
            return None
        if kind == "subscription":
            held = one(store, "subscription", keys.subscription_key(payload["name"], payload["currency"], payload["interval_count"], payload["interval_unit"]))
            if held and not held["payload"].get("forgotten"):
                return None
            if any(keys.subscription_key(s["payload"]["name"], s["payload"]["currency"], s["payload"]["interval_count"], s["payload"]["interval_unit"])
                   == keys.subscription_key(payload["name"], payload["currency"], payload["interval_count"], payload["interval_unit"])
                   for s in store.query("suggestion", state="pending") if s["payload"].get("kind") == "subscription" and s["payload"].get("source") != "email"):
                return None  # one pending suggestion per subscription, whichever message it came from
            if any(subscriptions.related(payload["name"], s["payload"].get("name") or "")
                   for s in store.query("suggestion", state="pending") if s["payload"].get("source") == "email"):
                return None
        if len(store.query("suggestion", state="pending")) >= PENDING_MAX:
            return None
        return store.create("suggestion", key, payload, now=now, reason="suggestion:add")


def every(p):
    """"month", "3 months", "week" ... for a subscription suggestion's text."""
    return p["interval_unit"] if p["interval_count"] == 1 else f"{p['interval_count']} {p['interval_unit']}s"


def reply_of(p):
    """How a plain-text route says the question can be answered (`notifier.REPLIES`): the buttons of a card, and the clarify of a chat, need no
    words; a subscription found in mail without a price needs a typed answer, so it has none."""
    if p.get("kind") == "routine":
        return None  # a card has Yes and No, a chat asks with choices: the offer never tells anyone to type a reply
    return None if p.get("source") == "email" and p.get("amount_minor") is None else "yes_price" if p.get("source") == "email" else "yes_no"


def notice_text(k, e):
    """Deterministic redacted notice text for one suggestion, clipped to notifier.TEXT_MAX."""
    p = e["payload"]
    if p.get("kind") == "commitment":
        what = one_line(p.get("what"), WHAT_MAX)
        quote = one_line(p.get("quote"), QUOTE_MAX) or what
        at = datetime.fromtimestamp(p["due_at"], k.tz()) if p.get("due_at") is not None else None
        when = f" on {at.strftime('%a')} {at.day} {at.strftime('%b')} at {clock_text(at, clock_style(k.home))}" if at else ""  # as a person would say it
        return f'You mentioned: "{quote}". Want me to remind you about "{what}"{when}?'[:notifier.TEXT_MAX]
    if p.get("kind") == "routine":
        return routines.notice_text(e, k.tz())[:notifier.TEXT_MAX]
    if p.get("source") == "email":
        name, seen = one_line(p.get("name"), NAME_MAX), f"every {every(p)}, next on {subscriptions._short(date.fromisoformat(p['next_date']))}"
        if p.get("amount_minor") is None:
            return f"Want me to track {name}? Your mail shows it renews {seen}. Tell me the amount and I'll add it."[:notifier.TEXT_MAX]
        return (f"Want me to track {name}? Your mail shows {subscriptions.money(p['amount_minor'], p['currency'])} {seen}. "
                f"Is that the right price?")[:notifier.TEXT_MAX]
    if p.get("kind") == "subscription":
        return (f"You mentioned {one_line(p.get('name'), NAME_MAX)} at {subscriptions.money(p['amount_minor'], p['currency'])} per {every(p)}. "
                f"Want me to track it and remind you before it renews?")[:notifier.TEXT_MAX]
    name = one_line(p.get("name"), NAME_MAX)
    summary = one_line(p.get("summary"), SUMMARY_MAX)
    weekday = p.get("weekday")
    if weekday is None:
        created = p.get("created")
        weekday = datetime.fromtimestamp(created if created is not None else e["state_since"], k.tz()).weekday()
    hour = p.get("hour")
    if hour is None:
        hour = DEFAULT_HOUR
    body = f"You mentioned {name}: {summary}"
    if summary and not summary.endswith((".", "!", "?")):
        body += "."
    return (body + f" Want a weekly research brief every {WEEKDAYS[weekday]} at {clock_text(time(hour), clock_style(k.home))} with cited sources and "
                   f"one next step?")[:notifier.TEXT_MAX]


def withdraw_notices(k, entity_id, reason, now):
    """Withdraw unsent notices naming a suggestion (evidence suggestion:<id>); returns how many withdrew."""
    evidence = f"suggestion:{entity_id}"
    removed = 0
    for n in k.store.query("notice", state=notifier.UNSENT):
        if evidence in (n["payload"].get("evidence") or ()):
            if notifier.withdraw(k, n["id"], reason=reason, now=now):
                removed += 1
    return removed


def _next_at(weekday, hour, now, tz):
    local = datetime.fromtimestamp(now, tz)
    candidate = local.replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(
        days=(weekday - local.weekday()) % 7)
    if candidate <= local:
        candidate += timedelta(days=7)
    return candidate.timestamp()


def _brief(payload, weekday, hour):
    text = (f"# {payload.get('name') or ''}\n\n{payload.get('summary') or ''}\n\n## Proposed schedule\n"
            f"Weekly on {WEEKDAYS[weekday]} at {hour:02d}:00 (profile time)\n")
    questions = payload.get("questions") or []
    if questions:
        text += "\n## Open questions\n" + "".join(f"- {q}\n" for q in questions)
    return text


def accept(k, id, *, now, mark=None):
    """Accept one pending suggestion: create its commitment or project goal (+ research metadata and BRIEF.md),
    or dismiss a duplicate commitment; replays and unknown/expired states behave like the records feedback path."""
    with file_lock(k.home / "muse" / "mutations.lock"):
        with k.store.atomic():
            e = k.store.get(id)
            if e is None or e["kind"] != "suggestion":
                raise KeyError(f"unknown suggestion {id!r}")
            if e["state"] == "accepted":
                return e
            if e["state"] == "dismissed" and e["payload"].get("reason") in ("duplicate_commitment", "duplicate_goal"):
                return e
            if e["state"] != "pending":
                raise ValueError(f"suggestion is {e['state']}, not pending")
            p, extra = e["payload"], dict(mark or {})
            if p.get("kind") == "commitment":
                existing = next((c for c in k.store.query("commitment")
                                 if c["payload"].get("signal_ref") == p.get("signal_ref")), None)
                if existing:
                    moved = patch(k.store, id, "dismissed", expect=("pending",), reason="suggestion:duplicate_commitment",
                                  payload={"outcome": "dismissed", "reason": "duplicate_commitment",
                                           "duplicate_of": existing["id"], **extra}, now=now)
                    withdraw_notices(k, id, "suggestion:duplicate_commitment", now)
                    return moved
                c = commitments.add(k, p["signal_ref"], kind=p.get("due_kind") or "commitment", what=p.get("what"),
                                    quote=p.get("quote"), due_at=p.get("due_at"), timed=bool(p.get("timed")), now=now)
                moved = patch(k.store, id, "accepted", expect=("pending",), reason="suggestion:accepted",
                              payload={"outcome": "accepted", "commitment_id": c["id"], **extra}, now=now)
                withdraw_notices(k, id, "suggestion:accepted", now)
                return moved
            if p.get("kind") == "routine":
                twin = routines.duplicate(k, p)
                if twin:  # the reminder became a series some other way meanwhile: no second one
                    moved = patch(k.store, id, "dismissed", expect=("pending",), reason="suggestion:duplicate_commitment",
                                  payload={"outcome": "dismissed", "reason": "duplicate_commitment", "duplicate_of": twin["id"], **extra}, now=now)
                    withdraw_notices(k, id, "suggestion:duplicate_commitment", now)
                    return moved
                moved = patch(k.store, id, "accepted", expect=("pending",), reason="suggestion:accepted",
                              payload={"outcome": "accepted", **routines.accept(k, e, now), **extra}, now=now)
                withdraw_notices(k, id, "suggestion:accepted", now)
                return moved
            if p.get("kind") == "subscription":
                if p.get("amount_minor") is None:  # only an email suggestion can lack one
                    raise ValueError("this one needs its amount: ask the user how much it costs, then use subscription_create with their own words as the quote")
                raw = {f: p[f] for f in ("name", "currency", "interval_count", "interval_unit", "next_date")}
                raw["amount"] = subscriptions.amount_text(p["amount_minor"], p["currency"])
                if p.get("source") == "email":  # found on a charge that is paid: if it was left unanswered past that date, roll on
                    cycle = {"anchor": p["next_date"], "anchor_day": date.fromisoformat(p["next_date"]).day,
                             **{f: p[f] for f in ("interval_count", "interval_unit")}}
                    raw["next_date"] = subscriptions.next_on_or_after(cycle, subscriptions.today_of(k, now) + timedelta(days=1)).isoformat()
                held = one(k.store, "subscription", keys.subscription_key(p["name"], p["currency"], p["interval_count"], p["interval_unit"]))
                if held and not held["payload"].get("forgotten"):
                    moved = patch(k.store, id, "dismissed", expect=("pending",), reason="suggestion:duplicate_subscription",
                                  payload={"outcome": "dismissed", "reason": "duplicate_subscription", "duplicate_of": held["id"], **extra}, now=now)
                    withdraw_notices(k, id, "suggestion:duplicate_subscription", now)
                    return moved
                made, _ = subscriptions.add(k, raw, source="suggestion", now=now)  # a forgotten row revives: this yes is the user's own
                moved = patch(k.store, id, "accepted", expect=("pending",), reason="suggestion:accepted",
                              payload={"outcome": "accepted", "subscription_id": made["id"], **extra}, now=now)
                withdraw_notices(k, id, "suggestion:accepted", now)
                return moved
            weekday = p.get("weekday")
            if weekday is None:
                created = p.get("created")
                weekday = datetime.fromtimestamp(created if created is not None else now, k.tz()).weekday()
            hour = p.get("hour")
            if hour is None:
                hour = DEFAULT_HOUR
            meta = {"weekday": weekday, "every_days": None, "hour": hour, "next_at": _next_at(weekday, hour, now, k.tz()),
                    "last_at": None, "last_due": None, "runs": 0, "tried_at": None}
            signal = one(k.store, "signal", p.get("signal_ref"))
            session_id = ((signal or {}).get("payload") or {}).get("session_id")
            result = goals.create(k, title=p.get("name"), criteria=RESEARCH_CRITERIA, by="user",
                                  session_id=session_id, extra={"research": meta}, now=now)
            slug = result["goal_id"]
            if result["result"] == "existing":
                found = goals.read(k.home, slug)
                if not found or not found[0].get("research"):
                    moved = patch(k.store, id, "dismissed", expect=("pending",), reason="suggestion:duplicate_goal",
                                  payload={"outcome": "dismissed", "reason": "duplicate_goal",
                                           "duplicate_of": slug, **extra}, now=now)
                    withdraw_notices(k, id, "suggestion:duplicate_goal", now)
                    return moved
            rel = f"{goals.ROOT}/{slug}/files/BRIEF.md"
            raw = _brief(p, weekday, hour).encode("utf-8")
            try:
                Files(k.home).replace(rel, raw, "absent")
            except DomainError as exc:
                if exc.code != "revision_conflict":
                    raise
            moved = patch(k.store, id, "accepted", expect=("pending",), reason="suggestion:accepted",
                          payload={"outcome": "accepted", "goal_id": slug, **extra}, now=now)
            withdraw_notices(k, id, "suggestion:accepted", now)
            return moved


def dismiss(k, id, reason, now, *, mark=None):
    """Dismiss one pending suggestion permanently; a replay of an already dismissed suggestion is a no-op."""
    with k.store.atomic():
        e = k.store.get(id)
        if e is None or e["kind"] != "suggestion":
            raise KeyError(f"unknown suggestion {id!r}")
        if e["state"] == "dismissed":
            return e
        if e["state"] != "pending":
            raise ValueError(f"suggestion is {e['state']}, not pending")
        moved = patch(k.store, id, "dismissed", expect=("pending",), reason=f"suggestion:{reason}",
                      payload={"outcome": "dismissed", "reason": str(reason)[:100], **BLANK, **dict(mark or {})}, now=now)
        withdraw_notices(k, id, f"suggestion:{reason}", now)
        if e["payload"].get("kind") == "routine":
            routines.dismissed(k, now)
        return moved


def _asked(prefs, e):
    """Whether the switches let this suggestion be asked about: subscription ones need `subscriptions`, mail-found ones `subscription_discovery` too."""
    p = e["payload"]
    if p.get("kind") == "routine":
        return prefs["routines"]
    return p.get("kind") != "subscription" or prefs["subscriptions"] and (p.get("source") != "email" or prefs["subscription_discovery"])


def from_mail(k, hint, ts, now):
    """One pending suggestion for a service a charge, receipt or renewal mail names (`hint` is subscriptions.capture's result, `ts` the
    mail's time): None unless it is new. Skipped when the user already tracks that service (any state), it was forgotten, asked about
    before (one ask per name, ever, whatever the answer), another mail suggestion is pending or PENDING_MAX are. The price, when the mail had one, is only proposed: the subscription gets it when the user says yes."""
    subscriptions.price_change(k, hint, now)  # a tracked service whose mail shows another price: one question, never a new suggestion
    at = hint["on"] if hint["on"] is not None else ts
    if at is None:
        return None
    today, day = subscriptions.today_of(k, now), datetime.fromtimestamp(at, k.tz()).date()
    try:
        subscriptions._day(day.isoformat(), today)
    except subscriptions.FieldError:
        return None
    rule = {"anchor": day.isoformat(), "anchor_day": day.day, **{f: hint[f] for f in ("interval_count", "interval_unit")}}
    name, key = hint["name"], keys.subscription_suggestion_key(hint["name"])
    with k.store.atomic():
        store = k.store
        if any(subscriptions.related(name, e["payload"].get("name") or "") for e in store.query("subscription") if not e["payload"].get("forgotten")):
            return None
        head = keys.subscription_head_key(name)
        if one(store, "tombstone", key) or head and one(store, "tombstone", head):
            return None
        if any(e["payload"].get("kind") == "subscription" and subscriptions.related(name, e["payload"].get("name") or "") for e in store.query("suggestion")):
            return None  # asked about before (any answer) or asked about now, under the same or a related name
        pending = store.query("suggestion", state="pending")
        if any(e["payload"].get("source") == "email" for e in pending) or len(pending) >= PENDING_MAX:
            return None
        payload = {"kind": "subscription", "source": "email", "title": name, "name": name, "interval_count": hint["interval_count"],
                   "interval_unit": hint["interval_unit"], "next_date": subscriptions.next_on_or_after(rule, today + timedelta(days=1)).isoformat(),  # a charge today is paid
                   "signal_ref": None, "created": now, "notified_at": None,
                   **{f: hint[f] for f in ("amount_minor", "currency") if f in hint}}
        return store.create("suggestion", key, payload, now=now, reason="suggestion:mail")


def awaiting_price(k, name, currency):
    """Whether a pending mail suggestion with no price is waiting for the user's answer under a name related to `name`, and `currency`
    (None: the profile's) is the profile's own, so a bare number can only mean that suggestion's price."""
    try:
        own = preferences(k.home)["subscription_currency"]
    except ValueError:
        return False
    return (currency or own) == own and any(r.get("source") == "email" and r.get("amount_minor") is None and subscriptions.related(name or "", r.get("name") or "")
                                            for r in live_pending(k))


def tracked(k, row, now):
    """A subscription was added by the user (chat, Dashboard or import): the pending mail suggestions that name it are answered, so
    nobody has to say yes twice. The caller holds the Store transaction."""
    for e in k.store.query("suggestion", state="pending"):
        p = e["payload"]
        if p.get("source") == "email" and subscriptions.related(row["payload"].get("name") or "", p.get("name") or "") \
                and (p.get("interval_unit"), p.get("interval_count")) in ((row["payload"].get("interval_unit"), row["payload"].get("interval_count")), (None, None)):
            patch(k.store, e["id"], "accepted", expect=("pending",), reason="suggestion:tracked",
                  payload={"outcome": "accepted", "subscription_id": row["id"]}, now=now)
            withdraw_notices(k, e["id"], "suggestion:tracked", now)


def live_pending(k):
    """Pending suggestions whose notice is live (drafted/scheduled/sending/sent), oldest first, at most PENDING_MAX.
    Read-only: hooks show these lines each user turn without changing any state."""
    rows = sorted(k.store.query("suggestion", state="pending"),
                  key=lambda e: (e["payload"].get("created") or 0, e["id"]))
    try:
        prefs = preferences(k.home)
    except ValueError:  # invalid preferences hold every notice anyway
        prefs = {"subscriptions": True, "subscription_discovery": True, "routines": True}
    out = []
    for e in rows:
        if not _asked(prefs, e):
            continue
        notice = one(k.store, "notice", keys.suggestion_notice_key(e["id"]))
        if notice is None or notice["state"] not in notifier.LIVE:
            continue
        p = e["payload"]
        row = {"id": e["id"], "kind": p.get("kind"), "title": p.get("title") or "", "created": p.get("created")}
        if p.get("kind") == "commitment":
            row.update({f: p.get(f) for f in ("what", "quote", "due_at", "due_kind")})
        elif p.get("kind") == "subscription":
            row.update({f: p.get(f) for f in (*SUBSCRIPTION_FIELDS, "source")})
        elif p.get("kind") == "routine":
            row.update({f: p.get(f) for f in ("what", "repeat", "due_at", "times", "hour")})
        else:
            row.update({f: p.get(f) for f in ("name", "summary", "questions", "weekday", "hour")})
        out.append(row)
        if len(out) >= PENDING_MAX:
            break
    return out


def due(k, now):
    """Tick step: draft one gated notice per pending un-notified suggestion and mark notified_at; withdraw the
    unsent notices of suggestions that are no longer pending. Invalid preferences raise before anything is marked."""
    pending = [e for e in k.store.query("suggestion", state="pending") if e["payload"].get("notified_at") is None]
    if pending:
        prefs = preferences(k.home)  # invalid metadata fails the step and leaves every suggestion unmarked
        pending = [e for e in pending if _asked(prefs, e)]  # off: no subscription (or no mail-found one) is asked about
    handled = 0
    for candidate in pending:
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            p = e["payload"]
            if e["state"] != "pending" or p.get("notified_at") is not None:
                continue
            topic = {"commitment": notifier.COMMITMENT_SUGGESTION_TOPIC, "routine": notifier.COMMITMENT_SUGGESTION_TOPIC, "subscription": notifier.SUBSCRIPTIONS_TOPIC}.get(p.get("kind"), notifier.RESEARCH_TOPIC)
            notifier.draft(k, text=notice_text(k, e), priority="ordinary", title=(p.get("title") or "Suggestion")[:TITLE_MAX],
                           notice_key=keys.suggestion_notice_key(e["id"]), topic=topic, kind="tell",
                           evidence=[f"suggestion:{e['id']}"], now=now, extra={"reply": reply_of(p)} if reply_of(p) else None)
            patch(k.store, e["id"], reason="suggestion:notified", payload={"notified_at": now}, now=now)
            handled += 1
    switched = None  # the routines switch, read once and only when a routine offer is pending
    for e in k.store.query("suggestion"):
        if e["state"] == "pending" and e["payload"].get("kind") == "routine" and switched is None:
            switched = preferences(k.home)["routines"]
        if e["state"] != "pending" or e["payload"].get("kind") == "routine" and switched is False:  # off: a routine question not sent yet is taken back
            withdraw_notices(k, e["id"], "suggestion_closed", now)
        if e["state"] == "expired" and (e["payload"].get("amount_minor") is not None or e["payload"].get("currency") is not None):
            patch(k.store, e["id"], reason="suggestion:blank", payload=BLANK, now=now)  # idempotent: only a row that still holds a price
    return handled
