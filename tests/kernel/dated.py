"""Kernel acceptance part: v0.9.8 F9/F10, dated items from sources (travel, renewals and trials), synthetic data only."""
import json

from kernel._common import *  # noqa: E402,F401,F403


def part_v098_dated(base):
    from hermes_muse import surface
    from hermes_muse.kernel import dated, followups, journal
    from hermes_muse.kernel.store import keys as store_keys

    host = FakeHost(lambda: T0)

    def make(name, **prefs):
        kk = Kernel(make_home(base / name, prefs), adapter=host, clock=lambda: T0)
        return kk, kk.build_packet("patrol", T0)

    def see(kk, pk, items, now=T0):
        return kk.observe(pk["id"], "mail:work", items, now=now)

    def rows(kk, state=None):
        return kk.store.query("dated", state=state) if state else kk.store.query("dated")

    def notices(kk):
        return [n for n in kk.store.query("notice") if n["payload"].get("topic") == notifier.DATES_TOPIC and n["payload"].get("evidence", [""])[0].startswith("dated:")]

    def texts(kk):
        return sorted(n["payload"]["text"] for n in notices(kk))

    # -- capture: validation, switches, privacy -------------------------------------------------------
    k, p = make("travel", travel=True)
    good = {"type": "departure", "at": T0 + 3 * D}
    see(k, p, [{"title": "Flight to Oslo", "upstream_id": "m1", "dated": good}])
    check("v098 dated: travel on keeps a departure and creates one upcoming row with deadline at + 1 day",
          len(rows(k, "upcoming")) == 1 and rows(k)[0]["deadline"] == T0 + 4 * D and rows(k)[0]["payload"]["type"] == "departure"
          and rows(k)[0]["natural_key"] == store_keys.dated_key("mail:work", "m1", "departure"), rows(k))
    see(k, p, [{"title": "Netflix renews", "upstream_id": "m2", "dated": {"type": "renews", "at": T0 + 3 * D}}])
    check("v098 dated: a type whose switch is off is dropped without an error and makes no row", len(rows(k)) == 1, rows(k))

    def refused(raw):
        try:
            see(k, p, [{"title": "Bad", "upstream_id": "bad", "dated": raw}])
        except ValueError as exc:
            return str(exc)
        return None

    check("v098 dated: an amount, a code or an address is an error that names the allowed fields",
          all("only type, at and ends" in (refused({**good, f: "x"}) or "") for f in ("amount", "confirmation", "address")), refused({**good, "amount": "9"}))
    check("v098 dated: unknown type, non-numeric (or boolean) at, ends before at and a non-object are errors",
          all(refused(r) for r in ({"type": "flight", "at": T0 + D}, {**good, "at": "tomorrow"}, {**good, "at": True}, {**good, "ends": T0}, "soon")), None)
    n_before = len(rows(k))
    for bad_at in (T0 - 60, T0 + 401 * D):
        see(k, p, [{"title": "Out of range", "upstream_id": f"r{bad_at}", "dated": {**good, "at": bad_at}}])
    see(k, p, [{"title": "No id", "dated": good}])
    check("v098 dated: `at` in the past or beyond 400 days, or an item without the source's own id, is dropped", len(rows(k)) == n_before, len(rows(k)))
    see(k, p, [{"title": "Return flight", "upstream_id": "m3", "dated": {"type": "return", "at": T0 + 9 * D, "ends": T0 + 9 * D + H}}])
    check("v098 dated: ends is kept when not before at", [r["payload"]["ends"] for r in rows(k) if r["payload"]["type"] == "return"] == [T0 + 9 * D + H], None)

    k2, p2 = make("amounts", renewals=True)
    see(k2, p2, [{"title": "Netflix renews $15.99 per month, ref ABCD1234", "upstream_id": "n1", "dated": {"type": "renews", "at": T0 + 9 * D}},
                  {"title": "Netflix renews, paid with 4111 1111 1111 1111", "upstream_id": "n2", "dated": {"type": "renews", "at": T0 + 9 * D}}])
    title = rows(k2)[0]["payload"]["title"]
    check("v098 dated: the stored title keeps no amount or booking code, and a title holding a card number keeps no row", "15.99" not in title and "ABCD1234" not in title and "Netflix renews" in title
          and len(rows(k2)) == 1, title)

    off, po = make("off")
    see(off, po, [{"title": "Flight", "upstream_id": "m1", "dated": good}])
    check("v098 dated: with both switches off nothing is kept or stored", rows(off) == [] and "dated" not in off.store.get(po["id"])["payload"]["observed"][0], None)

    k3, p3 = make("private", travel=True)
    page = k3.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "secretia.md").write_text("# Secretia Voss\nSensitive: yes\n", encoding="utf-8")
    see(k3, p3, [{"title": "Trip with Secretia Voss", "upstream_id": "s1", "dated": good}, {"title": "Hospital diagnosis appointment", "upstream_id": "s2", "dated": good},
                 {"title": "Flight home", "upstream_id": "s3", "dated": good}])
    check("v098 dated: a title naming a Sensitive person, or a sensitive word, keeps no row", [r["payload"]["title"] for r in rows(k3)] == ["Flight home"], rows(k3))

    # -- one row per booking, a reschedule patches it, a tombstone refuses ------------------------------
    k4, p4 = make("moves", renewals=True)
    see(k4, p4, [{"title": "Trial", "upstream_id": "t1", "dated": {"type": "trial_ends", "at": T0 + 2 * D}}])
    dated.tick(k4, T0)
    first = notices(k4)
    version = rows(k4)[0]["version"]
    see(k4, p4, [{"title": "Trial", "upstream_id": "t1", "dated": {"type": "trial_ends", "at": T0 + 2 * D}}], now=T0 + 60)
    check("v098 dated: the same mail again changes nothing (one row, same version)", len(rows(k4)) == 1 and len(first) == 1 and rows(k4)[0]["version"] == version, version)
    see(k4, p4, [{"title": "Trial", "upstream_id": "t1", "dated": {"type": "trial_ends", "at": T0 + 9 * D}}], now=T0 + 120)
    moved = rows(k4)[0]
    check("v098 dated: a later mail that moves the date patches `at` and the deadline and withdraws the unsent reminder",
          len(rows(k4)) == 1 and moved["payload"]["at"] == T0 + 9 * D and moved["deadline"] == T0 + 10 * D
          and k4.store.get(first[0]["id"])["state"] == "withdrawn", [moved["payload"], k4.store.get(first[0]["id"])["state"]])

    # -- the reminders: leads, text, topic, never late --------------------------------------------------
    k5, p5 = make("leads", renewals=True, travel=True)
    see(k5, p5, [{"title": "Trial A", "upstream_id": "a", "dated": {"type": "trial_ends", "at": T0 + 2 * D}},
                 {"title": "Plan B", "upstream_id": "b", "dated": {"type": "renews", "at": T0 + 7 * D}},
                 {"title": "Domain C", "upstream_id": "c", "dated": {"type": "expires", "at": T0 + 14 * D}},
                 {"title": "Hotel D", "upstream_id": "d", "dated": {"type": "hotel_check_in", "at": T0}},
                 {"title": "Train E", "upstream_id": "e", "dated": {"type": "return", "at": T0 + H}}])
    check("v098 dated: tick drafts the 2-day trial lead, the 7-day renewal, the 14-day expiry, a same-day check-in and return, one each",
          dated.tick(k5, T0) == 5 and len(notices(k5)) == 5 and all(n["payload"]["topic"] == "muse-dates" for n in notices(k5)), texts(k5))
    t = texts(k5)
    check("v098 dated: the texts say what happens, when, and that Muse never changes anything",
          any(s.startswith("Trial ends in 2 days (") and s.endswith("Trial A. Keep it or cancel it, your call; I can't change subscriptions.") for s in t)
          and any(s.startswith("Renews in 7 days (") and "Plan B." in s for s in t) and any(s.startswith("Expires in 14 days (") and "that part's yours." in s for s in t)
          and any(s.startswith("Hotel check-in today (") for s in t) and any(s.startswith("Return today (") for s in t), t)
    check("v098 dated: the same tick again drafts nothing (one notice per lead)", dated.tick(k5, T0 + 60) == 0 and len(notices(k5)) == 5, None)
    one_n = notices(k5)[0]
    check("v098 dated: a reminder cites its row as evidence, has key dated:<id>:<lead>:<at> and expires at the end of its own day",
          one_n["payload"]["evidence"][0].startswith("dated:") and one_n["natural_key"].startswith(one_n["payload"]["evidence"][0] + ":")
          and (one_n["payload"].get("expires") or one_n["deadline"]) <= T0 + 14 * H + 1, [one_n["natural_key"], one_n["deadline"]])
    k6, p6 = make("missed", renewals=True)
    see(k6, p6, [{"title": "Plan", "upstream_id": "b", "dated": {"type": "renews", "at": T0 + 10 * D}}])
    check("v098 dated: a lead that was missed is never sent late (day 5 before: nothing; day 7 and day 1 before: one each)",
          dated.tick(k6, T0) == 0 and dated.tick(k6, T0 + 3 * D) == 1 and dated.tick(k6, T0 + 4 * D) == 0 and dated.tick(k6, T0 + 9 * D) == 1 and len(notices(k6)) == 2, texts(k6))
    k7, p7 = make("timed", travel=True)
    at = T0 + D  # tomorrow 10:00 local
    see(k7, p7, [{"title": "Flight X", "upstream_id": "f", "dated": {"type": "departure", "at": at}},
                 {"title": "Hotel Y", "upstream_id": "g", "dated": {"type": "check_in_opens", "at": at}}])
    morning = dated.tick(k7, T0 + 8 * H - 60)  # 17:59 the day before
    evening = dated.tick(k7, T0 + 8 * H)       # 18:00: the evening lead of the departure
    three = dated.tick(k7, at - 3 * H + 60)
    opens = dated.tick(k7, at + 60)
    late = dated.tick(k7, at + 2 * H)
    t7 = notices(k7)
    check("v098 dated: departure leads are the evening before (from 18:00), then 3 hours before; check-in opens exactly at its time; nothing after",
          (morning, evening, three, opens, late) == (0, 1, 1, 1, 0)
          and any(n["payload"]["text"].startswith("Departure tomorrow (") for n in t7) and any(n["payload"]["text"].startswith("Departure in 3 hours: Flight X") for n in t7)
          and any(n["payload"]["text"].startswith("Check-in opens now: Hotel Y. I never check in for you.") for n in t7), texts(k7))
    check("v098 dated: only the exact-time reminders (3 hours before, check-in opens) carry on_time",
          sorted(bool(n["payload"].get("on_time")) for n in t7) == [False, True, True], [n["payload"].get("on_time") for n in t7])
    quiet = {"start_hour": 9, "end_hour": 22, "start_minute": 0, "end_minute": 0, "timed_reminders_quiet_hours": True}
    check("v098 dated: on_time opens the waking window for muse-dates under timed_reminders_quiet_hours, and for no other code topic",
          notifier.topic_prefs(quiet, "muse-dates", True)["start_hour"] == 0 and notifier.topic_prefs(quiet, "muse-dates", False)["start_hour"] == 9
          and notifier.topic_prefs({**quiet, "timed_reminders_quiet_hours": False}, "muse-dates", True)["start_hour"] == 9
          and notifier.topic_prefs(quiet, "muse-loops", True)["start_hour"] == 9, None)
    k8, p8 = make("switchoff", travel=True)
    see(k8, p8, [{"title": "Flight", "upstream_id": "f", "dated": {"type": "return", "at": T0 + 2 * H}}])
    (k8.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"travel": false} -->\n', encoding="utf-8")
    check("v098 dated: turning the switch off stops the reminders and the list (the row stays until it expires)",
          dated.tick(k8, T0 + H) == 0 and dated.items(k8, T0 + H) == [] and len(rows(k8, "upcoming")) == 1, None)

    # -- follow-ups provider ------------------------------------------------------------------------------
    k9, p9 = make("followups", renewals=True)
    see(k9, p9, [{"title": "Gym trial", "upstream_id": "g1", "dated": {"type": "trial_ends", "at": T0 + 3 * D}},
                 {"title": "Far away", "upstream_id": "g2", "dated": {"type": "renews", "at": T0 + 30 * D}}])
    listed = dated.items(k9, T0)
    row9 = next(r for r in rows(k9) if r["payload"]["title"] == "Gym trial")
    check("v098 dated.items: upcoming within 14 days only, row shape {ref, kind, title, when, state, verbs}, snooze not offered",
          len(listed) == 1 and listed[0] == {"ref": row9['id'], "kind": "dated", "title": "Gym trial", "when": T0 + 3 * D, "state": "upcoming",
                                              "verbs": ["done", "drop"]} and followups.SOURCES["dated"].items is dated.items, listed)
    dated.tick(k9, T0 + D + 1)  # the 2-day lead
    pending = notices(k9)
    refusals = []
    for verb in ("snooze", "undo", "later"):
        try:
            dated.act(k9, row9["id"], verb, T0 + 10)
        except ValueError:
            refusals.append(verb)
    check("v098 dated.act: snooze (and any unknown verb) is refused and changes nothing", refusals == ["snooze", "undo", "later"] and k9.store.get(row9["id"])["state"] == "upcoming", refusals)
    done = dated.act(k9, row9["id"], "done", T0 + 20)
    after = k9.store.get(row9["id"])
    check("v098 dated.act done: the row is marked handled in the same step, unsent reminders are withdrawn, the list is empty",
          done["verb"] == "done" and after["payload"]["handled"] == {"verb": "done", "at": T0 + 20}
          and all(k9.store.get(n["id"])["state"] == "withdrawn" for n in pending) and dated.items(k9, T0 + 30) == [], after["payload"])
    check("v098 dated.act: a handled item cannot be handled again", followups_refused(lambda: dated.act(k9, row9["id"], "drop", T0 + 40)), None)
    check("v098 dated.undo: refused after 600 s", followups_refused(lambda: dated.undo(k9, row9["id"], T0 + 20 + followups.UNDO + 1)), None)
    back = dated.undo(k9, row9["id"], T0 + 20 + followups.UNDO)
    restored = k9.store.get(row9["id"])
    check("v098 dated.undo: allowed up to 600 s; the row is listed again with its deadline and the mark cleared",
          back["state"] == "upcoming" and restored["deadline"] == row9["deadline"] and restored["payload"]["handled"] is None
          and len(dated.items(k9, T0 + 700)) == 1, restored)
    check("v098 dated.undo: nothing to undo on an unhandled row", followups_refused(lambda: dated.undo(k9, row9["id"], T0 + 700)), None)
    dated.act(k9, row9["id"], "drop", T0 + 800)
    dated.tick(k9, T0 + 800 + followups.UNDO)
    still = k9.store.get(row9["id"])["state"]
    dated.tick(k9, T0 + 800 + followups.UNDO + 1)
    settled = k9.store.get(row9["id"])
    check("v098 dated: a handled row settles into dismissed (done for Done) only after the Undo window, and a settled row cannot be undone",
          still == "upcoming" and settled["state"] == "dismissed" and followups_refused(lambda: dated.undo(k9, row9["id"], T0 + 800 + followups.UNDO + 2)), settled["state"])
    k9b, p9b = make("settle", renewals=True)
    see(k9b, p9b, [{"title": "Plan", "upstream_id": "q", "dated": {"type": "renews", "at": T0 + 5 * D}}])
    dated.act(k9b, rows(k9b)[0]["id"], "done", T0)
    dated.tick(k9b, T0 + followups.UNDO + 1)
    check("v098 dated: Done settles into the done state", rows(k9b)[0]["state"] == "done", rows(k9b)[0]["state"])
    page9 = k9.home / "muse" / "memory" / "people"
    page9.mkdir(parents=True)
    (page9 / "x.md").write_text("# Gym Person\nSensitive: yes\n", encoding="utf-8")
    see(k9, p9, [{"title": "Gym Person trial", "upstream_id": "g3", "dated": {"type": "trial_ends", "at": T0 + 3 * D}}])
    (page9 / "x.md").write_text("# Gym\nSensitive: yes\n", encoding="utf-8")
    check("v098 dated.items: a title that names a Sensitive person is not listed", all("Gym Person" not in i["title"] for i in dated.items(k9, T0 + 1000)), dated.items(k9, T0 + 1000))

    # -- forget, journal, packet copies --------------------------------------------------------------------
    k10, p10 = make("forget", renewals=True)
    see(k10, p10, [{"title": "Secret trial", "upstream_id": "z1", "dated": {"type": "trial_ends", "at": T0 + 2 * D}}])
    dated.tick(k10, T0)
    target = rows(k10)[0]
    records.forget(k10, target, now=T0 + 5)
    copies = json.dumps([pk["payload"].get("observed") for pk in k10.store.query("packet")])
    see(k10, p10, [{"title": "Secret trial", "upstream_id": "z1", "dated": {"type": "trial_ends", "at": T0 + 2 * D}}], now=T0 + 10)
    blob = json.dumps(k10.store.get(p10["id"])["payload"]["observed"])
    check("v098 forget(kind=dated): title and upstream id blank in the row, the reminder and the stored packet copy; a later mail cannot rebuild it",
          k10.store.get(target["id"])["payload"]["title"] == "" and "Secret trial" not in json.dumps([n["payload"] for n in notices(k10)])
          and len(rows(k10)) == 1 and k10.store.get(target["id"])["state"] == "dismissed", blob)
    check("v098 forget(kind=dated): the packet copies written before the forget are blank (title, upstream id, dated)",
          "Secret trial" not in copies and '"upstream_id": "z1"' not in copies and '"at"' not in copies, copies)
    k11, p11 = make("journal", renewals=True)
    see(k11, p11, [{"title": "Trial", "upstream_id": "j1", "dated": {"type": "trial_ends", "at": T0 + 2 * D}}])
    k11.submit(p11["id"], [], T0 + 1)
    scrubbed = journal.scrub_observed(k11, T0 + 33 * D)
    blank = k11.store.get(p11["id"])["payload"]["observed"][0]
    check("v098 journal: the 30-day blanking clears the `dated` object with the title", scrubbed == 1 and blank["dated"] is None and blank["title"] is None, blank)

    # -- the model surface and the read side ---------------------------------------------------------------
    props = surface.DATED["properties"]
    check("v098 surface.DATED: type enum is every dated type, at and ends are numbers, nothing else is allowed",
          props["type"]["enum"] == list(dated.ALL) and props["at"]["type"] == "number" and set(props) == {"type", "at", "ends"}
          and surface.DATED["additionalProperties"] is False and surface.DATED["required"] == ["type", "at"], surface.DATED)
    from hermes_muse.surface import Surface
    read = lambda who: json.dumps(Surface(k4).handle("muse_manage", {"action": "read", "data": {"kind": "dated"}}, {"kind": who, "session_id": "d1"}), default=str)
    check("v098 read(kind=dated) lists the rows for the user", "Trial" in read("user"), read("user")[:200])
    return k


def followups_refused(fn):
    try:
        fn()
    except (ValueError, KeyError):
        return True
    return False
