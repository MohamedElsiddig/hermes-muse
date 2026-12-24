"""Keep in touch (F7): once a day at most, one note about a person page whose `Cadence:` line says the user is overdue. `tick` is the
tick step; `items`, `act` and `undo` are the Follow-ups provider (kernel.followups.SOURCES). Switch `keep_in_touch`, default off:
with it off nothing here runs or is stored.

Last contact is the newest of: the user's own private messages naming the page (searched back twice the cadence, at most 180 days),
their "talked" tap, and the page file's last edit. Code reads no mail or calendar. Pages that are Sensitive, unreadable or name a
hidden person are never used. State is `meta.touch[<page hash>] = {done_at, snooze_until, stopped, nudged_at, undo}`.
shortcut: `nudged_at` rests a page for NUDGE_REST after a note so an ignored one is not repeated daily; tune it if people want a different pace."""
import logging
from pathlib import Path

from ..host.sessions import redact
from . import loops, notifier, people
from .common import D, clip, local_day, preferences
from .store import keys

log = logging.getLogger(__name__)

META, SNOOZE_DAYS, NUDGE_REST, SIGNAL_DAYS, SIGNALS = "touch", 7, 7 * D, 180, 2000
FIELDS = ("done_at", "snooze_until", "stopped")  # what a Done, Snooze or Drop changes, and Undo restores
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


def resting(row, now):
    """Snoozed, stopped, answered or nudged lately: not offered again yet."""
    return bool(row.get("stopped") or (row.get("snooze_until") or 0) > now or now - (row.get("nudged_at") or 0) < NUDGE_REST)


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


def overdue(k, now):
    """Person pages with a cadence that are overdue, the most overdue first: {h, page, cadence, last, due, over}. Raises when the
    people pages cannot be listed."""
    mine = [(p, d) for p in people.pages(k) if p["kind"] == "person" and not p["private"] and (d := people.cadence(p["text"]))]
    if not mine:
        return []
    # shortcut: the SIGNALS newest by state_since stand for the newest by creation (a signal disposed late can rank higher), so one call
    # reads at most SIGNALS rows; upgrade to a per-tick cache in meta if that ordering ever matters.
    heard = sorted(((e["payload"]["created"], people.fold(e["payload"]["excerpt"])) for e in k.store.query("signal", since=now - SIGNAL_DAYS * D, limit=SIGNALS)
                    if e["payload"].get("excerpt") and (e["payload"].get("created") or 0) >= now - SIGNAL_DAYS * D), reverse=True)[:SIGNALS]
    saved, out = k.store.meta(META, {}), []
    for p, days in mine:
        h = keys.page_key(p["rel"])[5:]
        try:
            edited = (Path(k.home) / "muse" / p["rel"]).stat().st_mtime
        except OSError:
            continue
        since = now - min(2 * days, SIGNAL_DAYS) * D
        said = max((at for at, folded in heard if at >= since and people.search(p["names"], folded)), default=0)
        last = max(said, edited, (saved.get(h) or {}).get("done_at") or 0)
        if now - last > days * D:
            out.append({"h": h, "page": p, "cadence": days, "last": last, "due": last + days * D, "over": now - last - days * D})
    return sorted(out, key=lambda r: (-r["over"], r["page"]["rel"]))


def _name(page):
    return clip(redact(page["name"]), 100)


def _title(r):
    return f"Keep in touch with {_name(r['page'])}"


def _text(k, r):
    page = r["page"]
    visible = loops.shown(k)
    what = next((redact(e["payload"]["what"]) for e in loops.live(k) if (c := e["payload"].get("counterparty")) and people.mentions(page["names"], c)
                 and visible(e["payload"])), None)
    return (f"It's been about {span(round((r['over'] + r['cadence'] * D) / D))} since you last mentioned {_name(page)} (you wanted every {span(r['cadence'])})."
            + (f" Something to open with: {clip(what, 150)}." if what else ""))


def tick(k, now):
    """Draft the note for the most overdue page, once per local day. A page list that cannot be read leaves the day open for a retry."""
    if not _on(k):
        return 0
    day = local_day(now, k.tz())
    if k.store.meta("touch_day") == day:
        return 0
    try:
        found = overdue(k, now)
    except (OSError, ValueError) as exc:
        log.warning("Muse cannot keep in touch while the people pages cannot be read: %s", exc)
        return 0
    saved = k.store.meta(META, {})
    live = {ev for e in k.store.query("notice", state=("drafted", "scheduled", "sending")) for ev in e["payload"].get("evidence") or ()}
    pick = next((r for r in found if not resting(saved.get(r["h"]) or {}, now) and f"touch:{r['h']}" not in live), None)
    if pick:
        notifier.draft(k, text=_text(k, pick), priority="ordinary", title="Keep in touch", notice_key=keys.touch_notice_key(pick["h"], day),
                       topic=notifier.LOOP_TOPIC, kind="tell", evidence=[f"touch:{pick['h']}"], now=now)
        edit(k, META, None, pick["h"], lambda row: row.update(nudged_at=now))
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
