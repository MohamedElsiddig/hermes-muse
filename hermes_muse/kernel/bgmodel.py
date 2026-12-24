"""Background model: the routine jobs run on the model the user picked, everything else on the main model.

Preferences `background_model` / `background_provider` (null: nothing changes). Hermes keeps a model per cron job; this
tick step pins or releases it on the ROUTINE jobs only, through `host.cron.set_model`. Muse touches a job only while its
model is unset or is what Muse set last, so a model the user put on a job by hand is never overwritten or cleared.
Meta `background_model` = {model, provider, set: {job id: [model, provider]}, hand: [job ids], cleared: [job ids the user unset], failed: [cron keys]}.
"""
from ..locks import file_lock
from . import common

META = "background_model"
# Routine jobs, cron key -> packet job: patrol, intake, check-in, re-check, edition editor, Feed. Quality jobs (nightly,
# research, ponder, weekly, watch) and the no-agent deliver and health jobs keep the main model.
ROUTINE = {"proactive-watch": "patrol", "memory-upkeep": "intake", "daily-checkin": "checkin", "deliver-recheck": "recheck",
           "edition-editor": "edition", "feed-pulse": "feed"}


def _pin(job):
    return [(job.get("model") or None), (job.get("provider") or None)]


def tick(k, now):
    """Bring the routine jobs to the preferred model; the host calls are outside the Store transaction, and the meta
    records only what the host accepted."""
    try:
        prefs = common.preferences(k.home)
    except ValueError:
        return {"applied": 0}  # invalid metadata: leave every job as it is
    want = [prefs["background_model"], prefs["background_provider"]] if prefs["background_model"] else [None, None]
    old = k.store.meta(META)
    if not old and want == [None, None]:
        return {"applied": 0}
    # reading the jobs, calling the host and recording is one step, or a tick would take another's write for a hand edit
    with file_lock(k.home / "muse" / "mutations.lock"):
        old = k.store.meta(META) or {}
        mine, hand, failed, applied = dict(old.get("set") or {}), [], [], 0
        # a new choice (another model, or off and on again) ends every opt-out; the same choice keeps them
        cleared = set(old.get("cleared") or ()) if [old.get("model"), old.get("provider")] == want else set()
        for key in ROUTINE:
            job = k.adapter.cron.job(key)
            if not job:
                continue
            cur, last = _pin(job), mine.get(job["id"])
            if cur == want:
                if want == [None, None]:
                    mine.pop(job["id"], None)
                continue
            if want != [None, None] and cur == [None, None] and (last or job["id"] in cleared):
                cleared.add(job["id"])  # Muse set it and it reads unset: the user cleared it, for good (like attach_user_off)
                mine.pop(job["id"], None)
                continue
            cleared.discard(job["id"])
            if cur != [None, None] and cur != last:
                hand.append(job["id"])
                mine.pop(job["id"], None)  # not Muse's to set or restore any more
                continue
            if k.adapter.cron.set_model(job["id"], *want):
                applied += 1
                mine.pop(job["id"], None) if want == [None, None] else mine.update({job["id"]: want})
            else:
                failed.append(key)
        off = want == [None, None]
        since = old.get("since") if [old.get("model"), old.get("provider")] == want else now
        new = None if off and not mine and not failed else {
            "model": want[0], "provider": want[1], "set": mine, "hand": [] if off else hand, "failed": failed, "cleared": sorted(cleared), "since": since,
            "jobs": sorted(ROUTINE.values())}
        if new != (old or None):
            k.store.set_meta(META, new)
    return {"applied": applied}
