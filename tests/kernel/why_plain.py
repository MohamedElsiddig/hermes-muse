"""Kernel acceptance part: v0.9.8 R11, one plain sentence per decision (`why.say`), on rows, traces and the notices list."""
from kernel._common import *  # noqa: E402,F401,F403


def part_why_plain(base):
    from hermes_muse.kernel import candidates, recheck, why
    from hermes_muse.views import Views

    k = Kernel(make_home(base / "why", {}), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    tz = k.tz()
    check("R11 every REASONS value (incl. each prep_fallback) has a plain sentence, with no placeholder left",
          all(r in why.SAY and "{" not in why.say({"reason": r, "until": T0 + 60, "at": T0}) for r in candidates.REASONS)
          and set(why.SAY) == set(candidates.REASONS), sorted(set(candidates.REASONS) ^ set(why.SAY)))
    check("R11 an unknown reason gets the generic line, never an invented one",
          why.say({"reason": "nope"}) == "Decision recorded; no plain reason is available", None)
    same = why.say({"reason": "quiet_hours", "until": T0 + 8 * H, "at": T0}, tz)
    other = why.say({"reason": "daily_max", "until": T0 + 3 * D, "at": T0}, tz)
    check("R11 `until` is profile-local HH:MM today and carries the date on another day; no time, no 'until'",
          same == "Held for quiet hours until 18:00" and other == "Held until 2026-11-01 10:00: today's limit of proactive notices is reached"
          and why.say({"reason": "quiet_hours"}) == "Held for quiet hours", (same, other))
    east = timezone(timedelta(hours=3))
    check("R11 the time follows the profile zone", why.say({"reason": "quiet_hours", "until": T0 + 8 * H, "at": T0}, east).endswith("until 21:00"), None)

    notice = k.store.create("notice", "src:why1", {"text": "SECRET WORDS", "title": "SECRET TITLE", "priority": "ordinary", "topic": "t",
                                                    "kind": "tell", "generation": 0}, state="scheduled", deadline=T0 + D, now=T0)
    n = k.store.get(notice["id"])
    candidates.record_decision(k.store, n, stage="schedule", reason="quiet_hours", verdict="held", now=T0, tz=tz, until=T0 + 8 * H)
    candidates.record_decision(k.store, n, stage="claim", reason="learned_quiet", verdict="withdrawn", now=T0 + 60, tz=tz)
    rows = why.decisions(k.store, 0, tz)
    check("R11 decision rows carry `line`, newest first, and no notice text",
          [r["line"] for r in rows] == ["Not sent: you rated this kind of notice stop or not useful", "Held for quiet hours until 18:00"]
          and "SECRET" not in json.dumps(rows), rows)
    out = why.trace(k.store, T0 + 120, entity_id=n["id"], tz=tz)
    check("R11 trace gains `lines`, oldest first, in step with `decisions`",
          out["lines"] == ["Held for quiet hours until 18:00", "Not sent: you rated this kind of notice stop or not useful"]
          and len(out["decisions"]) == 2, out["lines"])
    with k.store.atomic():
        recheck.forget_notices(k, [k.store.get(n["id"])], T0 + 100)
    gone = why.trace(k.store, T0 + 120, entity_id=n["id"], tz=tz)
    check("R11 a forgotten notice still gets plain lines and shows ids only (no text, no key)",
          gone.get("forgotten") and gone["lines"] and "SECRET" not in json.dumps(gone) and gone["shell"]["natural_key"] == "", gone.get("lines"))
    views = Views(k.home)
    check("R11 the Dashboard decisions page carries the same `line`",
          all("line" in r for r in views.decisions(days=3650, now=T0 + 200)["items"]), None)
    sent = k.store.create("notice", "src:why2", {"text": "hello", "title": "Hi", "priority": "ordinary", "topic": "t", "kind": "tell",
                                                  "generation": 0, "sent_at": T0}, state="sent", now=T0)
    held = k.store.create("notice", "src:why3", {"text": "x", "title": "H", "priority": "ordinary", "topic": "t", "kind": "tell",
                                                  "generation": 0, "sent_at": T0}, state="sent", now=T0)
    candidates.record_decision(k.store, k.store.get(held["id"]), stage="schedule", reason="quiet_hours", verdict="held", now=T0, tz=tz, until=T0 + H)
    candidates.record_decision(k.store, k.store.get(sent["id"]), stage="claim", reason="urgent_bypass", verdict="sent", now=T0, tz=tz)
    shown = {r["id"]: r for r in views.notices(now=T0 + 200)["items"]}
    check("R11 Recent notices rows carry `why_line` from the newest decision (None when none was logged or the newest is a hold)",
          shown[sent["id"]]["why_line"] == "Sent now: it was urgent", shown)
    check("R11 a sent notice never shows a stale hold: newest decision a hold gives null, only send-type decisions show",
          shown[held["id"]]["why_line"] is None, shown[held["id"]])
    # every reason the code can log reads back with its own plain line on every path: list, read by id, activity
    from hermes_muse.kernel import ops
    from hermes_muse.surface import Surface
    every = k.store.create("notice", "src:why4", {"text": "t", "title": "T", "priority": "ordinary", "topic": "t", "kind": "tell",
                                                   "generation": 0}, state="scheduled", deadline=T0 + D, now=T0)
    for r in candidates.REASONS:
        candidates.record_decision(k.store, k.store.get(every["id"]), stage="claim", reason=r, verdict="held", now=T0 + 300, tz=tz, until=T0 + H)
    mine = [r for r in why.decisions(k.store, T0 + 299, tz) if r["subject"] == every["id"]]
    generic = "Decision recorded; no plain reason is available"
    check("R11 every logged reason reads back from the list with its own plain line", len(mine) == len(candidates.REASONS)
          and all(r["line"] != generic and "{" not in r["line"] for r in mine), [r["reason"] for r in mine if r["line"] == generic])
    one = Surface(k).handle("muse_manage", {"action": "read", "data": {"kind": "decision", "id": mine[0]["id"]}}, {"kind": "user", "session_id": "s"}).get("result") or {}
    check("R11 reading one decision by id also carries its plain line", one.get("line") == mine[0]["line"], one)
    acts = [r for r in ops.activity(k.store, T0 + 400, 1, tz) if r["type"] == "decision" and r["id"] in {m["id"] for m in mine}]
    check("R11 the activity timeline's decision rows carry the line", len(acts) == len(mine) and all(r["line"] for r in acts), acts[:1])
    return k
