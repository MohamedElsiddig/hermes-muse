"""Kernel acceptance part: v0.9.9 R15 One Briefing (the key migration, drop-on-write, message equivalence for brief and
check-in users, the live part filled / timed out / nothing, an empty Briefing, Brief me now, setup and surface)."""
import itertools

from kernel._common import *  # noqa: E402,F401,F403

LEGACY = ("brief", "checkin_enabled", "checkin_time", "checkin_days", "midday_checkin", "midday_time", "evening_lookahead", "evening_time",
          "checkin_all_clear")


def part_v099_briefing(base):
    from hermes_muse import surface
    from hermes_muse.kernel import brief, checkins, commitments, companion
    from hermes_muse.kernel import preferences as kernel_preferences
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, check_preferences, effective, preferences
    from hermes_muse.kernel.store import keys as store_keys

    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()  # a Thursday

    def world(name, prefs=None, job=True, **more):
        (base / name).mkdir()
        clock = [day + 7 * H]
        host = FakeHost(lambda: clock[0])
        if job:
            host.cron_jobs["daily-checkin"] = {"id": "job-checkin", "enabled": True}
        home = make_home(base / name, {"start_hour": 7, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None,
                                       "urgent_per_day": 5, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), clock, host

    def at(k, clock, hour, minute=0, d=0):
        clock[0] = day + d * D + hour * H + minute * 60
        k.tick()

    def notes(k):
        return [e for e in k.store.query("notice") if e["payload"].get("topic") == notifier.BRIEF_TOPIC]

    def packet(k):
        got = k.build_packet("checkin")
        return got, (got["items"][0] if got["items"] else None)

    def answer(k, pk, item, verdict="send"):
        given = {"findings": [{"text": "The synthetic report is ready.", "category": "goal"}], "sources": ["mail:work"]} if verdict == "send" else {}
        return k.submit(pk["id"], [{"slot_ref": item["ref"], "verdict": verdict, **given}])[0]

    def fill(k, now):  # a goal past its deadline and an open commitment: the Store's sections of a Briefing
        slug = goals.create(k, title="Synthetic goal", criteria="c", now=now - D, by="user", session_id="s1")["goal_id"]
        goals.update(k, slug, {"deadline": now - 3600}, by="user", now=now - D)
        commitments.add(k, "chat:b99:1", what="Call the synthetic office", due_at=now + 2 * H, now=now - D)

    # -- the key migration: every combination of the legacy keys, effective values only -----------------------------
    bad = []
    for brief_on, on, mid, eve, days, clear in itertools.product((False, True), (False, True), (False, True), (False, True),
                                                                 ("daily", "weekdays"), (False, True)):
        stored = {"brief": brief_on, "checkin_enabled": on, "checkin_time": "08:30", "checkin_days": days, "midday_checkin": mid,
                  "midday_time": "13:15", "evening_lookahead": eve, "evening_time": "20:45", "checkin_all_clear": clear}
        want = {"briefing": brief_on or on, "briefing_time": "08:30" if on else None, "briefing_midday": "13:15" if mid and on else None,
                "briefing_evening": "20:45" if eve and on else None, "briefing_days": days, "briefing_live": on, "briefing_all_clear": clear and on}
        got = effective(stored)
        if {n: got[n] for n in want} != want:
            bad.append((stored, {n: got[n] for n in want}))
    check("v099 key migration: all 64 x 2 x 2 combinations of the nine legacy keys give briefing, time, midday, evening, days, live and all-clear "
          "as the design table says (a brief-only file is code-only: live is off)", not bad, bad[:1])
    left = {"brief": True, "checkin_enabled": False, "evening_lookahead": True, "evening_time": "23:30", "midday_checkin": True, "midday_time": "03:00"}
    got = effective(left)
    check("v099 a brief-only file with leftover evening/midday keys stays valid and gets no midday or evening slot (they ride on check-ins being on)",
          got["briefing_midday"] is None and got["briefing_evening"] is None and not _refuses(lambda: check_preferences(got)), got)
    check("v099 a brief-only file with leftover keys loads through preferences() and has only the morning slot",
          _loads(base, left), None)
    check("v099 a file with none of the legacy keys is new: plain defaults (live on), and a new key it has wins over a legacy one",
          effective({"briefing": True})["briefing_live"] is True and effective({"briefing": True})["briefing_time"] is None
          and effective({"briefing_live": False, "checkin_enabled": True})["briefing_live"] is False
          and effective({"checkin_enabled": True, "briefing_time": "10:00"})["briefing_time"] == "10:00"
          and all(DEFAULT_PREFERENCES[n] == v for n, v in (("briefing", False), ("briefing_time", None), ("briefing_midday", None),
                  ("briefing_evening", None), ("briefing_days", "daily"), ("briefing_live", True), ("briefing_all_clear", False),
                  ("briefing_weekly", None))), None)
    check("v099 the legacy keys stay valid and validated: a bad old value is still refused, an old file loads unedited through preferences()",
          _refuses(lambda: check_preferences({**DEFAULT_PREFERENCES, "checkin_time": "8:00"}))
          and _refuses(lambda: check_preferences({**DEFAULT_PREFERENCES, "checkin_days": "never"}))
          and _refuses(lambda: check_preferences({**DEFAULT_PREFERENCES, "briefing_days": "never"}))
          and _refuses(lambda: check_preferences({**DEFAULT_PREFERENCES, "briefing_weekly": 7}))
          and _refuses(lambda: check_preferences({**DEFAULT_PREFERENCES, "briefing_midday": "1pm"}))
          and _refuses(lambda: check_preferences({**DEFAULT_PREFERENCES, "briefing_live": 1})), None)
    k, clock, host = world("legacy_file", {"checkin_enabled": True, "checkin_time": "06:00"})
    check("v099 an old file whose check-in time is outside the waking window is refused naming briefing_time (the error follows the key now read)",
          _refuses(lambda: preferences(k.home), "briefing_time"), None)

    # -- the first write of a briefing key drops the legacy keys, and nothing changes meaning ------------------------
    k, clock, host = world("drop", {"brief": True, "checkin_enabled": True, "checkin_time": "08:30", "midday_checkin": True, "midday_time": "13:15",
                                    "checkin_days": "weekdays", "weekly_note": "kept"})
    path = k.home / "muse" / "PROACTIVE_PREFERENCES.md"
    path.write_text(path.read_text(encoding="utf-8") + "A synthetic prose line.\n", encoding="utf-8")
    before = preferences(k.home)
    snap = kernel_preferences.snapshot(k.home)
    shown = {n: snap["values"][n] for n in ("briefing", "briefing_time", "briefing_midday", "briefing_days", "briefing_live")}
    only_old = kernel_preferences.update(k.home, {"daily_max": 2}, expected_revision=snap["revision"])
    header_old = common.header(path.read_text(encoding="utf-8"))
    out = kernel_preferences.update(k.home, {"briefing_evening": "20:00"}, expected_revision=only_old["revision"])
    header = common.header(path.read_text(encoding="utf-8"))
    after = preferences(k.home)
    check("v099 a write that touches no briefing key keeps the legacy keys; the snapshot shows the migrated values",
          set(header_old) & set(LEGACY) == {"brief", "checkin_enabled", "checkin_time", "checkin_days", "midday_checkin", "midday_time"} and shown == {"briefing": True, "briefing_time": "08:30", "briefing_midday": "13:15",
                                                             "briefing_days": "weekdays", "briefing_live": True}, [shown, sorted(header_old)])
    check("v099 the first write of a briefing key drops all nine legacy keys in the same write, writes out what was read from them, keeps unknown keys and the prose",
          not any(n in header for n in LEGACY) and header["briefing"] is True and header["briefing_time"] == "08:30" and header["briefing_midday"] == "13:15"
          and header["briefing_days"] == "weekdays" and header["briefing_live"] is True and header["briefing_evening"] == "20:00"
          and header["weekly_note"] == "kept" and "A synthetic prose line." in path.read_text(encoding="utf-8") and out["valid"], header)
    check("v099 after the drop every effective Briefing value is what it was before (plus the one edit)",
          all(after[n] == before[n] for n in ("briefing", "briefing_time", "briefing_midday", "briefing_days", "briefing_live", "briefing_all_clear")
              if n != "briefing_evening") and after["briefing_evening"] == "20:00" and before["briefing_evening"] is None, None)
    k2, clock2, host2 = world("drop_new", {"daily_max": 3})
    kernel_preferences.update(k2.home, {"briefing": True}, expected_revision=kernel_preferences.snapshot(k2.home)["revision"])
    check("v099 a file without legacy keys gets exactly the keys written (no legacy copy materialised)",
          sorted(n for n in common.header((k2.home / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8")) if n.startswith("briefing")) == ["briefing"], None)
    check("v099 surface: PREFERENCES_UI and the chat schema carry the eight briefing keys and, of the nine legacy keys, only `brief` (an alias the current Dashboard switch writes)",
          all(n in surface.PREFERENCES_UI for n in ("briefing", "briefing_time", "briefing_midday", "briefing_evening", "briefing_days", "briefing_live",
                                                    "briefing_all_clear", "briefing_weekly"))
          and not any(n in surface.PREFERENCES_UI or n in surface.MAIN["preferences"][2]["properties"] for n in LEGACY if n != "brief")
          and surface.check_preferences_changes({"briefing": True, "briefing_time": "09:30", "briefing_weekly": 0, "briefing_midday": None})
          and _refuses(lambda: surface.check_preferences_changes({"checkin_enabled": True}), "not a field")
          and _refuses(lambda: surface.check_preferences_changes({"briefing_days": "monthly"})), None)

    k3, clock3, host3 = world("alias", {"brief": True, "checkin_enabled": True, "checkin_time": "08:00"})
    snap3 = kernel_preferences.snapshot(k3.home)
    kernel_preferences.update(k3.home, {"brief": False}, expected_revision=snap3["revision"])
    h3 = common.header((k3.home / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8"))
    check("v099 the old switch name still works: `brief` shows the master switch, and writing it sets `briefing` (dropping the legacy keys as any briefing write does)",
          snap3["values"]["brief"] is True and h3["briefing"] is False and "brief" not in h3 and "checkin_enabled" not in h3
          and preferences(k3.home)["brief"] is False, h3)

    # -- message equivalence: a brief-only file keeps the same message, the same key and no model run ----------------
    old_k, old_clock, old_host = world("eq_old", {"brief": True})
    new_k, new_clock, new_host = world("eq_new", {"briefing": True, "briefing_live": False})
    for kk, cc in ((old_k, old_clock), (new_k, new_clock)):
        fill(kk, day + 10 * H)
        cc[0] = day + 10 * H
        kk.tick()
    o, n = notes(old_k), notes(new_k)
    strip = lambda e: {x: v for x, v in e["payload"].items() if x not in ("followups", "created", "next_eligible", "verified_at", "dispatched_at")}  # noqa: E731
    check("v099 equivalence: a legacy brief-only file and its migrated file draft the same single notice (text, title, topic, key, priority, payload)",
          len(o) == len(n) == 1 and o[0]["payload"]["text"] == n[0]["payload"]["text"] and o[0]["natural_key"] == n[0]["natural_key"] == "brief:2026-11-05"
          and o[0]["payload"]["title"] == "Daily brief" and strip(o[0]) == strip(n[0])
          and o[0]["payload"]["text"].startswith("Good morning. Here's your Thursday:\nGoals due: Synthetic goal\nOn your list:\n1. Call the synthetic office today")
          and len(o[0]["payload"]["followups"]) == len(n[0]["payload"]["followups"]) == 1,
          [o[0]["payload"]["text"], n[0]["payload"]["text"]])
    host_msgs = [run_deliver(old_k, old_host), run_deliver(new_k, new_host)]
    check("v099 equivalence: the delivered messages are identical, and a brief-only file never wakes the check-in job (no slot row, no packet)",
          host_msgs[0] and host_msgs[0] == host_msgs[1] and old_k.build_packet("checkin")["id"] is None and old_k.store.meta("checkins") in (None, {})
          and not old_host.woken and not new_host.woken, host_msgs)
    old_k.tick()
    old_clock[0] += 2 * H
    old_k.tick()
    check("v099 equivalence: still one brief a day however often it ticks (the same key as before the upgrade, so none is sent twice across it)",
          len(notes(old_k)) == 1 and store_keys.briefing_notice_key("2026-11-05", "morning") == "brief:2026-11-05", None)

    # -- a check-in file: ONE message, the Store's sections then the live findings ------------------------------------
    k, clock, host = world("merged", {"brief": True, "checkin_enabled": True, "checkin_time": "08:00"})
    fill(k, day + 7 * H)
    at(k, clock, 7, 59)
    quiet_before = notes(k)
    at(k, clock, 8, 2)
    pk, item = packet(k)
    at(k, clock, 8, 5)
    still = notes(k)
    answer(k, pk, item)
    n = notes(k)
    text = n[0]["payload"]["text"] if n else ""
    check("v099 a brief and a check-in file give one message: nothing before the live run answers (it has the slot), then the sections and the findings together",
          not quiet_before and not still and item["slot"] == "morning" and len(n) == 1 and n[0]["natural_key"] == "brief:2026-11-05"
          and text.startswith("Good morning. Here's your Thursday:\nGoals due: Synthetic goal\n") and "On your list:\n1. Call the synthetic office today" in text
          and text.endswith("- The synthetic report is ready.\nI also checked Mail.")
          and n[0]["payload"].get("followups") and n[0]["payload"]["topic"] == "muse-brief", text)
    check("v099 no notice is ever written under the topic `checkin` any more, and that topic stays reserved",
          not [e for e in k.store.query("notice") if e["payload"].get("topic") == "checkin"] and "checkin" in notifier.RESERVED_TOPICS, None)

    # -- the live part: nothing, timeout, job off, circuit ---------------------------------------------------------------
    k, clock, host = world("nothing", {"checkin_enabled": True, "checkin_time": "08:00"})
    fill(k, day + 7 * H)
    at(k, clock, 8, 2)
    pk, item = packet(k)
    out = answer(k, pk, item, "nothing")
    n = notes(k)
    check("v099 the run answers `nothing`: the Store's sections go alone, in the same message shape as a brief",
          out["result"] == "drafted" and len(n) == 1 and "I also checked" not in n[0]["payload"]["text"]
          and n[0]["payload"]["text"].startswith("Good morning. Here's your Thursday:\nGoals due: Synthetic goal"), out)
    k, clock, host = world("timeout", {"checkin_enabled": True, "checkin_time": "08:00"})
    fill(k, day + 7 * H)
    at(k, clock, 8, 2)
    pk, item = packet(k)  # offered, never answered
    at(k, clock, 8, 15)
    waiting = notes(k)
    at(k, clock, 8, 23)
    sent = notes(k)
    late = answer(k, pk, item)
    check("v099 no answer in 20 minutes: the Store's sections go alone once; a late answer changes nothing and nothing is sent twice",
          not waiting and len(sent) == 1 and "I also checked" not in sent[0]["payload"]["text"] and late["result"] == "existing" and len(notes(k)) == 1, [waiting, late])
    for label, setup in (("job_off", lambda h, kk: h.cron_jobs.update({"daily-checkin": {"id": "job-checkin", "enabled": False}})),
                         ("job_missing", lambda h, kk: h.cron_jobs.pop("daily-checkin")),
                         ("no_live", None)):
        k, clock, host = world("direct_" + label, {"checkin_enabled": True, "checkin_time": "08:00", **({"briefing_live": False} if label == "no_live" else {})})
        fill(k, day + 7 * H)
        if setup:
            setup(host, k)
        at(k, clock, 8, 1)
        check(f"v099 live part {label}: the Store's sections go at the slot's start" + (", no model is asked" if label == "no_live" else ""),
              len(notes(k)) == 1 and (label != "no_live" or packet(k)[0]["id"] is None), label)
    k, clock, host = world("circuit", {"checkin_enabled": True, "checkin_time": "08:00"})
    fill(k, day + 7 * H)
    k.store.set_meta(packets.CIRCUIT, {"checkin": {"until": day + D, "local": "x", "why": "failed_runs"}})
    at(k, clock, 8, 1)
    check("v099 live part with the cost breaker open: the Store's sections go at once", len(notes(k)) == 1, None)
    k, clock, host = world("proactive_off", {"checkin_enabled": True, "checkin_time": "08:00", "proactive": False})
    fill(k, day + 7 * H)
    at(k, clock, 8, 1)
    check("v099 proactive false asks no live run (that answers to proactive, as check-ins did) but the Store's Briefing still goes, as the brief did",
          len(notes(k)) == 1 and packet(k)[0]["id"] is None, None)

    # -- an empty Briefing is silent; all-clear is opt-in ------------------------------------------------------------
    k, clock, host = world("empty_code", {"briefing": True, "briefing_live": False})
    at(k, clock, 10)
    k2, clock2, host2 = world("empty_live", {"briefing": True})
    at(k2, clock2, 7, 2)  # the morning Briefing without a time starts when the waking hours open (07:00 here)
    pk, item = packet(k2)
    answer(k2, pk, item, "nothing")
    k3, clock3, host3 = world("empty_clear", {"briefing": True, "briefing_live": False, "briefing_all_clear": True})
    at(k3, clock3, 10)
    check("v099 an empty Briefing (nothing in the Store, live off or `nothing`) sends nothing; briefing_all_clear sends the one short line",
          not notes(k) and not notes(k2) and len(notes(k3)) == 1 and notes(k3)[0]["payload"]["text"] == "Good morning. Here's your Thursday:\nNothing needs you today.", [notes(k3)])

    # -- slots: set time, midday only when due soon, evening is tomorrow ------------------------------------------------
    k, clock, host = world("slots", {"briefing": True, "briefing_live": False, "briefing_time": "08:00", "briefing_midday": "13:00",
                                     "briefing_evening": "20:30", "briefing_days": "weekdays"})
    commitments.add(k, "chat:b99:2", what="Tomorrow's synthetic errand", due_at=day + D + 10 * H, now=day - D)
    commitments.add(k, "chat:b99:3", what="Midday synthetic errand", due_at=day + 15 * H, now=day - D)
    at(k, clock, 7, 55)
    early = notes(k)
    at(k, clock, 8, 5)
    morning = notes(k)
    at(k, clock, 13, 5)
    midday = [e for e in notes(k) if e["natural_key"].endswith(":midday")]
    at(k, clock, 20, 35)
    evening = [e for e in notes(k) if e["natural_key"].endswith(":evening")]
    at(k, clock, 20, 35, 1)  # Friday night: tomorrow is a Saturday
    friday = [e for e in notes(k) if e["natural_key"].startswith("briefing:2026-11-06")]
    check("v099 a set time holds the morning Briefing until then; midday goes only with a follow-up due within 4 hours; the evening one lists tomorrow; "
          "weekdays skips the Friday night heads-up",
          not early and len(morning) == 1 and len(midday) == 1 and "Midday synthetic errand" in midday[0]["payload"]["text"]
          and len(evening) == 1 and evening[0]["payload"]["text"].startswith("Evening check-in:\nOn your list:\n1. Tomorrow's synthetic errand")
          and not friday and midday[0]["natural_key"] == "briefing:2026-11-05:midday", [early, midday, evening, friday])
    k, clock, host = world("midday_none", {"briefing": True, "briefing_live": False, "briefing_midday": "13:00"})
    at(k, clock, 13, 5)
    check("v099 a midday Briefing with nothing falling due is not drafted", not [e for e in notes(k) if e["natural_key"].endswith(":midday")], None)
    k, clock, host = world("cross", {"briefing": True, "briefing_live": False, "start_hour": 22, "end_hour": 6, "ordinary_per_day": 0})
    commitments.add(k, "chat:b99:4", what="Night synthetic errand", due_at=day + 40 * H, now=day - D)
    at(k, clock, 23)
    at(k, clock, 3, 0, 1)
    at(k, clock, 12, 0, 1)
    check("v099 a morning Briefing without a time keeps the daily brief's rule through a window across midnight: 23:00 and 03:00 each, noon none",
          sorted(e["natural_key"] for e in notes(k)) == ["brief:2026-11-05", "brief:2026-11-06"],
          [e["natural_key"] for e in notes(k)])
    check("v099 keys: the day of a daily brief or Briefing key, none for Brief me now",
          store_keys.briefing_day("brief:2026-11-05") == "2026-11-05" and store_keys.briefing_day("briefing:2026-11-05:midday") == "2026-11-05"
          and store_keys.briefing_day("briefing:now:1793000000") is None and store_keys.briefing_day("src:x") is None, None)
    check("v099 next_brief follows the morning time: a set time is the next such time, none without the switch",
          brief.next_brief({**DEFAULT_PREFERENCES, "briefing": True, "briefing_time": "08:00"}, day + 7 * H, UTC) == "2026-11-05T08:00:00+00:00"
          and brief.next_brief({**DEFAULT_PREFERENCES, "briefing": True, "briefing_time": "08:00"}, day + 9 * H, UTC) == "2026-11-06T08:00:00+00:00"
          and brief.next_brief(DEFAULT_PREFERENCES, day, UTC) is None, None)

    # -- Brief me now: the same route, the sections plus the findings, urgent, the same failure note ----------------------
    k, clock, host = world("now", {"briefing": True})
    fill(k, day + 12 * H)
    clock[0] = day + 3 * H  # at night, with the waking hours closed
    k.tick()
    asked = checkins.request(k, clock[0])
    pk, item = packet(k)
    answer(k, pk, item)
    n = notes(k)[0]
    check("v099 Brief me now (same route): one urgent notice at night, the Store's sections and the findings, key briefing:now:<epoch>, not rationed",
          asked["result"] == "requested" and item["slot"] == "now" and n["payload"]["priority"] == "urgent" and n["payload"]["asked"]
          and n["natural_key"].startswith("briefing:now:") and "On your list:" in n["payload"]["text"] and "I also checked" in n["payload"]["text"]
          and n["payload"]["text"].startswith("Here's your check-in:\n") and n["payload"]["next_eligible"] <= clock[0]
          and notifier.spent_today(k.store, "urgent", clock[0], k.tz()) == 0, n["payload"]["text"])
    k, clock, host = world("now_fail", {"briefing": True})
    clock[0] = day + 12 * H
    checkins.request(k, clock[0])
    clock[0] += 21 * 60
    k.tick()
    n = notes(k)
    check("v099 Brief me now unanswered in 20 minutes: one plain failure note under the Briefing topic and the same status",
          len(n) == 1 and n[0]["payload"]["text"].startswith("Brief me now did not finish") and n[0]["natural_key"].endswith(":failed")
          and checkins.status(k.store, clock[0])["state"] == "failed", [e["payload"]["text"] for e in n])

    # -- health, setup ----------------------------------------------------------------------------------------------------------
    k, clock, host = world("health", {"checkin_enabled": True, "checkin_time": "08:00"})
    at(k, clock, 8, 2)
    packet(k)
    at(k, clock, 11, 30)
    item = invariants.checkin_missed(k.store, host.cron_jobs["daily-checkin"], clock[0])
    check("v099 Health checkin_missed keeps its id and speaks of Briefings: a live slot unanswered after 185 minutes",
          item["id"] == "checkin_missed" and item["level"] == "low" and "Briefings" in item["detail"] and "briefing_live" in item["fix"], item)
    check("v099 first-run setup offers the `briefing` helper, not the legacy keys",
          "briefing" in companion.SETUP["helpers"] and "brief" not in companion.SETUP["helpers"] and "checkin_enabled" not in companion.SETUP["helpers"], companion.SETUP["helpers"])
    check("v099 the check-in job prompt speaks of the Briefing and stays within 15 lines",
          "Briefing" in (ROOT / "prompts/jobs/checkin.md").read_text(encoding="utf-8")
          and len((ROOT / "prompts/jobs/checkin.md").read_text(encoding="utf-8").strip().splitlines()) <= 15, None)
    return k


def _refuses(fn, text=""):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - the refusal may be a ValueError or a DomainError
        return text in str(exc)
    return False


def _loads(base, stored):
    from hermes_muse.kernel.common import preferences
    (base / "leftover").mkdir()
    prefs = preferences(make_home(base / "leftover", stored))
    return prefs["briefing"] is True and prefs["briefing_midday"] is None and prefs["briefing_evening"] is None
