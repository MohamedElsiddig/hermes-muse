"""Native memory upkeep by the intake job: Hermes owns the memory files, Muse only measures, guards and records.

When a store is at least 90% full and intake has items, the packet names it (`memory_full`) with the characters to
free to reach 80% (`free`), until 3 intake runs that day actually wrote memory while a store was full (D49: counted
at the write, not at the packet). The model may then merge duplicate entries or shorten verbose ones in one native
batch, never delete an entry outright (the pre_tool_call guard refuses more removes than patches in one call); with
`cleanup` true it is offered one cleanup-only batch that day (no new fact; offered, not enforced by refusal). Every change is
diffed from before/after snapshots, appended to the day's Muse note and handed to the next nightly packet
(`memory_changes`) for the dream, so the user can see and recover it.
"""
from datetime import datetime

from ..content_io import Files, revision
from ..host import HOST_ERROR
from ..host.sessions import redact
from ..locks import file_lock
from .common import D, clip, local_day

FULL, ASKS, TARGET = 0.9, 3, 0.8
WROTE, CLEANED = "memory_full_asks", "memory_cleanup"  # meta: {day: [intake runs that wrote while full]}; the day of the cleanup batch
KEEP = 7 * D
REFUSED = ("Muse intake may merge duplicate entries (one patch per remove in the same batch) or shorten "
           "entries; it never deletes an entry outright. Nothing was written; leave the item unanswered if the fact does not fit.")


def usage(s):
    return f"{s['chars'] * 100 // max(1, s['limit'])}% {s['chars']}/{s['limit']}"


def wrote(k, now):
    """Intake runs that wrote memory while a store was full, today."""
    runs = k.store.meta(WROTE, {}).get(local_day(now, k.tz()))
    return runs if isinstance(runs, list) else []  # a count from before D49 starts the day afresh


def full(k, now):
    """Stores at FULL or more for an intake packet with items, each with the chars to free to reach TARGET; empty on a
    host error (a fault is recorded) or once ASKS runs wrote memory today while full."""
    stores = k.adapter.memory.stores()
    if stores.get("status") == HOST_ERROR or len(wrote(k, now)) >= ASKS:
        return []
    # shortcut: one cleanup-only batch a day is offered (context.cleanup), not enforced by refusal, because a patch that
    # updates a fact looks the same and must pass; upgrade to a guard refusal only if Hermes tells a fact update apart
    cleanup = k.store.meta(CLEANED) != local_day(now, k.tz())
    return [{"target": t, "usage": usage(s), "free": s["chars"] - int(TARGET * s["limit"]), "cleanup": cleanup}
            for t, s in stores.items() if s["chars"] >= FULL * s["limit"]]


def cleanup_only(args):
    """A native memory write that adds nothing: merge or shorten only.
    shortcut: a patch that updates a fact counts too, so it can spend the day's cleanup; upgrade if intake needs both."""
    ops = [op for op in (args.get("operations") or [args]) if isinstance(op, dict)]
    return bool(ops) and all(op.get("action") != "add" for op in ops)


def guard(args):
    """REFUSED for a native memory write with more removes than patches, else None. `operations` is read with
    Hermes' own truthiness (an empty list means the single action).
    shortcut: does not check that a patch really merged the removed text; the recorded old text keeps it recoverable."""
    ops = args.get("operations") or [args]
    actions = [str(op.get("action")) for op in ops if isinstance(op, dict)]
    return REFUSED if actions.count("remove") > actions.count("patch") else None


def diff(before, after):
    """Per store: entries the write removed or rewrote (old) and entries it wrote (new); plain additions are not upkeep."""
    out = []
    for target, b in before.items():
        a = after[target]["entries"] if target in after else []
        old = [e for e in b["entries"] if e not in a]
        if old:
            out.append({"target": target, "old": old, "new": [e for e in a if e not in b["entries"]]})
    return out


def record(k, before, after, now, run=None, cleanup=False):
    """Record one intake write's changes in Store meta and the day's note `memory/<day>.md`. A write of intake `run` while
    a store was full spends that run's share of the day's memory_full allowance; a `cleanup`-only one spends the cleanup."""
    if "status" in before or "status" in after:
        return []
    changes = diff(before, after)
    if run and after != before and any(s["chars"] >= FULL * s["limit"] for s in before.values()):
        day = local_day(now, k.tz())
        with k.store.atomic():
            runs = wrote(k, now)
            if run not in runs:
                k.store.set_meta(WROTE, {day: [*runs, run]})
            if cleanup and changes:
                k.store.set_meta(CLEANED, day)
    if not changes:
        return []
    with k.store.atomic():
        log = [c for c in k.store.meta("memory_changes", []) if c["at"] > now - KEEP]
        k.store.set_meta("memory_changes", [*log, *({"at": now, **c} for c in changes)])
    rel = f"memory/{local_day(now, k.tz())}.md"  # the note id daily:<day> (surface.content_path)
    lines = [f"\n## Native memory upkeep {datetime.fromtimestamp(now, k.tz()):%H:%M}\n"]
    for c in changes:
        lines += [f"- {c['target']}: before\n", *(f"  - {clip(redact(e), 500)}\n" for e in c["old"]),
                  "  after\n", *(f"  - {clip(redact(e), 500)}\n" for e in c["new"] or ["(nothing)"])]
    files = Files(k.home)
    with file_lock(k.home / "muse" / "mutations.lock"):
        try:
            raw = files.read(rel)
            expected = revision(raw)
        except FileNotFoundError:
            raw, expected = f"# {local_day(now, k.tz())}\n".encode(), "absent"
        files.replace(rel, raw + "".join(lines).encode(), expected)
    return changes


def unreported(k, now):
    """Changes the nightly dream has not listed yet, redacted and clipped for the model."""
    since = k.store.meta("memory_reported_until", 0)
    return [{"at": c["at"], "target": c["target"], "old": [clip(redact(e), 500) for e in c["old"]],
             "new": [clip(redact(e), 500) for e in c["new"]]}
            for c in k.store.meta("memory_changes", []) if c["at"] > max(since, now - KEEP)]


def reported(k, changes):
    """The nightly batch that wrote the dream listed these changes."""
    if changes:
        k.store.set_meta("memory_reported_until", max(c["at"] for c in changes))
