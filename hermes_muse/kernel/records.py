"""What the private main session records or removes for the user (design 2.6 writes): interests and ideas,
feedback, forget, Feed items and their files. surface maps tool arguments to these calls; entity state is
written only in kernel/ (goals, watches and notices live in their own modules)."""
from ..content_io import DomainError, Files, revision
from ..locks import file_lock
from . import artifacts, brief, checkins, claims, commitments, companion, dated, dates, deck, detectors, followups, lookback, loops, maintenance, meetings, notifier, offers, packs, promises, recheck, replies, reviews, routines, subscriptions, suggestions, touch, wins
from .common import D, one, patch
from .store import keys, title_key

FEED_DIR = "workspace/your_files/feed"
REMEMBER_FOR = 14 * D


def lock(k):
    return file_lock(k.home / "muse" / "mutations.lock")


def remember(k, kind, title, *, rationale="", expires=None, extra=None, now):
    """interest/idea by title: recorded, or renewed (active again, new expiry) when the title is known."""
    store, deadline = k.store, expires or now + REMEMBER_FOR
    payload = {"title": title.strip(), "rationale": rationale or "", **(extra or {})}
    with store.atomic():
        e = store.create(kind, title_key(title), {**payload, "created": now}, deadline=deadline, now=now)
        if e["existing"]:
            e = patch(store, e["id"], "active", reason="renew", payload=payload, deadline=deadline, now=now)
    return {"result": "renewed" if e["version"] > 1 else "recorded", "id": e["id"], "expires": e["deadline"]}


def feedback(k, e, value, note="", *, now, choice=None, session_id=None):
    """The user's reaction; a finding resolves or is dismissed, stop ends an interest/idea, drops a commitment or
    removes an annual date and withdraws an unsent notice, useful accepts and not_useful/stop dismiss an opportunity
    or suggestion, `answered` records the user's answer to a sent question notice (choice and/or note) without
    changing its state."""
    if value == "answered":
        note = str(note or "").strip()
        choice = str(choice or "").strip()
        p = e["payload"]
        if e["kind"] == "notice" and p.get("offer_items") and e["state"] == "sent":  # picks one of the notice's offers
            if not choice or note:
                raise ValueError("a notice with offers is answered with choice, one of its labels")
            result = offers.take(k, e["id"], choice, now)
            made = next((t["commitment"] for t in k.store.get(e["id"])["payload"].get("taken") or () if t["label"] == choice and t["result"] == "set"), None)
            return {"result": result, "id": e["id"], "state": "sent", **({"reminder": made} if made and p.get("after") else {})}
        if e["kind"] != "notice" or p.get("kind") != "ask" or e["state"] != "sent":
            raise ValueError("value=answered applies only to a sent question notice (kind=ask, state=sent)")
        if not (choice or note):
            raise ValueError("value=answered needs choice or note")
        if len(choice) > 200:
            raise ValueError("choice must be at most 200 characters")
        options = [str(o) for o in p.get("options") or () if str(o)]
        if options and choice and choice not in options:
            raise ValueError(f"choice must be one of the notice's options: {', '.join(options)}")
        moved = patch(k.store, e["id"], reason="feedback:answered", payload={"answer": {"choice": choice, "note": note, "at": now}, **artifacts.acted(p)}, now=now)
        return {"result": "recorded", "id": e["id"], "state": (moved or k.store.get(e["id"]))["state"]}
    if choice:
        raise ValueError("choice applies only to value=answered")
    if value == "undo" and e["kind"] in ("commitment", "open_loop", "annual_date"):  # takes back a Done, Drop or Stop of the last 10 minutes
        return {"result": "recorded", "id": e["id"], "state": followups.undo(k, e["id"], now)["state"]}
    if value in deck.ACTIONS:
        if e["kind"] != "notice":
            raise ValueError(f"value={value} applies only to a notice with a card")
        return deck.send(k, e["id"], now, session_id) if value == "send" else deck.ACTIONS[value](k, e["id"], now)
    mark = {"feedback": {"value": value, "note": note, "at": now}}
    if e["kind"] == "suggestion":
        if value not in ("useful", "not_useful", "stop"):
            raise ValueError("value must be useful, not_useful or stop for a suggestion")
        row = (suggestions.accept(k, e["id"], now=now, mark=mark) if value == "useful"
               else suggestions.dismiss(k, e["id"], value, now, mark=mark))
        return {"result": "recorded", "id": e["id"], "state": row["state"]}
    if e["kind"] == "meeting":
        return meetings.mark(k, e, value, now)
    if e["kind"] == "dated":
        if value not in ("useful", "not_useful", "stop"):
            raise ValueError("value must be useful (handled), not_useful or stop (not relevant) for a dated item")
        verb = "done" if value == "useful" else "drop"
        if (e["payload"].get("handled") or {}).get("verb") == verb:
            return {"result": "unchanged", "id": e["id"], "state": e["state"]}
        dated.act(k, e["id"], verb, now)
        return {"result": "recorded", "id": e["id"], "state": e["state"], "verb": verb}
    if e["kind"] == "open_loop":
        if value not in ("useful", "not_useful", "stop"):
            raise ValueError("value must be useful (it is done), not_useful or stop (drop it) for an open loop")
        row = loops.close(k, e["id"], "resolved" if value == "useful" else "dropped", now)
        return {"result": "recorded", "id": e["id"], "state": row["state"]}
    if e["kind"] == "opportunity":
        if value not in ("useful", "not_useful", "stop"):
            raise ValueError("value must be useful, not_useful or stop for an opportunity")
        to = "accepted" if value == "useful" else "dismissed"
        with k.store.atomic():
            moved = patch(k.store, e["id"], to, expect=("open",), reason=f"feedback:{value}", payload=mark, now=now)
        return {"result": "recorded", "id": e["id"], "state": (moved or k.store.get(e["id"]))["state"]}
    if e["kind"] == "notice" and value in notifier.FEEDBACK_VALUES:
        with k.store.atomic():
            current = k.store.get(e["id"])
            if current is None:
                raise KeyError(f"unknown notice {e['id']!r}")
            old = current["payload"].get("feedback")
            if isinstance(old, dict) and old.get("value") == value:
                return {"result": "recorded", "id": current["id"], "state": current["state"]}
            if value == "stop":
                notifier.withdraw(k, e["id"], reason="user_feedback", now=now)
            moved = patch(k.store, e["id"], reason=f"feedback:{value}", now=now,
                          payload={**mark, **(artifacts.acted(current["payload"]) if value == "useful" else {})})
            notifier.record_feedback(k.store, current["payload"], value, now)
            packs.rated(k, current["payload"], value, now)
            if value != "useful":  # a draft the user rated down is never sent
                deck.void_card(k, e["id"], now)
        return {"result": "recorded", "id": e["id"], "state": (moved or k.store.get(e["id"]))["state"]}
    if e["kind"] == "commitment" and value == "stop":
        with k.store.atomic():
            moved = patch(k.store, e["id"], "dropped", expect=("open",), reason=f"feedback:{value}", payload=mark, now=now)
            commitments.withdraw_notices(k, e["id"], "user_feedback", now)
        return {"result": "recorded", "id": e["id"], "state": (moved or k.store.get(e["id"]))["state"]}
    if e["kind"] == "annual_date" and value == "stop":
        with k.store.atomic():
            moved = patch(k.store, e["id"], "removed", expect=("active",), reason=f"feedback:{value}", payload=mark, now=now)
            dates.withdraw_notices(k, e["id"], "user_feedback", now)
        return {"result": "recorded", "id": e["id"], "state": (moved or k.store.get(e["id"]))["state"]}
    to, expect = None, None
    if e["kind"] == "finding":
        to, expect = ("resolved" if value == "useful" else "dismissed"), ("open",)
    elif e["kind"] in ("interest", "idea") and value == "stop":
        to, expect = "stopped", ("active", "expired")
    moved = patch(k.store, e["id"], to, expect=expect, reason=f"feedback:{value}", payload=mark, now=now)
    return {"result": "recorded", "id": e["id"], "state": (moved or k.store.get(e["id"]))["state"]}


def reset_learning(k):
    """Clear what was learned from ratings and ignored notices; idempotent."""
    notifier.reset_learning(k.store, k.clock())
    routines.reset(k.store)
    return {"result": "reset"}


def _forget_drawn(k, ref, now, said=""):
    """Blank every notice drafted from the entity `ref`, and each daily brief that listed it as `said`."""
    def drawn(p):
        return (ref in (p.get("evidence") or ()) or p.get("interest_id") == ref
                or bool(said) and p.get("topic") == notifier.BRIEF_TOPIC and said in notifier.text_of(p))
    notices = [n for n in k.store.query("notice") if drawn(n["payload"])]
    for n in notices:  # the follow-up reminder an after-event question made goes too, while it still names the event (a renamed one stays)
        title = next((i["args"]["what"].split('"')[1] for i in n["payload"].get("offer_items") or () if i.get("fixed") and '"' in i["args"]["what"]), None) if n["payload"].get("after") else None
        for t in n["payload"].get("taken") or ():
            c = title and t.get("commitment") and k.store.get(t["commitment"])
            if c and not c["payload"].get("forgotten") and title.lower() in c["payload"]["what"].lower():
                _forget_commitment(k, c, now)
    recheck.forget_notices(k, notices, now)
    checkins.scrub(k, {ref, *(n["id"] for n in notices)}, now)


def _forget_commitment(k, e, now):
    """Scrub one commitment (open -> dropped, terminal states patched in place), leave its tombstone and withdraw
    any unsent reminder naming it. Caller holds the Store transaction."""
    store = k.store
    store.create("tombstone", e["natural_key"], {"kind": "commitment", "at": now}, now=now)
    scrub = {"what": "", "quote": "", "forgotten": True, **({"prepare": ""} if e["payload"].get("prepare") else {}),
             **({"prep": None} if e["payload"].get("prep") else {})}
    if not e["payload"].get("forgotten"):
        patch(store, e["id"], "dropped", expect=("open",), reason="forget", payload=scrub, now=now) or \
            patch(store, e["id"], reason="forget", payload=scrub, now=now)
    for s in store.query("suggestion"):  # every repeat offer made from this reminder goes with it, whatever its state, and its sent question
        if s["payload"].get("kind") == "routine" and not s["payload"].get("forgotten") and "repeat" in s["payload"] and commitments._same(s["payload"].get("what")) == commitments._same(e["payload"].get("what")):
            _forget_suggestion(k, s, now)
    commitments.withdraw_notices(k, e["id"], "forget", now)
    _forget_drawn(k, f"commitment:{e['id']}", now, brief._label(e["payload"].get("what")))


def _forget_prepared(k, ids, now):
    """Delete the prepared files that went with the reminders of these commitments (outside the transaction: files lock first)."""
    refs = {f"commitment:{i}" for i in ids}
    artifacts.forget_files(k, [n for n in k.store.query("notice") if refs & set(n["payload"].get("evidence") or ())], now)


def _forget_loop(k, e, now):
    """Scrub one open loop, its tombstone, its unsent reminder, sent ones' words and the copies packets hold."""
    store = k.store
    store.create("tombstone", e["natural_key"], {"kind": "open_loop", "at": now}, now=now)
    scrub = {"what": "", "quote": "", "counterparty": "", "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(store, e["id"], "dropped", expect=loops.OPEN, reason="forget", payload=scrub, now=now) or \
            patch(store, e["id"], reason="forget", payload=scrub, now=now)
    loops.withdraw_notices(k, e["id"], "forget", now)
    _forget_drawn(k, f"open_loop:{e['id']}", now)
    for packet in store.query("packet"):
        context = packet["payload"].get("context") or {}
        kept = [x for x in context.get("open_loops", ()) if x.get("id", x.get("ref")) != e["id"]]
        if len(kept) != len(context.get("open_loops", ())):
            patch(store, packet["id"], reason="forget", payload={"context": {**context, "open_loops": kept}}, now=now)


def _forget_reply(k, e, now):
    """Scrub one reply-debt row (it is closed, so no list shows it) and leave its tombstone so the patrol cannot rebuild it.
    The addresses and words in patrol packets go with the packet (30 days after it closed). Caller holds the Store transaction."""
    k.store.create("tombstone", e["natural_key"], {"kind": "reply_debt", "at": now}, now=now)
    scrub = {"title": "", "name": "", "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(k.store, e["id"], "closed", expect=("open",), reason="forget", payload=scrub, deadline=now + replies.KEEP, now=now) or \
            patch(k.store, e["id"], reason="forget", payload=scrub, now=now)


def _forget_annual_date(k, e, now):
    """Scrub one annual date (active -> removed, terminal states patched in place), leave its tombstone and withdraw
    any unsent notice naming it. Caller holds the Store transaction."""
    store = k.store
    store.create("tombstone", e["natural_key"], {"kind": "annual_date", "at": now}, now=now)
    scrub = {"label": "", "quote": "", "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(store, e["id"], "removed", expect=("active",), reason="forget", payload=scrub, now=now) or \
            patch(store, e["id"], reason="forget", payload=scrub, now=now)
    dates.withdraw_notices(k, e["id"], "forget", now)
    _forget_drawn(k, f"annual_date:{e['id']}", now, brief._label(e["payload"].get("label")))


def _block_mail(store, name, now):
    """Tombstones that stop a mail suggestion for this service: its own key and its first word's (no name is kept)."""
    if name:
        for key in (keys.subscription_suggestion_key(name), keys.subscription_head_key(name)):
            if key:
                store.create("tombstone", key, {"kind": "suggestion", "at": now}, now=now)


def _forget_subscription(k, e, now):
    """Scrub one subscription (active/paused -> cancelled, a cancelled row patched in place), leave its tombstone and withdraw its
    unsent reminders; the sent ones' words and every Briefing that listed it are blanked. Caller holds the Store transaction."""
    store = k.store
    store.create("tombstone", e["natural_key"], {"kind": "subscription", "at": now}, now=now)
    _block_mail(store, e["payload"].get("name"), now)  # a mail suggestion can never rebuild it
    scrub = {"name": "", "notes": "", "payment_label": "", "category": "", "color": "", "amount_minor": None, "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(store, e["id"], "cancelled", expect=("active", "paused"), reason="forget", payload=scrub, now=now) or \
            patch(store, e["id"], reason="forget", payload=scrub, now=now)
    subscriptions.withdraw_notices(k, e["id"], "forget", now)
    _forget_drawn(k, e["id"], now, brief._label(e["payload"].get("name")))


def _forget_suggestion(k, e, now):
    """Scrub one suggestion (pending -> dismissed, terminal rows patched in place), leave its tombstone and withdraw
    any unsent notice naming it. Caller holds the Store transaction."""
    store = k.store
    store.create("tombstone", e["natural_key"], {"kind": "suggestion", "at": now}, now=now)
    if e["payload"].get("source") == "email":
        _block_mail(store, e["payload"].get("name"), now)
    scrub = {"title": "", "what": "", "quote": "", "name": "", "summary": "", "questions": [], "amount_minor": None, "currency": None, "next_date": None, "feedback": None, "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(store, e["id"], "dismissed", expect=("pending",), reason="forget", payload=scrub, now=now) or \
            patch(store, e["id"], reason="forget", payload=scrub, now=now)
    suggestions.withdraw_notices(k, e["id"], "forget", now)
    _forget_drawn(k, f"suggestion:{e['id']}", now)


def _forget_meeting(k, e, now):
    """Scrub one meeting (title and upstream id), leave its tombstone and blank every notice drafted from it. Caller holds
    the Store transaction; its prepared files go afterwards (`artifacts.forget_files`)."""
    k.store.create("tombstone", e["natural_key"], {"kind": "meeting", "at": now}, now=now)
    scrub = {"title": "", "upstream_id": None, "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(k.store, e["id"], "done", expect=("upcoming", "cancelled"), reason="forget", payload=scrub, now=now) or \
            patch(k.store, e["id"], reason="forget", payload=scrub, now=now)
    _forget_drawn(k, e["id"], now)
    meetings.scrub_packets(k, e, now)


def _forget_dated(k, e, now):
    """Scrub one dated item (title and upstream id), leave its tombstone and blank every notice drafted from it. Caller holds
    the Store transaction."""
    k.store.create("tombstone", e["natural_key"], {"kind": "dated", "at": now}, now=now)
    scrub = {"title": "", "upstream_id": None, "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(k.store, e["id"], "dismissed", expect=("upcoming",), reason="forget", payload=scrub, now=now) or \
            patch(k.store, e["id"], reason="forget", payload=scrub, now=now)
    _forget_drawn(k, e["id"], now, brief._label(e["payload"].get("title")))
    dated.scrub_packets(k, e, now)


def _forget_opportunity(k, e, now):
    """Scrub one workflow opportunity (open -> dismissed, terminal rows patched in place) and leave its tombstone;
    nothing was ever sent for it. Caller holds the Store transaction."""
    store = k.store
    store.create("tombstone", e["natural_key"], {"kind": "opportunity", "at": now}, now=now)
    scrub = {"title": "", "suggestion": "", "reason": "", "evidence": [], "feedback": None, "forgotten": True}
    if not e["payload"].get("forgotten"):
        patch(store, e["id"], "dismissed", expect=("open",), reason="forget", payload=scrub, now=now) or \
            patch(store, e["id"], reason="forget", payload=scrub, now=now)


def forget(k, e, *, now):
    """Scrub a signal, interest, idea, claim, open loop, commitment, annual date, opportunity or suggestion and leave a tombstone so
    old evidence cannot recreate it (a detector keeps its event hashes instead); forgetting a signal also scrubs the claims, commitments, annual dates, opportunities
    and suggestions derived from it; a Feed item is deleted."""
    maintenance.forget(k, now)  # before any transaction: files lock first, then the Store
    companion.forget(k.store)
    promises.forget(k, now)
    brief.unfocus(k, e["id"])
    if e["kind"] == "feed":
        with k.store.atomic():
            _forget_drawn(k, e["id"], now)
        delete_feed(k, e, now=now)
        return {"result": "deleted", "id": e["id"]}
    kind, store = e["kind"], k.store
    if kind == "meeting":
        with store.atomic():
            _forget_meeting(k, e, now)
        artifacts.forget_files(k, [n for n in store.query("notice") if e["id"] in (n["payload"].get("evidence") or ())], now)
        return {"result": "forgotten", "id": e["id"]}
    if kind == "dated":
        with store.atomic():
            _forget_dated(k, e, now)
        return {"result": "forgotten", "id": e["id"]}
    if kind == "commitment":
        with store.atomic():
            _forget_commitment(k, e, now)
        _forget_prepared(k, [e["id"]], now)
        return {"result": "forgotten", "id": e["id"]}
    with store.atomic():
        if kind == "detector":
            detectors.forget(k, e, now)
            return {"result": "forgotten", "id": e["id"]}
        if kind == "claim":
            claims.forget(k, e, now)
            claims.scrub_packets(k, [e["id"]])
            _forget_drawn(k, f"claim:{e['id']}", now)  # the monthly "what I've learned" note that named this guess
            return {"result": "forgotten", "id": e["id"]}
        if kind == "open_loop":
            _forget_loop(k, e, now)
            return {"result": "forgotten", "id": e["id"]}
        if kind == "annual_date":
            _forget_annual_date(k, e, now)
            return {"result": "forgotten", "id": e["id"]}
        if kind == "subscription":
            _forget_subscription(k, e, now)
            return {"result": "forgotten", "id": e["id"]}
        if kind == "reply_debt":
            _forget_reply(k, e, now)
            return {"result": "forgotten", "id": e["id"]}
        if kind == "opportunity":
            _forget_opportunity(k, e, now)
            return {"result": "forgotten", "id": e["id"]}
        if kind == "suggestion":
            _forget_suggestion(k, e, now)
            return {"result": "forgotten", "id": e["id"]}
        store.create("tombstone", e["natural_key"], {"kind": kind, "at": now}, now=now)
        scrub = {"excerpt": "", "facts": [], "pointer": {}} if kind == "signal" else {"title": "", "rationale": "", "sources": []}
        to = {"signal": "disposed", "interest": "stopped", "idea": "stopped"}[kind]
        if not e["payload"].get("forgotten"):
            patch(store, e["id"], to, expect=("new", "parked") if kind == "signal" else ("active", "expired"),
                  reason="forget", payload={**scrub, "forgotten": True}, now=now) or \
                patch(store, e["id"], reason="forget", payload={**scrub, "forgotten": True}, now=now)
        if kind == "interest":
            _forget_drawn(k, e["id"], now)
        if kind == "signal":
            lookback.forget(k, e["natural_key"], e["payload"].get("session_id"), now)
            stated = claims.forget_source(k, e["natural_key"], now)
            for c in stated:
                _forget_drawn(k, f"claim:{c}", now)
            claims.scrub_packets(k, stated, e["natural_key"], e["payload"].get("created"))
            drawn = []
            for derived in store.query("commitment"):
                if derived["payload"].get("signal_ref") == e["natural_key"]:
                    _forget_commitment(k, derived, now)
                    drawn.append(derived["id"])
            for derived in store.query("open_loop"):
                if derived["payload"].get("signal_ref") == e["natural_key"]:
                    _forget_loop(k, derived, now)
            for derived in store.query("annual_date"):
                if derived["payload"].get("signal_ref") == e["natural_key"]:
                    _forget_annual_date(k, derived, now)
            for derived in store.query("opportunity"):
                if f"review:{e['natural_key']}" in (derived["payload"].get("evidence") or ()):
                    _forget_opportunity(k, derived, now)
            for derived in store.query("suggestion"):
                if derived["payload"].get("signal_ref") == e["natural_key"]:
                    _forget_suggestion(k, derived, now)
    if kind == "signal":  # outside the transaction: the file lock is always taken first
        artifacts.forget_files(k, [n for n in store.query("notice") if n["payload"].get("lookback_signal") == e["natural_key"]], now)
        _forget_prepared(k, drawn, now)
    return {"result": "forgotten", "id": e["id"]}


def forget_content(k, rel, expected_revision, *, now):
    """Delete a note, dream or goal file and drop what was derived. A person or group page also leaves a tombstone so
    no job run recreates it."""
    goal = rel.split("/")[2] if rel.startswith("workspace/goals/") and rel.count("/") >= 3 else None
    maintenance.forget(k, now, goal)  # first: if it fails the file is still there and the forget can be retried
    companion.forget(k.store)
    promises.forget(k, now)
    if goal:
        with k.store.atomic():
            checkins.scrub(k, {goal}, now)
            k.store.set_meta("goal_undo", {s: m for s, m in k.store.meta("goal_undo", {}).items() if s != goal})
    if goal:
        wins.forget(k, f"goal:{goal}", now)
    page = rel.startswith(("memory/people/", "memory/groups/"))
    if page:
        claims.hide_page(k, rel)  # before the unlink: the page is what says these names are sensitive
        touch.forget(k, rel, now)  # also before it: it reads the page's name, and a failure leaves the file for a retry
    with lock(k):
        Files(k.home).unlink(rel, expected_revision)
        if rel.startswith(artifacts.FOLDER + "/"):
            deck.void(k, rel, now)  # a draft card built on this file can no longer be approved
    if page:
        k.store.create("tombstone", keys.page_key(rel), {"kind": "note", "at": now}, now=now)


def page_forgotten(k, rel):
    return one(k.store, "tombstone", keys.page_key(rel)) is not None


def feed_path(e):
    return f"{FEED_DIR}/{e['natural_key']}.md"


def mark_feed(k, e, change, text=None, *, now):
    mark = {"feedback": {"text": text, "at": now}} if change == "feedback" else {"pinned": change == "pin"}
    patch(k.store, e["id"], expect=("published",), reason=f"feed:{change}", payload=mark, now=now)
    return {"result": "updated", "id": e["id"], **mark}


def delete_feed(k, e, *, now):
    files, rel = Files(k.home), feed_path(e)
    with lock(k):
        try:
            files.unlink(rel, revision(files.read(rel)))
        except FileNotFoundError:
            pass
        patch(k.store, e["id"], "deleted", expect=("published",), reason="user_delete", now=now)
    with k.store.atomic():
        gone = claims.forget_source(k, e["id"], now)
        claims.scrub_packets(k, gone)
        for c in gone:
            _forget_drawn(k, f"claim:{c}", now)  # the monthly note that named a guess taken from this article


def write_feed(k, e, article):
    """feed/<key>.md for a newly recorded FeedItem; the Store entity is the record, the file its body.
    shortcut: a crash between the record and this write loses the body; resubmit returns `existing`."""
    rel = feed_path(e)
    raw = (f"# {article['title']}\n\n{article['body']}\n\n## Sources\n"
           + "".join(f"- {s}\n" for s in article["source_refs"])).encode("utf-8")
    with lock(k):
        try:
            Files(k.home).replace(rel, raw, "absent")
        except DomainError as exc:
            if exc.code != "revision_conflict":
                raise
    return rel
