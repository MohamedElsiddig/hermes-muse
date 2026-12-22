"""The read-only fence of Muse's own cron runs (K13-T25): a tool runs only if it is proven to read, or is Muse's own.

Refused everywhere else, unknown names included: shell, code, files, memory, cron, delegation, browser, messaging,
connectors. There is no preference to switch it off. The one exception: patrol, watch and check-in runs may run the COMMANDS
below, each one plain command matched word for word; the `fence_allow` preference can only narrow that list. Each run has a budget of reads (READS; the check-in's is READ_CAP) and lookups, kept in the Store so
it holds across processes; after BLOCKS refusals only Muse's tools still answer. The audit keeps day, job, tool name,
reason and count: never arguments. A matched command is audited as `terminal:<entry>`.

Web tools run only in the jobs that read the web, and image or video analysis only of a web URL: file reads are not on
the list, Muse content comes from muse_manage and skills from skill_view.

shortcut: a run that may use the web can still leak what it has read through a query or URL; bound what it reads, or
allow-list hosts, if Hermes ever offers that per job.

shortcut: names are the whole proof (plus a trusted MCP server's readOnlyHint), so a multi-action or connector tool
that could read is refused as a whole; add it here when Hermes says per action what only reads.
"""
import json
import re
from collections import Counter

from .common import D, local_day, preferences

MUSE = frozenset({"muse_manage", "muse_job"})  # they authorize cron callers themselves
READ = frozenset({"session_search"})
WEB = frozenset({"web_search", "web_extract", "vision_analyze", "video_analyze"})
WEB_JOBS = frozenset({"research", "feed", "patrol", "watch", "checkin"})
MEDIA_URL = {"vision_analyze": "image_url", "video_analyze": "video_url"}  # these also open local files
LOOKUP = frozenset({"tool_search", "tool_describe", "skills_list", "skill_view"})
# intake saves what the user said with the native memory tool; kernel.upkeep.guard still refuses a deletion
JOB_WRITES = {"intake": frozenset({"memory"})}
READS, LOOKUPS, BLOCKS = 60, 40, 20  # per run
AUDIT, RUNS, AUDIT_MAX, AUDIT_DAYS = "fence_audit", "fence_runs", 100, 7
NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
WHY = {"not_read_only": "it is not a read-only tool", "budget": "this run has used its read budget",
       "blocked_too_often": "this run was refused too often", "fence_failed": "the fence could not check the call"}
COMMAND_JOBS = frozenset({"patrol", "watch", "checkin"})  # the jobs that read sources
READ_CAP = {"checkin": 14}  # the check-in packet allows 10 reads; the rest is headroom for a retry

# One word as bash reads it: bare without any character it would act on, or quoted with nothing it expands.
WORD = r"""(?:[A-Za-z0-9_@%+=:,./-]+|'[^']*'|"[^"$`\\!]*")"""
LINE = re.compile(rf" *{WORD}(?: +{WORD})* *")
ANY, NUMBER = lambda v: True, lambda v: v.isascii() and v.isdigit()


def _object(value):
    try:
        return isinstance(json.loads(value), dict)
    except ValueError:
        return False


GAPI = ("python", "{scripts}/google_api.py")
GWS = ("python", "{scripts}/gws_bridge.py")
FORMAT = {"--account": ANY, "--output": ("json", "plain").__contains__}
FOLDER = {**FORMAT, "--folder": ANY}
JSON = {"--json": None, "--plain": None}
# entry -> (the words it starts with, fewest and most positionals, flags: value check or None for a switch, required)
COMMANDS = {
    "google.gmail.search": ((*GAPI, "gmail", "search"), (1, 1), {"--max": NUMBER}),
    "google.gmail.get": ((*GAPI, "gmail", "get"), (1, 1), {}),
    "google.gmail.labels": ((*GAPI, "gmail", "labels"), (0, 0), {}),
    "google.calendar.list": ((*GAPI, "calendar", "list"), (0, 0),
                             {"--calendar": ANY, "--start": ANY, "--end": ANY, "--max": NUMBER}),
    "google.calendar.calendars": ((*GWS, "calendar", "calendarList", "list"), (0, 0), {}),
    "google.calendar.events": ((*GWS, "calendar", "events", "list"), (0, 0), {"--params": _object}, "--params"),
    "google.contacts.list": ((*GAPI, "contacts", "list"), (0, 0), {"--max": NUMBER}),
    "google.drive.search": ((*GAPI, "drive", "search"), (1, 1), {"--max": NUMBER, "--raw-query": None}),
    "google.drive.get": ((*GAPI, "drive", "get"), (1, 1), {}),
    "google.sheets.get": ((*GAPI, "sheets", "get"), (2, 2), {}),
    "google.docs.get": ((*GAPI, "docs", "get"), (1, 1), {"--tab": ANY}),
    "himalaya.account.list": (("himalaya", "account", "list"), (0, 0), {"--output": FORMAT["--output"]}),
    "himalaya.folder.list": (("himalaya", "folder", "list"), (0, 0), FORMAT),
    "himalaya.envelope.list": (("himalaya", "envelope", "list"), (0, 20),
                               {**FOLDER, "--page": NUMBER, "--page-size": NUMBER}),
    # without --preview a read marks the mail as seen
    "himalaya.message.read": (("himalaya", "message", "read"), (1, 20), {**FOLDER, "--preview": None}, "--preview"),
    "reminders.status": (("remindctl", "status"), (0, 0), JSON),
    "reminders.list": (("remindctl", "list"), (0, 1), JSON),
    "reminders.show": (("remindctl", "show"), (0, 1), {**JSON, "--list": ANY}),
}


def _matches(words, home, spec):
    start, (fewest, most), flags, *required = spec
    scripts = f"{home}/skills/productivity/google-workspace/scripts"
    start = [w.format(scripts=scripts) for w in start]
    if words[:1] == ["python3"]:
        words = ["python", *words[1:]]
    if words[:len(start)] != start:
        return False
    rest, seen, positionals = iter(words[len(start):]), set(), 0
    for word in rest:
        if not word.startswith("-"):
            positionals += 1
        elif word not in flags or word in seen:
            return False
        else:
            seen.add(word)
            if flags[word]:
                value = next(rest, None)
                if value is None or value.startswith("-") or not flags[word](value):
                    return False
    return fewest <= positionals <= most and seen.issuperset(required)


def command(args, home):
    """The COMMANDS entry this terminal call is, or None. A plain foreground call only: any other option refuses."""
    args = args if isinstance(args, dict) else {}
    text = args.get("command")
    if any(v for key, v in args.items() if key not in ("command", "timeout")):
        return None
    if not isinstance(text, str) or not text.isprintable() or not LINE.fullmatch(text):
        return None
    words = [w[1:-1] if w[0] in "'\"" else w for w in re.findall(WORD, text)]
    return next((name for name, spec in COMMANDS.items() if _matches(words, home, spec)), None)


def approved(home):
    """The entries the user keeps: all unless `fence_allow` lists fewer. Invalid preferences raise, so nothing runs."""
    keep = preferences(home)["fence_allow"]
    return [n for n in COMMANDS if keep is None or n in keep]


def message(tool, reason, home=None):
    """`home` set (a terminal call in a job that reads sources): say which commands do run."""
    text = (f"Muse refused {tool if NAME.fullmatch(tool) else 'this tool'}: {WHY[reason]}. A Muse job run is read-only: "
            "no shell, code, file writes, memory, messages, scheduling or connectors. Do not retry or work around it; "
            "report a source you cannot read as an error and submit your results with the Muse tools.")
    if home is None or reason != "not_read_only":
        return text
    scripts = "<profile home>/skills/productivity/google-workspace/scripts"  # the model gets no local path from us
    lines = [" ".join((*COMMANDS[n][0], *COMMANDS[n][3:])).format(scripts=scripts) for n in approved(home)]
    return text if not lines else (text + " Only these commands run, one per call, no variables, pipes or redirects, "
                                   "and only their reading flags (write <profile home> "
                                   "as the absolute path of this Hermes profile):\n" + "\n".join(lines))


def spend(store, run, kind, now, reads=READS):
    """Count one call of `run` against its budget; the reason when it is refused."""
    with store.atomic():
        runs = {r: c for r, c in (store.meta(RUNS) or {}).items() if now - c["at"] < D}
        used = runs.setdefault(run, {"read": 0, "lookup": 0, "blocked": 0})
        reason = None
        if kind is None:
            reason = "not_read_only"
        elif used["blocked"] >= BLOCKS:
            reason = "blocked_too_often"
        elif used[kind] >= (reads if kind == "read" else LOOKUPS):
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
        while len(rows) > AUDIT_MAX:
            # many names evict only their own day and job: allowed rows first, then one-offs, newest first
            group = Counter((r["day"], r["job"]) for r in rows).most_common(1)[0][0]
            del rows[min((r["reason"] != "allowed", r["count"], -n) for n, r in enumerate(rows)
                         if (r["day"], r["job"]) == group)[2] * -1]
        store.set_meta(AUDIT, rows)


def refuse(k, job, tool, run, now, args=None, *, store=True):
    """The message refusing this call, or None to let it run. `store` False (an install is running): classify only."""
    tool = str(tool)
    if tool in MUSE or tool in JOB_WRITES.get(job, ()):
        return None
    web = tool in WEB and job in WEB_JOBS
    if web and tool in MEDIA_URL:
        url = args.get(MEDIA_URL[tool]) if isinstance(args, dict) else None
        web = isinstance(url, str) and url.startswith(("https://", "http://"))
    shell = k.home if tool == "terminal" and job in COMMAND_JOBS else None
    entry = command(args, shell) if shell else None
    if entry and entry not in approved(shell):
        entry = None
    label = f"terminal:{entry}" if entry else tool
    if job == "unknown":  # a run that cannot be told apart gets Muse's tools only
        kind = None
    elif tool in LOOKUP:
        kind = "lookup"
    else:
        kind = "read" if entry or web or tool in READ or k.adapter.tool_info.read_only(tool) else None
    if not store:
        return None if kind else message(tool, "not_read_only", shell)
    reason = spend(k.store, run, kind, now, READ_CAP.get(job, READS))
    if reason is None:
        if entry:
            audit(k.store, job, label, "allowed", now, k.tz())
        return None
    audit(k.store, job, label, reason, now, k.tz())
    return message(tool, reason, shell)
