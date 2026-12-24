"""Shared fixture for the Follow-ups ref tests: one real row of every kind in `followups.SOURCES`, made with the writers' own functions."""
import os
from datetime import datetime, timedelta

PREFS = {"keep_in_touch": True, "decision_review": True, "travel": True, "renewals": True, "brief": True,
         "start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "daily_max": None}
D = 86400


def seed_all(k, now):
    """Rows for commitment, open_loop, annual_date, two suggestions, touch, decision and dated in the profile of `k` (made with PREFS);
    returns {kind: [ref, ...]} read from `followups.items`, so a ref is whatever the list hands out."""
    from hermes_muse.kernel import commitments, dated, dates, followups, loops, reviews, suggestions
    muse, today = k.home / "muse", datetime.fromtimestamp(now, k.tz()).date()
    commitments.add(k, "seed:c", what="Call the bank", due_at=now + 3600, now=now)
    loops.add(k, "seed:l", kind="follow_up", what="Ask Sam", quote="ask Sam about it", now=now)
    soon = today + timedelta(days=5)
    dates.add(k, "seed:d", label="Synthetic renewal", month=soon.month, day=soon.day, kind="renewal", now=now)
    for n in (1, 2):
        suggestions.add(k, "commitment", f"seed:s{n}", fields={"what": f"Maybe call Lee {n}", "quote": f"I should call Lee {n}"}, now=now)
    page = muse / "memory/people/ana.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("# Ana\n\nCadence: every 2 weeks\n", encoding="utf-8")
    os.utime(page, (now - 60 * D, now - 60 * D))
    (muse / "DECISIONS.md").write_text(f"# Decisions\n\n- 2026-01-01 Keep the plan.\n  Review: {(today - timedelta(days=1)).isoformat()}\n", encoding="utf-8")
    reviews.tick(k, now)  # stores the day the switch was first seen
    with k.store.atomic():
        dated.observed(k, {"source_id": "mail:work", "upstream_id": "seed-m1", "title": "Gym trial", "dated": {"type": "trial_ends", "at": now + 3 * D}}, now)
    by_kind = {}
    for r in followups.items(k, now):
        by_kind.setdefault(r["kind"], []).append(r["ref"])
    return by_kind
