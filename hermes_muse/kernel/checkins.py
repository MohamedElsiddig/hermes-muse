"""Check-ins (pref `checkin_enabled`, default off): a conversational look at the day at times the user chose.

Slots: a morning check-in, an optional midday one (only when something is due within 4 hours or changed since the last
slot), and an optional night-before heads-up for the next active day. `checkin_days` is daily or weekdays. The
`daily-checkin` job is gated by code: with nothing due its packet is empty and no model wakes. A slot that started is
offered for 3 hours, at most twice (one retry 30 minutes after the first offer). A slot that is not answered 185 minutes
after it started is missed; Health `checkin_missed` says so, nothing is sent late and nothing runs twice.

The model reads the user's live sources with its own tools and answers `send` (up to 3 findings and the sources it read)
or `nothing`. Code builds the notice text, names the sources it was told were read (or says none was), and drafts one
model-category notice `awaited`, topic `checkin`, through every existing gate (quiet hours, budgets, pacing, shadow,
proactive off, final check, learned quieting, the ignored-notice pause of its type). Its topic key is per slot, so a
daily check-in is not held by the 7-day rest of a topic. A quiet morning sends nothing unless `checkin_all_clear`.

**Check In Now** (`request`, dashboard `POST /checkin`) is one packet for the user's explicit ask. It always ends in a
notice: findings, "nothing needs you", or a plain failure when no run answered within 20 minutes. It is one-shot, never
retried, ignores `proactive`/`shadow` and the quiet hours (urgent, within `urgent_per_day`, as any urgent notice).

Whose case it is: the daily brief, detectors, maintenance questions, fade questions and reminders write notices that
cite a goal or commitment; a check-in leaves out anything such a notice already named in the last 2 days, and when
today's brief exists it leaves out everything the brief is made of. It never reads conversations (the look-back owns
those); open loops (T29) will own what was raised in a chat. No external action is ever taken.
"""
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from ..host.sessions import redact
from . import candidates, notifier, recheck
from .common import D, H, local_day, patch, preferences
from .store import keys

JOB = "daily-checkin"
META, NOW = "checkins", "checkin_now"        # {"<day>:<slot>": row}, and the one Check In Now request
TOPIC = "checkin"
SLOTS = {  # name -> (preference that turns it on besides checkin_enabled, time preference, heading, notice life)
    "morning": (None, "checkin_time", "Morning check-in", 6 * H),
    "midday": ("midday_checkin", "midday_time", "Midday check-in", 6 * H),
    "evening": ("evening_lookahead", "evening_time", "Heads-up for tomorrow", 14 * H),
}
CATEGORIES = ("overdue", "prepared", "goal", "connection")
WINDOW, RETRY_GAP, MISSED_AFTER, KEEP = 3 * H, 30 * 60, 185 * 60, 3 * D
NOW_TIMEOUT, NOW_LIFE = 20 * 60, 6 * H
MAX_FINDINGS, MAX_SOURCES, MAX_ROWS, SOON = 3, 6, 3, 4 * H
TOLD, ASK_AGE, PREPARED_AGE = 2 * D, 7 * D, 3 * D
CONTEXT_LISTS = ("overdue", "soon", "asks", "prepared", "goals")


def rows(k):
    return k.store.meta(META, {}) or {}


def start_of(prefs, name, day, tz):
    hour, minute = map(int, prefs[SLOTS[name][1]].split(":"))
    return local_boundary(datetime.combine(day, time(hour, minute)), tz).timestamp()


def started(k, prefs, now):
    """[(name, row key, start)] of the slots of today that are on, on an active day, and have started."""
    if not prefs["checkin_enabled"]:
        return []
    tz = k.tz()
    today = datetime.fromtimestamp(now, tz).date()
    out = []
    for name, (flag, *_rest) in SLOTS.items():
        target = today + timedelta(days=1) if name == "evening" else today  # the night before an active day
        if (flag and not prefs[flag]) or (prefs["checkin_days"] == "weekdays" and target.weekday() > 4):
            continue
        if (start := start_of(prefs, name, today, tz)) <= now:
            out.append((name, f"{today.isoformat()}:{name}", start))
    return out


def told(k, now):
    """Goal ids and `commitment:<id>` refs a live or recent notice already names (detectors, maintenance and fade
    questions, reminders), and whether today's daily brief exists: what a check-in must not say a second time."""
    seen, brief = set(), False
    today = keys.brief_notice_key(local_day(now, k.tz()))
    for e in k.store.query("notice", since=now - TOLD):
        p = e["payload"]
        if e["state"] not in notifier.LIVE or p.get("topic") == TOPIC:
            continue
        brief = brief or e["natural_key"] == today
        seen.update(filter(None, [p.get("goal_id"), *(p.get("evidence") or ())]))
    return seen, brief


def line(value, limit=200):
    return " ".join(redact(str(value or "")).split())[:limit]


def gather(k, now):
    """The Store's part of a check-in, each list at most MAX_ROWS rows of refs and short redacted titles: overdue
    commitments, unanswered questions, prepared work, goals whose check is due. Empty lists are omitted."""
    seen, brief = told(k, now)
    out = {}
    if not brief:
        out["overdue"] = [{"ref": f"commitment:{e['id']}", "what": line(e["payload"].get("what")), "due_at": e["payload"]["due_at"]}
                          for e in k.store.query("commitment", state="open")
                          if (e["payload"].get("due_at") or now + 1) <= now and f"commitment:{e['id']}" not in seen]
        out["soon"] = [{"ref": f"commitment:{e['id']}", "what": line(e["payload"].get("what")), "due_at": e["payload"]["due_at"]}
                       for e in k.store.query("commitment", state="open")
                       if now < (e["payload"].get("due_at") or 0) <= now + SOON and f"commitment:{e['id']}" not in seen]
        out["asks"] = [{"ref": e["id"], "title": line(e["payload"].get("title") or notifier.text_of(e["payload"]), 120),
                        "at": e["payload"].get("dispatched_at") or e["state_since"]}
                       for e in k.store.query("notice", state="sent", since=now - ASK_AGE)
                       if e["payload"].get("kind") == "ask" and not e["payload"].get("answer") and not e["payload"].get("forgotten")]
        out["goals"] = [{"ref": e["natural_key"], "title": line(e["payload"].get("title"), 120), "at": e["deadline"]}
                        for e in k.store.due(now, kind="goal") if e["natural_key"] not in seen]
    out["prepared"] = [{"ref": e["id"], "title": line(e["payload"].get("title"), 120), "at": e["state_since"]}
                       for e in k.store.query("notice", state="sent", since=now - PREPARED_AGE)
                       if e["payload"].get("artifact") and not e["payload"].get("feedback") and not e["payload"].get("forgotten")]
    return {name: rows[:MAX_ROWS] for name, rows in out.items() if rows}


def worth(found, since):
    """The midday rule: something due within 4 hours, or anything that became due or appeared since the last slot."""
    return any(r.get("due_at", r.get("at", 0)) > since for rs in found.values() for r in rs)


def due_slot(k, prefs, now):
    """(name, row key, start, row) of the slot to offer now, else None."""
    state = rows(k)
    for name, key, start in started(k, prefs, now):
        row = state.get(key) or {"tries": 0}
        if row.get("done_at") or row["tries"] >= 2 or now >= start + WINDOW:
            continue
        if row["tries"] == 1 and now < row["offered_at"] + RETRY_GAP:
            continue
        return name, key, start, row
    return None


def items(k, n, now, offered):
    """(packet items, context) of the one check-in to offer: a requested Check In Now, else the slot that is due."""
    prefs = preferences(k.home)
    want = k.store.meta(NOW)
    if want and want["state"] == "requested" and now - want["at"] < NOW_TIMEOUT:
        slot, key, start, heading, last = "now", f"now:{int(want['at'])}", want["at"], "Check-in", 0
    else:
        if not prefs["proactive"] or not (found := due_slot(k, prefs, now)):
            return [], {}
        slot, key, start, _ = found
        heading = SLOTS[slot][2]
        last = max((r.get("done_at") or 0 for r in rows(k).values()), default=0)
    found = gather(k, now)
    if slot == "midday" and not worth(found, last):
        close(k, key, now, quiet=True)  # nothing to say: the slot is spent without waking a model
        return [], {}
    tomorrow = (datetime.fromtimestamp(now, k.tz()).date() + timedelta(days=1)).isoformat() if slot == "evening" else None
    context = {"slot": slot, "local_day": local_day(now, k.tz()), "now": datetime.fromtimestamp(now, k.tz()).isoformat(timespec="minutes"),
               **found, "standing_rules": recheck.standing_rules(k), "max_findings": MAX_FINDINGS, "max_reads": 10,
               **({"tomorrow": tomorrow, "weather_context": bool(prefs.get("weather_context"))} if tomorrow else {})}
    return [{"kind": "checkin", "ref": "c1", "slot": slot, "key": key, "title": heading}], context


def offered(k, packet_items, now):
    """Packet built: count the try (a Check In Now becomes `offered`)."""
    for i in packet_items:
        if i["kind"] != "checkin":
            continue
        with k.store.atomic():
            if i["slot"] == "now":
                k.store.set_meta(NOW, {**k.store.meta(NOW), "state": "offered", "offered_at": now})
                continue
            state = dict(rows(k))
            row = state.get(i["key"]) or {"slot": i["slot"], "start": now, "tries": 0}
            k.store.set_meta(META, {**state, i["key"]: {**row, "tries": row["tries"] + 1, "offered_at": now}})


def close(k, key, now, *, quiet=False):
    with k.store.atomic():
        if key.startswith("now:"):
            want = k.store.meta(NOW) or {}
            k.store.set_meta(NOW, {**want, "state": "done", "done_at": now})
            return
        state = dict(rows(k))
        if key in state:
            k.store.set_meta(META, {**state, key: {**state[key], "done_at": now, **({"quiet": True} if quiet else {})}})


def clipped(payload):
    """A packet's context kept after it is answered or expired: refs only, never the titles it carried."""
    context = payload.get("context") or {}
    return {**{n: [{"ref": r["ref"]} for r in context[n]] for n in CONTEXT_LISTS if context.get(n)},
            **{n: context[n] for n in ("slot", "local_day") if n in context}}


def refs_of(context):
    return {r["ref"] for n in CONTEXT_LISTS for r in context.get(n, ())}


def write(k, key, slot, now, text, *, asked, expires, priority="ordinary", outcome="", cited=(), origin=None):
    """One check-in notice through the ordinary gates; `asked` (Check In Now) is urgent and not unprompted."""
    contract = {"type": "awaited", "freshness": "volatile", "topic_key": f"{TOPIC}:{key}",
                **({"urgent_reason": "the user asked for a check-in right now"} if priority == "urgent" else {})}
    made = notifier.draft(k, text=text, priority=priority, title=SLOTS[slot][2] if slot in SLOTS else "Check-in", topic=TOPIC,
                          evidence=[f"checkin:{key}", *cited], contract=contract, model_text=True, expires=expires, origin=origin,
                          notice_key=keys.checkin_notice_key(key, outcome), now=now,
                          extra={"checkin": slot, **({"asked": True} if asked else {})})
    return {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}


def text_of(slot, findings, sources):
    head = SLOTS[slot][2] if slot in SLOTS else "Check-in"
    body = [f"- {f['text'].strip()}" for f in findings]
    read = f"Read: {', '.join(sources)}." if sources else "No live source was read."
    return "\n".join([head, *body, read])[:notifier.TEXT_MAX]


def submit(k, i, r, now):
    """send or nothing on one check-in item."""
    verdict = r.get("verdict")
    if verdict not in ("send", "nothing"):
        raise ValueError("a check-in item takes verdict send or nothing")
    key, slot = i["key"], i["slot"]
    asked = slot == "now"
    packet = k.store.get(i["packet_id"])
    refs = refs_of((packet["payload"].get("context") or {})) if packet else set()
    findings, sources = r.get("findings") or [], [line(s, 100) for s in (r.get("sources") or ())][:MAX_SOURCES]
    if verdict == "send":
        if not 1 <= len(findings) <= MAX_FINDINGS:
            raise ValueError(f"send needs 1 to {MAX_FINDINGS} findings; say `nothing` when nothing needs the user")
        for f in findings:
            if f.get("category") not in CATEGORIES or not str(f.get("text") or "").strip():
                raise ValueError(f"each finding needs text and a category from {', '.join(CATEGORIES)}")
            if f.get("ref") and f["ref"] not in refs:
                raise ValueError(f"finding ref {f['ref']!r} is not a context ref of this packet")
        findings = [{**f, "text": line(f["text"], 300)} for f in findings]
    elif findings:
        raise ValueError("findings belong to verdict send")
    prefs = preferences(k.home)
    with k.store.atomic():
        row = (k.store.meta(NOW) or {}) if asked else rows(k).get(key)
        if row and (row.get("done_at") or row.get("state") == "failed"):
            return {"result": "existing"}
        out = {"result": "nothing"}
        quiet = not asked and not prefs["checkin_all_clear"]
        if verdict == "send" or not quiet:
            start = row.get("start") if row and row.get("start") else now
            life = NOW_LIFE if asked else SLOTS[slot][3]
            text = text_of(slot, findings, sources) if verdict == "send" else (
                "Nothing needs you right now." if asked else f"{SLOTS[slot][2]}: nothing needs you. " + (
                    f"Read: {', '.join(sources)}." if sources else "No live source was read."))
            out = write(k, key, slot, now, text, asked=asked,
                        origin={"packet_id": i["packet_id"], "item_ref": i["ref"]}, expires=now + life if asked else max(now, start) + life,
                        priority="urgent" if asked else "ordinary", cited=[f["ref"] for f in findings if f.get("ref")])
        close(k, key, now)
    return out


def request(k, now):
    """Check In Now: one packet for the next run of the check-in job. {"result": "requested" | "pending"}; a missing or
    paused job is an error, so the caller says so at once."""
    job = k.adapter.cron.job(JOB)
    if not job:
        raise ValueError("the check-in job is not installed; reload the plugin or run the install again")
    if not job.get("enabled", True):
        raise ValueError("the check-in job is paused; resume muse-daily-checkin first")
    with k.store.atomic():
        want = k.store.meta(NOW) or {}
        if want.get("state") in ("requested", "offered") and now - want["at"] < NOW_TIMEOUT:
            return {"result": "pending"}
        k.store.set_meta(NOW, {"state": "requested", "at": now})
    k.adapter.cron.wake(job["id"])
    return {"result": "requested"}


def tick(k, now):
    """Tick step: a row for every slot that started (so one that never ran shows as missed), old rows dropped, and a
    Check In Now nobody answered in 20 minutes ends in a plain failure notice, once."""
    try:
        prefs = preferences(k.home)
    except ValueError:
        return 0
    n = 0
    for e in k.store.query("packet", state="expired", since=now - D):  # an unanswered packet keeps no titles either
        if e["payload"].get("job") == "checkin" and clipped(e["payload"]) != e["payload"].get("context"):
            patch(k.store, e["id"], reason="checkin:scrub", payload={"context": clipped(e["payload"])}, now=now)
    with k.store.atomic():
        state = dict(rows(k))
        for name, key, start in started(k, prefs, now):
            if key not in state:
                state[key], n = {"slot": name, "start": start, "tries": 0}, n + 1
        state = {key: r for key, r in state.items() if r["start"] > now - KEEP}
        if state != rows(k):
            k.store.set_meta(META, state)
        want = k.store.meta(NOW) or {}
        if want.get("state") in ("requested", "offered") and now - want["at"] >= NOW_TIMEOUT:
            key = f"now:{int(want['at'])}"
            write(k, key, "now", now, "Check In Now did not finish: no run answered in time. Nothing was retried; ask again "
                  "from the dashboard when you want one.", asked=True, expires=now + NOW_LIFE, priority="urgent", outcome="failed")
            k.store.set_meta(NOW, {**want, "state": "failed", "done_at": now})
            n += 1
    return n


def missed(k, now):
    """Keys of the slots (last 2 days) that started over 185 minutes ago and were neither answered nor judged quiet."""
    return sorted(key for key, r in rows(k).items()
                  if r["start"] <= now - MISSED_AFTER and not r.get("done_at") and r["start"] > now - 2 * D)
