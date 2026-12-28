"""What I've learned (1.0.28): about once a month one private note says what Muse has picked up about the user, with a "Not quite" button for each item.

Code only, no model run and no tokens. The beliefs are read from what Muse already keeps, each with the writer that undoes it:
a learned reminder hour (`routines.unhour`), an accepted routine (the series ends, the next reminder stays), a notice category the user's ratings have
quieted or capped (`notifier.unlearn`), one that ignoring paused (`meta.ignore_reset`), a topic resting after ignored notices (`ops.allow_again`),
a pack kind stepped down to light (`packs.unlearn`), a guessed claim (forgotten, so it is not inferred again), and the length of replies matched to the
user's own (`style.stop_matching`, 180 days). Only a claim is worded as a guess.

The note is code text of topic `muse-learned` (category `learned`, a code category: ratings never quiet it, `blocked_topics` stops it), `private`, key
`learned:<YYYY-MM>`, and written only on a full tick (step `learned`, after `routines`) in the waking hours when 30 days have passed since the last one,
none was drafted this local month, `proactive` is on, `shadow` is off and at least two beliefs are unseen. It lists at most 4, newest first. Its offers
(`kernel.offers`) are one "Not quite: <short>" per item in line order, then "All right" last, which keeps everything still open. `meta.learned_seen[key]
= {at, verdict, n}`: kept or undone, a belief is not shown again for 180 days; one shown and left unanswered may come back once.
shortcut: a topic resting for under 7 days is not told, and a hidden card (not only ignoring) can rest a topic; upgrade if either confuses someone.
A "Not quite" is checked against what holds now: a belief that changed since the note was sent is left alone and the answer says so."""
from collections import defaultdict
from datetime import datetime

from ..host.sessions import redact
from . import candidates, claims, commitments, notifier, offers, ops, packs, routines, style
from .common import D, clock_style, one_line, preferences
from .store import keys

META, SEEN = "learned", "learned_seen"
EVERY, HIDE, SHOWN_MAX, MAX_ITEMS = 30 * D, 180 * D, 2, 4
LABEL_MAX, SHORT_MAX, KEEP = 28, 17, "All right"
HEAD = "Here's what I've picked up over the past month. Tell me if any of it is off:"
NAMES = {"feed": ("feed", "articles"), "patrol": ("source", "alerts"), "goal": ("goal", "updates"), "assignment": ("task", "updates"),
         "lookback": ("follow-ups", ""), "win": ("wins", "")}
CADENCE = {"day": "daily", "weekdays": "weekdays", "week": None, "month": "monthly", "days": None}  # None: worded from the repeat's own fields


def _name(*parts):
    return redact(one_line(" ".join(str(x or "") for x in parts), 80))


def _fit(k):
    """A test for "may this text be named in a note": not Sensitive, not a hidden person's, not empty."""
    ok = claims.offerable(k)
    return lambda text: bool(_name(text)) and not claims.sensitive(text) and ok({"payload": {"subject": text}}) is True


def _belief(key, at, line, head, tail, said, refs=()):
    return {"key": key, "at": at, "line": line, "head": head, "tail": tail, "said": said, "refs": list(refs)}


def _hour(k, now):
    meta = k.store.meta("reminder_hour") or {}
    if meta.get("hour") is None:
        return []
    style = clock_style(k.home)
    at = offers.clock(datetime(2000, 1, 1, meta["hour"]), style)
    return [_belief(f"hour:{meta['hour']}", meta.get("at") or 0, f"Reminders without a time suit you best at {at}.", at, "reminders",
                    f"Got it, reminders without a time go back to {offers.clock(datetime(2000, 1, 1, routines.DEFAULT_HOUR), style)}.")]


def _routines(k, now, fit):
    out = []
    for e in k.store.query("suggestion", state="accepted"):
        p, cid = e["payload"], e["payload"].get("commitment_id")
        c = k.store.get(cid) if p.get("kind") == "routine" and cid else None
        if not c or c["state"] != "open" or c["payload"].get("forgotten") or not commitments.shared(c) or not c["payload"].get("repeat"):
            continue
        what, repeat = _name(c["payload"].get("what")), c["payload"]["repeat"]
        if not fit(what) or repeat.get("every") not in CADENCE:
            continue
        every = repeat["every"]
        if every == "week":
            day = datetime.fromtimestamp(c["payload"]["due_at"], k.tz()).strftime("%A")
            line, tail = f"{what} repeats every {day}.", f"{day}s"
        elif every == "days":
            line = tail = f"every {repeat['n']} days"
            line = f"{what} repeats {line}."
        elif every == "month":
            line, tail = f"{what} repeats monthly around the {routines._ordinal(repeat['day'])}.", "monthly"
        else:
            line, tail = f"{what} repeats {'every day' if every == 'day' else 'on weekdays'}.", CADENCE[every]
        out.append(_belief(f"routine:{cid}", e["state_since"], line, what, tail, f"Got it, {what} won't repeat. The next reminder stays.", [f"commitment:{cid}"]))
    return out


def _ratings(k, now):
    """Categories the user's own ratings quieted (stopped for now) or capped, and categories whose notices went unread so long they are paused."""
    out, data = [], k.store.meta("notice_feedback", {}) or {}
    for cat, (head, tail) in NAMES.items():
        name, level = " ".join((head, tail)).strip(), notifier.learned(k.store, now, cat)
        if level:
            at = max((x["at"] for x in data.get(cat) or () if isinstance(x, dict) and isinstance(x.get("at"), (int, float))), default=0)
            line = (f"You'd rather not hear about {name}, so I've stopped them for now." if level == "quiet"
                    else f"You've told me {name} aren't much use, so I keep them low-key.")
            out.append(_belief(f"quiet:{cat}", at, line, head, tail, f"Got it, {name} are back to normal."))
    rows = candidates.history(k.store, now)
    paused = candidates.type_cooldowns(rows, now, k.store.meta(candidates.RESET_AT) or 0, k.store.meta(candidates.IGNORE_RESET))
    for cat, end in sorted({c: max(e for (x, _), e in paused.items() if x == c) for c, _ in paused}.items()):
        if cat in NAMES:
            head, tail = NAMES[cat]
            name = " ".join((head, tail)).strip()
            out.append(_belief(f"pause:{cat}", end, f"You've been letting {name} go by, so I'm holding them for now.", head, tail, f"Got it, {name} are back to normal."))
    return out


def _topics(k, now, fit, prefs):
    """Topics that ignored notices put to rest (not the user's own rating: that is theirs to lift with a reset)."""
    rows, rule = candidates.history(k.store, now), candidates.topic_rule(prefs)
    reset, lifted, mine = k.store.meta(candidates.RESET_AT) or 0, k.store.meta(candidates.ALLOWED) or {}, defaultdict(list)
    for e in rows:
        if e["payload"].get("topic_key"):
            mine[e["payload"]["topic_key"]].append(e)
    out = []
    for topic, rs in sorted(mine.items()):
        if ops.rated(rs, now, reset) or not fit(topic):
            continue
        engaged = max([(e["payload"].get("answer") or {}).get("at") or 0 for e in rs])
        unread = [candidates.sent_at(e) for e in rs if e["state"] in ("sending", "sent", "unknown", "closed_unknown") and candidates.sent_at(e) > lifted.get(topic, -1)
                  and candidates.ignored(e, now, reset, window=float("inf")) and candidates.sent_at(e) > engaged]
        end = candidates.topic_pause(unread, rule)
        if end and end - now > candidates.TOPIC_AFTER:  # a plain rest after one send is not a belief
            name = _name(rs[-1]["payload"].get("topic") or topic)  # the topic key is lower-cased: say it as it was written
            out.append(_belief(f"rest:{topic}", end, f'You\'ve been letting "{name}" alerts go, so I\'m holding them for now.', name, "alerts",
                               f'Got it, "{name}" alerts are back to normal.'))
    return out


def _depth(k, now):
    out = []
    for kind, until in sorted((k.store.meta(packs.DEPTH) or {}).items()):
        if kind in packs.KINDS and until > now:
            out.append(_belief(f"depth:{kind}", until - packs.REST, f"{kind.capitalize()} packs work best for you short.", kind, "packs", f"Got it, {kind} packs are back to full."))
    return out


def _claims(k, now, fit):
    ok, out = claims.offerable(k), []
    for e in k.store.query("claim", state="active"):
        p = e["payload"]
        if p.get("source_type") != "model_inferred" or p.get("forgotten") or ok(e) is not True:
            continue
        subject, predicate, value = (_name(p.get(x)) for x in ("subject", "predicate", "value"))
        if not all(fit(x) for x in (subject, predicate, value)):
            continue
        what = f"your {predicate}" if subject.lower() in ("user", "me", "i", "you", "self") else f"the {predicate} for {subject}"
        out.append(_belief(f"claim:{e['id']}", e["state_since"], f"I think {what} is {value} (my guess from your messages).", value, "", "Got it, I've forgotten that guess.",
                           [f"claim:{e['id']}"]))
    return out


def _style(k, now):
    kind = style.length_of(k, now)
    if not kind:
        return []
    line = "I'm keeping my replies short, like yours." if kind == "short" else "I'm giving fuller answers, like you write."
    return [_belief("style:length", 0, line, "reply length", "", "Got it, I'll stop matching your length for now.")]


def hidden(entry, now):
    """Whether a belief with this `learned_seen` entry stays out of the note: kept or undone within 180 days, or shown twice without an answer."""
    if not entry or now - entry["at"] >= HIDE:
        return False
    return entry["verdict"] != "shown" or entry.get("n", 1) >= SHOWN_MAX


def beliefs(k, now, prefs):
    """Every belief Muse holds now that may be named, newest first: [{key, at, line, head, tail, said, refs}]."""
    fit = _fit(k)
    found = [*_hour(k, now), *_routines(k, now, fit), *_ratings(k, now), *_topics(k, now, fit, prefs), *_depth(k, now), *_claims(k, now, fit), *_style(k, now)]
    return sorted(found, key=lambda b: (-b["at"], b["key"]))


def short(head, tail=""):
    """The part of a button label after "Not quite: ", at most SHORT_MAX characters: the user's own words, the trailing kind word dropped first, then a cut
    at a word break, and only then a hard cut."""
    head = " ".join(str(head).split())
    full = f"{head} {tail}".strip()
    if len(full) <= SHORT_MAX:
        return full
    if len(head) <= SHORT_MAX:
        return head
    cut = head[:SHORT_MAX + 1]
    return cut.rsplit(" ", 1)[0] if " " in cut else cut[:SHORT_MAX]


def labels(picks):
    """One label per belief, at most LABEL_MAX characters and each its own: "Not quite: <short>", with the line number in front when two read alike."""
    shorts = [short(b["head"], b["tail"]) for b in picks]
    plain = [f"Not quite: {s}" for s in shorts]
    out = []
    for n, (s, label) in enumerate(zip(shorts, plain), 1):
        if plain.count(label) > 1:
            front = f"Not quite: {n} \u00b7 "
            label = front + s[:LABEL_MAX - len(front)]
        out.append(label)
    return out


def seen(k, belief_keys, verdict, now):
    """Record what happened to these beliefs ("shown", "keep", "unlearn"); entries older than 180 days are dropped."""
    with k.store.atomic():
        data = {b: v for b, v in (k.store.meta(SEEN) or {}).items() if now - v["at"] < HIDE}
        for b in belief_keys:
            data[b] = {"at": now, "verdict": verdict, "n": (data.get(b) or {}).get("n", 0) + (verdict == "shown")}
        k.store.set_meta(SEEN, data)


STALE, REFUSED = "That's already changed since, so I left it.", "That didn't go through, so I left it."


def undo(k, belief, now):
    """"Not quite" to one belief, called inside offers.take's transaction: its own writer, but only while the belief still holds as the card described
    it (a hour, category or pack depth that changed since is not touched). None when it was undone, else the sentence that says nothing was changed."""
    kind, _, rest = belief.partition(":")
    store = k.store
    if kind == "hour":
        if str((store.meta("reminder_hour") or {}).get("hour")) != rest:
            return STALE
        routines.unhour(store)
    elif kind == "routine":
        c = store.get(rest)
        if not (c and c["state"] == "open" and c["payload"].get("repeat")):
            return STALE
        commitments.update(k, rest, repeat="none", now=now)
    elif kind == "quiet":
        if not notifier.learned(store, now, rest):
            return STALE
        notifier.unlearn(store, rest)
    elif kind == "pause":
        rows = candidates.history(store, now)
        if rest not in {c for c, _ in candidates.type_cooldowns(rows, now, store.meta(candidates.RESET_AT) or 0, store.meta(candidates.IGNORE_RESET))}:
            return STALE
        store.set_meta(candidates.IGNORE_RESET, {**(store.meta(candidates.IGNORE_RESET) or {}), rest: now})
    elif kind == "rest":
        try:
            ops.allow_again(k, rest, now)
        except (KeyError, ValueError):  # nothing recent on it any more, or the user's own rating holds it
            return REFUSED
    elif kind == "depth":
        if packs.depth(k, rest, now) != "light":
            return STALE
        packs.unlearn(k, rest)
    elif kind == "claim":
        e = store.get(rest)
        if not (e and e["kind"] == "claim" and e["state"] == "active" and not e["payload"].get("forgotten")):
            return STALE
        claims.forget(k, e, now)
        claims.scrub_packets(k, [e["id"]])
    elif kind == "style":
        if not style.length_of(k, now):
            return STALE
        style.stop_matching(k, now)
    return None


def blank(p, label, belief):
    """(new label, payload fields) for a note whose guess was just forgotten: that line and its button no longer carry the guess's words, so the
    note is as forgotten as records.forget leaves it, for that line. The other lines and buttons stay.
    shortcut: a guess retracted by claims.expire or the nightly maintenance (not by "Not quite" or a forget) keeps its words in an earlier note."""
    items = p["offer_items"]
    n = [i["label"] for i in items if i["do"] == "unlearn"].index(label)
    new = f"Not quite: {n + 1} \u00b7 forgotten"
    lines = p["text"].split("\n")
    lines[n + 1] = f"{n + 1}. I've forgotten that guess."
    return new, {"text": "\n".join(lines), "offer_items": [{**i, "label": new} if i["label"] == label else i for i in items],
                 "evidence": [r for r in p.get("evidence") or () if r != belief]}


def tick(k, now):
    """Tick step `learned` (full ticks, at most hourly): draft this month's note when it is time (see the module doc). Returns 1 when drafted."""
    memo = k.store.meta(META) or {}
    if now - memo.get("at", 0) < 3600 or now - memo.get("last", 0) < EVERY:
        return 0
    try:
        prefs = preferences(k.home)
    except ValueError:  # Health reports invalid preferences; guess nothing
        return 0
    local = datetime.fromtimestamp(now, k.tz())
    month, day = f"{local:%Y-%m}", f"{local:%Y-%m-%d}"
    if memo.get("few") == day:  # fewer than two beliefs today: they do not change by the hour
        return 0
    if prefs["shadow"] or not prefs["proactive"] or notifier.LEARNED_TOPIC in prefs["blocked_topics"] or memo.get("month") == month or not notifier.awake(prefs, local):
        return 0
    job = k.adapter.cron.job("deliver")  # a note about the user goes only where it can be delivered: a shared route would withdraw it and spend the month
    if not job or k.adapter.cron.private_route(job) is not True:
        return 0
    data = k.store.meta(SEEN) or {}
    picks = [b for b in beliefs(k, now, prefs) if not hidden(data.get(b["key"]), now)][:MAX_ITEMS]
    memo = {**memo, "at": now}
    if len(picks) < 2:  # a note about one thing is not worth a month
        k.store.set_meta(META, {**memo, "few": day})
        return 0
    items = [{"label": label, "do": "unlearn", "fixed": True, "args": {"belief": b["key"]}, "said": b["said"]} for b, label in zip(picks, labels(picks))]
    items.append({"label": KEEP, "do": "keep", "fixed": True, "args": {}})
    text = "\n".join([HEAD, *(f"{n}. {b['line']}" for n, b in enumerate(picks, 1))])
    made = notifier.draft(k, text=text, priority="ordinary", title="What I've learned", topic=notifier.LEARNED_TOPIC, kind="tell",
                          evidence=[r for b in picks for r in b["refs"]], notice_key=keys.learned_notice_key(month), now=now,
                          extra={"private": True, "offers": True, "learned": True, "offer_items": items})
    if made["state"] == "withdrawn":  # a gate took it (a blocked topic, a wrong channel): the month and the beliefs are not spent
        k.store.set_meta(META, {**memo, "few": day})  # once a day, so the next hourly tick does not redraft the same key
        return 0
    if not made.get("existing"):
        seen(k, [b["key"] for b in picks], "shown", now)
    k.store.set_meta(META, {**memo, "last": now, "month": month})
    return 1
