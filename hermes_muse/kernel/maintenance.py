"""Nightly maintenance: offer an area whose inputs changed, keep the model's summary in a derived file.

meta.maintenance[area] = {at, seen}: when it was last answered and hashes of the inputs it had then. The only
writes are dreams/alignment/derived/<area>.md and, for the `claims` area, claims (kernel.claims); user pages and
native memory are never written and nothing is sent.
"""
import hashlib
from itertools import zip_longest
from pathlib import Path

from ..content_io import Files, revision
from ..host.sessions import redact
from ..locks import file_lock
from . import claims, intake, people
from .common import D, clip, one, patch
from .store import keys

# shortcut: only the user can open these files, K13-T22 (notice card) adds the reader
ROOT = "dreams/alignment/derived"
TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "DECISIONS.md"
DECISIONS = ("record", "no_change")
SLOTS = 2  # at the front of a nightly batch
INPUTS, INPUT_MAX, AREA_MAX = 10, 2000, 8000
TITLE_MAX, SUMMARY_MAX, REFS_MAX, REF_MAX = 120, 1000, 5, 200
AGING = ("signal:", "feed:", "date:", "text:", "page:", "private:")  # leaving on their own, or handled below
EVIDENCE, CONSOLIDATE = 5, 5  # claims area: newest messages and articles of the week; claims per answer
EVIDENCE_AGE, FEED_MAX = 7 * D, 1000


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


def consolidation(k, now, found):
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


AREAS = {"alignment": alignment, "relationships": relationships, "claims": consolidation}  # order: ties go first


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
    for area in sorted(AREAS, key=lambda a: (state.get(a, {}).get("at") or 0, list(AREAS).index(a))):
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
