"""Check-list watch (F11, pref `checks`, default empty): things the user wants looked at on a schedule, such as disk use or the age of
the last backup. Code owns the list, the schedule, the limits and the edge; the patrol only reads.

A check is `{name, how, hint, every_hours, above, below}`. `how` names a read the patrol may ALREADY use (a built-in command or tool, or one
the user added in `fence_commands`/`fence_tools`): `preferences.update` refuses any other name, and a check whose read has since been
withdrawn is simply not offered, so a check can never widen what a job run may do. The patrol packet's `context.checks_due` lists up to
5 checks past `every_hours` (each is also source `check:<name>`, so a failing read backs off like any source); the patrol runs the read and
calls `observe` with that source id, no items and `measure = {value, text}`. `record` keeps `meta.checks[name]`. A reading that crosses
a limit (ok to above or below) is handed to the existing pushed-event detector (`detectors.push`): the next patrol run gets one
`detector` item and words it through every gate, once per crossing. Muse never fixes anything; the skill lets the run draft a fix as a
`start` card for the user to run. The morning Briefing carries a "Checks:" line. Health `checks_stale`: no reading for 3 x `every_hours`.
"""
from ..host.sessions import redact
from . import detectors, fence, sources
from .common import H, one_line, preferences

META, DUE_MAX, TEXT_MAX = "checks", 5, 200


def configured(prefs):
    """The checks with their defaults filled in, in file order."""
    return [{"hint": "", "every_hours": 24, "above": None, "below": None, **c} for c in prefs["checks"]]


def context(k, now):
    """`context.checks_due` of a patrol packet: nothing (no key) when none is configured, allowed and due. First offer of a check is
    stamped (`seen`) so Health can tell one that was never read."""
    try:
        prefs = preferences(k.home)
    except ValueError:  # invalid preferences hold every notice anyway
        return {}
    todo = configured(prefs)
    if not todo:
        return {}
    allowed = fence.reads(prefs)
    states = {e["natural_key"]: e["payload"] for e in k.store.query("source") if e["natural_key"].startswith(sources.CHECK)}
    every = {sources.CHECK + c["name"]: c["every_hours"] * 60 for c in todo}
    due = sorted(((states.get(sources.CHECK + c["name"], {}).get("last_checked") or 0, c["name"], c) for c in todo
                  if c["how"] in allowed and sources.next_check(sources.CHECK + c["name"], states.get(sources.CHECK + c["name"], {}), every) <= now),
                 key=lambda r: r[:2])[:DUE_MAX]
    rows = k.store.meta(META, {}) or {}
    fresh = {c["name"] for _, _, c in due if c["name"] not in rows}
    if fresh:
        k.store.set_meta(META, {**rows, **{n: {"seen": now} for n in fresh}})
    command = {e["name"]: " ".join(e["program"]) for e in prefs["fence_commands"]}
    return {"checks_due": [{"name": c["name"], "source_id": sources.CHECK + c["name"], "how": c["how"], "hint": c["hint"],
                            "above": c["above"], "below": c["below"], **({"command": command[c["how"]]} if c["how"] in command else {})}
                           for _, _, c in due]} if due else {}


def reading(k, source_id, measure, items, error):
    """Validate an `observe` of a check source before anything is written: (check, measure) for `record`, None for any other source."""
    if not source_id.startswith(sources.CHECK):
        if measure is not None:
            raise ValueError("measure belongs to a check: source; give items instead")
        return None
    try:
        todo = configured(preferences(k.home))
    except ValueError as exc:
        raise ValueError(f"preferences are invalid, so no check can be recorded: {exc}") from None
    check = next((c for c in todo if sources.CHECK + c["name"] == source_id), None)
    if check is None:
        raise ValueError(f"no check is named {source_id[len(sources.CHECK):]!r}; checks: {', '.join(c['name'] for c in todo) or 'none'}")
    if items:
        raise ValueError("a check observes no items: give measure {value, text}, or error when the read failed")
    if error:
        if measure is not None:
            raise ValueError("give measure or error, not both")
        return None
    if not isinstance(measure, dict) or set(measure) - {"value", "text"}:
        raise ValueError("a check needs measure {value: number or null, text}")
    value, text = measure.get("value"), measure.get("text", "")
    if not (value is None or type(value) in (int, float) and abs(value) < 1e15) or not isinstance(text, str):
        raise ValueError("measure.value must be a number or null, and measure.text a string")
    text = one_line(redact(text), TEXT_MAX)
    if value is None and not text:
        raise ValueError("measure needs a value or a text")
    return check, {"value": value, "text": text}


def _state(check, value, before):
    if value is None:
        return before  # text only: nothing to compare
    if check["above"] is not None and value > check["above"]:
        return "above"
    return "below" if check["below"] is not None and value < check["below"] else "ok"


def _shown(row):
    return row.get("text") or f"{row['value']:g}"


def record(k, found, now):
    """Keep one reading, and push the crossing (once) to the patrol. `fired` is what the patrol was last told: a crossing that could not
    be pushed (the patrol is off, the detector full or stopped) is tried again at the next reading."""
    check, measure = found
    name = check["name"]
    with k.store.atomic():
        rows = k.store.meta(META, {}) or {}
        before = rows.get(name, {})
        state = _state(check, measure["value"], before.get("state", "ok"))
        fired = before.get("fired", "ok")
        row = {**before, "at": now, "value": measure["value"], "text": measure["text"], "state": state}
        if state == "ok":
            fired = "ok"
        elif state != fired and measure["value"] is not None:
            try:
                told = detectors.wanted(preferences(k.home))
            except ValueError:
                told = False
            if told:
                limit = f"above {check['above']:g}" if state == "above" else f"below {check['below']:g}"
                shown = _shown(row)
                result = detectors.push(k.store, sources.CHECK + name, {
                    "title": f"Check {name}: {shown} ({limit})", "message_id": f"{sources.CHECK}{name}:{int(now)}", "at": now,
                    "text": f"{check['hint'] or name}: {shown}, {limit}. A check you set up crossed its limit."}, now)
                if result in ("recorded", "duplicate"):
                    fired = state
        names = {c["name"] for c in configured(preferences(k.home))}
        k.store.set_meta(META, {**{n: r for n, r in rows.items() if n in names}, name: {**row, "fired": fired}})


def line(k, now, rides):
    """The Briefing's "Checks:" line as a list of 0 or 1 lines: each reading with its state. It rides along with a Briefing that has other
    lines (`rides`); alone it is only worth a message when a check is outside its limit or its reading is old."""
    try:
        todo = configured(preferences(k.home))
    except ValueError:
        return []
    rows = k.store.meta(META, {}) or {}
    parts, attention = [], False
    for c in todo:
        row = rows.get(c["name"]) or {}
        if row.get("at") is None:
            continue
        old = now - row["at"] > 2 * c["every_hours"] * H
        label = "ok" if row["state"] == "ok" or c[row["state"]] is None else f"{row['state']} {c[row['state']]:g}"  # a limit cleared since the crossing reads ok
        age = f", read {int((now - row['at']) // H)} h ago" if old else ""
        parts.append(f"{c['name']} {_shown(row)} ({label}{age})")
        attention = attention or row["state"] != "ok" or old
    return [f"Checks: {'; '.join(parts)}"] if parts and (rides or attention) else []
