"""Quiet wins (1.0.27): now and then one low-key note about something the user finished, counted from Store rows and events only (0 tokens, no switch).

Two kinds. A series kept (a daily or weekdays reminder done 3 times in 7 days, a weekly one 4 weeks running, with no missed occurrence between, read from the
commitment's `commitment:done` and `commitment:next` events), and a long goal done (closed by the user today after at least 14 days open). At most one win in
7 days and one per subject in 30 (`meta.wins = {at, last, subjects}`); the notice is code text of topic `muse-wins`, category `win`: paced like a model notice,
held to tomorrow on a packed day (`pacing.nice`). Nothing is drafted (so the week is not spent) while `proactive` is false, `shadow` is on, `muse-wins` is
blocked, or the user's ratings have capped the category: one Stop or two Not useful pause wins for 30 days (`notifier.learned`), `reset_learning` brings them back. Private, Sensitive, hidden-person and forgotten items are never named; forgetting one blanks its note (`records`).
shortcut: a month or every-N-days series never counts (only day, weekdays and week), and only the user's own Done does; widen if people ask."""
from datetime import datetime

from ..host.sessions import redact
from . import checkins, claims, commitments, notifier, recheck, touch
from .common import D, clip, local_midnight, one_line, preferences
from .store import keys

META, EVERY, SUBJECT_REST, SERIES = "wins", 7 * D, 30 * D, {"day": (3, 7 * D), "weekdays": (3, 7 * D), "week": (4, 28 * D)}
GOAL_DAYS, LIFE = 14, 2 * D


def streak(k, e, now):
    """Occurrences the user marked Done in a row (no missed one between) inside the series' window; 0 for a series that is not counted or too short."""
    need, span = SERIES.get((e["payload"].get("repeat") or {}).get("every"), (0, 0))
    run = 0
    for ev in reversed(k.store.events(e["id"])):
        if ev["reason"] == "commitment:next" or ev["reason"] == "commitment:done" and ev["at"] < now - span:
            break
        run += ev["reason"] == "commitment:done"
    return run if run >= need else 0


def _name(text):
    return clip(redact(one_line(text, 80)), 60)


def found(k, now):
    """[(subject, evidence ref, text)] that could be told now, a goal done first, then the longest series; only what is fit to name."""
    ok, out, tz = claims.offerable(k), [], k.tz()
    fit = lambda text: bool(_name(text)) and not claims.sensitive(text) and ok({"payload": {"subject": text}}) is True  # noqa: E731
    for e in k.store.query("goal", state="done", since=local_midnight(now, tz)):
        p, last = e["payload"], (k.store.events(e["id"]) or [{}])[-1]
        days = int((e["state_since"] - (p.get("created") or e["state_since"])) // D)
        if last.get("reason") == "update:user" and days >= GOAL_DAYS and not p.get("private") and fit(p.get("title") or ""):
            out.append((e["id"], e["id"], f'"{_name(p["title"])}" is done. It had been open for {touch.span(days)}.'))
    series = []
    for e in k.store.query("commitment", state="open"):
        p = e["payload"]
        if p.get("repeat") and commitments.shared(e) and not p.get("forgotten") and fit(p.get("what") or "") and (n := streak(k, e, now)):
            tail = "done 4 weeks running." if p["repeat"]["every"] == "week" else f"done {n} times this week."
            series.append((n, e["id"], f"commitment:{e['id']}", f'That\'s "{_name(p["what"])}" {tail}'))
    return out + [s[1:] for s in sorted(series, key=lambda s: (-s[0], s[1]))]


def tick(k, now):
    """Tick step `wins` (full ticks, at most hourly): draft the one win that is fit to tell, if the week and the subject are free. Returns 1 when drafted."""
    if notifier.learned(k.store, now, "win"):  # a Stop or two Not useful in 30 days: no new win until it ages out or learning is reset
        return 0
    memo = k.store.meta(META, {}) or {}
    if now - memo.get("at", 0) < 3600 or now - memo.get("last", 0) < EVERY:
        return 0
    try:
        prefs = preferences(k.home)
    except ValueError:  # Health reports invalid preferences; guess nothing
        return 0
    if prefs["shadow"] or not prefs["proactive"] or notifier.WINS_TOPIC in prefs["blocked_topics"]:
        return 0
    subjects = {r: at for r, at in (memo.get("subjects") or {}).items() if now - at < SUBJECT_REST}
    # memo is read outside any transaction: two racing ticks both draft, and the notice key dedupes them
    pick = next((c for c in found(k, now) if c[0] not in subjects), None)
    memo = {**memo, "at": now, "subjects": subjects}
    if pick:
        year, week, _ = datetime.fromtimestamp(now, k.tz()).isocalendar()
        notifier.draft(k, text=pick[2], priority="ordinary", title="A quiet win", topic=notifier.WINS_TOPIC, kind="tell", evidence=[pick[1]],
                       expires=now + LIFE, notice_key=keys.win_notice_key(pick[0], f"{year}-W{week:02d}"), extra={"type": "delight", "typed": True}, now=now)
        memo.update(last=now, subjects={**subjects, pick[0]: now})
    k.store.set_meta(META, memo)
    return int(bool(pick))


def forget(k, ref, now):
    """Blank the win notes drawn from `ref` (a goal whose file was forgotten); a forgotten commitment is blanked by records._forget_drawn."""
    notices = [n for n in k.store.query("notice", contains=ref) if n["payload"].get("topic") == notifier.WINS_TOPIC and ref in (n["payload"].get("evidence") or ())]
    recheck.forget_notices(k, notices, now)
    checkins.scrub(k, {ref, *(n["id"] for n in notices)}, now)
