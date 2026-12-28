"""Kernel acceptance part: 1.0.28 (What I've learned: one private monthly note of what Muse picked up, a "Not quite" button per belief and "All right" last,
each undone by its own writer; the card's two-column layout is checked in tests/page_actions.test.mjs). Synthetic data; every time is relative to the
pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
import json
import re

from kernel._common import *  # noqa: E402,F401,F403


def part_v0128(base):
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import brief, candidates, cards, claims, commitments, companion, learned, notifier, offers, ops, packets, packs, records, style, suggestions
    from hermes_muse.kernel.common import preferences as common_preferences
    from hermes_muse.kernel.store import keys

    n = [0]
    clock = [T0]
    seq = [0]

    def world(prefs=None, texts=()):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        host.sessions.user_source_of = lambda sid: {"bot": "desktop"}.get(sid, "other")
        host.sessions.source_of = lambda sid: "desktop"
        host.cron_jobs["deliver"] = {"id": "job-deliver", "deliver": "bot-chat"}
        world.host = host
        home = make_home(base / f"w{n[0]}", {"clock": "12h", "start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, "interactive": False, **(prefs or {})})
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        for i, text in enumerate(texts):
            host.add("chat", "user", text, T0 - (i + 1) * H)
        if texts:
            k.store.set_meta("intake_since", T0 - 40 * D)
            intake.capture(k, T0)
        return k, home

    def hour(k, at, now):
        s = suggestions.add(k, "routine", f"hour|{at}", fields={"hour": at}, now=now)
        suggestions.accept(k, s["id"], now=now)

    def rent(k, now, what="Rent", every="month"):
        s = suggestions.add(k, "routine", f"repeat|{what}|{every}", fields={"what": what, "repeat": {"every": every}, "due_at": T0 + 3 * D, "timed": False,
                                                                       "times": 3, "day": 1, "weekday": 6}, now=now)
        return suggestions.accept(k, s["id"], now=now)["payload"]["commitment_id"]

    def rated(k, interest, value, times, now=T0 - D):
        for _ in range(times):
            notifier.record_feedback(k.store, {"interest_id": interest}, value, now)

    def guess(k, value="home on Fridays", predicate="work location"):
        return claims.assert_(k, {"subject": "user", "predicate": predicate, "value": value}, "chat:g", T0 - D, T0 - D, "model_inferred")

    def model_notice(k, topic, at):
        seq[0] += 1
        e = notifier.draft(k, text=f"Update {seq[0]}", title=f"U{seq[0]}", topic=topic, notice_key=f"src:learned-{seq[0]}",
                           contract={"urgent_reason": "synthetic", "decision_needed": "choose"}, evidence=["o1"],
                           origin={"packet_id": "packet:synthetic", "item_ref": "o1"}, now=at)
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{seq[0]}", at)
        for x in out:
            notifier.apply(k, x, {"status": "sent", "outcome": "delivered"}, at)
        return e["id"]

    def note(k):
        found = [e for e in k.store.query("notice") if e["payload"].get("topic") == "muse-learned"]
        return found[0] if found else None

    def sent(k, e):
        if e["state"] == "drafted":
            e = patch(k.store, e["id"], "scheduled", reason="test", now=clock[0])
        patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": "bot"}, now=clock[0])
        return patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": clock[0]}, now=clock[0])["id"]

    def press(k, nid, label):
        try:
            return cards.press(k, keys.card_id(nid), choice=label, now=clock[0])["result"]
        except (PermissionError, cards.Refused, DomainError) as exc:
            return f"{type(exc).__name__}: {exc}"

    def view(k, home, nid):
        return cards.view(k.store, k.adapter, keys.card_id(nid), home=home, now=clock[0])

    def two(k):
        """Two beliefs: a learned hour and a ratings-quieted category."""
        hour(k, 18, T0 - 5 * D)
        rated(k, "i1", "stop", 2)

    def lasting(k):
        """Two beliefs that do not age out of a 30-day window: a learned hour and a monthly series."""
        hour(k, 18, T0 - 5 * D)
        rent(k, T0 - 4 * D)

    # -- regression: the table gained one code topic and category, and nothing else moved -------------------------------------------------------------------------
    check("1.0.28 regression: muse-learned is a reserved code topic of category `learned`, which ratings never quiet; the other categories are as they were",
          notifier.LEARNED_TOPIC == "muse-learned" and notifier.TOPIC_CATEGORIES["muse-learned"] == "learned" and "muse-learned" in notifier.RESERVED_TOPICS
          and notifier.CODE_CATEGORIES == ("health", "fade", "brief", "dates", "subscription", "commitment", "open_loop", "commitment_suggestion", "research", "ingest",
                                           "checkin", "meeting", "learned", "promise") and "learned" not in notifier.PACED, notifier.CODE_CATEGORIES)
    k, home = world()
    check("1.0.28 regression: with nothing learned there is no note, and the Briefing is not drafted", learned.tick(k, T0) == 0 and note(k) is None
          and brief.due(k, T0) == 0 and not k.store.query("notice"), None)
    check("1.0.28 regression: the style hint reads as before (no messages, no hint) and a length reading needs ten messages", style.hint(k, T0) is None
          and style.length_of(k, T0) is None, None)

    # -- each belief and the writer that undoes it ----------------------------------------------------------------------------------------------------------------
    k, home = world()
    hour(k, 18, T0 - 5 * D)
    prefs = common_preferences(home)
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief hour: a learned reminder hour reads as a plain sentence in 12-hour time, the short is `6 PM reminders`",
          [b["key"] for b in found] == ["hour:18"] and found[0]["line"] == "Reminders without a time suit you best at 6 PM."
          and learned.short(found[0]["head"], found[0]["tail"]) == "6 PM reminders", found)
    learned.undo(k, "hour:18", T0)
    check("1.0.28 undo hour: the learned hour and the moves it came from are gone; date-only reminders get 09:00 again",
          commitments.learned_hour(k) is None and not k.store.meta("due_moves") and not learned.beliefs(k, T0, prefs), None)

    k, home = world()
    cid = rent(k, T0 - D)
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief routine: an accepted monthly series says its cadence in a person's words; short `Rent monthly`",
          [b["key"] for b in found] == [f"routine:{cid}"] and found[0]["line"] == "Rent repeats monthly around the 1st."
          and learned.short(found[0]["head"], found[0]["tail"]) == "Rent monthly" and found[0]["refs"] == [f"commitment:{cid}"], found)
    learned.undo(k, f"routine:{cid}", T0)
    c = k.store.get(cid)
    check("1.0.28 undo routine: the series ends and the open reminder stays (open, with its due time)",
          c["state"] == "open" and not c["payload"].get("repeat") and c["payload"]["due_at"] is not None, c["payload"])
    learned.undo(k, f"routine:{cid}", T0)
    check("1.0.28 undo routine twice is quietly nothing", k.store.get(cid)["state"] == "open", None)

    k, home = world()
    rated(k, "i1", "stop", 1)
    rated(k, "i2", "not_useful", 3)  # another category would not be counted here
    rated(k, "i1", "stop", 1)
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief quiet: two Stops on a category say it is stopped for now; a single one says it is kept low-key",
          [b["key"] for b in found] == ["quiet:feed"] and "stopped them for now" in found[0]["line"] and "feed articles" in found[0]["line"], found)
    learned.undo(k, "quiet:feed", T0)
    check("1.0.28 undo quiet: the ratings of that category are gone, so it is back to normal", notifier.learned(k.store, T0, "feed") is None
          and not learned.beliefs(k, T0, prefs), k.store.meta("notice_feedback"))
    k, home = world()
    rated(k, "i1", "stop", 1)
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief quiet: one Stop only caps a category, worded as low-key", len(found) == 1 and "low-key" in found[0]["line"], found)

    k, home = world()
    ids = [model_notice(k, f"Topic {i}", T0 - 8 * D + i * D) for i in range(3)]
    check("1.0.28 setup: three delivered notices of one category", all(k.store.get(i)["state"] == "sent" for i in ids), [k.store.get(i)["state"] for i in ids])
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief pause: three ignored notices of one category pause it and the note says so",
          [b["key"] for b in found] == ["pause:patrol"] and "letting source alerts go by" in found[0]["line"], found)
    learned.undo(k, "pause:patrol", T0)
    check("1.0.28 undo pause: what was ignored up to now no longer counts (meta.ignore_reset), the pause is lifted, and later ignoring counts again",
          not learned.beliefs(k, T0, prefs) and not candidates.type_cooldowns(candidates.history(k.store, T0), T0, 0, k.store.meta(candidates.IGNORE_RESET))
          and k.store.meta(candidates.IGNORE_RESET) == {"patrol": T0}, k.store.meta(candidates.IGNORE_RESET))

    k, home = world()
    model_notice(k, "Project alpha updates", T0 - 12 * D - 3600)
    model_notice(k, "Project alpha updates", T0 - 5 * D)
    found = learned.beliefs(k, T0, prefs)
    topic = next((b for b in found if b["key"].startswith("rest:")), None)
    check("1.0.28 belief rest: two ignored notices of one topic rest it, in the user's own spelling; a plain rest after one send is not a belief",
          topic and topic["line"] == 'You\'ve been letting "Project alpha updates" alerts go, so I\'m holding them for now.' and topic["head"] == "Project alpha updates"
          and learned.short(topic["head"], topic["tail"]) == "Project alpha", [(b["key"], b["line"]) for b in found])
    k2, _ = world()
    model_notice(k2, "Project alpha updates", T0 - 3 * D)
    check("1.0.28 belief rest: one send is only the usual rest", not any(b["key"].startswith("rest:") for b in learned.beliefs(k2, T0, prefs)), None)
    learned.undo(k, topic["key"], T0)
    check("1.0.28 undo rest: ops.allow_again lifts it, so the topic no longer rests and no belief remains",
          not any(b["key"].startswith("rest:") for b in learned.beliefs(k, T0, prefs)) and "project alpha updates" in (k.store.meta(candidates.ALLOWED) or {}), k.store.meta(candidates.ALLOWED))

    k, home = world()
    packs.rated(k, {"pack": "trip"}, "not_useful", T0 - 3 * D)
    packs.rated(k, {"pack": "trip"}, "stop", T0 - 2 * D)
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief depth: two ratings step trip packs down to light, and the note says they work best short",
          [b["key"] for b in found] == ["depth:trip"] and found[0]["line"] == "Trip packs work best for you short." and learned.short(found[0]["head"], found[0]["tail"]) == "trip packs", found)
    learned.undo(k, "depth:trip", T0)
    check("1.0.28 undo depth: the kind is back to full and its ratings are forgotten", packs.depth(k, "trip", T0) == "full" and not (k.store.meta("pack_rated") or {}).get("trip"), None)

    k, home = world()
    made = guess(k)
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief claim: a guessed claim is the only hedged line and its short is the value clipped to fit",
          [b["key"] for b in found] == [f"claim:{made['id']}"] and found[0]["line"] == "I think your work location is home on Fridays (my guess from your messages)."
          and learned.short(found[0]["head"], "") == "home on Fridays", found)
    guess(k, "likes rowing", "hobby")
    user = claims.assert_(k, {"subject": "user", "predicate": "pet", "value": "a parrot called Momo"}, "chat:u", T0 - D, T0 - D)
    check("1.0.28 belief claim: a claim the user stated is never offered as a guess", all(user["id"] not in b["key"] for b in learned.beliefs(k, T0, prefs)), None)
    learned.undo(k, f"claim:{made['id']}", T0)
    gone = k.store.get(made["id"])
    check("1.0.28 undo claim: the guess is forgotten (tombstone, so it is not inferred again from the same message)", gone["payload"].get("forgotten")
          and gone["state"] == "retracted" and k.store.query("tombstone", natural_key=gone["natural_key"]), gone["payload"])
    check("1.0.28 belief claim: a sensitive or hidden-person guess is never named",
          not [b for b in (guess(k, "a diabetes diagnosis", "condition"), ) if b and any(x["key"] == f"claim:{b['id']}" for x in learned.beliefs(k, T0, prefs))], None)

    k, home = world(texts=["see you at five", "call me later today", "ok sounds good thanks"] * 4)
    found = learned.beliefs(k, T0, prefs)
    check("1.0.28 belief style: a short writer is told their replies are kept short; the hint line itself is unchanged",
          [b["key"] for b in found] == ["style:length"] and found[0]["line"] == "I'm keeping my replies short, like yours." and "keep it short" in (style.hint(k, T0) or ""), found)
    learned.undo(k, "style:length", T0)
    check("1.0.28 undo style: the length part is off for 180 days (the hint is gone, no belief) and the reading itself is kept", style.hint(k, T0) is None and not learned.beliefs(k, T0, prefs)
          and k.store.meta(style.OFF) == T0 + 180 * D and style.facts(k, T0)[1][0] == "short", style.hint(k, T0))

    # -- labels ---------------------------------------------------------------------------------------------------------------------------------------------------
    pick = lambda *pairs: [{"head": h, "tail": t} for h, t in pairs]  # noqa: E731
    out = learned.labels(pick(("Rent", "monthly"), ("project alpha updates this month", "alerts"), ("Gym", "Mondays")))
    check("1.0.28 labels: at most 28 characters, the user's own spelling, the trailing kind word dropped first, then a cut at a word break",
          out == ["Not quite: Rent monthly", "Not quite: project alpha", "Not quite: Gym Mondays"] and all(len(x) <= 28 for x in out), out)
    out = learned.labels(pick(("Superlongwordwithoutanybreaks", ""), ("project alpha", "alerts")))
    check("1.0.28 labels: a long word with no break is cut hard", out[0] == "Not quite: Superlongwordwitho" or len(out[0]) <= 28 and out[0].startswith("Not quite: Superlongword"), out)
    out = learned.labels(pick(("project alpha plan one", "alerts"), ("project alpha plan two", "alerts"), ("Rent", "monthly")))
    check("1.0.28 labels: two that read alike get their line number in front, still within 28 and each its own; the others stay plain",
          out[0] == "Not quite: 1 \u00b7 project alpha" and out[1] == "Not quite: 2 \u00b7 project alpha" and out[2] == "Not quite: Rent monthly" and len(set(out)) == 3
          and all(len(x) <= 28 for x in out), out)

    # -- the monthly note: gating -----------------------------------------------------------------------------------------------------------------------------------
    k, home = world()
    hour(k, 18, T0 - 5 * D)
    check("1.0.28 gate: one belief is not worth a note, and the hour is not spent (the next tick tries again)", learned.tick(k, T0) == 0 and note(k) is None
          and not (k.store.meta("learned") or {}).get("last"), None)
    rated(k, "i1", "stop", 2)
    check("1.0.28 gate: a belief that turns up the same day waits (fewer than two are not recomputed hourly)", learned.tick(k, T0 + H + 1) == 0 and note(k) is None, None)
    check("1.0.28 gate: two beliefs make one note, the next day", learned.tick(k, T0 + D + H) == 1 and note(k) is not None, None)
    e = note(k)
    p = e["payload"]
    check("1.0.28 note: private code text of topic muse-learned, key learned:<month>, offers on, 3 days to live, not paced, and a Not quite per line with All right last",
          p["private"] is True and p["topic"] == "muse-learned" and e["natural_key"] == "learned:2026-10" and p["offers"] is True and p["learned"] is True
          and notifier.category(p) == "learned" and [i["do"] for i in p["offer_items"]] == ["unlearn", "unlearn", "keep"]
          and p["offer_items"][-1]["label"] == "All right" and e["deadline"] <= T0 + 4 * D + H, (p["offer_items"], e["natural_key"]))
    lines = p["text"].split("\n")
    check("1.0.28 note: the greeting, then numbered lines in the order of the buttons, newest first; no ids, no enum names",
          lines[0] == "Here's what I've picked up over the past month. Tell me if any of it is off:" and lines[1].startswith("1. ") and lines[2].startswith("2. ")
          and len(lines) == 3 and not re.search(r"[a-z_]+:[0-9a-f]{8,}|muse-|\{|offer|belief", p["text"], re.I)
          and "6 PM" in p["text"] and "feed articles" in p["text"], p["text"])
    check("1.0.28 gate: one note a month (not again this month, nor within 30 days)", learned.tick(k, T0 + 2 * H) == 0 and learned.tick(k, T0 + 20 * D) == 0, None)
    check("1.0.28 seen: what was shown is marked, once each", {v["verdict"] for v in k.store.meta("learned_seen").values()} == {"shown"}
          and all(v["n"] == 1 for v in k.store.meta("learned_seen").values()), k.store.meta("learned_seen"))

    # -- the card: buttons, a Not quite, All right ------------------------------------------------------------------------------------------------------------------
    nid = sent(k, note(k))
    v = view(k, home, nid)
    check("1.0.28 card: the buttons are each Not quite in line order, then All right last, and the card is an offers card", [a["label"] for a in v["actions"]]
          == [i["label"] for i in note(k)["payload"]["offer_items"]] and v["actions"][-1]["label"] == "All right" and v.get("offers") is True
          and v["note"] is None, [a["label"] for a in v["actions"]])
    quiet = next(i["label"] for i in note(k)["payload"]["offer_items"] if i["args"].get("belief") == "quiet:feed")
    check("1.0.28 card: Not quite undoes that belief only", press(k, nid, quiet) == "recorded" and notifier.learned(k.store, T0, "feed") is None
          and commitments.learned_hour(k) == 18, None)
    v = view(k, home, nid)
    check("1.0.28 card: after a Not quite its button is gone, the rest stay, and the note says what changed in words",
          quiet not in [a["label"] for a in v["actions"]] and [a["label"] for a in v["actions"]][-1] == "All right" and len(v["actions"]) == 2
          and v["note"] == "Got it, feed articles are back to normal.", (v["note"], [a["label"] for a in v["actions"]]))
    check("1.0.28 card: pressing it again is unchanged and undoes nothing more", press(k, nid, quiet) == "unchanged" and commitments.learned_hour(k) == 18, None)
    check("1.0.28 card: the card text is not rewritten", view(k, home, nid)["text"].count("\n") == 2 and "feed articles" in view(k, home, nid)["text"], None)
    check("1.0.28 card: All right after a Not quite closes the rest and says both",
          press(k, nid, "All right") == "recorded" and view(k, home, nid)["actions"] == []
          and view(k, home, nid)["note"] == "Got it, feed articles are back to normal.\nThanks \u2014 I'll keep the rest.", view(k, home, nid)["note"])
    seen_now = k.store.meta("learned_seen")
    check("1.0.28 seen: the one kept is hidden for 180 days with its verdict, the undone one too",
          {b: v["verdict"] for b, v in seen_now.items()} == {"hour:18": "keep", "quiet:feed": "unlearn"}, seen_now)
    check("1.0.28 card: a made-up label is refused and writes nothing", press(k, nid, "Not quite: nothing").startswith("Refused"), press(k, nid, "Not quite: nothing"))

    # -- All right first -----------------------------------------------------------------------------------------------------------------------------------------
    k, home = world()
    two(k)
    clock[0] = T0 + H
    learned.tick(k, clock[0])
    nid = sent(k, note(k))
    check("1.0.28 card: All right first keeps every line, closes all buttons and says so", press(k, nid, "All right") == "recorded" and view(k, home, nid)["actions"] == []
          and view(k, home, nid)["note"] == "Thanks \u2014 I'll keep these." and commitments.learned_hour(k) == 18 and notifier.learned(k.store, T0, "feed") == "quiet"
          and {v["verdict"] for v in k.store.meta("learned_seen").values()} == {"keep"}, view(k, home, nid)["note"])
    check("1.0.28 card: All right twice is unchanged", press(k, nid, "All right") == "unchanged", None)

    # -- chat: answered equals a press, and the line asks one clarify ----------------------------------------------------------------------------------------------
    k, home = world()
    two(k)
    clock[0] = T0 + H
    learned.tick(k, clock[0])
    e = note(k)
    nid = sent(k, e)
    history = [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output \u2014 not the user.]\n\n{e["payload"]["text"]}'}]
    line = companion.offers_line(k, "bot", "hm", history, clock[0] + 60)
    labels_ = [i["label"] for i in e["payload"]["offer_items"]]
    check("1.0.28 chat line: one clarify, Yes or Not quite per numbered line, every Not quite label named, All right for the rest, no briefing anchor, within the budget",
          line and all(json.dumps(x) in line for x in labels_) and '["Yes", "Not quite"]' in line and nid in line and "commitment_create" not in line
          and len(line) < companion.BUDGET and companion.briefing_anchor(k, "bot", clock[0] + 70) is None, line)
    got = records.feedback(k, k.store.get(nid), "answered", choice=labels_[0], now=clock[0])
    check("1.0.28 chat answer: the same writer as a card press, and a repeat is unchanged", got["result"] == "recorded" and k.store.get(nid)["payload"]["taken"][0]["result"] == "unlearned"
          and records.feedback(k, k.store.get(nid), "answered", choice=labels_[0], now=clock[0])["result"] == "unchanged", got)
    try:
        records.feedback(k, k.store.get(nid), "answered", choice="Not quite: nothing", now=clock[0])
        bad = None
    except DomainError as exc:
        bad = exc.code if hasattr(exc, "code") else "invalid_argument"
    check("1.0.28 chat answer: a label that is not one of the buttons is refused with the choices named", bad == "invalid_argument", bad)

    # -- gating by preferences, month and waking hours ---------------------------------------------------------------------------------------------------------------
    for name, prefs_ in (("proactive off", {"proactive": False}), ("shadow", {"shadow": True}), ("blocked topic", {"blocked_topics": ["muse-learned"]})):
        k, home = world(prefs_)
        two(k)
        check(f"1.0.28 {name}: no note and the month is not spent", learned.tick(k, T0 + H) == 0 and note(k) is None and not (k.store.meta("learned") or {}).get("month"), None)
    k, home = world({"start_hour": 11, "end_hour": 22})
    two(k)
    check("1.0.28 waking hours: at 10:00 with the day starting at 11:00 nothing is drafted; at 12:00 it is", learned.tick(k, T0) == 0 and learned.tick(k, T0 + 2 * H) == 1, None)
    k, home = world()
    lasting(k)
    learned.tick(k, T0 + H)
    later = T0 + 33 * D  # December 1st: a new local month, more than 30 days on
    check("1.0.28 next month: a new note needs new beliefs; the same two (unanswered) may come once more, then rest",
          learned.tick(k, later) == 1 and learned.tick(k, later + 40 * D) == 0 and learned.tick(k, later + 80 * D) == 0, k.store.meta("learned_seen"))
    k, home = world()
    lasting(k)
    learned.tick(k, T0 + H)
    nid = sent(k, note(k))
    press(k, nid, "All right")
    clock[0] = T0 + 33 * D
    check("1.0.28 seen: a belief the user kept is not shown again for 180 days, so the next month has nothing to say until it ages out",
          learned.tick(k, clock[0]) == 0 and learned.tick(k, T0 + 190 * D) == 1, k.store.meta("learned_seen"))

    # -- at most four, newest first --------------------------------------------------------------------------------------------------------------------------------
    k, home = world(texts=["see you at five", "call me later today", "ok sounds good thanks"] * 4)
    hour(k, 18, T0 - 9 * D)
    rated(k, "i1", "stop", 2, T0 - 8 * D)
    packs.rated(k, {"pack": "trip"}, "not_useful", T0 - 7 * D)
    packs.rated(k, {"pack": "trip"}, "stop", T0 - 6 * D)
    guess(k)
    cid = rent(k, T0 - 4 * D)
    check("1.0.28 setup: six beliefs are held", len(learned.beliefs(k, T0, prefs)) == 6, [b["key"] for b in learned.beliefs(k, T0, prefs)])
    learned.tick(k, T0 + H)
    keys_ = [i["args"]["belief"] for i in note(k)["payload"]["offer_items"] if i["do"] == "unlearn"]
    check("1.0.28 note: at most four lines, newest first (the guess, the series, the trip packs, the ratings); the hour and the style rest for next month",
          keys_[1] == f"routine:{cid}" and keys_[0].startswith("claim:") and keys_[2:] == ["depth:trip", "quiet:feed"] and len(keys_) == 4
          and note(k)["payload"]["text"].count("\n") == 4, keys_)

    # -- forget ---------------------------------------------------------------------------------------------------------------------------------------------------
    k, home = world()
    cid = rent(k, T0 - 4 * D)
    rated(k, "i1", "stop", 2)
    learned.tick(k, T0 + H)
    nid = note(k)["id"]
    records.forget(k, k.store.get(cid), now=T0 + 2 * H)
    p = k.store.get(nid)["payload"]
    check("1.0.28 forget: forgetting the reminder a line is about blanks the note, its buttons and what was answered; the forgotten card says so",
          p["text"] == "" and p["offer_items"] is None and cards.view(k.store, k.adapter, keys.card_id(nid), home=home, now=T0 + 3 * H)["forgotten"] is True, p.get("text"))
    k, home = world()
    made = guess(k)
    rated(k, "i1", "stop", 2)
    learned.tick(k, T0 + H)
    nid = note(k)["id"]
    records.forget(k, k.store.get(made["id"]), now=T0 + 2 * H)
    check("1.0.28 forget: forgetting the guess blanks the note that named it", k.store.get(nid)["payload"]["text"] == "", None)

    # -- reset_learning --------------------------------------------------------------------------------------------------------------------------------------------
    k, home = world()
    rated(k, "i1", "stop", 2)
    packs.rated(k, {"pack": "trip"}, "not_useful", T0 - 3 * D)
    packs.rated(k, {"pack": "trip"}, "stop", T0 - 2 * D)
    learned.seen(k, ["quiet:feed"], "keep", T0 - D)
    learned.undo(k, "pause:patrol", T0 - D)
    records.reset_learning(k)
    check("1.0.28 reset_learning: the ratings, pack depth, what was kept and the ignore resets are all cleared, so nothing is held and nothing is hidden",
          not learned.beliefs(k, T0, prefs) and k.store.meta("learned_seen") == {} and k.store.meta(candidates.IGNORE_RESET) == {}, None)

    # -- the model-facing surfaces never see the private note, and the note never reaches a shared route -------------------------------------------------------------
    k, home = world()
    two(k)
    learned.tick(k, T0 + H)
    e = note(k)
    check("1.0.28 privacy: the note is private (private routes only at delivery) and a job run's view of it keeps ids only",
          e["payload"]["private"] is True and claims.veil(k)(e)["payload"].get("hidden") is True, None)

    # -- review fixes: a stale Not quite, a guess blanked at once, private route only, a feed deleted, few beliefs, style reset ---------------------------------------
    k, home = world()
    two(k)
    learned.tick(k, T0 + H)
    nid = sent(k, note(k))
    hour(k, 20, T0 + 2 * H)  # the learned hour changed after the note went out
    stale = next(i["label"] for i in note(k)["payload"]["offer_items"] if i["args"].get("belief") == "hour:18")
    check("1.0.28 stale: a Not quite for an hour that changed since leaves the new hour alone and says so",
          press(k, nid, stale) == "recorded" and commitments.learned_hour(k) == 20 and view(k, home, nid)["note"] == "That's already changed since, so I left it."
          and k.store.meta("learned_seen")["hour:18"]["verdict"] == "shown", view(k, home, nid)["note"])
    rated_label = next(i["label"] for i in note(k)["payload"]["offer_items"] if i["args"].get("belief") == "quiet:feed")
    notifier.unlearn(k.store, "feed")
    press(k, nid, rated_label)
    check("1.0.28 stale: a category already back to normal is left alone too; nothing is marked undone", view(k, home, nid)["note"].count("already changed") == 2
          and all(v["verdict"] == "shown" for v in k.store.meta("learned_seen").values()), view(k, home, nid)["note"])
    k, home = world()
    packs.rated(k, {"pack": "trip"}, "not_useful", T0 - 3 * D)
    packs.rated(k, {"pack": "trip"}, "stop", T0 - 2 * D)
    check("1.0.28 stale: pack depth and the style pause answer the same way", learned.undo(k, "depth:trip", T0) is None and learned.undo(k, "depth:trip", T0) == learned.STALE
          and learned.undo(k, "style:length", T0) == learned.STALE and learned.undo(k, "pause:patrol", T0) == learned.STALE, None)
    k, home = world()
    model_notice(k, "Project alpha updates", T0 - 12 * D - 3600)
    model_notice(k, "Project alpha updates", T0 - 5 * D)
    learned.undo(k, "rest:project alpha updates", T0)
    k.store.set_meta(candidates.ALLOWED, {})
    check("1.0.28 undo rest: a refused allow_again says so instead of claiming it worked", learned.undo(k, "rest:nothing here", T0) == learned.REFUSED, None)

    k, home = world()
    made = guess(k)
    rated(k, "i1", "stop", 2)
    learned.tick(k, T0 + H)
    nid = sent(k, note(k))
    lab = next(i["label"] for i in note(k)["payload"]["offer_items"] if i["args"]["belief"].startswith("claim:"))
    check("1.0.28 guess: Not quite on a guess forgets it and blanks its line, label and evidence in the same note, keeping the other line and button",
          press(k, nid, lab) == "recorded" and "Fridays" not in json.dumps(k.store.get(nid)["payload"]) and k.store.get(made["id"])["payload"]["forgotten"]
          and "I've forgotten that guess." in k.store.get(nid)["payload"]["text"] and "feed articles" in k.store.get(nid)["payload"]["text"]
          and [a["label"] for a in view(k, home, nid)["actions"]][-1] == "All right" and len(view(k, home, nid)["actions"]) == 2
          and view(k, home, nid)["note"] == "Got it, I've forgotten that guess.", json.dumps(k.store.get(nid)["payload"])[:300])

    check("1.0.28 guess: the old label of the blanked button is already answered (unchanged), by card press and by chat",
          press(k, nid, lab) == "unchanged" and records.feedback(k, k.store.get(nid), "answered", choice=lab, now=clock[0])["result"] == "unchanged"
          and len(k.store.get(nid)["payload"]["taken"]) == 1, press(k, nid, lab))

    k, home = world()
    interest = records.remember(k, "interest", "River towns", now=T0)
    feed = packets.feed_result(k, {"ref": interest["id"], "kind": "interest"}, {"article": {"title": "River towns", "body": "Many row on the river.", "source_refs": ["https://example.com/a"]}}, T0)["feed"]
    claims.assert_(k, {"subject": "user", "predicate": "hobby", "value": "likes rowing"}, feed, T0 - D, T0 - D, "model_inferred")
    rated(k, "i1", "stop", 2)
    learned.tick(k, T0 + H)
    nid = note(k)["id"]
    records.delete_feed(k, k.store.get(feed), now=T0 + 2 * H)
    check("1.0.28 forget: deleting the article a guess came from blanks the note that named it", "rowing" not in json.dumps(k.store.get(nid)["payload"]) and k.store.get(nid)["payload"]["text"] == "",
          k.store.get(nid)["payload"].get("text"))

    k, home = world()
    two(k)
    world.host.private["bot-chat"] = False
    check("1.0.28 route: on a shared deliver route nothing is drafted and neither the month nor the beliefs are spent", learned.tick(k, T0 + H) == 0 and note(k) is None
          and not (k.store.meta("learned") or {}).get("month") and not k.store.meta("learned_seen"), None)
    world.host.private["bot-chat"] = True
    check("1.0.28 route: once the route is private the note comes", learned.tick(k, T0 + 2 * H) == 1 and note(k) is not None, None)
    k2, _ = world({"blocked_topics": []})
    two(k2)
    from hermes_muse.kernel import notifier as _n
    real = _n.draft
    _n.draft = lambda *a, **kw: {**real(*a, **kw), "state": "withdrawn"}
    try:
        first = learned.tick(k2, T0 + H)
        second = learned.tick(k2, T0 + 2 * H)
    finally:
        _n.draft = real
    check("1.0.28 withdrawn: a draft a gate took spends no month and no beliefs, and the next hour does not redraft it",
          first == 0 and second == 0 and (k2.store.meta("learned") or {}).get("few") == "2026-10-29" and not (k2.store.meta("learned") or {}).get("month")
          and not k2.store.meta("learned_seen") and len(k2.store.query("notice")) == 1, k2.store.meta("learned"))
    k, home = world()
    hour(k, 18, T0 - 5 * D)
    learned.tick(k, T0 + H)
    rated(k, "i1", "stop", 2)
    check("1.0.28 few: with fewer than two beliefs the day is not recomputed hourly (a new one waits for tomorrow), and tomorrow it is",
          learned.tick(k, T0 + 2 * H) == 0 and (k.store.meta("learned") or {}).get("few") == "2026-10-29" and learned.tick(k, T0 + D + H) == 1, k.store.meta("learned"))
    k, home = world(texts=["see you at five", "call me later today", "ok sounds good thanks"] * 4)
    learned.undo(k, "style:length", T0)
    records.reset_learning(k)
    check("1.0.28 reset_learning: clears the style pause too", k.store.meta(style.OFF) is None, k.store.meta(style.OFF))
    return k
