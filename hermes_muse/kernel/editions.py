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
"""
import hashlib
from datetime import datetime, time, timedelta

from ..calendar import local_boundary
from . import candidates, notifier
from .common import H, one, patch, preferences
from .store import keys

WINDOWS = {"morning": (time(7), time(10)), "afternoon": (time(12, 30), time(16)), "evening": (time(18), time(21, 30))}
GRACE = H
JITTER = 45 * 60
SPARE = 30 * 60  # a held notice outlives the opening by this much, so a deliver run can still take it


def waits(p):
    return (candidates.learns(p) and p.get("priority") != "urgent" and p.get("type") != "awaited"
            and not p.get("edition"))  # a delivery retry already had its window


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
            if deadline <= now or (one(k.store, "edition", key) or {}).get("state", "pending") != "pending":
                continue
            # "window" has no daily allowance, so gate answers waking hours only
            opens = notifier.gate("window", prefs, max(start + jitter(k.home, day, name), now), tz)
            if opens < deadline:
                return {"key": key, "opens": opens, "deadline": deadline}
    return None


def hold(slot, e, now):
    """Until when notice `e` waits for `slot`; None when it is open, or `e` would expire first."""
    if not slot or slot["opens"] <= now or not waits(e["payload"]):
        return None
    deadline = candidates.extended(e, slot["opens"]) or e["deadline"]
    return slot["opens"] if deadline > slot["opens"] + SPARE else None


def use(k, slot, now):
    """Mark `slot` delivered; call it inside the transaction that claims its notices."""
    e = k.store.create("edition", slot["key"], {}, deadline=slot["deadline"], now=now)
    patch(k.store, e["id"], "delivered", expect=("pending",), reason="claim", now=now)


def tick(k, now):
    """Tick step: a row per window that is open or in grace; past its end with nothing to wait for it, silent.
    Store.tick turns a row still pending at end + GRACE into skipped_missed."""
    try:
        if not preferences(k.home)["editions"]:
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
            elif row["state"] == "pending" and now >= end and not any(
                    waits(e["payload"]) and (e["payload"].get("next_eligible") or 0) < end + GRACE
                    for e in k.store.query("notice", state=notifier.UNSENT)):
                patch(k.store, row["id"], "silent", reason="no_candidates", now=now)
                done += 1
    return done
