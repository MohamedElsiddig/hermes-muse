"""What Muse did for the user this week (1.0.41): 7-day counts for the weekly digest, read from Store rows only (never text), zeros left out."""
from . import buttons, notifier
from .common import D

WEEK, LATE = 7 * D, 600  # a timed reminder sent more than 10 minutes after its time is late (the deliver job runs every 10)


def _due(e):
    """The time a reminder notice was for: its key is `commitment:<id>:<int(due_at)>`."""
    try:
        return float(e["natural_key"].rsplit(":", 1)[1])
    except (ValueError, IndexError):
        return None


def week(k, now):
    since, store = now - WEEK, k.store
    sent = store.query("notice", state="sent", since=since)
    count = lambda *topics: sum(e["payload"].get("topic") in topics for e in sent)  # noqa: E731
    timed = [(e["payload"].get("sent_at") or e["state_since"]) - due for e in sent if e["payload"].get("topic") == notifier.COMMITMENT_TOPIC
             and e["payload"].get("on_time") and (due := _due(e)) is not None]
    approved = [d["payload"] for d in store.query("decision", since=since, contains="draft_approved") if d["payload"].get("reason") == "draft_approved"]
    rated = {}
    for e in store.query("notice", touched=since):
        f = e["payload"].get("feedback")
        if isinstance(f, dict) and (f.get("at") or 0) >= since and f.get("value") in notifier.FEEDBACK_VALUES:
            rated[f["value"]] = rated.get(f["value"], 0) + 1
    offers = store.query("suggestion", state=("accepted", "dismissed"), since=since)
    out = {"reminders_delivered": count(notifier.COMMITMENT_TOPIC), "reminders_on_time": sum(t <= LATE for t in timed), "reminders_late": sum(t > LATE for t in timed),
           "drafts_sent_by_tap": sum((a.get("audit") or {}).get("via") == "tap" for a in approved),
           "dates_and_renewals_caught": count(notifier.DATES_TOPIC, notifier.SUBSCRIPTIONS_TOPIC), "briefs_sent": count(notifier.BRIEF_TOPIC),
           "offers_accepted": sum(e["state"] == "accepted" for e in offers), "offers_declined": sum(e["state"] == "dismissed" for e in offers),
           **{f"rated_{v}": n for v, n in rated.items()}, **{f"buttons_{name}": n for name, n in buttons.week(store, now).items()}}
    return {name: n for name, n in out.items() if n}
