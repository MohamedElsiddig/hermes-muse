"""Meetings: prep before an important one (F1) and the after-event note (F2).

`packets.observe` hands every kept calendar `event` to `observed`, which keeps one row per event (a reschedule patches it,
a declined one is `cancelled`, a forgotten one is never kept again). Between 75 and 20 minutes before an important
meeting the patrol is offered it as a `meeting` item (at most twice) and answers `send`, with a prepared file, or `skip`;
the notice is paced like a scheduled check-in. When it has ended, the `meetings` tick step sends one note written by code
asking for follow-ups; the user's answer is an ordinary message that intake handles. Only counts are kept about the
attendees, never names; a title that is Sensitive, or names a hidden person, is neither kept nor offered.
"""
from datetime import datetime

from . import artifacts, candidates, claims, commitments, loops, notifier
from .common import D, H, one, one_line, patch, preferences
from .store import keys

LEAD, LAST = 75 * 60, 20 * 60      # a prep is offered from 75 to 20 minutes before the start
LONG = 30 * 60                     # an internal meeting is important from this length
OFFERS, PER_PACKET = 2, 3          # times a prep is offered; items per patrol packet
CAPTURE_WINDOW, KEEP = 3 * H, 12 * H  # the note goes within 3h of the end; a row lives until 12h after it
OVERLAP, BACK_TO_BACK, BREAK, PREP_GAP = 5 * 60, 10 * 60, 3 * H, 15 * 60  # F6: overlap, "back to back" gap, longest stretch, time to prepare
PREP_KINDS = ("brief", "plan", "finding")
NOTE = "\u201c{}\u201d has ended. Any action items or follow-ups from it? Tell me and I'll keep track; no reply needed."


def _words(p):
    return {"payload": {"subject": p["title"], "private": None}}


def _visible(k):
    """A test for "may a job run, or a notice, name this meeting": True only when its title is not Sensitive and names no
    hidden person (None while the people pages cannot be read: nothing then)."""
    ok = claims.offerable(k)
    return lambda p: not claims.sensitive(p["title"]) and ok(_words(p)) is True


def important(p):
    """The user's override first, then D27: an outside guest, or 30 minutes or more; a recurring meeting with no outside
    guest is routine. A declined one never is."""
    if p["response"] == "declined":
        return False
    if p.get("override"):
        return p["override"] == "on"
    return p["external"] >= 1 or not p.get("recurring") and p["end"] - p["start"] >= LONG


def observed(k, item, now):
    """Upsert the row of one observed `event` (the caller holds the Store transaction, and has validated and filtered it)."""
    ev = item.get("event")
    if not ev:
        return None
    key = keys.meeting_key(item["source_id"], ev["id"])
    p = {"source_id": item["source_id"], "upstream_id": one_line(item.get("upstream_id"), 500) or None,
         "title": one_line(item["title"], 300), **{f: ev[f] for f in ("start", "end", "attendees", "external", "response")},
         "recurring": ev.get("recurring", False)}
    deadline, row = ev["end"] + KEEP, one(k.store, "meeting", key)
    if one(k.store, "tombstone", key) or row and row["state"] == "done":
        return None
    if row is None:
        # shortcut: an event first seen already declined is not kept; the row starts when it is accepted
        return None if p["response"] == "declined" else k.store.create(
            "meeting", key, {**p, "override": None, "prep_notice": None, "prep_offers": 0, "capture_notice": None},
            deadline=deadline, now=now, reason="meeting:seen")
    moved = row["state"] == "upcoming" and row["payload"]["start"] != p["start"]
    if (p["response"] == "declined" or moved) and row["state"] == "upcoming":
        n = k.store.get(row["payload"].get("prep_notice") or "")
        if n and n["state"] in notifier.UNSENT:
            notifier.withdraw(k, n["id"], reason="meeting_declined" if p["response"] == "declined" else "meeting_moved", now=now, by_code=True)
            if moved:  # the new window offers a prep again
                p = {**p, "prep_notice": None, "prep_offers": 0}
    to = {"upcoming": "cancelled" if p["response"] == "declined" else None,
          "cancelled": None if p["response"] == "declined" else "upcoming"}[row["state"]]
    return patch(k.store, row["id"], to, reason="meeting:" + (to or "seen"), payload=p, deadline=deadline, now=now)


def guard(k, start, end):
    """F6 calendar guard: one line of suggestions about the visible meetings (not declined, not forgotten) that start in
    [start, end) (epoch seconds), or None. Rules: two overlapping 5 minutes or more; three or more back to back (gaps under 10
    minutes) or 3 hours without a break; an important meeting that another ends less than 15 minutes before. Only titles and times
    are read; nothing is written, and no travel time is guessed (no location is kept)."""
    try:
        if not preferences(k.home)["calendar_guard"]:
            return None
    except ValueError:  # invalid preferences hold every notice anyway
        return None
    visible, tz = _visible(k), k.tz()
    rows = sorted((e["payload"] for e in k.store.query("meeting", state="upcoming")
                   if start <= e["payload"]["start"] < end and visible(e["payload"])), key=lambda p: (p["start"], p["end"], p["title"]))
    if not rows:
        return None
    clock = lambda t: datetime.fromtimestamp(t, tz).strftime("%H:%M")
    name = lambda p: "\u201c" + p["title"][:50] + "\u201d"
    found = [f"two meetings overlap at {clock(b['start'])}: {name(a)} and {name(b)}"
             for i, b in enumerate(rows) for a in rows[:i] if min(a["end"], b["end"]) - b["start"] >= OVERLAP]
    runs = [rows[:1]]
    for p in rows[1:]:
        runs[-1].append(p) if p["start"] - max(a["end"] for a in runs[-1]) < BACK_TO_BACK else runs.append([p])
    crowded = set()  # the later meetings of a flagged run: its line already says they leave no time
    for run in runs:
        last = max(a["end"] for a in run)
        if len(run) >= 3 or last - run[0]["start"] >= BREAK:
            found.append(f"{len(run)} meetings back to back from {clock(run[0]['start'])} to {clock(last)}" if len(run) >= 3
                         else f"{int(last - run[0]['start']) // 3600} hours of meetings without a break from {clock(run[0]['start'])}")
            crowded.update(id(a) for a in run[1:])
    for i, b in enumerate(rows):
        gap = [b["start"] - a["end"] for a in rows[:i] if a["end"] - b["start"] < OVERLAP and b["start"] - a["end"] < PREP_GAP]
        if gap and important(b) and id(b) not in crowded:
            found.append(f"only {max(0, int(min(gap) // 60))} min free before {name(b)} at {clock(b['start'])}")
    return "; ".join(found[:3] + ([f"+{len(found) - 3} more"] if len(found) > 3 else [])) or None


def items(k, now):
    """Patrol items of the important upcoming meetings inside the prep window that have no prep yet."""
    try:
        if not preferences(k.home)["meeting_prep"]:
            return []
    except ValueError:  # invalid preferences hold every notice anyway
        return []
    rows = [e for e in k.store.query("meeting", state="upcoming")
            if e["payload"]["start"] - LEAD <= now <= e["payload"]["start"] - LAST and e["payload"]["prep_notice"] is None
            and e["payload"]["prep_offers"] < OFFERS and important(e["payload"])]
    if not rows:
        return []
    visible, tz = _visible(k), k.tz()
    when = lambda t: datetime.fromtimestamp(t, tz).isoformat()
    rows = sorted((e for e in rows if visible(e["payload"])), key=lambda e: (e["payload"]["start"], e["id"]))[:PER_PACKET]
    return [{"kind": "meeting", "ref": e["id"], **{f: e["payload"][f] for f in ("title", "attendees", "external", "source_id", "upstream_id")},
             "start": when(e["payload"]["start"]), "end": when(e["payload"]["end"])} for e in rows]


def around(k, packet_items):
    """What a prep may cite instead of raising it again: the open commitments and loops, only when a meeting is offered."""
    return {"open_commitments": commitments.open_list(k), "open_loops": loops.open_list(k)} if packet_items else {}


def offered(k, packet_items, now):
    """Count the hand-out; call inside the transaction that creates the packet."""
    for item in packet_items:
        if item["kind"] == "meeting":
            patch(k.store, item["ref"], reason="meeting:offered", now=now,
                  payload=lambda e: {"prep_offers": e["payload"]["prep_offers"] + 1})


def submit(k, i, r, origin, now):
    """send or skip on one meeting; the prep passes every gate a model notice does, and is paced like a check-in."""
    verdict = r.get("verdict")
    if verdict not in ("send", "skip"):
        raise ValueError("a meeting item takes verdict send or skip")
    contract = candidates.contract(r)
    if verdict == "send":
        if r.get("priority") not in ("ordinary", "time_sensitive"):
            raise ValueError("a meeting prep is ordinary or time_sensitive")
        if any(r.get(f) is not None for f in ("start", "about", "options", "recommendation")):
            raise ValueError("start, about, options and recommendation do not apply to a meeting item")
        prepared = r.get("prepared")
        if prepared is not None:
            if prepared.get("send") is not None or prepared.get("kind") not in PREP_KINDS:
                raise ValueError(f"prepared.kind must be one of {', '.join(PREP_KINDS)}, and a prep carries nothing to send")
            contract.setdefault("decision_needed", artifacts.clean(prepared)["decision_needed"])
    with k.store.atomic():
        e = k.store.get(i["ref"])
        p = e and e["payload"]
        if not e or e["state"] != "upcoming" or p["prep_notice"] is not None or p["start"] <= now or not _visible(k)(p):
            return {"result": "not_pending"}
        if verdict == "skip":
            candidates.record_decision(k.store, {**e, "payload": {**p, "topic": notifier.MEETING_TOPIC}}, stage="gate",
                                       reason="meeting_skip", verdict="withdrawn", now=now, tz=k.tz())
            patch(k.store, e["id"], reason="meeting:skip", payload={"prep_notice": "skipped"}, now=now)
            return {"result": "skipped"}
        notice = dict(text=r.get("text"), priority=r["priority"], title=p["title"], topic=notifier.MEETING_TOPIC, evidence=[e["id"]],
                      contract={**contract, "type": "prepared", "topic_key": e["id"]}, origin=origin,
                      notice_key=keys.meeting_notice_key(e["id"], "prep"), expires=p["start"], model_text=True, now=now, extra={"meeting": "prep"})
        made = (notifier.draft(k, **notice) if prepared is None
                else artifacts.draft(k, notice["notice_key"], prepared, **notice))
        patch(k.store, e["id"], reason="meeting:prep", payload={"prep_notice": made["id"]}, now=now)
    return {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}


def tick(k, now):
    """Tick step: one note written by code for each ended important (or prepped) meeting, then the row is done. Invalid
    preferences raise before any row moves. A row that never qualifies is moved to done by Store.tick, 12h after its end."""
    ended = [e for e in k.store.query("meeting", state="upcoming") if e["payload"]["end"] <= now]
    if not ended:
        return 0
    prefs, handled, visible = preferences(k.home), 0, None
    for candidate in ended:
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            p = e["payload"]
            if (e["state"] != "upcoming" or not prefs["meeting_capture"] or p["response"] == "declined" or now >= p["end"] + CAPTURE_WINDOW
                    or not (important(p) or p["prep_notice"] not in (None, "skipped"))):
                continue
            visible = visible or _visible(k)
            if not visible(p):
                continue
            made = notifier.draft(k, text=NOTE.format(p["title"]), priority="ordinary", title="After the meeting",
                                  topic=notifier.MEETING_TOPIC, kind="tell", evidence=[e["id"]], expires=p["end"] + KEEP,
                                  notice_key=keys.meeting_notice_key(e["id"], "capture"), extra={"meeting": "capture"}, now=now)
            patch(k.store, e["id"], "done", expect=("upcoming",), reason="meeting:capture", payload={"capture_notice": made["id"]}, now=now)
            handled += 1
    return handled


def mark(k, e, value, now):
    """The user's word on one meeting row: useful always prepares it, stop never does; D27 is only the default."""
    if value not in ("useful", "stop"):
        raise ValueError("value must be useful (always prepare this meeting) or stop (never) for a meeting")
    if e["payload"].get("forgotten"):
        raise KeyError(f"unknown meeting {e['id']!r}")
    row = patch(k.store, e["id"], reason=f"feedback:{value}", payload={"override": "on" if value == "useful" else "off"}, now=now)
    return {"result": "recorded", "id": e["id"], "state": row["state"]}


def scrub_packets(k, e, now):
    """Blank this meeting's title, event and upstream id in the patrol packets that still hold them (a packet's observed
    items go after 30 days anyway); caller holds the Store transaction."""
    gone = {f: None for f in ("title", "upstream_id", "event")}
    for contains in ('"event"', e["id"]):
        for pk in k.store.query("packet", since=now - 31 * D, contains=contains):
            p = pk["payload"]
            if p.get("job") != "patrol":
                continue
            items = [{**i, "title": "", "upstream_id": None} if i["kind"] == "meeting" and i["ref"] == e["id"] else i for i in p["items"]]
            observed = [{**i, **gone} if i.get("event") and keys.meeting_key(i["source_id"], i["event"]["id"]) == e["natural_key"] else i
                        for i in p["observed"]]
            if (items, observed) != (p["items"], p["observed"]):
                patch(k.store, pk["id"], reason="meeting:forget", payload={"items": items, "observed": observed}, now=now)
