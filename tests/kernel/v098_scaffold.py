"""Kernel acceptance part: v0.9.8 WPS scaffold (the `dated` kind, the Undo edges, four switches, capture entry, tick stubs,
the Follow-ups provider interface, first-run setup across template revisions)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v098_scaffold(base):
    import ast
    from hermes_muse import surface
    from hermes_muse.content_io import revision
    from hermes_muse.kernel import commitments, companion, dated, dates, followups, retention, reviews, touch
    from hermes_muse.kernel import preferences as kernel_preferences
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, check_preferences, preferences
    from hermes_muse.kernel.store import MACHINES, keys as store_keys, store as store_module

    switches = ("keep_in_touch", "decision_review", "renewals", "travel")
    host = FakeHost(lambda: T0)
    k = Kernel(make_home(base / "main", {}), adapter=host, clock=lambda: T0)

    # -- the dated kind ---------------------------------------------------------------------------
    m = MACHINES["dated"]
    check("v098 kind `dated`: 29 kinds (28 before `subscription`), SCHEMA stays 1; upcoming exits to expired by a code-set deadline, done/dismissed/expired are end states",
          len(MACHINES) == 29 and store_module.SCHEMA == 1 and m.initial == "upcoming" and m.ttl == {"upcoming": (None, "expired")}
          and {e for e in m.edges} == {("upcoming", "done"), ("upcoming", "dismissed"), ("upcoming", "expired")}, len(MACHINES))
    key = store_keys.dated_key("mail:work", "u1", "trial_ends")
    check("v098 keys: dated key is stable per source, upstream id and type; notice keys read dated:<hex>:<lead>, touch:<h>:<day>, decision:<h>:<day>",
          key == store_keys.dated_key("mail:work", "u1", "trial_ends") and key.startswith("dated:")
          and key != store_keys.dated_key("mail:work", "u1", "renews") and key != store_keys.dated_key("mail:home", "u1", "trial_ends")
          and store_keys.dated_notice_key(key, 2) == f"{key}:2" and store_keys.touch_notice_key("ab", "2026-12-24") == "touch:ab:2026-12-24"
          and store_keys.decision_notice_key("cd", "2026-12-24") == "decision:cd:2026-12-24", key)
    row = k.store.create("dated", key, {"title": "x", "type": "trial_ends", "at": T0 + 3 * D}, deadline=T0 + 4 * D, now=T0)
    again = k.store.create("dated", key, {"title": "y"}, deadline=T0 + 4 * D, now=T0 + 60)
    k.store.tick(T0 + 5 * D)
    after = k.store.create("dated", key, {"title": "z"}, deadline=T0 + 9 * D, now=T0 + 5 * D)
    check("v098 dated: the same key returns the row (also once it expired: a key is permanent), and the row expires at its deadline",
          again["existing"] and again["id"] == row["id"] and k.store.get(row["id"])["state"] == "expired" and after["existing"], None)
    check("v098 retention purges ended dated rows 30 days after they ended",
          retention.PURGE["dated"] == ("done", "dismissed", "expired") and retention.AFTER["dated"] == 30 * D
          and k.store.purge("dated", retention.PURGE["dated"], T0 + 5 * D, limit=5) == 0
          and k.store.purge("dated", retention.PURGE["dated"], T0 + 36 * D, limit=5) == 1, None)
    kf = Kernel(make_home(base / "forget", {}), adapter=host, clock=lambda: T0)
    fd = kf.store.create("dated", key, {"title": "Secret trial", "upstream_id": "u1", "type": "trial_ends"}, deadline=T0 + D, now=T0)
    records.forget(kf, kf.store.get(fd["id"]), now=T0 + 10)
    gone, stone = kf.store.get(fd["id"]), next(iter(kf.store.query("tombstone", natural_key=key)), None)
    check("v098 forget(kind=dated) blanks title and upstream id, ends the row and leaves a tombstone; the read and forget enums list it",
          gone["payload"]["title"] == "" and gone["payload"]["upstream_id"] is None and gone["state"] == "dismissed" and stone is not None
          and "dated" in surface.FORGETTABLE and "dated" in surface.ENTITY_KINDS, gone["payload"])

    # -- Undo edges, code only ---------------------------------------------------------------------
    c = commitments.add(k, "chat:s:m1", what="Call the synthetic bank", now=T0)
    commitments.close(k, c["id"], "done", T0 + 60)
    check("v098 a done commitment cannot be closed or updated back open by the old writers", _refused(lambda: commitments.close(k, c["id"], "dropped", T0 + 120)), None)
    snapshot = k.store.get(c["id"])
    ur = lambda e, now, **kw: followups.reopen(k, e["id"], now, payload={k2: v for k2, v in e["payload"].items() if k2 != "undo"}, **kw)
    check("v098 reopen without an undo mark, or from a state that is not done/dropped, is refused",
          _refused(lambda: ur(snapshot, T0 + 120, deadline=T0 + 9 * D)), None)
    marked = patch(k.store, c["id"], reason="test:mark", payload=lambda e: {**e["payload"], "undo": {"at": T0 + 60, "verb": "done", "prior": {}}}, now=T0 + 60)
    late = _refused(lambda: ur(marked, T0 + 60 + followups.UNDO + 1, deadline=T0 + 9 * D))
    back = ur(marked, T0 + 60 + followups.UNDO, deadline=T0 + 9 * D)
    check("v098 reopen: refused after 600 s, allowed up to 600 s, commitment done -> open with reason undo and the restored payload",
          late and back["state"] == "open" and back["payload"].get("undo") is None and k.store.events(c["id"])[-1]["reason"] == "undo", back["state"])
    ad = dates.add(k, "chat:s:m2", label="Synthetic renewal", month=6, day=1, kind="renewal", now=T0)
    patch(k.store, ad["id"], "removed", reason="test:stop", payload=lambda e: {**e["payload"], "undo": {"at": T0, "verb": "drop", "prior": {}}}, now=T0)
    ar = followups.reopen(k, ad["id"], T0 + 30, payload={"label": "Synthetic renewal"})
    check("v098 reopen: an annual date removed -> active within 10 minutes", ar["state"] == "active", ar["state"])
    other = k.store.create("source", "mail:undo-test", {}, now=T0)
    check("v098 reopen refuses any other kind", _refused(lambda: followups.reopen(k, other["id"], T0, payload={})), None)
    forgotten = commitments.add(k, "chat:s:m3", what="Forget this synthetic one", now=T0)
    commitments.close(k, forgotten["id"], "dropped", T0 + 10)
    patch(k.store, forgotten["id"], reason="forget", payload={"what": "", "forgotten": True, "undo": {"at": T0 + 10, "verb": "drop", "prior": {}}}, now=T0 + 20)
    check("v098 a forgotten row is never reopened", _refused(lambda: followups.reopen(k, forgotten["id"], T0 + 30, payload={}, deadline=T0 + D)), None)
    users = []
    for path in sorted((ROOT / "hermes_muse").rglob("*.py")):
        if path.name != "followups.py" and any(isinstance(n, ast.keyword) and n.arg == "reason" and isinstance(n.value, ast.Constant) and n.value.value == "undo"
                                                      for n in ast.walk(ast.parse(path.read_text()))):
            users.append(path.name)
    check("v098 no module but followups.py passes reason=undo (the Undo edges have one writer)", users == [], users)

    # -- preferences --------------------------------------------------------------------------------
    check("v098 the four switches default to false and are validated as booleans, naming the field",
          all(DEFAULT_PREFERENCES[n] is False for n in switches)
          and all(f"({n})" in _message(lambda n=n: check_preferences({**DEFAULT_PREFERENCES, n: "yes"})) for n in switches), None)
    old = preferences(make_home(base / "old", {}))
    shipped = common.header((ROOT / "templates" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8"))
    check("v098 a v0.9.7 file (no such keys) reads them false and stays valid; the template header carries them false and is valid",
          all(old[n] is False for n in switches) and all(shipped.get(n) is False for n in switches)
          and check_preferences({**DEFAULT_PREFERENCES, **shipped}) is not None, None)
    ui = surface.preferences_fields()
    check("v098 the switches are Dashboard-editable and in the model schema as booleans",
          all(n in surface.PREFERENCES_UI and ui[n]["type"] == "boolean" for n in switches), sorted(ui)[:3])
    home = make_home(base / "roundtrip", {})
    kernel_preferences.update(home, {"travel": True, "keep_in_touch": True}, expected_revision=kernel_preferences.snapshot(home)["revision"])
    got = kernel_preferences.snapshot(home)["values"]
    check("v098 preference round trip keeps the other keys", got["travel"] is True and got["keep_in_touch"] is True and got["renewals"] is False and got["start_hour"] == 9, got)

    # -- capture entry and tick steps ---------------------------------------------------------------
    v061 = {"rules", "sources_registered", "sources_due", "sources_paused", "notified", "recent_user_messages", "send_limit",
            "blocked_topics", "recent_outcomes", "now", "tz"}
    off = Kernel(make_home(base / "off", {"subscription_discovery": False}), adapter=host, clock=lambda: T0)  # on by default since 1.0.5
    packet = off.build_packet("patrol", T0)
    check("v098 every switch off: the patrol context is exactly the v0.6.1 key set with no `capture`", set(packet["context"]) == v061 and "capture" not in packet["context"], sorted(packet["context"]))
    for name, prefs, expected in (("travel", {"travel": True}, ["dated"]), ("renewals", {"renewals": True}, ["dated"]), ("both", {"renewals": True, "meeting_prep": True}, ["event", "dated"]),
                                  ("touch", {"keep_in_touch": True, "decision_review": True}, None)):
        kk = Kernel(make_home(base / ("c_" + name), {"subscription_discovery": False, **prefs}), adapter=host, clock=lambda: T0)
        pk = kk.build_packet("patrol", T0)
        check(f"v098 context.capture for {sorted(prefs)}: {expected}", pk["context"].get("capture") == expected and set(pk["context"]) - v061 <= ({"capture"} if expected else set()), pk["context"].get("capture"))
    on = Kernel(make_home(base / "on", {"travel": True}), adapter=host, clock=lambda: T0)
    po = on.build_packet("patrol", T0)
    res = on.observe(po["id"], "mail:work", [{"title": "Flight", "upstream_id": "m1", "dated": {"type": "departure", "at": T0 + D}}], now=T0)
    check("v098 an item with `dated` is accepted by observe with the switch on and keeps the validated object (the dated part covers the rest)",
          len(res["items"]) == 1 and on.store.get(po["id"])["payload"]["observed"][0]["dated"] == {"type": "departure", "at": T0 + D}, res)
    report = off.tick(T0 + 5)
    check("v098 tick registers the steps touch, reviews and dated (nothing to do: 0) and none failed",
          all(report.get(n) == 0 for n in ("touch", "reviews", "dated")) and "errors" not in report, report)
    check("v098 the packet schema carries a `dated` object on observe items", "dated" in surface.JOB_ACTIONS["observe"][2]["properties"]["items"]["items"]["properties"], None)

    # -- the provider interface -----------------------------------------------------------------------
    want = {"commitment", "open_loop", "annual_date", "suggestion", "touch", "decision", "dated"}
    stubs = [followups.SOURCES[n] for n in ("touch", "decision", "dated")]  # WP4 and WP5 fill these; WP2 filled the other four
    check("v098 followups.SOURCES: seven providers with items, act and undo; the unfilled stubs list nothing and refuse every verb, a verb list is fixed",
          set(followups.SOURCES) == want and followups.VERBS == ("done", "snooze", "drop", "undo") and followups.UNDO == 600
          and all(p.items(k, T0) == [] and _refused(lambda p=p: p.act(k, "x", "done", T0)) and _refused(lambda p=p: p.undo(k, "x", T0)) for p in stubs)
          and all(_refused(lambda p=p: p.act(k, "x:y", "done", T0)) and _refused(lambda p=p: p.undo(k, "x:y", T0)) for p in followups.SOURCES.values())
          and followups.SOURCES["touch"].items is touch.items and followups.SOURCES["decision"].act is reviews.act and followups.SOURCES["dated"].undo is dated.undo
          and dated.TYPES["travel"][0] == "departure" and "trial_ends" in dated.TYPES["renewals"], sorted(followups.SOURCES))

    # -- first-run setup survives a template edit ----------------------------------------------------
    current = revision((ROOT / "templates" / "PROACTIVE_PREFERENCES.md").read_bytes())
    check("v098 the current template's revision is listed in companion.TEMPLATE_REVISIONS (append it whenever the template changes)",
          current in companion.TEMPLATE_REVISIONS and len(set(companion.TEMPLATE_REVISIONS)) == len(companion.TEMPLATE_REVISIONS), current)
    check("v098 setup: a profile still holding ANY shipped template is fresh, an edited or unknown file is not, nor one with a goal",
          all(companion._fresh(k0, {"revision": r}) for k0 in (Kernel(make_home(base / "fresh", {}), adapter=host, clock=lambda: T0),)
              for r in ("absent", *companion.TEMPLATE_REVISIONS))
          and not companion._fresh(off, {"revision": "0" * 64}), None)
    used = Kernel(make_home(base / "used", {}), adapter=host, clock=lambda: T0)
    used.store.create("goal", "goal:used", {}, deadline=T0 + D, now=T0)
    check("v098 setup: a shipped template revision with a goal in the Store is not fresh", not companion._fresh(used, {"revision": companion.TEMPLATE_REVISIONS[0]}), None)
    return k


def _refused(fn):
    try:
        fn()
    except (ValueError, KeyError):
        return True
    return False


def _message(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc)
    return ""
