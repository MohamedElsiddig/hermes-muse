"""Nightly maintenance: offer an area whose inputs changed, keep the model's summary in a derived file.

meta.maintenance[area] = {at, seen}: when it was last answered and hashes of the inputs it had then. The only
writes are dreams/alignment/derived/<area>.md; user pages are never written and nothing is sent.
"""
import hashlib
from pathlib import Path

from ..content_io import Files, revision
from ..host.sessions import redact
from ..locks import file_lock
from . import people
from .common import clip, patch

# shortcut: only the user can open these files, K13-T22 (notice card) adds the reader
ROOT = "dreams/alignment/derived"
TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "DECISIONS.md"
DECISIONS = ("record", "no_change")
SLOTS = 2  # at the front of a nightly batch
INPUTS, INPUT_MAX, AREA_MAX = 10, 2000, 8000
TITLE_MAX, SUMMARY_MAX, REFS_MAX, REF_MAX = 120, 1000, 5, 200
AGING = ("signal:", "date:", "text:", "page:", "private:")  # leaving on their own, or handled below


def digest(*parts):
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogateescape")).hexdigest()[:12]


def relationships(k, now, found):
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


def alignment(k, now, found):
    """shortcut: the decision log only; K13-T15 adds preferences, feedback and open repairs."""
    try:
        text = Files(k.home).read("DECISIONS.md").decode("utf-8-sig", "replace").strip()
    except FileNotFoundError:
        text = ""
    if text in ("", TEMPLATE.read_text(encoding="utf-8").strip()):  # the installed template is not a decision
        return [], set()
    kept = people.clean(people.hidden(found), text)[-INPUT_MAX:]
    if not any(line.strip() and not line.startswith("#") for line in kept.splitlines()):
        return [], set()
    return [{"id": "decisions", "text": redact(kept)}], {f"decisions:{digest(kept)}"}


AREAS = {"alignment": alignment, "relationships": relationships}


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


def forget(k, now):
    """Something was forgotten: derived text may repeat it, so delete it all, rebuild from what is left, and refuse
    answers to work offered before."""
    with lock(k):
        for area in AREAS:
            drop(k, area)
        with k.store.atomic():
            k.store.set_meta("maintenance", {})
            k.store.set_meta("maintenance_forgot", now)
            for e in k.store.query("packet"):
                scrub(k, e, now)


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
                for area in AREAS:
                    drop(k, area)
                state = {}
                k.store.set_meta("maintenance", state)
    except (OSError, ValueError) as exc:
        people.log.warning("Muse maintenance skipped: %s", exc)
        return []
    out = []
    for area in sorted(AREAS, key=lambda a: (state.get(a, {}).get("at") or 0, a)):
        if f"maint:{area}" in offered or len(out) == SLOTS:
            continue
        try:
            inputs, atoms = AREAS[area](k, now, found)
        except (OSError, ValueError, KeyError) as exc:
            people.log.warning("Muse maintenance %s skipped: %s", area, exc)
            continue
        seen = set(state.get(area, {}).get("seen", ()))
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
    if decision == "record":
        title, summary, refs = r.get("title") or "", r.get("summary"), r.get("source_refs") or []
        if not isinstance(title, str) or len(title) > TITLE_MAX:
            raise ValueError(f"title must be a string of at most {TITLE_MAX} characters")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > SUMMARY_MAX:
            raise ValueError(f"record needs a summary of 1–{SUMMARY_MAX} characters")
        ids = {i["id"] for i in item["inputs"]}
        if not isinstance(refs, list) or len(refs) > REFS_MAX or any(x not in ids for x in refs):
            raise ValueError(f"source_refs must be at most {REFS_MAX} input ids of this item")
        if people.mentions(people.hidden(found), f"{title}\n{summary}"):
            raise ValueError("the title or summary names a person kept private; leave them out")
    with lock(k):
        if k.store.meta("maintenance_forgot", -1) >= item["at"]:
            raise ValueError("something was forgotten since this was offered; it comes back next night")
        if decision == "record":
            raw = (f"# {redact(title.strip()) or area}\n\n{redact(summary.strip())}\n"
                   + ("\nSources: " + ", ".join(refs) + "\n" if refs else "")).encode()
            files = Files(k.home)
            try:
                current = revision(files.read(rel(area)))
            except FileNotFoundError:
                current = "absent"
            files.replace(rel(area), raw, current)
        with k.store.atomic():
            state = k.store.meta("maintenance", {})
            k.store.set_meta("maintenance", {**state, area: {"at": now, "seen": item["seen"]}})
    return {"result": "recorded" if decision == "record" else "no_change", "area": area}
