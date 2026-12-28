"""Source registry.

Session sources classify as user / machine / unclassified. Only `user` is signal and authority; an
unclassified source is ignored here and reported by the host probe `signal_purity`.
External sources (`<kind>:<account>`, e.g. `mail:work`) have a minimum check interval and a SourceState
that observe() moves: the same limitation code 5 times in a row becomes `limited` (no longer a gap),
an error is `failing` and flagged for Health after 3 in a row (Health also reports one failing for 30h), a clean
check is `ok`. Errors in a row double the wait (at most 24h, 6h for `not connected:`); an error starting
`rate_limit:` stops that source for 24h. Any successful read resets this. A backoff was earned under one route story
(`route_fp`: a hash of the source's TOOLS.md route, the reads the fence allows patrol, and the plugin version, see
routes.fingerprints); when that changes the source is due at the next patrol and its failures count from zero, so a
fix does not wait out a pause earned before it. A rate_limit pause stays.
"""
import hashlib

from ..host.sessions import classify, redact  # noqa: F401 - one classification for intake, goals and the probe
from .common import H, patch
from .store.keys import SOURCE_ID

# Seconds between checks per kind; plugin setting `source_intervals` ({id or kind: minutes}) overrides.
MAIL_KINDS = frozenset({"mail", "gmail", "email", "outlook", "imap", "himalaya", "exchange", "proton", "icloud", "fastmail", "yahoo", "zoho", "zimbra", "tutanota", "posteo", "gmx"})  # source kinds that read mail; any kind ending in "mail" counts too (is_mail)
INTERVALS = {"calendar": 2 * H, **dict.fromkeys(MAIL_KINDS, 30 * 60), "reminders": H, "web": 6 * H, "rss": 6 * H}
DEFAULT_INTERVAL = H


def is_mail(source_id):
    kind = source_id.partition(":")[0]
    return kind in MAIL_KINDS or kind.endswith("mail")  # shortcut: other names need an entry in MAIL_KINDS (or a `source_intervals` override for timing)


LIMITED_AFTER, FAILING_ALERT = 5, 3
BACKOFF_CAP = RATE_LIMIT_STOP = 24 * H
RATE_LIMIT, NOT_CONNECTED = "rate_limit:", "not connected:"
NOT_CONNECTED_CAP = 6 * H  # the user may connect it any time: look again the same day


CHECK = "check:"  # a `checks` entry (kernel.checks) is a source too, but its own packet context offers it, not sources_due


def listed(key):
    """A source the patrol finds by itself: a valid id that is not one of the checks."""
    return bool(SOURCE_ID.fullmatch(key)) and not key.startswith(CHECK)


def check_id(source_id):
    source_id = str(source_id or "").strip().lower()
    if not SOURCE_ID.fullmatch(source_id):
        raise ValueError("source_id must be <kind>:<account> in [a-z0-9_.:@-], at most 64 characters, for example mail:work")
    return source_id


def interval(source_id, overrides=None):
    kind = source_id.partition(":")[0]
    for key in (source_id, kind):
        minutes = (overrides or {}).get(key)
        if type(minutes) in (int, float) and minutes > 0:
            return minutes * 60
    return INTERVALS.get(kind, 30 * 60 if is_mail(source_id) else DEFAULT_INTERVAL)


def next_check(source_id, payload, overrides=None, fp=None):
    """When a source may be checked again; 0 for one never checked. Rows from older versions lack `rate_limited`.
    `fp` is the source's current route fingerprint: a failing source whose backoff was earned under another one is due now."""
    every, last = interval(source_id, overrides), payload.get("last_checked") or 0
    fails = payload.get("fail_streak") or 0
    if not last or not fails:
        return last + every if last else 0
    if fp and payload.get("route_fp") != fp and not payload.get("rate_limited"):
        return last
    off = str(payload.get("error") or "").strip().lower().startswith(NOT_CONNECTED)
    backoff = min(every * 2 ** min(fails, 4), NOT_CONNECTED_CAP if off else BACKOFF_CAP)
    # never sooner than the configured interval, even when that is longer than the cap
    delay = max(every, RATE_LIMIT_STOP if payload.get("rate_limited") else backoff)
    spread = int(hashlib.sha256(source_id.encode()).hexdigest()[:8], 16) / 0xffffffff
    return last + delay * (1 + 0.1 * spread)


def failure(payload):
    """What a failing source's row shows the model so it does not repeat the same approach: the stored error, redacted and short."""
    error = payload.get("error")
    return ({"last_error": redact(str(error))[:200], "failing_since": payload.get("failing_since")} if error else {})


def paused(store, now, overrides=None, fps=None):
    """Failing sources still backing off: their evidence is unavailable, not empty. Soonest retry first."""
    out = []
    for e in store.query("source", state="failing"):
        retry = listed(e["natural_key"]) and next_check(e["natural_key"], e["payload"], overrides, (fps or {}).get(e["natural_key"]))
        if retry and retry > now:
            out.append({"source_id": e["natural_key"], "state": e["state"], "retry_at": retry,
                        "rate_limited": bool(e["payload"].get("rate_limited")),
                        "last_success": e["payload"].get("last_success"), **failure(e["payload"])})
    return sorted(out, key=lambda s: (s["retry_at"], s["source_id"]))


def due(store, now, overrides=None, fps=None):
    """Known (observed or configured) sources whose interval or backoff has passed, least recently checked first."""
    states = {e["natural_key"]: e for e in store.query("source") if listed(e["natural_key"])}
    configured = {str(k) for k in (overrides or {}) if listed(str(k))}
    out = []
    for source_id in set(states) | configured:
        e = states.get(source_id)
        last = (e["payload"].get("last_checked") if e else None) or 0
        every = interval(source_id, overrides)
        if next_check(source_id, e["payload"] if e else {}, overrides, (fps or {}).get(source_id)) <= now:
            out.append({"source_id": source_id, "state": e["state"] if e else "new",
                        "last_checked": last or None, "every_minutes": int(every // 60),
                        "rate_limited": bool(e and e["payload"].get("rate_limited")),
                        "last_success": e["payload"].get("last_success") if e else None, **(failure(e["payload"]) if e else {})})
    return sorted(out, key=lambda s: (s["last_checked"] or 0, s["source_id"]))


def record(store, source_id, *, limitation_code=None, error=None, route_fp=None, now):
    """Update one SourceState after a check."""
    source_id = check_id(source_id)
    with store.atomic():
        e = store.create("source", source_id, {}, now=now)
        previous = e["payload"]
        if error:
            moved = route_fp and previous.get("route_fp") != route_fp  # a new route story: this failure is the first under it
            fails = (0 if moved else previous.get("fail_streak", 0)) + 1
            # start of this failure run; an older failing row only has its last failed check
            since = previous.get("failing_since") or (previous.get("last_checked") if previous.get("fail_streak") else None)
            state, data = "failing", {"fail_streak": fails, "health": fails >= FAILING_ALERT, "error": str(error)[:300],
                                      "failing_since": since or now,
                                      "rate_limited": str(error).strip().lower().startswith(RATE_LIMIT)}
        elif limitation_code:
            code = str(limitation_code)[:64]
            streak = previous.get("limit_streak", 0) + 1 if previous.get("limitation_code") == code else 1
            state = "limited" if streak >= LIMITED_AFTER else "ok"
            data = {"limitation_code": code, "limit_streak": streak, "gap": streak < LIMITED_AFTER, "fail_streak": 0, "health": False,
                    "failing_since": None,
                    "rate_limited": False}
        else:
            state, data = "ok", {"limitation_code": None, "limit_streak": 0, "gap": False, "fail_streak": 0,
                                 "health": False, "error": None, "last_success": now, "rate_limited": False,
                                 "failing_since": None}
        return patch(store, e["id"], state, reason=f"observe:{state}",
                     payload={**data, "last_checked": now, **({"route_fp": route_fp} if route_fp else {})}, now=now)
