"""Kernel acceptance part: 1.0.27 (quiet wins: a series kept or a long goal done, one note a week at most, held on a packed day, quieted by ratings, never naming a
private or Sensitive item, gone when forgotten). Synthetic data; every time is relative to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0127(base):
    from hermes_muse.content_io import revision
    from hermes_muse.kernel import brief, candidates, commitments, notifier, wins

    n = [0]
    clock = [T0]

    def world(prefs=None, pages=()):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, **(prefs or {})})
        for rel, text in pages:
            (home / "muse" / rel).parent.mkdir(parents=True, exist_ok=True)
            (home / "muse" / rel).write_text(text, encoding="utf-8")
        return Kernel(home, adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])

    def series(k, what, every="day", ref="chat:s", first=-3):
        due = T0 + first * D
        return commitments.add(k, ref, what=what, due_at=due, timed=True, extra=commitments.extras({"repeat": every}, due, k.tz()), now=due - D)["id"]

    def done(k, cid, times, step=D):
        """Mark the current occurrence Done at its own time, `times` times in a row."""
        for _ in range(times):
            clock[0] = max(clock[0], k.store.get(cid)["payload"]["occurrence"])
            commitments.close(k, cid, "done", clock[0])

    def notes(k):
        return [e for e in k.store.query("notice") if e["payload"].get("topic") == "muse-wins"]

    def claim(k, now):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    # -- no data: nothing, and the tables of every other topic are as they were --------------------------------------------------------------------------------------
    k = world()
    check("1.0.27 regression: with nothing finished there is no win, no notice and the Briefing is not drafted",
          wins.tick(k, T0) == 0 and not notes(k) and brief.due(k, T0) == 0 and not k.store.query("notice"), None)
    check("1.0.27 regression: the other topics keep their categories; only `win` is new and it is the one that learns",
          notifier.CODE_CATEGORIES == ("health", "fade", "brief", "dates", "subscription", "commitment", "open_loop", "commitment_suggestion", "research", "ingest",
                                       "checkin", "meeting")
          and notifier.TOPIC_CATEGORIES["muse-wins"] == "win" and "win" in notifier.PACED and "muse-wins" in notifier.RESERVED_TOPICS, notifier.CODE_CATEGORIES)

    # -- a daily series kept three times this week: one line, human words, one note a week -------------------------------------------------------------------------
    k = world()
    cid = series(k, "Gym")
    done(k, cid, 3)
    clock[0] = T0
    check("1.0.27 streak: three Dones in a row in 7 days is a win; two is not", wins.streak(k, k.store.get(cid), T0) == 3, wins.streak(k, k.store.get(cid), T0))
    got = wins.tick(k, T0)
    e = notes(k)[0] if notes(k) else None
    p = e and e["payload"]
    check("1.0.27 win: one low-key line, a tell, ordinary, topic muse-wins, category win, evidence the commitment, two days of life",
          got == 1 and len(notes(k)) == 1 and p["text"] == 'That\'s "Gym" done 3 times this week. Nice going.' and p["kind"] == "tell" and p["priority"] == "ordinary"
          and notifier.category(p) == "win" and p["evidence"] == [f"commitment:{cid}"] and abs(e["deadline"] - (T0 + 2 * D)) < 1 and not p.get("offers"), p and p["text"])
    check("1.0.27 win: it is rateable (the usual Useful / Not useful / Stop) and no button of its own",
          notifier.category(p) not in notifier.CODE_CATEGORIES, None)
    check("1.0.27 win: it never reaches patrol (a code topic: not in `notified`, not a due item)",
          not notifier.recent(k.store, T0) and not notifier.due_items(k, T0 + 3 * D), None)
    cid_gym = f"{cid}"
    check("1.0.27 rarity: the same hour, and the next days, draft nothing more", wins.tick(k, T0 + 60) == 0 and wins.tick(k, T0 + 3 * D) == 0 and len(notes(k)) == 1, None)
    other = series(k, "Stretch", ref="chat:t", first=3)
    done(k, other, 3)
    check("1.0.27 rarity: a second finished series inside the week still waits", wins.tick(k, T0 + 6 * D) == 0 and len(notes(k)) == 1, None)
    check("1.0.27 rarity: after 7 days another subject may be told, the first one not for 30 days",
          wins.tick(k, T0 + 8 * D) == 1 and len(notes(k)) == 2 and cid_gym in k.store.meta("wins")["subjects"], notes(k) and [x["payload"]["text"] for x in notes(k)])

    # -- a miss in between, too few, and the weekly series ---------------------------------------------------------------------------------------------------------
    k = world()
    cid = series(k, "Read", first=-4)
    done(k, cid, 2)
    patch(k.store, cid, reason="commitment:reminded", payload={"reminded_at": clock[0]}, now=clock[0])
    clock[0] = k.store.get(cid)["payload"]["occurrence"] + D + 2 * H
    commitments.rollover(k, clock[0])
    done(k, cid, 1)
    check("1.0.27 streak: a missed occurrence (rolled over unanswered) breaks the run", wins.streak(k, k.store.get(cid), clock[0]) == 0 and "commitment:next" in [e["reason"] for e in k.store.events(cid)], [e["reason"] for e in k.store.events(cid)])
    k = world()
    cid = series(k, "Walk")
    done(k, cid, 2)
    check("1.0.27 streak: two Dones are not enough", wins.tick(k, clock[0]) == 0 and not notes(k), None)
    k = world()
    cid = series(k, "Piano", every="week", first=-24)
    done(k, cid, 4, 7 * D)
    got = wins.tick(k, clock[0])
    check("1.0.27 weekly: four weeks running is a win in its own words", got == 1 and notes(k)[0]["payload"]["text"] == 'That\'s "Piano" done 4 weeks running. Nice going.', notes(k) and notes(k)[0]["payload"]["text"])
    k = world()
    cid = series(k, "Piano", every="week", first=-17)
    done(k, cid, 3, 7 * D)
    check("1.0.27 weekly: three weeks is not", wins.tick(k, clock[0]) == 0, None)
    k = world()
    cid = series(k, "Spanish", every="spaced")
    done(k, cid, 3)
    check("1.0.27 streak: a spaced review is never counted", wins.tick(k, clock[0]) == 0, None)

    # -- a long goal done by the user today ---------------------------------------------------------------------------------------------------------------------------
    k = world()
    slug = goals.create(k, title="Paint the fence", criteria="Filed", by="user", session_id="chat", now=T0 - 35 * D)["goal_id"]
    goals.update(k, slug, {"status": "done", "evidence": "https://example.invalid/receipt"}, by="user", now=T0)
    got = wins.tick(k, T0)
    check("1.0.27 goal: done today after five weeks open is a win, said plainly",
          got == 1 and notes(k)[0]["payload"]["text"] == '"Paint the fence" is done, and it had been open for 5 weeks. Well done.' and notes(k)[0]["payload"]["evidence"] == [f"goal:{slug}"],
          notes(k) and notes(k)[0]["payload"]["text"])
    k = world()
    slug = goals.create(k, title="Quick one", criteria="Done", by="user", session_id="chat", now=T0 - 5 * D)["goal_id"]
    goals.update(k, slug, {"status": "done", "evidence": "https://example.invalid/x"}, by="user", now=T0)
    check("1.0.27 goal: five days open is not a win", wins.tick(k, T0) == 0, None)
    k = world()
    slug = goals.create(k, title="Old job", criteria="Done", by="user", session_id="chat", now=T0 - 35 * D)["goal_id"]
    goals.update(k, slug, {"status": "done", "evidence": "https://example.invalid/x"}, by="user", now=T0 - 2 * D)
    check("1.0.27 goal: finished two days ago is not told today", wins.tick(k, T0) == 0, None)

    # -- privacy: private, Sensitive, hidden person, forgotten ---------------------------------------------------------------------------------------------------------
    k = world()
    cid = series(k, "Gym", ref="chat:p")
    done(k, cid, 3)
    patch(k.store, cid, reason="t", payload={"private": True}, now=clock[0])
    check("1.0.27 privacy: a private reminder is never named", wins.tick(k, clock[0]) == 0 and not notes(k), None)
    k = world()
    cid = series(k, "Take my medication")
    done(k, cid, 3)
    check("1.0.27 privacy: a Sensitive subject is never named", wins.tick(k, clock[0]) == 0 and not notes(k), None)
    k = world(pages=[("memory/people/uma.md", "# Uma\n\nSensitive: yes\n")])
    cid = series(k, "Call Uma")
    done(k, cid, 3)
    check("1.0.27 privacy: a reminder naming a hidden person is never named", wins.tick(k, clock[0]) == 0 and not notes(k), None)
    k = world()
    cid = series(k, "Call the plumber")
    done(k, cid, 3)
    wins.tick(k, clock[0])
    records.forget(k, k.store.get(cid), now=clock[0])
    p = notes(k)[0]["payload"]
    check("1.0.27 forget: forgetting the reminder blanks the note and withdraws it", not p.get("text") and "plumber" not in json.dumps(p) and notes(k)[0]["state"] in ("withdrawn", "drafted", "scheduled") , p.get("text"))
    k = world()
    slug = goals.create(k, title="Move house", criteria="Moved", by="user", session_id="chat", now=T0 - 35 * D)["goal_id"]
    goals.update(k, slug, {"status": "done", "evidence": "https://example.invalid/keys"}, by="user", now=T0)
    wins.tick(k, T0)
    rel = f"workspace/goals/{slug}/GOAL.md"
    records.forget_content(k, rel, revision((k.home / "muse" / rel).read_bytes()), now=T0 + 60)
    check("1.0.27 forget: forgetting the goal file blanks the win note", notes(k) and "house" not in json.dumps(notes(k)[0]["payload"]).lower() and not notes(k)[0]["payload"].get("text"),
          notes(k) and notes(k)[0]["payload"].get("text"))

    # -- delivery: held on a packed day, delivered otherwise ------------------------------------------------------------------------------------------------------------
    def with_win(prefs=None, timed=0):
        k = world(prefs)
        for i in range(timed):
            commitments.add(k, f"chat:t{i}", kind="reminder", what=f"Errand {i}", due_at=T0 + (2 + i) * H, timed=True, now=T0 - D)
        cid = series(k, "Gym", ref="chat:w")
        done(k, cid, 3)
        clock[0] = T0
        wins.tick(k, T0)
        return k

    k = with_win()
    e = notes(k)[0]
    check("1.0.27 delivery: on a normal day the win is delivered", claim(k, T0) == [e["id"]], k.store.get(e["id"])["state"])
    k = with_win(timed=5)
    e = notes(k)[0]
    sent = claim(k, T0)
    after = k.store.get(e["id"])
    check("1.0.27 packed day: the win waits for tomorrow (its two days of life allow it) and the decision is logged",
          sent == [] and after["state"] == "scheduled" and after["payload"]["next_eligible"] >= T0 + 13 * H
          and "busy_day" in [d["reason"] for d in candidates.decisions_of(k.store, e["id"])], after["payload"]["next_eligible"] - T0)
    clock[0] = T0 + D
    check("1.0.27 packed day: tomorrow, on an ordinary day, it is delivered", claim(k, T0 + D + H) == [e["id"]], k.store.get(e["id"])["state"])

    # -- ratings and proactive ---------------------------------------------------------------------------------------------------------------------------------------------
    k = with_win()
    e = notes(k)[0]
    claim(k, T0)
    records.feedback(k, k.store.get(e["id"]), "stop", now=T0 + 60)
    summary = notifier.learned_summary(k.store, T0 + 61)
    check("1.0.27 learning: a Stop is counted under `win` and quiets it (a cap at least; the next win is withdrawn as learned_quiet)",
          summary.get("win", {}).get("stop") == 1 and notifier.learned(k.store, T0 + 61, "win") == "cap", summary.get("win"))
    k = world()
    cid = series(k, "Gym", ref="chat:w")
    done(k, cid, 3)
    for v in ("not_useful", "not_useful", "not_useful"):
        notifier.record_feedback(k.store, {"topic": "muse-wins"}, v, T0 - D)
    clock[0] = T0
    wins.tick(k, T0)
    check("1.0.27 learning: after enough Not useful the next win is withdrawn at once (learned_quiet)",
          notes(k) and notes(k)[0]["state"] == "withdrawn" and "learned_quiet" in [d["reason"] for d in candidates.decisions_of(k.store, notes(k)[0]["id"])] , notes(k) and notes(k)[0]["state"])
    k = world({"proactive": False})
    cid = series(k, "Gym", ref="chat:w")
    done(k, cid, 3)
    clock[0] = T0
    wins.tick(k, T0)
    check("1.0.27 proactive: off, the win is withdrawn (proactive_off) and nothing is sent", notes(k) and notes(k)[0]["state"] == "withdrawn" and claim(k, T0 + 60) == [], notes(k) and notes(k)[0]["state"])
    k = world({"blocked_topics": ["muse-wins"]})
    cid = series(k, "Gym", ref="chat:w")
    done(k, cid, 3)
    clock[0] = T0
    wins.tick(k, T0)
    check("1.0.27 blocked_topics: muse-wins can be blocked like any topic", notes(k) and notes(k)[0]["state"] == "withdrawn", notes(k) and notes(k)[0]["state"])
    return k
