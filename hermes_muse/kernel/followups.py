"""Follow-ups (R14): one list over the things that wait on the user. The Store kinds stay separate; `SOURCES` maps a row's kind
to its provider. A row is {ref, kind, title, when, state, verbs}; for the Store kinds the ref is the entity id (`commitment:<hex>`),
for the meta kinds `<kind>:<hash>`, and `kind` is the ref's prefix. Every provider call takes the whole ref (`act(k, ref, ...)`,
never the part after the prefix); touch and reviews strip their own `<kind>:` with `touch.hash_of`.

Each provider is `items(k, now) -> [row]`, `act(k, ref, verb, now) -> result` (verb done, snooze or drop) and `undo(k, ref, now)
-> result`. A verb a kind does not offer raises ValueError, an unknown ref KeyError. `act` writes its undo snapshot in the same
transaction as the change (`payload.undo = {at, verb, prior}`, `meta.<name>[h].undo` for meta items); the snapshot is `prior`, the
fields to put back, and `undo` refuses after UNDO seconds. `reopen` below is the only writer of the Undo edges. A result is
{result, ref, verb, state, title, until (a snooze's new time), undo_until (epoch the Undo works to, absent when none)}; `act` and
`undo` here fill what a meta provider leaves out (`_full`), so every kind answers in that shape.
The commitment, open_loop, annual_date and suggestion providers are here; touch, reviews and dated fill their own modules.

Numbered replies: `parse` reads a whole-message "1 done, 2 snooze" and `reply` applies it to the refs a brief listed
(`payload.followups`, in number order).
"""
import json
import logging
import re
import sqlite3
from datetime import datetime, time, timedelta
from typing import Callable, NamedTuple

from ..calendar import local_boundary
from ..host.sessions import redact
from . import commitments, dated, dates, loops, notifier, reviews, subscriptions, suggestions, touch
from .common import D, clip, clock_style, clock_text, opening, patch, preferences
from .store import keys

log = logging.getLogger(__name__)
UNDO = 600  # seconds after a Done, Drop, Snooze or Stop in which Undo works
VERBS = ("done", "snooze", "drop", "undo")
WINDOW, DATE_WINDOW, TITLE_MAX, SHOWN = 7 * D, 14 * D, 120, 80  # SHOWN: a title in a chat line
# kind -> (state Undo returns to, states it may come from)
REOPEN = {"commitment": ("open", ("done", "dropped")), "annual_date": ("active", ("removed",))}
OFFERED = {"commitment": ("done", "snooze", "drop"), "open_loop": ("done", "snooze", "drop"),
           "annual_date": ("done", "drop"), "suggestion": ("done", "drop")}
NO_UNDO = "there is no change from the last 10 minutes to undo"
# "1 done", "1 done, 2 snooze", "2 and 3 drop": the whole message and nothing else.
# shortcut: English verbs only, like the companion's reply matching; add words here when other languages are asked for.
CLAUSE = r"\d{1,2}(?:\s*(?:,|and)\s*\d{1,2})*\s+(?:done|snooze|drop|undo)\b"
REPLY, ONE = re.compile(rf"(?:{CLAUSE}[\s,;.]*)+", re.I), re.compile(r"(\d{1,2}(?:\s*(?:,|and)\s*\d{1,2})*)\s+(done|snooze|drop|undo)\b", re.I)


class Provider(NamedTuple):
    items: Callable
    act: Callable
    undo: Callable


def _title(value):
    return " ".join(redact(str(value or "")).split())[:TITLE_MAX] or "(untitled)"


def _row(e, title, when, state=None):
    return {"ref": e["id"], "kind": e["kind"], "title": _title(title), "when": when, "state": state or e["state"],
            "verbs": list(OFFERED[e["kind"]])}


def tomorrow(k, now):
    """Tomorrow 09:00 profile-local, moved to the waking window's opening when 09:00 is outside it (D34's "until tomorrow 9")."""
    tz = k.tz()
    at = local_boundary(datetime.combine(datetime.fromtimestamp(now, tz).date() + timedelta(days=1), time(9)), tz)
    try:
        prefs = preferences(k.home)
    except ValueError:  # shortcut: invalid preferences keep a plain 09:00; Health reports them and delivery gates on them anyway
        return at.timestamp()
    return (at if notifier.awake(prefs, at) else opening(prefs, at)).timestamp()


def _get(k, ref, kind):
    e = k.store.get(ref)
    if e is None or e["kind"] != kind or e["payload"].get("forgotten"):
        raise KeyError(f"unknown follow-up {ref!r}")
    return e


def _live(e, now, states):
    """The undo mark of a row still in `states` and inside UNDO of the change; else the one refusal wording."""
    mark = e["payload"].get("undo") or {}
    if e["state"] not in states or mark.get("at") is None or not 0 <= now - mark["at"] <= UNDO or e["payload"].get("forgotten"):
        raise ValueError(NO_UNDO)
    return mark


def _mark(k, ref, verb, now, prior):
    patch(k.store, ref, reason=f"followup:{verb}", payload={"undo": {"at": now, "verb": verb, "prior": prior}}, now=now)


def _result(k, ref, verb, now, *, title, undo=True, until=None, result="applied"):
    out = {"result": result, "ref": ref, "verb": verb, "state": k.store.get(ref)["state"], "title": _title(title)}
    if until is not None:
        out["until"] = until
    if undo and result == "applied":
        out["undo_until"] = now + UNDO
    return out


def _check(kind, verb):
    if verb not in OFFERED[kind]:
        raise ValueError(f"a {kind.replace('_', ' ')} follow-up does not offer {verb}")


# -- commitment -------------------------------------------------------------------------------------
def _reminded(k, ref, due):
    """`reminded_at` for a restored commitment: kept unless its reminder was withdrawn, expired or superseded unsent (a Done, Drop
    or Snooze withdrew it), so the tick drafts it again. Any other state, an unknown or failed delivery included, is never redrafted."""
    key = keys.commitment_notice_key(ref, due["due_at"]) if due.get("due_at") is not None else None
    gone = key and k.store.query("notice", natural_key=key)
    return None if gone and all(n["state"] in ("withdrawn", "expired", "superseded") for n in gone) else due.get("reminded_at")


def _commitment_items(k, now):
    rows = []
    for e in k.store.query("commitment", state="open"):
        p, due = e["payload"], e["payload"].get("due_at")
        if p.get("forgotten") or p.get("private") or (due is not None and due > now + WINDOW) or (due is None and p.get("created", now) < now - commitments.UNDATED):
            continue
        rows.append(_row(e, p.get("what"), due))
    return rows


def _commitment_act(k, ref, verb, now):
    _check("commitment", verb)
    with k.store.atomic():
        e = _get(k, ref, "commitment")
        p = e["payload"]
        if e["state"] != "open":
            raise ValueError(f"commitment is {e['state']}, not open")
        until, prior = None, {}
        if verb == "snooze":
            until, prior = tomorrow(k, now), {f: p.get(f) for f in ("due_at", "reminded_at", "timed", "no_prep")}
            commitments.update(k, ref, due_at=until, now=now)
        else:
            state = "done" if verb == "done" else "dropped"
            if state == "done" and p.get("repeat"):  # the next occurrence takes the place; Undo puts this one back
                if p["occurrence"] > now:
                    return _result(k, ref, verb, now, title=p.get("what"), result="unchanged")  # not due yet: close() leaves it too
                prior = {f: p.get(f) for f in ("due_at", "occurrence", "occurrences", "reminded_at", "no_prep", "repeat")}
            commitments.close(k, ref, state, now)
        _mark(k, ref, verb, now, prior)
        return _result(k, ref, verb, now, title=p.get("what"), until=until)


def _commitment_undo(k, ref, now):
    with k.store.atomic():
        e = _get(k, ref, "commitment")
        p = e["payload"]
        mark = _live(e, now, ("open", "done", "dropped"))
        prior = mark.get("prior") or {}
        closed, verb = e["state"] != "open", mark.get("verb")
        # a closed row undoes a done or drop (a series' last step included); an open one a snooze, or a done that advanced a series
        if not (verb in ("done", "drop") if closed else verb == "snooze" or verb == "done" and prior):
            raise ValueError(NO_UNDO)
        prior = {**prior, "reminded_at": _reminded(k, ref, {**p, **prior})}
        due = {**p, **prior}
        deadline = commitments._deadline(due.get("due_at"), due.get("created", now), due.get("repeat"), due.get("occurrence"), k.tz())
        if closed:
            reopen(k, ref, now, payload=prior, deadline=deadline)
        else:
            patch(k.store, ref, expect=("open",), reason="undo", payload={**prior, "undo": None}, deadline=deadline, now=now)
        return _result(k, ref, "undo", now, title=p.get("what"), undo=False)


# -- open loop --------------------------------------------------------------------------------------
def _loop_items(k, now):
    seen, rows = loops.shown(k), []
    for e in loops.live(k):
        p = e["payload"]
        if (p.get("check_at") or 0) <= now + WINDOW and seen(p) is True:
            rows.append(_row(e, p.get("what"), p.get("check_at")))
    return rows


def _loop_act(k, ref, verb, now):
    _check("open_loop", verb)
    with k.store.atomic():
        e = _get(k, ref, "open_loop")
        p = e["payload"]
        if e["state"] not in loops.OPEN:
            raise ValueError(f"open loop is {e['state']}, not open")
        prior = {"state": e["state"], "deadline": e["deadline"], "check_at": p.get("check_at"), "reminded_at": p.get("reminded_at")}
        until = None
        if verb == "snooze":
            until = tomorrow(k, now)
            loops.snooze(k, ref, until, now)
        else:
            loops.close(k, ref, "resolved" if verb == "done" else "dropped", now)
        _mark(k, ref, verb, now, prior)
        return _result(k, ref, verb, now, title=p.get("what"), until=until)


def _loop_undo(k, ref, now):
    with k.store.atomic():
        e = _get(k, ref, "open_loop")
        mark = _live(e, now, ("snoozed",) if (e["payload"].get("undo") or {}).get("verb") == "snooze" else ("resolved", "dropped"))
        prior = mark["prior"]
        fields = {"check_at": prior["check_at"], "reminded_at": prior["reminded_at"], "undo": None}
        patch(k.store, ref, "open", expect=("snoozed", "resolved", "dropped"), reason="undo", payload=fields, deadline=prior["deadline"], now=now)
        if prior["state"] == "snoozed":  # a closed row has no edge back to snoozed
            patch(k.store, ref, "snoozed", expect=("open",), reason="undo", deadline=prior["deadline"], now=now)
        return _result(k, ref, "undo", now, title=e["payload"].get("what"), undo=False)


# -- annual date ------------------------------------------------------------------------------------
def _occurrence(p, today):
    for year in (today.year, today.year + 1):
        occ = dates.occurrence(year, p["month"], p["day"])
        if occ >= today:
            return occ


def _date_items(k, now):
    tz = k.tz()
    today = datetime.fromtimestamp(now, tz).date()
    rows = []
    for e in k.store.query("annual_date", state="active"):
        p = e["payload"]
        occ = None if p.get("forgotten") or p.get("kind") not in dates.LEADS else _occurrence(p, today)
        if occ is None or (occ - today).days > DATE_WINDOW // D or p.get("acked") == occ.year or dates.stray(k, p):
            continue
        title, own = _date_title(p, occ)
        rows.append({**_row(e, title, datetime.combine(occ, time.min, tzinfo=tz).timestamp()), **({"own_date": True} if own else {})})
    return rows


def _date_title(p, occ):
    """(title, carries its own date): "Sam's birthday", or "<label> — due Sun 10 Jan" for a deadline or renewal; never the kind said twice."""
    label, kind = p.get("label") or "", p["kind"]
    if kind in ("deadline", "renewal"):
        base = dates.bare(label) or label
        return f"{base} \u2014 {'due' if kind == 'deadline' else 'renews'} {occ:%a} {occ.day} {occ:%b}", True
    if re.search(rf"\b{kind}\b", label, re.I):
        return label, False
    return f"{label}'{'' if label.endswith('s') else 's'} {kind}", False


def _date_act(k, ref, verb, now):
    _check("annual_date", verb)
    with k.store.atomic():
        e = _get(k, ref, "annual_date")
        p = e["payload"]
        if e["state"] != "active":
            raise ValueError(f"annual date is {e['state']}, not active")
        if verb == "done":  # acknowledged: no more lead nudges for this year's occurrence
            patch(k.store, ref, reason="followup:done", now=now,
                  payload={"acked": _occurrence(p, datetime.fromtimestamp(now, k.tz()).date()).year})
            prior = {"acked": p.get("acked")}
        else:
            patch(k.store, ref, "removed", expect=("active",), reason="followup:drop", now=now)
            prior = {}
        dates.withdraw_notices(k, ref, f"followup:{verb}", now)
        _mark(k, ref, verb, now, prior)
        return _result(k, ref, verb, now, title=p.get("label"))


def _date_undo(k, ref, now):
    with k.store.atomic():
        e = _get(k, ref, "annual_date")
        p = e["payload"]
        if (p.get("undo") or {}).get("verb") == "done":
            mark = _live(e, now, ("active",))
            patch(k.store, ref, expect=("active",), reason="undo", payload={**mark["prior"], "undo": None}, now=now)
        else:
            reopen(k, ref, now, payload=(p.get("undo") or {}).get("prior") or {})
        return _result(k, ref, "undo", now, title=p.get("label"), undo=False)


# -- suggestion -------------------------------------------------------------------------------------
def _suggestion_items(k, now):
    out = []
    for e in k.store.query("suggestion", state="pending"):
        p = e["payload"]
        if p.get("forgotten"):
            continue
        row = _row(e, p.get("title"), p.get("due_at"))
        if p.get("source") == "email":  # found in mail: the user tracks it in the Dashboard's own form (the price is theirs to confirm) or drops it
            row["verbs"] = ["drop"]
            row["track"] = {"name": p["name"], "interval_count": p["interval_count"], "interval_unit": p["interval_unit"], "next_date": p["next_date"],
                            "amount": subscriptions.amount_text(p["amount_minor"], p["currency"]) if p.get("amount_minor") is not None else "",
                            "currency": p.get("currency") or ""}
        out.append(row)
    return out


def _suggestion_act(k, ref, verb, now):
    _check("suggestion", verb)
    e = _get(k, ref, "suggestion")
    mark = {"feedback": {"value": "useful" if verb == "done" else "not_useful", "note": "", "at": now}}
    # accept takes the mutations lock before the Store, so no outer transaction here
    if verb == "done":
        suggestions.accept(k, ref, now=now, mark=mark)
    else:
        suggestions.dismiss(k, ref, "not_useful", now, mark=mark)
    return _result(k, ref, verb, now, title=e["payload"].get("title"), undo=False)  # it created rows: no Undo


def _suggestion_undo(k, ref, now):
    raise ValueError("a suggestion answer cannot be undone")


SOURCES = {
    "commitment": Provider(_commitment_items, _commitment_act, _commitment_undo),
    "open_loop": Provider(_loop_items, _loop_act, _loop_undo),
    "annual_date": Provider(_date_items, _date_act, _date_undo),
    "suggestion": Provider(_suggestion_items, _suggestion_act, _suggestion_undo),
    "touch": Provider(touch.items, touch.act, touch.undo),
    "decision": Provider(reviews.items, reviews.act, reviews.undo),
    "dated": Provider(dated.items, dated.act, dated.undo),
}


def items(k, now):
    """Every row that waits on the user, soonest first (rows without a time last). One provider failing costs its rows only."""
    rows = []
    for kind, provider in SOURCES.items():
        try:
            rows += provider.items(k, now)
        except Exception as exc:  # a read of one kind must not blank the list
            log.warning("Muse follow-ups skipped %s: %s", kind, type(exc).__name__)
    return sorted(rows, key=lambda r: (r["when"] is None, r["when"] or 0, r["ref"]))


def _provider(ref):
    provider = SOURCES.get(str(ref).partition(":")[0])
    if provider is None:
        raise KeyError(f"unknown follow-up {ref!r}")
    return provider


STATE = {"done": "done", "snooze": "snoozed", "drop": "dropped"}  # a meta kind's state after a verb; Undo answers `UNDONE`
UNDONE = {"touch": "overdue", "decision": "due", "dated": "upcoming"}


def _full(ref, verb, now, out):
    """The provider's answer in the contract shape: the meta providers (touch, decision, dated) leave out ref, state and undo_until."""
    if "ref" in out:
        return out
    kind = ref.partition(":")[0]
    full = {"result": "applied", "ref": ref, "verb": verb, "state": out.get("state") or (UNDONE[kind] if verb == "undo" else STATE[verb]),
            "title": _title(out.get("title"))}
    if out.get("until") is not None:
        full["until"] = out["until"]
    if verb != "undo":
        full["undo_until"] = now + UNDO
    return full


def act(k, ref, verb, now):
    """Apply one verb (done, snooze, drop, or undo) to the follow-up `ref`; see the module doc for errors and the result."""
    if verb not in VERBS:
        raise ValueError(f"verb must be one of {', '.join(VERBS)}")
    provider = _provider(ref)
    return _full(ref, verb, now, provider.undo(k, ref, now) if verb == "undo" else provider.act(k, ref, verb, now))


def undo(k, ref, now):
    return _full(ref, "undo", now, _provider(ref).undo(k, ref, now))


def reopen(k, entity_id, now, *, payload, deadline=None):
    """Undo of a Done, Drop or Stop: the commitment back to open, the annual date back to active, inside UNDO seconds of the change
    `payload.undo.at` records, with the restored `payload` (the caller builds it from `undo.prior`; the mark itself is cleared here). The one writer of those
    edges; anything else raises. Call it inside the same Store transaction that reads the row."""
    with k.store.atomic():
        e = k.store.get(entity_id)
        if e is None or e["kind"] not in REOPEN:
            raise ValueError("only a commitment or an annual date can be reopened")
        to, sources = REOPEN[e["kind"]]
        _live(e, now, sources)
        return patch(k.store, entity_id, to, expect=sources, reason="undo", payload={**payload, "undo": None}, deadline=deadline, now=now)


# -- numbered replies -------------------------------------------------------------------------------
def parse(text):
    """[(number, verb)] when the whole message is numbered verbs ("1 done, 2 snooze", "2 and 3 drop"), else []."""
    said = " ".join(str(text or "").split())
    if len(said) > 120 or not REPLY.fullmatch(said):
        return []
    return [(int(n), verb.lower()) for numbers, verb in ONE.findall(said) for n in re.findall(r"\d+", numbers)]


FOCUS = re.compile(r"focus\s+(\d{1,2}(?:(?:\s*,\s*|\s+and\s+|\s+)\d{1,2})*)[\s.]*", re.I)


def parse_focus(text):
    """[n, ...] when the whole message is "focus 1 4 5" (also "focus 1, 4 and 5"), else []; the Week block's list (brief.set_focus) answers it."""
    said = " ".join(str(text or "").split())
    return [int(n) for n in re.findall(r"\d+", m.group(1))] if len(said) <= 60 and (m := FOCUS.fullmatch(said)) else []


def reply(k, refs, pairs, now, wait=None):
    """Apply a parsed numbered reply to the `refs` of the list (number n is refs[n-1]); the one line the assistant confirms.
    A busy Store (`wait` seconds) applies nothing and says so."""
    try:
        with k.store.atomic(wait=wait):  # each act then opens its own transaction; the probe only spares a hook the long wait
            pass
    except sqlite3.OperationalError:
        return "[Muse follow-ups] Muse was busy, so nothing was applied. Tell the user in one line and ask them to send it again."
    done, skipped, undoable = [], [], []
    for n, verb in pairs:
        try:
            if not 1 <= n <= len(refs):
                raise KeyError(n)
            r = act(k, refs[n - 1], verb, now)
            what = {"snooze": "snoozed to " + (lambda t: f"{t:%a} {clock_text(t, clock_style(k.home))}")(datetime.fromtimestamp(r.get("until") or now, k.tz())),
                    "drop": "dropped", "undo": "undone"}.get(verb, "done")
            done.append(f"{n} {what} ({json.dumps(clip(r.get('title') or '(untitled)', SHOWN), ensure_ascii=False)})")
            if "undo_until" in r:
                undoable.append(f'"{n} undo"')
        except KeyError:
            skipped.append(f"{n} (no such item)")
            continue
        except ValueError as exc:
            skipped.append(f"{n} ({clip(str(exc), 60)})")
            continue
        except Exception as exc:  # whatever else failed, the others still apply and the line still says what happened
            log.warning("Muse follow-up %s failed: %s", verb, type(exc).__name__)
            skipped.append(f"{n} (could not be applied)")
    line = "[Muse follow-ups] " + ("applied: " + "; ".join(done) if done else "nothing was applied")
    line += ". Not applied: " + "; ".join(skipped) if skipped else ""
    line += ". Undo within 10 minutes: " + ", ".join(undoable) if undoable else ""
    return line + ". Confirm in one line; do not call tools for these."
