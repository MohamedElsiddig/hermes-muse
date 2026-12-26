"""Kernel acceptance parts: sources (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_source_coverage(base):
    k = Kernel(make_home(base), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    check("SRC fresh install needs no coverage warning", invariants.source_coverage(k.store, T0)["level"] == "ok")
    # Legacy rows are history, including incomplete model-authored identities.
    old = k.store.create("source", "source-0123456789abcdef", {}, now=T0 - H)
    before = k.store.get(old["id"])
    first = k.build_packet("patrol")
    check("SRC fresh packet reports zero registered", first["context"]["sources_registered"] == 0)
    k.submit(first["id"], [])
    check("SRC empty registry after submitted patrol warns", invariants.source_coverage(k.store, T0)["level"] == "medium")
    # An actual observe is the only registry writer; this synthetic check models a real empty source read.
    k.observe(first["id"], "mail:work", [])
    check("SRC first observe clears coverage warning", invariants.source_coverage(k.store, T0)["level"] == "ok")
    _, context = packets.patrol_items(k, 5, T0, frozenset())
    check("SRC registered but not due is not discovery", context["sources_registered"] == 1 and not context["sources_due"])
    # A failed attempt must not move the successful watermark.
    sources.record(k.store, "mail:work", error="timeout", now=T0 + H)
    due = sources.due(k.store, T0 + 3 * H)  # one failure: two intervals plus jitter
    check("SRC due exposes last success without source or cursor", len(due) == 1 and due[0]["last_success"] == T0
          and due[0]["last_checked"] == T0 + H and "source" not in due[0] and "cursor" not in due[0], due)
    sources.record(k.store, "calendar:work", error="timeout", now=T0)
    due = sources.due(k.store, T0 + 5 * H, {"reminders:home": 5})
    check("SRC every due entry includes last_success including failed and configured sources",
          all("last_success" in row for row in due)
          and all(row["last_success"] is None for row in due if row["source_id"] != "mail:work"))
    _, context = packets.patrol_items(k, 5, T0 + 3 * H, frozenset())
    check("SRC packet registered count ignores legacy history", context["sources_registered"] == 2
          and k.store.get(old["id"]) == before)
    return k


def part_source_backoff(base):
    host = FakeHost(lambda: T0)
    k = Kernel(make_home(base), adapter=host, clock=lambda: T0)
    jitter = lambda delay, source_id: (sources.next_check(source_id, {"last_checked": T0, "fail_streak": delay[1]}) - T0) / delay[0]
    fail = lambda source_id, n, at=T0, error="timeout": [sources.record(k.store, source_id, error=error, now=at)
                                                         for _ in range(n)][-1]
    waits = []
    for n in (1, 2, 3, 4, 9):
        row = fail("web:docs", n - (waits[-1][0] if waits else 0))
        waits.append((n, sources.next_check("web:docs", row["payload"]) - T0))
    check("K13-T10a backoff: fail streak 1 -> 2x, 2 -> 4x, capped at 24h plus at most 10% jitter, stable per source",
          all(base_ * H <= wait <= base_ * H * 1.1 for base_, (_, wait) in zip((12, 24, 24, 24, 24), waits))
          and jitter((2 * H, 1), "mail:a") != jitter((2 * H, 1), "mail:b")
          and jitter((2 * H, 1), "mail:a") == jitter((2 * H, 1), "mail:a"), waits)
    row = fail("mail:work", 2)
    wait = sources.next_check("mail:work", row["payload"]) - T0
    check("K13-T10a backoff: mail 2 failures waits 4 intervals; not due before, due after",
          2 * H <= wait <= 2 * H * 1.1 and not [s for s in sources.due(k.store, T0 + wait - 1) if s["source_id"] == "mail:work"]
          and [s for s in sources.due(k.store, T0 + wait) if s["source_id"] == "mail:work"], wait)
    slow = sources.next_check("mail:work", row["payload"], {"mail": 2 * 24 * 60}) - T0
    check("K13-T10a backoff never checks a failing source sooner than its configured interval", slow >= 2 * D, slow)
    ok = sources.record(k.store, "mail:work", now=T0 + 3 * H)
    partial = fail("rss:x", 3) and sources.record(k.store, "rss:x", limitation_code="no_body", now=T0 + 3 * H)
    check("K13-T10a success and a partial read reset the backoff to the normal interval",
          sources.next_check("mail:work", ok["payload"]) == T0 + 3 * H + 1800
          and sources.next_check("rss:x", partial["payload"]) == T0 + 3 * H + 6 * H, (ok["payload"], partial["payload"]))
    limited = sources.record(k.store, "mail:throttled", error="rate_limit: HTTP 429", now=T0)
    sources.record(k.store, "mail:healthy", now=T0)
    stop = sources.next_check("mail:throttled", limited["payload"], {"mail": 1}) - T0
    soon = [s["source_id"] for s in sources.due(k.store, T0 + 23 * H)]
    later = {s["source_id"]: s for s in sources.due(k.store, T0 + stop)}
    check("K13-T10a rate limit: flagged, stopped 24h plus jitter whatever the interval, other sources still due",
          limited["state"] == "failing" and limited["payload"]["rate_limited"] and D <= stop <= D * 1.1
          and "mail:throttled" not in soon and "mail:healthy" in soon and later["mail:throttled"]["rate_limited"], (stop, soon))
    _, context = packets.patrol_items(k, 5, T0 + H, frozenset())
    paused = {s["source_id"]: s for s in context["sources_paused"]}
    check("K13-T10a patrol context names paused sources, their state and when they return",
          paused["mail:throttled"]["rate_limited"] and paused["mail:throttled"]["state"] == "failing"
          and paused["mail:throttled"]["retry_at"] == routes.stamp(k, T0 + stop) and "mail:healthy" not in paused
          and len(context["sources_paused"]) <= packets.SOURCES_DUE, context["sources_paused"])
    third = fail("mail:throttled", 2, error="Rate_Limit: again")
    check("K13-T10a rate limit keeps the streak and the Health flag",
          third["payload"]["health"] and third["id"] in invariants.sources(k.store, T0)["evidence"])
    recovered = sources.record(k.store, "mail:throttled", now=T0 + D)
    other = fail("mail:other", 1, error="rate_limit: x") and fail("mail:other", 1)
    check("K13-T10a a success or a different error clears the rate limit",
          not recovered["payload"]["rate_limited"] and not other["payload"]["rate_limited"]
          and sources.next_check("mail:throttled", recovered["payload"]) == T0 + D + 1800)
    k.store.create("source", "mail:older", {"last_checked": T0, "fail_streak": 40}, state="failing", now=T0)
    k.store.create("source", "mail:never", {}, now=T0)
    now_due = [s["source_id"] for s in sources.due(k.store, T0 + D * 1.1)]
    check("K13-T10a rows from older versions: a long streak is still capped, a never-checked source is due at once",
          "mail:older" in now_due and "mail:never" in [s["source_id"] for s in sources.due(k.store, T0)], now_due)

    off = fail("cal:off", 9, error="Not Connected: sign in")
    wait = sources.next_check("cal:off", off["payload"]) - T0
    slow_off = sources.next_check("cal:off", off["payload"], {"cal": 12 * 60}) - T0
    check("K13-T10a not connected: waits at most 6h plus jitter, never less than the source's interval",
          6 * H <= wait <= 6.6 * H and 12 * H <= slow_off <= 13.2 * H, (wait, slow_off))

    h = Kernel(make_home(base / "health"), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    reported = lambda at: invariants.sources(h.store, at)["evidence"]
    sources.record(h.store, "mail:ok", now=T0 - 3 * D)  # long unchecked, then one failure: transient
    blip = sources.record(h.store, "mail:ok", error="timeout", now=T0)
    throttled = sources.record(h.store, "web:docs", error="rate_limit: 429", now=T0)
    early = reported(T0 + 30 * H - 1)  # past the retry of a single 429 (at most 26.4h)
    check("K13-T10a Health: a single transient failure is not reported, even long after the last success", early == [], early)
    check("K13-T10a Health: failing or rate limited for 30h is reported whatever the streak",
          {blip["id"], throttled["id"]} <= set(reported(T0 + 30 * H)))
    again = sources.record(h.store, "web:docs", error="rate_limit: 429", now=T0 + D)
    sources.record(h.store, "web:docs", now=T0 + 31 * H)
    sources.record(h.store, "mail:ok", limitation_code="no_body", now=T0 + 31 * H)
    fresh = sources.record(h.store, "web:docs", error="timeout", now=T0 + 32 * H)
    check("K13-T10a Health: repeats keep the start of the failure run; a success or partial read clears it",
          again["payload"]["failing_since"] == T0 and reported(T0 + 33 * H) == []
          and fresh["payload"]["failing_since"] == T0 + 32 * H, fresh["payload"])
    old = h.store.create("source", "mail:pre", {"fail_streak": 1, "last_checked": T0}, state="failing", now=T0)
    check("K13-T10a Health: an older failing row counts from what it has", old["id"] not in reported(T0 + 30 * H - 1)
          and old["id"] in reported(T0 + 30 * H)
          and sources.record(h.store, "mail:pre", error="x", now=T0 + H)["payload"]["failing_since"] == T0)

    for slug in ("done", "stop", "lapse"):
        write_goal(k.home, slug)
        goals.sync(k, T0)
    for slug, expires in (("done", None), ("stop", None), ("lapse", T0 + H)):
        goals.add_watch(k, slug, 1, job_id=f"job-{slug}", key=f"watch-{slug}", schedule="every 6h", check="c",
                        stop_condition="s", expires=expires, now=T0)
    watch = lambda slug: k.store.query("watch", natural_key=f"goal:{slug}:watch:1")[0]
    goals.stop_watch(k, watch("stop"), reason="user_stop", now=T0)
    write_goal(k.home, "done", status="done")
    k.tick(T0 + 2 * H)
    states = {slug: watch(slug)["state"] for slug in ("done", "stop", "lapse")}
    check("K13-T10a watches end on a closed goal, a user stop and expiry, and their jobs are paused",
          states == {"done": "stopped", "stop": "stopped", "lapse": "expired"}
          and {"job-done", "job-stop", "job-lapse"} <= set(host.paused), (states, host.paused))
    docs = ROOT / "docs"
    grants = (docs / "GRANTS.md").read_text() if (docs / "GRANTS.md").exists() else ""
    check("K13-T12 grants are a linked design that says Muse executes none today",
          "Muse executes no grants" in grants and "(GRANTS.md)" in (docs / "DESIGN.md").read_text())
    return k
