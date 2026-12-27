"""What Muse's own cron agent runs cost: daily counts per job, the daily token budget and the opt-in provider
usage probe. meta.usage[local day][job] holds numbers only; nothing of a request or a reply is kept.

shortcut: only the turn's own API requests are counted (post_api_request); delegated children and auxiliary calls
(compression, titles) are not, so the budget is a floor on real spend.
"""
from ..host.sessions import redact
from .common import D, H, clip, local_day, preferences
from .pacing import tomorrow
from .packets import CIRCUIT

META, PROBE = "usage", "usage_probe"
CAP, COUNTED = "token_cap", "usage_counted_at"  # since when a cap is set, and when tokens were last recorded
BLOCKED = "agent jobs"  # the breaker entry Health reports
# what the user says must keep being read; delivery runs no model; a weekly report skipped once is lost for a week
EXEMPT = ("intake", "deliver", "weekly")
KEEP_DAYS = 90
PROBE_EVERY = 6 * H


def record(store, counts, now, tz, wait):
    """Add {(day, job): {field: n}} and drop days past KEEP_DAYS; raises when the Store is busy for `wait` s."""
    oldest = local_day(now - KEEP_DAYS * D, tz)
    with store.atomic(wait=wait, durable=False):
        days = {d: jobs for d, jobs in (store.meta(META) or {}).items() if d >= oldest}
        for (day, job), add in counts.items():
            was = days.setdefault(day, {}).get(job, {})
            days[day][job] = {name: was.get(name, 0) + add.get(name, 0) for name in {*was, *add}}
        store.set_meta(META, days)
        if any(add.get("total") for add in counts.values()):
            store.set_meta(COUNTED, now)


def over(k, now):
    """True once today's recorded total reached token_daily_max (null or 0: off)."""
    try:
        cap = preferences(k.home)["token_daily_max"]
    except ValueError:  # Health reports invalid preferences; a budget is never guessed
        return False
    if bool(cap) != bool(k.store.meta(CAP)):  # Health sees the Store only: note since when the cap is set
        k.store.set_meta(CAP, {"since": now} if cap else None)
    if not cap:
        return False
    jobs = (k.store.meta(META) or {}).get(local_day(now, k.tz()), {})
    return sum(j.get("total", 0) for j in jobs.values()) >= cap


def tick(k, now):
    """Tick step: show a reached budget in Health (circuit_breaker), and clear it at midnight or a raised limit."""
    held = over(k, now)
    if not held and BLOCKED not in (k.store.meta(CIRCUIT) or {}):
        return 0
    with k.store.atomic():
        circuit = k.store.meta(CIRCUIT) or {}
        was = circuit.pop(BLOCKED, None)
        if held:
            end = tomorrow(now, k.tz())
            circuit[BLOCKED] = {"until": end.timestamp(), "local": end.isoformat(), "why": "token_budget"}
        if circuit.get(BLOCKED) == was:
            return 0
        k.store.set_meta(CIRCUIT, circuit)
    return 1


def probe(k, provider, base_url, now):
    """One provider usage read per PROBE_EVERY, if opted in. The slot is taken first, so processes do not both
    ask. A failed read keeps the last good windows and says why; before any, `available` is None (unknown, never "used
    up"). A provider Hermes has no usage source for is `available: False`, not a failure."""
    with k.store.atomic():
        was = k.store.meta(PROBE) or {"available": None, "windows": []}
        if now - was.get("at", 0) < PROBE_EVERY:
            return
        k.store.set_meta(PROBE, {**was, "at": now})
    found = k.adapter.account.windows(provider, base_url) or {}
    if found.get("windows"):
        k.store.set_meta(PROBE, {"at": now, "available": True, "windows": [
            {**w, "label": clip(redact(str(w["label"])), 60)} for w in found["windows"][:10]]})
    elif found.get("unsupported"):  # Hermes has no usage source for this provider: plainly not available, no failure
        k.store.set_meta(PROBE, {"at": now, "available": False, "provider": clip(redact(str(provider)), 60), "windows": []})
    else:
        k.store.set_meta(PROBE, {**was, "at": now, "failed": True, "reason": clip(redact(str(found.get("error") or "unknown")), 60)})
