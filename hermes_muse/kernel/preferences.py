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
    values = {**common.DEFAULT_PREFERENCES, **stored}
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
        merged = {**(stored or {}), **changes}
        common.check_preferences({**common.DEFAULT_PREFERENCES, **merged})
        new_body = old_body if body is None else body
        Files(home).replace(REL, common.render(merged, new_body), actual)
        return snapshot(home)
