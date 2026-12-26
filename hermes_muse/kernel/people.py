"""People and groups ranking: which user-written pages under memory/people and memory/groups matter now.

Attention order only, never disclosure. Code ranks; nothing is inferred (no relationship from message counts) and
nothing is stored. A page is named by its stem, first heading and optional `Aliases:` line or list. A `Sensitive:`
line or `## Sensitive` heading, or a page that cannot be read, keeps its names out of what is built here: the ranking, context.people and
maintenance inputs and outputs. The user's own messages, goals and review items elsewhere are not filtered.
shortcut: text is matched line by line against the page's names only (not a bare first name, not "her", and a
continuation line that does not repeat the name is kept); list other names in `Aliases:`.
"""
import logging
import os
import re
import unicodedata
from datetime import datetime

from ..content_io import Files
from ..host.sessions import redact
from . import dates, goals
from .common import D, clip

log = logging.getLogger(__name__)

FOLDERS = {"person": "memory/people", "group": "memory/groups"}
# shortcut: the first PAGES shareable pages per folder are ranked and the newest SIGNALS signals read, index them when
# a profile outgrows this. Every page is read for the Sensitive check.
PAGES, SIGNALS, SIGNAL_AGE, DATE_AHEAD = 100, 200, 30 * D, 30 * D
TOP, LOOP_WEIGHT, PAGE_MAX = 5, 3, 8000
LINE = (r"^(?:[^\w\n]|_)*(?:(?:\d+[.)]|[xX]\])(?:[^\w\n]|_)*)*{}[^\w\n:：]*"  # bullets, "1.", "[x]", bold
        r"(?:[(（][^()（）\n]*[)）][^\w\n:：]*)?[:：][*_ \t]*(.*)$")  # "Sensitive (health): yes"
ALIASES = re.compile(LINE.format("aliases"), re.I)
SENSITIVE = re.compile(LINE.format("sensitive"), re.I)
CADENCE = re.compile(LINE.format("cadence"), re.I)
EVERY = re.compile(r"every\s+(?:(\d{1,3})\s*)?(day|week|month)s?|(weekly)|(monthly)", re.I)
CADENCE_DAYS = {"day": 1, "week": 7, "month": 30}
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
HEADED = re.compile(  # any "## Sensitive ..." heading, or an "## Aliases" one
    r"^[ \t]*#+[ \t*_]*(?:(sensitive)\b.*|(aliases)[ \t*_]*(?:[(（][^()（）\n]*[)）])?[ \t*_#:：]*)$", re.I)
NOTE = re.compile(r"\s*[(（][^()（）]*[)）]")  # "Sam (cousin)" is also "Sam"
# alef wasla, alef maqsura and teh marbuta read as alef, yeh and heh; NFKD already splits off the hamza forms
LETTERS = str.maketrans({"\u0671": "\u0627", "\u0649": "\u064a", "\u0629": "\u0647", "\u0640": None, "\u2019": "'"})


def fold(text):
    """One spelling for matching names and claims: NFKD, casefold, no marks or invisible characters, one form of the
    Arabic letters, a straight apostrophe, and hyphens or spaces as one space."""
    text = unicodedata.normalize("NFKD", unicodedata.normalize("NFKD", str(text or "")).casefold())
    text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf")).translate(LETTERS)
    return re.sub(r"[-\u2010-\u2015\s]+", " ", text)


def search(names, folded):
    """True when the folded text names one of the folded `names`, not inside a longer ASCII word."""
    return any(n in folded and re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", folded) for n in names)


def mentions(names, text):
    return search(names, fold(text))


def hidden(found):
    """Every name of a sensitive or unreadable page."""
    return {n for page in found if page["sensitive"] for n in page["names"]}


def clean(names, text):
    """`text` without the lines that name one of `names`."""
    return "\n".join(line for line in text.splitlines() if not mentions(names, line))


def aliases(lines):
    for i, line in enumerate(lines):
        found = ALIASES.match(line)
        if not found:
            continue
        values = [found[1]]
        if not found[1].strip():  # a list on the following lines
            values = []
            for following in lines[i + 1:]:
                item = ITEM.match(following)
                if not following.strip():
                    continue
                if not item or ":" in item[1] or "：" in item[1]:
                    break
                values.append(item[1])
        for value in values:
            yield from (a.strip(" \t\"'`[]*_") for a in re.split(r"[,，、;；]", value))


def inline(lines):
    """`## Sensitive` with its value below, or `## Aliases` with its names below, as the `Key: value` line."""
    for i, line in enumerate(lines):
        if not (head := HEADED.match(line)):
            yield line
            continue
        below = next((following for following in lines[i + 1:] if following.strip()), "")
        item = ITEM.match(below)
        if head[1]:
            told = SENSITIVE.match(line)
            yield f"sensitive: {(told and told[1].strip()) or (item[1] if item else below).strip()}"
        else:  # a list is read by aliases() itself
            yield f"aliases: {'' if item or below.startswith('#') else below.strip()}"


def cadence(text):
    """Days between contacts from a page's `Cadence: every 2 weeks` (also weekly, monthly), 3 to 365; None for anything else."""
    for line in text.splitlines():
        found = CADENCE.match(line)
        every = found and EVERY.fullmatch(found[1].strip(" \t*_.`\"'"))
        if every:
            days = 7 if every[3] else 30 if every[4] else int(every[1] or 1) * CADENCE_DAYS[every[2].lower()]
            if 3 <= days <= 365:
                return days


def page_of(files, kind, rel):
    try:
        raw = files.read(rel, listed=True)
        text, readable = raw.decode("utf-8-sig"), True
    except UnicodeDecodeError:
        text, readable = raw.decode("utf-8", "replace"), False
    except (OSError, ValueError):
        text, readable = "", False
    stem = rel.rsplit("/", 1)[1][:-3]
    try:
        rel.encode("utf-8")
    except UnicodeEncodeError:  # a name that is not UTF-8 cannot go into a packet; hide it, also as Latin-1 reads it
        readable, latin = False, os.fsencode(stem).decode("latin-1")
    else:
        latin = stem
    if not readable:
        log.warning("Muse cannot read a %s page; its names stay private", kind)
    lines = text.splitlines()
    read = list(inline(lines))  # marker headings are rewritten, so none of them becomes the page's name
    heading = next((line.lstrip("#").strip() for line in read if line.startswith("#")), "")
    known = (heading, stem, stem.replace("_", " "), latin, *aliases(read))
    marked = any((m := SENSITIVE.match(line)) and m[1].strip(" \t*_.`\"'").casefold() not in ("no", "false", "none", "否")
                 for line in read)
    text = "\n".join(lines)
    if len(text) > PAGE_MAX:
        text = text[:PAGE_MAX].rsplit("\n", 1)[0]  # never half a name
    return {"rel": rel, "kind": kind, "name": heading or stem, "text": text, "sensitive": marked or not readable,
            "names": {n for name in known for n in (fold(name), fold(NOTE.sub("", name).strip())) if len(n) >= 2}}


def pages(k):
    """Every page: {rel, kind, name, names, sensitive, private, text}; private ones are never shared. Raises when a
    folder cannot be listed: without it nobody knows which names are sensitive."""
    files = Files(k.home)
    out = [page_of(files, kind, f"{folder}/{filename}") for kind, folder in FOLDERS.items()
           for filename in files.names(folder) if filename.lower().endswith(".md") and filename[:-3].upper() != "INDEX"]
    secret = hidden(out)
    for page in out:  # a page named after a hidden person is as private as theirs
        page["private"] = page["sensitive"] or any(search(secret, n) for n in page["names"])
    return out


def evidence(k, now):
    """What may mention somebody: (atom id, mentions/loops, text) from private signals, open commitments, upcoming
    annual dates and open goal titles. Signals are captured from private user sources only."""
    signals = sorted((e for e in k.store.query("signal", since=now - SIGNAL_AGE)
                      if (e["payload"].get("created") or 0) >= now - SIGNAL_AGE and e["payload"].get("excerpt")),
                     key=lambda e: (e["payload"]["created"], e["id"]), reverse=True)[:SIGNALS]
    out = [(f"signal:{e['id']}", "mention", redact(e["payload"]["excerpt"])) for e in signals]
    out += [(f"loop:{e['id']}", "loop", redact(e["payload"].get("what") or ""))
            for e in k.store.query("commitment", state="open") if not e["payload"].get("private")]
    today = datetime.fromtimestamp(now, k.tz()).date()
    for e in k.store.query("annual_date", state="active"):
        p = e["payload"]
        nearest = min(d for d in (dates.occurrence(y, p["month"], p["day"]) for y in (today.year, today.year + 1)) if d >= today)
        if (nearest - today).days * D <= DATE_AHEAD:
            out.append((f"date:{e['id']}", "loop", redact(p.get("label") or "")))
    return out + [(f"loop:goal:{g['id']}", "loop", redact(g["title"] or "")) for g in goals.open_list(k)]


def rank(k, now, found):
    """Every mentioned shareable page, strongest first; `hits` is its evidence. Text naming a hidden page counts for
    nobody."""
    secret = hidden(found)
    rows = [(atom, what, text, folded) for atom, what, text in evidence(k, now)
            if not search(secret, folded := fold(text))]
    out = []
    for kind in FOLDERS:
        for page in [p for p in found if p["kind"] == kind and not p["private"]][:PAGES]:
            hits = [r for r in rows if search(page["names"], r[3])]
            said, loops = (sum(r[1] == what for r in hits) for what in ("mention", "loop"))
            if hits:
                out.append({**page, "name": clip(redact(page["name"]), 100), "mentions": said, "open_loops": loops,
                            "score": said + LOOP_WEIGHT * loops, "hits": [r[:3] for r in hits]})
    return sorted(out, key=lambda r: (-r["score"], r["name"].casefold(), r["rel"]))


def top(k, now):
    """context.people of patrol and ponder; nothing when a folder cannot be listed."""
    try:
        found = pages(k)
    except (OSError, ValueError) as exc:
        log.warning("Muse offers no people context: %s", exc)
        return []
    return [{f: r[f] for f in ("name", "kind", "score", "mentions", "open_loops")} for r in rank(k, now, found)][:TOP]
