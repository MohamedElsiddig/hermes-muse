"""The live part of the Briefing (pref `briefing_live`, default on; kernel.brief owns the slots, the text and the notice).

The `daily-checkin` job is gated by code: a Briefing slot that is open and live offers it one `checkin` item (the model reads
the user's live sources with its own tools and answers `send`, up to 3 findings and the sources it read, or `nothing`); with no
live slot, no Check In Now and no prepared reminder its packet is empty and no model wakes. A slot is offered at most twice and
waits 20 minutes for its answer; after that, or when the job is off, `brief.due` sends the code sections alone. A slot not
answered 185 minutes after it started is missed; Health `checkin_missed` says so, nothing is sent late and nothing runs twice.
`submit` drafts the slot's one notice: an opener line (`brief.OPENERS`), the code sections, then the findings (cleaned of attachment
directives and links the packet did not hold), `I couldn't check Mail (not connected).` from the source rows failing right now (code,
`routes.gaps`) and `I also checked Home and Tasks.` as the model reported it (Muse cannot confirm it), by the user's own names, never source ids. It is a code
notice (topic muse-brief), so quiet hours, budgets, `blocked_topics` and the other code gates apply; nothing is paced, rated
into learned quieting or held by the model-notice cooldowns. Nothing is sent when there is nothing to say, unless
`briefing_all_clear`.

**Brief me now** (`request`, dashboard `POST /checkin`) is one packet for the user's explicit ask. It always ends in a notice:
the Briefing (code sections and findings), "nothing needs you", or a plain failure when no run answered within 20 minutes. It
is one-shot, never retried, ignores `proactive`/`shadow` and the quiet hours (urgent, within `urgent_per_day`).

Whose case it is: detectors, maintenance questions, fade questions and reminders write notices that cite a goal or
commitment; a midday Briefing leaves out anything such a notice already named in the last 2 days. It never reads conversations (1.0.17: but for the user's own last messages, given to a morning or evening run only when the day has something to connect)
(the look-back owns those); open loops (T29) own what was raised in a chat and are not listed here. No external action is ever
taken.
"""
import json
import logging
import re
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from ..host.sessions import redact
from . import brief, candidates, claims, commitments, companion, day as daymod, followups, intake, notifier, offers, packs, recheck, routes
from .common import D, H, clip, clock_style, local_day, patch, preferences
from .store import keys

log = logging.getLogger(__name__)
JOB = "daily-checkin"
NOW, TOPIC, rows = "checkin_now", notifier.BRIEF_TOPIC, brief.rows  # the one Brief me now request; slot rows live in meta `checkins`
CATEGORIES = ("overdue", "prepared", "goal", "connection")
DAY_SLOTS, RECENT, RECENT_MESSAGES = ("morning", "evening"), 6 * H, 5  # the Briefings that connect the day (1.0.17); how far back the user's own messages go
NEEDS_REF = ("overdue", "prepared")  # what forget must be able to reach
MISSED_AFTER, KEEP, TRIES = 185 * 60, 3 * D, 2
NOW_TIMEOUT, NOW_LIFE = 20 * 60, 6 * H
MAX_FINDINGS, MAX_SOURCES, MAX_ROWS, SOON = 3, 6, 3, brief.SOON
TOLD, ASK_AGE, PREPARED_AGE = 2 * D, 7 * D, 3 * D
CONTEXT_LISTS = ("overdue", "soon", "asks", "prepared", "goals", "focus", "week", "day")  # `hints` (refs and a line each) are scrubbed alongside, never kept
# Prepared notices (v0.9, preference `interactive`): a due code reminder, loop or date is checked once before it goes.
PREP_TOPICS = (notifier.COMMITMENT_TOPIC, notifier.LOOP_TOPIC, notifier.DATES_TOPIC, notifier.SUBSCRIPTIONS_TOPIC, notifier.COMMITMENT_SUGGESTION_TOPIC)
NOTICE_PREP_DAILY, NOTICE_COUNTS = 8, "notice_prep_counts"  # its own, lower cap: a commitment's `prepare` keeps all 12 of PREP_DAILY
PREP_MARGIN = 300  # a notice is prepared only if it outlives the wait by this much
PREP_NEAR, PREP_MIN, TAIL = commitments.NOTICE_LEAD, 120, 2  # requested this close to eligibility; messages of context


def told(k, now):
    """Goal ids and `commitment:<id>` refs a live or recent notice already names (detectors, maintenance and fade
    questions, reminders): what a midday Briefing must not say a second time. A Briefing itself does not count."""
    seen = set()
    for e in k.store.query("notice", since=now - TOLD):
        p = e["payload"]
        if e["state"] in notifier.LIVE and p.get("topic") != TOPIC:
            seen.update(filter(None, [p.get("goal_id"), *(p.get("evidence") or ())]))
    return seen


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
    """The Store's part of the live packet, each list at most MAX_ROWS rows of refs and short redacted titles: overdue
    commitments and those due within 4 hours, unanswered questions, prepared work, goals whose check is due. Empty lists
    are omitted. What a job run may not see (private notices, anything naming a Sensitive page, everything while the pages
    cannot be read) is left out, as it is for the patrol."""
    seen = told(k, now)
    view, offerable = claims.veil(k), claims.offerable(k)

    def clear(*texts):
        return offerable({"payload": {"subject": " ".join(texts)}})

    def shown(e):
        return not view(e)["payload"].get("hidden")

    out = {}
    commits = [e for e in k.store.query("commitment", state="open") if e["payload"].get("due_at") and commitments.shared(e)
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
    """(name, row key, start, row) of the live slot to offer now, else None: open, not answered, offered fewer than TRIES times
    and still inside its 20-minute wait (counted from the first offer)."""
    if not brief.live(prefs):
        return None
    state = rows(k)
    for name, key, start in brief.started(k, prefs, now):
        row = state.get(key) or {"tries": 0}
        if not row.get("done_at") and row["tries"] < TRIES and now < (row.get("offered_at") or start) + brief.LIVE_WAIT:
            return name, key, start, row
    return None


def slot_wanted(k, now):
    """Whether a live slot waits for the job (a failed run wakes it again at once)."""
    try:
        return due_slot(k, preferences(k.home), now) is not None
    except ValueError:
        return False


def base(want):
    """When the clock of a Check In Now request starts: its offer once a run has it, else the request."""
    return want.get("offered_at") or want["at"]


def waiting(want, now):
    return want.get("state") in ("requested", "offered") and now - base(want) < NOW_TIMEOUT


def items(k, n, now, offered):
    """(packet items, context) of the one check-in to offer: a requested Check In Now, else the slot that is due."""
    if (reminder := commitments.prep_item(k, now) or notice_item(k, now)):  # a prepared reminder is the whole packet
        tail = _tail(k, now) if "notice" in reminder else None
        full = reminder.get("depth") == "full"
        pack = {"day": daymod.context(k, now, now + 36 * H, now)["rows"], "maps": packs.maps(k),
                "weather_context": bool(preferences(k.home).get("weather_context"))} if full else {}
        return [reminder], {"slot": "reminder", "local_day": local_day(now, k.tz()), "max_reads": 1 if reminder.get("depth") == "light" else 10,
                            **pack, "standing_rules": recheck.standing_rules(k),
                            "now": datetime.fromtimestamp(now, k.tz()).isoformat(timespec="minutes"), **routes.checkin_context(k), **({"tail": tail} if tail else {})}
    prefs = preferences(k.home)
    want = k.store.meta(NOW)
    if want and want["state"] == "requested" and waiting(want, now):
        slot, key, heading = "now", f"now:{int(want['at'])}", "Briefing"
    else:
        if not (found := due_slot(k, prefs, now)):
            return [], {}
        slot, key, start, _ = found
        heading = brief.SLOTS[slot][1]
        day = key.split(":")[0]
        last = max((r.get("done_at") or 0 for r in rows(k).values()), default=0)
        if slot == "midday" and not (worth(gather(k, now), last) or brief.sections(k, now, k.tz(), slot, [], brief.since_of(k, day))):
            close(k, key, now, quiet=True)  # nothing to say: the slot is spent without waking a model
            return [], {}
    offerable = claims.offerable(k)
    found = {**gather(k, now), **({"focus": f} if (f := [r for r in brief.focus_rows(k, now) if offerable({"payload": {"subject": r["title"]}})]) else {})}
    tomorrow = (datetime.fromtimestamp(now, k.tz()).date() + timedelta(days=1)).isoformat() if slot == "evening" else None
    connect = connected(k, slot, now, prefs["briefing_weekly"]) if slot in DAY_SLOTS else {}
    context = {"slot": slot, "local_day": local_day(now, k.tz()), "now": datetime.fromtimestamp(now, k.tz()).isoformat(timespec="minutes"),
               **found, **connect, "standing_rules": recheck.standing_rules(k), "max_findings": MAX_FINDINGS, "max_reads": 10, **routes.checkin_context(k),
               **({"tomorrow": tomorrow, "weather_context": bool(prefs.get("weather_context"))} if tomorrow else {})}
    return [{"kind": "checkin", "ref": "c1", "slot": slot, "key": key, "title": heading,
             **({"hint_rules": [h["rule"] for h in connect["hints"]]} if connect.get("hints") else {})}], context


def recent(k, now):
    """The user's own last messages (6 h, at most 5, redacted; the patrol's list) so a chat counts as a source of the day. All of them
    or none: one that names a Sensitive person, or any message while the pages cannot be read, drops them all (the rule of `_tail`)."""
    rows = [{"at": routes.stamp(k, t["at"], "seconds"), "text": clip(t["text"], 500)} for t in k.adapter.sessions.user_turns(now - RECENT) or ()
            if not intake.forgotten(k.store, keys.signal_key(t["session_id"], t["ref"]))][-RECENT_MESSAGES:]
    return rows if all(commitments._cleared(k, {"what": m["text"]}) for m in rows) else []


def connected(k, slot, now, weekday=None):
    """What a morning or evening Briefing may connect (1.0.17): `day` (the veiled timeline: now to +36 h, or tomorrow 00:00 to the day after
    at 12:00), `hints` (sense checks that point, never words) and `recent_user_messages`. Empty parts are left out, so with nothing
    to connect the packet is what it always was. On the plan day (`briefing_weekly`) the morning one looks 7 days ahead and adds `week`:
    the Focus candidates, those that slipped marked (1.0.19)."""
    tz = k.tz()
    week = []
    if slot == "evening":
        tomorrow = datetime.fromtimestamp(now, tz).date() + timedelta(days=1)
        start, end = (local_boundary(datetime.combine(tomorrow, time(h)) + timedelta(days=d), tz).timestamp() for h, d in ((0, 0), (12, 1)))
    else:
        plan = slot == "morning" and brief.plan_day(now, tz, weekday)
        start, end = now, now + (7 * D if plan else 36 * H)
        if plan:
            offerable = claims.offerable(k)
            week = [r for r in brief.plan_rows(k, now, tz, weekday) if offerable({"payload": {"subject": r["title"]}})]
    found = daymod.context(k, start, end, now)
    if not (found["rows"] or found["hints"] or week):  # messages only help connect something: an empty day is the packet it always was
        return {}
    return {name: v for name, v in (("day", found["rows"]), ("hints", found["hints"]), ("week", week), ("recent_user_messages", recent(k, now))) if v}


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
            if i.get("hint_rules") and not row["tries"]:  # the first offer of the slot; a second try is the same hints
                daymod.offered(k, [{"rule": r} for r in i["hint_rules"]], now)
            k.store.set_meta(brief.META, {**state, i["key"]: {**row, "tries": row["tries"] + 1, "offered_at": now}})


def close(k, key, now, *, quiet=False, notice=None):
    with k.store.atomic():
        if key.startswith("now:"):
            k.store.set_meta(NOW, {**(k.store.meta(NOW) or {}), "state": "done", "done_at": now, **({"notice": notice} if notice else {})})
            return
        state = dict(rows(k))
        if key in state:
            k.store.set_meta(brief.META, {**state, key: {**state[key], "done_at": now, **({"quiet": True} if quiet else {})}})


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
        if e["payload"].get("job") == "checkin" and any(i["kind"] == "reminder" and f"commitment:{i.get('commitment')}" in refs
                                                         for i in e["payload"].get("items") or ()):
            patch(k.store, e["id"], reason="forget", now=now, payload={"items": clipped_items(e["payload"])})
        if e["payload"].get("job") == "patrol" and any(r.get("ref") in refs for r in (context.get("pack") or {}).get("day", ())):
            patch(k.store, e["id"], reason="forget", now=now, payload={"context": {n: v for n, v in context.items() if n != "pack"}})
        named = [h for h in context.get("hints", ()) if refs & set(h.get("refs", ()))]
        if e["payload"].get("job") in ("checkin", "ponder") and (named or any(r.get("ref") in refs for n in CONTEXT_LISTS for r in context.get(n, ()))):
            kept = {n: [r for r in context[n] if r.get("ref") not in refs] if n in CONTEXT_LISTS else context[n] for n in context}
            if named:  # a hint's line carries titles: one that cites a forgotten ref goes whole
                kept["hints"] = [h for h in context["hints"] if h not in named]
            # an issued packet remembers the ids (not the words) it lost, so a late answer citing one is dropped, not refused
            gone = sorted({*context.get("gone", ()), *(r["ref"] for n in CONTEXT_LISTS for r in context.get(n, ()) if r.get("ref") in refs)})
            patch(k.store, e["id"], reason="forget", now=now, payload={"context": {
                **{n: v for n, v in kept.items() if v or n not in (*CONTEXT_LISTS, "hints")}, **({"gone": gone} if e["state"] == "issued" else {})}})


def live(k, ref):
    """Whether the entity a context `ref` names still exists and is not forgotten: a commitment, a notice or a goal."""
    store = k.store
    for prefix in ("commitment:", "annual_date:"):
        if ref.startswith(prefix):
            e = store.get(ref[len(prefix):])
            break
    else:
        e = store.get(ref) if ref.startswith("notice:") else next(iter(store.query("goal", natural_key=ref)), None) or store.get(ref)
    return bool(e) and not e["payload"].get("forgotten")


def refs_of(context):
    return {r["ref"] for n in CONTEXT_LISTS for r in context.get(n, ())}


def write(k, key, slot, now, text, refs, *, asked, expires=None, outcome="", cited=(), offers=False, hint_rules=None, offer_items=None):  # hint_rules: {rule: the refs of it that were cited}
    """One Briefing notice. `asked` (Brief me now) is urgent, not counted in or cut by urgent_per_day and never held for the
    quiet hours: the user asked for it, so it is delivered now, whatever the hour."""
    day, tail = key.split(":")  # `<local day>:<slot>`, or `now:<requested epoch>`
    made = brief.draft(k, slot, day, text, refs, now, now, key=keys.briefing_notice_key(day, tail, outcome),
                       priority="urgent" if asked else "ordinary", evidence=[f"briefing:{key}", *cited], expires=expires,
                       extra={"briefing": slot, **({"asked": True} if asked else {}), **({"offers": True} if offers else {}), **({"hint_rules": hint_rules} if hint_rules else {}),
                              **({"offer_items": offer_items} if offer_items else {})})
    return {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}


def live_lines(k, findings, sources, now):
    """The live part of the text: what the run found, then (from the source rows, by code) what could not be checked and (as the
    run reported it, which Muse has not confirmed) what was. Names are the user's own, never source ids."""
    return [*(f"- {f['text']}" for f in findings), *tail_lines(k, sources, now)] if findings else []


def tail_lines(k, sources, now):
    done = routes.friendly(k, sources)
    return [*routes.gaps(k, now), *([f"I also checked {routes.joined(done)}."] if done else [])]


DATE_WORDS = frozenset("monday tuesday wednesday thursday friday saturday sunday tues thurs sept march april june july august september october "
                       "november december today tomorrow tonight reminder due".split())  # words that say when, never what: not evidence of a repeat
NEWS = re.compile(r"\b(?:moved|cancel+ed|delayed|changed|rescheduled|postponed|updated|new link)\b", re.I)  # shortcut: English only; a finding saying one is news


def _what(text):
    return companion._topic_words(text) - DATE_WORDS


def restated(k, findings, refs, now):
    """The findings that do not repeat a follow-up this Briefing lists (`refs`, its numbered list). One that cites a listed follow-up
    (the ref's last part, whatever prefix it was given) says it a second time and the code part says it better. One with no ref is a repeat only
    when it shares two words, apart from the words that say when, with the follow-up's own `what` and holds no number or time that the
    follow-up lacks and says no news word (moved, cancelled, delayed...): news is never a repeat. A `connection` finding is kept: it ties items of the day together (1.0.17)."""
    rows = {}
    for r in followups.items(k, now):
        if r["ref"] in refs:
            e = k.store.get(r["ref"])
            p = e["payload"] if e else {}
            rows[r["ref"].rpartition(":")[2]] = str(p.get("what") or p.get("label") or p.get("title") or r["title"])

    def again(f):
        if f.get("ref"):
            return f["ref"].rpartition(":")[2] in rows
        if NEWS.search(f["text"]):
            return False
        said, numbers = _what(f["text"]), set(re.findall(r"\d+", f["text"]))
        return any(len(said & _what(t)) >= 2 and numbers <= set(re.findall(r"\d+", t)) for t in rows.values())
    return [f for f in findings if f.get("category") == "connection" or not again(f)]


def plumbing(text, refs, found):
    """What no user text may hold: a context ref that is an id (`commitment:…`, a hex id) or the name of a hint rule that is not a plain word."""
    bare = {x for x in refs if ":" in x or re.fullmatch(r"[0-9a-f-]{12,}", x)} | {h["rule"] for h in found or () if "_" in h["rule"]} | {"in_brief"}
    return sorted(x for x in bare if x in str(text))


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
    findings, dropped = r.get("findings") or [], []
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
        for f in findings:
            if ids := plumbing(f["text"], refs, context.get("hints")):
                raise ValueError(f"a finding is said in plain words, as to a person: it names {ids[0]!r}, which is an internal id or rule name")
        findings = [{**f, "text": model_line(f["text"], known, 300)} for f in findings]
        if not all(f["text"] for f in findings):
            raise ValueError("a finding has no text left after links and attachments were removed")
        # what was forgotten (or is gone) while the model worked is not told; with nothing left it is a quiet answer
        findings = [f for f in findings if not f.get("ref") or live(k, f["ref"])]
        verdict = verdict if findings else "nothing"
        for f in findings:  # an offer that cannot be kept drops itself, never the finding
            f["offer"], why = offers.check(k, f["offer"], refs, now) if f.get("offer") else (None, None)
            dropped += [why] if why else []
    elif findings:
        raise ValueError("findings belong to verdict send")
    prefs = preferences(k.home)
    with k.store.atomic():
        want = k.store.meta(NOW) or {}
        if asked and key != f"now:{int(want.get('at', 0))}":
            raise ValueError("this Brief me now is no longer current")
        row = want if asked else rows(k).get(key)
        if row and (row.get("done_at") or row.get("state") == "failed"):
            return {"result": "existing"}
        out = {"result": "nothing"}
        day = local_day(now, k.tz()) if asked else key.split(":")[0]
        refs, picks = [], None if asked else []  # the Briefing's own sections; Brief me now is the full morning view (and picks nothing)
        args = (k, now, k.tz(), "morning" if asked else slot, refs, 0 if asked or slot != "midday" else brief.since_of(k, day),
                None if asked else prefs["briefing_weekly"])
        lines = brief.sections(*args, picks, bool(findings or asked or prefs["briefing_all_clear"]))
        left = False
        if verdict == "send" and (kept := restated(k, findings, refs, now)) != findings:
            findings, verdict, left = kept, "send" if kept else "nothing", True  # the findings that only repeat the list are dropped
            refs.clear()
            picks = None if asked else []
            lines = brief.sections(*args, picks, bool(findings or asked or prefs["briefing_all_clear"]))
        found = live_lines(k, findings, sources, now) if verdict == "send" else routes.gaps(k, now) if left else []  # a failing source is never hidden
        if lines or found or asked or prefs["briefing_all_clear"]:
            quiet = brief.NOTHING.format("today" if slot == "morning" and not asked else "right now")
            text = "\n".join([quiet, *tail_lines(k, sources, now)]) if asked and not (lines or found) \
                else brief.compose(slot, day, lines or ([] if found else [quiet]), found or ([] if lines else tail_lines(k, sources, now)), datetime.fromtimestamp(now, k.tz()))
            cites = [f["ref"] for f in findings if f.get("ref")]
            rules = {h["rule"]: sorted(set(h["refs"]) & set(cites)) for h in context.get("hints") or () if set(h["refs"]) & set(cites)}
            found_offers = offers.merge(now, k.tz(), offers.labeled([f["offer"] for f in findings if f.get("offer")], now, k.tz(), clock_style(k.home)) if verdict == "send" else [],
                                       *(p["items"] for p in picks or ()))
            out = write(k, key, slot, now, text, refs, asked=asked, expires=now + NOW_LIFE if asked else None, cited=cites,
                        offers=bool(findings and slot in DAY_SLOTS or found_offers), hint_rules=rules, offer_items=found_offers)
            if out["result"] == "drafted" and left:
                candidates.record_decision(k.store, k.store.get(out["notice"]), stage="gate", reason="restated", verdict="duplicate", now=now, tz=k.tz())
            if out["result"] == "drafted":
                daymod.picked(k, picks or [], now)
            if out["result"] == "drafted" and rules:
                daymod.cited(k, context["hints"], cites, now)
        close(k, key, now, notice=out.get("notice"))
    return {**out, **({"offer": "dropped", "why": dropped} if dropped else {})}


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
            made = write(k, key, "now", now, "Brief me now did not finish: no run answered in time. Nothing was retried; ask again "
                         "from the dashboard when you want one.", [], asked=True, expires=now + NOW_LIFE, outcome="failed")
        except ValueError as exc:  # invalid preferences stop the scheduling, not the notice
            log.warning("Muse could not schedule the Check In Now failure notice: %s", exc)
            existing = k.store.query("notice", natural_key=keys.briefing_notice_key("now", key.split(":")[1], "failed"), limit=1)
            made = {"notice": existing[0]["id"]} if existing else None
        if made:
            k.store.set_meta(NOW, {**want, "state": "failed", "done_at": now, "notice": made["notice"]})
        return int(bool(made))


def unsent(k, now):
    """A Briefing that expired before it was delivered leaves one decision-log row (once per notice); Health counts them."""
    n = 0
    for e in k.store.query("notice", state="expired", since=now - 2 * D):
        if e["payload"].get("topic") == TOPIC and not e["payload"].get("forgotten") \
                and not any(d["reason"] == "expired" for d in candidates.decisions_of(k.store, e["id"])):
            with k.store.atomic():
                candidates.record_decision(k.store, e, stage="withdraw", reason="expired", verdict="expired", now=now, tz=k.tz())
            n += 1
    return n


def tick(k, now):
    """Tick step: a row for every live Briefing slot that started (so one that never ran shows as missed), rows of what is off
    or too old dropped, and the Brief me now timeout (an expired packet is clipped by packets.clip_expired)."""
    n = fail_now(k, now) + unsent(k, now)
    try:
        prefs = preferences(k.home)
    except ValueError:
        return n
    with k.store.atomic():
        state = dict(rows(k))
        wants = brief.live(prefs)
        for name, key, start in brief.started(k, prefs, now) if wants else ():
            if key not in state:
                state[key], n = {"slot": name, "start": start, "tries": 0}, n + 1
        on = brief.enabled(prefs) if wants else ()  # what is off, or paused by proactive, is not missed
        state = {key: r for key, r in state.items() if r["start"] > now - KEEP and (r.get("done_at") or r["slot"] in on)}
        if state != rows(k):
            k.store.set_meta(brief.META, state)
    return n


def missed(k, now):
    """Keys of the live slots (last 2 days) that started over 185 minutes ago and were neither answered, sent code-only nor judged quiet."""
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


def _pack(k, q, now):
    """{kind, depth} when this code notice is a ready pack (1.0.18): a bill (muse-subscriptions: one light read) or the evening before a
    departure (the exact-time reminder stays a light prep); else None. A trip is `full` (about 8 reads) while packs have room today and
    its kind has not been rated down, else `light` (one read)."""
    if q.get("topic") == notifier.SUBSCRIPTIONS_TOPIC:
        return {"kind": "bill", "depth": "light"}
    row = k.store.get((q.get("evidence") or [""])[0])
    if q.get("topic") == notifier.DATES_TOPIC and not q.get("on_time") and row and row["kind"] == "dated" and row["payload"]["type"] == "departure":
        return {"kind": "trip", "depth": packs.depth(k, "trip", now) if packs.room(k, now) else "light"}
    return None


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
                or p.get("forgotten") or p.get("private") or p.get("price_change") or (p.get("next_eligible") or 0) > now + PREP_NEAR):
            continue
        with k.store.atomic():
            cur = k.store.get(e["id"])
            q = cur["payload"]
            if cur["state"] != "scheduled" or q.get("prep") or q.get("prepared") is not None:
                continue
            until = _until(k, q, now)
            if until - now < PREP_MIN:  # too late for an exact-time reminder to wait for a run: it goes as written
                continue
            if cur["deadline"] is not None and cur["deadline"] < until + PREP_MARGIN:  # the hold must not outlive the notice
                continue
            job = k.adapter.cron.job(commitments.PREP_JOB)
            if (why := commitments._refusal(k, {"payload": {"what": notifier.text_of(q)}}, job, now, NOTICE_COUNTS, NOTICE_PREP_DAILY)):
                _fallback(k, cur, why, now)
                continue
            commitments.count(k, now, NOTICE_COUNTS)
            pack = _pack(k, q, now)
            if pack and pack["depth"] == "full":
                packs.count(k, now)
            patch(k.store, cur["id"], reason="prep:requested", now=now, payload={"prep": {
                "state": "requested", "at": now, "tries": 0, "until": until, **({"pack": pack} if pack else {})}})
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
        pack = (p.get("prep") or {}).get("pack")
        return {"kind": "reminder", "ref": "r1", "notice": e["id"], "subject": (p.get("evidence") or [""])[0], "title": p.get("title") or "",
                "text": notifier.text_of(p), "prepare": None,
                "due_local": datetime.fromtimestamp(max(p.get("next_eligible") or now, now), k.tz()).isoformat(timespec="minutes"),
                **({"pack": pack["kind"], "depth": pack["depth"]} if pack else {}),
                **({"related": packs.related(k, p.get("title") or "", now)} if pack and pack["depth"] == "full" else {})}
    return None


def offer_notice(k, i, now):
    """Packet built with this notice item: count the try."""
    with k.store.atomic():
        e = k.store.get(i["notice"])
        prep = (e or {"payload": {}})["payload"].get("prep")
        if prep and prep["state"] in ("requested", "offered"):
            until = {"until": _until(k, e["payload"], now) + commitments.PREP_ON_TIME_GRACE} if e["payload"].get("on_time") else {}
            patch(k.store, e["id"], reason="prep:offered", now=now, payload={"prep": {**prep, "state": "offered", "tries": prep["tries"] + 1, "offered_at": now, **until}})


NUMBER = re.compile(r"\d+(?:[:.,]\d+)*")
ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
CLOCK12 = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s?([ap])\.?m\b\.?", re.I)
WORDS = {w: str(n) for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
SPOKEN = re.compile(r"\b(" + "|".join(WORDS) + r")\b", re.I)
DATED = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,? (\d{1,2}) (" + "|".join(MONTHS) + r")[a-z]*\b", re.I)  # "Friday 30 Oct"


def _norm(text, spoken=False):
    """Thousands commas out, 12-hour clock times as 24-hour ones, and (the reworded text only) one..twelve as digits."""
    text = THOUSANDS.sub("", text)
    text = CLOCK12.sub(lambda m: f"{int(m[1]) % 12 + 12 * (m[3].lower() == 'p')}:{m[2] or '00'}", text)
    return SPOKEN.sub(lambda m: WORDS[m[1].lower()], text) if spoken else text


def _token(t):
    if ":" in t:
        return ":".join(str(int(p)) for p in t.split(":"))
    whole, _, frac = t.partition(".")
    frac = frac.replace(".", "").rstrip("0")  # 61.50 is 61.5 and 15.00 is 15
    return f"{int(whole)}.{frac}" if frac else str(int(whole))


def _figures(text):
    """The numbers of a text as normalized tokens ("09:00" is "9:00"); a full ISO date is checked apart."""
    return {_token(t.replace(",", ".")) for t in NUMBER.findall(ISO.sub(" ", text))}


def _said_day(m, text):
    """Whether the reworded text still says the day a code "Friday 30 Oct" named: today, tomorrow or in N days, the weekday, or the day and month."""
    day, month = int(m[2]), m[3].lower()
    return bool(re.search(r"\b(today|tonight|tomorrow|in \d+ days?)\b", text, re.I) or re.search(rf"\b{m[1]}[a-z]*\b", text, re.I)
                or re.search(rf"\b0?{day}(?:st|nd|rd|th)?\b.{{0,8}}\b{month}", text, re.I) or re.search(rf"\b{month}[a-z]*\.? 0?{day}\b", text, re.I))


def facts_kept(code, text):
    """Whether the amounts and clock times of the code text are all still in the reworded one, and its dates: an ISO date as itself or as its day
    and a month name; a "Friday 30 Oct" as that, or as today, tomorrow, in N days or the weekday. The model words it, code keeps it true.
    Slack: leading zeros, thousands commas, trailing decimal zeros (61.50 is 61.5), 9 am as 09:00, and (in the reworded text) one to twelve spelled out.
    shortcut: a number above twelve spelled out, or a time in words ("half past nine"), counts as lost, so that notice goes out plain."""
    low = text.casefold()
    for day in ISO.findall(code):
        y, m, d = (int(x) for x in day.split("-"))
        if day not in text and not (re.search(rf"\b{d}(?:st|nd|rd|th)?\b", low) and 1 <= m <= 12 and MONTHS[m - 1] in low):
            return False
    code, text = _norm(code), _norm(text, spoken=True)
    for m in DATED.finditer(code):
        if _said_day(m, text):
            code = code.replace(m[0], f"{m[1]} {m[3]}")  # the day number is no longer required
    return _figures(code) <= _figures(text)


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
    offer, dropped = (offers.check(k, r["offer"], (), now, moves=False) if r.get("offer") else (None, None))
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
        elif offer is not None and not prep.get("pack"):
            raise ValueError("an offer belongs to a trip or bill pack, not to this reminder")
        elif not facts_kept(notifier.text_of(e["payload"]), text) or prep.get("pack") and plumbing(text, [i.get("subject", ""), i["notice"]], None):
            # shortcut: an id in a pack's text is filed under `facts`, not a reason of its own
            _fallback(k, e, "facts", now, blocked)
            out = {"result": "fallback", "why": "facts"}
        else:
            pack = prep.get("pack")
            patch(k.store, e["id"], reason="prep:done", now=now, payload={
                "text": text[:notifier.TEXT_MAX], "prepared": True, "prep": {**prep, "state": "done"},
                **({"pack": pack["kind"]} if pack and pack["kind"] in packs.KINDS else {}),
                **({"offers": True} if pack and (offer or text.rstrip().endswith("?")) else {}),
                **({"offer_items": offers.labeled([offer], now, k.tz(), clock_style(k.home))} if offer else {})})
            out = {"result": "prepared", **({"offer": "dropped", "why": [dropped]} if dropped else {})}
    job = k.adapter.cron.job(notifier.DELIVER)  # the wait is the run, not the 10-minute delivery cycle
    if job:
        k.adapter.cron.wake(job["id"])
    return {**out, "notice": i["notice"]}
