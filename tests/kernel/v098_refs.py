"""Kernel acceptance part: v0.9.8 Follow-ups ref contract, every provider kind through act, undo and the numbered reply."""
from _followups_seed import PREFS, seed_all  # noqa: E402
from kernel._common import *  # noqa: E402,F401,F403


def _shape(out, ref, verb):
    return (out.get("result") == "applied" and out.get("ref") == ref and out.get("verb") == verb and out.get("state")
            and out.get("title") and out["title"] != "(untitled)" and ("undo_until" in out) == (verb != "undo"))


def part_v098_refs(base):
    from hermes_muse.kernel import commitments, followups

    clock = [T0]
    host = FakeHost(lambda: clock[0])

    def fresh(name):
        k = Kernel(make_home(base / name, PREFS), adapter=host, clock=lambda: clock[0])
        return k, seed_all(k, T0)

    k, refs = fresh("direct")
    check("v098 refs: one row of every provider kind, each ref the id or `<kind>:<hash>` the list hands out (no doubled prefix)",
          set(refs) == set(followups.SOURCES) and all(r.partition(":")[0] == kind for kind, rs in refs.items() for r in rs)
          and not any(r.startswith("dated:dated:") for rs in refs.values() for r in rs), refs)
    now = T0 + 1
    for kind, rs in refs.items():
        ref, offered = rs[0], next(r["verbs"] for r in followups.items(k, T0) if r["ref"] == rs[0])
        for verb in offered:
            now += 1
            if kind == "suggestion":  # accepting or dismissing makes rows: no Undo, one suggestion per verb
                ref = rs[0 if verb == "done" else 1]
            try:
                out = followups.act(k, ref, verb, now)
            except Exception as exc:  # noqa: BLE001
                check(f"v098 refs {kind}: act {verb}", False, repr(exc))
                continue
            check(f"v098 refs {kind}: act {verb} answers {{result, ref, verb, state, title}}" + (", until" if verb == "snooze" else "")
                  + ("" if kind == "suggestion" else ", undo_until"),
                  (out.get("ref") == ref and out.get("title") and out.get("state") if kind == "suggestion" else _shape(out, ref, verb))
                  and (verb != "snooze" or out.get("until")), out)
            if kind == "suggestion":
                check("v098 refs suggestion: Undo is refused", _refuses(lambda: followups.undo(k, ref, now + 1)), None)
                continue
            now += 1
            back = followups.act(k, ref, "undo", now)
            check(f"v098 refs {kind}: undo of {verb} answers the same shape, no undo_until, and the row is listed again",
                  _shape(back, ref, "undo") and any(r["ref"] == ref for r in followups.items(k, now)), back)
            check(f"v098 refs {kind}: followups.undo agrees (a second one is refused)", _refuses(lambda: followups.undo(k, ref, now + 1)), None)

    # the numbered reply: every kind applies and undoes through the refs a brief would store, one confirmation line per item
    k2, refs2 = fresh("reply")
    flat = [rs[0] for rs in refs2.values()]
    line = followups.reply(k2, flat, [(n, "done") for n in range(1, len(flat) + 1)], T0 + 5)
    check("v098 refs reply: 'done' on every kind applies each one, with its title and an Undo hint",
          "applied:" in line and "Not applied" not in line and line.count("done (") == len(flat), line)
    line = followups.reply(k2, flat, [(n, "undo") for n, r in enumerate(flat, 1) if not r.startswith("suggestion:")], T0 + 6)
    check("v098 refs reply: 'undo' of every undoable kind applies; nothing is reported as failed", "Not applied" not in line and line.count("undone (") == len(flat) - 1, line)
    # a provider answer without a title must not crash the reply after the change is applied
    real = followups.SOURCES["touch"]
    k3, refs3 = fresh("reply2")
    followups.SOURCES["touch"] = followups.Provider(real.items, lambda *a: {"result": "recorded"}, real.undo)
    try:
        line = followups.reply(k3, refs3["touch"], [(1, "done")], T0 + 5)
    finally:
        followups.SOURCES["touch"] = real
    check("v098 refs reply: an answer with no title still reports the item", "applied: 1 done" in line, line)

    # a last spaced step marked Done closes the row and advertises Undo: it must work
    tz = k.tz()
    first = datetime(2026, 10, 30, 9, 0, tzinfo=UTC).timestamp()
    s = commitments.add(k, "chat:last", kind="reminder", what="Review last", due_at=first, extra=commitments.extras({"repeat": "spaced"}, first, tz), now=T0)
    at = first
    for _ in range(3):
        at = k.store.get(s["id"])["payload"]["occurrence"] + H
        commitments.close(k, s["id"], "done", at)
    at = k.store.get(s["id"])["payload"]["occurrence"] + H
    done = followups.act(k, s["id"], "done", at)
    closed = k.store.get(s["id"])["state"]
    back = followups.act(k, s["id"], "undo", at + 5)
    check("v098 refs: Done on the last spaced step closes the row, offers Undo, and Undo reopens it at the same step and time",
          closed == "done" and done["state"] == "done" and "undo_until" in done and back["state"] == "open"
          and k.store.get(s["id"])["payload"]["repeat"]["step"] == 3, [closed, done, back])

    # Undo of a Done, Drop or Snooze re-allows the reminder the action withdrew
    r = commitments.add(k, "chat:remind", what="Pay the rent", due_at=T0 + 20 * 60, now=T0)
    for verb in ("done", "drop", "snooze"):
        e = k.store.get(r["id"])
        clock[0] = T0 + 25 * 60 + 100 * ("done", "drop", "snooze").index(verb)
        commitments.due(k, clock[0])
        drafted = [n for n in k.store.query("notice", state=notifier.UNSENT) if f"commitment:{r['id']}" in (n["payload"].get("evidence") or ())]
        followups.act(k, r["id"], verb, clock[0] + 1)
        withdrawn = k.store.get(drafted[0]["id"])["state"] == "withdrawn" if drafted else None
        followups.act(k, r["id"], "undo", clock[0] + 2)
        p = k.store.get(r["id"])["payload"]
        commitments.due(k, clock[0] + 3)
        redrafted = [n for n in k.store.query("notice", state=notifier.UNSENT) if f"commitment:{r['id']}" in (n["payload"].get("evidence") or ())]
        check(f"v098 refs: Undo of {verb} clears reminded_at after the unsent reminder was withdrawn, and the tick drafts it again",
              drafted and withdrawn and redrafted and p.get("reminded_at") is None, [drafted and withdrawn, bool(redrafted), p.get("reminded_at")])
        for n in redrafted:  # leave the row clean for the next verb: send nothing, just close the notice
            notifier.withdraw(k, n["id"], reason="test", now=clock[0] + 4, by_code=True)
        patch(k.store, r["id"], reason="test", payload={"reminded_at": None, "due_at": T0 + 20 * 60}, now=clock[0] + 5)

    # a reminder whose delivery ended unknown is never redrafted by Undo: that could resend it
    r = commitments.add(k, "chat:remind2", what="Call the bank", due_at=T0 + 20 * 60, now=T0)
    clock[0] = T0 + 25 * 60 + 400
    commitments.due(k, clock[0])
    n = next(n for n in k.store.query("notice", state=notifier.UNSENT) if f"commitment:{r['id']}" in (n["payload"].get("evidence") or ()))
    for to in ("sending", "unknown", "closed_unknown"):
        cur = k.store.get(n["id"])
        k.store.transition(n["id"], to, state=cur["state"], version=cur["version"], reason="test", now=clock[0])
    followups.act(k, r["id"], "done", clock[0] + 1)
    followups.act(k, r["id"], "undo", clock[0] + 2)
    commitments.due(k, clock[0] + 3)
    mine = [x for x in k.store.query("notice") if f"commitment:{r['id']}" in (x["payload"].get("evidence") or ())]
    check("v098 refs: Undo after a closed_unknown reminder keeps reminded_at and drafts nothing new",
          len(mine) == 1 and k.store.get(r["id"])["payload"].get("reminded_at") is not None, [x["state"] for x in mine])
    return k


def revision_of(path):
    from hermes_muse.content_io import revision
    return revision(path.read_bytes())


def _refuses(fn):
    try:
        fn()
    except (ValueError, KeyError):
        return True
    return False


def part_v098_forgets(base):
    from hermes_muse.kernel import brief, followups, records, reviews, touch

    clock = [T0]
    host = FakeHost(lambda: clock[0])

    def fresh(name):
        k = Kernel(make_home(base / name, PREFS), adapter=host, clock=lambda: clock[0])
        seed_all(k, T0)
        brief.due(k, T0)
        return k, next(e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC)

    def blank(k, e):
        p = k.store.get(e["id"])["payload"]
        return bool(p.get("forgotten")) and not p.get("text")

    k, b = fresh("dated")
    line = b["payload"]["text"]
    row = k.store.query("dated")[0]
    records.forget(k, row, now=T0 + 10)
    check("v098 forget dated: the daily brief that named the trip is blanked, not just the notices drafted from it",
          "Gym trial" in line and blank(k, b) and k.store.get(row["id"])["payload"].get("forgotten"), [line, k.store.get(b["id"])["payload"]])

    k, b = fresh("touch")
    rel = "memory/people/ana.md"
    check("v098 forget page: the brief names the person to keep in touch with", "Keep in touch with Ana" in b["payload"]["text"], b["payload"]["text"])
    real, calls = touch.forget, []

    def boom(*a):
        calls.append(1)
        raise OSError("disk")
    touch.forget = boom
    try:
        records.forget_content(k, rel, revision_of(k.home / "muse" / rel), now=T0 + 10)
    except OSError:
        pass
    finally:
        touch.forget = real
    check("v098 forget page: touch.forget runs before the unlink, so a failure leaves the page and no tombstone for a retry",
          calls and (k.home / "muse" / rel).exists() and not records.page_forgotten(k, rel) and not blank(k, b), None)
    records.forget_content(k, rel, revision_of(k.home / "muse" / rel), now=T0 + 20)
    check("v098 forget page: the retry blanks the brief and the notes, drops the meta row, removes the file and tombstones it",
          blank(k, b) and not (k.home / "muse" / rel).exists() and records.page_forgotten(k, rel) and not k.store.meta("touch", {})
          and all(r["kind"] != "touch" for r in followups.items(k, T0 + 30)), None)
    return k


def part_v098_reads(base):
    import inspect

    from hermes_muse import views
    from hermes_muse.kernel import brief, checkins, followups, reviews, touch

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    prefs = {**PREFS, "brief": False}
    k = Kernel(make_home(base / "read", prefs), adapter=host, clock=lambda: clock[0])
    day = datetime.fromtimestamp(T0, k.tz()).date()
    (k.home / "muse" / "DECISIONS.md").write_text(f"# Decisions\n\n- 2026-01-01 Keep the plan.\n  Review: {(day - timedelta(days=1)).isoformat()}\n", encoding="utf-8")
    k.store.set_meta("seed", 1)  # the database exists, the review switch has not been seen yet
    real = reviews._since
    reviews._since = lambda *a: (_ for _ in ()).throw(AssertionError("a read must not write"))
    try:
        before = views.Views(k.home).followups(None, 50, T0)["items"]
    finally:
        reviews._since = real
    check("v098 followups read: before the tick has stored `since` the decision rows are simply absent, and the read wrote nothing",
          not any(r["kind"] == "decision" for r in before) and k.store.meta("reviews") is None, before)
    reviews.tick(k, T0)
    reviews._since = lambda *a: (_ for _ in ()).throw(AssertionError("a read must not write"))
    try:
        page = views.Views(k.home).followups(None, 50, T0)["items"]
    finally:
        reviews._since = real
    check("v098 followups read: after a tick GET /followups lists the decision row through the read-only store", [r["kind"] for r in page] == ["decision"]
          and page[0]["ref"].startswith("decision:"), page)

    # the bound on the signal scan, and the same answer as before inside it
    seen = []
    real_query = k.store.query

    def spy(kind, **kw):
        if kind == "signal":
            seen.append(kw.get("limit"))
        return real_query(kind, **kw)
    k.store.query = spy
    (k.home / "muse" / "memory/people").mkdir(parents=True)
    (k.home / "muse" / "memory/people/ana.md").write_text("# Ana\n\nCadence: every 2 weeks\n", encoding="utf-8")
    os.utime(k.home / "muse" / "memory/people/ana.md", (T0 - 90 * D, T0 - 90 * D))
    found = touch.overdue(k, T0)
    check("v098 touch.overdue: one call reads at most SIGNALS signals (a LIMIT in SQL) and still finds the overdue page",
          seen == [touch.SIGNALS] and [r["page"]["name"] for r in found] == ["Ana"], [seen, found and found[0]["page"]["name"]])

    # open loops: in the brief's numbered Follow-ups, never in a check-in
    k2 = Kernel(make_home(base / "loops", PREFS), adapter=host, clock=lambda: clock[0])
    seed_all(k2, T0)
    brief.due(k2, T0)
    text = next(e for e in k2.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC)
    refs = text["payload"]["followups"]
    check("v098 brief: the numbered Follow-ups line includes the open loop and its ref is stored with the notice",
          "Ask Sam" in text["payload"]["text"] and any(r.startswith("open_loop:") for r in refs), [text["payload"]["text"], refs])
    check("v098 check-ins: no open loop in the context lists or the code that builds them",
          not any("loop" in name for name in checkins.CONTEXT_LISTS) and "open_loop" not in inspect.getsource(checkins), checkins.CONTEXT_LISTS)
    return k
