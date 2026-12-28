"""Kernel acceptance part: 1.0.25 (people nudges: a person's usual rhythm learned from the user's own mentions, a birthday tie-in, buttons, a packed day, caps, privacy,
forget). Synthetic neutral names; every time is relative to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0125(base):
    from hermes_muse.kernel import candidates, commitments, dates, offers, pacing, touch

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    n = [0]

    def world(pages=(), said=(), prefs=None):
        """pages: (file, text, age in days); said: (text, days ago) captured as the user's own signals."""
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host.rows = []
        home = make_home(base / f"w{n[0]}", {"keep_in_touch": True, "clock": "12h", "start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None,
                                             "daily_max": None, "min_gap_minutes": 0, **(prefs or {})})
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        for rel, text, age in pages:
            f = home / "muse" / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
            os.utime(f, (T0 - age * D, T0 - age * D))
        for text, ago in said:
            host.add("chat", "user", text, T0 - ago * D)
        k.store.set_meta("intake_since", T0 - 400 * D)
        intake.capture(k, T0)
        return k

    def weekly(name, last_ago, count=8):
        return [(f"met {name} for coffee", last_ago + 7 * i) for i in range(count)]

    def notes(k):
        return [e for e in k.store.query("notice") if (e["payload"].get("evidence") or [""])[0].startswith("touch:")]

    def claim(k, now):
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{now}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    sara, tom = "memory/people/sara.md", "memory/people/tom.md"
    page = lambda rel, name, extra="": (rel, f"# {name}\n\n{extra}", 200)

    # -- the rhythm: median gap, clamp, a Cadence line wins ------------------------------------------------------------
    ords = lambda gaps: [sum(gaps[:i]) for i in range(len(gaps) + 1)]
    check("1.0.25 rhythm: the median gap of the distinct mention days; three days is too thin",
          touch.usual(ords([7, 7, 14])) == 7 and touch.usual(ords([1, 30, 30])) == 30 and touch.usual(ords([7, 7])) is None, [touch.usual(ords([7, 7, 14])), touch.usual(ords([7, 7]))])
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    r = touch.overdue(k, T0, learn=True)
    check("1.0.25 rhythm: weekly mentions give twice the gap, clamped to at least 21 days; silent 35 days is 14 days over",
          len(r) == 1 and r[0]["inferred"] and r[0]["cadence"] == 21 and round(r[0]["over"] / D) == 14 and r[0]["usual"] == 7, r and {x: r[0][x] for x in ("cadence", "over", "usual")})
    check("1.0.25 rhythm: Follow-ups and the old overdue list stay as they were (only a Cadence line puts a page there)",
          touch.overdue(k, T0) == [] and touch.items(k, T0) == [], touch.items(k, T0))
    k = world([page(sara, "Sara")], [("coffee with Sara", 70 + 20 * i) for i in range(4)])
    r = touch.overdue(k, T0, learn=True)
    check("1.0.25 rhythm: a gap of 20 days gives twice that, 40 days", len(r) == 1 and r[0]["cadence"] == 40 and round(r[0]["usual"]) == 20, r and r[0]["cadence"])
    k = world([page(sara, "Sara", "Cadence: every 2 weeks\n")], weekly("Sara", 35))
    r = touch.overdue(k, T0, learn=True)
    check("1.0.25 rhythm: a Cadence line always wins over the learned one", len(r) == 1 and not r[0]["inferred"] and r[0]["cadence"] == 14, r and r[0]["cadence"])

    k = world([page(sara, "Sara")], [("trip with Sara", 35 + i) for i in range(5)])
    check("1.0.25 rhythm: five mention days in a row (a trip) span under 28 days, so no 'usually' is learned and nothing is nudged",
          touch.usual(ords([1, 1, 1, 1])) is None and touch.overdue(k, T0, learn=True) == [] and touch.tick(k, T0) == 0, touch.overdue(k, T0, learn=True))

    # -- end to end: weekly person silent for five weeks -> one human note with buttons -> tap -> reminder -----------------
    k = world([page(sara, "Sara"), page(tom, "Tom")], weekly("Sara", 35))
    sent = touch.tick(k, T0)
    e = notes(k)[0]
    p = e["payload"]
    check("1.0.25 nudge: one note, human words, the usual rhythm and an offer to remind on the weekend",
          sent == 1 and len(notes(k)) == 1 and p["text"].startswith("You haven't mentioned Sara in about 5 weeks \u2014 usually it's every week or so.")
          and p["text"].endswith("Want a reminder to reach out on Saturday at 10 AM?") and p["topic"] == "muse-loops" and p["offers"] and p["nudge"], p["text"])
    check("1.0.25 nudge: buttons are the reminder (12-hour), We talked recently and Not now last",
          [i["label"] for i in p["offer_items"]] == ["Remind me Sat 10 AM", "We talked recently", "Not now"], [i["label"] for i in p["offer_items"]])
    check("1.0.25 nudge: nothing mechanical in the words", not any(w in p["text"].lower() for w in ("cadence", "exceeded", "overdue", "median")), p["text"])
    check("1.0.25 nudge: a second tick the same day drafts nothing", touch.tick(k, T0 + 60) == 0 and len(notes(k)) == 1, None)
    check("1.0.25 nudge: a note no packed day touches is delivered", claim(k, T0) == [e["id"]], k.store.get(e["id"])["state"])
    out = offers.take(k, e["id"], "Remind me Sat 10 AM", T0 + 60)
    made = k.store.query("commitment")
    check("1.0.25 tap: the reminder is set for Saturday 10:00 local, timed, from the offer",
          out == "recorded" and len(made) == 1 and made[0]["payload"]["due_at"] == T0 + 2 * D and made[0]["payload"]["timed"] and made[0]["payload"]["what"] == "Reach out to Sara"
          and made[0]["payload"]["origin"] == "offer", [made and made[0]["payload"]])
    check("1.0.25 tap: the card says so and the same tap again changes nothing", "Reminder set for Sat 10 AM." in offers.note(k.store.get(e["id"])["payload"], T0 + 61, k.tz())
          and offers.take(k, e["id"], "Remind me Sat 10 AM", T0 + 70) == "unchanged" and len(k.store.query("commitment")) == 1, None)
    h = keys_hash(sara)
    check("1.0.25 per-person cooldown: the page rests for its whole learned cadence and the weekly cap keeps the next one out",
          touch.tick(k, T0 + 8 * D) == 0 and (k.store.meta(touch.INFERRED) or 0) == T0, k.store.meta(touch.INFERRED))
    # We talked recently
    k2 = world([page(sara, "Sara")], weekly("Sara", 35))
    touch.tick(k2, T0)
    e2 = notes(k2)[0]
    claim(k2, T0)
    offers.take(k2, e2["id"], "We talked recently", T0 + 60)
    row = k2.store.meta("touch")[h]
    check("1.0.25 tap: We talked recently is a Done on the page (last contact now, with its undo) and the card thanks them",
          row["done_at"] == T0 + 60 and row["undo"]["verb"] == "done" and touch.overdue(k2, T0 + 120, learn=True) == []
          and "count that as in touch" in offers.note(k2.store.get(e2["id"])["payload"], T0 + 61, k2.tz()), row)
    offers.take(k2, e2["id"], "Not now", T0 + 62)
    check("1.0.25 tap: Not now afterwards only closes the rest", k2.store.meta("touch")[h]["done_at"] == T0 + 60, None)

    # -- the birthday tie-in ---------------------------------------------------------------------------------------------------
    k = world([page(sara, "Sara"), page(tom, "Tom")], [*weekly("Sara", 35), *weekly("Tom", 60)])
    dates.add(k, "chat:bd", label="Sara's birthday", month=11, day=12, kind="birthday", now=T0)
    touch.tick(k, T0)
    p = notes(k)[0]["payload"]
    check("1.0.25 birthday: the page whose birthday is within 14 days goes first (though Tom is longer silent) and its date joins the words",
          "Sara" in p["text"] and "and Sara's birthday is in 2 weeks (Thu 12 Nov)." in p["text"] and p["text"].count("Sara") >= 2, p["text"])
    check("1.0.25 birthday: the offered time is the weekend, as the birthday is later", p["offer_items"][0]["label"] == "Remind me Sat 10 AM", p["offer_items"][0]["label"])
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    dates.add(k, "chat:bd", label="Sara's birthday", month=10, day=30, kind="birthday", now=T0)
    touch.tick(k, T0)
    p = notes(k)[0]["payload"]
    check("1.0.25 birthday: tomorrow's birthday morning comes before the weekend and is named", "birthday is tomorrow (Fri 30 Oct)" in p["text"]
          and p["offer_items"][0]["label"] == "Remind me tomorrow 10 AM", [p["text"], p["offer_items"][0]["label"]])
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    dates.add(k, "chat:bd", label="Sara's birthday", month=12, day=20, kind="birthday", now=T0)
    dates.add(k, "chat:ann", label="Sara anniversary", month=11, day=5, kind="anniversary", now=T0)
    touch.tick(k, T0)
    check("1.0.25 birthday: a birthday far off or another kind of date is not mentioned", "birthday" not in notes(k)[0]["payload"]["text"]
          and "anniversary" not in notes(k)[0]["payload"]["text"], notes(k)[0]["payload"]["text"])

    # -- thin data and a Cadence line behave as before ------------------------------------------------------------------------------------
    k = world([page(sara, "Sara"), (tom, "# Tom\n\nCadence: every 2 weeks\n", 60)], [("coffee with Sara", 40), ("Sara again", 47), ("Sara", 54), ("Tom is away", 27)])
    touch.tick(k, T0)
    ns = notes(k)
    check("1.0.25 thin data: three mention days teach nothing, so Sara is not nudged; Tom's Cadence line gives the old words (plus the offer)",
          len(ns) == 1 and ns[0]["payload"]["text"].startswith("It's been about 4 weeks since you last mentioned Tom (you wanted every 2 weeks).")
          and "usually" not in ns[0]["payload"]["text"], [e["payload"]["text"] for e in ns])

    # -- Sensitive and hidden pages never ---------------------------------------------------------------------------------------------
    k = world([page(sara, "Sara", "Sensitive: yes\n"), page(tom, "Tom", "Aliases: Sara\n")], [*weekly("Sara", 35), *weekly("Tom", 35)])
    dates.add(k, "chat:bd", label="Sara's birthday", month=11, day=12, kind="birthday", now=T0)
    check("1.0.25 privacy: a Sensitive page and a page that names it are never nudged and their birthday never joins",
          touch.tick(k, T0) == 0 and notes(k) == [] and touch.overdue(k, T0, learn=True) == [], touch.overdue(k, T0, learn=True))
    k = world([page(sara, "Sara"), page("memory/people/uma.md", "# Uma\n\nSensitive: yes\n")], weekly("Sara", 35))
    dates.add(k, "chat:bd", label="Uma and Sara birthday", month=11, day=12, kind="birthday", now=T0)
    touch.tick(k, T0)
    check("1.0.25 privacy: a birthday label that names a hidden person is not used", "birthday" not in notes(k)[0]["payload"]["text"], notes(k)[0]["payload"]["text"])
    k = world([page(sara, "Sara")], weekly("Sara", 35), {"keep_in_touch": False})
    check("1.0.25 switch: keep_in_touch off runs nothing and stores nothing", touch.tick(k, T0) == 0 and not notes(k) and k.store.meta("touch_day") is None
          and k.store.meta(touch.INFERRED) is None, None)

    # -- a packed day holds it, a normal one does not ---------------------------------------------------------------------------------
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    for i in range(5):
        commitments.add(k, f"chat:t{i}", kind="reminder", what=f"Errand {i}", due_at=T0 + (2 + i) * H, timed=True, now=T0 - D)
    touch.tick(k, T0)
    e = notes(k)[0]
    got = claim(k, T0)
    after = k.store.get(e["id"])
    check("1.0.25 packed day: the nudge waits for tomorrow, logged as busy_day, and is delivered then",
          not got and after["payload"]["next_eligible"] > T0 + 12 * H and [d["reason"] for d in candidates.decisions_of(k.store, e["id"])][-1] == "busy_day"
          and claim(k, after["payload"]["next_eligible"] + 1) == [e["id"]] and pacing.nudge(e["payload"]) and pacing.nice(e["payload"]),
          [got, after["payload"].get("next_eligible")])
    check("1.0.25 packed day: an ordinary code reminder is not held by it", not pacing.nudge({"topic": "muse-commitment"}) and not pacing.nice({"topic": "muse-commitment"}), None)

    # -- held to a later day: no stale time (drafted Friday 8 PM for Saturday 10 AM, a packed Saturday, delivered Sunday) ---------------------------------------
    fri = T0 + D + 10 * H  # Fri 30 Oct 20:00
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    for i in range(5):  # five timed things on Saturday 31 Oct
        commitments.add(k, f"chat:t{i}", kind="reminder", what=f"Errand {i}", due_at=T0 + 2 * D + (1 + i) * H, timed=True, now=T0 - D)
    touch.tick(k, fri)
    e = notes(k)[0]
    check("1.0.25 late: drafted Friday 8 PM it offers Saturday 10 AM", e["payload"]["offer_items"][0]["label"] == "Remind me tomorrow 10 AM" and "tomorrow at 10 AM" in e["payload"]["text"], e["payload"]["text"])
    sat = T0 + 2 * D + 6 * H  # Saturday 16:00, packed
    check("1.0.25 late: the packed Saturday holds it", claim(k, sat) == [] and k.store.get(e["id"])["payload"]["next_eligible"] == T0 + 2 * D + 14 * H, k.store.get(e["id"])["payload"].get("next_eligible"))
    sun = T0 + 2 * D + 14 * H + 300  # Sunday 00:05
    got = claim(k, sun)
    q = k.store.get(e["id"])["payload"]
    check("1.0.25 late: delivered Sunday it offers Sunday 10 AM with a live button, never the passed Saturday",
          got == [e["id"]] and "today at 10 AM" in q["text"] and "Saturday" not in q["text"] and q["offer_items"][0]["label"] == "Remind me today 10 AM"
          and [b["label"] for b in offers.buttons(q, sun, k.tz())][0] == "Remind me today 10 AM" and q["offer_items"][0]["args"]["due_at"] == T0 + 3 * D, [q["text"], q["offer_items"][0]])
    check("1.0.25 late: its button still sets the reminder", offers.take(k, e["id"], "Remind me today 10 AM", sun + 60) == "recorded"
          and any(c["payload"]["due_at"] == T0 + 3 * D for c in k.store.query("commitment") if c["payload"].get("origin") == "offer"), None)
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    touch.tick(k, fri)
    e = notes(k)[0]
    now = T0 + 2 * D + 5 * H  # Saturday 15:00: only the next weekend is far enough ahead
    claim(k, now)
    q = k.store.get(e["id"])["payload"]
    check("1.0.25 late: delivered after Saturday 10 AM with nothing else free it offers Sunday 10 AM", "on Sunday at 10 AM" in q["text"] or "tomorrow at 10 AM" in q["text"], q["text"])
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    touch.tick(k, T0)
    e = notes(k)[0]
    before = dict(e["payload"])
    claim(k, T0 + 60)
    check("1.0.25 late: a nudge still good when sent is untouched", k.store.get(e["id"])["payload"]["text"] == before["text"]
          and k.store.get(e["id"])["payload"]["offer_items"] == before["offer_items"], None)

    # -- forget clears the rhythm data and a pending nudge -------------------------------------------------------------------------------
    k = world([page(sara, "Sara")], weekly("Sara", 35))
    for i in range(5):
        commitments.add(k, f"chat:t{i}", kind="reminder", what=f"Errand {i}", due_at=T0 + (2 + i) * H, timed=True, now=T0 - D)
    touch.tick(k, T0)
    e = notes(k)[0]
    claim(k, T0)  # held, still pending
    from hermes_muse.content_io import revision
    records.forget_content(k, sara, revision((k.home / "muse" / sara).read_bytes()), now=T0 + 60)
    after = k.store.get(e["id"])
    check("1.0.25 forget: the page's row, the pending nudge's words and its buttons go; the page stays out of the rhythm",
          keys_hash(sara) not in k.store.meta("touch", {}) and after["payload"].get("forgotten") and not after["payload"].get("text") and not after["payload"].get("offer_items")
          and after["state"] == "withdrawn" and touch.overdue(k, T0 + 120, learn=True) == [], after["payload"])
    return k


def keys_hash(rel):
    from hermes_muse.kernel.store import keys
    return keys.page_key(rel)[5:]
