"""Project research track stored as user-only `research` metadata in the GOAL.md header (no Store migration).

Stored fields: {weekday, every_days, hour, next_at, last_at, last_due, runs, tried_at}. Cadence is either
weekly (`weekday` 0-6, Monday 0) or interval (`every_days` 1-30), never both; `hour` 0-23 defaults to 9 and
all times are local wall-clock times in the profile timezone (built from local date/time components, so DST
changes keep the same local hour). `run_now` sets `next_at` to now without changing the cadence; `None`
stops the track and the goal stays. `normalize` validates and schedules a user update, `advance` records one
finished research run and schedules the next check, `due` tells whether `next_at` has arrived.
"""

from datetime import datetime, timedelta

from .. import rules
from ..content_io import DomainError, Files, revision
from ..host.sessions import redact
from ..locks import file_lock
from . import goals, notifier
from .common import H, clip, local_day, one
from .store import keys

FIELDS = ("weekday", "every_days", "hour", "run_now")
META_FIELDS = (
    "weekday",
    "every_days",
    "hour",
    "next_at",
    "last_at",
    "last_due",
    "runs",
    "tried_at",
)
DEFAULT_HOUR = 9
MAX_PER_PERIOD = 4
RETRY_GAP = 6 * H
BRIEF_MAX = 6000
TITLE_MAX = 200
BODY_MAX = 40000
SUMMARY_MAX = 600
NEXT_STEP_MAX = 300
REF_MAX = 1000
REFS_MIN, REFS_MAX = 1, 20
DECISIONS = ("brief", "nothing")


def _valid(value, low, high):
    return type(value) is int and low <= value <= high


def _int(value, field, low, high):
    if value is None:
        return None
    if not _valid(value, low, high):
        raise ValueError(f"research.{field} must be an integer {low}-{high}")
    return value


def _next_after(kind, step, hour, after, tz):
    """Next local wall-clock occurrence of the cadence strictly after `after` (DST-safe)."""
    day = datetime.fromtimestamp(after, tz).date()
    if kind == "weekday":
        day += timedelta(days=(step - day.weekday()) % 7)
    at = datetime(day.year, day.month, day.day, hour, tzinfo=tz).timestamp()
    if at > after:
        return at
    day += timedelta(days=7 if kind == "weekday" else step)
    return datetime(day.year, day.month, day.day, hour, tzinfo=tz).timestamp()


def normalize(value, now, tz, current=None):
    """Validated stored research metadata for a user update; None stops the track (the goal stays)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f"research must be an object; fields: {', '.join(FIELDS)}")
    extra = sorted(set(value) - set(FIELDS))
    if extra:
        raise ValueError(
            f"research.{extra[0]} is not a field; fields: {', '.join(FIELDS)}"
        )
    weekday = _int(value.get("weekday"), "weekday", 0, 6)
    every_days = _int(value.get("every_days"), "every_days", 1, 30)
    hour = _int(value.get("hour"), "hour", 0, 23)
    run_now = value.get("run_now")
    if run_now is not None and type(run_now) is not bool:
        raise ValueError("research.run_now must be true or false")
    if weekday is not None and every_days is not None:
        raise ValueError("research takes weekday or every_days, not both")
    cur = current if isinstance(current, dict) else {}
    if weekday is not None:
        kind, step = "weekday", weekday
    elif every_days is not None:
        kind, step = "every_days", every_days
    elif _valid(cur.get("weekday"), 0, 6):
        kind, step = "weekday", cur["weekday"]
    elif _valid(cur.get("every_days"), 1, 30):
        kind, step = "every_days", cur["every_days"]
    else:
        raise ValueError("research needs weekday (0-6) or every_days (1-30)")
    if hour is None:
        hour = cur.get("hour") if _valid(cur.get("hour"), 0, 23) else DEFAULT_HOUR
    same = (
        kind == "weekday"
        and cur.get("weekday") == step
        and cur.get("every_days") is None
    ) or (
        kind == "every_days"
        and cur.get("every_days") == step
        and cur.get("weekday") is None
    )
    kept = cur.get("next_at")
    if run_now is True:
        next_at = now
    elif same and cur.get("hour") == hour and type(kept) in (int, float) and kept > now:
        next_at = kept
    else:
        next_at = _next_after(kind, step, hour, now, tz)
    return {
        "weekday": step if kind == "weekday" else None,
        "every_days": step if kind == "every_days" else None,
        "hour": hour,
        "next_at": next_at,
        "last_at": cur.get("last_at"),
        "last_due": cur.get("last_due"),
        "runs": cur.get("runs") or 0,
        "tried_at": None if run_now is True else cur.get("tried_at"),
    }


def advance(current, now, tz):
    """One finished research run: record it and schedule the next check from the cadence after the due time."""
    if not isinstance(current, dict):
        raise ValueError("research needs weekday (0-6) or every_days (1-30)")
    weekday, every = current.get("weekday"), current.get("every_days")
    if _valid(weekday, 0, 6) and every is None:
        kind, step = "weekday", weekday
    elif _valid(every, 1, 30) and weekday is None:
        kind, step = "every_days", every
    else:
        raise ValueError("research needs weekday (0-6) or every_days (1-30)")
    hour = current.get("hour") if _valid(current.get("hour"), 0, 23) else DEFAULT_HOUR
    due_at = current.get("next_at")
    after = due_at if type(due_at) in (int, float) and due_at == due_at else now
    return {
        "weekday": step if kind == "weekday" else None,
        "every_days": step if kind == "every_days" else None,
        "hour": hour,
        "next_at": _next_after(kind, step, hour, after, tz),
        "last_at": now,
        "last_due": due_at,
        "runs": (current.get("runs") or 0) + 1,
        "tried_at": None,
    }


def due(meta, now):
    """True when the research track has a scheduled check at or before now."""
    return (
        isinstance(meta, dict)
        and type(meta.get("next_at")) in (int, float)
        and meta["next_at"] <= now
    )


# -- packet job -------------------------------------------------------------------------------------
def _fit(text, limit):
    """Clip `text` to at most `limit` characters (`clip`'s omission marker can overshoot the limit)."""
    out = clip(text, limit)
    if len(out) <= limit:
        return out
    if limit <= 3:
        return out[:limit]
    half = (limit - 3) // 2
    return out[:half] + "..." + out[-(limit - 3 - half) :]


def _brief(k, slug, body):
    """Redacted goal body plus the project's BRIEF.md when present, clipped to at most BRIEF_MAX."""
    try:
        extra = (
            Files(k.home)
            .read(f"workspace/goals/{slug}/files/BRIEF.md")
            .decode("utf-8", "replace")
            .strip()
        )
    except (FileNotFoundError, DomainError, OSError):
        extra = ""
    text = body.strip() + (f"\n\n---\n\n{extra}" if extra else "")
    return _fit(redact(text), BRIEF_MAX)


def items(k, n, now, offered=frozenset()):
    """Due research tracks not offered this period, earliest due first, at most MAX_PER_PERIOD goals."""
    already = set(offered)
    for p in k.store.query("packet", state="issued"):
        if p["payload"].get("job") == "research":
            already.update(
                i["ref"]
                for i in p["payload"].get("items", ())
                if i.get("kind") == "research"
            )
    period = int(now // H)
    for p in k.store.query("packet", since=period * H):
        if (
            p["natural_key"].split(":")[:2] == ["research", str(period)]
            and p["payload"].get("job") == "research"
        ):
            already.update(
                i["ref"]
                for i in p["payload"].get("items", ())
                if i.get("kind") == "research"
            )
    candidates = []
    for e in k.store.query("goal", state="active"):
        slug = e["natural_key"]
        if slug in already:
            continue
        try:
            found = goals.read(k.home, slug)
        except (ValueError, OSError, DomainError):
            continue
        if not found:
            continue
        meta = found[0].get("research")
        if not isinstance(meta, dict) or not due(meta, now):
            continue
        tried = meta.get("tried_at")
        if type(tried) in (int, float) and tried > now - RETRY_GAP:
            continue
        candidates.append(
            (meta["next_at"], slug, found[0].get("title") or slug, found[1])
        )
    candidates.sort(key=lambda c: (c[0], c[1]))
    slots = max(0, MAX_PER_PERIOD - len(already))
    return [
        {
            "kind": "research",
            "ref": slug,
            "title": title,
            "due_at": due_at,
            "brief": _brief(k, slug, body),
        }
        for due_at, slug, title, body in candidates[:slots]
    ], {"today": local_day(now, k.tz())}


def issued(k, refs, now):
    """Record that the offered goals were tried now (retry gap); tolerate per-slug errors."""
    for slug in refs:
        try:
            goals.research_mark(k, slug, {"tried_at": now}, now=now)
        except (KeyError, ValueError, OSError):
            continue


def _field(value, name, limit):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"research {name} must be 1-{limit} characters")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"research {name} must be 1-{limit} characters")
    return value


def record(k, item, r, now):
    """Submit handler for one research item: `brief` writes the brief file and drafts its notice, `nothing` only advances.
    Idempotence is anchored to the item's offered `due_at`; a closed goal is left alone."""
    slug = item["ref"]
    offered = item.get("due_at")
    with file_lock(k.home / "muse" / "mutations.lock"):
        entity = k.store.get(f"goal:{slug}")
        if entity is not None and entity["state"] not in goals.OPEN:
            return {"result": "existing", "goal_id": slug}
        found = goals.read(k.home, slug)
        if not found:
            raise KeyError(f"unknown goal {slug!r}")
        meta = found[0].get("research")
        if not isinstance(meta, dict):
            raise ValueError("this goal has no research track")
        decision = r.get("decision")
        if decision not in DECISIONS:
            raise ValueError("decision must be brief or nothing")
        old_due = (
            offered
            if type(offered) in (int, float) and offered == offered
            else meta.get("next_at")
        )
        if (
            meta.get("next_at") != old_due
            or meta.get("last_due") == old_due
            or not due(meta, now)
        ):  # handled this offered due already, rescheduled, or not due: replay is a no-op
            out = {
                "result": "existing",
                "goal_id": slug,
                "next_at": meta.get("next_at"),
            }
            last_due = meta.get("last_due")
            if type(last_due) in (int, float):
                n = one(k.store, "notice", keys.research_notice_key(slug, last_due))
                if n:
                    out["notice"] = {
                        "id": n["id"],
                        "state": n["state"],
                        "result": "existing",
                    }
            return out
        if decision == "nothing":
            new_meta = advance(meta, now, k.tz())
            goals.research_mark(k, slug, new_meta, now=now)
            return {
                "result": "nothing",
                "goal_id": slug,
                "next_at": new_meta["next_at"],
            }
        title = _field(r.get("title"), "title", TITLE_MAX)
        body = _field(r.get("body"), "body", BODY_MAX)
        summary = _field(r.get("summary"), "summary", SUMMARY_MAX)
        next_step = _field(r.get("next_step"), "next_step", NEXT_STEP_MAX)
        refs = r.get("source_refs")
        if not isinstance(refs, list) or not REFS_MIN <= len(refs) <= REFS_MAX:
            raise ValueError(f"source_refs must be {REFS_MIN}-{REFS_MAX} http(s) links")
        clean_refs = []
        for idx, value in enumerate(refs):
            if not isinstance(value, str) or rules.link({"url": value}) != value:
                raise ValueError(f"source_refs[{idx}] is not a clean http(s) link")
            clean_refs.append(value)
        title = _fit(redact(title), TITLE_MAX)
        body = _fit(redact(body), BODY_MAX)
        summary = _fit(redact(summary), SUMMARY_MAX)
        next_step = _fit(redact(next_step), NEXT_STEP_MAX)
        rel = f"workspace/goals/{slug}/files/research-{local_day(now, k.tz())}.md"
        raw = (
            f"# {title}\n\n{body}\n\n## Sources\n"
            + "".join(f"- {u}\n" for u in clean_refs)
        ).encode("utf-8")
        files = Files(k.home)
        try:
            existing = files.read(rel)
        except FileNotFoundError:
            existing = None
        files.replace(
            rel, raw, revision(existing) if existing is not None else "absent"
        )
        text = (
            summary
            + "\n\nNext step: "
            + next_step
            + ("" if next_step.endswith("?") else "?")
        )
        n = notifier.draft(
            k,
            text=_fit(text, notifier.TEXT_MAX),
            priority="ordinary",
            title=title,
            topic=notifier.RESEARCH_TOPIC,
            kind="tell",
            goal_id=slug,
            evidence=[f"research:{slug}:{int(old_due)}"],
            notice_key=keys.research_notice_key(slug, old_due),
            attachment=rel,
            model_text=True,
            contract={"type": "prepared", "freshness": "research"},
            now=now,
        )
        new_meta = advance(meta, now, k.tz())
        goals.research_mark(k, slug, new_meta, now=now)
        return {
            "result": "briefed",
            "goal_id": slug,
            "path": rel,
            "notice": {
                "id": n["id"],
                "state": n["state"],
                "result": "existing" if n.get("existing") else "drafted",
            },
            "next_at": new_meta["next_at"],
        }
