"""Kernel acceptance part: 1.0.14 routes (the patrol packet carries each source's TOOLS.md section, headings when none names it, the
whole note while nothing is registered, the reads the fence allows, the last error, `fence_refuses` for a route the fence refuses; the
check-in packet the same; the fence refusal of read_file names muse_manage read; Health shows the error and the refusals).
Synthetic data only."""
from kernel._common import *  # noqa: E402,F401,F403

TOOLS = """# Tools

## Work mail (mail:work)
Read with `himalaya envelope list --account work`. password=hunter2abc99 is the old login.

## Home calendar
source_id: calendar:home. Use google.calendar.list.

## Phone
source_id: phone:me. Use device_calendar with action list.

## Notes
Nothing about any source.
"""


def part_routes(base):
    from hermes_muse.health import invariants as inv
    from hermes_muse.kernel import fence, routes

    n = [0]

    def world(tools=TOOLS, prefs=None):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, **(prefs or {})})
        if tools is not None:
            (home / "muse" / "TOOLS.md").write_text(tools, encoding="utf-8")
        return Kernel(home, adapter=FakeHost(lambda: T0), clock=lambda: T0)

    def packet(k, now):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], now)
        return k.build_packet("patrol", now)

    def fail(k, source, error, now=T0):
        k.observe(packet(k, now)["id"], source, [], now=now, error=error)

    # -- no source registered: the whole note, redacted; nothing to attach to rows ----------------------------------------------------
    k = world()
    ctx = packet(k, T0)["context"]
    check("1.0.14 A2 no source registered: the whole TOOLS.md is in context.tools_note, redacted, and a note says it is evidence",
          "## Work mail" in ctx["tools_note"] and "hunter2abc99" not in ctx["tools_note"] and "evidence" in ctx["routes_note"], list(ctx))
    k = world("x" * 9000)
    check("1.0.14 A2 the whole note is bounded", len(packet(k, T0)["context"]["tools_note"]) == routes.NOTE_MAX, None)
    k = world(None)
    check("1.0.14 A2 no TOOLS.md: no note, no error", "tools_note" not in packet(k, T0)["context"], None)

    # -- a registered source: its section only -----------------------------------------------------------------------------------------
    k = world()
    fail(k, "mail:work", "not connected: password=hunter2abc99 expired")
    fail(k, "calendar:home", "timeout")
    fail(k, "reminders:me", "timeout")
    later = T0 + 7 * 3600
    ctx = packet(k, later)["context"]
    rows = {r["source_id"]: r for r in ctx["sources_due"]}
    check("1.0.14 A1 each due source carries the TOOLS.md section that names it and no other",
          "himalaya envelope list" in rows["mail:work"]["route"] and "hunter2abc99" not in rows["mail:work"]["route"]
          and "google.calendar.list" in rows["calendar:home"]["route"] and "Nothing about" not in rows["calendar:home"]["route"], rows)
    check("1.0.14 A1 a source no section names has route None and the headings are listed, and tools_note is not sent again",
          rows["reminders:me"]["route"] is None and ctx["tools_note_sections"] == ["Work mail (mail:work)", "Home calendar", "Phone", "Notes"]
          and "tools_note" not in ctx, ctx.get("tools_note_sections"))
    check("1.0.14 A5 a failing source shows its stored error, redacted and short, and since when",
          rows["mail:work"]["last_error"].startswith("not connected:") and "hunter2abc99" not in rows["mail:work"]["last_error"]
          and rows["mail:work"]["failing_since"] == routes.stamp(k, T0) and "last_error" not in routes.annotate(k, [{"source_id": "x:y"}], "patrol", fence.settings(k.home))[0][0], rows["mail:work"])
    check("1.0.14 A3 the reads the fence allows the patrol are listed by name, with no arguments",
          "google.calendar.list" in ctx["reads"]["commands"] and "himalaya.envelope.list" in ctx["reads"]["commands"]
          and ctx["reads"]["web"] is True and "mobile_location" in ctx["reads"]["tools"] and not any(t.startswith("device_") for t in ctx["reads"]["tools"]), ctx["reads"])

    shape = ctx["read_commands"]["himalaya.message.read"]
    said = fence.message("execute_code", "not_read_only", k.home, "patrol")
    check("1.0.32 the patrol packet gives the exact form of each shell command it may run, and a refused execute_code is told the same forms and to stop",
          shape.startswith("himalaya message read --preview") and "[--folder <value>]" in shape and shape.endswith("<arg> [<arg>...]")
          and set(ctx["read_commands"]) == set(ctx["reads"]["commands"]) and "execute_code, scripts, pipes" in said and "stop trying" in said
          and "himalaya envelope list" in said and "<profile home>/skills/productivity/google-workspace/scripts/google_api.py" in said
          and str(k.home) not in said and "read_commands" in ctx["routes_note"], [shape, said])
    user = fence.user_spec({"program": ["/opt/x/bin/tool", "list"], "min_args": 1, "max_args": 2})
    check("1.0.32 a user command shows its program as configured, and one optional argument is `[<arg>]`",
          fence.shape(user) == "/opt/x/bin/tool list <arg> [<arg>]" and fence.shape(fence.user_spec({"program": ["/a/t"], "max_args": 3})) == "/a/t [<arg>...]",
          fence.shape(user))
    check("1.0.32 a job with no shell command is told so, and the check-in packet lists its own commands",
          "No shell command is allowed" in fence.message("execute_code", "not_read_only", k.home, "weekly")
          and "himalaya.envelope.list" in routes.checkin_context(k).get("read_commands", {}), None)

    # -- paused rows get the same, bounds hold ------------------------------------------------------------------------------------------------
    ctx = packet(k, T0 + 600)["context"]
    check("1.0.14 A1 a paused source carries its route and last error too",
          [r["source_id"] for r in ctx["sources_paused"]] and all("route" in r and r["last_error"] for r in ctx["sources_paused"]), ctx["sources_paused"])
    big = "# T\n" + "".join(f"## S{i}\nsource_id: web:s{i}\n" + "y" * 3000 + "\n" for i in range(8))
    k = world(big)
    for i in range(8):
        fail(k, f"web:s{i}", "boom")
    ctx = packet(k, T0 + 30 * 3600)["context"]
    sizes = [len(r["route"]) for r in ctx["sources_due"]]
    check("1.0.14 A1 each route is at most 1500 characters and all together at most 6000 (the rest says where to read it)",
          max(sizes) <= routes.ROW_MAX and sum(len(r["route"]) for r in ctx["sources_due"] if "size cap" not in r["route"]) <= routes.TOTAL_MAX
          and any("size cap" in r["route"] for r in ctx["sources_due"]), sizes)

    # -- E4: a route the fence refuses -------------------------------------------------------------------------------------------------------
    k = world()
    fail(k, "phone:me", "x")
    fail(k, "mail:work", "x")
    ctx = packet(k, later)["context"]
    rows = {r["source_id"]: r for r in ctx["sources_due"]}
    check("1.0.14 E4 a route naming only an HQ tool while fence_hq is off is `fence_refuses` with the fix; an allowed command is not",
          "fence_hq" in rows["phone:me"]["fence_refuses"] and "device_calendar" in rows["phone:me"]["fence_refuses"] and "fence_refuses" not in rows["mail:work"], rows)
    k2 = world(prefs={"fence_hq": True})
    fail(k2, "phone:me", "x")
    check("1.0.14 E4 with fence_hq on, the same route is not blocked",
          "fence_refuses" not in packet(k2, later)["context"]["sources_due"][0], None)
    k3 = world(prefs={"fence_allow": []})
    fail(k3, "mail:work", "x")
    row = packet(k3, later)["context"]["sources_due"][0]
    check("1.0.14 E4 a command switched off for the patrol is `fence_refuses` with the Dashboard fix",
          "himalaya is not allowed in patrol" in row["fence_refuses"] and "Background job permissions" in row["fence_refuses"], row)
    k4 = world(prefs={"fence": False})
    fail(k4, "mail:work", "x")
    ctx = packet(k4, later)["context"]
    check("1.0.14 E4 fence switched off: nothing is blocked and no reads list", "fence_refuses" not in ctx["sources_due"][0] and "reads" not in ctx, ctx)

    # -- W1: advice only; W2/S1: matching and sections -----------------------------------------------------------------------------------------
    mixed = "## Mixed (mail:work)\nUse the mcp__mail__search tool, or himalaya envelope list.\n"
    k5 = world(mixed, {"fence_allow": []})
    fail(k5, "mail:work", "x")
    ctx = packet(k5, later)["context"]
    row = ctx["sources_due"][0]
    check("1.0.14 W1 a route naming an MCP tool and a refused command carries fence_refuses as advice; the note does not force not-connected",
          "himalaya" in row["fence_refuses"] and "mcp__mail__search" in row["route"]
          and "if the route names no other read you are allowed" in ctx["routes_note"] and "at once" not in ctx["routes_note"], row)
    parts = routes.sections("# Top\nmail:work stray\n## A\nsource_id: mail:work2.\n### sub\nx\n# Another\nmail:work after h1\n## B\nsource_id: gmail:work, then mail:work.\n")
    check("1.0.14 W2 a source id matches on a boundary: mail:work is not mail:work2 or gmail:work, a sentence-end dot is fine",
          routes.route_of(parts, "mail:work2") is not None and "source_id: gmail:work, then mail:work." in routes.route_of(parts, "mail:work")
          and "## A" not in routes.route_of(parts, "mail:work") and routes.route_of(parts, "work") is None
          and routes.route_of(parts, "gmail:work") is not None, routes.route_of(parts, "mail:work"))
    check("1.0.14 S1 a section ends at an H1, text before the first ## is never sent, ### stays in its section",
          [h for h, _ in parts] == ["A", "B"] and "### sub" in parts[0][1] and "after h1" not in parts[0][1]
          and all("stray" not in b for _, b in parts), [h for h, _ in parts])

    # -- the stored packet keeps the blocked note and error, not the TOOLS.md text --------------------------------------------------------------------
    pk = packet(k3, later)
    k3.submit(pk["id"], [], later)
    k3.tick(later + 120)
    kept = k3.store.get(pk["id"])["payload"]["context"]["sources_due"][0]
    check("1.0.14 a submitted patrol packet drops the route text but keeps `fence_refuses` and the error",
          "route" not in kept and kept["fence_refuses"] and kept["last_error"], kept)

    # -- A4: the check-in and the reminder-prep packet -----------------------------------------------------------------------------------------------
    k = world()
    k.observe(packet(k, T0)["id"], "calendar:home", [], now=T0)
    ctx = routes.checkin_context(k)
    check("1.0.14 A4 the check-in packet lists the working sources with their route and the reads for the check-in",
          [r["source_id"] for r in ctx["sources"]] == ["calendar:home"] and "google.calendar.list" in ctx["sources"][0]["route"]
          and "reads" in ctx and ctx["sources"][0].get("fence_refuses") is None, ctx)
    check("1.0.14 A4 no registered source: no `sources` key", "sources" not in routes.checkin_context(world()), None)

    # -- D1: the refusal of a file read ---------------------------------------------------------------------------------------------------------------
    text = fence.message("read_file", "not_read_only", None, "patrol")
    check("1.0.14 D1 refusing read_file or search_files says how Muse files and a source's route are read",
          all("muse_manage read kind=tools_note id=current" in fence.message(t, "not_read_only", None, "patrol") for t in ("read_file", "search_files"))
          and "sources_due[].route" in text and "muse_manage read kind=tools_note" not in fence.message("terminal", "not_read_only", None, "patrol"), text)

    # -- E3: Health ------------------------------------------------------------------------------------------------------------------------------------
    k = world()
    fail(k, "mail:work", "not connected: login rejected")
    fail(k, "mail:work", "not connected: login rejected", T0 + 3600)
    fail(k, "mail:work", "not connected: login rejected token=abc123def456", T0 + 7200)
    for tool, count in (("read_file", 45), ("device_location", 2)):
        for _ in range(count):
            fence.audit(k.store, "patrol", tool, "not_read_only", T0 + 7300, k.tz())
    item = inv.sources(k.store, T0 + 7400)
    check("1.0.14 E3 Health sources_failing shows each source's stored error (redacted) and hours, the patrol refusals by tool name, and plain fixes",
          item["level"] == "medium" and "mail:work: not connected: login rejected" in item["detail"] and "abc123def456" not in item["detail"]
          and "read_file x45" in item["detail"] and "tools_note" in item["fix"] and "fence_hq" in item["fix"], item)
    k = world(prefs={"fence_allow": []})
    for t in range(3):
        fail(k, "mail:work", "boom", T0 + t * 3600)
    pk = packet(k, T0 + 8 * 3600)
    k.submit(pk["id"], [], T0 + 8 * 3600)
    k.tick(T0 + 8 * 3600 + 120)
    item = inv.sources(k.store, T0 + 8 * 3600 + 200)
    check("1.0.14 E3/E4 Health names a source whose route the fence refuses (from the patrol packet) and, with no refusals, keeps the old fix",
          "Route the fence refuses: mail:work: himalaya is not allowed in patrol" in item["detail"] and "refused" not in item["detail"]
          and item["fix"] == "Check the source's tool or credentials", item)
    return k
