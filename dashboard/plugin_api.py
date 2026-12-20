"""Host-authenticated Muse views and settings: Feed, ideas, goals, recent runs, open findings, the last health check,
shared preferences settings (GET /settings) and one narrow preference write (PUT /preferences)."""

import importlib.util
import json
import logging
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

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
_install = __import__(_package + ".install", fromlist=["migrating"])
router = APIRouter()
log = logging.getLogger(__name__)
NO_STORE = {"Cache-Control": "no-store"}
BODY_LIMIT = 32768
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
    except OSError as exc:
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


@router.get("/capabilities")
def capabilities(selected_profile: str | None = None):
    return {"profile": selected_profile or home().name,
            "features": ["feed", "ideas", "goals", "runs", "findings", "why", "health", "settings", "pagination"],
            "writes": ["preferences"]}


@router.get("/settings")
def settings(selected_profile: str | None = None):
    """Shared read of the profile's effective preferences, projected to the UI-editable fields."""
    home_dir = home(selected_profile)
    try:
        snap = _prefs.snapshot(home_dir)
    except _content.DomainError as exc:
        map_domain(exc)
    except OSError:
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return {"profile": selected_profile or Path(home_dir).name,
            "capabilities": {"writes": list(_surface.PREFERENCES_UI)},
            "preferences": _project(snap)}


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
    except OSError:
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
    except OSError:
        fail(503, "host_unavailable", "Stored Muse data unavailable; no repair performed")
    return JSONResponse({"preferences": _project(snap)}, headers=NO_STORE)


@router.get("/feed")
def feed(topic: str | None = None, query: str | None = None, cursor: str | None = None,
         limit: int = Query(25, ge=1, le=100), selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).feed, query=query, topic=topic, cursor=cursor, limit=limit)


@router.get("/feed/{object_id}")
def article(object_id: str, offset: int = Query(0, ge=0), length: int = Query(12000, ge=1, le=24000),
            revision: str | None = None, selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).article, "feed", object_id, offset, length, revision)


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
    return read(_views.Views(home(selected_profile)).why, packet_id=packet_id, ref=ref)


@router.get("/why/{object_id}")
def why(object_id: str, selected_profile: str | None = None):
    return read(_views.Views(home(selected_profile)).why, object_id)


@router.get("/health")
def health(selected_profile: str | None = None):
    """The profile's last muse/health.json as written by the health cron; never runs a check."""
    return _health.load(home(selected_profile)) or {"available": False}


@router.get("/profiles")
def profiles(request: Request):
    _host.require_token(request)
    return _host.profiles()
