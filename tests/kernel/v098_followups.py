"""Kernel acceptance part: v0.9.8 R14 Follow-ups (one list, shared verbs, Undo within 10 minutes, the brief's numbered line, numbered replies)."""
import sqlite3

from kernel._common import *  # noqa: E402,F401,F403


def _raises(fn, exc=(ValueError, KeyError)):
    try:
        fn()
    except exc:
        return True
    return False


def part_v098_followups(base):
    from hermes_muse.kernel import brief, commitments, companion, dates, followups, loops, records, suggestions

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    host.caller = lambda session_id="", **kw: {"a": "automation", "g": "group", "k": "child", "c": "cron"}.get(session_id[:1], "user")
    home = make_home(base / "home", {"brief": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "daily_max": None})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    hk = hooks.Hooks(k, clock=lambda: clock[0])
    hk.tick_soon = lambda: None
    hk.quiet_wake = lambda *a: None
    row = lambda ref: next((r for r in followups.items(k, clock[0]) if r["ref"] == ref), None)  # noqa: E731
    tomorrow = datetime(2026, 10, 30, 9, 0, tzinfo=UTC).timestamp()

    # -- the list ---------------------------------------------------------------------------------
    soon = commitments.add(k, "chat:s:1", what="Call the bank", due_at=T0 + 2 * H, now=T0)
    late = commitments.add(k, "chat:s:2", what="Send overdue report", due_at=T0 - 2 * D, now=T0 - 3 * D)
    far = commitments.add(k, "chat:s:3", what="Far away thing", due_at=T0 + 10 * D, now=T0)
    undated_old = commitments.add(k, "chat:s:4", what="Old undated thing", now=T0 - 20 * D)
    undated = commitments.add(k, "chat:s:5", what="Recent undated thing", now=T0 - D)
    lp, _ = loops.add(k, "chat:s:6", kind="follow_up", what="Ask Sam about the quote", quote="I need to ask Sam about the quote", now=T0)
    hidden, _ = loops.add(k, "chat:s:7", kind="follow_up", what="Mention the hidden thing", quote="mention the hidden thing", now=T0)
    patch(k.store, hidden["id"], reason="test:private", payload={"private": True}, now=T0)
    ad = dates.add(k, "chat:s:8", label="Synthetic renewal", month=11, day=5, kind="renewal", now=T0)
    dates.add(k, "chat:s:9", label="Far birthday", month=3, day=1, kind="birthday", now=T0)
    sug = suggestions.add(k, "commitment", "chat:s:10", fields={"what": "Maybe call Lee", "quote": "I should call Lee"}, now=T0)
    rows = followups.items(k, T0)
    refs = [r["ref"] for r in rows]
    check("v098 followups list: due within 7 days or overdue, undated of the last 14 days, loops with a check within 7 days, dates within 14 days, pending suggestions; nothing far, old or veiled",
          {soon["id"], late["id"], undated["id"], lp["id"], ad["id"], sug["id"]} == set(refs) and far["id"] not in refs
          and undated_old["id"] not in refs and hidden["id"] not in refs, refs)
    check("v098 followups rows: ref is the entity id, kind its prefix, soonest first (overdue first, no time last), verbs per kind",
          refs[0] == late["id"] and rows[-1]["when"] is None and all(r["kind"] == r["ref"].split(":")[0] for r in rows)
          and row(soon["id"])["verbs"] == ["done", "snooze", "drop"] and row(ad["id"])["verbs"] == ["done", "drop"]
          and row(sug["id"])["verbs"] == ["done", "drop"] and row(soon["id"])["title"] == "Call the bank", rows)
    check("v098 followups: an unknown kind, a missing ref and a verb not offered are refused",
          _raises(lambda: followups.act(k, "nothing:x", "done", T0), KeyError) and _raises(lambda: followups.act(k, "commitment:nope", "done", T0), KeyError)
          and _raises(lambda: followups.act(k, soon["id"], "later", T0), ValueError)
          and _raises(lambda: followups.act(k, ad["id"], "snooze", T0), ValueError) and _raises(lambda: followups.act(k, sug["id"], "snooze", T0), ValueError)
          and _raises(lambda: followups.act(k, ad["id"], "undo", T0), ValueError) and _raises(lambda: followups.act(k, soon["id"], "undo", T0), ValueError), None)

    # -- commitment: done, drop, snooze, a series, and Undo ---------------------------------------------
    done = followups.act(k, soon["id"], "done", T0)
    mark = k.store.get(soon["id"])["payload"]["undo"]
    check("v098 commitment done: state done, the undo mark written in the same change, the row leaves the list, the result says how long Undo works",
          done["state"] == "done" and done["undo_until"] == T0 + followups.UNDO and mark["verb"] == "done" and mark["at"] == T0 and row(soon["id"]) is None, done)
    back = followups.act(k, soon["id"], "undo", T0 + 100)
    after = k.store.get(soon["id"])
    check("v098 commitment undo: back to open with reason undo, what and due_at kept, the mark cleared, listed again; a second undo is refused",
          back["state"] == "open" and after["payload"]["what"] == "Call the bank" and after["payload"]["due_at"] == T0 + 2 * H and after["payload"].get("undo") is None
          and k.store.events(soon["id"])[-1]["reason"] == "undo" and row(soon["id"]) is not None
          and _raises(lambda: followups.undo(k, soon["id"], T0 + 101)), after["payload"])
    followups.act(k, soon["id"], "drop", T0 + 200)
    check("v098 commitment drop then undo at 600 s works, at 601 s is refused (the row stays dropped)",
          _raises(lambda: followups.undo(k, soon["id"], T0 + 200 + followups.UNDO + 1)) and k.store.get(soon["id"])["state"] == "dropped"
          and followups.undo(k, soon["id"], T0 + 200 + followups.UNDO)["state"] == "open", None)
    closed = commitments.add(k, "chat:s:11", what="Closed synthetic thing", due_at=T0 + H, now=T0)
    followups.act(k, closed["id"], "done", T0 + 50)
    check("v098 old writers cannot reopen: close and update refuse a done row, feedback stop leaves it, a replayed Done is refused",
          _raises(lambda: commitments.close(k, closed["id"], "dropped", T0 + 60)) and _raises(lambda: commitments.update(k, closed["id"], what="Changed", now=T0 + 60))
          and records.feedback(k, k.store.get(closed["id"]), "stop", now=T0 + 60)["state"] == "done"
          and _raises(lambda: followups.act(k, closed["id"], "done", T0 + 60)) and k.store.get(closed["id"])["state"] == "done", None)
    reopened_by_stop = commitments.add(k, "chat:s:12", what="Dropped synthetic thing", due_at=T0 + H, now=T0)
    followups.act(k, reopened_by_stop["id"], "drop", T0)
    ad2 = dates.add(k, "chat:s:13", label="Stopped synthetic date", month=11, day=6, kind="deadline", now=T0)
    followups.act(k, ad2["id"], "drop", T0)
    check("v098 old writers cannot reopen: stop feedback on a dropped commitment or a removed date changes nothing",
          records.feedback(k, k.store.get(reopened_by_stop["id"]), "stop", now=T0 + 5)["state"] == "dropped"
          and records.feedback(k, k.store.get(ad2["id"]), "stop", now=T0 + 5)["state"] == "removed", None)

    snoozed = followups.act(k, late["id"], "snooze", T0)
    s = k.store.get(late["id"])["payload"]
    check("v098 commitment snooze: due tomorrow 09:00 local, reminded_at cleared, an undo mark with the prior time",
          s["due_at"] == tomorrow and snoozed["until"] == tomorrow and s["undo"]["prior"]["due_at"] == T0 - 2 * D and s.get("reminded_at") is None, s)
    followups.act(k, late["id"], "undo", T0 + 30)
    s = k.store.get(late["id"])
    check("v098 commitment snooze undo: the old due time is back and the deadline follows it", s["payload"]["due_at"] == T0 - 2 * D and s["payload"].get("undo") is None
          and s["deadline"] == T0 - 2 * D + commitments.KEEP, s["payload"])
    quiet = Kernel(make_home(base / "quiet", {"start_hour": 11, "end_hour": 22}), adapter=host, clock=lambda: clock[0])
    check("v098 snooze time moves to the waking window's opening when 09:00 is outside it",
          followups.tomorrow(quiet, T0) == datetime(2026, 10, 30, 11, 0, tzinfo=UTC).timestamp() and followups.tomorrow(k, T0) == tomorrow, None)

    series = commitments.add(k, "chat:s:14", what="Weekly synthetic review", due_at=T0 - H, timed=True,
                             extra=commitments.extras({"repeat": "day"}, T0 - H, k.tz()), now=T0 - D)
    before = k.store.get(series["id"])["payload"]
    advanced = followups.act(k, series["id"], "done", T0)
    mid = k.store.get(series["id"])
    check("v098 series done advances to the next occurrence and stays open; Undo puts the old occurrence back",
          advanced["state"] == "open" and mid["payload"]["occurrence"] > before["occurrence"] and mid["payload"]["occurrences"] == before.get("occurrences", 0) + 1, mid["payload"])
    followups.act(k, series["id"], "undo", T0 + 60)
    restored = k.store.get(series["id"])["payload"]
    check("v098 series undo: occurrence, due_at, occurrences and reminded_at restored, repeat kept",
          all(restored.get(f) == before.get(f) for f in ("occurrence", "due_at", "occurrences", "reminded_at")) and restored["repeat"] == before["repeat"]
          and restored.get("undo") is None, restored)
    future = commitments.add(k, "chat:s:15", what="Future series", due_at=T0 + 3 * D, extra=commitments.extras({"repeat": "day"}, T0 + 3 * D, k.tz()), now=T0)
    unchanged = followups.act(k, future["id"], "done", T0)
    check("v098 series done on an occurrence not due yet is unchanged and leaves no undo mark",
          unchanged["result"] == "unchanged" and "undo_until" not in unchanged and k.store.get(future["id"])["payload"].get("undo") is None, unchanged)
    drop_series = commitments.add(k, "chat:s:16", what="Dropped series", due_at=T0 + H, extra=commitments.extras({"repeat": "day"}, T0 + H, k.tz()), now=T0)
    followups.act(k, drop_series["id"], "drop", T0)
    followups.act(k, drop_series["id"], "undo", T0 + 5)
    check("v098 a dropped series comes back whole", k.store.get(drop_series["id"])["state"] == "open" and k.store.get(drop_series["id"])["payload"]["repeat"], None)

    # -- open loop ---------------------------------------------------------------------------------
    first = followups.act(k, lp["id"], "done", T0)
    check("v098 open loop done: resolved with an undo mark; Undo reopens it with its check time and deadline",
          first["state"] == "resolved" and followups.act(k, lp["id"], "undo", T0 + 10)["state"] == "open"
          and k.store.get(lp["id"])["payload"]["check_at"] == lp["payload"]["check_at"] and k.store.get(lp["id"])["deadline"] == lp["deadline"], first)
    sn = followups.act(k, lp["id"], "snooze", T0 + 20)
    check("v098 open loop snooze: snoozed until tomorrow 09:00; Undo wakes it as it was",
          sn["state"] == "snoozed" and k.store.get(lp["id"])["deadline"] == tomorrow and followups.act(k, lp["id"], "undo", T0 + 30)["state"] == "open"
          and k.store.get(lp["id"])["deadline"] == lp["deadline"], sn)
    followups.act(k, lp["id"], "snooze", T0 + 40)
    followups.act(k, lp["id"], "drop", T0 + 50)
    check("v098 open loop dropped from snoozed: Undo returns it to snoozed with the same wake time",
          followups.act(k, lp["id"], "undo", T0 + 60)["state"] == "snoozed" and k.store.get(lp["id"])["deadline"] == tomorrow, None)
    late_loop, _ = loops.add(k, "chat:s:19", kind="follow_up", what="Late loop", quote="a late loop", now=T0)
    followups.act(k, late_loop["id"], "done", T0)
    check("v098 open loop undo after 10 minutes is refused", _raises(lambda: followups.undo(k, late_loop["id"], T0 + followups.UNDO + 1))
          and k.store.get(late_loop["id"])["state"] == "resolved", None)

    # -- annual date -------------------------------------------------------------------------------
    due_before = len(k.store.query("notice"))
    acked = followups.act(k, ad["id"], "done", T0)
    check("v098 annual date done: acked for the occurrence year, off the list, and no lead nudge is drafted for it",
          acked["state"] == "active" and k.store.get(ad["id"])["payload"]["acked"] == 2026 and row(ad["id"]) is None
          and dates.due(k, datetime(2026, 10, 29, 10, 0, tzinfo=UTC).timestamp()) == 0
          and not [n for n in k.store.query("notice") if f"annual_date:{ad['id']}" in (n["payload"].get("evidence") or ())], due_before)
    followups.act(k, ad["id"], "undo", T0 + 5)
    check("v098 annual date done undo: acked is cleared and it is listed again", k.store.get(ad["id"])["payload"].get("acked") is None and row(ad["id"]) is not None, None)
    followups.act(k, ad["id"], "drop", T0 + 10)
    gone = k.store.get(ad["id"])
    check("v098 annual date drop: removed with an undo mark, off the list", gone["state"] == "removed" and gone["payload"]["undo"]["verb"] == "drop" and row(ad["id"]) is None, gone["state"])
    check("v098 annual date drop undo: active again; refused after 10 minutes",
          followups.act(k, ad["id"], "undo", T0 + 20)["state"] == "active" and k.store.get(ad["id"])["payload"].get("undo") is None, None)
    followups.act(k, ad["id"], "drop", T0 + 30)
    check("v098 annual date undo refused past 600 s", _raises(lambda: followups.undo(k, ad["id"], T0 + 30 + followups.UNDO + 1)) and k.store.get(ad["id"])["state"] == "removed", None)

    # -- suggestion --------------------------------------------------------------------------------
    taken = followups.act(k, sug["id"], "done", T0)
    made = [c for c in k.store.query("commitment") if c["payload"].get("signal_ref") == "chat:s:10"]
    check("v098 suggestion done accepts it (a commitment is created); no Undo is offered", taken["state"] == "accepted" and "undo_until" not in taken and len(made) == 1
          and _raises(lambda: followups.undo(k, sug["id"], T0 + 1)), taken)
    sug2 = suggestions.add(k, "commitment", "chat:s:17", fields={"what": "Maybe write Kim", "quote": "I might write Kim"}, now=T0)
    check("v098 suggestion drop dismisses it for good", followups.act(k, sug2["id"], "drop", T0)["state"] == "dismissed" and row(sug2["id"]) is None, None)

    # -- records.feedback undo ----------------------------------------------------------------------
    fb = commitments.add(k, "chat:s:18", what="Feedback undo thing", due_at=T0 + H, now=T0)
    followups.act(k, fb["id"], "done", T0)
    out = records.feedback(k, k.store.get(fb["id"]), "undo", now=T0 + 30)
    check("v098 feedback value=undo on a commitment takes the Done back; a second undo is refused; a notice still goes to the card path",
          out == {"result": "recorded", "id": fb["id"], "state": "open"} and _raises(lambda: records.feedback(k, k.store.get(fb["id"]), "undo", now=T0 + 31))
          and _raises(lambda: records.feedback(k, k.store.get(lp["id"]) | {"kind": "interest"}, "undo", now=T0)), out)

    # -- parse -------------------------------------------------------------------------------------
    good = {"1 done": [(1, "done")], " 1 done, 2 snooze ": [(1, "done"), (2, "snooze")], "2 and 3 drop": [(2, "drop"), (3, "drop")],
            "1, 2 done; 3 undo.": [(1, "done"), (2, "done"), (3, "undo")], "1 DONE": [(1, "done")], "10 drop 11 done": [(10, "drop"), (11, "done")]}
    bad = ("I have 2 done", "1 done please", "done 1", "1 done and 2 snooze", "1", "done", "", "123 done", "1 finished", "1 done\n\nthanks", "x" * 200,
           "1 done, then call me", None)
    check("v098 parse: whole-message numbered verbs only", all(followups.parse(t) == v for t, v in good.items()) and all(followups.parse(t) == [] for t in bad),
          {str(t): followups.parse(t) for t in (*good, *bad)})

    # -- the brief's numbered line and numbered replies -----------------------------------------------
    fresh = Kernel(make_home(base / "brief", {"brief": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "daily_max": None}),
                   adapter=host, clock=lambda: clock[0])
    fresh_hk = hooks.Hooks(fresh, clock=lambda: clock[0])
    fresh_hk.tick_soon = lambda: None
    fresh_hk.quiet_wake = lambda *a: None
    c1 = commitments.add(fresh, "chat:b:1", what="Call the bank", due_at=T0 - 2 * D, now=T0 - 3 * D)
    c2 = commitments.add(fresh, "chat:b:2", what="Pay the invoice", due_at=T0 + D, now=T0)
    c3 = commitments.add(fresh, "chat:b:3", what="Book the dentist", due_at=T0 + 3 * D, now=T0)
    l1, _ = loops.add(fresh, "chat:b:4", kind="waiting_on", what="Reply from Pat", quote="waiting on Pat", counterparty="Pat", now=T0)
    goal = goals.create(fresh, title="Due goal", criteria="Done", session_id="chat", by="user", now=T0)["goal_id"]
    goals.update(fresh, goal, {"deadline": T0 - 60}, by="user", now=T0)
    def send(notice):
        patch(fresh.store, notice["id"], "sending", reason="test", payload={"sent_at": clock[0]}, now=clock[0])
        patch(fresh.store, notice["id"], "sent", reason="test", payload={"sent_at": clock[0], "verified_at": clock[0]}, now=clock[0])

    check("v098 brief drafts one notice", brief.due(fresh, T0) == 1, None)
    note = fresh.store.query("notice", natural_key=f"brief:2026-10-29")[0]
    text, listed = note["payload"]["text"], note["payload"].get("followups")
    order = [c1["id"], c2["id"], c3["id"]]
    check("v098 brief: one numbered Follow-ups line replaces Commitments due and Dates; payload.followups holds the refs in number order; Goals due is unchanged",
          "On your list:\n1. Call the bank (overdue)\n2. Pay the invoice tomorrow\n3. Book the dentist in 3 days\n4. Reply from Pat in 3 days" in text and "Commitments due" not in text and "Dates:" not in text
          and "Goals due: Due goal" in text and listed[:3] == order and l1["id"] in listed and len(listed) == 4
          and all(f"{n}. " in text for n in range(1, 5)), [text, listed])
    many = Kernel(make_home(base / "many", {}), adapter=host, clock=lambda: clock[0])
    for n in range(12):
        commitments.add(many, f"chat:m:{n}", what=f"Synthetic thing {n}", due_at=T0 + n * H, now=T0)
    refs_many = []
    line = "\n".join(brief._sections(many, T0, many.tz(), refs_many))
    check("v098 brief: at most 9 numbered rows, ordered by time", len(refs_many) == 9 and "\n9. " in line and "\n10. " not in line and "\n1. Synthetic thing 0 today" in line, line)

    def say(message, session="s1", kernel=None, hook=None):
        out = (hook or fresh_hk).pre_turn(session_id=session, user_message=message, conversation_history=[{"role": "user", "content": message}])
        return "\n".join(ln for ln in (out or {}).get("context", "").splitlines() if ln.startswith("[Muse follow-ups]"))

    check("v098 numbered reply: nothing while the brief is not sent", say("1 done") == "", None)
    send(note)
    check("v098 brief.mentioned still finds a goal by its heading",
          brief.mentioned(fresh, fresh.store.query("goal")[0], T0 - 60), None)
    reply1 = say("1 done, 2 snooze, 9 drop")
    check("v098 numbered reply: applies the verbs, names what was and was not applied, offers Undo, titles quoted",
          fresh.store.get(c1["id"])["state"] == "done" and fresh.store.get(c2["id"])["payload"]["due_at"] == tomorrow
          and "applied: 1 done (\"Call the bank\"); 2 snoozed to Fri 09:00 (\"Pay the invoice\")" in reply1 and "Not applied: 9 (no such item)" in reply1
          and 'Undo within 10 minutes: "1 undo", "2 undo"' in reply1 and "do not call tools" in reply1, reply1)
    clock[0] = T0 + 60
    reply2 = say("1 undo")
    check("v098 numbered reply: N undo takes it back in the next turn", fresh.store.get(c1["id"])["state"] == "open" and "1 undone" in reply2, reply2)
    again = say("1 done, 1 done")
    check("v098 numbered reply: a verb that cannot apply is reported, the rest still applies",
          "Not applied: 1 (" in again and "1 done" in again and fresh.store.get(c1["id"])["state"] == "done", again)
    check("v098 numbered reply: other messages are not replies (extra words, a number in a sentence)",
          say("I have 2 done") == "" and say("1 done please") == "" and say("what is due") == "", None)
    check("v098 numbered reply: automation, group, child and cron turns never parse",
          all(say("2 drop", session=f"{c}1") == "" for c in "agkc") and fresh.store.get(c2["id"])["state"] == "open", None)
    clock[0] = T0 + D + 60
    check("v098 numbered reply: a list older than 24 hours is not answered", say("3 done") == "" and fresh.store.get(c3["id"])["state"] == "open", None)
    clock[0] = T0 + 120
    patch(fresh.store, note["id"], reason="test", payload={"followups": [c3["id"]]}, now=clock[0])
    with mock.patch.object(fresh.store, "atomic", side_effect=sqlite3.OperationalError("database is locked")):
        busy = followups.reply(fresh, [c3["id"]], [(1, "done")], clock[0], wait=0.01)
    check("v098 numbered reply: a busy Store applies nothing and the line says so", "busy" in busy and fresh.store.get(c3["id"])["state"] == "open", busy)
    check("v098 numbered reply: it acts on the newest list that was sent", "1 done" in say("1 done") and fresh.store.get(c3["id"])["state"] == "done", None)
    forgotten_list = commitments.add(fresh, "chat:b:5", what="Forgotten later", due_at=T0 + H, now=T0)
    patch(fresh.store, note["id"], reason="test", payload={"followups": [forgotten_list["id"]]}, now=clock[0])
    records.forget(fresh, fresh.store.get(forgotten_list["id"]), now=clock[0])
    check("v098 numbered reply: a row forgotten since the list went out is not applied", "Not applied: 1 (no such item)" in say("1 done"), None)
    return k
