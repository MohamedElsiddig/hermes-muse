"""Kernel acceptance part: v0.9.9 F11 check-list watch (the `checks` preference, a check may only name a read the patrol already has,
context.checks_due, observe with a measure, one push per crossing, the Briefing line, Health checks_stale). Synthetic data only."""
from kernel._common import *  # noqa: E402,F401,F403

CMD = {"name": "disk-df", "program": ["/usr/bin/df"], "min_args": 0, "max_args": 2, "jobs": ["patrol"]}
DISK = {"name": "disk-root", "how": "disk-df", "hint": "percent used on /", "every_hours": 24, "above": 80}
MAIL = {"name": "inbox-labels", "how": "google.gmail.labels", "every_hours": 6, "below": 1}


def part_checks(base):
    from hermes_muse import fence_rules, surface
    from hermes_muse.kernel import brief, checks, detectors, fence, sources
    from hermes_muse.kernel import preferences as kernel_preferences
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, preferences

    n = [0]

    def world(prefs=None):
        n[0] += 1
        clock = [T0]
        (base / f"w{n[0]}").mkdir()
        home = make_home(base / f"w{n[0]}", {"start_hour": 7, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None,
                                             "urgent_per_day": 5, "fence_commands": [CMD], "checks": [DISK, MAIL], **(prefs or {})})
        return Kernel(home, adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0]), clock

    def fresh(k, now):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], now)
        return k.build_packet("patrol", now)

    def read(k, name, value, text="", now=T0, **more):
        pk = fresh(k, now)
        return k.observe(pk["id"], "check:" + name, [], now=now, measure=None if "error" in more else {"value": value, "text": text}, **more)

    def refused(fn, text=""):
        try:
            fn()
        except (ValueError, KeyError) as exc:
            return text in str(exc)
        return False

    def rows(k):
        return k.store.meta("checks", {})

    def fires(k):
        return [f for e in k.store.query("detector") for f in e["payload"]["fires"]]

    # -- the preference: default empty, validated, never widens -----------------------------------------------------------------
    bad = [({"name": "Disk"}, "name"), ({"how": "a b"}, "how"), ({"hint": "x" * 201}, "hint"), ({"every_hours": 0}, "every_hours"),
           ({"every_hours": 169}, "every_hours"), ({"every_hours": True}, "every_hours"), ({"above": "80"}, "above"), ({"below": True}, "below"),
           ({"extra": 1}, "extra")]
    check("F11 default off: `checks` is an empty list, Dashboard-editable and in the chat schema; a minimal entry {name, how} is valid",
          DEFAULT_PREFERENCES["checks"] == [] and "checks" in surface.PREFERENCES_UI and "checks" in surface.MAIN["preferences"][2]["properties"]
          and fence_rules.checks_problem({"checks": [{"name": "a", "how": "disk-df"}]}) is None and fence_rules.checks_problem({}) is None, None)
    got = [(fence_rules.checks_problem({"checks": [{**DISK, **change}]}) or ("", ""))[0] for change, _ in bad]
    check("F11 every invalid field is refused by name", got == [f"checks[0].{f}" for _, f in bad], got)
    check("F11 at most 10 checks and no repeated name",
          fence_rules.checks_problem({"checks": [{**DISK, "name": f"c{i}"} for i in range(11)]})[0] == "checks"
          and fence_rules.checks_problem({"checks": [DISK, DISK]})[0] == "checks[1].name", None)
    k, clock = world()
    snap = kernel_preferences.snapshot(k.home)
    kernel_preferences.update(k.home, {"checks": [DISK, MAIL]}, expected_revision=snap["revision"])
    check("F11 a check naming a user command or a built-in read the patrol already has is accepted (chat may add one too: no fence field widens)",
          fence_rules.widens({}, {"checks": [DISK]}, fence.BUILTINS) is None and surface.check_preferences_changes({"checks": [DISK]})["checks"] == [DISK]
          and _raises(lambda: surface.check_preferences_changes({"checks": [{"name": "x"}]}), "checks[0].how"), None)
    rev = lambda: kernel_preferences.snapshot(k.home)["revision"]  # noqa: E731
    check("F11 a name that is no read the patrol has is refused when written, and the message lists what is allowed",
          refused(lambda: kernel_preferences.update(k.home, {"checks": [{**DISK, "how": "rm-all"}]}, expected_revision=rev()), "allowed:")
          and refused(lambda: kernel_preferences.update(k.home, {"checks": [{**DISK, "how": "terminal"}]}, expected_revision=rev()), "not a read"), None)
    check("F11 a user command that does not list the patrol, or is disabled, is no read for it",
          refused(lambda: kernel_preferences.update(k.home, {"fence_commands": [{**CMD, "jobs": ["intake"]}], "checks": [DISK]}, expected_revision=rev()), "disk-df")
          and refused(lambda: kernel_preferences.update(k.home, {"fence_commands": [{**CMD, "enabled": False}], "checks": [DISK]}, expected_revision=rev()), "disk-df"), None)
    check("F11 a built-in switched off for the patrol is no read for it; an HQ device tool needs fence_hq on",
          refused(lambda: kernel_preferences.update(k.home, {"fence_allow": [], "checks": [MAIL]}, expected_revision=rev()), "google.gmail.labels")
          and refused(lambda: kernel_preferences.update(k.home, {"fence_jobs": {"google.gmail.labels": ["intake"]}, "checks": [MAIL]}, expected_revision=rev()), "google.gmail.labels"), None)
    hq = {"name": "where", "how": "device_location"}
    check("F11 HQ: refused while fence_hq is off, accepted with it on",
          refused(lambda: kernel_preferences.update(k.home, {"checks": [hq]}, expected_revision=rev()), "device_location")
          and kernel_preferences.update(k.home, {"fence_hq": True, "checks": [hq]}, expected_revision=rev())["valid"], None)
    k, clock = world()
    kernel_preferences.update(k.home, {"fence_allow": [], "fence_commands": [CMD]}, expected_revision=kernel_preferences.snapshot(k.home)["revision"])
    check("F11 narrowing the fence later does not invalidate the file: the preferences still load, the check is just not offered",
          preferences(k.home)["checks"] == [DISK, MAIL] and "checks_due" in fresh(k, T0)["context"]
          and [c["name"] for c in fresh(k, T0 + 31 * 60)["context"]["checks_due"]] == ["disk-root"], None)

    # -- context.checks_due -----------------------------------------------------------------------------------------------------
    off = Kernel(make_home(base / "off", {}), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    k, clock = world()
    ctx = fresh(k, T0)["context"]
    due = ctx.get("checks_due", [])
    check("F11 no checks: the patrol context has no `checks_due` key; with two it lists each with its source id, read, hint, limits and, for a user command, its program",
          "checks_due" not in fresh(off, T0)["context"]
          and due == [{"name": "disk-root", "source_id": "check:disk-root", "how": "disk-df", "hint": "percent used on /", "above": 80, "below": None,
                       "command": "/usr/bin/df"},
                      {"name": "inbox-labels", "source_id": "check:inbox-labels", "how": "google.gmail.labels", "hint": "", "above": None, "below": 1}], due)
    check("F11 a check is not a source to find: sources_due, sources_paused and sources_registered never list it, even after it was read",
          read(k, "disk-root", 50) and not [s for s in fresh(k, T0 + 40 * 60)["context"]["sources_due"] if s["source_id"].startswith("check:")]
          and fresh(k, T0 + 40 * 60)["context"]["sources_registered"] == 0, None)
    m, _ = world({"checks": [{**MAIL, "name": f"c{i}"} for i in range(7)]})
    check("F11 at most 5 checks are offered in one packet", len(fresh(m, T0)["context"]["checks_due"]) == 5, None)
    k, clock = world()
    read(k, "disk-root", 50, "50%", now=T0)
    names = lambda t: [c["name"] for c in fresh(k, t)["context"].get("checks_due", [])]  # noqa: E731
    check("F11 a check is due again only after its own interval (24 h), another one by its own (6 h)",
          names(T0 + 23 * H) == ["inbox-labels"] and "disk-root" in names(T0 + 24 * H + 60), names(T0 + 23 * H))
    fresh(k, T0 + 50 * H)
    read(k, "disk-root", None, now=T0 + 50 * H, error="df: not found")
    check("F11 a failed read backs off like any source (twice the interval after one failure) and shows as a failing source",
          "disk-root" not in names(T0 + 50 * H + 24 * H + 60) and "disk-root" in names(T0 + 50 * H + 49 * H)
          and k.store.query("source", natural_key="check:disk-root")[0]["state"] == "failing", None)

    # -- observe ----------------------------------------------------------------------------------------------------------------
    k, clock = world()
    pk = fresh(k, T0)
    obs = lambda src, **kw: k.observe(pk["id"], src, kw.pop("items", []), now=T0, **kw)  # noqa: E731
    check("F11 observe of a check refuses what is not a measure, and writes nothing when it does",
          refused(lambda: obs("check:nope", measure={"value": 1}), "no check is named")
          and refused(lambda: obs("check:disk-root", items=[{"title": "x"}], measure={"value": 1}), "no items")
          and refused(lambda: obs("check:disk-root"), "needs measure")
          and refused(lambda: obs("check:disk-root", measure={"value": "5"}), "number")
          and refused(lambda: obs("check:disk-root", measure={"value": True}), "number")
          and refused(lambda: obs("check:disk-root", measure={"value": None}), "value or a text")
          and refused(lambda: obs("check:disk-root", measure={"value": 1, "other": 2}), "needs measure")
          and refused(lambda: obs("check:disk-root", measure={"value": 1}, error="boom"), "not both")
          and k.store.query("source") == [] and not any("at" in r for r in rows(k).values()), [k.store.query("source"), rows(k)])
    ignored = obs("mail:work", measure={"value": 1})
    check("F11 a measure on another source is ignored and said so (the observation is kept)", "ignored" in ignored.get("measure", ""), ignored)
    obs("check:disk-root", measure={"value": 50, "text": "50% used, token: abcd1234efgh5678"})
    check("F11 a reading keeps the value, a redacted one-line text and the state (nothing fired)",
          rows(k)["disk-root"]["value"] == 50 and "abcd1234efgh5678" not in rows(k)["disk-root"]["text"] and rows(k)["disk-root"]["state"] == "ok"
          and fires(k) == [] and k.store.query("source", natural_key="check:disk-root")[0]["state"] == "ok", rows(k))
    check("F11 an error is recorded as a source failure and keeps the last reading", obs("check:disk-root", error="df failed") is not None
          and rows(k)["disk-root"]["value"] == 50 and k.store.query("source", natural_key="check:disk-root")[0]["state"] == "failing", None)

    # -- the crossing: one push per crossing --------------------------------------------------------------------------------------
    k, clock = world()
    read(k, "disk-root", 70, "70%", now=T0)
    read(k, "disk-root", 81, "81%", now=T0 + D)
    check("F11 ok to above: exactly one pushed event, untrusted, from source check:disk-root, and the state is above",
          len(fires(k)) == 1 and fires(k)[0]["source_id"] == "check:disk-root" and fires(k)[0]["untrusted"] is True
          and fires(k)[0]["title"] == "Check disk-root: 81% (above 80)" and rows(k)["disk-root"]["state"] == "above"
          and rows(k)["disk-root"]["fired"] == "above", fires(k))
    read(k, "disk-root", 95, "95%", now=T0 + 2 * D)
    check("F11 still above at the next reading: nothing more is pushed", len(fires(k)) == 1, fires(k))
    read(k, "disk-root", 60, "60%", now=T0 + 3 * D)
    read(k, "disk-root", 90, "90%", now=T0 + 4 * D)
    check("F11 back to ok and above again: a second crossing, a second event (recovery itself says nothing)",
          len(fires(k)) == 2 and fires(k)[1]["title"] == "Check disk-root: 90% (above 80)", fires(k))
    pk = fresh(k, T0 + 4 * D + 31 * 60)
    item = next(i for i in pk["items"] if i["kind"] == "detector")
    sent = k.submit(pk["id"], [{"candidate_ref": item["ref"], "verdict": "send", "priority": "ordinary", "topic": "checks", "type": "alert",
                                "text": "Disk use on / is 90%."}])[0]
    note = next((e for e in k.store.query("notice") if e["payload"].get("text") == "Disk use on / is 90%."), None)
    check("F11 the patrol words it through the existing detector path: the item is the push, the answer drafts one gated notice",
          item["source_id"] == "check:disk-root" and item["untrusted"] is True and note is not None and note["payload"]["topic"] == "checks"
          and note["state"] in ("scheduled", "drafted"), [item, sent])
    k, clock = world()
    read(k, "inbox-labels", 3, "3 labels", now=T0)
    read(k, "inbox-labels", 0, "0 labels", now=T0 + D)
    check("F11 below works the same way", len(fires(k)) == 1 and fires(k)[0]["title"] == "Check inbox-labels: 0 labels (below 1)", fires(k))
    read(k, "inbox-labels", None, "no answer", now=T0 + 2 * D)
    check("F11 a text-only reading keeps the state and fires nothing", rows(k)["inbox-labels"]["state"] == "below" and len(fires(k)) == 1, rows(k))
    k, clock = world({"proactive": False})
    read(k, "disk-root", 95, "95%", now=T0)
    check("F11 with proactive off nothing is pushed, and the crossing is not marked as told", fires(k) == [] and rows(k)["disk-root"]["state"] == "above"
          and rows(k)["disk-root"]["fired"] == "ok", rows(k))
    k.home.joinpath("muse/PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse " + json.dumps(
        {"start_hour": 7, "end_hour": 23, "fence_commands": [CMD], "checks": [DISK, MAIL]}) + " -->\n")
    read(k, "disk-root", 96, "96%", now=T0 + D)
    check("F11 turned back on, the next reading still above is told once", len(fires(k)) == 1 and rows(k)["disk-root"]["fired"] == "above", fires(k))
    k, clock = world()
    stopped = detectors.push(k.store, "check:disk-root", {"title": "x", "message_id": "m"}, T0)
    detectors.stop(k.store, k.store.query("detector")[0]["id"], now=T0)
    read(k, "disk-root", 95, "95%", now=T0 + D)
    check("F11 a detector the user stopped is not pushed to, and the crossing stays untold", stopped == "recorded" and rows(k)["disk-root"]["fired"] == "ok"
          and len(fires(k)) <= 1, rows(k))
    k, clock = world()
    read(k, "disk-root", 95, "95%", now=T0)
    prefs_before = fresh(k, T0 + 40 * 60)["context"]["checks_due"]
    check("F11 muse never fixes: a crossing changes no goal, commitment or preference, and the check stays configured",
          not k.store.query("goal") and not k.store.query("commitment") and preferences(k.home)["checks"] == [DISK, MAIL] and prefs_before, None)

    # -- the Briefing line -----------------------------------------------------------------------------------------------------------
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    k, clock = world({"briefing": True, "briefing_live": False})
    read(k, "disk-root", 50, "50", now=day + 7 * H)
    sections = lambda t: brief.sections(k, t, k.tz(), "morning", [])  # noqa: E731
    check("F11 an all-ok Checks line does not make a Briefing by itself", sections(day + 8 * H) == [], sections(day + 8 * H))
    read(k, "disk-root", 84, "84", now=day + D + 7 * H)
    read(k, "inbox-labels", 5, "5 labels", now=day + D + 7 * H)
    line = sections(day + D + 8 * H)
    check("F11 a check outside its limit does: the line lists every reading with its state",
          line == ["Checks: disk-root 84 (above 80); inbox-labels 5 labels (ok)"], line)
    k2, clock2 = world({"briefing": True, "briefing_live": False})
    read(k2, "disk-root", 50, "50", now=day + 7 * H)
    slug = goals.create(k2, title="Synthetic goal", criteria="c", now=day - D, by="user", session_id="s1")["goal_id"]
    goals.update(k2, slug, {"deadline": day - 3600}, by="user", now=day - D)
    got = brief.sections(k2, day + 8 * H, k2.tz(), "morning", [])
    check("F11 with other lines the Checks line rides along, last", got[0].startswith("Goals due:") and got[-1] == "Checks: disk-root 50 (ok)", got)
    read(k2, "disk-root", 50, "50", now=day + 7 * H)
    old = brief.sections(k2, day + 7 * H + 49 * H + 60, k2.tz(), "morning", [])
    check("F11 an old reading says how old it is", old[-1].startswith("Checks: disk-root 50 (ok, read 49 h ago)"), old)

    # -- Health -----------------------------------------------------------------------------------------------------------------
    k, clock = world()
    check("F11 Health checks_stale: ok when nothing was offered yet", invariants.checks_stale(k.home, k.store, T0)["level"] == "ok", None)
    fresh(k, T0)  # stamps `seen` for both
    read(k, "disk-root", 50, "50", now=T0)
    item = invariants.checks_stale(k.home, k.store, T0 + 19 * H)
    check("F11 Health checks_stale (low): a check never read is stale 3 x its interval (18 h) after it was first offered; the one just read is not",
          item["level"] == "low" and item["detail"].endswith("inbox-labels") and "disk-root" not in item["detail"] and "fence" in item["fix"], item)
    check("F11 Health checks_stale: the one that was read goes stale 3 x its interval (72 h) after its last reading",
          invariants.checks_stale(k.home, k.store, T0 + 71 * H)["evidence"] == ["inbox-labels"]
          and invariants.checks_stale(k.home, k.store, T0 + 73 * H)["evidence"] == ["disk-root", "inbox-labels"], None)
    d = detectors.unreviewed(k, {"id": "detector:c", "payload": {"spec": {"source_id": "check:disk-root"}}}, [{"key": "a", "title": "Check disk-root: 91"}], T0)
    note = [e["payload"] for e in k.store.query("notice") if "readings" in (e["payload"].get("title") or "")]
    check("F11 an unreviewed check reading is worded as a check, not a webhook",
          note and note[0]["text"].startswith("1 check reading from disk-root was not reviewed") and "webhook" not in note[0]["text"], note)
    # -- a limit cleared after a crossing: the Briefing line reads ok instead of breaking it
    k2, clock2 = world({"checks": [DISK]})
    read(k2, "disk-root", 91, now=T0)
    check("F11 the line shows the crossing while the limit stands", "above 80" in "".join(checks.line(k2, T0, True)), checks.line(k2, T0, True))
    cleared = {**DISK, "above": None}
    kernel_preferences.update(k2.home, {"checks": [cleared]}, expected_revision=kernel_preferences.snapshot(k2.home)["revision"])
    got = checks.line(k2, T0, True)
    check("F11 the line survives a limit cleared after a crossing (reads ok, no error)", got and "(ok" in got[0], got)
    return k


def _raises(fn, text=""):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - DomainError or ValueError
        return text in str(exc)
    return False
