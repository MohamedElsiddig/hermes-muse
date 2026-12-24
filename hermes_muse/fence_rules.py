"""Validation of the fence preferences (K13-T25): the switch, commands, tools and web access of Muse's own job runs the
user may change. Pure stdlib, shared by the preference check, the model surface, the fence and Health.

A user command is one exact argv prefix plus positionals and declared flags, matched by `kernel.fence` like a built-in
one. Nothing here can name a shell, an interpreter running inline code or a word that writes. A user tool is one exact
tool name; a name with a doing word or of a family Muse refuses (shell, code, files, memory, cron, delegation, browser,
and the web, lookup and Muse tools, which have their own rules) is refused. A name that only marks a domain (message,
todo, connector, connection) is allowed when it has no write word; the Dashboard warns before saving it. A tool entry may
require argument values (`args`): the call is refused unless it passes every one exactly.

shortcut: write verbs are caught by name (whole words of the program and flag names), so a program that writes under a
harmless name passes; the user owns that choice, the Dashboard says so and Health lists every added command.
"""
import re

# every job name of install.JOBS (watches are `watch`); `deliver` runs no model; tests keep this list equal to it
JOBS = ("intake", "patrol", "nightly", "feed", "weekly", "ponder", "research", "recheck", "edition", "checkin", "watch")
WEB_JOBS = ("research", "feed", "patrol", "watch", "checkin")  # default: the jobs that read the web
COMMAND_JOBS = ("patrol", "watch", "checkin")  # default: the jobs that read sources
KINDS = ("none", "number", "text")
MAX_ENTRIES, MAX_WORDS, MAX_ARGS = 30, 8, 20
NAME = re.compile(r"[a-z0-9_.-]{1,64}")
WORD = re.compile(r"[A-Za-z0-9_@%+:,./-]{1,200}")  # ASCII; no quote, space, `=`, `~`, `{` or any shell character
FLAG = re.compile(r"--?[a-z0-9][a-z0-9-]*")
SHELLS = frozenset("""sh bash zsh dash ksh csh tcsh fish ash rbash bash5 busybox env sudo doas su xargs eval exec command builtin
source nohup time timeout nice ionice watch ssh find awk gawk mawk sed tar make""".split())
INTERPRETER = re.compile(r"python[0-9.]*|pypy[0-9.]*|node(js)?|perl|ruby|php|lua|deno|bun|tclsh|osascript|pwsh|powershell|"
                         r"rscript|java|uv|uvx|npx|julia|groovy|emacs|vim", re.I)
# general readers and transfer tools: they read or send anything, so "read-only" would mean nothing
DENIED = frozenset("""cat less more head tail dd find xargs curl wget nc ncat socat ssh scp rsync cp mv tee sqlite3 psql
mysql""".split())
# flags that make a program run code or write a file, whatever the program
BAD_FLAGS = frozenset("c e eval exec command expression script out output o".split())
WRITES = frozenset("""send delete rm mv write upload post reply forward move flag mark create edit set update install push
commit pay buy book trash archive cancel save download export copy expunge purge remove unlink rmdir truncate drop clear
empty exec run accept approve unsubscribe""".split())
KEYS = {"name", "program", "min_args", "max_args", "flags", "required_flags", "jobs", "enabled"}
TOOL = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
# a tool acts when called, so a tool name may not carry any doing word (git `log` is a read, a `log` tool writes)
TOOL_WRITES = WRITES | frozenset("""log start stop complete add schedule submit toggle enable disable insert put patch modify
rename share invite call dial play generate manage execute launch kill""".split())
FAMILIES = frozenset("""terminal shell bash exec code file files process memory cron cronjob delegate delegation subagent
browser computer web vision video image muse skill skills clarify""".split())
# words that only mark where a tool works: allowed without a write word, with a warning (the user owns that choice)
DOMAIN = frozenset("message messages messaging todo connection connections connector connectors".split())
# a name with a domain word is judged harder: many writes there carry no write word (connector_invoke, todo_done), so it must
# say it reads (a READ_WORDS word) and carry no action word (DOMAIN_WRITES, besides TOOL_WRITES)
READ_WORDS = frozenset("list get search find read status history show query fetch view describe count lookup info stats".split())
DOMAIN_WRITES = frozenset("""invoke trigger request dispatch notify emit fire publish perform act action command apply sync reset
respond answer compose draft react pin star snooze tell text sms email mail dm alert resend mute unmute block unblock report ring
speak say broadcast join leave kick ban confirm decline deny reject done check uncheck tick finish close reopen assign defer
postpone prioritize connect disconnect reconnect open pair link authorize authorise revoke grant login logout refresh call run
exec""".split())
TOOL_KEYS = {"name", "jobs", "args"}
MAX_TOOL_ARGS = 5
# F11 check-list watch: a check only names a read the patrol may already use (see kernel.checks), so it widens nothing
MAX_CHECKS, CHECK_NAME, CHECK_KEYS = 10, re.compile(r"[a-z0-9-]{1,40}"), {"name", "how", "hint", "every_hours", "above", "below"}


def same(a, b):
    """Equal and of the same JSON type (False is not 0)."""
    return type(a) is type(b) and a == b


def missing(required, args):
    """The required argument values `args` (a tool call's arguments) does not carry exactly."""
    args = args if isinstance(args, dict) else {}
    return {k: v for k, v in required.items() if k not in args or not same(args[k], v)}


def _args(value):
    return (isinstance(value, dict) and len(value) <= MAX_TOOL_ARGS
            and all(isinstance(k, str) and TOOL.fullmatch(k) for k in value)
            and all(type(v) in (bool, type(None)) or (type(v) is int and abs(v) <= 2**53) or (type(v) is str and len(v) <= 200)
                    or (type(v) is float and abs(v) < 1e15) for v in value.values()))


def _jobs(value):
    return isinstance(value, list) and len(set(map(str, value))) == len(value) and all(j in JOBS for j in value)


def _writes(word):
    return next((t for t in re.split(r"[-_.:,/@%+]+", word.lower()) if t in WRITES), None)


def tool_words(name):
    """The lower-case words of a tool name: split on - _ . :, camelCase, runs of capitals (SMSReply) and letters from digits."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    return re.split(r"[-_.:]+", re.sub(r"([A-Za-z])([0-9])|([0-9])([A-Za-z])", lambda m: "_".join(filter(None, m.groups())), name).lower())


def tool(e):
    """(field, problem) of the first thing wrong with one user tool entry, or None."""
    if not isinstance(e, dict):
        return "", "must be an object"
    for key in sorted(set(e) - TOOL_KEYS):
        return key, f"is not a field; fields: {', '.join(sorted(TOOL_KEYS))}"
    name = e.get("name")
    if not (isinstance(name, str) and TOOL.fullmatch(name)):
        return "name", "must be 1-128 characters of letters, digits, _ . : -"
    words = tool_words(name)
    if verb := next((w for w in words if w in TOOL_WRITES), None):
        return "name", f"has the write word {verb!r}; only tools that read can be allowed"
    if family := next((w for w in words if w in FAMILIES), None):
        return "name", (f"is a {family} tool: Muse refuses that family, or gives it by its own rule "
                       "(the web by fence_web_jobs)")
    if domain := next((w for w in words if w in DOMAIN), None):
        act = next((w for w in words if w in DOMAIN_WRITES), None)
        if act or not READ_WORDS & set(words):
            return "name", (f"a tool whose name mentions {domain} must be a read (list, get, search…) and contain no action word"
                            + (f"; {act!r} is one" if act else ""))
    if not _jobs(e.get("jobs", [])):
        return "jobs", f"must be a list of job names from: {', '.join(JOBS)}"
    if not _args(e.get("args", {})):
        return "args", (f"must map at most {MAX_TOOL_ARGS} argument names (letters, digits, _ . : -) to required values: "
                        "text of at most 200 characters, a number (whole numbers up to 2^53), true, false or null")
    return None


def _int(value, low, high):
    return type(value) is int and low <= value <= high


def entry(e):
    """(field, problem) of the first thing wrong with one user entry, or None."""
    if not isinstance(e, dict):
        return "", "must be an object"
    for key in sorted(set(e) - KEYS):
        return key, f"is not a field; fields: {', '.join(sorted(KEYS))}"
    if not (isinstance(e.get("name"), str) and NAME.fullmatch(e["name"])):
        return "name", "must be 1-64 characters of a-z, 0-9, _ . -"
    words = e.get("program")
    if not (isinstance(words, list) and 1 <= len(words) <= MAX_WORDS and all(isinstance(w, str) and WORD.fullmatch(w) for w in words)):
        return "program", (f"must be 1-{MAX_WORDS} words (the command's start, word by word) of ASCII letters, digits and "
                           "_ @ % + : , . / - only: no quote, space, = or shell character")
    if any(w.startswith("-") or ".." in w.split("/") for w in words):
        return "program", "words cannot start with - or contain a .. path part"
    first = words[0]
    if not first.startswith("/"):
        return "program", "the first word must be the absolute path of the program (a bare name could resolve to anything on PATH)"
    program = first.rsplit("/", 1)[-1].lower()
    if program in SHELLS:
        return "program", f"{program} runs other commands; name the program itself"
    if program in DENIED:
        return "program", f"{program} reads or sends anything; name a program that reads one kind of thing"
    if INTERPRETER.fullmatch(program) and not (len(words) > 1 and words[1].startswith("/")):
        return "program", f"{program} needs the absolute path of a script as its second word, never inline code"
    flags, required = e.get("flags", {}), e.get("required_flags", [])
    if not (isinstance(flags, dict) and len(flags) <= MAX_ARGS and all(
            isinstance(f, str) and FLAG.fullmatch(f) and k in KINDS for f, k in flags.items())):
        return "flags", f"must map flags like --max to one of {', '.join(KINDS)} (at most {MAX_ARGS})"
    if not (isinstance(required, list) and all(isinstance(f, str) and f in flags for f in required)
            and len(set(required)) == len(required)):
        return "required_flags", "must list flags declared in flags, once each"
    flag = next((f for f in flags if f.lstrip("-").lower() in BAD_FLAGS), None)
    if flag:
        return "flags", f"{flag} runs code or writes a file; only reading flags can be allowed"
    for field, names in (("program", words), ("flags", flags)):
        verb = next(filter(None, map(_writes, names)), None)
        if verb:
            return field, f"has the write verb {verb!r}; only read commands can be allowed"
    low, high = e.get("min_args", 0), e.get("max_args", 0)
    if not (_int(low, 0, MAX_ARGS) and _int(high, 0, MAX_ARGS) and low <= high):
        return "max_args", f"min_args and max_args must be whole numbers from 0 to {MAX_ARGS}, min_args not above max_args"
    if not _jobs(e.get("jobs", [])):
        return "jobs", f"must be a list of job names from: {', '.join(JOBS)}"
    if type(e.get("enabled", True)) is not bool:
        return "enabled", "must be true or false"
    return None


def problem(prefs, builtins=(), hq=()):
    """(field, problem) of the first invalid fence preference among the keys of `prefs`, or None. `builtins`: the
    built-in command and tool names a user name may not reuse. `hq`: the HQ device tool names, which `fence_allow` and
    `fence_jobs` take too but a user entry may still carry (it then stays a user entry)."""
    if type(prefs.get("fence", True)) is not bool:
        return "fence", "must be true or false"
    if type(prefs.get("fence_hq", False)) is not bool:
        return "fence_hq", "must be true or false"
    named = (*builtins, *hq) if builtins else ()
    allow, jobs = prefs.get("fence_allow"), prefs.get("fence_jobs", {})
    if allow is not None and not (isinstance(allow, list) and all(isinstance(n, str) for n in allow)):
        return "fence_allow", "must be null or a list of built-in command and tool names"
    if builtins and allow and (unknown := next((n for n in allow if n not in named), None)):
        return "fence_allow", f"{unknown!r} is not a built-in command or tool; names: {', '.join(named)}"
    if not (isinstance(jobs, dict) and all(isinstance(n, str) and _jobs(j) for n, j in jobs.items())):
        return "fence_jobs", f"must map built-in command and tool names to lists of job names from: {', '.join(JOBS)}"
    if builtins and (unknown := next((n for n in jobs if n not in named), None)):
        return "fence_jobs", f"{unknown!r} is not a built-in command or tool; names: {', '.join(named)}"
    if not _jobs(prefs.get("fence_web_jobs", [])):
        return "fence_web_jobs", f"must be a list of job names from: {', '.join(JOBS)}"
    entries = prefs.get("fence_commands", [])
    if not (isinstance(entries, list) and len(entries) <= MAX_ENTRIES):
        return "fence_commands", f"must be a list of at most {MAX_ENTRIES} entries"
    names = set(builtins)
    for n, e in enumerate(entries):
        bad = entry(e)
        if bad:
            return f"fence_commands[{n}]" + (f".{bad[0]}" if bad[0] else ""), bad[1]
        if e["name"] in names:
            return f"fence_commands[{n}].name", f"{e['name']} is already a command name"
        names.add(e["name"])
    tools = prefs.get("fence_tools", [])
    if not (isinstance(tools, list) and len(tools) <= MAX_ENTRIES):
        return "fence_tools", f"must be a list of at most {MAX_ENTRIES} entries"
    names = set(builtins)
    for n, e in enumerate(tools):
        bad = tool(e)
        if bad:
            return f"fence_tools[{n}]" + (f".{bad[0]}" if bad[0] else ""), bad[1]
        if e["name"] in names:
            return f"fence_tools[{n}].name", f"{e['name']} is already a tool name"
        names.add(e["name"])
    return None


def _limit(value):
    return value is None or type(value) in (int, float) and abs(value) < 1e15


def check(e):
    """(field, problem) of the first thing wrong with one `checks` entry, or None."""
    if not isinstance(e, dict):
        return "", "must be an object"
    for key in sorted(set(e) - CHECK_KEYS):
        return key, f"is not a field; fields: {', '.join(sorted(CHECK_KEYS))}"
    if not (isinstance(e.get("name"), str) and CHECK_NAME.fullmatch(e["name"])):
        return "name", "must be 1-40 characters of a-z, 0-9, -"
    if not (isinstance(e.get("how"), str) and TOOL.fullmatch(e["how"])):
        return "how", "must be the name of a read the patrol may use (a built-in, or a command or tool you added)"
    if not (isinstance(e.get("hint", ""), str) and len(e.get("hint", "")) <= 200):
        return "hint", "must be text of at most 200 characters"
    if not _int(e.get("every_hours", 24), 1, 168):
        return "every_hours", "must be a whole number of hours from 1 to 168"
    for field in ("above", "below"):
        if not _limit(e.get(field)):
            return field, "must be a number or null"
    return None


def checks_problem(prefs):
    """(field, problem) of the first invalid entry of the `checks` preference, or None. Whether `how` is a read the patrol may
    use is judged when `checks` is written (kernel.preferences.update) and each time one is offered, not here: narrowing the
    fence later must not make the file invalid."""
    entries = prefs.get("checks", [])
    if not (isinstance(entries, list) and len(entries) <= MAX_CHECKS):
        return "checks", f"must be a list of at most {MAX_CHECKS} entries"
    names = set()
    for n, e in enumerate(entries):
        bad = check(e)
        if bad:
            return f"checks[{n}]" + (f".{bad[0]}" if bad[0] else ""), bad[1]
        if e["name"] in names:
            return f"checks[{n}].name", f"{e['name']} is used twice"
        names.add(e["name"])
    return None


def widens(current, changes, builtins):
    """The first fence field `changes` would widen against the effective `current` preferences, or None. Chat may only
    narrow what unattended runs can do; adding or widening, and switching the fence off, needs the Dashboard (its request
    carries the host token)."""
    def jobs(prefs, name):
        return set(prefs.get("fence_jobs", {}).get(name, COMMAND_JOBS))
    if changes.get("fence") is False and current.get("fence", True):
        return "fence"
    if changes.get("fence_hq") is True and not current.get("fence_hq", False):
        return "fence_hq"
    if "fence_allow" in changes:
        had = set(builtins) if current.get("fence_allow") is None else set(current["fence_allow"])
        if not (set(builtins) if changes["fence_allow"] is None else set(changes["fence_allow"])) <= had:
            return "fence_allow"
    if "fence_jobs" in changes and any(not jobs(changes, n) <= jobs(current, n) for n in builtins):
        return "fence_jobs"
    if "fence_web_jobs" in changes and not set(changes["fence_web_jobs"]) <= set(current.get("fence_web_jobs", WEB_JOBS)):
        return "fence_web_jobs"
    if "fence_commands" in changes:
        had = {e["name"]: e for e in current.get("fence_commands", [])}
        for e in changes["fence_commands"]:
            old = had.get(e.get("name"))
            if not old or {k: v for k, v in e.items() if k not in ("jobs", "enabled")} != {k: v for k, v in old.items() if k not in ("jobs", "enabled")} \
                    or not set(e.get("jobs", COMMAND_JOBS)) <= set(old.get("jobs", COMMAND_JOBS)) \
                    or (e.get("enabled", True) and not old.get("enabled", True)):
                return "fence_commands"
    if "fence_tools" in changes:
        had = {e["name"]: e for e in current.get("fence_tools", [])}
        for e in changes["fence_tools"]:
            old = had.get(e.get("name"))  # dropping a required argument widens; adding one narrows
            if not old or not set(e.get("jobs", COMMAND_JOBS)) <= set(old.get("jobs", COMMAND_JOBS)) \
                    or missing(old.get("args", {}), e.get("args", {})):
                return "fence_tools"
    return None
