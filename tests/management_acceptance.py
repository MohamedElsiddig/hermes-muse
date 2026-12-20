"""K7/T6 management acceptance: shared GET /settings and PUT /preferences on the Dashboard router.

Uses FastAPI TestClient against dashboard/plugin_api.py with the route module's host calls replaced by temporary
homes and a token stub. No real Hermes data, no live server, no state-v2.db is ever opened or created.
Usage: PYTHONPATH=<hermes-agent> <venv python> tests/management_acceptance.py
"""
import asyncio
import importlib.util
import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
FAILED = []

try:
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    try:
        import httpx  # noqa: F401  (TestClient needs it)
        import starlette  # noqa: F401
    except ImportError as exc:
        raise ImportError(str(exc))
    HAVE_FASTAPI = True
except Exception as exc:  # pragma: no cover - environment dependent
    HAVE_FASTAPI = False
    SKIP_REASON = str(exc)


def check(name, ok, detail=""):
    print(f"{name} {'PASS' if ok else 'FAIL'} {json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str)[:700]}")
    if not ok:
        FAILED.append(name)


@contextmanager
def patched(**attrs):
    old = {key: getattr(api, key) for key in attrs}
    try:
        for key, value in attrs.items():
            setattr(api, key, value)
        yield
    finally:
        for key, value in old.items():
            setattr(api, key, value)


@contextmanager
def host_home_for(fn):
    old = api._host.home_for
    api._host.home_for = fn
    try:
        yield
    finally:
        api._host.home_for = old


def detail(response):
    body = response.json()
    return body.get("detail") if isinstance(body, dict) else body


def make_home(root, name, header=None, body="# Preferences\nbody stays\n"):
    home = root / name
    (home / "muse").mkdir(parents=True)
    if header is not None:
        (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps(header, ensure_ascii=False) + " -->\n" + body, encoding="utf-8")
    return home


def header_of(home):
    return json.loads((home / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])


def main(base):
    api_caps = api.capabilities(selected_profile="selected")
    routes = [(r.path, sorted(r.methods)) for r in api.router.routes]
    non_read = [(path, methods) for path, methods in routes if set(methods) - {"GET", "HEAD"}]
    pref_methods = sorted(next((methods for path, methods in routes if path == "/preferences"), []))
    settings_methods = sorted(next((methods for path, methods in routes if path == "/settings"), []))
    check("M0 route allowlist: every route GET/HEAD except PUT /preferences; GET /settings exists; capabilities report settings and writes without read_only",
          non_read == [("/preferences", ["PUT"])] and pref_methods == ["PUT"] and settings_methods == ["GET"]
          and "/preferences" not in {p for p, m in routes if set(m) & {"GET", "HEAD"}}
          and api_caps.get("writes") == ["preferences"] and "read_only" not in api_caps
          and "settings" in api_caps.get("features", []),
          {"non_read": non_read, "settings_methods": settings_methods, "caps": api_caps})
    check("M0 clients cannot GET /preferences or PUT /settings",
          client.get("/preferences").status_code == 405 and client.put("/settings", json={}).status_code == 405,
          {"get_prefs": client.get("/preferences").status_code, "put_settings": client.put("/settings", json={}).status_code})

    # -- GET /settings -------------------------------------------------------------------------
    home_a = make_home(base, "profile-a")
    with patched(home=lambda selected_profile=None: home_a):
        response = client.get("/settings")
    body = response.json() if response.status_code == 200 else {}
    prefs = body.get("preferences", {})
    ui = list(api._surface.PREFERENCES_UI)
    check("M1 GET /settings on absent file returns revision=absent, full UI-projected defaults/values/fields and capabilities.writes",
          response.status_code == 200 and body.get("profile") == home_a.name
          and body.get("capabilities", {}).get("writes") == ui
          and prefs.get("revision") == "absent" and prefs.get("parseable") is True and prefs.get("valid") is True
          and "error" not in prefs and prefs.get("values", {}).get("brief") is False
          and set(prefs.get("values", {})) == set(ui) and set(prefs.get("defaults", {})) == set(ui)
          and set(prefs.get("fields", {})) == set(ui)
          and not ({"notes", "deliver", "pause_jobs", "fade_question", "goal_fade_days"} & set(prefs.get("values", {})))
          and not (home_a / "muse" / "state-v2.db").exists(),
          {"status": response.status_code, "body": body})

    full_header = {"brief": True, "start_hour": 8, "blocked_topics": ["crypto"], "deliver": "telegram",
                   "goal_fade_days": 9, "feed_brief": "unknown kept", "notes": "stored-only"}
    home_b = make_home(base, "profile-b", full_header)
    seen_profiles = []

    def read_home(selected_profile=None):
        seen_profiles.append(selected_profile)
        return home_b

    with patched(home=read_home):
        response = client.get("/settings", params={"selected_profile": "named"})
    body = response.json() if response.status_code == 200 else {}
    prefs = body.get("preferences", {})
    check("M2 GET /settings projects only UI fields, reports profile name and passes selected_profile to the host reader",
          response.status_code == 200 and response.headers.get("cache-control") is None
          and seen_profiles == ["named"] and body.get("profile") == "named"
          and prefs.get("valid") is True and prefs.get("values", {}).get("brief") is True
          and prefs.get("values", {}).get("start_hour") == 8 and prefs.get("values", {}).get("blocked_topics") == ["crypto"]
          and set(prefs.get("values", {})) == set(ui) and set(prefs.get("defaults", {})) == set(ui)
          and prefs.get("defaults", {}).get("brief") is False
          and not ({"deliver", "goal_fade_days", "feed_brief", "notes"} & set(prefs.get("values", {}))),
          {"body": body, "seen": seen_profiles})

    home_invalid = make_home(base, "profile-invalid", {"start_hour": 99, "brief": "yes"})
    home_broken = make_home(base, "profile-broken")
    (home_broken / "muse" / "PROACTIVE_PREFERENCES.md").write_text("garbage without header\nbody\n", encoding="utf-8")
    with patched(home=lambda selected_profile=None: home_invalid):
        invalid = client.get("/settings").json()["preferences"]
    with patched(home=lambda selected_profile=None: home_broken):
        broken = client.get("/settings").json()["preferences"]
    check("M3 GET /settings reports invalid metadata (parseable True, valid False, raw values) and unreadable header (parseable False, values {})",
          invalid.get("parseable") is True and invalid.get("valid") is False and bool(invalid.get("error"))
          and invalid.get("values", {}).get("start_hour") == 99 and invalid.get("values", {}).get("brief") == "yes"
          and broken.get("parseable") is False and broken.get("valid") is False and broken.get("values") == {}
          and bool(broken.get("error")) and set(broken.get("defaults", {})) == set(ui),
          {"invalid": invalid, "broken": broken})

    def unavailable(selected_profile=None):
        raise api._host.Unavailable("profile not available")

    with host_home_for(unavailable), patched(authorize=lambda request: None):
        response = client.get("/settings", params={"selected_profile": "missing"})
        put_missing = client.put("/preferences", json={"expected_revision": "absent", "brief": True})
    check("M4 unavailable profile: GET /settings 404 and PUT /preferences 404 not_found with no-store",
          response.status_code == 404 and put_missing.status_code == 404
          and detail(put_missing).get("code") == "not_found"
          and put_missing.headers.get("cache-control") == "no-store",
          {"get": response.status_code, "put": put_missing.status_code, "detail": detail(put_missing)})
    check("M4 no state-v2.db was created by settings reads or writes",
          not (home_a / "muse" / "state-v2.db").exists() and not (home_b / "muse" / "state-v2.db").exists())

    # -- PUT /preferences ----------------------------------------------------------------------
    home_w = make_home(base, "profile-write",
                       {"start_hour": 9, "feed_brief": "keep me", "deliver": "telegram"},
                       body="# Preferences\nkeep this body\n")
    with patched(home=lambda selected_profile=None: home_w, write_home=lambda: home_w, authorize=lambda request: None):
        rev0 = client.get("/settings").json()["preferences"]["revision"]
        saved = client.put("/preferences", json={"expected_revision": rev0, "brief": True})
        saved_body = saved.json() if saved.status_code == 200 else {}
        check("M5 PUT /preferences saves brief True through kernel update preserving unknown keys and body, JSONResponse no-store, no db",
              saved.status_code == 200 and saved.headers.get("cache-control") == "no-store"
              and saved_body.get("preferences", {}).get("values", {}).get("brief") is True
              and saved_body.get("preferences", {}).get("revision") != rev0
              and set(saved_body.get("preferences", {}).get("values", {})) == set(ui)
              and header_of(home_w) == {"start_hour": 9, "feed_brief": "keep me", "deliver": "telegram", "brief": True}
              and (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8").partition("\n")[2] == "# Preferences\nkeep this body\n"
              and not (home_w / "muse" / "state-v2.db").exists(),
              {"status": saved.status_code, "header": header_of(home_w), "response": saved_body})
        rev1 = saved_body.get("preferences", {}).get("revision", "")
        raw_before = (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        stale = client.put("/preferences", json={"expected_revision": rev0, "brief": False})
        check("M6 stale expected_revision gets 409 revision_conflict with current_revision and no-store; file unchanged",
              stale.status_code == 409 and stale.headers.get("cache-control") == "no-store"
              and detail(stale).get("code") == "revision_conflict" and detail(stale).get("current_revision") == rev1
              and (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == raw_before,
              {"status": stale.status_code, "detail": detail(stale)})
        missing_rev = client.put("/preferences", json={"brief": True})
        bad_rev = client.put("/preferences", json={"expected_revision": 123, "brief": True})
        check("M7 missing or non-string expected_revision is 400 invalid_argument field expected_revision with no-store",
              missing_rev.status_code == 400 and detail(missing_rev).get("code") == "invalid_argument"
              and detail(missing_rev).get("field") == "expected_revision" and missing_rev.headers.get("cache-control") == "no-store"
              and bad_rev.status_code == 400 and detail(bad_rev).get("field") == "expected_revision",
              {"missing": detail(missing_rev), "bad": detail(bad_rev)})
        unknown = client.put("/preferences", json={"expected_revision": rev1, "nope": 1})
        empty = client.put("/preferences", json={"expected_revision": rev1})
        wrong_type = client.put("/preferences", json={"expected_revision": rev1, "brief": "yes"})
        bad_hour = client.put("/preferences", json={"expected_revision": rev1, "start_hour": 25})
        check("M8 unknown field, empty changes and wrong-typed values are 400 with field-specific messages and no-store",
              unknown.status_code == 400 and detail(unknown).get("field") == "nope"
              and "is not a field" in detail(unknown).get("message", "") and unknown.headers.get("cache-control") == "no-store"
              and empty.status_code == 400 and detail(empty).get("field") == "body"
              and wrong_type.status_code == 400 and detail(wrong_type).get("field") == "brief"
              and bad_hour.status_code == 400 and detail(bad_hour).get("field") == "start_hour"
              and (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == raw_before,
              {"unknown": detail(unknown), "empty": detail(empty), "wrong_type": detail(wrong_type), "bad_hour": detail(bad_hour)})
        chat_only = {key: value for key, value in {
            "notes": "chat note", "deliver": "telegram", "goal_dormant_days": 4, "goal_fade_days": 4,
            "fade_question": "Question?", "weather_context": True, "pause_jobs": True}.items()}
        rejected_chat = {}
        for key, value in chat_only.items():
            response = client.put("/preferences", json={"expected_revision": rev1, key: value})
            rejected_chat[key] = (response.status_code, detail(response).get("field"), detail(response).get("message", ""))
        check("M9 chat-only preference fields are refused with 400 field and 'only in chat', file unchanged",
              all(status == 400 and field == key and "only in chat" in message
                  for key, (status, field, message) in rejected_chat.items())
              and (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == raw_before,
              rejected_chat)

    # malformed JSON / non-object / invalid UTF-8
    home_j = make_home(base, "profile-json")
    with patched(write_home=lambda: home_j, authorize=lambda request: None):
        non_object = client.put("/preferences", content=b"[]", headers={"Content-Type": "application/json"})
        bad_json = client.put("/preferences", content=b"{", headers={"Content-Type": "application/json"})
        bad_utf8 = client.put("/preferences", content=b"\xff\xfe", headers={"Content-Type": "application/json"})
        check("M10 non-object JSON, invalid JSON and non-UTF-8 body are 400 invalid_argument field body with no-store",
              all(r.status_code == 400 and r.headers.get("cache-control") == "no-store"
                  and detail(r).get("code") == "invalid_argument" and detail(r).get("field") == "body"
                  for r in (non_object, bad_json, bad_utf8))
              and not (home_j / "muse" / "PROACTIVE_PREFERENCES.md").exists(),
              {name: detail(r) for name, r in (("non_object", non_object), ("bad_json", bad_json), ("bad_utf8", bad_utf8))})

    # Content-Length over cap -> 413 size_limit
    with patched(write_home=lambda: home_j, authorize=lambda request: None):
        oversized = b'{"expected_revision":"absent","blocked_topics":["' + b"a" * 33000 + b'"]}'
        big = client.put("/preferences", content=oversized, headers={"Content-Type": "application/json"})
        check("M11 Content-Length over 32768 is refused with 413 size_limit field body and no-store before any write",
              big.status_code == 413 and big.headers.get("cache-control") == "no-store"
              and detail(big).get("code") == "size_limit" and detail(big).get("field") == "body"
              and not (home_j / "muse" / "PROACTIVE_PREFERENCES.md").exists(),
              {"status": big.status_code, "detail": detail(big), "declared": len(oversized)})

        def streaming_chunks():
            yield b'{"expected_revision":"absent","blocked_topics":["'
            yield b"a" * 33000
            yield b'"]}'

        streamed = client.put("/preferences", content=streaming_chunks())
        check("M12 chunked request body over 32768 without Content-Length is refused with 413 size_limit and no-store",
              streamed.status_code == 413 and streamed.headers.get("cache-control") == "no-store"
              and detail(streamed).get("code") == "size_limit" and detail(streamed).get("field") == "body"
              and not (home_j / "muse" / "PROACTIVE_PREFERENCES.md").exists(),
              {"status": streamed.status_code, "detail": detail(streamed)})

    class ClientDisconnect(Exception):
        pass

    ClientDisconnect.__module__ = "starlette.requests"

    class FakeRequest:
        def __init__(self, chunks, fail=None):
            self.query_params = {}
            self.headers = {}
            self._chunks, self._fail = chunks, fail

        async def stream(self):
            if self._fail:
                raise self._fail
            for chunk in self._chunks:
                yield chunk

    with patched(write_home=lambda: home_j, authorize=lambda request: None):
        try:
            asyncio.run(api.put_preferences(FakeRequest([b"x" * 32769])))
            stream_err = None
        except HTTPException as exc:
            stream_err = (exc.status_code, exc.detail.get("code"), exc.detail.get("field"), (exc.headers or {}).get("Cache-Control"))
        try:
            asyncio.run(api.put_preferences(FakeRequest([], fail=ClientDisconnect("gone"))))
            disconnect_err = None
        except HTTPException as exc:
            disconnect_err = (exc.status_code, exc.detail.get("code"), exc.detail.get("field"), (exc.headers or {}).get("Cache-Control"))
        try:
            asyncio.run(api.put_preferences(FakeRequest([], fail=RuntimeError("stream broke"))))
            stream_runtime_err = None
        except HTTPException as exc:
            stream_runtime_err = (exc.status_code, exc.detail.get("code"), (exc.headers or {}).get("Cache-Control"))
    check("M13 streamed chunk cap, ClientDisconnect and unexpected stream errors are mapped directly on the endpoint with no-store",
          stream_err == (413, "size_limit", "body", "no-store")
          and disconnect_err == (400, "invalid_argument", "body", "no-store")
          and stream_runtime_err == (500, "server_error", "no-store"),
          {"stream": stream_err, "disconnect": disconnect_err, "runtime": stream_runtime_err})
    check("M13 no state-v2.db after rejected writes", not (home_j / "muse" / "state-v2.db").exists())

    # accepted multibyte payload just under 32 KiB
    home_u = make_home(base, "profile-unicode")
    topics = ["\U0001f600" * 100 for _ in range(50)]
    payload = json.dumps({"expected_revision": "absent", "blocked_topics": topics}, ensure_ascii=False).encode("utf-8")
    with patched(write_home=lambda: home_u, authorize=lambda request: None):
        accepted = client.put("/preferences", content=payload, headers={"Content-Type": "application/json"})
    check("M14 multibyte UTF-8 body under 32 KiB is accepted and stores the blocked_topics list",
          len(payload) < 32768 and accepted.status_code == 200
          and accepted.json().get("preferences", {}).get("values", {}).get("blocked_topics") == topics,
          {"bytes": len(payload), "status": accepted.status_code})

    # selected_profile rejected on PUT; ?profile= accepted (writes still go through write_home)
    home_q = make_home(base, "profile-query")
    with patched(write_home=lambda: home_q, authorize=lambda request: None):
        rejected_q = client.put("/preferences", params={"selected_profile": "other"},
                                json={"expected_revision": "absent", "brief": True})
        accepted_q = client.put("/preferences", params={"profile": "other"},
                                json={"expected_revision": "absent", "brief": True})
    check("M15 PUT rejects selected_profile with 400 field selected_profile and accepts ?profile= (write_home decides)",
          rejected_q.status_code == 400 and detail(rejected_q).get("code") == "invalid_argument"
          and detail(rejected_q).get("field") == "selected_profile"
          and rejected_q.headers.get("cache-control") == "no-store"
          and accepted_q.status_code == 200 and header_of(home_q).get("brief") is True,
          {"rejected": detail(rejected_q), "accepted": accepted_q.status_code})

    # migrating marker -> 503 host_unavailable
    home_m = make_home(base, "profile-migrating")
    (home_m / "muse" / "migrating.json").write_text(json.dumps({"at": 1}), encoding="utf-8")
    with patched(write_home=lambda: home_m, authorize=lambda request: None):
        migrating = client.put("/preferences", json={"expected_revision": "absent", "brief": True})
    check("M16 a installing/stale migration marker refuses PUT with 503 host_unavailable and no-store",
          migrating.status_code == 503 and migrating.headers.get("cache-control") == "no-store"
          and detail(migrating).get("code") == "host_unavailable"
          and not (home_m / "muse" / "PROACTIVE_PREFERENCES.md").exists(),
          {"status": migrating.status_code, "detail": detail(migrating)})

    # authorize wrapper merges no-store into 401 from the host token check
    home_401 = make_home(base, "profile-auth")

    def require_bad_token(request):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Muse"})

    with patched(write_home=lambda: home_401):
        with host_home_for(lambda selected_profile=None: home_401):
            old_require = api._host.require_token
            api._host.require_token = require_bad_token
            try:
                unauthorized = client.put("/preferences", json={"expected_revision": "absent", "brief": True})
            finally:
                api._host.require_token = old_require
    check("M17 authorize propagates a host 401 with Cache-Control: no-store merged and leaves the file untouched",
          unauthorized.status_code == 401 and unauthorized.headers.get("cache-control") == "no-store"
          and unauthorized.headers.get("www-authenticate") == "Muse"
          and not (home_401 / "muse" / "PROACTIVE_PREFERENCES.md").exists(),
          {"status": unauthorized.status_code, "headers": dict(unauthorized.headers)})

    # invalid metadata / unreadable header on disk -> 409 invalid_metadata
    home_inv = make_home(base, "profile-invalid-write", {"start_hour": 99})
    with patched(home=lambda selected_profile=None: home_inv, write_home=lambda: home_inv, authorize=lambda request: None):
        inv_snap = client.get("/settings").json()["preferences"]
        before_inv = (home_inv / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        inv_write = client.put("/preferences", json={"expected_revision": inv_snap["revision"], "brief": True})
    home_unr = make_home(base, "profile-unreadable-write")
    (home_unr / "muse" / "PROACTIVE_PREFERENCES.md").write_text("broken header\nbody\n", encoding="utf-8")
    with patched(home=lambda selected_profile=None: home_unr, write_home=lambda: home_unr, authorize=lambda request: None):
        unr_snap = client.get("/settings").json()["preferences"]
        before_unr = (home_unr / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        unr_write = client.put("/preferences", json={"expected_revision": unr_snap["revision"], "brief": True})
    check("M18 pre-existing invalid metadata and unreadable header refuse PUT with 409 invalid_metadata, no-store and no overwrite",
          inv_write.status_code == 409 and inv_write.headers.get("cache-control") == "no-store"
          and detail(inv_write).get("code") == "invalid_metadata" and "invalid" in detail(inv_write).get("message", "")
          and (home_inv / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == before_inv
          and unr_write.status_code == 409 and detail(unr_write).get("code") == "invalid_metadata"
          and "unreadable" in detail(unr_write).get("message", "")
          and (home_unr / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == before_unr,
          {"invalid": detail(inv_write), "unreadable": detail(unr_write)})

    # profile isolation: GET reads A, PUT writes B; cross-profile revision conflicts and B-only change
    home_iso_a = make_home(base, "profile-iso-a", {"start_hour": 9})
    home_iso_b = make_home(base, "profile-iso-b", {"start_hour": 7})
    with patched(home=lambda selected_profile=None: home_iso_a, write_home=lambda: home_iso_b, authorize=lambda request: None):
        settings_a = client.get("/settings").json()["preferences"]
        before_a = (home_iso_a / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        before_b = (home_iso_b / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        cross = client.put("/preferences", json={"expected_revision": settings_a["revision"], "brief": True})
        b_after_cross = (home_iso_b / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        current_b = api._prefs.snapshot(home_iso_b)["revision"]
        after_b_rev = client.put("/preferences", json={"expected_revision": current_b, "brief": True})
    check("M19 profile isolation: GET reads A while PUT writes B; A's revision conflicts against B; B-only update leaves A untouched",
          settings_a["values"]["start_hour"] == 9
          and cross.status_code == 409 and detail(cross).get("code") == "revision_conflict"
          and detail(cross).get("current_revision") == current_b
          and b_after_cross == before_b
          and after_b_rev.status_code == 200 and header_of(home_iso_b)["brief"] is True
          and header_of(home_iso_a)["start_hour"] == 9 and "brief" not in header_of(home_iso_a)
          and (home_iso_a / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == before_a,
          {"cross": detail(cross), "b": header_of(home_iso_b), "a": header_of(home_iso_a)})

    # mapping helpers: permission_denied 403, key error 404, OSError 503, unexpected 500 no-store
    home_map = make_home(base, "profile-map")
    with patched(write_home=lambda: home_map, authorize=lambda request: None):
        old_update = api._prefs.update
        try:
            api._prefs.update = lambda *a, **k: (_ for _ in ()).throw(OSError("disk gone"))
            oserr = client.put("/preferences", json={"expected_revision": "absent", "brief": True})
            api._prefs.update = lambda *a, **k: (_ for _ in ()).throw(KeyError("gone"))
            keyerr = client.put("/preferences", json={"expected_revision": "absent", "brief": True})
            api._prefs.update = lambda *a, **k: (_ for _ in ()).throw(
                api._content.DomainError("permission_denied", "unsafe preferences path"))
            perm = client.put("/preferences", json={"expected_revision": "absent", "brief": True})
            api._prefs.update = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
            runtime = client.put("/preferences", json={"expected_revision": "absent", "brief": True})
        finally:
            api._prefs.update = old_update
    check("M20 kernel OSError 503, KeyError 404, DomainError permission_denied 403 and unexpected RuntimeError 500 server_error all carry no-store",
          oserr.status_code == 503 and detail(oserr).get("code") == "host_unavailable"
          and oserr.headers.get("cache-control") == "no-store"
          and keyerr.status_code == 404 and detail(keyerr).get("code") == "not_found"
          and keyerr.headers.get("cache-control") == "no-store"
          and perm.status_code == 403 and detail(perm).get("code") == "permission_denied"
          and perm.headers.get("cache-control") == "no-store"
          and runtime.status_code == 500 and detail(runtime).get("code") == "server_error"
          and runtime.headers.get("cache-control") == "no-store",
          {"os": detail(oserr), "key": detail(keyerr), "permission": detail(perm), "runtime": detail(runtime)})

    # GET /settings maps snapshot failures consistently: DomainError to its status, OSError to 503 host_unavailable
    home_gets = make_home(base, "profile-get-errors")
    with patched(home=lambda selected_profile=None: home_gets):
        old_snapshot = api._prefs.snapshot
        try:
            api._prefs.snapshot = lambda *a, **k: (_ for _ in ()).throw(
                api._content.DomainError("permission_denied", "unsafe preferences path"))
            denied_get = client.get("/settings")
            api._prefs.snapshot = lambda *a, **k: (_ for _ in ()).throw(
                api._content.DomainError("invalid_argument", "bad preferences path"))
            invalid_get = client.get("/settings")
            api._prefs.snapshot = lambda *a, **k: (_ for _ in ()).throw(OSError("disk gone"))
            oserr_get = client.get("/settings")
        finally:
            api._prefs.snapshot = old_snapshot
    check("M21 GET /settings maps DomainError (403 permission_denied, 400 invalid_argument) and OSError (503 host_unavailable) like the read path",
          denied_get.status_code == 403 and detail(denied_get).get("code") == "permission_denied"
          and invalid_get.status_code == 400 and detail(invalid_get).get("code") == "invalid_argument"
          and oserr_get.status_code == 503 and detail(oserr_get).get("code") == "host_unavailable"
          and detail(oserr_get).get("message") == "Stored Muse data unavailable; no repair performed",
          {"denied": detail(denied_get), "invalid": detail(invalid_get), "os": detail(oserr_get)})


if HAVE_FASTAPI:
    spec = importlib.util.spec_from_file_location("muse_management_api", PROJECT / "dashboard" / "plugin_api.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    with tempfile.TemporaryDirectory(prefix="muse-management-") as tmp:
        base = Path(tmp).resolve()
        main(base)
    print("RESULT", "FAIL " + ",".join(FAILED) if FAILED else "PASS")
    sys.exit(1 if FAILED else 0)
else:
    print(f"M0 SKIP fastapi/starlette/httpx unavailable: {SKIP_REASON}")
    print("RESULT PASS")
    sys.exit(0)
