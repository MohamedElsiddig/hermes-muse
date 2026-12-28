"""Keep in touch (F7): once a day at most, one note about a person page whose `Cadence:` line says the user is overdue. `tick` is the
tick step; `items`, `act` and `undo` are the Follow-ups provider (kernel.followups.SOURCES). Switch `keep_in_touch`, default off:
with it off nothing here runs or is stored.

Last contact is the newest of: the user's own private messages naming the page (searched back twice the cadence, at most 180 days),
their "talked" tap, and the page file's last edit. Code reads no mail or calendar. Pages that are Sensitive, unreadable or name a
hidden person are never used. State is `meta.touch[<page hash>] = {done_at, snooze_until, stopped, nudged_at, undo}`.
People nudges (1.0.25): a page with no `Cadence:` line but at least INFER_DAYS distinct days of the user's own mentions in 180 days has a learned rhythm,
twice the median gap between those days (21 to 180 days), computed on the fly (nothing is stored but the counts below); a `Cadence:` line always wins, and at
most one learned-rhythm note goes out a week (`meta.touch_inferred`, an epoch). An active birthday of that person within 14 days ranks the page first and
joins the text. The note carries buttons (offers): a reminder to reach out, "We talked recently" (a Done) and Not now. A packed day holds it for tomorrow
(`pacing.nudge`). Follow-ups still list only the pages with a `Cadence:` line.
shortcut: `nudged_at` rests a page for NUDGE_REST after a note so an ignored one is not repeated daily; tune it if people want a different pace."""
import logging
import statistics
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ..calendar import local_boundary
from ..host.sessions import redact
from . import dates, loops, notifier, offers, people
from .common import D, H, clip, clock_style, local_day, preferences, work_days
from .store import keys

log = logging.getLogger(__name__)

META, SNOOZE_DAYS, NUDGE_REST, SIGNAL_DAYS, SIGNALS = "touch", 7, 7 * D, 180, 2000
FIELDS = ("done_at", "snooze_until", "stopped")  # what a Done, Snooze or Drop changes, and Undo restores
INFER_DAYS, INFER_SPAN, MARGIN, INFER_MIN, INFER_MAX, INFERRED_WEEKLY, BIRTHDAY_AHEAD, INFERRED = 4, 28 * D, 4 * H, 21, 180, 7 * D, 14, "touch_inferred"
TALKED = "We talked recently"
NO_UNDO = "there is no change from the last 10 minutes to undo"


def on(k, name):
    """The switch `name`; invalid preferences count as off here (Health `preferences` reports them) so no other step's quiet is disturbed."""
    try:
        return preferences(k.home)[name]
    except ValueError as exc:
        log.warning("Muse leaves %s off while its preferences are invalid: %s", name, exc)
        return False


def _on(k):
    return on(k, "keep_in_touch")


def span(days):
    return f"{round(days / 30)} months" if days >= 60 else f"{round(days / 7)} weeks" if days >= 14 else f"{days} days"


def edit(k, meta, sub, h, change):
    """Read, change and write one row of a meta map in one transaction (`sub` names the map inside the value, None = the value itself)."""
    with k.store.atomic():
        data = k.store.meta(meta, {})
        row = (data.setdefault(sub, {}) if sub else data).setdefault(h, {})
        out = change(row)
        k.store.set_meta(meta, data)
        return out


def rows_of(k, meta, sub):
    data = k.store.meta(meta, {})
    return data.get(sub, {}) if sub else data


def resting(row, now, rest=NUDGE_REST):
    """Snoozed, stopped, answered or nudged lately: not offered again yet."""
    return bool(row.get("stopped") or (row.get("snooze_until") or 0) > now or now - (row.get("nudged_at") or 0) < rest)


def hash_of(ref):
    """The hash in a Follow-ups ref (`touch:<h>`, `decision:<h>`); kernel.followups hands the whole ref to every provider."""
    return str(ref).partition(":")[2]


def apply(k, meta, sub, h, verb, now, days, title=""):
    """Done, Snooze or Drop on one row, with the Undo snapshot (and the shown `title`, which Undo answers with) written in the same transaction."""
    if verb not in ("done", "snooze", "drop"):
        raise ValueError("this follow-up offers done, snooze or drop")

    def change(row):
        prior = {f: row.get(f) for f in FIELDS}
        row.update({"done": {"done_at": now, "snooze_until": None}, "snooze": {"snooze_until": now + days * D}, "drop": {"stopped": True}}[verb])
        row["undo"] = {"at": now, "verb": verb, "prior": prior, "title": title}
        return {"result": "recorded", "verb": verb, "until": row.get("snooze_until") if verb == "snooze" else None, "title": title}
    return edit(k, meta, sub, h, change)


def revert(k, meta, sub, h, now):
    from . import followups  # lazy: followups imports this module

    def change(row):
        u = row.get("undo")
        if not u or not 0 <= now - u["at"] <= followups.UNDO:
            raise ValueError(NO_UNDO)
        for f, v in u["prior"].items():
            row.pop(f, None) if v is None else row.__setitem__(f, v)
        row.pop("undo")
        return {"result": "restored", "verb": u["verb"], "title": u.get("title")}
    return edit(k, meta, sub, h, change)


def usual(days):
    """Median gap in days between the distinct local days (ordinals) the user mentioned somebody, or None below INFER_DAYS days or when they
    span under INFER_SPAN (a burst, like a trip, is not a rhythm)."""
    days = sorted(set(days))
    return statistics.median(b - a for a, b in zip(days, days[1:])) if len(days) >= INFER_DAYS and (days[-1] - days[0]) * D >= INFER_SPAN else None


def _birthdays(k, now, secret):
    """(folded label, days ahead, date) of the active birthdays within BIRTHDAY_AHEAD days, not already Done, none naming a hidden person."""
    today, out = datetime.fromtimestamp(now, k.tz()).date(), []
    for e in k.store.query("annual_date", state="active"):
        p = e["payload"]
        occ = next((o for y in (today.year, today.year + 1) if (o := dates.occurrence(y, p["month"], p["day"])) >= today), None)
        folded = people.fold(p.get("label") or "")
        if p.get("kind") == "birthday" and occ and (occ - today).days <= BIRTHDAY_AHEAD and p.get("acked") != occ.year and not people.search(secret, folded):
            out.append((folded, (occ - today).days, occ))
    return out


def overdue(k, now, *, learn=False):
    """Person pages that are overdue, the most overdue first: {h, page, cadence, last, due, over, inferred, usual, birthday}. A page is on the list by
    its `Cadence:` line, or (`learn`) by the rhythm of the user's own mentions. Raises when the people pages cannot be listed."""
    found = people.pages(k)
    mine = [(p, d) for p in found if p["kind"] == "person" and not p["private"] and ((d := people.cadence(p["text"])) or learn)]
    if not mine:
        return []
    tz = k.tz()
    # shortcut: the SIGNALS newest by state_since stand for the newest by creation (a signal disposed late can rank higher), so one call
    # reads at most SIGNALS rows; upgrade to a per-tick cache in meta if that ordering ever matters.
    heard = sorted(((e["payload"]["created"], people.fold(e["payload"]["excerpt"])) for e in k.store.query("signal", since=now - SIGNAL_DAYS * D, limit=SIGNALS)
                    if e["payload"].get("excerpt") and (e["payload"].get("created") or 0) >= now - SIGNAL_DAYS * D), reverse=True)[:SIGNALS]
    saved, out = k.store.meta(META, {}), []
    birthdays = _birthdays(k, now, people.hidden(found)) if learn else []
    for p, days in mine:
        h = keys.page_key(p["rel"])[5:]
        try:
            edited = (Path(k.home) / "muse" / p["rel"]).stat().st_mtime
        except OSError:
            continue
        said = [at for at, folded in heard if people.search(p["names"], folded)]
        rhythm = None
        if not days:
            rhythm = usual(datetime.fromtimestamp(at, tz).date().toordinal() for at in said)
            if rhythm is None:
                continue
            days = min(max(round(2 * rhythm), INFER_MIN), INFER_MAX)
        since = now - min(2 * days, SIGNAL_DAYS) * D
        last = max(max((at for at in said if at >= since), default=0), edited, (saved.get(h) or {}).get("done_at") or 0)
        if now - last > days * D:
            out.append({"h": h, "page": p, "cadence": days, "last": last, "due": last + days * D, "over": now - last - days * D, "inferred": rhythm is not None,
                        "usual": rhythm, "birthday": min(((lead, occ) for folded, lead, occ in birthdays if people.search(p["names"], folded)), default=None)})
    return sorted(out, key=lambda r: (-r["over"], r["page"]["rel"]))


def _name(page):
    return clip(redact(page["name"]), 100)


def _title(r):
    return f"Keep in touch with {_name(r['page'])}"


def _usual(days):
    return ("most days" if days <= 2 else "every few days" if days <= 4 else "every week or so" if days <= 10 else "every couple of weeks" if days <= 19
            else "about once a month" if days <= 45 else f"every {round(days / 30)} months or so")


def reach_at(k, now, birthday):
    """The time offered to reach out: the next day off (not in `work_days`) 10 AM at least MARGIN ahead, or the birthday morning when that comes first."""
    tz, today, work = k.tz(), datetime.fromtimestamp(now, k.tz()).date(), work_days(k.home)  # every day worked: any day will do
    at = lambda d: local_boundary(datetime.combine(d, time(10)), tz).timestamp()
    due = next(t for n in range(8) if ((d := today + timedelta(days=n)).weekday() not in work or len(work) == 7) and (t := at(d)) >= now + MARGIN)
    return min(due, t) if birthday and (t := at(birthday[1])) >= now + MARGIN else due


def _head(k, r):
    page, name = r["page"], _name(r["page"])
    visible = loops.shown(k)
    what = next((redact(e["payload"]["what"]) for e in loops.live(k) if (c := e["payload"].get("counterparty")) and people.mentions(page["names"], c)
                 and visible(e["payload"])), None)
    gone, birthday = span(round((r["over"] + r["cadence"] * D) / D)), r["birthday"]
    ahead = None if birthday is None else ("today" if birthday[0] == 0 else "tomorrow" if birthday[0] == 1 else f"in {span(birthday[0])}")
    bday = f"{name}'s birthday is {ahead} ({birthday[1]:%a} {birthday[1].day} {birthday[1]:%b})" if birthday else ""
    if r["inferred"]:
        head = f"You haven't mentioned {name} in about {gone} \u2014 usually it's {_usual(r['usual'])}" + (f" \u2014 and {bday}" if bday else "") + "."
    else:
        head = f"It's been about {gone} since you last mentioned {name} (you wanted every {span(r['cadence'])})." + (f" {bday}." if bday else "")
    return head + (f" Something to open with: {clip(what, 150)}." if what else "")


def _ask(tz, now, due, style="24h"):
    when, day = datetime.fromtimestamp(due, tz), (datetime.fromtimestamp(due, tz).date() - datetime.fromtimestamp(now, tz).date()).days
    return f" Want a reminder to reach out {'today' if day == 0 else 'tomorrow' if day == 1 else f'on {when:%A}'} at {offers.clock(when, style)}?"


def _items(h, name, now, tz, due, style="24h"):
    """The buttons of the note: the reminder (labelled by code), "We talked recently" (a Done), then Not now."""
    remind, none = offers.labeled([{"do": "remind", "args": {"what": f"Reach out to {name}", "due_at": due, "timed": True}}], now, tz, style)
    return [remind, {"label": TALKED, "do": "touch", "fixed": True, "args": {"page": h, "verb": "done"}}, none]


def refreshed(k, p, now):
    """The payload fields of a nudge whose offered time is within MARGIN or past when it is sent (held to tomorrow, delivered late): the next slot, its
    words and buttons; {} when it is still good."""
    c = p.get("nudge_ctx")
    if not c or c["reach"] >= now + MARGIN:
        return {}
    tz, style = k.tz(), clock_style(k.home)
    due = reach_at(k, now, c["birthday"] and (0, date.fromordinal(c["birthday"])))
    return {"text": c["head"] + _ask(tz, now, due, style), "offer_items": _items(c["h"], c["name"], now, tz, due, style), "nudge_ctx": {**c, "reach": due}}


def tick(k, now):
    """Draft the note for the most overdue page (a birthday soon first), once per local day. A page list that cannot be read leaves the day open for a retry."""
    if not _on(k):
        return 0
    day = local_day(now, k.tz())
    if k.store.meta("touch_day") == day:
        return 0
    try:
        found = overdue(k, now, learn=True)
    except (OSError, ValueError) as exc:
        log.warning("Muse cannot keep in touch while the people pages cannot be read: %s", exc)
        return 0
    saved = k.store.meta(META, {})
    live = {ev for e in k.store.query("notice", state=("drafted", "scheduled", "sending")) for ev in e["payload"].get("evidence") or ()}
    learned_ok = now - (k.store.meta(INFERRED) or 0) >= INFERRED_WEEKLY
    found.sort(key=lambda r: (r["birthday"] is None, r["birthday"][0] if r["birthday"] else 0))  # stable: the most overdue first within each
    # a learned rhythm rests a page for its whole cadence, a stated one for NUDGE_REST
    pick = next((r for r in found if not resting(saved.get(r["h"]) or {}, now, r["cadence"] * D if r["inferred"] else NUDGE_REST)
                 and f"touch:{r['h']}" not in live and (learned_ok or not r["inferred"])), None)
    if pick:
        due, head, name = reach_at(k, now, pick["birthday"]), _head(k, pick), _name(pick["page"])
        notifier.draft(k, text=head + _ask(k.tz(), now, due, clock_style(k.home)), priority="ordinary", title="Keep in touch", notice_key=keys.touch_notice_key(pick["h"], day),
                       topic=notifier.LOOP_TOPIC, kind="tell", evidence=[f"touch:{pick['h']}"], now=now,
                       extra={"offers": True, "offer_items": _items(pick["h"], name, now, k.tz(), due, clock_style(k.home)), "nudge": True,
                      "nudge_ctx": {"h": pick["h"], "name": name, "head": head, "reach": due, "birthday": pick["birthday"] and pick["birthday"][1].toordinal()}})
        edit(k, META, None, pick["h"], lambda row: row.update(nudged_at=now))
        if pick["inferred"]:
            k.store.set_meta(INFERRED, now)
    k.store.set_meta("touch_day", day)
    return int(bool(pick))


def items(k, now):
    if not _on(k):
        return []
    try:
        found = overdue(k, now)
    except (OSError, ValueError) as exc:
        log.warning("Muse lists no people to keep in touch with: %s", exc)
        return []
    saved = k.store.meta(META, {})
    return [{"ref": f"touch:{r['h']}", "kind": "touch", "title": _title(r), "when": r["due"], "state": "overdue",
             "verbs": ["done", "snooze", "drop"]}
            for r in found if not ((row := saved.get(r["h"]) or {}).get("stopped") or (row.get("snooze_until") or 0) > now)]


def act(k, ref, verb, now):
    h = hash_of(ref)
    found = next((r for r in overdue(k, now) if r["h"] == h), None) if _on(k) else None
    if found is None:
        raise ValueError("there is no such person to keep in touch with")
    return apply(k, META, None, h, verb, now, SNOOZE_DAYS, title=_title(found))


def undo(k, ref, now):
    if not _on(k):
        raise ValueError("there is no such person to keep in touch with")
    return revert(k, META, None, hash_of(ref), now)


def forget(k, rel, now):
    """A forgotten page: its state goes, and the notices and daily briefs that named it are blanked. Caller holds no Store transaction."""
    from . import brief, records
    h = keys.page_key(rel)[5:]
    page = next((p for p in people.pages(k) if p["rel"] == rel), None)  # the file is still there: forget_content calls this before the unlink
    with k.store.atomic():
        data = k.store.meta(META, {})
        if data.pop(h, None) is not None:
            k.store.set_meta(META, data)
        records._forget_drawn(k, f"touch:{h}", now, brief._label(_title({"page": page})) if page and not page["private"] else "")
