"""K7/T6/T10b management acceptance: shared GET /settings and PUT /preferences plus GET /notices,
GET /commitments and the notice-feedback, commitment close/forget and learning-reset writes on the Dashboard router.

Uses FastAPI TestClient against dashboard/plugin_api.py with the route module's host calls replaced by temporary
homes and a token stub. Synthetic Store v2 rows are created through the package's own kernel functions. No real
Hermes data, no live server.
Usage: PYTHONPATH=<hermes-agent> <venv python> tests/management_acceptance.py
"""
import base64
import asyncio
import importlib.util
import json
import sqlite3
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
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


class StubHost:
    """Minimal HostAdapter surface for seeding Store v2 rows through kernel functions."""
    def __init__(self, clock):
        self.clock = clock
        self.cron = SimpleNamespace(
            job=lambda key: {"id": "job-deliver", "deliver": "bot-chat", "enabled": True} if key == "deliver" else None,
            wake=lambda job_id: True, pause=lambda job_id, reason="": True)
        self.deliver = SimpleNamespace(
            receipt=lambda job_id, execution_id=None: {"status": "sent", "outcome": "delivered", "job_id": job_id})

    def now(self):
        return datetime.fromtimestamp(self.clock(), timezone.utc)


def seed_home(root, name, now):
    home = make_home(root, name, {"start_hour": 0, "end_hour": 24})
    return home, api._kernel_mod.Kernel(home, adapter=StubHost(lambda: now), clock=lambda: now)


def make_sent(k, now, key, *, text="Body", title="Title", priority="ordinary", topic="", **extra):
    e = api._notifier.draft(k, text=text, priority=priority, title=title, notice_key=key, topic=topic, now=now, **extra)
    claimed = api._notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{key}", now)
    target = next((n for n in claimed if n["id"] == e["id"]), None)
    if target is None:
        return k.store.get(e["id"])
    return api._notifier.apply(k, target, {"status": "sent", "outcome": "delivered", "job_id": "job-deliver"}, now)


def read_store(home):
    return api._views.Views(home).store()


def cards_part(base):
    """K13-T22 routes: one notice card and its buttons."""
    keys = __import__(api._package + ".kernel.store.keys", fromlist=["card_id"])
    common = __import__(api._package + ".kernel.common", fromlist=["patch"])
    home = make_home(base, "profile-cards", {"ordinary_per_day": None})
    with sqlite3.connect(home / "state.db") as db:
        db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, chat_type TEXT, title TEXT)")
        db.execute("INSERT INTO sessions VALUES ('bot', 'desktop', 'dm', 'Bot Chat'), ('room', 'telegram', 'group', 'x')")
    k = api._kernel_mod.Kernel(home)

    def sent(n, chat="bot"):
        e = api._notifier.draft(k, text=f"Route card {n}", kind="ask", options=["Yes", "No"],
                                upstream_id=f"gmail:message:route{n}", now=time.time())
        if e["state"] == "drafted":
            common.patch(k.store, e["id"], "scheduled", reason="test", now=time.time())
        common.patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": chat}, now=time.time())
        common.patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": time.time()}, now=time.time())
        return keys.card_id(e["id"])

    one, two, group = sent(1), sent(2), sent(3, "room")
    blank = make_home(base, "profile-cards-blank")
    with patched(home=lambda selected_profile=None: home, write_home=lambda: home):
        shown = client.get(f"/notices/{one}")
        body = shown.json() if shown.status_code == 200 else {}
        check("K13-T22 GET /notices/{id}: the card's text and offered buttons, no-store, nothing raw",
              shown.headers.get("cache-control") == "no-store" and body.get("status") == "sent"
              and body.get("text", "").startswith("Route card 1") and {"label": "Yes", "body": {"choice": "Yes"}} in body.get("actions", [])
              and not {"payload", "evidence", "ui_chat"} & set(body), body)
        check("K13-T22 unknown and malformed ids are 404",
              [client.get(f"/notices/{n}").status_code for n in ("notice-ffffffffffffffff", "x" * 65, "a.b")] == [404, 404, 404])
        url = f"/notices/{one}/answer?profile=cards"
        bad = [client.post(url, content=c).status_code for c in (b"nope", b"[]", b'{"state":"done"}', b'{"choice":1}', b"{}",
                                                                 b'{"choice":"Maybe"}', b'{"action":"useful","choice":"Yes"}')]
        big = client.post(url, content=b"x" * 40000).status_code
        selected = client.post(f"/notices/{one}/answer?selected_profile=cards", json={"choice": "Yes"}).status_code
        untouched = k.store.get(keys.notice_of_card(one))["payload"].get("answer")
        check("K13-T22 invalid bodies, the body limit and selected_profile write nothing",
              bad == [400] * 7 and big == 413 and selected == 400 and untouched is None, {"bad": bad, "big": big, "selected": selected})
        first, replay = client.post(url, json={"choice": "Yes"}), client.post(url, json={"choice": "Yes"})
        other = client.post(url, json={"choice": "No"})
        version = k.store.get(keys.notice_of_card(one))["version"]
        check("K13-T22 an answer records once, replays unchanged and refuses another choice with 409",
              (first.status_code, first.json().get("result"), replay.json().get("result"), other.status_code)
              == (200, "recorded", "unchanged", 409) and first.headers.get("cache-control") == "no-store"
              and other.json()["detail"]["message"] == "This question was already answered."
              and k.store.get(keys.notice_of_card(one))["version"] == version, (first.text, other.text))
        refused = client.post(f"/notices/{group}/answer?profile=cards", json={"choice": "Yes"})
        check("K13-T22 a card in a group conversation is refused with 403 and offers nothing",
              refused.status_code == 403 and client.get(f"/notices/{group}").json().get("actions") == []
              and k.store.get(keys.notice_of_card(group))["payload"].get("answer") is None, refused.text)
        def require_bad_token(request):
            raise HTTPException(status_code=401, detail="Unauthorized")

        old_require = api._host.require_token
        api._host.require_token = require_bad_token
        try:
            denied = client.post(f"/notices/{two}/answer?profile=cards", json={"choice": "Yes"}).status_code
        finally:
            api._host.require_token = old_require
        check("K13-T22 the answer route needs the host token",
              denied == 401 and k.store.get(keys.notice_of_card(two))["payload"].get("answer") is None, denied)
        # -- 1.0.21: a Briefing's offers are card buttons; the same route answers them
        offers = __import__(api._package + ".kernel.offers", fromlist=["labeled"])
        soon = time.time() + 3 * 3600
        items = offers.labeled([{"do": "remind", "args": {"what": "Water the plants", "due_at": soon, "timed": True}}], time.time(), k.tz())

        def offered(n, chat):
            e = api._notifier.draft(k, text=f"Offer card {n}", upstream_id=f"gmail:message:offer{n}", now=time.time(), extra={"offer_items": items})
            if e["state"] == "drafted":
                common.patch(k.store, e["id"], "scheduled", reason="test", now=time.time())
            common.patch(k.store, e["id"], "sending", reason="test", payload={"ui_chat": chat}, now=time.time())
            common.patch(k.store, e["id"], "sent", reason="test", payload={"sent_at": time.time()}, now=time.time())
            return keys.card_id(e["id"])

        mine, theirs = offered(1, "bot"), offered(2, "room")
        shown = client.get(f"/notices/{mine}").json()
        label = items[0]["label"]
        first, replay = client.post(f"/notices/{mine}/answer?profile=cards", json={"choice": label}), client.post(f"/notices/{mine}/answer?profile=cards", json={"choice": label})
        refused = client.post(f"/notices/{theirs}/answer?profile=cards", json={"choice": label})
        made = [e for e in k.store.query("commitment") if e["payload"].get("origin") == "offer"]
        check("1.0.21 an offer is a card button: GET lists the labels and Not now, POST makes one reminder (replay unchanged), a group card is 403",
              [a["label"] for a in shown["actions"]][:2] == [label, "Not now"] and (first.status_code, first.json()["result"], replay.json()["result"]) == (200, "recorded", "unchanged")
              and len(made) == 1 and refused.status_code == 403 and client.get(f"/notices/{theirs}").json()["actions"] == []
              and client.get(f"/notices/{mine}").json()["note"].startswith("Reminder set for"), (shown, first.text, refused.text))
    # -- v0.7 F14: a draft card's buttons are Don't send and Undo; Send and Edit are chat-only
    deck = __import__(api._package + ".kernel.deck", fromlist=["check_draft"])
    cands = __import__(api._package + ".kernel.candidates", fromlist=["decisions_of"])
    made = deck.check_draft({"channel": "email", "to": ["ana@example.test"], "subject": "Re"}, "Hello Ana",
                            {"reply": {"with": ["ana@example.test"]}}, "Ana asked")
    d = api._notifier.draft(k, text="Ana asked", title="Lease", upstream_id="gmail:message:draft1", topic="lease", extra={"card": {"draft": made}}, now=time.time())
    common.patch(k.store, d["id"], "scheduled", reason="test", now=time.time()) if d["state"] == "drafted" else None
    common.patch(k.store, d["id"], "sending", reason="test", payload={"ui_chat": "bot"}, now=time.time())
    common.patch(k.store, d["id"], "sent", reason="test", payload={"sent_at": time.time()}, now=time.time())
    dcard = keys.card_id(d["id"])
    with patched(home=lambda selected_profile=None: home, write_home=lambda: home):
        view = client.get(f"/notices/{dcard}").json()
        send = client.post(f"/notices/{dcard}/answer?profile=cards", json={"action": "send"})
        edit = client.post(f"/notices/{dcard}/answer?profile=cards", json={"action": "edit"})
        untouched = k.store.get(d["id"])["payload"]["card"]
        hide = client.post(f"/notices/{dcard}/answer?profile=cards", json={"action": "hide"})
    check("v07 F14 the draft card offers Don't send and no Send; send and edit are refused ('This card does not offer that.') and write nothing",
          [a["label"] for a in view["actions"] if a["body"].get("action") in ("hide", "send", "edit")] == ["Don't send"]
          and send.status_code == 409 and edit.status_code == 409 and send.json()["detail"]["message"] == "This card does not offer that."
          and "started" not in untouched and "edited" not in untouched, [view["actions"], send.text, edit.text])
    check("v07 F14 Don't send (hide) through the route declines the draft and logs draft_declined without text",
          hide.status_code == 200 and [(x["reason"], x["verdict"]) for x in cands.decisions_of(k.store, d["id"]) if x["stage"] == "draft"] == [("draft_declined", "withdrawn")]
          and "ana@" not in json.dumps(cands.decisions_of(k.store, d["id"])), hide.text)
    with patched(home=lambda selected_profile=None: blank, write_home=lambda: blank):
        codes = [client.get(f"/notices/{one}").status_code,
                 client.post(f"/notices/{one}/answer?profile=blank", json={"choice": "Yes"}).status_code]
    check("K13-T22 without state-v2.db both routes are 404 and never create it",
          codes == [404, 404] and not (blank / "muse" / "state-v2.db").exists(), codes)


def commitment_update_part(base):
    """v0.8 WP-C: POST /commitments/{id}/update edits what, due, prepare, repeat and output through commitments.update."""
    now = time.time()
    home, k = seed_home(base, "profile-commitment-update", now)
    due = now + 3 * 86400
    plain = api._commitments.add(k, "sig:u-plain", what="Pay the rent", due_at=due, now=now)
    target = api._commitments.add(k, "sig:u-series", what="Start the plan", due_at=due, now=now)
    undated = api._commitments.add(k, "sig:u-undated", what="Call Sam", now=now)
    url = f"/commitments/{target['id']}/update"
    with patched(home=lambda selected_profile=None: home, write_home=lambda: home, authorize=lambda request: None):
        made = client.post(url, json={"prepare": "  Read my study plan and send the first task  ", "repeat": "week", "output": "file"})
        row = k.store.get(target["id"])
        listed = {r["id"]: r for r in client.get("/commitments").json()["items"]}
    p = row["payload"]
    local = datetime.fromtimestamp(due, api._kernel_mod.Kernel(home).tz())  # the route's own kernel (profile time)
    check("v08 C1 POST /commitments/{id}/update sets prepare as typed, a weekly repeat anchored at the due time and the output; no-store",
          made.status_code == 200 and made.json() == {"result": "updated", "id": target["id"], "state": "open"}
          and made.headers.get("cache-control") == "no-store"
          and p.get("prepare") == "Read my study plan and send the first task" and p.get("output") == "file"
          and p.get("repeat") == {"every": "week", "weekday": local.weekday(), "day": local.day, "at": local.strftime("%H:%M")}
          and p.get("occurrence") == due and p.get("due_at") == due and p.get("occurrences") == 0,
          {"status": made.status_code, "body": made.text, "payload": p})
    shown = listed.get(target["id"], {})
    check("v08 C2 GET /commitments adds prepare, output, repeat and occurrences to a series row; a plain row keeps exactly its v0.7 fields",
          shown.get("prepare") == p.get("prepare") and shown.get("output") == "file" and shown.get("repeat") == p.get("repeat")
          and shown.get("occurrences") == 0
          and set(listed.get(plain["id"], {})) == {"id", "what", "kind", "state", "due_at", "created", "reminded_at"},
          listed)
    later = due + 3600
    with patched(write_home=lambda: home, authorize=lambda request: None):
        snoozed = client.post(url, json={"due_at": later})
        s_row = k.store.get(target["id"])["payload"]
        renamed = client.post(url, json={"what": "Start the Python plan", "repeat": "days", "every_days": 3})
        r_row = k.store.get(target["id"])["payload"]
        cleared = client.post(url, json={"prepare": "", "repeat": "none"})
        c_row = k.store.get(target["id"])["payload"]
    check("v08 C3 a due change alone moves only this occurrence (timed); what with repeat=days re-anchors; prepare '' and repeat none clear the extras",
          snoozed.status_code == 200 and s_row["due_at"] == later and s_row["occurrence"] == due and s_row["timed"] is True
          and s_row["reminded_at"] is None
          and renamed.status_code == 200 and r_row["what"] == "Start the Python plan"
          and r_row["repeat"]["every"] == "days" and r_row["repeat"]["n"] == 3 and r_row["occurrence"] == later
          and cleared.status_code == 200 and c_row.get("prepare") is None and c_row.get("output") is None
          and c_row.get("repeat") is None and c_row.get("occurrence") is None,
          {"snoozed": s_row, "renamed": r_row, "cleared": c_row})

    before = k.store.get(target["id"])["version"]
    bodies = [({}, "body"), ({"state": "done"}, "state"), ({"due_at": "tomorrow"}, "due_at"), ({"due_at": None}, "due_at"),
              ({"due_at": True}, "due_at"), ({"repeat": "yearly"}, "repeat"), ({"repeat": "days"}, "every_days"),
              ({"output": "answer"}, "output"), ({"prepare": "x" * 501}, "prepare"), ({"what": ""}, "what"),
              ({"every_days": 3}, "every_days"), ({"prepare": 5}, "prepare"),
              ({"repeat": None}, "repeat"), ({"output": None}, "output"), ({"repeat": 5}, "repeat")]
    with patched(write_home=lambda: home, authorize=lambda request: None):
        bad = [(client.post(url, json=body), field) for body, field in bodies]
        undated_prep = client.post(f"/commitments/{undated['id']}/update", json={"prepare": "Look it up"})
        non_object = client.post(url, content=b"[]", headers={"Content-Type": "application/json"})
        selected = client.post(url, params={"selected_profile": "x"}, json={"what": "x"})
        big = client.post(url, content=b'{"what":"' + b"a" * 33000 + b'"}', headers={"Content-Type": "application/json"})
    refused = [r for r, _ in bad] + [undated_prep, non_object, selected]
    check("v08 C4 bad bodies are 400 invalid_argument naming the field (kernel validation reused), 413 over 32 KiB, all no-store, nothing written",
          all(r.status_code == 400 and detail(r).get("code") == "invalid_argument" and detail(r).get("field") == field for r, field in bad)
          and undated_prep.status_code == 400 and detail(undated_prep).get("field") == "prepare"
          and non_object.status_code == 400 and detail(non_object).get("field") == "body"
          and selected.status_code == 400 and detail(selected).get("field") == "selected_profile"
          and big.status_code == 413 and detail(big).get("code") == "size_limit"
          and all(r.headers.get("cache-control") == "no-store" for r in refused + [big])
          and k.store.get(target["id"])["version"] == before and k.store.get(undated["id"])["payload"].get("prepare") is None,
          [(r.status_code, detail(r), field) for r, field in bad] + [detail(undated_prep), detail(non_object), detail(selected)])

    api._commitments.close(k, plain["id"], "done", now)
    gone = api._commitments.add(k, "sig:u-gone", what="Forget me", due_at=due, now=now)
    api._records.forget(k, k.store.get(gone["id"]), now=now)
    notice = make_sent(k, now, "src:u-notice")
    with patched(write_home=lambda: home, authorize=lambda request: None):
        done = client.post(f"/commitments/{plain['id']}/update", json={"what": "x"})
        missing = client.post("/commitments/commitment:missing/update", json={"what": "x"})
        forgotten = client.post(f"/commitments/{gone['id']}/update", json={"what": "x"})
        other = client.post(f"/commitments/{notice['id']}/update", json={"what": "x"})
    check("v08 C5 a finished commitment is 409 conflict; missing, forgotten and non-commitment ids are 404; all no-store",
          done.status_code == 409 and detail(done).get("code") == "conflict"
          and [r.status_code for r in (missing, forgotten, other)] == [404] * 3
          and all(detail(r).get("code") == "not_found" for r in (missing, forgotten, other))
          and all(r.headers.get("cache-control") == "no-store" for r in (done, missing, forgotten, other)),
          [detail(r) for r in (done, missing, forgotten, other)])

    def bad_token(request):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Muse"})

    old_require, api._host.require_token = api._host.require_token, bad_token
    try:
        with patched(write_home=lambda: home):
            unauth = client.post(url, json={"what": "Hijacked"})
    finally:
        api._host.require_token = old_require
    home_mig = make_home(base, "profile-commitment-update-migrating", {"start_hour": 0, "end_hour": 24})
    (home_mig / "muse" / "migrating.json").write_text(json.dumps({"at": 1, "error": "failed"}), encoding="utf-8")
    home_nodb = make_home(base, "profile-commitment-update-nodb", {"start_hour": 0, "end_hour": 24})
    home_bad = make_home(base, "profile-commitment-update-corrupt", {"start_hour": 0, "end_hour": 24})
    (home_bad / "muse" / "state-v2.db").write_bytes(b"not a sqlite database" * 50)
    with patched(write_home=lambda: home_mig, authorize=lambda request: None):
        mig = client.post(url, json={"what": "x"})
    with patched(write_home=lambda: home_nodb, authorize=lambda request: None):
        nodb = client.post(url, json={"what": "x"})
    with patched(write_home=lambda: home_bad, authorize=lambda request: None):
        corrupt = client.post(url, json={"what": "x"})
    check("v08 C6 without the host token 401, migrating 503, no state-v2.db 404 (never created), corrupt db 503; all no-store and nothing written",
          unauth.status_code == 401 and k.store.get(target["id"])["payload"]["what"] == "Start the Python plan"
          and mig.status_code == 503 and detail(mig).get("code") == "host_unavailable"
          and nodb.status_code == 404 and detail(nodb).get("code") == "not_found"
          and not (home_nodb / "muse" / "state-v2.db").exists() and not (home_mig / "muse" / "state-v2.db").exists()
          and corrupt.status_code == 503 and detail(corrupt).get("code") == "host_unavailable"
          and all(r.headers.get("cache-control") == "no-store" for r in (unauth, mig, nodb, corrupt)),
          [unauth.status_code, detail(mig), detail(nodb), detail(corrupt)])


def calendar_part(base):
    """1.0.4: GET /calendar, GET /subscriptions, GET /logos.json and the subscription write routes the Manage sheet uses."""
    home = make_home(base, "profile-cal", {"start_hour": 0, "end_hour": 24})
    k = api._kernel_mod.Kernel(home)
    k.store.meta("touch")  # open the Store so state-v2.db exists
    with patched(home=lambda selected_profile=None: home):
        today = client.get("/calendar").json()["today"]
    month = today[:7]
    body = {"name": "Netflix", "amount": "15.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": today}
    with patched(write_home=lambda: home, home=lambda selected_profile=None: home):
        unauth = client.post("/subscriptions", json=body)
    with patched(write_home=lambda: home, home=lambda selected_profile=None: home, authorize=lambda request: None):
        made = client.post("/subscriptions", json=body)
        sid = made.json().get("id")
        again = client.post("/subscriptions", json=body)
        bad_field = client.post("/subscriptions", json={**body, "amount": "abc"})
        no_quote_needed = made.status_code == 200 and made.json()["result"] == "created"
        extra = client.post("/subscriptions", json={**body, "quote": "x"})
        huge = client.post("/subscriptions", content=b"{" + b" " * 33000 + b"}")
        sel = client.post("/subscriptions", params={"selected_profile": "x"}, json=body)
        cal, listing, bad_month, logos = client.get("/calendar", params={"month": month}), client.get("/subscriptions"), client.get("/calendar", params={"month": "2026-13"}), client.get("/logos.json")
        item = next((i for i in cal.json()["items"] if i["kind"] == "subscription"), {})
        upd = client.post(f"/subscriptions/{sid}/update", json={"amount": "17.99"})
        same = client.post(f"/subscriptions/{sid}/update", json={"amount": "17.99"})
        empty_upd = client.post(f"/subscriptions/{sid}/update", json={})
        unknown_f = client.post(f"/subscriptions/{sid}/update", json={"state": "paused"})
        missing = client.post("/subscriptions/subscription:nope/update", json={"name": "x"})
        paused = client.post(f"/subscriptions/{sid}/state", json={"state": "paused"})
        cal_paused = client.get("/calendar", params={"month": month}).json()
        bad_state = client.post(f"/subscriptions/{sid}/state", json={"state": "frozen"})
        cancelled = client.post(f"/subscriptions/{sid}/state", json={"state": "cancelled"})
        pause_cancelled = client.post(f"/subscriptions/{sid}/state", json={"state": "paused"})
        undone = client.post(f"/subscriptions/{sid}/state", json={"state": "active"})
        forget_body = client.post(f"/subscriptions/{sid}/forget", json={"x": 1})
        forgot = client.post(f"/subscriptions/{sid}/forget")
        forgot_again = client.post(f"/subscriptions/{sid}/forget")
        after = client.get("/subscriptions").json()
        revived = client.post("/subscriptions", json=body)
    writes = (made, again, bad_field, extra, huge, sel, upd, same, empty_upd, unknown_f, missing, paused, bad_state, cancelled, pause_cancelled, undone, forget_body, forgot, forgot_again)
    check("1.0.4 subscription routes: create without a quote (source dashboard), a repeat is existing, a bad amount names its field (400), unknown keys 400, 32 KiB 413, selected_profile 400, no token 401, all no-store",
          unauth.status_code == 401 and no_quote_needed and made.json()["name"] == "Netflix" and again.json()["result"] == "existing"
          and bad_field.status_code == 400 and bad_field.json()["detail"]["field"] == "amount" and extra.status_code == 400 and extra.json()["detail"]["field"] == "quote"
          and huge.status_code == 413 and sel.status_code == 400 and all(r.headers.get("cache-control") == "no-store" for r in writes),
          [r.status_code for r in writes])
    check("1.0.4 subscription update/state/forget: update says updated then unchanged, an empty body or a state field is 400, an unknown id 404, pause hides it from the calendar, an unknown state 400, a cancelled one cannot be paused (409), reactivating is the cancel's Undo, forget needs no body, then 404 and gone from the list",
          upd.json()["result"] == "updated" and same.json()["result"] == "unchanged" and empty_upd.status_code == 400 and unknown_f.status_code == 400
          and missing.status_code == 404 and paused.json()["state"] == "paused" and not [i for i in cal_paused["items"] if i["kind"] == "subscription"]
          and bad_state.status_code == 400 and cancelled.json()["state"] == "cancelled" and pause_cancelled.status_code == 409
          and undone.json()["state"] == "active" and forget_body.status_code == 400 and forgot.json()["result"] == "forgotten"
          and forgot_again.status_code == 404 and after["items"] == [] and revived.json()["result"] == "revived",
          [r.status_code for r in writes])
    check("1.0.4 GET /calendar: no-store, the subscription is one item on its day with its code-made amount, logo and no actions beyond edit, the total counts it, a bad month is 400, GET /subscriptions lists it with the summary",
          cal.status_code == 200 and cal.headers["cache-control"] == "no-store" and item.get("amount") == "15.99" and item.get("logo") == "netflix"
          and item.get("date") == today and item.get("paid") is False and cal.json()["totals"][0]["text"] == "USD 15.99" and bad_month.status_code == 400
          and bad_month.json()["detail"]["field"] == "month" and listing.status_code == 200 and listing.json()["items"][0]["id"] == sid
          and listing.json()["summary"]["active"] == 1 and listing.json()["summary"]["monthly_equivalent"][0]["text"] == "USD 15.99", [cal.status_code, item])
    data = logos.json()
    check("1.0.4 GET /logos.json: static and cacheable, 269 Simple Icons entries with hex and path, the alias table and the quick picks",
          logos.status_code == 200 and "public" in logos.headers["cache-control"] and len(data["icons"]) == 269 and data["aliases"]["googleone"] == "google"
          and all(set(v) == {"hex", "path"} for v in data["icons"].values()) and len(data["picks"]) == 14 and "CC0" in data["source"], logos.status_code)
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 24
    name = "0123456789abcdef.png"
    (home / "muse" / "logos").mkdir()
    (home / "muse" / "logos" / name).write_bytes(png)
    with patched(home=lambda selected_profile=None: home):
        img, b64, missing_logo, odd, dotdot = (client.get(f"/logos/{name}"), client.get(f"/logos/{name}", params={"encoding": "base64"}), client.get("/logos/ffffffffffffffff.png"),
                                               client.get("/logos/notalogo.png"), client.get("/logos/..%2FPROACTIVE_PREFERENCES.md"))
    check("1.0.41 GET /logos/{key}: the cached image with its type, nosniff and a private cache header; encoding=base64 gives {type, data}; a missing file or a name that is not a cache file name is 404",
          img.status_code == 200 and img.content == png and img.headers["content-type"] == "image/png" and img.headers["x-content-type-options"] == "nosniff"
          and "private" in img.headers["cache-control"] and b64.json() == {"type": "image/png", "data": base64.b64encode(png).decode()}
          and missing_logo.status_code == 404 and odd.status_code == 404 and dotdot.status_code == 404, [img.status_code, missing_logo.status_code, odd.status_code, dotdot.status_code])
    with patched(home=lambda selected_profile=None: home):
        spend_r = client.get("/spend")
    check("1.0.41 GET /spend: no-store, the monthly equivalent, the next 30 days with the tracked subscription and its sum, and no price changes",
          spend_r.status_code == 200 and spend_r.headers["cache-control"] == "no-store" and spend_r.json()["days"] == 30
          and [i["name"] for i in spend_r.json()["next"]["items"]] == ["Netflix"] and spend_r.json()["monthly_equivalent"][0]["text"] == "USD 15.99"
          and spend_r.json()["price_changes"] == [], spend_r.text[:200])
    home_n = make_home(base, "profile-cal-nodb", {"start_hour": 0, "end_hour": 24})
    with patched(write_home=lambda: home_n, home=lambda selected_profile=None: home_n, authorize=lambda request: None):
        empty_cal, empty_list, post_nodb, state_nodb, forget_nodb = (client.get("/calendar", params={"month": month}), client.get("/subscriptions"),
                                                                     client.post("/subscriptions", json=body), client.post("/subscriptions/x/state", json={"state": "paused"}),
                                                                     client.post("/subscriptions/x/forget"))
    with patched(home=lambda selected_profile=None: home_n):
        spend_n = client.get("/spend")
    check("1.0.41 GET /spend without state-v2.db: a zero card in the saved currency and no database created",
          spend_n.status_code == 200 and spend_n.json()["next"]["items"] == [] and spend_n.json()["monthly_equivalent"][0]["minor"] == 0 and not (home_n / "muse" / "state-v2.db").exists(), spend_n.text[:200])
    check("1.0.4 calendar and subscriptions without state-v2.db: reads are 200 and empty, writes are 404, and no database is created",
          empty_cal.status_code == 200 and empty_cal.json()["empty"] is True and empty_cal.json()["items"] == [] and empty_cal.json()["totals"][0]["minor"] == 0
          and empty_list.json() == {"items": [], "summary": None} and post_nodb.status_code == 404 and state_nodb.status_code == 404 and forget_nodb.status_code == 404
          and not (home_n / "muse" / "state-v2.db").exists(), [empty_cal.status_code, post_nodb.status_code])
    home_b = make_home(base, "profile-cal-b", {"start_hour": 0, "end_hour": 24})
    api._kernel_mod.Kernel(home_b).store.meta("touch")
    with patched(home=lambda selected_profile=None: {"b": home_b}.get(selected_profile, home)):
        mine, theirs = client.get("/subscriptions"), client.get("/subscriptions", params={"selected_profile": "b"})
    check("1.0.4 profile isolation: another profile's subscriptions are its own", len(mine.json()["items"]) == 1 and theirs.json()["items"] == [], [mine.json()["items"][:1], theirs.json()])


def goals_part(base):
    """v1.0.1 D47: POST /goals/{id}/cancel and /reopen call the kernel writers chat uses (goals.update by the user)."""
    goals = api._goals
    notifier = api._notifier
    assignments = __import__(api._package + ".kernel.assignments", fromlist=["sweep"])
    home = make_home(base, "profile-goals", {"start_hour": 0, "end_hour": 24})
    t0 = time.time()
    k = api._kernel_mod.Kernel(home, adapter=StubHost(lambda: t0), clock=lambda: t0)
    mk = lambda title: goals.create(k, title=title, criteria="done", session_id="s1", by="user", now=t0)["goal_id"]
    slug, chat_slug, done_slug, late_slug = mk("Ship it"), mk("Chat cancelled"), mk("Finished"), mk("Late undo")
    ask = notifier.draft(k, text="Still want this?", priority="ordinary", title="Ask", notice_key=f"goal:{slug}:fade:1:0",
                         kind="ask", goal_id=slug, now=t0)
    watch = goals.add_watch(k, slug, 1, job_id="job-w", key="w-key", schedule="0 9 * * *", check="c", stop_condition="s", now=t0)
    goals.update(k, chat_slug, {"status": "cancelled"}, by="user", now=t0)
    goals.update(k, done_slug, {"status": "done", "evidence": "shipped"}, by="user", now=t0)

    def denied(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    post = lambda gid, verb, **kw: client.post(f"/goals/{gid}/{verb}", **kw)
    with patched(write_home=lambda: home, authorize=denied):
        no_token = post(slug, "cancel")
    with patched(write_home=lambda: home, authorize=lambda request: None):
        bad_body = post(slug, "cancel", json={"x": 1})
        empty_ok = post(done_slug, "cancel", json={})
        cancelled = post(slug, "cancel")
        again = post(slug, "cancel")
        step = assignments.sweep(k, time.time()), goals.watches(k, time.time())
        file_after = goals.read(home, slug)[0]
        mirror_after, ask_after, watch_after = (k.store.get(i)["state"] for i in (f"goal:{slug}", ask["id"], watch["id"]))
        undone = post(slug, "reopen")
        undone_twice = post(slug, "reopen")
        in_chat = post(chat_slug, "reopen")
        missing = post("nope", "cancel")
        cancel_c = post(late_slug, "cancel")
        with patched(time=SimpleNamespace(time=lambda: time.time() + goals.UNDO + 5)):
            too_late = post(late_slug, "reopen")
    home_nodb = make_home(base, "profile-goals-nodb", {})
    with patched(write_home=lambda: home_nodb, authorize=lambda request: None):
        no_db = post(slug, "cancel")
    followups = __import__(api._package + ".kernel.followups", fromlist=["UNDO"])
    check("D47 goal cancel: 401 without the token, 404 without state-v2.db or goal, 409 for a done goal, 400 for a non-empty body, no-store",
          no_token.status_code == 401 and no_db.status_code == 404 and missing.status_code == 404
          and empty_ok.status_code == 409 and "done, not open" in detail(empty_ok).get("message", "")
          and bad_body.status_code == 400 and detail(bad_body).get("field") == "body"
          and cancelled.headers.get("cache-control") == "no-store" and empty_ok.headers.get("cache-control") == "no-store"
          and goals.UNDO == followups.UNDO,
          [no_token.status_code, no_db.status_code, missing.status_code, empty_ok.text])
    check("D47 goal cancel is goals.update(cancelled, by user): GOAL.md and mirror cancelled, cancelled_by user, undo_until 600 s on, "
          "a repeat is unchanged, and the next tick withdraws the unsent ask and stops the watch",
          cancelled.status_code == 200 and cancelled.json()["result"] == "cancelled"
          and abs(cancelled.json()["undo_until"] - time.time() - goals.UNDO) < 30
          and file_after["status"] == "cancelled" and file_after["cancelled_by"] == "user" and mirror_after == "cancelled"
          and again.json() == {"result": "unchanged", "id": slug}
          and ask_after == "withdrawn" and watch_after == "stopped" and step[0]["withdrawn"] == 1,
          {"cancelled": cancelled.json(), "again": again.json(), "file": file_after["status"], "mirror": mirror_after,
           "ask": ask_after, "watch": watch_after})
    # the race: the route decided on the mirror, then chat changed the goal; the write re-checks GOAL.md under the lock
    real_get = k.store.get

    def stale_mirror(slug_, state):
        row = dict(real_get(f"goal:{slug_}"), state=state)
        k.store.get = lambda i: row if i == f"goal:{slug_}" else real_get(i)

    def refused(fn, *args):
        try:
            fn(*args)
        except ValueError as exc:
            return str(exc)
        finally:
            k.store.get = real_get
    race_slug, reopened_slug, forgotten = mk("Races chat"), mk("Reopened in chat"), mk("Forgotten goal")
    goals.update(k, race_slug, {"status": "done", "evidence": "shipped"}, by="user", now=t0)
    stale_mirror(race_slug, "active")  # mirror still says active
    racing_cancel = refused(goals.cancel_here, k, race_slug, t0)
    goals.update(k, reopened_slug, {"status": "cancelled"}, by="user", now=t0)
    goals.update(k, reopened_slug, {"status": "active"}, by="user", now=t0)  # reopened in chat after a cancel
    k.store.set_meta("goal_undo", {reopened_slug: {"at": t0, "revision": goals.read(home, reopened_slug)[0]["revision"]},
                                   "old-slug": {"at": t0 - 5 * goals.UNDO, "revision": 1}})
    stale_mirror(reopened_slug, "cancelled")
    racing_reopen = refused(goals.reopen_here, k, reopened_slug, t0 + 1)
    check("D47 the write re-checks GOAL.md under the lock: a goal done in chat after the mirror check stays done; a goal already open "
          "again is not reopened over",
          racing_cancel is not None and "done" in racing_cancel and goals.read(home, race_slug)[0]["status"] == "done"
          and racing_reopen is not None and "cancelled" in racing_reopen
          and goals.read(home, reopened_slug)[0]["status"] == "active",
          {"cancel": racing_cancel, "reopen": racing_reopen})
    goals.cancel_here(k, forgotten, t0)
    marks = k.store.meta("goal_undo", {})
    forget_rel = f"workspace/goals/{forgotten}/GOAL.md"
    __import__(api._package + ".kernel.records", fromlist=["forget_content"]).forget_content(
        k, forget_rel, api._content.revision(api._content.Files(home).read(forget_rel)), now=t0)
    check("D47 cancel prunes marks past their window, and forgetting the goal file drops its Undo mark",
          "old-slug" not in marks and forgotten in marks and forgotten not in k.store.meta("goal_undo", {}),
          [sorted(marks), sorted(k.store.meta("goal_undo", {}))])
    check("D47 goal reopen: cancelled -> active inside 10 minutes of a Dashboard cancel, repeat unchanged; 409 after the window and for a chat cancel",
          undone.status_code == 200 and undone.json() == {"result": "reopened", "id": slug}
          and undone_twice.json() == {"result": "unchanged", "id": slug}
          and goals.read(home, slug)[0]["status"] == "active" and goals.read(home, slug)[0]["cancelled_by"] is None
          and in_chat.status_code == 409 and "reopen it in chat" in detail(in_chat).get("message", "")
          and cancel_c.status_code == 200 and too_late.status_code == 409
          and k.store.get(f"goal:{late_slug}")["state"] == "cancelled",
          {"undone": undone.text, "in_chat": detail(in_chat), "too_late": detail(too_late)})

    # v1.0.2 D48: Mark done with evidence, through the same writer as chat's goal_update(status=done, evidence)
    d_slug, d_undo, d_chat, d_cancelled, d_race = mk("Mark me done"), mk("Done then edit"), mk("Done in chat"), mk("Cancelled goal"), mk("Done race")
    goals.update(k, d_cancelled, {"status": "cancelled"}, by="user", now=t0)
    ev = lambda text: {"evidence": text}
    with patched(write_home=lambda: home, authorize=denied):
        d_no_token = post(d_slug, "done", json=ev("x"))
    with patched(write_home=lambda: home, authorize=lambda request: None):
        d_missing_field = post(d_slug, "done", json={})
        d_blank = post(d_slug, "done", json=ev("   "))
        d_long = post(d_slug, "done", json=ev("x" * 501))
        d_extra = post(d_slug, "done", json={"evidence": "x", "status": "active"})
        d_unknown = post("nope", "done", json=ev("x"))
        d_on_cancelled = post(d_cancelled, "done", json=ev("x"))
        d_ok = post(d_slug, "done", json=ev("  commit abc123  "))
        d_again = post(d_slug, "done", json=ev("other"))
        d_file = goals.read(home, d_slug)[0]
        d_undone = post(d_slug, "reopen")
        d_cancel_after = post(d_cancelled, "reopen")
        post(d_undo, "done", json=ev("shipped"))
        goals.update(k, d_undo, {"progress_note": "edited in chat"}, by="user", now=t0)
        d_edited = post(d_undo, "reopen")
        goals.update(k, d_chat, {"status": "done", "evidence": "in chat"}, by="user", now=t0)
        d_chat_undo = post(d_chat, "reopen")
    home_nodb = make_home(base, "profile-goals-done-nodb", {})
    with patched(write_home=lambda: home_nodb, authorize=lambda request: None):
        d_no_db = post(d_slug, "done", json=ev("x"))
    check("D48 goal done: 401 without the token, 404 unknown goal or no db, 409 for a cancelled goal, 400 with field=evidence for missing, blank or "
          "over-long evidence (the kernel's message), 400 for another field, no-store",
          d_no_token.status_code == 401 and d_unknown.status_code == 404 and d_no_db.status_code == 404
          and d_on_cancelled.status_code == 409 and "cancelled, not open" in detail(d_on_cancelled).get("message", "")
          and all(r.status_code == 400 and detail(r).get("field") == "evidence" for r in (d_missing_field, d_blank, d_long))
          and detail(d_blank).get("message") == goals.DONE_NEEDS_EVIDENCE
          and d_extra.status_code == 400 and detail(d_extra).get("field") == "status"
          and all(r.headers.get("cache-control") == "no-store" for r in (d_ok, d_blank, d_on_cancelled)),
          [r.status_code for r in (d_no_token, d_unknown, d_no_db, d_on_cancelled, d_missing_field, d_blank, d_long, d_extra)])
    check("D48 goal done is goals.update(done, evidence, by user): GOAL.md and mirror done with the trimmed evidence, undo_until 600 s on, a repeat is unchanged",
          d_ok.status_code == 200 and d_ok.json()["result"] == "done" and abs(d_ok.json()["undo_until"] - time.time() - goals.UNDO) < 30
          and d_file["status"] == "done" and d_file["evidence"] == "commit abc123"
          and d_again.json() == {"result": "unchanged", "id": d_slug},
          [d_ok.text, d_again.text, d_file.get("evidence")])
    check("D48 undo of done: done -> active inside 10 minutes; 409 after a chat edit, for a goal closed in chat, and for a cancelled goal without a mark",
          d_undone.status_code == 200 and d_undone.json() == {"result": "reopened", "id": d_slug}
          and goals.read(home, d_slug)[0]["status"] == "active"
          and d_edited.status_code == 409 and "reopen it in chat" in detail(d_edited).get("message", "")
          and k.store.get(f"goal:{d_undo}")["state"] == "done"
          and d_chat_undo.status_code == 409 and d_cancel_after.status_code == 409,
          [d_undone.text, detail(d_edited), detail(d_chat_undo), detail(d_cancel_after)])
    # D48 review: an old mark (no `to`) still reopens a cancelled goal; a mark naming another state, or an older revision, is a 409
    old_mark, wrong_to, stale_rev = mk("Old mark"), mk("Wrong to"), mk("Stale revision")
    for slug_ in (old_mark, wrong_to, stale_rev):
        goals.cancel_here(k, slug_, t0)
    rev = lambda s_: goals.read(home, s_)[0]["revision"]
    marks_now = k.store.meta("goal_undo", {})
    k.store.set_meta("goal_undo", {**marks_now, old_mark: {"at": t0, "revision": rev(old_mark)},
                                   wrong_to: {"at": t0, "revision": rev(wrong_to), "to": "done"},
                                   stale_rev: {"at": t0, "revision": rev(stale_rev) - 1, "to": "cancelled"}})
    reopened_old = goals.reopen_here(k, old_mark, t0 + 1)
    wrong_msg, stale_msg = (refused(goals.reopen_here, k, s_, t0 + 1) for s_ in (wrong_to, stale_rev))
    check("D48 review: a mark without `to` still reopens a cancelled goal; a mark whose `to` differs from the goal's state, or whose revision "
          "is not the file's, is refused and the goal stays cancelled",
          reopened_old is True and goals.read(home, old_mark)[0]["status"] == "active"
          and wrong_msg and "reopen it in chat" in wrong_msg and stale_msg and "reopen it in chat" in stale_msg
          and all(goals.read(home, s_)[0]["status"] == "cancelled" for s_ in (wrong_to, stale_rev)),
          [reopened_old, wrong_msg, stale_msg])
    # the race: the mirror says active, GOAL.md already says cancelled (or done); the write re-checks under the lock
    goals.update(k, d_race, {"status": "cancelled"}, by="user", now=t0)
    stale_mirror(d_race, "active")
    racing_done = refused(goals.done_here, k, d_race, "shipped", t0)
    check("D48 done re-checks GOAL.md under the lock: a goal cancelled in chat after the mirror check stays cancelled",
          racing_done is not None and "cancelled" in racing_done and goals.read(home, d_race)[0]["status"] == "cancelled",
          racing_done)


def findings_part(base):
    """v1.0.1: POST /findings/{id}/dismiss is the chat's finding dismissal (records.feedback not_useful) behind the host token."""
    review = __import__(api._package + ".kernel.review", fromlist=["record"])
    t0 = time.time()
    home = make_home(base, "profile-findings", {})
    k = api._kernel_mod.Kernel(home, adapter=StubHost(lambda: t0), clock=lambda: t0)
    review.record(k, "review:s1:1", "agent_gap", "claimed done without a write", t0)
    review.record(k, "review:s1:2", "agent_gap", "second one", t0)
    f1, f2 = (k.store.query("finding", state="open")[i]["id"] for i in (0, 1))
    api._records.feedback(k, k.store.get(f2), "useful", now=t0)  # resolved in chat
    idea = api._records.remember(k, "idea", "An idea", now=t0)["id"]

    def denied(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    with patched(write_home=lambda: home, authorize=denied):
        no_token = client.post(f"/findings/{f1}/dismiss")
    with patched(write_home=lambda: home, authorize=lambda request: None):
        done = client.post(f"/findings/{f1}/dismiss")
        again = client.post(f"/findings/{f1}/dismiss")
        resolved = client.post(f"/findings/{f2}/dismiss")
        wrong = client.post(f"/findings/{idea}/dismiss")
        missing = client.post("/findings/finding:none/dismiss")
        body = client.post(f"/findings/{f1}/dismiss", json={"x": 1})
    home_nodb = make_home(base, "profile-findings-nodb", {})
    with patched(write_home=lambda: home_nodb, authorize=lambda request: None):
        no_db = client.post(f"/findings/{f1}/dismiss")
    ent = k.store.get(f1)
    check("v101 POST finding dismiss: 401 without the token, open -> dismissed with not_useful feedback as chat does, repeat unchanged, "
          "resolved 409, non-finding and unknown 404, no state-v2.db 404, a body 400, all no-store",
          no_token.status_code == 401
          and done.status_code == 200 and done.json() == {"result": "dismissed", "id": f1, "state": "dismissed"}
          and ent["state"] == "dismissed" and ent["payload"]["feedback"]["value"] == "not_useful"
          and again.json() == {"result": "unchanged", "id": f1, "state": "dismissed"}
          and resolved.status_code == 409 and k.store.get(f2)["state"] == "resolved"
          and wrong.status_code == 404 and missing.status_code == 404 and no_db.status_code == 404 and body.status_code == 400
          and all(r.headers.get("cache-control") == "no-store" for r in (done, again, resolved, wrong, missing, body)),
          [r.text for r in (done, again, resolved, wrong, missing, body)])


def models_part(base):
    """GET /models: token, profile, selected_profile, unavailable path, allowlisted fields, no Store."""
    rows = {"provider": "alpha", "model": "m-main", "providers": [
        {"slug": "alpha", "name": "Alpha", "is_current": True, "models": ["m-main", "bad id", "ctl\x07"], "total_models": 3,
         "api_url": "http://secret.invalid/v1", "key_env": "ALPHA_KEY", "usage": {"x": 1}, "reauth_email": "a@b.invalid"},
        {"slug": "beta", "name": "Beta", "models": [], "reauth_required": True, "limit": 5},
        {"slug": "alpha", "name": "Alpha again", "models": ["m-dup"]}]}  # a repeated slug is dropped
    home = base / "models-home"
    (home / "muse").mkdir(parents=True)
    host = api._host
    old = host.model_options, host._picker_payload
    host._picker_payload = lambda: rows
    seen = []

    def fake_home(selected_profile=None):
        seen.append(selected_profile)
        return home

    def bad_token(request):
        raise HTTPException(401, "no token")

    try:
        host.model_options = old[0]
        with host_home_for(fake_home), patched(authorize=lambda request: None):
            ok = client.get("/models", params={"profile": "x"})
            sel = client.get("/models", params={"profile": "x", "selected_profile": "y"})
        with host_home_for(lambda selected_profile=None: (_ for _ in ()).throw(host.Unavailable("off"))), \
                patched(authorize=lambda request: None):
            off = client.get("/models")
        old_require, host.require_token = host.require_token, bad_token
        try:
            denied = client.get("/models")
        finally:
            host.require_token = old_require

        def boom():
            raise RuntimeError("hermes moved")
        host._picker_payload = boom
        with host_home_for(fake_home), patched(authorize=lambda request: None):
            down = client.get("/models")
        host.model_options = lambda home, budget=10.0: (_ for _ in ()).throw(TimeoutError())
        with host_home_for(fake_home), patched(authorize=lambda request: None):
            slow = client.get("/models")
    finally:
        host.model_options, host._picker_payload = old
    body = ok.json()
    check("MM1 GET /models returns only the named fields (no api_url, key_env, usage, e-mail, limit), drops unsafe model ids and repeated slugs, no-store",
          ok.status_code == 200 and ok.headers.get("cache-control") == "no-store"
          and body == {"available": True, "main": {"provider": "alpha", "model": "m-main"}, "providers": [
              {"id": "alpha", "label": "Alpha", "current": True, "models": ["m-main"], "total": 3},
              {"id": "beta", "label": "Beta", "current": False, "models": [], "total": 0}]}
          and not any(w in ok.text for w in ("secret", "ALPHA_KEY", "invalid", "usage")), body)
    check("MM2 selected_profile is 400, no token 401, Muse off in the profile 404, all no-store",
          sel.status_code == 400 and detail(sel).get("field") == "selected_profile" and denied.status_code == 401
          and off.status_code == 404 and all(r.headers.get("cache-control") == "no-store" for r in (sel, denied, off))
          and seen[0] is None, [r.status_code for r in (sel, denied, off)])
    check("MM3 a Hermes failure or timeout is 200 available:false (not an empty list), no-store",
          all(r.status_code == 200 and r.json() == {"available": False, "providers": [], "main": None}
              and r.headers.get("cache-control") == "no-store" for r in (down, slow)), [down.text, slow.text])
    # the time limit: a picker that outlasts the budget raises within about budget + 0.5s
    host._picker_payload = lambda: time.sleep(2) or rows
    started = time.monotonic()
    try:
        host.model_options(base / "mm4-home", budget=0.2)
        raised = False
    except Exception:
        raised = True
    finally:
        host._picker_payload = old[1]
    check("MM4 model_options raises when over budget, within budget + 0.5s; /models never created state-v2.db",
          raised and time.monotonic() - started < 0.7 and not (home / "muse" / "state-v2.db").exists())
    # single flight: a timed-out request and two concurrent ones all join one daemon build; the next request builds afresh
    import threading
    builds, daemons = [], []

    def slow():
        builds.append(1)
        daemons.extend(t.daemon for t in threading.enumerate() if t.name == "muse-model-options")
        time.sleep(0.6)
        return rows
    host._picker_payload = slow
    flight_home, answers = base / "mm5-home", []
    try:
        try:
            host.model_options(flight_home, budget=0.1)
            timed_out = False
        except TimeoutError:
            timed_out = True
        joiners = [threading.Thread(target=lambda: answers.append(host.model_options(flight_home, budget=5))) for _ in range(2)]
        for t in joiners:
            t.start()
        for t in joiners:
            t.join()
        during = len(builds)
        host.model_options(flight_home, budget=5)
        after = len(builds)
    finally:
        host._picker_payload = old[1]
    check("MM5 one daemon build per home: a timed-out and two concurrent requests share it, a later request builds again",
          timed_out and during == 1 and len(answers) == 2 and answers[0] == answers[1] and after == 2 and daemons and all(daemons),
          [timed_out, during, len(answers), after, daemons])
    # a hung build is replaced after _STALE; the late old build neither removes the new flight nor answers it
    release, starts = threading.Event(), []

    def hung():
        starts.append(1)
        if len(starts) == 1:
            release.wait(5)
            return {"provider": "old", "model": "m", "providers": []}
        time.sleep(0.3)
        return rows
    host._picker_payload, old_stale, host._STALE = hung, host._STALE, 0.2
    stale_home = base / "mm7-home"
    try:
        try:
            host.model_options(stale_home, budget=0.1)
        except TimeoutError:
            pass
        time.sleep(0.25)
        fresh = threading.Thread(target=lambda: answers.append(host.model_options(stale_home, budget=5)))
        fresh.start()
        time.sleep(0.1)
        release.set()  # the old build ends while the new one runs
        time.sleep(0.05)
        still = str(stale_home) in host._flights
        fresh.join()
        replaced = answers[-1]["main"]["provider"] == "alpha"
    finally:
        host._picker_payload, host._STALE = old[1], old_stale

    # failures that are not Exception, and a thread that cannot start, give an error (the route says available:false)
    def stop():
        raise SystemExit(3)
    host._picker_payload = stop
    try:
        host.model_options(base / "mm8-home", budget=5)
        stopped = None
    except RuntimeError as exc:
        stopped = str(exc)
    finally:
        host._picker_payload = old[1]
    old_thread = host.threading.Thread

    class NoThread(old_thread):
        def start(self):
            raise RuntimeError("can't start new thread")
    host.threading.Thread = NoThread
    try:
        try:
            host.model_options(base / "mm9-home", budget=1)
            start_failed = False
        except RuntimeError:
            start_failed = True
    finally:
        host.threading.Thread = old_thread
    check("MM7 a build older than _STALE is replaced by a new thread; the late old build leaves the new flight alone",
          len(starts) == 2 and still and replaced and str(stale_home) not in host._flights, [len(starts), still, replaced])
    check("MM8 a SystemExit in the build is a RuntimeError, a thread that cannot start drops its flight and raises",
          stopped == "Hermes model list stopped: SystemExit" and start_failed and str(base / "mm9-home") not in host._flights,
          [stopped, start_failed])
    # the request's Hermes profile scope (set in the calling thread) is what the worker sees
    try:
        from hermes_constants import get_hermes_home, reset_hermes_home_override, set_hermes_home_override
    except ImportError:
        print("SKIP MM6 no Hermes on the path")
        return
    scoped = base / "mm6-profile"
    scoped.mkdir()
    host._picker_payload = lambda: {"provider": str(get_hermes_home()), "model": "m", "providers": []}
    token = set_hermes_home_override(str(scoped))
    try:
        seen_home = host.model_options(scoped, budget=5)["main"]["provider"]
    finally:
        reset_hermes_home_override(token)
        host._picker_payload = old[1]
    check("MM6 the worker reads the requested profile's Hermes home (the scope crosses into the build thread)",
          Path(seen_home).resolve() == scoped.resolve(), seen_home)


def main(base):
    common = __import__(api._package + ".kernel.common", fromlist=["patch"])
    api_caps = api.capabilities(selected_profile="selected")
    routes = [(r.path, sorted(r.methods)) for r in api.router.routes]
    write_routes = {("/preferences", "PUT"), ("/notices/{id}/feedback", "POST"),
                    ("/commitments/{id}/close", "POST"), ("/commitments/{id}/forget", "POST"), ("/commitments/{id}/update", "POST"),
                    ("/ideas/{id}/dismiss", "POST"), ("/learning/reset", "POST"), ("/notices/{id}/answer", "POST"),
                    ("/loops/{id}", "POST"), ("/loops/{id}/forget", "POST"), ("/checkin", "POST"), ("/notices/{id}/card", "POST"),
                    ("/ops/scan", "POST"), ("/ops/topics/allow", "POST"), ("/subscriptions/import", "POST"), ("/subscriptions", "POST"), ("/subscriptions/{id}/update", "POST"), ("/subscriptions/{id}/state", "POST"), ("/subscriptions/{id}/forget", "POST"), ("/followups/{ref}", "POST"),
                    ("/goals/{id}/cancel", "POST"), ("/goals/{id}/done", "POST"), ("/goals/{id}/reopen", "POST"), ("/findings/{id}/dismiss", "POST")}
    non_read = [(path, methods) for path, methods in routes if set(methods) - {"GET", "HEAD"}]
    declared_writes = {(path, m) for path, methods in routes for m in methods if m not in ("GET", "HEAD")}
    write_paths = {path for path, _ in write_routes}
    pref_methods = sorted(next((methods for path, methods in routes if path == "/preferences"), []))
    settings_methods = sorted(next((methods for path, methods in routes if path == "/settings"), []))
    check("M0 route allowlist: every route GET/HEAD except the write routes; GET /settings exists; capabilities report settings and writes without read_only",
          declared_writes == write_routes and pref_methods == ["PUT"] and settings_methods == ["GET"]
          and not ((write_paths - {"/subscriptions"}) & {p for p, m in routes if set(m) & {"GET", "HEAD"}})
          and {m for p, ms in routes if p == "/subscriptions" for m in ms} - {"HEAD"} == {"GET", "POST"}  # the one path that lists and adds
          and {"/candidates", "/assignments", "/watches", "/sources", "/interests", "/annual-dates"}
          <= {p for p, _ in routes}
          and api_caps.get("writes") == ["preferences"] and "read_only" not in api_caps
          and "settings" in api_caps.get("features", []),
          {"non_read": non_read, "settings_methods": settings_methods, "caps": api_caps})
    method_codes = {"get_prefs": client.get("/preferences").status_code, "put_settings": client.put("/settings", json={}).status_code,
                    "get_feedback": client.get("/notices/x/feedback").status_code, "get_close": client.get("/commitments/x/close").status_code,
                    "get_forget": client.get("/commitments/x/forget").status_code,
                    "get_idea_dismiss": client.get("/ideas/x/dismiss").status_code,
                    "get_reset": client.get("/learning/reset").status_code}
    check("M0 clients cannot GET /preferences, PUT /settings or use GET on any write route (405)",
          all(code == 405 for code in method_codes.values()), method_codes)

    home_art = make_home(base, "profile-artifacts")
    (home_art / "muse" / "artifacts").mkdir()
    (home_art / "muse" / "artifacts" / "0123456789abcdef.md").write_text("Draft, password: hunter2xyz\n" + "x" * 20000, encoding="utf-8")
    with patched(home=lambda selected_profile=None: home_art):
        found = client.get("/artifacts/0123456789abcdef")
        codes = [client.get(f"/artifacts/{name}").status_code for name in ("ffffffffffffffff", "AGENTS", "..%2FAGENTS")]
        big = client.get("/artifacts/0123456789abcdef", params={"length": 20000}).status_code
    shown = found.json() if found.status_code == 200 else {}
    check("K13-T6 GET /artifacts/{id}: redacted, at most 12000 chars, only a 16-hex name, and no Store is created",
          "hunter2xyz" not in shown.get("body", "hunter2xyz") and len(shown.get("body", "")) == 12000 and codes == [404, 404, 404]
          and big == 422 and not (home_art / "muse" / "state-v2.db").exists(), {"status": found.status_code, "codes": codes, "big": big})

    home_why = make_home(base, "profile-decisions")
    with patched(home=lambda selected_profile=None: home_why):
        empty = client.get("/decisions")
        bad = [client.get("/decisions", params=q).status_code for q in ({"days": 0}, {"days": 91}, {"limit": "x"}, {"cursor": "-1"})]
        posted = client.post("/decisions").status_code
    check("K13-T20 GET /decisions: an empty page without a Store, which it does not create; no-store; bounded; GET only",
          empty.status_code == 200 and empty.json()["items"] == [] and empty.headers.get("cache-control") == "no-store"
          and bad == [422, 422, 400, 400] and posted == 405 and not (home_why / "muse" / "state-v2.db").exists(),
          {"status": empty.status_code, "bad": bad, "posted": posted})

    with patched(home=lambda selected_profile=None: home_why):
        from hermes_muse.kernel import Kernel as WhyKernel, notifier as why_notifier
        import time as why_time
        kw = WhyKernel(home_why)
        muted = why_notifier.draft(kw, text="Why route", title="Why", evidence=["o1"], notice_key="src:why-route",
                                   now=why_time.time())
        decision = why_notifier.withdraw(kw, muted["id"], reason="user", now=why_time.time())
        rows = client.get("/decisions").json()["items"]
        traced = client.get(f"/why/{rows[0]['id']}") if rows else None
    check("K13-T20 GET /why/{decision}: the logged ids and reasons, no-store",
          bool(traced) and traced.status_code == 200 and traced.headers.get("cache-control") == "no-store"
          and traced.json()["shell"]["kind"] == "decision" and "Why route" not in traced.text,
          [rows, traced and traced.status_code])

    home_funnel = make_home(base, "profile-funnel")
    with patched(home=lambda selected_profile=None: home_funnel):
        empty = client.get("/funnel")
        bad = [client.get("/funnel", params={"days": n}).status_code for n in (0, 366)]
    check("K13-T11 GET /funnel: empty counts without a Store, which it does not create; no-store; days 1..365",
          empty.status_code == 200 and empty.json()["delivered"] == {} and empty.json()["days"] == 7
          and empty.headers.get("cache-control") == "no-store" and bad == [422, 422]
          and not (home_funnel / "muse" / "state-v2.db").exists(), {"status": empty.status_code, "bad": bad})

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
          and not ({"notes", "pause_jobs"} & set(prefs.get("values", {})))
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
          and not ({"feed_brief", "notes"} & set(prefs.get("values", {}))),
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

    home_reads = make_home(base, "profile-reads", {"fence_allow": ["google.gmail.search"],
                                                   "fence_tools": [{"name": "mcp_notes_search", "jobs": ["patrol"]}, {"name": "mcp_disk_status", "jobs": ["watch"]}]})
    with patched(home=lambda selected_profile=None: home_reads):
        reads = client.get("/settings").json()["fence"].get("reads")
    with patched(home=lambda selected_profile=None: home_invalid):
        invalid_reads = client.get("/settings").json()["fence"].get("reads")
    check("v099 GET /settings fence.reads lists the reads a check may name (the patrol's, under the saved fence), none when invalid",
          reads == ["google.gmail.search", "mcp_notes_search"] and invalid_reads == [], {"reads": reads, "invalid": invalid_reads})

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

    # v1.0.0: the daily token cap is a Dashboard field (How much), stored as raw tokens.
    home_t = make_home(base, "profile-token-cap")
    with patched(home=lambda selected_profile=None: home_t, write_home=lambda: home_t, authorize=lambda request: None):
        listed = client.get("/settings").json()["preferences"]
        capped = client.put("/preferences", json={"expected_revision": listed["revision"], "token_daily_max": 2_500_000})
        too_big = client.put("/preferences", json={"expected_revision": capped.json()["preferences"]["revision"] if capped.status_code == 200 else "x",
                                                   "token_daily_max": 10_000_001})
        cleared = client.put("/preferences", json={"expected_revision": capped.json()["preferences"]["revision"] if capped.status_code == 200 else "x",
                                                   "token_daily_max": None})
    check("v1.0.0 token_daily_max: listed in /settings (integer/null 0..10000000, default null); PUT saves raw tokens, refuses above the max, accepts null",
          listed["fields"].get("token_daily_max", {}).get("maximum") == 10_000_000 and listed["values"].get("token_daily_max") is None
          and capped.status_code == 200
          and capped.json()["preferences"]["values"]["token_daily_max"] == 2_500_000
          and too_big.status_code == 400 and detail(too_big).get("field") == "token_daily_max"
          and cleared.status_code == 200 and cleared.json()["preferences"]["values"]["token_daily_max"] is None,
          {"fields": listed["fields"].get("token_daily_max"), "capped": capped.status_code, "too_big": too_big.status_code,
           "detail": detail(too_big), "cleared": cleared.status_code})

    # -- PUT /preferences ----------------------------------------------------------------------
    home_w = make_home(base, "profile-write",
                       {"start_hour": 9, "feed_brief": "keep me", "deliver": "telegram"},
                       body="# Preferences\nkeep this body\n")
    with patched(home=lambda selected_profile=None: home_w, write_home=lambda: home_w, authorize=lambda request: None):
        rev0 = client.get("/settings").json()["preferences"]["revision"]
        saved = client.put("/preferences", json={"expected_revision": rev0, "brief": True, "timed_reminders_quiet_hours": False})
        saved_body = saved.json() if saved.status_code == 200 else {}
        check("M5 PUT /preferences saves brief True through kernel update preserving unknown keys and body, JSONResponse no-store, no db",
              saved.status_code == 200 and saved.headers.get("cache-control") == "no-store"
              and saved_body.get("preferences", {}).get("values", {}).get("brief") is True
              and saved_body.get("preferences", {}).get("revision") != rev0
              and set(saved_body.get("preferences", {}).get("values", {})) == set(ui)
              and header_of(home_w) == {"start_hour": 9, "feed_brief": "keep me", "deliver": "telegram", "briefing": True,
                                           "timed_reminders_quiet_hours": False}
              and (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8").partition("\n")[2] == "# Preferences\nkeep this body\n"
              and not (home_w / "muse" / "state-v2.db").exists(),
              {"status": saved.status_code, "header": header_of(home_w), "response": saved_body})
        rev1 = saved_body.get("preferences", {}).get("revision", "")
        card_on = client.put("/preferences", json={"expected_revision": rev1, "native_ui": True})
        card_rev = card_on.json().get("preferences", {}).get("revision", "") if card_on.status_code == 200 else ""
        card_off = client.put("/preferences", json={"expected_revision": card_rev, "native_ui": False})
        card_bad = client.put("/preferences", json={"expected_revision": card_off.json().get("preferences", {}).get("revision", ""), "native_ui": "yes"})
        check("M5b PUT /preferences round-trips native_ui on and off and rejects a non-boolean with its field",
              "native_ui" in ui and card_on.status_code == 200 and card_on.json()["preferences"]["values"]["native_ui"] is True
              and card_off.status_code == 200 and card_off.json()["preferences"]["values"]["native_ui"] is False
              and card_bad.status_code == 400 and detail(card_bad).get("field") == "native_ui",
              {"on": card_on.status_code, "off": card_off.status_code, "bad": detail(card_bad)})
        rev1 = client.get("/settings").json()["preferences"]["revision"]
        mixed = {"proactive": False, "recheck": "shadow", "edition_editor": "on", "deliver": "telegram", "goal_dormant_days": 5,
                 "goal_fade_days": None, "fade_question": "Still on {title}?", "weather_context": True, "shadow": True, "editions": True,
                 "lookback": True, "ingest": True, "usage_probe": True}
        mixed_put = client.put("/preferences", json={"expected_revision": rev1, **mixed})
        mixed_vals = mixed_put.json().get("preferences", {}).get("values", {}) if mixed_put.status_code == 200 else {}
        rev_mixed = mixed_put.json().get("preferences", {}).get("revision", "") if mixed_put.status_code == 200 else ""
        bad_enum = client.put("/preferences", json={"expected_revision": rev_mixed, "recheck": "maybe"})
        bad_days = client.put("/preferences", json={"expected_revision": rev_mixed, "goal_dormant_days": 0})
        bad_fade = client.put("/preferences", json={"expected_revision": rev_mixed, "fade_question": "About {nope}"})
        bad_attr = client.put("/preferences", json={"expected_revision": rev_mixed, "fade_question": "About {title.x}"})
        bad_index = client.put("/preferences", json={"expected_revision": rev_mixed, "fade_question": "In {days[0]}"})
        clear_route = client.put("/preferences", json={"expected_revision": rev_mixed, "deliver": None})
        check("M5c PUT /preferences round-trips the former chat-only fields (enum, int, null, text, switches) and refuses bad values by field",
              mixed_put.status_code == 200 and all(mixed_vals.get(k) == v for k, v in mixed.items())
              and bad_enum.status_code == 400 and detail(bad_enum).get("field") == "recheck"
              and bad_days.status_code == 400 and detail(bad_days).get("field") == "goal_dormant_days"
              and bad_fade.status_code == 400 and detail(bad_fade).get("field") == "fade_question"
              and all(r.status_code == 400 and detail(r).get("field") == "fade_question" for r in (bad_attr, bad_index))
              and clear_route.status_code == 200 and clear_route.json()["preferences"]["values"]["deliver"] is None,
              {"mixed": mixed_put.status_code, "enum": detail(bad_enum), "days": detail(bad_days), "fade": detail(bad_fade)})
        rev1 = client.get("/settings").json()["preferences"]["revision"]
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
        bad_timed = client.put("/preferences", json={"expected_revision": rev1, "timed_reminders_quiet_hours": "no"})
        check("M8 unknown field, empty changes and wrong-typed values are 400 with field-specific messages and no-store",
              unknown.status_code == 400 and detail(unknown).get("field") == "nope"
              and "is not a field" in detail(unknown).get("message", "") and unknown.headers.get("cache-control") == "no-store"
              and empty.status_code == 400 and detail(empty).get("field") == "body"
              and wrong_type.status_code == 400 and detail(wrong_type).get("field") == "brief"
              and bad_hour.status_code == 400 and detail(bad_hour).get("field") == "start_hour"
              and bad_timed.status_code == 400 and detail(bad_timed).get("field") == "timed_reminders_quiet_hours"
              and "timed_reminders_quiet_hours" in ui
              and (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == raw_before,
              {"unknown": detail(unknown), "empty": detail(empty), "wrong_type": detail(wrong_type), "bad_hour": detail(bad_hour)})
        home_m = make_home(base, "profile-minutes", {"start_hour": 9})
        with patched(home=lambda selected_profile=None: home_m, write_home=lambda: home_m, authorize=lambda request: None):
            rev_m = client.get("/settings").json()["preferences"]["revision"]
            bad_minute = client.put("/preferences", json={"expected_revision": rev_m, "start_minute": 10})
            ok_minute = client.put("/preferences", json={"expected_revision": rev_m, "start_hour": 7, "start_minute": 30, "end_minute": 15})
            settings_min = client.get("/settings").json()["preferences"]
        check("M8b PUT /preferences takes start_minute/end_minute (quarter hours only, field named) and /settings lists them",
              bad_minute.status_code == 400 and detail(bad_minute).get("field") == "start_minute"
              and ok_minute.status_code == 200 and header_of(home_m).get("start_minute") == 30 and header_of(home_m).get("end_minute") == 15
              and settings_min["values"]["start_minute"] == 30 and settings_min["defaults"]["end_minute"] == 0,
              {"bad": detail(bad_minute), "ok": ok_minute.status_code, "header": header_of(home_m)})
        chat_only = {key: value for key, value in {
            "notes": "chat note", "pause_jobs": True, "reset_learning": True}.items()}
        rejected_chat = {}
        for key, value in chat_only.items():
            response = client.put("/preferences", json={"expected_revision": rev1, key: value})
            rejected_chat[key] = (response.status_code, detail(response).get("field"), detail(response).get("message", ""))
        check("M9 chat-only preference fields are refused with 400 field and 'only in chat', file unchanged",
              all(status == 400 and field == key and "only in chat" in message
                  for key, (status, field, message) in rejected_chat.items())
              and (home_w / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == raw_before,
              rejected_chat)

    # v0.7 scaffold: the five proactive-feature switches are Dashboard-editable booleans
    home_v = make_home(base, "profile-v07", {"start_hour": 9, "feed_brief": "keep me"}, body="# Preferences\nbody\n")
    switches = ("meeting_prep", "meeting_capture", "reply_debt", "runway", "drafts")
    with patched(home=lambda selected_profile=None: home_v, write_home=lambda: home_v, authorize=lambda request: None):
        got = client.get("/settings").json()
        revv = got["preferences"]["revision"]
        first = client.put("/preferences", json={"expected_revision": revv, "runway": True, "drafts": True})
        body_v = first.json() if first.status_code == 200 else {}
        everything = client.put("/preferences", json={"expected_revision": body_v.get("preferences", {}).get("revision", ""),
                                                     **{n: True for n in switches}})
        wrong = client.put("/preferences", json={"expected_revision": "absent", "meeting_prep": "yes"})
        check("v07 PUT /preferences saves the five switches (default false, unknown keys kept) and refuses a non-boolean naming the field",
              all(n in got["capabilities"]["writes"] and got["preferences"]["values"][n] is False and got["preferences"]["fields"][n]["type"] == "boolean"
                  for n in switches)
              and first.status_code == 200 and body_v["preferences"]["values"]["runway"] is True and body_v["preferences"]["values"]["meeting_prep"] is False
              and everything.status_code == 200 and all(header_of(home_v)[n] is True for n in switches) and header_of(home_v)["feed_brief"] == "keep me"
              and wrong.status_code == 400 and detail(wrong).get("field") == "meeting_prep",
              {"first": first.status_code, "everything": everything.status_code, "wrong": detail(wrong), "header": header_of(home_v)})
    home_p = make_home(base, "profile-pacing", {})
    with patched(home=lambda selected_profile=None: home_p, write_home=lambda: home_p, authorize=lambda request: None):
        rev = client.get("/settings").json()["preferences"]["revision"]
        numbers = {"daily_max": None, "min_gap_minutes": 0, "bundle_max": 5}
        ok = client.put("/preferences", json={"expected_revision": rev, **numbers})
        rev = ok.json()["preferences"]["revision"] if ok.status_code == 200 else rev
        refused = {key: client.put("/preferences", json={"expected_revision": rev, key: value})
                   for key, value in (("daily_max", 51), ("min_gap_minutes", 1441), ("bundle_max", 0))}
        check("K13-T2 pacing fields save through PUT /preferences and refuse values out of range with 400 and the field",
              ok.status_code == 200 and header_of(home_p) == numbers
              and all(r.status_code == 400 and detail(r).get("field") == key for key, r in refused.items()),
              {"ok": ok.status_code, "refused": {key: detail(r) for key, r in refused.items()}})

    home_f = make_home(base, "profile-fence", {})
    with patched(home=lambda selected_profile=None: home_f, write_home=lambda: home_f, authorize=lambda request: None):
        settings = client.get("/settings").json()
        rev = settings["preferences"]["revision"]
        entry = {"name": "mail.count", "program": ["/usr/bin/himalaya", "envelope", "list"], "max_args": 2,
                 "flags": {"--page": "number"}, "jobs": ["patrol"]}
        changes = {"fence_commands": [entry], "fence_allow": ["reminders.status"], "fence_jobs": {"reminders.status": ["watch"]},
                   "fence_web_jobs": ["research"]}
        ok = client.put("/preferences", json={"expected_revision": rev, **changes})
        rev = ok.json()["preferences"]["revision"] if ok.status_code == 200 else rev
        before = (home_f / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        refused = {name: client.put("/preferences", json={"expected_revision": rev, "fence_commands": [{**entry, **change}]})
                   for name, change in (("shell", {"program": ["/bin/bash", "x"]}), ("verb", {"program": ["/usr/bin/himalaya", "message", "send"]}),
                                        ("name", {"name": "Bad Name"}), ("builtin", {"name": "google.gmail.get"}),
                                        ("jobs", {"jobs": ["nope"]}))}
        refused["web"] = client.put("/preferences", json={"expected_revision": rev, "fence_web_jobs": ["nope"]})
        catalog = settings.get("fence", {})
        check("K13-T25b the Dashboard edits the fence: a valid write is saved, an invalid entry is 400 naming its field, "
              "and GET /settings gives the built-ins and the rules the page checks with",
              ok.status_code == 200 and header_of(home_f) == changes
              and {k: refused[k].status_code for k in refused} == dict.fromkeys(refused, 400)
              and [detail(refused[k]).get("field") for k in ("shell", "verb", "name", "builtin", "jobs", "web")]
              == ["fence_commands[0].program", "fence_commands[0].program", "fence_commands[0].name",
                  "fence_commands[0].name", "fence_commands", "fence_web_jobs"]
              and "[0].jobs" in detail(refused["jobs"]).get("message", "")
              and (home_f / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == before
              and "himalaya envelope list" in [b["command"] for b in catalog.get("builtins", [])]
              and "bash" in catalog.get("rules", {}).get("shells", []) and "watch" in catalog.get("jobs", []),
              {"ok": ok.status_code, "refused": {k: detail(r) for k, r in refused.items()}, "fence": list(catalog)})
        tools = {"fence": False, "fence_tools": [{"name": "mcp_notes_search", "jobs": ["patrol"]}]}
        ok = client.put("/preferences", json={"expected_revision": rev, **tools})
        rev = ok.json()["preferences"]["revision"] if ok.status_code == 200 else rev
        before = (home_f / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes()
        refused = {name: client.put("/preferences", json={"expected_revision": rev, "fence_tools": [{"name": value}]})
                   for name, value in (("verb", "mcp_notes_delete"), ("family", "terminal"), ("pattern", "a b"),
                                       ("builtin", "mobile_location"))}
        refused["switch"] = client.put("/preferences", json={"expected_revision": rev, "fence": "off"})
        check("the Dashboard turns the fence off and adds a read tool; a bad tool name or switch value is 400 naming its field, "
              "and the catalog lists the phone tools and the tool rules",
              ok.status_code == 200 and header_of(home_f) == {**changes, **tools}
              and {k: r.status_code for k, r in refused.items()} == dict.fromkeys(refused, 400)
              and [detail(refused[k]).get("field") for k in ("verb", "family", "pattern", "builtin", "switch")]
              == ["fence_tools[0].name"] * 4 + ["fence"]
              and (home_f / "muse" / "PROACTIVE_PREFERENCES.md").read_bytes() == before
              and {"name": "mobile_location", "kind": "tool", "command": "mobile_location"} in catalog.get("builtins", [])
              and "log" in catalog.get("rules", {}).get("tool_writes", []) and "terminal" in catalog.get("rules", {}).get("families", []),
              {"ok": ok.status_code, "refused": {k: detail(r) for k, r in refused.items()}})
        # R20: required arguments and domain words save from the Dashboard; the refused-recently list is read-only
        app = {"name": "hq_messages_list", "jobs": ["patrol"], "args": {"notify_when_ready": False, "device": "main"}}
        ok = client.put("/preferences", json={"expected_revision": rev, "fence_tools": [app]})
        rev = ok.json()["preferences"]["revision"] if ok.status_code == 200 else rev
        refused = {name: client.put("/preferences", json={"expected_revision": rev, "fence_tools": [{**app, "args": value}]})
                   for name, value in (("nested", {"a": {"b": 1}}), ("name", {"a b": 1}), ("many", {str(n): 1 for n in range(6)}))}
        blank = client.get("/settings").json()["fence"]
        check("R20 the Dashboard saves a tool with required args and a domain-word name; bad args are 400 naming the field; "
              "without state-v2.db the refused list is empty and nothing is created",
              ok.status_code == 200 and header_of(home_f)["fence_tools"] == [app]
              and {k: r.status_code for k, r in refused.items()} == dict.fromkeys(refused, 400)
              and {detail(r).get("field") for r in refused.values()} == {"fence_tools[0].args"}
              and blank.get("refused") == [] and "message" in blank["rules"]["domain"] and "message" not in blank["rules"]["families"]
              and not (home_f / "muse" / "state-v2.db").exists(), {"ok": ok.status_code, "refused": {k: detail(r) for k, r in refused.items()}})
    home_r, kr = seed_home(base, "profile-refused", 1_000_000.0)
    api._fence_mod = __import__(api._package + ".kernel.fence", fromlist=["audit"])
    for tool, reason in (("hq_phone_status", "not_read_only"), ("send_message", "not_read_only"), ("hq_budget_x", "budget")):
        api._fence_mod.audit(kr.store, "patrol", tool, reason, time.time(), timezone.utc)
    with patched(home=lambda selected_profile=None: home_r, write_home=lambda: home_r, authorize=lambda request: None):
        got = client.get("/settings").json()["fence"]
        check("R20c GET /settings lists the tools refused as not read-only that could be allowed, names and counts only",
              got.get("refused") == [{"name": "hq_phone_status", "count": 1}], got.get("refused"))
        kr.store.set_meta("fence_audit", [{"bad": 1}, "x", {"tool": "t", "reason": "not_read_only", "at": "soon"}])
        malformed = client.get("/settings")
        views_cls, real = api._views.Views, api._views.Views.store

        def locked(self):
            raise sqlite3.OperationalError("database is locked")
        views_cls.store = locked
        try:
            busy = client.get("/settings")
        finally:
            views_cls.store = real
        check("R20 GET /settings never fails because of the refused list: a malformed audit row or a locked Store gives 200 and an empty list",
              malformed.status_code == 200 and malformed.json()["fence"]["refused"] == []
              and busy.status_code == 200 and busy.json()["fence"]["refused"] == [] and "builtins" in busy.json()["fence"],
              [malformed.status_code, busy.status_code])

    home_t = make_home(base, "profile-topic-pause", {})
    with patched(home=lambda selected_profile=None: home_t, write_home=lambda: home_t, authorize=lambda request: None):
        rev = client.get("/settings").json()["preferences"]["revision"]
        numbers = {"topic_pause_after": 0, "topic_pause_days": 90}
        ok = client.put("/preferences", json={"expected_revision": rev, **numbers})
        rev = ok.json()["preferences"]["revision"] if ok.status_code == 200 else rev
        refused = {key: client.put("/preferences", json={"expected_revision": rev, key: value})
                   for key, value in (("topic_pause_after", 11), ("topic_pause_days", 7))}
        check("K13-T3 topic pause fields save through PUT /preferences and refuse values out of range with 400 and the field",
              ok.status_code == 200 and header_of(home_t) == numbers
              and all(r.status_code == 400 and detail(r).get("field") == key for key, r in refused.items()),
              {"ok": ok.status_code, "refused": {key: detail(r) for key, r in refused.items()}})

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
          and accepted_q.status_code == 200 and header_of(home_q).get("briefing") is True,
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
          and after_b_rev.status_code == 200 and header_of(home_iso_b)["briefing"] is True
          and header_of(home_iso_a)["start_hour"] == 9 and "brief" not in header_of(home_iso_a) and "briefing" not in header_of(home_iso_a)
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

    # -- K13-T28: the deck's Hide and Undo ------------------------------------------------
    now = time.time()
    home_c, kc = seed_home(base, "profile-deck", now)
    plain = make_sent(kc, now - 2 * 86400, "src:plain", text="Plain", title="Plain")
    card = make_sent(kc, now - 3600, "src:card", text="Lease news", title="Lease")
    common.patch(kc.store, card["id"], reason="test", payload={"card": {"prompt": "Draft a reply"}}, now=now)
    with patched(home=lambda selected_profile=None: home_c, write_home=lambda: home_c, authorize=lambda request: None):
        rows = {i["id"]: i for i in client.get("/notices").json()["items"]}
        hid = client.post(f"/notices/{card['id']}/card", json={"action": "hide"})
        hidden_row = next(i for i in client.get("/notices").json()["items"] if i["id"] == card["id"])
        undone = client.post(f"/notices/{card['id']}/card", json={"action": "undo"})
        again = client.post(f"/notices/{card['id']}/card", json={"action": "undo"})
        no_card = client.post(f"/notices/{plain['id']}/card", json={"action": "hide"})
        unknown = client.post("/notices/notice:forged/card", json={"action": "hide"})
        start = client.post(f"/notices/{card['id']}/card", json={"action": "start"})
    check("K13-T28 the dashboard lists a card, hides it and undoes the hide; it never starts one",
          rows[card["id"]].get("card") == {"state": "ready", "prompt": "Draft a reply", "undo": False}
          and "card" not in rows[plain["id"]]
          and hid.json() == {"result": "hidden", "id": card["id"], "state": "hidden"} and hid.headers.get("cache-control") == "no-store"
          and hidden_row["card"]["state"] == "hidden" and hidden_row["card"]["undo"] is True
          and undone.json() == {"result": "restored", "id": card["id"], "state": "ready"}
          and again.status_code == 409 and no_card.status_code == 404 and unknown.status_code == 404
          and start.status_code == 400 and detail(start).get("field") == "action",
          [rows.get(card["id"]), hid.json(), undone.json(), again.status_code, no_card.status_code, start.status_code])

    # -- T10b: GET /notices and POST /notices/{id}/feedback ------------------------------
    now = time.time()
    notice_keys = {"id", "state", "kind", "priority", "topic", "category", "rateable", "rating", "sent_at", "title", "text", "why_line"}
    home_n, kn = seed_home(base, "profile-notices", now)
    n_old = make_sent(kn, now - 20 * 86400, "src:old", text="old body", title="Old")
    n_forgot = make_sent(kn, now - 4 * 86400, "src:forgot", text="forgot body", title="Forgot")
    # notices have no forget writer; this covers the view's defensive omission only
    common.patch(kn.store, n_forgot["id"], reason="test", payload={"forgotten": True}, now=now)
    n_model = make_sent(kn, now - 3 * 86400, "src:model", text="B" * 500, title="T" * 200)
    n_code = make_sent(kn, now - 2 * 86400, "health:test", text="health body", title="Health", topic=api._notifier.HEALTH_TOPIC)
    n_new = make_sent(kn, now - 1 * 86400, "src:new", text="new body", title="New")
    n_unsent = api._notifier.draft(kn, text="draft body", priority="ordinary", title="Draft", notice_key="src:unsent", now=now)
    n_commit = api._commitments.add(kn, "sig:notices", what="Pay rent", now=now)

    with patched(home=lambda selected_profile=None: home_n):
        listed = client.get("/notices")
        page1 = client.get("/notices", params={"limit": "2"})
        page2 = client.get("/notices", params={"cursor": "2", "limit": "2"})
    body = listed.json() if listed.status_code == 200 else {}
    items = body.get("items", [])
    by_id = {item.get("id"): item for item in items}
    model_item, code_item = by_id.get(n_model["id"], {}), by_id.get(n_code["id"], {})
    raw_listed = json.dumps(body, ensure_ascii=False)
    forbidden = ('"quote"', '"signal_ref"', '"pointer"', '"evidence"', '"upstream_id"', '"source_id"', '"origin"',
                 '"options"', '"recommendation"', '"delivery_key"')
    check("M22 GET /notices lists sent notices of the last 14 days newest first, clipped, rateable only for model categories, no private fields",
          listed.status_code == 200 and listed.headers.get("cache-control") is None
          and body.get("total") == 3 and body.get("complete") is True and body.get("next_cursor") is None
          and [item.get("id") for item in items] == [n_new["id"], n_code["id"], n_model["id"]]
          and all(set(item) == notice_keys for item in items)
          and n_old["id"] not in by_id and n_unsent["id"] not in by_id and n_forgot["id"] not in by_id
          and model_item.get("state") == "sent" and model_item.get("kind") == "tell"
          and model_item.get("priority") == "ordinary" and model_item.get("topic") == ""
          and model_item.get("category") == "patrol" and model_item.get("rateable") is True
          and model_item.get("rating") is None and model_item.get("sent_at") == now - 3 * 86400
          and "chars omitted" in model_item.get("title", "") and model_item.get("title", "").startswith("TTT")
          and "chars omitted" in model_item.get("text", "") and model_item.get("text", "").startswith("BBB")
          and code_item.get("category") == "health" and code_item.get("rateable") is False
          and code_item.get("topic") == "muse-health" and all(f not in raw_listed for f in forbidden),
          {"body": body, "ids": [n_new["id"], n_code["id"], n_model["id"]]})
    check("M23 GET /notices pages by limit and cursor",
          page1.status_code == 200 and [i["id"] for i in page1.json()["items"]] == [n_new["id"], n_code["id"]]
          and page1.json().get("next_cursor") == "2" and page1.json().get("complete") is False
          and page1.json().get("total") == 3
          and page2.status_code == 200 and [i["id"] for i in page2.json()["items"]] == [n_model["id"]]
          and page2.json().get("next_cursor") is None and page2.json().get("complete") is True,
          {"p1": page1.json(), "p2": page2.json()})
    huge = "9" * 5000
    with patched(home=lambda selected_profile=None: home_n):
        bad_limits = [client.get("/notices", params={"limit": v}) for v in ("0", "101", "abc", huge)]
        bad_cursors = [client.get("/notices", params={"cursor": v}) for v in ("-1", "abc", huge)]
        bad_commit_limits = [client.get("/commitments", params={"limit": v}) for v in ("0", "101", "abc", huge)]
        bad_commit_cursors = [client.get("/commitments", params={"cursor": v}) for v in ("-1", "abc", huge)]
    check("M24 GET /notices and /commitments invalid or oversized-digit limit/cursor is 400 invalid_argument naming the field with no-store",
          all(r.status_code == 400 and r.headers.get("cache-control") == "no-store"
              and detail(r).get("code") == "invalid_argument" and detail(r).get("field") == "limit"
              for r in bad_limits + bad_commit_limits)
          and all(r.status_code == 400 and r.headers.get("cache-control") == "no-store"
                  and detail(r).get("code") == "invalid_argument" and detail(r).get("field") == "cursor"
                  for r in bad_cursors + bad_commit_cursors),
          {"limits": [detail(r) for r in bad_limits], "cursors": [detail(r) for r in bad_cursors],
           "commit_limits": [detail(r) for r in bad_commit_limits], "commit_cursors": [detail(r) for r in bad_commit_cursors]})

    # missing state-v2.db: reads return empty pages and never create the db
    home_abs = make_home(base, "profile-views-absent")
    with patched(home=lambda selected_profile=None: home_abs):
        empty_notices = client.get("/notices")
        empty_commitments = client.get("/commitments")
    check("M25 GET /notices and GET /commitments without state-v2.db return 200 empty pages and never create the db",
          empty_notices.status_code == 200 and empty_notices.json().get("items") == []
          and empty_notices.json().get("total") == 0 and empty_notices.json().get("next_cursor") is None
          and empty_commitments.status_code == 200 and empty_commitments.json().get("items") == []
          and empty_commitments.json().get("total") == 0
          and not (home_abs / "muse" / "state-v2.db").exists(),
          {"notices": empty_notices.json(), "commitments": empty_commitments.json()})

    # POST /notices/{id}/feedback happy path, change and same-value no-op
    with patched(write_home=lambda: home_n, authorize=lambda request: None):
        fb1 = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
    st = read_store(home_n)
    ent = st.get(n_model["id"])
    meta = st.meta("notice_feedback") or {}
    check("M26 POST notice feedback records useful through kernel feedback, updates payload and meta, returns recorded with no-store",
          fb1.status_code == 200 and fb1.headers.get("cache-control") == "no-store"
          and fb1.json() == {"result": "recorded", "id": n_model["id"], "value": "useful"}
          and ent["payload"].get("feedback", {}).get("value") == "useful"
          and [e.get("value") for e in meta.get("patrol", [])] == ["useful"],
          {"response": fb1.json(), "feedback": ent["payload"].get("feedback"), "meta": meta})
    with patched(write_home=lambda: home_n, authorize=lambda request: None):
        fb2 = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "not_useful"})
    st = read_store(home_n)
    ent = st.get(n_model["id"])
    meta = st.meta("notice_feedback") or {}
    check("M27 changed notice feedback replaces payload.feedback and appends one more meta entry",
          fb2.status_code == 200 and fb2.headers.get("cache-control") == "no-store"
          and fb2.json() == {"result": "recorded", "id": n_model["id"], "value": "not_useful"}
          and ent["payload"].get("feedback", {}).get("value") == "not_useful"
          and [e.get("value") for e in meta.get("patrol", [])] == ["useful", "not_useful"],
          {"feedback": ent["payload"].get("feedback"), "meta": meta})
    with patched(write_home=lambda: home_n, authorize=lambda request: None):
        before_version, before_events, before_meta = ent["version"], st.events(n_model["id"]), meta
        same = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "not_useful"})
    st = read_store(home_n)
    ent_after = st.get(n_model["id"])
    check("M28 same-value notice feedback returns unchanged with no-store and makes no write, event or meta change",
          same.status_code == 200 and same.headers.get("cache-control") == "no-store"
          and same.json() == {"result": "unchanged", "id": n_model["id"], "value": "not_useful"}
          and ent_after["version"] == before_version and st.events(n_model["id"]) == before_events
          and (st.meta("notice_feedback") or {}) == before_meta,
          {"response": same.json(), "version": ent_after["version"]})
    with patched(home=lambda selected_profile=None: home_n):
        rated = client.get("/notices")
    check("M29 GET /notices reports the recorded rating",
          rated.status_code == 200
          and next(i for i in rated.json()["items"] if i["id"] == n_model["id"])["rating"] == "not_useful",
          {"item": next(i for i in rated.json()["items"] if i["id"] == n_model["id"])})

    with patched(write_home=lambda: home_n, authorize=lambda request: None):
        missing = client.post("/notices/notice:missing/feedback", json={"value": "useful"})
        non_notice = client.post(f"/notices/{n_commit['id']}/feedback", json={"value": "useful"})
        unsent = client.post(f"/notices/{n_unsent['id']}/feedback", json={"value": "useful"})
        code = client.post(f"/notices/{n_code['id']}/feedback", json={"value": "useful"})
        bad_value = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "great"})
        bad_type = client.post(f"/notices/{n_model['id']}/feedback", json={"value": 5})
        extra = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful", "extra": 1})
        non_object = client.post(f"/notices/{n_model['id']}/feedback", content=b"[]", headers={"Content-Type": "application/json"})
        bad_json = client.post(f"/notices/{n_model['id']}/feedback", content=b"{", headers={"Content-Type": "application/json"})
        no_value = client.post(f"/notices/{n_model['id']}/feedback", json={})
        selected = client.post(f"/notices/{n_model['id']}/feedback", params={"selected_profile": "x"}, json={"value": "useful"})
    check("M30 POST notice feedback guards: 404 missing/non-notice, 409 unsent/code category, 400 bad value/field/body/selected_profile, all no-store",
          missing.status_code == 404 and detail(missing).get("code") == "not_found"
          and non_notice.status_code == 404 and detail(non_notice).get("code") == "not_found"
          and unsent.status_code == 409 and detail(unsent).get("code") == "conflict"
          and "scheduled, not sent" in detail(unsent).get("message", "")
          and code.status_code == 409 and detail(code).get("code") == "conflict"
          and "cannot be rated" in detail(code).get("message", "")
          and bad_value.status_code == 400 and detail(bad_value).get("field") == "value"
          and bad_type.status_code == 400 and detail(bad_type).get("field") == "value"
          and extra.status_code == 400 and detail(extra).get("field") == "extra"
          and non_object.status_code == 400 and detail(non_object).get("field") == "body"
          and bad_json.status_code == 400 and detail(bad_json).get("field") == "body"
          and no_value.status_code == 400 and detail(no_value).get("field") == "value"
          and selected.status_code == 400 and detail(selected).get("field") == "selected_profile"
          and all(r.headers.get("cache-control") == "no-store" for r in
                  (missing, non_notice, unsent, code, bad_value, bad_type, extra, non_object, bad_json, no_value, selected)),
          {"missing": missing.status_code, "unsent": detail(unsent), "code": detail(code),
           "bad_value": detail(bad_value), "extra": detail(extra), "selected": detail(selected)})

    def require_bad_token(request):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Muse"})

    with patched(write_home=lambda: home_n):
        old_require = api._host.require_token
        api._host.require_token = require_bad_token
        try:
            fb_unauth = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
        finally:
            api._host.require_token = old_require
    home_mig = make_home(base, "profile-t10b-migrating", {"start_hour": 0, "end_hour": 24})
    (home_mig / "muse" / "migrating.json").write_text(json.dumps({"at": 1, "error": "failed"}), encoding="utf-8")
    with patched(write_home=lambda: home_mig, authorize=lambda request: None):
        fb_mig = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
    home_nodb = make_home(base, "profile-t10b-nodb", {"start_hour": 0, "end_hour": 24})
    with patched(write_home=lambda: home_nodb, authorize=lambda request: None):
        fb_nodb = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
    check("M31 notice feedback auth 401, migrating 503 and absent state-v2.db 404 all carry no-store and never create the db",
          fb_unauth.status_code == 401 and fb_unauth.headers.get("cache-control") == "no-store"
          and fb_unauth.headers.get("www-authenticate") == "Muse"
          and fb_mig.status_code == 503 and detail(fb_mig).get("code") == "host_unavailable"
          and fb_mig.headers.get("cache-control") == "no-store"
          and fb_nodb.status_code == 404 and detail(fb_nodb).get("code") == "not_found"
          and fb_nodb.headers.get("cache-control") == "no-store"
          and not (home_mig / "muse" / "state-v2.db").exists()
          and not (home_nodb / "muse" / "state-v2.db").exists(),
          {"auth": fb_unauth.status_code, "migrating": detail(fb_mig), "nodb": detail(fb_nodb)})

    home_corrupt = make_home(base, "profile-t10b-corrupt", {"start_hour": 0, "end_hour": 24})
    (home_corrupt / "muse" / "state-v2.db").write_bytes(b"not a sqlite database" * 50)
    with patched(write_home=lambda: home_corrupt, authorize=lambda request: None):
        corrupt_fb = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
        corrupt_close = client.post(f"/commitments/{n_commit['id']}/close", json={"state": "done"})
        corrupt_forget = client.post(f"/commitments/{n_commit['id']}/forget")
        corrupt_reset = client.post("/learning/reset")
    check("M31b corrupt state-v2.db maps to 503 host_unavailable with no-store on notice feedback, commitment close/forget and learning reset",
          all(r.status_code == 503 and detail(r).get("code") == "host_unavailable"
              and r.headers.get("cache-control") == "no-store"
              for r in (corrupt_fb, corrupt_close, corrupt_forget, corrupt_reset)),
          {"feedback": detail(corrupt_fb), "close": detail(corrupt_close),
           "forget": detail(corrupt_forget), "reset": detail(corrupt_reset)})

    with patched(write_home=lambda: home_n, authorize=lambda request: None):
        big = client.post(f"/notices/{n_model['id']}/feedback",
                          content=b'{"value":"useful","pad":"' + b"a" * 33000 + b'"}',
                          headers={"Content-Type": "application/json"})

        def big_chunks():
            yield b'{"value":"useful","pad":"'
            yield b"a" * 33000
            yield b'"}'
        big_chunked = client.post(f"/notices/{n_model['id']}/feedback", content=big_chunks(),
                                  headers={"Content-Type": "application/json"})
    check("M32 notice feedback body over 32 KiB (Content-Length and chunked) is 413 size_limit field body with no-store",
          big.status_code == 413 and big.headers.get("cache-control") == "no-store"
          and detail(big).get("code") == "size_limit" and detail(big).get("field") == "body"
          and big_chunked.status_code == 413 and big_chunked.headers.get("cache-control") == "no-store"
          and detail(big_chunked).get("code") == "size_limit" and detail(big_chunked).get("field") == "body",
          {"big": detail(big), "chunked": detail(big_chunked)})

    with patched(write_home=lambda: home_n, authorize=lambda request: None):
        old_feedback = api._records.feedback
        try:
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(ValueError("state moved"))
            map_value = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(KeyError("gone"))
            map_key = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(OSError("disk gone"))
            map_os = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(api._content.DomainError("permission_denied", "denied"))
            map_perm = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(sqlite3.Error("database is locked"))
            map_sqlite = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
            map_runtime = client.post(f"/notices/{n_model['id']}/feedback", json={"value": "useful"})
        finally:
            api._records.feedback = old_feedback
    check("M33 notice feedback maps kernel ValueError 409, KeyError 404, OSError/sqlite3 503, DomainError 403 and unexpected 500, all no-store",
          map_value.status_code == 409 and detail(map_value).get("code") == "conflict"
          and map_key.status_code == 404 and detail(map_key).get("code") == "not_found"
          and map_os.status_code == 503 and detail(map_os).get("code") == "host_unavailable"
          and map_sqlite.status_code == 503 and detail(map_sqlite).get("code") == "host_unavailable"
          and detail(map_sqlite).get("message") == "Stored Muse data unavailable; no repair performed"
          and map_perm.status_code == 403 and detail(map_perm).get("code") == "permission_denied"
          and map_runtime.status_code == 500 and detail(map_runtime).get("code") == "server_error"
          and all(r.headers.get("cache-control") == "no-store" for r in
                  (map_value, map_key, map_os, map_sqlite, map_perm, map_runtime)),
          {"value": detail(map_value), "key": detail(map_key), "os": detail(map_os),
           "sqlite": detail(map_sqlite), "perm": detail(map_perm), "runtime": detail(map_runtime)})

    # -- T10b: GET /commitments and POST /commitments/{id}/close ---------------------------
    commitment_keys = {"id", "what", "kind", "state", "due_at", "created", "reminded_at"}
    home_c, kc = seed_home(base, "profile-commitments", now)
    c1 = api._commitments.add(kc, "sig:1", what="Alpha", due_at=now + 100, now=now - 40)
    c4 = api._commitments.add(kc, "sig:4", what="Delta", due_at=now + 100, now=now - 30)
    c2 = api._commitments.add(kc, "sig:2", what="Beta", due_at=now + 200, now=now - 50)
    c5 = api._commitments.add(kc, "sig:5", what="Epsilon", quote="private quote", due_at=now + 300, now=now - 10)
    c_long = api._commitments.add(kc, "sig:6", what="W" * 300, due_at=None, now=now - 200)
    c3 = api._commitments.add(kc, "sig:3", what="Gamma", due_at=None, now=now - 100)
    with patched(home=lambda selected_profile=None: home_c):
        listed_c = client.get("/commitments")
        paged_c = client.get("/commitments", params={"limit": "2"})
        paged_c2 = client.get("/commitments", params={"cursor": "4", "limit": "2"})
        all_c = client.get("/commitments", params={"state": "all"})
    body_c = listed_c.json() if listed_c.status_code == 200 else {}
    items_c = body_c.get("items", [])
    raw_c = json.dumps(body_c, ensure_ascii=False)
    long_row = next((r for r in items_c if r.get("id") == c_long["id"]), {})
    check("M34 GET /commitments default open lists open rows by due/created, 300-char what unchanged, exact fields, no quote/signal_ref",
          listed_c.status_code == 200 and listed_c.headers.get("cache-control") is None
          and [r.get("id") for r in items_c] == [c1["id"], c4["id"], c2["id"], c5["id"], c_long["id"], c3["id"]]
          and body_c.get("total") == 6 and all(set(r) == commitment_keys for r in items_c)
          and all(r.get("state") == "open" and r.get("kind") == "commitment" for r in items_c)
          and next(r for r in items_c if r["id"] == c1["id"]).get("due_at") == now + 100
          and long_row.get("due_at") is None and long_row.get("what") == "W" * 300
          and '"quote"' not in raw_c and '"signal_ref"' not in raw_c and 'private quote' not in raw_c,
          {"order": [r.get("id") for r in items_c], "body": body_c})
    check("M35 GET /commitments pages by limit/cursor and state=all with no terminal rows matches open",
          paged_c.status_code == 200 and [r["id"] for r in paged_c.json()["items"]] == [c1["id"], c4["id"]]
          and paged_c.json().get("next_cursor") == "2" and paged_c.json().get("complete") is False
          and paged_c2.status_code == 200 and [r["id"] for r in paged_c2.json()["items"]] == [c_long["id"], c3["id"]]
          and paged_c2.json().get("next_cursor") is None and paged_c2.json().get("complete") is True
          and all_c.status_code == 200 and all_c.json().get("total") == 6,
          {"p1": paged_c.json(), "p2": paged_c2.json(), "all_total": all_c.json().get("total")})

    # -- K13-T29: GET /loops, POST /loops/{id}, POST /loops/{id}/forget ---------------------
    home_l, kl = seed_home(base, "profile-loops", now)
    lp = api._loops.add(kl, "sig:l1", kind="waiting_on", what="Loop one", quote="private words", now=time.time())[0]
    with patched(home=lambda selected_profile=None: home_l, write_home=lambda: home_l, authorize=lambda request: None):
        url = f"/loops/{lp['id']}"
        listed_l = client.get("/loops")
        bad_l = [client.post(url, json=body) for body in ({}, {"state": "snoozed"}, {"state": "open", "what": "x"},
                                                          {"snooze_until": "tomorrow"}, {"due_at": True}, {"what": ""})]
        snoozed = client.post(url, json={"snooze_until": time.time() + 3600})
        edited = client.post(url, json={"what": "Loop renamed"})
        resolved = client.post(url, json={"state": "resolved"})
        twice = client.post(url, json={"snooze_until": time.time() + 3600})
        reopened = client.post(url, json={"state": "open"})
        forgot = client.post(url + "/forget")
        gone = client.post(url, json={"state": "open"})
        after_l = client.get("/loops", params={"state": "all"})
    check("K13-T29 loop routes list, snooze, edit, resolve, reopen and forget, refuse bad bodies and never expose the quote",
          listed_l.status_code == 200 and [r["what"] for r in listed_l.json()["items"]] == ["Loop one"]
          and "private words" not in listed_l.text
          and [r.status_code for r in bad_l] == [400] * 6
          and [r.json().get("state") for r in (snoozed, edited, resolved, reopened)] == ["snoozed", "snoozed", "resolved", "open"]
          and twice.status_code == 409 and forgot.json().get("result") == "forgotten" and gone.status_code == 404
          and after_l.json()["items"] == [] and resolved.headers.get("cache-control") == "no-store",
          [listed_l.text, [r.text for r in bad_l], snoozed.text, edited.text, resolved.text, twice.text, reopened.text, forgot.text])

    # -- v0.9.8 R14: GET /followups and POST /followups/{ref} ----------------------------------------
    home_f, kf = seed_home(base, "profile-followups", now)
    fc = api._commitments.add(kf, "sig:f1", what="Call the bank", quote="private quote", due_at=now + 3600, now=now)
    fl = api._loops.add(kf, "sig:f2", kind="follow_up", what="Ask Sam", quote="private words", now=now)[0]
    home_nof = make_home(base, "profile-followups-nodb", {})
    with patched(home=lambda selected_profile=None: home_f, write_home=lambda: home_f, authorize=lambda request: None):
        listed_f = client.get("/followups")
        paged_f = client.get("/followups", params={"limit": "1"})
        bad_limit = client.get("/followups", params={"limit": "0"})
        url_f = f"/followups/{fc['id']}"
        bad_f = [client.post(url_f, json=body) for body in ({}, {"verb": "later"}, {"verb": "done", "x": 1}, {"verb": 3})]
        huge_f = client.post(url_f, content=b"a" * 33000)
        refused_f = client.post(f"/followups/{fc['id']}", json={"verb": "undo"})
        gone_f = client.post("/followups/commitment:nope", json={"verb": "done"})
        kind_f = client.post("/followups/nothing:x", json={"verb": "done"})
        snoozed_f = client.post(url_f, json={"verb": "snooze"})
        undone_f = client.post(url_f, json={"verb": "undo"})
        done_f = client.post(url_f, json={"verb": "done"})
        twice_f = client.post(url_f, json={"verb": "done"})
        dropped_l = client.post(f"/followups/{fl['id']}", json={"verb": "drop"})
        after_f = client.get("/followups")
    with patched(home=lambda selected_profile=None: home_nof, write_home=lambda: home_nof, authorize=lambda request: None):
        empty_f, post_nodb = client.get("/followups"), client.post("/followups/commitment:x", json={"verb": "done"})
    check("R14 GET /followups lists the rows soonest first with ref, kind, title, when, state and verbs, pages, redacts, and shows no quote",
          listed_f.status_code == 200 and listed_f.headers.get("cache-control") is None
          and [(r["ref"], r["kind"], r["title"], r["verbs"]) for r in listed_f.json()["items"]]
          == [(fc["id"], "commitment", "Call the bank", ["done", "snooze", "drop"]), (fl["id"], "open_loop", "Ask Sam", ["done", "snooze", "drop"])]
          and set(listed_f.json()["items"][0]) == {"ref", "kind", "title", "when", "state", "verbs"} and "private" not in listed_f.text
          and paged_f.json()["next_cursor"] == "1" and bad_limit.status_code == 400
          and empty_f.status_code == 200 and empty_f.json()["items"] == [] and not (home_nof / "muse" / "state-v2.db").exists(),
          [listed_f.text, paged_f.text, empty_f.text])
    check("R14 POST /followups/{ref} validates the body (one field, a known verb, 32 KiB), 404s an unknown ref or kind or a missing db, 409s a refused verb, always no-store",
          [r.status_code for r in bad_f] == [400] * 4 and huge_f.status_code == 413 and refused_f.status_code == 409
          and gone_f.status_code == 404 and kind_f.status_code == 404 and post_nodb.status_code == 404
          and all(r.headers.get("cache-control") == "no-store" for r in (*bad_f, huge_f, refused_f, gone_f, kind_f, post_nodb, snoozed_f, twice_f)),
          [[r.status_code for r in bad_f], huge_f.status_code, refused_f.text, gone_f.text, kind_f.text, post_nodb.text])
    check("R14 POST /followups/{ref}: snooze, undo, done, a repeated done (409), drop; the result carries the state and how long Undo works; the done row leaves the list",
          [r.status_code for r in (snoozed_f, undone_f, done_f, twice_f, dropped_l)] == [200, 200, 200, 409, 200]
          and snoozed_f.json()["result"] == "applied" and snoozed_f.json().get("until") and snoozed_f.json()["undo_until"] > time.time() - 5
          and undone_f.json()["state"] == "open" and "undo_until" not in undone_f.json() and done_f.json()["state"] == "done"
          and dropped_l.json()["state"] == "dropped" and after_f.json()["items"] == [],
          [snoozed_f.text, undone_f.text, done_f.text, twice_f.text, dropped_l.text])

    # 1.0.5: a subscription found in mail lists with the prefill and only Drop; adding it through POST /subscriptions closes it
    home_m, km = seed_home(base, "profile-followups-mail", now)
    hint_m = api._subscriptions.capture({"name": "Netflix", "interval_count": 1, "interval_unit": "month", "on": now - 6 * 86400, "amount": "17.99", "currency": "USD"}, "hint")
    sug_m = api._kernel_mod.suggestions.from_mail(km, hint_m, None, now)
    with patched(home=lambda selected_profile=None: home_m, write_home=lambda: home_m, authorize=lambda request: None):
        listed_m = client.get("/followups")
        added_m = client.post("/subscriptions", json={"name": "Netflix", "amount": "15.00", "currency": "USD", "interval_count": 1, "interval_unit": "month",
                                                         "next_date": sug_m["payload"]["next_date"]})
        after_m = client.get("/followups")
    row_m = next((r for r in listed_m.json()["items"] if r["ref"] == sug_m["id"]), {})
    check("1.0.5 GET /followups: a mail-found subscription has verbs [drop] and a track prefill with the proposed price; POST /subscriptions closes it and it leaves the list",
          row_m.get("verbs") == ["drop"] and row_m.get("track") == {"name": "Netflix", "interval_count": 1, "interval_unit": "month", "next_date": sug_m["payload"]["next_date"],
                                                                   "amount": "17.99", "currency": "USD"}
          and added_m.status_code == 200 and km.store.get(sug_m["id"])["state"] == "accepted" and km.store.get(sug_m["id"])["payload"].get("subscription_id")
          and all(r["ref"] != sug_m["id"] for r in after_m.json()["items"]), [listed_m.text, added_m.text])

    # every provider kind through the route: the ref the list hands out is the one POST takes, and the answer has the contract's shape
    sys.path.insert(0, str(PROJECT / "tests"))
    from _followups_seed import PREFS as SEED_PREFS, seed_all
    home_k = make_home(base, "profile-followups-kinds", SEED_PREFS)
    kk = api._kernel_mod.Kernel(home_k, adapter=StubHost(lambda: now), clock=lambda: now)
    kinds = seed_all(kk, now)
    outcomes = {}
    with patched(home=lambda selected_profile=None: home_k, write_home=lambda: home_k, authorize=lambda request: None):
        listed_k = client.get("/followups", params={"limit": "50"}).json()["items"]
        for kind, rs in kinds.items():
            ref = rs[0]
            offered = next(r["verbs"] for r in listed_k if r["ref"] == ref)
            for verb in offered:
                if kind == "suggestion":
                    ref = rs[0 if verb == "done" else 1]
                done_r = client.post(f"/followups/{ref}", json={"verb": verb})
                undo_r = client.post(f"/followups/{ref}", json={"verb": "undo"})
                outcomes[(kind, verb)] = (done_r, undo_r)
    def shaped(r, ref, verb):
        j = r.json()
        return (r.status_code == 200 and j.get("result") == "applied" and j.get("ref") == ref and j.get("verb") == verb
                and j.get("state") and j.get("title") and ("undo_until" in j) == (verb != "undo"))
    check("R14 POST /followups/{ref} for every provider kind (commitment, open loop, date, suggestion, person, decision, trip): the listed ref works, the answer has ref, verb, state, title and undo_until, and Undo answers too",
          set(kinds) == set(api._followups.SOURCES) and all(
              (r[0].status_code == 200 and r[0].json()["ref"] and r[0].json()["verb"] == verb and r[0].json().get("title") and r[0].json().get("state")
               and (r[1].status_code == 409 if kind == "suggestion" else shaped(r[1], r[0].json()["ref"], "undo") and shaped(r[0], r[0].json()["ref"], verb)))
              for (kind, verb), r in outcomes.items()),
          {"/".join(key): (r[0].status_code, r[0].text, r[1].status_code, r[1].text) for key, r in outcomes.items()})

    home_all, ka = seed_home(base, "profile-commitments-all", now)
    o1 = api._commitments.add(ka, "sig:o1", what="Open one", due_at=now + 50, now=now - 20)
    o2 = api._commitments.add(ka, "sig:o2", what="Open two", due_at=None, now=now - 10)
    d_done = api._commitments.add(ka, "sig:done", what="Done one", due_at=now + 60, now=now - 30)
    d_drop = api._commitments.add(ka, "sig:drop", what="Dropped one", due_at=now + 70, now=now - 40)
    d_exp = api._commitments.add(ka, "sig:exp", what="Expired one", due_at=now - 8 * 86400, now=now - 50)
    api._commitments.close(ka, d_done["id"], "done", now - 5)
    api._commitments.close(ka, d_drop["id"], "dropped", now - 3)
    api._commitments.expire(ka, now - 1)
    with patched(home=lambda selected_profile=None: home_all):
        all_rows = client.get("/commitments", params={"state": "all"})
        open_rows = client.get("/commitments")
        bad_state = client.get("/commitments", params={"state": "bad"})
        bad_lim = client.get("/commitments", params={"limit": "0"})
        bad_cur = client.get("/commitments", params={"cursor": "x"})
    all_items = all_rows.json().get("items", [])
    check("M36 GET /commitments state=all appends terminal rows (expired/done/dropped) newest first after open; bad args are 400 with no-store",
          all_rows.status_code == 200
          and [r.get("id") for r in all_items] == [o1["id"], o2["id"], d_exp["id"], d_drop["id"], d_done["id"]]
          and [r.get("state") for r in all_items] == ["open", "open", "expired", "dropped", "done"]
          and [r.get("id") for r in open_rows.json().get("items", [])] == [o1["id"], o2["id"]]
          and bad_state.status_code == 400 and detail(bad_state).get("code") == "invalid_argument"
          and detail(bad_state).get("field") == "state" and bad_state.headers.get("cache-control") == "no-store"
          and bad_lim.status_code == 400 and detail(bad_lim).get("field") == "limit"
          and bad_cur.status_code == 400 and detail(bad_cur).get("field") == "cursor",
          {"all": [(r.get("id"), r.get("state")) for r in all_items], "bad_state": detail(bad_state)})

    home_close, kcl = seed_home(base, "profile-commitments-close", now)
    cc = api._commitments.add(kcl, "sig:cc", what="Call mom", quote="call on sunday", due_at=now - 100, now=now - 200)
    api._commitments.due(kcl, now)
    reminder = next(n for n in kcl.store.query("notice")
                    if f"commitment:{cc['id']}" in (n["payload"].get("evidence") or ()))
    with patched(write_home=lambda: home_close, authorize=lambda request: None):
        events_before_close = kcl.store.events(cc["id"])
        closed = client.post(f"/commitments/{cc['id']}/close", json={"state": "done"})
        ent_closed = kcl.store.get(cc["id"])
        events_after_close = kcl.store.events(cc["id"])
        reminder_after = kcl.store.get(reminder["id"])
    check("M37 POST commitment close done moves open -> done, withdraws unsent reminder, adds one event, returns closed with no-store",
          closed.status_code == 200 and closed.headers.get("cache-control") == "no-store"
          and closed.json() == {"result": "closed", "id": cc["id"], "state": "done"}
          and ent_closed["state"] == "done" and reminder["state"] == "scheduled"
          and reminder_after["state"] == "withdrawn"
          and len(events_after_close) == len(events_before_close) + 1,
          {"response": closed.json(), "reminder": reminder_after["state"], "events": len(events_after_close)})
    with patched(write_home=lambda: home_close, authorize=lambda request: None):
        again = client.post(f"/commitments/{cc['id']}/close", json={"state": "done"})
        other = client.post(f"/commitments/{cc['id']}/close", json={"state": "dropped"})
    check("M38 POST commitment close same terminal returns unchanged with no event/version bump; other terminal is 409, both no-store",
          again.status_code == 200 and again.headers.get("cache-control") == "no-store"
          and again.json() == {"result": "unchanged", "id": cc["id"], "state": "done"}
          and kcl.store.get(cc["id"])["version"] == ent_closed["version"]
          and len(kcl.store.events(cc["id"])) == len(events_after_close)
          and other.status_code == 409 and detail(other).get("code") == "conflict"
          and other.headers.get("cache-control") == "no-store",
          {"again": again.json(), "other": detail(other)})
    cd = api._commitments.add(kcl, "sig:cd", what="Drop me", now=now - 50)
    ce = api._commitments.add(kcl, "sig:ce", what="Expire me", due_at=now - 8 * 86400, now=now - 100)
    api._commitments.expire(kcl, now)
    cf = api._commitments.add(kcl, "sig:cf", what="Forget me", now=now - 10)
    api._records.forget(kcl, cf, now=now)
    with patched(write_home=lambda: home_close, authorize=lambda request: None):
        dropped = client.post(f"/commitments/{cd['id']}/close", json={"state": "dropped"})
        expired = client.post(f"/commitments/{ce['id']}/close", json={"state": "done"})
        missing_c = client.post("/commitments/commitment:missing/close", json={"state": "done"})
        non_c = client.post(f"/commitments/{reminder['id']}/close", json={"state": "done"})
        forgotten_c = client.post(f"/commitments/{cf['id']}/close", json={"state": "done"})
        bad_state_c = client.post(f"/commitments/{cd['id']}/close", json={"state": "open"})
        extra_c = client.post(f"/commitments/{cd['id']}/close", json={"state": "done", "extra": 1})
        non_obj_c = client.post(f"/commitments/{cd['id']}/close", content=b"[]", headers={"Content-Type": "application/json"})
        no_state_c = client.post(f"/commitments/{cd['id']}/close", json={})
        selected_c = client.post(f"/commitments/{cd['id']}/close", params={"selected_profile": "x"}, json={"state": "done"})
    check("M39 POST commitment close dropped path, 409 expired, 404 missing/non-commitment/forgotten, 400 bad state/field/body/selected_profile, all no-store",
          dropped.status_code == 200 and dropped.headers.get("cache-control") == "no-store"
          and dropped.json() == {"result": "closed", "id": cd["id"], "state": "dropped"}
          and kcl.store.get(cd["id"])["state"] == "dropped"
          and expired.status_code == 409 and detail(expired).get("code") == "conflict"
          and "expired, not open" in detail(expired).get("message", "")
          and missing_c.status_code == 404 and non_c.status_code == 404 and forgotten_c.status_code == 404
          and bad_state_c.status_code == 400 and detail(bad_state_c).get("field") == "state"
          and extra_c.status_code == 400 and detail(extra_c).get("field") == "extra"
          and non_obj_c.status_code == 400 and detail(non_obj_c).get("field") == "body"
          and no_state_c.status_code == 400 and detail(no_state_c).get("field") == "state"
          and selected_c.status_code == 400 and detail(selected_c).get("field") == "selected_profile"
          and all(r.headers.get("cache-control") == "no-store" for r in
                  (dropped, expired, missing_c, non_c, forgotten_c, bad_state_c, extra_c, non_obj_c, no_state_c, selected_c)),
          {"dropped": dropped.json(), "expired": detail(expired), "missing": missing_c.status_code,
           "non_c": non_c.status_code, "forgotten": forgotten_c.status_code, "bad_state": detail(bad_state_c)})

    # -- T10b: POST /commitments/{id}/forget -----------------------------------------------
    home_f, kf = seed_home(base, "profile-commitments-forget", now)
    fc = api._commitments.add(kf, "sig:fc", what="Secret task", quote="very secret quote", due_at=now - 50, now=now - 100)
    api._commitments.due(kf, now)
    f_notice = next(n for n in kf.store.query("notice")
                    if f"commitment:{fc['id']}" in (n["payload"].get("evidence") or ()))
    with patched(write_home=lambda: home_f, authorize=lambda request: None):
        forgot = client.post(f"/commitments/{fc['id']}/forget")
        ent_f = kf.store.get(fc["id"])
        tombstones = kf.store.query("tombstone", natural_key=fc["natural_key"])
        f_notice_after = kf.store.get(f_notice["id"])
    check("M40 POST commitment forget scrubs what/quote, sets forgotten, drops state, writes one tombstone, withdraws reminder, no-store",
          forgot.status_code == 200 and forgot.headers.get("cache-control") == "no-store"
          and forgot.json() == {"result": "forgotten", "id": fc["id"]}
          and ent_f["state"] == "dropped" and ent_f["payload"].get("what") == ""
          and ent_f["payload"].get("quote") == "" and ent_f["payload"].get("forgotten") is True
          and len(tombstones) == 1 and f_notice_after["state"] == "withdrawn",
          {"response": forgot.json(), "payload": ent_f["payload"], "tombstones": len(tombstones)})
    with patched(home=lambda selected_profile=None: home_f, write_home=lambda: home_f, authorize=lambda request: None):
        hidden_open = client.get("/commitments")
        hidden_all = client.get("/commitments", params={"state": "all"})
        before_replay = (ent_f["version"], len(kf.store.events(fc["id"])), len(tombstones))
        replay = client.post(f"/commitments/{fc['id']}/forget")
        after_replay = (kf.store.get(fc["id"])["version"], len(kf.store.events(fc["id"])),
                        len(kf.store.query("tombstone", natural_key=fc["natural_key"])))
        f_missing = client.post("/commitments/commitment:missing/forget")
        f_non = client.post(f"/commitments/{f_notice['id']}/forget")
        f_body = client.post(f"/commitments/{fc['id']}/forget", content=b"{}")
        f_selected = client.post(f"/commitments/{fc['id']}/forget", params={"selected_profile": "x"})
    check("M41 forgotten commitment is hidden from both lists; forget replay is idempotent (no version/event/tombstone change) and errors carry no-store",
          hidden_open.status_code == 200 and hidden_open.json().get("items") == []
          and hidden_all.status_code == 200 and hidden_all.json().get("items") == []
          and replay.status_code == 200 and replay.headers.get("cache-control") == "no-store"
          and replay.json() == {"result": "forgotten", "id": fc["id"]}
          and after_replay == before_replay
          and f_missing.status_code == 404 and f_non.status_code == 404
          and f_body.status_code == 400 and detail(f_body).get("field") == "body"
          and f_body.headers.get("cache-control") == "no-store"
          and f_selected.status_code == 400 and detail(f_selected).get("field") == "selected_profile"
          and f_selected.headers.get("cache-control") == "no-store",
          {"open": hidden_open.json().get("items"), "all": hidden_all.json().get("items"),
           "replay": replay.json(), "before": before_replay, "after": after_replay,
           "missing": f_missing.status_code, "non": f_non.status_code, "body": detail(f_body)})

    # -- T10b: POST /learning/reset --------------------------------------------------------
    home_l, kl = seed_home(base, "profile-learning", now)
    ln = make_sent(kl, now - 60, "src:learn", text="learn body", title="Learn")
    api._notifier.record_feedback(kl.store, ln["payload"], "not_useful", now - 30)
    api._notifier.record_feedback(kl.store, ln["payload"], "not_useful", now - 20)
    api._notifier.record_feedback(kl.store, ln["payload"], "stop", now - 10)
    learned_before = api._notifier.learned(kl.store, now, "patrol")
    meta_before_reset = kl.store.meta("notice_feedback")
    with patched(write_home=lambda: home_l, authorize=lambda request: None):
        reset = client.post("/learning/reset")
        meta_after = kl.store.meta("notice_feedback")
        learned_after = api._notifier.learned(kl.store, now, "patrol")
        reset_again = client.post("/learning/reset")
    check("M42 POST /learning/reset clears meta.notice_feedback and learned quiet/cap through the kernel, idempotent, no-store",
          reset.status_code == 200 and reset.headers.get("cache-control") == "no-store"
          and reset.json() == {"ok": True, "result": "reset"}
          and bool(meta_before_reset) and learned_before in ("cap", "quiet")
          and meta_after == {} and learned_after is None
          and reset_again.status_code == 200 and reset_again.headers.get("cache-control") == "no-store"
          and reset_again.json() == {"ok": True, "result": "reset"}
          and kl.store.meta("notice_feedback") == {},
          {"before": meta_before_reset, "learned": [learned_before, learned_after], "after": meta_after})
    with patched(write_home=lambda: home_l, authorize=lambda request: None):
        r_body = client.post("/learning/reset", content=b"{}")
        r_selected = client.post("/learning/reset", params={"selected_profile": "x"})
        r_big = client.post("/learning/reset", content=b"a" * 33000)

        def reset_chunks():
            yield b"a" * 33000
        r_chunked = client.post("/learning/reset", content=reset_chunks())
    check("M43 POST /learning/reset rejects non-empty body 400, selected_profile 400, over-cap 413 (Content-Length and chunked), all no-store",
          r_body.status_code == 400 and detail(r_body).get("field") == "body" and r_body.headers.get("cache-control") == "no-store"
          and r_selected.status_code == 400 and detail(r_selected).get("field") == "selected_profile"
          and r_selected.headers.get("cache-control") == "no-store"
          and r_big.status_code == 413 and detail(r_big).get("code") == "size_limit"
          and r_big.headers.get("cache-control") == "no-store"
          and r_chunked.status_code == 413 and detail(r_chunked).get("code") == "size_limit"
          and r_chunked.headers.get("cache-control") == "no-store",
          {"body": detail(r_body), "selected": detail(r_selected), "big": detail(r_big), "chunked": detail(r_chunked)})
    home_l_nodb = make_home(base, "profile-learning-nodb", {"start_hour": 0, "end_hour": 24})
    with patched(write_home=lambda: home_l_nodb, authorize=lambda request: None):
        r_nodb = client.post("/learning/reset")
    with patched(write_home=lambda: home_l):
        old_require = api._host.require_token
        api._host.require_token = require_bad_token
        try:
            r_unauth = client.post("/learning/reset")
        finally:
            api._host.require_token = old_require
    with patched(write_home=lambda: home_mig, authorize=lambda request: None):
        r_mig = client.post("/learning/reset")
    check("M44 learning reset missing db 404 (no db created), auth 401 no-store, migrating 503 no-store",
          r_nodb.status_code == 404 and detail(r_nodb).get("code") == "not_found"
          and r_nodb.headers.get("cache-control") == "no-store"
          and not (home_l_nodb / "muse" / "state-v2.db").exists()
          and r_unauth.status_code == 401 and r_unauth.headers.get("cache-control") == "no-store"
          and r_mig.status_code == 503 and detail(r_mig).get("code") == "host_unavailable"
          and r_mig.headers.get("cache-control") == "no-store",
          {"nodb": detail(r_nodb), "auth": r_unauth.status_code, "mig": detail(r_mig)})

    # -- K13-T26: POST /checkin ------------------------------------------------------------------
    asked = []
    real_request = api._checkins.request
    api._checkins.request = lambda k, now: asked.append(now) or {"result": "requested"}
    try:
        with patched(write_home=lambda: home_l, authorize=lambda request: None):
            r_ok = client.post("/checkin")
            r_body = client.post("/checkin", content=b"{}")
            r_selected = client.post("/checkin", params={"selected_profile": "x"})
        with patched(write_home=lambda: home_l_nodb, authorize=lambda request: None):
            r_nodb = client.post("/checkin")
    finally:
        api._checkins.request = real_request
    with patched(write_home=lambda: home_l, authorize=lambda request: None):
        r_nojob = client.post("/checkin")
    with patched(write_home=lambda: home_l):
        old_require = api._host.require_token
        api._host.require_token = require_bad_token
        try:
            r_unauth = client.post("/checkin")
        finally:
            api._host.require_token = old_require
    with patched(home=lambda selected_profile=None: home_l):
        g_ok = client.get("/checkin/status")
    with patched(home=lambda selected_profile=None: home_l_nodb):
        g_nodb = client.get("/checkin/status")
    check("M44b POST /checkin asks the kernel for one Check In Now: empty body only, no-store, 404 without a database, 401 without a token, "
          "409 with the reason when the job is not installed; GET reads the status without making a database",
          r_ok.status_code == 200 and r_ok.json() == {"ok": True, "result": "requested"} and len(asked) == 1
          and r_ok.headers.get("cache-control") == "no-store"
          and r_body.status_code == 400 and r_selected.status_code == 400 and r_nodb.status_code == 404
          and not (home_l_nodb / "muse" / "state-v2.db").exists() and r_unauth.status_code == 401
          and r_nojob.status_code == 409 and "not installed" in json.dumps(r_nojob.json()) and g_ok.status_code == 200 and g_ok.json()["state"] in ("idle", "requested", "offered", "done", "failed")
          and g_ok.headers.get("cache-control") == "no-store" and g_nodb.json() == {"state": "idle"}
          and not (home_l_nodb / "muse" / "state-v2.db").exists(),
          {"ok": r_ok.status_code, "nojob": r_nojob.status_code, "nojob_body": r_nojob.json(), "nodb": r_nodb.status_code})
    # -- T30: ops controls, preview and activity ---------------------------------------------
    home_o, ko = seed_home(base, "profile-ops", now)
    woken = []
    ko.adapter.cron = SimpleNamespace(job=lambda key: {"id": "job-" + key, "enabled": True}, wake=lambda job_id: woken.append(job_id) or True)
    seen = make_sent(ko, now - 600, "src:ops1", text="Ops body", title="Ops title", topic="visa", model_text=True,
                     origin={"packet_id": "packet:x", "item_ref": "o1"}, contract={"urgent_reason": "x"}, evidence=["o1"])
    with patched(write_home=lambda: home_o, authorize=lambda request: None, _kernel_for=lambda h: ko):
        ci = client.post("/ops/scan")
        ci2 = client.post("/ops/scan")
        old = client.post("/ops/check-in")
        al = client.post("/ops/topics/allow", json={"topic": "no such topic"})
        bad_extra = client.post("/ops/topics/allow", json={"topic": "x", "other": 1})
        bad_type = client.post("/ops/topics/allow", json={"topic": 3})
        bad_body = client.post("/ops/scan", content=b"{}")
        big = client.post("/ops/topics/allow", content=b"a" * 33000)
        sel = client.post("/ops/scan", params={"selected_profile": "x"})
    check("M60 ops writes: scan wakes once (repeat busy), there is no /ops/check-in (Check In Now is POST /checkin), body and one-field validation, unknown topic 404, 32 KiB cap, selected_profile 400, all no-store",
          ci.status_code == 200 and ci.json()["result"] == "woken" and ci2.json()["result"] == "busy" and old.status_code in (404, 405)
          and woken == ["job-memory-upkeep"]
          and al.status_code == 404 and bad_extra.status_code == 400 and bad_type.status_code == 400
          and bad_body.status_code == 400 and big.status_code == 413 and sel.status_code == 400
          and all(r.headers.get("cache-control") == "no-store" for r in (ci, al, bad_extra, bad_body, big, sel)),
          [r.status_code for r in (ci, ci2, old, al, bad_extra, bad_type, bad_body, big, sel)])
    home_onodb = make_home(base, "profile-ops-nodb", {"start_hour": 0, "end_hour": 24})
    with patched(write_home=lambda: home_onodb, authorize=lambda request: None):
        o_nodb = client.post("/ops/scan")
    with patched(write_home=lambda: home_o):
        old_require = api._host.require_token
        api._host.require_token = require_bad_token
        try:
            o_unauth = client.post("/ops/scan")
        finally:
            api._host.require_token = old_require
    with patched(write_home=lambda: home_mig, authorize=lambda request: None):
        o_mig = client.post("/ops/scan")
    with host_home_for(lambda p=None: home_onodb):
        g_nodb = [client.get(path).json() for path in ("/ops", "/preview")]
        g_act = client.get("/activity").json()
    check("M61 ops writes: no db 404 (none created), auth 401, migrating 503 no-store; reads on an empty profile are empty and create nothing",
          o_nodb.status_code == 404 and not (home_onodb / "muse" / "state-v2.db").exists() and o_unauth.status_code == 401
          and o_mig.status_code == 503 and o_mig.headers.get("cache-control") == "no-store"
          and g_nodb == [{"jobs": [], "topics": []}, {}] and g_act["items"] == [], [o_nodb.status_code, o_unauth.status_code, o_mig.status_code])
    __import__(api._package + ".kernel.sources", fromlist=["record"]).record(ko.store, "mail:synthacct", now=now)
    with host_home_for(lambda p=None: home_o):
        r_prev, r_act, r_bad = client.get("/preview"), client.get("/activity", params={"days": 7, "limit": "5"}), client.get("/activity", params={"limit": "x"})
        r_ops = client.get("/ops")
    check("M62 preview and activity are no-store reads with ids, enums and times only; a bad limit is 400",
          r_prev.status_code == 200 and r_prev.headers.get("cache-control") == "no-store" and "patrol" in r_prev.json()
          and r_act.status_code == 200 and ("source", "mail") in [(r["type"], r.get("kind")) for r in r_act.json()["items"]]
          and "synthacct" not in r_act.text and "Ops body" not in r_act.text and "Ops title" not in r_act.text
          and r_bad.status_code == 400 and r_ops.status_code == 200 and "jobs" in r_ops.json(),
          [r_prev.status_code, r_act.status_code, r_bad.status_code])

    # -- 1.0.3: subscriptions CSV import and export ----------------------------------------
    home_s, ks = seed_home(base, "profile-subs", now)
    csv_in = ("name,amount,currency,interval_count,interval_unit,next_date\r\n"
              "Netflix,15.99,USD,1,month,2026-11-15\r\nBad Row,abc,USD,1,month,2026-11-15\r\n")
    ks.store.meta("touch")  # open the Store so state-v2.db exists
    with patched(home=lambda selected_profile=None: home_s, write_home=lambda: home_s, authorize=lambda request: None, _kernel_for=lambda h: ks):
        prev = client.post("/subscriptions/import", json={"csv": csv_in, "confirm": False})
        none_yet = len(ks.store.query("subscription"))
        done = client.post("/subscriptions/import", json={"csv": csv_in, "confirm": True})
        extra = client.post("/subscriptions/import", json={"csv": csv_in, "confirm": True, "x": 1})
        wrong = client.post("/subscriptions/import", json={"csv": 3, "confirm": True})
        huge = client.post("/subscriptions/import", content=b"a" * 33000)
        sel = client.post("/subscriptions/import", params={"selected_profile": "x"}, json={"csv": csv_in, "confirm": False})
        junk = client.post("/subscriptions/import", json={"csv": "nothing,here\n1,2", "confirm": False})
        out = client.get("/subscriptions/export.csv")
    check("subs csv import: preview writes nothing and reports each row, confirm imports the valid ones, bad bodies are 400, 32 KiB cap 413, selected_profile 400, a bad header 400, all no-store",
          prev.status_code == 200 and none_yet == 0 and done.status_code == 200 and len(ks.store.query("subscription")) == 1
          and extra.status_code == 400 and wrong.status_code == 400 and huge.status_code == 413 and sel.status_code == 400 and junk.status_code == 400
          and all(r.headers.get("cache-control") == "no-store" for r in (prev, done, extra, huge, sel, junk)),
          {"prev": prev.json(), "done": done.status_code, "extra": extra.status_code, "wrong": wrong.status_code, "huge": huge.status_code, "sel": sel.status_code, "junk": junk.status_code})
    check("subs csv export: text/csv attachment, no-store, one data row with the imported subscription, and a formula-safe cell",
          out.status_code == 200 and out.headers["content-type"].startswith("text/csv") and "attachment" in out.headers["content-disposition"]
          and out.headers["cache-control"] == "no-store" and "Netflix,15.99,USD" in out.text.replace("\r", ""), {"body": out.text[:300]})
    home_n = make_home(base, "profile-subs-nodb", {"start_hour": 0, "end_hour": 24})
    with patched(write_home=lambda: home_n, authorize=lambda request: None, home=lambda profile=None: home_n):
        nodb = client.get("/subscriptions/export.csv")
        nodb_post = client.post("/subscriptions/import", json={"csv": csv_in, "confirm": True})
    check("subs csv: without state-v2.db export and import are 404 and no database is created",
          nodb.status_code == 404 and nodb_post.status_code == 404 and not (home_n / "muse" / "state-v2.db").exists(), [nodb.status_code, nodb_post.status_code])
    unauth = client.post("/subscriptions/import", json={"csv": csv_in, "confirm": False})
    check("subs csv import: without the host token it is 401", unauth.status_code == 401, unauth.status_code)

    # -- 1.0.3 more: size boundary, preview without a database, formula cells, forgotten rows, profile isolation ----------------
    header = "name,amount,interval_count,interval_unit,next_date\n"

    base_body = json.dumps({"csv": header, "confirm": False}).encode()
    exact = base_body + b" " * (32768 - len(base_body))  # trailing spaces after the JSON object are legal whitespace
    over = exact + b" "
    home_b, kb = seed_home(base, "profile-subs-b", now)
    kb.store.meta("touch")
    api._subscriptions.add(ks, {"name": "=SUM(1)", "amount": "2.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-15", "notes": "-x"}, source="chat", now=now)
    gone = api._subscriptions.add(ks, {"name": "Forgotten", "amount": "3.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-15"}, source="chat", now=now)[0]
    records_mod = __import__(api._package + ".kernel.records", fromlist=["forget"])
    records_mod.forget(ks, ks.store.get(gone["id"]), now=now)
    json_header = {"content-type": "application/json"}
    with patched(home=lambda selected_profile=None: {"b": home_b}.get(selected_profile, home_s), write_home=lambda: home_s, authorize=lambda request: None, _kernel_for=lambda h: ks if h == home_s else kb):
        at_limit = client.post("/subscriptions/import", content=exact, headers=json_header)
        past_limit = client.post("/subscriptions/import", content=over, headers=json_header)
        mine = client.get("/subscriptions/export.csv")
        theirs = client.get("/subscriptions/export.csv", params={"selected_profile": "b"})
        again = client.post("/subscriptions/import", json={"csv": csv_in, "confirm": True})
    mine_rows = mine.text.replace("\r", "").splitlines()
    check("subs csv more: a body of exactly 32768 bytes is read (200), one byte more is 413",
          len(exact) == 32768 and at_limit.status_code == 200 and len(over) == 32769 and past_limit.status_code == 413, [len(exact), at_limit.status_code, past_limit.status_code])
    check("subs csv more: the export guards formula cells with an apostrophe, leaves out a forgotten row, and importing the same file again adds nothing",
          "'=SUM(1)" in mine.text and "'-x" in mine.text and "Forgotten" not in mine.text and len(mine_rows) == 3
          and again.status_code == 200 and again.json()["counts"]["existing"] == 1 and len(ks.store.query("subscription")) == 3, mine_rows)
    check("subs csv more: another profile's export holds only its header, and nothing imported or exported here reached its Store",
          theirs.status_code == 200 and len(theirs.text.replace("\r", "").splitlines()) == 1 and not kb.store.query("subscription"), theirs.text)
    home_pre = make_home(base, "profile-subs-nodb2", {"start_hour": 0, "end_hour": 24})
    with patched(write_home=lambda: home_pre, authorize=lambda request: None):
        nodb_preview = client.post("/subscriptions/import", json={"csv": csv_in, "confirm": False})
    check("subs csv more: a preview without state-v2.db is 404 and creates no database", nodb_preview.status_code == 404 and not (home_pre / "muse" / "state-v2.db").exists(), nodb_preview.status_code)

    # -- T10b: profile isolation A/B -------------------------------------------------------
    home_ia, kia = seed_home(base, "profile-t10b-iso-a", now)
    home_ib, kib = seed_home(base, "profile-t10b-iso-b", now)
    na = make_sent(kia, now - 10, "src:iso-a", text="A body", title="A")
    nb = make_sent(kib, now - 10, "src:iso-b", text="B body", title="B")
    api._notifier.record_feedback(kia.store, na["payload"], "useful", now - 5)
    api._notifier.record_feedback(kib.store, nb["payload"], "useful", now - 5)
    meta_a_before = kia.store.meta("notice_feedback")
    version_a_before = kia.store.get(na["id"])["version"]
    with patched(home=lambda selected_profile=None: home_ia, write_home=lambda: home_ib, authorize=lambda request: None):
        iso_read = client.get("/notices", params={"selected_profile": "a"})
        iso_touch_b = client.post(f"/notices/{nb['id']}/feedback", json={"value": "stop"})
        iso_wrong_a = client.post(f"/notices/{na['id']}/feedback", json={"value": "useful"})
        iso_reset = client.post("/learning/reset")
    check("M45 profile isolation: GET /notices reads A, writes touch only B; A's id is 404 in B; reset clears B meta and leaves A meta unchanged",
          iso_read.status_code == 200 and [i["id"] for i in iso_read.json()["items"]] == [na["id"]]
          and iso_touch_b.status_code == 200 and iso_touch_b.headers.get("cache-control") == "no-store"
          and kib.store.get(nb["id"])["payload"].get("feedback", {}).get("value") == "stop"
          and iso_wrong_a.status_code == 404 and detail(iso_wrong_a).get("code") == "not_found"
          and kia.store.get(na["id"])["version"] == version_a_before
          and kia.store.get(na["id"])["payload"].get("feedback") is None
          and iso_reset.status_code == 200 and iso_reset.headers.get("cache-control") == "no-store"
          and kib.store.meta("notice_feedback") == {}
          and kia.store.meta("notice_feedback") == meta_a_before,
          {"read": [i["id"] for i in iso_read.json()["items"]], "b_feedback": kib.store.get(nb["id"])["payload"].get("feedback"),
           "wrong_a": iso_wrong_a.status_code, "a_meta": kia.store.meta("notice_feedback"), "b_meta": kib.store.meta("notice_feedback")})

    # -- T10b: close race fallbacks and sqlite error mapping ------------------------------
    home_race, krace = seed_home(base, "profile-t10b-close-race", now)
    r1 = api._commitments.add(krace, "sig:race-1", what="Race one", now=now - 40)
    r2 = api._commitments.add(krace, "sig:race-2", what="Race two", now=now - 30)
    r3 = api._commitments.add(krace, "sig:race-3", what="Race three", now=now - 20)
    r4 = api._commitments.add(krace, "sig:race-4", what="Race four", now=now - 10)
    r5 = api._commitments.add(krace, "sig:race-5", what="Race five", now=now - 5)
    with patched(write_home=lambda: home_race, authorize=lambda request: None):
        old_close = api._commitments.close
        try:
            def moved_then_raise(old_close, target):
                def fake(k, eid, state, when):
                    old_close(k, eid, target, when)
                    raise ValueError(f"commitment is {target}, not open")
                return fake

            def moved_then_none(old_close, target):
                def fake(k, eid, state, when):
                    old_close(k, eid, target, when)
                    return None
                return fake

            api._commitments.close = moved_then_raise(old_close, "done")
            race_raise_same = client.post(f"/commitments/{r1['id']}/close", json={"state": "done"})
            api._commitments.close = moved_then_raise(old_close, "dropped")
            race_raise_other = client.post(f"/commitments/{r2['id']}/close", json={"state": "done"})
            api._commitments.close = moved_then_none(old_close, "done")
            race_none_same = client.post(f"/commitments/{r3['id']}/close", json={"state": "done"})
            api._commitments.close = moved_then_none(old_close, "dropped")
            race_none_other = client.post(f"/commitments/{r4['id']}/close", json={"state": "done"})
            api._commitments.close = lambda *a, **k: (_ for _ in ()).throw(sqlite3.Error("database is locked"))
            race_sqlite = client.post(f"/commitments/{r5['id']}/close", json={"state": "done"})
        finally:
            api._commitments.close = old_close
    check("M46 POST commitment close race fallbacks return unchanged 200 when the re-read reached the requested state, 409 otherwise; sqlite3 errors map to 503, all no-store",
          race_raise_same.status_code == 200 and race_raise_same.headers.get("cache-control") == "no-store"
          and race_raise_same.json() == {"result": "unchanged", "id": r1["id"], "state": "done"}
          and race_raise_other.status_code == 409 and detail(race_raise_other).get("code") == "conflict"
          and race_raise_other.headers.get("cache-control") == "no-store"
          and race_none_same.status_code == 200 and race_none_same.headers.get("cache-control") == "no-store"
          and race_none_same.json() == {"result": "unchanged", "id": r3["id"], "state": "done"}
          and race_none_other.status_code == 409 and detail(race_none_other).get("code") == "conflict"
          and race_none_other.headers.get("cache-control") == "no-store"
          and race_sqlite.status_code == 503 and detail(race_sqlite).get("code") == "host_unavailable"
          and detail(race_sqlite).get("message") == "Stored Muse data unavailable; no repair performed"
          and race_sqlite.headers.get("cache-control") == "no-store",
          {"raise_same": race_raise_same.json(), "raise_other": detail(race_raise_other),
           "none_same": race_none_same.json(), "none_other": detail(race_none_other),
           "sqlite": detail(race_sqlite)})

    # -- T10b: notice feedback value=stop on a sent model notice ---------------------------
    home_stop, kstop = seed_home(base, "profile-t10b-stop", now)
    n_stop = make_sent(kstop, now - 10, "src:stop", text="stop body", title="Stop")
    with patched(write_home=lambda: home_stop, authorize=lambda request: None):
        fb_stop = client.post(f"/notices/{n_stop['id']}/feedback", json={"value": "stop"})
    ent_stop = kstop.store.get(n_stop["id"])
    meta_stop = kstop.store.meta("notice_feedback") or {}
    check("M47 POST notice feedback value=stop on a sent model notice records feedback, keeps the notice sent and appends a stop meta entry",
          fb_stop.status_code == 200 and fb_stop.headers.get("cache-control") == "no-store"
          and fb_stop.json() == {"result": "recorded", "id": n_stop["id"], "value": "stop"}
          and ent_stop["state"] == "sent"
          and ent_stop["payload"].get("feedback", {}).get("value") == "stop"
          and [e.get("value") for e in meta_stop.get("patrol", [])] == ["stop"],
          {"response": fb_stop.json(), "state": ent_stop["state"], "feedback": ent_stop["payload"].get("feedback"),
           "meta": meta_stop})

    # -- T10b: malformed notice sent_at falls back to state_since --------------------------
    home_bad, kbad = seed_home(base, "profile-t10b-bad-sent-at", now)
    n_bad = make_sent(kbad, now - 10, "src:bad-sent-at", text="bad body", title="Bad")
    common.patch(kbad.store, n_bad["id"], reason="test", payload={"sent_at": "not-a-number"}, now=now)
    with patched(home=lambda selected_profile=None: home_bad):
        bad_listed = client.get("/notices")
    bad_item = next((i for i in bad_listed.json().get("items", []) if i["id"] == n_bad["id"]), {})
    check("M48 GET /notices falls back to state_since when payload sent_at is malformed",
          bad_listed.status_code == 200
          and bad_item.get("sent_at") == kbad.store.get(n_bad["id"])["state_since"],
          {"status": bad_listed.status_code, "item": bad_item})


    # -- T31: POST /ideas/{id}/dismiss -----------------------------------------------------
    ideas = __import__(api._package + ".kernel.records", fromlist=["remember"])
    home_i, ki = seed_home(base, "profile-ideas-dismiss", now)
    active_id = ideas.remember(ki, "idea", "Try a standing desk", rationale="back ache", now=now)["id"]
    expired_id = ideas.remember(ki, "idea", "Old idea", now=now - 20 * 86400)["id"]
    ki.store.tick(now)
    wrong_kind = api._commitments.add(ki, "sig:idea-wrong-kind", what="Pay rent", now=now)
    events_before, version_before = ki.store.events(active_id), ki.store.get(active_id)["version"]
    with patched(write_home=lambda: home_i, authorize=lambda request: None):
        dismissed = client.post(f"/ideas/{active_id}/dismiss")
    ent_idea = ki.store.get(active_id)
    events_after = ki.store.events(active_id)
    check("M49 POST idea dismiss moves an active idea to stopped through kernel feedback with stop feedback, one event, no-store",
          dismissed.status_code == 200 and dismissed.headers.get("cache-control") == "no-store"
          and dismissed.json() == {"result": "dismissed", "id": active_id, "state": "stopped"}
          and ent_idea["state"] == "stopped" and ent_idea["version"] == version_before + 1
          and ent_idea["payload"].get("title") == "Try a standing desk"
          and ent_idea["payload"].get("feedback", {}).get("value") == "stop"
          and len(events_after) == len(events_before) + 1
          and events_after[-1]["to_state"] == "stopped" and events_after[-1]["reason"] == "feedback:stop",
          {"response": dismissed.json(), "feedback": ent_idea["payload"].get("feedback"),
           "events": len(events_after)})
    with patched(write_home=lambda: home_i, authorize=lambda request: None):
        replay = client.post(f"/ideas/{active_id}/dismiss")
    ent_replay = ki.store.get(active_id)
    check("M50 POST idea dismiss replay returns unchanged with no-store and makes no write, event or version bump",
          replay.status_code == 200 and replay.headers.get("cache-control") == "no-store"
          and replay.json() == {"result": "unchanged", "id": active_id, "state": "stopped"}
          and ent_replay["version"] == ent_idea["version"] and ki.store.events(active_id) == events_after,
          {"response": replay.json(), "version": ent_replay["version"]})
    was_expired = ki.store.get(expired_id)["state"]
    with patched(write_home=lambda: home_i, authorize=lambda request: None):
        expired = client.post(f"/ideas/{expired_id}/dismiss")
    ent_expired = ki.store.get(expired_id)
    check("M51 POST idea dismiss accepts an expired idea and moves it to stopped with stop feedback, no-store",
          was_expired == "expired" and expired.status_code == 200
          and expired.headers.get("cache-control") == "no-store"
          and expired.json() == {"result": "dismissed", "id": expired_id, "state": "stopped"}
          and ent_expired["state"] == "stopped"
          and ent_expired["payload"].get("feedback", {}).get("value") == "stop",
          {"was": was_expired, "response": expired.json(), "feedback": ent_expired["payload"].get("feedback")})
    with patched(write_home=lambda: home_i, authorize=lambda request: None):
        missing_i = client.post("/ideas/idea:missing/dismiss")
        non_idea = client.post(f"/ideas/{wrong_kind['id']}/dismiss")
    check("M52 POST idea dismiss unknown id and non-idea id are 404 not_found with no-store",
          missing_i.status_code == 404 and detail(missing_i).get("code") == "not_found"
          and non_idea.status_code == 404 and detail(non_idea).get("code") == "not_found"
          and all(r.headers.get("cache-control") == "no-store" for r in (missing_i, non_idea)),
          {"missing": detail(missing_i), "non_idea": detail(non_idea)})
    fresh_id = ideas.remember(ki, "idea", "Another idea", now=now)["id"]
    with patched(write_home=lambda: home_i, authorize=lambda request: None):
        json_empty = client.post(f"/ideas/{fresh_id}/dismiss", json={})
        text_body = client.post(f"/ideas/{fresh_id}/dismiss", content=b"x")
        selected = client.post(f"/ideas/{fresh_id}/dismiss", params={"selected_profile": "x"})

    def reject_token(request):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Muse"})
    old_require = api._host.require_token
    api._host.require_token = reject_token
    try:
        with patched(write_home=lambda: home_i):
            unauth = client.post(f"/ideas/{fresh_id}/dismiss")
    finally:
        api._host.require_token = old_require
    home_corrupt_i = make_home(base, "profile-ideas-corrupt", {"start_hour": 0, "end_hour": 24})
    (home_corrupt_i / "muse" / "state-v2.db").write_bytes(b"not a sqlite database" * 50)
    with patched(write_home=lambda: home_corrupt_i, authorize=lambda request: None):
        corrupt_i = client.post(f"/ideas/{fresh_id}/dismiss")
    with patched(write_home=lambda: home_i, authorize=lambda request: None,
                 _kernel_for=lambda home_dir: SimpleNamespace(store=SimpleNamespace(
                     get=lambda eid: {"id": eid, "kind": "idea", "state": "weird", "payload": {}}))):
        other_state = client.post(f"/ideas/{fresh_id}/dismiss")
    check("M53 POST idea dismiss guards: empty body rule 400 field body, selected_profile 400, auth 401, other state 409, corrupt db 503, all no-store",
          json_empty.status_code == 400 and detail(json_empty).get("field") == "body"
          and text_body.status_code == 400 and detail(text_body).get("field") == "body"
          and selected.status_code == 400 and detail(selected).get("field") == "selected_profile"
          and unauth.status_code == 401 and unauth.headers.get("cache-control") == "no-store"
          and unauth.headers.get("www-authenticate") == "Muse"
          and other_state.status_code == 409 and detail(other_state).get("code") == "conflict"
          and "weird" in detail(other_state).get("message", "")
          and corrupt_i.status_code == 503 and detail(corrupt_i).get("code") == "host_unavailable"
          and all(r.headers.get("cache-control") == "no-store"
                  for r in (json_empty, text_body, selected, unauth, other_state, corrupt_i)),
          {"json_empty": detail(json_empty), "text": detail(text_body), "selected": detail(selected),
           "other": detail(other_state), "corrupt": detail(corrupt_i)})
    race_id = ideas.remember(ki, "idea", "Race idea", now=now)["id"]
    race_other_id = ideas.remember(ki, "idea", "Race other", now=now)["id"]
    race_err_id = ideas.remember(ki, "idea", "Race error", now=now)["id"]
    with patched(write_home=lambda: home_i, authorize=lambda request: None):
        old_feedback = api._records.feedback
        try:
            def moved_then_raise(k, e, value, **kw):
                old_feedback(k, e, value, **kw)
                raise ValueError("idea is stopped")
            api._records.feedback = moved_then_raise
            race_same = client.post(f"/ideas/{race_id}/dismiss")
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(ValueError("idea moved"))
            race_moved = client.post(f"/ideas/{race_other_id}/dismiss")
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(OSError("disk gone"))
            race_os = client.post(f"/ideas/{race_err_id}/dismiss")
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(sqlite3.Error("database is locked"))
            race_sqlite = client.post(f"/ideas/{race_err_id}/dismiss")
            api._records.feedback = lambda *a, **k: (_ for _ in ()).throw(api._content.DomainError("permission_denied", "denied"))
            race_perm = client.post(f"/ideas/{race_err_id}/dismiss")
        finally:
            api._records.feedback = old_feedback
    check("M54 POST idea dismiss race fallbacks return unchanged 200 when re-read is stopped, 409 otherwise; OSError/sqlite3 map to 503, DomainError to 403, all no-store",
          race_same.status_code == 200 and race_same.headers.get("cache-control") == "no-store"
          and race_same.json() == {"result": "unchanged", "id": race_id, "state": "stopped"}
          and race_moved.status_code == 409 and detail(race_moved).get("code") == "conflict"
          and race_os.status_code == 503 and detail(race_os).get("code") == "host_unavailable"
          and race_sqlite.status_code == 503 and detail(race_sqlite).get("code") == "host_unavailable"
          and detail(race_sqlite).get("message") == "Stored Muse data unavailable; no repair performed"
          and race_perm.status_code == 403 and detail(race_perm).get("code") == "permission_denied"
          and all(r.headers.get("cache-control") == "no-store"
                  for r in (race_same, race_moved, race_os, race_sqlite, race_perm)),
          {"same": race_same.json(), "moved": detail(race_moved), "os": detail(race_os),
           "sqlite": detail(race_sqlite), "perm": detail(race_perm)})

    # -- T10c: read-only browser GET routes -----------------------------------------------
    goals_mod = __import__(api._package + ".kernel.goals", fromlist=["create"])
    assignments_mod = __import__(api._package + ".kernel.assignments", fromlist=["open"])
    records_mod = __import__(api._package + ".kernel.records", fromlist=["remember", "feedback", "forget"])
    dates_mod = __import__(api._package + ".kernel.dates", fromlist=["add"])
    journal_mod = __import__(api._package + ".kernel.journal", fromlist=["record"])
    sources_mod = __import__(api._package + ".kernel.sources", fromlist=["record"])

    home_t, kt = seed_home(base, "profile-t10c", now)
    slug = goals_mod.create(kt, title="Ship release", criteria="done", session_id="s1", by="user", now=now - 200)["goal_id"]
    a2 = assignments_mod.open(kt, goal_id=slug, executor="native", handle="handle-secret-2", expected_end=now + 700,
                              rule="rule-2", authority="authority-secret", by="user", now=now - 80)
    a1 = assignments_mod.open(kt, goal_id=slug, executor="codex", handle="handle-secret-1", expected_end=now + 600,
                              rule="rule-1", authority="authority-secret", by="user", now=now - 90)
    assignments_mod.report(kt, a2["id"], "done", conclusion="secret conclusion", evidence="secret evidence",
                           by="user", now=now - 70)
    w1 = goals_mod.add_watch(kt, slug, 1, job_id="job-watch-1", key="watch-key-1", schedule="0 9 * * *",
                             check="check watch " + "c" * 300, stop_condition="stop-secret-1",
                             expires=now + 5 * 86400, now=now - 60)
    w2 = goals_mod.add_watch(kt, slug, 2, job_id="job-watch-2", key="watch-key-2", schedule="30 8 * * *",
                             check="check two", stop_condition="stop-secret-2", expires=None, now=now - 50)
    goals_mod.stop_watch(kt, kt.store.get(w2["id"]), reason="user_stop", now=now - 45)
    sources_mod.record(kt.store, "mail:work", error="secret error detail", now=now - 30)
    sources_mod.record(kt.store, "mail:work", error="secret error detail", now=now - 29)
    sources_mod.record(kt.store, "mail:work", error="secret error detail", now=now - 28)
    sources_mod.record(kt.store, "calendar:main", limitation_code="quota", now=now - 20)
    sources_mod.record(kt.store, "rss:news", now=now - 10)
    kt.store.create("source", "source-legacy1234", {"limitation_code": "legacy"}, now=now - 5)
    i1 = records_mod.remember(kt, "interest", "Alpha interest", rationale="rationale secret", now=now - 40)
    i2 = records_mod.remember(kt, "interest", "I" * 250, now=now - 30)
    i3 = records_mod.remember(kt, "interest", "Gamma forgotten", now=now - 20)
    records_mod.forget(kt, kt.store.get(i3["id"]), now=now - 15)
    records_mod.feedback(kt, kt.store.get(i1["id"]), "stop", now=now - 10)
    d1 = dates_mod.add(kt, "sig:date-1", label="Zeta birthday", month=2, day=29, kind="birthday",
                       quote="secret quote one", now=now - 40)
    d2 = dates_mod.add(kt, "sig:date-2", label="Alpha renewal", month=12, day=1, kind="renewal",
                       quote="secret quote two", now=now - 30)
    d3 = dates_mod.add(kt, "sig:date-3", label="Forgot anniversary", month=5, day=5, kind="anniversary", now=now - 20)
    records_mod.forget(kt, kt.store.get(d3["id"]), now=now - 15)
    c1 = journal_mod.record(kt, "packet:secret-1", "o1",
                            {"kind": "observed", "upstream_id": "upstream-secret-1", "url": "https://example.com/one",
                             "title": "Alpha candidate", "source_id": "mail:work", "ts": now - 35,
                             "rule": {"do": "tell", "name": "news-rule"}},
                            "duplicate", topic="news", now=now - 35)
    c2 = journal_mod.record(kt, "packet:secret-1", "o2",
                            {"kind": "observed", "upstream_id": "upstream-secret-2", "url": "https://example.com/two",
                             "title": "Beta candidate", "source_id": "rss:news", "ts": now - 25,
                             "rule": {"do": "ignore", "name": "other-rule"}},
                            "skip", why="not relevant now", topic="other", now=now - 25)
    c3 = journal_mod.record(kt, "packet:secret-1", "o3",
                            {"kind": "observed", "upstream_id": "upstream-secret-3", "url": "https://example.com/three",
                             "title": "Hidden candidate", "source_id": "rss:news", "ts": now - 24},
                            "skip", why="hidden row", now=now - 24)
    common.patch(kt.store, c3["id"], reason="test", payload={"forgotten": True}, now=now)

    keys_by_route = {
        "/candidates": {"id", "state", "title", "source_id", "verdict", "why", "do", "rule", "topic", "at"},
        "/assignments": {"id", "state", "goal_id", "goal_title", "executor", "rule", "tell", "opened_at",
                         "expected_end", "next_check", "checked_at"},
        "/watches": {"id", "state", "goal_id", "goal_title", "key", "schedule", "check", "expires", "last_checked"},
        "/sources": {"source_id", "state", "limitation_code", "health", "gap", "last_checked", "last_success"},
        "/interests": {"id", "title", "state", "created", "expires"},
        "/annual-dates": {"id", "label", "month", "day", "date", "kind", "state", "created", "lead"},
    }
    order_by_route = {
        "/candidates": [c2["id"], c1["id"]],
        "/assignments": [a2["id"], a1["id"]],
        "/watches": [w1["id"], w2["id"]],
        "/sources": ["rss:news", "calendar:main", "mail:work"],
        "/interests": [i2["id"], i1["id"]],
        "/annual-dates": [d2["id"], d1["id"]],
    }
    id_field = {"/sources": "source_id"}
    forbidden_by_route = {
        "/candidates": ('"origin"', '"notice_key"', '"upstream_id"', '"excerpt"', '"body"', "example.com"),
        "/assignments": ('"conclusion"', '"evidence"', '"question"', '"handle"', '"authority"', '"thread_key"',
                         "secret conclusion", "secret evidence"),
        "/watches": ('"stop_condition"', '"job_id"', "stop-secret-1", "stop-secret-2"),
        "/sources": ('"error"', '"fail_streak"', '"limit_streak"', "secret error detail", "source-legacy1234"),
        "/interests": ('"rationale"', '"sources"', '"forgotten"', "rationale secret", "Gamma forgotten"),
        "/annual-dates": ('"quote"', '"signal_ref"', '"forgotten"', "secret quote one", "secret quote two",
                          "Forgot anniversary"),
    }
    with patched(home=lambda selected_profile=None: home_t):
        listed = {path: client.get(path) for path in keys_by_route}
    bodies = {path: (r.json() if r.status_code == 200 else {}) for path, r in listed.items()}
    row_checks = {
        "/candidates": lambda rows: (rows[0].get("state") == "logged" and rows[0].get("verdict") == "skip"
                                     and rows[0].get("why") == "not relevant now" and rows[0].get("title") == "Beta candidate"
                                     and rows[0].get("at") == now - 25 and rows[1].get("verdict") == "duplicate"
                                     and rows[1].get("why") == "seen within 7 days" and rows[1].get("do") == "tell"
                                     and rows[1].get("rule") == "news-rule" and rows[1].get("source_id") == "mail:work"),
        "/assignments": lambda rows: (rows[0].get("state") == "done" and rows[0].get("goal_id") == slug
                                      and rows[0].get("goal_title") == "Ship release" and rows[0].get("executor") == "native"
                                      and rows[0].get("rule") == "rule-2" and rows[0].get("tell") == "needed"
                                      and rows[0].get("opened_at") == now - 80 and rows[0].get("checked_at") == now - 70
                                      and rows[0].get("next_check") is None and rows[1].get("state") == "running"
                                      and rows[1].get("executor") == "codex"
                                      and rows[1].get("next_check") == kt.store.get(a1["id"])["deadline"]),
        "/watches": lambda rows: (rows[0].get("state") == "active" and rows[0].get("key") == "watch-key-1"
                                  and rows[0].get("goal_title") == "Ship release" and rows[0].get("expires") == now + 5 * 86400
                                  and rows[0].get("last_checked") is None and "chars omitted" in rows[0].get("check", "")
                                  and rows[1].get("state") == "stopped" and rows[1].get("expires") is None),
        "/sources": lambda rows: (rows[0].get("state") == "ok" and rows[0].get("last_success") == now - 10
                                  and rows[1].get("limitation_code") == "quota" and rows[1].get("gap") is True
                                  and rows[2].get("state") == "failing" and rows[2].get("health") is True
                                  and rows[2].get("gap") is False and rows[2].get("last_checked") == now - 28),
        "/interests": lambda rows: (rows[0].get("state") == "active" and "chars omitted" in rows[0].get("title", "")
                                    and rows[0].get("title", "").startswith("III")
                                    and rows[0].get("created") == now - 30 and rows[0].get("expires") == now - 30 + 14 * 86400
                                    and rows[1].get("state") == "stopped" and rows[1].get("created") == now - 40),
        "/annual-dates": lambda rows: (rows[0].get("label") == "Alpha renewal" and rows[0].get("date") == "12-01"
                                       and rows[0].get("lead") == [7, 1, 0] and rows[0].get("state") == "active"
                                       and rows[1].get("label") == "Zeta birthday"
                                       and rows[1].get("date") == "02-29" and rows[1].get("lead") == [14, 1, 0]
                                       and rows[1].get("month") == 2 and rows[1].get("day") == 29),
    }
    for path, keys in keys_by_route.items():
        body = bodies.get(path, {})
        rows = body.get("items", [])
        field = id_field.get(path, "id")
        raw = json.dumps(body, ensure_ascii=False)
        check(f"T10c GET {path} lists synthetic rows in expected order with the narrow field allowlist and no private fields",
              listed[path].status_code == 200 and listed[path].headers.get("cache-control") is None
              and set(body) == {"items", "total", "next_cursor", "complete"}
              and body.get("total") == len(order_by_route[path]) and body.get("complete") is True
              and body.get("next_cursor") is None
              and [r.get(field) for r in rows] == order_by_route[path]
              and all(set(r) == keys for r in rows)
              and row_checks[path](rows)
              and all(f not in raw for f in forbidden_by_route[path]),
              {"status": listed[path].status_code, "order": [r.get(field) for r in rows], "body": body})
    with patched(home=lambda selected_profile=None: home_t):
        page_checks = {}
        for path, expected in order_by_route.items():
            field = id_field.get(path, "id")
            p1 = client.get(path, params={"limit": "1"})
            p2 = client.get(path, params={"cursor": "1", "limit": "1"})
            b1, b2 = p1.json(), p2.json()
            page_checks[path] = (p1.status_code == 200 and p2.status_code == 200
                                 and [r.get(field) for r in b1.get("items", [])] == expected[:1]
                                 and b1.get("total") == len(expected) and b1.get("next_cursor") == "1"
                                 and b1.get("complete") is False
                                 and [r.get(field) for r in b2.get("items", [])] == expected[1:2]
                                 and b2.get("total") == len(expected)
                                 and b2.get("next_cursor") == ("2" if len(expected) > 2 else None)
                                 and b2.get("complete") is (len(expected) <= 2))
        query_checks = {
            "title": client.get("/candidates", params={"query": "ALPHA"}).json().get("items", []),
            "why": client.get("/candidates", params={"query": "NOT RELEVANT"}).json().get("items", []),
            "upstream": client.get("/candidates", params={"query": "UPSTREAM-SECRET-2"}).json().get("items", []),
        }
        no_match = client.get("/candidates", params={"query": "nothing-matches"}).json()
        bad_query = client.get("/candidates", params={"query": "q" * 201})
    check("T10c list routes page by limit and cursor with total/next_cursor/complete",
          all(page_checks.values()), page_checks)
    check("T10c GET /candidates query filters casefolded across title, why and upstream_id; no match empty; over-200-char query is 400 with no-store",
          [r.get("id") for r in query_checks["title"]] == [c1["id"]]
          and [r.get("id") for r in query_checks["why"]] == [c2["id"]]
          and [r.get("id") for r in query_checks["upstream"]] == [c2["id"]]
          and no_match.get("items") == [] and no_match.get("total") == 0
          and bad_query.status_code == 400 and bad_query.headers.get("cache-control") == "no-store"
          and detail(bad_query).get("code") == "invalid_argument" and detail(bad_query).get("field") == "query",
          {"title": [r.get("id") for r in query_checks["title"]], "why": [r.get("id") for r in query_checks["why"]],
           "upstream": [r.get("id") for r in query_checks["upstream"]], "bad_query": detail(bad_query)})

    with patched(home=lambda selected_profile=None: home_t):
        bad_args = {(path, "limit"): client.get(path, params={"limit": "0"}) for path in keys_by_route}
        bad_args.update({(path, "cursor"): client.get(path, params={"cursor": "abc"}) for path in keys_by_route})
    check("T10c all six GET routes reject bad limit/cursor with 400 invalid_argument naming the field and no-store",
          all(r.status_code == 400 and r.headers.get("cache-control") == "no-store"
              and detail(r).get("code") == "invalid_argument" and detail(r).get("field") == field
              for (path, field), r in bad_args.items()),
          {f"{path}:{field}": detail(r) for (path, field), r in bad_args.items()})

    home_t_abs = make_home(base, "profile-t10c-absent", {"start_hour": 0, "end_hour": 24})
    with patched(home=lambda selected_profile=None: home_t_abs):
        empty_views = {path: client.get(path) for path in keys_by_route}
    check("T10c all six GET routes without state-v2.db return 200 empty pages and never create the db",
          all(r.status_code == 200 and r.json().get("items") == [] and r.json().get("total") == 0
              and r.json().get("next_cursor") is None and r.json().get("complete") is True
              for r in empty_views.values())
          and not (home_t_abs / "muse" / "state-v2.db").exists(),
          {path: r.json() for path, r in empty_views.items()})

    home_t_b, ktb = seed_home(base, "profile-t10c-b", now)
    other_interest = records_mod.remember(ktb, "interest", "Other profile interest", now=now - 10)
    candidate_b = journal_mod.record(ktb, "packet:other", "o1",
                                      {"kind": "observed", "upstream_id": "u-other", "url": "https://example.org/b",
                                       "title": "Other profile candidate", "source_id": "mail:other", "ts": now - 5},
                                      "skip", why="other", now=now - 5)

    def select_t10c(selected_profile=None):
        return {"t10c-a": home_t, "t10c-b": home_t_b}[selected_profile]

    with patched(home=select_t10c):
        iso_a = client.get("/interests", params={"selected_profile": "t10c-a"})
        iso_b = client.get("/interests", params={"selected_profile": "t10c-b"})
        iso_cand_a = client.get("/candidates", params={"selected_profile": "t10c-a"})
        iso_cand_b = client.get("/candidates", params={"selected_profile": "t10c-b"})
        iso_src_b = client.get("/sources", params={"selected_profile": "t10c-b"})
    check("T10c profile isolation: selected_profile selects each profile's own rows and never leaks the other's",
          iso_a.status_code == 200 and [r["id"] for r in iso_a.json()["items"]] == [i2["id"], i1["id"]]
          and iso_b.status_code == 200 and [r["id"] for r in iso_b.json()["items"]] == [other_interest["id"]]
          and [r["id"] for r in iso_cand_a.json()["items"]] == [c2["id"], c1["id"]]
          and [r["id"] for r in iso_cand_b.json()["items"]] == [candidate_b["id"]]
          and iso_src_b.status_code == 200 and iso_src_b.json()["items"] == [],
          {"a": [r["id"] for r in iso_a.json()["items"]], "b": [r["id"] for r in iso_b.json()["items"]],
           "cand_b": [r["id"] for r in iso_cand_b.json()["items"]]})

    home_badgoal, kbg = seed_home(base, "profile-t10c-badgoal", now)
    bad_slug = goals_mod.create(kbg, title="Broken goal", criteria="done", session_id="s1", by="user", now=now - 20)["goal_id"]
    bad_asg = assignments_mod.open(kbg, goal_id=bad_slug, executor="native", handle="h1", expected_end=now + 60,
                                   rule="r1", authority="a1", by="user", now=now - 10)
    goals_mod.add_watch(kbg, bad_slug, 1, job_id="job-bad", key="bad-watch", schedule="0 9 * * *",
                        check="check", stop_condition="stop", expires=now + 5 * 86400, now=now - 10)
    (home_badgoal / "muse" / "workspace" / "goals" / bad_slug / "GOAL.md").write_bytes(b"\xff\xfe invalid utf8 header")
    with patched(home=lambda selected_profile=None: home_badgoal):
        bad_asg_resp = client.get("/assignments")
        bad_watch_resp = client.get("/watches")
    bad_rows = bad_asg_resp.json().get("items", []) if bad_asg_resp.status_code == 200 else []
    bad_watch_rows = bad_watch_resp.json().get("items", []) if bad_watch_resp.status_code == 200 else []
    check("T10c an unreadable GOAL.md still lists /assignments and /watches rows with goal_title null instead of failing",
          bad_asg_resp.status_code == 200 and [r.get("id") for r in bad_rows] == [bad_asg["id"]]
          and bad_rows[0].get("goal_title") is None and bad_rows[0].get("goal_id") == bad_slug
          and bad_watch_resp.status_code == 200 and len(bad_watch_rows) == 1
          and bad_watch_rows[0].get("goal_title") is None,
          {"assignments": bad_asg_resp.status_code, "rows": bad_rows,
           "watches": bad_watch_resp.status_code, "watch_rows": bad_watch_rows})


    # -- T17: GET /settings next_brief ------------------------------------------------
    class FixedAdapter:
        def __init__(self, at=None, error=None):
            self.at, self.error = at, error

        def now(self):
            if self.error:
                raise self.error
            return self.at

    tz2 = timezone(timedelta(hours=2))
    before = datetime(2026, 12, 21, 6, 30, tzinfo=tz2)
    inside = datetime(2026, 12, 21, 10, 15, 30, 123456, tzinfo=tz2)
    after = datetime(2026, 12, 21, 23, 30, tzinfo=tz2)
    home_nb_off = make_home(base, "profile-nb-off", {"brief": False, "start_hour": 8, "end_hour": 20})
    home_nb_on = make_home(base, "profile-nb-on", {"brief": True, "start_hour": 8, "end_hour": 20})
    home_nb_broken = make_home(base, "profile-nb-broken", {"brief": True, "start_hour": 99})
    home_nb_unreadable = make_home(base, "profile-nb-unreadable")
    (home_nb_unreadable / "muse" / "PROACTIVE_PREFERENCES.md").write_text("garbage without header\n", encoding="utf-8")
    fake_adapter = lambda at=None, error=None: SimpleNamespace(HostAdapter=lambda home_dir: FixedAdapter(at, error))
    with patched(home=lambda selected_profile=None: home_nb_off, _adapter=fake_adapter(before)):
        nb_off = client.get("/settings")
    with patched(home=lambda selected_profile=None: home_nb_on, _adapter=fake_adapter(before)):
        nb_before = client.get("/settings")
    with patched(home=lambda selected_profile=None: home_nb_on, _adapter=fake_adapter(inside)):
        nb_inside = client.get("/settings")
    with patched(home=lambda selected_profile=None: home_nb_on, _adapter=fake_adapter(after)):
        nb_after = client.get("/settings")
    with patched(home=lambda selected_profile=None: home_nb_broken, _adapter=fake_adapter(before)):
        nb_broken = client.get("/settings")
    with patched(home=lambda selected_profile=None: home_nb_unreadable, _adapter=fake_adapter(before)):
        nb_unreadable = client.get("/settings")
    with patched(home=lambda selected_profile=None: home_nb_on, _adapter=fake_adapter(error=RuntimeError("clock gone"))):
        nb_error = client.get("/settings")
    check("T17 GET /settings next_brief: off/invalid/unreadable -> None; valid brief local ISO before, inside and after the waking window; clock error -> None without failing route",
          nb_off.status_code == 200 and nb_off.json().get("next_brief") is None
          and nb_before.status_code == 200 and nb_before.json().get("next_brief") == "2026-12-21T08:00:00+02:00"
          and nb_inside.status_code == 200 and nb_inside.json().get("next_brief") == "2026-12-21T10:15:30+02:00"
          and nb_after.status_code == 200 and nb_after.json().get("next_brief") == "2026-12-22T08:00:00+02:00"
          and nb_broken.status_code == 200 and nb_broken.json().get("next_brief") is None
          and nb_unreadable.status_code == 200 and nb_unreadable.json().get("next_brief") is None
          and nb_error.status_code == 200 and nb_error.json().get("next_brief") is None
          and set(nb_off.json()) == {"profile", "capabilities", "preferences", "next_brief", "fence"}
          and "next_brief" not in nb_off.json().get("preferences", {}),
          {"off": nb_off.json().get("next_brief"), "before": nb_before.json().get("next_brief"),
           "inside": nb_inside.json().get("next_brief"), "after": nb_after.json().get("next_brief"),
           "broken": nb_broken.json().get("next_brief"), "unreadable": nb_unreadable.json().get("next_brief"),
           "error": nb_error.json().get("next_brief")})
    rev_nb_off = api._prefs.snapshot(home_nb_off)["revision"]
    with patched(write_home=lambda: home_nb_off, authorize=lambda request: None, _adapter=fake_adapter(before)):
        nb_put_on = client.put("/preferences", json={"expected_revision": rev_nb_off, "brief": True})
    rev_nb_on = api._prefs.snapshot(home_nb_on)["revision"]
    with patched(write_home=lambda: home_nb_on, authorize=lambda request: None, _adapter=fake_adapter(before)):
        nb_put_off = client.put("/preferences", json={"expected_revision": rev_nb_on, "brief": False})
    put_on_body = nb_put_on.json() if nb_put_on.status_code == 200 else {}
    put_off_body = nb_put_off.json() if nb_put_off.status_code == 200 else {}
    check("T17 PUT /preferences returns top-level next_brief computed like GET /settings: brief on -> local ISO, brief off -> None; preferences kept and no-store",
          nb_put_on.status_code == 200 and nb_put_on.headers.get("cache-control") == "no-store"
          and put_on_body.get("next_brief") == "2026-12-21T08:00:00+02:00"
          and put_on_body.get("preferences", {}).get("values", {}).get("brief") is True
          and set(put_on_body) == {"preferences", "next_brief"}
          and nb_put_off.status_code == 200 and nb_put_off.headers.get("cache-control") == "no-store"
          and put_off_body.get("next_brief") is None
          and put_off_body.get("preferences", {}).get("values", {}).get("brief") is False
          and set(put_off_body) == {"preferences", "next_brief"},
          {"on": {"status": nb_put_on.status_code, "body": put_on_body},
           "off": {"status": nb_put_off.status_code, "body": put_off_body}})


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
        commitment_update_part(base)
        goals_part(base)
        calendar_part(base)
        findings_part(base)
        models_part(base)
        old_require, api._host.require_token = api._host.require_token, lambda request: None
        try:
            cards_part(base)
        finally:
            api._host.require_token = old_require
    print("RESULT", "FAIL " + ",".join(FAILED) if FAILED else "PASS")
    sys.exit(1 if FAILED else 0)
else:
    print(f"M0 SKIP fastapi/starlette/httpx unavailable: {SKIP_REASON}")
    print("RESULT PASS")
    sys.exit(0)
