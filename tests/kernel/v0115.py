"""Kernel acceptance part: 1.0.15 (every packet says what time it is, with model-facing times as local ISO; intake is told what already exists
by name; feed is told what an interest already got; a source's backoff is tied to the route patrol was given; guardrail errors teach the fix).
Synthetic data only."""
from kernel._common import *  # noqa: E402,F401,F403

TOOLS = "# Tools\n\n## Work mail\nsource_id: mail:work. Read with `himalaya envelope list --account work`.\n"
BETTER = TOOLS.replace("--account work", "--account work --folder INBOX")


def part_v0115(base):
    from hermes_muse.kernel import claims, dates, recheck, routes, subscriptions
    from hermes_muse.kernel.common import one

    n = [0]

    def world(tools=TOOLS, prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, **(prefs or {})})
        if tools is not None:
            (home / "muse" / "TOOLS.md").write_text(tools, encoding="utf-8")
        return Kernel(home, adapter=FakeHost(lambda: T0), clock=lambda: T0)

    def packet(k, now, job="patrol"):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], now)
        return k.build_packet(job, now)

    # -- A6: now and tz in every packet, and times as local ISO --------------------------------------------------------------------------
    k = world()
    host = k.adapter
    host.add("chat", "user", "Call the bank on Friday", T0 - 60)
    intake.capture(k, T0)
    seen = {job: k.build_packet(job, T0) for job in ("patrol", "intake")}
    check("1.0.15 A6 patrol and intake packets carry `now` (local ISO to the minute) and `tz`",
          all(p["context"]["now"] == "2026-10-29T10:00+00:00" and p["context"]["tz"] == "UTC" for p in seen.values()),
          {j: {f: p["context"].get(f) for f in ("now", "tz")} for j, p in seen.items()})
    check("1.0.15 A6 an intake item's `at` is local ISO, not an epoch", seen["intake"]["items"] and seen["intake"]["items"][0]["at"] == "2026-10-29T09:59+00:00",
          seen["intake"]["items"])

    # -- A7: what already exists, by name only ----------------------------------------------------------------------------------------------
    k = world()
    claims.assert_(k, {"subject": "Home", "predicate": "city", "value": "Lisbon", "quote": "I live in Lisbon"}, "chat:1", T0, T0)
    dates.add(k, "chat:2", label="Alex birthday", month=3, day=14, kind="birthday", now=T0)
    subscriptions.add(k, {"name": "Streaming", "amount": "9.99", "currency": "USD", "interval_count": 1, "interval_unit": "month",
                           "next_date": "2026-11-15"}, source="chat", now=T0)
    k.adapter.add("chat", "user", "Something new", T0 - 30)
    intake.capture(k, T0)
    ctx = k.build_packet("intake", T0)["context"]
    check("1.0.15 A7 intake is told the saved claims (subject and predicate, never values), annual dates and subscriptions by name",
          ctx["claims"] == [{"subject": "Home", "predicate": "city"}] and "Lisbon" not in json.dumps(ctx)
          and ctx["annual_dates"] == [{"label": "Alex birthday", "month_day": "03-14", "kind": "birthday"}] and ctx["subscriptions"] == ["Streaming"], ctx)
    k3 = world()
    (k3.home / "muse" / "memory" / "people").mkdir(parents=True)
    (k3.home / "muse" / "memory" / "people" / "secretia.md").write_text("# Secretia\n\nSensitive: yes\n", encoding="utf-8")
    claims.assert_(k3, {"subject": "Secretia", "predicate": "likes", "value": "tea", "quote": "Secretia likes tea"}, "chat:1", T0, T0)
    claims.assert_(k3, {"subject": "Garden", "predicate": "plan", "value": "roses", "quote": "I plan roses"}, "chat:2", T0, T0)
    claims.assert_(k3, {"subject": "Boat", "predicate": "name", "value": "Wave", "quote": "The boat is Wave"}, "chat:3", T0, T0)
    boat = next(e for e in k3.store.query("claim") if e["payload"]["subject"] == "Boat")
    patch(k3.store, boat["id"], reason="test:private", payload={"private": True})
    dates.add(k3, "chat:4", label="Secretia birthday", month=1, day=2, kind="birthday", now=T0)
    for i in range(24, -1, -1):  # created in reverse: the cap must cut the sorted list, not the creation order
        dates.add(k3, f"d:{i}", label=f"Date {i:02d}", month=2, day=3, kind="deadline", now=T0)
    subscriptions.add(k3, {"name": "Secretia box", "amount": "5.00", "currency": "USD", "interval_count": 1, "interval_unit": "month",
                            "next_date": "2026-11-15"}, source="chat", now=T0)
    k3.adapter.add("chat", "user", "Something new", T0 - 30)
    intake.capture(k3, T0)
    ctx3 = k3.build_packet("intake", T0)["context"]
    shown = json.dumps(ctx3)
    check("1.0.15 A7 nothing naming a Sensitive page and no private claim is offered; the annual dates are the first 20 of the sorted list",
          ctx3["claims"] == [{"subject": "Garden", "predicate": "plan"}] and "Secretia" not in shown and "Boat" not in shown
          and [d["label"] for d in ctx3["annual_dates"]] == [f"Date {i:02d}" for i in range(20)] and "subscriptions" not in ctx3, ctx3)
    k2 = world()
    k2.adapter.add("chat", "user", "Hello", T0 - 30)
    intake.capture(k2, T0)
    check("1.0.15 A7 with nothing saved the context has none of the three keys",
          not ({"claims", "annual_dates", "subscriptions"} & set(k2.build_packet("intake", T0)["context"])), None)

    # -- A8: feed items say since when and what was already written ---------------------------------------------------------------------
    k = world()
    ref = records.remember(k, "interest", "Synthetic rockets", rationale="from chat", now=T0 - 3 * D)["id"]
    for t, (title, url) in enumerate([("Old launch", "https://example.invalid/1"), ("Newer launch", "https://example.invalid/2")]):
        k.store.create("feed", f"f{t}", {"title": title, "interest_id": ref, "sources": [url], "created": T0 - (3 - t) * D}, now=T0 - (3 - t) * D)
    item = k.build_packet("feed", T0 + 2 * D)["items"][0]
    check("1.0.15 A8 a feed item carries last_checked (ISO or None) and up to 3 earlier articles with their sources, newest first",
          item["last_checked"] is None and [a["title"] for a in item["earlier"]] == ["Newer launch", "Old launch"]
          and item["earlier"][0]["sources"] == ["https://example.invalid/2"], item)

    # -- X1: a backoff earned under one route story is not served under another ---------------------------------------------------------
    k = world()

    def fail(source, error, now):
        k.observe(packet(k, now)["id"], source, [], now=now, error=error)

    for t in range(4):
        fail("mail:work", "not connected: no route", T0 + t * 3600)
    row = k.store.query("source", natural_key="mail:work")[0]["payload"]
    soon = T0 + 3 * 3600 + 3600
    due = lambda now: [r["source_id"] for r in packet(k, now)["context"]["sources_due"]]  # noqa: E731
    paused = lambda now: [r["source_id"] for r in packet(k, now)["context"]["sources_paused"]]  # noqa: E731
    check("1.0.15 X1 control: the same route keeps the earned backoff (still paused an hour on)",
          row["fail_streak"] == 4 and "mail:work" in paused(soon) and "mail:work" not in due(soon), row)
    (k.home / "muse" / "TOOLS.md").write_text(BETTER, encoding="utf-8")
    check("1.0.15 X1 when TOOLS.md's route for the source changes it is due at the next patrol, not paused",
          "mail:work" in due(soon) and "mail:work" not in paused(soon), None)
    fail("mail:work", "not connected: still no", soon)
    row = k.store.query("source", natural_key="mail:work")[0]["payload"]
    check("1.0.15 X1 a failure under the new route counts from one, and the new fingerprint is stored", row["fail_streak"] == 1 and row["route_fp"], row)
    check("1.0.15 X1 and is backed off normally again", "mail:work" in paused(soon + 60), None)
    fail("mail:work", "rate_limit: HTTP 429", soon + 7200)
    (k.home / "muse" / "TOOLS.md").write_text(TOOLS + "\nmore", encoding="utf-8")
    check("1.0.15 X1 a rate_limit pause stays whatever the route does", "mail:work" in paused(soon + 7300), None)
    k = world()
    fail("mail:work", "boom", T0)
    kernel_prefs = {"fence_allow": []}
    row_before = k.store.query("source", natural_key="mail:work")[0]["payload"]
    from hermes_muse.kernel import preferences as kernel_preferences
    kernel_preferences.update(k.home, kernel_prefs, expected_revision=kernel_preferences.snapshot(k.home)["revision"])
    check("1.0.15 X1 turning the fence reads off (what patrol may run) changes the story too", "mail:work" in due(T0 + 60) and row_before["fail_streak"] == 1, row_before)
    check("1.0.15 X1 a source that was never failing is untouched by a route change: its normal interval holds",
          sources.next_check("mail:x", {"last_checked": T0, "fail_streak": 0}, None, "fp") == T0 + sources.interval("mail:x"), None)

    # -- X3: briefing text in the user's words: names not ids, honest gaps ----------------------------------------------------------------
    tools = ("# Tools\n\n## Work mail (mail:work)\nsource_id: mail:work.\n\n## Home\nsource_id: home:assistant\n\n## Calendar\nsource_id: calendar:home\n\n"
             "## Tasks\nsource_id: tasks:opentodo\n\n## Both\nmail:both and reminders:me live here.\n")
    k = world(tools)
    for sid in ("mail:work", "home:assistant", "tasks:opentodo", "mail:both", "reminders:me"):  # registered sources (ok)
        k.observe(k.build_packet("patrol", T0)["id"], sid, [], now=T0)
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], T0)
    check("1.0.15 X3 friendly names: the heading of a section that names only this source (without its `(id)`), else the kind in words, else what the model wrote; deduplicated",
          routes.friendly(k, ["mail:work", "home:assistant", "tasks:opentodo", "mail:both", "reminders:me", "Gmail", "weird:thing"])
          == ["Work mail", "Home", "Tasks", "Mail", "Reminders", "Gmail", "Weird"],
          routes.friendly(k, ["mail:work", "home:assistant", "tasks:opentodo", "mail:both", "reminders:me", "Gmail", "weird:thing"]))
    check("1.0.15 X3 no failing source: no gap line", routes.gaps(k, T0) == [], routes.gaps(k, T0))
    for sid, err in (("mail:work", "not connected: login rejected"), ("calendar:home", "phone offline since monday"), ("tasks:opentodo", "rate_limit: 429"),
                     ("reminders:me", "timeout"), ("gone:thing", "boom")):
        k.observe(k.build_packet("patrol", T0)["id"], sid, [], now=T0, error=err)
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], T0)
    line = routes.gaps(k, T0)
    check("1.0.15 X3 a failing source row becomes one plain line grouped by reason, with friendly names and no ids or raw errors; a source TOOLS.md no longer names is left out",
          len(line) == 1 and line[0].startswith("I couldn't check ") and "Work mail (not connected)" in line[0] and "Calendar (phone offline)" in line[0]
          and "Tasks (rate limited)" in line[0] and "Reminders (not responding)" in line[0] and "mail:work" not in line[0] and "login" not in line[0]
          and "Gone" not in line[0], line)
    check("1.0.15 X3 a failing row last tried over 7 days ago is not failing right now", routes.gaps(k, T0 + 8 * D) == [], routes.gaps(k, T0 + 8 * D))
    from hermes_muse.kernel import brief, checkins
    check("1.0.15 X3 openers: a natural line per slot, the morning one names the weekday, not the date",
          brief.heading("now", "d") == "Here's your check-in:" and brief.heading("evening", "d") == "Evening check-in:"
          and brief.heading("midday", "d") == "Midday check-in:" and brief.heading("morning", "2026-11-05") == "Good morning. Here's your Thursday:", None)
    check("1.0.15 X3 the live part: findings, then the gap line, then `Checked:` in friendly names",
          checkins.live_lines(k, [{"text": "All quiet."}], ["home:assistant", "tasks:opentodo"], T0)[-1] == "I also checked Home and Tasks."
          and checkins.live_lines(k, [{"text": "All quiet."}], [], T0)[1].startswith("I couldn't check") and checkins.live_lines(k, [], ["x:y"], T0) == [], None)

    # -- forgetting still scrubs a patrol's recent message now that it is told by local ISO time ----------------------------------------------
    k = world()
    k.adapter.add("chat", "user", "Remember the zanzibar trip", T0 - 20)
    k.adapter.add("chat", "user", "And water the plants", T0 - 5)
    intake.capture(k, T0)
    ref = next(e["natural_key"] for e in k.store.query("signal") if "zanzibar" in e["payload"]["excerpt"])
    pk = k.build_packet("patrol", T0)
    held = [m["text"] for m in pk["context"]["recent_user_messages"]]
    records.forget(k, one(k.store, "signal", ref), now=T0 + 1)
    after = json.dumps([e["payload"] for e in k.store.query("packet")])
    check("1.0.15 A6 forgetting a message still blanks it from a stored patrol packet whose message times are ISO, and only it",
          len(held) == 2 and "zanzibar" not in after and "water the plants" in after, held)

    # -- D2-D6: errors that teach the fix ---------------------------------------------------------------------------------------------------
    sig = {"payload": {"excerpt": "I will call the bank tomorrow"}}
    try:
        intake._check_quote(sig, "something else")
        msg = ""
    except ValueError as exc:
        msg = str(exc)
    check("1.0.15 D2 a quote refusal says to copy a contiguous phrase of the user's own words", "contiguous phrase" in msg and "forwarded" in msg, msg)
    try:
        intake._prepare(k, {"payload": {"excerpt": "x"}}, {"action": "add", "kind": "reminder", "what": "Call the bank"}, None, T0)
        msg = ""
    except ValueError as exc:
        msg = str(exc)
    check("1.0.15 D3 a reminder without a date says what to use when the user gave none", "action=add without kind=reminder" in msg and "open_loop" in msg, msg)
    try:
        intake._parse_due(k, "next week", T0)
        msg = ""
    except ValueError as exc:
        msg = str(exc)
    check("1.0.15 D7 an unparseable due shows an example", "for example 2026-12-27T09:00" in msg, msg)
    k = world()
    k.adapter.add("chat", "user", "I like tea", T0 - 20)
    intake.capture(k, T0)
    ref = next(e["natural_key"] for e in k.store.query("signal") if "tea" in e["payload"]["excerpt"])
    out = intake.dispose(k, ref, "saved", claim={"subject": "Drink", "predicate": "likes", "value": "coffee", "quote": "I like coffee"}, now=T0)
    check("1.0.15 D4 a refused claim names the fix next to the reason code",
          out["claim_refused"] == "quote_not_own_words" and "contiguous phrase" in out["claim_fix"], out)
    try:
        goals.create(k, title="X", criteria="Y", now=T0)
        msg = ""
    except PermissionError as exc:
        msg = str(exc)
    check("1.0.15 D5 a goal without authority names the signal_ref field", "signal_ref" in msg and "kind: signal" in msg, msg)
    try:
        recheck.revised({"text": "short"}, "a much longer replacement than the notice")
        msg = ""
    except ValueError as exc:
        msg = str(exc)
    check("1.0.15 D6 a too-long revision shows both lengths", "(42 > 5 characters)" in msg or ("> 5 characters" in msg), msg)
    return k
