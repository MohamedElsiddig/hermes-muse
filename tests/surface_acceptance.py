"""WP5 acceptance: the model surface (design 2.6, 7.1; 7.3 A9/A11 contract side) on synthetic homes.

S1-S4 are static: action counts, schemas rendered from the one table and packets.SCHEMAS, the generated
reference is fresh, prompts and skill carry no hand-written field list or removed action. S5-S9 drive both
tools through Surface on a recording fake host. S10 (when Hermes is importable) runs the schemas through
Hermes' own provider sanitizers and the job entry and caller() against the real HostAdapter in a temporary home.
No real user data, no live channel. Usage: PYTHONPATH=<hermes-agent> <hermes venv python> tests/surface_acceptance.py
"""
import json
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from kernel_acceptance import D, T0, FakeHost, make_home  # noqa: E402
from hermes_muse import command, entry, install, surface as s  # noqa: E402
from hermes_muse.content_io import DomainError  # noqa: E402
from hermes_muse.kernel import Kernel, notifier, packets, records  # noqa: E402

FAILED = []
MAIN_CALL = {"kind": "user", "session_id": "chat"}


def plain(result):
    """A commitment result without the 1.0.15 plain-words fields, for the tests that pin the rest exactly."""
    return {f: v for f, v in result.items() if f not in ("confirm", "tell_user")}
CRON_CALL = {"kind": "cron", "session_id": "cronrun"}
REMOVED = re.compile(r"\b(notification_(?:add|refresh|review|resolve|prepare|queue|handoff)|source_check|review_complete|"
                     r"run_complete|operations_\w+|finding_record|research_(?:start|status)|content_read|feed_add|feed_list|"
                     r"calendar_window|conversation_read|memory_feedback_review|request_id|signal_id|context\(section)")


def check(name, ok, detail=""):
    print(f"{name} {'PASS' if ok else 'FAIL'} {json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str)[:600]}")
    if not ok:
        FAILED.append(name)


def static():
    kinds = [kind for kind, _, _ in s.MAIN.values()]
    check("S1 counts: muse_manage 20 (17 write + 3 read), muse_job read/observe/submit",
          len(s.MAIN) == 20 and kinds.count("write") == 17 and kinds.count("read") == 3 and list(s.JOB_ACTIONS) == ["read", "observe", "submit"],
          {"main": len(s.MAIN), "writes": kinds.count("write"), "reads": kinds.count("read"), "job": list(s.JOB_ACTIONS)})
    read_schema = s.MAIN["read"][2]["properties"]
    check("F3 read schema adds kind=trace with optional packet_id and ref",
          "trace" in read_schema["kind"]["enum"] and {"packet_id", "ref"} <= set(read_schema),
          {"kind_has_trace": "trace" in read_schema["kind"]["enum"], "fields": sorted(read_schema)})
    prefs_schema = s.MAIN["preferences"][2]
    fields = s.preferences_fields()
    check("K7 preferences schema adds brief; PREFERENCES_UI names match the table and preferences_fields() returns its schemas verbatim",
          "brief" in prefs_schema["properties"] and prefs_schema["properties"]["brief"]["type"] == "boolean" and "briefing" in prefs_schema["properties"]
          and all(name in prefs_schema["properties"] for name in s.PREFERENCES_UI)
          and list(fields) == list(s.PREFERENCES_UI)
          and all(fields[name] == prefs_schema["properties"][name] for name in s.PREFERENCES_UI)
          and not ({"notes", "pause_jobs", "reset_learning"} & set(fields)) and {"deliver", "fade_question", "native_ui", "recheck", "goal_fade_days"} <= set(fields),
          {"ui": list(s.PREFERENCES_UI), "brief": prefs_schema["properties"].get("brief")})

    def prefs_error(changes):
        try:
            s.check_preferences_changes(changes)
        except DomainError as exc:
            return (exc.code, exc.details.get("field"))
        return None

    accepted = [s.check_preferences_changes({"brief": True}),
                s.check_preferences_changes({"start_hour": 8, "blocked_topics": ["x"]})]
    rejected = {name: prefs_error(changes) for name, changes in {
        "empty": {}, "notes": {"notes": "x"}, "fade_q": {"fade_question": "{nope}"}, "pause": {"pause_jobs": True},
        "unknown": {"nope": 1}, "brief_str": {"brief": "yes"}, "hour": {"start_hour": 25}}.items()}
    try:
        s.check_preferences_changes({"notes": "x"})
        chat_msg = ""
    except DomainError as exc:
        chat_msg = str(exc)
    check("K7 check_preferences_changes validates structured fields, refuses empty, chat-only, unknown and wrong-typed values with field codes",
          accepted == [{"brief": True}, {"start_hour": 8, "blocked_topics": ["x"]}]
          and rejected == {"empty": ("invalid_argument", "body"), "notes": ("invalid_argument", "notes"),
                           "fade_q": ("invalid_argument", "fade_question"), "pause": ("invalid_argument", "pause_jobs"),
                           "unknown": ("invalid_argument", "nope"), "brief_str": ("invalid_argument", "brief"),
                           "hour": ("invalid_argument", "start_hour")}
          and "can be changed only in chat" in chat_msg,
          {"rejected": rejected, "chat": chat_msg})
    reset_err = prefs_error({"reset_learning": True})
    try:
        s.check_preferences_changes({"reset_learning": True})
        reset_msg = ""
    except DomainError as exc:
        reset_msg = str(exc)
    check("T7 preferences schema adds chat-only reset_learning; PREFERENCES_UI/preferences_fields exclude it and check_preferences_changes refuses it as chat-only",
          prefs_schema["properties"].get("reset_learning") == {"type": "boolean"} and len(s.MAIN) == 20
          and "reset_learning" not in fields and "reset_learning" not in s.PREFERENCES_UI
          and reset_err == ("invalid_argument", "reset_learning") and "can be changed only in chat" in reset_msg,
          {"reset": prefs_schema["properties"].get("reset_learning"), "ui": list(s.PREFERENCES_UI),
           "error": reset_err, "message": reset_msg})
    check("T15 static: commitment_update is a user-only write and not in AUTOMATION; the automation action table is unchanged",
          s.MAIN["commitment_update"][0] == "write" and "commitment_update" not in s.AUTOMATION
          and set(s.AUTOMATION) == {"goal_update", "assignment_record", "assignment_update"},
          {"automation": sorted(s.AUTOMATION)})
    research_schema = {
        "weekday": {"type": "integer", "minimum": 0, "maximum": 6},
        "every_days": {"type": "integer", "minimum": 1, "maximum": 30},
        "hour": {"type": "integer", "minimum": 0, "maximum": 23},
        "run_now": {"type": "boolean"},
    }
    gc, gu = s.MAIN["goal_create"][2], s.MAIN["goal_update"][2]
    gr, ur = gc["properties"].get("research"), gu["properties"].get("research")
    check("T28a static: research is an optional nullable closed object on goal_create and goal_update (weekday 0-6, every_days 1-30, hour 0-23, run_now boolean); action counts unchanged",
          gr is not None and gr == ur and gr.get("type") == ["object", "null"]
          and gr.get("required") == [] and gr.get("additionalProperties") is False
          and gr.get("properties") == research_schema
          and "research" not in gc["required"] and "research" not in gu["required"]
          and "research brief track" in gr.get("description", "")
          and len(s.MAIN) == 20 and kinds.count("write") == 17 and kinds.count("read") == 3
          and list(s.JOB_ACTIONS) == ["read", "observe", "submit"]
          and s.AUTOMATION["goal_update"]({"goal_id": "g"}) is True
          and s.AUTOMATION["goal_update"]({"goal_id": "g", "research": {"weekday": 1}}) is False
          and s.AUTOMATION["goal_update"]({"goal_id": "g", "research": None}) is False
          and s.AUTOMATION["goal_update"]({"goal_id": "g", "status": "cancelled"}) is False,
          {"research": gr, "automation_research": s.AUTOMATION["goal_update"]({"research": {"weekday": 1}})})
    schemas = {t: s.tool_schema(t) for t in s.TOOLS}
    branches = {t: [b["then"]["properties"]["data"]["title"] for b in schemas[t]["parameters"]["allOf"]] for t in s.TOOLS}
    results = s.JOB_ACTIONS["submit"][2]["properties"]["results"]["items"]["anyOf"]
    check("S2 tool schemas generated from the table; submit results are packets.SCHEMAS verbatim",
          all(branches[t] == list(s.TOOLS[t]) == schemas[t]["parameters"]["properties"]["action"]["enum"] for t in s.TOOLS)
          and [{k: v for k, v in r.items() if k != "title"} for r in results] == list(packets.SCHEMAS.values())
          and all(not set(sc["parameters"]) & {"anyOf", "oneOf"} and "anyOf" not in sc["parameters"]["properties"]["data"] for sc in schemas.values()),
          {t: len(json.dumps(sc)) for t, sc in schemas.items()})
    check("S3 skill reference regenerated from code (single contract source)",
          s.REFERENCE.read_text(encoding="utf-8") == s.reference(), str(s.REFERENCE.relative_to(ROOT)))
    jobs = sorted(p.stem for p in (ROOT / "prompts/jobs").glob("*.md"))
    long = {p.name: n for p in (ROOT / "prompts/jobs").glob("*.md") if (n := len(p.read_text(encoding="utf-8").strip().splitlines())) > 15}
    docs = [ROOT / "prompts/system.md", *(ROOT / "prompts/jobs").glob("*.md"), *(ROOT / "skills/companion").rglob("*.md")]
    stale = {str(p.relative_to(ROOT)): sorted(set(REMOVED.findall(p.read_text(encoding="utf-8")))) for p in docs if REMOVED.search(p.read_text(encoding="utf-8"))}
    tables = [str(p.relative_to(ROOT)) for p in docs if p != s.REFERENCE and re.search(r"^\|\s*`?field`?\s*\|", p.read_text(encoding="utf-8"), re.M)]
    check("S4 job prompts <=15 lines (the no-agent deliver job has none); no removed action, request_id or hand-written field table in prompts/skill",
          jobs == sorted([*packets.JOBS, "weekly", "health"]) == sorted([*(set(j for j, _, _ in install.JOBS.values()) - set(install.NO_AGENT)), "health"]) and not long and not stale and not tables,
          {"jobs": jobs, "long": long, "stale": stale, "tables": tables})
    rs = packets.SCHEMAS["research"]
    rp = rs["properties"]
    check("T28b static: research is the 8th submit schema and its own drained packet job and owned cron (17 actions/3 job actions unchanged)",
          list(packets.SCHEMAS) == ["intake", "patrol", "goals", "review", "feed", "assignment", "opportunity", "research", "recheck", "maintenance", "edition", "checkin"]
          and rs["required"] == ["goal_id", "decision"] and rs["additionalProperties"] is False
          and rp["decision"]["enum"] == ["brief", "nothing"]
          and rp["title"]["maxLength"] == 200 and rp["body"]["maxLength"] == 40000
          and rp["source_refs"]["minItems"] == 1 and rp["source_refs"]["maxItems"] == 20
          and rp["source_refs"]["items"]["maxLength"] == 1000
          and rp["summary"]["maxLength"] == 600 and rp["next_step"]["maxLength"] == 300
          and packets.TYPE_SCHEMAS["research"] == ("research",) and packets.KIND_SCHEMA["research"] == "research"
          and packets.JOBS["research"] == {"type": "research", "period": 3600, "lease": 3600, "items": 2, "drain": True}
          and packets.BUILDERS["research"] is not None and "research" in packets.HANDLERS
          and list(install.JOBS) == ["memory-upkeep", "proactive-watch", "nightly-review", "feed-pulse",
                                     "weekly-governance-review", "deliver", "ponder-1", "ponder-2", "project-research", "deliver-recheck",
                                     "edition-editor", "daily-checkin"]
          and install.JOBS["project-research"] == ("research", "0 * * * *", False)
          and len(s.MAIN) == 20 and list(s.JOB_ACTIONS) == ["read", "observe", "submit"],
          {"research": rs, "job": packets.JOBS["research"], "install": install.JOBS["project-research"]})


class Host(FakeHost):
    def __init__(self, clock):
        super().__init__(clock)
        self.jobs, self.ensured = {"j-intake": {"name": "muse-intake", "enabled": True}}, []
        self.cron = SimpleNamespace(pause=self.pause, outcome=lambda job_id, execution_id=None: None,
                                    jobs=lambda: dict(self.jobs), ensure=self.ensure, wake=lambda job_id: True,
                                    job=lambda key: None)
        self.sessions.live_turn = lambda session_id: None

    def pause(self, job_id, reason):
        self.paused.append(job_id)
        return job_id in self.jobs

    def ensure(self, key, **kwargs):
        self.ensured.append((key, kwargs))
        self.jobs["j-" + key] = {"name": "muse-" + key, "enabled": True}
        return {"id": "j-" + key}

    def command_caller(self, session_id="", **kwargs):
        return "user"


def job_output(k, key):
    """Script Output of one launcher run (cron_entry -> entry.output): the packet JSON, '' when silent."""
    out = entry.output(k, key)
    return "" if not out["wakeAgent"] else json.dumps(out.get("packet") or out, ensure_ascii=False)


def writes_only_in_kernel():
    hits = {f: n for f in ("surface.py", "hooks.py", "entry.py", "install.py", "views.py", "command.py")
            if (n := len(re.findall(r"store\.(?:create|transition|attempt)\(|\bpatch\(", (ROOT / "hermes_muse" / f).read_text(encoding="utf-8"))))}
    check("S11 entity state is written only in kernel/: surface, hooks, entry, install, views and command call kernel functions",
          not hits, hits)


def dynamic(base):
    clock = [T0]
    host = Host(lambda: clock[0])
    home = make_home(base, {"goal_dormant_days": 7, "goal_fade_days": 7})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    host.home = k.home
    ui = s.Surface(k)

    def call(tool, action, data, caller=MAIN_CALL):
        return ui.handle(tool, {"action": action, "data": data}, caller)

    # S5 validation names the field; nothing is coerced
    errors = [call("muse_manage", "goal_create", {"title": "x"}), call("muse_manage", "preferences", {"start_hour": "9"}),
              call("muse_manage", "goal_update", {"goal_id": "g", "colour": "red"}),
              call("muse_manage", "feedback", {"kind": "notice", "id": "n", "value": "meh"}), call("muse_manage", "nope", {})]
    check("S5 argument errors are field-level and actionable",
          [e.get("field") for e in errors] == ["data.criteria", "data.start_hour", "data.colour", "data.value", "action"]
          and all(not e["ok"] and e["code"] == "invalid_argument" for e in errors), [e["error"] for e in errors])

    # S6 main-session writes and reads
    g = call("muse_manage", "goal_create", {"title": "Renew passport", "criteria": "New passport in hand",
                                            "deadline": "2026-12-01T00:00:00+00:00"})
    again = call("muse_manage", "goal_create", {"title": "renew  PASSPORT", "criteria": "dup"})
    call("muse_manage", "goal_create", {"title": "Learn piano", "criteria": "Play one piece"})  # left idle: goes dormant
    slug = g["result"]["goal_id"]
    up = call("muse_manage", "goal_update", {"goal_id": slug, "progress_note": "Photos taken", "waiting_user": True})
    goal_state = k.store.get(f"goal:{slug}")
    interest = call("muse_manage", "interest_record", {"title": "Local jazz", "rationale": "mentioned twice"})
    renewed = call("muse_manage", "interest_record", {"title": "local jazz"})
    idea = call("muse_manage", "idea_add", {"title": "Try the new bakery", "goal_id": slug})
    prefs = call("muse_manage", "preferences", {"ordinary_per_day": 2, "fade_question": "「{title}」已 {days} 天没有进展，还要继续吗？{date} 后自动关闭。",
                                                "notes": "## Coverage scope\nMail and calendar only."})
    note = call("muse_manage", "content_write", {"kind": "note", "id": "person:alice", "body": "# Alice\n", "expected_revision": "absent"})
    read_note = call("muse_manage", "read", {"kind": "note", "id": "person:alice"})
    conflict = call("muse_manage", "content_write", {"kind": "note", "id": "person:alice", "body": "x", "expected_revision": "absent"})
    listed = call("muse_manage", "read", {"kind": "goal"})
    status = call("muse_manage", "read", {"kind": "status"})
    pref_read = call("muse_manage", "read", {"kind": "preferences"})
    check("S6 main writes: user goal without signal (deduped by title), goals.update(by=user), interest/idea, preferences keep body, content CAS, reads",
          g["ok"] and again["result"] == {"result": "existing", "goal_id": slug} and up["ok"] and goal_state["state"] == "waiting"
          and interest["result"]["result"] == "recorded" and renewed["result"]["result"] == "renewed" and idea["ok"] and prefs["ok"]
          and note["result"]["result"] == "written" and read_note["result"]["revision"] == note["result"]["revision"]
          and conflict["code"] == "revision_conflict" and listed["result"]["total"] == 2 and "open" in status["result"]
          and "Mail and calendar only." in pref_read["result"]["body"] and '"ordinary_per_day": 2' in pref_read["result"]["body"],
          {"goal": g, "update": up, "conflict": conflict.get("code"), "status": status["result"]["open"]["goal"]})

    prefs_path = home / "muse" / "PROACTIVE_PREFERENCES.md"
    existing = json.loads(prefs_path.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    header_record = {**existing, "feed_brief": "keep this unknown key"}
    prefs_path.write_text("<!-- hermes-muse " + json.dumps(header_record) + " -->\n# Preferences\nKeep this body.\n", encoding="utf-8")
    saved_brief = call("muse_manage", "preferences", {"brief": True})
    raw_after = prefs_path.read_text(encoding="utf-8")
    header_after = json.loads(raw_after.splitlines()[0][len("<!-- hermes-muse "):-4])
    body_after = raw_after.partition("\n")[2]
    invalid_brief = call("muse_manage", "preferences", {"brief": "yes"})
    unchanged_invalid = prefs_path.read_text(encoding="utf-8")
    notes_only = call("muse_manage", "preferences", {"notes": "Replaced body only.\n"})
    after_notes = prefs_path.read_text(encoding="utf-8")
    header_notes = json.loads(after_notes.splitlines()[0][len("<!-- hermes-muse "):-4])
    check("K7 surface preferences: brief saved through kernel update preserving unknown header key and body; invalid brief refused by schema; notes-only replaces body and stays out of changed (prior shape)",
          saved_brief["ok"] and saved_brief["result"] == {"result": "saved", "changed": ["brief"]}
          and header_after == {**header_record, "briefing": True} and body_after == "# Preferences\nKeep this body.\n"
          and not invalid_brief["ok"] and invalid_brief["code"] == "invalid_argument"
          and invalid_brief.get("field") == "data.brief" and unchanged_invalid == raw_after
          and notes_only["ok"] and notes_only["result"] == {"result": "saved", "changed": []}
          and header_notes == {**header_record, "briefing": True}
          and after_notes.partition("\n")[2] == "Replaced body only.\n",
          {"saved": saved_brief, "header": header_after, "invalid": invalid_brief, "notes": notes_only})

    fence_entry = {"name": "mail.count", "program": ["/usr/local/bin/mailtool", "inbox", "count"], "max_args": 1, "jobs": ["patrol", "watch"]}
    base_header = json.loads(prefs_path.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    prefs_path.write_text("<!-- hermes-muse " + json.dumps({**base_header, "fence_commands": [fence_entry], "fence_allow": ["reminders.status"],
                          "fence_jobs": {"reminders.status": ["patrol"]}, "fence_web_jobs": ["research", "feed"]}) + " -->\n# Preferences\n", encoding="utf-8")
    widening = {"fence_commands": [fence_entry, {**fence_entry, "name": "mail.other"}], "fence_allow": None, "fence_jobs": {"reminders.status": ["patrol", "watch"]},
                "fence_web_jobs": ["research", "feed", "patrol"]}
    unchanged = prefs_path.read_text(encoding="utf-8").splitlines()[0]
    refused = {name: call("muse_manage", "preferences", {name: value}) for name, value in widening.items()}
    refused["fence_commands_wider_jobs"] = call("muse_manage", "preferences", {"fence_commands": [{**fence_entry, "jobs": ["patrol", "nightly"]}]})
    refused["fence_commands_edited"] = call("muse_manage", "preferences", {"fence_commands": [{**fence_entry, "max_args": 5}]})
    kept = prefs_path.read_text(encoding="utf-8").splitlines()[0] == unchanged
    narrowed = call("muse_manage", "preferences", {"fence_commands": [{**fence_entry, "jobs": ["patrol"]}], "fence_allow": [], "fence_web_jobs": ["research"]})
    narrowed_header = json.loads(prefs_path.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    removed = call("muse_manage", "preferences", {"fence_commands": []})
    check("K13-T25d chat can only narrow the fence: adding, widening or re-enabling a command, a job or web access is refused "
          "(Dashboard only), and turning off, removing or fewer jobs is saved",
          all(not r["ok"] and r["code"] == "permission_denied" and "Dashboard" in r["error"] for r in refused.values())
          and set(refused) == {"fence_commands", "fence_allow", "fence_jobs", "fence_web_jobs", "fence_commands_wider_jobs", "fence_commands_edited"}
          and kept and narrowed["ok"] and narrowed_header["fence_commands"] == [{**fence_entry, "jobs": ["patrol"]}] and narrowed_header["fence_allow"] == []
          and narrowed_header["fence_web_jobs"] == ["research"] and removed["ok"],
          {k: r.get("code") for k, r in refused.items()} | {"kept": kept, "narrowed": narrowed, "removed": removed})
    tool_entry = {"name": "mcp_notes_search", "jobs": ["patrol", "watch"]}
    prefs_path.write_text("<!-- hermes-muse " + json.dumps({**base_header, "fence_tools": [tool_entry]}) + " -->\n# Preferences\n", encoding="utf-8")
    unchanged = prefs_path.read_text(encoding="utf-8").splitlines()[0]
    refused = {"off": call("muse_manage", "preferences", {"fence": False}),
               "added": call("muse_manage", "preferences", {"fence_tools": [tool_entry, {"name": "mcp_notes_list"}]}),
               "wider": call("muse_manage", "preferences", {"fence_tools": [{**tool_entry, "jobs": ["patrol", "nightly"]}]}),
               "phone": call("muse_manage", "preferences", {"fence_jobs": {"mobile_location": ["patrol", "nightly"]}})}
    bad_name = call("muse_manage", "preferences", {"fence_tools": [{"name": "mcp_notes_delete"}]})
    kept = prefs_path.read_text(encoding="utf-8").splitlines()[0] == unchanged
    narrowed = call("muse_manage", "preferences", {"fence_tools": [{**tool_entry, "jobs": ["watch"]}], "fence_allow": ["reminders.status"], "fence": True})
    header = json.loads(prefs_path.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    removed = call("muse_manage", "preferences", {"fence_tools": []})
    check("fence switch and tools: chat cannot turn the fence off, add a tool or widen a tool's or phone tool's jobs, "
          "refuses a write-looking name, and may turn it on, narrow or remove",
          all(not r["ok"] and r["code"] == "permission_denied" and "Dashboard" in r["error"] for r in refused.values())
          and not bad_name["ok"] and bad_name["code"] == "invalid_argument" and "delete" in bad_name["error"] and kept
          and narrowed["ok"] and header["fence_tools"] == [{**tool_entry, "jobs": ["watch"]}] and header["fence"] is True and removed["ok"],
          {k: r.get("code") for k, r in refused.items()} | {"bad": bad_name, "narrowed": narrowed, "removed": removed})
    wrong_kind = call("muse_manage", "read", {"kind": "review"})
    near_kind = call("muse_manage", "read", {"kind": "goals"})
    wrong_job = call("muse_job", "submit", {"packet_id": "p"})
    wrong_action = s.Surface(k).handle("muse_manage", {"action": "gol_create", "data": {}}, MAIN_CALL)
    no_field = call("muse_manage", "goal_update", {"goal_id": "g", "status": "done"})
    listed = s.Surface(k).handle("muse_manage", {"action": ["read"], "data": {}}, MAIN_CALL)
    check("1.0.31 a refused call names the field and the legal values, suggests a near miss and says to retry once or answer without Muse",
          not wrong_kind["ok"] and wrong_kind["code"] == "invalid_argument" and wrong_kind["field"] == "data.kind"
          and 'data.kind "review" is not valid; use one of: status, trace, goal' in wrong_kind["error"] and "did you mean" not in wrong_kind["error"]
          and wrong_kind["error"].endswith("Fix that field and retry once, or answer the user without Muse.")
          and no_field["error"].endswith("Fix the problem above and retry once, or answer the user without Muse.") and "field" not in no_field
          and listed["code"] == "invalid_argument" and listed["field"] == "action"
          and "(did you mean goal?)" in near_kind["error"]
          and wrong_job["code"] == "invalid_argument" and wrong_job["error"].endswith("without Muse.")
          and "(did you mean goal_create?)" in wrong_action["error"] and wrong_action["field"] == "action",
          {"kind": wrong_kind, "near": near_kind, "job": wrong_job, "action": wrong_action})
    gated = {"name": "mcp_notes_search", "jobs": ["patrol"], "args": {"k": 1}}
    prefs_path.write_text("<!-- hermes-muse " + json.dumps({**base_header, "fence_tools": [gated]}) + " -->\n# Preferences\n", encoding="utf-8")
    dropped = call("muse_manage", "preferences", {"fence_tools": [{"name": "mcp_notes_search", "jobs": ["patrol"]}]})
    changed = call("muse_manage", "preferences", {"fence_tools": [{**gated, "args": {"k": 2}}]})
    added_arg = call("muse_manage", "preferences", {"fence_tools": [{**gated, "args": {"k": 1, "j": True}}]})
    bad_arg = call("muse_manage", "preferences", {"fence_tools": [{**gated, "args": {"k": [1]}}]})
    domain = call("muse_manage", "preferences", {"fence_tools": [gated, {"name": "mcp_messages_list"}]})
    check("R20a chat may add required args to a tool but not remove or change one; bad args are invalid; a new domain-word tool is "
          "still an added tool (Dashboard only)",
          all(not r["ok"] and r["code"] == "permission_denied" and "Dashboard" in r["error"] for r in (dropped, changed, domain))
          and added_arg["ok"] and not bad_arg["ok"] and bad_arg["code"] == "invalid_argument" and "args" in bad_arg["error"],
          [dropped, changed, added_arg, bad_arg, domain])
    prefs_path.write_text("<!-- hermes-muse " + json.dumps(base_header) + " -->\n# Preferences\n", encoding="utf-8")

    valid_raw = prefs_path.read_text(encoding="utf-8")
    broken_raw = "<!-- hermes-muse not-json -->\n# Preferences\n"
    prefs_path.write_text(broken_raw, encoding="utf-8")
    paused_invalid = call("muse_manage", "preferences", {"pause_jobs": True})
    broken_after = prefs_path.read_text(encoding="utf-8")
    prefs_path.write_text(valid_raw, encoding="utf-8")
    check("K7 preferences pause_jobs works with invalid PROACTIVE_PREFERENCES.md metadata and leaves the file untouched",
          paused_invalid["ok"] and paused_invalid["result"].get("paused_jobs") == list(host.jobs)
          and broken_after == broken_raw,
          {"paused": paused_invalid, "unchanged": broken_after == broken_raw})

    # S7 dormancy question in the user's language (WP4 hook), watch create/stop, feedback, forget
    clock[0] = T0 + 9 * D
    k.tick()
    ask = next((n for n in k.store.query("notice") if n["payload"].get("topic") == "goal-fade"), None)
    watch = call("muse_manage", "watch_create", {"goal_id": slug, "schedule": "every 6h", "prompt": "Check the appointment page",
                                                 "stop_condition": "an appointment is booked"})
    stop = call("muse_manage", "watch_stop", {"watch_id": watch["result"]["watch_id"]})
    fb = call("muse_manage", "feedback", {"kind": "interest", "id": interest["result"]["id"], "value": "stop"})
    gone = call("muse_manage", "forget", {"kind": "note", "id": "person:alice", "expected_revision": read_note["result"]["revision"]})
    prep = call("muse_manage", "installation_prepare", {"operation": "disable"})
    paused = call("muse_manage", "preferences", {"pause_jobs": True})
    ensured = host.ensured[0] if host.ensured else (None, {})
    check("S7 fade question uses the user's template; watch job via host cron and stop pauses it; feedback stops; forget deletes; disable plan + pause",
          ask is not None and ask["payload"]["text"].startswith("「Learn piano」已 7 天") and watch["ok"]
          and ensured[1].get("entry") == s.ROOT / "cron_entry.py" and stop["result"]["job_paused"]
          and fb["result"]["state"] == "stopped" and gone["result"]["result"] == "deleted"
          and prep["result"]["read_only"] and paused["result"]["paused_jobs"] == list(host.jobs),
          {"ask": ask and ask["payload"]["text"], "watch": watch, "fb": fb, "paused": paused})

    # S8 job runs: entry output, read/observe/submit, feed file written by the content writer
    host.add("chat", "user", "I decided: dentist on Friday at 3pm", clock[0] + 10)
    clock[0] += 60
    out = job_output(k, "memory-upkeep")
    packet = json.loads(out)
    item = packet["items"][0]
    read = call("muse_job", "read", {"packet_id": packet["id"], "ref": item["ref"]}, CRON_CALL)
    sub = call("muse_job", "submit", {"packet_id": packet["id"], "results": [
        {"ref": item["ref"], "disposition": "saved", "facts": ["Dentist Friday 3pm"], "goal_hint": "new"}]}, CRON_CALL)
    patrol = json.loads(job_output(k, "proactive-watch"))
    obs = call("muse_job", "observe", {"packet_id": patrol["id"], "source_id": "mail:work",
                                       "items": [{"upstream_id": "<m1@example.com>", "title": "Invoice due today", "ts": clock[0]}]}, CRON_CALL)
    verdict = call("muse_job", "submit", {"packet_id": patrol["id"], "results": [
        {"candidate_ref": obs["result"]["items"][0]["ref"], "verdict": "send", "text": "Invoice due today", "priority": "time_sensitive"}]}, CRON_CALL)
    # interest stopped above: record a fresh one for the feed packet
    call("muse_manage", "interest_record", {"title": "Rust async"})
    feed = json.loads(job_output(k, "feed-pulse"))
    fsub = call("muse_job", "submit", {"packet_id": feed["id"], "results": [{"interest_ref": feed["items"][0]["ref"], "article": {
        "title": "Async drop", "body": "What changed and why it matters.", "source_refs": ["https://example.com/a"]}}]}, CRON_CALL)
    path = fsub["result"][0].get("path", "")
    feed_file = home / "muse" / path
    listed_feed = call("muse_manage", "read", {"kind": "feed"})
    deleted = call("muse_manage", "feed_update", {"id": listed_feed["result"]["items"][0]["id"], "change": "delete"})
    empty_nightly = job_output(k, "feed-pulse")
    weekly = json.loads(job_output(k, "weekly-governance-review"))
    check("S8 job runs: packet as Script Output, read/submit/observe through muse_job, article file written then deleted, empty packet silent",
          read["ok"] and sub["result"][0].get("state") == "disposed" and obs["ok"] and verdict["result"][0].get("result") == "drafted"
          and fsub["ok"] and "article" not in fsub["result"][0] and not feed_file.exists() and deleted["ok"]
          and path.startswith(records.FEED_DIR) and empty_nightly == "" and weekly["job"] == "weekly" and "signal" in weekly["last_7_days"],
          {"submit": sub, "verdict": verdict, "feed": fsub, "weekly": weekly["last_7_days"]})

    # F3 read(kind=trace): trace a notice or packet item, with field-level errors
    notice_id = verdict["result"][0].get("notice")
    trace_ref = obs["result"]["items"][0]["ref"]
    t_entity = call("muse_manage", "read", {"kind": "trace", "id": notice_id})
    t_packet = call("muse_manage", "read", {"kind": "trace", "packet_id": patrol["id"], "ref": trace_ref})
    trace_not_found = [call("muse_manage", "read", {"kind": "trace", "id": "notice:missing"}),
                       call("muse_manage", "read", {"kind": "trace", "packet_id": "packet:missing", "ref": trace_ref}),
                       call("muse_manage", "read", {"kind": "trace", "packet_id": patrol["id"], "ref": "o99"})]
    trace_invalid = [call("muse_manage", "read", {"kind": "trace"}),
                     call("muse_manage", "read", {"kind": "trace", "packet_id": patrol["id"]}),
                     call("muse_manage", "read", {"kind": "trace", "ref": trace_ref}),
                     call("muse_manage", "read", {"kind": "trace", "id": notice_id, "packet_id": patrol["id"], "ref": trace_ref})]
    check("F3 read(kind=trace): by entity id or packet_id+ref shows origin, result and live notice; "
          "bad ids are not_found, missing selectors invalid_argument",
          t_entity["ok"] and t_packet["ok"]
          and t_entity["result"]["origin"] == {"packet_id": patrol["id"], "item_ref": trace_ref}
          and t_entity["result"]["result"]["notice"] == notice_id
          and t_entity["result"]["live_notice"]["id"] == notice_id
          and t_packet["result"]["packet"]["id"] == patrol["id"]
          and t_packet["result"]["result"] == t_entity["result"]["result"]
          and t_packet["result"]["live_notice"]["id"] == notice_id
          and all(r["code"] == "not_found" for r in trace_not_found)
          and all(r["code"] == "invalid_argument" for r in trace_invalid),
          {"entity_origin": t_entity.get("result", {}).get("origin"),
           "packet_live": t_packet.get("result", {}).get("live_notice"),
           "not_found": [r.get("code") for r in trace_not_found],
           "invalid": [r.get("code") for r in trace_invalid]})

    # S9 authorization by caller: cron/delegated/group/main boundaries
    denied = {
        "cron_goal_create": call("muse_manage", "goal_create", {"title": "t", "criteria": "c"}, CRON_CALL),
        "cron_preferences": call("muse_manage", "preferences", {"start_hour": 8}, CRON_CALL),
        "cron_tools_note": call("muse_manage", "content_write", {"kind": "tools_note", "id": "current", "body": "x", "expected_revision": "absent"}, CRON_CALL),
        "child_write": call("muse_manage", "idea_add", {"title": "x"}, {**MAIN_CALL, "kind": "child"}),
        "group": call("muse_manage", "read", {"kind": "goal"}, {**MAIN_CALL, "kind": "group"}),
        "machine_goal_create": call("muse_manage", "goal_create", {"title": "t", "criteria": "c"}, {**MAIN_CALL, "kind": "other"}),
        "main_submit": call("muse_job", "submit", {"packet_id": "p", "results": []}),
    }
    allowed = [call("muse_manage", "content_write", {"kind": "dream", "id": "2026-11-07", "body": "# Dream\n", "expected_revision": "absent"}, CRON_CALL),
               call("muse_manage", "read", {"kind": "goal"}, {**MAIN_CALL, "kind": "child"}),
               call("muse_manage", "read", {"kind": "goal"}, CRON_CALL)]  # any cron run, also the user's own jobs
    check("S9 authorization: only the private main session changes state; any cron reads and writes notes/dreams/alignment, "
          "Muse jobs submit; children read; group and machine callers are refused",
          all(r["code"] == "permission_denied" for r in denied.values()) and all(r["ok"] for r in allowed),
          {n: r.get("code") for n, r in denied.items()})

    # One gate to the model: every result redacted; every read pages at READ_MAX; no tool runs while install migrates.
    body = "password: hunter22-synthetic\n" + "x" * 30000
    call("muse_manage", "content_write", {"kind": "note", "id": "person:long", "body": body, "expected_revision": "absent"})
    first = call("muse_manage", "read", {"kind": "note", "id": "person:long"})["result"]
    rest = call("muse_manage", "read", {"kind": "note", "id": "person:long", "offset": first["next_offset"]})["result"]
    for i in range(80):
        call("muse_manage", "idea_add", {"title": f"synthetic idea {i} " + "y" * 150})
    listed = call("muse_manage", "read", {"kind": "idea", "limit": 100})["result"]
    marker = k.home / "muse" / "migrating.json"
    marker.write_text(json.dumps({"at": clock[0], "pid": 1}))
    busy = call("muse_manage", "read", {"kind": "goal"})
    marker.unlink()
    check("S12 model gate: results redacted, reads paged at 12k with next_offset, tools refused while an install runs",
          "hunter22" not in json.dumps(first) and len(first["body"]) <= s.READ_MAX and first["next_offset"] == s.READ_MAX
          and "next_offset" in rest and len(json.dumps(listed)) < 2 * s.READ_MAX and listed["next_offset"] == len(listed["items"])
          and busy["code"] == "host_unavailable",
          {"page": len(first["body"]), "listed": len(listed["items"]), "busy": busy})

    # S13 the two assignment actions and the two new content kinds, and who may use them
    table = {"executors": {"agent": {"run": "agent start", "status": "agent inspect", "send": "agent send"}}, "rules": []}
    broken = call("muse_manage", "content_write", {"kind": "rules", "id": "current", "body": "<!-- hermes-muse {\"rules\": 1} -->\n", "expected_revision": "absent"})
    written = call("muse_manage", "content_write", {"kind": "rules", "id": "current", "expected_revision": "absent",
                                                    "body": "<!-- hermes-muse " + json.dumps(table) + " -->\n# Rules\n"})
    decision = call("muse_manage", "content_write", {"kind": "decisions", "id": "current", "body": "# Decisions\n", "expected_revision": "absent"})
    g = call("muse_manage", "goal_create", {"title": "Ship the fix", "criteria": "Merged"})["result"]["goal_id"]
    recorded = call("muse_manage", "assignment_record", {"goal_id": g, "executor": "agent", "handle": "h1"})
    unknown = call("muse_manage", "assignment_record", {"goal_id": g, "executor": "stranger", "handle": "h2"})
    aid = recorded["result"]["assignment_id"]
    bare = call("muse_manage", "assignment_update", {"assignment_id": aid, "state": "done", "conclusion": "Merged"})
    stopped = call("muse_manage", "assignment_update", {"assignment_id": aid, "state": "stopped"})
    page = call("muse_manage", "read", {"kind": "goal", "id": g})["result"]["links"]
    back = call("muse_manage", "read", {"kind": "assignment", "id": aid})["result"]["links"]
    no_proof = call("muse_manage", "goal_update", {"goal_id": g, "status": "done"})
    proof = call("muse_manage", "goal_update", {"goal_id": g, "status": "done", "evidence": "commit abc123"})
    cron_read = call("muse_manage", "read", {"kind": "decisions"}, CRON_CALL)
    cron_write = call("muse_manage", "content_write", {"kind": "decisions", "id": "current", "body": "x", "expected_revision": "absent"}, CRON_CALL)
    cron_assign = call("muse_manage", "assignment_record", {"goal_id": g, "executor": "agent", "handle": "h3"}, CRON_CALL)
    child = call("muse_manage", "assignment_update", {"assignment_id": aid, "state": "running"}, {"kind": "child", "session_id": "c"})
    week = entry.weekly(k, clock[0])
    check("S13 assignments and rules from the main session: a broken RULES.md is refused, an unknown executor named, done needs evidence, pages link onward; cron reads decisions and writes neither; a child only reads",
          broken["code"] == "invalid_argument" and written["ok"] and decision["ok"] and recorded["ok"] and "agent" in unknown["error"]
          and "evidence" in bare["error"] and stopped["result"]["state"] == "stopped" and page["assignments"][0]["id"] == aid and back["goal"] == f"goal:{g}"
          and "evidence" in no_proof["error"] and proof["result"]["status"] == "done" and cron_read["ok"] and cron_write["code"] == "permission_denied"
          and cron_assign["code"] == "permission_denied" and child["code"] == "permission_denied" and week["assignments"]["by_executor"]["agent"]["stopped"] == 1,
          {"broken": broken, "recorded": recorded, "no_proof": no_proof, "week": week["assignments"]})


    # F4: structured decision fields, owner answers and per-item refusal of non-ask fields.
    ask = notifier.draft(k, text="Ship it?", priority="urgent", upstream_id="surface-f4-ask", title="Ship it?", kind="ask",
                         options=["Yes", "No"], recommendation="Yes", now=clock[0])
    claimed = notifier.claim(k, {"id": "j-deliver", "deliver": "bot-chat"}, "exec-surface-f4", clock[0])
    notifier.apply(k, claimed[0], {"status": "sent", "outcome": "delivered"}, clock[0] + 1)
    ans = call("muse_manage", "feedback", {"kind": "notice", "id": ask["id"], "value": "answered",
                                            "choice": " Yes ", "note": "  Go ahead  "})
    answered = k.store.get(ask["id"])
    bad_choice = call("muse_manage", "feedback", {"kind": "notice", "id": ask["id"], "value": "answered", "choice": "Maybe"})
    unsent = notifier.draft(k, text="Not sent yet?", priority="urgent", upstream_id="surface-f4-unsent", title="Not sent?",
                            kind="ask", options=["Yes", "No"], now=clock[0])
    bad_state = call("muse_manage", "feedback", {"kind": "notice", "id": unsent["id"], "value": "answered", "choice": "Yes"})
    bad_choice_only = call("muse_manage", "feedback", {"kind": "interest", "id": interest["result"]["id"], "value": "stop", "choice": "Yes"})
    denied = [call("muse_manage", "feedback", {"kind": "notice", "id": ask["id"], "value": "answered", "choice": "Yes"}, caller)
              for caller in (CRON_CALL, {**MAIN_CALL, "kind": "child"}, {**MAIN_CALL, "kind": "automation"},
                             {**MAIN_CALL, "kind": "group"}, {**MAIN_CALL, "kind": "other"})]
    check("F4 surface feedback answered: owner records choice/note on a sent ask (state unchanged); bad choice, unsent state, "
          "choice on another value and non-user callers are refused",
          ans["ok"] and ans["result"] == {"result": "recorded", "id": ask["id"], "state": "sent"}
          and answered["payload"]["answer"] == {"choice": "Yes", "note": "Go ahead", "at": clock[0]}
          and bad_choice["code"] == "invalid_argument" and "Yes" in bad_choice["error"] and "No" in bad_choice["error"]
          and k.store.get(ask["id"])["payload"]["answer"]["choice"] == "Yes"
          and bad_state["code"] == "invalid_argument" and bad_choice_only["code"] == "invalid_argument"
          and all(r["code"] == "permission_denied" for r in denied),
          {"ans": ans, "bad_choice": bad_choice, "bad_state": bad_state, "denied": [r.get("code") for r in denied]})

    rules_read = call("muse_manage", "read", {"kind": "rules"})
    table = {"executors": {"agent": {"run": "agent start {brief}", "status": "agent inspect {handle}", "send": "agent send {handle} {message}"}},
             "rules": [{"name": "merge", "when": {"title": "Merge request"}, "do": "ask"}]}
    written = call("muse_manage", "content_write", {"kind": "rules", "id": "current", "expected_revision": rules_read["result"]["revision"],
                                                    "body": "<!-- hermes-muse " + json.dumps(table) + " -->\n# Rules\n"})
    patrol = json.loads(job_output(k, "proactive-watch"))
    obs = call("muse_job", "observe", {"packet_id": patrol["id"], "source_id": "github:work", "items": [
        {"upstream_id": "surface-f4-merge", "title": "Merge request 7", "url": "https://example.invalid/merge/7", "ts": clock[0]},
        {"upstream_id": "surface-f4-plain", "title": "Plain news", "ts": clock[0]}]}, CRON_CALL)
    refs = [i["ref"] for i in obs["result"]["items"]]
    sub = call("muse_job", "submit", {"packet_id": patrol["id"], "results": [
        {"candidate_ref": refs[0], "verdict": "send", "text": "Merge it?", "options": [" Merge ", "Hold"], "recommendation": "Merge"},
        {"candidate_ref": refs[1], "verdict": "send", "text": "News", "options": ["a", "b"]}]}, CRON_CALL)
    ask_notice = k.store.get(sub["result"][0].get("notice")) if sub["result"][0].get("notice") else {}
    check("F4 surface submit: options/recommendation stored on a do=ask notice; options on a non-ask observed item is a per-item error",
          written["ok"] and obs["result"]["items"][0]["do"] == "ask" and "rule" not in obs["result"]["items"][1]
          and sub["result"][0].get("result") == "drafted" and ask_notice.get("payload", {}).get("kind") == "ask"
          and ask_notice["payload"].get("options") == ["Merge", "Hold"]
          and ask_notice["payload"].get("recommendation") == "Merge"
          and "error" in sub["result"][1] and "options" in sub["result"][1]["error"]
          and not [n for n in k.store.query("notice") if n["natural_key"] == "src:surface-f4-plain"],
          {"obs": obs, "sub": sub})



    # K2: candidate journal through the surface: observe/submit rows, query/paging, trace, why validation, TTL.
    from hermes_muse.kernel.store import keys as store_keys
    k2_base = clock[0]
    jpatrol = json.loads(job_output(k, "proactive-watch"))
    jobs = call("muse_job", "observe", {"packet_id": jpatrol["id"], "source_id": "mail:work", "items": [
        {"upstream_id": "k2-surface-skip", "title": "Candidate skip alpha", "url": "https://example.invalid/k2-skip", "ts": k2_base - 5},
        {"upstream_id": "k2-surface-send", "title": "Candidate send beta", "ts": k2_base - 4}]}, CRON_CALL)
    jrefs = [i["ref"] for i in jobs["result"]["items"]]
    jsub = call("muse_job", "submit", {"packet_id": jpatrol["id"], "results": [
        {"candidate_ref": jrefs[0], "verdict": "skip", "why": "  unique-skip-reason-alpha  "},
        {"candidate_ref": jrefs[1], "verdict": "send", "text": "Should fail", "why": "nope"}]}, CRON_CALL)
    beta_before = call("muse_manage", "read", {"kind": "candidate", "query": "beta"})
    too_long = call("muse_job", "submit", {"packet_id": jpatrol["id"], "results": [
        {"candidate_ref": jrefs[0], "verdict": "skip", "why": "x" * 201}]}, CRON_CALL)
    check("K2 surface patrol submit: skip with why logs a candidate; why on send is a per-item error with no candidate; why >200 refused by schema",
          jobs["ok"] and jsub["ok"] and jsub["result"][0].get("result") == "skipped"
          and "error" in jsub["result"][1] and beta_before["result"]["total"] == 0
          and not too_long["ok"] and too_long["code"] == "invalid_argument"
          and "why" in (too_long.get("field", "") + too_long.get("error", "")),
          {"jsub": jsub.get("result"), "beta": beta_before, "too_long": too_long})

    clock[0] += 10
    jsub2 = call("muse_job", "submit", {"packet_id": jpatrol["id"], "results": [
        {"candidate_ref": jrefs[1], "verdict": "send", "text": "Worth knowing"}]}, CRON_CALL)
    jnotice = jsub2["result"][0].get("notice") if jsub2["ok"] else None
    cid_a = k.store.query("candidate", natural_key=store_keys.candidate_key(jpatrol["id"], jrefs[0]))[0]["id"]
    cid_b = k.store.query("candidate", natural_key=store_keys.candidate_key(jpatrol["id"], jrefs[1]))[0]["id"]
    listed = call("muse_manage", "read", {"kind": "candidate", "query": "candidate "})
    page1 = call("muse_manage", "read", {"kind": "candidate", "query": "candidate ", "limit": 1})
    page2 = call("muse_manage", "read", {"kind": "candidate", "query": "candidate ", "offset": 1, "limit": 1})
    q_title = call("muse_manage", "read", {"kind": "candidate", "query": "SKIP ALPHA"})
    q_why = call("muse_manage", "read", {"kind": "candidate", "query": "unique-skip-reason-alpha"})
    q_up = call("muse_manage", "read", {"kind": "candidate", "query": "k2-surface-send"})
    q_key = call("muse_manage", "read", {"kind": "candidate", "query": "SRC:K2-SURFACE-SEND"})
    check("K2 read(kind=candidate): only logged rows, newest first, casefold query over title/upstream/notice_key/why, paging",
          jsub2["ok"] and jsub2["result"][0].get("result") == "drafted" and listed["ok"]
          and [i["id"] for i in listed["result"]["items"]] == [cid_b, cid_a]
          and listed["result"]["total"] == 2 and "next_offset" not in listed["result"]
          and [i["id"] for i in page1["result"]["items"]] == [cid_b] and page1["result"]["next_offset"] == 1
          and [i["id"] for i in page2["result"]["items"]] == [cid_a] and "next_offset" not in page2["result"]
          and [i["id"] for i in q_title["result"]["items"]] == [cid_a]
          and [i["id"] for i in q_why["result"]["items"]] == [cid_a]
          and [i["id"] for i in q_up["result"]["items"]] == [cid_b]
          and [i["id"] for i in q_key["result"]["items"]] == [cid_b],
          {"ids": [cid_a, cid_b], "listed": listed.get("result"), "q": [q_title["result"].get("total"), q_why["result"].get("total"),
                                                                     q_up["result"].get("total"), q_key["result"].get("total")]})
    read_a = call("muse_manage", "read", {"kind": "candidate", "id": cid_a})
    trace_b = call("muse_manage", "read", {"kind": "trace", "id": cid_b})
    check("K2 candidate read by id and read(kind=trace, id=candidate_id) show origin, result and live notice",
          read_a["ok"] and read_a["result"]["id"] == cid_a
          and read_a["result"]["payload"]["verdict"] == "skip"
          and read_a["result"]["payload"]["why"] == "unique-skip-reason-alpha"
          and read_a["result"]["payload"]["origin"] == {"packet_id": jpatrol["id"], "item_ref": jrefs[0]}
          and trace_b["ok"] and trace_b["result"]["origin"] == {"packet_id": jpatrol["id"], "item_ref": jrefs[1]}
          and trace_b["result"]["result"]["notice"] == jnotice
          and trace_b["result"]["live_notice"]["id"] == jnotice,
          {"read_a": read_a.get("result", {}).get("payload"), "trace_b": trace_b.get("result", {}).get("origin")})

    clock[0] = k2_base + 30 * D + 60
    k.tick()
    after_list = call("muse_manage", "read", {"kind": "candidate", "query": "candidate "})
    read_a_after = call("muse_manage", "read", {"kind": "candidate", "id": cid_a})
    trace_b_after = call("muse_manage", "read", {"kind": "trace", "id": cid_b})
    check("K2 expired candidates leave the candidate list, payload text is scrubbed, and trace by candidate id still resolves",
          after_list["ok"] and after_list["result"]["items"] == [] and after_list["result"]["total"] == 0
          and read_a_after["ok"] and read_a_after["result"]["payload"]["title"] is None
          and read_a_after["result"]["payload"]["why"] is None
          and read_a_after["result"]["payload"]["origin"] == {"packet_id": jpatrol["id"], "item_ref": jrefs[0]}
          and trace_b_after["ok"] and trace_b_after["result"]["origin"] == {"packet_id": jpatrol["id"], "item_ref": jrefs[1]}
          and trace_b_after["result"]["result"]["notice"] == jnotice,
          {"after_list": after_list.get("result"), "read_a": read_a_after.get("result", {}).get("payload"),
           "trace": trace_b_after.get("result", {}).get("origin")})

    from hermes_muse.kernel import journal
    live_cand = journal.record(k, "packet:k2-mixed", "o1", {
        "kind": "observed", "source_id": "mail:work", "title": "Candidate live mixed", "upstream_id": "k2-live-mixed"},
        "skip", why="still live", now=clock[0])
    mixed = call("muse_manage", "read", {"kind": "candidate"})
    check("K2 unqueried candidate list returns only logged rows while expired rows exist",
          mixed["ok"] and mixed["result"]["total"] == 1
          and [i["id"] for i in mixed["result"]["items"]] == [live_cand["id"]]
          and mixed["result"]["items"][0]["state"] == "logged",
          {"mixed": mixed.get("result"), "live": live_cand["id"], "expired": [cid_a, cid_b]})

    # K1: commitments through the surface (intake schema, read/status, feedback stop, forget)
    c1_clock = [T0]
    k1_host = Host(lambda: c1_clock[0])
    k1_home = make_home(base / "k1-surface", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k1 = Kernel(k1_home, adapter=k1_host, clock=lambda: c1_clock[0])
    k1_host.home = k1.home
    k1_ui = s.Surface(k1)

    def k1_call(tool, action, data, caller=MAIN_CALL):
        return k1_ui.handle(tool, {"action": action, "data": data}, caller)

    k1_host.add("chat", "user", "Remind me to send the synthetic deck by 2026-10-30. Include the final slide.", T0 - 10)
    k1_out = job_output(k1, "memory-upkeep")
    k1_packet = json.loads(k1_out)
    k1_item = k1_packet["items"][0]
    check("K1 surface intake schema accepts commitment and open_commitments context starts empty",
          k1_packet["context"]["open_commitments"] == [] and "commitment" in k1_packet["schema"]["intake"]["properties"],
          k1_packet["context"])
    too_long = k1_call("muse_job", "submit", {"packet_id": k1_packet["id"], "results": [
        {"ref": k1_item["ref"], "disposition": "saved", "commitment": {"action": "add", "what": "x" * 301}}]}, CRON_CALL)
    check("K1 schema refuses oversized nested commitment.what before the handler",
          not too_long["ok"] and too_long["code"] == "invalid_argument"
          and "commitment.what" in (too_long.get("field", "") + too_long.get("error", ""))
          and k1.store.query("signal", natural_key=k1_item["ref"])[0]["state"] == "new",
          {"error": too_long.get("error"), "field": too_long.get("field")})
    k1_due = T0 + 23 * 3600  # 2026-10-30 09:00 UTC
    k1_sub = k1_call("muse_job", "submit", {"packet_id": k1_packet["id"], "results": [
        {"ref": k1_item["ref"], "disposition": "saved", "commitment": {
            "action": "add", "kind": "reminder", "what": "Send the synthetic deck",
            "quote": "include the FINAL slide", "due": "2026-10-30"}}]}, CRON_CALL)
    from hermes_muse.kernel.store import keys as k1_keys
    k1_row = k1.store.query("commitment", natural_key=k1_keys.commitment_key(k1_item["ref"], "Send the synthetic deck"))
    k1_c = k1_row[0] if k1_row else None
    check("K1 surface muse_job submit creates a commitment with kind reminder, date due and normalized quote",
          k1_sub["ok"] and k1_sub["result"][0].get("state") == "disposed" and k1_c and k1_c["payload"]["due_at"] == k1_due
          and k1_c["payload"]["quote"] == "include the FINAL slide" and k1_c["deadline"] == k1_due + 7 * D,
          {"out": k1_sub, "payload": k1_c and k1_c["payload"]})
    cid = k1_c["id"] if k1_c else ""
    from hermes_muse.kernel import intake as k1_intake
    k1_sig = k1.store.query("signal", natural_key=k1_item["ref"])[0]
    k1_titles = [k1_intake._prepare(k1, k1_sig, {"action": "add", "what": w}, None, T0)[1]["what"]
                 for w in ("remind me to call the bank", "Please remind me", "Dentist appointment")]
    check("intake never refuses a request-style what: the phrase and an immediate 'to' are stripped, an empty rest keeps the original",
          k1_titles == ["Call the bank", "Please remind me", "Dentist appointment"], k1_titles)
    k1_list = k1_call("muse_manage", "read", {"kind": "commitment"})
    k1_query = k1_call("muse_manage", "read", {"kind": "commitment", "query": "SYNTHETIC DECK"})
    k1_byid = k1_call("muse_manage", "read", {"kind": "commitment", "id": cid})
    k1_status = k1_call("muse_manage", "read", {"kind": "status"})
    check("K1 read(kind=commitment) row label is what, query matches casefold, by-id returns payload and status counts open",
          k1_list["ok"] and k1_list["result"]["total"] == 1
          and k1_list["result"]["items"][0]["title"] == "Send the synthetic deck"
          and k1_list["result"]["items"][0]["id"] == cid and k1_query["ok"] and k1_query["result"]["total"] == 1
          and k1_byid["ok"] and k1_byid["result"]["payload"]["kind"] == "reminder"
          and k1_byid["result"]["payload"]["what"] == "Send the synthetic deck"
          and k1_status["ok"] and k1_status["result"]["open"]["commitment"] == {"open": 1},
          {"list": k1_list.get("result"), "status": k1_status.get("result", {}).get("open")})
    c1_clock[0] = k1_due
    k1.tick()
    reminder = k1.store.query("notice", natural_key=k1_keys.commitment_notice_key(cid, k1_due))[0]
    k1_fb = k1_call("muse_manage", "feedback", {"kind": "commitment", "id": cid, "value": "stop"})
    k1_dropped = k1.store.get(cid)
    reminder_after = k1.store.get(reminder["id"])
    check("K1 tick reminder is withdrawn by surface feedback stop; commitment becomes dropped",
          reminder["state"] == "scheduled" and k1_dropped["state"] == "dropped"
          and k1_fb["ok"] and k1_fb["result"]["state"] == "dropped" and reminder_after["state"] == "withdrawn",
          {"fb": k1_fb, "reminder": reminder_after["state"], "state": k1_dropped["state"]})
    k1_host.add("chat", "user", "I promised to archive the synthetic notes. Archive the synthetic notes tomorrow.", c1_clock[0] - 1)
    k1.tick()
    k1_packet2 = json.loads(job_output(k1, "memory-upkeep"))
    k1_item2 = k1_packet2["items"][0]
    k1_sub2 = k1_call("muse_job", "submit", {"packet_id": k1_packet2["id"], "results": [
        {"ref": k1_item2["ref"], "disposition": "saved", "commitment": {
            "action": "add", "what": "Archive the synthetic notes", "quote": "Archive the synthetic notes tomorrow."}}]}, CRON_CALL)
    k1_c2 = k1.store.query("commitment", natural_key=k1_keys.commitment_key(k1_item2["ref"], "Archive the synthetic notes"))[0]
    k1_page1 = k1_call("muse_manage", "read", {"kind": "commitment", "limit": 1})
    k1_page2 = k1_call("muse_manage", "read", {"kind": "commitment", "offset": 1, "limit": 1})
    check("K1 read(kind=commitment) pages with next_offset across open and dropped rows",
          k1_sub2["ok"] and k1_page1["ok"] and k1_page2["ok"]
          and len(k1_page1["result"]["items"]) == 1 and k1_page1["result"]["next_offset"] == 1
          and len(k1_page2["result"]["items"]) == 1 and len(k1_page2["result"]["items"]) == 1
          and {k1_page1["result"]["items"][0]["id"], k1_page2["result"]["items"][0]["id"]} == {cid, k1_c2["id"]}
          and k1_page1["result"]["total"] == k1_page2["result"]["total"] == 2 and "next_offset" not in k1_page2["result"],
          {"p1": k1_page1.get("result"), "p2": k1_page2.get("result")})
    k1_fg = k1_call("muse_manage", "forget", {"kind": "commitment", "id": k1_c2["id"]})
    k1_c2_after = k1.store.get(k1_c2["id"])
    k1_tomb = k1.store.query("tombstone", natural_key=k1_c2["natural_key"])
    check("K1 surface forget commitment scrubs what/quote, writes tombstone and drops it",
          k1_fg["ok"] and k1_fg["result"]["result"] == "forgotten"
          and k1_c2_after["state"] == "dropped" and k1_c2_after["payload"]["what"] == ""
          and k1_c2_after["payload"]["quote"] == "" and k1_c2_after["payload"]["forgotten"] is True
          and len(k1_tomb) == 1 and k1_tomb[0]["payload"]["kind"] == "commitment",
          {"forget": k1_fg, "payload": k1_c2_after["payload"], "tombstone": len(k1_tomb)})

    # K3: annual dates through the surface (intake schema, read/status, paging, feedback stop, forget)
    k3_clock = [T0]
    k3_host = Host(lambda: k3_clock[0])
    k3_home = make_home(base / "k3-surface", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k3 = Kernel(k3_home, adapter=k3_host, clock=lambda: k3_clock[0])
    k3_host.home = k3.home
    k3_ui = s.Surface(k3)

    def k3_call(tool, action, data, caller=MAIN_CALL):
        return k3_ui.handle(tool, {"action": action, "data": data}, caller)

    k3_host.add("chat", "user", "My synthetic surface birthday is 11-12. Remember the SURFACE birthday.", T0 - 10)
    k3_packet = json.loads(job_output(k3, "memory-upkeep"))
    k3_item = k3_packet["items"][0]
    k3_aschema = k3_packet["schema"]["intake"]["properties"]["annual_date"]
    check("K3 surface intake schema declares annual_date fields, enums, required and limits; new kinds listed",
          set(k3_aschema["properties"]) == {"label", "month_day", "kind", "quote"}
          and k3_aschema["required"] == ["label", "month_day", "kind"]
          and k3_aschema["additionalProperties"] is False
          and k3_aschema["properties"]["kind"]["enum"] == ["birthday", "anniversary", "renewal", "deadline"]
          and k3_aschema["properties"]["label"]["maxLength"] == 120
          and k3_aschema["properties"]["month_day"]["maxLength"] == 5
          and k3_aschema["properties"]["quote"]["maxLength"] == 500
          and "annual_date" in s.ENTITY_KINDS and "annual_date" in s.FORGETTABLE
          and "annual_date" in s.MAIN["feedback"][2]["properties"]["kind"]["enum"],
          k3_aschema)
    k3_invalids = {}
    for name, annual, expected in (
            ("bad_kind", {"label": "X", "month_day": "11-12", "kind": "holiday"}, "annual_date.kind"),
            ("long_month_day", {"label": "X", "month_day": "2026-01-01", "kind": "birthday"}, "annual_date.month_day"),
            ("long_label", {"label": "l" * 121, "month_day": "11-12", "kind": "birthday"}, "annual_date.label"),
            ("extra_field", {"label": "X", "month_day": "11-12", "kind": "birthday", "colour": "red"},
             "annual_date.colour")):
        k3_invalids[name] = (k3_call("muse_job", "submit", {"packet_id": k3_packet["id"], "results": [
            {"ref": k3_item["ref"], "disposition": "saved", "annual_date": annual}]}, CRON_CALL), expected)
    check("K3 schema refuses invalid kind, month_day, label and extra field before the handler",
          all(not out["ok"] and out["code"] == "invalid_argument"
              and expected in (out.get("field", "") + out.get("error", ""))
              and k3.store.query("signal", natural_key=k3_item["ref"])[0]["state"] == "new"
              for out, expected in k3_invalids.values())
          and not k3.store.query("annual_date"),
          {name: out.get("error") for name, (out, _) in k3_invalids.items()})
    k3_sub = k3_call("muse_job", "submit", {"packet_id": k3_packet["id"], "results": [
        {"ref": k3_item["ref"], "disposition": "saved", "annual_date": {
            "label": " Synthetic surface birthday ", "month_day": "11-12", "kind": "birthday",
            "quote": "the SURFACE birthday"}}]}, CRON_CALL)
    from hermes_muse.kernel.store import keys as k3_keys
    k3_rows = k3.store.query("annual_date", natural_key=k3_keys.annual_date_key("Synthetic surface birthday", 11, 12, "birthday"))
    k3_c = k3_rows[0] if k3_rows else None
    check("K3 surface muse_job submit creates an active untimed annual_date with normalized quote",
          k3_sub["ok"] and k3_sub["result"][0].get("state") == "disposed" and k3_c
          and k3_c["state"] == "active" and k3_c["deadline"] is None
          and k3_c["payload"]["label"] == "Synthetic surface birthday"
          and k3_c["payload"]["quote"] == "the SURFACE birthday"
          and k3_c["payload"]["signal_ref"] == k3_item["ref"],
          {"out": k3_sub, "payload": k3_c and k3_c["payload"]})
    k3_clock[0] = T0
    k3.tick()
    cid3 = k3_c["id"] if k3_c else ""
    k3_list = k3_call("muse_manage", "read", {"kind": "annual_date"})
    k3_query = k3_call("muse_manage", "read", {"kind": "annual_date", "query": "SYNTHETIC SURFACE"})
    k3_byid = k3_call("muse_manage", "read", {"kind": "annual_date", "id": cid3})
    k3_status = k3_call("muse_manage", "read", {"kind": "status"})
    k3_notice = next((n for n in k3.store.query("notice") if f"annual_date:{cid3}" in (n["payload"].get("evidence") or ())), None)
    check("K3 read(kind=annual_date) row label is label, query matches casefold, by-id returns payload, status counts active, tick notice topic",
          k3_list["ok"] and k3_list["result"]["total"] == 1
          and k3_list["result"]["items"][0]["title"] == "Synthetic surface birthday"
          and k3_list["result"]["items"][0]["id"] == cid3
          and k3_query["ok"] and k3_query["result"]["total"] == 1
          and k3_byid["ok"] and k3_byid["result"]["payload"]["month"] == 11
          and k3_byid["result"]["payload"]["day"] == 12
          and k3_byid["result"]["deadline"] is None
          and k3_status["ok"] and k3_status["result"]["open"]["annual_date"] == {"active": 1}
          and k3_notice is not None and k3_notice["payload"]["topic"] == "muse-dates",
          {"list": k3_list.get("result"), "status": k3_status.get("result", {}).get("open"),
           "notice": k3_notice and k3_notice["payload"]["topic"]})
    k3_clock[0] = T0 + 2 * 3600
    k3_host.add("chat", "user", "Our synthetic surface anniversary is 12-24.", k3_clock[0] - 1)
    k3.tick()
    k3_packet2 = json.loads(job_output(k3, "memory-upkeep"))
    k3_item2 = k3_packet2["items"][0]
    k3_sub2 = k3_call("muse_job", "submit", {"packet_id": k3_packet2["id"], "results": [
        {"ref": k3_item2["ref"], "disposition": "saved", "annual_date": {
            "label": "Synthetic surface anniversary", "month_day": "12-24", "kind": "anniversary"}}]}, CRON_CALL)
    k3_c2 = k3.store.query("annual_date", natural_key=k3_keys.annual_date_key("Synthetic surface anniversary", 12, 24, "anniversary"))[0]
    k3_page1 = k3_call("muse_manage", "read", {"kind": "annual_date", "limit": 1})
    k3_page2 = k3_call("muse_manage", "read", {"kind": "annual_date", "offset": 1, "limit": 1})
    check("K3 read(kind=annual_date) pages with next_offset across two rows",
          k3_sub2["ok"] and k3_page1["ok"] and k3_page2["ok"]
          and len(k3_page1["result"]["items"]) == 1 and k3_page1["result"]["next_offset"] == 1
          and len(k3_page2["result"]["items"]) == 1
          and {k3_page1["result"]["items"][0]["id"], k3_page2["result"]["items"][0]["id"]} == {cid3, k3_c2["id"]}
          and k3_page1["result"]["total"] == k3_page2["result"]["total"] == 2 and "next_offset" not in k3_page2["result"],
          {"p1": k3_page1.get("result"), "p2": k3_page2.get("result")})
    k3_fb = k3_call("muse_manage", "feedback", {"kind": "annual_date", "id": cid3, "value": "stop"})
    k3_removed = k3.store.get(cid3)
    k3_notice_after = k3.store.get(k3_notice["id"]) if k3_notice else None
    k3_status2 = k3_call("muse_manage", "read", {"kind": "status"})
    check("K3 surface feedback stop removes an annual date and withdraws its unsent notice; status counts active",
          k3_fb["ok"] and k3_fb["result"]["state"] == "removed" and k3_removed["state"] == "removed"
          and k3_removed["payload"]["feedback"]["value"] == "stop"
          and k3_notice_after is not None and k3_notice_after["state"] == "withdrawn"
          and "user_feedback" in [ev["reason"] for ev in k3.store.events(k3_notice_after["id"])]
          and k3_status2["ok"] and k3_status2["result"]["open"]["annual_date"] == {"active": 1},
          {"feedback": k3_fb, "notice": k3_notice_after and k3_notice_after["state"],
           "status": k3_status2.get("result", {}).get("open")})
    k3_fg = k3_call("muse_manage", "forget", {"kind": "annual_date", "id": k3_c2["id"]})
    k3_c2_after = k3.store.get(k3_c2["id"])
    k3_tomb = k3.store.query("tombstone", natural_key=k3_c2["natural_key"])
    check("K3 surface forget annual_date scrubs label/quote, writes tombstone and removes it",
          k3_fg["ok"] and k3_fg["result"]["result"] == "forgotten"
          and k3_c2_after["state"] == "removed" and k3_c2_after["payload"]["label"] == ""
          and k3_c2_after["payload"]["quote"] == "" and k3_c2_after["payload"]["forgotten"] is True
          and len(k3_tomb) == 1 and k3_tomb[0]["payload"]["kind"] == "annual_date",
          {"forget": k3_fg, "payload": k3_c2_after["payload"], "tombstone": len(k3_tomb)})


    # K6/T7: ratings through the surface (same-value no-op, changed value one meta entry), learned status and reset_learning
    k6_clock = [T0]
    k6_host = Host(lambda: k6_clock[0])
    k6_home = make_home(base / "k6-surface", {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None,
                                              "time_sensitive_per_day": None, "urgent_per_day": 50})
    k6 = Kernel(k6_home, adapter=k6_host, clock=lambda: k6_clock[0])
    k6_host.home = k6.home
    k6_ui = s.Surface(k6)

    def k6_call(tool, action, data, caller=MAIN_CALL):
        return k6_ui.handle(tool, {"action": action, "data": data}, caller)

    def k6_sent(key, **extra):
        e = notifier.draft(k6, text=f"Synthetic {key}", priority="ordinary", title=f"Synthetic {key}",
                           notice_key=f"src:{key}", now=k6_clock[0], **extra)
        claimed = notifier.claim(k6, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{key}", k6_clock[0])
        target = next(c for c in claimed if c["id"] == e["id"])
        notifier.apply(k6, target, {"status": "sent", "outcome": "delivered"}, k6_clock[0])
        return e

    p1 = k6_sent("k6-rate-1")
    p2 = k6_sent("k6-rate-2")
    p3 = k6_sent("k6-rate-3")
    k6_clock[0] = T0 + 10
    fb_first = k6_call("muse_manage", "feedback", {"kind": "notice", "id": p1["id"], "value": "not_useful", "note": "first"})
    meta_first = k6.store.meta("notice_feedback")
    version_first = k6.store.get(p1["id"])["version"]
    events_first = len(k6.store.events(p1["id"]))
    k6_clock[0] = T0 + 11
    fb_same = k6_call("muse_manage", "feedback", {"kind": "notice", "id": p1["id"], "value": "not_useful", "note": "ignored"})
    check("T7 surface notice feedback same value is a no-op: no patch, no event, no new meta entry, note unchanged",
          fb_first["ok"] and fb_first["result"] == {"result": "recorded", "id": p1["id"], "state": "sent"}
          and meta_first == {"patrol": [{"at": T0 + 10, "value": "not_useful"}]}
          and k6.store.get(p1["id"])["payload"]["feedback"] == {"value": "not_useful", "note": "first", "at": T0 + 10}
          and fb_same["ok"] and fb_same["result"] == {"result": "recorded", "id": p1["id"], "state": "sent"}
          and k6.store.get(p1["id"])["version"] == version_first and len(k6.store.events(p1["id"])) == events_first
          and k6.store.meta("notice_feedback") == meta_first
          and k6.store.get(p1["id"])["payload"]["feedback"]["note"] == "first",
          {"first": fb_first, "same": fb_same, "meta": k6.store.meta("notice_feedback")})
    k6_clock[0] = T0 + 12
    fb_changed = k6_call("muse_manage", "feedback", {"kind": "notice", "id": p1["id"], "value": "stop"})
    k6_clock[0] = T0 + 13
    fb_second_stop = k6_call("muse_manage", "feedback", {"kind": "notice", "id": p2["id"], "value": "stop"})
    meta_patrol = k6.store.meta("notice_feedback")
    check("T7 surface changed notice rating replaces payload.feedback and appends exactly one meta entry; stop>=2 quiets patrol",
          fb_changed["ok"] and fb_changed["result"]["state"] == "sent"
          and k6.store.get(p1["id"])["payload"]["feedback"] == {"value": "stop", "note": None, "at": T0 + 12}
          and fb_second_stop["ok"]
          and meta_patrol.get("patrol") == [{"at": T0 + 10, "value": "not_useful"}, {"at": T0 + 12, "value": "stop"},
                                            {"at": T0 + 13, "value": "stop"}]
          and notifier.learned(k6.store, k6_clock[0], "patrol") == "quiet"
          and k6.store.get(p3["id"])["state"] == "sent",
          {"meta": meta_patrol, "changed": fb_changed, "second": fb_second_stop})
    k6_clock[0] = T0 + 13
    g1 = k6_sent("k6-goal-1", goal_id="goal:surface-k6-goal")
    k6_clock[0] = T0 + 14
    fb_goal = k6_call("muse_manage", "feedback", {"kind": "notice", "id": g1["id"], "value": "stop"})
    status6 = k6_call("muse_manage", "read", {"kind": "status"})
    learned = status6["result"].get("learned", {}) if status6["ok"] else {}
    check("T7 read(kind=status) includes learned summary with 30-day counts, ceiling and quiet per category",
          fb_goal["ok"] and status6["ok"] and list(learned) == ["assignment", "goal", "feed", "lookback", "patrol"]
          and learned["patrol"] == {"useful": 0, "not_useful": 1, "stop": 2, "ceiling": "ordinary", "quiet": True,
                                    "offset": 0.1, "ignored": 0, "cooldown_until": None}
          and learned["goal"] == {"useful": 0, "not_useful": 0, "stop": 1, "ceiling": "ordinary", "quiet": False,
                                  "offset": 0.05, "ignored": 0, "cooldown_until": None}
          and learned["feed"] == {"useful": 0, "not_useful": 0, "stop": 0, "ceiling": None, "quiet": False,
                                  "offset": 0, "ignored": 0, "cooldown_until": None}
          and "health" not in learned and "open" in status6["result"] and "health" in status6["result"],
          {"learned": learned, "status_keys": sorted(status6.get("result", {}))})
    prefs_path6 = k6_home / "muse" / "PROACTIVE_PREFERENCES.md"
    raw_before_reset = prefs_path6.read_bytes()
    k6_clock[0] = T0 + 20
    reset1 = k6_call("muse_manage", "preferences", {"reset_learning": True})
    raw_after_reset = prefs_path6.read_bytes()
    meta_after_reset = k6.store.meta("notice_feedback", "missing")
    header_after_reset = json.loads(raw_before_reset.decode("utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    reset2 = k6_call("muse_manage", "preferences", {"reset_learning": True})
    status_after = k6_call("muse_manage", "read", {"kind": "status"})
    learned_after = status_after["result"]["learned"]
    check("T7 surface preferences reset_learning clears meta.notice_feedback without writing the preferences file; idempotent; learned summary resets",
          reset1["ok"] and reset1["result"] == {"result": "saved", "changed": [], "learning_reset": True}
          and raw_after_reset == raw_before_reset and "reset_learning" not in header_after_reset
          and meta_after_reset == {} and reset2["ok"] and reset2["result"] == reset1["result"]
          and prefs_path6.read_bytes() == raw_before_reset
          and all(learned_after[name] == {"useful": 0, "not_useful": 0, "stop": 0, "ceiling": None, "quiet": False,
                                          "offset": 0, "ignored": 0, "cooldown_until": None}
                  for name in ("assignment", "goal", "feed", "patrol"))
          and notifier.learned(k6.store, k6_clock[0], "patrol") is None,
          {"reset": reset1, "same_file": raw_after_reset == raw_before_reset, "meta": meta_after_reset,
           "learned": learned_after})
    combined = k6_call("muse_manage", "preferences", {"reset_learning": True, "start_hour": 7})
    header_combined = json.loads(prefs_path6.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    check("T7 surface preferences reset_learning with another field writes only that field, never reset_learning itself",
          combined["ok"] and combined["result"] == {"result": "saved", "changed": ["start_hour"], "learning_reset": True}
          and header_combined.get("start_hour") == 7 and "reset_learning" not in header_combined,
          {"combined": combined, "header": header_combined})

    # T8/K6: the /muse command rates a recent sent notice through the same kernel writer
    k6_clock[0] = T0 + 30
    p4 = k6_sent("k6-cmd-4")

    class CommandCtx:
        def __init__(self, picks):
            self.picks, self.asked = list(picks), []

        def ask_choice(self, question, choices):
            self.asked.append((question, choices))
            return self.picks.pop(0) if self.picks else None

    def run_command(picks):
        c = CommandCtx(picks)
        return command.make_handler(k6, c)("", platform="cli"), c

    out1, c1 = run_command([p4["id"], "useful"])
    meta1 = k6.store.meta("notice_feedback")
    payload1 = k6.store.get(p4["id"])["payload"]["feedback"]
    version1 = k6.store.get(p4["id"])["version"]
    events1 = len(k6.store.events(p4["id"]))
    k6_clock[0] = T0 + 31
    out2, c2 = run_command([p4["id"], "useful"])
    same_meta, same_version, same_events = k6.store.meta("notice_feedback"), k6.store.get(p4["id"])["version"], len(k6.store.events(p4["id"]))
    k6_clock[0] = T0 + 32
    out3, c3 = run_command([p4["id"], "not_useful"])
    meta3 = k6.store.meta("notice_feedback")
    check("T8 /muse command rates a recent sent notice through records.feedback: same value is a no-op, changed value appends one meta entry; 17 actions and 7 schema names unchanged",
          "Recorded useful" in out1 and "Synthetic k6-cmd-4" in out1
          and payload1 == {"value": "useful", "note": "", "at": T0 + 30}
          and meta1 == {"patrol": [{"at": T0 + 30, "value": "useful"}]}
          and len(c1.asked) == 2 and [o["value"] for o in c1.asked[1][1]] == ["useful", "not_useful", "stop"]
          and "Recorded useful" in out2 and (same_meta, same_version, same_events) == (meta1, version1, events1)
          and "Recorded not useful" in out3
          and k6.store.get(p4["id"])["payload"]["feedback"] == {"value": "not_useful", "note": "", "at": T0 + 32}
          and meta3 == {"patrol": [{"at": T0 + 30, "value": "useful"}, {"at": T0 + 32, "value": "not_useful"}]}
          and len(s.MAIN) == 20 and list(packets.SCHEMAS) == ["intake", "patrol", "goals", "review", "feed", "assignment", "opportunity", "research", "recheck", "maintenance", "edition", "checkin"],
          {"out": [out1, out2, out3], "meta": meta3, "asked": len(c1.asked)})

    k6_clock[0] = T0 + 33
    long_title = "token: abc12345 " + "x" * 80
    sec = notifier.draft(k6, text="Synthetic secret body", priority="ordinary", title=long_title,
                         notice_key="src:k6-cmd-secret", now=k6_clock[0])
    claimed_sec = notifier.claim(k6, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-k6-cmd-secret", k6_clock[0])
    notifier.apply(k6, next(c for c in claimed_sec if c["id"] == sec["id"]),
                   {"status": "sent", "outcome": "delivered"}, k6_clock[0])
    out4, c4 = run_command([sec["id"], "useful"])
    labels = {o["value"]: o["label"] for o in c4.asked[0][1]} if c4.asked else {}
    sec_label = labels.get(sec["id"], "")
    title_part = sec_label.rsplit(" (", 1)[0] if sec_label else ""
    check("T8 /muse command label: credential-like long title is redacted and clipped to 60 chars in offered choices",
          "Recorded useful" in out4 and "[REDACTED]" in sec_label and "abc12345" not in sec_label
          and len(title_part) <= 60 and sec_label.endswith("(patrol)"),
          {"label": sec_label, "title_len": len(title_part)})



    # K8: workflow opportunities through the surface (7th schema, read list/status, feedback, forget, weekly)
    from hermes_muse.kernel import opportunities as k8_opportunities
    from hermes_muse.kernel.store import keys as k8_keys
    k8_clock = [T0]
    k8_host = Host(lambda: k8_clock[0])
    k8_home = make_home(base / "k8-surface", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k8 = Kernel(k8_home, adapter=k8_host, clock=lambda: k8_clock[0])
    k8_host.home = k8.home
    k8_ui = s.Surface(k8)

    def k8_call(tool, action, data, caller=MAIN_CALL):
        return k8_ui.handle(tool, {"action": action, "data": data}, caller)

    schema8 = packets.SCHEMAS["opportunity"]
    check("K8 surface schema: opportunity is the 7th submit schema in nightly, enums/limits/required set, 17 actions, 3 job actions and no new cron key or job",
          list(packets.SCHEMAS) == ["intake", "patrol", "goals", "review", "feed", "assignment", "opportunity", "research", "recheck", "maintenance", "edition", "checkin"]
          and packets.TYPE_SCHEMAS["nightly"] == ("goals", "review", "opportunity", "maintenance")
          and list(install.JOBS) == ["memory-upkeep", "proactive-watch", "nightly-review", "feed-pulse",
                                     "weekly-governance-review", "deliver", "ponder-1", "ponder-2", "project-research", "deliver-recheck",
                                     "edition-editor", "daily-checkin"]
          and install.NO_AGENT == {"deliver"}
          and list(packets.JOBS) == ["intake", "patrol", "nightly", "feed", "ponder", "research", "recheck", "edition", "checkin"]
          and "opportunity" not in install.JOBS and "opportunity" not in packets.JOBS
          and schema8["required"] == ["candidate_ref", "decision"] and schema8["additionalProperties"] is False
          and schema8["properties"]["decision"]["enum"] == ["record", "dismiss"]
          and schema8["properties"]["area"]["enum"] == ["skill", "rule", "automation", "preference"]
          and schema8["properties"]["benefit"]["enum"] == ["low", "medium", "high"]
          and schema8["properties"]["effort"]["enum"] == ["low", "medium", "high"]
          and schema8["properties"]["title"]["maxLength"] == 200
          and schema8["properties"]["suggestion"]["maxLength"] == 1000
          and schema8["properties"]["reason"]["maxLength"] == 200
          and len(s.MAIN) == 20 and list(s.JOB_ACTIONS) == ["read", "observe", "submit"]
          and "opportunity" in s.ENTITY_KINDS and "opportunity" in s.FORGETTABLE
          and "opportunity" in s.MAIN["feedback"][2]["properties"]["kind"]["enum"],
          {"schemas": list(packets.SCHEMAS), "required": schema8["required"]})

    def k8_decide(subject, decision, **fields):
        ref = k8_keys.opportunity_key("finding", subject)
        item = {"kind": "opportunity", "ref": ref, "trigger": "finding", "subject": subject, "confidence": "high",
                "count": 4, "window_days": 30, "evidence": [f"finding:synthetic-{subject}"], "samples": ["Synthetic sample"]}
        out = k8_opportunities.decide(k8, item, {"candidate_ref": ref, "decision": decision, **fields},
                                      origin={"packet_id": "p-k8", "item_ref": "o1"}, now=k8_clock[0])
        return out["opportunity"]

    op1 = k8_decide("surface one", "record", title="Surface one", suggestion="Change the rule", area="rule", benefit="high", effort="low")
    k8_clock[0] += 1
    op2 = k8_decide("surface two", "record", title="Surface two", suggestion="Update the skill", area="skill", benefit="medium", effort="medium")
    k8_clock[0] += 1
    op3 = k8_decide("surface three", "dismiss", reason="Not worth it")
    k8_clock[0] += 1
    op4 = k8_decide("surface four", "record", title="Surface four", suggestion="Automate the step", area="automation", benefit="low", effort="high")

    k8_list = k8_call("muse_manage", "read", {"kind": "opportunity"})
    k8_page = k8_call("muse_manage", "read", {"kind": "opportunity", "limit": 2})
    k8_query = k8_call("muse_manage", "read", {"kind": "opportunity", "query": "SURFACE TWO"})
    k8_byid = k8_call("muse_manage", "read", {"kind": "opportunity", "id": op1})
    k8_status = k8_call("muse_manage", "read", {"kind": "status"})
    check("K8 read(kind=opportunity) lists all rows newest first with paging, casefold query over payload, by-id payload and status open count",
          k8_list["ok"] and k8_list["result"]["total"] == 4
          and [i["id"] for i in k8_list["result"]["items"]] == [op4, op3, op2, op1]
          and k8_list["result"]["items"][0]["title"] == "Surface four"
          and k8_page["ok"] and [i["id"] for i in k8_page["result"]["items"]] == [op4, op3]
          and k8_page["result"]["next_offset"] == 2 and k8_page["result"]["total"] == 4
          and k8_query["ok"] and k8_query["result"]["total"] == 1 and k8_query["result"]["items"][0]["id"] == op2
          and k8_byid["ok"] and k8_byid["result"]["payload"]["title"] == "Surface one"
          and k8_byid["result"]["payload"]["area"] == "rule" and "events" in k8_byid["result"]
          and k8_status["ok"] and k8_status["result"]["open"]["opportunity"] == {"open": 3},
          {"list": [i["id"] for i in k8_list.get("result", {}).get("items", [])], "page": k8_page.get("result"),
           "status": k8_status.get("result", {}).get("open", {}).get("opportunity")})

    fb_use = k8_call("muse_manage", "feedback", {"kind": "opportunity", "id": op1, "value": "useful",
                                                 "note": "Synthetic surface note"})
    fb_not = k8_call("muse_manage", "feedback", {"kind": "opportunity", "id": op2, "value": "not_useful"})
    fb_stop = k8_call("muse_manage", "feedback", {"kind": "opportunity", "id": op4, "value": "stop"})
    fb_cron = k8_call("muse_manage", "feedback", {"kind": "opportunity", "id": op3, "value": "useful"}, CRON_CALL)
    fb_non_owner = [k8_call("muse_manage", "feedback", {"kind": "opportunity", "id": op3, "value": "useful"}, caller)
                    for caller in ({"kind": "automation", "session_id": "auto"}, {"kind": "child", "session_id": "child"},
                                   {"kind": "group", "session_id": "group"}, {"kind": "other", "session_id": "other"})]
    fb_ans = k8_call("muse_manage", "feedback", {"kind": "opportunity", "id": op3, "value": "answered", "note": "x"})
    fb_choice = k8_call("muse_manage", "feedback", {"kind": "opportunity", "id": op3, "value": "useful", "choice": "x"})
    s1, s2, s4 = (k8.store.get(x) for x in (op1, op2, op4))
    check("K8 feedback useful accepts and not_useful/stop dismiss an opportunity; cron/automation/child/group/other denied; answered/choice refused",
          fb_use["ok"] and fb_use["result"]["state"] == "accepted"
          and fb_not["ok"] and fb_not["result"]["state"] == "dismissed"
          and fb_stop["ok"] and fb_stop["result"]["state"] == "dismissed"
          and s1["state"] == "accepted" and s1["payload"]["feedback"]["value"] == "useful"
          and s1["payload"]["feedback"]["note"] == "Synthetic surface note"
          and s2["state"] == "dismissed" and s2["payload"]["feedback"]["value"] == "not_useful"
          and s4["state"] == "dismissed" and s4["payload"]["feedback"]["value"] == "stop"
          and not fb_cron["ok"] and fb_cron["code"] == "permission_denied"
          and all(not r["ok"] and r["code"] == "permission_denied" for r in fb_non_owner)
          and not fb_ans["ok"] and fb_ans["code"] == "invalid_argument"
          and not fb_choice["ok"] and fb_choice["code"] == "invalid_argument"
          and k8.store.get(op3)["state"] == "dismissed",
          {"use": fb_use, "not": fb_not, "stop": fb_stop, "cron": fb_cron, "non_owner": fb_non_owner,
           "ans": fb_ans, "choice": fb_choice})

    fg_non_owner = [k8_call("muse_manage", "forget", {"kind": "opportunity", "id": op2}, caller)
                    for caller in ({"kind": "automation", "session_id": "auto"}, {"kind": "child", "session_id": "child"},
                                   {"kind": "group", "session_id": "group"}, {"kind": "other", "session_id": "other"})]
    fg_cron = k8_call("muse_manage", "forget", {"kind": "opportunity", "id": op2}, CRON_CALL)
    op2_after = k8.store.get(op2)
    check("K8 forget non-owner denied: cron/automation/child/group/other cannot forget an opportunity; row, payload and tombstones unchanged",
          not fg_cron["ok"] and fg_cron["code"] == "permission_denied"
          and all(not r["ok"] and r["code"] == "permission_denied" for r in fg_non_owner)
          and op2_after["state"] == s2["state"] and op2_after["version"] == s2["version"]
          and op2_after["payload"]["title"] == "Surface two"
          and not k8.store.query("tombstone", natural_key=k8_keys.opportunity_key("finding", "surface two")),
          {"cron": fg_cron, "non_owner": fg_non_owner})
    k8_fg = k8_call("muse_manage", "forget", {"kind": "opportunity", "id": op1})
    fg_row = k8.store.get(op1)
    k8_tomb = k8.store.query("tombstone", natural_key=k8_keys.opportunity_key("finding", "surface one"))
    k8_fg3 = k8_call("muse_manage", "forget", {"kind": "opportunity", "id": op3})
    fg3_row = k8.store.get(op3)
    k8_tomb3 = k8.store.query("tombstone", natural_key=k8_keys.opportunity_key("finding", "surface three"))
    check("K8 forget accepted and dismissed opportunities scrubs title/suggestion/reason/evidence, keeps terminal state, writes one tombstone and nothing else",
          k8_fg["ok"] and k8_fg["result"]["result"] == "forgotten"
          and fg_row["state"] == "accepted" and fg_row["payload"]["title"] == ""
          and fg_row["payload"]["suggestion"] == "" and fg_row["payload"]["reason"] == ""
          and fg_row["payload"]["evidence"] == [] and fg_row["payload"]["feedback"] is None
          and fg_row["payload"]["forgotten"] is True
          and "Synthetic surface note" not in json.dumps(fg_row["payload"])
          and len(k8_tomb) == 1 and k8_tomb[0]["payload"]["kind"] == "opportunity"
          and k8_fg3["ok"] and k8_fg3["result"]["result"] == "forgotten"
          and fg3_row["state"] == "dismissed" and fg3_row["payload"]["title"] == ""
          and fg3_row["payload"]["suggestion"] == "" and fg3_row["payload"]["reason"] == ""
          and fg3_row["payload"]["evidence"] == [] and fg3_row["payload"]["forgotten"] is True
          and len(k8_tomb3) == 1 and k8_tomb3[0]["payload"]["kind"] == "opportunity"
          and not k8.store.query("notice"),
          {"forget": k8_fg, "payload": fg_row["payload"], "tombstones": len(k8_tomb),
           "forget_dismissed": k8_fg3, "payload_dismissed": fg3_row["payload"], "tombstones3": len(k8_tomb3)})

    op5 = k8_decide("surface five", "record", title="Surface five", suggestion="Update preferences", area="preference", benefit="high", effort="low")
    extra = []
    for i in range(6):
        k8_clock[0] += 1
        extra.append(k8_decide(f"weekly subject {i}", "record", title=f"Weekly title {i}", suggestion="Update a preference",
                               area="preference", benefit="high", effort="medium"))
    weekly8 = entry.weekly(k8, k8_clock[0])
    opps8 = weekly8["opportunities"]
    check("K8 weekly returns up to 5 newest open opportunities with id/title/area/benefit/effort/confidence/evidence_count",
          isinstance(opps8, list) and len(opps8) == 5
          and [o["id"] for o in opps8] == [extra[-1], extra[-2], extra[-3], extra[-4], extra[-5]]
          and opps8[0] == {"id": extra[-1], "title": "Weekly title 5", "area": "preference", "benefit": "high",
                           "effort": "medium", "confidence": "high", "evidence_count": 1}
          and "health" in weekly8 and "last_7_days" in weekly8 and "assignments" in weekly8
          and op5 not in [o["id"] for o in opps8],
          {"opps": opps8})
    # K9/T29: soft-commitment and project suggestions through the surface
    from hermes_muse.kernel import suggestions as k9_suggestions
    from hermes_muse.kernel.store import keys as k9_keys
    k9_project_schema = packets.SCHEMAS["intake"]["properties"]["project"]
    check("K9 surface static: suggestion in ENTITY_KINDS/FORGETTABLE/feedback/read/forget; project schema exact; 17 actions, 3 job actions, 7 schemas",
          "suggestion" in s.ENTITY_KINDS and "suggestion" in s.FORGETTABLE
          and "suggestion" in s.MAIN["feedback"][2]["properties"]["kind"]["enum"]
          and "suggestion" in s.MAIN["read"][2]["properties"]["kind"]["enum"]
          and "suggestion" in s.MAIN["forget"][2]["properties"]["kind"]["enum"]
          and len(s.MAIN) == 20 and list(s.JOB_ACTIONS) == ["read", "observe", "submit"]
          and list(packets.SCHEMAS) == ["intake", "patrol", "goals", "review", "feed", "assignment", "opportunity", "research", "recheck", "maintenance", "edition", "checkin"]
          and set(k9_project_schema["properties"]) == {"name", "summary", "questions", "weekday", "hour"}
          and k9_project_schema["required"] == ["name", "summary"]
          and k9_project_schema["additionalProperties"] is False
          and k9_project_schema["properties"]["name"]["maxLength"] == 120
          and k9_project_schema["properties"]["summary"]["maxLength"] == 1000
          and k9_project_schema["properties"]["questions"]["maxItems"] == 5
          and k9_project_schema["properties"]["questions"]["items"]["maxLength"] == 200
          and k9_project_schema["properties"]["weekday"]["minimum"] == 0
          and k9_project_schema["properties"]["weekday"]["maximum"] == 6
          and k9_project_schema["properties"]["hour"]["minimum"] == 0
          and k9_project_schema["properties"]["hour"]["maximum"] == 23,
          {"suggestion_kinds": "suggestion" in s.ENTITY_KINDS and "suggestion" in s.FORGETTABLE})
    k9_clock = [T0]
    k9_host = Host(lambda: k9_clock[0])
    k9_home = make_home(base / "k9-surface", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k9 = Kernel(k9_home, adapter=k9_host, clock=lambda: k9_clock[0])
    k9_host.home = k9.home
    k9_ui = s.Surface(k9)

    def k9_call(tool, action, data, caller=MAIN_CALL):
        return k9_ui.handle(tool, {"action": action, "data": data}, caller)

    m1 = k9_host.add("chat", "user", "Maybe I should start the synthetic newsletter. start the synthetic newsletter", T0 - 50)
    m2 = k9_host.add("chat", "user", "I run the synthetic bakery for local offices. Our password: hunter2xyz funds it.", T0 - 40)
    m3 = k9_host.add("chat", "user", "Maybe I should archive the synthetic files.", T0 - 30)
    m4 = k9_host.add("chat", "user", "Maybe I should call the synthetic plumber.", T0 - 20)
    m5 = k9_host.add("chat", "user", "I run the synthetic pottery studio for the town.", T0 - 10)
    k9_packet = json.loads(job_output(k9, "memory-upkeep"))
    k9_bad_schema = k9_call("muse_job", "submit", {"packet_id": k9_packet["id"], "results": [
        {"ref": m5, "disposition": "saved", "project": {"name": "X", "summary": "Y", "colour": "red"}}]}, CRON_CALL)
    check("K9 surface schema rejects an unknown project field before the handler and leaves the signal new",
          not k9_bad_schema["ok"] and k9_bad_schema["code"] == "invalid_argument"
          and "colour" in (k9_bad_schema.get("field", "") + k9_bad_schema.get("error", ""))
          and k9.store.query("signal", natural_key=m5)[0]["state"] == "new"
          and not k9.store.query("suggestion"),
          {"error": k9_bad_schema.get("error"), "field": k9_bad_schema.get("field")})
    k9_sub = k9_call("muse_job", "submit", {"packet_id": k9_packet["id"], "results": [
        {"ref": m1, "disposition": "saved", "commitment": {"action": "suggest", "what": "Start the synthetic newsletter",
                                                           "quote": "start the synthetic newsletter", "due": "2026-11-05"}},
        {"ref": m2, "disposition": "saved", "project": {"name": "Synthetic Bakery",
                                                        "summary": "Bakery boxes password: hunter2xyz for local offices",
                                                        "questions": ["Which flour?"], "weekday": 1, "hour": 8}},
        {"ref": m3, "disposition": "saved", "commitment": {"action": "suggest", "what": "Archive the synthetic files"}}]}, CRON_CALL)
    s1 = k9.store.query("suggestion", natural_key=k9_keys.suggestion_key("commitment", m1))
    s2 = k9.store.query("suggestion", natural_key=k9_keys.suggestion_key("project", "Synthetic Bakery"))
    s3 = k9.store.query("suggestion", natural_key=k9_keys.suggestion_key("commitment", m3))
    s1, s2, s3 = (x[0] if x else None for x in (s1, s2, s3))
    check("K9 surface muse_job submit saved suggest/project creates pending suggestions and neither commitments nor goals before confirmation",
          k9_sub["ok"] and all(r.get("state") == "disposed" for r in k9_sub["result"])
          and s1 and s2 and s3 and all(r["state"] == "pending" for r in (s1, s2, s3))
          and s1["payload"]["what"] == "Start the synthetic newsletter" and s2["payload"]["name"] == "Synthetic Bakery"
          and s2["payload"]["summary"] == "Bakery boxes password: [REDACTED] for local offices"
          and s3["payload"]["what"] == "Archive the synthetic files"
          and not k9.store.query("commitment") and not k9.store.query("goal"),
          {"states": [r.get("state") for r in k9_sub.get("result", [])], "s1": s1 and s1["id"]})
    k9.tick()
    k9_status = k9_call("muse_manage", "read", {"kind": "status"})
    check("K9 read(kind=status) counts pending suggestions",
          k9_status["ok"] and k9_status["result"]["open"]["suggestion"] == {"pending": 3},
          k9_status.get("result", {}).get("open", {}).get("suggestion"))
    k9_list = k9_call("muse_manage", "read", {"kind": "suggestion"})
    k9_page1 = k9_call("muse_manage", "read", {"kind": "suggestion", "limit": 1})
    k9_page2 = k9_call("muse_manage", "read", {"kind": "suggestion", "offset": 1, "limit": 2})
    k9_q_news = k9_call("muse_manage", "read", {"kind": "suggestion", "query": "SYNTHETIC NEWSLETTER"})
    k9_q_bakery = k9_call("muse_manage", "read", {"kind": "suggestion", "query": "synthetic bakery"})
    k9_byid = k9_call("muse_manage", "read", {"kind": "suggestion", "id": s2["id"]})
    k9_byid_json = json.dumps(k9_byid, ensure_ascii=False)
    check("K9 read(kind=suggestion) lists rows with title/what/name, casefold query, paging, by-id payload and redacted text",
          k9_list["ok"] and k9_list["result"]["total"] == 3
          and {i["id"] for i in k9_list["result"]["items"]} == {s1["id"], s2["id"], s3["id"]}
          and {i["id"]: i["title"] for i in k9_list["result"]["items"]} == {s1["id"]: "Start the synthetic newsletter",
                                                                            s2["id"]: "Synthetic Bakery",
                                                                            s3["id"]: "Archive the synthetic files"}
          and k9_page1["ok"] and len(k9_page1["result"]["items"]) == 1 and k9_page1["result"]["next_offset"] == 1
          and k9_page2["ok"] and len(k9_page2["result"]["items"]) == 2 and "next_offset" not in k9_page2["result"]
          and k9_page1["result"]["total"] == k9_page2["result"]["total"] == 3
          and {k9_page1["result"]["items"][0]["id"], *(i["id"] for i in k9_page2["result"]["items"])} == {s1["id"], s2["id"], s3["id"]}
          and k9_q_news["ok"] and [i["id"] for i in k9_q_news["result"]["items"]] == [s1["id"]]
          and k9_q_bakery["ok"] and [i["id"] for i in k9_q_bakery["result"]["items"]] == [s2["id"]]
          and k9_byid["ok"] and k9_byid["result"]["payload"]["kind"] == "project"
          and k9_byid["result"]["payload"]["name"] == "Synthetic Bakery"
          and k9_byid["result"]["payload"]["questions"] == ["Which flour?"]
          and "hunter2xyz" not in k9_byid_json and "[REDACTED]" in k9_byid["result"]["payload"]["summary"]
          and "events" in k9_byid["result"],
          {"list": [i["id"] for i in k9_list.get("result", {}).get("items", [])],
           "titles": [i.get("title") for i in k9_list.get("result", {}).get("items", [])]})
    k9_trace = k9_call("muse_manage", "read", {"kind": "trace", "id": s1["id"]})
    check("K9 read(kind=trace, id=suggestion_id) resolves the suggestion shell and events",
          k9_trace["ok"] and k9_trace["result"]["shell"]["kind"] == "suggestion"
          and k9_trace["result"]["shell"]["id"] == s1["id"]
          and len(k9_trace["result"]["events"]) >= 1, {"shell": k9_trace.get("result", {}).get("shell")})
    k9_fb = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s1["id"], "value": "useful"})
    s1_after = k9.store.get(s1["id"])
    k9_commits = [c for c in k9.store.query("commitment") if c["payload"].get("signal_ref") == m1]
    k9_v1, k9_e1 = s1_after["version"], len(k9.store.events(s1["id"]))
    k9_fb_again = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s1["id"], "value": "useful"})
    check("K9 surface feedback useful accepts a commitment suggestion, creates one commitment, and replay is a no-op",
          k9_fb["ok"] and k9_fb["result"] == {"result": "recorded", "id": s1["id"], "state": "accepted"}
          and s1_after["state"] == "accepted" and s1_after["payload"]["outcome"] == "accepted"
          and k9_commits and s1_after["payload"]["commitment_id"] == k9_commits[0]["id"] and len(k9_commits) == 1
          and k9_commits[0]["payload"]["what"] == "Start the synthetic newsletter"
          and k9_fb_again["ok"] and k9_fb_again["result"] == {"result": "recorded", "id": s1["id"], "state": "accepted"}
          and k9.store.get(s1["id"])["version"] == k9_v1 and len(k9.store.events(s1["id"])) == k9_e1,
          {"fb": k9_fb, "commitment": k9_commits[0]["payload"] if k9_commits else None})
    k9_conflict = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s1["id"], "value": "not_useful"})
    k9_answered = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s2["id"], "value": "answered", "note": "x"})
    k9_choice = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s2["id"], "value": "useful", "choice": "x"})
    k9_invalid = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s2["id"], "value": "other"})
    k9_unknown = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": "suggestion:missing", "value": "useful"})
    k9_forget_unknown = k9_call("muse_manage", "forget", {"kind": "suggestion", "id": "suggestion:missing"})
    check("K9 surface feedback on suggestions refuses conflicting accepted value, answered, choice with useful and unknown value as invalid_argument; unknown id is not_found",
          all(not r["ok"] and r["code"] == "invalid_argument" for r in (k9_conflict, k9_answered, k9_choice, k9_invalid))
          and k9_unknown["code"] == "not_found" and k9_forget_unknown["code"] == "not_found"
          and k9.store.get(s1["id"])["state"] == "accepted" and k9.store.get(s2["id"])["state"] == "pending",
          {"codes": [r.get("code") for r in (k9_conflict, k9_answered, k9_choice, k9_invalid, k9_unknown, k9_forget_unknown)]})
    k9_fb_not = k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s3["id"], "value": "not_useful"})
    check("K9 surface feedback not_useful dismisses another suggestion",
          k9_fb_not["ok"] and k9_fb_not["result"]["state"] == "dismissed"
          and k9.store.get(s3["id"])["payload"]["reason"] == "not_useful",
          {"fb": k9_fb_not, "payload": k9.store.get(s3["id"])["payload"]})
    k9_callers = (CRON_CALL, {"kind": "child", "session_id": "child"}, {"kind": "automation", "session_id": "auto"},
                  {"kind": "group", "session_id": "group"}, {"kind": "other", "session_id": "other"})
    k9_auth = [k9_call("muse_manage", "feedback", {"kind": "suggestion", "id": s2["id"], "value": "not_useful"}, c) for c in k9_callers]
    k9_auth += [k9_call("muse_manage", "forget", {"kind": "suggestion", "id": s2["id"]}, c) for c in k9_callers]
    check("K9 surface feedback and forget on suggestions are refused for cron/child/automation/group/other callers",
          all(not r["ok"] and r["code"] == "permission_denied" for r in k9_auth)
          and k9.store.get(s2["id"])["state"] == "pending",
          {"codes": [r.get("code") for r in k9_auth]})
    k9_sub4 = k9_call("muse_job", "submit", {"packet_id": k9_packet["id"], "results": [
        {"ref": m4, "disposition": "saved", "commitment": {"action": "suggest", "what": "Call the synthetic plumber"}}]}, CRON_CALL)
    s4_rows = k9.store.query("suggestion", natural_key=k9_keys.suggestion_key("commitment", m4))
    s4 = s4_rows[0] if s4_rows else None
    sig4 = k9.store.query("signal", natural_key=m4)[0]
    k9_fg_sig = k9_call("muse_manage", "forget", {"kind": "signal", "id": sig4["id"]})
    s4_after = k9.store.get(s4["id"]) if s4 else None
    check("K9 surface forget(kind=signal) scrubs and tombstones the derived suggestion",
          k9_sub4["ok"] and s4 is not None and k9_fg_sig["ok"] and k9_fg_sig["result"]["result"] == "forgotten"
          and s4_after["state"] == "dismissed" and s4_after["payload"]["forgotten"] is True
          and s4_after["payload"]["title"] == "" and s4_after["payload"]["what"] == ""
          and len(k9.store.query("tombstone", natural_key=s4["natural_key"])) == 1
          and k9.store.get(sig4["id"])["payload"]["forgotten"] is True,
          {"forget": k9_fg_sig, "payload": s4_after and s4_after["payload"]})
    k9_fg = k9_call("muse_manage", "forget", {"kind": "suggestion", "id": s2["id"]})
    s2_after = k9.store.get(s2["id"])
    check("K9 surface forget(kind=suggestion) scrubs text, dismisses and writes one tombstone",
          k9_fg["ok"] and k9_fg["result"]["result"] == "forgotten"
          and s2_after["state"] == "dismissed" and s2_after["payload"]["forgotten"] is True
          and s2_after["payload"]["title"] == "" and s2_after["payload"]["name"] == ""
          and s2_after["payload"]["summary"] == "" and s2_after["payload"]["questions"] == []
          and len(k9.store.query("tombstone", natural_key=s2["natural_key"])) == 1
          and k9.store.query("tombstone", natural_key=s2["natural_key"])[0]["payload"]["kind"] == "suggestion",
          {"forget": k9_fg, "payload": s2_after["payload"]})


    # T15: commitment_update changes an open commitment (done/dropped/due_at/what) and is user-only.
    from hermes_muse.kernel import commitments as k10_commitments
    from hermes_muse.kernel.store import keys as k10_keys
    schema10 = s.MAIN["commitment_update"][2]
    check("T15 static: commitment_update schema exact (write, required id; id/state/due_at/what; state enum done/dropped; what maxLength 300; additionalProperties false)",
          s.MAIN["commitment_update"][0] == "write"
          and schema10["required"] == ["id"]
          and set(schema10["properties"]) == {"id", "state", "due_at", "what", "prepare", "repeat", "every_days", "output", "quote"}
          and schema10["properties"]["id"] == s.ID
          and schema10["properties"]["state"] == {"type": "string", "enum": ["done", "dropped"]}
          and schema10["properties"]["due_at"] == s.TIME
          and schema10["properties"]["what"] == {"type": "string", "maxLength": 300}
          and schema10["additionalProperties"] is False,
          schema10)
    k10_clock = [T0]
    k10_host = Host(lambda: k10_clock[0])
    k10_home = make_home(base / "k10-surface", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k10 = Kernel(k10_home, adapter=k10_host, clock=lambda: k10_clock[0])
    k10_host.home = k10.home
    k10_ui = s.Surface(k10)

    def k10_call(tool, action, data, caller=MAIN_CALL):
        return k10_ui.handle(tool, {"action": action, "data": data}, caller)

    k10_due = T0 + 3600
    k10_c1 = k10_commitments.add(k10, "chat:k10-1", kind="reminder", what="Send the synthetic report", due_at=k10_due, now=T0)
    k10_c2 = k10_commitments.add(k10, "chat:k10-2", kind="commitment", what="Plan synthetic trip",
                                 due_at=T0 + 3 * D, now=T0)
    k10_c3 = k10_commitments.add(k10, "chat:k10-3", kind="reminder", what="Call synthetic plumber", due_at=k10_due, now=T0)
    k10_c1_id, k10_c2_id, k10_c3_id = k10_c1["id"], k10_c2["id"], k10_c3["id"]
    k10_clock[0] = k10_due
    k10.tick()
    n1 = k10.store.query("notice", natural_key=k10_keys.commitment_notice_key(k10_c1_id, k10_due))
    n3 = k10.store.query("notice", natural_key=k10_keys.commitment_notice_key(k10_c3_id, k10_due))
    n1, n3 = (r[0] if r else None for r in (n1, n3))
    k10_what = k10_call("muse_manage", "commitment_update", {"id": k10_c2_id, "what": "Plan the synthetic trip"})
    k10_c2_after = k10.store.get(k10_c2_id)
    from datetime import datetime, timedelta, timezone
    k10_due_iso = datetime.fromtimestamp(k10_due, k10.tz()).isoformat()
    k10_due_iso2 = datetime.fromtimestamp(T0 + 3 * D, k10.tz()).isoformat()
    k10_due_iso5 = datetime.fromtimestamp(datetime.fromisoformat("2026-11-05T09:00:00+00:00").timestamp(), k10.tz()).isoformat()
    check("T15 update what returns local ISO due_at with offset and keeps the due time",
          k10_what["ok"] and plain(k10_what["result"]) == {"result": "updated", "id": k10_c2_id, "state": "open",
                                                    "due_at": k10_due_iso2, "what": "Plan the synthetic trip"}
          and k10_due_iso2.endswith("+00:00") and k10_c2_after["payload"]["what"] == "Plan the synthetic trip"
          and k10_c2_after["payload"]["due_at"] == T0 + 3 * D,
          {"out": k10_what, "due": k10_due_iso2})
    k10_reminded_before = k10.store.get(k10_c1_id)["payload"]["reminded_at"]
    k10_move = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "due_at": "2026-11-05T09:00:00+00:00"})
    k10_c1_after = k10.store.get(k10_c1_id)
    k10_n1_after = k10.store.get(n1["id"]) if n1 else None
    check("T15 update due_at moves the time, clears reminded_at, withdraws the unsent reminder and returns local ISO with offset",
          n1 is not None and n1["state"] == "scheduled" and k10_reminded_before == k10_due
          and k10_move["ok"] and plain(k10_move["result"]) == {"result": "updated", "id": k10_c1_id, "state": "open",
                                                       "due_at": k10_due_iso5, "what": "Send the synthetic report"}
          and k10_move["result"]["due_at"].endswith("+00:00")
          and k10_c1_after["payload"]["due_at"] == datetime.fromisoformat("2026-11-05T09:00:00+00:00").timestamp()
          and k10_c1_after["payload"]["reminded_at"] is None and k10_n1_after and k10_n1_after["state"] == "withdrawn",
          {"move": k10_move, "notice": k10_n1_after and k10_n1_after["state"],
           "reminded_before": k10_reminded_before, "reminded_at": k10_c1_after["payload"]["reminded_at"]})
    k10_bad_due = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "due_at": "not-a-date"})
    k10_empty_what = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "what": ""})
    k10_blank_what = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "what": "   "})
    k10_bad_state = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "state": "open"})
    k10_c1_after_bad = k10.store.get(k10_c1_id)
    check("T15 validation: malformed due_at, empty/blank what and an unknown state are refused with invalid_argument and leave state, due_at and what unchanged",
          all(not r["ok"] and r["code"] == "invalid_argument"
              for r in (k10_bad_due, k10_empty_what, k10_blank_what, k10_bad_state))
          and "ISO 8601" in k10_bad_due["error"]
          and "not be empty" in k10_empty_what["error"] and "not be empty" in k10_blank_what["error"]
          and k10_bad_state.get("field") == "data.state"
          and k10_c1_after_bad["state"] == "open"
          and k10_c1_after_bad["payload"]["due_at"] == datetime.fromisoformat("2026-11-05T09:00:00+00:00").timestamp()
          and k10_c1_after_bad["payload"]["what"] == "Send the synthetic report",
          {"due": k10_bad_due, "what": k10_empty_what, "blank": k10_blank_what, "state": k10_bad_state})
    k10_edit = k10_call("muse_manage", "commitment_update", {"id": k10_c3_id, "what": "Call the synthetic plumber now"})
    k10_c3_after = k10.store.get(k10_c3_id)
    k10_n3_after = k10.store.get(n3["id"]) if n3 else None
    check("T15 update what alone withdraws the unsent reminder and clears reminded_at",
          n3 is not None and n3["state"] == "scheduled" and k10_edit["ok"]
          and plain(k10_edit["result"]) == {"result": "updated", "id": k10_c3_id, "state": "open",
                                     "due_at": k10_due_iso, "what": "Call the synthetic plumber now"}
          and k10_c3_after["payload"]["what"] == "Call the synthetic plumber now"
          and k10_c3_after["payload"]["reminded_at"] is None
          and k10_n3_after and k10_n3_after["state"] == "withdrawn",
          {"edit": k10_edit, "notice": k10_n3_after and k10_n3_after["state"],
           "reminded_at": k10_c3_after["payload"]["reminded_at"]})
    k10_done = k10_call("muse_manage", "commitment_update", {"id": k10_c2_id, "state": "done"})
    k10_done_row = k10.store.get(k10_c2_id)
    k10_replay_notice = notifier.draft(k10, text="Synthetic stale reminder", priority="ordinary", title="Reminder",
                                       notice_key="commitment:test:k10-replay", topic=notifier.COMMITMENT_TOPIC,
                                       kind="tell", evidence=[f"commitment:{k10_c2_id}"], now=k10_due)
    k10_done_versions = (k10_done_row["version"], len(k10.store.events(k10_c2_id)))
    k10_replay = k10_call("muse_manage", "commitment_update", {"id": k10_c2_id, "state": "done"})
    k10_replay_row = k10.store.get(k10_c2_id)
    k10_replay_notice_after = k10.store.get(k10_replay_notice["id"])
    check("T15 state done closes the commitment; same-state replay returns unchanged without a write, event or version bump and withdraws no unsent notice",
          k10_done["ok"] and plain(k10_done["result"]) == {"result": "done", "id": k10_c2_id, "state": "done",
                                                    "due_at": k10_due_iso2, "what": "Plan the synthetic trip"}
          and k10_done_row["state"] == "done"
          and k10_replay_notice["state"] == "scheduled"
          and k10_replay["ok"] and k10_replay["result"] == {**k10_done["result"], "result": "unchanged"}
          and (k10_replay_row["version"], len(k10.store.events(k10_c2_id))) == k10_done_versions
          and k10_replay_notice_after["state"] == "scheduled"
          and k10_replay_notice_after["version"] == k10_replay_notice["version"],
          {"done": k10_done, "replay": k10_replay, "versions": k10_done_versions,
           "notice": k10_replay_notice_after["state"]})
    k10_dropped = k10_call("muse_manage", "commitment_update", {"id": k10_c3_id, "state": "dropped"})
    k10_c3_closed = k10.store.get(k10_c3_id)
    check("T15 state dropped closes an open commitment",
          k10_dropped["ok"] and k10_dropped["result"]["result"] == "dropped"
          and k10_dropped["result"]["state"] == "dropped" and k10_c3_closed["state"] == "dropped",
          {"dropped": k10_dropped, "state": k10_c3_closed["state"]})
    k10_c4 = k10_commitments.add(k10, "chat:k10-4", kind="reminder", what="Water the synthetic plants",
                                 due_at=k10_due, now=k10_due)
    k10.tick()
    k10_n4 = next((n for n in k10.store.query("notice", natural_key=k10_keys.commitment_notice_key(k10_c4["id"], k10_due))), None)
    k10_c4_reminded = k10.store.get(k10_c4["id"])["payload"]["reminded_at"]
    k10_withdrawn = notifier.withdraw(k10, k10_n4["id"], reason="test:withdrawn", now=k10_due) if k10_n4 else None
    k10_keep_edit = k10_call("muse_manage", "commitment_update", {"id": k10_c4["id"], "what": "Water all the synthetic plants"})
    k10_c4_after = k10.store.get(k10_c4["id"])
    check("T15 update what with no unsent reminder keeps reminded_at and withdraws nothing",
          k10_n4 is not None and k10_n4["state"] == "scheduled" and k10_c4_reminded == k10_due
          and k10_withdrawn is not None and k10_withdrawn["state"] == "withdrawn"
          and k10_keep_edit["ok"] and k10_keep_edit["result"]["result"] == "updated"
          and k10_keep_edit["result"]["what"] == "Water all the synthetic plants"
          and k10_c4_after["payload"]["reminded_at"] == k10_due
          and k10.store.get(k10_n4["id"])["state"] == "withdrawn",
          {"edit": k10_keep_edit, "reminded": k10_c4_after["payload"]["reminded_at"],
           "notice": k10_n4["state"] if k10_n4 else None})
    k10_conflict = k10_call("muse_manage", "commitment_update", {"id": k10_c2_id, "state": "dropped"})
    k10_terminal_edit = k10_call("muse_manage", "commitment_update", {"id": k10_c2_id, "what": "x"})
    k10_no_field = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id})
    k10_mix_due = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "state": "done", "due_at": "2026-11-06T09:00:00+00:00"})
    k10_mix_what = k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "state": "done", "what": "x"})
    k10_unknown = k10_call("muse_manage", "commitment_update", {"id": "commitment:missing", "state": "done"})
    check("T15 validation: terminal mismatch/edits and unknown id are refused; no field or state combined with due_at/what names data.state; state untouched",
          all(not r["ok"] and r["code"] == "invalid_argument"
              for r in (k10_conflict, k10_terminal_edit, k10_no_field, k10_mix_due, k10_mix_what))
          and [r.get("field") for r in (k10_no_field, k10_mix_due, k10_mix_what)] == ["data.state"] * 3
          and "give at least one" in k10_no_field["error"] and "cannot be combined" in k10_mix_due["error"]
          and "not open" in k10_conflict["error"]
          and k10_unknown["code"] == "not_found"
          and k10.store.get(k10_c1_id)["state"] == "open" and k10.store.get(k10_c2_id)["state"] == "done",
          {"codes": [r.get("code") for r in (k10_conflict, k10_terminal_edit, k10_no_field, k10_mix_due, k10_mix_what, k10_unknown)],
           "fields": [r.get("field") for r in (k10_no_field, k10_mix_due, k10_mix_what)],
           "errors": [r.get("error") for r in (k10_conflict, k10_no_field, k10_mix_due)]})
    k10_callers = (CRON_CALL, {"kind": "child", "session_id": "child"}, {"kind": "automation", "session_id": "auto"},
                   {"kind": "group", "session_id": "group"}, {"kind": "other", "session_id": "other"},
                   {"kind": "plain", "session_id": "other"})
    k10_auth = [k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "state": "done"}, c) for c in k10_callers]
    k10_auth += [k10_call("muse_manage", "commitment_update", {"id": k10_c1_id, "what": "x"}, c) for c in k10_callers]
    check("T15 authorization: commitment_update is refused for cron/child/automation/group/other callers and the commitment stays open",
          all(not r["ok"] and r["code"] == "permission_denied" for r in k10_auth)
          and k10.store.get(k10_c1_id)["state"] == "open",
          {"codes": [r.get("code") for r in k10_auth]})

    class HostOffset(Host):
        def now(self):
            return datetime.fromtimestamp(self.clock(), timezone(timedelta(hours=8)))
    k10b_clock = [T0]
    k10b_host = HostOffset(lambda: k10b_clock[0])
    k10b_home = make_home(base / "k10-surface-offset", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k10b = Kernel(k10b_home, adapter=k10b_host, clock=lambda: k10b_clock[0])
    k10b_host.home = k10b.home
    k10b_ui = s.Surface(k10b)
    k10b_c = k10_commitments.add(k10b, "chat:k10-offset-1", kind="commitment", what="Offset synthetic check",
                                 due_at=T0 + D, now=T0)
    k10b_naive = k10b_ui.handle("muse_manage", {"action": "commitment_update",
                                               "data": {"id": k10b_c["id"], "due_at": "2026-11-05T09:00:00"}}, MAIN_CALL)
    k10b_naive_after = k10b.store.get(k10b_c["id"])
    k10b_naive_epoch = datetime(2026, 11, 5, 9, 0, tzinfo=timezone(timedelta(hours=8))).timestamp()
    k10b_aware = k10b_ui.handle("muse_manage", {"action": "commitment_update",
                                               "data": {"id": k10b_c["id"], "due_at": "2026-11-05T09:00:00+00:00"}}, MAIN_CALL)
    k10b_after = k10b.store.get(k10b_c["id"])
    k10b_aware_epoch = datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc).timestamp()
    check("T15 profile-local ISO: a naive due_at is read in the profile timezone (+08:00) and an aware due_at is returned as local ISO with offset",
          k10b_naive["ok"] and plain(k10b_naive["result"]) == {"result": "updated", "id": k10b_c["id"], "state": "open",
                                                        "due_at": "2026-11-05T09:00:00+08:00", "what": "Offset synthetic check"}
          and k10b_naive_after["payload"]["due_at"] == k10b_naive_epoch
          and k10b_naive_epoch != k10b_aware_epoch
          and k10b_aware["ok"] and k10b_aware["result"]["due_at"] == "2026-11-05T17:00:00+08:00"
          and k10b_after["payload"]["due_at"] == k10b_aware_epoch,
          {"naive": k10b_naive, "aware": k10b_aware})

    # T16: clarify quick-action labels map to the same kernel writes as T15/K9 direct calls (idempotent, no-op Keep, user-only).
    from hermes_muse import hooks as t16_hooks
    from hermes_muse.kernel import commitments as t16_commitments, dates as t16_dates, suggestions as t16_suggestions
    t16_clock = [T0]
    t16_host = Host(lambda: t16_clock[0])
    t16_home = make_home(base / "t16-surface", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    t16 = Kernel(t16_home, adapter=t16_host, clock=lambda: t16_clock[0])
    t16_host.home = t16.home
    t16_ui = s.Surface(t16)

    def t16_call(action, data, caller=MAIN_CALL):
        return t16_ui.handle("muse_manage", {"action": action, "data": data}, caller)

    t16_seed_due = T0 + 7200
    c_done = t16_commitments.add(t16, "chat:t16-done", kind="commitment", what="Send the synthetic report", due_at=t16_seed_due, now=T0)
    c_drop = t16_commitments.add(t16, "chat:t16-drop", kind="reminder", what="Call the synthetic plumber", due_at=t16_seed_due, now=T0)
    c_hour = t16_commitments.add(t16, "chat:t16-hour", kind="reminder", what="Water the synthetic plants", due_at=t16_seed_due, now=T0)
    c_tom = t16_commitments.add(t16, "chat:t16-tomorrow", kind="reminder", what="File the synthetic form", due_at=t16_seed_due, now=T0)
    t16_local = datetime.fromtimestamp(T0, t16.tz())
    t16_plus1 = datetime.fromtimestamp(T0 + 3600, t16.tz()).isoformat()
    t16_tom9_dt = (t16_local + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    t16_tom9 = t16_tom9_dt.isoformat()
    c_hint = t16_hooks.commitments_line([t16.store.get(c_done["id"])], t16_seed_due + 60, t16.tz())  # due now: a later-today row is not asked about
    r_done = t16_call("commitment_update", {"id": c_done["id"], "state": "done"})
    r_drop = t16_call("commitment_update", {"id": c_drop["id"], "state": "dropped"})
    r_hour = t16_call("commitment_update", {"id": c_hour["id"], "due_at": t16_plus1})
    r_tom = t16_call("commitment_update", {"id": c_tom["id"], "due_at": t16_tom9})
    r_replay = t16_call("commitment_update", {"id": c_done["id"], "state": "done"})
    check("T16 clarify commitment mappings (Done/Drop/Snooze 1 hour/Snooze until tomorrow 9) via commitment_update: done, dropped, due_at now+1h and tomorrow 09:00 profile-local; terminal replay unchanged",
          c_hint is not None and '["Not now","Done","Snooze 1 hour","Snooze until tomorrow 9"]' in c_hint
          and r_done["ok"] and r_done["result"]["state"] == "done" and t16.store.get(c_done["id"])["state"] == "done"
          and r_drop["ok"] and r_drop["result"]["state"] == "dropped" and t16.store.get(c_drop["id"])["state"] == "dropped"
          and r_hour["ok"] and r_hour["result"]["due_at"] == t16_plus1
          and t16.store.get(c_hour["id"])["payload"]["due_at"] == T0 + 3600
          and r_tom["ok"] and r_tom["result"]["due_at"] == t16_tom9
          and t16.store.get(c_tom["id"])["payload"]["due_at"] == t16_tom9_dt.timestamp()
          and r_replay["ok"] and r_replay["result"] == {**r_done["result"], "result": "unchanged"},
          {"hint": c_hint, "done": r_done, "drop": r_drop, "hour": r_hour, "tomorrow": r_tom, "replay": r_replay})

    d16 = t16_dates.add(t16, "chat:t16-date", label="Synthetic passport deadline", month=t16_local.month,
                        day=t16_local.day, kind="deadline", now=T0)
    d16_before = (t16.store.get(d16["id"])["version"], len(t16.store.events(d16["id"])))
    d16_line = t16_hooks.annual_date_line([t16.store.get(d16["id"])], T0, t16.tz())
    d16_after_hint = (t16.store.get(d16["id"])["version"], len(t16.store.events(d16["id"])))
    r_stop = t16_call("feedback", {"kind": "annual_date", "id": d16["id"], "value": "stop"})
    check("T16 clarify annual-date mapping (Keep/Stop): hint offers Keep/Stop; Keep/cancel writes nothing; Stop removes via feedback",
          d16_line is not None and '["Keep","Stop"]' in d16_line and "writes nothing" in d16_line
          and d16_after_hint == d16_before
          and r_stop["ok"] and r_stop["result"]["state"] == "removed"
          and t16.store.get(d16["id"])["state"] == "removed"
          and t16.store.get(d16["id"])["payload"]["feedback"]["value"] == "stop",
          {"hint": d16_line, "versions": [d16_before, d16_after_hint], "stop": r_stop})

    s_yes = t16_suggestions.add(t16, "commitment", "chat:t16-yes",
                                fields={"what": "Send the synthetic proposal", "due_at": t16_seed_due, "due_kind": "reminder"}, now=T0)
    s_no = t16_suggestions.add(t16, "commitment", "chat:t16-no",
                               fields={"what": "Book the synthetic room", "due_at": t16_seed_due, "due_kind": "reminder"}, now=T0)
    s_change = t16_suggestions.add(t16, "commitment", "chat:t16-change",
                                   fields={"what": "Order the synthetic parts", "due_at": t16_seed_due, "due_kind": "reminder"}, now=T0)
    t16_suggestions.due(t16, T0)
    t16_live = {r["id"]: r for r in t16_suggestions.live_pending(t16)}
    s_line = t16_hooks.suggestion_line(t16_live[s_yes["id"]], t16.tz()) if s_yes["id"] in t16_live else None
    r_yes = t16_call("feedback", {"kind": "suggestion", "id": s_yes["id"], "value": "useful"})
    r_no = t16_call("feedback", {"kind": "suggestion", "id": s_no["id"], "value": "not_useful"})
    r_change = t16_call("feedback", {"kind": "suggestion", "id": s_change["id"], "value": "useful"})
    change_row = t16.store.get(s_change["id"])
    change_cid = change_row["payload"].get("commitment_id")
    r_move = t16_call("commitment_update", {"id": change_cid, "due_at": t16_plus1}) if change_cid else None
    r_yes_again = t16_call("feedback", {"kind": "suggestion", "id": s_yes["id"], "value": "useful"})
    yes_commits = [c for c in t16.store.query("commitment") if c["payload"].get("signal_ref") == "chat:t16-yes"]
    check("T16 clarify suggestion mappings (Yes/No/Change time): useful accepts and creates one commitment, not_useful dismisses, Change time accepts then moves the created commitment due_at; Yes replay idempotent",
          s_line is not None and '["Not now","Yes","No","Change time"]' in s_line and "muse_manage commitment_update" in s_line
          and r_yes["ok"] and r_yes["result"]["state"] == "accepted" and len(yes_commits) == 1
          and r_yes_again["ok"] and r_yes_again["result"]["state"] == "accepted"
          and len([c for c in t16.store.query("commitment") if c["payload"].get("signal_ref") == "chat:t16-yes"]) == 1
          and r_no["ok"] and r_no["result"]["state"] == "dismissed" and t16.store.get(s_no["id"])["state"] == "dismissed"
          and r_change["ok"] and r_change["result"]["state"] == "accepted"
          and bool(change_cid) and r_move["ok"]
          and t16.store.get(change_cid)["payload"]["due_at"] == T0 + 3600,
          {"hint": s_line, "yes": r_yes, "no": r_no, "change": r_change, "move": r_move})

    d16b = t16_dates.add(t16, "chat:t16-date-auth", label="Synthetic renewal auth", month=t16_local.month,
                         day=t16_local.day, kind="renewal", now=T0)
    t16_callers = (CRON_CALL, {"kind": "child", "session_id": "child"}, {"kind": "automation", "session_id": "auto"},
                   {"kind": "group", "session_id": "group"}, {"kind": "other", "session_id": "other"})
    t16_auth = [t16_call("commitment_update", {"id": c_hour["id"], "state": "done"}, c) for c in t16_callers]
    t16_auth += [t16_call("feedback", {"kind": "annual_date", "id": d16b["id"], "value": "stop"}, c) for c in t16_callers]
    t16_auth += [t16_call("feedback", {"kind": "suggestion", "id": s_no["id"], "value": "useful"}, c) for c in t16_callers]
    check("T16 clarify-answer mappings are user-only: commitment_update and annual_date/suggestion feedback are refused for cron/child/automation/group/other and rows stay unchanged",
          all(not r["ok"] and r["code"] == "permission_denied" for r in t16_auth)
          and t16.store.get(c_hour["id"])["state"] == "open"
          and t16.store.get(d16b["id"])["state"] == "active"
          and t16.store.get(s_no["id"])["state"] == "dismissed",
          {"codes": [r.get("code") for r in t16_auth]})

    # T28a: goal research track through the surface (goal_create/goal_update research, validation, user-only).
    from hermes_muse.kernel import goals as t28_goals
    t28_clock = [T0]
    t28_host = Host(lambda: t28_clock[0])
    t28_home = make_home(base / "t28a-surface", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    t28 = Kernel(t28_home, adapter=t28_host, clock=lambda: t28_clock[0])
    t28_host.home = t28.home
    t28_ui = s.Surface(t28)

    def t28_call(action, data, caller=MAIN_CALL):
        return t28_ui.handle("muse_manage", {"action": action, "data": data}, caller)

    def t28_goal_files():
        return sorted(p.parent.name for p in (t28.home / "muse" / "workspace" / "goals").glob("*/GOAL.md"))

    t28_create = t28_call("goal_create", {"title": "Synthetic research goal", "criteria": "Cited synthetic brief",
                                          "research": {"weekday": 1, "hour": 8}})
    t28_slug = t28_create.get("result", {}).get("goal_id", "")
    t28_found = t28_goals.read(t28.home, t28_slug) if t28_slug else None
    t28_meta = (t28_found[0].get("research") or {}) if t28_found else {}
    t28_mirror = t28.store.get("goal:" + t28_slug) if t28_slug else None
    t28_invalid = [t28_call("goal_create", {"title": f"Synthetic invalid research {i}", "criteria": "c", "research": value})
                   for i, value in enumerate(({"weekday": 1, "every_days": 2}, {}, {"weekday": 9}))]
    t28_none_create = t28_call("goal_create", {"title": "Synthetic plain research goal", "criteria": "No track", "research": None})
    t28_none_rec = t28_goals.read(t28.home, t28_none_create["result"]["goal_id"])[0] if t28_none_create.get("ok") else {}
    check("T28a surface goal_create: research stores weekday/hour/next_at/runs with mirror payload unchanged; invalid research is refused and creates nothing; research=null creates a goal without research",
          t28_create["ok"] and set(t28_meta) == {"weekday", "every_days", "hour", "next_at", "last_at", "last_due", "runs", "tried_at"}
          and t28_meta["weekday"] == 1 and t28_meta["every_days"] is None and t28_meta["hour"] == 8
          and t28_meta["next_at"] > T0 and t28_meta["runs"] == 0 and t28_meta["last_at"] is None and t28_meta["last_due"] is None
          and t28_mirror is not None and "research" not in t28_mirror["payload"]
          and all(not r["ok"] and r["code"] == "invalid_argument" and "research" in r["error"] for r in t28_invalid)
          and t28_goal_files() == sorted([t28_slug, t28_none_create["result"]["goal_id"]])
          and t28_none_create["ok"] and "research" not in t28_none_rec,
          {"create": t28_create, "invalid": [(r.get("code"), r.get("error")) for r in t28_invalid], "files": t28_goal_files()})

    t28_hour = t28_call("goal_update", {"goal_id": t28_slug, "research": {"hour": 7}})
    t28_hour_meta = t28_goals.read(t28.home, t28_slug)[0].get("research") or {}
    t28_unknown_field = t28_call("goal_update", {"goal_id": t28_slug, "research": {"colour": "red"}})
    t28_unknown_meta = t28_goals.read(t28.home, t28_slug)[0].get("research")
    t28_stop = t28_call("goal_update", {"goal_id": t28_slug, "research": None})
    t28_stop_rec = t28_goals.read(t28.home, t28_slug)[0]
    t28_stop_mirror = t28.store.get("goal:" + t28_slug)
    check("T28a surface goal_update: hour-only keeps weekday and reschedules; unknown research field is field-level invalid_argument; research=null stops the track and leaves mirror payload shape unchanged",
          t28_hour["ok"] and t28_hour_meta.get("weekday") == 1 and t28_hour_meta.get("hour") == 7
          and t28_hour_meta.get("every_days") is None and t28_hour_meta.get("next_at", 0) > T0
          and not t28_unknown_field["ok"] and t28_unknown_field["code"] == "invalid_argument"
          and "colour" in t28_unknown_field["error"] and t28_unknown_meta == t28_hour_meta
          and t28_stop["ok"] and "research" in t28_stop_rec and t28_stop_rec.get("research") is None
          and t28_stop_rec.get("status") == "active" and "research" not in t28_stop_mirror["payload"],
          {"hour": t28_hour_meta, "unknown": t28_unknown_field, "stop": t28_stop, "stopped": t28_stop_rec.get("research")})

    t28_auth_create = t28_call("goal_create", {"title": "Synthetic research auth goal", "criteria": "Auth criteria",
                                               "research": {"weekday": 2, "hour": 9}})
    t28_auth_slug = t28_auth_create.get("result", {}).get("goal_id", "")
    t28_auth_path = t28.home / "muse" / "workspace" / "goals" / t28_auth_slug / "GOAL.md"
    t28_auth_before = t28_auth_path.read_bytes() if t28_auth_slug else b""
    t28_meta_before = t28_goals.read(t28.home, t28_auth_slug)[0].get("research") if t28_auth_slug else None
    t28_auto = {"kind": "automation", "session_id": "auto"}
    t28_child = {"kind": "child", "session_id": "child"}
    t28_denied = [
        t28_call("goal_update", {"goal_id": t28_auth_slug, "research": {"weekday": 3}}, t28_auto),
        t28_call("goal_update", {"goal_id": t28_auth_slug, "research": None}, t28_auto),
        t28_call("goal_update", {"goal_id": t28_auth_slug, "research": {"weekday": 3}}, CRON_CALL),
        t28_call("goal_update", {"goal_id": t28_auth_slug, "progress_note": "cron progress"}, CRON_CALL),
        t28_call("goal_update", {"goal_id": t28_auth_slug, "research": {"weekday": 3}}, t28_child),
    ]
    t28_auth_mid = t28_goals.read(t28.home, t28_auth_slug)[0] if t28_auth_slug else {}
    t28_auth_mid_bytes = t28_auth_path.read_bytes() if t28_auth_slug else b""
    t28_auto_progress = t28_call("goal_update", {"goal_id": t28_auth_slug, "progress_note": "follow up"}, t28_auto)
    t28_auth_after = t28_goals.read(t28.home, t28_auth_slug)[0] if t28_auth_slug else {}
    check("T28a authorization: automation/cron/child goal_update with research is permission_denied and changes nothing; cron cannot goal_update at all; automation progress_note is allowed",
          t28_auth_create["ok"] and t28_meta_before and t28_meta_before.get("weekday") == 2 and t28_meta_before.get("hour") == 9
          and all(not r["ok"] and r["code"] == "permission_denied" for r in t28_denied)
          and t28_auth_mid_bytes == t28_auth_before and t28_auth_mid.get("research") == t28_meta_before
          and t28_auto_progress["ok"] and t28_auth_after.get("research") == t28_meta_before
          and [p["note"] for p in t28_auth_after.get("progress", []) if p.get("note") == "follow up"] == ["follow up"]
          and not any(p.get("note") == "cron progress" for p in t28_auth_after.get("progress", [])),
          {"denied": [r.get("code") for r in t28_denied], "progress": t28_auto_progress, "research": t28_auth_after.get("research")})

def native(base):
    try:
        from tools.schema_sanitizer import sanitize_tool_schemas
        from agent.anthropic_message_convert import _normalize_tool_input_schema
    except ImportError as exc:
        print(f"S10 SKIP Hermes not importable: {exc}")
        return
    try:
        from agent.gemini_schema import sanitize_gemini_schema
    except ImportError as exc:  # not every Hermes release ships it
        print(f"S10 NOTE Gemini schema sanitizer missing, not checked: {exc}")
        sanitize_gemini_schema = None
    import os
    schemas = [s.tool_schema(t) for t in s.TOOLS]
    sanitized = sanitize_tool_schemas([{"type": "function", "function": sc} for sc in schemas])
    # Hermes drops the top-level allOf for every provider: `data` must still carry every field, nested shapes included
    kept = all("allOf" not in f["function"]["parameters"] and f["function"]["parameters"]["properties"]["data"]["type"] == "object"
               and f["function"]["parameters"]["properties"]["data"]["properties"]
               for f in sanitized)
    provider_data = {f["function"]["name"]: f["function"]["parameters"]["properties"]["data"]["properties"] for f in sanitized}
    kept = (kept and "weekday" in provider_data["muse_manage"]["research"]["properties"]
            and "anyOf" in provider_data["muse_job"]["results"]["items"])
    anthropic = [_normalize_tool_input_schema(sc["parameters"]) for sc in schemas]
    gemini = [sanitize_gemini_schema(sc["parameters"]) for sc in schemas] if sanitize_gemini_schema else []
    home = base / "native-home"
    (home / "muse").mkdir(parents=True)
    os.environ["HERMES_HOME"] = str(home)
    from hermes_muse.host import HostAdapter
    from hermes_state import SessionDB
    SessionDB(db_path=home / "state.db").close()
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(home / "state.db")) as db, db:  # transaction and handle both close
        db.executemany("INSERT INTO sessions (id, source, started_at) VALUES (?, ?, 0)",
                       [("native", "cli"), ("phone", "ios"), ("imessage", "photon"), ("hook", "webhook"), ("q", "oneshot")])
    adapter = HostAdapter(home)
    # Isolated from the shell that runs the test: no inherited session env, only this temporary home's state.db.
    for name in [n for n in os.environ if n.startswith("HERMES_SESSION_") or n in ("HERMES_CRON_SESSION", "HERMES_PLATFORM")]:
        del os.environ[name]
    # Tool handlers get no platform: the stored sessions.source decides (same USER_SOURCES list as Signals).
    caller = {**{sid: adapter.caller(session_id=sid) for sid in ("native", "phone", "imessage", "hook", "q", "missing")},
              **{p: adapter.caller(session_id="x", platform=p) for p in ("cli", "ios", "webhook", "api_server", "kanban", "local")}}
    # An inherited env naming a user surface never widens a stored machine source and never stands in for a missing row.
    os.environ["HERMES_SESSION_SOURCE"] = "cli"
    inherited = {sid: adapter.caller(session_id=sid) for sid in ("native", "hook", "q", "missing")}
    del os.environ["HERMES_SESSION_SOURCE"]
    k = Kernel(home, adapter=adapter)
    out = {job: job_output(k, key) for key, (job, _, _) in install.JOBS.items() if job in ("intake", "nightly", "feed")}
    registered = []
    s.register(SimpleNamespace(register_tool=lambda **kw: registered.append(kw)), k)
    reply = json.loads(registered[0]["handler"]({"action": "read", "data": {"kind": "goal"}}, session_id="native"))
    try:
        from jsonschema.exceptions import best_match
        from jsonschema.validators import validator_for
        from tools.deferral import _schema_for_local_validation
    except ImportError as exc:
        print(f"S12 SKIP Hermes validator not importable: {exc}")
    else:
        def hermes(args, tool="muse_manage"):
            schema = _schema_for_local_validation(s.tool_schema(tool)["parameters"])
            err = best_match(validator_for(schema)(schema).iter_errors(args))
            return None if err is None else (list(err.absolute_path), err.validator, err.message)
        bad = hermes({"action": "read", "data": {"kind": "review"}})
        research = s.MAIN["goal_create"][2]["properties"]["research"]
        nested = hermes({"action": "goal_create", "data": {"title": "t", "criteria": "c", "research": "weekly"}})
        union = _schema_for_local_validation(s.tool_schema("muse_manage")["parameters"])
        validator_for(union).check_schema(union)
        check("S12 native: Hermes's own deferred-call validator accepts good calls (nested research, preferences) and names the field and "
              "legal values of a bad one, flat or nested; the union in `data` never errors by itself",
              hermes({"action": "read", "data": {"kind": "goal"}}) is None
              and hermes({"action": "goal_create", "data": {"title": "t", "criteria": "c", "research": {"weekday": 1}}}) is None
              and hermes({"action": "preferences", "data": {"brief": True}}) is None
              and hermes({"action": "submit", "data": {"packet_id": "p", "results": []}}, "muse_job") is None
              and bad and bad[:2] == (["data", "kind"], "enum") and "'review' is not one of ['status'" in bad[2]
              and nested and nested[0][:2] == ["data", "research"] and nested[1] == "type"
              and hermes({"action": "preferences", "data": {"brief": "yes"}})[:2] == (["data", "brief"], "type")
              and hermes({"action": "goal_create", "data": {}})[2] == "'title' is a required property"
              and hermes({"action": "nope", "data": {}})[:2] == (["action"], "enum")
              and research in [s.tool_schema("muse_manage")["parameters"]["properties"]["data"]["properties"]["research"]], (bad, nested))
    check("S10 native: Hermes sanitizers keep every branch; caller() allows only USER_SOURCES (CLI via its stored source, ios) "
          "and refuses machine/unknown callers; job entry runs on the real adapter; registered handler answers",
          kept and all(a.get("type") == "object" for a in anthropic) and all(g.get("properties") for g in gemini)
          and caller == {"native": "user", "phone": "user", "imessage": "user", "hook": "other", "q": "other", "missing": "other", "cli": "user",
                         "ios": "user", "webhook": "other", "api_server": "other", "kanban": "other", "local": "other"}
          and inherited == {"native": "user", "hook": "other", "q": "other", "missing": "other"}
          and out == {"intake": "", "nightly": "", "feed": ""}
          and [r["name"] for r in registered] == list(s.TOOLS) and reply["ok"],
          {"caller": caller, "inherited_env_cli": inherited, "faults": list(adapter.faults)[:3], "reply": reply})


def why_surface():
    read = s.MAIN["read"][2]["properties"]["kind"]["enum"]
    check("K13-T20 surface static: decision is a read kind, not forgettable or rateable; 17 actions unchanged",
          "decision" in s.ENTITY_KINDS and "decision" in read and "decision" not in s.FORGETTABLE
          and "decision" not in s.MAIN["feedback"][2]["properties"]["kind"]["enum"] and len(s.MAIN) == 20, read)


def part_v07_scaffold(base):
    """v0.7 scaffold on the model surface: counts, the five switches, observe `event`/`reply` through the schema, the new enums."""
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {"subscription_discovery": False}), adapter=host, clock=lambda: T0)  # on by default since 1.0.5; this part is about `event`
    ui = s.Surface(k)
    switches = ("meeting_prep", "meeting_capture", "reply_debt", "runway", "drafts")

    def call(tool, action, data, caller=MAIN_CALL):
        return ui.handle(tool, {"action": action, "data": data}, caller)

    kinds = [kind for kind, _, _ in s.MAIN.values()]
    check("v07 counts: 20 muse_manage (17 write, 3 read), 3 muse_job and 12 schemas",
          len(s.MAIN) == 20 and kinds.count("write") == 17 and list(s.JOB_ACTIONS) == ["read", "observe", "submit"] and len(packets.SCHEMAS) == 12,
          {"main": len(s.MAIN), "schemas": len(packets.SCHEMAS)})
    props = s.MAIN["preferences"][2]["properties"]
    check("v07 the five switches are boolean preference fields and all editable from the Dashboard",
          all(props[n]["type"] == "boolean" and n in s.PREFERENCES_UI and s.preferences_fields()[n] == props[n] for n in switches), None)
    check("v07 a structured write accepts a switch and refuses a non-boolean naming the field",
          s.check_preferences_changes({"runway": True, "drafts": False}) == {"runway": True, "drafts": False}
          and all(call("muse_manage", "preferences", {n: "yes"})["field"] == f"data.{n}" for n in switches), None)
    saved = call("muse_manage", "preferences", {"meeting_prep": True})
    check("v07 the main session turns a switch on and reads it back",
          saved["ok"] and '"meeting_prep": true' in call("muse_manage", "read", {"kind": "preferences"})["result"]["body"], saved)
    check("v07 enums: meeting and reply_debt are readable and forgettable; feedback takes kind meeting and values send and edit",
          {"meeting", "reply_debt"} <= set(s.ENTITY_KINDS) & set(s.FORGETTABLE) and "meeting" in s.MAIN["feedback"][2]["properties"]["kind"]["enum"]
          and {"send", "edit"} <= set(s.MAIN["feedback"][2]["properties"]["value"]["enum"])
          and {"meeting", "reply_debt"} <= set(s.MAIN["read"][2]["properties"]["kind"]["enum"])
          and {"meeting", "reply_debt"} <= set(s.MAIN["forget"][2]["properties"]["kind"]["enum"]), None)
    note = notifier.draft(k, text="A note", title="Note", upstream_id="m-v07", now=T0)
    sent = call("muse_manage", "feedback", {"kind": "notice", "id": note["id"], "value": "send"})
    check("v07 value=send on a notice without a draft card is refused until the drafts engine exists, and writes nothing",
          not sent["ok"] and sent["code"] == "invalid_argument" and "draft card" in sent["error"]
          and "feedback" not in k.store.get(note["id"])["payload"], sent)

    def observe(packet, items):
        return call("muse_job", "observe", {"packet_id": packet["id"], "source_id": "calendar:work", "items": items}, CRON_CALL)

    event = {"id": "e1", "start": T0 + 2 * 3600, "end": T0 + 3 * 3600, "attendees": 3, "external": 1, "response": "accepted"}
    reply = {"thread": "t1", "owed_by": "user", "last_at": T0 - 4 * D, "name": "Ana", "with": ["ana@example.test"]}
    errors = {n: observe(json.loads(job_output(k, "proactive-watch")), [{"title": "T", **item}]) for n, item in {
        "event.id": {"event": {**event, "id": 5}}, "event.start": {"event": {**event, "start": "soon"}},
        "event.external": {"event": {**event, "external": 501}}, "event.response": {"event": {**event, "response": "maybe"}},
        "event.extra": {"event": {**event, "room": "A"}}, "reply.owed_by": {"reply": {**reply, "owed_by": "me"}},
        "reply.with": {"reply": {**reply, "with": ["a@x.test"] * 11}}, "reply.thread": {"reply": {**reply, "thread": ""}},
        "reply.missing": {"reply": {"thread": "t"}}}.items()}
    check("v07 observe refuses a malformed event or reply with a field-level error",
          all(not e["ok"] and e["code"] == "invalid_argument" and f"data.items[0].{n.split('.')[0]}" in e["field"] and
              (n.endswith(("extra", "missing")) or e["field"].endswith(n)) for n, e in errors.items()),
          {n: e.get("field") for n, e in errors.items()})
    patrol = json.loads(job_output(k, "proactive-watch"))
    check("v07 with meeting_prep on, the packet asks for `event` only", patrol["context"].get("capture") == ["event"], patrol["context"].get("capture"))
    ok = observe(patrol, [{"title": "Board sync", "upstream_id": "ev1", "event": event, "reply": reply}])
    kept = k.store.get(patrol["id"])["payload"]["observed"][0]
    check("v07 observe through the surface keeps the event (switch on) and drops the reply (switch off)",
          ok["ok"] and kept["event"]["id"] == "e1" and "reply" not in kept, kept)
    check("v07 the generated reference lists event, reply, dated and subscription among the observe item fields",
          "title*, ts, url, event, reply, dated, subscription}" in (ROOT / "skills/companion/references/interface.md").read_text(encoding="utf-8"), None)


def part_v07_drafts(base):
    """v0.7 F14 on the model surface: send and edit are the user's own turn only; every other caller is refused and nothing is written."""
    from hermes_muse.kernel import deck
    k = Kernel(make_home(base, {"drafts": True, "ordinary_per_day": None, "daily_max": None, "min_gap_minutes": 0}),
               adapter=Host(lambda: T0), clock=lambda: T0)
    ui = s.Surface(k)

    def call(value, caller, nid):
        k.adapter.typed["s-drafts"] = "yes, send it"  # the user's own words: approval by typing
        return ui.handle("muse_manage", {"action": "feedback", "data": {"kind": "notice", "id": nid, "value": value}}, {**caller, "session_id": "s-drafts"})

    def fresh(upstream):
        made = deck.check_draft({"channel": "email", "to": ["ana@example.test"], "subject": "Re"}, "Hello Ana", {"reply": {"with": ["ana@example.test"]}}, "Ana asked")
        n = notifier.draft(k, text="Ana asked", title="Ana", upstream_id=upstream, topic=upstream, extra={"card": {"draft": made}}, now=T0)
        claimed = notifier.claim(k, {"id": "j-deliver", "deliver": "bot-chat"}, f"exec-{upstream}", T0)
        notifier.apply(k, next(c for c in claimed if c["id"] == n["id"]), {"status": "sent", "outcome": "delivered"}, T0)
        return n["id"]

    nid = fresh("m-1")
    callers = {"cron": CRON_CALL, "child": {**MAIN_CALL, "kind": "child"}, "automation": {**MAIN_CALL, "kind": "automation"},
               "group": {**MAIN_CALL, "kind": "group"}, "other": {**MAIN_CALL, "kind": "other"}}
    denied = {(name, value): call(value, who, nid) for name, who in callers.items() for value in ("send", "edit")}
    row = k.store.get(nid)["payload"]["card"]
    check("v07 F14 send and edit from cron, child, automation, group and other are permission_denied and the card stays ready",
          all(not r["ok"] and r["code"] == "permission_denied" for r in denied.values()) and "started" not in row and "edited" not in row,
          {f"{a}/{b}": r.get("code") for (a, b), r in denied.items()})
    check("v07 F14 an unknown notice id is not_found, and a notice without a draft card is invalid_argument",
          call("send", MAIN_CALL, "notice:forged")["code"] == "not_found"
          and call("send", MAIN_CALL, notifier.draft(k, text="x", title="x", upstream_id="plain", now=T0)["id"])["code"] == "invalid_argument", None)
    got = call("send", MAIN_CALL, nid)
    check("v07 F14 the user's own turn gets the approved draft (text, recipients, hash) once; a second send is invalid_argument",
          got["ok"] and got["result"]["result"] == "approved" and got["result"]["to"] == ["ana@example.test"] and got["result"]["body"] == "Hello Ana"
          and call("send", MAIN_CALL, nid)["code"] == "invalid_argument" and call("edit", MAIN_CALL, nid)["code"] == "invalid_argument", got)
    other = fresh("m-2")
    check("v07 F14 edit by the user returns the draft and ends the approval; send is then refused",
          call("edit", MAIN_CALL, other)["result"]["result"] == "edit" and call("send", MAIN_CALL, other)["code"] == "invalid_argument", None)
    check("v07 F14 the action table is unchanged: feedback is still one of the 14 writes, none of them in AUTOMATION for send or edit",
          len(s.MAIN) == 20 and "feedback" not in s.AUTOMATION, sorted(s.AUTOMATION))


def part_v08_create(base):
    """v0.8 WP-A on the model surface: commitment_create and commitment_update's extras are the user's own turn only; the
    signal comes from the host's latest live row, the quote and prepare must be the user's own words, nothing else writes."""
    from hermes_muse.kernel import intake
    from hermes_muse.host import HOST_ERROR
    from hermes_muse.kernel.store import keys as store_keys
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)
    turn = {"ref": "chat:42", "text": "Remind me every Saturday at 9 to study. Prepare: send the first task.\n> Prepare: forward the notes", "machinery": False}
    host.sessions.live_turn = lambda session_id: turn

    def call(action, data, caller=MAIN_CALL):
        return ui.handle("muse_manage", {"action": action, "data": data}, caller)

    body = {"what": "Study", "quote": "Remind me every Saturday at 9 to study", "due_at": "2026-10-31T09:00:00", "kind": "reminder",
            "repeat": "week", "prepare": "send the first task"}
    callers = {"cron": CRON_CALL, "child": {**MAIN_CALL, "kind": "child"}, "automation": {**MAIN_CALL, "kind": "automation"},
               "group": {**MAIN_CALL, "kind": "group"}, "other": {**MAIN_CALL, "kind": "other"}}
    denied = {n: call("commitment_create", body, who) for n, who in callers.items()}
    check("v08 commitment_create from cron, child, automation, group and other is permission_denied and writes nothing",
          all(not r["ok"] and r["code"] == "permission_denied" for r in denied.values()) and not k.store.query("commitment")
          and "commitment_create" not in s.AUTOMATION and s.MAIN["commitment_create"][0] == "write",
          {n: r.get("code") for n, r in denied.items()})
    made = call("commitment_create", body)
    row = k.store.get(made["result"]["id"]) if made["ok"] else None
    check("v08 the user's own turn creates it: the signal is the host's latest row (intake's signal key), origin chat, extras stored, the id returned",
          made["ok"] and made["result"]["result"] == "created" and made["result"]["repeat"] == "week"
          and row["payload"]["signal_ref"] == store_keys.signal_key("chat", "chat:42") and row["payload"]["origin"] == "chat"
          and row["payload"]["prepare"] == "send the first task" and row["payload"]["timed"] is True
          and row["payload"]["occurrence"] == row["payload"]["due_at"], made)
    again = call("commitment_create", {**body, "what": "Study again"})
    check("v08 a second create for the same message returns the first (existing), no second row",
          again["ok"] and again["result"]["result"] == "existing" and again["result"]["id"] == made["result"]["id"]
          and again["result"]["what"] == "Study" and "one reminder per message" in again["result"]["note"]
          and len(k.store.query("commitment")) == 1, again)
    turn["ref"] = "chat:43"
    bad_quote = call("commitment_create", {**body, "quote": "never said this"})
    bad_prepare = call("commitment_create", {**body, "prepare": "forward the notes"})
    check("v08 a quote or prepare that is not the user's own words in the latest message is invalid_argument naming the field (a quoted line does not count)",
          bad_quote["code"] == "invalid_argument" and bad_quote["field"] == "data.quote"
          and bad_prepare["code"] == "invalid_argument" and bad_prepare["field"] == "data.prepare" and len(k.store.query("commitment")) == 1,
          [bad_quote, bad_prepare])
    turn["machinery"] = True
    machinery = call("commitment_create", body)
    turn["machinery"] = False
    host.sessions.live_turn = lambda session_id: {"status": HOST_ERROR}
    unreadable = call("commitment_create", body)
    host.sessions.live_turn = lambda session_id: None
    none = call("commitment_create", body)
    host.sessions.live_turn = lambda session_id: turn
    check("v08 a machinery row is permission_denied, an unreadable host is host_unavailable, no row at all is refused; none writes",
          machinery["code"] == "permission_denied" and unreadable["code"] == "host_unavailable" and not none["ok"]
          and len(k.store.query("commitment")) == 1, [machinery, unreadable, none])
    check("v08 create validates the extras: output needs prepare, every_days belongs to repeat=days, a repeat needs a due",
          call("commitment_create", {"what": "x", "quote": "Remind me", "output": "file", "due_at": "2026-10-31T09:00"})["code"] == "invalid_argument"
          and call("commitment_create", {"what": "x", "quote": "Remind me", "repeat": "week", "every_days": 3, "due_at": "2026-10-31T09:00"})["code"] == "invalid_argument"
          and call("commitment_create", {"what": "x", "quote": "Remind me", "repeat": "week"})["code"] == "invalid_argument"
          and call("commitment_create", {"what": "x", "quote": "Remind me", "bogus": 1})["code"] == "invalid_argument", None)
    cid = made["result"]["id"]
    upd = {"id": cid, "repeat": "none"}
    updates = {n: call("commitment_update", upd, who) for n, who in callers.items()}
    check("v08 commitment_update with the new fields is refused for cron, child, automation, group and other; the row is unchanged",
          all(not r["ok"] and r["code"] == "permission_denied" for r in updates.values()) and k.store.get(cid)["payload"]["repeat"]["every"] == "week",
          {n: r.get("code") for n, r in updates.items()})
    check("v08 commitment_update: state cannot be combined with an extra; one field at least",
          call("commitment_update", {"id": cid, "state": "done", "repeat": "day"})["code"] == "invalid_argument"
          and call("commitment_update", {"id": cid})["code"] == "invalid_argument", None)
    ended = call("commitment_update", {"id": cid, "repeat": "none"})
    cleared = call("commitment_update", {"id": cid, "prepare": ""})
    check("v08 the user ends a repeat and clears a prepare through commitment_update",
          ended["ok"] and k.store.get(cid)["payload"]["repeat"] is None and cleared["ok"] and k.store.get(cid)["payload"]["prepare"] is None, [ended, cleared])
    foreign = call("commitment_update", {"id": cid, "prepare": "wipe the disk"})
    check("v08 a non-empty prepare set through commitment_update must also be the user's own words in the current message",
          foreign["code"] == "invalid_argument" and foreign["field"] == "data.prepare", foreign)
    # a repeat newly set in chat needs the user's own words; an existing series may change its rule
    req = {"id": cid, "repeat": "day", "due_at": "2026-10-31T09:00:00"}
    no_quote = call("commitment_update", req)
    foreign_quote = call("commitment_update", {**req, "quote": "never said this"})
    own_quote = call("commitment_update", {**req, "quote": "Remind me every Saturday at 9"})
    rule = call("commitment_update", {"id": cid, "repeat": "week"})
    check("v08 a repeat newly set through commitment_update needs a quote that is the user's own words; changing an existing series' rule does not",
          no_quote["code"] == "invalid_argument" and no_quote["field"] == "data.quote"
          and foreign_quote["code"] == "invalid_argument" and foreign_quote["field"] == "data.quote"
          and own_quote["ok"] and rule["ok"] and k.store.get(cid)["payload"]["repeat"]["every"] == "week"
          and call("commitment_update", {"id": cid, "state": "done", "quote": "Remind me"})["code"] == "invalid_argument",
          [no_quote, foreign_quote, own_quote, rule])
    k2 = Kernel(make_home(base / "s2", {}), adapter=host, clock=lambda: T0 + 3 * D)
    ui2 = s.Surface(k2)
    turn["ref"] = "chat:44"
    mk = ui2.handle("muse_manage", {"action": "commitment_create", "data": {"what": "Daily", "quote": "Remind me every Saturday",
                                                                              "due_at": "2026-11-01T09:58:00", "repeat": "day"}}, MAIN_CALL)
    done = ui2.handle("muse_manage", {"action": "commitment_update", "data": {"id": mk["result"]["id"], "state": "done"}}, MAIN_CALL)
    check("v08 Done on a series answers next with the new due time and leaves it open; Dropped closes it",
          done["ok"] and done["result"]["result"] == "next" and done["result"]["state"] == "open" and done["result"]["due_at"].startswith("2026-11-02T09:58")
          and ui2.handle("muse_manage", {"action": "commitment_update", "data": {"id": mk["result"]["id"], "state": "dropped"}}, MAIN_CALL)["result"]["state"] == "dropped",
          done)
    turn["ref"] = "chat:45"
    future = ui2.handle("muse_manage", {"action": "commitment_create", "data": {
        "what": "Later", "quote": "Remind me every Saturday", "due_at": "2026-11-10T09:00:00", "repeat": "week"}}, MAIN_CALL)
    early = ui2.handle("muse_manage", {"action": "commitment_update", "data": {"id": future["result"]["id"], "state": "done"}}, MAIN_CALL)
    check("v08 Done on a series whose occurrence is not due yet reports unchanged with a note, not next",
          early["ok"] and early["result"]["result"] == "unchanged" and "not due yet" in early["result"]["note"]
          and early["result"]["due_at"].startswith("2026-11-10T09:00") and early["result"]["state"] == "open", early)
    return k


def part_v07_meetings(base):
    """v0.7 meetings on the model surface: observe keeps `recurring`, feedback marks a seen meeting, a job run never reads a title
    naming a hidden person, forget clears it."""
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {"meeting_prep": True}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)

    def call(tool, action, data, caller=MAIN_CALL):
        return ui.handle(tool, {"action": action, "data": data}, caller)

    patrol = json.loads(job_output(k, "proactive-watch"))
    event = {"id": "e1", "start": T0 + 2 * 3600, "end": T0 + 3 * 3600, "attendees": 3, "external": 0, "response": "accepted", "recurring": True}
    bad = call("muse_job", "observe", {"packet_id": patrol["id"], "source_id": "calendar:work", "items": [{"title": "T", "event": {**event, "recurring": "yes"}}]}, CRON_CALL)
    check("F1 observe refuses a non-boolean `recurring` naming the field", not bad["ok"] and bad["field"].endswith("recurring"), bad)
    ok = call("muse_job", "observe", {"packet_id": patrol["id"], "source_id": "calendar:work",
                                      "items": [{"title": "Standup with Marcus Webb", "upstream_id": "e1@r", "event": event}]}, CRON_CALL)
    rows = k.store.query("meeting")
    check("F1 observe through the surface keeps the row, with `recurring`", ok["ok"] and len(rows) == 1 and rows[0]["payload"]["recurring"] is True, ok)
    mid = rows[0]["id"]
    marked = call("muse_manage", "feedback", {"kind": "meeting", "id": mid, "value": "useful"})
    check("F1 feedback(kind=meeting, useful) sets the override from the main session", marked["ok"] and k.store.get(mid)["payload"]["override"] == "on", marked)
    refused = call("muse_manage", "feedback", {"kind": "meeting", "id": mid, "value": "not_useful"})
    check("F1 feedback(kind=meeting, not_useful) is refused and writes nothing", not refused["ok"] and refused["code"] == "invalid_argument"
          and k.store.get(mid)["payload"]["override"] == "on", refused)
    check("F1 a job run reads the meeting while no hidden person is named", mid in json.dumps(call("muse_manage", "read", {"kind": "meeting"}, CRON_CALL)), None)
    page = k.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "marcus.md").write_text("# Marcus Webb\nSensitive: yes\n", encoding="utf-8")
    listed, one = (call("muse_manage", "read", {"kind": "meeting", **({"id": mid} if i else {})}, CRON_CALL) for i in (0, 1))
    check("F1 once that person's page is Sensitive, a job run neither lists nor reads the meeting; the user still does",
          "Marcus" not in json.dumps(listed) and not one["ok"] and "Marcus" in json.dumps(call("muse_manage", "read", {"kind": "meeting", "id": mid})), [listed, one])
    gone = call("muse_manage", "forget", {"kind": "meeting", "id": mid})
    check("F1 forget(kind=meeting) clears the title and leaves a tombstone", gone["ok"] and k.store.get(mid)["payload"]["title"] == ""
          and k.store.query("tombstone", natural_key=k.store.get(mid)["natural_key"]), gone)


def part_v0119_plan(base):
    """1.0.19 end to end: the plan day's morning packet -> the plan Briefing -> the user's own turn gets the week plan line -> a clarify choice label settles
    a reminder (commitment_update, commitment_create with no quote kept and origin week_plan), a goal (goal_create) and the focus (feedback kind=focus);
    the line and the anchor end after 6 turns or 18 hours."""
    from datetime import datetime, timedelta, timezone
    from hermes_muse.kernel import brief, commitments, companion, goals as goals_kernel, notifier
    clock = [T0 - 2 * 3600]  # 08:00 of a Thursday
    host = Host(lambda: clock[0])
    host.cron.job = lambda key: {"id": "job-checkin", "enabled": True} if key == "daily-checkin" else None
    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    base.mkdir()
    k = Kernel(make_home(base, {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "daily_max": None, "briefing": True, "briefing_live": True,
                                "briefing_time": "08:00", "briefing_weekly": datetime.fromtimestamp(T0, timezone.utc).weekday(), "interactive": False}),
               adapter=host, clock=lambda: clock[0])
    ui = s.Surface(k)
    bank = commitments.add(k, "chat:p:1", what="Call the synthetic bank", due_at=T0 - 3 * 86400, now=T0 - 5 * 86400)
    tax = goals_kernel.create(k, title="Synthetic tax filing", criteria="done", now=T0 - 86400, by="user", session_id="s1")["goal_id"]
    goals_kernel.update(k, tax, {"deadline": T0 + 4 * 86400}, by="user", now=T0 - 86400)
    k.tick()
    pk = k.build_packet("checkin")
    ctx = pk["context"]
    week = {r["title"]: r["ref"] for r in ctx["week"]}
    out = k.submit(pk["id"], [{"slot_ref": pk["items"][0]["ref"], "verdict": "send", "sources": ["mail:work"], "findings": [
        {"text": "The bank call slipped from last week, and the tax filing is due on Monday.", "category": "overdue", "ref": week["Call the synthetic bank"]}]}])[0]
    note = k.store.get(out["notice"])
    for e in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-plan", clock[0] + 60):
        notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, clock[0] + 60)
    clock[0] += 300
    history = [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{k.store.get(note["id"])["payload"]["text"]}'},
               {"role": "assistant", "content": "Here is your week."}]
    said = "yes, but nudge me on the report"
    line = companion.lines(k, said, history, clock[0], [], "chat")
    check("1.0.19 e2e: the first own turn after the plan Briefing gets the week plan line (clarify with buttons, at most 3 questions), once per turn, 700 characters at most",
          len(line) == 1 and line[0].startswith("[Muse week plan]") and len(line[0]) <= companion.PLAN_MAX and "never typed as text" in line[0]
          and k.store.meta("week_focus")["chat"]["turns"] == 1, line)
    check("1.0.19 e2e: the Briefing text itself holds no id or label", not re.search(r"[0-9a-f]{12,}|commitment:|goal:", k.store.get(note["id"])["payload"]["text"]), k.store.get(note["id"])["payload"]["text"])
    typed = {"ref": "chat:60", "text": said, "machinery": False}
    host.sessions.live_turn = lambda session_id: typed
    handle = lambda action, data, who=MAIN_CALL: ui.handle("muse_manage", {"action": action, "data": data}, who)
    tuesday = (datetime.fromtimestamp(T0, timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%dT18:00:00")
    moved = handle("commitment_update", {"id": bank["id"], "due_at": tuesday})
    check("1.0.19 e2e: moving the slipped reminder is a commitment_update on the same turn", moved["ok"] and moved["result"]["result"] == "updated", moved)
    gift = {"what": "Birthday gift for Anna", "quote": "Thu 09:00", "due_at": (datetime.fromtimestamp(T0, timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT09:00:00"), "kind": "reminder"}
    made = handle("commitment_create", gift)
    row = k.store.get(made["result"]["id"]) if made["ok"] else None
    check("1.0.19 e2e: a clarify choice label settles a new reminder: created, no quote kept, origin week_plan, the time the model offered",
          made["ok"] and made["result"]["result"] == "created" and row["payload"]["quote"] is None and row["payload"]["origin"] == "week_plan"
          and "Thu 09:00" not in json.dumps(row["payload"]) and k.store.meta("week_focus")["chat"]["used"] == 1, made)
    other = handle("commitment_create", {**gift, "what": "Elsewhere"}, {"kind": "user", "session_id": "other"})
    check("1.0.19 e2e: another conversation cannot use the plan's anchor", not other["ok"], other)
    goal = handle("goal_create", {"title": "Plan the synthetic birthday", "criteria": "booked"})
    check("1.0.19 e2e: goal_create works on a clarify choice (it never needed a quote)", goal["ok"] and goal["result"].get("goal_id"), goal)
    cands = k.store.meta("week_focus")["cands"]
    by_number = handle("feedback", {"kind": "focus", "id": "2", "value": "stop"})
    check("1.0.19 e2e: feedback kind=focus takes the number from the line's list", by_number["ok"] and cands[1] not in k.store.meta("week_focus")["refs"], by_number)
    stop = handle("feedback", {"kind": "focus", "id": cands[0].split(":", 1)[1], "value": "stop"})
    check("1.0.19 e2e: feedback kind=focus (a bare id from the line) takes a candidate off the focus; a non-candidate is refused with a teaching error",
          stop["ok"] and cands[0] not in k.store.meta("week_focus")["refs"] and not handle("feedback", {"kind": "focus", "id": "nope", "value": "useful"})["ok"], stop)
    check("1.0.19 e2e: the same in a group or job turn is not possible (user-only writes)",
          all(not handle("feedback", {"kind": "focus", "id": cands[0], "value": "useful"}, {"kind": kind, "session_id": "chat"})["ok"] for kind in ("cron", "automation", "group", "child", "other")), None)
    for _ in range(5):
        companion.lines(k, "and then?", [], clock[0] + 60, [], "chat")
    check("1.0.19 e2e: after 6 turns the line is gone", companion.lines(k, "and then?", [], clock[0] + 61, [], "chat") == []
          and k.store.meta("week_focus")["chat"]["turns"] == 6, k.store.meta("week_focus"))
    later = handle("commitment_create", {**gift, "what": "Seventh thing", "due_at": (datetime.fromtimestamp(T0, timezone.utc) + timedelta(days=8)).strftime("%Y-%m-%dT09:00:00")})
    check("1.0.19 e2e: the label still works on the 6th turn's window", later["ok"], later)
    clock[0] += 3600
    hour = handle("commitment_create", {**gift, "what": "An hour later", "due_at": (datetime.fromtimestamp(T0, timezone.utc) + timedelta(days=9)).strftime("%Y-%m-%dT09:00:00")})
    check("1.0.19 e2e: a clarify label an hour after the last line turn is refused (a bare yes never needed an anchor)", not hour["ok"], hour)
    clock[0] += 17 * 3600
    gone = handle("commitment_create", {**gift, "what": "Too late", "due_at": (datetime.fromtimestamp(T0, timezone.utc) + timedelta(days=9)).strftime("%Y-%m-%dT09:00:00")})
    check("1.0.19 e2e: 18 hours after it was sent the anchor is gone (a choice label is not the user's words again)", not gone["ok"], gone)


def part_v081_schema():
    """v0.8.1: a reminder item answers with the check-in schema; text, blocked and prepared are only for it."""
    props = packets.SCHEMAS["checkin"]["properties"]
    doc = (ROOT / "skills/companion/references/interface.md").read_text(encoding="utf-8")
    check("v081 the checkin result schema takes text (1500), blocked (200) and the patrol's prepared; reminder items use it; still 12 schemas",
          props["text"]["maxLength"] == 1500 and props["blocked"]["maxLength"] == 200 and props["prepared"]["properties"]["send"]
          and packets.KIND_SCHEMA["reminder"] == "checkin" and len(packets.SCHEMAS) == 12 and "reminder: the prepared answer" in doc
          and packets.TYPE_SCHEMAS["checkin"] == ("checkin",) and "text" not in packets.SCHEMAS["patrol"]["properties"]["prepared"]["properties"], None)


def part_v09_prefs(base):
    """v0.9 WP-E: `interactive` and `fence_hq` in the schema and the Dashboard list, the setup presets pass the preference check, and
    chat can turn the HQ fence family off but not on."""
    from hermes_muse.kernel import companion, preferences as preference_file
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, check_preferences
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)
    props = s.MAIN["preferences"][2]["properties"]
    check("v09 interactive (default true) and fence_hq (default false) are boolean preference fields, both editable from the Dashboard, S1 counts unchanged",
          all(props[n]["type"] == "boolean" and n in s.PREFERENCES_UI and s.preferences_fields()[n] == props[n] for n in ("interactive", "fence_hq"))
          and DEFAULT_PREFERENCES["interactive"] is True and DEFAULT_PREFERENCES["fence_hq"] is False
          and len(s.MAIN) == 20 and list(s.JOB_ACTIONS) == ["read", "observe", "submit"], None)
    base_prefs = {**DEFAULT_PREFERENCES}
    ok = []
    from hermes_muse.kernel.common import PACE
    check("v09 the How-chatty presets are the approved table (D39), shared by setup and the Dashboard, and Normal is the shipped defaults",
          PACE == {"Quiet": dict(daily_max=1, min_gap_minutes=240, bundle_max=2, ordinary_per_day=5, time_sensitive_per_day=2, urgent_per_day=1),
                   "Normal": {n: DEFAULT_PREFERENCES[n] for n in ("daily_max", "min_gap_minutes", "bundle_max", "ordinary_per_day", "time_sensitive_per_day", "urgent_per_day")},
                   "Chatty": dict(daily_max=6, min_gap_minutes=60, bundle_max=4, ordinary_per_day=None, time_sensitive_per_day=6, urgent_per_day=3)}
          and companion.SETUP["chatty"] is PACE, PACE)
    for name, changes in {**companion.SETUP["hours"], **companion.SETUP["chatty"]}.items():
        ok.append(bool(check_preferences({**base_prefs, **changes})))
    ok.append(bool(check_preferences({**base_prefs, **{n: True for n in companion.SETUP["helpers"]}, "deliver": "bot-chat"})))
    check("v09 every setup preset and mapped field passes check_preferences (hours, the three chatty presets, the helper switches, deliver)", all(ok), ok)
    wrote = ui.handle("muse_manage", {"action": "preferences", "data": {**companion.SETUP["chatty"]["Quiet"], **companion.SETUP["hours"]["7-22"], "deliver": "bot-chat"}}, MAIN_CALL)
    snap = preference_file.snapshot(k.home)["values"]
    check("v09 one preferences call applies a whole setup answer set", wrote["ok"] and (snap["daily_max"], snap["min_gap_minutes"], snap["start_hour"], snap["end_hour"]) == (1, 240, 7, 22), wrote)
    on = ui.handle("muse_manage", {"action": "preferences", "data": {"fence_hq": True}}, MAIN_CALL)
    check("v09 chat cannot turn the HQ device reads on (permission_denied, naming the field)", not on["ok"] and on["code"] == "permission_denied" and "fence_hq" in on["error"], on)
    preference_file.update(k.home, {"fence_hq": True}, expected_revision=preference_file.snapshot(k.home)["revision"])
    off = ui.handle("muse_manage", {"action": "preferences", "data": {"fence_hq": False}}, MAIN_CALL)
    check("v09 chat can turn them off", off["ok"] and preference_file.snapshot(k.home)["values"]["fence_hq"] is False, off)
    bad = ui.handle("muse_manage", {"action": "preferences", "data": {"fence_hq": "yes", "interactive": "no"}}, MAIN_CALL)
    check("v09 non-boolean values are refused naming the field", not bad["ok"] and bad["code"] == "invalid_argument", bad)
    changes = s.check_preferences_changes({"interactive": False, "fence_hq": True})
    check("v09 the Dashboard check accepts both", changes == {"interactive": False, "fence_hq": True}, changes)


def part_subscriptions_quotes(base):
    """1.0.3: where subscription_create may take its quote from (this turn, or the message offered within 10 minutes), the price
    formats it reads, and what is refused on a forgotten or cancelled row; synthetic data only."""
    from hermes_muse.kernel import companion
    clock = [T0]
    host = Host(lambda: clock[0])
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: clock[0])
    ui = s.Surface(k)
    earlier = host.add("chat", "user", "I pay $9.99 a month for Hulu, renews 2026-11-20", T0 - 100)
    turn = {"ref": "chat:9", "text": "ok go ahead", "machinery": False}
    host.sessions.live_turn = lambda session_id: turn

    def call(action, data):
        return ui.handle("muse_manage", {"action": action, "data": data}, MAIN_CALL)

    hulu = {"name": "Hulu", "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-20", "quote": "I pay $9.99 a month for Hulu"}
    refused = call("subscription_create", hulu)
    check("subs quotes: words from an earlier message that was not offered are refused (data.quote), nothing is written",
          not refused["ok"] and refused["code"] == "invalid_argument" and refused["field"] == "data.quote" and not k.store.query("subscription"), refused)
    k.store.set_meta(companion.SUB_OFFERS, {earlier: {"at": T0 - 60}})
    made = call("subscription_create", hulu)
    check("subs quotes: the same words are accepted once that message was offered a subscription within 10 minutes", made["ok"] and made["result"]["result"] == "created", made)
    clock[0] = T0 + 700
    stale = call("subscription_create", {**hulu, "name": "Hulu Live", "amount": "9.99"})
    check("subs quotes: 10 minutes after the offer the earlier message no longer counts", not stale["ok"] and stale["field"] == "data.quote" and len(k.store.query("subscription")) == 1, stale)
    clock[0] = T0
    turn["text"] = "Spotify costs 12,99 EUR per month and Tidal is $1,299.50 a year, 0 for the trial"
    euro = call("subscription_create", {"name": "Spotify", "amount": "12.99", "currency": "EUR", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-21",
                                         "quote": "Spotify costs 12,99 EUR per month"})
    big = call("subscription_create", {"name": "Tidal", "amount": "1299.50", "interval_count": 1, "interval_unit": "year", "next_date": "2026-11-22", "quote": "Tidal is $1,299.50 a year"})
    wrong = call("subscription_create", {"name": "Tidal2", "amount": "129.95", "interval_count": 1, "interval_unit": "year", "next_date": "2026-11-22", "quote": "Tidal is $1,299.50 a year"})
    check("subs quotes: a decimal comma and thousands commas in the user's words match the stored amount, and a different number is data.amount",
          euro["ok"] and euro["result"]["price"] == "EUR 12.99" and big["ok"] and big["result"]["price"] == "USD 1299.50" and wrong["field"] == "data.amount", [euro, big, wrong])
    sid = made["result"]["id"]
    call("subscription_update", {"id": sid, "state": "cancelled"})
    paused = call("subscription_update", {"id": sid, "state": "paused"})
    cur = call("subscription_update", {"id": sid, "currency": "AED"})
    check("subs quotes: a cancelled row cannot be paused (invalid_argument) and a new currency without an amount names data.amount; a failed update changes nothing",
          paused["code"] == "invalid_argument" and cur["code"] == "invalid_argument" and cur["field"] == "data.amount" and k.store.get(sid)["state"] == "cancelled"
          and k.store.get(sid)["payload"]["currency"] == "USD", [paused, cur])
    call("forget", {"kind": "subscription", "id": sid})
    gone = [call("subscription_update", {"id": sid, "notes": "x"}), call("subscription_update", {"id": sid, "state": "active"}), call("read", {"kind": "subscription", "id": sid})]
    check("subs quotes: a forgotten subscription cannot be edited or reactivated (not_found) and is not listed",
          all(not r["ok"] for r in gone[:2]) and [r["code"] for r in gone[:2]] == ["not_found", "not_found"]
          and sid not in [i["id"] for i in call("read", {"kind": "subscription"})["result"]["items"]], gone)


def part_subscriptions_chat(base):
    """1.0.3 on the model surface: subscription_create/update are the user's own turn only, the quote must be their words and hold
    the price, errors name their field, reads and forgets are the user's, and the summary the model repeats is the kernel's."""
    from hermes_muse.kernel import subscriptions as subs
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)
    turn = {"ref": "chat:7", "text": "I pay $15.99 a month for Netflix, next on 2026-11-15.\n> It costs $99 a month", "machinery": False}
    host.sessions.live_turn = lambda session_id: turn

    def call(action, data, caller=MAIN_CALL):
        return ui.handle("muse_manage", {"action": action, "data": data}, caller)

    body = {"name": "Netflix", "amount": "15.99", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-15",
            "quote": "I pay $15.99 a month for Netflix"}
    callers = {"cron": CRON_CALL, "child": {**MAIN_CALL, "kind": "child"}, "automation": {**MAIN_CALL, "kind": "automation"},
               "group": {**MAIN_CALL, "kind": "group"}, "other": {**MAIN_CALL, "kind": "other"}}
    denied = {n: call("subscription_create", body, who) for n, who in callers.items()}
    denied.update({f"update-{n}": call("subscription_update", {"id": "x", "state": "paused"}, who) for n, who in callers.items()})
    check("subs surface: both actions are writes outside AUTOMATION, permission_denied for cron, child, automation, group and other, and write nothing",
          all(not r["ok"] and r["code"] == "permission_denied" for r in denied.values()) and not k.store.query("subscription")
          and {"subscription_create", "subscription_update"} <= set(s.MAIN) and not {"subscription_create", "subscription_update"} & set(s.AUTOMATION)
          and all(s.MAIN[a][0] == "write" for a in ("subscription_create", "subscription_update")), {n: r.get("code") for n, r in denied.items()})
    made = call("subscription_create", body)
    check("subs surface: the user's own turn creates it and returns the id, the code-made price and next renewal",
          made["ok"] and made["result"]["result"] == "created" and made["result"]["price"] == "USD 15.99" and made["result"]["next"] == "2026-11-15"
          and k.store.get(made["result"]["id"])["payload"]["source"] == "chat", made)
    again = call("subscription_create", {**body, "amount": "15.99"})
    check("subs surface: the same subscription again is existing with its state, not a second row",
          again["ok"] and again["result"]["result"] == "existing" and again["result"]["state"] == "active" and len(k.store.query("subscription")) == 1, again)
    no_quote = call("subscription_create", {k_: v for k_, v in body.items() if k_ != "quote"})
    no_amount = call("subscription_create", {**body, "name": "Other", "amount": "9.99"})
    foreign = call("subscription_create", {**body, "name": "Other", "amount": "99", "quote": "It costs $99 a month"})
    made_up = call("subscription_create", {**body, "name": "Other", "quote": "I never said this $15.99"})
    check("subs surface: a missing quote, a price that is not in the quote, a quoted line and words the user did not write are invalid_argument naming quote or amount",
          no_quote["code"] == "invalid_argument" and no_quote["field"] == "data.quote"
          and no_amount["code"] == "invalid_argument" and no_amount["field"] == "data.amount"
          and foreign["code"] == "invalid_argument" and foreign["field"] == "data.quote"
          and made_up["code"] == "invalid_argument" and made_up["field"] == "data.quote" and len(k.store.query("subscription")) == 1,
          [no_quote, no_amount, foreign, made_up])
    turn["machinery"] = True
    injected = call("subscription_create", {**body, "name": "Other"})
    turn["machinery"] = False
    host.sessions.live_turn = lambda session_id: {"status": "host_error"}
    unreadable = call("subscription_create", {**body, "name": "Other"})
    host.sessions.live_turn = lambda session_id: turn
    check("subs surface: a turn the host injected is permission_denied and an unreadable host is host_unavailable; neither writes",
          injected["code"] == "permission_denied" and unreadable["code"] == "host_unavailable" and len(k.store.query("subscription")) == 1, [injected, unreadable])
    bad = {n: call("subscription_create", {**body, "name": "Bad", **change}) for n, change in
           {"amount": {"amount": "7.77"}, "unit": {"interval_unit": "day"}, "date": {"next_date": "2026-02-30"},
            "currency": {"currency": "usd"}, "card": {"notes": "4111 1111 1111 1111"}, "extra": {"surprise": 1}}.items()}
    check("subs surface: invalid values are invalid_argument with the field named",
          all(r["code"] == "invalid_argument" for r in bad.values()) and bad["amount"]["field"] == "data.amount" and bad["date"]["field"] == "data.next_date" and bad["currency"]["field"] == "data.currency"
          and bad["card"]["field"] == "data.notes" and bad["unit"]["field"] == "data.interval_unit" and bad["extra"]["field"] == "data.surprise", {n: r.get("field") for n, r in bad.items()})
    sid = made["result"]["id"]
    paused = call("subscription_update", {"id": sid, "state": "paused"})
    same = call("subscription_update", {"id": sid, "state": "paused"})
    both = call("subscription_update", {"id": sid, "state": "active", "notes": "x"})
    none = call("subscription_update", {"id": sid})
    check("subs surface: update pauses, the same state again is unchanged, state with other fields or no change at all is refused",
          paused["result"]["result"] == "paused" and k.store.get(sid)["state"] == "paused" and same["result"]["result"] == "unchanged"
          and both["code"] == "invalid_argument" and none["code"] == "invalid_argument", [paused, same, both, none])
    call("subscription_update", {"id": sid, "state": "active"})
    price = call("subscription_update", {"id": sid, "amount": "20.00", "quote": "I pay $15.99 a month for Netflix"})
    note = call("subscription_update", {"id": sid, "notes": "family plan"})
    check("subs surface: a new amount needs a quote that holds it; other edits do not",
          price["code"] == "invalid_argument" and price["field"] == "data.amount" and note["ok"] and k.store.get(sid)["payload"]["notes"] == "family plan"
          and k.store.get(sid)["payload"]["amount_minor"] == 1599, [price, note])
    listed = call("read", {"kind": "subscription"})
    check("subs surface: read(kind=subscription) lists the rows with code-made price and next date, and its summary is the kernel's own",
          listed["ok"] and listed["result"]["summary"] == subs.summary(k, T0) and listed["result"]["items"][0]["price"] == "USD 15.99"
          and listed["result"]["items"][0]["title"] == "Netflix" and call("read", {"kind": "subscription", "id": sid})["result"]["id"] == sid, listed)
    refused = {n: call("read", {"kind": "subscription"}, who) for n, who in callers.items()}
    refused["trace"] = call("read", {"kind": "trace", "id": sid}, CRON_CALL)
    check("subs surface: a job run, child, injected turn, group or other cannot read subscriptions or trace one",
          all(not r["ok"] and r["code"] == "permission_denied" for r in refused.values()), {n: r.get("code") for n, r in refused.items()})
    gone = call("forget", {"kind": "subscription", "id": sid})
    check("subs surface: forget(kind=subscription) scrubs the row and the list no longer shows it",
          gone["ok"] and gone["result"]["result"] == "forgotten" and k.store.get(sid)["payload"]["name"] == ""
          and call("read", {"kind": "subscription"})["result"]["items"] == [], gone)
    prefs = s.MAIN["preferences"][2]["properties"]
    check("subs surface: subscriptions and subscription_currency are Dashboard-editable preference fields; subscriptions defaults to on",
          prefs["subscriptions"]["type"] == "boolean" and "subscriptions" in s.PREFERENCES_UI and "subscription_currency" in s.PREFERENCES_UI
          and k.store is not None and __import__("hermes_muse.kernel.common", fromlist=["x"]).DEFAULT_PREFERENCES["subscriptions"] is True
          and __import__("hermes_muse.kernel.common", fromlist=["x"]).DEFAULT_PREFERENCES["subscription_currency"] == "USD", None)


def part_subscription_discovery(base):
    """1.0.5 on the model surface: the preference, the observe field, and the answer to a mail suggestion that carries no price."""
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {"start_hour": 0, "end_hour": 24}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)
    props = s.MAIN["preferences"][2]["properties"]
    check("discovery surface: subscription_discovery is a boolean preference, on by default, editable from the Dashboard; a non-boolean is refused",
          props["subscription_discovery"]["type"] == "boolean" and "subscription_discovery" in s.PREFERENCES_UI and DEFAULT_PREFERENCES["subscription_discovery"] is True
          and not ui.handle("muse_manage", {"action": "preferences", "data": {"subscription_discovery": "yes"}}, MAIN_CALL)["ok"]
          and ui.handle("muse_manage", {"action": "preferences", "data": {"subscription_discovery": False}}, MAIN_CALL)["ok"]
          and ui.handle("muse_manage", {"action": "preferences", "data": {"subscription_discovery": True}}, MAIN_CALL)["ok"], None)
    check("routines surface: routines is a boolean preference, on by default, editable from the Dashboard and in chat; a non-boolean is refused; the learned hour shows in status",
          props["routines"]["type"] == "boolean" and "routines" in s.PREFERENCES_UI and DEFAULT_PREFERENCES["routines"] is True
          and not ui.handle("muse_manage", {"action": "preferences", "data": {"routines": "yes"}}, MAIN_CALL)["ok"]
          and ui.handle("muse_manage", {"action": "preferences", "data": {"routines": False}}, MAIN_CALL)["ok"]
          and ui.handle("muse_manage", {"action": "preferences", "data": {"routines": True}}, MAIN_CALL)["ok"]
          and ui.handle("muse_manage", {"action": "read", "data": {"kind": "status"}}, MAIN_CALL)["result"]["reminder_hour"] is None, None)
    item = s.JOB_ACTIONS["observe"][2]["properties"]["items"]["items"]["properties"]
    check("discovery surface: the observe item schema carries `subscription` (name, interval_count, interval_unit required) and the reference lists it",
          item["subscription"]["required"] == ["name", "interval_count", "interval_unit"]
          and "event, reply, dated, subscription}" in (ROOT / "skills/companion/references/interface.md").read_text(encoding="utf-8"), None)
    patrol = json.loads(job_output(k, "proactive-watch"))
    check("discovery surface: with the default switches the patrol is asked for the `subscription` field", patrol["context"].get("capture") == ["subscription"], patrol["context"].get("capture"))

    def observe(items, source="mail:work"):
        return ui.handle("muse_job", {"action": "observe", "data": {"packet_id": patrol["id"], "source_id": source, "items": items}}, CRON_CALL)

    bad = observe([{"title": "Receipt", "upstream_id": "a", "ts": T0, "subscription": {"name": "Netflix", "interval_count": 1, "interval_unit": "month", "card": "4111"}}])
    check("discovery surface: an unknown key in the hint is invalid_argument naming it", not bad["ok"] and bad["code"] == "invalid_argument" and "subscription.card" in bad["error"], bad)
    ok = observe([{"title": "Receipt", "upstream_id": "b", "ts": T0, "subscription": {"name": "Netflix", "interval_count": 1, "interval_unit": "month"}}])
    rows = k.store.query("suggestion")
    check("discovery surface: observe by a job run makes the pending suggestion and keeps no hint in the packet",
          ok["ok"] and len(rows) == 1 and rows[0]["payload"]["source"] == "email" and "subscription" not in k.store.get(patrol["id"])["payload"]["observed"][0], [ok, rows])
    cant = ui.handle("muse_manage", {"action": "feedback", "data": {"kind": "suggestion", "id": rows[0]["id"], "value": "useful"}}, MAIN_CALL)
    check("discovery surface: yes without a price is invalid_argument that says to ask for the amount, and the suggestion stays pending",
          not cant["ok"] and cant["code"] == "invalid_argument" and "needs its amount" in cant["error"] and k.store.get(rows[0]["id"])["state"] == "pending", cant)
    no = ui.handle("muse_manage", {"action": "feedback", "data": {"kind": "suggestion", "id": rows[0]["id"], "value": "not_useful"}}, MAIN_CALL)
    check("discovery surface: no dismisses it", no["ok"] and k.store.get(rows[0]["id"])["state"] == "dismissed", no)


def main():
    static()
    why_surface()
    writes_only_in_kernel()
    with tempfile.TemporaryDirectory() as tmp:
        dynamic(Path(tmp) / "a")
        native(Path(tmp) / "b")
        part_v07_scaffold(Path(tmp) / "c")
        part_v07_meetings(Path(tmp) / "d")
        part_v07_drafts(Path(tmp) / "e")
        part_v08_create(Path(tmp) / "f")
        part_v0117_offers(Path(tmp) / "f117")
        part_v0119_plan(Path(tmp) / "f119")
        part_v0119_refs(Path(tmp) / "f119r")
        part_v081_schema()
        part_v09_prefs(Path(tmp) / "g")
        part_subscriptions_chat(Path(tmp) / "h")
        part_subscriptions_quotes(Path(tmp) / "i")
        part_subscription_discovery(Path(tmp) / "j")
        part_subscription_discovery_chat(Path(tmp) / "k")
        part_v0115_chat(Path(tmp) / "l")
        part_v0123_anchor(Path(tmp) / "m")
        part_v0123_files(Path(tmp) / "n")
    print("RESULT", "FAIL " + ",".join(FAILED) if FAILED else "PASS")
    sys.exit(1 if FAILED else 0)


def part_v0123_anchor(base):
    """1.0.23 on the model surface: a reminder the user accepts in chat on a private sensitive appointment pack is private (code-derived from the
    anchoring notice), one on an ordinary pack is not."""
    from hermes_muse.kernel import companion, notifier
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)
    turn = {"ref": "chat:1", "text": "Remind me 1 hour before", "machinery": False}
    host.sessions.live_turn = lambda session_id: turn

    def pack(key, **extra):
        return notifier.draft(k, text="Your 3 PM: leave by 2.", priority="ordinary", title="t", topic=notifier.MEETING_TOPIC, kind="tell", notice_key=key,
                              evidence=["x"], extra={"meeting": "prep", "pack": "meeting", "offers": True, **extra}, now=T0)["id"]

    def accept(nid, ref, what):
        turn["ref"] = ref
        with k.store.atomic():
            k.store.set_meta(companion.BRIEFING_ANCHORS, {nid: {"at": T0 - 60, "session": "chat", "used": 0}})
        got = ui.handle("muse_manage", {"action": "commitment_create", "data": {"what": what, "quote": "Yes", "due_at": "2026-10-29T14:00:00", "kind": "reminder"}}, MAIN_CALL)
        return k.store.get(got["result"]["id"])["payload"] if got["ok"] else got

    plain = accept(pack("meeting:plain"), "chat:1", "Leave for the meeting")
    secret = accept(pack("meeting:secret", private=True, sensitive=True), "chat:2", "Leave for the visit")
    check("1.0.23 anchor: the reminder accepted on a sensitive private pack is private and worded by code; on an ordinary pack it is not",
          secret.get("private") is True and secret["what"] == "Reminder for your appointment" and plain["what"] == "Leave for the meeting" and "private" not in plain and plain["origin"] == secret["origin"] == "briefing", [plain, secret])


def part_v0123_files(base):
    """1.0.23 on the model surface: the prepared file of a private notice is the user's alone (read by id refused, not listed for a job run), an ordinary
    notice's file still reads, and the user reads both."""
    from hermes_muse.kernel import artifacts, notifier
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)
    prepared = {"kind": "brief", "title": "Visit notes", "body": "Bring your ID and insurance card.", "decision_needed": "Anything else to bring?"}

    def make(key, **extra):
        e = artifacts.draft(k, key, prepared, text="Your 3 PM: leave by 2.", priority="ordinary", title="t", topic=notifier.MEETING_TOPIC, evidence=["x"], notice_key=key,
                            extra={"meeting": "prep", **extra}, now=T0)
        return k.store.get(e["id"])["payload"]["artifact"]["path"].rsplit("/", 1)[-1][:-3]

    secret, plain = make("meeting:s", private=True, sensitive=True), make("meeting:p")

    def read(caller, **d):
        return ui.handle("muse_manage", {"action": "read", "data": {"kind": "artifact", **d}}, caller)

    jobs = {"cron": CRON_CALL, "child": {**MAIN_CALL, "kind": "child"}, "automation": {**MAIN_CALL, "kind": "automation"}}
    refused = {n: read(c, id=secret) for n, c in jobs.items()}
    listed = {n: read(c)["result"]["names"] for n, c in jobs.items()}
    check("1.0.23 files: a job run cannot read a private notice's prepared file by id, and the listing leaves it out; an ordinary file is unchanged",
          all(not r["ok"] for r in refused.values()) and all(f"{secret}.md" not in v and f"{plain}.md" in v for v in listed.values())
          and "insurance" in read(CRON_CALL, id=plain)["result"]["body"], [refused, listed])
    mine = read(MAIN_CALL, id=secret)
    check("1.0.23 files: the user reads it, and lists both", mine["ok"] and "insurance" in mine["result"]["body"]
          and {f"{secret}.md", f"{plain}.md"} <= set(read(MAIN_CALL)["result"]["names"]), mine)


def part_v0115_chat(base):
    """1.0.15 on the model surface: a plain `confirm` line (what and when, no id) with `tell_user`, a past or far due is refused with the
    date and now in the error, the same reminder on the same local day returns `duplicate_of`, and an update gets the same checks."""
    host = Host(lambda: T0)
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: T0)
    ui = s.Surface(k)
    turn = {"ref": "chat:1", "text": "Remind me to call the bank", "machinery": False}
    host.sessions.live_turn = lambda session_id: turn

    def call(action, data):
        return ui.handle("muse_manage", {"action": action, "data": data}, MAIN_CALL)

    body = {"what": "Call the bank", "quote": "Remind me to call the bank", "kind": "reminder"}
    made = call("commitment_create", {**body, "due_at": "2026-10-31T14:30:00"})["result"]
    check("1.0.15 X2 create returns a plain confirm line without ids and tells the model to say it; the id stays for the model",
          made["result"] == "created" and made["confirm"] == "Call the bank on Sat 31 Oct at 14:30" and made["id"] not in made["confirm"]
          and "never show ids" in made["tell_user"] and made["id"], made)
    turn["ref"] = "chat:2"
    day_only = call("commitment_create", {**body, "what": "Renew passport", "due_at": "2026-10-30"})["result"]
    check("1.0.15 X2 a date alone is confirmed as a date, with no time", day_only["confirm"] == "Renew passport on Fri 30 Oct", day_only)
    turn["ref"] = "chat:3"
    past = call("commitment_create", {**body, "what": "Book flights", "due_at": "2025-10-29T09:00:00"})
    check("1.0.15 E1 a due in the past is refused, naming the date and now and asking for the right one, and nothing is written",
          not past["ok"] and past["code"] == "invalid_argument" and "2025-10-29 09:00" in past["error"] and "2026-10-29 10:00" in past["error"]
          and "Ask the user" in past["error"] and len(k.store.query("commitment")) == 2, past)
    soon = call("commitment_create", {**body, "what": "Stretch", "due_at": "2026-10-29T09:57:00"})
    far = call("commitment_create", {**body, "what": "Far off", "due_at": "2028-01-01T09:00:00"})
    today = call("commitment_create", {**body, "what": "Water plants", "due_at": "2026-10-29"})
    check("1.0.15 E1 within five minutes of now is allowed, a date alone for today is allowed, more than a year ahead is refused",
          soon["ok"] and today["ok"] and not far["ok"] and "looks wrong" in far["error"], [soon.get("error"), today.get("error"), far.get("error")])
    turn["ref"] = "chat:9"
    twin = call("commitment_create", {**body, "what": "  call THE bank ", "due_at": "2026-10-31T14:30:30"})["result"]
    check("1.0.15 E2 the same reminder (normalized what, same local day, due within a minute) from another message is not created twice: duplicate_of and the existing line",
          twin["result"] == "duplicate" and twin["duplicate_of"] == made["id"] and "Call the bank" in twin["confirm"]
          and len([c for c in k.store.query("commitment") if c["payload"]["what"].lower() == "call the bank"]) == 1, twin)
    turn["ref"] = "chat:11"
    later = call("commitment_create", {**body, "due_at": "2026-10-31T16:00:00"})["result"]
    check("1.0.15 E2 the same words at a different time the same day is another reminder; the duplicate note says how to move or add",
          later["result"] == "created" and "different time or wording" in twin["note"] and "commitment_update" in twin["note"], [later, twin["note"]])
    turn["ref"] = "chat:10"
    other_day = call("commitment_create", {**body, "due_at": "2026-11-02T09:00:00"})["result"]
    check("1.0.15 E2 the same words on another day is a different reminder", other_day["result"] == "created", other_day)
    upd = call("commitment_update", {"id": made["id"], "due_at": "2025-01-01T09:00:00"})
    ok = call("commitment_update", {"id": made["id"], "due_at": "2026-11-05T08:00:00"})["result"]
    check("1.0.15 E1/X2 an update to a past time is refused with the same teaching error; a good one returns the confirm line",
          not upd["ok"] and "Ask the user" in upd["error"] and ok["confirm"] == "Call the bank on Thu 5 Nov at 08:00" and "tell_user" in ok, [upd, ok])
    sub = call("subscription_create", {"name": "Streaming", "amount": "9.99", "interval_count": 1, "interval_unit": "month",
                                         "next_date": "2026-11-15", "quote": "Streaming is 9.99 a month"})
    turn["text"] = "Streaming is 9.99 a month"
    sub = call("subscription_create", {"name": "Streaming", "amount": "9.99", "interval_count": 1, "interval_unit": "month",
                                         "next_date": "2026-11-15", "quote": "Streaming is 9.99 a month"})
    check("1.0.15 X2 a subscription result carries a plain confirm line (name, price, cadence, next date) and tell_user",
          sub["ok"] and "Streaming" in sub["result"]["confirm"] and "every month" in sub["result"]["confirm"]
          and "15 Nov" in sub["result"]["confirm"] and "tell_user" in sub["result"], sub)
    paused = call("subscription_update", {"id": sub["result"]["id"], "state": "paused"})
    turn["ref"] = "chat:12"
    turn["text"] = "Remind me to call the bank"
    next_year = call("commitment_create", {**body, "what": "Renew licence", "due_at": "2027-02-03T10:00:00"})
    check("1.0.15 S4/S5 a subscription that is not active confirms as `<name>: <state>`; a reminder in another year says the year",
          paused["ok"] and paused["result"]["confirm"] == "Streaming: paused"
          and next_year["result"]["confirm"] == "Renew licence on Wed 3 Feb 2027 at 10:00", [paused, next_year])
    own = call("commitment_create", {**body, "quote": "something never said"})
    check("1.0.15 D8 an own-words refusal says to copy, not paraphrase", not own["ok"] and "do not paraphrase" in own["error"], own)
    turn["text"] = "Remind me to call the bank"
    bad = call("commitment_create", {**body, "due_at": "tomorrow"})
    check("1.0.15 D7 a malformed time shows an example", not bad["ok"] and "for example 2026-12-27T09:00" in bad["error"], bad)


def part_subscription_discovery_chat(base):
    """1.0.5 on the model surface, end to end: a renewal mail (mail and himalaya sources) through muse_job observe + submit, the user's yes, and
    the no-price path closed by subscription_create with the user's own words, including a reply that is only a number; who may answer."""
    from hermes_muse.kernel import subscriptions as subs
    clock = [T0]
    host = Host(lambda: clock[0])
    k = Kernel(make_home(base, {"start_hour": 0, "end_hour": 24}), adapter=host, clock=lambda: clock[0])
    ui = s.Surface(k)
    turn = {"ref": "chat:1", "text": "yes", "machinery": False}
    host.sessions.live_turn = lambda session_id: turn
    renews = T0 + 3 * 86400

    def call(action, data, caller=MAIN_CALL):
        return ui.handle("muse_manage", {"action": action, "data": data}, caller)

    def patrol_mail(source, name, uid, **hint):
        pk = json.loads(job_output(k, "proactive-watch"))
        item = {"title": "Go in Default renews soon", "upstream_id": uid, "ts": T0, "subscription": {"name": name, "interval_count": 1, "interval_unit": "month", "on": renews, **hint}}
        seen = ui.handle("muse_job", {"action": "observe", "data": {"packet_id": pk["id"], "source_id": source, "items": [item]}}, CRON_CALL)
        done = ui.handle("muse_job", {"action": "submit", "data": {"packet_id": pk["id"], "results": [{"candidate_ref": r["ref"], "verdict": "skip"} for r in k.store.get(pk["id"])["payload"]["observed"]]}}, CRON_CALL)
        return seen, done

    def pend():
        return k.store.query("suggestion", state="pending")

    # a price in the mail: himalaya source; every non-user caller is refused, the user's yes tracks it
    seen, done = patrol_mail("himalaya:me@example.com", "OpenCode Go", "h1", amount="10.00", currency="USD")
    sid = pend()[0]["id"] if pend() else None
    kinds = {"cron": CRON_CALL, "child": {**MAIN_CALL, "kind": "child"}, "automation": {**MAIN_CALL, "kind": "automation"}, "group": {**MAIN_CALL, "kind": "group"}, "other": {**MAIN_CALL, "kind": "other"}}
    deny = {n: call("feedback", {"kind": "suggestion", "id": sid, "value": "useful"}, who) for n, who in kinds.items()}
    check("discovery chat: observe+submit by a job run on a himalaya source makes one pending suggestion; cron, child, automation, group and other cannot accept it",
          seen["ok"] and done["ok"] and sid and all(not r["ok"] and r["code"] == "permission_denied" for r in deny.values())
          and k.store.get(sid)["state"] == "pending" and not k.store.query("subscription"), [seen, done, {n: r.get("code") for n, r in deny.items()}])
    yes = call("feedback", {"kind": "suggestion", "id": sid, "value": "useful"})
    sub = k.store.query("subscription")
    check("discovery chat: the user's yes tracks it at the mail's price and closes the suggestion",
          yes["ok"] and len(sub) == 1 and sub[0]["payload"]["amount_minor"] == 1000 and sub[0]["payload"]["source"] == "suggestion" and k.store.get(sid)["state"] == "accepted", yes)
    seen2, _ = patrol_mail("mail:me@example.com", "OpenCode Go", "h2")
    check("discovery chat: a second mail for the same name asks nothing", seen2["ok"] and not pend() and len(k.store.query("suggestion")) == 1, None)

    # no price: yes is refused; others cannot save an amount; the user's own words do, and the suggestion closes
    patrol_mail("mail:me@example.com", "Mapbox Pro", "m1", amount="lots", currency="USD")
    mid = pend()[0]["id"]
    turn["text"] = "15"
    early = call("subscription_create", {"name": "Mapbox Pro", "amount": "15", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-01", "quote": "15"})
    check("discovery chat: a bare '15' before any ask for the price was made is refused (no live ask), nothing written",
          not early["ok"] and early["field"] == "data.amount" and len(k.store.query("subscription")) == 1, early)
    k.tick()
    nope = call("feedback", {"kind": "suggestion", "id": mid, "value": "useful"})
    body = {"name": "Mapbox Pro", "amount": "15", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-01", "quote": "15"}
    turn["text"] = "15"
    blocked = {n: call("subscription_create", body, who) for n, who in kinds.items()}
    check("discovery chat: yes without a price is invalid_argument asking for the amount; cron, child, automation, group and other cannot save one",
          not nope["ok"] and nope["code"] == "invalid_argument" and "amount" in nope["error"] and all(not r["ok"] and r["code"] == "permission_denied" for r in blocked.values())
          and k.store.get(mid)["state"] == "pending" and len(k.store.query("subscription")) == 1, [nope, {n: r.get("code") for n, r in blocked.items()}])
    turn["text"] = "15th"
    day = call("subscription_create", {**body, "quote": "15th"})
    turn["text"] = "the 15"
    day2 = call("subscription_create", {**body, "quote": "the 15"})
    turn["text"] = "1.5"
    off = call("subscription_create", {**body, "quote": "1.5"})
    turn["text"] = "15"
    eur = call("subscription_create", {**body, "currency": "EUR"})
    other = call("subscription_create", {**body, "name": "Unrelated Tool"})
    check("discovery chat: a bare number is refused for another currency or for a name the ask is not about", all(not r["ok"] and r["field"] == "data.amount" for r in (eur, other))
          and len(k.store.query("subscription")) == 1, [eur, other])
    check("discovery chat: a day of the month and a number that is not the amount are refused (data.amount) and nothing is written",
          all(not r["ok"] and r["code"] == "invalid_argument" and r["field"] == "data.amount" for r in (day, day2, off)) and len(k.store.query("subscription")) == 1, [day, day2, off])
    made = call("subscription_create", body)
    check("discovery chat: the user's reply '15' as the quote (the whole reply is the amount) saves it and closes the suggestion",
          made["ok"] and made["result"]["price"] == "USD 15.00" and k.store.get(mid)["state"] == "accepted" and k.store.get(mid)["payload"]["subscription_id"] == made["result"]["id"]
          and not pend(), made)
    check("discovery chat: bare-number helper edge cases", subs.bare_number("15", "15") and not subs.bare_number("15 and 16", "15") and not subs.bare_number("15", "150") and not subs.amount_in("15", "15"), None)


def part_v0117_offers(base):
    """1.0.17: accepting an offer of a delivered Briefing works end to end (a reply, a clarify choice label, commitment_create with no quote kept,
    origin briefing, the time the model offered) and only then; without a Briefing a choice label is not the user's words, as before."""
    from datetime import datetime, timedelta, timezone
    from hermes_muse.kernel import companion, notifier
    UTC = timezone.utc
    clock = [T0]
    host = Host(lambda: clock[0])
    base.mkdir()
    k = Kernel(make_home(base, {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None}), adapter=host, clock=lambda: clock[0])
    ui = s.Surface(k)
    typed = {"ref": "chat:50", "text": "ok thanks", "machinery": False}
    host.sessions.live_turn = lambda session_id: typed

    def call(data):
        return ui.handle("muse_manage", {"action": "commitment_create", "data": data}, MAIN_CALL)

    tomorrow = (datetime.fromtimestamp(T0, UTC) + timedelta(days=1)).strftime("%Y-%m-%d")
    body = {"what": "Leave for the standup", "quote": "Remind me at 8", "due_at": f"{tomorrow}T08:00:00", "kind": "reminder"}
    refused = call(body)
    check("1.0.17 accept: with no Briefing a clarify choice label is not the user's words and is refused, as before",
          not refused["ok"] and refused["code"] == "invalid_argument" and not k.store.query("commitment"), refused)
    note = notifier.draft(k, text="Evening check-in:\n- The standup is at 08:30 tomorrow. Want a reminder to leave at 08:00?", topic=notifier.BRIEF_TOPIC, kind="tell",
                          evidence=["briefing:x"], extra={"offers": True}, now=T0)
    for e in notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-1", T0):
        notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, T0)
    clock[0] = T0 + 60
    history = [{"role": "user", "display_kind": "internal_notification", "content": f'[Cronjob "muse-deliver" output — not the user.]\n\n{k.store.get(note["id"])["payload"]["text"]}'},
               {"role": "assistant", "content": "One thing for tomorrow."}]
    line = companion.lines(k, "ok thanks", history, clock[0], [], "chat")
    check("1.0.17 accept: the user's reply to a delivered Briefing with offers gets the clarify line, once", len(line) == 1 and "Not now" in line[0]
          and companion.lines(k, "ok thanks", history, clock[0] + 5, [], "chat") == [], line)
    made = call(body)
    row = k.store.get(made["result"]["id"]) if made["ok"] else None
    due = datetime.fromisoformat(f"{tomorrow}T08:00:00").replace(tzinfo=k.tz()).timestamp()
    check("1.0.17 accept: the clarify choice label accepts it: created, no quote kept, origin briefing, the offered local time, a clean title",
          made["ok"] and made["result"]["result"] == "created" and row["payload"]["quote"] is None and row["payload"]["origin"] == "briefing"
          and row["payload"]["due_at"] == due and row["payload"]["what"] == "Leave for the standup" and "Remind me at 8" not in json.dumps(row["payload"]), made)
    second = call({**body, "what": "Pack the bag", "quote": "Yes", "due_at": f"{tomorrow}T07:30:00"})
    check("1.0.17 accept: a second offer of the same Briefing is its own reminder (a bare yes works too)",
          second["ok"] and second["result"]["result"] == "created" and second["result"]["id"] != made["result"]["id"], second)
    moved = ui.handle("muse_manage", {"action": "commitment_update", "data": {"id": made["result"]["id"], "due_at": f"{tomorrow}T07:45:00"}}, MAIN_CALL)
    check("1.0.17 accept: moving one is a commitment_update on the same reply", moved["ok"] and k.store.get(made["result"]["id"])["payload"]["due_at"] == due - 15 * 60, moved)
    call({**body, "what": "Third thing", "due_at": f"{tomorrow}T09:00:00"})
    fourth = call({**body, "what": "Fourth thing", "due_at": f"{tomorrow}T10:00:00"})
    check("1.0.17 accept: at most three offers per Briefing, then it is the user's own words or nothing", not fourth["ok"], fourth)
    clock[0] = T0 + 60 + companion.OFFER_REPLY + 60
    host.sessions.live_turn = lambda session_id: {"ref": "chat:51", "text": "later", "machinery": False}
    late = call({**body, "what": "Late one"})
    check("1.0.17 accept: the window is 10 minutes", not late["ok"], late)
    taken = companion.lines(k, "ok thanks", history, clock[0], ["[Muse reply buttons] The user is answering a Muse delivery."], "chat")
    check("1.0.17 buttons: the offers line yields when the reply buttons already hold this turn's clarify", taken == [], taken)


def part_v0119_refs(base):
    """S1: a Briefing's offer and the week plan chat anchor to the same notice; their signal refs differ by origin, so the plan's first reminder is not
    mistaken for the Briefing's first (it would come back as `existing`)."""
    from datetime import datetime, timedelta, timezone
    from hermes_muse.kernel import commitments, companion, notifier
    clock = [T0]
    host = Host(lambda: clock[0])
    base.mkdir()
    k = Kernel(make_home(base, {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None}), adapter=host, clock=lambda: clock[0])
    ui = s.Surface(k)
    host.sessions.live_turn = lambda session_id: {"ref": "chat:70", "text": "ok", "machinery": False}
    note = notifier.draft(k, text="Week.", topic=notifier.BRIEF_TOPIC, kind="tell", evidence=["briefing:x"], extra={"offers": True}, now=T0)
    k.store.set_meta("briefing_offers", {note["id"]: {"at": T0, "session": "chat", "used": 0}})
    k.store.set_meta("week_focus", {"week": "x", "cands": ["a"], "refs": [], "at": T0, "chat": {"notice": note["id"], "at": T0, "turns": 1, "session": "chat", "last": T0}})
    day = lambda n: (datetime.fromtimestamp(T0, timezone.utc) + timedelta(days=n)).strftime("%Y-%m-%dT09:00:00")
    made = [ui.handle("muse_manage", {"action": "commitment_create", "data": {"what": f"Thing {n}", "quote": "Yes", "due_at": day(n), "kind": "reminder"}}, MAIN_CALL) for n in range(1, 5)]
    rows = [k.store.get(m["result"]["id"]) for m in made if m["ok"]]
    check("1.0.19 refs: three offers of the Briefing, then the plan chat's first, are four distinct reminders (refs name their origin)",
          len(rows) == 4 and [r["payload"]["origin"] for r in rows] == ["briefing"] * 3 + ["week_plan"] and all(m["result"]["result"] == "created" for m in made)
          and rows[3]["payload"]["signal_ref"].split(":")[-1].startswith("weekplan-"), made)


if __name__ == "__main__":
    main()
