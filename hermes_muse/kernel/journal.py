"""Candidate journal: one clipped, redacted row per duplicate-omitted or judged patrol item, kept 30 days.

packets.observe logs duplicate-omitted observations and packets.submit logs handled patrol observed and notice
items; `cand:<packet_id>:<ref>` makes every replay return the first row. No excerpt or body is stored.
`logged` expires after 30 days; tick step `journal` scrubs expired payload text, keeping verdict, do, at and
origin so why.trace still resolves the packet item.
"""
from ..host.sessions import redact
from .common import patch
from .store import keys

VERDICTS = ("duplicate", "send", "skip", "withdraw", "supersede", "dispatch", "forwarded")
WHY_MAX = 200
LIMITS = {"notice_key": 500, "title": 200, "source_id": 100, "upstream_id": 500, "why": 200, "do": 100,
          "rule": 100, "topic": 100}
OBSERVED_TEXT = ("title", "upstream_id", "url", "event", "reply", "dated")
SCRUB = ("notice_key", "title", "source_id", "upstream_id", "why", "rule", "topic")
SEARCH = ("title", "upstream_id", "notice_key", "why")
FIELDS = ("notice_key", "title", "source_id", "upstream_id", "verdict", "why", "do", "rule", "topic", "at", "origin")


def _text(value, field):
    if value is None:
        return None
    return redact(str(value).strip())[:LIMITS[field]].strip() or None


def record(k, packet_id, ref, item, verdict, *, why=None, topic=None, now):
    """Log one candidate row for a patrol observed or notice item; a repeated call for the same ref returns the first."""
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")
    if why is not None:
        if not isinstance(why, str) or len(why) > WHY_MAX:
            raise ValueError(f"why must be a string of at most {WHY_MAX} characters")
        if verdict != "skip":
            raise ValueError("why applies only to verdict skip")
    kind = item.get("kind")
    if kind == "observed":
        notice_key = keys.notice_key(item.get("upstream_id"), [item["url"]] if item.get("url") else [],
                                     item.get("title") or "", item.get("ts") or now)[0]
        title, source_id, upstream_id = item.get("title"), item.get("source_id"), item.get("upstream_id")
        rule = item.get("rule") if isinstance(item.get("rule"), dict) else {}
        do, rule_name, topic_value = rule.get("do"), rule.get("name"), topic
    elif kind == "notice":
        e = k.store.get(ref)
        if not e or e["kind"] != "notice":
            raise ValueError(f"journal notice {ref!r} was not found")
        p = e["payload"]
        notice_key = e["natural_key"]
        title, source_id, upstream_id = item.get("title") or p.get("title"), p.get("source_id"), p.get("upstream_id")
        do, rule_name, topic_value = None, None, p.get("topic")
    else:
        raise ValueError(f"journal records observed or notice items, not {kind!r}")
    if verdict == "duplicate":
        why_value = "seen within 7 days"
    elif verdict == "skip":
        why_value = why if isinstance(why, str) and why.strip() else (item.get("why") if kind == "notice" else None)
    else:
        why_value = item.get("why") if kind == "notice" else None
    payload = {"notice_key": _text(notice_key, "notice_key"), "title": _text(title, "title"),
               "source_id": _text(source_id, "source_id"), "upstream_id": _text(upstream_id, "upstream_id"),
               "verdict": verdict, "why": _text(why_value, "why"), "do": _text(do, "do"),
               "rule": _text(rule_name, "rule"), "topic": _text(topic_value, "topic"), "at": now,
               "origin": {"packet_id": str(packet_id), "item_ref": str(ref)}}
    return k.store.create("candidate", keys.candidate_key(packet_id, ref), payload, now=now, reason="journal:log")


def sweep(k, now):
    """Scrub text on candidate rows expired since the last sweep (meta `journal_swept_at`), keeping verdict, do, at
    and origin; idempotent and does not churn versions."""
    scrubbed = 0
    with k.store.atomic():
        since = k.store.meta("journal_swept_at", 0) or 0
        for e in k.store.query("candidate", state="expired", since=since):
            if any(e["payload"].get(f) is not None for f in SCRUB):
                if patch(k.store, e["id"], reason="journal:scrub", payload={f: None for f in SCRUB}, now=now):
                    scrubbed += 1
        k.store.set_meta("journal_swept_at", now)
    scrub_observed(k, now)
    return scrubbed


OBSERVED_KEEP = 30 * 86400


def scrub_observed(k, now):
    """Blank title, upstream_id, url, event and reply of observed items in patrol packets that closed more than 30 days ago; at most
    once a day, and only packets closed since the previous cutoff (`observed_scrubbed_to`).
    shortcut: the query still loads the packets of the last 30 days to skip them; add an upper bound to Store.query if
    that grows."""
    if now - (k.store.meta("observed_scrubbed_at", 0) or 0) < 86400:
        return 0
    cutoff, scrubbed = now - OBSERVED_KEEP, 0
    with k.store.atomic():
        for e in k.store.query("packet", state=("submitted", "expired"), since=k.store.meta("observed_scrubbed_to", 0) or 0):
            observed = e["payload"].get("observed") or ()
            if e["state_since"] < cutoff and any(i.get(f) for i in observed for f in OBSERVED_TEXT):
                patch(k.store, e["id"], reason="journal:scrub",
                      payload={"observed": [{**i, **{f: None for f in OBSERVED_TEXT}} for i in observed]}, now=now)
                scrubbed += 1
        k.store.set_meta("observed_scrubbed_at", now)
        k.store.set_meta("observed_scrubbed_to", cutoff)
    return scrubbed
