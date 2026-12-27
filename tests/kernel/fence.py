"""Kernel acceptance parts: fence (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_fence(base):
    """K13-T25: Muse's own cron runs may only read; everyone else is untouched."""
    from hermes_muse import fence_rules, install
    from hermes_muse.kernel import common, fence
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    owned_job = {"j-patrol": {"script": "hermes-muse/hermes-muse-proactive-watch.py"},
                 "j-intake": {"script": "hermes-muse/hermes-muse-memory-upkeep.py"},
                 "j-research": {"script": "hermes-muse/hermes-muse-project-research.py"},
                 "j-watch": {"script": "hermes-muse/hermes-muse-watch-abc.py"},
                 "j-feed": {"script": "hermes-muse/hermes-muse-feed-pulse.py"},
                 "j-nightly": {"script": "hermes-muse/hermes-muse-nightly-review.py"},
                 "j-recheck": {"script": "hermes-muse/hermes-muse-deliver-recheck.py"},
                 "j-checkin": {"script": "hermes-muse/hermes-muse-daily-checkin.py"}}
    jobs = [dict(owned_job)]
    host.cron.jobs = lambda: dict(jobs[0])

    def owned_jobs():
        if jobs[0] is None:
            raise OSError("jobs.json unreadable")
        return dict(jobs[0])
    host.cron.owned_jobs = owned_jobs
    host.cron.jobs = lambda: dict(jobs[0] or {})
    host.cron_jobs = {"memory-upkeep": {"id": "j-intake"}}
    host.tool_info = SimpleNamespace(read_only=lambda name: name == "mcp__mail__search")
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: clock[0])
    running = [None]
    hk = hooks.Hooks(k, clock=lambda: clock[0], execution=lambda: running[0])

    def call(tool, job="j-patrol", run="r1", args=None):
        return hk.pre_tool(tool_name=tool, args=args or {}, task_id=f"cron:{job}:{run}", tool_call_id="c1")

    def denied(out):
        return bool(out) and out["action"] == "block"

    writes = ("terminal", "execute_code", "write_file", "patch", "memory", "skill_manage", "cronjob_manage", "delegate_task",
              "browser_exec", "browser_cdp", "computer_use", "send_message", "process_manage", "todo_list", "clarify",
              "manage_connections", "tool_call", "connectors__execute", "mcp__mail__send", "unheard_of_tool")
    check("K13-T25 everything that is not a proven read is denied in a Muse run, unknown names included",
          all(denied(call(t)) for t in writes), [t for t in writes if not denied(call(t, run="r2"))])
    bad_calls = call("tool_call", run="tc1", args={"calls": "{not json"})
    good_calls = call("tool_call", run="tc2", args={"calls": json.dumps({"calls": [{"name": "muse_job", "arguments": {"action": "submit"}}]})})  # never seen live: Hermes unwraps it
    check("v092 a refused tool_call says the inner tool was never reached and how to resend valid JSON, and still gets no access",
          denied(bad_calls) and denied(good_calls) and all("valid JSON" in m["message"] and "never reached" in m["message"] and '"calls":[{"name":"muse_job"' in m["message"]
                                                          for m in (bad_calls, good_calls)), [bad_calls, good_calls])
    reads = ("session_search", "skills_list", "skill_view", "web_search", "web_extract", "tool_search", "tool_describe",
             "mcp__mail__search", "muse_job", "muse_manage")
    check("K13-T25 proven reads and Muse's own tools run", not any(denied(call(t, run="r3")) for t in reads),
          [t for t in reads if denied(call(t, run="r4"))])
    check("K13-T25 file reads are refused: Muse content goes through muse_manage, skills through skill_view",
          all(denied(call(t, run="files")) for t in ("read_file", "search_files")), None)
    web = (("web_search", {"query": "q"}), ("web_extract", {"urls": ["https://example.invalid"]}),
           ("vision_analyze", {"image_url": "https://example.invalid/a.png", "question": "q"}),
           ("video_analyze", {"video_url": "http://example.invalid/a.mp4", "question": "q"}))
    reads_web = [(j, t) for j in ("j-patrol", "j-watch", "j-research", "j-feed", "j-checkin") for t, a in web
                 if denied(call(t, j, "web", a))]
    no_web = [(j, t) for j in ("j-intake", "j-nightly", "j-recheck") for t, a in web if not denied(call(t, j, "noweb", a))]
    check("K13-T25 only research, feed, patrol, watch and check-in runs reach the web", not reads_web and not no_web,
          [reads_web, no_web])
    local = [{}, {"image_url": "/home/u/.ssh/id_rsa.png"}, {"image_url": "file:///etc/passwd"}, {"image_url": "data:x"}]
    check("K13-T25 image and video analysis take a web URL only, never a local file",
          all(denied(call("vision_analyze", run="vis", args=a)) for a in local)
          and denied(call("video_analyze", run="vis", args={"video_url": "clip.mp4"})), None)
    check("K13-T25 a watch is fenced too", denied(call("terminal", "j-watch")), None)
    status = {"command": "remindctl status --json"}
    phone = ("mobile_devices", "mobile_request_result", "mobile_calendar_events", "mobile_reminders_list",
             "mobile_health_summary", "mobile_location", "mobile_contacts_search", "mobile_alarms_list")
    quiet = {"notify_when_ready": False}
    lost = [(j, t) for j in ("j-patrol", "j-watch", "j-checkin") for t in phone if denied(call(t, j, "phone", quiet))]
    opened = [(j, t) for j in ("j-intake", "j-nightly", "j-research", "j-feed", "j-recheck") for t in phone
              if not denied(call(t, j, "nophone"))]
    check("K13-T25 patrol, watch and check-in runs read the phone through Hermes Mobile's read tools, other jobs do not",
          not lost and not opened, [lost, opened])
    phone_writes = ("mobile_calendar_create", "mobile_reminder_create", "mobile_reminder_complete",
                    "mobile_reminder_update", "mobile_health_log", "mobile_alarm_create", "mobile_timer_start",
                    "mobile_alarm_cancel", "mobile_unheard_of")
    slipped = [(j, t) for j in ("j-patrol", "j-watch", "j-checkin") for t in phone_writes
               if not denied(call(t, j, f"w-{t}"))]
    check("K13-T25 every Hermes Mobile write and any unknown mobile tool stay refused", not slipped, slipped)
    spent = [call("mobile_location", run="phonecap", args=quiet) for _ in range(fence.READS)]
    check("K13-T25 phone reads count against the run's read budget",
          spent == [None] * fence.READS and denied(call("mobile_location", run="phonecap", args=quiet))
          and denied(call("session_search", run="phonecap")), None)
    k.store.set_meta("fence_audit", [])  # the refusals above would crowd the capped audit checked further down
    check("K13-T25 a check-in run may run an approved read command and nothing else in the shell",
          call("terminal", "j-checkin", "cmd", status) is None and denied(call("terminal", "j-checkin", "cmd", {"command": "rm -rf x"}))
          and denied(call("terminal", "j-nightly", "cmd", status)) and denied(call("write_file", "j-checkin", "cmd")), None)
    spent = [call("session_search", "j-checkin", "cap") for _ in range(fence.READ_CAP["checkin"])]
    check("K13-T25 a check-in run has 14 reads, other runs the full budget",
          spent == [None] * 14 and denied(call("session_search", "j-checkin", "cap"))
          and call("session_search", "j-checkin", "cap2") is None and fence.READ_CAP["checkin"] < fence.READS, None)
    from hermes_muse.install import JOBS
    every = {f"j-{key}": {"script": f"hermes-muse/hermes-muse-{key}.py"} for key in JOBS}
    jobs[0] = every
    open_jobs = [key for key in JOBS if key != "deliver" and not denied(call("terminal", f"j-{key}", "every"))
                 and not denied(call("write_file", f"j-{key}", "every2"))]
    jobs[0] = dict(owned_job)
    check("K13-T25 every owned job is fenced, so a new job cannot be added open", not open_jobs, open_jobs)
    check("K13-T25 intake may still save to native memory (its job); the upkeep guard still refuses a deletion",
          call("memory", "j-intake", args={"action": "add", "content": "x"}) is None
          and denied(call("memory", "j-intake", args={"action": "remove", "old_text": "x"}))
          and denied(call("skill_manage", "j-intake")) and denied(call("terminal", "j-intake")), None)
    others = [hk.pre_tool(tool_name="terminal", args={}, task_id=t, tool_call_id="c") for t in
              ("", "session-1", "cron:j-users-own:r1", "cron:j-patrol")]
    check("K13-T25 the user's turns and other cron jobs are untouched", others == [None] * 4, others)

    running[0] = SimpleNamespace(job_id="j-patrol", execution_id="e9", job_name="muse-proactive-watch")
    check("K13-T25 the host's cron identity fences a run whatever its task id says",
          denied(hk.pre_tool(tool_name="terminal", args={}, task_id="abc", tool_call_id="c")), None)
    jobs[0] = None
    fresh = hooks.Hooks(k, clock=lambda: clock[0], execution=lambda: running[0])
    check("K13-T25 an unreadable job list does not open a run the host names as Muse's",
          denied(fresh.pre_tool(tool_name="terminal", args={}, task_id="abc", tool_call_id="c")), None)
    running[0] = SimpleNamespace(job_id="j-x", execution_id="e1", job_name="backup")
    check("K13-T25 an unreadable job list leaves someone else's run alone",
          fresh.pre_tool(tool_name="terminal", args={}, task_id="abc", tool_call_id="c") is None, None)
    running[0] = None
    blind = hooks.Hooks(k, clock=lambda: clock[0], execution=lambda: running[0])
    ask = lambda tool, task: blind.pre_tool(tool_name=tool, args={"query": "q"}, task_id=task, tool_call_id="c")
    closed = [t for t in ("terminal", "web_search", "session_search", "skill_view")
              if not denied(ask(t, "cron:j-patrol:blind"))]
    check("K13-T25 a cron run that cannot be identified because the job list is unreadable gets Muse's tools only",
          not closed and ask("muse_job", "cron:j-patrol:blind") is None and ask("terminal", "session-1") is None
          and ask("terminal", "") is None, closed)
    jobs[0] = dict(owned_job)

    def lost():
        raise RuntimeError("no identity")
    thrown = hooks.Hooks(k, clock=lambda: clock[0], execution=lost)
    ask = lambda tool, task: thrown.pre_tool(tool_name=tool, args={}, task_id=task, tool_call_id="c")
    check("K13-T25 identification that throws fails closed for a cron task id, and leaves other calls alone",
          denied(ask("web_search", "cron:j-patrol:lost")) and denied(ask("terminal", "cron:j-patrol:lost"))
          and ask("muse_manage", "cron:j-patrol:lost") is None and ask("terminal", "session-1") is None, None)
    jobs[0], running[0] = dict(owned_job), None

    out = [call("session_search", run="budget") for _ in range(fence.READS)]
    over = call("session_search", run="budget")
    again = hooks.Hooks(k, clock=lambda: clock[0]).pre_tool(tool_name="web_search", args={},
                                                           task_id="cron:j-patrol:budget", tool_call_id="c")
    check("K13-T25 a run has a read budget that another process sees; Muse's tools still answer",
          out == [None] * fence.READS and denied(over) and denied(again) and call("muse_job", run="budget") is None
          and call("session_search", run="next") is None, [over, again])
    check("K13-T25 lookups have their own budget",
          [call("tool_search", run="meta") for _ in range(fence.LOOKUPS)] == [None] * fence.LOOKUPS
          and denied(call("skill_view", run="meta")) and call("session_search", run="meta") is None, None)
    for _ in range(fence.BLOCKS):
        call("terminal", run="loop")
    check("K13-T25 after too many refusals a run gets only Muse's tools",
          denied(call("session_search", run="loop")) and call("muse_job", run="loop") is None, None)

    secret = "rm -rf / token: abcd1234efgh"
    call(secret, run="audit", args={"command": secret})
    call("terminal", run="audit", args={"command": secret})
    call("terminal", run="audit", args={"command": secret})
    rows = k.store.meta("fence_audit")
    mine = [r for r in rows if r["job"] == "patrol" and r["tool"] in ("terminal", "invalid")]
    check("K13-T25 the audit holds job, tool name, reason and count only, one row a day each",
          "abcd1234" not in json.dumps(rows) and len({(r["day"], r["job"], r["tool"], r["reason"]) for r in rows}) == len(rows)
          and any(r["tool"] == "invalid" for r in mine) and any(r["tool"] == "terminal" and r["count"] > 1 for r in mine)
          and all(set(r) == {"day", "job", "tool", "reason", "count", "at"} for r in rows), rows[-4:])
    for n in range(fence.AUDIT_MAX + 20):
        call(f"made_up_{n}", run=f"flood{n}")
    check("K13-T25 the audit is bounded", len(k.store.meta("fence_audit")) == fence.AUDIT_MAX, None)
    k.store.set_meta("fence_audit", [])
    call("send_message", run="keep")
    call("send_message", "j-intake", "keep")
    for n in range(fence.AUDIT_MAX * 3):
        call(f"noise_{n}", run=f"noise{n // 5}")
        sh_noise = call("himalaya", run=f"noise{n // 5}")
    kept = {(r["job"], r["tool"]) for r in k.store.meta("fence_audit")}
    check("K13-T25 many distinct names evict only their own job's rows, and its oldest refusals stay",
          {("patrol", "send_message"), ("intake", "send_message")} <= kept and len(k.store.meta("fence_audit")) <= fence.AUDIT_MAX,
          sorted(kept)[:8])
    health = invariants.fence(k.store, clock[0])
    check("K13-T25 Health shows what was refused in the last day", health["level"] == "low" and health["value"] > 0
          and "patrol" in health["detail"], health)
    clock[0] += 8 * D
    call("terminal", run="later")
    check("K13-T25 audit rows and run counters expire",
          len(k.store.meta("fence_audit")) == 1 and list(k.store.meta("fence_runs")) == ["cron:j-patrol:later"]
          and invariants.fence(k.store, clock[0] + 2 * D)["level"] == "ok", k.store.meta("fence_runs"))

    def broken(*a, **kw):
        raise sqlite3.OperationalError("locked")

    real, fence.spend = fence.spend, broken
    try:
        check("K13-T25 a failing fence denies a read, never a Muse tool",
              denied(call("session_search", run="broke")) and call("muse_job", run="broke") is None, None)
    finally:
        fence.spend = real

    home = str(k.home)
    api = f"python {home}/skills/productivity/google-workspace/scripts/google_api.py"
    gws = f"python3 {home}/skills/productivity/google-workspace/scripts/gws_bridge.py"
    approved = {
        f'{api} gmail search "newer_than:2d in:inbox" --max 50': "google.gmail.search",
        f"{api} gmail get 18c2a": "google.gmail.get",
        f"{api} gmail labels": "google.gmail.labels",
        f"{api} calendar list --calendar work@example.com --start 2026-01-01T00:00:00Z --max 250": "google.calendar.list",
        f"{gws} calendar calendarList list": "google.calendar.calendars",
        f'''{gws} calendar events list --params '{{"calendarId":"a!b","singleEvents":true}}' ''': "google.calendar.events",
        f"{api} contacts list --max 20": "google.contacts.list",
        f'{api} drive search "quarterly report" --raw-query --max 5': "google.drive.search",
        f"{api} drive get abc": "google.drive.get",
        f"{api} sheets get abc 'Sheet1!A1:D10'": "google.sheets.get",
        f"{api} docs get abc --tab t1": "google.docs.get",
        "himalaya account list": "himalaya.account.list",
        "himalaya folder list --account work": "himalaya.folder.list",
        'himalaya envelope list --account work --folder INBOX --page-size 50 --page 2 --output json "after 2026-01-01"':
            "himalaya.envelope.list",
        "himalaya message read --preview --account work 42": "himalaya.message.read",
        "remindctl status": "reminders.status",
        "remindctl list --json": "reminders.list",
        "remindctl show upcoming --list Work --json": "reminders.show",
    }
    got = {c: fence.command({"command": c}, k.home) for c in approved}
    check("K13-T25 every approved read command matches its entry", got == approved
          and sorted(approved.values()) == sorted(fence.COMMANDS), {c: n for c, n in got.items() if n != approved[c]})
    bad = [
        "himalaya account list; rm -rf /", "himalaya account list && id", "himalaya account list | sh",
        "himalaya account list > /tmp/x", "himalaya account list < /etc/passwd", "himalaya account list &",
        "himalaya account list\nid", "himalaya account list $(id)", "himalaya account list `id`", "(himalaya account list)",
        'himalaya account list "$(id)"', 'himalaya envelope list --account "`id`"', 'himalaya envelope list "a\\" ; id"',
        "RUST_LOG=trace himalaya account list", "himalaya envelope list *", "himalaya envelope list ~/x",
        "himalaya envelope list {a,b}", "himalaya envelope list a#b ?", "himalaya envelope list 'x'y",
        "/tmp/himalaya account list", "himalaya --config /tmp/c.toml account list",
        "himalaya account list --config /tmp/c.toml", "himalaya account configure", "himalaya message read 42",
        "himalaya message read --account work 42", "himalaya message read --preview --account work",
        "himalaya message read --preview 42 --raw", "himalaya message delete 42", "himalaya message send x",
        "himalaya message move Archive 42", "himalaya flag add 42 --flag seen", "himalaya attachment download 42",
        "himalaya envelope list --output /tmp/x", "himalaya envelope list --account=work", "himalaya envelope list --account",
        "himalaya template send", "remindctl add milk", "remindctl complete 1", "remindctl delete 1 --force",
        "remindctl edit 1", "remindctl list Work --delete", "remindctl list Work --create", 'remindctl list Work "--delete"',
        "remindctl list Work -d", "remindctl authorize", "remindctl show all extra",
        f"{api} gmail send --to a@example.com --subject s --body b", f"{api} gmail reply 1 --body b",
        f"{api} gmail modify 1 --remove-labels UNREAD", f"{api} calendar create --summary s", f"{api} calendar delete e",
        f"{api} drive download abc --output /tmp/x", f"{api} drive upload /etc/passwd", f"{api} drive share abc",
        f"{api} sheets update abc A1 --values x", f"{api} docs append abc --text t", f"{api} gmail search -from:x",
        f"{gws} gmail users messages send", f"{gws} calendar events list", f"{gws} calendar events list --params @f",
        f"{gws} calendar events list --params '[1]'", f"{gws} calendar events list --params '{{}}' --output x",
        f"{gws} calendar events delete --params '{{}}'", "python /tmp/google_api.py gmail labels",
        f"python {home}/skills/productivity/google-workspace/scripts/setup.py --check",
        f"python -c 'x' {home}", "python ${HERMES_HOME:-$HOME/.hermes}/skills/x.py gmail labels", "$GAPI gmail labels",
        "ls", "", "   ",
    ]
    slipped = [c for c in bad if fence.command({"command": c}, k.home) is not None]
    check("K13-T25 anything but one plain approved command is refused", not slipped, slipped)
    twice = ["himalaya envelope list --account work --account other", "himalaya message read --preview --preview 42",
             "remindctl status --json --json", f"{api} gmail search q --max 5 --max 500",
             "himalaya envelope list --page-size '٥'", "himalaya envelope list --page '２'"]
    slipped = [c for c in twice if fence.command({"command": c}, k.home) is not None]
    check("K13-T25 a repeated flag or a non-ASCII digit refuses the command", not slipped, slipped)
    plain = {"command": "himalaya account list"}
    check("K13-T25 only a plain foreground call is matched; defaults a model fills in are fine",
          fence.command({**plain, "timeout": 30, "background": False, "pty": False, "notify": [], "heartbeat": 0,
                         "workdir": "", "persist_on_release": False}, k.home) == "himalaya.account.list"
          and not any(fence.command({**plain, **extra}, k.home) for extra in (
              {"background": True}, {"pty": True}, {"notify": True}, {"workdir": "/tmp"}, {"heartbeat": 60},
              {"persist_on_release": True}, {"something_new": "x"}))
          and fence.command({"command": ["himalaya"]}, k.home) is None and fence.command(None, k.home) is None, None)

    sh = lambda command, job="j-patrol", run="cmd": call("terminal", job, run, {"command": command})
    check("K13-T25 patrol and watch runs may run an approved command; other jobs may not",
          sh("himalaya account list") is None and sh("remindctl status", "j-watch") is None
          and denied(sh("himalaya account list", "j-intake")) and denied(sh("himalaya account list", "j-research"))
          and denied(call("execute_code", run="cmd", args={"command": "himalaya account list"})), None)
    out = sh("himalaya message send secret-body-x", run="cmd-no")
    check("K13-T25 a refused command is told what does run, without its own arguments or the profile's path",
          denied(out) and "himalaya account list" in out["message"] and "message read --preview" in out["message"]
          and "<profile home>/skills/productivity/google-workspace/scripts/google_api.py" in out["message"] and home not in out["message"]
          and "secret-body-x" not in out["message"], out)
    sh('himalaya envelope list --account secretacct "after 2026-01-01"')
    rows = k.store.meta("fence_audit")
    mine = [r for r in rows if r["reason"] == "allowed"]
    check("K13-T25 the audit names the entry that matched, never the arguments",
          {"terminal:himalaya.envelope.list", "terminal:reminders.status"} <= {r["tool"] for r in mine}
          and "secretacct" not in json.dumps(rows) and "2026-01-01" not in json.dumps([r["tool"] for r in rows]), mine)
    health = invariants.fence(k.store, clock[0])
    check("K13-T25 Health shows the matched entry", "terminal:himalaya.envelope.list" in health["detail"]
          and "secretacct" not in health["detail"], health)
    k.store.set_meta("fence_audit", mine)
    quiet = invariants.fence(k.store, clock[0])
    check("K13-T25 approved commands alone raise no Health item", quiet["level"] == "ok" and quiet["value"] == 0, quiet)

    pref = Path(home) / "muse" / "PROACTIVE_PREFERENCES.md"
    before = pref.read_text(encoding="utf-8")
    narrow = lambda value: pref.write_text("<!-- hermes-muse " + json.dumps({"fence_allow": value}) + " -->\n", encoding="utf-8")
    narrow(["reminders.status"])
    check("K13-T25 fence_allow keeps only the listed entries",
          sh("remindctl status", run="n") is None and denied(sh("himalaya account list", run="n")), None)
    narrow([])
    check("K13-T25 an empty fence_allow keeps none", denied(sh("remindctl status", run="n")), None)
    narrow(["terminal", "himalaya message send", "*"])
    check("K13-T25 fence_allow cannot widen the list",
          denied(sh("himalaya message send x", run="n")) and denied(sh("ls", run="n")), None)
    mine_entry = {"name": "mail.count", "program": ["/usr/local/bin/mailtool", "inbox", "count"], "min_args": 0, "max_args": 1,
                  "flags": {"--limit": "number", "--account": "text"}, "required_flags": ["--account"], "jobs": ["patrol"]}

    def write(**prefs):
        pref.write_text("<!-- hermes-muse " + json.dumps(prefs) + " -->\n", encoding="utf-8")
    narrow("all")
    check("K13-T25b unreadable preferences fail closed: no shell command at all, web jobs keep their defaults",
          denied(sh("remindctl status", run="n")) and denied(sh("ls", run="n"))
          and fence.refuse(k, "feed", "web_search", "n", clock[0], {"query": "x"}) is None
          and invariants.fence_commands(k.home)["level"] == "medium"
          and "no shell command" in invariants.fence_commands(k.home)["detail"] + invariants.fence_commands(k.home)["fix"], None)
    write(fence_commands=[{**mine_entry, "program": ["bash", "-c"]}], fence_allow=[])
    check("K13-T25b an invalid user entry turns every command off, and Health says so",
          denied(sh("remindctl status", run="n")) and denied(sh("/usr/local/bin/mailtool inbox count --account a", run="n"))
          and invariants.fence_commands(k.home)["level"] == "medium"
          and "fence_commands[0].program" in invariants.fence_commands(k.home)["detail"], invariants.fence_commands(k.home))
    write(fence_commands=[mine_entry])
    ok = "/usr/local/bin/mailtool inbox count --account work --limit 5 3"
    check("K13-T25b an enabled user entry runs in its jobs only, every other job is refused",
          sh(ok, run="u1") is None and denied(sh(ok, "j-watch", "u1")) and denied(sh(ok, "j-intake", "u1"))
          and denied(sh(ok, "j-research", "u1")), None)
    slipped = [c for c in ("/usr/local/bin/mailtool inbox count", "/usr/local/bin/mailtool inbox count --account a --account b", "/usr/local/bin/mailtool inbox count --account a x y",
                           "/usr/local/bin/mailtool inbox count --account a --limit '٥'", "/usr/local/bin/mailtool inbox count --account a --offset 1",
                           "/usr/local/bin/mailtool inbox count --account a | sh", "/usr/local/bin/mailtool inbox count --account a; id",
                           "/usr/local/bin/mailtool inbox count --account $(id)", "/usr/local/bin/mailtool inbox count --account a > /tmp/x",
                           "/usr/local/bin/mailtool inbox send --account a", "/usr/local/bin/mailtool inbox --account a", "/usr/local/bin/mailtool inbox count --account")
               if not denied(sh(c, run="u2"))]
    check("K13-T25b a user entry is matched with the built-in rules: one command, declared flags once, ASCII numbers, required flags",
          not slipped, slipped)
    rows = [r for r in k.store.meta("fence_audit") if r["reason"] == "allowed"]
    check("K13-T25b the audit names the user entry, never its arguments", "terminal:mail.count" in {r["tool"] for r in rows}
          and "work" not in json.dumps(rows), rows)
    listed = sh("ls", run="u3")["message"]
    check("K13-T25b the refusal lists the user entry for its job only",
          "mailtool inbox count --account" in listed and "/usr/local/bin" not in listed and "mailtool" not in sh("ls", "j-watch", "u3")["message"], listed)
    health = invariants.fence_commands(k.home)
    check("K13-T25b Health lists a user entry by name and job, never its arguments",
          health["level"] == "low" and "mail.count (patrol)" in health["detail"] and "/usr/local/bin/mailtool" not in health["detail"], health)
    write(fence_commands=[{**mine_entry, "enabled": False}])
    check("K13-T25b a disabled entry does not run and is not listed", denied(sh(ok, run="u4"))
          and invariants.fence_commands(k.home)["level"] == "ok", None)
    long_name = "a" * 64
    write(fence_commands=[{**mine_entry, "name": long_name}])
    sh(ok, run="u5")
    check("K13-T25b a 64-character entry name is audited under its own name",
          f"terminal:{long_name}" in {r["tool"] for r in k.store.meta("fence_audit")}, None)
    write(fence_commands=[mine_entry], fence_allow=[])
    check("K13-T25b fence_allow switches only built-ins off", denied(sh("remindctl status", run="u6")) and sh(ok, run="u6") is None, None)
    write(fence_jobs={"reminders.status": ["watch"], "himalaya.account.list": []})
    check("K13-T25b a built-in's jobs can be changed",
          denied(sh("remindctl status", run="u7")) and sh("remindctl status", "j-watch", "u7") is None
          and denied(sh("himalaya account list", run="u7")) and denied(sh("himalaya account list", "j-watch", "u7"))
          and sh("remindctl list", run="u7") is None, None)
    write(fence_web_jobs=["intake"])
    check("K13-T25b the jobs that may use the web are a preference",
          call("web_search", "j-intake", "w1", {"query": "q"}) is None and denied(call("web_search", "j-patrol", "w1", {"query": "q"}))
          and denied(call("web_search", "j-research", "w1", {"query": "q"})), None)
    write()
    check("K13-T25b the defaults keep research, feed, patrol and watch on the web",
          all(call("web_search", j, "w2", {"query": "q"}) is None for j in ("j-research", "j-feed", "j-patrol", "j-watch"))
          and denied(call("web_search", "j-intake", "w2", {"query": "q"})), None)
    bad_entries = {
        "shell": {"program": ["/bin/bash", "x"]}, "env": {"program": ["/usr/bin/env", "x"]}, "sudo": {"program": ["/usr/bin/sudo", "x"]},
        "inline code": {"program": ["/usr/bin/python3", "-c", "x"]}, "interpreter without a script": {"program": ["/usr/bin/node", "x"]},
        "bare program name": {"program": ["mailtool", "inbox"]}, "shell in capitals": {"program": ["/bin/BASH", "x"]},
        "interpreter in capitals": {"program": ["/usr/bin/Rscript", "x"]}, "pypy": {"program": ["/usr/bin/pypy3", "-m", "x"]},
        "java": {"program": ["/usr/bin/java", "x"]}, "uvx": {"program": ["/usr/local/bin/uvx", "x"]}, "rbash": {"program": ["/bin/rbash"]},
        "reader": {"program": ["/bin/cat"]}, "transfer tool": {"program": ["/usr/bin/curl", "x"]}, "database shell": {"program": ["/usr/bin/sqlite3"]},
        "new write verb": {"program": ["/usr/local/bin/mailtool", "inbox", "trash"]}, "purge": {"program": ["/usr/local/bin/mailtool", "purge"]},
        "code flag": {"flags": {"-c": "text"}}, "eval flag": {"flags": {"--eval": "text"}}, "output flag": {"flags": {"--output": "text"}},
        "short output flag": {"flags": {"-o": "text"}}, "script flag": {"flags": {"--Script": "text"}},
        "write verb": {"program": ["/usr/local/bin/mailtool", "inbox", "delete"]}, "write verb in a path": {"program": ["/usr/bin/rm"]},
        "write flag": {"flags": {"--send": "none"}}, "relative path": {"program": ["bin/x"]}, "traversal": {"program": ["/a/../b"]},
        "metacharacter": {"program": ["/x;id"]}, "quote": {"program": ["/x'y"]}, "assignment": {"program": ["A=1"]},
        "non-ASCII": {"program": ["/h\u00e9"]}, "bad name": {"name": "Bad Name"}, "bad flag": {"flags": {"max": "none"}},
        "bad flag kind": {"flags": {"--max": "float"}}, "undeclared required flag": {"required_flags": ["--nope"]},
        "args over 20": {"max_args": 21}, "min over max": {"min_args": 2, "max_args": 1}, "bool as number": {"max_args": True},
        "unknown job": {"jobs": ["nope"]}, "unknown key": {"shell": True}, "not an object": "x",
    }
    got = {}
    for name, change in bad_entries.items():
        entry = change if isinstance(change, str) else {**mine_entry, **change}
        try:
            common.check_preferences({**common.DEFAULT_PREFERENCES, "fence_commands": [entry]})
            got[name] = None
        except ValueError as exc:
            got[name] = str(exc)
    check("K13-T25b the preference check refuses every unsafe or malformed entry and names the field",
          all(v and "fence_commands[0]" in v for v in got.values()), {n: v for n, v in got.items() if not v or "fence_commands[0]" not in v})
    unknown = {}
    for field, value in (("fence_allow", ["nope"]), ("fence_jobs", {"nope": ["patrol"]})):
        try:
            common.check_preferences({**common.DEFAULT_PREFERENCES, field: value})
            unknown[field] = None
        except ValueError as exc:
            unknown[field] = str(exc)
    check("K13-T25c fence_allow names and fence_jobs keys must be built-in commands", all(v and f in v for f, v in unknown.items()), unknown)
    dupes = [mine_entry, {**mine_entry, "program": ["/usr/bin/other"]}]
    try:
        common.check_preferences({**common.DEFAULT_PREFERENCES, "fence_commands": dupes})
        dup = None
    except ValueError as exc:
        dup = str(exc)
    check("K13-T25b entry names are unique", dup and "fence_commands[1].name" in dup, dup)
    check("K13-T25b the job names are exactly the owned jobs plus watch",
          set(fence_rules.JOBS) == {job for job, _, _ in install.JOBS.values()} - {"deliver"} | {"watch"}, None)
    pref.write_text(before, encoding="utf-8")
    return k




def part_fence_switch(base):
    """The fence's On/Off switch and the user's read tools (owner decision on D17)."""
    from hermes_muse.kernel import fence
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    owned = {"j-patrol": {"script": "hermes-muse/hermes-muse-proactive-watch.py"},
             "j-watch": {"script": "hermes-muse/hermes-muse-watch-abc.py"},
             "j-nightly": {"script": "hermes-muse/hermes-muse-nightly-review.py"}}
    host.cron.jobs = host.cron.owned_jobs = lambda: dict(owned)
    host.tool_info = SimpleNamespace(read_only=lambda name: False)
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: clock[0])
    hk = hooks.Hooks(k, clock=lambda: clock[0], execution=lambda: None)
    pref = Path(k.home) / "muse" / "PROACTIVE_PREFERENCES.md"

    def write(raw):
        pref.write_text("<!-- hermes-muse " + (raw if isinstance(raw, str) else json.dumps(raw)) + " -->\n", encoding="utf-8")

    def refusal(tool, job="j-patrol", run="r1", args=None):
        return hk.pre_tool(tool_name=tool, args=args or {}, task_id=f"cron:{job}:{run}", tool_call_id="c")

    def denied(tool, job="j-patrol", run="r1", args=None):
        out = refusal(tool, job, run, args)
        return bool(out) and out["action"] == "block"
    quiet = {"notify_when_ready": False}

    write({"fence": False})
    check("fence off: Muse job runs are not fenced at all",
          not any(denied(t, j, "off") for t in ("terminal", "write_file", "send_message", "mcp_x_delete") for j in ("j-patrol", "j-nightly"))
          and not k.store.meta("fence_audit") and not k.store.meta("fence_runs"), k.store.meta("fence_audit"))
    write({"fence": True})
    check("fence on again refuses", denied("terminal", run="on"), None)
    for raw in ('{"fence": false', {"fence": "no"}, {"fence": False, "start_hour": 99},
                {"fence": False, "fence_tools": [{"name": "terminal_read"}]}):
        write(raw)
        if not denied("terminal", run="closed"):
            check("invalid or unreadable preferences keep the fence on", False, raw)
    mine = {"name": "mcp_notes_search", "jobs": ["patrol"]}
    write({"fence_tools": [mine]})
    check("a user tool runs in its jobs only; unknown names stay refused",
          not denied("mcp_notes_search", run="t1") and denied("mcp_notes_search", "j-watch", "t1")
          and denied("mcp_notes_search", "j-nightly", "t1") and denied("mcp_notes_list", run="t1"), None)
    write({"fence_tools": [{"name": "mcp_notes_search"}]})
    check("a user tool without jobs gets patrol, watch and checkin",
          not denied("mcp_notes_search", "j-watch", "t2") and denied("mcp_notes_search", "j-nightly", "t2"), None)
    spent = [denied("mcp_notes_search", run="cap") for _ in range(fence.READS)]
    check("a user tool counts as a read against the run budget", not any(spent) and denied("mcp_notes_search", run="cap")
          and denied("session_search", run="cap"), None)
    write({"fence_allow": [n for n in fence.BUILTINS if n != "mobile_location"], "fence_jobs": {"mobile_contacts_search": ["nightly"]}})
    check("built-in phone tools are ticked off and given jobs like built-in commands",
          denied("mobile_location", run="p1", args=quiet) and not denied("mobile_calendar_events", run="p1", args=quiet)
          and denied("mobile_contacts_search", run="p1", args=quiet) and not denied("mobile_contacts_search", "j-nightly", "p1", quiet), None)
    write({"fence_allow": []})
    check("an empty fence_allow keeps no phone tool either", denied("mobile_calendar_events", run="p2", args=quiet), None)
    write({"fence_tools": [{"name": "mobile_notes_list"}]})
    k.store.set_meta("fence_audit", [])
    asked = {t: [denied(t, run="nwr", args=a) for a in ({}, {"notify_when_ready": True}, {"notify_when_ready": "false"}, quiet)]
             for t in ("mobile_calendar_events", "mobile_location", "mobile_notes_list")}
    told = refusal("mobile_reminders_list", run="nwr", args={"days": 3})["message"]
    rows = k.store.meta("fence_audit")
    check("a phone read runs only with notify_when_ready false (built-in or user-added mobile_ tool), so no follow-up run "
          "escapes the fence; the refusal says how, and the audit keeps names only",
          all(v == [True, True, True, False] for v in asked.values())
          and not denied("mobile_devices", run="nwr") and not denied("mobile_request_result", run="nwr", args={"request_id": "x"})
          and "notify_when_ready" in told and "mobile_request_result" in told
          and {r["reason"] for r in rows} == {"phone_follow_up"} and "days" not in json.dumps(rows) and "true" not in json.dumps(rows).lower(),
          [asked, told, rows])
    bad = {"write verb": "mcp_notes_delete", "log": "mobile_health_log", "start": "mobile_timer_start",
           "complete": "mobile_reminder_complete", "camelCase write": "createIssue", "shell family": "terminal",
           "code": "execute_code", "file": "read_file", "patch": "patch", "memory": "memory", "cron": "cronjob_list",
           "delegate": "delegate_task", "browser": "browser_snapshot", "message": "send_message", "web": "web_search",
           "muse": "muse_job", "too long": "a" * 129, "space": "a b", "built-in again": "mobile_location"}
    got = {}
    for label, name in bad.items():
        try:
            common.check_preferences({**common.DEFAULT_PREFERENCES, "fence_tools": [{"name": name}]})
            got[label] = None
        except ValueError as exc:
            got[label] = str(exc)
    check("write-looking, refused-family, malformed and built-in names are refused and the field named",
          all(v and "fence_tools[0]" in v for v in got.values()), {n: v for n, v in got.items() if not v or "fence_tools[0]" not in v})
    for value in ({"name": "mcp_a_get", "jobs": ["nope"]}, {"name": "mcp_a_get", "extra": 1}):
        try:
            common.check_preferences({**common.DEFAULT_PREFERENCES, "fence_tools": [value]})
            check("an unknown job or field in a user tool is refused", False, value)
        except ValueError:
            pass
    check("older preference files without the new keys stay valid and fenced", common.check_preferences(dict(common.DEFAULT_PREFERENCES))["fence"] is True
          and fence.settings(make_home(base / "old", {}))["fence_tools"] == [], None)
    # R20: required arguments, domain words, the refused-recently list; the old rules stay as they were
    from hermes_muse import fence_rules
    flag = {"notify_when_ready": False}
    k.store.set_meta("fence_audit", [])
    app = {"name": "hq_phone_status", "jobs": ["patrol"], "args": {"device": "main", "limit": 3, "live": False}}
    write({"fence_tools": [app]})
    full = {"device": "main", "limit": 3, "live": False}
    got = {"match": denied("hq_phone_status", run="a1", args=full),
           "extra args": denied("hq_phone_status", run="a1", args={**full, "q": "x"}),
           "mismatch": denied("hq_phone_status", run="a1", args={**full, "device": "other"}),
           "type differs": denied("hq_phone_status", run="a1", args={**full, "live": 0}),
           "number as bool": denied("hq_phone_status", run="a1", args={**full, "limit": True}),
           "missing": denied("hq_phone_status", run="a1", args={"device": "main"}),
           "no args": denied("hq_phone_status", run="a1")}
    told = refusal("hq_phone_status", run="a1", args={"device": "main"})["message"]
    rows = k.store.meta("fence_audit")
    check("R20a a tool with required args runs only when every one matches exactly; the refusal names them; the audit keeps no values",
          got == {"match": False, "extra args": False, "mismatch": True, "type differs": True, "number as bool": True,
                  "missing": True, "no args": True}
          and 'limit=3' in told and 'live=false' in told and 'device' not in told
          and {r["reason"] for r in rows if r["tool"] == "hq_phone_status"} == {"tool_args"} and "main" not in json.dumps(rows), [got, told, rows])
    write({"fence_tools": [{"name": "mobile_notes_list", "args": {"folder": "x"}}]})
    check("R20a a mobile_ tool with args still gets phone_follow_up first, then its own args",
          refusal("mobile_notes_list", run="a2", args={"folder": "x"})["message"].count("notify_when_ready") >= 1
          and not denied("mobile_notes_list", run="a2", args={"folder": "x", **flag})
          and "folder" in refusal("mobile_notes_list", run="a2", args=flag)["message"], None)
    for bad in ({"a b": 1}, {"x": [1]}, {"x": {"y": 1}}, {"x": "a" * 201}, {str(n): 1 for n in range(6)}, [], "x"):
        try:
            common.check_preferences({**common.DEFAULT_PREFERENCES, "fence_tools": [{"name": "mcp_a_get", "args": bad}]})
            check("R20a malformed args are refused", False, bad)
        except ValueError as exc:
            check("R20a malformed args are refused and named", "fence_tools[0].args" in str(exc), str(exc))
    old = {"fence_tools": [{"name": "mcp_a_get", "jobs": ["patrol"], "args": {"k": 1, "j": "v"}}]}
    ch = lambda tools: fence_rules.widens(old, {"fence_tools": tools}, fence.BUILTINS)
    base_t = old["fence_tools"][0]
    check("R20a adding a required arg narrows; removing or changing one widens (Dashboard only)",
          ch([{**base_t, "args": {"k": 1, "j": "v", "n": True}}]) is None and ch([base_t]) is None and ch([]) is None
          and ch([{**base_t, "args": {"k": 1}}]) == "fence_tools" and ch([{k_: v for k_, v in base_t.items() if k_ != "args"}]) == "fence_tools"
          and ch([{**base_t, "args": {"k": True, "j": "v"}}]) == "fence_tools" and ch([{**base_t, "args": {"k": 2, "j": "v"}}]) == "fence_tools"
          and ch([{**base_t, "jobs": ["patrol", "watch"]}]) == "fence_tools" and ch([{"name": "mcp_new_get"}]) == "fence_tools", None)
    for name in ("send_message", "createIssue", "mcp_todo_delete", "list_messages_update", "terminal", "read_file", "web_fetch",
                 "browser_x", "muse_x", "skill_run", "vision_x", "video_x", "image_x", "cron_x", "memory_x", "execute_code", "clarify"):
        check(f"R20b {name} stays refused", fence_rules.tool({"name": name}) is not None, name)
    domain = ("hq_messages_list", "mcp_todo_list", "conduit_connector_status", "app_connections_get", "readMessages", "mcp_message_get",
              "messages_list", "todo_search", "connector_status", "listMessages", "hq_todo_get")
    check("R20b a domain word with a read word and no action word is accepted", all(fence_rules.tool({"name": n}) is None for n in domain),
          {n: fence_rules.tool({"name": n}) for n in domain})
    acting = ("connector_invoke", "connector_trigger", "messages_respond", "message_broadcast", "todo_done", "todo_close",
              "connection_authorize", "messages", "todo_list_done", "connector_get_invoke", "SMSReply", "TODOAdd", "message_send2",
              "messages_list_and_reply", "connector_status_refresh", "todo_get_reopen", "connection_open", "messages_dm", "message_react_get")
    check("R20b a domain-word name must read and carry no action word: invoke, trigger, respond, done, close, authorize... are refused, "
          "with the explanation",
          all(fence_rules.tool({"name": n}) and fence_rules.tool({"name": n})[0] == "name" for n in acting)
          and "must be a read (list, get, search" in fence_rules.tool({"name": "connector_invoke"})[1], {n: fence_rules.tool({"name": n}) for n in acting if not fence_rules.tool({"name": n})})
    check("R20b names are split on camelCase, runs of capitals and digits; names without a domain word are judged as before",
          fence_rules.tool_words("SMSReply") == ["sms", "reply"] and fence_rules.tool_words("TODOAdd") == ["todo", "add"]
          and fence_rules.tool_words("send2") == ["send", "2"] and fence_rules.tool({"name": "send2"})
          and fence_rules.tool({"name": "SMSDelete"}) and fence_rules.tool({"name": "mcp_notes_search"}) is None
          and all(fence_rules.tool({"name": n}) is None for n in ("mcp_notes_check", "mcp_notes_open", "mobile_notes_list", "mcp_v2_get", "getCalendarEvents")), None)
    write({"fence_tools": [{"name": "hq_messages_list"}]})
    check("R20b an accepted domain-word tool runs", not denied("hq_messages_list", run="d1"), None)
    write({})
    for tool in ("hq_messages_list", "hq_phone_status", "send_message", "terminal", "image_x", "mobile_location"):
        denied(tool, run="rr")
    denied("terminal", run="rr2", args={"command": "ls"})
    rows = k.store.meta("fence_audit")
    k.store.set_meta("fence_audit", [*rows, {"day": "2026-01-01", "job": "patrol", "tool": "old_app_read", "reason": "not_read_only", "count": 4, "at": clock[0] - 8 * 86400},
                                      {"day": "2026-01-01", "job": "patrol", "tool": "app_budget_read", "reason": "budget", "count": 4, "at": clock[0]}])
    listed = fence.refused(k.store.meta("fence_audit"), fence.settings(k.home), clock[0])
    check("R20c the refused-recently list has only names that could be allowed, from the last 7 days, not_read_only, names only",
          [r["name"] for r in listed] == ["hq_messages_list", "hq_phone_status"] and all(set(r) == {"name", "count"} for r in listed), listed)
    write({"fence_tools": [{"name": "hq_messages_list"}]})
    check("R20c an added tool is not listed again", [r["name"] for r in fence.refused(k.store.meta("fence_audit"), fence.settings(k.home), clock[0])]
          == ["hq_phone_status"], None)
    return k


def part_v09_fence_hq(base):
    """v0.9 WP-E (D43): the Hermes HQ app's device reads, a built-in fence family that is off until `fence_hq` is on."""
    from hermes_muse import fence_rules
    from hermes_muse.kernel import fence
    from hermes_muse.kernel.common import preferences
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    owned = {"j-patrol": {"script": "hermes-muse/hermes-muse-proactive-watch.py"}, "j-nightly": {"script": "hermes-muse/hermes-muse-nightly-review.py"}}
    host.cron.jobs = host.cron.owned_jobs = lambda: dict(owned)
    toolsets = {n: "hq_device" for n in fence.HQ}
    host.tool_info = SimpleNamespace(read_only=lambda name: False, toolset=lambda name: toolsets.get(name))
    k = Kernel(make_home(base, {}), adapter=host, clock=lambda: clock[0])
    hk = hooks.Hooks(k, clock=lambda: clock[0], execution=lambda: None)
    pref = Path(k.home) / "muse" / "PROACTIVE_PREFERENCES.md"
    runs = iter(range(10_000))

    def write(raw):
        pref.write_text("<!-- hermes-muse " + json.dumps(raw) + " -->\n", encoding="utf-8")

    def call(tool, args=None, job="j-patrol"):
        return hk.pre_tool(tool_name=tool, args=args or {}, task_id=f"cron:{job}:r{next(runs)}", tool_call_id="c")

    def denied(*a, **kw):
        out = call(*a, **kw)
        return bool(out) and out["action"] == "block"

    locks = {"device_calendar": {"action": "list"}, "device_reminders": {"action": "list"}, "device_alarms": {"action": "list"},
             "device_health": {"action": "summary"}, "device_photos": {"action": "search"}, "device_music": {"action": "now"}}
    free = ("device_location", "device_contacts_search", "device_motion", "device_request_result")
    check("v09 HQ the family is the 10 read tools with exactly the locks of the decision, and device_draft is not in it",
          set(fence.HQ) == {*free, *locks} and all(fence.HQ[n] == v for n, v in locks.items()) and "device_draft" not in fence.HQ, None)
    write({})
    check("v09 HQ off by default: every HQ read is refused", all(denied(n, a) for n, a in [*((n, {}) for n in free), *locks.items()]), None)
    write({"fence_hq": True})
    check("v09 HQ on: the unlocked reads and the locked ones with the exact action run in patrol, watch and checkin",
          not any(denied(n) for n in free) and not any(denied(n, a) for n, a in locks.items())
          and not denied("device_calendar", {"action": "list", "extra": 1}), None)
    wrong = call("device_calendar", {"action": "create"})
    check("v09 HQ a wrong or missing action is refused as tool_args and the message says which value to send",
          denied("device_music", {"action": "play"}) and denied("device_health") and "action=\"list\"" in wrong["message"]
          and k.store.meta("fence_audit")[-1]["reason"] in ("tool_args", "allowed"), wrong)
    check("v09 HQ device_draft and any other device tool stay refused", denied("device_draft", {"action": "create"}) and denied("device_message") , None)
    check("v09 HQ only the default jobs; the budget counts the reads", denied("device_location", job="j-nightly"), None)
    toolsets["device_location"] = "other_plugin"
    check("v09 HQ a same-named tool from another toolset is refused", denied("device_location"), None)
    toolsets.pop("device_location")
    check("v09 HQ a tool the host cannot place in a toolset is refused (fail closed)", denied("device_location"), None)
    real = HostAdapter(k.home)
    with mock.patch("hermes_muse.host.tool_info.importlib.import_module", side_effect=OSError("registry")):
        unreadable = real.tool_info.toolset("device_location")
    check("v09 HQ an unregistered name or an unreadable registry gives no toolset (None, a recorded fault), so the family refuses",
          real.tool_info.toolset("device_location") is None and unreadable is None, None)
    host.tool_info = SimpleNamespace(read_only=lambda name: False, toolset=lambda name: "hq_device")
    write({"fence_hq": True, "fence_allow": [n for n in fence.NAMES if n != "device_location"], "fence_jobs": {"device_motion": ["nightly"]}})
    check("v09 HQ fence_allow and fence_jobs apply per entry like any built-in",
          denied("device_location") and not denied("device_contacts_search") and denied("device_motion") and not denied("device_motion", job="j-nightly"), None)
    write({"fence_hq": True, "fence": True, "fence_tools": []})
    # existing settings stay valid: the same names as the user's own tool entries
    mine = [{"name": n, **({"args": a} if a else {})} for n, a in {**{x: {} for x in free}, **locks}.items()]
    write({"fence_tools": mine})
    check("v09 HQ a preferences file that already lists those names as user fence_tools stays valid", preferences(k.home)["fence_tools"] == mine
          and fence_rules.problem(preferences(k.home), fence.BUILTINS, tuple(fence.HQ)) is None, None)
    toolsets.clear()
    check("v09 HQ those user entries keep working by name with fence_hq off, whatever the toolset",
          not any(denied(n, a) for n, a in [*((n, {}) for n in free), *locks.items()]) and denied("device_calendar", {"action": "create"}), None)
    write({"fence_hq": True, "fence_tools": mine})
    check("v09 HQ and with fence_hq on, still as the user's entries (no toolset needed, their locks apply)",
          not denied("device_location") and not denied("device_music", {"action": "now"}) and denied("device_music", {"action": "play"}), None)
    cat = fence.catalog()
    hq_rows = [b for b in cat["builtins"] if b.get("off_by_default")]
    check("v09 HQ the catalog lists the family flagged off by default with its switch", sorted(b["name"] for b in hq_rows) == sorted(fence.HQ)
          and all(b["switch"] == "fence_hq" and b["kind"] == "tool" for b in hq_rows), hq_rows[:1])
    check("v09 HQ chat can turn it off but never on; a non-boolean is refused; fence_allow and fence_jobs take the HQ names",
          fence_rules.widens({"fence_hq": False}, {"fence_hq": True}, fence.NAMES) == "fence_hq"
          and fence_rules.widens({"fence_hq": True}, {"fence_hq": False}, fence.NAMES) is None
          and fence_rules.problem({"fence_hq": "yes"}, fence.BUILTINS, tuple(fence.HQ))[0] == "fence_hq"
          and fence_rules.problem({"fence_allow": ["device_location"], "fence_jobs": {"device_motion": ["patrol"]}}, fence.BUILTINS, tuple(fence.HQ)) is None
          and fence_rules.problem({"fence_allow": ["device_draft"]}, fence.BUILTINS, tuple(fence.HQ))[0] == "fence_allow", None)
    return k
