"""Intake: private user turns become Signal entities; packets carry redacted head/tail excerpts only.

The host already selects user-surface sessions and redacts; excerpts are redacted again when handed
out because migrated v1 signals hold raw text. Disposing never requires reading the whole original.
"""
import re
from datetime import datetime

from ..host.sessions import EXCERPT, excerpt, redact, typed
from . import claims, commitments, dates, loops, people, subscriptions, suggestions
from .common import D, count_today, one, patch, preferences, work_days
from .sources import classify
from .store import signal_key

DISPOSITIONS = ("saved", "ignored", "context")
QUIET_WAKE_AFTER, QUIET_WAKES_PER_DAY = 300, 3
ACTIONS = ("add", "update", "done", "drop", "suggest")
COMMITMENT_FIELDS = ("action", "ref", "kind", "what", "quote", "due", *commitments.EXTRA_FIELDS)
PROJECT_FIELDS = ("name", "summary", "questions", "weekday", "hour")
SUBSCRIPTION_FIELDS = ("name", "amount", "currency", "interval_count", "interval_unit", "next_date", "quote")
DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ANNUAL_FIELDS = ("label", "month_day", "kind", "quote")
CLAIM_FIELDS = (*claims.LIMITS, "quote")
LOOP_ACTIONS = ("add", "resolve", "drop")
LOOP_FIELDS = ("action", "ref", "kind", "what", "quote", "counterparty", "due")
NOT_OWN = re.compile(r"forwarded message|original message|begin forwarded|转发的?邮件|原始邮件", re.I)
MAIL_FROM, MAIL_SENT = re.compile(r"[\s*]*From:"), re.compile(r"\b(?:Sent|Date):")
MONTH_DAY = re.compile(r"^(\d{2})-(\d{2})$")


def forgotten(store, key):
    """True when the user forgot this message."""
    return bool(one(store, "tombstone", key) or one(store, "tombstone", "signal:" + key))


REQUEUED = "parked_requeue"  # meta marker: the one-time D49 recovery has run


def requeue(k, now):
    """Tick step, once (meta marker): a signal parked by attempts that were all spent in packets no finished run answered
    (expired with no run, or its run failed or was abandoned) goes back to `new` with attempts reset (D49: attempts used
    to be counted at hand-out, so a provider outage parked messages no model ever saw). One a finished run left
    unanswered, a forgotten one, or one whose packets, runs or park event are gone (retention) stays parked."""
    if k.store.meta(REQUEUED):
        return 0
    runs = {}  # packet id -> the states of every run that took it (two runs can share one issued packet)
    for r in k.store.query("run"):
        if r["payload"].get("packet_id"):
            runs.setdefault(r["payload"]["packet_id"], []).append(r["state"])
    packets = {}
    for p in k.store.query("packet"):
        for i in p["payload"].get("items", ()):
            if i.get("kind") == "intake":
                packets.setdefault(i["ref"], []).append(p)

    def outage(p):
        states = runs.get(p["id"], [])
        return all(s in ("failed", "abandoned") for s in states) if states else p["state"] == "expired"
    due = [e for e in k.store.query("signal", state="parked")
           if (k.store.events(e["id"]) or [{}])[-1].get("reason") == "attempts" and not forgotten(k.store, e["natural_key"])
           and (spent := packets.get(e["natural_key"], [])) and len(spent) >= e["attempts"] and all(map(outage, spent))]
    with k.store.atomic():
        if k.store.meta(REQUEUED):  # another process ran it meanwhile
            return 0
        moved = [e["id"] for e in due if k.store.transition(e["id"], "new", state="parked", version=e["version"], reason="requeue:outage", now=now)]
        k.store.attempt(moved, now, reset=True)
        k.store.set_meta(REQUEUED, {"at": now, "requeued": len(moved)})
    return len(moved)


def capture(k, now):
    """Store new user turns since the intake watermark; returns how many were new."""
    store = k.store
    since = store.meta("intake_since")
    if since is None:
        migration = store.meta("migration")
        since = migration["at"] if migration else now - D
    turns = k.adapter.sessions.user_turns(since)
    skipped = getattr(turns, "skipped", 0)  # per call (host Turns); a plain list has none
    if skipped:  # the watermark moves past a message that failed to parse: count it so Health can say so
        with store.atomic():
            store.set_meta("capture_skipped", [*[r for r in store.meta("capture_skipped", []) if r[0] > now - 7 * D], [now, skipped]])
    new = 0
    for turn in turns:
        if classify(turn.get("source")) != "user":
            continue
        key = signal_key(turn["session_id"], turn["ref"])
        if forgotten(store, key):
            continue
        e = store.create("signal", key, {
            "session_id": turn["session_id"], "source": turn.get("source"), "created": turn["at"],
            "excerpt": turn["text"], "chars": turn["chars"], "attachment": turn["attachment"],
            "pointer": {"ref": turn["ref"]}}, now=now)
        new += not e["existing"]
    if turns:  # equal timestamps cut by the host page limit are read again; create() dedupes them
        store.set_meta("intake_since", turns[-1]["at"] - 1e-6)
    return new


def item(e):
    p = e["payload"]
    own = typed(p.get("excerpt", ""))
    if own != p.get("excerpt", ""):  # stored before the host reader dropped Hermes' appended sections
        p = {**p, "excerpt": own, "chars": len(own), "attachment": False, "truncated": False}
    pointer = p.get("pointer") or {}
    return {"kind": "intake", "ref": e["natural_key"], "at": p.get("created"), "source": p.get("source"),
            "chars": p.get("chars") or len(p.get("excerpt", "")),
            "attachment": bool(p.get("attachment") or p.get("truncated") or (p.get("chars") or 0) > EXCERPT),
            "attempt": e["attempts"] + 1, "excerpt": excerpt(redact(p.get("excerpt", ""))),
            "pointer": pointer.get("ref") or pointer.get("turn_id")}


QUOTE_FIX = "copy a contiguous phrase of the user's own words exactly as in the excerpt, not quoted or forwarded text; shorter is fine"
FIX = {"quote_not_own_words": QUOTE_FIX, "value_too_short": "the value needs at least 3 characters",
       "value_not_in_quote": "the quote must contain the value: copy the user's phrase that states it"}


NO_DUE = ("commitment.due is required for a reminder: if the user gave no date, use action=add without kind=reminder, "
          "action=suggest, or an open_loop")


def _norm(text):
    return " ".join(str(text or "").casefold().split())


def _check_quote(signal, quote, field="commitment.quote"):
    excerpt_text = redact((signal or {}).get("payload", {}).get("excerpt") or "")
    if not quote or _norm(quote) not in _norm(excerpt_text):
        raise ValueError(f"{field} must be text from the message excerpt: " + QUOTE_FIX)


def own_words(excerpt, quote):
    """Whether `quote` is the user's own contiguous words in `excerpt` (redacted and folded; not quoted, cut or forwarded text)."""
    return bool(quote) and any(_norm(quote) in _norm(redact(block)) for block in _own_blocks(excerpt or ""))


def _own_blocks(text):
    """The unbroken runs of the user's own lines: ">" lines and the excerpt's cut break a run, and nothing from a
    forwarded or replied mail header on is the user's."""
    lines, blocks = text.splitlines(), [[]]
    for n, line in enumerate(lines):
        if NOT_OWN.search(line) or (MAIL_FROM.match(line) and any(map(MAIL_SENT.search, lines[n:n + 4]))):
            break
        if line.lstrip().startswith((">", "…[")):
            blocks.append([])
        else:
            blocks[-1].append(line)
    return ["\n".join(block) for block in blocks]


def _prepare_claim(signal, raw):
    """Validate one claim object before any write: its values, or a reason code when the quote does not carry it (not
    the user's own words, or without the value). A reworded claim is dropped, never holding up its message."""
    if not isinstance(raw, dict):
        raise ValueError("claim must be an object")
    extra = sorted(set(raw) - set(CLAIM_FIELDS))
    if extra:
        raise ValueError(f"claim.{extra[0]} is not a field; fields: {', '.join(CLAIM_FIELDS)}")
    values = claims.validated(raw)
    quote = commitments.text(raw.get("quote"), "claim.quote", commitments.QUOTE_MAX, required=True)
    # shortcut: pasted text without a ">" mark reads as the user's own; mark pasted blocks when the host reports them
    if not any(_norm(quote) in _norm(redact(block)) for block in _own_blocks(signal["payload"].get("excerpt") or "")):
        return "quote_not_own_words"
    if claims.short(values["value"]):
        return "value_too_short"
    if people.fold(values["value"]) not in people.fold(quote):
        return "value_not_in_quote"
    return {**values, "quote": quote}


def _prepare_loop(k, signal, raw, allowed, now):
    """Validate one open_loop object before any write: (action, values), or a reason code when the quote is not the
    user's own words (the message is still disposed)."""
    if not isinstance(raw, dict):
        raise ValueError("open_loop must be an object")
    extra = sorted(set(raw) - set(LOOP_FIELDS))
    if extra:
        raise ValueError(f"open_loop.{extra[0]} is not a field; fields: {', '.join(LOOP_FIELDS)}")
    action = raw.get("action", "add")
    if action not in LOOP_ACTIONS:
        raise ValueError(f"open_loop.action must be one of {', '.join(LOOP_ACTIONS)}")
    if action != "add":
        ref = raw.get("ref")
        refused = ValueError(f"open_loop.{action} takes only action and a ref from context.open_loops")
        if set(raw) != {"action", "ref"} or not isinstance(ref, str):
            raise refused
        if allowed is not None and ref not in allowed:
            # a loop closed or forgotten since the packet was built has left its context: refused on apply, not an error
            e = k.store.get(ref)
            if not (e and e["kind"] == "open_loop" and e["state"] not in loops.OPEN):
                raise refused
        return action, {"ref": ref}
    if "ref" in raw:
        raise ValueError("open_loop.ref is not allowed for add")
    if raw.get("kind") not in loops.KINDS:
        raise ValueError(f"open_loop.kind must be one of {', '.join(loops.KINDS)}")
    quote = commitments.text(raw.get("quote"), "open_loop.quote", loops.QUOTE_MAX, required=True)
    values = {"kind": raw["kind"], "quote": quote,
              "what": commitments.text(raw.get("what"), "open_loop.what", loops.WHAT_MAX, required=True),
              "counterparty": None if raw.get("counterparty") is None
              else commitments.text(raw["counterparty"], "open_loop.counterparty", loops.WHO_MAX),
              "due_at": _parse_due(k, raw["due"], now, "open_loop.due") if "due" in raw else None}
    if values["kind"] == "pre_event" and values["due_at"] is None:
        raise ValueError("open_loop.due is required for a pre_event: if the user gave no time, use kind follow_up or waiting_on instead")
    if not any(_norm(quote) in _norm(redact(block)) for block in _own_blocks(signal["payload"].get("excerpt") or "")):
        return "quote_not_own_words"
    return action, values


def _apply_loop(k, signal, action, values, now):
    """The reason nothing was written, else None."""
    if action == "add":
        return loops.add(k, signal["natural_key"], **values, now=now)[1]
    try:
        loops.close(k, values["ref"], "resolved" if action == "resolve" else "dropped", now)
    except (KeyError, ValueError):  # forgotten, unknown or already closed the other way
        return "not_open"


def _prepare_annual_date(signal, raw):
    """Validate one annual_date object before any write; returns its validated fields."""
    if not isinstance(raw, dict):
        raise ValueError("annual_date must be an object")
    extra = sorted(set(raw) - set(ANNUAL_FIELDS))
    if extra:
        raise ValueError(f"annual_date.{extra[0]} is not a field; fields: {', '.join(ANNUAL_FIELDS)}")
    if "label" not in raw:
        raise ValueError("annual_date.label is required")
    label = dates.text(raw["label"], "annual_date.label", dates.LABEL_MAX, required=True)
    if "month_day" not in raw:
        raise ValueError("annual_date.month_day is required")
    md = raw["month_day"]
    match = MONTH_DAY.match(md) if isinstance(md, str) else None
    if not match:
        raise ValueError("annual_date.month_day must be MM-DD with a real calendar date (Feb 29 allowed)")
    month, day = int(match.group(1)), int(match.group(2))
    try:
        datetime(2024, month, day)
    except ValueError:
        raise ValueError("annual_date.month_day must be MM-DD with a real calendar date (Feb 29 allowed)") from None
    if "kind" not in raw:
        raise ValueError("annual_date.kind is required")
    kind = raw["kind"]
    if kind not in dates.KINDS:
        raise ValueError(f"annual_date.kind must be one of {', '.join(dates.KINDS)}")
    quote = dates.text(raw["quote"], "annual_date.quote", dates.QUOTE_MAX) if "quote" in raw else None
    if quote is not None:
        _check_quote(signal, quote, "annual_date.quote")
    return {"label": label, "month": month, "day": day, "kind": kind, "quote": quote}


def _prepare_project(signal, raw):
    """Validate one project object before any write; returns its validated fields."""
    if not isinstance(raw, dict):
        raise ValueError("project must be an object")
    extra = sorted(set(raw) - set(PROJECT_FIELDS))
    if extra:
        raise ValueError(f"project.{extra[0]} is not a field; fields: {', '.join(PROJECT_FIELDS)}")
    if "name" not in raw:
        raise ValueError("project.name is required")
    name = suggestions.text(raw["name"], "project.name", suggestions.NAME_MAX, required=True)
    if "summary" not in raw:
        raise ValueError("project.summary is required")
    summary = suggestions.text(raw["summary"], "project.summary", suggestions.SUMMARY_MAX, required=True)
    questions = []
    if "questions" in raw:
        items = raw["questions"]
        if not isinstance(items, list) or len(items) > suggestions.QUESTIONS_MAX:
            raise ValueError(f"project.questions must be a list of at most {suggestions.QUESTIONS_MAX} strings")
        for i, q in enumerate(items):
            questions.append(suggestions.text(q, f"project.questions[{i}]", suggestions.QUESTION_MAX, required=True))
    weekday = raw.get("weekday")
    if weekday is not None and (type(weekday) is not int or not 0 <= weekday <= 6):
        raise ValueError("project.weekday must be an integer 0-6 (Monday is 0)")
    hour = raw.get("hour")
    if hour is not None and (type(hour) is not int or not 0 <= hour <= 23):
        raise ValueError("project.hour must be an integer 0-23")
    return {"name": name, "summary": summary, "questions": questions, "weekday": weekday, "hour": hour}


def _parse_due(k, value, now, field="commitment.due", late=False):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO 8601 date or time")
    if len(value) > 40:
        raise ValueError(f"{field} must be 1–40 characters of ISO 8601")
    raw = value.strip()
    if not raw:
        raise ValueError(f"{field} must be 1–40 characters of ISO 8601")
    try:
        if DATE_ONLY.match(raw):
            day = datetime.strptime(raw, "%Y-%m-%d")
            at = day.replace(hour=9, tzinfo=k.tz())
        elif "T" in raw or " " in raw:
            at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if at.tzinfo is None:
                at = at.replace(tzinfo=k.tz())
        else:
            raise ValueError("basic or week ISO forms are not accepted")
    except ValueError:
        raise ValueError(f"{field} {value!r} is not an ISO 8601 date or time, for example 2026-12-27T09:00 (profile time) or 2026-12-27") from None
    ts = at.timestamp()
    if late and ts < now - D:
        return None  # a late message's time has passed: the caller files it without one and says so
    if not now - D <= ts <= now + 365 * D:
        raise ValueError(f"{field} must be between yesterday and one year from now")
    return ts


def _prepare(k, signal, raw, allowed, now):
    """Validate one commitment action before any write; returns (action, values)."""
    if not isinstance(raw, dict):
        raise ValueError("commitment must be an object")
    extra = sorted(set(raw) - set(COMMITMENT_FIELDS))
    if extra:
        raise ValueError(f"commitment.{extra[0]} is not a field; fields: {', '.join(COMMITMENT_FIELDS)}")
    action = raw.get("action")
    if action not in ACTIONS:
        raise ValueError(f"commitment.action must be one of {', '.join(ACTIONS)}")
    ref = raw.get("ref")
    if ref is not None:
        if not isinstance(ref, str) or not ref.strip() or len(ref) > 200:
            raise ValueError("commitment.ref must be an id from context.open_commitments")
        ref = ref.strip()
    if action in ("add", "suggest"):
        if ref is not None:
            raise ValueError(f"commitment.ref is not allowed for {action}")
        kind = raw.get("kind", "commitment")
        if kind not in commitments.KINDS:
            raise ValueError(f"commitment.kind must be one of {', '.join(commitments.KINDS)}")
        if "what" not in raw:
            raise ValueError(f"commitment.what is required for {action}")
        what = commitments.text(raw["what"], "commitment.what", commitments.WHAT_MAX, required=True)
        what = commitments.clean_title(what)
        quote = commitments.text(raw["quote"], "commitment.quote", commitments.QUOTE_MAX) if "quote" in raw else None
        if quote is not None:
            _check_quote(signal, quote)
        late = (signal["payload"].get("created") or now) < now - D  # e.g. requeued after an outage (D49)
        given = _parse_due(k, raw["due"], now, late=late) if "due" in raw else None
        passed = "due" in raw and given is None
        due, timed = commitments.settle(given, None if passed else raw.get("due"), k.tz(),
                                        signal["payload"].get("excerpt"), commitments.learned_hour(k))
        if passed and kind == "reminder":
            kind = "commitment"  # filed without the reminder its time no longer allows
        if kind == "reminder" and due is None:
            raise ValueError(NO_DUE)
        values = {"kind": kind, "what": what, "quote": quote, "due_at": due, "timed": timed,
                  "extra": {}, "prepare_refused": None, "due_passed": passed}
        if not passed and any(raw.get(f) is not None for f in commitments.EXTRA_FIELDS):
            if action == "suggest":
                raise ValueError(f"commitment.{next(f for f in commitments.EXTRA_FIELDS if raw.get(f) is not None)} is not allowed for suggest")
            values["extra"] = commitments.extras(raw, due, k.tz(), work_days(k.home))
            if "repeat" in values["extra"] and not quote:
                raise ValueError("commitment.repeat needs the user's words in quote")
            if "prepare" in values["extra"] and not own_words(signal["payload"].get("excerpt"), values["extra"]["prepare"]):
                values["extra"] = {f: v for f, v in values["extra"].items() if f not in ("prepare", "output")}
                values["prepare_refused"] = "quote_not_own_words"  # the commitment stays, without the instruction
        return action, values
    if ref is None:
        raise ValueError(f"commitment.ref is required for {action}")
    if allowed is not None and ref not in allowed:
        raise ValueError(f"commitment.ref {ref!r} is not in context.open_commitments")
    entity = k.store.get(ref)
    if entity is None or entity["kind"] != "commitment":
        raise ValueError(f"commitment.ref {ref!r} is not a known commitment")
    if action == "update":
        if not any(f in raw for f in ("kind", "what", "quote", "due", *commitments.EXTRA_FIELDS)):
            raise ValueError("commitment update needs one of kind, what, quote, due, prepare, repeat or output")
        if entity["state"] != "open":
            raise ValueError(f"commitment is {entity['state']}, not open")
        p = entity["payload"]
        kind = p.get("kind", "commitment")
        if "kind" in raw:
            kind = raw["kind"]
            if kind not in commitments.KINDS:
                raise ValueError(f"commitment.kind must be one of {', '.join(commitments.KINDS)}")
        what = commitments.text(raw["what"], "commitment.what", commitments.WHAT_MAX, required=True) if "what" in raw else None
        what = commitments.clean_title(what) if what else what
        quote = commitments.text(raw["quote"], "commitment.quote", commitments.QUOTE_MAX) if "quote" in raw else commitments.UNSET
        if quote is not commitments.UNSET and quote is not None:
            # a repeat is the user's words in this message, checked below; any other quote is checked against its own message
            _check_quote(signal if raw.get("repeat") not in (None, "none") else one(k.store, "signal", p.get("signal_ref")), quote)
        given = _parse_due(k, raw["due"], now, late=(signal["payload"].get("created") or now) < now - D) if "due" in raw else None
        passed = "due" in raw and given is None  # a late message's passed time leaves the due as it was
        due, timed = commitments.settle(given, raw["due"], k.tz(), signal["payload"].get("excerpt"), commitments.learned_hour(k)) \
            if "due" in raw and not passed else (commitments.UNSET, False)
        resulting_due = p.get("due_at") if due is commitments.UNSET else due
        if kind == "reminder" and resulting_due is None:
            raise ValueError(NO_DUE)
        extra = {f: raw[f] for f in commitments.EXTRA_FIELDS if raw.get(f) is not None}
        refused = None
        if extra.get("repeat") not in (None, "none"):  # as for add: a series needs the user's words
            if quote is commitments.UNSET or not quote:
                raise ValueError("commitment.repeat needs the user's words in quote")
            _check_quote(signal, quote)
        if extra:
            commitments.extras_update(k, p, resulting_due, *(extra.get(f, commitments.UNSET) for f in ("prepare", "repeat")),
                                      extra.get("every_days"), extra.get("output", commitments.UNSET))  # validate before any write
            if "prepare" in extra and not own_words(signal["payload"].get("excerpt"), commitments.text(extra["prepare"], "commitment.prepare", commitments.PREPARE_MAX)):
                extra = {f: v for f, v in extra.items() if f not in ("prepare", "output")}
                refused = "quote_not_own_words"
        return "update", {"ref": ref, "kind": kind, "what": what, "quote": quote, "due_at": due,
                          "timed": timed, "extra": extra, "prepare_refused": refused, "due_passed": passed}
    if any(f in raw for f in ("kind", "what", "quote", "due", *commitments.EXTRA_FIELDS)):
        raise ValueError(f"commitment.{action} accepts only action and ref")
    target = "done" if action == "done" else "dropped"
    if entity["state"] == target:
        return action, {"ref": ref, "noop": True}
    if entity["state"] != "open":
        raise ValueError(f"commitment is {entity['state']}, not open")
    return action, {"ref": ref, "noop": False}


def _apply(k, signal, action, values, now, replayed=False):
    if action == "suggest":
        return suggestions.add(k, "commitment", signal["natural_key"],
                               fields={"what": values["what"], "quote": values["quote"],
                                       "due_at": values["due_at"], "due_kind": values["kind"],
                                       "timed": values["timed"]}, now=now)
    if action == "add":
        return commitments.add(k, signal["natural_key"], kind=values["kind"], what=values["what"],
                               quote=values["quote"], due_at=values["due_at"], timed=values["timed"],
                               extra=values["extra"] or None, now=now)
    if action in ("done", "drop"):
        if values.get("noop") or (replayed and (k.store.get(values["ref"]) or {}).get("payload", {}).get("repeat")):
            return k.store.get(values["ref"])  # a replay must not advance a series a second time
        return commitments.close(k, values["ref"], "done" if action == "done" else "dropped", now)
    e = k.store.get(values["ref"])
    if e is None or e["kind"] != "commitment":
        raise ValueError(f"commitment.ref {values['ref']!r} is not a known commitment")
    if e["state"] != "open":
        raise ValueError(f"commitment is {e['state']}, not open")
    if replayed:
        return e  # a repeated submit of a disposed signal must not re-apply stale changes
    p = e["payload"]
    changed = (values["kind"] != p.get("kind", "commitment")
               or (values["what"] is not None and values["what"] != p.get("what"))
               or (values["quote"] is not commitments.UNSET and values["quote"] != p.get("quote"))
               or (values["due_at"] is not commitments.UNSET and values["due_at"] != p.get("due_at")))
    extra = values.get("extra") or {}
    if not changed and not extra:
        if not replayed and values["due_at"] is not commitments.UNSET and p.get("reminded_at") is not None:
            return commitments.update(k, e["id"], kind=values["kind"], what=values["what"], quote=values["quote"],
                                      due_at=values["due_at"], timed=values["timed"], now=now)
        return e
    return commitments.update(k, e["id"], kind=values["kind"], what=values["what"], quote=values["quote"],
                              due_at=values["due_at"], timed=values["timed"], now=now,
                              **{f: extra[f] for f in commitments.EXTRA_FIELDS if f in extra})


def _prepare_subscription(k, signal, raw, now):
    """Validate one subscription object before any write: its quote is the user's own words and holds the amount. Returns the
    suggestion fields, or the reason it is left out (no renewal date was said, or the switch is off); errors name their field."""
    if not isinstance(raw, dict):
        raise ValueError("subscription must be an object")
    extra = sorted(set(raw) - set(SUBSCRIPTION_FIELDS))
    if extra:
        raise ValueError(f"subscription.{extra[0]} is not a field; fields: {', '.join(SUBSCRIPTION_FIELDS)}")
    for f in ("name", "amount", "interval_count", "interval_unit", "quote"):
        if raw.get(f) in (None, ""):
            raise ValueError(f"subscription.{f} is required")
    quote = dates.text(raw["quote"], "subscription.quote", suggestions.QUOTE_MAX, required=True)
    if not own_words((signal or {}).get("payload", {}).get("excerpt"), quote):
        raise ValueError("subscription.quote must be the user's own words from the excerpt")
    if not subscriptions.amount_in(quote, raw["amount"]):
        raise ValueError("subscription.amount must be a number written in subscription.quote")
    if not preferences(k.home)["subscriptions"]:
        return "subscriptions_off"
    if not raw.get("next_date"):
        return "no_date"  # shortcut: a date the user did not say is never guessed; the in-turn offer asks for it, upgrade if intake should ask too
    own = {f: v for f, v in raw.items() if f != "quote"}
    try:
        p = subscriptions.check(own, subscriptions.today_of(k, now), None if "currency" in own else preferences(k.home)["subscription_currency"])
    except subscriptions.FieldError as exc:
        raise ValueError(f"subscription.{exc.field}: {exc}") from None
    return {"name": p["name"], "amount_minor": p["amount_minor"], "currency": p["currency"], "interval_count": p["interval_count"],
            "interval_unit": p["interval_unit"], "next_date": p["anchor"], "quote": quote}


def _apply_subscription(k, signal, values, now):
    return suggestions.add(k, "subscription", signal["natural_key"], fields=values, now=now)


def _apply_project(k, signal, values, now):
    return suggestions.add(k, "project", signal["natural_key"], fields=values, now=now)


def _apply_annual(k, signal, values, now):
    return dates.add(k, signal["natural_key"], label=values["label"], month=values["month"], day=values["day"],
                     kind=values["kind"], quote=values["quote"], now=now)


def dispose(k, ref, disposition, facts=(), goal_hint=None, now=None, commitment=None, allowed=None, annual_date=None,
            project=None, claim=None, open_loop=None, allowed_loops=None, subscription=None):
    """saved / ignored / context; idempotent. A saved item may carry one commitment action (add, suggest, or update/done/drop
    on an id from the packet's context.open_commitments), one annual_date (label, month_day, kind, optional quote), or
    one project (name, summary, optional questions, weekday, hour), validated before any write and applied with the
    disposal; and one claim (subject, predicate, value, quote), never applied again on a replay. A claim whose quote
    does not carry it is left out and named in the returned `claim_refused`. One open_loop (add, or resolve/drop an id
    from context.open_loops) likewise; one that writes nothing is named in `loop_refused`, and a message that also has a
    commitment, annual_date or project is theirs, not a loop. A goal_hint naming an open goal records it as progress (activity, next check) and notifies nobody;
    assignments are started only by the patrol."""
    if disposition not in DISPOSITIONS:
        raise ValueError(f"disposition must be one of {', '.join(DISPOSITIONS)}")
    if commitment is not None and disposition != "saved":
        raise ValueError("commitment is allowed only with disposition=saved")
    if annual_date is not None and disposition != "saved":
        raise ValueError("annual_date is allowed only with disposition=saved")
    if project is not None and disposition != "saved":
        raise ValueError("project is allowed only with disposition=saved")
    if subscription is not None and disposition != "saved":
        raise ValueError("subscription is allowed only with disposition=saved")
    if claim is not None and disposition != "saved":
        raise ValueError("claim is allowed only with disposition=saved")
    if open_loop is not None and disposition != "saved":
        raise ValueError("open_loop is allowed only with disposition=saved")
    facts = [str(f).strip()[:1000] for f in facts or () if str(f).strip()][:20]
    replayed = False
    moved = None
    loop_refused = None
    noted = {}
    with k.store.atomic():
        e = one(k.store, "signal", ref)
        if e is None:
            raise KeyError(f"unknown signal {ref!r}")
        action, values = (None, None)
        if commitment is not None:
            allowed_ids = None if allowed is None else {str(x) for x in allowed}
            action, values = _prepare(k, e, commitment, allowed_ids, now)
            if action == "suggest" and (k.store.meta("reminder_offers") or {}).get(e["natural_key"]):
                # the live turn already asked about this message: a hedge is not asked again; an explicit add is kept
                action, noted = None, {"commitment": "skipped", "commitment_reason": "offered_in_turn"}
        project_values = _prepare_project(e, project) if project is not None else None
        subscription_values = _prepare_subscription(k, e, subscription, now) if subscription is not None else None
        if isinstance(subscription_values, str):
            noted.update(subscription="skipped", subscription_reason=subscription_values)
            subscription_values = None
        elif subscription_values is not None and (k.store.meta("subscription_offers") or {}).get(e["natural_key"]):
            noted.update(subscription="skipped", subscription_reason="offered_in_turn")  # the live turn already asked about this message
            subscription_values = None
        annual_values = _prepare_annual_date(e, annual_date) if annual_date is not None else None
        owner = dates.goal_of(k, annual_values["label"], ("active", "waiting")) if annual_values and annual_values["kind"] == "deadline" else None
        if owner:
            # the goal owns its deadline (as with open loops); the note names the goal so the reply can say it was set there
            noted.update(annual_date="skipped", annual_date_reason="goal_deadline", annual_date_goal=redact(str(owner["payload"].get("title") or ""))[:120])
            annual_values = None
        claim_values = _prepare_claim(e, claim) if claim is not None else None
        loop_values = (None if open_loop is None else _prepare_loop(
            k, e, open_loop, None if allowed_loops is None else set(allowed_loops), now))
        replayed = e["state"] == "disposed"
        if replayed:
            if action:
                _apply(k, e, action, values, now, replayed=True)
            if project_values is not None:
                _apply_project(k, e, project_values, now)
            if subscription_values is not None:
                _apply_subscription(k, e, subscription_values, now)
            if annual_values is not None:
                _apply_annual(k, e, annual_values, now)
        else:
            moved = patch(k.store, e["id"], "disposed", expect=("new", "parked"), reason=f"intake:{disposition}",
                          payload={"disposition": disposition, "facts": facts, "goal_hint": goal_hint}, now=now)
            if action:
                made = _apply(k, e, action, values, now)
                if action == "add" and made.get("existing") and made["payload"].get("origin") == "chat":
                    noted = {"commitment": "existing"}  # made in the live turn; nothing new to add
                if values.get("prepare_refused"):
                    noted["prepare"], noted["prepare_reason"] = "refused", values["prepare_refused"]
                if values.get("due_passed"):
                    noted["due"] = "passed: the message is late and the time it asked for is over, so no reminder was set for it"
            if project_values is not None:
                _apply_project(k, e, project_values, now)
            if subscription_values is not None:
                _apply_subscription(k, e, subscription_values, now)
            if annual_values is not None:
                _apply_annual(k, e, annual_values, now)
            if isinstance(claim_values, dict):
                claims.assert_(k, claim_values, e["natural_key"], e["payload"].get("created") or now, now)
            if isinstance(loop_values, str):
                loop_refused = loop_values
            elif loop_values:
                owned = loop_values[0] == "add" and (commitment or annual_date or project or subscription)
                loop_refused = "tracked_elsewhere" if owned else _apply_loop(k, e, *loop_values, now)
    refused = {"claim_refused": claim_values, "claim_fix": FIX[claim_values]} if isinstance(claim_values, str) else {}
    refused.update({f"note_{f}": v for f, v in noted.items()})
    if loop_refused:
        refused["loop_refused"] = loop_refused
        if loop_refused in FIX:
            refused["loop_fix"] = FIX[loop_refused]
    if replayed:
        return {**e, **refused}
    if goal_hint and goal_hint != "new":
        from . import goals
        goals.touch_if_open(k, goal_hint, now, "; ".join(facts)[:1000] or None)
    return {**(moved or one(k.store, "signal", ref)), **refused}


def captured_sources(store, since):
    """Session sources of signals stored since `since` (for the host probe signal_purity)."""
    return sorted({e["payload"].get("source") for e in store.query("signal", since=since) if e["payload"].get("source")})


def quiet_wake(k, last_turn_at, now):
    """True (and counted) when the user went quiet 5 min after a turn, signals wait, and < 3 such wakes today."""
    if now - last_turn_at < QUIET_WAKE_AFTER or not k.store.query("signal", state="new", limit=1):
        return False
    return count_today(k.store, "quiet_wakes", now, k.tz(), QUIET_WAKES_PER_DAY)
