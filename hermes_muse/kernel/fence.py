"""The read-only fence of Muse's own cron runs (K13-T25): a tool runs only if it is proven to read, or is Muse's own.

Refused everywhere else, unknown names included: shell, code, files, memory, cron, delegation, browser, messaging,
connectors. The preference `fence` (default true) switches it off; only the Dashboard can (`fence_rules.widens`), invalid
preferences keep it on and Health warns while it is off. The one exception: a run may run a plain command matched word
for word: the built-in COMMANDS below (patrol, watch and check-in by default; `fence_allow` switches entries off, `fence_jobs`
changes their jobs) and the entries the user adds in `fence_commands` (`hermes_muse/fence_rules.py` validates them). Invalid
or unreadable preferences fail closed: no command at all, web jobs at their defaults. Each run has a budget of reads (READS; the check-in's is READ_CAP) and lookups, kept in
the Store so it holds across processes; after BLOCKS refusals only Muse's tools still answer. The audit keeps day, job,
tool name, reason and count: never arguments. A matched command is audited as `terminal:<entry name>`.

Patrol, watch and check-in runs may also read through the Hermes HQ app's device tools (HQ), but only while the preference
`fence_hq` is on (default off; the Dashboard turns it on, chat only off) and only when Hermes says the tool is registered in
toolset `hq_device` (an unreadable registry refuses); each locked tool needs its exact `action` value (`tool_args`), and
device_draft is never allowed. A user's own `fence_tools` entry of an HQ name stays a user entry.

Patrol, watch and check-in runs may also read the paired phone with Hermes Mobile's read-only tools (PHONE); its
write tools are refused. A phone read runs only with `notify_when_ready: false`: by default a pending device request
schedules a follow-up agent run in the profile (when `cron.allow_agent_scheduling` is on), which this fence would not
cover; the run collects a pending result with mobile_request_result instead. They are built-in tools: `fence_allow`
and `fence_jobs` treat them like built-in commands. The user adds tools by exact name in `fence_tools` (with their jobs;
a `mobile_` one needs the same flag, and any entry may require argument values in `args`: a call without every one,
exactly, is refused as `tool_args`); they count as reads. Invalid preferences turn both off.

Web tools run only in the jobs of `fence_web_jobs` (default research, feed, patrol, watch, checkin), and image or video analysis
only of a public web URL (`public_url`): file reads are not on the list, Muse content comes from muse_manage and skills from skill_view.

shortcut: a run that may use the web can still leak what it has read through a query or URL; bound what it reads, or
allow-list hosts, if Hermes ever offers that per job.

shortcut: names are the whole proof (plus a trusted MCP server's readOnlyHint), so a multi-action or connector tool
that could read is refused as a whole; add it here when Hermes says per action what only reads.
"""
import ipaddress
import json
import re
import socket
from collections import Counter
from urllib.parse import urlsplit

from .. import fence_rules
from ..fence_rules import COMMAND_JOBS
from .common import DEFAULT_PREFERENCES, D, local_day, preferences

MUSE = frozenset({"muse_manage", "muse_job"})  # they authorize cron callers themselves
READ = frozenset({"session_search"})
# Hermes tools reference, "mobile_device toolset": the Hermes Mobile tools that only read; they run in COMMAND_JOBS
PHONE = frozenset({"mobile_devices", "mobile_request_result", "mobile_calendar_events", "mobile_reminders_list",
                   "mobile_health_summary", "mobile_location", "mobile_contacts_search", "mobile_alarms_list"})
# The Hermes HQ app's device reads (toolset hq_device), off until `fence_hq` is on: tool -> the argument values that make the
# call a read. device_draft and every other device tool are not here and stay refused.
HQ_TOOLSET = "hq_device"
HQ = {"device_location": {}, "device_contacts_search": {}, "device_motion": {}, "device_request_result": {},
      "device_calendar": {"action": "list"}, "device_reminders": {"action": "list"}, "device_alarms": {"action": "list"},
      "device_health": {"action": "summary"}, "device_photos": {"action": "search"}, "device_music": {"action": "now"}}
WEB = frozenset({"web_search", "web_extract", "vision_analyze", "video_analyze"})
# phone tools that send no device request, so they take no notify_when_ready (Hermes tools reference)
NO_REQUEST = frozenset({"mobile_devices", "mobile_request_result"})
MEDIA_URL = {"vision_analyze": "image_url", "video_analyze": "video_url"}  # these also open local files
LOOKUP = frozenset({"tool_search", "tool_describe", "skills_list", "skill_view"})
# intake saves what the user said with the native memory tool; kernel.upkeep.guard still refuses a deletion
JOB_WRITES = {"intake": frozenset({"memory"})}
READS, LOOKUPS, BLOCKS = 60, 40, 20  # per run
AUDIT, RUNS, AUDIT_MAX, AUDIT_DAYS = "fence_audit", "fence_runs", 100, 7
NAME = re.compile(r"[A-Za-z0-9_.:-]{1,80}")  # `terminal:` and a 64-character entry name
WHY = {"not_read_only": "it is not a read-only tool", "budget": "this run has used its read budget",
       "blocked_too_often": "this run was refused too often", "fence_failed": "the fence could not check the call",
       "phone_follow_up": "a phone read must pass notify_when_ready=false",
       "tool_args": "this tool needs fixed argument values"}
FILES = frozenset({"read_file", "search_files"})  # refused too, but Muse's own content has a way in: muse_manage read
FILES_HOW = (" Muse files are not read with files: TOOLS.md with `muse_manage read kind=tools_note id=current`, other Muse "
             "content (notes, goal files, rules, AGENTS.md) with `muse_manage read`. How to read a source is in this packet's "
             "context (`sources_due[].route`, `sources[].route`, `tools_note`).")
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
BUILTINS = (*COMMANDS, *sorted(PHONE))  # the built-in names a user entry may not reuse
NAMES = (*BUILTINS, *HQ)  # the names `fence_allow` and `fence_jobs` take; a user tool entry may still carry an HQ name


def _matches(words, home, spec):
    start, (fewest, most), flags, *required = spec
    scripts = f"{home}/skills/productivity/google-workspace/scripts"
    start = [w.format(scripts=scripts) for w in start]
    start = ["python" if w == "python3" and n == 0 else w for n, w in enumerate(start)]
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


def user_spec(e):
    """A `fence_commands` entry as a COMMANDS spec."""
    kinds = {"none": None, "number": NUMBER, "text": ANY}
    return (tuple(e["program"]), (e.get("min_args", 0), e.get("max_args", 0)),
            {f: kinds[k] for f, k in e.get("flags", {}).items()}, *e.get("required_flags", []))


def settings(home):
    """The preferences the fence reads. Invalid or unreadable ones fail closed: the fence on, no shell command or phone
    or added tool at all (built-ins and user entries off), web jobs at their defaults (Health reports it)."""
    try:
        return preferences(home)
    except (ValueError, OSError):
        return {**DEFAULT_PREFERENCES, "fence": True, "fence_allow": [], "fence_commands": [], "fence_tools": []}


def rules(home, job):
    """[(entry name, spec)] a `job` run may run: the enabled built-ins and user entries that list it."""
    return rules_of(settings(home), job)


def rules_of(prefs, job):
    keep, jobs = prefs["fence_allow"], prefs["fence_jobs"]
    return [*((n, s) for n, s in COMMANDS.items() if (keep is None or n in keep) and job in jobs.get(n, COMMAND_JOBS)),
            *((e["name"], user_spec(e)) for e in prefs["fence_commands"]
              if e.get("enabled", True) and job in e.get("jobs", COMMAND_JOBS) and e["name"] not in COMMANDS)]


def tools(prefs, job):
    """The tool names a `job` run may call besides the commands: the enabled built-in tools and the user's that list it."""
    keep, jobs = prefs["fence_allow"], prefs["fence_jobs"]
    return {*(n for n in PHONE if (keep is None or n in keep) and job in jobs.get(n, COMMAND_JOBS)),
            *(e["name"] for e in prefs["fence_tools"] if job in e.get("jobs", COMMAND_JOBS))}


def hq(prefs, job):
    """The HQ device tool names a `job` run may call: none unless `fence_hq` is on; then `fence_allow` and `fence_jobs` as for any built-in."""
    keep, jobs = prefs["fence_allow"], prefs["fence_jobs"]
    return {n for n in HQ if prefs.get("fence_hq") and (keep is None or n in keep) and job in jobs.get(n, COMMAND_JOBS)}


def reads(prefs, job="patrol"):
    """Every command, phone, HQ and added tool name a `job` run may use under these effective preferences (a `checks` entry names one)."""
    return {n for n, _ in rules_of(prefs, job)} | tools(prefs, job) | hq(prefs, job)


def command(args, home, job="patrol"):
    """The entry name this terminal call of `job` is, or None. A plain foreground call only: any other option refuses."""
    args = args if isinstance(args, dict) else {}
    text = args.get("command")
    if any(v for key, v in args.items() if key not in ("command", "timeout")):
        return None
    if not isinstance(text, str) or not text.isprintable() or not LINE.fullmatch(text):
        return None
    words = [w[1:-1] if w[0] in "'\"" else w for w in re.findall(WORD, text)]
    return next((name for name, spec in rules(home, job) if _matches(words, home, spec)), None)


def catalog():
    """What the Dashboard needs to edit the fence: the built-in commands and the rules a user entry must meet, so the
    page checks an entry with the server's own patterns."""
    rules_ = {"name": fence_rules.NAME.pattern, "word": fence_rules.WORD.pattern, "flag": fence_rules.FLAG.pattern,
              "interpreter": fence_rules.INTERPRETER.pattern, "shells": sorted(fence_rules.SHELLS),
              "denied": sorted(fence_rules.DENIED), "bad_flags": sorted(fence_rules.BAD_FLAGS),
              "writes": sorted(fence_rules.WRITES), "kinds": list(fence_rules.KINDS), "max_words": fence_rules.MAX_WORDS,
              "max_args": fence_rules.MAX_ARGS, "max_entries": fence_rules.MAX_ENTRIES, "tool": fence_rules.TOOL.pattern,
              "tool_writes": sorted(fence_rules.TOOL_WRITES), "families": sorted(fence_rules.FAMILIES),
              "domain": sorted(fence_rules.DOMAIN), "read_words": sorted(fence_rules.READ_WORDS),
              "domain_writes": sorted(fence_rules.DOMAIN_WRITES), "max_tool_args": fence_rules.MAX_TOOL_ARGS}
    return {"builtins": [*({"name": n, "kind": "command", "command": " ".join((*s[0], *s[3:])).format(scripts="<scripts>")}
                           for n, s in COMMANDS.items()),
                         *({"name": n, "kind": "tool", "command": n} for n in sorted(PHONE)),
                         *({"name": n, "kind": "tool", "command": n, "off_by_default": True, "switch": "fence_hq"} for n in HQ)],
            "jobs": list(fence_rules.JOBS), "command_jobs": list(fence_rules.COMMAND_JOBS),
            "web_jobs": list(fence_rules.WEB_JOBS), "rules": rules_}


def refused(rows, prefs, now):
    """Tool names the last AUDIT_DAYS days refused as not read-only that the user could still add (names only, most
    refused first): not a built-in or added tool, with no write word or hard family. Read-only: the page pre-fills a form."""
    seen = {*NAMES, *(e["name"] for e in prefs.get("fence_tools", []))}  # the HQ family has its own switch
    count = Counter()
    for r in rows or []:
        if r.get("reason") == "not_read_only" and now - r.get("at", 0) < AUDIT_DAYS * D:
            count[r["tool"]] += r.get("count", 1)
    return [{"name": n, "count": c} for n, c in count.most_common()
            if n != "invalid" and n not in seen and fence_rules.tool({"name": n}) is None]


def message(tool, reason, home=None, job=None, need=None):
    """`home` set (a terminal call): say which commands this `job` may run. `need`: argument values a refused call lacked."""
    if reason == "tool_args" and need:
        return (f"Muse refused {tool if NAME.fullmatch(tool) else 'this tool'}: {WHY[reason]}. Call it again with "
                + ", ".join(f"{k}={json.dumps(v)}" for k, v in need.items()) + ".")
    if reason == "phone_follow_up":
        return (f"Muse refused {tool if NAME.fullmatch(tool) else 'this tool'}: {WHY[reason]}. Call it again with "
                "notify_when_ready set to false; if the phone has not answered yet, collect the result later in this run "
                "with mobile_request_result.")
    if tool == "tool_call" and reason == "not_read_only":  # the wrapper never reaches the inner tool: say how to recover
        return ("Muse refused tool_call: Hermes could not read this tool_call (`calls` is not valid JSON), so the inner tool was never "
                "reached and nothing was submitted. Resend once with valid JSON, "
                '{"calls":[{"name":"muse_job","arguments":{"action":"submit",...}}]}, or call muse_job directly.')
    text = (f"Muse refused {tool if NAME.fullmatch(tool) else 'this tool'}: {WHY[reason]}. A Muse job run is read-only: "
            "no shell, code, file writes, memory, messages, scheduling or connectors. Do not retry or work around it; "
            "report a source you cannot read as an error and submit your results with the Muse tools.")
    if reason == "not_read_only" and tool in FILES:
        text += FILES_HOW
    if home is None or reason != "not_read_only":
        return text
    lines = shapes(home, job).values()
    text += (" execute_code, scripts, pipes, loops and any command not listed here never run in a Muse job; after this "
             "refusal stop trying other ways.")
    return text + (" Only these commands run, through the terminal tool, one per call, no variables, pipes or redirects, "
                   "and only their reading flags (write <profile home> as the absolute path of this Hermes profile; "
                   "<arg> is a value such as an id or a query):\n" + "\n".join(lines) + "\nIf none of them reads the source, "
                   "observe it with `error: not connected: <reason>`." if lines else
                   " No shell command is allowed in this job: observe a source you cannot read with the allowed tools as "
                   "`error: not connected: <reason>`.")


def shape(spec, scripts="<profile home>/skills/productivity/google-workspace/scripts"):
    """One command spec as the line a model can copy: the words, the required flag, then `[--optional <value>]` flags and
    `<arg>` positionals. Syntax only: never an argument value."""
    start, (fewest, most), flags, *required = spec
    words = [w.format(scripts=scripts) for w in start]  # the model gets no local path from us
    words[0] = words[0].rpartition("/")[2]  # a user entry's program is an absolute path: show its name only
    words += [f"{f} <value>" if flags.get(f) else f for f in required]
    words += [f"[{f} <value>]" if check else f"[{f}]" for f, check in flags.items() if f not in required]
    return " ".join([*words, *["<arg>"] * fewest, *(["[<arg>]" if most == fewest + 1 else "[<arg>...]"] if most > fewest else [])])


def shapes(home, job):
    """{entry name: command line shape} of the commands a `job` run may run."""
    return {name: shape(spec) for name, spec in rules(home, job)}


def spend(store, run, kind, now, reads=READS):
    """Count one call of `run` against its budget; the reason when it is refused."""
    with store.atomic(durable=False):  # a budget count lost in a power cut only gives the run its calls back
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
    with store.atomic(durable=False):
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


LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".localdomain")


def public_url(url):
    """True for an http(s) URL whose host is not this machine or a private network: no localhost or local-suffix names,
    no single-label names, no IP literal that is not global (loopback, private, link-local, CGNAT, multicast; IPv4-mapped
    IPv6 and the legacy `2130706433` / `0x7f.1` spellings included).
    shortcut: a public-looking name that resolves to a private address is not caught (no DNS in a hook), nor a redirect;
    upgrade by resolving the name and checking every address when a lookup in the hook is acceptable."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # noqa: B018  (raises on a bad port)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        try:
            addr = ipaddress.ip_address(host)
        except ValueError:
            addr = ipaddress.ip_address(socket.inet_ntoa(socket.inet_aton(host)))  # legacy IPv4 spellings
        addr = getattr(addr, "ipv4_mapped", None) or addr
        return addr.is_global
    except (ValueError, OSError):
        return "." in host and not host.endswith(LOCAL_SUFFIXES)


def refuse(k, job, tool, run, now, args=None, *, store=True):
    """The message refusing this call, or None to let it run. `store` False (an install is running): classify only."""
    tool, prefs = str(tool), settings(k.home)
    if not prefs["fence"] or tool in MUSE or tool in JOB_WRITES.get(job, ()):
        return None
    web = tool in WEB and job in prefs["fence_web_jobs"]
    if web and tool in MEDIA_URL:
        url = args.get(MEDIA_URL[tool]) if isinstance(args, dict) else None
        web = isinstance(url, str) and public_url(url)
    shell = k.home if tool == "terminal" else None
    entry = command(args, shell, job) if shell else None
    label = f"terminal:{entry}" if entry else tool
    if job == "unknown":  # a run that cannot be told apart gets Muse's tools only
        kind = None
    elif tool in LOOKUP:
        kind = "lookup"
    else:
        kind = "read" if entry or web or tool in tools(prefs, job) or tool in READ or k.adapter.tool_info.read_only(tool) else None
    # a phone request left to notify when ready would start an agent run outside this fence; an added tool may need more
    phone = {"notify_when_ready": False} if tool.startswith("mobile_") and tool not in NO_REQUEST else {}
    mine = next((e for e in prefs["fence_tools"] if e["name"] == tool), None)  # a user entry of an HQ name stays that entry
    ours = (kind is None and mine is None and tool in hq(prefs, job) and k.adapter.tool_info.toolset(tool) == HQ_TOOLSET)
    kind = "read" if ours else kind
    want = mine.get("args", {}) if mine else HQ[tool] if ours else {}
    lacks = (kind == "read" and fence_rules.missing(phone, args)) or {}
    lacks_args = {} if lacks else (kind == "read" and fence_rules.missing(want, args)) or {}
    short = "phone_follow_up" if lacks else "tool_args" if lacks_args else None
    kind = None if short else kind
    if not store:
        return None if kind else message(tool, short or "not_read_only", k.home, job, lacks_args)
    reason = spend(k.store, run, kind, now, READ_CAP.get(job, READS))
    reason = short if short and reason == "not_read_only" else reason
    if reason is None:
        if entry:
            audit(k.store, job, label, "allowed", now, k.tz())
        return None
    audit(k.store, job, label, reason, now, k.tz())
    return message(tool, reason, k.home, job, lacks_args)
