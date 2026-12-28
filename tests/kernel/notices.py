"""Kernel acceptance parts: notices (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_notice_generations(base):
    k = Kernel(make_home(base), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    store = k.store
    for state in ("withdrawn", "expired", "failed"):
        key = f"src:recovery-{state}"
        old = store.create("notice", key, {"text": "sent", "generation": 0}, state="sent", now=T0, id=f"notice:a-{state}")
        first = notifier.supersede(k, old["id"], text="first", evidence=["o1"], now=T0)
        second = notifier.supersede(k, first["id"], text="second", evidence=["o2"], now=T0)
        if state == "failed":
            patch(store, second["id"], "sending", now=T0, reason="test")
        patch(store, second["id"], state, now=T0, reason="test")
        notifier.alias(k, first["id"], f"src:alias-{state}", T0)
        fallback = notifier.known(store, f"src:alias-{state}", T0)
        recovered = notifier.supersede(k, fallback["id"], text="recovered", evidence=["o3"], now=T0)
        check(f"GEN recovery after {state} keeps aliases and uses a new delivery key",
              fallback["id"] == old["id"] and recovered["payload"]["generation"] == 3
              and len({notifier.delivery_key(key, n) for n in (0, 1, 2, 3)}) == 4)
        notifier.alias(k, old["id"], f"src:late-{state}", T0)
        current = notifier.known(store, f"src:late-{state}", T0)
        refs = [e["ref"] for e in notifier.recent(store, T0)]
        check(f"GEN tied timestamps select current {state} chain and preserve late aliases",
              current["id"] == recovered["id"] and recovered["id"] in refs and old["id"] not in refs)
        decision = notifier.decide(k, {"kind": "observed", "upstream_id": f"late-{state}", "title": "update", "ref": "o4"},
                                   "supersede", text="next", now=T0)
        check(f"GEN implicit alias supersedes current {state} generation", store.get(decision["notice"])["payload"]["generation"] == 4)

    old = store.create("notice", "src:concurrent", {"text": "sent", "generation": 0}, state="sent", now=T0)
    barrier, outcomes = threading.Barrier(2), []
    def update():
        other = Kernel(k.home, adapter=k.adapter, clock=lambda: T0)
        try:
            barrier.wait(5)
            outcomes.append(notifier.supersede(other, old["id"], text="update", evidence=["o"], now=T0)["id"])
        except ValueError:
            outcomes.append("rejected")
    threads = [threading.Thread(target=update) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    check("GEN concurrent supersedes create one successor", len(outcomes) == 2 and outcomes.count("rejected") == 1
          and len(store.query("notice", natural_key=old["natural_key"])) == 2, outcomes)
    child = next(e for e in store.query("notice", natural_key=old["natural_key"]) if e["id"] != old["id"])
    for state in ("sending", "unknown", "closed_unknown"):
        patch(store, child["id"], state, now=T0, reason="test")
        try:
            notifier.supersede(k, old["id"], text="unsafe", evidence=["o"], now=T0)
            blocked = False
        except ValueError:
            blocked = True
        check(f"GEN {state} successor blocks duplicate delivery", blocked)
    return k


def part_notifier(base):
    (base / "notice_generations").mkdir()
    part_notice_generations(base / "notice_generations")
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base, {"blocked_topics": ["crypto"]}), adapter=host, clock=lambda: clock[0])
    alert = {"upstream_id": "gmail:message:synthetic-alert-1", "title": "Vendor alert: environment variable disclosure"}
    outcomes = []
    for day, hour in ((0, 0), (2, 1), (2, 3), (2, 5)):  # the audited pattern: once, then three times two days later
        clock[0] = T0 + day * D + hour * H
        _, observed, out = patrol(k, [alert])
        outcomes.append((observed["items"][0]["notified"], out[0]["result"]))
        k.tick()
        deliver_all(k, host)
    renewal = {"upstream_id": "synthetic-renewal-1", "title": "Domain renewal"}
    for i in range(7):
        clock[0] = T0 + 3 * D + i * 600
        patrol(k, [{**renewal, "title": renewal["title"] + ("" if i % 2 else " (reminder)")}], priority="time_sensitive")
        k.tick()
        deliver_all(k, host)
    by_key = {}
    for e in k.store.query("notice"):
        by_key.setdefault(e["natural_key"], []).append(e["state"])
    rail, plat = by_key.get("src:synthetic-alert-1", []), by_key.get("src:synthetic-renewal-1", [])
    check("A5 dedupe replay: vendor alert x4 and domain renewal x7 -> one notice, one delivery each",
          rail == ["sent"] and plat == ["sent"] and len(host.delivered) == 2,
          {"alert": rail, "renewal": plat, "delivered": len(host.delivered), "alert_rounds": outcomes})

    clock[0] += H
    _, _, out = patrol(k, [alert], verdict="supersede", text="Vendor alert: rotation completed, new details")
    run_deliver(k, host)
    rail = [e for e in k.store.query("notice") if e["natural_key"] == "src:synthetic-alert-1"]
    check("N1 supersede: explicit, new evidence, new generation and delivery key",
          out[0]["result"] == "superseded" and len(rail) == 2 and len(host.delivered) == 3
          and len({e["payload"]["delivery_key"] for e in rail}) == 2, [(e["state"], e["payload"].get("generation")) for e in rail])

    clock[0] = datetime(2026, 11, 5, 9, 30, tzinfo=UTC).timestamp()
    weak = {"title": "Weekly digest ready"}
    patrol(k, [weak], priority="ordinary", source="web:news")
    k.tick()
    deliver_all(k, host)
    clock[0] += 600
    patrol(k, [weak], priority="ordinary", source="web:news")
    k.tick()
    weak_rows = [e for e in k.store.query("notice") if e["natural_key"].startswith("weak:")]
    check("N2 weak key: dedupes unsent candidates only, never blocks on sent history; budget 1/day defers the second",
          sorted(e["state"] for e in weak_rows) == ["scheduled", "sent"]
          and datetime.fromtimestamp(next(e for e in weak_rows if e["state"] == "scheduled")["payload"]["next_eligible"], UTC)
          == datetime(2026, 11, 6, 9, 0, tzinfo=UTC), [(e["state"], e["payload"].get("next_eligible")) for e in weak_rows])

    clock[0] = datetime(2026, 11, 5, 23, 0, tzinfo=UTC).timestamp()
    patrol(k, [{"upstream_id": "cal:evt-1", "title": "Meeting moved"}], priority="time_sensitive", source="calendar:home")
    host.woken.clear()
    patrol(k, [{"upstream_id": "mail:<outage@example.org>", "title": "Outage"}], priority="urgent")
    woken = list(host.woken)
    run_deliver(k, host)
    quiet = {e["natural_key"]: e for e in k.store.query("notice")}
    held, urgent = quiet["src:cal:evt-1"], quiet["src:outage@example.org"]
    check("N3 quiet hours: time_sensitive waits for 09:00, urgent wakes muse-deliver and goes at once",
          held["state"] == "scheduled" and datetime.fromtimestamp(held["payload"]["next_eligible"], UTC).hour == 9
          and urgent["state"] == "sending" and woken == ["job-deliver"], {"held": held["state"], "urgent": urgent["state"], "woken": woken})

    awake_at = datetime(2026, 11, 6, 12, 0, 0, 123456, tzinfo=UTC).timestamp() + 4e-7  # not a whole microsecond
    check("N3 gate: inside waking hours an ordinary notice is eligible at exactly the time asked, not a rounded copy",
          notifier.gate("ordinary", notifier.preferences(k.home), awake_at, UTC) == awake_at,
          {})

    for n in (2, 3):  # urgent_per_day (default 2): the third urgent of the night is gated as time_sensitive
        patrol(k, [{"upstream_id": f"mail:<urgent{n}@example.org>", "title": f"Urgent {n}"}], priority="urgent")
        run_deliver(k, host)
    crypto = patrol(k, [{"upstream_id": "mail:<coin@example.org>", "title": "Token sale"}], priority="urgent", topic="crypto")
    k.tick()
    fade = patrol(k, [{"upstream_id": "mail:<f@example.org>", "title": "x"}], priority="urgent", topic="goal-fade")
    reserved = patrol(k, [{"upstream_id": "mail:<c@example.org>", "title": "y"}], priority="ordinary", topic=notifier.CHECKIN_TOPIC)
    import inspect
    from hermes_muse.kernel import detectors, lookback, packets as packets_module
    check("K13-T26 the checkin topic is reserved with the code topics: patrol refuses it, and one constant guards patrol, look-back, detectors and Feed",
          "reserved" in reserved[2][0].get("error", "") and set(notifier.RESERVED_TOPICS) == {*notifier.CODE_TOPICS, notifier.CHECKIN_TOPIC, notifier.MEETING_TOPIC}
          and all("RESERVED_TOPICS" in inspect.getsource(m) for m in (lookback, detectors, packets_module))
          and not any(n["payload"].get("topic") == notifier.CHECKIN_TOPIC for n in k.store.query("notice")), reserved)
    quiet = {e["natural_key"]: e for e in k.store.query("notice")}
    second, third = quiet["src:urgent2@example.org"], quiet["src:urgent3@example.org"]
    check("N3b urgent_per_day caps quiet-hour urgent sends (the rest wait as time_sensitive); a patrol topic in "
          "blocked_topics is withdrawn; the dormancy topic is reserved",
          notifier.spent_today(k.store, "urgent", clock[0], UTC) == 2  # the superseded vendor alert and Outage today
          and all(n["state"] == "scheduled" and n["payload"]["priority"] == "time_sensitive"
                  and n["payload"]["requested_priority"] == "urgent"
                  and datetime.fromtimestamp(n["payload"]["next_eligible"], UTC).hour == 9 for n in (second, third))
          and quiet["src:coin@example.org"]["state"] == "withdrawn" and "reserved" in fade[2][0].get("error", ""),
          {"urgent_spent": notifier.spent_today(k.store, "urgent", clock[0], UTC),
           "held": [[n["state"], n["payload"]["priority"]] for n in (second, third)],
           "crypto": quiet["src:coin@example.org"]["state"], "fade": fade[2][0]})

    # One run, one message: every notice due now in it (up to PER_MESSAGE), each tied to the run's execution;
    # an unreadable receipt waits, a failed one is recorded and nothing is ever claimed or sent again.
    clock[0] = datetime(2026, 11, 6, 10, 0, tzinfo=UTC).timestamp()
    held = run_deliver(k, host)  # the three notices held overnight (the stale digest waits for patrol)
    clock[0] += D  # a fresh urgent allowance
    patrol(k, [{"upstream_id": "https://status.example.org/incidents/42?utm_source=x", "title": "Incident 42"},
               {"upstream_id": "https://status.example.org/incidents/43", "title": "Incident 43"}], text="Incident")
    text = run_deliver(k, host)
    execution = list(host.delivered)[-1]
    pending = [e for e in k.store.query("notice", state="sending") if e["payload"].get("execution_id") == execution]
    host.receipts[execution] = {"status": "unknown", "reason": "host_error"}
    k.tick()
    kept = [k.store.get(e["id"])["state"] for e in pending]
    host.receipts[execution] = {"status": "failed", "reason": "host_config", "detail": "invalid_params field=cwd"}
    again = run_deliver(k, host)
    failed = [k.store.get(e["id"]) for e in pending]
    check("N4 deliver run: due notices in one message with a separator, tied to the run's execution; host_error keeps them "
          "sending, failed(host_config) recorded, never claimed again",
          held.count(notifier.SEPARATOR) == 2 and len(pending) == 2 and text.count(notifier.SEPARATOR) == 1 and text.count("Incident") == 2 and kept == ["sending"] * 2
          and all(e["state"] == "failed" and e["payload"]["receipt"]["reason"] == "host_config" for e in failed) and again == "",
          {"states": [e["state"] for e in failed], "receipt": failed[0]["payload"].get("receipt"), "again": again,
           "held": held.count(notifier.SEPARATOR), "kept": kept})

    # 0.4.1 one-shot deliveries: a sending notice is read from its old job by key and never resent; finished one-shots
    # are removed only once no notice waits for them (a Health backup one-shot has none).
    old = k.store.create("notice", "src:legacy-1", {"text": "Legacy", "priority": "ordinary", "generation": 0,
                                                   "delivery_key": notifier.delivery_key("src:legacy-1"), "job_id": "job-old"},
                         state="sending", now=clock[0])
    old_key = old["payload"]["delivery_key"]
    host.legacy = {old_key: {"id": "job-old", "state": "completed"}, "health-ab-1": {"id": "job-health", "state": "completed"}}
    before = len(host.delivered)
    swept = notifier.sweep(k)
    host.legacy_receipts[old_key] = {"status": "sent", "job_id": "job-old", "outcome": "delivered"}
    run_deliver(k, host)
    swept += notifier.sweep(k)
    check("N4b legacy: one-shot receipt read by delivery key, nothing resent; settled one-shots removed, a waiting one kept until then",
          k.store.get(old["id"])["state"] == "sent" and len(host.delivered) == before and host.removed == ["job-health", "job-old"]
          and swept == 2 and notifier.sweep(k) == 0, {"state": k.store.get(old["id"])["state"], "removed": host.removed})

    # Stale scheduled notice goes back to patrol; only send/skip/withdraw apply to it.
    clock[0] += 2 * D
    packet = seen(k.build_packet("patrol"))
    due = [i for i in packet["items"] if i["kind"] == "notice"]
    out = k.submit(packet["id"], [{"candidate_ref": due[0]["ref"], "verdict": "withdraw"}]) if due else []
    check("N5 patrol packet: stale notices re-verified (<=5), sources due listed, withdraw by verdict",
          due and due[0]["why"] == "stale" and out[0]["result"] == "withdrawn" and len(due) <= 5
          and any(s["source_id"] == "mail:work" for s in packet["context"]["sources_due"]),
          {"due": [(i["ref"], i["why"]) for i in due], "sources_due": [s["source_id"] for s in packet["context"]["sources_due"]]})

    keys = [e["payload"]["delivery_key"] for e in k.store.query("notice") if e["payload"].get("delivery_key")]
    check("N6 delivery keys: digest of the notice key, all match [a-z0-9][a-z0-9_-]{0,63}",
          keys and all(KEY.fullmatch(x) for x in keys), {"count": len(keys), "sample": keys[:2]})

    # Concurrency: two kernels (processes) claim the same notice and build the same packet.
    clock[0] += H
    patrol(k, [{"upstream_id": "gmail:message:race", "title": "Race"}])
    other = Kernel(k.home, adapter=host, clock=lambda: clock[0])
    claimed, ids = [], []
    threads = [threading.Thread(target=lambda kk=kk, n=n: (claimed.extend(notifier.claim(kk, host.cron.job("deliver"), f"race-{n}", clock[0])),
                                                           ids.append(kk.build_packet("patrol", clock[0] + 1800)["id"])))
               for n, kk in enumerate((k, other))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    check("N7 concurrency: one claim, one issued packet per job and period",
          len(claimed) == 1 and len(set(ids)) == 1, {"claimed": len(claimed), "packets": ids})

    # One event through several sources: the mail is notified; the PR comment about it names that event (`about`)
    # instead of becoming a second notice, and code keeps its ID as the event's alias from then on.
    clock[0] = datetime(2026, 11, 20, 10, 0, tzinfo=UTC).timestamp()
    patrol(k, [{"upstream_id": "mail:<reply-1@example.invalid>", "title": "Re: synthetic PR reply"}], text="Your PR got a reply")
    deliver_all(k, host)
    event = next(e for e in k.store.query("notice") if e["natural_key"] == "src:reply-1@example.invalid")
    sent = len(host.delivered)
    comment = {"upstream_id": "https://example.invalid/pr/1/c9", "title": "Comment on synthetic PR"}
    packet = seen(k.build_packet("patrol"))
    ref = k.observe(packet["id"], "github:example", [comment])["items"][0]["ref"]
    answers = [k.submit(packet["id"], [{"candidate_ref": ref, "verdict": v, "text": "x", **a}])[0] for v, a in (
        ("send", {"about": event["id"]}), ("skip", {"about": "notice:not-in-this-packet"}), ("skip", {"about": event["id"]}))]
    try:
        k.read(packet["id"], event["id"])
        unread = ""
    except KeyError as exc:
        unread = str(exc)
    _, again, resend = patrol(k, [comment], text="Your PR got a comment")
    _, _, update = patrol(k, [{"upstream_id": "https://example.invalid/pr/1/merged", "title": "Synthetic PR merged"}],
                          verdict="supersede", text="Your PR was merged", about=event["id"])
    deliver_all(k, host)
    cooling = len(host.delivered) == sent  # the same event was told minutes ago: the update waits for its cooldown
    clock[0] += notifier.COOLDOWN + 1
    deliver_all(k, host)
    rail = [e for e in k.store.query("notice") if e["natural_key"] == event["natural_key"]]
    check("C one event, several sources: context.notified lists it (read points to `about`); `about` + send and a foreign "
          "ref are refused; skip about aliases the item, which then never notifies again; supersede about updates the same event once",
          event["id"] in [n["ref"] for n in packet["context"]["notified"]] and "`about`" in unread
          and "error" in answers[0] and "error" in answers[1]
          and answers[2]["result"] == "skipped" and again["items"][0]["notified"]["ref"] == event["id"]
          and resend[0]["result"] == "existing" and update[0]["result"] == "superseded" and len(rail) == 2
          and cooling and len(host.delivered) == sent + 1, {"answers": answers, "again": again["items"], "resend": resend, "update": update})

    # Source registry.
    for _ in range(4):
        four = sources.record(k.store, "calendar:apple", limitation_code="no_attendees", now=clock[0])
    five = sources.record(k.store, "calendar:apple", limitation_code="no_attendees", now=clock[0])
    for _ in range(3):
        failing = sources.record(k.store, "mail:old", error="auth expired", now=clock[0])
    check("S1 sources: same limitation 5x -> limited (no gap); 3 errors -> failing + health; intervals per kind",
          four["state"] == "ok" and four["payload"]["gap"] and five["state"] == "limited" and not five["payload"]["gap"]
          and failing["state"] == "failing" and failing["payload"]["health"]
          and sources.interval("mail:work") == 1800 and sources.interval("calendar:x", {"calendar": 30}) == 1800,
          {"four": four["state"], "five": five["state"], "failing": failing["payload"].get("fail_streak")})
    # a 0.3.x per-resource check as the migration keeps it: history only, never due, never a failing source
    k.store.create("source", "source-0a1b2c3d", {"health": True, "error": "gone"}, state="failing", now=clock[0])
    refused = []
    for bad_id in ("source:source-0a1b2c3d", "source-0a1b2c3d", "all"):
        try:
            sources.check_id(bad_id)
        except ValueError:
            refused.append(bad_id)
    due_ids = [s["source_id"] for s in sources.due(k.store, clock[0] + 7 * D)]
    counted = invariants.sources(k.store, clock[0])["evidence"]
    check("S2 sources: only <kind>:<account> ids are sources; a migrated 0.3.x check id is never due or counted failing",
          len(refused) == 3 and "mail:old" in due_ids and "source-0a1b2c3d" not in due_ids
          and not any("0a1b2c3d" in e for e in counted), {"refused": refused, "due": due_ids, "counted": counted})
    return k


def part_retry(base):
    """F2: a delivery whose host run failed (`run_failed`) is retried at most twice with backoff; other failures are final."""
    prefs = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50}

    def fresh(name):
        c = [T0]
        h = FakeHost(lambda: c[0])
        return Kernel(make_home(base / name, prefs), adapter=h, clock=lambda: c[0]), h, c

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base / "main", prefs), adapter=host, clock=lambda: clock[0])
    notice = notifier.draft(k, text="Retry me", priority="ordinary", title="Retry", upstream_id="synthetic-retry-1", now=clock[0])
    text = run_deliver(k, host)
    execution = list(host.delivered)[-1]
    sending = k.store.get(notice["id"])
    key = sending["payload"]["delivery_key"]
    host.receipts[execution] = {"status": "failed", "reason": "run_failed", "detail": "exit 1"}
    k.tick()
    first = k.store.get(notice["id"])
    events = [(e["from_state"], e["to_state"], e["reason"]) for e in k.store.events(notice["id"])]
    check("F2 retry 1: a run_failed delivery is rescheduled once with backoff, deadline and the same delivery_key",
          bool(text) and sending["state"] == "sending" and first["state"] == "scheduled"
          and first["payload"]["retries"] == 1
          and first["payload"]["next_eligible"] == T0 + 600
          and first["deadline"] == T0 + notifier.RETRY_TTL
          and first["payload"]["delivery_key"] == key
          and first["payload"]["receipt"]["reason"] == "run_failed"
          and ("sending", "failed", "receipt:failed:run_failed") in events
          and ("failed", "scheduled", "retry:1") in events,
          {"state": first["state"], "retries": first["payload"].get("retries"), "events": events,
           "next_eligible": first["payload"].get("next_eligible"), "deadline": first["deadline"]})

    clock[0] = T0 + 599
    silent = run_deliver(k, host)
    early = k.store.get(notice["id"])
    clock[0] = T0 + 600
    second_text = run_deliver(k, host)
    second_exec = list(host.delivered)[-1]
    claimed2 = k.store.get(notice["id"])
    check("F2 backoff: not claimed before next_eligible; a new run claims it with a new execution, same key",
          silent == "" and early["state"] == "scheduled" and bool(second_text)
          and claimed2["state"] == "sending" and second_exec != execution
          and claimed2["payload"]["execution_id"] == second_exec
          and claimed2["payload"]["delivery_key"] == key,
          {"silent": silent, "early": early["state"], "second_exec": second_exec, "state": claimed2["state"]})

    host.receipts[second_exec] = {"status": "failed", "reason": "run_failed", "detail": "exit 2"}
    k.tick()
    second = k.store.get(notice["id"])
    check("F2 retry 2: a second run_failed delivery is rescheduled once more (+1800s, deadline +D, same key)",
          second["state"] == "scheduled" and second["payload"]["retries"] == 2
          and second["payload"]["next_eligible"] == T0 + 600 + 1800
          and second["deadline"] == T0 + 600 + notifier.RETRY_TTL
          and second["payload"]["delivery_key"] == key
          and k.store.events(notice["id"])[-1]["reason"] == "retry:2",
          {"state": second["state"], "retries": second["payload"].get("retries"),
           "next_eligible": second["payload"].get("next_eligible"), "deadline": second["deadline"]})

    clock[0] = T0 + 600 + 1800
    third_text = run_deliver(k, host)
    third_exec = list(host.delivered)[-1]
    host.receipts[third_exec] = {"status": "failed", "reason": "run_failed", "detail": "exit 3"}
    k.tick()
    exhausted = k.store.get(notice["id"])
    clock[0] += 600
    never = run_deliver(k, host)
    check("F2 exhausted: a third run_failed failure is terminal failed and never claimed again",
          bool(third_text) and third_exec not in (execution, second_exec) and exhausted["state"] == "failed"
          and exhausted["payload"].get("retries") == 2 and exhausted["deadline"] is None
          and exhausted["payload"]["receipt"]["reason"] == "run_failed"
          and never == "" and k.store.get(notice["id"])["state"] == "failed",
          {"state": exhausted["state"], "retries": exhausted["payload"].get("retries"),
           "deadline": exhausted["deadline"], "never": never})

    kk, hh, cc = fresh("guards")
    n1 = notifier.draft(kk, text="Host config", priority="ordinary", title="Host config", upstream_id="synthetic-guard-1", now=cc[0])
    run_deliver(kk, hh)
    e1 = list(hh.delivered)[-1]
    hh.receipts[e1] = {"status": "failed", "reason": "host_config", "detail": "invalid_params field=cwd"}
    kk.tick()
    n2 = notifier.draft(kk, text="Transport", priority="ordinary", title="Transport", upstream_id="synthetic-guard-2", now=cc[0])
    run_deliver(kk, hh)
    e2 = list(hh.delivered)[-1]
    hh.receipts[e2] = {"status": "failed", "reason": "transport"}
    kk.tick()
    n3 = notifier.draft(kk, text="Unknown", priority="ordinary", title="Unknown", upstream_id="synthetic-guard-3", now=cc[0])
    run_deliver(kk, hh)
    e3 = list(hh.delivered)[-1]
    hh.receipts[e3] = {"status": "unknown", "reason": "no_receipt"}
    kk.tick()
    n4 = notifier.draft(kk, text="Host error", priority="ordinary", title="Host error", upstream_id="synthetic-guard-4", now=cc[0])
    run_deliver(kk, hh)
    e4 = list(hh.delivered)[-1]
    hh.receipts[e4] = {"status": "unknown", "reason": "host_error"}
    kk.tick()
    got = {name: kk.store.get(n["id"]) for name, n in (("host_config", n1), ("transport", n2), ("unknown", n3), ("host_error", n4))}
    check("F2 guards: host_config/transport failures and unknown outcomes stay final; host_error leaves the notice sending",
          got["host_config"]["state"] == "failed" and not got["host_config"]["payload"].get("retries")
          and got["transport"]["state"] == "failed" and not got["transport"]["payload"].get("retries")
          and got["unknown"]["state"] == "unknown" and not got["unknown"]["payload"].get("retries")
          and got["host_error"]["state"] == "sending" and not got["host_error"]["payload"].get("retries"),
          {name: [value["state"], value["payload"].get("retries")] for name, value in got.items()})

    kk, hh, cc = fresh("legacy")
    n = notifier.draft(kk, text="Legacy", priority="ordinary", title="Legacy", upstream_id="synthetic-legacy-1", now=cc[0])
    legacy_key = notifier.delivery_key(n["natural_key"], n["payload"].get("generation", 0))
    patch(kk.store, n["id"], "sending", expect=("drafted", "scheduled"), reason="test:legacy",
          payload={"job_id": "job-old", "delivery_key": legacy_key, "dispatched_at": cc[0]}, now=cc[0])
    hh.legacy_receipts[legacy_key] = {"status": "failed", "reason": "run_failed", "job_id": "job-old"}
    kk.tick()
    legacy = kk.store.get(n["id"])
    check("F2 legacy guard: a 0.4.1 notice without execution_id is not retried on run_failed",
          legacy["state"] == "failed" and not legacy["payload"].get("retries")
          and legacy["payload"]["receipt"]["reason"] == "run_failed",
          {"state": legacy["state"], "retries": legacy["payload"].get("retries")})

    kk, hh, cc = fresh("expired")
    n = notifier.draft(kk, text="Expired", priority="ordinary", title="Expired", upstream_id="synthetic-expired-1", now=cc[0])
    run_deliver(kk, hh)
    ex = list(hh.delivered)[-1]
    claimed = kk.store.get(n["id"])
    hh.receipts[ex] = {"status": "failed", "reason": "run_failed"}
    kk.tick(claimed["deadline"] + 1)
    expired = kk.store.get(n["id"])
    check("F2 deadline guard: a run_failed receipt after the notice deadline passed is not retried",
          expired["state"] == "failed" and not expired["payload"].get("retries")
          and not any(e["reason"].startswith("retry:") for e in kk.store.events(n["id"])),
          {"state": expired["state"], "retries": expired["payload"].get("retries"),
           "events": [(e["from_state"], e["to_state"], e["reason"]) for e in kk.store.events(n["id"])]})

    kk, hh, cc = fresh("fade")
    write_goal(kk.home, "fade-retry", title="Fade retry")
    kk.tick()
    ask = next(e for e in kk.store.query("notice") if e["payload"].get("topic") == notifier.FADE_TOPIC)
    run_deliver(kk, hh)
    ex = list(hh.delivered)[-1]
    hh.receipts[ex] = {"status": "failed", "reason": "run_failed"}
    kk.tick()
    retried = kk.store.get(ask["id"])
    asks_after = [e for e in kk.store.query("notice") if e["payload"].get("topic") == notifier.FADE_TOPIC]
    check("F2 fade retry: a failed fade question is rescheduled, attempt does not advance while retries remain",
          retried["state"] == "scheduled" and retried["payload"]["retries"] == 1 and len(asks_after) == 1,
          {"state": retried["state"], "attempts": len(asks_after)})

    cc[0] = T0 + 600
    run_deliver(kk, hh)
    ex2 = list(hh.delivered)[-1]
    hh.receipts[ex2] = {"status": "failed", "reason": "run_failed"}
    kk.tick()
    retried2 = kk.store.get(ask["id"])
    cc[0] = T0 + 600 + 1800
    run_deliver(kk, hh)
    ex3 = list(hh.delivered)[-1]
    hh.receipts[ex3] = {"status": "failed", "reason": "run_failed"}
    kk.tick()
    exhausted = kk.store.get(ask["id"])
    attempt2 = kk.store.query("notice", natural_key="goal:fade-retry:fade:20261022:2")
    check("F2 fade exhaustion: after the second retry fails, the question is failed and attempt 2 is asked",
          retried2["state"] == "scheduled" and retried2["payload"].get("retries") == 2
          and exhausted["state"] == "failed" and exhausted["payload"].get("retries") == 2
          and len([e for e in kk.store.query("notice") if e["payload"].get("topic") == notifier.FADE_TOPIC]) == 2
          and attempt2 and attempt2[0]["state"] == "scheduled",
          {"exhausted": exhausted["state"], "attempt2": [e["state"] for e in attempt2]})
    return k


def part_why_not(base):
    """K13-T20: why / why not is read from the decision log: ids, enums and numbers, for the user only."""
    from hermes_muse import surface, views
    from hermes_muse.kernel import commitments, editions, recheck, records, why
    from hermes_muse.kernel.common import patch

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    prefs = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50,
             "blocked_topics": ["synthetic-muted"]}
    home = make_home(base / "main", prefs)
    check("K13-T20 decisions without a Store: empty, and none is created",
          views.Views(home).decisions()["items"] == [] and not (home / "muse" / "state-v2.db").exists())
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    muted = notifier.draft(k, text="Secretword one", title="Secretword", topic="synthetic-muted", evidence=["o1"],
                           notice_key="src:why-1", model_text=True, now=T0)
    notifier.draft(k, text="Secretword two", title="Two", topic="synthetic-muted", evidence=["o1"],
                   notice_key="src:why-2", model_text=True, now=T0 + 1)
    view = views.Views(home)
    rows = view.decisions(now=T0 + 2)["items"]
    allowed = {"id", "subject", "stage", "reason", "verdict", "category", "at", "score", "components", "line"}
    check("K13-T20 rows are newest first, bounded and carry no notice text",
          len(rows) == 2 and rows[1]["subject"] == muted["id"] and rows[1]["reason"] == "topic_blocked"
          and all(set(r) <= allowed for r in rows) and "Secretword" not in json.dumps(rows)
          and "synthetic-muted" not in json.dumps(rows), rows)
    first = view.decisions(limit=1, now=T0 + 2)
    second = view.decisions(limit=1, cursor=first["next_cursor"], now=T0 + 2)
    check("K13-T20 filters, days and cursor", first["total"] == 2 and second["items"] == rows[1:] and second["complete"]
          and len(view.decisions(stage="schedule", reason="topic_blocked", category="patrol", now=T0 + 2)["items"]) == 2
          and view.decisions(reason="budget", now=T0 + 2)["items"] == []
          and view.decisions(days=1, now=T0 + 3 * D)["items"] == []
          and len(view.decisions(days=7, now=T0 + 3 * D)["items"]) == 2, [first, second])
    clock[0] = T0 + 91 * D
    k.tick(clock[0])
    check("K13-T20 a decision is gone after its 90 days", view.decisions(days=90, now=T0 + 90 * D)["items"] == [])
    clock[0] = T0 + 2

    ui = surface.Surface(k)
    third = notifier.draft(k, text="Secretword three", title="Three", topic="synthetic-muted", evidence=["o1"],
                           notice_key="src:why-3", model_text=True, now=T0 + 2)

    def call(data, kind="user"):
        return ui.handle("muse_manage", {"action": "read", "data": data}, {"kind": kind})

    got = call({"kind": "decision", "query": "topic_blocked"}).get("result") or {}
    one = call({"kind": "decision", "id": got["items"][0]["id"]}) if got.get("items") else {}
    check("K13-T20 read(kind=decision) lists and reads for the user, without text",
          got.get("total") == 1 and got["items"][0]["subject"] == third["id"] and one.get("ok")
          and "Secretword" not in json.dumps([got, one]), [got, one])
    others = [call({"kind": "decision"}, kind)["ok"] for kind in ("cron", "child", "automation")]
    by_id = call({"kind": "trace", "id": got["items"][0]["id"]}, "cron")
    traced = {kind: call({"kind": "trace", "id": third["id"]}, kind) for kind in ("user", "cron")}
    check("K13-T20 explanations are the user's only: no decision list, and no decisions in a job's trace",
          others == [False] * 3 and by_id["ok"] is False and traced["user"]["result"]["decisions"]
          and traced["cron"]["ok"] and "decisions" not in traced["cron"]["result"], [others, by_id, traced["cron"]])

    c = commitments.add(k, "chat:why-1", what="Secretword errand", due_at=T0 + 3, now=T0)
    clock[0] = T0 + 4
    k.tick(clock[0])
    sent = next(e for e in k.store.query("notice") if f"commitment:{c['id']}" in e["payload"]["evidence"])
    for state in ("sending", "sent"):
        patch(k.store, sent["id"], state, reason="test:deliver", now=clock[0])
    sent = k.store.get(sent["id"])
    before = why.trace(k.store, clock[0], entity_id=sent["id"])
    records.forget(k, k.store.get(c["id"]), now=clock[0])
    after = why.trace(k.store, clock[0], entity_id=sent["id"])
    check("K13-T20 a trace never repeats the notice text of a forgotten item, and keeps its ids and reasons",
          "Secretword" in json.dumps(before) and "Secretword" not in json.dumps(after) and after["forgotten"] is True
          and after["shell"]["id"] == sent["id"] and "decisions" in after and after["shell"]["natural_key"] == ""
          and after["keys"] == [], after)

    # forgetting reaches the sent notices themselves, and every reader agrees
    stored = k.store.get(sent["id"])["payload"]
    listed = call({"kind": "notice", "query": "Secretword errand"})["result"]["items"]
    check("K13-T20 forgetting blanks the sent notice's title and text, keeping ids and state",
          stored["text"] == stored["title"] == "" and stored["forgotten"] and k.store.get(sent["id"])["state"] == sent["state"]
          and listed == [] and "Secretword errand" not in json.dumps([views.Views(home).notices(now=clock[0]),
                                                                     call({"kind": "notice", "id": sent["id"]})]), stored)

    def drawn(evidence, key, **extra):
        return notifier.draft(k, text=f"Drawnword {key}", title=f"Drawnword {key}", evidence=[evidence], notice_key=key,
                              now=clock[0], **extra)

    def blank(e):
        return "Drawnword" not in json.dumps(k.store.get(e["id"]))

    def forgot(kind, entity):
        return call_as("forget", {"kind": kind, "id": entity["id"]})

    def call_as(action, data):
        return ui.handle("muse_manage", {"action": action, "data": data}, {"kind": "user"})

    feed = k.store.create("feed", "feed-why", {"title": "Drawnword", "sources": [], "created": T0}, now=T0)
    from_feed = drawn(feed["id"], "src:why-feed")
    reply = forgot("feed", feed)
    interest = records.remember(k, "interest", title="Why interest", now=clock[0])
    interest = k.store.get(interest["id"])
    from_interest = drawn("o1", "src:why-interest", interest_id=interest["id"])
    forgot("interest", interest)
    check("K13-T20 forgetting a Feed article or an interest blanks what was drafted from it",
          blank(from_feed) and blank(from_interest) and reply["result"]["remains"], [reply, k.store.get(from_feed["id"])])

    ref = "chat:why-signal"
    c2 = commitments.add(k, ref, what="Drawnword promise", now=clock[0])
    from_signal = drawn(f"commitment:{c2['id']}", "src:why-signal")
    brief = drawn("o1", "brief:why", topic=notifier.BRIEF_TOPIC)
    k.store.create("signal", ref, {"excerpt": "Drawnword", "session_id": "chat", "created": T0}, now=clock[0],
                   deadline=clock[0] + D)
    brief_text = "Commitments due: Drawnword promise"
    patch(k.store, brief["id"], reason="test:text", payload={"text": brief_text}, now=clock[0])
    signal = k.store.query("signal", natural_key=ref)[0]
    forgot("signal", signal)
    check("K13-T20 forgetting a signal blanks notices of what came from it, and a brief that listed it",
          blank(from_signal) and blank(brief), [k.store.get(from_signal["id"]), k.store.get(brief["id"])])

    late = drawn("o1", "src:why-late", expires=clock[0] + 10 * D)
    patch(k.store, late["id"], "sending", reason="test:sending", now=clock[0],
          payload={"delivery_key": "d", "execution_id": "x", "job_id": "j", "forgotten": True})
    moved = notifier.apply(k, k.store.get(late["id"]), {"status": "failed", "reason": "run_failed"}, clock[0])
    check("K13-T20 a forgotten notice is never retried as an empty message", moved["state"] == "failed", moved)

    # a job's delta names a private notice only by id (recheck, and the edition editor through it)
    secret_note = drawn("o1", "src:why-private", extra={"private": True})
    patch(k.store, secret_note["id"], "sending", reason="test:sending", now=clock[0])
    patch(k.store, secret_note["id"], "sent", reason="test:sent", now=clock[0],
          payload={"dispatched_at": clock[0], "sent_at": clock[0], "feedback": {"value": "useful", "at": clock[0]}})
    k.adapter.sessions.transcript_tail = lambda *a: []
    seen = json.dumps([recheck.delta(k, {"generated_at": T0}, clock[0]), editions.changes(k, clock[0])])
    check("K13-T20 the recheck and edition deltas carry no title of a private notice",
          secret_note["id"] in seen and "src:why-private" not in seen, seen)

    # job runs get ids and enums for private and sensitive notices
    from hermes_muse.kernel import claims, packets
    (home / "muse" / "memory" / "people").mkdir(parents=True, exist_ok=True)
    page = home / "muse" / "memory" / "people" / "zelda.md"
    page.write_text("# Zelda Quux\nSensitive: yes\n", encoding="utf-8")
    claims.assert_(k, {"subject": "Zelda Quux", "predicate": "city", "value": "Hiddenville"}, "chat:z", clock[0], clock[0])
    lookback_note = drawn("o1", "src:why-private", extra={"private": True, "lookback_session": "s9"})
    named = notifier.draft(k, text="Lunch with Zelda Quux", title="Lunch", evidence=["o1"], notice_key="src:why-named",
                           now=clock[0])
    def sight(kind, caller):
        got = [call({"kind": "notice"}, caller)["result"], call({"kind": "notice", "id": kind["id"]}, caller),
               call({"kind": "trace", "id": kind["id"]}, caller)]
        return json.dumps(got), got

    for caller in ("cron", "child", "automation"):
        text, got = sight(named, caller)
        hidden = sight(lookback_note, caller)[1]
        check(f"K13-T20 {caller} sees no text of a private or Sensitive-naming notice",
              "Zelda" not in text and "Lunch" not in text and got[1]["ok"] and got[2]["ok"]
              and "Drawnword why-private" not in json.dumps(hidden) and hidden[1]["result"]["payload"]["kind"] == "tell",
              [got[1:], hidden[1:]])
    notified = json.dumps(packets.patrol_items(k, 5, clock[0], frozenset())[1]["notified"])
    mine = sight(named, "user")[0]
    check("K13-T20 patrol's notified follows the same rule, and the user still sees everything",
          "Zelda" not in notified and "Drawnword why-private" not in notified and named["id"] in notified
          and "Lunch with Zelda Quux" in mine, [notified, mine])
    claims.hide_page(k, "memory/people/zelda.md")
    page.unlink()
    carried = notifier.draft(k, text="Trains to Hiddenville are late", title="Trains", evidence=["o1"],
                             notice_key="src:why-claim", now=clock[0])
    text = sight(carried, "cron")[0]
    check("K13-T20 a notice carrying a private claim is hidden from job runs after its page is gone",
          "Hiddenville" not in text and "Trains" not in text, text[:600])
    group = call({"kind": "trace", "id": got[2]["result"]["shell"]["id"]}, "group")
    decision = call({"kind": "decision"})["result"]["items"][0]["id"]
    by_group = call({"kind": "trace", "id": decision}, "group")
    check("K13-T20 a group caller cannot trace a decision", not by_group["ok"] and not group["ok"], by_group)
    return k


def part_why(base):
    """F3: read-only trace of a notice or packet item: origin, annotation, stored result and live notice."""
    from hermes_muse.kernel import why
    from hermes_muse.kernel.store import Store

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    prefs = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50,
             "blocked_topics": ["synthetic-secret-topic"], "notes": "synthetic-pref-marker"}
    home = make_home(base / "main", prefs)
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    (home / "muse" / "RULES.md").write_text("<!-- hermes-muse " + json.dumps(RULES) + " -->\n# Rules\n", encoding="utf-8")

    packet = k.build_packet("patrol", T0)
    obs = k.observe(packet["id"], "mail:work", [
        {"upstream_id": "gmail:message:why-1", "title": "Invoice due today",
         "url": "https://example.invalid/why-1", "ts": T0 - 10}], now=T0)
    ref = obs["items"][0]["ref"]
    sub = k.submit(packet["id"], [{"candidate_ref": ref, "verdict": "send", "text": "Invoice due today",
                                  "priority": "time_sensitive"}], now=T0)
    notice_id = sub[0].get("notice")
    notice = k.store.get(notice_id)
    stored_packet = k.store.get(packet["id"])
    results = stored_packet["payload"].get("results") or {}
    view = packets.view(stored_packet, packets.JOBS["patrol"])
    check("F3 patrol submit stores notice origin and packet results; view hides results and stored observed is unchanged",
          notice["payload"].get("origin") == {"packet_id": packet["id"], "item_ref": ref}
          and results.get(ref) == {"result": "drafted", "notice": notice_id, "state": notice["state"]}
          and "ref" not in results[ref] and "results" not in view and "results" not in json.dumps(view)
          and "packet_id" not in k.store.get(packet["id"])["payload"]["observed"][0],
          {"origin": notice["payload"].get("origin"), "results": results, "view_keys": sorted(view)})

    trace = why.trace(k.store, T0, entity_id=notice_id)
    shell_keys = {"id", "kind", "natural_key", "state", "state_since", "deadline", "attempts", "version", "updated"}
    gate = {f: trace.get(f) for f in why.GATE_FIELDS}
    check("F3 entity trace: shell, events, origin, gate fields, origin packet, item annotation, result and live notice",
          set(trace["shell"]) == shell_keys and trace["shell"]["id"] == notice_id and trace["shell"]["kind"] == "notice"
          and trace["shell"]["state"] == notice["state"] and trace["events"] == k.store.events(notice_id)
          and trace["events_truncated"] is False
          and trace["origin"] == {"packet_id": packet["id"], "item_ref": ref}
          and all(f in trace for f in why.GATE_FIELDS)
          and gate["priority"] == "time_sensitive" and gate["requested_priority"] is None and gate["kind"] == "tell"
          and gate["topic"] == "" and gate["next_eligible"] == T0 and gate["verified_at"] == T0
          and all(gate[f] is None for f in ("dispatched_at", "sent_at", "delivery_key", "job_id", "execution_id",
                                           "receipt", "retries"))
          and trace["supersedes"] is None and trace["superseded_by"] is None and trace["keys"] == []
          and trace["packet"] == {"id": packet["id"], "job": "patrol", "state": "submitted", "issued_at": T0}
          and trace["item"] == {"rule": None, "do": None, "thread": None, "goal": None, "assignment": None}
          and trace["result"] == results[ref]
          and trace["live_notice"] == {"id": notice_id, "natural_key": notice["natural_key"], "state": notice["state"],
                                       "kind": "tell", "topic": "", "title": "Invoice due today",
                                       "text": "Invoice due today"},
          {"shell": trace["shell"], "gate": gate, "packet": trace["packet"], "item": trace["item"],
           "result": trace["result"], "live": trace["live_notice"]})

    pkt_trace = why.trace(k.store, T0, packet_id=packet["id"], ref=ref)
    check("F3 packet trace by packet_id and ref: packet, annotation, result and live notice agree with entity trace",
          set(pkt_trace) == {"packet", "annotation", "result", "live_notice"}
          and pkt_trace["packet"] == trace["packet"] and pkt_trace["annotation"] == trace["item"]
          and pkt_trace["result"] == trace["result"] and pkt_trace["live_notice"] == trace["live_notice"], pkt_trace)

    skip_packet = k.build_packet("patrol", T0 + 60)
    skip_obs = k.observe(skip_packet["id"], "mail:work", [
        {"upstream_id": "gmail:message:why-2", "title": "Fresh skip",
         "url": "https://example.invalid/why-2", "ts": T0 + 50}], now=T0 + 60)
    skip_ref = skip_obs["items"][0]["ref"]
    skip_sub = k.submit(skip_packet["id"], [{"candidate_ref": skip_ref, "verdict": "skip"}], now=T0 + 60)
    skip_trace = why.trace(k.store, T0 + 60, packet_id=skip_packet["id"], ref=skip_ref)
    check("F3 fresh skip trace: result skipped and live_notice None",
          skip_sub[0].get("result") == "skipped" and skip_trace["result"] == {"result": "skipped"}
          and skip_trace["live_notice"] is None and skip_trace["annotation"]["rule"] is None, skip_trace)

    about_packet = k.build_packet("patrol", T0 + 120)
    about_obs = k.observe(about_packet["id"], "mail:work", [
        {"upstream_id": "gmail:message:why-3", "title": "Another angle",
         "url": "https://example.invalid/why-3", "ts": T0 + 110}], now=T0 + 120)
    about_ref = about_obs["items"][0]["ref"]
    about_sub = k.submit(about_packet["id"], [{"candidate_ref": about_ref, "verdict": "skip", "about": notice_id}],
                         now=T0 + 120)
    about_trace = why.trace(k.store, T0 + 120, packet_id=about_packet["id"], ref=about_ref)
    check("F3 skip about a notified event: result about and live notice is that event",
          about_sub[0].get("result") == "skipped" and about_trace["result"] == {"result": "skipped", "about": notice_id}
          and about_trace["live_notice"]["id"] == notice_id, about_trace)

    sup_packet = k.build_packet("patrol", T0 + 180)
    sup_obs = k.observe(sup_packet["id"], "mail:work", [
        {"upstream_id": "gmail:message:why-4", "title": "Real development",
         "url": "https://example.invalid/why-4", "ts": T0 + 170}], now=T0 + 180)
    sup_ref = sup_obs["items"][0]["ref"]
    sup_sub = k.submit(sup_packet["id"], [{"candidate_ref": sup_ref, "verdict": "supersede", "about": notice_id,
                                           "text": "Invoice paid"}], now=T0 + 180)
    new_id = sup_sub[0].get("notice")
    new_notice = k.store.get(new_id)
    old_trace = why.trace(k.store, T0 + 180, entity_id=notice_id)
    new_trace = why.trace(k.store, T0 + 180, entity_id=new_id)
    sup_trace = why.trace(k.store, T0 + 180, packet_id=sup_packet["id"], ref=sup_ref)
    check("F3 supersede stores new origin; old trace links to live successor and new trace keeps the chain",
          new_id != notice_id and new_notice["payload"].get("origin") == {"packet_id": sup_packet["id"], "item_ref": sup_ref}
          and k.store.get(notice_id)["payload"].get("origin") == {"packet_id": packet["id"], "item_ref": ref}
          and old_trace["shell"]["state"] == "superseded" and old_trace["superseded_by"] == new_id
          and old_trace["live_notice"]["id"] == new_id
          and new_trace["origin"] == {"packet_id": sup_packet["id"], "item_ref": sup_ref}
          and new_trace["supersedes"] == notice_id and new_trace["superseded_by"] is None
          and new_trace["live_notice"]["id"] == new_id
          and sup_trace["result"].get("notice") == new_id and sup_trace["live_notice"]["id"] == new_id,
          {"old": {"state": old_trace["shell"]["state"], "by": old_trace["superseded_by"],
                   "live": old_trace["live_notice"]},
           "new": {"origin": new_trace["origin"], "supersedes": new_trace["supersedes"]}, "sub": sup_sub})

    rule_packet = k.build_packet("patrol", T0 + 240)
    rule_obs = k.observe(rule_packet["id"], "github:work", [ci(1, pr=11)], now=T0 + 240)
    rule_ref = rule_obs["items"][0]["ref"]
    rule_sub = k.submit(rule_packet["id"], [{"candidate_ref": rule_ref, "verdict": "skip"}], now=T0 + 240)
    rule_trace = why.trace(k.store, T0 + 240, packet_id=rule_packet["id"], ref=rule_ref)
    check("F3 rule annotation in trace: rule name, do, thread, goal and assignment",
          rule_sub[0].get("result") == "skipped"
          and rule_trace["annotation"] == {"rule": "ci-fix", "do": "dispatch", "thread": "acme/app/pull/11",
                                           "goal": None, "assignment": None}, rule_trace)

    legacy_notice = k.store.create("notice", "src:gmail:message:why-legacy", {"text": "Legacy notice", "title": "Legacy"},
                                   state="drafted", deadline=T0 + 3 * D, now=T0 + 300, id="notice:why-legacy", dedupe=False)
    legacy_packet = k.store.create("packet", "patrol:legacy", {
        "job": "patrol", "type": "patrol", "items": [], "observed": [
            {"kind": "observed", "ref": "o1", "title": "Legacy item", "upstream_id": "legacy-upstream",
             "url": "https://example.invalid/legacy", "ts": T0 + 290}],
        "context": {}, "budget": {"items": 8}, "reads": {}, "handled": [], "issued_at": T0 + 300},
        deadline=T0 + 1800, now=T0 + 300, id="packet:why-legacy", dedupe=False)
    legacy_entity = why.trace(k.store, T0 + 300, entity_id=legacy_notice["id"])
    legacy_pkt = why.trace(k.store, T0 + 300, packet_id=legacy_packet["id"], ref="o1")
    check("F3 legacy partial notices and packets without origin/results/keys trace with null fields",
          legacy_entity["origin"] is None and legacy_entity["packet"] is None and legacy_entity["item"] is None
          and legacy_entity["result"] is None and legacy_entity["keys"] == [] and legacy_entity["supersedes"] is None
          and legacy_entity["superseded_by"] is None
          and all(legacy_entity[f] is None for f in ("priority", "kind", "topic", "next_eligible", "verified_at", "delivery_key"))
          and legacy_entity["live_notice"]["id"] == legacy_notice["id"]
          and legacy_pkt["packet"] == {"id": legacy_packet["id"], "job": "patrol", "state": "issued", "issued_at": T0 + 300}
          and legacy_pkt["annotation"] == {"rule": None, "do": None, "thread": None, "goal": None, "assignment": None}
          and legacy_pkt["result"] is None and legacy_pkt["live_notice"] is None,
          {"entity": {f: legacy_entity[f] for f in ("origin", "packet", "item", "result", "keys", "live_notice")},
           "pkt": legacy_pkt})

    def raises(exc_type, fn):
        try:
            fn()
        except exc_type:
            return True
        except Exception:
            return False
        return False

    now = T0 + 360
    check("F3 trace selectors: unknown or incomplete raise KeyError, conflicting raise ValueError",
          raises(KeyError, lambda: why.trace(k.store, now, entity_id="notice:missing"))
          and raises(KeyError, lambda: why.trace(k.store, now, packet_id="packet:missing", ref="o1"))
          and raises(KeyError, lambda: why.trace(k.store, now, packet_id=packet["id"], ref="o99"))
          and raises(KeyError, lambda: why.trace(k.store, now, packet_id=notice_id, ref="o1"))
          and raises(KeyError, lambda: why.trace(k.store, now))
          and raises(KeyError, lambda: why.trace(k.store, now, packet_id=packet["id"]))
          and raises(KeyError, lambda: why.trace(k.store, now, ref="o1"))
          and raises(ValueError, lambda: why.trace(k.store, now, entity_id=notice_id, packet_id=packet["id"], ref=ref))
          and raises(ValueError, lambda: why.trace(k.store, now, entity_id=notice_id, packet_id=packet["id"]))
          and raises(ValueError, lambda: why.trace(k.store, now, entity_id=notice_id, ref=ref)),
          {"bad_packet": "packet:missing", "bad_ref": "o99"})

    ev = k.store.create("notice", "src:gmail:message:why-events", {"text": "Events", "title": "Events"},
                        state="drafted", deadline=T0 + 3 * D, now=T0 + 400, id="notice:why-events", dedupe=False)
    for i in range(25):
        patch(k.store, ev["id"], "scheduled" if i % 2 == 0 else "drafted", reason="synthetic", now=T0 + 401 + i)
    all_events = k.store.events(ev["id"])
    ev_trace = why.trace(k.store, T0 + 430, entity_id=ev["id"])
    check("F3 trace keeps the last 20 events and marks events_truncated",
          len(all_events) == 26 and len(ev_trace["events"]) == 20 and ev_trace["events_truncated"] is True
          and ev_trace["events"] == all_events[-20:], {"total": len(all_events), "kept": len(ev_trace["events"])})

    huge_payload = {
        "text": "T" * 20000, "title": "H" * 5000, "priority": "ordinary", "topic": "t" * 1000, "kind": "tell",
        "receipt": {"detail": "r" * 20000, "nested": {"k": ["s" * 2000 for _ in range(50)]}},
        "keys": [f"key-{i}-" + "k" * 500 for i in range(200)],
    }
    huge = k.store.create("notice", "src:gmail:message:why-huge", huge_payload, state="sent",
                          now=T0 + 500, id="notice:why-huge", dedupe=False)
    huge_trace = why.trace(k.store, T0 + 500, entity_id=huge["id"])
    huge_text = json.dumps(huge_trace, ensure_ascii=False, sort_keys=True, default=str)

    def strings(value):
        if isinstance(value, str):
            return [value]
        if isinstance(value, dict):
            return [s for v in value.values() for s in strings(v)]
        if isinstance(value, list):
            return [s for v in value for s in strings(v)]
        return []

    longest = max((len(s) for s in strings(huge_trace)), default=0)
    check("F3 trace output is bounded to 12k with clipped values, preserves top-level keys and exposes no preferences",
          len(huge_text) <= 12000 and longest <= 300
          and {"shell", "events", "origin", "packet", "item", "result", "live_notice", "keys", "receipt"} <= set(huge_trace)
          and all(marker not in huge_text for marker in ("synthetic-secret-topic", "synthetic-pref-marker",
                                                         "blocked_topics", "ordinary_per_day", "start_hour", '"notes"')),
          {"len": len(huge_text), "longest_string": longest, "keys": sorted(huge_trace)})
    ro = Store.for_home(home, readonly=True)
    read_only = why.trace(ro, T0 + 500, entity_id=notice_id)
    written = why.trace(k.store, T0 + 500, entity_id=notice_id)
    check("F3 trace works on a readonly Store and returns the same output", read_only == written,
          {"equal": read_only == written})

    feed_now = T0 + 600
    interest = records.remember(k, "interest", "Trace feed interest", rationale="because", now=feed_now)
    feed_packet = k.build_packet("feed", feed_now)
    feed_item = feed_packet["items"][0]
    feed_sub = k.submit(feed_packet["id"], [{
        "interest_ref": feed_item["ref"],
        "article": {"title": "Why feed article", "body": "What happened and why it matters.",
                    "source_refs": ["https://example.org/why-feed"]},
        "notice": {"text": "Feed trace notice", "source_ref": "https://example.org/why-feed"}}], now=feed_now)
    feed_notice_id = feed_sub[0]["notice"]["id"]
    feed_notice = k.store.get(feed_notice_id)
    feed_results = k.store.get(feed_packet["id"])["payload"].get("results") or {}
    feed_trace = why.trace(k.store, feed_now, packet_id=feed_packet["id"], ref=feed_item["ref"])
    feed_entity = why.trace(k.store, feed_now, entity_id=feed_notice_id)
    check("F3 feed submit stores notice origin for the interest and packet result; both traces find the live notice",
          feed_notice["payload"].get("origin") == {"packet_id": feed_packet["id"], "item_ref": interest["id"]}
          and feed_item["ref"] == interest["id"]
          and feed_results.get(interest["id"], {}).get("result") == "recorded"
          and feed_results[interest["id"]]["notice"]["id"] == feed_notice_id
          and feed_trace["result"] == feed_results[interest["id"]]
          and feed_trace["live_notice"]["id"] == feed_notice_id
          and feed_entity["origin"] == {"packet_id": feed_packet["id"], "item_ref": interest["id"]}
          and feed_entity["result"] == feed_results[interest["id"]]
          and feed_entity["live_notice"]["id"] == feed_notice_id,
          {"origin": feed_notice["payload"].get("origin"), "result": feed_results.get(interest["id"]), "sub": feed_sub})

    err_packet = k.build_packet("patrol", T0 + 720)
    err_obs = k.observe(err_packet["id"], "mail:work", [
        {"upstream_id": "gmail:message:why-err", "title": "Error item",
         "url": "https://example.invalid/why-err", "ts": T0 + 710}], now=T0 + 720)
    err_ref = err_obs["items"][0]["ref"]
    first = k.submit(err_packet["id"], [{"candidate_ref": err_ref, "verdict": "skip"}], now=T0 + 720)
    first_results = k.store.get(err_packet["id"])["payload"]["results"]
    bad_about = "z" * 500
    err = k.submit(err_packet["id"], [{"candidate_ref": err_ref, "about": bad_about}], now=T0 + 720)
    replaced = k.store.get(err_packet["id"])["payload"]["results"]
    check("F3 error outcome is kept clipped to 300 and replaces the previous outcome for the same ref",
          first_results[err_ref] == {"result": "skipped"}
          and "error" in replaced[err_ref] and "result" not in replaced[err_ref]
          and len(replaced[err_ref]["error"]) == packets.RESULT_TEXT
          and len(err[0]["error"]) > packets.RESULT_TEXT
          and replaced[err_ref]["error"] == err[0]["error"][:packets.RESULT_TEXT],
          {"first": first_results.get(err_ref), "out": err[0], "stored": replaced.get(err_ref)})

    before_unknown = k.store.get(err_packet["id"])["payload"].get("results")
    unknown_ref = "invented-" + "x" * 200
    unknown = k.submit(err_packet["id"], [{"candidate_ref": unknown_ref}], now=T0 + 720)
    after_unknown = k.store.get(err_packet["id"])["payload"].get("results")
    check("F3 unknown ref submit returns an error but stores no outcome in payload results",
          len(unknown) == 1 and "error" in unknown[0] and unknown[0].get("ref") == unknown_ref
          and after_unknown == before_unknown and unknown_ref not in after_unknown,
          {"out": unknown, "results_keys": sorted(after_unknown or {})})

    plain = notifier.draft(k, text="No origin notice", title="Plain", upstream_id="gmail:message:why-plain", now=T0 + 800)
    check("F3 notice drafted without origin omits the origin field", "origin" not in k.store.get(plain["id"])["payload"],
          sorted(k.store.get(plain["id"])["payload"]))

    origin_old = notifier.draft(k, text="Origin old", title="Origin", upstream_id="gmail:message:why-origin-old",
                                origin={"packet_id": "packet:synthetic", "item_ref": "o1"}, now=T0 + 820)
    direct_new = notifier.supersede(k, origin_old["id"], text="Direct new", evidence=["o1"], now=T0 + 820)
    check("F3 direct supersede without origin does not inherit the old notice's origin",
          "origin" not in k.store.get(direct_new["id"])["payload"]
          and k.store.get(direct_new["id"])["payload"].get("supersedes") == origin_old["id"],
          k.store.get(direct_new["id"])["payload"])
    return k


def part_f4(base):
    """F4: structured decision fields, recorded answers and the one-open model ask gate."""
    def raises(fn):
        try:
            fn()
        except ValueError as exc:
            return str(exc)
        return None

    ok_cases = [(([" A ", "B"], " pick A "), (["A", "B"], "pick A")),
                ((["a", "b", "c", "d"], ""), (["a", "b", "c", "d"], None)),
                ((None, None), (None, None)), ((["a", "b"], None), (["a", "b"], None))]
    ok_all = all(notifier.check_ask(o, r) == want for (o, r), want in ok_cases)
    bad_cases = [(["one"], None), ([], None), (["a", "b", "c", "d", "e"], None), ("a,b", None),
                 (["a", 1], None), (["a", "  "], None), (["a", "x" * 121], None),
                 (None, 5), (None, "x" * 301)]
    bad_all = all(raises(lambda o=o, r=r: notifier.check_ask(o, r)) is not None for o, r in bad_cases)
    check("F4 check_ask boundaries: 2–4 non-empty options <=120 chars, recommendation <=300 stripped/empty None; bad shapes refused",
          ok_all and bad_all, {"ok": ok_all, "bad": bad_all})

    # Fields only on a question, stored normalized by draft; refused on tells and patrol non-ask paths.
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "fields", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    (home / "muse" / "RULES.md").write_text("<!-- hermes-muse " + json.dumps(RULES) + " -->\n# Rules\n", encoding="utf-8")
    tell_fields = [raises(lambda: notifier.draft(k, text="x", kind="tell", options=["a", "b"], now=T0)),
                   raises(lambda: notifier.draft(k, text="x", kind="tell", recommendation="r", now=T0))]
    ask = notifier.draft(k, text="Choose?", priority="urgent", upstream_id="f4-draft-ask", title="Choose?", kind="ask",
                         options=[" A ", "B"], recommendation=" A is simpler ", now=T0)
    plain_ask = notifier.draft(k, text="Plain?", priority="urgent", upstream_id="f4-draft-plain", title="Plain?", kind="ask", now=T0)
    check("F4 draft stores normalized options/recommendation only on kind=ask; tell with either is refused",
          all(tell_fields) and ask["payload"].get("options") == ["A", "B"]
          and ask["payload"].get("recommendation") == "A is simpler"
          and "options" not in plain_ask["payload"] and "recommendation" not in plain_ask["payload"],
          {"tell": tell_fields, "ask": ask["payload"], "plain": plain_ask["payload"]})

    packet = seen(k.build_packet("patrol", T0))
    obs = k.observe(packet["id"], "github:work", [
        {"upstream_id": "f4-merge-1", "title": "Merge request 42", "url": "https://example.invalid/merge/42", "ts": T0 - 10},
        {"upstream_id": "f4-plain-1", "title": "Plain news", "ts": T0 - 9},
        {"upstream_id": "f4-ci-1", "title": "CI failed: F4 #1", "url": "https://example.invalid/acme/app/pull/7/checks/1", "ts": T0 - 8},
        {"upstream_id": "f4-merge-2", "title": "Merge request 43", "url": "https://example.invalid/merge/43", "ts": T0 - 7}])
    refs = [i["ref"] for i in obs["items"]]
    check("F4 observe annotations: rule do=ask on merge, no rule on plain, dispatch on ci",
          obs["items"][0]["do"] == "ask" and "rule" not in obs["items"][1] and obs["items"][2]["do"] == "dispatch", obs["items"])
    out = k.submit(packet["id"], [
        {"candidate_ref": refs[0], "verdict": "send", "text": "Merge it?", "options": [" Merge ", "Hold"], "recommendation": "Merge"},
        {"candidate_ref": refs[1], "verdict": "send", "text": "News", "options": ["a", "b"]},
        {"candidate_ref": refs[1], "verdict": "send", "text": "News", "recommendation": "r"},
        {"candidate_ref": refs[0], "verdict": "skip", "options": ["a", "b"]},
        {"candidate_ref": refs[2], "verdict": "dispatch", "handle": "h-f4", "options": ["a", "b"]},
        {"candidate_ref": refs[3], "verdict": "send", "text": "Bad", "options": ["only"]},
        {"candidate_ref": refs[3], "verdict": "send", "text": "Bad", "recommendation": "x" * 301}], T0)
    merge_notice = k.store.get(out[0].get("notice")) if out[0].get("notice") else {}
    check("F4 observed do=ask send stores normalized options/recommendation; tell, skip, dispatch and bad shapes are per-item errors",
          out[0].get("result") == "drafted" and merge_notice.get("payload", {}).get("kind") == "ask"
          and merge_notice["payload"].get("options") == ["Merge", "Hold"]
          and merge_notice["payload"].get("recommendation") == "Merge"
          and all("error" in out[i] for i in (1, 2, 3, 4, 5, 6))
          and all("options" in out[i].get("error", "") or "recommendation" in out[i].get("error", "") for i in (1, 2, 3, 4, 5, 6))
          and not [n for n in k.store.query("notice") if n["natural_key"] == "src:f4-plain-1"]
          and not [a for a in k.store.query("assignment")], out)

    # supersede and due notices refuse fields; forwarded refuses them too.
    packet = seen(k.build_packet("patrol", T0 + 1))
    obs2 = k.observe(packet["id"], "github:work", [
        {"upstream_id": "f4-merge-1", "title": "Merge request 42 again", "url": "https://example.invalid/merge/42b", "ts": T0}], now=T0 + 1)
    sup = k.submit(packet["id"], [{"candidate_ref": obs2["items"][0]["ref"], "verdict": "supersede",
                                   "text": "New", "options": ["a", "b"]}], T0 + 1)[0]
    due = notifier.draft(k, text="Due question", priority="urgent", upstream_id="f4-due", title="Due", kind="ask",
                         options=["a", "b"], now=T0 + 1)
    patch(k.store, due["id"], reason="test", payload={"verified_at": T0 - 2 * D}, now=T0 + 1)
    packet = seen(k.build_packet("patrol", T0 + 1))
    due_send = k.submit(packet["id"], [{"ref": due["id"], "verdict": "send", "options": ["a", "b"]}], T0 + 1)[0]
    due_withdraw = k.submit(packet["id"], [{"ref": due["id"], "verdict": "withdraw", "recommendation": "r"}], T0 + 1)[0]
    forwarded = raises(lambda: packets.observed_result(k, {"kind": "observed", "ref": "o1", "title": "x"},
                                                       {"verdict": "forwarded", "options": ["a", "b"]}, T0 + 1))
    check("F4 supersede, forwarded and due notice send/withdraw refuse options/recommendation without changing state",
          "error" in sup and "error" in due_send and "error" in due_withdraw and forwarded
          and k.store.get(due["id"])["state"] == "scheduled"
          and k.store.get(due["id"])["payload"].get("options") == ["a", "b"]
          and "recommendation" not in k.store.get(due["id"])["payload"]
          and merge_notice["payload"].get("generation") == 0,
          {"sup": sup, "due_send": due_send, "due_withdraw": due_withdraw, "forwarded": forwarded})

    # assignments.report validates fields before any write; allowed only on patrol waiting/failed/stalled.
    home = make_home(base / "assign", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k = Kernel(home, adapter=FakeHost(lambda: T0), clock=lambda: T0)
    (home / "muse" / "RULES.md").write_text("<!-- hermes-muse " + json.dumps(RULES) + " -->\n# Rules\n", encoding="utf-8")
    def new_assignment(name, expected_end=None):
        g = goals.create(k, title=f"F4 goal {name}", criteria="Done", by="user", session_id="chat", now=T0)["goal_id"]
        return assignments.record(k, g, executor="agent", handle=f"h-{name}", expected_end=expected_end, now=T0)["id"]

    aid = new_assignment("waiting")
    wait = assignments.report(k, aid, "waiting", question="Retry?", options=[" Retry ", "Give up"],
                              recommendation=" Retry once ", now=T0)
    wn = notices_of(k, aid)[-1]
    aid2 = new_assignment("failed")
    fail = assignments.report(k, aid2, "failed", conclusion="Runner gone", question="Retry or give up?",
                              options=["Retry", "Give up"], recommendation="Give up", now=T0)
    fn = [n for n in notices_of(k, aid2) if ":failed:" in n["natural_key"]][0]
    aid3 = new_assignment("stalled", expected_end=datetime.fromtimestamp(T0 - 60, UTC).isoformat())
    stall = assignments.report(k, aid3, "running", options=["Continue", "Stop"], recommendation="Continue", now=T0)
    sn = notices_of(k, aid3)[-1]
    aid4 = new_assignment("blank-rec")
    assignments.report(k, aid4, "waiting", question="Which?", options=["A", "B"], recommendation="  ", now=T0)
    bn = notices_of(k, aid4)[-1]
    check("F4 assignment waiting/failed/stalled stores normalized options/recommendation on the ask notice; empty recommendation is omitted",
          wait["state"] == "waiting" and wn["payload"].get("kind") == "ask"
          and wn["payload"].get("options") == ["Retry", "Give up"] and wn["payload"].get("recommendation") == "Retry once"
          and fail["state"] == "failed" and fn["payload"].get("kind") == "ask"
          and fn["payload"].get("options") == ["Retry", "Give up"] and fn["payload"].get("recommendation") == "Give up"
          and stall["state"] == "stalled" and sn["payload"].get("kind") == "ask"
          and sn["payload"].get("options") == ["Continue", "Stop"] and sn["payload"].get("recommendation") == "Continue"
          and bn["payload"].get("options") == ["A", "B"] and "recommendation" not in bn["payload"],
          {"wait": wn["payload"], "failed": fn["payload"], "stalled": sn["payload"], "blank": bn["payload"]})

    refused = []
    for name, fn_call in (
        ("running", lambda a: assignments.report(k, a, "running", options=["a", "b"], now=T0)),
        ("running_rec", lambda a: assignments.report(k, a, "running", recommendation="r", now=T0)),
        ("done", lambda a: assignments.report(k, a, "done", conclusion="Done", evidence="https://example.invalid/1",
                                               options=["a", "b"], now=T0)),
        ("by_user", lambda a: assignments.report(k, a, "waiting", question="Q", options=["a", "b"], by="user", now=T0)),
        ("by_native", lambda a: assignments.report(k, a, "failed", conclusion="No", recommendation="r", by="native", now=T0)),
        ("one_option", lambda a: assignments.report(k, a, "waiting", question="Q", options=["only"], now=T0)),
        ("empty_options", lambda a: assignments.report(k, a, "waiting", question="Q", options=[], now=T0)),
        ("long_rec", lambda a: assignments.report(k, a, "waiting", question="Q", recommendation="x" * 301, now=T0))):
        aid_bad = new_assignment(f"bad-{name}")
        before = k.store.get(aid_bad)
        notices_before = len(notices_of(k, aid_bad))
        err = raises(lambda aid_bad=aid_bad, fn_call=fn_call: fn_call(aid_bad))
        after = k.store.get(aid_bad)
        refused.append(bool(err) and after["state"] == before["state"] == "running"
                       and after["version"] == before["version"] and len(notices_of(k, aid_bad)) == notices_before)
    check("F4 assignment report refuses options/recommendation on running/done/user/native and bad shapes, with no state or notice change",
          all(refused), refused)

    # Open model ask gate and claim rules.
    prefs = {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "time_sensitive_per_day": None,
             "urgent_per_day": 50, "blocked_topics": []}
    def claim_home(name):
        h = make_home(base / name, prefs)
        return h, Kernel(h, adapter=FakeHost(lambda: T0), clock=lambda: T0)
    home, k = claim_home("claim-one")
    ask1 = notifier.draft(k, text="Ask one", priority="urgent", upstream_id="f4-c1-a1", title="Ask 1", kind="ask",
                          options=["Yes", "No"], now=T0)
    ask2 = notifier.draft(k, text="Ask two", priority="urgent", upstream_id="f4-c1-a2", title="Ask 2", kind="ask",
                          options=["Yes", "No"], now=T0 + 1)
    for i in range(4):
        notifier.draft(k, text=f"Tell {i}", priority="urgent", upstream_id=f"f4-c1-t{i}", title=f"Tell {i}", now=T0 + 2 + i)
    before2 = k.store.get(ask2["id"])
    claimed = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-f4-1", T0 + 10)
    after2 = k.store.get(ask2["id"])
    check("F4 claim: one ask per message, tells fill to PER_MESSAGE, the second ask stays scheduled untouched",
          [e["id"] for e in claimed if e["payload"].get("kind") == "ask"] == [ask1["id"]]
          and len(claimed) == notifier.PER_MESSAGE
          and after2["state"] == "scheduled" and after2["payload"] == before2["payload"]
          and after2["version"] == before2["version"] and after2["state_since"] == before2["state_since"]
          and after2["deadline"] == before2["deadline"], {"claimed": [e["id"] for e in claimed]})

    home, k = claim_home("claim-blocked")
    first = notifier.draft(k, text="First ask", priority="urgent", upstream_id="f4-c2-a1", title="Ask 1", kind="ask", now=T0)
    second = notifier.draft(k, text="Second ask", priority="urgent", upstream_id="f4-c2-a2", title="Ask 2", kind="ask",
                            topic="later-blocked", now=T0 + 1)
    (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
        "<!-- hermes-muse " + json.dumps({**prefs, "blocked_topics": ["later-blocked"]}) + " -->\n# Preferences\n", encoding="utf-8")
    before = k.store.get(second["id"])
    claimed = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-f4-2", T0 + 10)
    after = k.store.get(second["id"])
    check("F4 claim skip leaves a second ask scheduled even when its topic is now blocked (not withdrawn, untouched)",
          [e["id"] for e in claimed] == [first["id"]] and after["state"] == "scheduled"
          and after["version"] == before["version"] and after["payload"] == before["payload"]
          and after["state_since"] == before["state_since"], {"state": after["state"]})

    home, k = claim_home("claim-open")
    ask_a = notifier.draft(k, text="Open model ask", priority="urgent", upstream_id="f4-c3-a", title="Ask A", kind="ask",
                           options=["Yes", "No"], now=T0)
    claimed_a = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-f4-3", T0)
    open_a = notifier.open_model_ask(k.store, T0)
    ask_b = notifier.draft(k, text="Waiting model ask", priority="urgent", upstream_id="f4-c3-b", title="Ask B", kind="ask", now=T0 + 1)
    code_ask = notifier.draft(k, text="Code ask", priority="urgent", upstream_id="f4-c3-code", title="Code ask", kind="ask",
                              goal_id="g-f4", now=T0 + 2)
    tell = notifier.draft(k, text="Tell", priority="urgent", upstream_id="f4-c3-t", title="Tell", now=T0 + 3)
    before_b = k.store.get(ask_b["id"])
    claimed = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-f4-4", T0 + 4)
    after_b = k.store.get(ask_b["id"])
    check("F4 open model ask: held while sending, code ask and tells still claim; second model ask stays scheduled untouched",
          claimed_a and open_a and open_a["id"] == ask_a["id"]
          and [e["id"] for e in claimed] == [code_ask["id"], tell["id"]]
          and after_b["state"] == "scheduled" and after_b["version"] == before_b["version"]
          and after_b["payload"] == before_b["payload"], {"claimed": [e["id"] for e in claimed]})
    sent_a = notifier.apply(k, k.store.get(ask_a["id"]), {"status": "sent", "outcome": "delivered"}, T0 + 5)
    still_open = notifier.open_model_ask(k.store, T0 + 5)
    held_again = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-f4-5", T0 + 6)
    records.feedback(k, k.store.get(ask_a["id"]), "answered", "Yes please", choice="Yes", now=T0 + 7)
    released = notifier.open_model_ask(k.store, T0 + 7)
    claimed_b = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-f4-6", T0 + 8)
    check("F4 open model ask: sent under 3 days still blocks; answer releases the next model ask",
          sent_a["state"] == "sent" and still_open and still_open["id"] == ask_a["id"]
          and not held_again and released is None
          and [e["id"] for e in claimed_b] == [ask_b["id"]]
          and k.store.get(ask_a["id"])["payload"]["answer"] == {"choice": "Yes", "note": "Yes please", "at": T0 + 7},
          {"sent": sent_a["state"], "claimed_b": [e["id"] for e in claimed_b]})

    home, k = claim_home("open-unknown")
    unk = notifier.draft(k, text="Unknown ask", priority="urgent", upstream_id="f4-c4-u", title="Ask U", kind="ask", now=T0)
    patch(k.store, unk["id"], "sending", expect=("scheduled",), reason="test", now=T0)
    patch(k.store, unk["id"], "unknown", expect=("sending",), reason="test", now=T0)
    found_unknown = notifier.open_model_ask(k.store, T0 + 100 * D)
    patch(k.store, unk["id"], reason="test", payload={"answer": {"choice": "x", "note": "", "at": T0}}, now=T0 + 100 * D)
    answered_unknown = notifier.open_model_ask(k.store, T0 + 100 * D)
    check("F4 open model ask: sending/unknown stay open at any age; an answer makes it no longer open",
          found_unknown and found_unknown["id"] == unk["id"] and answered_unknown is None,
          {"found": found_unknown and found_unknown["id"], "answered": answered_unknown})

    home, k = claim_home("open-legacy")
    legacy = notifier.draft(k, text="Legacy sent ask", priority="urgent", upstream_id="f4-c5-l", title="Ask L", kind="ask", now=T0)
    ts = T0 + 10
    patch(k.store, legacy["id"], "sending", expect=("scheduled",), reason="test", now=ts)
    patch(k.store, legacy["id"], "sent", expect=("sending",), reason="test", now=ts)
    stored = k.store.get(legacy["id"])
    at_edge = notifier.open_model_ask(k.store, ts + 3 * D)
    past = notifier.open_model_ask(k.store, ts + 3 * D + 1)
    check("F4 open model ask: sent without sent_at falls back to state_since and expires after 3 days",
          "sent_at" not in stored["payload"] and at_edge and at_edge["id"] == legacy["id"] and past is None,
          {"state_since": stored["state_since"], "at_edge": at_edge and at_edge["id"], "past": past})

    # Answers: owner records answered on a sent question; all other paths and states refused.
    home = make_home(base / "answers", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k = Kernel(home, adapter=FakeHost(lambda: T0), clock=lambda: T0)
    def sent_ask(key, options=("Alpha", "Beta"), recommendation="Alpha", kind="ask", now=T0):
        ask_fields = {"options": list(options) if options is not None else None,
                      "recommendation": recommendation} if kind == "ask" else {}
        n = notifier.draft(k, text="Pick one?", priority="urgent", upstream_id=key, title="Question", kind=kind,
                           now=now, **ask_fields)
        patch(k.store, n["id"], "sending", expect=("scheduled",), reason="test", now=now)
        return patch(k.store, n["id"], "sent", expect=("sending",), reason="test", now=now)

    ask = sent_ask("f4-ans-1")
    res = records.feedback(k, k.store.get(ask["id"]), "answered", "  Go with Alpha  ", choice=" Alpha ", now=T0 + 5)
    after = k.store.get(ask["id"])
    reasons = [e["reason"] for e in k.store.events(ask["id"])]
    check("F4 feedback answered: sent ask stores stripped answer payload, reason feedback:answered, state unchanged, no generic mark",
          res == {"result": "recorded", "id": ask["id"], "state": "sent"} and after["state"] == "sent"
          and after["payload"]["answer"] == {"choice": "Alpha", "note": "Go with Alpha", "at": T0 + 5}
          and "feedback" not in after["payload"] and reasons[-1] == "feedback:answered", after["payload"])

    note_only = sent_ask("f4-ans-note")
    records.feedback(k, k.store.get(note_only["id"]), "answered", "Just a note", now=T0 + 6)
    choice_only = sent_ask("f4-ans-choice")
    records.feedback(k, k.store.get(choice_only["id"]), "answered", choice="Beta", now=T0 + 6)
    free_ask = sent_ask("f4-ans-free", options=None, recommendation=None)
    records.feedback(k, k.store.get(free_ask["id"]), "answered", choice="anything", now=T0 + 6)
    check("F4 feedback answered accepts note-only, choice-only and free choice when the notice has no options",
          k.store.get(note_only["id"])["payload"]["answer"] == {"choice": "", "note": "Just a note", "at": T0 + 6}
          and k.store.get(choice_only["id"])["payload"]["answer"] == {"choice": "Beta", "note": "", "at": T0 + 6}
          and k.store.get(free_ask["id"])["payload"]["answer"] == {"choice": "anything", "note": "", "at": T0 + 6}, {})

    ask = sent_ask("f4-ans-bad")
    before = k.store.get(ask["id"])
    bad = [raises(lambda: records.feedback(k, before, "answered", choice="Gamma", now=T0 + 7)),
           raises(lambda: records.feedback(k, before, "answered", choice="x" * 201, now=T0 + 7)),
           raises(lambda: records.feedback(k, before, "answered", "   ", choice="  ", now=T0 + 7)),
           raises(lambda: records.feedback(k, before, "useful", choice="Alpha", now=T0 + 7))]
    after = k.store.get(ask["id"])
    check("F4 feedback answered refuses a choice outside options, choice over 200 chars, empty answer, and choice with another value",
          all(bad) and "Alpha" in bad[0] and "Beta" in bad[0] and after["payload"] == before["payload"]
          and after["state"] == "sent" and "choice applies only" in bad[3], bad)

    tell = sent_ask("f4-ans-tell", kind="tell")
    interest = records.remember(k, "interest", "F4 topic", now=T0)
    finding = k.store.create("finding", "review:f4:1", {"title": "F4 finding", "verdict": "agent_gap"}, now=T0)
    non_ask = [raises(lambda: records.feedback(k, k.store.get(tell["id"]), "answered", choice="Alpha", now=T0 + 8)),
               raises(lambda: records.feedback(k, k.store.get(interest["id"]), "answered", "note", now=T0 + 8)),
               raises(lambda: records.feedback(k, k.store.get(finding["id"]), "answered", "note", now=T0 + 8))]
    check("F4 feedback answered refuses a tell notice, an interest and a finding",
          all(non_ask), non_ask)

    states = {}
    n = notifier.draft(k, text="State ask", priority="urgent", upstream_id="f4-ans-state", title="State ask", kind="ask",
                       options=["A", "B"], now=T0)
    states["scheduled"] = raises(lambda: records.feedback(k, k.store.get(n["id"]), "answered", choice="A", now=T0 + 9))
    patch(k.store, n["id"], "drafted", expect=("scheduled",), reason="test", now=T0)
    states["drafted"] = raises(lambda: records.feedback(k, k.store.get(n["id"]), "answered", choice="A", now=T0 + 9))
    patch(k.store, n["id"], "scheduled", expect=("drafted",), reason="test", now=T0)
    patch(k.store, n["id"], "sending", expect=("scheduled",), reason="test", now=T0)
    states["sending"] = raises(lambda: records.feedback(k, k.store.get(n["id"]), "answered", choice="A", now=T0 + 9))
    patch(k.store, n["id"], "unknown", expect=("sending",), reason="test", now=T0)
    states["unknown"] = raises(lambda: records.feedback(k, k.store.get(n["id"]), "answered", choice="A", now=T0 + 9))
    patch(k.store, n["id"], "failed", expect=("unknown",), reason="test", now=T0)
    states["failed"] = raises(lambda: records.feedback(k, k.store.get(n["id"]), "answered", choice="A", now=T0 + 9))
    check("F4 feedback answered requires state sent: drafted, scheduled, sending, unknown and failed are refused",
          all(states.values()) and k.store.get(n["id"])["state"] == "failed" and "answer" not in k.store.get(n["id"])["payload"],
          states)

    old = sent_ask("f4-ans-supersede")
    records.feedback(k, k.store.get(old["id"]), "answered", "Alpha it is", choice="Alpha", now=T0 + 10)
    new = notifier.supersede(k, old["id"], text="New question?", evidence=["o1"], now=T0 + 11)
    check("F4 supersede drops an inherited answer but keeps options and recommendation",
          "answer" not in new["payload"] and new["payload"].get("options") == ["Alpha", "Beta"]
          and new["payload"].get("recommendation") == "Alpha", new["payload"])
    return k


def part_k5(base):
    """K5: bounded outcomes in the patrol context and the host outcome lookup (scope, identifiers only, limits)."""
    host = FakeHost(lambda: T0)
    k = Kernel(make_home(base / "fake"), adapter=host, clock=lambda: T0)
    host.recent = [
        {"at": T0 - 100, "tool": "terminal", "ok": False, "refs": ["https://example.invalid/a", "/home/user/x.txt"]},
        {"at": T0 - 200, "tool": "web_search", "ok": True, "refs": ["deadbeef99"]},
        {"at": T0 - D - 1, "tool": "old_tool", "ok": True, "refs": ["old"]},
    ]
    outcomes = seen(k.build_packet("patrol", T0))["context"]["recent_outcomes"]
    check("K5 patrol context recent_outcomes: last 24h, newest first, exact keys {at, tool, ok, refs}",
          [r["tool"] for r in outcomes] == ["terminal", "web_search"]
          and [r["at"] for r in outcomes] == [routes.stamp(k, T0 - 100), routes.stamp(k, T0 - 200)]
          and all(set(r) == {"at", "tool", "ok", "refs"} for r in outcomes)
          and outcomes[0]["ok"] is False and outcomes[1]["ok"] is True, outcomes)
    host2 = FakeHost(lambda: T0)
    host2.recent = [{"at": T0 - 60 * i, "tool": f"t{i}", "ok": True, "refs": []} for i in range(15)]
    capped = seen(Kernel(make_home(base / "cap"), adapter=host2, clock=lambda: T0)
                  .build_packet("patrol", T0))["context"]["recent_outcomes"]
    check("K5 recent_outcomes capped at 10 newest rows",
          len(capped) == 10 and [r["tool"] for r in capped] == [f"t{i}" for i in range(10)],
          [r["tool"] for r in capped])
    empty = seen(Kernel(make_home(base / "empty"), adapter=FakeHost(lambda: T0), clock=lambda: T0).build_packet("patrol", T0))
    check("K5 empty recent_outcomes still issues a patrol packet",
          bool(empty["id"]) and empty["context"]["recent_outcomes"] == [], empty.get("id"))

    sessions = [("chat", "cli", "dm", "Plans", 0), ("bot", "cli", "dm", "Bot Chat", 1),
                ("cron_job-owned_1", "cron", "dm", None, 0), ("cron_job-user_1", "cron", "dm", None, 0),
                ("foreign-cron", "cron", "dm", "other", 0), ("room", "telegram", "group", None, 0),
                ("sub", "subagent", "dm", None, 0), ("mystery", "mystery-source", "dm", None, 0),
                ("shelved", "cli", "dm", "Put away", 1)]
    msgs = [
        ("chat", "tool", "https://example.invalid/chat?utm=1#frag", T0 - 100, "terminal"),
        ("bot", "tool", "Ok /home/user/notes.md", T0 - 90, "read_file"),
        ("cron_job-owned_1", "tool", '{"error": "boom", "id": "deadbeef1234"}', T0 - 80, "web_search"),
        ("cron_job-user_1", "tool", "https://example.invalid/user-job", T0 - 70, "terminal"),
        ("foreign-cron", "tool", "https://example.invalid/foreign", T0 - 65, "terminal"),
        ("room", "tool", "https://example.invalid/room", T0 - 60, "terminal"),
        ("sub", "tool", "https://example.invalid/sub", T0 - 50, "terminal"),
        ("mystery", "tool", "https://example.invalid/mystery", T0 - 40, "terminal"),
        ("shelved", "tool", "https://example.invalid/shelved", T0 - 30, "terminal"),
        ("chat", "tool", "https://example.invalid/old", T0 - 2 * D, "terminal"),
        ("chat", "user", "https://example.invalid/user-role", T0 - 20, None),
        ("chat", "assistant", "https://example.invalid/assistant-role", T0 - 25, None),
    ]
    scope_home = make_home(base / "scope")
    outcome_db(scope_home, sessions, msgs)
    h = OutcomeHost(scope_home)
    s = Sessions(h)
    out = s.recent_outcomes(T0 - D, limit=40)
    check("K5 real outcomes: private user + Bot Chat + Muse-owned cron only (non-owned, group, subagent, other, hidden, old excluded)",
          [r["tool"] for r in out] == ["web_search", "read_file", "terminal"]
          and out[0]["ok"] is False and out[0]["refs"] == ["deadbeef1234"]
          and out[1]["ok"] is True and out[1]["refs"] == ["/home/user/notes.md"]
          and out[2]["ok"] is True and out[2]["refs"] == ["https://example.invalid/chat"]
          and all(set(r) == {"at", "tool", "ok", "refs"} for r in out)
          and not h.faults, {"out": out, "faults": h.faults})
    check("K5 limit and since window bound the real outcomes",
          [r["tool"] for r in s.recent_outcomes(T0 - D, limit=2)] == ["web_search", "read_file"]
          and [r["tool"] for r in s.recent_outcomes(T0 - 95)] == ["read_file"]
          and s.recent_outcomes(T0 - D, limit=0) == [], "limit/window")
    nodb = OutcomeHost(make_home(base / "nodb"))
    check("K5 missing state.db returns [] without faults",
          Sessions(nodb).recent_outcomes(0) == [] and not nodb.faults, nodb.faults)
    with mock.patch.object(host_sessions, "reader", side_effect=sqlite3.OperationalError("locked")):
        failed = s.recent_outcomes(T0 - D)
    check("K5 reader failure returns [] and records a fault",
          failed == [] and any(f["call"] == "sessions.recent_outcomes" for f in h.faults), h.faults)
    h_fail = OutcomeHost(scope_home, fail_owned=True)
    check("K5 owned_jobs failure returns [] and records a fault",
          Sessions(h_fail).recent_outcomes(T0 - D) == []
          and any(f["call"] == "sessions.recent_outcomes" for f in h_fail.faults), h_fail.faults)
    corrupt_home = make_home(base / "corrupt")
    (corrupt_home / "state.db").write_bytes(b"not a sqlite database")
    h_corrupt = OutcomeHost(corrupt_home)
    check("K5 corrupt state.db returns [] and records a fault",
          Sessions(h_corrupt).recent_outcomes(T0 - D) == []
          and any(f["call"] == "sessions.recent_outcomes" for f in h_corrupt.faults), h_corrupt.faults)

    ext_home = make_home(base / "extract")
    outcome_db(ext_home, [("chat", "cli", "dm", "Plans", 0)], [
        ("chat", "tool", "open https://example.invalid/a/b?token=abc123#frag), /home/user/project/file.py and "
                           "'abc-123-def' plus 123e4567-e89b-12d3-a456-426614174000 and deadbeef99", T0 - 10, "terminal"),
        ("chat", "tool", r"copy C:\Users\me\doc.txt then 'sk-abcdefghijklmnopqrstuvwx' and "
                           "https://user:secret123@example.invalid/x and password: hunter2xyz", T0 - 20,
         "sk-abcdefghijklmnopqrstuvwx"),
        ("chat", "tool", "https://example.invalid/" + "a" * 300, T0 - 30, "t" * 150),
    ])
    ext = Sessions(OutcomeHost(ext_home)).recent_outcomes(0)
    dumped = json.dumps(ext, ensure_ascii=False)
    check("K5 extraction: URL query/fragment stripped, paths, quoted/hex ids, capped at 5 and clipped to 200",
          len(ext) == 3
          and ext[0]["refs"] == ["https://example.invalid/a/b", "/home/user/project/file.py", "abc-123-def",
                                 "123e4567-e89b-12d3-a456-426614174000", "deadbeef99"]
          and ext[1]["refs"] == ["C:\\Users\\me\\doc.txt", "[REDACTED]",
                                 "https://user:[REDACTED]@example.invalid/x"]
          and len(ext[2]["refs"]) == 1 and len(ext[2]["refs"][0]) == 200
          and ext[2]["refs"][0].startswith("https://example.invalid/")
          and len(ext[2]["tool"]) == 100, ext[:2])
    check("K5 redaction: tool name and refs redacted; no secret or raw output returned",
          ext[1]["tool"] == "[REDACTED]"
          and all(secret not in dumped for secret in ("secret123", "hunter2xyz", "sk-abcdef")), ext[1])

    path_home = make_home(base / "paths")
    outcome_db(path_home, [("chat", "cli", "dm", "Plans", 0)], [
        ("chat", "tool", "dup https://example.invalid/dup https://example.invalid/dup ./src/app.py "
                          "../notes/todo.txt src/app/main.py `feature-42`", T0 - 10, "terminal"),
        ("chat", "tool", "url `https://example.invalid/x?q=1#f` and 'sk-abcdefghijklmnopqrstuvwx'", T0 - 20, "terminal"),
    ])
    paths = Sessions(OutcomeHost(path_home)).recent_outcomes(0)
    check("K5 relative/dot paths, backtick ids, dedupe and backtick-wrapped URL stripping",
          paths[0]["refs"] == ["https://example.invalid/dup", "./src/app.py", "../notes/todo.txt",
                               "src/app/main.py", "feature-42"]
          and paths[1]["refs"] == ["https://example.invalid/x", "[REDACTED]"], paths)

    big = ("https://example.invalid/head " + "x" * 9000 + " /middle/only/path " + "y" * 9000
           + " 123e4567-e89b-12d3-a456-426614174000")
    big_home = make_home(base / "big")
    outcome_db(big_home, [("chat", "cli", "dm", "Plans", 0)], [("chat", "tool", big, T0 - 10, "terminal")])
    big_out = Sessions(OutcomeHost(big_home)).recent_outcomes(0)
    refs = big_out[0]["refs"] if big_out else []
    check("K5 head/tail scan only (>16k): head and tail identifiers kept, middle identifier absent",
          refs == ["https://example.invalid/head", "123e4567-e89b-12d3-a456-426614174000"]
          and big_out[0]["ok"] is True, refs)

    shapes = [("fail_ok", '{"ok": false}', False), ("fail_success", '{"success": false}', False),
              ("fail_error", '{"error": "x"}', False), ("fail_iserror", '{"isError": true}', False),
              ("fail_status", '{"status": "failed"}', False),
              ("fail_huge", json.dumps({"ok": False, "blob": "x" * 9000}), False),
              ("fail_nested_ok", json.dumps({"ok": False, "detail": 'nested says "ok": true and "success": true'}), False),
              ("pass_nested_fail", json.dumps({"ok": True, "detail": "ok: false; error: something"}), True),
              ("plain", "all good", True), ("pass_json", '{"ok": true, "result": "fine"}', True)]
    ok_home = make_home(base / "okshape")
    outcome_db(ok_home, [("chat", "cli", "dm", "Plans", 0)],
               [("chat", "tool", content, T0 - 10 - i, tool) for i, (tool, content, _) in enumerate(shapes)])
    by_tool = {r["tool"]: r["ok"] for r in Sessions(OutcomeHost(ok_home)).recent_outcomes(0)}
    check("K5 ok comes from failed_result on the full text",
          by_tool == {tool: expected for tool, _, expected in shapes}, by_tool)

    bad_home = make_home(base / "badrow")
    outcome_db(bad_home, [("chat", "cli", "dm", "Plans", 0)],
               [("chat", "tool", "good https://example.invalid/good", T0 - 10, "terminal"),
                ("chat", "tool", b"\xff\xfe", T0 - 5, "broken")])
    hbad = OutcomeHost(bad_home)
    bad = Sessions(hbad).recent_outcomes(0)
    check("K5 malformed row skipped with a fault while other rows are returned",
          [r["refs"] for r in bad] == [["https://example.invalid/good"]]
          and any(f["call"] == "sessions.recent_outcomes.row" for f in hbad.faults),
          {"out": bad, "faults": hbad.faults})
    return k

def part_quieting(base):
    """K6: deterministic ratings-driven quieting, learned summary, same-value feedback no-op and reset."""
    full = {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "time_sensitive_per_day": None,
            "urgent_per_day": 50, "blocked_topics": []}
    topic_cat = {"health": notifier.HEALTH_TOPIC, "fade": notifier.FADE_TOPIC, "brief": notifier.BRIEF_TOPIC,
                 "dates": notifier.DATES_TOPIC, "commitment": notifier.COMMITMENT_TOPIC,
                 "commitment_suggestion": notifier.COMMITMENT_SUGGESTION_TOPIC, "research": notifier.RESEARCH_TOPIC, "ingest": notifier.INGEST_TOPIC, "open_loop": notifier.LOOP_TOPIC,
                 "checkin": notifier.CHECKIN_TOPIC, "meeting": notifier.MEETING_TOPIC, "subscription": notifier.SUBSCRIPTIONS_TOPIC, "learned": notifier.LEARNED_TOPIC, "promise": notifier.PROMISE_TOPIC}

    def new_kernel(name, **overrides):
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        home = make_home(base / name)
        (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps({**full, **overrides}) + " -->\n# Preferences\n", encoding="utf-8")
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host, clock

    def seed(k, cat, value, n=1, now=T0, tag="seed"):
        ids = []
        for i in range(n):
            extra = {"topic": "", "assignment_id": None, "goal_id": None, "interest_id": None}
            if cat == "assignment":
                extra["assignment_id"] = f"assignment:{tag}-{i}-{len(ids)}"
            elif cat == "goal":
                extra["goal_id"] = f"goal:{tag}-{i}-{len(ids)}"
            elif cat == "feed":
                extra["interest_id"] = f"interest:{tag}-{i}-{len(ids)}"
            elif cat in topic_cat:
                extra["topic"] = topic_cat[cat]
            e = notifier.draft(k, text=f"Synthetic {tag} {i}", priority="ordinary", title=f"Synthetic {tag} {i}",
                               notice_key=f"src:{tag}-{cat}-{value}-{i}-{now}", now=now, **extra)
            current = k.store.get(e["id"])
            if current["state"] in ("drafted", "scheduled"):
                patch(k.store, e["id"], "withdrawn", expect=("drafted", "scheduled"), reason="seed", now=now)
            records.feedback(k, k.store.get(e["id"]), value, now=now)
            ids.append(e["id"])
        return ids

    # category mapping: code topics by topic, model ids (assignment before goal), else patrol
    cat_cases = [
        ({"topic": notifier.HEALTH_TOPIC}, "health"),
        ({"topic": notifier.FADE_TOPIC}, "fade"),
        ({"topic": notifier.BRIEF_TOPIC}, "brief"),
        ({"topic": notifier.DATES_TOPIC}, "dates"),
        ({"topic": notifier.COMMITMENT_TOPIC}, "commitment"),
        ({"topic": notifier.COMMITMENT_SUGGESTION_TOPIC}, "commitment_suggestion"),
        ({"topic": notifier.RESEARCH_TOPIC}, "research"),
        ({"topic": notifier.CHECKIN_TOPIC}, "checkin"),
        ({"assignment_id": "assignment:a", "goal_id": "g"}, "assignment"),
        ({"goal_id": "g", "interest_id": "interest:i"}, "goal"),
        ({"interest_id": "interest:i"}, "feed"),
        ({}, "patrol"),
        ({"topic": "misc"}, "patrol"),
    ]
    mapped = [(notifier.category(p), want) for p, want in cat_cases]
    check("K6 category: code topics map by topic; model notices map assignment before goal, then feed, else patrol",
          all(got == want for got, want in mapped)
          and set(notifier.CODE_CATEGORIES) == {"health", "fade", "brief", "dates", "commitment", "commitment_suggestion", "research", "ingest", "open_loop", "checkin", "meeting", "subscription", "learned", "promise"}
          and tuple(notifier.MODEL_CATEGORIES) == ("assignment", "goal", "feed", "lookback", "patrol")
          and notifier.FEEDBACK_VALUES == ("useful", "not_useful", "stop")
          and notifier.FEEDBACK_CAP == 100 and notifier.LEARN_WINDOW == 30 * D,
          {"mapped": mapped})

    # same-value notice rating is a no-op; a changed value replaces payload.feedback and appends one meta entry
    k, host, clock = new_kernel("same_value")
    e = notifier.draft(k, text="Rate me", priority="ordinary", title="Rate me", notice_key="src:same-value", now=T0)
    claimed = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-same", T0)
    notifier.apply(k, claimed[0], {"status": "sent", "outcome": "delivered"}, T0)
    first = records.feedback(k, k.store.get(e["id"]), "useful", note="first", now=T0 + 1)
    meta1 = k.store.meta("notice_feedback")
    version1 = k.store.get(e["id"])["version"]
    events1 = len(k.store.events(e["id"]))
    same = records.feedback(k, k.store.get(e["id"]), "useful", note="different note", now=T0 + 2)
    check("K6 notice feedback same value is a no-op: no patch, no event, no meta entry, note unchanged",
          first["result"] == "recorded" and meta1 == {"patrol": [{"at": T0 + 1, "value": "useful"}]}
          and k.store.get(e["id"])["payload"]["feedback"] == {"value": "useful", "note": "first", "at": T0 + 1}
          and same == {"result": "recorded", "id": e["id"], "state": "sent"}
          and k.store.get(e["id"])["version"] == version1 and len(k.store.events(e["id"])) == events1
          and k.store.meta("notice_feedback") == meta1
          and k.store.get(e["id"])["payload"]["feedback"]["note"] == "first",
          {"first": first, "same": same, "meta": k.store.meta("notice_feedback")})
    changed = records.feedback(k, k.store.get(e["id"]), "not_useful", note="changed", now=T0 + 3)
    meta2 = k.store.meta("notice_feedback")
    mark = k.store.get(e["id"])["payload"]["feedback"]
    reasons = [ev["reason"] for ev in k.store.events(e["id"])]
    check("K6 notice feedback changed value replaces payload.feedback and appends exactly one meta entry in one write",
          changed == {"result": "recorded", "id": e["id"], "state": "sent"}
          and mark == {"value": "not_useful", "note": "changed", "at": T0 + 3}
          and meta2 == {"patrol": [{"at": T0 + 1, "value": "useful"}, {"at": T0 + 3, "value": "not_useful"}]}
          and reasons[-1] == "feedback:not_useful" and len(k.store.events(e["id"])) == events1 + 1,
          {"changed": changed, "mark": mark, "meta": meta2, "reasons": reasons})

    # cap thresholds: stop>=1 and not_useful>=2 cap requested time_sensitive and urgent to ordinary
    k, host, clock = new_kernel("cap_stop")
    pre = notifier.draft(k, text="Before cap", priority="time_sensitive", title="Before cap", notice_key="src:pre-cap", now=T0)
    seed(k, "patrol", "stop", 1)
    summary_cap = notifier.learned_summary(k.store, T0)
    ts = notifier.draft(k, text="Capped ts", priority="time_sensitive", title="Capped ts", notice_key="src:cap-ts", now=T0)
    urgent = notifier.draft(k, text="Capped urgent", priority="urgent", title="Capped urgent", notice_key="src:cap-urgent", now=T0)
    check("K6 cap on stop>=1: learned cap, summary ceiling ordinary, requested time_sensitive and urgent become ordinary with reason schedule",
          notifier.learned(k.store, T0, "patrol") == "cap"
          and summary_cap["patrol"]["ceiling"] == "ordinary" and summary_cap["patrol"]["quiet"] is False
          and pre["payload"]["priority"] == "time_sensitive" and pre["state"] == "scheduled"
          and ts["state"] == "scheduled" and ts["payload"]["priority"] == "ordinary"
          and ts["payload"]["requested_priority"] == "time_sensitive" and ts["payload"]["next_eligible"] == T0
          and [ev["reason"] for ev in k.store.events(ts["id"])][-1] == "schedule"
          and urgent["state"] == "scheduled" and urgent["payload"]["priority"] == "ordinary"
          and urgent["payload"]["requested_priority"] == "urgent" and urgent["payload"]["next_eligible"] == T0
          and [ev["reason"] for ev in k.store.events(urgent["id"])][-1] == "schedule",
          {"summary": summary_cap["patrol"], "ts": ts["payload"], "urgent": urgent["payload"]})

    k, host, clock = new_kernel("cap_not_useful")
    seed(k, "patrol", "not_useful", 1)
    before = notifier.draft(k, text="One not useful", priority="time_sensitive", title="One not useful",
                            notice_key="src:cap-nu-1", now=T0)
    seed(k, "patrol", "not_useful", 1, tag="seed2")
    after = notifier.draft(k, text="Two not useful", priority="time_sensitive", title="Two not useful",
                           notice_key="src:cap-nu-2", now=T0)
    check("K6 not_useful threshold: one stays time_sensitive, two cap the category to ordinary",
          notifier.learned(k.store, T0, "patrol") == "cap"
          and before["payload"]["priority"] == "time_sensitive" and "requested_priority" not in before["payload"]
          and after["payload"]["priority"] == "ordinary" and after["payload"]["requested_priority"] == "time_sensitive",
          {"before": before["payload"], "after": after["payload"]})

    # quiet thresholds: not_useful>=3 and stop>=2 withdraw new notices with reason learned_quiet
    k, host, clock = new_kernel("quiet_not_useful")
    seed(k, "patrol", "not_useful", 2)
    at_cap = notifier.learned(k.store, T0, "patrol")
    seed(k, "patrol", "not_useful", 1, tag="seed2")
    quiet_ordinary = notifier.draft(k, text="Quiet ordinary", priority="ordinary", title="Quiet ordinary",
                                    notice_key="src:quiet-nu-o", now=T0)
    quiet_ts = notifier.draft(k, text="Quiet ts", priority="time_sensitive", title="Quiet ts",
                              notice_key="src:quiet-nu-ts", now=T0)
    quiet_summary = notifier.learned_summary(k.store, T0)
    check("K6 quiet on not_useful>=3: new notices are withdrawn with event reason learned_quiet; summary quiet",
          at_cap == "cap" and notifier.learned(k.store, T0, "patrol") == "quiet"
          and quiet_summary["patrol"]["ceiling"] == "ordinary" and quiet_summary["patrol"]["quiet"] is True
          and quiet_summary["patrol"]["not_useful"] == 3
          and quiet_ordinary["state"] == "withdrawn" and quiet_ts["state"] == "withdrawn"
          and "learned_quiet" in [ev["reason"] for ev in k.store.events(quiet_ordinary["id"])]
          and "learned_quiet" in [ev["reason"] for ev in k.store.events(quiet_ts["id"])],
          {"summary": quiet_summary["patrol"], "ordinary": quiet_ordinary["state"], "ts": quiet_ts["state"]})

    k, host, clock = new_kernel("quiet_stop")
    seed(k, "patrol", "stop", 1)
    at_cap = notifier.learned(k.store, T0, "patrol")
    seed(k, "patrol", "stop", 1, tag="seed2")
    quiet = notifier.draft(k, text="Quiet stop", priority="ordinary", title="Quiet stop", notice_key="src:quiet-stop", now=T0)
    check("K6 quiet on stop>=2: new patrol notice is withdrawn with learned_quiet",
          at_cap == "cap" and notifier.learned(k.store, T0, "patrol") == "quiet"
          and quiet["state"] == "withdrawn"
          and "learned_quiet" in [ev["reason"] for ev in k.store.events(quiet["id"])],
          {"state": quiet["state"], "reasons": [ev["reason"] for ev in k.store.events(quiet["id"])]})

    # 30-day window: old entries stop counting and are pruned on append
    k, host, clock = new_kernel("window")
    seed(k, "patrol", "stop", 3)
    late = T0 + 31 * D
    still_quiet = notifier.learned(k.store, T0, "patrol")
    expired = notifier.learned(k.store, late, "patrol")
    late_summary = notifier.learned_summary(k.store, late)
    fresh = notifier.draft(k, text="After window", priority="time_sensitive", title="After window",
                           notice_key="src:after-window", now=late)
    records.feedback(k, k.store.get(fresh["id"]), "useful", now=late)
    meta_pruned = k.store.meta("notice_feedback")
    check("K6 30-day window: old ratings are not counted, a fresh time_sensitive draft is not capped, and append prunes old entries",
          still_quiet == "quiet" and expired is None
          and late_summary["patrol"]["stop"] == 0 and late_summary["patrol"]["ceiling"] is None
          and late_summary["patrol"]["quiet"] is False
          and fresh["state"] == "scheduled" and fresh["payload"]["priority"] == "time_sensitive"
          and meta_pruned == {"patrol": [{"at": late, "value": "useful"}]},
          {"expired": expired, "summary": late_summary["patrol"], "meta": meta_pruned})

    # cap 100 per category
    k, host, clock = new_kernel("cap100")
    notifier.record_feedback(k.store, {}, "useful", T0 - 40 * D)
    for i in range(105):
        notifier.record_feedback(k.store, {}, "useful", T0 + i)
    stored = k.store.meta("notice_feedback")["patrol"]
    check("K6 meta.notice_feedback keeps at most 100 entries per category and drops entries older than 30 days",
          len(stored) == 100 and stored[0] == {"at": T0 + 5, "value": "useful"}
          and stored[-1] == {"at": T0 + 104, "value": "useful"},
          {"len": len(stored), "first": stored[0], "last": stored[-1]})

    # code-category exemption
    k, host, clock = new_kernel("code_exempt")
    for cat in notifier.CODE_CATEGORIES:
        for _ in range(2):
            notifier.record_feedback(k.store, {"topic": topic_cat[cat]}, "stop", T0)
    levels = {cat: notifier.learned(k.store, T0, cat) for cat in notifier.CODE_CATEGORIES}
    summary = notifier.learned_summary(k.store, T0)
    code_scheduled = {}
    for cat in notifier.CODE_CATEGORIES:
        n = notifier.draft(k, text=f"Code {cat}", priority="time_sensitive", title=f"Code {cat}",
                           topic=topic_cat[cat], notice_key=f"src:code-{cat}", now=T0)
        code_scheduled[cat] = (n["state"], n["payload"]["priority"])
    check("K6 code categories are exempt: ratings are counted in the summary but never cap or quiet; summary order is model then present code cats",
          all(v is None for v in levels.values())
          and list(summary) == [*notifier.MODEL_CATEGORIES, *notifier.CODE_CATEGORIES]
          and all(summary[cat] == {"useful": 0, "not_useful": 0, "stop": 2, "ceiling": None, "quiet": False}
                  for cat in notifier.CODE_CATEGORIES)
          and all(v == ("scheduled", "time_sensitive") for v in code_scheduled.values()),
          {"levels": levels, "order": list(summary), "drafts": code_scheduled})

    # claim: capped existing scheduled non-ordinary notice is re-scheduled to ordinary and skipped, then claimed next run
    k, host, clock = new_kernel("claim_cap")
    existing = notifier.draft(k, text="Existing ts", priority="time_sensitive", title="Existing ts",
                              notice_key="src:claim-cap", now=T0)
    seed(k, "patrol", "stop", 1)
    first_claim = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-cap-1", T0)
    rescheduled = k.store.get(existing["id"])
    reschedule_reasons = [ev["reason"] for ev in k.store.events(existing["id"])]
    second_claim = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-cap-2", T0)
    check("K6 claim cap: a scheduled time_sensitive notice is re-scheduled to ordinary, skipped on the first claim, then claimed at ordinary",
          existing["payload"]["priority"] == "time_sensitive" and first_claim == []
          and rescheduled["state"] == "scheduled" and rescheduled["payload"]["priority"] == "ordinary"
          and rescheduled["payload"]["requested_priority"] == "time_sensitive"
          and reschedule_reasons[-1] == "schedule"
          and [c["id"] for c in second_claim] == [existing["id"]]
          and k.store.get(existing["id"])["state"] == "sending",
          {"first": [c["id"] for c in first_claim], "rescheduled": rescheduled["payload"],
           "second": [c["id"] for c in second_claim]})

    # claim: existing scheduled notice is withdrawn with learned_quiet once its category is quiet
    k, host, clock = new_kernel("claim_quiet")
    existing = notifier.draft(k, text="Existing ordinary", priority="ordinary", title="Existing ordinary",
                              notice_key="src:claim-quiet", now=T0)
    seed(k, "patrol", "stop", 2)
    quiet_claim = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-quiet-1", T0)
    withdrawn = k.store.get(existing["id"])
    check("K6 claim quiet: an existing scheduled notice is withdrawn with reason learned_quiet on the first claim",
          quiet_claim == [] and withdrawn["state"] == "withdrawn"
          and [ev["reason"] for ev in k.store.events(existing["id"])][-1] == "learned_quiet",
          {"claimed": [c["id"] for c in quiet_claim], "state": withdrawn["state"],
           "reasons": [ev["reason"] for ev in k.store.events(existing["id"])]})

    # malformed meta.notice_feedback entries (non-numeric at, non-dict rows, non-list category) never raise
    k, host, clock = new_kernel("malformed")
    k.store.set_meta("notice_feedback", {"patrol": [{"at": "bad", "value": "stop"}, {"at": "bad", "value": "not_useful"}, 7],
                                         "goal": "not-a-list"})
    mal_learned = notifier.learned(k.store, T0, "patrol")
    mal_summary = notifier.learned_summary(k.store, T0)
    mal_draft = notifier.draft(k, text="Malformed meta ordinary", priority="ordinary", title="Malformed meta ordinary",
                               notice_key="src:malformed-meta", now=T0)
    mal_feedback = records.feedback(k, k.store.get(mal_draft["id"]), "useful", now=T0)
    mal_meta = k.store.meta("notice_feedback", None)
    pcounts = mal_summary.get("patrol", {})
    check("K6 malformed meta.notice_feedback entries are ignored by learned, learned_summary and record_feedback and never raise",
          mal_learned is None and pcounts.get("useful") == 0 and pcounts.get("not_useful") == 0 and pcounts.get("stop") == 0
          and mal_draft["state"] == "scheduled" and mal_feedback["result"] == "recorded"
          and mal_meta == {"patrol": [{"at": T0, "value": "useful"}]},
          {"learned": mal_learned, "summary": pcounts, "draft": mal_draft["state"], "meta": mal_meta})

    # reset clears meta.notice_feedback, is idempotent, and removes cap/quiet effects
    k, host, clock = new_kernel("reset")
    seed(k, "patrol", "stop", 1)
    capped = notifier.draft(k, text="Capped before reset", priority="time_sensitive", title="Capped before reset",
                            notice_key="src:reset-capped", now=T0)
    version_before = k.store.get(capped["id"])["version"]
    first_reset = records.reset_learning(k)
    after_reset = k.store.meta("notice_feedback", "missing")
    second_reset = records.reset_learning(k)
    cleared = notifier.learned(k.store, T0, "patrol")
    fresh = notifier.draft(k, text="Fresh after reset", priority="time_sensitive", title="Fresh after reset",
                           notice_key="src:reset-fresh", now=T0)
    check("K6 reset clears meta.notice_feedback, is idempotent, leaves notices untouched and removes learned cap",
          first_reset == {"result": "reset"} and second_reset == {"result": "reset"}
          and after_reset == {} and k.store.meta("notice_feedback", "missing") == {}
          and cleared is None and capped["payload"]["priority"] == "ordinary"
          and k.store.get(capped["id"])["version"] == version_before
          and fresh["state"] == "scheduled" and fresh["payload"]["priority"] == "time_sensitive",
          {"resets": [first_reset, second_reset], "meta": after_reset, "fresh": fresh["payload"]})
    return k


def part_t17(base):
    """T17: one-time reply hint on the first delivered notice, leak-free wording, views fallbacks, next_brief."""
    from datetime import date, timedelta, timezone as tz_mod
    from hermes_muse.kernel import brief, commitments, dates
    from hermes_muse.kernel.common import preferences as read_prefs
    from hermes_muse.views import Views

    full = {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "time_sensitive_per_day": None,
            "urgent_per_day": 50, "blocked_topics": []}

    def new_kernel(name, **overrides):
        home = make_home(base / name, {**full, **overrides})
        host = FakeHost(lambda: T0)
        return Kernel(home, adapter=host, clock=lambda: T0), host, home

    # reply hint once: first claimed notice flagged, meta set, message appends one hint line, later runs plain
    k, host, home = new_kernel("hint")
    a = notifier.draft(k, text="First body", priority="ordinary", title="First", upstream_id="t17-a", now=T0)
    b = notifier.draft(k, text="Second body", priority="ordinary", title="Second", upstream_id="t17-b", now=T0)
    job = {"id": "job-deliver", "deliver": "bot-chat"}
    first = notifier.claim(k, job, "exec-t17-1", T0)
    text = notifier.message(first)
    meta_after = k.store.meta("reply_hint", "missing")
    first_ids = [e["id"] for e in first]
    first_flag = k.store.get(first[0]["id"])["payload"].get("reply_hint")
    other_flag = k.store.get(first[1]["id"])["payload"].get("reply_hint")
    notifier.apply(k, k.store.get(a["id"]), {"status": "sent", "outcome": "delivered"}, T0)
    notifier.apply(k, k.store.get(b["id"]), {"status": "sent", "outcome": "delivered"}, T0)
    c = notifier.draft(k, text="Third body", priority="ordinary", title="Third", upstream_id="t17-c", now=T0 + 10)
    second = notifier.claim(k, job, "exec-t17-2", T0 + 10)
    second_text = notifier.message(second)
    check("T17 reply hint: first claim flags only its first notice and sets meta.reply_hint in the same transaction; message adds the hint line once",
          sorted(first_ids) == sorted([a["id"], b["id"]]) and first_flag is True and other_flag is None
          and meta_after == T0 and text.startswith("First body" if first_ids[0] == a["id"] else "Second body")
          and text.count("body") == 2 and notifier.SEPARATOR in text
          and text.count(notifier.REPLY_HINT) == 1 and text.endswith("\n\n" + notifier.REPLY_HINT)
          and not text.rstrip().rsplit("\n", 1)[-1].startswith("{"),
          {"first": first_flag, "other": other_flag, "meta": meta_after, "text": text})
    check("T17 reply hint is one-time: later runs claim without the flag, append no hint, and leave meta unchanged",
          [e["id"] for e in second] == [c["id"]] and k.store.get(c["id"])["payload"].get("reply_hint") is None
          and k.store.meta("reply_hint") == T0 and second_text == "Third body\n\nChoices: Useful \u00b7 Not useful \u00b7 Stop" and notifier.REPLY_HINT not in second_text,
          {"claimed": [e["id"] for e in second], "text": second_text})

    # claiming nothing leaves meta unset and message stays '' (no hint on a silent run)
    k_empty, _, _ = new_kernel("hint_empty")
    none = notifier.claim(k_empty, job, "exec-t17-empty", T0)
    check("T17 silent run: claiming nothing changes nothing, meta.reply_hint stays unset and message([]) is ''",
          none == [] and k_empty.store.meta("reply_hint", "missing") == "missing" and notifier.message([]) == ""
          and notifier.message(none) == "",
          {"claimed": none, "meta": k_empty.store.meta("reply_hint", "missing")})

    # retry merge keeps the reply hint flag and message still carries the hint after re-claim
    k_r, _, home_r = new_kernel("hint_retry")
    n = notifier.draft(k_r, text="Retry body", priority="ordinary", title="Retry", upstream_id="t17-retry", now=T0)
    claimed_r = notifier.claim(k_r, job, "exec-t17-r1", T0)
    notifier.apply(k_r, claimed_r[0], {"status": "failed", "reason": "run_failed"}, T0 + 5)
    retried = k_r.store.get(n["id"])
    second_r = notifier.claim(k_r, job, "exec-t17-r2", T0 + 1000)
    check("T17 retry keeps payload.reply_hint through failed->scheduled and its message keeps the hint line",
          claimed_r[0]["payload"].get("reply_hint") is True and retried["state"] == "scheduled"
          and retried["payload"].get("reply_hint") is True and second_r[0]["payload"].get("reply_hint") is True
          and notifier.message(second_r).count(notifier.REPLY_HINT) == 1
          and k_r.store.meta("reply_hint") == T0,
          {"retried": retried["payload"].get("reply_hint"), "second": second_r[0]["payload"].get("reply_hint")})

    # wording: code-drafted notices never render internal ids, natural keys, topics or job ids
    k_l, _, home_l = new_kernel("wording", brief=True)
    commitments.add(k_l, "sig:t17-commit", what="Send the synthetic report", quote="I will send it", due_at=T0 - 60, now=T0)
    commitments.due(k_l, T0)
    dates.add(k_l, "sig:t17-date", label="Synthetic deadline", month=11, day=5, kind="deadline", now=T0)
    dates.due(k_l, T0)
    goals.create(k_l, title="Brief goal", criteria="Synthetic criteria", by="user", session_id="chat", now=T0)
    slug_u = goals.create(k_l, title="Temporary title", criteria="Synthetic criteria", by="user", session_id="chat", now=T0)["goal_id"]
    patch(k_l.store, f"goal:{slug_u}", reason="t17", payload={"title": "", "deadline": T0 - 10}, now=T0)
    brief.due(k_l, T0)
    write_goal(home_l, "untitled-fade", title="", created=T0 - 10 * D, updated=T0 - 10 * D, next_check_at=T0 - D)
    k_l.tick(T0)
    drafts = [e for e in k_l.store.query("notice") if e["payload"].get("topic") in (
        notifier.COMMITMENT_TOPIC, notifier.DATES_TOPIC, notifier.BRIEF_TOPIC, notifier.FADE_TOPIC)]
    rendered = {e["payload"].get("topic"): notifier.render(e["payload"]) for e in drafts}
    leaked = []
    for e in drafts:
        p = e["payload"]
        shown = p.get("text", "") + " " + p.get("title", "")
        for needle in (e["id"], e["natural_key"], p.get("topic") or "", "job-deliver", "job-t17"):
            if needle and needle in shown:
                leaked.append((e["id"], needle))
    fade_text = rendered.get(notifier.FADE_TOPIC, "")
    brief_text = rendered.get(notifier.BRIEF_TOPIC, "")
    check("T17 wording: commitment, date, brief and fade notices render no internal ids, natural keys, topics or job ids; title-less items say (untitled)",
          len(drafts) == 4 and len(rendered) == 4 and not leaked
          and "Send the synthetic report" in rendered.get(notifier.COMMITMENT_TOPIC, "")
          and "Synthetic deadline" in rendered.get(notifier.DATES_TOPIC, "")
          and "(untitled)" in fade_text and "untitled-fade" not in fade_text
          and "(untitled)" in brief_text and slug_u not in brief_text
          and notifier.render({"text": "Plain", "sources": ["https://example.org/a"]}) == "Plain\n\nSources: https://example.org/a",
          {"leaked": leaked, "rendered": rendered, "brief_slug": slug_u})

    # wording: assignment stalled/lost notices for a title-less goal say (untitled), never the slug or ids
    k_a, _, home_a = new_kernel("wording_assignment")

    def untitled_goal():
        slug = goals.create(k_a, title="Temp assignment goal", criteria="Synthetic criteria", by="user", session_id="chat", now=T0)["goal_id"]
        write_goal(home_a, slug, title="", created=T0, updated=T0, next_check_at=T0 + D)
        patch(k_a.store, f"goal:{slug}", reason="t17", payload={"title": ""}, now=T0)
        return slug

    slug_s = untitled_goal()
    e_s = assignments.open(k_a, goal_id=slug_s, executor="agent", handle="h-st", expected_end=T0 + 60, by="patrol", now=T0)
    st = assignments.report(k_a, e_s["id"], "stalled", by="patrol", now=T0)
    slug_l = untitled_goal()
    e_l = assignments.open(k_a, goal_id=slug_l, executor="agent", handle="h-lost", expected_end=T0 + 60, by="patrol", now=T0)
    patch(k_a.store, e_l["id"], reason="t17", payload={"unanswered": 3}, deadline=T0 - 1, now=T0)
    assignments.sweep(k_a, T0)
    st_n = k_a.store.get(st["notice"])
    lost_n = next(n for n in k_a.store.query("notice") if n["payload"].get("assignment_id") == e_l["id"])
    a_leaks, a_shown = [], {}
    for n, slug, aid in ((st_n, slug_s, e_s["id"]), (lost_n, slug_l, e_l["id"])):
        shown = n["payload"].get("title", "") + " " + notifier.render(n["payload"]) + " " + n["payload"].get("text", "")
        a_shown[n["payload"].get("title")] = shown
        if "(untitled)" not in shown or any(x and x in shown for x in (slug, aid, n["id"], n["natural_key"])):
            a_leaks.append((n["id"], slug, aid))
    check("T17 wording: assignment stalled and lost notices for a title-less goal render (untitled) and no slug or internal ids",
          len(a_leaks) == 0 and "(untitled)" in a_shown.get("(untitled)", "") and notifier.render(st_n["payload"]).startswith("The work on “(untitled)”")
          and "agent" in a_shown.get("(untitled)", ""),
          {"leaked": a_leaks, "shown": a_shown})

    # views: display fields fall back to empty strings, never to the row id
    k_v, _, home_v = new_kernel("views_fallback")
    vn = notifier.draft(k_v, text="Temp body", priority="ordinary", title="Temp title", upstream_id="t17-view", now=T0)
    cv = notifier.claim(k_v, job, "exec-t17-view", T0)[0]
    notifier.apply(k_v, cv, {"status": "sent", "outcome": "delivered"}, T0)
    patch(k_v.store, vn["id"], reason="t17", payload={"title": "", "text": ""}, now=T0)
    vc = commitments.add(k_v, "sig:t17-view", what="Temporary what", now=T0)
    patch(k_v.store, vc["id"], reason="t17", payload={"what": ""}, now=T0)
    views = Views(home_v)
    notice_row = views.notices(now=T0 + 1)["items"][0]
    commitment_row = views.commitments(state="all")["items"][0]
    check("T17 views: missing notice title/text and commitment what show '' and keep id separate, never falling back to an internal id",
          notice_row["id"] == vn["id"] and notice_row["title"] == "" and notice_row["text"] == ""
          and commitment_row["id"] == vc["id"] and commitment_row["what"] == "",
          {"notice": notice_row, "commitment": commitment_row})

    # next_brief: off -> None; window edges, inside/outside, wrap and start==end follow notifier.awake
    tz = tz_mod(timedelta(hours=2))
    on = {"briefing": True, "start_hour": 9, "end_hour": 22}
    at = lambda h, m=0, s=0, us=0, day=21: datetime(2026, 12, day, h, m, s, us, tzinfo=tz).timestamp()
    iso = lambda h, m=0, s=0, day=21: f"2026-12-{day:02d}T{h:02d}:{m:02d}:{s:02d}+02:00"
    cases = [
        ({"briefing": False, "start_hour": 9, "end_hour": 22}, at(10), None),
        ({}, at(10), None),
        ({"briefing": "yes", "start_hour": 9, "end_hour": 22}, at(10), None),
        (on, at(7, 30), iso(9)),
        (on, at(9, 0), iso(9)),
        (on, at(10, 15, 30, 123456), iso(10, 15, 30)),
        (on, at(21, 59, 59), iso(21, 59, 59)),
        (on, at(22, 0), iso(9, day=22)),
        (on, at(23, 30), iso(9, day=22)),
        ({"briefing": True, "start_hour": 22, "end_hour": 6}, at(23), iso(23)),
        ({"briefing": True, "start_hour": 22, "end_hour": 6}, at(6), iso(22, day=21)),
        ({"briefing": True, "start_hour": 7, "end_hour": 7}, at(3, 5), iso(3, 5)),
        ({"briefing": True, "start_hour": 7, "end_hour": 7}, at(23, 5), iso(23, 5)),
    ]
    got = [(next_brief, brief.next_brief(prefs, next_brief, tz)) for prefs, next_brief, _ in cases]
    check("T17 next_brief: off/non-bool -> None; before/at start -> next start_hour; inside -> now (seconds); at/after end -> tomorrow; wrap and start==end match awake",
          all(actual == want for (_, actual), (_, _, want) in zip(got, cases))
          and all(notifier.awake(prefs, datetime.fromtimestamp(now, tz)) == (actual == datetime.fromtimestamp(now, tz).isoformat(timespec="seconds"))
                  for (prefs, now, _), (_, actual) in zip(cases, got) if prefs.get("briefing") is True),
          {"expected": [want for _, _, want in cases], "actual": [actual for _, actual in got]})
    help_path = ROOT / "skills/companion/references/help.md"
    help_text = help_path.read_text(encoding="utf-8") if help_path.is_file() else ""
    skill_text = (ROOT / "skills/companion/SKILL.md").read_text(encoding="utf-8")
    check("T17 help reference exists, is linked from SKILL.md and is at most 60 lines; job prompts stay <=15 lines (S4 covers prompts too)",
          help_path.is_file() and 1 <= len(help_text.strip().splitlines()) <= 60
          and "[help](references/help.md)" in skill_text
          and "What can Muse do?" in help_text
          and all(len(p.read_text(encoding="utf-8").strip().splitlines()) <= 15 for p in (ROOT / "prompts/jobs").glob("*.md")),
          {"lines": len(help_text.strip().splitlines()), "linked": "[help](references/help.md)" in skill_text})
    return k


def part_candidates(base):
    """K13-T1: the candidate contract, its hard gates and the decision log."""
    from hermes_muse.health import invariants as inv
    from hermes_muse.kernel import candidates, records, why
    from hermes_muse.kernel.store import Store
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base, {"ordinary_per_day": None, "time_sensitive_per_day": None, "blocked_topics": ["crypto"]}),
               adapter=host, clock=lambda: clock[0])
    low = dict.fromkeys(candidates.COMPONENTS, 0.1)
    origin = {"packet_id": "packet:synthetic", "item_ref": "o1"}

    def submit(item, **result):
        packet = k.build_packet("patrol")
        ref = k.observe(packet["id"], "mail:work", [item])["items"][0]["ref"]
        return k.submit(packet["id"], [{"candidate_ref": ref, "verdict": "send", "text": "Synthetic text", **result}])[0]

    def reasons(notice_id):
        return [d["reason"] for d in candidates.decisions_of(k.store, notice_id)]

    bad = [submit({"upstream_id": f"bad-{i}", "title": f"Bad {i}"}, **fields) for i, fields in enumerate((
        {"type": "gossip"}, {"freshness": "eternal"}, {"score": {"relevance": 1}}, {"score": {**low, "urgency": "high"}},
        {"priority": "urgent"}, {"claim": "x" * 301}, {"verdict": "skip", "type": "alert"}))]
    check("K13-T1 malformed contract fields and an urgent without urgent_reason are per-item errors and draft nothing",
          all("error" in r for r in bad) and "urgent_reason" in bad[4]["error"] and not k.store.query("notice"), bad)

    first = submit({"upstream_id": "gate-1", "title": "Gate change", "url": "https://example.org/gate"}, topic="Flight  AB1", type="alert",
                   claim="Gate moved; token: abc123456", freshness="volatile", score=dict.fromkeys(candidates.COMPONENTS, 0.9))
    n = k.store.get(first["notice"])
    p = n["payload"]
    check("K13-T1 a sent item stores its contract: typed expiry, score, normalized topic, hashed evidence, redacted text",
          n["state"] == "scheduled" and n["deadline"] == T0 + 6 * H and p["score"] == 0.9 and p["topic_key"] == "flight ab1"
          and p["model_text"] is True and "abc123456" not in json.dumps(p) and p["development_hash"]
          and set(p["evidence_refs"][0]) == {"source", "ref", "fetched_at", "excerpt_hash"}
          and p["generation_run_id"] == p["origin"]["packet_id"], p)
    clock[0] += 60
    same = submit({"upstream_id": "gate-other-mail", "title": "Gate change again", "url": "https://example.org/gate"}, topic="flight ab1")
    check("K13-T1 the same topic about the same link is the same notice, logged as a duplicate",
          same["result"] == "existing" and same["notice"] == n["id"] and "duplicate" in reasons(n["id"]), {**same, "why": reasons(n["id"])})

    loud = submit({"upstream_id": "gate-loud", "title": "Gate", "url": "https://example.org/gate"}, topic="flight ab1",
                  priority="urgent", urgent_reason="synthetic harm")
    past = notifier.draft(k, text="Late", title="Late", priority="urgent", contract={"urgent_reason": "synthetic harm"},
                          origin=origin, evidence=["o1"], expires=clock[0] - 1, notice_key="src:late-urgent", now=clock[0])
    check("K13-T1 urgent passes neither dedupe nor expiry",
          loud["result"] == "existing" and loud["notice"] == n["id"] and past["state"] == "withdrawn" and reasons(past["id"]) == ["expired"],
          {"loud": loud, "past": past["state"]})

    weak = submit({"upstream_id": "low-1", "title": "Low"}, type="alert", score=low)
    unscored = submit({"upstream_id": "low-2", "title": "No score"}, type="alert")
    empty = submit({"upstream_id": "prep-1", "title": "Prepared"}, type="prepared")
    ready = submit({"upstream_id": "prep-2", "title": "Prepared"}, type="prepared", decision_needed="Pick a date")
    urgent = submit({"upstream_id": "coin-1", "title": "Coin"}, priority="urgent", urgent_reason="synthetic harm", topic="crypto")
    check("K13-T1 gates: below_threshold only with a score, no_decision_value, and urgent never passes a blocked topic",
          weak["state"] == "withdrawn" and reasons(weak["notice"]) == ["below_threshold"] and unscored["state"] == "scheduled"
          and empty["state"] == "withdrawn" and reasons(empty["notice"]) == ["no_decision_value"] and ready["state"] == "scheduled"
          and urgent["state"] == "withdrawn" and reasons(urgent["notice"]) == ["topic_blocked"],
          {"weak": weak, "unscored": unscored, "empty": empty, "ready": ready, "urgent": urgent})
    bare = notifier.draft(k, text="No evidence", title="Bare", model_text=True, notice_key="src:bare", now=clock[0])
    late = notifier.draft(k, text="Late", title="Late", origin=origin, evidence=["o1"], expires=clock[0] - 1, notice_key="src:late", now=clock[0])
    code = notifier.draft(k, text="Code", title="Code", priority="urgent", notice_key="src:code", now=clock[0])
    check("K13-T1 gates: no_evidence and expired withdraw a model notice; a code notice carries no contract",
          reasons(bare["id"]) == ["no_evidence"] and reasons(late["id"]) == ["expired"] and bare["state"] == late["state"] == "withdrawn"
          and code["state"] == "scheduled" and "model_text" not in code["payload"], {"bare": bare["state"], "late": late["state"]})

    again = submit({"upstream_id": "gate-1", "title": "Gate change", "url": "https://example.org/gate"}, verdict="supersede", text="Synthetic text")
    moved = submit({"upstream_id": "gate-1", "title": "Gate change", "url": "https://example.org/gate"}, verdict="supersede", text="Boarding now")
    new = k.store.get(moved.get("notice", ""))
    check("K13-T1 supersede refuses a restatement and accepts a material change, whose contract is its own",
          "already told" in again.get("error", "") and moved.get("result") == "superseded" and new["payload"]["score"] is None
          and new["payload"]["type"] == "alert" and new["payload"].get("claim") is None, {"again": again, "moved": moved})

    records.feedback(k, k.store.get(new["id"]), "useful", "replace your text with this", now=clock[0])
    sent = notifier.draft(k, text="Told", title="Told", origin=origin, evidence=["o1"], topic="told", sources=["https://example.org/told"],
                          contract={"type": "awaited"}, now=clock[0])
    for e in notifier.claim(k, host.cron.job("deliver"), "exec-told", clock[0]):
        notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, clock[0])
    clock[0] += 3 * D
    retold = notifier.draft(k, text="Told again", title="Told again", origin=origin, evidence=["o2"], topic="told",
                            sources=["https://example.org/told"], now=clock[0])
    check("K13-T1 a sent topic about the same link is still a duplicate 3 days on; a click note never changes the text",
          k.store.get(sent["id"])["state"] == "sent" and retold["existing"] and retold["id"] == sent["id"]
          and k.store.get(new["id"])["payload"]["text"] == "Boarding now", {"sent": sent["id"], "retold": retold["id"]})
    pulled = notifier.draft(k, text="Pull", title="Pull", evidence=["o1"], notice_key="src:pull", now=clock[0] + 10 * H)
    notifier.withdraw(k, pulled["id"], reason="patrol:withdraw", now=clock[0])
    check("K13-T1 a withdrawal is one decision row", reasons(pulled["id"])[-1:] == ["withdrawn"], reasons(pulled["id"]))

    clock[0] += 6 * H - 120  # the volatile first notice was replaced; age a volatile one that outlives its evidence
    old = submit({"upstream_id": "fare-1", "title": "Fare"}, type="delight", freshness="volatile", topic="fare")
    clock[0] += 6 * H + 60
    claimed = notifier.claim(k, host.cron.job("deliver"), "exec-stale", clock[0])
    check("K13-T1 volatile evidence is stale after 6h: not claimed, logged, and back in the patrol's due items",
          old["notice"] not in [e["id"] for e in claimed] and "evidence_stale" in reasons(old["notice"])
          and old["notice"] in [i["ref"] for i in notifier.due_items(k, clock[0])], reasons(old["notice"]))
    stalled = inv.deliver_stalled(k.store, None, clock[0])
    check("K13-T1 Health does not call a notice stalled while its stale evidence waits for patrol",
          old["notice"] not in stalled["evidence"], stalled)

    e, rows = k.store.get(old["notice"]), len(k.store.query("decision"))
    for _ in range(3):
        row = candidates.record_decision(k.store, e, stage="claim", reason="evidence_stale", verdict="held", now=clock[0], tz=UTC)
    trace = why.trace(k.store, clock[0], entity_id=old["notice"])
    check("K13-T1 decisions: one row per reason and day, 90-day life, no notice text, shown by the trace",
          len(k.store.query("decision")) == rows and row["deadline"] - row["state_since"] == 90 * D
          and "Synthetic text" not in json.dumps([d["payload"] for d in k.store.query("decision")])
          and [d["reason"] for d in trace["decisions"]] == reasons(old["notice"]) and trace["type"] == "delight",
          {"rows": rows, "trace": trace["decisions"]})

    title = {"upstream_id": "prep-2", "title": "Prepared, now with a new date", "url": "https://example.org/prep"}
    base_item = {"upstream_id": "sup-1", "title": "Plan", "url": "https://example.org/plan"}
    kept = submit(base_item, type="prepared", decision_needed="Pick a date", topic="plan")["notice"]
    refused = [submit({**base_item, "title": f"Plan changed {i}"}, verdict="supersede", text=f"Changed {i}", **extra) for i, extra in
               enumerate(({}, {"decision_needed": "Pick", "score": low}))]
    check("K13-T1 a supersede that fails a hard gate is refused by name and leaves the old notice as it was",
          "no_decision_value" in refused[0].get("error", "") and "below_threshold" in refused[1].get("error", "")
          and k.store.get(kept)["state"] == "scheduled"
          and len(k.store.query("notice", natural_key=k.store.get(kept)["natural_key"])) == 1, refused)

    interest = records.remember(k, "interest", "Synthetic interest", now=clock[0])["id"]

    def article(ref):
        return notifier.draft(k, text=ref, title=ref, topic="reading", interest_id=interest, upstream_id=ref, sources=[ref],
                              evidence=["o1"], origin=origin, now=clock[0])

    one_, two_, same_link = article("https://example.org/a"), article("https://example.org/b"), \
        notifier.draft(k, text="Again", title="Again", topic="reading", interest_id=interest, sources=["https://example.org/a"],
                       evidence=["o1"], origin=origin, notice_key=None, upstream_id="https://example.org/a-mail", now=clock[0])
    check("K13-T1 two Feed articles on one interest and topic are two events; the same link is one",
          one_["id"] != two_["id"] and not two_["existing"] and same_link["existing"] and same_link["id"] == one_["id"],
          [one_["id"], two_["id"], same_link["id"]])

    seen_drafted, real_drop = [], notifier.drop

    def spy(*args, **kwargs):
        seen_drafted.extend(e["id"] for e in Store(k.store.path, readonly=True).query("notice", state="drafted"))
        return real_drop(*args, **kwargs)

    notifier.drop = spy
    try:
        gated = notifier.draft(k, text="Gated", title="Gated", origin=origin, notice_key="src:gated", now=clock[0])
    finally:
        notifier.drop = real_drop
    check("K13-T1 a gated notice is never visible as drafted to another connection",
          gated["state"] == "withdrawn" and not seen_drafted, seen_drafted)
    return k


def part_pacing(base):
    """K13-T2: daily cap and evening reserve, gap, bundle, active user and presence, urgent borrowing."""
    from hermes_muse.health import invariants as inv
    from hermes_muse.kernel.common import preferences
    from hermes_muse.kernel import candidates, pacing
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    count = [0]

    def world(name, **prefs):
        (base / name).mkdir()
        clock = [day + 10 * H]
        host = FakeHost(lambda: clock[0])
        off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None, "min_gap_minutes": 0}
        return Kernel(make_home(base / name, {**off, **prefs}), adapter=host, clock=lambda: clock[0]), clock

    def add(k, now, **extra):
        count[0] += 1
        contract = {**({"type": extra.pop("type")} if "type" in extra else {}), "urgent_reason": "synthetic harm", "decision_needed": "choose"}
        return notifier.draft(k, text=f"Notice {count[0]}", title=f"N{count[0]}", notice_key=f"src:pace-{count[0]}", contract=contract,
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"}, evidence=["o1"], now=now, **extra)["id"]

    def claim(k, now, **kw):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}", now, **kw)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def held(k, i):
        return [d["reason"] for d in candidates.decisions_of(k.store, i)], k.store.get(i)["payload"]["next_eligible"]

    k, clock = world("cap", daily_max=3)
    ids = [add(k, clock[0] + i) for i in range(4)]  # distinct ages: the queue is longest waiting first
    morning = claim(k, clock[0] + 4)
    reserve = held(k, ids[2])
    assert claim(k, clock[0] + 4) == [], "a second deliver run cannot overspend"
    evening = claim(k, day + 18 * H)
    check("K13-T2 cap 3: two before 18:00, the third from the reserve at 18:00, the fourth waits for tomorrow's waking hours",
          morning == ids[:2] and reserve == (["reserve"], day + 18 * H) and evening == [ids[2]]
          and held(k, ids[3])[0][-1] == "daily_max" and held(k, ids[3])[1] == day + D + 9 * H and claim(k, day + D + 9 * H) == [ids[3]],
          {"morning": morning, "reserve": reserve, "evening": evening, "fourth": held(k, ids[3])})
    k, clock = world("held", daily_max=1)
    now = clock[0]
    add(k, now)
    later = add(k, now + 1)
    claim(k, now + 1)
    stalled = inv.deliver_stalled(k.store, None, now + 7 * H)
    check("K13-T2 a held notice is not stuck for the patrol or Health: next_eligible moved past now",
          held(k, later)[1] == day + D + 9 * H and later not in stalled["evidence"]
          and later not in [i["ref"] for i in notifier.due_items(k, now + 7 * H)], stalled)

    k, clock = world("gap", min_gap_minutes=180, bundle_max=3)
    kinds = ("delight", "alert", "goal", "prepared", "awaited")
    five = {t: add(k, clock[0], type=t) for t in kinds}
    top = claim(k, clock[0])
    keys_ = {k.store.get(i)["payload"]["bundle_key"] for i in top}
    second = claim(k, clock[0] + 600)
    check("K13-T2 bundle: the top three by type go together under one bundle key; the rest wait for the gap",
          top == [five["awaited"], five["prepared"], five["goal"]] and len(keys_) == 1 and next(iter(keys_)).startswith("b:") and second == []
          and held(k, five["alert"]) == (["min_gap"], clock[0] + 180 * 60)
          and claim(k, clock[0] + 180 * 60) == [five["alert"], five["delight"]], {"top": top, "second": second, "alert": held(k, five["alert"])})

    k, clock = world("awaited", daily_max=1, min_gap_minutes=180, bundle_max=3)
    now = clock[0]
    add(k, now)
    claim(k, now)  # the day's one notice, sent
    k.store.create("signal", "chat:2", {"created": now + 59}, now=now)  # the user is typing
    question = add(k, now + 60, assignment_id="assignment:synthetic", kind="ask")
    awaited = add(k, now + 61, type="awaited")
    plain = add(k, now + 62)
    sent = claim(k, now + 120)
    check("K13 an assignment question and an awaited notice go out at the daily cap, inside the gap and while the user types; an alert waits",
          sent == [question, awaited] and held(k, plain)[0][-1] in ("daily_max", "min_gap"), {"sent": sent, "plain": held(k, plain)})
    k, clock = world("awaited_bundle", bundle_max=1)
    now = clock[0]
    first, second = add(k, now, assignment_id="assignment:synthetic", kind="ask"), add(k, now + 1, type="awaited")
    check("K13 awaited work still fills a bundle: bundle_max 1 sends one, the next run the other",
          claim(k, now + 2) == [first] and claim(k, now + 3) == [second], {})

    k, clock = world("urgent", daily_max=1, min_gap_minutes=180, urgent_per_day=2)
    now = clock[0]
    add(k, now)
    claim(k, now)
    urgent = [add(k, now + 60 + i, priority="urgent") for i in range(3)]
    sent = claim(k, now + 120)
    again = claim(k, now + 720)  # the third was only demoted to time_sensitive; the next run paces it
    debt = k.store.meta("pacing_debt")
    tomorrow = add(k, day + D + 10 * H)
    check("K13-T2 urgent passes cap and gap, borrows tomorrow's cap, and stops at urgent_per_day",
          sent == urgent[:2] and again == [] and debt == {"2026-11-06": 2} and held(k, urgent[2])[0][-1] in ("daily_max", "budget")
          and "urgent_bypass" in held(k, urgent[0])[0] and tomorrow not in claim(k, day + D + 10 * H)
          and held(k, tomorrow)[0] == ["daily_max"], {"sent": sent, "debt": debt, "third": held(k, urgent[2]), "tomorrow": held(k, tomorrow)})

    k, clock = world("active")
    now = clock[0]
    waits, code = add(k, now), notifier.draft(k, text="Due now", title="Reminder", topic=notifier.COMMITMENT_TOPIC, notice_key="commitment:x:1", now=now)["id"]
    k.store.create("signal", "chat:1", {"created": now - 60}, now=now)
    first = claim(k, now)
    present = claim(k, now + 1200, presence=True)
    alarm = add(k, now + 1200, priority="urgent")
    check("K13-T2 an active or present user defers model notices only: reminders and urgent ones still go",
          first == [code] and present == [] and held(k, waits)[0] == ["active_user", "presence_active"]
          and claim(k, now + 1201, presence=True) == [alarm] and claim(k, now + 2100) == [waits],
          {"first": first, "present": present, "waits": held(k, waits)})

    k, clock = world("override", daily_max=1)
    now = clock[0]
    a, b = add(k, now), add(k, now + 1)
    capped = claim(k, now + 1)
    path = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('"daily_max": 1', '"daily_max": 5'), encoding="utf-8")
    c = add(k, now + 2)
    raised = claim(k, now + 2)
    path.write_text(text.replace('"bundle_max": 5', '"bundle_max": 9'), encoding="utf-8")
    try:
        claim(k, now + 3)
        blocked = False
    except ValueError:
        blocked = True
    check("K13-T2 a changed preference applies at the next claim; an invalid one blocks delivery",
          capped == [a] and raised == [c] and blocked, {"capped": capped, "raised": raised, "b": held(k, b)})
    for name, late in (("piggy-gap", False), ("piggy-active", True)):
        k, clock = world(name, min_gap_minutes=0 if late else 180)
        now = clock[0]
        if late:
            k.store.create("signal", "chat:1", {"created": now - 30}, now=now)
        else:
            add(k, now)
            claim(k, now)
        waits, urgent = add(k, now + 600), add(k, now + 600, priority="urgent")
        if late:
            k.store.create("signal", "chat:2", {"created": now + 570}, now=now + 600)
        got = claim(k, now + 600)
        check(f"K13-T2 {name}: an urgent notice does not carry an ordinary one past the gap or an active user",
              got == [urgent] and held(k, waits)[0] == ["active_user" if late else "min_gap"], {"got": got, "why": held(k, waits)})

    k, clock = world("night")
    night = day + 23 * H
    clock[0] = night
    alert = add(k, night, type="alert")
    fixed = notifier.draft(k, text="Fixed", title="Fixed", notice_key="src:fixed", origin={"packet_id": "p", "item_ref": "o1"},
                           evidence=["o1"], expires=night + 6 * H, now=night)["id"]
    clock[0] = day + D + 9 * H
    k.tick()
    check("K13-T2 a typed notice's life counts from when it may first be sent; an explicit expiry still wins",
          claim(k, clock[0]) == [alert] and k.store.get(fixed)["state"] == "expired",
          {"alert": k.store.get(alert)["state"], "fixed": k.store.get(fixed)["state"]})
    k, clock = world("endless")
    start = clock[0]
    held_on = notifier.draft(k, text="Held", title="Held", notice_key="src:held", evidence=["o1"], model_text=True,
                             contract={"type": "alert", "freshness": "research"}, now=start)["id"]
    while clock[0] < start + 4 * D:
        k.tick()
        k.store.create("signal", f"chat:{int(clock[0])}", {"created": clock[0] - 30}, now=clock[0])
        claim(k, clock[0])
        clock[0] += H
    e = k.store.get(held_on)
    check("K13-T2 repeated holds never keep a notice alive past 3 days",
          e["state"] == "expired" and e["state_since"] <= start + 3 * D + H, {"state": e["state"], "after": (e["state_since"] - start) / D})

    k, clock = world("early", daily_max=2, end_hour=17)
    now = clock[0]
    both = [add(k, now), add(k, now + 1)]
    got = claim(k, now + 1)
    check("K13-T2 no evening reserve when the waking window is closed at 18:00", got == both, got)

    k, clock = world("late-receipt", daily_max=3)
    now = clock[0]
    lost, slow = add(k, now), add(k, now + 1)
    for e in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-lost", now + 1):
        notifier.apply(k, e, {"status": "unknown", "reason": "no_receipt"}, now + 2)
    notifier.apply(k, k.store.get(slow), {"status": "sent"}, now + D)
    clock[0] = now + 49 * H
    k.tick()
    counts = [pacing.snapshot(k.store, preferences(k.home), t, UTC)["count"] for t in (now + D + H, clock[0])]
    check("K13-T2 a late receipt or closed_unknown counts against the day it was sent, not the day it settled",
          counts == [0, 0] and k.store.get(lost)["state"] == "closed_unknown", counts)

    k, clock = world("retry", daily_max=1, urgent_per_day=2)
    now = clock[0]
    add(k, now)
    claim(k, now)
    add(k, now + 1, priority="urgent")
    for e in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-fail", now + 1):
        notifier.apply(k, e, {"status": "failed", "reason": "run_failed"}, now + 2)
    retried = claim(k, now + 700)
    check("K13-T2 a retried urgent delivery borrows from tomorrow once", len(retried) == 1
          and k.store.meta("pacing_debt") == {"2026-11-06": 1}, {"retried": retried, "debt": k.store.meta("pacing_debt")})

    try:
        from zoneinfo import ZoneInfo
        berlin = ZoneInfo("Europe/Berlin")
    except Exception:
        berlin = None
    if berlin is not None:
        def at(d, hour, minute=0):
            return datetime(2026, 10, d, hour, minute, tzinfo=berlin).timestamp()

        k, clock = world("berlin", daily_max=2)
        k.adapter.now = lambda: datetime.fromtimestamp(clock[0], berlin)
        clock[0] = at(25, 10)  # the clocks went back at 03:00 today
        first, second, third = (add(k, clock[0] + i) for i in range(3))
        morning = claim(k, clock[0] + 3)
        reserve = held(k, second)[1]
        clock[0] = at(25, 18)
        evening = claim(k, clock[0])
        capped = held(k, third)[1]
        clock[0] = at(26, 0, 5)
        count = pacing.snapshot(k.store, preferences(k.home), clock[0], berlin)["count"]
        check("K13-T2 DST day in Europe/Berlin: reserve opens at 18:00 local and the cap resets at local midnight",
              morning == [first] and reserve == at(25, 18) and evening == [second] and capped == at(26, 9) and count == 0,
              {"morning": morning, "reserve": reserve, "evening": evening, "capped": capped, "count": count})

    check("K13-T2 pacing leaves the fixed parts alone: code notices are exempt from the snapshot",
          pacing.exempt({"topic": notifier.BRIEF_TOPIC}) and not pacing.exempt({"topic": "anything"}))
    return k


def part_cooldowns(base):
    """K13-T3: ignored notices, cooldowns, learned offsets, reset and the proactive switch."""
    from hermes_muse.kernel import candidates, records
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    seq = [0]

    def world(name, **prefs):
        (base / name).mkdir()
        clock = [day + 10 * H]
        host = FakeHost(lambda: clock[0])
        off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50}
        return Kernel(make_home(base / name, {**off, **prefs}), adapter=host, clock=lambda: clock[0]), clock

    def add(k, now, topic="", model=True, kind="tell", contract=None, **extra):
        seq[0] += 1
        extra.setdefault("notice_key", f"src:cool-{seq[0]}")
        return notifier.draft(k, text=f"Notice {seq[0]}", title=f"N{seq[0]}", topic=topic, kind=kind,
                              contract={"urgent_reason": "synthetic harm", **(contract or {})}, evidence=["o1"],
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"} if model else None, now=now, **extra)

    def send(k, now):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}-{seq[0]}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def reasons(k, e):
        return [d["reason"] for d in candidates.decisions_of(k.store, e["id"])]

    def told(k, clock, **extra):
        e = add(k, clock[0], **extra)
        assert send(k, clock[0]) == [e["id"]], (e["state"], reasons(k, e))
        return k.store.get(e["id"])

    k, clock = world("topic")
    first = told(k, clock, topic="Visa")
    clock[0] += 3 * D
    after_ignore = add(k, clock[0], topic="visa")
    offer = add(k, clock[0], topic="visa", kind="ask")
    loud = add(k, clock[0], topic="visa", priority="urgent")
    other = add(k, clock[0], topic="passport")
    code = add(k, clock[0], topic=notifier.DATES_TOPIC, model=False)
    work = add(k, clock[0], topic="visa", assignment_id="assignment:synthetic", kind="ask")
    check("K13-T3 topic cooldown: a delivered, ignored topic stops a new notice; urgent, other topics, code and assignment notices pass",
          after_ignore["state"] == "withdrawn" and reasons(k, after_ignore) == ["cooldown_active"]
          and offer["state"] == "withdrawn" and all(e["state"] == "scheduled" for e in (loud, other, code, work)),
          {"after": reasons(k, after_ignore), "rest": [e["state"] for e in (offer, loud, other, code, work)]})
    clock[0] = day + 10 * H + 8 * D
    once = add(k, clock[0], topic="visa")
    check("K13-T3 one ignored notice adds no pause beyond the 7 days after delivery", once["state"] == "scheduled", reasons(k, once))

    def ignoring(name, sends, gap=7 * D, **prefs):
        """`sends` delivered and ignored notices of one topic, `gap` apart; returns the world and the last send time."""
        k, clock = world(name, **prefs)
        for n in range(sends):
            clock[0] = day + 10 * H + n * gap
            told(k, clock, topic="Visa")
        return k, clock, clock[0]

    def state_after(k, clock, last, days):
        clock[0] = last + days * D
        return add(k, clock[0], topic="visa")["state"]

    k, clock, last = ignoring("two", 2)
    seen_two = [state_after(k, clock, last, n) for n in (8, 13, 14)]
    check("K13-T3 two ignored notices pause a topic 14 days from the later one",
          seen_two == ["withdrawn", "withdrawn", "scheduled"], seen_two)
    k, clock, last = ignoring("never-pause", 3, topic_pause_after=0)
    short, clock2, last2 = ignoring("short-pause", 2, topic_pause_days=8)
    one_, clock3, last3 = ignoring("one-pause", 1, topic_pause_after=1)
    ten, clock4, last4 = ignoring("ten", 10, topic_pause_after=10)
    nine, clock5, last5 = ignoring("nine", 9, topic_pause_after=10)
    set_ = [state_after(k, clock, last, 8), state_after(short, clock2, last2, 8), state_after(one_, clock3, last3, 8),
            state_after(ten, clock4, last4, 8), state_after(nine, clock5, last5, 8)]
    check("K13-T3 topic_pause_after 0 never pauses, 1 and 10 count that many, topic_pause_days sets the length",
          set_ == ["scheduled", "scheduled", "withdrawn", "withdrawn", "scheduled"], set_)

    k, clock = world("release", topic_pause_after=0)
    told(k, clock, topic="Visa")
    clock[0] += 8 * D
    held = add(k, clock[0], topic="visa")
    pref_file = k.home / "muse" / "PROACTIVE_PREFERENCES.md"

    def setting(old, new):
        pref_file.write_text(pref_file.read_text().replace(f'"topic_pause_after": {old}', f'"topic_pause_after": {new}'), encoding="utf-8")

    def deliver():
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-release-{clock[0]}", clock[0])
        return [e["id"] for e in out]

    setting(0, 1)
    before = deliver()
    until = k.store.get(held["id"])["payload"]["next_eligible"]
    setting(1, 2)
    clock[0] += 600
    after = deliver()
    check("K13-T3 a changed pause setting applies at the next claim and releases a held notice",
          before == [] and until > clock[0] + D and after == [held["id"]], [before, until - clock[0], after, reasons(k, held)])
    pref_file.write_text('<!-- hermes-muse {"topic_pause_after": 11} -->\n', encoding="utf-8")
    try:
        notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-invalid", clock[0])
        blocked = False
    except ValueError:
        blocked = True
    check("K13-T3 an out-of-range pause setting blocks delivery", blocked)

    k, clock = world("offer")
    asked = told(k, clock, topic="hotel", kind="ask")
    clock[0] += 49 * H
    again = add(k, clock[0], topic="hotel", kind="ask")
    answered_world, answered_clock = world("answered")
    question = told(answered_world, answered_clock, topic="hotel", kind="ask")
    records.feedback(answered_world, question, "answered", note="yes", now=answered_clock[0])
    answered_clock[0] += 8 * D
    next_one = add(answered_world, answered_clock[0], topic="hotel", kind="ask")
    check("K13-T3 an unanswered offer is not repeated (already_offered_ignored); an answered one frees the topic after 7 days",
          reasons(k, again) == ["already_offered_ignored"] and next_one["state"] == "scheduled",
          [reasons(k, again), next_one["state"]])

    k, clock = world("rated")
    liked = told(k, clock, topic="news")
    queued = add(k, clock[0] + 1, topic="other-news")
    records.feedback(k, liked, "stop", now=clock[0])
    clock[0] += 20 * D
    stopped_loud = add(k, clock[0], topic="news", priority="urgent")
    try:
        notifier.supersede(k, liked["id"], text="Update", evidence=["o2"], now=clock[0],
                           origin={"packet_id": "packet:synthetic", "item_ref": "o2"})
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("K13-T3 a stopped topic stays off for 30 days, for urgent notices and updates too",
          reasons(k, stopped_loud) == ["cooldown_active"] and "cooldown_active" in refused and k.store.get(queued["id"]),
          [reasons(k, stopped_loud), refused])
    notifier.reset_learning(k.store, clock[0])
    reopened = add(k, clock[0] + 1, topic="news")
    check("K13-T3 reset clears the rated cooldown", reopened["state"] == "scheduled", reasons(k, reopened))

    k, clock = world("kind")
    for _ in range(3):
        told(k, clock, contract={"type": "followup", "decision_needed": "choose"})
        clock[0] += H
    rows = candidates.history(k.store, clock[0])
    early = candidates.learned_offset(k.store, clock[0], "patrol", rows)
    clock[0] = day + 10 * H + 3 * D
    paused = add(k, clock[0], contract={"type": "followup", "decision_needed": "choose"})
    alert = add(k, clock[0], contract={"type": "alert"})
    offset = candidates.learned_offset(k.store, clock[0], "patrol")
    score = dict.fromkeys(candidates.COMPONENTS, candidates.LOW + 0.03)
    weak = add(k, clock[0], contract={"type": "alert", "score": candidates.score(score)[1], "components": score})
    unscored = add(k, clock[0], contract={"type": "alert"})
    summary = notifier.learned_summary(k.store, clock[0])
    check("K13-T3 three ignored of one type pause that type for 7 days and raise the category's score threshold",
          reasons(k, paused) == ["cooldown_active"] and alert["state"] == "scheduled" and early == 0 and 0.05 < offset <= 0.1
          and reasons(k, weak) == ["below_threshold"] and unscored["state"] == "scheduled"
          and summary["patrol"]["ignored"] == 3 and summary["patrol"]["cooldown_until"] > clock[0]
          and summary["goal"]["offset"] == 0 and candidates.learned_offset(k.store, clock[0], "assignment") == 0,
          {"paused": reasons(k, paused), "offset": offset, "weak": reasons(k, weak), "summary": summary["patrol"]})
    later = candidates.learned_offset(k.store, clock[0] + 10 * D, "patrol")
    records.reset_learning(k)
    cleared = notifier.learned_summary(k.store, clock[0])["patrol"]
    check("K13-T3 offsets decay, and reset_learning clears offsets, ignores and pauses",
          0 < later < offset and (cleared["offset"], cleared["ignored"], cleared["cooldown_until"]) == (0, 0, None),
          [offset, later, cleared])
    useful_world, useful_clock = world("useful")
    good = told(useful_world, useful_clock)
    records.feedback(useful_world, good, "useful", now=useful_clock[0])
    records.feedback(useful_world, useful_world.store.get(good["id"]), "useful", now=useful_clock[0])
    check("K13-T3 useful lowers the threshold once and only for its category",
          candidates.learned_offset(useful_world.store, useful_clock[0], "patrol") == -0.02
          and candidates.learned_offset(useful_world.store, useful_clock[0], "feed") == 0)

    k, clock = world("entity")
    one_, two = add(k, clock[0], goal_id="g1"), add(k, clock[0] + 1, goal_id="g1", topic="second")
    now = clock[0] + 2
    sent = send(k, now)
    held = k.store.get(two["id"])
    first_hold = reasons(k, held)
    notifier.decide(k, {"kind": "notice", "ref": two["id"]}, "send", now=now + 2 * D + 1)  # patrol re-verifies it
    check("K13-T3 one model notice per goal in 2 days: the second is held with a later next_eligible and a logged reason",
          sent == [one_["id"]] and held["state"] == "scheduled" and held["payload"]["next_eligible"] == now + 2 * D
          and first_hold[-1] == "cooldown_active" and send(k, now + 2 * D + 1) == [two["id"]],
          [sent, held["state"], first_hold])

    k, clock = world("switch")
    queued = add(k, clock[0])
    prefs = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
    prefs.write_text(prefs.read_text(encoding="utf-8").replace('"start_hour"', '"proactive": false, "start_hour"'), encoding="utf-8")
    refused = add(k, clock[0])
    reminder = add(k, clock[0], topic=notifier.DATES_TOPIC, model=False)
    answer = add(k, clock[0], assignment_id="assignment:synthetic", kind="ask")
    sent = send(k, clock[0])
    check("K13-T3 proactive false withdraws what Muse raises on its own; reminders and answers to handed-out work still go",
          reasons(k, refused) == ["proactive_off"] and reasons(k, queued) == ["proactive_off"]
          and sorted(sent) == sorted([reminder["id"], answer["id"]]), [sent, reasons(k, queued)])
    return k
