"""Kernel acceptance part: 1.0.38 (tap cards for the decision review, trips and renewals found in mail, the weekly digest's suggestions and the
routine offers of a Briefing; feedback kinds `review` and `dated`). Synthetic data; times relative to the pinned test clock."""
import json as _json

from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()
ASK = "a-1a2b3c4d"


def part_v0138_taps(base):
    from hermes_muse import entry, surface
    from hermes_muse.kernel import cards, companion, dated, followups, opportunities, reviews, suggestions, touch

    n = [0]

    def world(prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: NOON)
        k = Kernel(make_home(base / f"w{n[0]}", {"ordinary_per_day": None, "min_gap_minutes": 0, "daily_max": None, "bundle_max": 5, **(prefs or {})}),
                   adapter=host, clock=lambda: NOON)
        return k, host

    def sent(k, host):
        run_deliver(k, host)
        for execution in host.delivered:
            host.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
        k.tick()

    def convo(k, notice, tap_text, labels, ask=ASK, resolved=True):
        text = notifier.message([k.store.get(notice)])
        call = {"name": "ask_to_act", "arguments": _json.dumps({"question": "Q", "then": "t", "choices": labels})}
        result = [{"role": "tool", "tool_call_id": "c1", "content": _json.dumps({"ask": "waiting", "id": ask})}] if resolved else []
        return [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output \u2014 not the user.]\n\n{text}'},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": call}]}, *result,
                {"role": "assistant", "content": "Asked."}, {"role": "user", "content": tap_text}]

    def choices(k, notice):
        return k.store.get(notice)["payload"].get("choices")

    def tap(k, notice, label, ask=ASK, resolved=True):
        labels = choices(k, notice)
        text = f"[Hermes HQ ask {ask}: {labels.index(label) + 1}]"
        return companion.tap_label(k, text, convo(k, notice, text, labels, ask, resolved), NOON)

    # -- 1: the decision review ---------------------------------------------------------------------------------------------------------
    body = "- 2026-08-01 Pre-switch entry with its own date.\n  Review: 2026-10-20\n"

    def review_world():
        k, host = world({"decision_review": True})
        (k.home / "muse" / "DECISIONS.md").write_text("# Decisions\n\n" + body, encoding="utf-8")
        reviews.tick(k, NOON)
        notice = next(e["id"] for e in k.store.query("notice") if (e["payload"].get("evidence") or [""])[0].startswith("decision:"))
        sent(k, host)
        ref = k.store.get(notice)["payload"]["evidence"][0]
        return k, host, notice, ref

    def saved(k, ref):
        return touch.rows_of(k, reviews.META, reviews.SUB).get(touch.hash_of(ref)) or {}

    k, host, notice, ref = review_world()
    check("1.0.38 row 8: the decision review carries Still right / Revisit it / Stop asking (and no ratings)",
          choices(k, notice) == ["Still right", "Revisit it", "Stop asking"], choices(k, notice))
    line = tap(k, notice, "Still right")
    check("1.0.38 row 8: Still right marks the decision done once, by code", "Recorded" in line and saved(k, ref).get("done_at") == NOON, line)
    check("1.0.38 row 8: the same card tapped again writes nothing more", "already handled" in (tap(k, notice, "Still right") or "") and saved(k, ref).get("done_at") == NOON, None)

    k, host, notice, ref = review_world()
    tap(k, notice, "Revisit it")
    check("1.0.38 row 8: Revisit it asks again in 30 days", saved(k, ref).get("snooze_until") == NOON + 30 * D, saved(k, ref))
    k, host, notice, ref = review_world()
    tap(k, notice, "Stop asking")
    check("1.0.38 row 8: Stop asking stops it for good", saved(k, ref).get("stopped") is True, saved(k, ref))

    k, host, notice, ref = review_world()
    line = tap(k, notice, "Stop asking", resolved=False)
    check("1.0.38 row 8: a card whose ask id cannot be resolved writes nothing; the model is told the call",
          not saved(k, ref).get("stopped") and "nothing was recorded" in line and f"feedback kind=review id={ref} value=stop" in line, line)
    from hermes_muse.hooks import reply_item
    item = reply_item(k.store, k.store.get(notice), NOON)
    check("1.0.38 row 8: in the user's own turn the line offers Not now first, then the three choices with their calls",
          item and '"Not now", "Still right", "Revisit it", "Stop asking"' in item and "kind=review" in item, item)
    check("1.0.38 row 8: feedback kind=review does what the tap does (surface, user caller), and again is unchanged",
          (r := surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "review", "id": ref, "value": "useful"}},
                                          {"kind": "user", "session_id": "s"}))["ok"] and r["result"]["result"] == "recorded" and saved(k, ref).get("done_at")
          and surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "review", "id": ref, "value": "useful"}},
                                        {"kind": "user", "session_id": "s"})["result"]["result"] == "unchanged", r)
    bad = surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "review", "id": ref, "value": "answered"}}, {"kind": "user", "session_id": "s"})
    check("1.0.38 row 8: a wrong value for kind=review names the field", not bad["ok"] and bad.get("field") == "data.value" and "kind=review" in bad["error"], bad)
    nope = surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "review", "id": ref, "value": "stop"}}, {"kind": "cron", "session_id": "s"})
    check("1.0.38 row 8: only the user's own turn may write it", not nope["ok"] and nope["code"] == "permission_denied", nope)
    check("1.0.38 row 8: answering a decision again differently says it was already answered, not that it is missing",
          "already answered" in (_refused(lambda: reviews.respond(k, ref, "stop", NOON)) or ""), None)
    check("1.0.38 row 8: a review that is gone is refused, not guessed", _refused(lambda: reviews.respond(k, "decision:" + "0" * 24, "stop", NOON)), None)

    # a stale card: the entry leaves DECISIONS.md after delivery (or before it)
    k, host, notice, ref = review_world()
    payload = k.store.get(notice)["payload"]
    check("1.0.38 W1: while the entry stands the card is offered", cards.taps(k.store, payload, "", NOON, k) is not None, None)
    (k.home / "muse" / "DECISIONS.md").write_text("# Decisions\n\nNothing left.\n", encoding="utf-8")
    check("1.0.38 W1: once the entry is gone no card is offered", cards.taps(k.store, payload, "", NOON, k) is None and not cards.chat_choices(k.store, payload, "", NOON, k), None)
    check("1.0.38 W1: a tap on the stale card writes nothing", tap(k, notice, "Stop asking") is None and not saved(k, ref).get("stopped"), saved(k, ref))
    k, host = world({"decision_review": True})
    (k.home / "muse" / "DECISIONS.md").write_text("# Decisions\n\n" + body, encoding="utf-8")
    reviews.tick(k, NOON)
    (k.home / "muse" / "DECISIONS.md").write_text("# Decisions\n\nNothing left.\n", encoding="utf-8")
    sent(k, host)
    gone = next(e for e in k.store.query("notice") if (e["payload"].get("evidence") or [""])[0].startswith("decision:"))
    check("1.0.38 W1: an entry removed before delivery gets no Choices line", not gone["payload"].get("choices"), gone["payload"].get("choices"))

    # -- 2: a trip or renewal found in mail -------------------------------------------------------------------------------------------------
    def dated_world():
        k, host = world({"renewals": True, "travel": True})
        pk = k.build_packet("patrol", NOON)
        k.observe(pk["id"], "mail:work", [{"title": "Streaming trial", "upstream_id": "m1", "dated": {"type": "trial_ends", "at": NOON + 2 * D}}], now=NOON)
        dated.tick(k, NOON)
        notice = next(e["id"] for e in k.store.query("notice") if (e["payload"].get("evidence") or [""])[0].startswith("dated:"))
        sent(k, host)
        return k, host, notice, k.store.get(notice)["payload"]["evidence"][0]

    k, host, notice, row = dated_world()
    check("1.0.38 row 9: a trial or renewal reminder carries Handled / Not relevant", choices(k, notice) == ["Handled", "Not relevant"], choices(k, notice))
    line = tap(k, notice, "Handled")
    check("1.0.38 row 9: Handled marks the item done by code", "Recorded" in line and k.store.get(row)["payload"]["handled"]["verb"] == "done", line)
    check("1.0.38 row 9: the same card tapped again writes nothing more", "already handled" in (tap(k, notice, "Handled") or ""), None)
    k, host, notice, row = dated_world()
    tap(k, notice, "Not relevant")
    check("1.0.38 row 9: Not relevant drops it", k.store.get(row)["payload"]["handled"]["verb"] == "drop", k.store.get(row)["payload"])
    k, host, notice, row = dated_world()
    line = tap(k, notice, "Not relevant", resolved=False)
    check("1.0.38 row 9: an unresolved card writes nothing; the model is told feedback kind=dated",
          not k.store.get(row)["payload"].get("handled") and f"feedback kind=dated id={row} value=stop" in line, line)
    r = surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "dated", "id": row, "value": "useful"}}, {"kind": "user", "session_id": "s"})
    check("1.0.38 row 9: feedback kind=dated useful marks it handled; again is unchanged",
          r["ok"] and k.store.get(row)["payload"]["handled"]["verb"] == "done"
          and surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "dated", "id": row, "value": "useful"}},
                                        {"kind": "user", "session_id": "s"})["result"]["result"] == "unchanged", r)
    bad = surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "dated", "id": row, "value": "answered"}}, {"kind": "user", "session_id": "s"})
    check("1.0.38 row 9: a wrong value for kind=dated names the field", not bad["ok"] and bad.get("field") == "data.value", bad)
    k, host, notice, row = dated_world()
    item = reply_item(k.store, k.store.get(notice), NOON)
    check("1.0.38 row 9: in the user's own turn the line offers Not now, Handled, Not relevant with the calls", item and '"Not now", "Handled", "Not relevant"' in item
          and "kind=dated" in item, item)

    # -- 3: the weekly digest's suggestions ------------------------------------------------------------------------------------------------
    k, host = world()
    ids = {}
    for i, conf in enumerate(("low", "high", "medium", "high")):
        key = k.store.create("opportunity", f"opp:t{i}", {"title": f"Suggestion {i}", "area": "skill", "benefit": "high", "effort": "low", "confidence": conf,
                                                          "evidence": ["finding:x"]}, state="open", now=NOON + i)["id"]
        ids[i] = key
    weekly = entry.weekly(k, NOON + 10)["opportunities"]
    check("1.0.38 row 13: the weekly digest lists its suggestions with ids, most confident first, newest first within one confidence",
          [o["id"] for o in weekly] == [ids[3], ids[1], ids[2], ids[0]] and all(o["id"] and o["title"] for o in weekly), [o["title"] for o in weekly])
    r = surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "opportunity", "id": ids[3], "value": "useful"}}, {"kind": "user", "session_id": "s"})
    r2 = surface.Surface(k).handle("muse_manage", {"action": "feedback", "data": {"kind": "opportunity", "id": ids[1], "value": "not_useful"}}, {"kind": "user", "session_id": "s"})
    check("1.0.38 row 13: Try it is feedback useful (accepted), Not useful is not_useful (dismissed)",
          r["ok"] and k.store.get(ids[3])["state"] == "accepted" and r2["ok"] and k.store.get(ids[1])["state"] == "dismissed", (r, r2))
    k2, _ = world()
    mk = lambda key, title, conf, at: k2.store.create("opportunity", key, {"title": title, "area": "skill", "benefit": "high", "effort": "low", "confidence": conf,
                                                                          "evidence": ["finding:x"]}, state="open", now=at)["id"]
    lo, hi, other = mk("opp:d1", "Batch the invoices", "low", NOON), mk("opp:d2", " batch  the Invoices ", "high", NOON + 1), mk("opp:d3", "Other", "medium", NOON + 2)
    got = [o["id"] for o in entry.weekly(k2, NOON + 10)["opportunities"]]
    check("1.0.38 W2: two suggestions with one title appear once, the more confident one, so a title match is unique", got == [hi, other] and lo not in got, got)
    check("1.0.38 row 13: what was tapped leaves the digest", [o["id"] for o in entry.weekly(k, NOON + 20)["opportunities"]] == [ids[2], ids[0]], None)

    # -- 4: routine offers in a Briefing ------------------------------------------------------------------------------------------------------
    def routine(k, what, every="month", **fields):
        due = NOON + 3 * D
        made = suggestions.add(k, "routine", f"repeat|{what}|{every}|", fields={"what": what, "repeat": {"every": every, **({"n": 9} if every == "days" else {})},
                                                                              "due_at": due, "timed": False, "times": 3, "day": 8, "weekday": 3}, now=NOON)
        patch(k.store, made["id"], payload={"notified_at": NOON}, now=NOON, reason="test")  # its own notice is a separate delivery; only the Briefing is under test
        return made["id"]

    def briefing(k, host, refs):
        e = notifier.draft(k, text="Briefing\nOn your list:\n1. Make it repeat", priority="ordinary", title="Briefing", topic=notifier.BRIEF_TOPIC, kind="tell",
                           notice_key="brief:2026-11-05", extra={"followups": refs}, now=NOON)
        sent(k, host)
        return e["id"]

    k, host = world()
    a, b = routine(k, "Pay rent"), routine(k, "Water the plants", "week")
    brief_id = briefing(k, host, [a, b])
    got = choices(k, brief_id)
    check("1.0.38 row 4: two routine rows in a Briefing become taps, one label each (the routines' own, at most 40 characters), then Not now",
          got == ['Make "Pay rent" monthly', 'Make "Water the plants" weekly', "Not now"] and all(len(x) <= 40 for x in got), got)
    line = tap(k, brief_id, 'Make "Water the plants" weekly')
    check("1.0.38 row 4: a tap accepts exactly that routine, by code; the other stays pending",
          "Recorded" in line and k.store.get(b)["state"] == "accepted" and k.store.get(a)["state"] == "pending", line)
    check("1.0.38 row 4: the accepted routine is one repeating reminder", len([c for c in k.store.query("commitment") if c["payload"].get("repeat")]) == 1, None)
    check("1.0.38 row 4: the same card tapped again writes nothing more", "already handled" in (tap(k, brief_id, 'Make "Water the plants" weekly') or ""), None)
    k, host = world()
    a = routine(k, "Pay rent")
    brief_id = briefing(k, host, [a])
    check("1.0.38 row 4: one routine row has its label and Not now", choices(k, brief_id) == ['Make "Pay rent" monthly', "Not now"], choices(k, brief_id))
    tap(k, brief_id, "Not now")
    check("1.0.38 row 4: Not now writes nothing", k.store.get(a)["state"] == "pending" and not k.store.query("commitment"), None)
    k, host = world()
    rows = [routine(k, w) for w in ("Pay rent", "Call mum", "Back up photos")]
    brief_id = briefing(k, host, rows)
    check("1.0.38 row 4: three routine rows are three taps (Not now does not fit)", len(choices(k, brief_id) or []) == 3 and "Not now" not in choices(k, brief_id), choices(k, brief_id))
    k, host = world()
    rows = [routine(k, w) for w in ("Pay rent", "Call mum")]
    with mock.patch.object(cards, "ROUTINES_MAX", 1):  # at most 3 suggestions are ever pending, so the limit is lowered to reach the over-limit path
        brief_id = briefing(k, host, rows)
    check("1.0.38 row 4: more routine rows than the limit stay in the numbered list (no tap card)", not choices(k, brief_id), choices(k, brief_id))
    k, host = world()
    a = routine(k, "A very long reminder name that does not fit")
    label = cards._routine_label(k.store.get(a)["payload"])
    check("1.0.38 row 4: a long reminder name is cut so the label fits 40 characters", len(label) <= 40 and label.endswith('" monthly'), label)
    k, host = world()
    a = routine(k, "Pay rent")
    brief_id = briefing(k, host, [a])
    line = tap(k, brief_id, 'Make "Pay rent" monthly', resolved=False)
    check("1.0.38 row 4: an unresolved card writes nothing; the model gets feedback kind=suggestion for that row",
          k.store.get(a)["state"] == "pending" and f"feedback kind=suggestion id={a} value=useful" in line, line)
    return k


def _refused(call):
    try:
        call()
    except ValueError as exc:
        return str(exc)
    return None
