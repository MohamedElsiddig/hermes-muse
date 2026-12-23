"""Prepare-to-yes artifacts: work done ahead of a notice (a draft, options, a brief) kept as a file the user can open.

Code writes `artifacts/<sha256(notice key)[:16]>.md` from the model's fields and records its sha256 on the notice.
`claim` announces the file only while that hash still matches. The file of a notice that was never sent goes with it
(sweep); a delivered one stays until the user forgets it. Nothing here sends, books or buys anything.
"""
import hashlib
import logging

from ..content_io import DomainError, Files, revision
from ..host.sessions import redact
from ..locks import file_lock
from . import notifier
from .common import patch

FOLDER = "artifacts"
KINDS = ("finding", "options", "draft", "brief", "plan")
TITLE_MAX, BODY_MAX, DECISION_MAX, BOUNDARY_MAX, CHECKED_MAX = 200, 8000, 200, 200, 40
LABEL_MAX, VERIFICATION_MAX, OPTIONS_MIN, OPTIONS_MAX = 120, 200, 2, 3
NOTHING_DONE = "Nothing has been sent, booked, bought or changed outside this file."
UNVERIFIED = "\n\n(The file prepared with this could not be verified, so it is not attached.)"
PENDING = ("drafted", "scheduled", "sending", "unknown")
ENDED = ("withdrawn", "expired", "superseded")
HELD = '"artifact": {'  # how a notice that brought a file reads in the stored text (Store.query contains)
log = logging.getLogger(__name__)


def lock(k):
    return file_lock(k.home / "muse" / "mutations.lock")


def path(key):
    return f"{FOLDER}/{hashlib.sha256(str(key).encode()).hexdigest()[:16]}.md"


def _text(value, name, limit, required=True):
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value) > limit or required and not value.strip():
        raise ValueError(f"prepared.{name} must be a string of 1-{limit} characters")
    return redact(value.strip())


def clean(prepared):
    """The validated, redacted fields of one `prepared` result; raises on a malformed one."""
    if not isinstance(prepared, dict) or prepared.get("kind") not in KINDS:
        raise ValueError(f"prepared.kind must be one of {', '.join(KINDS)}")
    out = {"kind": prepared["kind"], "title": _text(prepared.get("title"), "title", TITLE_MAX),
           "body": _text(prepared.get("body"), "body", BODY_MAX),
           "decision_needed": _text(prepared.get("decision_needed"), "decision_needed", DECISION_MAX),
           "commit_boundary": _text(prepared.get("commit_boundary"), "commit_boundary", BOUNDARY_MAX, False),
           "checked_at": _text(prepared.get("checked_at"), "checked_at", CHECKED_MAX, False), "options": []}
    options = prepared.get("options")
    if options is not None:
        if not isinstance(options, list) or not OPTIONS_MIN <= len(options) <= OPTIONS_MAX or not all(isinstance(o, dict) for o in options):
            raise ValueError(f"prepared.options must be a list of {OPTIONS_MIN}-{OPTIONS_MAX} options")
        out["options"] = [{"label": _text(o.get("label"), "options.label", LABEL_MAX),
                           "verification": _text(o.get("verification"), "options.verification", VERIFICATION_MAX)} for o in options]
    return out


def render(p):
    options = "".join(f"- {o['label']}: {o['verification']}\n" for o in p["options"])
    return "".join((f"# {p['title']}\n\n{p['body']}\n",
                    f"\n## Options\n{options}" if options else "",
                    f"\n## Decision needed\n{p['decision_needed']}\n",
                    f"\n## Not done\n{p['commit_boundary'] or NOTHING_DONE}\n",
                    f"\nChecked: {p['checked_at']}\n" if p["checked_at"] else "")).encode("utf-8")


def read(home, rel):
    try:
        return Files(home).read(rel)
    except FileNotFoundError:
        return None


def intact(home, meta):
    """The file is still the one written for the notice."""
    try:
        raw = read(home, meta["path"])
    except (OSError, DomainError):
        return False
    return raw is not None and revision(raw) == meta.get("sha256")


def draft(k, key, prepared, *, now, **notice):
    """notifier.draft with the prepared file attached. A notice that already exists for this event keeps its own file,
    a delivered file is never written over, and whatever was on disk stays when no new notice will go out."""
    fields, rel, files = clean(prepared), path(key), Files(k.home)
    with lock(k):
        if notifier.known(k.store, key, now) or k.store.query("notice", natural_key=key, state=PENDING, limit=1):
            return notifier.draft(k, now=now, **notice)
        told = k.store.query("notice", natural_key=key)
        if any(e["state"] not in ENDED and (e["payload"].get("artifact") or {}).get("path") == rel for e in told):
            rel = path(f"{key}\n{now}")  # this event came back: the delivered file keeps its own path
        before, raw = read(k.home, rel), render(fields)
        files.replace(rel, raw, "absent" if before is None else revision(before))
        meta = {"kind": fields["kind"], "path": rel, "created": now, "sha256": revision(raw), "bytes": len(raw), "state": "attached"}
        e = None
        try:
            e = notifier.draft(k, now=now, attachment=rel, artifact=meta, **notice)
        finally:
            made = e is not None and (e["payload"].get("artifact") or {}).get("path") == rel
            if not made or not e.get("existing") and e["state"] == "withdrawn":  # no notice, or a gate dropped it
                if before is None:
                    files.unlink(rel, meta["sha256"])
                else:
                    files.replace(rel, before, meta["sha256"])
    return e


def sweep(k, now):
    """Tick step: remove the files of notices that ended without being sent, unless a later notice shares the path."""
    def attached(state):
        return [e for e in k.store.query("notice", state=state, contains=HELD) if (e["payload"].get("artifact") or {}).get("state") == "attached"]

    if not attached(ENDED):
        return 0
    with lock(k):
        keep = {e["payload"]["artifact"]["path"] for e in k.store.query("notice", contains=HELD) if e["state"] not in ENDED and e["payload"].get("artifact")}
        rows = attached(ENDED)
        for e in rows:
            meta = e["payload"]["artifact"]
            try:
                raw = None if meta["path"] in keep else read(k.home, meta["path"])
                if raw is not None:
                    Files(k.home).unlink(meta["path"], revision(raw))
            except (OSError, DomainError):  # one unsafe or unreadable file must not keep the others; retried next tick
                log.warning("artifact of %s could not be removed", e["id"], exc_info=True)
                continue
            patch(k.store, e["id"], reason="artifact:removed", now=now,
                  payload={"artifact": {**meta, "state": "superseded" if e["state"] == "superseded" else "expired"}})
    return len(rows)


def acted(p):
    """Payload update when the user acts on a notice that brought a file."""
    meta = p.get("artifact")
    return {"artifact": {**meta, "state": "acted_on"}} if meta and meta.get("state") == "attached" else {}


def forget_files(k, notices, now):
    """Delete the prepared files of these notices (a forgotten signal's look-back notices, or a forgotten meeting's), delivered
    ones too. Raises while one cannot be removed, so a forget never reports success with the file still there; forgetting
    again retries."""
    files, stuck = Files(k.home), False
    with lock(k):
        for e in notices:
            meta = (k.store.get(e["id"])["payload"]).get("artifact")
            if not meta:
                continue
            try:
                raw = read(k.home, meta["path"])
                if raw is not None:
                    files.unlink(meta["path"], revision(raw))
            except (OSError, DomainError):
                log.warning("prepared file of %s could not be removed", e["id"], exc_info=True)
                stuck = True
                continue
            patch(k.store, e["id"], reason="forget", now=now, payload={"artifact": None, "attachment": None})
    if stuck:
        raise DomainError("host_unavailable", "forgotten, but a prepared file could not be removed; fix the file and forget again")
