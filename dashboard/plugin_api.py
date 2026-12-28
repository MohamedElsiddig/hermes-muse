"""Host-authenticated Muse views and settings: Feed, ideas, goals, recent runs, open findings, the last health check,
shared preferences settings (GET /settings), sent notices, commitments, candidate journal, assignments, watches,
sources, interests, annual dates, one notice card (GET /notices/{id}) and narrow writes (PUT /preferences, notice
feedback, a notice card's button, a follow-up's Done/Snooze/Drop/Undo, commitment close/update/forget, open loop update/forget, idea dismiss, learning reset, subscriptions add/update/state/forget, CSV import and export), the merged calendar (GET /calendar), the cached provider and model lists for the background-model pickers (GET /models) the bundled logos and the icons fetched from services' own websites."""

import base64
import importlib.util
import json
import logging
import re
import sqlite3
import sys
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

# Dashboard imports this file independently of the CLI plugin package.
_root = Path(__file__).resolve().parent.parent
_package = "_hermes_muse_views_" + __import__("hashlib").sha256(str(_root).encode()).hexdigest()[:16]
if _package not in sys.modules:
    _spec = importlib.util.spec_from_file_location(_package, _root / "hermes_muse/__init__.py",
                                                   submodule_search_locations=[str(_root / "hermes_muse")])
    sys.modules[_package] = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(sys.modules[_package])
_views = __import__(_package + ".views", fromlist=["Views"])
_host = __import__(_package + ".host.dashboard", fromlist=["home_for"])
_health = __import__(_package + ".health", fromlist=["load"])
_content = __import__(_package + ".content_io", fromlist=["DomainError"])
_surface = __import__(_package + ".surface", fromlist=["PREFERENCES_UI", "check_preferences_changes", "preferences_fields"])
_prefs = __import__(_package + ".kernel.preferences", fromlist=["snapshot", "update"])
_fence = __import__(_package + ".kernel.fence", fromlist=["catalog"])
_install = __import__(_package + ".install", fromlist=["migrating"])
_records = __import__(_package + ".kernel.records", fromlist=["feedback", "forget", "reset_learning"])
_checkins = __import__(_package + ".kernel.checkins", fromlist=["request"])
_deck = __import__(_package + ".kernel.deck", fromlist=["ACTIONS", "state"])
_commitments = __import__(_package + ".kernel.commitments", fromlist=["close"])
_followups = __import__(_package + ".kernel.followups", fromlist=["act", "VERBS"])
_cards = __import__(_package + ".kernel.cards", fromlist=["press", "Refused"])
_loops = __import__(_package + ".kernel.loops", fromlist=["close"])
_goals = __import__(_package + ".kernel.goals", fromlist=["cancel_here", "done_here", "reopen_here"])
_notifier = __import__(_package + ".kernel.notifier", fromlist=["category", "CODE_CATEGORIES", "FEEDBACK_VALUES"])
_ops = __import__(_package + ".kernel.ops", fromlist=["wake", "allow_again"])
_brief = __import__(_package + ".kernel.brief", fromlist=["next_brief"])
_subscriptions = __import__(_package + ".kernel.subscriptions", fromlist=["import_csv"])
_calendar_view = __import__(_package + ".kernel.calendar_view", fromlist=["parse_month"])
_logos = __import__(_package + ".logos", fromlist=["PATH"])
_logofetch = __import__(_package + ".kernel.logofetch", fromlist=["read"])
_adapter = __import__(_package + ".host", fromlist=["HostAdapter"])
_kernel_mod = __import__(_package + ".kernel", fromlist=["Kernel"])
router = APIRouter()
log = logging.getLogger(__name__)
NO_STORE = {"Cache-Control": "no-store"}
BODY_LIMIT = 32768
CARD_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
DOMAIN_STATUS = {"invalid_argument": 400, "permission_denied": 403, "revision_conflict": 409,
                 "size_limit": 413, "host_unavailable": 503, "outcome_unknown": 503}


def home(selected_profile=None):
    try:
        return _host.home_for(selected_profile)
    except _host.Unavailable as exc:
        raise HTTPException(404, str(exc)) from exc


def write_home():
    try:
        return _host.home_for(None)
    except _host.Unavailable:
        fail(404, "not_found", "profile is not available")


def fail(status, code, message, field=None, **extra):
    detail = {"code": code, "message": message}
    if field:
        detail["field"] = field
    detail.update(extra)
    raise HTTPException(status_code=status, detail=detail, headers=NO_STORE)


def map_domain(exc):
    details = getattr(exc, "details", None) or {}
    status = 404 if exc.code == "not_found" else DOMAIN_STATUS.get(exc.code, 503)
    extra = {k: details[k] for k in ("current_revision",) if k in details}
    fail(status, exc.code, str(exc), field=details.get("field"), **extra)


def read(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except _views.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, "Stored Muse data unavailable; no repair performed") from exc


def authorize(request):
    try:
        _host.require_token(request)
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail,
                            headers={**(exc.headers or {}), **NO_STORE}) from exc


def _project(snap):
    fields = _surface.preferences_fields()
    names = list(fields)
    out = {"revision": snap["revision"],
           "values": {k: snap["values"][k] for k in names if k in snap["values"]},
           "defaults": {k: snap["defaults"][k] for k in names if k in snap["defaults"]},
           "fields": fields, "parseable": snap["parseable"], "valid": snap["valid"]}
    if "error" in snap:
        out["error"] = snap["error"]
    return out


def _is_disconnect(exc):
    return any(c.__name__ == "ClientDisconnect" and c.__module__ == "starlette.requests" for c in type(exc).__mro__)


async def _read_body(request):
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            size = int(declared)
        except ValueError:
            fail(400, "invalid_argument", "content-length must be an integer", field="body")
        if size > BODY_LIMIT:
            fail(413, "size_limit", f"request body is over {BODY_LIMIT} bytes", field="body")
    chunks, total = [], 0
    try:
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > BODY_LIMIT:
                fail(413, "size_limit", f"request body is over {BODY_LIMIT} bytes", field="body")
            chunks.append(chunk)
    except HTTPException:
        raise
    except Exception as exc:
        if _is_disconnect(exc):
            fail(400, "invalid_argument", "request body was interrupted", field="body")
        raise
    return b"".join(chunks)


def _kernel_for(home_dir):
    try:
        return _kernel_mod.Kernel(home_dir)
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")


def _kernel_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except _content.DomainError as exc:
        map_domain(exc)
    except ValueError as exc:
        fail(409, "conflict", str(exc))
    except KeyError as exc:
        fail(404, "not_found", str(exc.args[0] if exc.args else exc))
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")


def _query_limit(value):
    if value is None:
        return 25
    if not isinstance(value, str) or len(value) > 10 or not value.isascii() or not value.isdigit():
        fail(400, "invalid_argument", "limit must be an integer from 1 to 100", field="limit")
    try:
        number = int(value)
    except ValueError:
        fail(400, "invalid_argument", "limit must be an integer from 1 to 100", field="limit")
    if not 1 <= number <= 100:
        fail(400, "invalid_argument", "limit must be an integer from 1 to 100", field="limit")
    return number


def _query_cursor(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 10 or not value.isascii() or not value.isdigit():
        fail(400, "invalid_argument", "cursor must be a non-negative integer offset", field="cursor")
    try:
        int(value)
    except ValueError:
        fail(400, "invalid_argument", "cursor must be a non-negative integer offset", field="cursor")
    return value


def _json_object(raw):
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        fail(400, "invalid_argument", "body must be a JSON object", field="body")
    if not isinstance(body, dict):
        fail(400, "invalid_argument", "body must be a JSON object", field="body")
    return body


def _one_field(raw, name, allowed):
    body = _json_object(raw)
    for key in body:
        if key != name:
            fail(400, "invalid_argument", f"{key} is not accepted here; only {name}", field=key)
    if name not in body:
        fail(400, "invalid_argument", f"{name} is required", field=name)
    value = body[name]
    if not isinstance(value, str) or value not in allowed:
        fail(400, "invalid_argument", f"{name} must be one of {', '.join(allowed)}", field=name)
    return value


def _require_empty(raw):
    if raw.strip():
        fail(400, "invalid_argument", "body must be empty", field="body")


def _write_prelude(request):
    """Auth, ?profile= scope, migration marker and existing state-v2.db; never creates the Store."""
    authorize(request)
    if "selected_profile" in request.query_params:
        fail(400, "invalid_argument", "writes address one profile with ?profile=; selected_profile is not accepted",
             field="selected_profile")
    home_dir = write_home()
    try:
        migrating = _install.migrating(home_dir)
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    if migrating:
        fail(503, "host_unavailable", "Muse is installing or upgrading; try again in a minute")
    if not (Path(home_dir) / "muse" / "state-v2.db").is_file():
        fail(404, "not_found", "Muse data not available")
    return home_dir


def _notice_feedback_action(home_dir, entity_id, value):
    k = _kernel_for(home_dir)
    e = _kernel_call(lambda: k.store.get(entity_id))
    if e is None or e["kind"] != "notice":
        fail(404, "not_found", f"unknown notice {entity_id!r}")
    if e["state"] != "sent":
        fail(409, "conflict", f"notice is {e['state']}, not sent")
    if _notifier.category(e["payload"]) in _notifier.CODE_CATEGORIES:
        fail(409, "conflict", "this notice cannot be rated")
    old = e["payload"].get("feedback")
    if isinstance(old, dict) and old.get("value") == value:
        return JSONResponse({"result": "unchanged", "id": entity_id, "value": value}, headers=NO_STORE)
    _kernel_call(_records.feedback, k, e, value, now=time.time())
    return JSONResponse({"result": "recorded", "id": entity_id, "value": value}, headers=NO_STORE)


def _card_id(value):
    if not CARD_ID.fullmatch(value):
        fail(404, "not_found", "no such notice")
    return value


def _notice_answer_action(home_dir, card, body):
    k = _kernel_for(home_dir)
    try:
        result = _cards.press(k, card, now=time.time(), **body)
    except PermissionError as exc:
        fail(403, "permission_denied", str(exc))
    except _cards.Refused as exc:
        fail(409, "conflict", str(exc))
    except _content.DomainError as exc:
        map_domain(exc)
    except KeyError as exc:
        fail(404, "not_found", str(exc.args[0] if exc.args else exc))
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return JSONResponse(result, headers=NO_STORE)
def _notice_card_action(home_dir, entity_id, action):
    k, now = _kernel_for(home_dir), time.time()
    result = _kernel_call(_deck.ACTIONS[action], k, entity_id, now)
    state = _deck.state(k.store.get(entity_id), now)
    return JSONResponse({"result": result["result"], "id": entity_id, "state": state}, headers=NO_STORE)


def _commitment_close_action(home_dir, entity_id, state):
    k = _kernel_for(home_dir)
    e = _kernel_call(lambda: k.store.get(entity_id))
    if e is None or e["kind"] != "commitment" or e["payload"].get("forgotten"):
        fail(404, "not_found", f"unknown commitment {entity_id!r}")
    unchanged = JSONResponse({"result": "unchanged", "id": entity_id, "state": state}, headers=NO_STORE)
    if e["state"] == state:
        return unchanged
    if e["state"] != "open":
        fail(409, "conflict", f"commitment is {e['state']}, not open")
    try:
        moved = _commitments.close(k, entity_id, state, time.time())
    except (ValueError, KeyError) as exc:
        current = _kernel_call(lambda: k.store.get(entity_id))
        if current is not None and current["state"] == state:
            return unchanged
        fail(409, "conflict", str(exc.args[0] if exc.args else exc))
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    if not moved:
        current = _kernel_call(lambda: k.store.get(entity_id))
        if current is not None and current["state"] == state:
            return unchanged
        fail(409, "conflict", f"commitment is {current['state'] if current else 'missing'}, not open")
    return JSONResponse({"result": "closed", "id": entity_id, "state": state}, headers=NO_STORE)


COMMITMENT_EDIT = ("what", "due_at", "prepare", "repeat", "every_days", "output")


def _commitment_change(body):
    """The edited fields of one commitment; values are checked by commitments.update, only the shape here. due_at is
    epoch seconds and cannot be cleared here (a series or prepare needs it)."""
    if not body:
        fail(400, "invalid_argument", "send at least one of " + ", ".join(COMMITMENT_EDIT), field="body")
    for key in body:
        if key not in COMMITMENT_EDIT:
            fail(400, "invalid_argument", f"{key} is not accepted here; only {', '.join(COMMITMENT_EDIT)}", field=key)
    if "due_at" in body and not (type(body["due_at"]) in (int, float) and 0 <= body["due_at"] < 1e11):
        fail(400, "invalid_argument", "due_at must be epoch seconds", field="due_at")
    for key in ("repeat", "output"):
        if key in body and not isinstance(body[key], str):
            fail(400, "invalid_argument", f"{key} must be a string", field=key)
    return body


def _commitment_update_action(home_dir, entity_id, change):
    k = _kernel_for(home_dir)
    e = _kernel_call(lambda: k.store.get(entity_id))
    if e is None or e["kind"] != "commitment" or e["payload"].get("forgotten"):
        fail(404, "not_found", f"unknown commitment {entity_id!r}")
    if e["state"] != "open":
        fail(409, "conflict", f"commitment is {e['state']}, not open")
    unset = _commitments.UNSET
    try:
        # the host token makes this the user (as PUT /preferences): prepare is taken as typed, timed because the form has a time
        _commitments.update(k, entity_id, what=change.get("what"), due_at=change.get("due_at", unset),
                            timed="due_at" in change, every_days=change.get("every_days"),
                            **{f: change.get(f, unset) for f in ("prepare", "repeat", "output")}, now=time.time())
    except ValueError as exc:
        current = _kernel_call(lambda: k.store.get(entity_id))
        if current is None or current["state"] != "open":
            fail(409, "conflict", f"commitment is {current['state'] if current else 'missing'}, not open")
        message = str(exc)
        field = next((f for f in COMMITMENT_EDIT if message.startswith(f + " ")), "body")
        fail(400, "invalid_argument", message, field=field)
    except KeyError:
        fail(404, "not_found", f"unknown commitment {entity_id!r}")
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return JSONResponse({"result": "updated", "id": entity_id, "state": "open"}, headers=NO_STORE)


def _commitment_forget_action(home_dir, entity_id):
    k = _kernel_for(home_dir)
    e = _kernel_call(lambda: k.store.get(entity_id))
    if e is None or e["kind"] != "commitment":
        fail(404, "not_found", f"unknown commitment {entity_id!r}")
    _kernel_call(_records.forget, k, e, now=time.time())
    return JSONResponse({"result": "forgotten", "id": entity_id}, headers=NO_STORE)


def _goal_action(home_dir, slug, verb, evidence):
    k, now = _kernel_for(home_dir), time.time()
    if verb == "reopen":
        moved = _kernel_call(_goals.reopen_here, k, slug, now)
        return JSONResponse({"result": "reopened" if moved else "unchanged", "id": slug}, headers=NO_STORE)
    until = _kernel_call(_goals.done_here, k, slug, evidence, now) if verb == "done" else _kernel_call(_goals.cancel_here, k, slug, now)
    return JSONResponse({"result": "unchanged" if until is None else "done" if verb == "done" else "cancelled", "id": slug,
                         **({} if until is None else {"undo_until": until})}, headers=NO_STORE)


@router.post("/goals/{id}/cancel")
async def goal_cancel(id: str, request: Request):
    return await _goal_write(request, id, "cancel")


@router.post("/goals/{id}/done")
async def goal_done(id: str, request: Request):
    return await _goal_write(request, id, "done")


@router.post("/goals/{id}/reopen")
async def goal_reopen(id: str, request: Request):
    return await _goal_write(request, id, "reopen")


async def _goal_write(request, slug, verb):
    """Cancel or mark a goal done (with evidence), or undo either within 10 minutes (D47, D48); other status changes stay in chat."""
    try:
        home_dir = _write_prelude(request)
        raw = await _read_body(request)
        evidence = None
        if verb == "done":
            body = _json_object(raw)
            if set(body) - {"evidence"}:
                fail(400, "invalid_argument", "only evidence is accepted here", field=next(iter(set(body) - {"evidence"})))
            evidence = body.get("evidence")
            if not isinstance(evidence, str) or not evidence.strip():
                fail(400, "invalid_argument", _goals.DONE_NEEDS_EVIDENCE, field="evidence")
            if len(evidence.strip()) > 500:
                fail(400, "invalid_argument", "evidence must be 1-500 characters", field="evidence")
        elif raw.strip() and _json_object(raw):
            fail(400, "invalid_argument", "body must be empty or {}", field="body")
        return await run_in_threadpool(_goal_action, home_dir, slug, verb, evidence)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse goal write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the goal change")


def _loop_change(body):
    """One change of an open loop: {state}, {snooze_until}, or {what and/or due_at}; times are epoch seconds."""
    names = set(body)
    if names not in ({"state"}, {"snooze_until"}, {"what"}, {"due_at"}, {"what", "due_at"}):
        fail(400, "invalid_argument", "send state, snooze_until, or what and/or due_at", field="body")
    if "state" in body and body["state"] not in ("open", "resolved", "dropped"):
        fail(400, "invalid_argument", "state must be open, resolved or dropped", field="state")
    for name in names & {"snooze_until", "due_at"}:
        value = body[name]
        if not (type(value) in (int, float) and 0 <= value < 1e11 or name == "due_at" and value is None):
            fail(400, "invalid_argument", f"{name} must be epoch seconds", field=name)
    if "what" in body and not (isinstance(body["what"], str) and 0 < len(body["what"].strip()) <= _loops.WHAT_MAX):
        fail(400, "invalid_argument", f"what must be 1-{_loops.WHAT_MAX} characters", field="what")
    return body


def _loop_action(home_dir, entity_id, change):
    k = _kernel_for(home_dir)
    e = _kernel_call(lambda: k.store.get(entity_id))
    if e is None or e["kind"] != "open_loop" or e["payload"].get("forgotten"):
        fail(404, "not_found", f"unknown open loop {entity_id!r}")
    if change is None:
        _kernel_call(_records.forget, k, e, now=time.time())
        return JSONResponse({"result": "forgotten", "id": entity_id}, headers=NO_STORE)
    now = time.time()
    if change.get("state") == "open":
        _kernel_call(_loops.reopen, k, entity_id, now)
    elif "state" in change:
        _kernel_call(_loops.close, k, entity_id, change["state"], now)
    elif "snooze_until" in change:
        _kernel_call(_loops.snooze, k, entity_id, change["snooze_until"], now)
    else:
        _kernel_call(_loops.edit, k, entity_id, now=now, **change)
    state = _kernel_call(lambda: k.store.get(entity_id))["state"]
    return JSONResponse({"result": "updated", "id": entity_id, "state": state}, headers=NO_STORE)


def _followup_action(home_dir, ref, verb):
    result = _kernel_call(_followups.act, _kernel_for(home_dir), ref, verb, time.time())
    return JSONResponse(result, headers=NO_STORE)


# kind -> (feedback value chat uses, states it can leave, state it ends in)
DISMISS = {"idea": ("stop", ("active", "expired"), "stopped"), "finding": ("not_useful", ("open",), "dismissed")}


def _dismiss_action(home_dir, entity_id, kind):
    value, open_states, final = DISMISS[kind]
    k = _kernel_for(home_dir)
    e = _kernel_call(lambda: k.store.get(entity_id))
    if e is None or e["kind"] != kind:
        fail(404, "not_found", f"unknown {kind} {entity_id!r}")
    unchanged = JSONResponse({"result": "unchanged", "id": entity_id, "state": final}, headers=NO_STORE)
    if e["state"] == final:
        return unchanged
    if e["state"] not in open_states:
        fail(409, "conflict", f"{kind} is {e['state']}, cannot be dismissed")
    try:
        _records.feedback(k, e, value, now=time.time())
    except _content.DomainError as exc:
        map_domain(exc)
    except (ValueError, KeyError) as exc:
        current = _kernel_call(lambda: k.store.get(entity_id))
        if current is not None and current["state"] == final:
            return unchanged
        fail(409, "conflict", str(exc.args[0] if exc.args else exc))
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return JSONResponse({"result": "dismissed", "id": entity_id, "state": final}, headers=NO_STORE)


def _learning_reset_action(home_dir):
    k = _kernel_for(home_dir)
    _kernel_call(_records.reset_learning, k)
    return JSONResponse({"ok": True, "result": "reset"}, headers=NO_STORE)


def _checkin_action(home_dir):
    k = _kernel_for(home_dir)
    return JSONResponse({"ok": True, **_kernel_call(_checkins.request, k, time.time())}, headers=NO_STORE)


@router.post("/checkin")
async def checkin(request: Request):
    try:
        home_dir = _write_prelude(request)
        _require_empty(await _read_body(request))
        return await run_in_threadpool(_checkin_action, home_dir)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse check-in request failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the check-in request")


def _wake_action(home_dir, action):
    k = _kernel_for(home_dir)
    return JSONResponse(_kernel_call(_ops.wake, k, action, time.time()), headers=NO_STORE)


def _allow_again_action(home_dir, topic):
    k = _kernel_for(home_dir)
    return JSONResponse(_kernel_call(_ops.allow_again, k, topic, time.time()), headers=NO_STORE)


async def _ops_write(request, action, field=None):
    """POST handler body: wake (empty body) or a one-field topic write; any failure is a no-store error."""
    try:
        home_dir = _write_prelude(request)
        raw = await _read_body(request)
        if field is None:
            _require_empty(raw)
            return await run_in_threadpool(_wake_action, home_dir, action)
        body = _json_object(raw)
        topic = body.get("topic")
        if set(body) != {"topic"} or not isinstance(topic, str):
            fail(400, "invalid_argument", "body must be {\"topic\": <string>}", field="topic")
        return await run_in_threadpool(_allow_again_action, home_dir, topic)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse ops write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the ops request")


@router.post("/ops/scan")
async def ops_scan(request: Request):
    return await _ops_write(request, "scan")


@router.post("/ops/topics/allow")
async def ops_allow(request: Request):
    return await _ops_write(request, None, "topic")


@router.get("/capabilities")
def capabilities(selected_profile: str | None = None):
    return {"profile": selected_profile or home().name,
            "features": ["feed", "ideas", "goals", "runs", "findings", "why", "health", "settings", "pagination"],
            "writes": ["preferences"]}


def _next_brief(home_dir, snap):
    """Next brief time in the profile's local time, or None when preferences are invalid or unreadable."""
    if not snap.get("parseable") or not snap.get("valid"):
        return None
    try:
        now = _adapter.HostAdapter(home_dir).now()
        return _brief.next_brief(snap["values"], now.timestamp(), now.tzinfo)
    except Exception:
        log.warning("Muse next brief calculation failed", exc_info=True)
        return None


@router.get("/settings")
def settings(selected_profile: str | None = None):
    """Shared read of the profile's effective preferences, projected to the UI-editable fields."""
    home_dir = home(selected_profile)
    try:
        snap = _prefs.snapshot(home_dir)
    except _content.DomainError as exc:
        map_domain(exc)
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return {"profile": selected_profile or Path(home_dir).name,
            "capabilities": {"writes": list(_surface.PREFERENCES_UI)},
            "preferences": _project(snap), "next_brief": _next_brief(home_dir, snap), "fence": {**_fence.catalog(), "refused": _views.Views(home_dir).fence_refused(),
                      # the reads a `checks` entry may name (F11): what the patrol may use under the saved preferences
                      "reads": sorted(_fence.reads(snap["values"])) if snap.get("valid") else []}}


@router.get("/models")
def models(request: Request):
    """Cached provider and model lists for ?profile=; token-gated, never touches the Store or the config."""
    authorize(request)
    if "selected_profile" in request.query_params:
        fail(400, "invalid_argument", "this route addresses one profile with ?profile=; selected_profile is not accepted",
             field="selected_profile")
    home = write_home()
    try:
        found = _host.model_options(home)
    except Exception as exc:  # Hermes failure or over budget: the page retries once, then falls back to free text
        log.warning("Muse model list unavailable: %s: %s", type(exc).__name__, str(exc)[:200])
        return JSONResponse({"available": False, "providers": [], "main": None}, headers=NO_STORE)
    return JSONResponse({"available": True, **found}, headers=NO_STORE)


@router.put("/preferences")
async def put_preferences(request: Request):
    """One narrow write: validated structured preference keys for the selected ?profile=."""
    try:
        return await _put_preferences(request)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse preferences write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the preference change")


async def _put_preferences(request: Request):
    authorize(request)
    if "selected_profile" in request.query_params:
        fail(400, "invalid_argument", "writes address one profile with ?profile=; selected_profile is not accepted",
             field="selected_profile")
    home_dir = write_home()
    try:
        migrating = _install.migrating(home_dir)
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    if migrating:
        fail(503, "host_unavailable", "Muse is installing or upgrading; try again in a minute")
    raw = await _read_body(request)
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        fail(400, "invalid_argument", "body must be a JSON object", field="body")
    if not isinstance(body, dict):
        fail(400, "invalid_argument", "body must be a JSON object", field="body")
    body = dict(body)
    revision_expected = body.pop("expected_revision", None)
    if not isinstance(revision_expected, str) or not revision_expected:
        fail(400, "invalid_argument", "expected_revision is required", field="expected_revision")
    try:
        changes = _surface.check_preferences_changes(body)
    except _content.DomainError as exc:
        map_domain(exc)
    try:
        snap = await run_in_threadpool(_prefs.update, home_dir, changes, expected_revision=revision_expected)
    except _content.DomainError as exc:
        map_domain(exc)
    except ValueError as exc:
        fail(409, "invalid_metadata", str(exc))
    except KeyError as exc:
        fail(404, "not_found", str(exc.args[0] if exc.args else exc))
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return JSONResponse({"preferences": _project(snap), "next_brief": _next_brief(home_dir, snap)}, headers=NO_STORE)


@router.get("/notices")
def notices(selected_profile: str | None = None, cursor: str | None = None, limit: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).notices, cursor=cursor_v, limit=limit_n)


@router.get("/notices/{id}")
def notice(id: str, selected_profile: str | None = None):
    card = _card_id(id)
    return JSONResponse(read(_views.Views(home(selected_profile)).notice, card), headers=NO_STORE)


@router.post("/notices/{id}/answer")
async def notice_answer(id: str, request: Request):
    try:
        return await _notice_answer(request, id)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse notice card write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the notice card")


async def _notice_answer(request: Request, card):
    home_dir = _write_prelude(request)
    body = _json_object(await _read_body(request))
    for key, value in body.items():
        if key not in ("action", "choice", "note"):
            fail(400, "invalid_argument", f"{key} is not accepted here; only action, choice and note", field=key)
        if not isinstance(value, str):
            fail(400, "invalid_argument", f"{key} must be a string", field=key)
    return await run_in_threadpool(_notice_answer_action, home_dir, _card_id(card), body)


@router.get("/commitments")
def commitments(selected_profile: str | None = None, state: str | None = None, cursor: str | None = None,
                limit: str | None = None):
    home_dir = home(selected_profile)
    state_v = "open" if state is None else state
    if state_v not in ("open", "all"):
        fail(400, "invalid_argument", "state must be open or all", field="state")
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).commitments, state=state_v, cursor=cursor_v, limit=limit_n)


@router.get("/followups")
def followups(selected_profile: str | None = None, cursor: str | None = None, limit: str | None = None):
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home(selected_profile)).followups, cursor=cursor_v, limit=limit_n)


@router.get("/loops")
def open_loops(selected_profile: str | None = None, state: str | None = None, cursor: str | None = None,
               limit: str | None = None):
    home_dir = home(selected_profile)
    state_v = "open" if state is None else state
    if state_v not in ("open", "all"):
        fail(400, "invalid_argument", "state must be open or all", field="state")
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).loops, state=state_v, cursor=cursor_v, limit=limit_n)


@router.get("/candidates")
def candidates(selected_profile: str | None = None, query: str | None = None, cursor: str | None = None,
               limit: str | None = None):
    home_dir = home(selected_profile)
    if query is not None and len(query) > 200:
        fail(400, "invalid_argument", "query must be at most 200 characters", field="query")
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).candidates, query=query, cursor=cursor_v, limit=limit_n)


@router.get("/assignments")
def assignments(selected_profile: str | None = None, cursor: str | None = None, limit: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).assignments, cursor=cursor_v, limit=limit_n)


@router.get("/watches")
def watches(selected_profile: str | None = None, cursor: str | None = None, limit: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).watches, cursor=cursor_v, limit=limit_n)


@router.get("/sources")
def sources(selected_profile: str | None = None, cursor: str | None = None, limit: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).sources, cursor=cursor_v, limit=limit_n)


@router.get("/interests")
def interests(selected_profile: str | None = None, cursor: str | None = None, limit: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).interests, cursor=cursor_v, limit=limit_n)


@router.get("/annual-dates")
def annual_dates(selected_profile: str | None = None, cursor: str | None = None, limit: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return read(_views.Views(home_dir).annual_dates, cursor=cursor_v, limit=limit_n)


def _subscriptions_import_action(home_dir, csv_text, confirm):
    return JSONResponse(_kernel_call(_subscriptions.import_csv, _kernel_for(home_dir), csv_text, confirm, time.time()), headers=NO_STORE)


@router.post("/subscriptions/import")
async def subscriptions_import(request: Request):
    """Preview (confirm false, writes nothing) or import (confirm true) a CSV of subscriptions; the UI sends the same text twice."""
    try:
        home_dir = _write_prelude(request)
        body = _json_object(await _read_body(request))
        for key in body:
            if key not in ("csv", "confirm"):
                fail(400, "invalid_argument", f"{key} is not accepted here; only csv and confirm", field=key)
        if not isinstance(body.get("csv"), str):
            fail(400, "invalid_argument", "csv must be the file's text", field="csv")
        if type(body.get("confirm")) is not bool:
            fail(400, "invalid_argument", "confirm must be true or false", field="confirm")
        return await run_in_threadpool(_subscriptions_import_action, home_dir, body["csv"], body["confirm"])
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse subscriptions import failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the subscriptions import")


@router.get("/calendar")
def calendar(month: str | None = None, selected_profile: str | None = None):
    """One local month merged: subscription totals and renewals, mail renewals, reminders, annual dates and goal deadlines."""
    if month is not None:
        try:
            _calendar_view.parse_month(month)
        except ValueError as exc:
            fail(400, "invalid_argument", str(exc), field="month")
    return JSONResponse(read(_views.Views(home(selected_profile)).calendar, month), headers=NO_STORE)


@router.get("/spend")
def spend(selected_profile: str | None = None):
    """The Calendar's spend card: monthly equivalent, renewals in the next 30 days with their sum, price changes waiting for a tap."""
    return JSONResponse(read(_views.Views(home(selected_profile)).spend), headers=NO_STORE)


@router.get("/subscriptions")
def subscriptions_list(selected_profile: str | None = None):
    return JSONResponse(read(_views.Views(home(selected_profile)).subscriptions), headers=NO_STORE)


@router.get("/logos/{key}")
def logo(key: str, selected_profile: str | None = None, encoding: str | None = None):
    """A cached service icon (fetched by the tick from the service's own site), as the image; `encoding=base64` gives {type, data} for a page
    that can only read JSON. Reads the file only: no Store, no state-v2.db."""
    found = _logofetch.read(home(selected_profile), key)
    if found is None:
        fail(404, "not_found", "no such logo")
    raw, kind = found
    if encoding == "base64":
        return JSONResponse({"type": kind, "data": base64.b64encode(raw).decode()}, headers=NO_STORE)
    return Response(raw, media_type=kind, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"})


@router.get("/logos.json")
def logos_json():
    """The bundled brand logos (Simple Icons, CC0), aliases and quick picks: static, so the browser may keep them."""
    return Response(_logos.PATH.read_bytes(), media_type="application/json", headers={"Cache-Control": "public, max-age=86400"})


def _subscription_action(home_dir, entity_id, do):
    """Run `do(k, now) -> (row, result)` on a subscription and answer with its code-made facts; a bad field is a 400 naming it."""
    k, now = _kernel_for(home_dir), time.time()
    try:
        e, result = do(k, now)
    except _subscriptions.FieldError as exc:
        fail(400, "invalid_argument", str(exc), field=exc.field)
    except ValueError as exc:
        fail(409, "conflict", str(exc))
    except KeyError:
        fail(404, "not_found", f"unknown subscription {entity_id!r}")
    except _content.DomainError as exc:
        map_domain(exc)
    except (OSError, sqlite3.Error):
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return JSONResponse({"result": result, "id": e["id"], "state": e["state"], "name": e["payload"]["name"],
                         **_subscriptions.facts(e["payload"], _subscriptions.today_of(k, now))}, headers=NO_STORE)


def _subscription_fields(body, required):
    """The subscription fields of a JSON body, checked against the kernel's own list; the kernel validates every value."""
    for key in body:
        if key not in _subscriptions.FIELDS:
            fail(400, "invalid_argument", f"{key} is not a subscription field; fields: {', '.join(_subscriptions.FIELDS)}", field=key)
    if required and not body:
        fail(400, "invalid_argument", "give at least one field to change", field="body")
    return body


async def _subscription_write(request, entity_id, name):
    try:
        home_dir = _write_prelude(request)
        raw = await _read_body(request)
        if name == "forget":
            _require_empty(raw)
            return await run_in_threadpool(_subscription_forget_action, home_dir, entity_id)
        if name == "state":
            state = _one_field(raw, "state", _subscriptions.STATES)
            return await run_in_threadpool(_subscription_action, home_dir, entity_id, lambda k, now: _subscriptions.set_state(k, entity_id, state, now))
        body = _subscription_fields(_json_object(raw), name == "update")
        if name == "create":
            return await run_in_threadpool(_subscription_action, home_dir, None, lambda k, now: _subscriptions.add(k, body, source="dashboard", now=now))
        return await run_in_threadpool(_subscription_action, home_dir, entity_id, lambda k, now: _subscriptions.update(k, entity_id, body, now))
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse subscription write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the subscription change")


def _subscription_forget_action(home_dir, entity_id):
    k = _kernel_for(home_dir)
    e = _kernel_call(lambda: k.store.get(entity_id))
    if e is None or e["kind"] != "subscription" or e["payload"].get("forgotten"):
        fail(404, "not_found", f"unknown subscription {entity_id!r}")
    _kernel_call(_records.forget, k, e, now=time.time())
    return JSONResponse({"result": "forgotten", "id": entity_id}, headers=NO_STORE)


@router.post("/subscriptions")
async def subscription_create(request: Request):
    return await _subscription_write(request, None, "create")


@router.post("/subscriptions/{id}/update")
async def subscription_update(id: str, request: Request):
    return await _subscription_write(request, id, "update")


@router.post("/subscriptions/{id}/state")
async def subscription_state(id: str, request: Request):
    """Pause, cancel or reactivate; reactivating a cancelled one is also the Undo of a cancel (the next renewal moves to the next date)."""
    return await _subscription_write(request, id, "state")


@router.post("/subscriptions/{id}/forget")
async def subscription_forget(id: str, request: Request):
    return await _subscription_write(request, id, "forget")


@router.get("/subscriptions/export.csv")
def subscriptions_export(selected_profile: str | None = None):
    text = read(_views.Views(home(selected_profile)).subscriptions_csv)
    if text is None:
        raise HTTPException(404, "Muse data not available", headers=NO_STORE)
    return Response(text, media_type="text/csv; charset=utf-8", headers={**NO_STORE, "Content-Disposition": 'attachment; filename="muse-subscriptions.csv"'})


@router.post("/notices/{id}/feedback")
async def notice_feedback(id: str, request: Request):
    try:
        return await _notice_feedback(request, id)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse notice feedback write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the notice feedback")


async def _notice_feedback(request: Request, entity_id):
    home_dir = _write_prelude(request)
    value = _one_field(await _read_body(request), "value", _notifier.FEEDBACK_VALUES)
    return await run_in_threadpool(_notice_feedback_action, home_dir, entity_id, value)


@router.post("/notices/{id}/card")
async def notice_card(id: str, request: Request):
    """Hide a Start card or undo that; Start belongs to the user's own chat turn."""
    try:
        home_dir = _write_prelude(request)
        action = _one_field(await _read_body(request), "action", ("hide", "undo"))
        return await run_in_threadpool(_notice_card_action, home_dir, id, action)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse notice card write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the card")


@router.post("/followups/{ref}")
async def followup_act(ref: str, request: Request):
    try:
        home_dir = _write_prelude(request)
        verb = _one_field(await _read_body(request), "verb", _followups.VERBS)
        return await run_in_threadpool(_followup_action, home_dir, ref, verb)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse follow-up write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the follow-up")


@router.post("/commitments/{id}/close")
async def commitment_close(id: str, request: Request):
    try:
        return await _commitment_close(request, id)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse commitment close write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the commitment close")


async def _commitment_close(request: Request, entity_id):
    home_dir = _write_prelude(request)
    state = _one_field(await _read_body(request), "state", ("done", "dropped"))
    return await run_in_threadpool(_commitment_close_action, home_dir, entity_id, state)


@router.post("/commitments/{id}/update")
async def commitment_update(id: str, request: Request):
    try:
        home_dir = _write_prelude(request)
        change = _commitment_change(_json_object(await _read_body(request)))
        return await run_in_threadpool(_commitment_update_action, home_dir, id, change)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse commitment update write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the commitment update")


@router.post("/commitments/{id}/forget")
async def commitment_forget(id: str, request: Request):
    try:
        return await _commitment_forget(request, id)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse commitment forget write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the commitment forget")


async def _commitment_forget(request: Request, entity_id):
    home_dir = _write_prelude(request)
    _require_empty(await _read_body(request))
    return await run_in_threadpool(_commitment_forget_action, home_dir, entity_id)


@router.post("/loops/{id}")
async def loop_change(id: str, request: Request):
    try:
        home_dir = _write_prelude(request)
        change = _loop_change(_json_object(await _read_body(request)))
        return await run_in_threadpool(_loop_action, home_dir, id, change)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse open loop write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the open loop change")


@router.post("/loops/{id}/forget")
async def loop_forget(id: str, request: Request):
    try:
        home_dir = _write_prelude(request)
        _require_empty(await _read_body(request))
        return await run_in_threadpool(_loop_action, home_dir, id, None)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse open loop forget failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the open loop forget")


@router.post("/ideas/{id}/dismiss")
async def idea_dismiss(id: str, request: Request):
    try:
        return await _idea_dismiss(request, id)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse idea dismiss write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the idea dismiss")


@router.post("/findings/{id}/dismiss")
async def finding_dismiss(id: str, request: Request):
    try:
        home_dir = _write_prelude(request)
        _require_empty(await _read_body(request))
        return await run_in_threadpool(_dismiss_action, home_dir, id, "finding")
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse finding dismiss write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the finding dismiss")


async def _idea_dismiss(request: Request, entity_id):
    home_dir = _write_prelude(request)
    _require_empty(await _read_body(request))
    return await run_in_threadpool(_dismiss_action, home_dir, entity_id, "idea")


@router.post("/learning/reset")
async def learning_reset(request: Request):
    try:
        return await _learning_reset(request)
    except HTTPException:
        raise
    except Exception:
        log.warning("Muse learning reset write failed", exc_info=True)
        fail(500, "server_error", "unexpected error handling the learning reset")


async def _learning_reset(request: Request):
    home_dir = _write_prelude(request)
    _require_empty(await _read_body(request))
    return await run_in_threadpool(_learning_reset_action, home_dir)


@router.get("/feed")
def feed(topic: str | None = None, query: str | None = None, cursor: str | None = None,
         limit: int = Query(25, ge=1, le=100), selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).feed, query=query, topic=topic, cursor=cursor, limit=limit)


@router.get("/feed/{object_id}")
def article(object_id: str, offset: int = Query(0, ge=0), length: int = Query(12000, ge=1, le=24000),
            revision: str | None = None, selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).article, "feed", object_id, offset, length, revision)


@router.get("/artifacts/{object_id}")
def artifact(object_id: str, offset: int = Query(0, ge=0), length: int = Query(12000, ge=1, le=12000),
             revision: str | None = None, selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).article, "artifact", object_id, offset, length, revision)


@router.get("/ideas")
def ideas(cursor: str | None = None, limit: int = Query(25, ge=1, le=100), selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).ideas, cursor=cursor, limit=limit)


@router.get("/goals")
def goals(cursor: str | None = None, limit: int = Query(25, ge=1, le=100),
          status: str | None = Query(None, pattern="^(open|closed)$"), selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).goals, status=status, cursor=cursor, limit=limit)


@router.get("/goals/{object_id}")
def goal(object_id: str, offset: int = Query(0, ge=0), length: int = Query(12000, ge=1, le=24000),
         revision: str | None = None, selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).article, "goal", object_id, offset, length, revision)


@router.get("/runs")
def runs(cursor: str | None = None, limit: int = Query(25, ge=1, le=100), selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).runs, cursor=cursor, limit=limit)


@router.get("/findings")
def findings(cursor: str | None = None, limit: int = Query(25, ge=1, le=100), selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).findings, cursor=cursor, limit=limit)


@router.get("/why")
def why_query(packet_id: str, ref: str, selected_profile: str | None = None):
    return JSONResponse(read(_views.Views(home(selected_profile)).why, packet_id=packet_id, ref=ref), headers=NO_STORE)


@router.get("/why/{object_id}")
def why(object_id: str, selected_profile: str | None = None):
    return JSONResponse(read(_views.Views(home(selected_profile)).why, object_id), headers=NO_STORE)


@router.get("/decisions")
def decisions(stage: str | None = None, reason: str | None = None, category: str | None = None,
              days: int = Query(7, ge=1, le=90), cursor: str | None = None, limit: str | None = None,
              selected_profile: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return JSONResponse(read(_views.Views(home_dir).decisions, stage=stage, reason=reason, category=category, days=days,
                             cursor=cursor_v, limit=limit_n), headers=NO_STORE)


@router.get("/checkin/status")
def checkin_status(selected_profile: str | None = None):
    return JSONResponse(read(_views.Views(home(selected_profile)).checkin), headers=NO_STORE)


@router.get("/funnel")
def funnel(days: int = Query(7, ge=1, le=365), selected_profile: str | None = None):
    return JSONResponse(read(_views.Views(home(selected_profile)).funnel, days=days), headers=NO_STORE)


@router.get("/ops")
def ops(selected_profile: str | None = None):
    return JSONResponse(read(_views.Views(home(selected_profile)).ops), headers=NO_STORE)


@router.get("/preview")
def preview(selected_profile: str | None = None):
    return JSONResponse(read(_views.Views(home(selected_profile)).preview), headers=NO_STORE)


@router.get("/activity")
def activity(days: int = Query(7, ge=1, le=90), cursor: str | None = None, limit: str | None = None,
             selected_profile: str | None = None):
    home_dir = home(selected_profile)
    limit_n, cursor_v = _query_limit(limit), _query_cursor(cursor)
    return JSONResponse(read(_views.Views(home_dir).activity, days=days, cursor=cursor_v, limit=limit_n), headers=NO_STORE)


@router.get("/health")
def health(selected_profile: str | None = None):
    """The profile's last muse/health.json as written by the health cron; never runs a check."""
    return _health.load(home(selected_profile)) or {"available": False}


@router.get("/profiles")
def profiles(request: Request):
    _host.require_token(request)
    return _host.profiles()
