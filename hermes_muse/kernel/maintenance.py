"""Nightly maintenance: offer an area whose inputs changed, keep the model's summary in a derived file.

meta.maintenance[area] = {at, seen}: when it was last answered and hashes of the inputs it had then. The writes are
dreams/alignment/derived/<area>.md, meta.goal_flags, at most one goal question (through the notifier), one workflow
opportunity and, for the `claims` area, claims (kernel.claims); goals, pages, preferences, rules, decisions, skills and
native memory are never written.
"""
import hashlib
import json
import re
from datetime import datetime
from itertools import zip_longest
from pathlib import Path

from ..content_io import Files, revision
from ..host.sessions import redact
from ..locks import file_lock
from . import candidates, claims, goals, intake, notifier, opportunities, people, recheck
from .common import D, clip, one, patch, preferences
from .store import keys

# shortcut: only the user can open these files, K13-T22 (notice card) adds the reader
ROOT = "dreams/alignment/derived"
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
DECISIONS = ("record", "no_change")
SLOTS = 2  # at the front of a nightly batch
INPUTS, INPUT_MAX, AREA_MAX = 10, 2000, 8000
TITLE_MAX, SUMMARY_MAX, REFS_MAX, REF_MAX = 120, 1000, 5, 200
AGING = ("signal:", "feed:", "date:", "text:", "page:", "private:", "rating:", "ignored:", "opp:")  # leaving on their own, or handled below
FLAGS = ("possibly_complete", "possibly_abandoned", "deadline_passed", "none")
EVIDENCE_MAX = 200
ASK_TOPIC = "goal"
ANSWERED_HOLD = 14 * D  # after the user answered anything about a goal, ask nothing about it for this long
ATTEMPTS = 3  # per stretch of activity, as fade: a question that never reached the user is drafted again
EVIDENCE, CONSOLIDATE = 5, 5  # claims area: newest messages and articles of the week; claims per answer
EVIDENCE_AGE, FEED_MAX = 7 * D, 1000


def digest(*parts):
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogateescape")).hexdigest()[:12]


def relationships(k, now, found, seen):
    secret = people.hidden(found)
    inputs, atoms = [], set()
    for r in people.rank(k, now, found)[:people.TOP]:
        loops = [clip(text, 150) for _, what, text in r["hits"] if what == "loop"][:3]
        said = [clip(text, 150) for _, what, text in r["hits"] if what == "mention"][:3]
        inputs.append({"id": f"{r['kind']}:{r['rel'].rsplit('/', 1)[1][:-3]}"[:REF_MAX], "name": r["name"],
                       "mentions": r["mentions"], "open_loops": r["open_loops"],
                       # the rest of INPUT_MAX is for loops and mentions
                       "page": clip(redact(people.clean(secret, r["text"])), INPUT_MAX - 1100),
                       "loops": loops, "recent": said})
        atoms.add(f"text:{digest(r['rel'], r['text'])}")
        atoms.update(f"{a.partition(':')[0]}:{digest(a, text)}" for a, _, text in r["hits"])
    return inputs, atoms


def written(k, name, secret, body=False):
    """The lines the user (or the main session) added to a managed file, without its template's: redacted, the tail."""
    def lines(text):
        return (text.partition("\n")[2] if body else text).splitlines()
    try:
        text = Files(k.home).read(name).decode("utf-8-sig", "replace")
    except FileNotFoundError:
        return ""
    known = set(lines((TEMPLATES / name).read_text(encoding="utf-8")))
    kept = people.clean(secret, "\n".join(line for line in lines(text) if line not in known)).strip()[-INPUT_MAX:]
    said = any(line.strip() and not line.startswith(("#", "<!--")) for line in kept.splitlines())
    return redact(kept) if said else ""


def texts(secret, values, limit=INPUT_MAX):
    """One input's lines: redacted, without those naming a hidden person, the tail within `limit`."""
    return redact(people.clean(secret, "\n".join(values)))[-limit:]


def entries(named):
    """(inputs, atoms) of the non-empty (id, text) pairs."""
    kept = [(name, text) for name, text in named if text]
    return [{"id": name, "text": text} for name, text in kept], {f"{name}:{digest(text)}" for name, text in kept}


def alignment(k, now, found, seen):
    """The standing rules (decisions, preference prose, blocked topics), what was rated or ignored, and open repairs."""
    prefs, secret = preferences(k.home), people.hidden(found)  # invalid preferences skip the area
    blocked = texts(secret, prefs["blocked_topics"], 300)
    prose = written(k, "PROACTIVE_PREFERENCES.md", secret, body=True)
    inputs, atoms = entries((("decisions", written(k, "DECISIONS.md", secret)),
                             ("preferences", "\n".join(filter(None, (blocked and f"blocked topics: {blocked}", prose))))))
    counts = {}
    ratings = k.store.meta("notice_feedback", {}) or {}
    for name, rows in ratings.items():
        for r in rows:
            counts.setdefault(name, []).append(r["value"])
            atoms.add(f"rating:{digest(name, str(r['at']), r['value'])}")
    reset = k.store.meta(candidates.RESET_AT) or 0
    for e in candidates.history(k.store, now):
        if candidates.ignored(e, now, reset):
            counts.setdefault(notifier.category(e["payload"]), []).append("ignored")
            atoms.add(f"ignored:{e['id']}")
    if counts:
        inputs.append({"id": "feedback", "text": "\n".join(
            f"{name}: " + ", ".join(f"{v} {values.count(v)}" for v in sorted(set(values))) for name, values in sorted(counts.items()))})
    repairs = [(kind, e["id"]) for kind in ("finding", "opportunity") for e in k.store.query(kind, state="open")]
    if repairs:
        inputs.append({"id": "repairs", "text": "; ".join(
            f"open {kind} rows: {sum(r[0] == kind for r in repairs)}" for kind in ("finding", "opportunity"))})
        atoms.update(f"open:{ref}" for _, ref in repairs)
    return inputs, atoms


def day(at, tz):
    return datetime.fromtimestamp(at, tz).date().isoformat() if at else None


def goal_rows(k, now, found, seen):
    """Open goals, those that changed first; a changed goal that does not fit stays unseen for another night. Muse's
    own nightly notes and next_check are no change."""
    secret, tz, rows = people.hidden(found), k.tz(), []
    flagged, asked = k.store.meta("goal_flags", {}), goals.maintenance_asks(k, now, notifier.COUNTED)
    unreached = {}
    for e in k.store.query("notice", contains=goals.MAINTENANCE):
        if e["payload"].get("maintenance") and e["state"] not in notifier.COUNTED:
            unreached[e["payload"].get("goal_id")] = unreached.get(e["payload"].get("goal_id"), 0) + 1
    for g in k.store.query("goal", state=goals.OPEN):
        slug = g["natural_key"]
        current = goals.read(k.home, slug)
        if not current or people.mentions(secret, str(current[0].get("title") or "")):
            continue
        record = current[0]
        due, progress = record.get("deadline"), record.get("progress") or []
        work = sorted(a["state"] for a in k.store.query("assignment") if a["payload"].get("goal_id") == slug)
        assessed = (record.get("assessment") or {}).get("value")
        entry = {"id": slug, "title": clip(redact(str(record.get("title") or "")), 100), "status": g["state"],
                 "deadline": day(due, tz), "deadline_passed": bool(due and due <= now),
                 "last_activity": day(goals.activity(record), tz), "assessment": assessed, "assignments": work[-5:],
                 "progress": [clip(texts(secret, [str(p.get("note") or "")]), 150) for p in progress[-3:]]}
        moved = [entry[f] for f in ("title", "status", "deadline", "deadline_passed", "assessment", "assignments")]
        said = [p.get("note") for p in progress if p.get("by") not in ("cron", "fade")][-3:]
        # a flagged goal whose question never reached the user is offered again after each such question, up to ATTEMPTS
        lost = 1 + unreached.get(slug, 0) if slug in flagged and slug not in asked else 0
        atom = f"goal:{slug}:{digest(json.dumps([moved, due, goals.activity(record), said, lost]))}"
        rows.append((atom in seen, not entry["deadline_passed"], slug, atom, entry))
    if not rows:
        return [], set()
    ok = claims.offerable(k)
    inputs, atoms = entries((
        ("commitments", texts(secret, [str(e["payload"].get("what") or "") for e in k.store.query("commitment", state="open") if not e["payload"].get("private")], 800)),
        ("claims", texts(secret, [" ".join(e["payload"][f] for f in claims.LIMITS)
                                  for e in k.store.query("claim", state="active")
                                  if e["payload"]["source_type"] == "user_stated" and ok(e)], 800))))
    chosen, size, room = [], sum(len(str(i)) for i in inputs), INPUTS - len(inputs)
    for known, _, _, atom, entry in sorted(rows, key=lambda r: r[:3]):
        size += len(str(entry))
        if len(chosen) < room and size <= AREA_MAX:
            chosen.append(entry)
            atoms.add(atom)
        elif known:
            atoms.add(atom)
    return chosen + inputs, atoms


def skills(k, now, found, seen):
    """Verified lessons, open review findings and accepted or open skill and rule suggestions; the decisions only as
    context, so they alone offer nothing."""
    secret = people.hidden(found)
    inputs, atoms = entries((("lessons", written(k, "AGENTS.md", secret)),))
    rows = [(e["id"], f"{e['payload'].get('verdict')}: {e['payload'].get('reason')}")
            for e in k.store.query("finding", state="open", limit=20)
            if not one(k.store, "tombstone", str(e["payload"].get("turn")))]
    mine = [e for e in k.store.query("opportunity") if e["payload"].get("area") in ("skill", "rule") and not e["payload"].get("forgotten")]
    rows += [(e["id"], f"{e['state']} {e['payload']['area']}: {e['payload']['title']}. {e['payload']['suggestion']}")
             for e in mine if e["state"] in ("open", "accepted")]
    for ref, text in rows:
        if len(inputs) < INPUTS - 2 and (text := texts(secret, [text], 600)):
            inputs.append({"id": ref, "text": text})
            atoms.add(f"{'opp' if ref.startswith('opportunity:') else 'skill'}:{ref}")
    # so a proposal is not made twice in other words; a dismissal alone offers nothing (no atom), a forgotten title is gone
    refused = texts(secret, [e["payload"]["title"] for e in mine if e["state"] == "dismissed"], 600)
    if inputs and refused:
        inputs.append({"id": "dismissed", "text": refused})
    if inputs:
        more, moved = entries((("decisions", written(k, "DECISIONS.md", secret)),))
        inputs, atoms = inputs + more, atoms | moved
    return inputs, atoms


DOMAIN = "domain:"


def domain_claims(k):
    """{domain: active user_stated claims a job run may see}; the namespace is the claim's subject `domain:<name>`."""
    ok, out = claims.offerable(k), {}
    for e in k.store.query("claim", state="active"):
        p = e["payload"]
        name = p["subject"].casefold().partition(DOMAIN)[2].strip() if p["subject"].casefold().startswith(DOMAIN) else ""
        if name and p["source_type"] == "user_stated" and ok(e):
            out.setdefault(" ".join(name.split()), []).append(e)
    return out


def domains(k, now, found, seen):
    """One domain per night, a changed one first; the file keeps a section per domain."""
    rows = sorted((atom in seen, name, atom, found_claims) for name, found_claims in domain_claims(k).items()
                  for atom in [f"{DOMAIN}{digest(name, *sorted(e['payload']['predicate'] + '=' + e['payload']['value'] for e in found_claims))}"])
    if not rows:
        return [], set()
    _, name, atom, chosen = rows[0]
    inputs = [{"id": e["id"], "domain": name, "predicate": e["payload"]["predicate"], "value": e["payload"]["value"]}
              for e in sorted(chosen, key=lambda e: e["id"])[:INPUTS]]
    return inputs, {atom, *(a for known, _, a, _ in rows[1:] if known)}


def said(k, secret, now):
    """The user's own lines of their newest saved messages: nothing quoted or forwarded."""
    rows = sorted((e for e in k.store.query("signal", state="disposed", since=now - EVIDENCE_AGE)
                   if e["payload"].get("disposition") == "saved" and not e["payload"].get("forgotten")),
                  key=lambda e: e["payload"].get("created") or 0, reverse=True)
    for e in rows:
        text = "\n…\n".join(intake._own_blocks(e["payload"].get("excerpt") or ""))
        yield {"id": e["natural_key"], "type": "signal", "text": text}


def articles(k, secret, now):
    from .records import feed_path  # records imports this module
    for e in sorted(k.store.query("feed", state="published", since=now - EVIDENCE_AGE),
                    key=lambda e: e["state_since"], reverse=True):
        try:
            text = Files(k.home).read(feed_path(e)).decode("utf-8", "replace")
        except FileNotFoundError:
            continue
        yield {"id": e["id"], "type": "feed", "text": text}


def evidence(found_rows, secret, limit, whole=False):
    """The first EVIDENCE inputs that survive: sensitive topics dropped whole, judged on the text the model would see;
    a hidden name cuts its line from a message (`whole`: leaves the article out)."""
    out = []
    for row in found_rows:
        if whole and people.mentions(secret, row["text"]):
            continue
        text = clip(redact(row["text"] if whole else people.clean(secret, row["text"])).strip(), limit)
        if text and not claims.sensitive(text):
            out.append({**row, "text": text})
        if len(out) == EVIDENCE:
            break
    return out


def consolidation(k, now, found, seen):
    """The newest evidence first, then the guesses that fit; only what was offered counts as seen."""
    secret = people.hidden(found)
    signals = evidence(said(k, secret, now), secret, INPUT_MAX)
    feeds = evidence(articles(k, secret, now), secret, FEED_MAX, whole=True)
    if not signals and not feeds:
        return [], set()
    ok = claims.offerable(k)
    guesses = sorted((e for e in k.store.query("claim", state="active")
                      if e["payload"]["source_type"] != "user_stated" and ok(e)),
                     key=lambda e: (not e["payload"].get("conflicts_with"), -e["updated"]))[:CONSOLIDATE]
    inputs = [{"id": e["id"], "type": "claim",
               **{f: e["payload"].get(f) for f in (*claims.LIMITS, "source_type", "conflicts_with")}} for e in guesses]
    offered, size = [], 0
    for x in (*(x for pair in zip_longest(signals, feeds) for x in pair if x), *inputs):
        size += len(str(x))  # the same count `items` caps by
        if len(offered) == INPUTS or offered and size > AREA_MAX:
            break
        offered.append(x)
    return offered, {f"{x['type']}:{digest(x['id'], x['text'])}" for x in offered if x["type"] != "claim"}


# the order breaks ties between areas never answered
AREAS = {"alignment": alignment, "relationships": relationships, "goals": goal_rows, "skills": skills, "domains": domains,
         "claims": consolidation}


def rel(area):
    return f"{ROOT}/{area}.md"


def lock(k):
    return file_lock(k.home / "muse" / "mutations.lock")


def drop(k, area):
    files = Files(k.home)
    with lock(k):
        try:
            files.unlink(rel(area), revision(files.read(rel(area))))
        except FileNotFoundError:
            pass


def clear(k, now, goal=None, secret=()):
    """Delete every derived file and watermark. A goal question, and the flag behind it, is scrubbed only when it is about
    `goal` (forgotten) or its text names someone in `secret` (a page turned private): the rest came from other things."""
    for area in AREAS:
        drop(k, area)
    with k.store.atomic():
        k.store.set_meta("maintenance", {})
        if goal:
            k.store.set_meta("goal_flags", {s: f for s, f in k.store.meta("goal_flags", {}).items() if s != goal})
        recheck.forget_notices(k, [e for e in k.store.query("notice", contains=goals.MAINTENANCE) if (p := e["payload"]).get("maintenance") and (
            goal and p.get("goal_id") == goal or secret and people.mentions(secret, f"{p.get('text')}\n{p.get('title')}"))], now)


def forget(k, now, goal=None):
    """Something was forgotten: derived text may repeat it, so delete it all, rebuild from what is left, and refuse
    answers to work offered before. `goal`: the slug, when it was a goal file."""
    with lock(k):
        clear(k, now, goal)
        with k.store.atomic():
            k.store.set_meta("maintenance_forgot", now)
            for e in k.store.query("packet"):
                scrub(k, e, now)


def reset(k, area):
    """Delete one derived file and its watermark: the next offer rebuilds it."""
    with lock(k):
        drop(k, area)
        with k.store.atomic():
            k.store.set_meta("maintenance", {a: v for a, v in k.store.meta("maintenance", {}).items() if a != area})


def left(k, area, seen):
    """The derived file still tells about a goal that closed, or a domain that has no claim left."""
    if area == "goals":
        opened = {g["natural_key"] for g in k.store.query("goal", state=goals.OPEN)}
        return any(a.startswith("goal:") and a.split(":")[1] not in opened for a in seen)
    try:
        text = Files(k.home).read(rel(area)).decode("utf-8", "replace")
    except FileNotFoundError:
        return False
    return any(part.partition("\n")[0] not in domain_claims(k) for part in re.split(r"(?m)^## ", text)[1:])


def scrub(k, e, now):
    """Remove the copies of people data a packet still holds."""
    p = e["payload"]
    context = p.get("context") or {}
    if "people" not in context and not any(i["kind"] == "maintenance" for i in p["items"]):
        return
    patch(k.store, e["id"], reason="forget", now=now, payload={
        "context": {f: v for f, v in context.items() if f != "people"},
        "items": [{**i, "inputs": []} if i["kind"] == "maintenance" else i for i in p["items"]]})


def page_atoms(found):
    return {f"{'private' if p['private'] else 'page'}:{digest(p['rel'])}" for p in found}


def stale(seen, pages):
    """A page left, or one is newly private: a summary written before may still tell about them."""
    return bool(seen) and (any(a.startswith("page:") for a in seen - pages) or any(a.startswith("private:") for a in pages - seen))


def items(k, now, offered):
    """At most SLOTS areas with changed inputs, the longest unanswered first; no change, no item, no model call.
    Maintenance must never cost the night its goals and reviews: what cannot be read is skipped."""
    try:
        found = people.pages(k)
        pages = page_atoms(found)
        state = k.store.meta("maintenance", {})
        if any(stale(set(s.get("seen", ())), pages) for s in state.values()):
            with lock(k):
                clear(k, now, secret=people.hidden(found))
            state = {}
        for area in ("goals", "domains"):
            if area in state and left(k, area, state[area].get("seen", ())):
                reset(k, area)
                state = {a: v for a, v in state.items() if a != area}
    except (OSError, ValueError) as exc:
        people.log.warning("Muse maintenance skipped: %s", exc)
        return []
    out, taken = [], sum(ref.startswith("maint:") for ref in offered)  # SLOTS a night, however many batches
    for area in sorted(AREAS, key=lambda a: state.get(a, {}).get("at") or 0):
        if f"maint:{area}" in offered or len(out) + taken >= SLOTS:
            continue
        seen = set(state.get(area, {}).get("seen", ()))
        try:
            inputs, atoms = AREAS[area](k, now, found, seen)
        except (OSError, ValueError, KeyError) as exc:
            people.log.warning("Muse maintenance %s skipped: %s", area, exc)
            continue
        new, gone = atoms - seen, seen - atoms - pages
        if inputs and (new or any(not a.startswith(AGING) for a in gone)):
            out.append({"kind": "maintenance", "ref": f"maint:{area}", "area": area, "at": now,
                        "inputs": inputs[:INPUTS], "seen": sorted(atoms | pages)})
    for item in out:  # the area cap, applied to whole inputs
        kept, size = [], 0
        for entry in item["inputs"]:
            size += len(str(entry))
            if kept and size > AREA_MAX:
                break
            kept.append(entry)
        item["inputs"] = kept
    return out


def folded(text):
    return " ".join(recheck.plain(str(text)).casefold().split())


def words(value):
    """Every string inside an input, to check a quotation against it."""
    if isinstance(value, dict):
        value = value.values()
    return value if isinstance(value, str) else " ".join(words(v) for v in value) if isinstance(value, (list, tuple, dict, type({}.values()))) else ""


def flags_of(k, item, r, secret, now):
    """The validated flags of a goals result: an offered, still open goal; completion needs checkable evidence."""
    flags = r.get("flags") or []
    offered = {i["id"]: folded(words(i)) for i in item["inputs"] if "status" in i}
    if not isinstance(flags, list) or len(flags) > len(offered):
        raise ValueError("flags must be a list, at most one per goal of this item")
    out = {}
    for f in flags:
        f = f if isinstance(f, dict) else {}
        slug, flag, evidence = f.get("goal_id"), f.get("flag"), f.get("evidence") or ""
        if not isinstance(slug, str) or not isinstance(flag, str) or slug not in offered or slug in out:
            raise ValueError("every flag needs a different goal_id from this item's inputs")
        e = k.store.get(f"goal:{slug}")
        current = goals.read(k.home, slug)
        if not e or e["state"] not in goals.OPEN or not current:
            raise ValueError(f"goal {slug} is no longer open")
        if flag not in FLAGS:
            raise ValueError(f"flag must be one of {', '.join(FLAGS)}")
        if not isinstance(evidence, str) or len(evidence) > EVIDENCE_MAX or people.mentions(secret, evidence):
            raise ValueError(f"evidence must be at most {EVIDENCE_MAX} characters and name nobody kept private")
        if flag == "possibly_complete" and not evidence.strip():
            raise ValueError("possibly_complete needs evidence: a checkable observation from the inputs")
        if evidence.strip() and (folded(evidence) not in offered[slug] or recheck.links(evidence) or recheck.directives(evidence)
                                 or "media:" in folded(evidence)):
            raise ValueError("evidence must be words copied from this goal's input, without a link, path or attachment")
        if flag == "deadline_passed" and not 0 < (current[0].get("deadline") or 0) <= now:
            raise ValueError(f"goal {slug} has no passed deadline")
        out[slug] = (flag, redact(" ".join(evidence.split())), current[0])
    return out


def ask(k, slug, flag, evidence, goal, now):
    """Draft the one question a flag may raise, unless somebody already asks. False: try again another night."""
    complete = flag == "possibly_complete"
    if not complete and flag != "deadline_passed":
        return True
    try:
        prefs = preferences(k.home)
    except ValueError:
        return False
    if not complete and prefs["briefing"]:  # the Briefing lists every passed deadline
        return True
    stretch = goals.activity(goal) if complete else goal["deadline"]
    event = "maint-complete" if complete else "deadline"
    base = keys.goal_maintenance_notice_key(slug, event, stretch)
    past = goals.notices(k.store, slug)
    if not complete:  # the deadline detector (K13-T18) speaks first: never a second voice for one deadline
        if any(e["payload"].get("deadline_fire") == goal["deadline"] and not e["payload"].get("runway")  # a runway nudge is not the deadline voice
               and e["state"] in notifier.COUNTED for e in past):
            return True
        if any(f.get("due") == goal["deadline"] and not f.get("runway") and d["payload"]["spec"].get("goal_id") == slug
               for d in k.store.query("detector", state="active") for f in d["payload"]["fires"]):
            return False  # its fire waits for the patrol; look again another night
    # a question counts as asked only once it has reached, or is on its way to, the user
    if any(e["state"] in notifier.COUNTED for e in past
           if e["natural_key"] == base or e["natural_key"].startswith(base + ":") or complete and e["natural_key"] == f"goal:{slug}:done:{int(stretch)}"):
        return True
    tries = sum(e["natural_key"] == base or e["natural_key"].startswith(base + ":") for e in past)
    if tries >= ATTEMPTS:
        return True
    answered = max(((e["payload"].get(f) or {}).get("at") or 0 for e in past for f in ("answer", "feedback")), default=0)
    if (answered > now - ANSWERED_HOLD or any(goals.live(e, now) for e in past)
            or any(e["payload"].get("maintenance") for e in k.store.query("notice", state=notifier.UNSENT))):
        return False
    title = clip(redact(str(goal.get("title") or "(untitled)")), 100)
    text = (f"The goal “{title}” looks complete: {evidence.rstrip('.')}. Should it be closed?" if complete else
            f"The deadline of the goal “{title}” passed on {day(goal['deadline'], k.tz())}. Is it done, or should the date move?")
    # one topic_key per goal, so a question about one goal never silences another; `topic` stays for blocked_topics
    p = {"topic": ASK_TOPIC, "topic_key": f"goal:{slug}", "kind": "ask", "priority": "ordinary", "goal_id": slug, "model_text": True}
    if candidates.cooling(candidates.history(k.store, now), p, now, rule=candidates.topic_rule(prefs),
                          reset=k.store.meta(candidates.RESET_AT) or 0, lifted=k.store.meta(candidates.ALLOWED), resets=k.store.meta(candidates.IGNORE_RESET)):
        return False  # held, and so no row: the goal stays unseen
    e = notifier.draft(k, text=text, title=title, topic=ASK_TOPIC, goal_id=slug, kind="ask", evidence=[f"goal:{slug}"],
                       notice_key=keys.goal_maintenance_notice_key(slug, event, stretch, tries + 1), model_text=True,
                       contract={"type": "goal", "topic_key": f"goal:{slug}"}, extra={"maintenance": True}, now=now)
    return e["state"] in notifier.COUNTED


def goal_results(k, flags, seen, now):
    """Keep the flags and raise what they allow; returns the watermark without the goals still waiting to be asked."""
    with k.store.atomic():
        kept = {**k.store.meta("goal_flags", {})}
        for slug, (flag, evidence, goal) in flags.items():
            kept[slug] = {"flag": flag, "at": now, "activity": goals.activity(goal), **({"summary": evidence} if evidence else {})}
            if flag == "none":
                del kept[slug]
        k.store.set_meta("goal_flags", kept)
    for slug, (flag, evidence, goal) in sorted(flags.items(), key=lambda f: (f[1][0] != "possibly_complete", f[0])):
        if not ask(k, slug, flag, evidence, goal, now):
            seen = [a for a in seen if not a.startswith(f"goal:{slug}:")]
    return seen


def domain_section(k, item, title, summary, refs):
    """domains.md with this domain's section replaced and the sections of domains without claims dropped."""
    name, current = item["inputs"][0]["domain"], domain_claims(k)
    if " ".join(title.casefold().split()) != name:
        raise ValueError(f"title must be the domain of this item: {name!r}")
    if not refs:
        raise ValueError("record needs source_refs: the claims the summary states")
    live = {e["id"] for e in current.get(name, ())}
    if any(x not in live for x in refs) or any(x not in refs for x in re.findall(r"claim:[0-9a-f-]*[0-9a-f]", summary)):
        raise ValueError("the summary may cite only active user_stated claims of this domain, listed in source_refs")
    try:
        old = Files(k.home).read(rel("domains")).decode("utf-8", "replace")
    except FileNotFoundError:
        old = ""
    sections = {part.partition("\n")[0]: part.strip() for part in re.split(r"(?m)^## ", old)[1:]}
    body = "\n".join(line.lstrip("#").strip() if line.startswith("#") else line for line in redact(summary.strip()).splitlines())
    sections[name] = f"{name}\n\n{body}\n\nSources: {', '.join(refs)}"
    return "# Domains\n\n" + "".join(f"## {sections[n]}\n\n" for n in sorted(sections) if n in current)


def evidence_of(k, item, refs):
    """What a proposal rests on: the cited inputs, and the turn of every finding offered, so forgetting it reaches it."""
    turns = [f"review:{e['payload'].get('turn')}" for i in item["inputs"]
             if (e := k.store.get(i["id"])) and e["kind"] == "finding"]
    return list(dict.fromkeys([*refs, *turns]))


def record(k, item, r, now):
    area, decision = item["area"], r.get("decision")
    if r.get("area") != area:
        raise ValueError(f"area must be {area!r} for {item['ref']}")
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
    try:
        found = people.pages(k)
    except (OSError, ValueError):
        raise ValueError("the people pages cannot be listed, so nothing was recorded") from None
    if stale(set(item["seen"]), page_atoms(found)):
        raise ValueError("a person or group page was removed or made private since this was offered; it comes back next night")
    secret, flags = people.hidden(found), {}
    if r.get("flags") and (area != "goals" or decision != "record"):
        raise ValueError("flags apply only to recording the goals area")
    if r.get("propose") and (area != "skills" or decision != "record"):
        raise ValueError("propose applies only to recording the skills area")
    if area == "claims":
        return consolidate(k, item, r, now, people.hidden(found))
    if r.get("claims") or r.get("retractions"):
        raise ValueError("claims and retractions apply only to the claims area")
    if decision == "record":
        title, summary, refs = r.get("title") or "", r.get("summary"), r.get("source_refs") or []
        if not isinstance(title, str) or len(title) > TITLE_MAX:
            raise ValueError(f"title must be a string of at most {TITLE_MAX} characters")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > SUMMARY_MAX:
            raise ValueError(f"record needs a summary of 1–{SUMMARY_MAX} characters")
        ids = {i["id"] for i in item["inputs"]}
        if not isinstance(refs, list) or len(refs) > REFS_MAX or any(not isinstance(x, str) or x not in ids for x in refs):
            raise ValueError(f"source_refs must be at most {REFS_MAX} input ids of this item")
        if people.mentions(secret, f"{title}\n{summary}"):
            raise ValueError("the title or summary names a person kept private; leave them out")
        if area == "goals":
            flags = flags_of(k, item, r, secret, now)
        if r.get("propose") and not (title.strip() and refs):
            raise ValueError("propose needs a title and source_refs")
    seen, proposal = item["seen"], None
    with lock(k):
        if k.store.meta("maintenance_forgot", -1) >= item["at"]:
            raise ValueError("something was forgotten since this was offered; it comes back next night")
        if decision == "record":
            raw = (domain_section(k, item, title, summary, refs) if area == "domains" else
                   f"# {redact(title.strip()) or area}\n\n{redact(summary.strip())}\n"
                   + ("".join(f"\n- {slug}: {flag} {evidence}".rstrip() for slug, (flag, evidence, _) in sorted(flags.items()) if flag != "none")
                      + "\n" if flags else "")
                   + ("\nSources: " + ", ".join(refs) + "\n" if refs else "")).encode()
            files = Files(k.home)
            try:
                current = revision(files.read(rel(area)))
            except FileNotFoundError:
                current = "absent"
            files.replace(rel(area), raw, current)
        if area == "goals" and decision == "record":
            seen = goal_results(k, flags, seen, now)
        if r.get("propose"):
            proposal = opportunities.propose(k, title, summary, evidence_of(k, item, refs), origin=r.get("origin"), now=now)
        with k.store.atomic():
            state = k.store.meta("maintenance", {})
            k.store.set_meta("maintenance", {**state, area: {"at": now, "seen": seen}})
    return {"result": "recorded" if decision == "record" else "no_change", "area": area,
            **({"opportunity": proposal} if proposal else {})}


CLAIM_INPUT = {"signal": ("user_stated", "model_inferred"), "feed": ("source_read", "model_inferred")}


def check_claim(k, inputs, raw):
    """One proposed claim against its input: (values, source_type, ref, refusal). Malformed or unknown raises."""
    if not isinstance(raw, dict):
        raise ValueError("each of claims must be an object")
    source_type, ref = raw.get("source_type"), raw.get("source_ref")
    if source_type not in claims.TRUST:
        raise ValueError(f"source_type must be one of {', '.join(claims.TRUST)}")
    source = inputs.get(ref) if isinstance(ref, str) else None
    if source is None or source_type not in CLAIM_INPUT.get(source["type"], ()):
        raise ValueError("source_ref must be an input id of this item: a signal for user_stated, a feed for "
                         "source_read, either for model_inferred")
    values = claims.validated(raw)
    refusal = None
    if source_type == "user_stated":
        signal = one(k.store, "signal", ref)
        if signal is None:
            refusal = "source_gone"
        else:
            checked = intake._prepare_claim(signal, {**values, "quote": raw.get("quote")})
            refusal, values = (checked, values) if isinstance(checked, str) else (None, checked)
    elif source["type"] == "feed" and (k.store.get(ref) or {}).get("state") != "published":
        refusal = "source_gone"
    elif source_type == "source_read" and claims.short(values["value"]):
        refusal = "value_too_short"
    elif source_type == "source_read" and people.fold(values["value"]) not in people.fold(source["text"]):
        refusal = "value_not_in_source"
    return values, source_type, ref, refusal


def consolidate(k, item, r, now, secret):
    """The claims area's answer. Everything is checked before anything is written."""
    decision, proposed, retract = r.get("decision"), r.get("claims") or [], r.get("retractions") or []
    for name, value in (("claims", proposed), ("retractions", retract)):
        if not isinstance(value, list) or len(value) > CONSOLIDATE:
            raise ValueError(f"{name} must be a list of at most {CONSOLIDATE}")
    if (decision == "record") != bool(proposed or retract):
        raise ValueError("record needs claims or retractions; no_change takes neither")
    if r.get("summary") or r.get("title") or r.get("source_refs"):
        raise ValueError("the claims area takes claims and retractions, not a summary")
    inputs = {i["id"]: i for i in item["inputs"]}
    if any(inputs.get(x if isinstance(x, str) else None, {}).get("type") != "claim" for x in retract):
        raise ValueError("retractions must be claim ids from this item's inputs")
    checked = [check_claim(k, inputs, raw) for raw in proposed]
    refused, written, retracted = [], [], []
    with lock(k):
        if k.store.meta("maintenance_forgot", -1) >= item["at"]:
            raise ValueError("something was forgotten since this was offered; it comes back next night")
        with k.store.atomic():
            for n, (values, source_type, ref, refusal) in enumerate(checked):
                e = None
                if not refusal and claims._names(secret, values):
                    refusal = "private_person"
                if not refusal:
                    user = source_type == "user_stated"
                    at = one(k.store, "signal", ref)["payload"].get("created") if user else None
                    before = one(k.store, "claim", keys.claim_key(**{f: values[f] for f in claims.LIMITS}))
                    e = claims.assert_(k, values, ref, at or now, now, source_type)
                    if e and before and e["id"] == before["id"] and e["version"] == before["version"]:
                        refusal, e = "unchanged", None
                if e:
                    written.append(e["id"])
                else:
                    refused.append({"claim": n, "reason": refusal or "not_kept"})
            for claim_id in retract:
                e = k.store.get(claim_id)
                if e and e["payload"]["source_type"] != "user_stated" and patch(
                        k.store, claim_id, "retracted", expect=("active",), reason="claim:retracted", now=now):
                    retracted.append(claim_id)
            state = k.store.meta("maintenance", {})
            k.store.set_meta("maintenance", {**state, item["area"]: {"at": now, "seen": item["seen"]}})
    return {"result": "recorded" if written or retracted else "no_change", "area": item["area"],
            "claims": written, "retracted": retracted, **({"refused": refused} if refused else {})}
