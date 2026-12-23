"""Funnel: what happened between a job run and the user, counted from the Store. Counts and enums only, never notice
text. `rollup` keeps the counts per local day in meta.funnel, so they outlive the 90-day decision log.

Tokens and requests per job (meta.usage, kernel.usage) appear only where the host's hooks recorded any.

shortcut: native-UI outcomes are not counted (nothing records them yet, K13-T21).
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import mean, median

from . import candidates, notifier, usage
from .common import D
from .retention import KEEP

META = "funnel"
KEEP_DAYS = 365
REDO_DAYS = 4  # rewritten on every tick: an ignore is only known IGNORE_AFTER after the delivery


def load(store, since=None):
    """The rows the counts come from; `since` bounds each by its last write, which no timestamp the counts use can
    be newer than (a rating changes a notice without moving its state)."""
    if store is None:
        return {kind: [] for kind in ("run", "packet", "candidate", "decision", "notice")}
    return {**{kind: store.query(kind, since=since) for kind in ("run", "packet", "candidate", "decision")},
            "notice": store.query("notice", touched=since)}


def count(rows, start, end, now):
    def inside(at):
        return at is not None and start <= at < end

    def tally(values):
        return dict(sorted(Counter(values).items()))

    decisions = [e["payload"] for e in rows["decision"] if inside(e["payload"].get("at"))]
    made, sent, ratings, answers, rechecks, waits, unknown, withdrawn = [], [], [], [], [], [], 0, 0
    for e in rows["notice"]:
        p, state = e["payload"], e["state"]
        if inside(p.get("generated_at") or p.get("verified_at")):
            made.append(e)
        check, rated, answered = p.get("recheck") or {}, p.get("feedback") or {}, p.get("answer") or {}
        if inside(check.get("at")) and check.get("verdict"):
            rechecks.append(check)
        if inside(rated.get("at")):
            ratings.append(rated.get("value"))
        if inside(answered.get("at")):
            answers.append(e)
        withdrawn += state == "withdrawn" and inside(e["state_since"])
        if state in ("unknown", "closed_unknown") and inside(p.get("dispatched_at")):
            unknown += 1
        if state == "sent" and inside(candidates.sent_at(e)):
            sent.append(e)
            acted = [x["at"] for x in (rated, answered) if x.get("at")]
            if acted:
                waits.append(max(0, min(acted) - candidates.sent_at(e)))
    model = [e for e in sent if candidates.learns(e["payload"])]
    # ignored() looks back a bounded window from its `now`, so ask as of the moment this one could first count
    ignored = sum(candidates.ignored(e, min(now, candidates.sent_at(e) + candidates.IGNORE_AFTER)) for e in model)
    gated = {d["subject"] for d in decisions if d.get("stage") == "gate" and d.get("verdict") == "withdrawn"}
    checked = [r for r in rechecks if not str(r.get("reason")).startswith("timeout")]
    return {
        "runs": tally(f"{e['payload'].get('job')}/{e['state']}" for e in rows["run"]
                      if e["state"] != "running" and inside(e["state_since"])),
        "packets": tally(e["payload"].get("job") for e in rows["packet"] if inside(e["payload"].get("issued_at"))),
        "candidates": tally(e["payload"].get("verdict") for e in rows["candidate"] if inside(e["payload"].get("at"))),
        "drafted": tally(notifier.category(e["payload"]) for e in made),
        "passed": sum(bool(e["payload"].get("model_text")) and e["id"] not in gated for e in made),
        "prepared": sum(bool(e["payload"].get("artifact")) for e in made),
        "decisions": tally(f"{d.get('stage')}/{d.get('reason')}" for d in decisions),
        # an upper bound: withheld before cooldowns, budgets and bundles could hold or merge them
        "would_send_at_most": len({d["subject"] for d in decisions if d.get("reason") == "shadow"}),
        "rechecked": tally(r["verdict"] for r in checked),
        # from the log (one per notice and day): a later verdict overwrites the payload
        "recheck_timeouts": sum(d.get("reason") == "recheck_timeout" for d in decisions),
        "recheck_fallbacks": sum(d.get("reason") == "recheck_fallback" for d in decisions),
        "delivered": tally(notifier.category(e["payload"]) for e in sent),
        "delivered_urgent": sum(e["payload"].get("priority") == "urgent" for e in sent),
        "delivered_unprompted": len(model),
        "delivery_unknown": unknown,
        "withdrawn": withdrawn,
        "feedback": tally(ratings),
        "answered": len(answers),
        "acted": len(waits),
        "ignored": ignored,
        "seconds_to_act": round(median(waits)) if waits else None,
    }


def scores(rows, start):
    """{category: {component: {mean, median, n}}} of the model-written notices made since `start`."""
    found = {}
    for e in rows["notice"]:
        p = e["payload"]
        if p.get("components") and (p.get("generated_at") or 0) >= start:
            group = found.setdefault(notifier.category(p), {})
            for name, value in {**p["components"], "score": p["score"]}.items():
                group.setdefault(name, []).append(value)
    return {category: {name: {"mean": round(mean(v), 3), "median": round(median(v), 3), "n": len(v)}
                       for name, v in group.items()} for category, group in sorted(found.items())}


def ratio(part, whole):
    return round(part / whole, 3) if whole else None


def report(store, now, days=7, tz=timezone.utc):
    """The funnel of the last `days` days, plus the stored per-day counts in that range. Reads only."""
    start = now - days * D
    rows = load(store, start)
    totals = count(rows, start, now + 1, now)
    delivered, checked = sum(totals["delivered"].values()), sum(totals["rechecked"].values())
    first = datetime.fromtimestamp(start, tz).date().isoformat()
    used = {}
    for day, jobs in ((store.meta(usage.META) if store else None) or {}).items():
        for job, n in jobs.items() if day >= first else ():
            used.setdefault(job, Counter()).update(n)
    probed = store.meta(usage.PROBE) if store else None
    daily = {day: v for day, v in sorted(((store.meta(META) if store else None) or {}).items()) if day >= first}
    beyond = days * D > KEEP  # retention deleted the older runs, packets and candidates: their counts come from the daily rollup
    if beyond:
        for name in ("runs", "packets", "candidates"):
            totals[name] = dict(sorted(sum((Counter(v.get(name) or {}) for v in daily.values()), Counter()).items()))
    return {"days": days, **totals, **({"from_daily": ["runs", "packets", "candidates"]} if beyond else {}),
            **({"usage": {job: dict(n) for job, n in sorted(used.items())}} if used else {}),
            **({"account": probed} if probed else {}),
            "rates": {"urgent": ratio(totals["delivered_urgent"], delivered),
                      "ignored": ratio(totals["ignored"], totals["delivered_unprompted"]),
                      "recheck_suppressed": ratio(totals["rechecked"].get("suppress", 0), checked),
                      "recheck_timeout": ratio(totals["recheck_timeouts"], checked + totals["recheck_timeouts"]),
                      "recheck_fallback": ratio(totals["recheck_fallbacks"], checked + totals["recheck_timeouts"]),
                      "packets_per_delivery": ratio(sum(totals["packets"].values()), delivered)},
            "scores": scores(rows, start),
            "daily": daily}


def rollup(k, now):
    """Tick step: recount the last REDO_DAYS local days into meta.funnel (overwriting, so it is idempotent) and drop
    days older than a year. shortcut: a day nothing ticked in again keeps its last counts; muse-deliver ticks every
    10 minutes."""
    midnight = datetime.fromtimestamp(now, k.tz()).replace(hour=0, minute=0, second=0, microsecond=0)
    starts = [midnight - timedelta(days=i) for i in range(REDO_DAYS)]
    rows = load(k.store, starts[-1].timestamp())
    fresh = {d.date().isoformat(): count(rows, d.timestamp(), (d + timedelta(days=1)).timestamp(), now) for d in starts}
    for day, jobs in (k.store.meta(usage.META) or {}).items():
        if day in fresh:
            fresh[day]["usage"] = jobs
    oldest = (midnight - timedelta(days=KEEP_DAYS)).date().isoformat()
    with k.store.atomic():
        stored = k.store.meta(META) or {}
        merged = {day: v for day, v in {**stored, **{d: v for d, v in fresh.items() if any(v.values())}}.items()
                  if day >= oldest}
        if merged == stored:
            return 0
        k.store.set_meta(META, merged)
    return 1
