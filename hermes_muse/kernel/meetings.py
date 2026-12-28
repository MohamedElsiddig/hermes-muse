"""Meetings: prep before an important one (F1) and the after-event note (F2).

`packets.observe` hands every kept calendar `event` to `observed`, which keeps one row per event (a reschedule patches it,
a declined one is `cancelled`, a forgotten one is never kept again). Between 75 and 20 minutes before an important
meeting the patrol is offered it as a `meeting` item (at most twice) and answers `send`, with a prepared file, or `skip`;
the notice is paced like a scheduled check-in. When it has ended, the `meetings` tick step sends one question written by code
with three buttons (All good, Need a follow-up, Not now: `offers.after`). Only counts are kept about the
attendees, never names; a title that names a hidden person is neither kept nor offered, and a title that is Sensitive is kept only for the exception below.

One exception (1.0.23, owner decision OD-B): the user's own in-person appointment whose title is only word-Sensitive (a health
visit) keeps its row, flagged `sensitive`, and is the one thing a job run may see by title: its patrol pack item (`_own`). Its
notice is `private` + `sensitive` (private routes only; no recheck, edition or prep), its reminders are private and generic, and
every other reader still goes through `_visible`, which never sees the row.
"""
import hashlib
import re
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from . import artifacts, candidates, claims, commitments, loops, notifier, offers, packs
from .common import D, H, clock_style, clock_text, local_day, one, one_line, patch, preferences
from .store import keys

LEAD, LAST = 75 * 60, 20 * 60      # a prep is offered from 75 to 20 minutes before the start
LONG = 30 * 60                     # an internal meeting is important from this length
PACK_LEAD, PACK_LAST, EVENING = 3 * H, 90 * 60, (18, 23)  # 1.0.18: an in-person meeting is prepped from 3 h to 90 min before, and the evening before when it starts before 10:00
EARLY = 10
OFFERS, PER_PACKET = 2, 3          # times a prep is offered; items per patrol packet
CAPTURE_WINDOW, KEEP = 3 * H, 12 * H  # the note goes within 3h of the end; a row lives until 12h after it
OVERLAP, BACK_TO_BACK, BREAK, PREP_GAP = 5 * 60, 10 * 60, 3 * H, 15 * 60  # F6: overlap, "back to back" gap, longest stretch, time to prepare
PREP_KINDS = ("brief", "plan", "finding")
AFTER_DAILY, AFTER_PAUSE, AFTER_SAMPLE = 2, 14 * D, 5  # 1.0.22: after-questions a local day; pause when the last 5 got no follow-up and 3 no answer
TEXTS = {"meeting": "How did \u201c{}\u201d go? Anything I should keep track of?",
         "appointment": "Hope \u201c{}\u201d went well. Anything to follow up, like booking the next visit?"}


SAME_WITHIN = 3 * H                # two same-titled events of different sources this close are one meeting
_GOID = re.compile(r"^(?:[^:]+:)?040000008200E000[0-9A-F]*?([0-9A-F]{32})$", re.I)  # an Outlook global object id: the zero run in the middle varies
_STAMP = re.compile(r"_\d{8}T\d{6}Z?$|#[^#]*$", re.I)  # an iCalendar instance or revision tail; any other id is compared whole
_PAREN = re.compile(r"\(([^)]*)\)\s*$")


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16] if text else None


def ident(p):
    """The normalised upstream id of the event behind a row, or None. An Outlook global object id (with or without a `<uuid>:` prefix) is its
    trailing 32-hex GUID; any other id loses only a recurrence-instance or `#` revision tail and is otherwise kept whole."""
    u = (p.get("upstream_id") or "").strip().lower()
    m = _GOID.match(u)
    return "goid:" + m[1] if m else _STAMP.sub("", u) or None


def fingerprint(p):
    """The hashes `same` compares, kept on the row after its text is blanked: `ikey` (the id identity), `tkey` (the title without leading
    FW:/Fwd:/RE: and a trailing parenthetical, case-folded, spaces collapsed) and `pkey` (that parenthetical)."""
    t = re.sub(r"^(\s*(fw|fwd|re)\s*:)+", "", (p.get("title") or "").casefold()).strip()
    m = _PAREN.search(t)
    return {"ikey": _hash(ident(p)), "tkey": _hash(" ".join((t[:m.start()] if m else t).split())), "pkey": _hash(" ".join(m[1].split())) if m else None}


def _keys(p):
    return (p["ikey"], p["tkey"], p["pkey"]) if "ikey" in p else tuple(fingerprint(p).values())  # a row seen before 1.0.41 has none stored


def same(a, b, tz):
    """Whether two rows are one meeting seen twice, on one local day: the id identities match; or the titles match (a trailing parenthetical
    counts only when both have one, and then they must be equal) and either the sources differ and the starts are within 3 hours, or the
    two are the same source and their times overlap. shortcut: a same-source copy of one meeting that neither shares an id nor overlaps
    (a forward with another start) is two meetings; a recurring series' occurrences fall on different days and stay apart."""
    if datetime.fromtimestamp(a["start"], tz).date() != datetime.fromtimestamp(b["start"], tz).date():
        return False
    (ia, ta, pa), (ib, tb, pb) = _keys(a), _keys(b)
    if ia is not None and ia == ib:
        return True
    if ta is None or ta != tb or pa and pb and pa != pb:
        return False
    if a["source_id"] != b["source_id"]:
        return abs(a["start"] - b["start"]) <= SAME_WITHIN
    return a["start"] < b["end"] and b["start"] < a["end"]


def twins(recent, e, tz):
    """The rows of `recent` (the meeting rows touched in the last 2 days, read once) that are the same meeting as row `e`."""
    return [o for o in recent if o["id"] != e["id"] and same(e["payload"], o["payload"], tz)]


def recent(k, now):
    return k.store.query("meeting", touched=now - 2 * D)


def _asked(k, o):
    """Whether row `o` has a capture question that was not taken back, or was forgotten."""
    o = k.store.get(o["id"])  # fresh: an earlier row of this tick may have just asked
    if o["payload"].get("forgotten"):  # the user forgot one copy: the other never asks
        return True
    n = k.store.get(o["payload"].get("capture_notice") or "")
    return bool(n) and n["state"] not in ("withdrawn", "expired", "superseded", "failed")


def _words(p):
    return {"payload": {"subject": p["title"], "private": None}}


def _visible(k):
    """A test for "may a job run, or a notice, name this meeting": True only when its title is not Sensitive and names no
    hidden person (None while the people pages cannot be read: nothing then)."""
    ok = claims.offerable(k)
    return lambda p: not claims.sensitive(p["title"]) and ok(_words(p)) is True


def _own(k, in_person=True):
    """A test for "may the patrol pack, and the private notices, name this appointment": the row is word-Sensitive, in person (unless
    `in_person` is False), and names no hidden person (None while the people pages cannot be read: nothing then). Every other reader
    uses `_visible`."""
    ok = claims.offerable(k)
    return lambda p: bool(p.get("sensitive") and (p.get("in_person") or not in_person)) and ok(_words(p)) is True


def _private(p, now, tz, style=None):
    """The extra of a private appointment notice and its code offers: remind 1 hour / 30 minutes before the start (still ahead), worded
    without the title, each a private reminder."""
    what = f"Leave for your {offers.clock(datetime.fromtimestamp(p['start'], tz), style)} appointment"
    found = [{"do": "remind", "args": {"what": what, "due_at": p["start"] - s, "timed": True, "private": True}}
             for s in (3600, 1800) if p["start"] - s > now]
    items = offers.labeled(found, now, tz, style)
    return {"private": True, "sensitive": True, **({"offers": True, "offer_items": items} if items else {})}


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
         "recurring": ev.get("recurring", False), **({"in_person": True} if ev.get("in_person") else {}),
         **({"sensitive": True} if ev.get("sensitive") else {})}
    p.update(fingerprint(p))
    deadline, row = ev["end"] + KEEP, one(k.store, "meeting", key)
    if one(k.store, "tombstone", key) or row and row["state"] == "done":
        return None
    if row is None:
        # shortcut: an event first seen already declined is not kept; the row starts when it is accepted
        return None if p["response"] == "declined" else k.store.create(
            "meeting", key, {**p, "override": None, "prep_notice": None, "prep_offers": 0, "capture_notice": None},
            deadline=deadline, now=now, reason="meeting:seen")
    if row["payload"].get("in_person") and not p.get("in_person"):  # a later read says it is no longer in person
        p["in_person"] = False
    if row["payload"].get("sensitive") and not p.get("sensitive"):  # a later read shows a title that is no longer Sensitive
        p["sensitive"] = False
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
    style = clock_style(k.home)
    clock = lambda t: clock_text(datetime.fromtimestamp(t, tz), style)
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


def _pack_window(p, now, tz):
    """Whether an in-person meeting is inside its pack lead: 3 h to 90 minutes before the start, and (a start before 10:00) the evening before."""
    if p["start"] - PACK_LEAD <= now <= p["start"] - PACK_LAST:
        return True
    local = datetime.fromtimestamp(p["start"], tz)
    if local.hour >= EARLY:
        return False
    eve = (local_boundary(datetime.combine(local.date() - timedelta(days=1), time(h)), tz).timestamp() for h in EVENING)
    return next(eve) <= now < next(eve)


def items(k, now):
    """Patrol items of the upcoming meetings inside a prep window that have no prep yet: an important one 75 to 20 minutes before, an
    in-person one (the pack, `pack: meeting`) from its pack lead while packs have room today (else it is the important kind of before)."""
    try:
        if not preferences(k.home)["meeting_prep"]:
            return []
    except ValueError:  # invalid preferences hold every notice anyway
        return []
    tz = k.tz()
    old = lambda p: important(p) and p["start"] - LEAD <= now <= p["start"] - LAST

    def due(p):
        if p["prep_notice"] is not None or p["prep_offers"] >= OFFERS:
            return False
        return bool(p.get("in_person") and _pack_window(p, now, tz)) or old(p)  # an in-person meeting seen late is prepped the old way
    rows = [e for e in k.store.query("meeting", state="upcoming") if due(e["payload"])]
    if not rows:
        return []
    visible, own = _visible(k), _own(k)
    when = lambda t: datetime.fromtimestamp(t, tz).isoformat()
    rows = sorted((e for e in rows if visible(e["payload"]) or own(e["payload"])), key=lambda e: (e["payload"]["start"], e["id"]))
    kept, tz, near = [], k.tz(), recent(k, now)

    def waits(e):  # a twin that was prepped, forgotten, or offered but not yet out of offers holds this copy back; one out of offers does not
        return any(t["payload"].get("forgotten") or t["payload"]["prep_notice"] is not None or 0 < t["payload"]["prep_offers"] < OFFERS for t in twins(near, e, tz))
    for e in rows:  # one meeting, one prep
        if not waits(e) and not any(same(e["payload"], o["payload"], tz) for o in kept):
            kept.append(e)
    rows = kept[:PER_PACKET]
    left, out = packs.PACK_DAILY - packs.used(k, now), []  # only this many first-time packs fit today; the rest are the plain important-meeting prep or nothing
    for e in rows:
        p = e["payload"]
        item = {"kind": "meeting", "ref": e["id"], **{f: p[f] for f in ("title", "attendees", "external", "source_id", "upstream_id")},
                "start": when(p["start"]), "end": when(p["end"])}
        if p.get("in_person") and _pack_window(p, now, tz):
            if p["prep_offers"] or left > 0:  # a second offer is the same pack, already counted
                left -= 0 if p["prep_offers"] else 1
                item.update(pack="meeting", depth=packs.depth(k, "meeting", now), related=packs.related(k, p["title"], now, safe=bool(p.get("sensitive"))), maps=packs.maps(k),
                            max_reads=1 if packs.depth(k, "meeting", now) == "light" else 8,
                            **({"private": True, "note": "private appointment: the notice goes only to the user's private chat"} if p.get("sensitive") else {}))
            elif p.get("sensitive") or not old(p):  # a sensitive row is only ever a pack; without room the code heads-up (`heads_up`) is all it gets
                continue
        elif p.get("sensitive"):
            continue
        out.append(item)
    return out


def around(k, packet_items):
    """What a prep may cite instead of raising it again: the open commitments and loops, only when a meeting is offered."""
    return {"open_commitments": commitments.open_list(k), "open_loops": loops.open_list(k)} if packet_items else {}


def offered(k, packet_items, now):
    """Count the hand-out; call inside the transaction that creates the packet. A full pack uses one of the day's packs."""
    for item in packet_items:
        if item["kind"] == "meeting":
            first = k.store.get(item["ref"])["payload"]["prep_offers"] == 0  # a second offer of the same meeting is the same pack
            patch(k.store, item["ref"], reason="meeting:offered", now=now,
                  payload=lambda e: {"prep_offers": e["payload"]["prep_offers"] + 1})
            if first and item.get("pack") and item["depth"] == "full":
                packs.count(k, now)


def _plain(p, now, tz, style=None):
    """The heads-up code writes when a pack cannot be used: the title, the day and the time."""
    start, today = datetime.fromtimestamp(p["start"], tz), datetime.fromtimestamp(now, tz).date()
    gap = (start.date() - today).days
    return f"\u201c{p['title']}\u201d is {'today' if gap == 0 else 'tomorrow' if gap == 1 else start.strftime('on %A')} at {clock_text(start, style)}."


def _pack_fails(k, p, i, text, now):
    """Why a pack's text cannot go as written, else None: it lost the start time (`facts`), showed an id of this packet, or claims to have done
    something (`claim`). shortcut: an id counts as `facts`, not a reason of its own."""
    from . import checkins, deck  # checkins imports this module
    if deck.DONE_CLAIM.search(text):
        return "claim"
    clock = clock_text(datetime.fromtimestamp(p["start"], k.tz()), clock_style(k.home))
    return "facts" if not checkins.facts_kept(clock, text) or checkins.plumbing(text, [i["ref"]], None) else None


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
        sens = bool(p and p.get("sensitive"))
        if (not e or e["state"] != "upcoming" or p["prep_notice"] is not None or p["start"] <= now
                or not (_own(k)(p) and i.get("pack") if sens else _visible(k)(p))):
            return {"result": "not_pending"}
        private = _private(p, now, k.tz(), clock_style(k.home)) if sens else {}
        if verdict == "skip":
            candidates.record_decision(k.store, {**e, "payload": {**p, "topic": notifier.MEETING_TOPIC}}, stage="gate",
                                       reason="meeting_skip", verdict="withdrawn", now=now, tz=k.tz())
            patch(k.store, e["id"], reason="meeting:skip", payload={"prep_notice": "skipped"}, now=now)
            return {"result": "skipped"}
        notice = dict(text=r.get("text"), priority=r["priority"], title=p["title"], topic=notifier.MEETING_TOPIC, evidence=[e["id"]],
                      contract={**contract, "type": "prepared", "topic_key": e["id"]}, origin=origin,
                      notice_key=keys.meeting_notice_key(e["id"], "prep"), expires=p["start"], model_text=True, now=now,
                      extra={"meeting": "prep", **({"pack": "meeting"} if i.get("pack") else {}),
                             **({"offers": True} if i.get("pack") and str(r.get("text")).rstrip().endswith("?") else {}), **private})
        if i.get("pack") and (why := _pack_fails(k, p, i, r.get("text") or "", now)):  # the pack lost the time or showed an id: the plain heads-up goes
            candidates.record_decision(k.store, {**e, "payload": {**p, "topic": notifier.MEETING_TOPIC}}, stage="prepare", reason=f"prep_fallback:{why}",
                                       verdict="fallback", now=now, tz=k.tz())
            made = notifier.draft(k, text=_plain(p, now, k.tz(), clock_style(k.home)), priority=r["priority"], title=p["title"], topic=notifier.MEETING_TOPIC, kind="tell",
                                  evidence=[e["id"]], expires=p["start"], notice_key=notice["notice_key"], extra={"meeting": "prep", **private}, now=now)
        else:
            made = (notifier.draft(k, **notice) if prepared is None
                    else artifacts.draft(k, notice["notice_key"], prepared, **notice))
        patch(k.store, e["id"], reason="meeting:prep", payload={"prep_notice": made["id"]}, now=now)
    return {"result": "existing" if made["existing"] else "drafted", "notice": made["id"], "state": made["state"]}


def after_open(k, now):
    """Whether another after-event question may be drafted now (1.0.22, meetings and trips): at most AFTER_DAILY a local day, and none
    for AFTER_PAUSE once the last AFTER_SAMPLE answered or not got no "Need a follow-up" and three of them no answer at all.
    Read from the notices themselves (payload `after` is the local day it was drafted, `taken` the answers), so there is nothing to reset."""
    rows = sorted((e for e in k.store.query("notice", since=now - 2 * AFTER_PAUSE, contains='"after"') if e["payload"].get("after")),
                  key=lambda e: e["payload"].get("sent_at") or e["state_since"])
    if sum(1 for e in rows if e["payload"]["after"] == local_day(now, k.tz())) >= AFTER_DAILY:
        return False
    sent = [e for e in rows if e["state"] == "sent" and (e["payload"].get("sent_at") or 0) <= now - D][-AFTER_SAMPLE:]
    asked = lambda e: any(t["result"] in ("set", "twin") for t in e["payload"].get("taken") or ())  # noqa: E731
    ignored = sum(1 for e in sent if not e["payload"].get("taken"))
    return not (len(sent) == AFTER_SAMPLE and not any(asked(e) for e in sent) and ignored >= 3
                and now < sent[-1]["payload"]["sent_at"] + AFTER_PAUSE)


def ask_after(k, text, title, about, key, evidence, expires, topic, now, private=False, **extra):
    """Draft one after-event question with its three buttons (All good, Need a follow-up, Not now); the first answer settles the rest.
    `private` (a sensitive appointment): the notice is private + sensitive and its follow-up reminder is generic and private."""
    return notifier.draft(k, text=text, priority="ordinary", title=title, topic=topic, kind="tell", evidence=[evidence], expires=expires,
                          notice_key=key, extra={**extra, "after": local_day(now, k.tz()), "offers": True, "offer_items": offers.after(about, private),
                                                 **({"private": True, "sensitive": True} if private else {})}, now=now)


def heads_up(k, now):
    """Tick step part: a sensitive appointment that no pack covers (not in person, or the day's packs were full, so the patrol was never offered it)
    gets one heads-up written by code, 75 to 20 minutes before the start: private, with the same two reminder buttons. Needs `meeting_prep`."""
    try:
        if not preferences(k.home)["meeting_prep"]:
            return 0
    except ValueError:  # invalid preferences hold every notice anyway
        return 0
    rows = [e for e in k.store.query("meeting", state="upcoming") if e["payload"].get("sensitive") and e["payload"]["prep_notice"] is None
            and e["payload"]["prep_offers"] == 0 and (e["payload"].get("in_person") or important(e["payload"])) and e["payload"]["start"] - LEAD <= now <= e["payload"]["start"] - LAST]
    own, tz, n = _own(k, False) if rows else None, k.tz(), 0
    for candidate in rows:
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            p = e["payload"]
            if e["state"] != "upcoming" or p["prep_notice"] is not None or p["response"] == "declined" or not own(p):
                continue
            made = notifier.draft(k, text=_plain(p, now, tz, clock_style(k.home)), priority="ordinary", title=p["title"], topic=notifier.MEETING_TOPIC, kind="tell",
                                  evidence=[e["id"]], expires=p["start"], notice_key=keys.meeting_notice_key(e["id"], "prep"),
                                  extra={"meeting": "prep", **_private(p, now, tz, clock_style(k.home))}, now=now)
            patch(k.store, e["id"], reason="meeting:prep", payload={"prep_notice": made["id"]}, now=now)
            n += 1
    return n


def tick(k, now):
    """Tick step: one question written by code (with buttons) for each ended important, prepped or in-person meeting, then the row is
    done. Invalid preferences raise before any row moves. A row that never qualifies is moved to done by Store.tick, 12h after its end."""
    handled = heads_up(k, now) + blank_ended(k, now)
    ended = [e for e in k.store.query("meeting", state="upcoming") if e["payload"]["end"] <= now]
    if not ended:
        return handled
    prefs, visible, clear, near, tz = preferences(k.home), None, None, recent(k, now), k.tz()
    ended.sort(key=lambda e: (not (important(e["payload"]) or e["payload"]["prep_notice"] not in (None, "skipped")), e["payload"]["end"]))  # important first under the daily cap
    for candidate in ended:
        with k.store.atomic():
            e = k.store.get(candidate["id"])
            p = e["payload"]
            if (e["state"] != "upcoming" or not prefs["meeting_capture"] or p["response"] == "declined" or now >= p["end"] + CAPTURE_WINDOW
                    or not (important(p) or p.get("in_person") or p["prep_notice"] not in (None, "skipped"))):
                continue
            visible, clear = visible or _visible(k), clear or _own(k, False)
            sens = bool(p.get("sensitive"))
            if not (clear(p) if sens else visible(p)):
                continue
            if (t := next((o for o in twins(near, e, tz) if _asked(k, o)), None)):  # its twin already asked: no second question
                patch(k.store, e["id"], "done", expect=("upcoming",), reason="meeting:duplicate", payload={"capture_notice": "duplicate", "same_as": t["id"]}, now=now)
                continue
            if not after_open(k, now):
                continue
            kind = "appointment" if p.get("in_person") and p["external"] == 0 and p["attendees"] <= 1 else "meeting"
            made = ask_after(k, TEXTS[kind].format(p["title"]), "After the meeting", p["title"], keys.meeting_notice_key(e["id"], "capture"), e["id"], p["end"] + KEEP,
                             notifier.MEETING_TOPIC, now, private=sens, meeting="capture")
            patch(k.store, e["id"], "done", expect=("upcoming",), reason="meeting:capture",
                  payload={"capture_notice": made["id"], **({"title": ""} if sens else {})}, now=now)
            handled += 1
    return handled


def blank_ended(k, now):
    """A sensitive appointment's row keeps its title only while it is upcoming: once it is done (the after-question went, or Store.tick ended it
    12h after the end) the title is blanked. Returns how many rows were blanked."""
    n = 0
    for e in k.store.query("meeting", state="done", contains='"sensitive"'):
        if e["payload"].get("sensitive") and e["payload"].get("title"):
            patch(k.store, e["id"], reason="meeting:blank", payload={"title": "", "upstream_id": None}, now=now)
            n += 1
    return n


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
            items = [{**{n: v for n, v in i.items() if n != "related"}, "title": "", "upstream_id": None} if i["kind"] == "meeting" and i["ref"] == e["id"] else i for i in p["items"]]
            observed = [{**i, **gone} if i.get("event") and keys.meeting_key(i["source_id"], i["event"]["id"]) == e["natural_key"] else i
                        for i in p["observed"]]
            if (items, observed) != (p["items"], p["observed"]):
                patch(k.store, pk["id"], reason="meeting:forget", payload={"items": items, "observed": observed}, now=now)
