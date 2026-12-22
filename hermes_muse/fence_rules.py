"""Validation of the fence preferences (K13-T25): the commands and web access of Muse's own job runs the user may
change. Pure stdlib, shared by the preference check, the model surface, the fence and Health.

A user command is one exact argv prefix plus positionals and declared flags, matched by `kernel.fence` like a built-in
one. Nothing here can name a shell, an interpreter running inline code or a word that writes.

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
SHELLS = frozenset("""sh bash zsh dash ksh csh tcsh fish ash busybox env sudo doas su xargs eval exec command builtin source
nohup time timeout nice ionice watch ssh find awk gawk mawk sed tar make""".split())
INTERPRETER = re.compile(r"python[0-9.]*|node(js)?|perl|ruby|php|lua|deno|bun|tclsh|osascript|pwsh|powershell")
WRITES = frozenset("""send delete rm mv write upload post reply forward move flag mark create edit set update install push
commit pay buy book""".split())
KEYS = {"name", "program", "min_args", "max_args", "flags", "required_flags", "jobs", "enabled"}


def _jobs(value):
    return isinstance(value, list) and len(set(map(str, value))) == len(value) and all(j in JOBS for j in value)


def _writes(word):
    return next((t for t in re.split(r"[-_.:,/@%+]+", word.lower()) if t in WRITES), None)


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
    if "/" in first and not first.startswith("/"):
        return "program", "the first word must be a bare program name or an absolute path"
    program = first.rsplit("/", 1)[-1]
    if program in SHELLS:
        return "program", f"{program} runs other commands; name the program itself"
    if INTERPRETER.fullmatch(program) and not (len(words) > 1 and words[1].startswith("/")):
        return "program", f"{program} needs the absolute path of a script as its second word, never inline code"
    flags, required = e.get("flags", {}), e.get("required_flags", [])
    if not (isinstance(flags, dict) and len(flags) <= MAX_ARGS and all(
            isinstance(f, str) and FLAG.fullmatch(f) and k in KINDS for f, k in flags.items())):
        return "flags", f"must map flags like --max to one of {', '.join(KINDS)} (at most {MAX_ARGS})"
    if not (isinstance(required, list) and all(isinstance(f, str) and f in flags for f in required)
            and len(set(required)) == len(required)):
        return "required_flags", "must list flags declared in flags, once each"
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


def problem(prefs, builtins=()):
    """(field, problem) of the first invalid fence preference among the keys of `prefs`, or None. `builtins`: the
    built-in command names a user name may not reuse."""
    allow, jobs = prefs.get("fence_allow"), prefs.get("fence_jobs", {})
    if allow is not None and not (isinstance(allow, list) and all(isinstance(n, str) for n in allow)):
        return "fence_allow", "must be null or a list of built-in command names"
    if not (isinstance(jobs, dict) and all(isinstance(n, str) and _jobs(j) for n, j in jobs.items())):
        return "fence_jobs", f"must map built-in command names to lists of job names from: {', '.join(JOBS)}"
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
    return None
