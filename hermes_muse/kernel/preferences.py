"""Shared PROACTIVE_PREFERENCES.md route: one snapshot view and one locked header update.

`snapshot` reports the CAS revision, the effective merged values, the defaults, and whether the file is parseable
and valid; an invalid value is shown as-is (never replaced by a default). `update` patches header keys under the
mutation lock, preserving unknown keys and the prose body, and validates the merged header before writing.
"""
from pathlib import Path

from ..content_io import DomainError, Files, revision
from ..locks import file_lock
from . import common

REL = "PROACTIVE_PREFERENCES.md"
UNREADABLE = "PROACTIVE_PREFERENCES.md header is missing or unreadable"


def _lock(home):
    return file_lock(Path(home) / "muse" / "mutations.lock")


def _raw(home):
    try:
        return Files(home).read(REL)
    except FileNotFoundError:
        return None


def snapshot(home):
    """{revision, values, defaults, parseable, valid[, error]} for PROACTIVE_PREFERENCES.md."""
    raw = _raw(home)
    defaults = dict(common.DEFAULT_PREFERENCES)
    if raw is None:
        return {"revision": "absent", "values": dict(defaults), "defaults": defaults,
                "parseable": True, "valid": True}
    current = revision(raw)
    try:
        stored = common.header(raw.decode("utf-8"))
    except UnicodeDecodeError:
        stored = None
    if stored is None:
        return {"revision": current, "values": {}, "defaults": defaults, "parseable": False, "valid": False,
                "error": UNREADABLE}
    values = common.effective(stored)
    try:
        common.check_preferences(values)
    except ValueError as exc:
        return {"revision": current, "values": values, "defaults": defaults, "parseable": True, "valid": False,
                "error": str(exc)}
    return {"revision": current, "values": values, "defaults": defaults, "parseable": True, "valid": True}


def update(home, changes, *, expected_revision, body=None):
    """Merge `changes` into the header (unknown keys preserved), validate, and replace under the mutation lock."""
    if not isinstance(changes, dict):
        raise DomainError("invalid_argument", "changes must be an object", field="changes")
    with _lock(home):
        raw = _raw(home)
        actual = revision(raw) if raw is not None else "absent"
        if actual != expected_revision:
            raise DomainError("revision_conflict", "Preferences changed concurrently; reread and merge current content",
                              current_revision=actual)
        if raw is None:
            stored, old_body = {}, ""
        else:
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            stored = common.header(text) if text is not None else None
            if stored is None:
                raise ValueError("PROACTIVE_PREFERENCES.md header is unreadable; repair it first")
            old_body = text.partition("\n")[2]
        if "brief" in changes:  # the old name of the master switch: the current Dashboard switch still writes it
            changes = {**{n: v for n, v in changes.items() if n != "brief"}, "briefing": changes["brief"]}
        merged = {**(stored or {}), **changes}
        if any(n.startswith("briefing") for n in changes) and any(n in common.LEGACY_BRIEFING for n in merged):
            # the legacy keys end here, so what was only read from them is written out first: nothing changes meaning
            kept = common.effective(stored or {})
            merged = {**{n: v for n, v in kept.items() if n.startswith("briefing")},
                      **{n: v for n, v in merged.items() if n not in common.LEGACY_BRIEFING}}
        prefs = common.check_preferences(common.effective(merged))
        if "checks" in changes:  # a check may only name a read the patrol already has (F11): it never widens the fence
            from . import fence
            allowed = fence.reads(prefs)
            for n, c in enumerate(prefs["checks"]):
                if c["how"] not in allowed:
                    raise ValueError(f"checks[{n}].how {c['how']!r} is not a read the patrol may use; allowed: {', '.join(sorted(allowed)) or 'none'}")
        new_body = old_body if body is None else body
        Files(home).replace(REL, common.render(merged, new_body), actual)
        return snapshot(home)
