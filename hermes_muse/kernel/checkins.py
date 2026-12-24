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
those); open loops (T29) own what was raised in a chat and are not listed here. No external action is ever taken.
"""
import json
import logging
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from ..host.sessions import redact
from . import candidates, claims, commitments, notifier, recheck
from .common import D, H, local_day, patch, preferences
from .store import keys

log = logging.getLogger(__name__)
JOB = "daily-checkin"
META, NOW = "checkins", "checkin_now"        # {"<day>:<slot>": row}, and the one Check In Now request
TOPIC = notifier.CHECKIN_TOPIC
SLOTS = {  # name -> (preference that turns it on besides checkin_enabled, time preference, heading, notice life)
    "morning": (None, "checkin_time", "Morning check-in", 6 * H),
    "midday": ("midday_checkin", "midday_time", "Midday check-in", 6 * H),
    "evening": ("evening_lookahead", "evening_time", "Heads-up for tomorrow", 14 * H),
}
CATEGORIES = ("overdue", "prepared", "goal", "connection")
NEEDS_REF = ("overdue", "prepared")  # what forget must be able to reach
WINDOW, RETRY_GAP, MISSED_AFTER, KEEP = 3 * H, 30 * 60, 185 * 60, 3 * D
NOW_TIMEOUT, NOW_LIFE = 20 * 60, 6 * H
MAX_FINDINGS, MAX_SOURCES, MAX_ROWS, SOON = 3, 6, 3, 4 * H
TOLD, ASK_AGE, PREPARED_AGE = 2 * D, 7 * D, 3 * D
CONTEXT_LISTS = ("overdue", "soon", "asks", "prepared", "goals")
# Prepared notices (v0.9, preference `interactive`): a due code reminder, loop or date is checked once before it goes.
PREP_TOPICS = (notifier.COMMITMENT_TOPIC, notifier.LOOP_TOPIC, notifier.DATES_TOPIC)
NOTICE_PREP_DAILY, NOTICE_COUNTS = 8, "notice_prep_counts"  # its own, lower cap: a commitment's `prepare` keeps all 12 of PREP_DAILY
PREP_NEAR, PREP_MIN, TAIL = commitments.NOTICE_LEAD, 120, 2  # requested this close to eligibility; messages of context


def rows(k):
    return k.store.meta(META, {}) or {}


def start_of(prefs, name, day, tz):
    hour, minute = map(int, prefs[SLOTS[name][1]].split(":"))
    return local_boundary(datetime.combine(day, time(hour, minute)), tz).timestamp()


def enabled(prefs):
    """Names of the slots that are on: nothing without the master switch or while `proactive` is off."""
    if not prefs["checkin_enabled"] or not prefs["proactive"]:
        return ()
    return tuple(name for name, (flag, *_rest) in SLOTS.items() if not flag or prefs[flag])


def started(k, prefs, now):
    """[(name, row key, start)] of the enabled slots, on an active day, that have started and whose window is not over
    (yesterday's too, so a window that crosses midnight can still retry)."""
    tz = k.tz()
    today = datetime.fromtimestamp(now, tz).date()
    out = []
    for day in (today - timedelta(days=1), today):
        for name in enabled(prefs):
            target = day + timedelta(days=1) if name == "evening" else day  # the night before an active day
            if prefs["checkin_days"] == "weekdays" and target.weekday() > 4:
                continue
            if (start := start_of(prefs, name, day, tz)) <= now < start + WINDOW:
                out.append((name, f"{day.isoformat()}:{name}", start))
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


def model_line(value, known, limit):
    """What a model wrote, as one redacted line: no attachment directive, and no link or absolute path the packet did
    not hold (it would be a way to move what a run read into a click or a file)."""
    text = recheck.MEDIA.sub("", recheck.plain(str(value or "")))
    for found in sorted(recheck.links(text) - recheck.links(known), key=len, reverse=True):
        text = text.replace(found, "")
    return line(text, limit)


def gather(k, now):
    """The Store's part of a check-in, each list at most MAX_ROWS rows of refs and short redacted titles: overdue
    commitments and those due within 4 hours, unanswered questions, prepared work, goals whose check is due. Empty lists
    are omitted. What a job run may not see (private notices, anything naming a Sensitive page, everything while the pages
    cannot be read) is left out, as it is for the patrol."""
    seen, brief = told(k, now)
    view, offerable = claims.veil(k), claims.offerable(k)

    def clear(*texts):
        return offerable({"payload": {"subject": " ".join(texts)}})

    def shown(e):
        return not view(e)["payload"].get("hidden")

    out = {}
    if not brief:
        commits = [e for e in k.store.query("commitment", state="open") if e["payload"].get("due_at")
                   and f"commitment:{e['id']}" not in seen and clear(e["payload"].get("what") or "")]
        out["overdue"] = [{"ref": f"commitment:{e['id']}", "what": line(e["payload"].get("what")), "due_at": e["payload"]["due_at"]}
                          for e in commits if e["payload"]["due_at"] <= now]
        out["soon"] = [{"ref": f"commitment:{e['id']}", "what": line(e["payload"].get("what")), "due_at": e["payload"]["due_at"]}
                       for e in commits if now < e["payload"]["due_at"] <= now + SOON]
        out["asks"] = [{"ref": e["id"], "title": line(e["payload"].get("title") or notifier.text_of(e["payload"]), 120),
                        "at": e["payload"].get("dispatched_at") or e["state_since"]}
                       for e in k.store.query("notice", state="sent", since=now - ASK_AGE)
                       if e["payload"].get("kind") == "ask" and not e["payload"].get("answer") and not e["payload"].get("forgotten")
                       and shown(e)]
        out["goals"] = [{"ref": e["natural_key"], "title": line(e["payload"].get("title"), 120), "at": e["deadline"]}
                        for e in k.store.due(now, kind="goal")
                        if e["natural_key"] not in seen and clear(e["payload"].get("title") or "")]
    out["prepared"] = [{"ref": e["id"], "title": line(e["payload"].get("title"), 120), "at": e["state_since"]}
                       for e in k.store.query("notice", state="sent", since=now - PREPARED_AGE)
                       if e["payload"].get("artifact") and not e["payload"].get("feedback") and not e["payload"].get("forgotten")
                       and shown(e)]
    return {name: rows[:MAX_ROWS] for name, rows in out.items() if rows}


def worth(found, since):
    """The midday rule: something due within 4 hours, or anything that became due or appeared since the last slot."""
    return any(r.get("due_at", r.get("at", 0)) > since for rs in found.values() for r in rs)


def due_slot(k, prefs, now):
    """(name, row key, start, row) of the slot to offer now, else None."""
    state = rows(k)
    for name, key, start in started(k, prefs, now):
        row = state.get(key) or {"tries": 0}
        if row.get("done_at") or row["tries"] >= 2:
            continue
        if row["tries"] == 1 and now < row["offered_at"] + RETRY_GAP:
            continue
        return name, key, start, row
    return None


def base(want):
    """When the clock of a Check In Now request starts: its offer once a run has it, else the request."""
    return want.get("offered_at") or want["at"]


def waiting(want, now):
    return want.get("state") in ("requested", "offered") and now - base(want) < NOW_TIMEOUT


def items(k, n, now, offered):
    """(packet items, context) of the one check-in to offer: a requested Check In Now, else the slot that is due."""
    if (reminder := commitments.prep_item(k, now) or notice_item(k, now)):  # a prepared reminder is the whole packet
        tail = _tail(k, now) if "notice" in reminder else None
        return [reminder], {"slot": "reminder", "local_day": local_day(now, k.tz()), "max_reads": 10, "standing_rules": recheck.standing_rules(k),
                            "now": datetime.fromtimestamp(now, k.tz()).isoformat(timespec="minutes"), **({"tail": tail} if tail else {})}
    prefs = preferences(k.home)
    want = k.store.meta(NOW)
    if want and want["state"] == "requested" and waiting(want, now):
        slot, key, heading, last = "now", f"now:{int(want['at'])}", "Check-in", 0
    else:
        if not (found := due_slot(k, prefs, now)):
            return [], {}
        slot, key, _, _ = found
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
        if i["kind"] == "reminder":
            offer_notice(k, i, now) if "notice" in i else commitments.offered(k, i, now)
        if i["kind"] != "checkin":
            continue
        with k.store.atomic():
            if i["slot"] == "now":
                k.store.set_meta(NOW, {**k.store.meta(NOW), "state": "offered", "offered_at": now})
                continue
            state = dict(rows(k))
            row = state.get(i["key"]) or {"slot": i["slot"], "start": now, "tries": 0}
            k.store.set_meta(META, {**state, i["key"]: {**row, "tries": row["tries"] + 1, "offered_at": now}})


def close(k, key, now, *, quiet=False, notice=None):
    with k.store.atomic():
        if key.startswith("now:"):
            k.store.set_meta(NOW, {**(k.store.meta(NOW) or {}), "state": "done", "done_at": now, **({"notice": notice} if notice else {})})
            return
        state = dict(rows(k))
        if key in state:
            k.store.set_meta(META, {**state, key: {**state[key], "done_at": now, **({"quiet": True} if quiet else {})}})


def clipped(payload):
    """A packet's context kept after it is answered or expired: refs only, never the titles it carried."""
    context = payload.get("context") or {}
    return {**{n: [{"ref": r["ref"]} for r in context[n]] for n in CONTEXT_LISTS if context.get(n)},
            **{n: context[n] for n in ("slot", "local_day") if n in context}}


def clipped_items(payload):
    """A packet's items kept after it is answered or expired: a reminder item loses its title and instruction."""
    return [{n: i[n] for n in ("kind", "ref", "commitment", "due", "notice") if n in i} if i["kind"] == "reminder" else i
            for i in payload.get("items") or ()]


def scrub(k, refs, now):
    """Forget: drop these refs from the context of every check-in packet that still holds them (a forgotten thing is not
    offered, and an issued packet keeps no copy of its title)."""
    refs = set(refs)
    for e in k.store.query("packet"):
        context = e["payload"].get("context") or {}
        if e["payload"].get("job") == "checkin" and any(i["kind"] == "reminder" and f"commitment:{i['commitment']}" in refs
                                                         for i in e["payload"].get("items") or ()):
            patch(k.store, e["id"], reason="forget", now=now, payload={"items": clipped_items(e["payload"])})
        if e["payload"].get("job") == "checkin" and any(r.get("ref") in refs for n in CONTEXT_LISTS for r in context.get(n, ())):
            kept = {n: [r for r in context[n] if r.get("ref") not in refs] if n in CONTEXT_LISTS else context[n] for n in context}
            # an issued packet remembers the ids (not the words) it lost, so a late answer citing one is dropped, not refused
            gone = sorted({*context.get("gone", ()), *(r["ref"] for n in CONTEXT_LISTS for r in context.get(n, ()) if r.get("ref") in refs)})
            patch(k.store, e["id"], reason="forget", now=now, payload={"context": {
                **{n: v for n, v in kept.items() if v or n not in CONTEXT_LISTS}, **({"gone": gone} if e["state"] == "issued" else {})}})


def live(k, ref):
    """Whether the entity a context `ref` names still exists and is not forgotten: a commitment, a notice or a goal."""
    store = k.store
    if ref.startswith("commitment:"):
        e = store.get(ref[len("commitment:"):])
    elif ref.startswith("notice:"):
        e = store.get(ref)
    else:
        e = next(iter(store.query("goal", natural_key=ref)), None)
    return bool(e) and not e["payload"].get("forgotten")


def refs_of(context):
    return {r["ref"] for n in CONTEXT_LISTS for r in context.get(n, ())}


def write(k, key, slot, now, text, *, asked, expires, priority="ordinary", outcome="", cited=(), origin=None):
    """One check-in notice through the ordinary gates. `asked` (Check In Now) is urgent, never withdrawn as unprompted and
    not counted in or cut by urgent_per_day: the user asked for it, so it is delivered now, whatever the hour."""
    contract = {"type": "awaited", "freshness": "volatile", "topic_key": f"{TOPIC}:{key}",
                **({"urgent_reason": "the user asked for a check-in right now"} if priority == "urgent" else {})}
    made = notifier.draft(k, text=text, priority=priority, title=SLOTS[slot][2] if slot in SLOTS else "Check-in", topic=TOPIC,
                          evidence=[f"checkin:{key}", *cited], contract=contract, model_text=True, expires=expires, origin=origin,
                          notice_key=keys.checkin_notice_key(key, outcome), now=now,
                          extra={"checkin": slot, **({"asked": True} if asked else {})})
    return {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}


def text_of(slot, findings, sources):
    head = SLOTS[slot][2] if slot in SLOTS else "Check-in"
    body = [f"- {f['text']}" for f in findings]
    return "\n".join([head, *body, reported(sources)])[:notifier.TEXT_MAX]


def reported(sources):
    """Honest about what is known: the model says which sources it read; Muse has not confirmed it."""
    return f"Sources reported: {', '.join(sources)}." if sources else "No live source was reported."


def submit(k, i, r, now):
    """send or nothing on one check-in item."""
    verdict = r.get("verdict")
    if verdict not in ("send", "nothing"):
        raise ValueError("a check-in item takes verdict send or nothing")
    key, slot = i["key"], i["slot"]
    asked = slot == "now"
    packet = k.store.get(i["packet_id"])
    context = (packet["payload"].get("context") or {}) if packet else {}
    refs, known = refs_of(context) | set(context.get("gone", ())), json.dumps(context, ensure_ascii=False)
    findings = r.get("findings") or []
    sources = [s for s in (model_line(s, known, 100) for s in (r.get("sources") or ())) if s][:MAX_SOURCES]
    if verdict == "send":
        if not 1 <= len(findings) <= MAX_FINDINGS:
            raise ValueError(f"send needs 1 to {MAX_FINDINGS} findings; say `nothing` when nothing needs the user")
        for f in findings:
            if f.get("category") not in CATEGORIES or not str(f.get("text") or "").strip():
                raise ValueError(f"each finding needs text and a category from {', '.join(CATEGORIES)}")
            if f.get("ref") and f["ref"] not in refs:
                raise ValueError(f"finding ref {f['ref']!r} is not a context ref of this packet")
            if f["category"] in NEEDS_REF and not f.get("ref"):
                raise ValueError(f"a {f['category']} finding needs the `ref` of the context entry it is about")
        findings = [{**f, "text": model_line(f["text"], known, 300)} for f in findings]
        if not all(f["text"] for f in findings):
            raise ValueError("a finding has no text left after links and attachments were removed")
        # what was forgotten (or is gone) while the model worked is not told; with nothing left it is a quiet answer
        findings = [f for f in findings if not f.get("ref") or live(k, f["ref"])]
        verdict = verdict if findings else "nothing"
    elif findings:
        raise ValueError("findings belong to verdict send")
    prefs = preferences(k.home)
    with k.store.atomic():
        want = k.store.meta(NOW) or {}
        if asked and key != f"now:{int(want.get('at', 0))}":
            raise ValueError("this Check In Now is no longer current")
        row = want if asked else rows(k).get(key)
        if row and (row.get("done_at") or row.get("state") == "failed"):
            return {"result": "existing"}
        out = {"result": "nothing"}
        if verdict == "send" or asked or prefs["checkin_all_clear"]:
            start = row.get("start") if row and row.get("start") else now
            text = text_of(slot, findings, sources) if verdict == "send" else (
                "Nothing needs you right now." if asked else f"{SLOTS[slot][2]}: nothing needs you. {reported(sources)}")
            out = write(k, key, slot, now, text, asked=asked, expires=now + NOW_LIFE if asked else max(now, start) + SLOTS[slot][3],
                        origin={"packet_id": i["packet_id"], "item_ref": i["ref"]}, priority="urgent" if asked else "ordinary",
                        cited=[f["ref"] for f in findings if f.get("ref")])
        close(k, key, now, notice=out.get("notice"))
    return out


def status(store, now):
    """Where Check In Now stands: idle, requested, offered, done or failed; once there is a notice, its state, the reason
    of its last move (a withdrawal says why) and, while it waits, until when."""
    want = store.meta(NOW) or {}
    out = {"state": want.get("state", "idle")}
    notice = store.get(want["notice"]) if want.get("notice") else None
    if notice:
        last = (store.events(notice["id"]) or [{}])[-1]
        wait = notice["payload"].get("next_eligible") or 0
        out["notice"] = {"id": notice["id"], "state": notice["state"], "reason": last.get("reason"),
                         **({"until": wait} if notice["state"] == "scheduled" and wait > now else {})}
    return out


def request(k, now):
    """Check In Now: one packet for the next run of the check-in job, and the status. A missing or paused job is an
    error, so the caller says so at once; a request still waiting is `pending`."""
    job = k.adapter.cron.job(JOB)
    if not job:
        raise ValueError("the check-in job is not installed; reload the plugin or run the install again")
    if not job.get("enabled", True):
        raise ValueError("the check-in job is paused; resume muse-daily-checkin first")
    with k.store.atomic():
        if waiting(k.store.meta(NOW) or {}, now):
            return {"result": "pending", "status": status(k.store, now)}
        k.store.set_meta(NOW, {"state": "requested", "at": now})
    k.adapter.cron.wake(job["id"])
    return {"result": "requested", "status": status(k.store, now)}


def fail_now(k, now):
    """A Check In Now nobody answered in 20 minutes (counted from the offer once a run had it) ends in a plain failure
    notice, once. Independent of the preferences: a notice drafted while they are invalid waits, unscheduled, for repair."""
    with k.store.atomic():
        want = k.store.meta(NOW) or {}
        if want.get("state") not in ("requested", "offered") or now - base(want) < NOW_TIMEOUT:
            return 0
        key = f"now:{int(want['at'])}"
        made = None
        try:
            made = write(k, key, "now", now, "Check In Now did not finish: no run answered in time. Nothing was retried; ask again "
                         "from the dashboard when you want one.", asked=True, expires=now + NOW_LIFE, priority="urgent", outcome="failed")
        except ValueError as exc:  # invalid preferences stop the scheduling, not the notice
            log.warning("Muse could not schedule the Check In Now failure notice: %s", exc)
            existing = k.store.query("notice", natural_key=keys.checkin_notice_key(key, "failed"), limit=1)
            made = {"notice": existing[0]["id"]} if existing else None
        if made:
            k.store.set_meta(NOW, {**want, "state": "failed", "done_at": now, "notice": made["notice"]})
        return int(bool(made))


def unsent(k, now):
    """A check-in that expired before it was delivered leaves one decision-log row (once per notice); Health counts them."""
    n = 0
    for e in k.store.query("notice", state="expired", since=now - 2 * D):
        if e["payload"].get("topic") == TOPIC and not e["payload"].get("forgotten") \
                and not any(d["reason"] == "expired" for d in candidates.decisions_of(k.store, e["id"])):
            with k.store.atomic():
                candidates.record_decision(k.store, e, stage="withdraw", reason="expired", verdict="expired", now=now, tz=k.tz())
            n += 1
    return n


def tick(k, now):
    """Tick step: a row for every enabled slot that started (so one that never ran shows as missed), rows of what is off
    or too old dropped, and the Check In Now timeout (an expired packet is clipped by packets.clip_expired)."""
    n = fail_now(k, now) + unsent(k, now)
    try:
        prefs = preferences(k.home)
    except ValueError:
        return n
    with k.store.atomic():
        state = dict(rows(k))
        for name, key, start in started(k, prefs, now):
            if key not in state:
                state[key], n = {"slot": name, "start": start, "tries": 0}, n + 1
        on = enabled(prefs)  # what is off, or paused by proactive, is not missed
        state = {key: r for key, r in state.items() if r["start"] > now - KEEP and (r.get("done_at") or r["slot"] in on)}
        if state != rows(k):
            k.store.set_meta(META, state)
    return n


def missed(k, now):
    """Keys of the slots (last 2 days) that started over 185 minutes ago and were neither answered nor judged quiet."""
    return sorted(key for key, r in rows(k).items()
                  if r["start"] <= now - MISSED_AFTER and not r.get("done_at") and r["start"] > now - 2 * D)


# -- prepared notices ------------------------------------------------------------------------------------
# The code notice is drafted as ever and its text is the fallback; this fills it before the deliver run claims it. It shares
# the reminder item, the cleaning, the job and the daily cap (commitments.PREP_DAILY) with the user's own `prepare`.
def _fallback(k, e, why, now, blocked=None):
    """The plain text goes: the prepared run is over for this notice (caller's transaction). A blocked read is added to it."""
    p = e["payload"]
    text = {"text": f"{notifier.text_of(p)}\nCould not prepare: {blocked}"[:notifier.TEXT_MAX]} if blocked else {}
    patch(k.store, e["id"], reason="prep:fallback", now=now, payload={"prep": {**(p.get("prep") or {"at": now}), "state": "fallback", "why": why}, **text})
    candidates.record_decision(k.store, k.store.get(e["id"]), stage="prepare", reason=f"prep_fallback:{why}", verdict="fallback", now=now, tz=k.tz())


def _tail(k, now):
    """The user's own last TAIL messages for a prepared run, redacted. All of them or none: one that names a Sensitive person, or
    any message while the pages cannot be read, drops the whole tail (the rule of a look-back turn)."""
    rows = [m for m in k.adapter.sessions.transcript_tail(None, now - 2 * D, 5) or [] if m.get("role") == "user"][-TAIL:]
    return rows if all(commitments._cleared(k, {"what": m["text"]}) for m in rows) else []


_wake_deliver = commitments.wake_deliver  # a notice that fell back to the plain text goes at once, not at the next cycle


def _until(k, q, now):
    """End of the wait for a prepared run: an exact-time reminder waits until its due time (offer_notice extends it by
    PREP_ON_TIME_GRACE once a run has taken it), however early it was requested or late it was drafted; any other notice
    waits PREP_TIMEOUT from the request."""
    if not q.get("on_time"):
        return now + commitments.PREP_TIMEOUT
    ref = next((r.split(":", 1)[1] for r in q.get("evidence") or [] if r.startswith("commitment:")), None)
    c = k.store.get(ref) if ref else None
    due = (c["payload"].get("due_at") if c else None) or q.get("next_eligible") or now
    return due


def prep_tick(k, now):
    """Tick step `prep`: a waiting prepared run past its `until` falls back; with `interactive` on (and `proactive`), each
    scheduled code `tell` notice of PREP_TOPICS that becomes eligible within 15 minutes gets one request (state `requested`,
    `until` = the due time for an exact-time one (due + 120 s once a run has taken it, `offer_notice`), else 20 minutes on) and the check-in job is woken once. A refusal (job off, cost
    breaker, daily cap, a Sensitive person) leaves the plain text. Returns how many notices moved."""
    n, timed_out = 0, False
    scheduled = k.store.query("notice", state="scheduled")
    for e in scheduled:
        prep = e["payload"].get("prep") or {}
        if prep.get("state") in ("requested", "offered") and now >= prep["until"]:
            with k.store.atomic():
                cur = k.store.get(e["id"])
                if cur["state"] == "scheduled" and (cur["payload"].get("prep") or {}).get("state") in ("requested", "offered"):
                    q = cur["payload"]
                    _fallback(k, cur, "not_started" if q.get("on_time") and q["prep"]["state"] == "requested" else "timeout", now)
                    n += 1
                    timed_out = timed_out or q.get("due_woken") != now  # wake_due (same tick) has already woken deliver for it
    if timed_out:
        _wake_deliver(k)
    try:
        prefs = preferences(k.home)
    except ValueError:
        return n
    if not (prefs["interactive"] and prefs["proactive"]):
        return n
    woke = None
    for e in scheduled:
        p = e["payload"]
        if (p.get("topic") not in PREP_TOPICS or p.get("kind") != "tell" or p.get("prep") or p.get("prepared") is not None
                or p.get("forgotten") or (p.get("next_eligible") or 0) > now + PREP_NEAR):
            continue
        with k.store.atomic():
            cur = k.store.get(e["id"])
            q = cur["payload"]
            if cur["state"] != "scheduled" or q.get("prep") or q.get("prepared") is not None:
                continue
            until = _until(k, q, now)
            if until - now < PREP_MIN:  # too late for an exact-time reminder to wait for a run: it goes as written
                continue
            job = k.adapter.cron.job(commitments.PREP_JOB)
            if (why := commitments._refusal(k, {"payload": {"what": notifier.text_of(q)}}, job, now, NOTICE_COUNTS, NOTICE_PREP_DAILY)):
                _fallback(k, cur, why, now)
                continue
            commitments.count(k, now, NOTICE_COUNTS)
            patch(k.store, cur["id"], reason="prep:requested", now=now, payload={"prep": {
                "state": "requested", "at": now, "tries": 0, "until": until}})
            woke, n = woke or job, n + 1
    if woke:  # once per tick, outside the transactions; a lost wake is covered by `until`
        k.adapter.cron.wake(woke["id"])
    return n


def notice_item(k, now):
    """The packet item of the oldest scheduled notice whose prepared run is requested (or was offered and its lease ran out,
    once more) and not yet over, else None. A notice that turned Sensitive meanwhile falls back instead."""
    rows = []
    for e in k.store.query("notice", state="scheduled"):
        prep = e["payload"].get("prep") or {}
        if now < prep.get("until", 0) and (prep.get("state") == "requested" or prep.get("state") == "offered"
                                           and prep["tries"] < commitments.PREP_TRIES and commitments.reoffer(k, prep, now)):
            rows.append(e)
    for e in sorted(rows, key=lambda e: (e["payload"]["prep"]["at"], e["id"])):
        p = e["payload"]
        if not commitments._cleared(k, {"what": notifier.text_of(p)}):
            with k.store.atomic():
                cur = k.store.get(e["id"])
                if cur["state"] == "scheduled":
                    _fallback(k, cur, "veiled", now)
            continue
        return {"kind": "reminder", "ref": "r1", "notice": e["id"], "subject": (p.get("evidence") or [""])[0], "title": p.get("title") or "",
                "text": notifier.text_of(p), "prepare": None,
                "due_local": datetime.fromtimestamp(max(p.get("next_eligible") or now, now), k.tz()).isoformat(timespec="minutes")}
    return None


def offer_notice(k, i, now):
    """Packet built with this notice item: count the try."""
    with k.store.atomic():
        e = k.store.get(i["notice"])
        prep = (e or {"payload": {}})["payload"].get("prep")
        if prep and prep["state"] in ("requested", "offered"):
            until = {"until": _until(k, e["payload"], now) + commitments.PREP_ON_TIME_GRACE} if e["payload"].get("on_time") else {}
            patch(k.store, e["id"], reason="prep:offered", now=now, payload={"prep": {**prep, "state": "offered", "tries": prep["tries"] + 1, "offered_at": now, **until}})


def prepared(k, i, r, now):
    """The check-in run's answer (send or nothing) to one notice item. A `send` replaces the notice text once; nothing, empty,
    a done-claim, a late answer or a notice that is no longer waiting leave the plain text, and nothing is sent twice."""
    verdict = r.get("verdict")
    if verdict not in ("send", "nothing"):
        raise ValueError("a reminder item takes verdict send or nothing")
    if r.get("findings"):
        raise ValueError("findings belong to a check-in item, not a reminder")
    if r.get("prepared") is not None:
        raise ValueError("a file or draft belongs to a commitment with its own prepare, not to this reminder")
    if verdict == "nothing" and r.get("text") is not None:
        raise ValueError("text belongs to verdict send")
    from . import deck
    blocked = commitments._clean(r.get("blocked"), commitments.BLOCKED_MAX, [0]) or None
    with k.store.atomic():
        e = k.store.get(i["notice"])
        prep = (e or {"payload": {}})["payload"].get("prep") or {}
        if not e or e["state"] != "scheduled" or prep.get("state") not in ("requested", "offered") or now >= prep["until"]:
            if e and e["payload"].get("prep"):
                candidates.record_decision(k.store, e, stage="prepare", reason="prep_late", verdict="duplicate", now=now, tz=k.tz())
            return {"result": "existing"}
        text = commitments._clean(r.get("text"), commitments.PREP_TEXT, [commitments.LINKS_MAX]) if verdict == "send" else ""
        if not text:
            _fallback(k, e, "empty", now, blocked)
            out = {"result": "fallback", "why": "empty"}
        elif deck.DONE_CLAIM.search(text):
            _fallback(k, e, "claim", now, blocked)
            out = {"result": "fallback", "why": "claim"}
        else:
            patch(k.store, e["id"], reason="prep:done", now=now, payload={"text": text[:notifier.TEXT_MAX], "prepared": True, "prep": {**prep, "state": "done"}})
            out = {"result": "prepared"}
    job = k.adapter.cron.job(notifier.DELIVER)  # the wait is the run, not the 10-minute delivery cycle
    if job:
        k.adapter.cron.wake(job["id"])
    return {**out, "notice": i["notice"]}
