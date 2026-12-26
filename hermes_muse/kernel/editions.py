"""Editions (pref `editions`, default off): what Muse raises on its own goes out in three local windows a day, one
message per window, instead of whenever it is ready.

Only unprompted notices a model wrote wait (`waits`): urgent ones, code notices (reminders, dates, brief, health),
work the user handed out (assignment questions and results) and awaited answers never do. A window opens at its start
plus a jitter, inside waking hours only, and stays claimable for GRACE past its end, so a sleeping machine or a late
deliver run still gets it; a slot missed altogether is not caught up. A notice never waits for a window it would not
survive: then it goes out as without editions.

Holds in notifier.claim, in this order, each only moving next_eligible later (so none can push a notice back and forth):
1. quiet hours and daily budgets (`schedule`);
2. this window;
3. the final check (kernel.recheck, offered shortly before the window opens);
4. cooldown, then pacing (daily_max, reserve, min_gap, presence, active user).
A hold that ends outside a window is followed by hold 2 at the next claim.

The edition editor (pref `edition_editor`, default off): at the window's opening a model may drop, order or shorten what
waits for it, never add to it. A slot goes pending -> evaluating (the `edition` packet job) -> evaluated; claim() alone
reads `evaluated`. No answer in time, a bad one or a job that cannot run means keep all. `shadow` changes no state.
"""
import hashlib
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from . import candidates, claims, notifier, pacing, recheck
from .common import D, H, clip, one, patch, preferences
from .store import keys, paused

WINDOWS = {"morning": (time(7), time(10)), "afternoon": (time(12, 30), time(16)), "evening": (time(18), time(21, 30))}
GRACE = H
JITTER = 45 * 60
SPARE = 30 * 60  # a held notice outlives the opening by this much, so a deliver run can still take it
MODES = ("off", "shadow", "on")
VERDICTS = ("deliver", "silent")
DROP_REASONS = ("stale", "duplicate", "low_value", "wrong", "untrusted_instruction", "other")
OPEN = ("pending", "evaluating", "evaluated")  # a window not used yet
EDITOR_JOB = "edition-editor"
TIMEOUT = 300             # after the packet was offered to a run
UNOFFERED = 20 * 60       # no run took it: one 15-minute cron period and some slack
BEFORE_END = 15 * 60      # keep-all at the latest this long before the window ends, so a deliver run can send it
CANDIDATES = 10           # shortcut: more wait for the next window; raise if windows really hold more
CHANGES = 5


def waits(p):
    return (candidates.learns(p) and p.get("priority") != "urgent" and p.get("type") != "awaited" and not p.get("due_soon")
            and not p.get("edition") and not p.get("sensitive"))  # a delivery retry already had its window; a sensitive appointment pack is seen by no second run


def editable(p):
    """What the editor may see and hold: never a question, which the user has to answer."""
    return waits(p) and p.get("kind") != "ask"


def windows(k, day, now):
    """(name, natural key, start, end) of one local day."""
    tz = k.tz()
    zone = getattr(tz, "key", None) or f"fixed:{int(datetime.fromtimestamp(now, tz).utcoffset().total_seconds())}"
    for name, bounds in WINDOWS.items():
        start, end = (local_boundary(datetime.combine(day, at), tz).timestamp() for at in bounds)
        if start < end:
            yield name, keys.edition_key(day.isoformat(), name, zone), start, end


def jitter(home, day, name):
    return int(hashlib.sha256(f"{home}|{day}|{name}".encode()).hexdigest()[:8], 16) % (JITTER + 1)


def next_slot(k, prefs, now, tz):
    """The first window from now that was not used and overlaps waking hours, as {key, opens, deadline}; None when
    none does, and then nothing waits. `opens <= now` means it is open."""
    today = datetime.fromtimestamp(now, tz).date()
    for day in (today + timedelta(days=n) for n in range(3)):
        for name, key, start, end in windows(k, day, now):
            deadline = end + GRACE
            row = one(k.store, "edition", key) or {"state": "pending", "payload": {}}
            p = row["payload"]
            if deadline <= now or row["state"] not in OPEN:
                continue
            # "window" has no daily allowance, so gate answers waking hours only
            opens = notifier.gate("window", prefs, max(start + jitter(k.home, day, name), now), tz)
            if opens < deadline:
                return {"key": key, "opens": opens, "deadline": deadline, "state": row["state"],
                        "kept": p.get("kept") or [],
                        # no answer is coming that could hold anything: fell back, or offered in shadow
                        "unwaited": bool(p.get("fallback") or row["state"] == "pending" and p.get("evaluating_at"))}
    return None


def hold(slot, e, now):
    """Until when notice `e` waits for `slot`; None when it is open, or `e` would expire first."""
    if not slot or slot["opens"] <= now or not waits(e["payload"]):
        return None
    deadline = candidates.extended(e, slot["opens"]) or e["deadline"]
    return slot["opens"] if deadline > slot["opens"] + SPARE else None


def edited(k, prefs, slot, e, now, tz):
    """What the editor lets claim do with `e` in the open window `slot`: None, take it (kept, or nothing to wait for);
    "skip", leave it for this run; "outside", send it as without editions (it would expire first); a time, hold it for
    the following window (it was not among what the editor kept)."""
    if prefs["edition_editor"] != "on" or not slot or slot["opens"] > now or not editable(e["payload"]):
        return None
    if slot["unwaited"] or slot["state"] == "evaluated" and e["id"] in slot["kept"]:
        return None
    if e["deadline"] <= now + SPARE:
        return "outside"
    if slot["state"] != "evaluated":
        return "skip"
    return hold(next_slot(k, prefs, slot["deadline"], tz), e, now) or "outside"


def reorder(rows, slot, prefs):
    """`rows` with the editor's kept notices in its order, each still in a place a kept one had."""
    if prefs["edition_editor"] != "on" or not slot or slot["state"] != "evaluated":
        return rows
    rank = {ref: n for n, ref in enumerate(slot["kept"])}
    kept = iter(sorted((e for e in rows if e["id"] in rank), key=lambda e: rank[e["id"]]))
    return [next(kept) if e["id"] in rank else e for e in rows]


def spares(k, prefs, slot, p, now):
    """True when claiming the question `p` must leave the window to the notices the editor is working on."""
    return bool(prefs["edition_editor"] == "on" and slot and p.get("kind") == "ask" and eligible(k, now))


def use(k, slot, now):
    """Mark `slot` delivered; call it inside the transaction that claims its notices."""
    e = k.store.create("edition", slot["key"], {}, deadline=slot["deadline"], now=now)
    patch(k.store, e["id"], "delivered", expect=OPEN, reason="claim", now=now)


def tick(k, now):
    """Tick step: a row per window that is open or in grace; past its end with nothing to wait for it, silent.
    Store.tick turns a row still pending at end + GRACE into skipped_missed."""
    try:
        prefs = preferences(k.home)
        if not prefs["editions"]:
            return 0
    except ValueError:
        return 0
    done = 0
    for _, key, start, end in windows(k, datetime.fromtimestamp(now, k.tz()).date(), now):
        if not start <= now < end + GRACE:
            continue
        with k.store.atomic():
            row = one(k.store, "edition", key)
            if not row:
                k.store.create("edition", key, {}, deadline=end + GRACE, now=now)
                done += 1
            elif row["state"] in ("pending", "evaluated") and now >= end and not any(
                    waits(e["payload"]) and (e["payload"].get("next_eligible") or 0) < end + GRACE
                    for e in k.store.query("notice", state=notifier.UNSENT)):
                patch(k.store, row["id"], "silent", reason="no_candidates", now=now)
                done += 1
    if prefs["edition_editor"] != "off":
        done += offer(k, prefs, now) + overdue(k, prefs, now)
    return done


# -- the editor ---------------------------------------------------------------------------------------
def eligible(k, now):
    """Scheduled notices that would wait for this window and may go now, in pacing order."""
    return sorted((e for e in k.store.query("notice", state="scheduled")
                   if editable(e["payload"]) and (e["payload"].get("next_eligible") or 0) <= now
                   and not notifier.stale(e["payload"], now)), key=pacing.order)


def editor_job(k, now):
    """The owned job, when it can run now; else None and the window does not wait for it. A host that cannot be read
    counts as cannot run: keep-all loses nothing."""
    from . import usage  # usage imports packets, which imports this module
    if usage.over(k, now) or paused(((k.store.meta("circuit") or {}).get("edition") or {}).get("until", 0), now):
        return None
    job = k.adapter.cron.job(EDITOR_JOB)
    return job if job and job.get("enabled") else None


def offer(k, prefs, now):
    """At the opening of a window with something waiting, hand it to the editor once."""
    slot = next_slot(k, prefs, now, k.tz())
    if not slot or slot["opens"] > now or slot["state"] != "pending":
        return 0
    waiting = eligible(k, now)[:CANDIDATES]
    if not waiting:
        return 0
    with k.store.atomic():
        row = one(k.store, "edition", slot["key"]) or k.store.create("edition", slot["key"], {}, deadline=slot["deadline"], now=now)
        if row["state"] != "pending" or row["payload"].get("evaluating_at"):
            return 0
        patch(k.store, row["id"], "evaluating" if prefs["edition_editor"] == "on" else None, reason="editor:offer", now=now,
              payload={"evaluating_at": now, "candidates": [e["id"] for e in waiting],
                       "deadline": slot["deadline"]})  # a delivered row carries none
    if job := editor_job(k, now):
        k.adapter.cron.wake(job["id"])
    return 1


def unanswered(k, now):
    return [r for r in k.store.query("edition", since=now - D)
            if r["payload"].get("evaluating_at") and not r["payload"].get("verdict") and not r["payload"].get("fallback")]


def overdue(k, prefs, now):
    """Keep-all for a slot whose editor cannot run, did not answer in time, or whose window is about to end."""
    done, job = 0, None
    for row in unanswered(k, now):
        p = row["payload"]
        job = job or editor_job(k, now)
        offered = p.get("offered_at")
        due = min(offered + TIMEOUT if offered else p["evaluating_at"] + UNOFFERED, p["deadline"] - GRACE - BEFORE_END)
        if job and now < due:
            continue
        with k.store.atomic():
            current = k.store.get(row["id"])
            if current["payload"].get("verdict") or current["payload"].get("fallback"):
                continue
            change = {"fallback": "timeout" if job else "unavailable"}
            if current["state"] == "evaluating":
                kept = [e["id"] for e in eligible(k, now)]
                patch(k.store, row["id"], "evaluated", reason="editor:fallback", now=now, payload={**change, "kept": kept})
                for e in map(k.store.get, kept):
                    candidates.record_decision(k.store, e, stage="editor", reason="edition_editor_fallback", verdict="sent",
                                               now=now, tz=k.tz())
            else:  # shadow, or the editor was switched off meanwhile: nothing was waiting on it
                patch(k.store, row["id"], reason="editor:fallback", now=now, payload={**change, "shadow": True})
            done += 1
    return done


def candidate(e):
    p = e["payload"]
    made = p.get("artifact")
    text = notifier.text_of(p)
    return {"ref": e["id"], "title": p.get("title"), "text": clip(text, notifier.TEXT_MAX), "text_hash": candidates._hash(text),
            "type": p.get("type"), "priority": p.get("priority"), "topic": p.get("topic"),
            "decision_needed": p.get("decision_needed"), "score": p.get("score"), "components": p.get("components"),
            "verified_at": p.get("verified_at"), "expires_at": e["deadline"],
            **({"artifact": {"kind": made.get("kind"), "path": made["path"]}} if made else {})}


def changes(k, now):
    """What happened since the last edition that went out, and the user's recent deliveries and ratings."""
    last = max((r["state_since"] for r in k.store.query("edition", state="delivered", since=now - 7 * D)), default=now - D)
    delta = recheck.delta(k, {"generated_at": last}, now)  # redacted and bounded; scrubbed from stored packets alike
    delta.pop("transcript_tail", None)
    delta.pop("delta_refs")
    watches = sorted((e for e in k.store.query("watch") if e["updated"] > last), key=lambda e: e["updated"], reverse=True)
    delta["watch_changes"] = [{"ref": e["id"], "state": e["state"], "check": clip(e["payload"].get("check"), 200)}
                              for e in watches[:CHANGES]]
    sent = k.store.query("notice", state=notifier.SPENT, since=now - 7 * D)
    newest = sorted(sent, key=candidates.sent_at, reverse=True)[:CHANGES]
    rated = [e for e in sorted(sent, key=candidates.sent_at, reverse=True) if e["payload"].get("feedback")][:CHANGES]
    view = claims.veil(k)
    return delta, [{"title": view(e)["payload"].get("title"), "at": candidates.sent_at(e)} for e in newest], \
        [{"title": view(e)["payload"].get("title"), "value": e["payload"]["feedback"].get("value")} for e in rated]


def items(k, n, now, offered):
    """(packet items, context) of the one slot waiting for the editor; nothing while it is off."""
    prefs = preferences(k.home)
    mode = prefs["edition_editor"]
    if not prefs["editions"] or mode == "off":
        return [], {}
    for row in unanswered(k, now):
        if row["payload"]["deadline"] <= now or mode == "on" and row["state"] != "evaluating":
            continue
        rows = [e for e in map(k.store.get, row["payload"]["candidates"]) if mode == "shadow" or e["state"] == "scheduled"]
        if not rows:
            continue
        delta, sent, rated = changes(k, now)
        item = {"kind": "edition", "ref": row["id"], "window": row["natural_key"].split(":")[2],
                "candidates": [candidate(e) for e in rows], "delta": delta, "recent_deliveries": sent,
                "recent_feedback": rated}
        settings = {name: prefs[name] for name in ("blocked_topics", "daily_max", "min_gap_minutes", "start_hour", "end_hour", "start_minute", "end_minute")}
        return [item], {"standing_rules": recheck.standing_rules(k), "settings": settings, "bundle_max": prefs["bundle_max"]}
    return [], {}


def stamp(k, offered, now):
    for i in offered:
        patch(k.store, i["ref"], reason="editor:offered", payload={"offered_at": now}, now=now)


def verdict_of(i, r, bundle_max):
    """(verdict, {ref: drop reason}, order, {ref: text}) of a well-formed answer about item `i`; raises otherwise."""
    shown = {c["ref"] for c in i["candidates"]}
    verdict = r.get("verdict")
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")

    def refs(name, rows):
        if len(set(rows)) != len(rows) or not set(rows) <= shown:
            raise ValueError(f"{name} may only name each candidate of this item once; nothing can be added")
        return rows

    drop, rewrite = r.get("drop") or [], r.get("rewrite") or []
    if any(d.get("reason") not in DROP_REASONS for d in drop):
        raise ValueError(f"drop reason must be one of {', '.join(DROP_REASONS)}")
    refs("drop", [d.get("ref") for d in drop])
    refs("rewrite", [w.get("ref") for w in rewrite])
    order = refs("order", list(r.get("order") or []))
    dropped = {d["ref"]: d["reason"] for d in drop}
    if len(order) > bundle_max or dropped.keys() & {*order, *(w["ref"] for w in rewrite)}:
        raise ValueError(f"order holds at most {bundle_max} refs, and a dropped ref is neither ordered nor rewritten")
    return verdict, dropped, order, {w["ref"]: str(w.get("text") or "") for w in rewrite}


def editor_result(k, i, r, now):
    """Apply one answer whole or not at all; the first one settles the slot, and a late one changes nothing."""
    prefs = preferences(k.home)
    mode = prefs["edition_editor"]
    verdict, dropped, order, texts = verdict_of(i, r, prefs["bundle_max"])
    if mode == "off":
        return {"result": "off"}
    with k.store.atomic():
        row = k.store.get(i["ref"])
        p = row["payload"]
        if p.get("verdict") or p.get("fallback") or mode == "on" and row["state"] != "evaluating":
            return {"result": "not_pending"}
        offered = {c["ref"]: c for c in i["candidates"]}
        live = {ref: e for ref in offered if (e := k.store.get(ref)) and (mode == "shadow" or e["state"] == "scheduled")}
        private = any(e["payload"].get("private") for e in live.values())
        changed = {}
        for ref, text in texts.items():
            e = live.get(ref)
            if not e or candidates._hash(notifier.text_of(e["payload"])) != offered[ref]["text_hash"]:
                continue  # gone or changed since it was shown: the newer text stands
            if private and not e["payload"].get("private"):
                raise ValueError("no rewrite of a shareable notice in a window that also holds a private one")
            changed[ref] = recheck.revised(e["payload"], text)
        if verdict == "silent":
            dropped, order, changed = {ref: dropped.get(ref, "other") for ref in offered}, [], {}
        record = {"verdict": verdict, "drop": dropped, "order": order, "rewritten": sorted(changed), "answered_at": now}

        def log(ref, reason, outcome):
            candidates.record_decision(k.store, k.store.get(ref), stage="editor", reason=reason, verdict=outcome, now=now, tz=k.tz())

        if mode == "shadow":
            patch(k.store, row["id"], reason="editor:shadow", payload={**record, "shadow": True}, now=now)
            for ref in live.keys() & dropped.keys():
                log(ref, "edition_drop", "held")
            return {"result": "logged"}
        for ref in live.keys() & dropped.keys():
            if notifier.withdraw(k, ref, reason=f"edition_drop:{dropped[ref]}", now=now):
                log(ref, "edition_drop", "withdrawn")
        for ref, text in changed.items():
            # the re-check must see the new text: its earlier answer and offer no longer count (recheck.approved)
            old = live[ref]["payload"]
            patch(k.store, ref, expect=("scheduled",), reason="edition:rewrite", now=now, payload={
                "text": text, "recheck_offered_at": None,
                "edition_edit": {"at": now, "text_hash": candidates._hash(text), "until": p["deadline"] - GRACE - BEFORE_END,
                                 "original": (old.get("edition_edit") or {}).get("original") or notifier.text_of(old)}})
            log(ref, "edition_rewrite", "sent")
        kept = [ref for ref in (*order, *(ref for ref in offered if ref not in order)) if ref in live and ref not in dropped]
        patch(k.store, row["id"], "silent" if verdict == "silent" else "evaluated", reason=f"editor:{verdict}", now=now,
              payload={**record, "kept": kept})
    return {"result": verdict, "kept": kept}
