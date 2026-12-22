"""The read-only fence of Muse's own cron runs (K13-T25): a tool runs only if it is proven to read, or is Muse's own.

Refused everywhere else, unknown names included: shell, code, files, memory, cron, delegation, browser, messaging,
connectors. There is no preference to switch it off. Each run has a budget of reads and lookups, kept in the Store so
it holds across processes; after BLOCKS refusals only Muse's tools still answer. The audit keeps day, job, tool name,
reason and count: never arguments.

shortcut: names are the whole proof (plus a trusted MCP server's readOnlyHint), so a multi-action or connector tool
that could read is refused as a whole; add it here when Hermes says per action what only reads.
"""
import re

from .common import D, local_day

MUSE = frozenset({"muse_manage", "muse_job"})  # they authorize cron callers themselves
READ = frozenset({"read_file", "search_files", "session_search", "web_search", "web_extract", "vision_analyze",
                  "video_analyze"})
LOOKUP = frozenset({"tool_search", "tool_describe", "skills_list", "skill_view"})
# intake saves what the user said with the native memory tool; kernel.upkeep.guard still refuses a deletion
JOB_WRITES = {"intake": frozenset({"memory"})}
READS, LOOKUPS, BLOCKS = 60, 40, 20  # per run
AUDIT, RUNS, AUDIT_MAX, AUDIT_DAYS = "fence_audit", "fence_runs", 100, 7
NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
WHY = {"not_read_only": "it is not a read-only tool", "budget": "this run has used its read budget",
       "blocked_too_often": "this run was refused too often", "fence_failed": "the fence could not check the call"}


def message(tool, reason):
    return (f"Muse refused {tool if NAME.fullmatch(tool) else 'this tool'}: {WHY[reason]}. A Muse job run is read-only: "
            "no shell, code, file writes, memory, messages, scheduling or connectors. Do not retry or work around it; "
            "report a source you cannot read as an error and submit your results with the Muse tools.")


def spend(store, run, kind, now):
    """Count one call of `run` against its budget; the reason when it is refused."""
    with store.atomic():
        runs = {r: c for r, c in (store.meta(RUNS) or {}).items() if now - c["at"] < D}
        used = runs.setdefault(run, {"read": 0, "lookup": 0, "blocked": 0})
        reason = None
        if kind is None:
            reason = "not_read_only"
        elif used["blocked"] >= BLOCKS:
            reason = "blocked_too_often"
        elif used[kind] >= (READS if kind == "read" else LOOKUPS):
            reason = "budget"
        used["blocked" if reason else kind] += 1
        used["at"] = now
        store.set_meta(RUNS, runs)
    return reason


def audit(store, job, tool, reason, now, tz):
    tool, day = tool if NAME.fullmatch(tool) else "invalid", local_day(now, tz)
    with store.atomic():
        rows = [r for r in store.meta(AUDIT) or [] if now - r["at"] < AUDIT_DAYS * D]
        same = next((r for r in rows if (r["day"], r["job"], r["tool"], r["reason"]) == (day, job, tool, reason)), None)
        if same:
            rows.remove(same)
        rows.append({"day": day, "job": job, "tool": tool, "reason": reason,
                     "count": (same["count"] if same else 0) + 1, "at": now})
        store.set_meta(AUDIT, rows[-AUDIT_MAX:])


def refuse(k, job, tool, run, now, *, store=True):
    """The message refusing this call, or None to let it run. `store` False (an install is running): classify only."""
    tool = str(tool)
    if tool in MUSE or tool in JOB_WRITES.get(job, ()):
        return None
    kind = "lookup" if tool in LOOKUP else "read" if tool in READ or k.adapter.tool_info.read_only(tool) else None
    if not store:
        return None if kind else message(tool, "not_read_only")
    reason = spend(k.store, run, kind, now)
    if reason is None:
        return None
    audit(k.store, job, tool, reason, now, k.tz())
    return message(tool, reason)
