"""Kernel acceptance parts: commitments (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403
from kernel._common import _iso  # noqa: E402,F401


def part_suggestions(base):
    """K9/T29: soft-commitment and project suggestions from intake, ask-first notices, accept/dismiss and forget."""
    from hashlib import sha256
    from hermes_muse import install
    from hermes_muse.kernel import commitments, suggestions, why
    from hermes_muse.kernel.store import keys as store_keys, machine
    from hermes_muse.kernel.store import store as store_module
    from hermes_muse.kernel.store import Store as StoreClass

    def utc(y, m, d, h=0, mi=0):
        return datetime(y, m, d, h, mi, tzinfo=UTC).timestamp()

    def prefs_file(home_dir, **changes):
        prefs = {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "time_sensitive_per_day": None,
                 "urgent_per_day": 50, "blocked_topics": [], **changes}
        (home_dir / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps(prefs) + " -->\n# Preferences\n", encoding="utf-8")

    def raises(exc_type, fn):
        try:
            fn()
        except exc_type:
            return True
        except Exception:
            return False
        return False

    def fresh(name, **prefs):
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        home = make_home(base / name)
        prefs_file(home, **prefs)
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host, clock, home

    def submit(k, packet, ref, result, now=None):
        return k.submit(packet["id"], [{"ref": ref, **result}], now=k.clock() if now is None else now)[0]

    # -- A: schema, keys, machine, unchanged job tables ------------------------------------------
    project_schema = packets.SCHEMAS["intake"]["properties"]["project"]
    commitment_schema = packets.SCHEMAS["intake"]["properties"]["commitment"]
    sug_machine = machine("suggestion")
    ref1 = "chat:1"
    expected_key = "suggest:commitment:" + sha256(ref1.encode()).hexdigest()[:24]
    expected_proj = "suggest:project:" + sha256("synthetic venture".encode()).hexdigest()[:24]
    check("K9 schema and tables: intake project property with exact fields/limits, commitment action suggest; research appended as the 8th schema/job after K9's 7",
          set(project_schema["properties"]) == {"name", "summary", "questions", "weekday", "hour"}
          and project_schema["required"] == ["name", "summary"] and project_schema["additionalProperties"] is False
          and project_schema["properties"]["name"]["maxLength"] == 120
          and project_schema["properties"]["summary"]["maxLength"] == 1000
          and project_schema["properties"]["questions"]["type"] == "array"
          and project_schema["properties"]["questions"]["maxItems"] == 5
          and project_schema["properties"]["questions"]["items"]["maxLength"] == 200
          and project_schema["properties"]["weekday"]["type"] == "integer"
          and project_schema["properties"]["weekday"]["minimum"] == 0 and project_schema["properties"]["weekday"]["maximum"] == 6
          and project_schema["properties"]["hour"]["type"] == "integer"
          and project_schema["properties"]["hour"]["minimum"] == 0 and project_schema["properties"]["hour"]["maximum"] == 23
          and commitment_schema["properties"]["action"]["enum"] == ["add", "update", "done", "drop", "suggest"]
          and list(packets.SCHEMAS) == ["intake", "patrol", "goals", "review", "feed", "assignment", "opportunity", "research", "recheck", "maintenance", "edition", "checkin"]
          and list(install.JOBS) == ["memory-upkeep", "proactive-watch", "nightly-review", "feed-pulse",
                                     "weekly-governance-review", "deliver", "ponder-1", "ponder-2", "project-research", "deliver-recheck",
                                     "edition-editor", "daily-checkin"]
          and install.JOBS["project-research"] == ("research", "0 * * * *", False)
          and list(packets.JOBS) == ["intake", "patrol", "nightly", "feed", "ponder", "research", "recheck", "edition", "checkin"]
          and packets.JOBS["research"]["drain"] is True and packets.JOBS["research"]["items"] == 2
          and install.NO_AGENT == {"deliver"} and "suggestion" not in install.JOBS and "suggestion" not in packets.JOBS,
          {"project": project_schema, "action": commitment_schema["properties"]["action"]["enum"]})
    check("K9 keys and machine: suggestion keys normalize commitment ref and project name; notice key suggestion:<id>; pending 7d->expired with edges",
          store_keys.suggestion_key("commitment", ref1) == expected_key
          and store_keys.suggestion_key("project", "  Synthetic  Venture ") == expected_proj
          and store_keys.suggestion_key("project", "synthetic venture") == expected_proj
          and store_keys.suggestion_notice_key("suggestion:abc") == "suggestion:suggestion:abc"
          and raises(ValueError, lambda: store_keys.suggestion_key("bogus", "x"))
          and sug_machine.initial == "pending" and sug_machine.ttl == {"pending": (7 * D, "expired")}
          and sug_machine.edges == {("pending", "accepted"), ("pending", "dismissed"), ("pending", "expired")}
          and not sug_machine.terminal("pending") and all(sug_machine.terminal(s) for s in ("accepted", "dismissed", "expired")),
          {"key": expected_key, "project_key": expected_proj, "ttl": sug_machine.ttl})

    # -- B: intake suggest (saved only, validation, one pending suggestion, replay) -----------------
    k1, h1, clock1, home1 = fresh("suggest-intake")
    m_sug = h1.add("chat", "user", "Maybe I should start the synthetic newsletter. I'll try to draft the synthetic newsletter next week.", T0 - 100)
    m_val = h1.add("chat", "user", "Maybe I will tidy the synthetic shelf. Keep alpha beta in mind.", T0 - 90)
    m_ign = h1.add("chat", "user", "Maybe I will paint the synthetic fence. Keep gamma delta in mind.", T0 - 80)
    m_add = h1.add("chat", "user", "I promise to send the synthetic report. Review the draft.", T0 - 70)
    captured = k1.tick()
    p0 = seen(k1.build_packet("intake"))
    check("K9 intake packet carries the project schema and no open suggestions context",
          captured.get("signals_captured") == 4 and p0["schema"]["intake"]["properties"]["project"] == project_schema
          and p0["context"]["open_commitments"] == [], {"captured": captured.get("signals_captured")})
    bad_suggest = {
        "not_saved_context": (m_ign, {"disposition": "context", "commitment": {"action": "suggest", "what": "Paint the fence"}}, "disposition=saved"),
        "not_saved_ignored": (m_ign, {"disposition": "ignored", "commitment": {"action": "suggest", "what": "Paint the fence"}}, "disposition=saved"),
        "with_ref": (m_val, {"disposition": "saved", "commitment": {"action": "suggest", "ref": "commitment:x", "what": "Tidy the shelf"}}, "commitment.ref"),
        "missing_what": (m_val, {"disposition": "saved", "commitment": {"action": "suggest"}}, "commitment.what is required"),
        "quote_missing": (m_val, {"disposition": "saved", "commitment": {"action": "suggest", "what": "Tidy the shelf", "quote": "gamma delta"}}, "commitment.quote must be text"),
        "due_invalid": (m_val, {"disposition": "saved", "commitment": {"action": "suggest", "what": "Tidy the shelf", "due": "not-a-date"}}, "commitment.due"),
        "due_past": (m_val, {"disposition": "saved", "commitment": {"action": "suggest", "what": "Tidy the shelf", "due": "2026-10-27"}}, "commitment.due must be between"),
        "due_future": (m_val, {"disposition": "saved", "commitment": {"action": "suggest", "what": "Tidy the shelf", "due": "2027-10-30"}}, "commitment.due must be between"),
        "reminder_no_due": (m_val, {"disposition": "saved", "commitment": {"action": "suggest", "kind": "reminder", "what": "Tidy the shelf"}}, "commitment.due is required for a reminder"),
    }
    bad_suggest_out = {}
    for name, (ref, result, want) in bad_suggest.items():
        out = submit(k1, p0, ref, result)
        bad_suggest_out[name] = (out, want, k1.store.query("signal", natural_key=ref)[0]["state"])
    check("K9 intake suggest is saved-only and validates ref/what/quote/due/reminder; each failure names the field and leaves the signal new",
          all(o.get("error") and want in o["error"] and state == "new" for o, want, state in bad_suggest_out.values())
          and not k1.store.query("suggestion") and not k1.store.query("commitment"),
          {n: o.get("error") for n, (o, _, _) in bad_suggest_out.items()})

    due_rem = utc(2026, 11, 5, 9)
    out_sug = submit(k1, p0, m_sug, {"disposition": "saved", "commitment": {
        "action": "suggest", "kind": "reminder", "what": "  Draft the synthetic newsletter ",
        "quote": "start the synthetic newsletter", "due": "2026-11-05"}})
    rows = k1.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", m_sug))
    s_sug = rows[0] if rows else None
    check("K9 intake suggest creates exactly one pending suggestion (no commitment or goal) with exact payload, deadline and natural key; signal disposed",
          out_sug.get("state") == "disposed" and s_sug is not None and s_sug["state"] == "pending"
          and s_sug["payload"] == {"kind": "commitment", "title": "Draft the synthetic newsletter", "signal_ref": m_sug,
                                   "created": T0, "notified_at": None, "what": "Draft the synthetic newsletter",
                                   "quote": "start the synthetic newsletter", "due_at": due_rem, "due_kind": "reminder", "timed": False}
          and s_sug["deadline"] == T0 + 7 * D
          and s_sug["natural_key"] == store_keys.suggestion_key("commitment", m_sug)
          and k1.store.query("signal", natural_key=m_sug)[0]["state"] == "disposed"
          and not k1.store.query("commitment") and not k1.store.query("goal"),
          {"out": out_sug, "payload": s_sug and s_sug["payload"], "deadline": s_sug and s_sug["deadline"]})
    ver, evs = s_sug["version"], len(k1.store.events(s_sug["id"]))
    out_rep = submit(k1, p0, m_sug, {"disposition": "saved", "commitment": {
        "action": "suggest", "kind": "reminder", "what": "  Draft the synthetic newsletter ",
        "quote": "start the synthetic newsletter", "due": "2026-11-05"}})
    out_second = submit(k1, p0, m_sug, {"disposition": "saved", "commitment": {"action": "suggest", "what": "Another synthetic promise"}})
    after = k1.store.get(s_sug["id"])
    rows_after = k1.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", m_sug))
    check("K9 suggest replay and a second suggest for the same signal return the existing suggestion with no version bump or duplicate",
          out_rep.get("state") == "disposed" and out_second.get("state") == "disposed"
          and after["version"] == ver and len(k1.store.events(s_sug["id"])) == evs
          and len(rows_after) == 1 and after["payload"]["what"] == "Draft the synthetic newsletter"
          and len(k1.store.query("suggestion")) == 1,
          {"replay": out_rep, "second": out_second, "version": [ver, after["version"]]})

    # -- C: explicit commitments never silently replaced by suggestions -----------------------------
    out_add = submit(k1, p0, m_add, {"disposition": "saved", "commitment": {
        "action": "add", "what": "Send the synthetic report", "quote": "Review the draft", "due": "2026-11-02"}})
    c_add = k1.store.query("commitment", natural_key=store_keys.commitment_key(m_add, "Send the synthetic report"))
    no_sug_add = k1.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", m_add))
    skip_open = suggestions.add(k1, "commitment", m_add, fields={"what": "A second thing"}, now=T0 + 5)
    c_add_id = c_add[0]["id"] if c_add else None
    if c_add_id:
        commitments.close(k1, c_add_id, "dropped", T0 + 6)
    skip_closed = suggestions.add(k1, "commitment", m_add, fields={"what": "A second thing"}, now=T0 + 7)
    check("K9 explicit add creates a commitment and no suggestion; suggestions.add skips a signal with an explicit commitment (open or dropped); suggest-only creates neither",
          out_add.get("state") == "disposed" and len(c_add) == 1 and not no_sug_add
          and skip_open is None and skip_closed is None
          and not any(c["payload"].get("signal_ref") == m_sug for c in k1.store.query("commitment"))
          and not k1.store.query("goal"),
          {"add": out_add, "commitment": len(c_add), "skip": [skip_open, skip_closed]})

    # -- D: project intake validation, defaults, redaction, combined suggest+project ----------------
    kd, hd, clockd, homed = fresh("project-intake")
    m_val_d = hd.add("chat", "user", "Maybe I will tidy the synthetic shelf. Keep alpha beta in mind.", T0 - 90)
    m_proj = hd.add("chat", "user", "I run the synthetic bakery for local offices. We sell bread boxes.", T0 - 60)
    kd.tick()
    pd = seen(kd.build_packet("intake"))
    bad_project = {
        "non_object": ("not an object", "project must be an object"),
        "extra_field": ({"name": "N", "summary": "S", "colour": "red"}, "project.colour is not a field"),
        "missing_name": ({"summary": "S"}, "project.name is required"),
        "missing_summary": ({"name": "N"}, "project.summary is required"),
        "name_long": ({"name": "n" * 121, "summary": "S"}, "project.name must be at most 120"),
        "summary_long": ({"name": "N", "summary": "s" * 1001}, "project.summary must be at most 1000"),
        "questions_many": ({"name": "N", "summary": "S", "questions": ["q"] * 6}, "project.questions must be a list of at most 5"),
        "question_long": ({"name": "N", "summary": "S", "questions": ["q" * 201]}, "project.questions[0] must be at most 200"),
        "question_empty": ({"name": "N", "summary": "S", "questions": ["  "]}, "project.questions[0] must not be empty"),
        "question_type": ({"name": "N", "summary": "S", "questions": [7]}, "project.questions[0] must be a string"),
        "questions_not_list": ({"name": "N", "summary": "S", "questions": "q"}, "project.questions must be a list"),
        "weekday_high": ({"name": "N", "summary": "S", "weekday": 7}, "project.weekday must be an integer 0-6"),
        "weekday_low": ({"name": "N", "summary": "S", "weekday": -1}, "project.weekday must be an integer 0-6"),
        "weekday_bool": ({"name": "N", "summary": "S", "weekday": True}, "project.weekday must be an integer 0-6"),
        "weekday_str": ({"name": "N", "summary": "S", "weekday": "0"}, "project.weekday must be an integer 0-6"),
        "hour_high": ({"name": "N", "summary": "S", "hour": 24}, "project.hour must be an integer 0-23"),
        "hour_low": ({"name": "N", "summary": "S", "hour": -1}, "project.hour must be an integer 0-23"),
        "hour_bool": ({"name": "N", "summary": "S", "hour": True}, "project.hour must be an integer 0-23"),
        "hour_str": ({"name": "N", "summary": "S", "hour": "9"}, "project.hour must be an integer 0-23"),
    }
    bad_project_out = {}
    for name, (value, want) in bad_project.items():
        out = submit(kd, pd, m_val_d, {"disposition": "saved", "project": value})
        bad_project_out[name] = (out, want, kd.store.query("signal", natural_key=m_val_d)[0]["state"])
    out_ns_proj = submit(kd, pd, m_val_d, {"disposition": "context", "project": {"name": "N", "summary": "S"}})
    check("K9 project validation rejects non-object, extra/missing fields, limits, types, weekday/hour ranges and non-saved disposition; each failure leaves the signal new",
          all(o.get("error") and want in o["error"] and state == "new" for o, want, state in bad_project_out.values())
          and out_ns_proj.get("error") and "disposition=saved" in out_ns_proj["error"]
          and kd.store.query("signal", natural_key=m_val_d)[0]["state"] == "new"
          and not kd.store.query("suggestion") and not kd.store.query("commitment"),
          {**{n: o.get("error") for n, (o, _, _) in bad_project_out.items()}, "not_saved": out_ns_proj.get("error")})

    multi = kd.submit(pd["id"], [
        {"ref": m_val_d, "disposition": "saved", "project": {"name": "N", "summary": "S", "weekday": 7}},
        {"ref": m_proj, "disposition": "saved", "project": {"name": "Synthetic Bakery", "summary": "Bakery boxes for local offices"}}])
    p_row = kd.store.query("suggestion", natural_key=store_keys.suggestion_key("project", "Synthetic Bakery"))
    p_sug = p_row[0] if p_row else None
    check("K9 valid project with optional fields omitted stores defaults (questions [], weekday/hour None), disposes the signal, and a per-item error does not stop another item",
          len(multi) == 2 and multi[0].get("error") and "project.weekday" in multi[0]["error"]
          and multi[1].get("state") == "disposed"
          and kd.store.query("signal", natural_key=m_val_d)[0]["state"] == "new"
          and kd.store.query("signal", natural_key=m_proj)[0]["state"] == "disposed"
          and p_sug is not None and p_sug["state"] == "pending"
          and p_sug["payload"] == {"kind": "project", "title": "Synthetic Bakery", "name": "Synthetic Bakery",
                                   "summary": "Bakery boxes for local offices", "questions": [], "weekday": None,
                                   "hour": None, "signal_ref": m_proj, "created": T0, "notified_at": None}
          and p_sug["deadline"] == T0 + 7 * D
          and p_sug["natural_key"] == store_keys.suggestion_key("project", "Synthetic Bakery")
          and not kd.store.query("commitment") and not kd.store.query("goal"),
          {"multi": multi, "payload": p_sug and p_sug["payload"]})

    kb, hb, clockb, homeb = fresh("both-intake")
    m_both = hb.add("chat", "user", "Maybe I should build the synthetic app for dogs. I am building the synthetic app for dogs.", T0 - 50)
    kb.tick()
    pb = seen(kb.build_packet("intake"))
    out_both = submit(kb, pb, m_both, {"disposition": "saved",
        "commitment": {"action": "suggest", "what": "Build the synthetic app"},
        "project": {"name": "Synthetic App", "summary": "An app for synthetic dogs", "questions": ["Which breed?"], "weekday": 2, "hour": 14}})
    both_c = kb.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", m_both))
    both_p = kb.store.query("suggestion", natural_key=store_keys.suggestion_key("project", "Synthetic App"))
    check("K9 one saved signal with both commitment.action=suggest and project creates both pending suggestions in one disposal",
          out_both.get("state") == "disposed" and len(both_c) == 1 and len(both_p) == 1
          and both_c[0]["payload"]["kind"] == "commitment" and both_c[0]["payload"]["what"] == "Build the synthetic app"
          and both_c[0]["payload"]["due_kind"] == "commitment" and both_c[0]["payload"]["due_at"] is None
          and both_p[0]["payload"]["kind"] == "project" and both_p[0]["payload"]["name"] == "Synthetic App"
          and both_p[0]["payload"]["questions"] == ["Which breed?"]
          and both_p[0]["payload"]["weekday"] == 2 and both_p[0]["payload"]["hour"] == 14
          and both_c[0]["payload"]["signal_ref"] == m_both and both_p[0]["payload"]["signal_ref"] == m_both
          and kb.store.query("signal", natural_key=m_both)[0]["state"] == "disposed"
          and not kb.store.query("commitment") and not kb.store.query("goal"),
          {"commitment": both_c[0]["payload"] if both_c else None, "project": both_p[0]["payload"] if both_p else None})

    kr, hr, clockr, homer = fresh("redact-intake")
    m_red = hr.add("chat", "user", "My synthetic project uses password: hunter2xyz for the demo. The synthetic vault project is for testing.", T0 - 30)
    kr.tick()
    pr = seen(kr.build_packet("intake"))
    out_red = submit(kr, pr, m_red, {"disposition": "saved", "project": {
        "name": "Synthetic Vault password: hunter2xyz",
        "summary": "Stores password: hunter2xyz safely",
        "questions": ["Handle password: hunter2xyz?"]}})
    red_rows = kr.store.query("suggestion", natural_key=store_keys.suggestion_key("project", "Synthetic Vault password: [REDACTED]"))
    red_row = red_rows[0] if red_rows else None
    red_json = json.dumps(red_row["payload"], ensure_ascii=False) if red_row else ""
    check("K9 project name/summary/questions are stored redacted with no credential text; natural key uses the redacted name",
          out_red.get("state") == "disposed" and red_row is not None
          and "hunter2xyz" not in red_json and "[REDACTED]" in red_row["payload"]["name"]
          and "[REDACTED]" in red_row["payload"]["summary"] and "[REDACTED]" in red_row["payload"]["questions"][0]
          and red_row["natural_key"] == store_keys.suggestion_key("project", red_row["payload"]["name"]),
          {"payload": red_row and red_row["payload"]})

    # -- E: dedupe and silent skips ---------------------------------------------------------------
    ke, he, clocke, homee = fresh("dedupe")
    v1 = suggestions.add(ke, "project", "chat:e-1", fields={"name": "Synthetic  Venture ", "summary": "First summary"}, now=T0)
    v2 = suggestions.add(ke, "project", "chat:e-2", fields={"name": "synthetic venture", "summary": "Second summary"}, now=T0 + 1)
    pending_projects = ke.store.query("suggestion", state="pending")
    check("K9 project repeat mention with different case/spacing returns the existing row with no second pending suggestion",
          v1 is not None and v2 is not None and v1["id"] == v2["id"]
          and v1["payload"]["name"] == "Synthetic  Venture" and v1["payload"]["summary"] == "First summary"
          and len(pending_projects) == 1
          and v1["natural_key"] == store_keys.suggestion_key("project", "synthetic venture"),
          {"v1": v1["id"] if v1 else None, "v2": v2["id"] if v2 else None, "pending": len(pending_projects)})
    d1 = suggestions.dismiss(ke, v1["id"], "not_useful", T0 + 2)
    v3 = suggestions.add(ke, "project", "chat:e-3", fields={"name": "SYNTHETIC VENTURE", "summary": "Third"}, now=T0 + 3)
    check("K9 a dismissed project is never re-asked: add returns the existing dismissed row and creates no pending row",
          d1["state"] == "dismissed" and v3 is not None and v3["id"] == v1["id"] and v3["state"] == "dismissed"
          and not ke.store.query("suggestion", state="pending"),
          {"v3": v3 and (v3["id"], v3["state"])})
    caps = [suggestions.add(ke, "commitment", f"chat:cap-{i}", fields={"what": f"Cap commitment {i}"}, now=T0 + 10 + i) for i in range(3)]
    fourth = suggestions.add(ke, "commitment", "chat:cap-3", fields={"what": "Cap commitment three"}, now=T0 + 20)
    check("K9 pending cap: three pending suggestions allowed, a fourth add returns None without error",
          all(caps) and len(ke.store.query("suggestion", state="pending")) == 3 and fourth is None,
          {"caps": [c and c["id"] for c in caps], "fourth": fourth})
    suggestions.dismiss(ke, caps[0]["id"], "not_useful", T0 + 21)
    fifth = suggestions.add(ke, "commitment", "chat:cap-3", fields={"what": "Cap commitment three"}, now=T0 + 22)
    check("K9 after dismissing one pending suggestion a new add succeeds",
          fifth is not None and fifth["state"] == "pending" and len(ke.store.query("suggestion", state="pending")) == 3,
          {"fifth": fifth and fifth["id"]})
    # skip conditions on fresh kernels with room under the pending cap (so None cannot come from the cap)
    kst, hst, clockst, homest = fresh("skip-tombstone")
    m_tomb = hst.add("chat", "user", "Maybe I should water the synthetic plants.", T0 - 10)
    kst.tick()
    sig_tomb = kst.store.query("signal", natural_key=m_tomb)[0]
    fg_tomb = records.forget(kst, kst.store.get(sig_tomb["id"]), now=T0 + 1)
    after_sig_tomb = suggestions.add(kst, "commitment", m_tomb, fields={"what": "Water the synthetic plants"}, now=T0 + 2)
    sig_tomb2 = kst.store.create("signal", "signal:chat:tomb-2", {"session_id": "chat", "source": "cli", "created": T0,
                                                                  "excerpt": "Synthetic prefixed", "chars": 18, "attachment": False, "pointer": {}}, now=T0)
    records.forget(kst, kst.store.get(sig_tomb2["id"]), now=T0 + 3)
    after_prefix_tomb = suggestions.add(kst, "commitment", "chat:tomb-2", fields={"what": "Prefix tombstone"}, now=T0 + 4)
    check("K9 a forgotten signal blocks suggestion creation: real records.forget tombstone returns None with no pending suggestions (no cap masking)",
          fg_tomb["result"] == "forgotten" and after_sig_tomb is None and after_prefix_tomb is None
          and not kst.store.query("suggestion", state="pending")
          and not kst.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", m_tomb))
          and not kst.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", "chat:tomb-2")),
          {"tomb": after_sig_tomb, "prefix": after_prefix_tomb})

    ksg, hsg, clocksg, homesg = fresh("skip-suggestion-tombstone")
    sdg_c = suggestions.add(ksg, "commitment", "chat:sg-1", fields={"what": "Forgotten synthetic promise"}, now=T0)
    records.forget(ksg, ksg.store.get(sdg_c["id"]), now=T0 + 1)
    after_sug_tomb = suggestions.add(ksg, "commitment", "chat:sg-1", fields={"what": "Recreate synthetic promise"}, now=T0 + 2)
    sdg_p = suggestions.add(ksg, "project", "chat:sg-2", fields={"name": "Forgotten Synthetic Project", "summary": "Forgotten"}, now=T0 + 3)
    records.forget(ksg, ksg.store.get(sdg_p["id"]), now=T0 + 4)
    after_proj_tomb = suggestions.add(ksg, "project", "chat:sg-3", fields={"name": "forgotten synthetic project", "summary": "Recreate"}, now=T0 + 5)
    check("K9 a forgotten suggestion blocks recreation for commitment and project names with no pending suggestions (no cap masking)",
          after_sug_tomb is None and after_proj_tomb is None
          and not ksg.store.query("suggestion", state="pending")
          and len(ksg.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", "chat:sg-1"))) == 1
          and len(ksg.store.query("suggestion", natural_key=store_keys.suggestion_key("project", "Forgotten Synthetic Project"))) == 1,
          {"commitment": after_sug_tomb, "project": after_proj_tomb})

    kg_skip, hg_skip, clockg_skip, homeg_skip = fresh("skip-goal")
    kg_slug = goals.create(kg_skip, title="Synthetic Goal Venture", criteria="Synthetic", by="user", session_id="chat", now=T0)["goal_id"]
    g1 = suggestions.add(kg_skip, "project", "chat:goal-1", fields={"name": "synthetic goal venture", "summary": "S"}, now=T0 + 1)
    goals.update(kg_skip, kg_slug, {"status": "cancelled"}, by="user", now=T0 + 2)
    g2 = suggestions.add(kg_skip, "project", "chat:goal-1", fields={"name": "synthetic goal venture", "summary": "S"}, now=T0 + 3)
    check("K9 project add returns None when a goal with the same normalized title exists (active and cancelled), with no pending suggestions (no cap masking)",
          g1 is None and g2 is None and not kg_skip.store.query("suggestion")
          and not kg_skip.store.query("suggestion", natural_key=store_keys.suggestion_key("project", "synthetic goal venture")),
          {"goal_skips": [g1, g2]})

    kex, hex_, clockex, homeex = fresh("skip-explicit")
    c_ex = commitments.add(kex, "chat:expl-1", what="Explicit promise", now=T0)
    expl_open = suggestions.add(kex, "commitment", "chat:expl-1", fields={"what": "Maybe promise"}, now=T0 + 1)
    commitments.close(kex, c_ex["id"], "dropped", T0 + 2)
    expl_closed = suggestions.add(kex, "commitment", "chat:expl-1", fields={"what": "Maybe promise"}, now=T0 + 3)
    check("K9 explicit commitment skip returns None for open and dropped commitments, with no pending suggestions (no cap masking)",
          expl_open is None and expl_closed is None and not kex.store.query("suggestion")
          and not kex.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", "chat:expl-1")),
          {"explicit": [expl_open, expl_closed]})

    kc, hc, clockc, homec = fresh("cap-intake")
    for i in range(3):
        suggestions.add(kc, "commitment", f"chat:precap-{i}", fields={"what": f"Pre cap {i}"}, now=T0)
    m_cap = hc.add("chat", "user", "Maybe I should call the synthetic plumber.", T0 - 10)
    kc.tick()
    pc = seen(kc.build_packet("intake"))
    out_cap = submit(kc, pc, m_cap, {"disposition": "saved", "commitment": {"action": "suggest", "what": "Call the synthetic plumber"}})
    check("K9 pending cap via intake: the signal is disposed and no fourth suggestion is created",
          out_cap.get("state") == "disposed" and kc.store.query("signal", natural_key=m_cap)[0]["state"] == "disposed"
          and len(kc.store.query("suggestion", state="pending")) == 3
          and not kc.store.query("suggestion", natural_key=store_keys.suggestion_key("commitment", m_cap)),
          {"out": out_cap, "pending": len(kc.store.query("suggestion", state="pending"))})

    # -- F: tick due notices, blocked topic, budget, quiet hours, invalid prefs, TTL ------------------
    kf, hf, clockf, homef = fresh("due")
    due_c1 = utc(2026, 11, 3, 14, 30)
    s_c1 = suggestions.add(kf, "commitment", "chat:f-1", fields={"what": "Send the synthetic draft", "quote": "send the synthetic draft", "due_at": due_c1, "due_kind": "reminder"}, now=T0)
    s_c2 = suggestions.add(kf, "commitment", "chat:f-2", fields={"what": "Archive the synthetic box"}, now=T0 + 1)
    s_p1 = suggestions.add(kf, "project", "chat:f-3", fields={"name": "Synthetic Garden", "summary": "A community garden.", "questions": ["Which plot?"], "weekday": 3, "hour": 8}, now=T0 + 2)
    live_before = suggestions.live_pending(kf)
    first_tick = kf.tick(T0 + 10)
    n1 = kf.store.query("notice", natural_key=store_keys.suggestion_notice_key(s_c1["id"]))
    n2 = kf.store.query("notice", natural_key=store_keys.suggestion_notice_key(s_c2["id"]))
    np = kf.store.query("notice", natural_key=store_keys.suggestion_notice_key(s_p1["id"]))
    n1, n2, np = (x[0] if x else None for x in (n1, n2, np))
    text1 = f'You mentioned: "send the synthetic draft". Want me to remind you about "Send the synthetic draft" on Tue 3 Nov at 14:30?'
    text2 = f'You mentioned: "Archive the synthetic box". Want me to remind you about "Archive the synthetic box"?'
    check("K9 tick drafts exactly one ordinary tell notice per pending un-notified suggestion with key/topic/evidence/text and sets notified_at",
          live_before == [] and first_tick.get("suggestions") == 3 and "errors" not in first_tick
          and n1 and n2 and np and all(n["state"] == "scheduled" for n in (n1, n2, np))
          and n1["natural_key"] == store_keys.suggestion_notice_key(s_c1["id"])
          and n2["natural_key"] == store_keys.suggestion_notice_key(s_c2["id"])
          and np["natural_key"] == store_keys.suggestion_notice_key(s_p1["id"])
          and n1["payload"]["topic"] == notifier.COMMITMENT_SUGGESTION_TOPIC
          and n2["payload"]["topic"] == notifier.COMMITMENT_SUGGESTION_TOPIC
          and np["payload"]["topic"] == notifier.RESEARCH_TOPIC
          and n1["payload"]["evidence"] == [f"suggestion:{s_c1['id']}"]
          and np["payload"]["evidence"] == [f"suggestion:{s_p1['id']}"]
          and all(n["payload"]["priority"] == "ordinary" and n["payload"]["kind"] == "tell" for n in (n1, n2, np))
          and n1["payload"]["title"] == "Send the synthetic draft"
          and n2["payload"]["title"] == "Archive the synthetic box"
          and np["payload"]["title"] == "Synthetic Garden"
          and n1["payload"]["text"] == text1
          and n2["payload"]["text"] == text2 and " on " not in n2["payload"]["text"]
          and "You mentioned Synthetic Garden: A community garden." in np["payload"]["text"]
          and "weekly research brief every Thursday at 08:00" in np["payload"]["text"]
          and "Reply" not in np["payload"]["text"] and np["payload"]["reply"] == "yes_no" and n2["payload"]["reply"] == "yes_no"
          and all(kf.store.get(s["id"])["payload"]["notified_at"] == T0 + 10 for s in (s_c1, s_c2, s_p1)),
          {"tick": first_tick.get("suggestions"), "texts": [n and n["payload"]["text"] for n in (n1, n2, np)]})
    fv = {s["id"]: kf.store.get(s["id"])["version"] for s in (s_c1, s_c2, s_p1)}
    second_tick = kf.tick(T0 + 20)
    check("K9 second tick drafts nothing new and leaves suggestion versions unchanged",
          second_tick.get("suggestions") == 0 and len(kf.store.query("notice")) == 3
          and all(kf.store.get(i)["version"] == v for i, v in fv.items()),
          {"second": second_tick.get("suggestions"), "notices": len(kf.store.query("notice"))})

    kfb, hfb, clockfb, homefb = fresh("blocked", blocked_topics=["muse-commitment-suggestion"])
    sb = suggestions.add(kfb, "commitment", "chat:fb-1", fields={"what": "Blocked synthetic promise"}, now=T0)
    tickb = kfb.tick(T0 + 1)
    nb = kfb.store.query("notice", natural_key=store_keys.suggestion_notice_key(sb["id"]))[0]
    check("K9 blocked topic withdraws the suggestion notice with reason topic_blocked and still sets notified_at",
          tickb.get("suggestions") == 1 and nb["state"] == "withdrawn"
          and any(ev["reason"] == "topic_blocked" for ev in kfb.store.events(nb["id"]))
          and kfb.store.get(sb["id"])["payload"]["notified_at"] == T0 + 1,
          {"state": nb["state"], "reasons": [ev["reason"] for ev in kfb.store.events(nb["id"])]})

    kfz, hfz, clockfz, homefz = fresh("budget-off", ordinary_per_day=0)
    sz = suggestions.add(kfz, "commitment", "chat:fz-1", fields={"what": "No budget synthetic"}, now=T0)
    kfz.tick(T0 + 1)
    nz = kfz.store.query("notice", natural_key=store_keys.suggestion_notice_key(sz["id"]))[0]
    check("K9 ordinary_per_day=0 withdraws the suggestion notice with reason priority_off and still sets notified_at",
          nz["state"] == "withdrawn" and any(ev["reason"] == "priority_off" for ev in kfz.store.events(nz["id"]))
          and kfz.store.get(sz["id"])["payload"]["notified_at"] == T0 + 1,
          {"state": nz["state"], "reasons": [ev["reason"] for ev in kfz.store.events(nz["id"])]})

    kq, hq, clockq, homeq = fresh("quiet", start_hour=9, end_hour=22)
    late = utc(2026, 10, 29, 23, 0)
    clockq[0] = late
    sq = suggestions.add(kq, "commitment", "chat:q-1", fields={"what": "Quiet synthetic promise"}, now=late)
    kq.tick(late + 1)
    nq = kq.store.query("notice", natural_key=store_keys.suggestion_notice_key(sq["id"]))[0]
    check("K9 quiet hours schedule the suggestion notice for the next waking hour",
          nq["state"] == "scheduled" and nq["payload"]["next_eligible"] == utc(2026, 10, 30, 9)
          and kq.store.get(sq["id"])["payload"]["notified_at"] == late + 1,
          {"state": nq["state"], "next_eligible": nq["payload"].get("next_eligible")})

    ki, hi, clocki, homei = fresh("invalid-prefs")
    si = suggestions.add(ki, "commitment", "chat:i-1", fields={"what": "Invalid prefs synthetic"}, now=T0)
    (homei / "muse" / "PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse not-json -->\n# Preferences\n", encoding="utf-8")
    bad_tick = ki.tick(T0 + 1)
    after_bad = ki.store.get(si["id"])
    notices_bad = ki.store.query("notice")
    prefs_file(homei)
    good_tick = ki.tick(T0 + 2)
    after_good = ki.store.get(si["id"])
    notice_good = ki.store.query("notice", natural_key=store_keys.suggestion_notice_key(si["id"]))
    check("K9 invalid PROACTIVE_PREFERENCES.md fails the suggestions step leaving notified_at None and no notice; fixing prefs drafts it",
          "suggestions" in (bad_tick.get("errors") or {}) and after_bad["payload"]["notified_at"] is None
          and not notices_bad and "errors" not in good_tick and good_tick.get("suggestions") == 1
          and after_good["payload"]["notified_at"] == T0 + 2 and len(notice_good) == 1 and notice_good[0]["state"] == "scheduled",
          {"bad_errors": bad_tick.get("errors"), "good": good_tick.get("suggestions")})

    kt2, ht2, clockt2, homet2 = fresh("ttl")
    st = suggestions.add(kt2, "commitment", "chat:ttl-1", fields={"what": "Expire synthetic promise"}, now=T0)
    clockt2[0] = T0 + 5 * D
    kt2.tick()
    nt = kt2.store.query("notice", natural_key=store_keys.suggestion_notice_key(st["id"]))[0]
    clockt2[0] = T0 + 7 * D + 1
    kt2.tick()
    st_exp = kt2.store.get(st["id"])
    nt_exp = kt2.store.get(nt["id"])
    clockt2[0] = T0 + 7 * D + 2
    kt2.tick()
    check("K9 suggestion TTL at created+7d moves pending->expired, withdraws its unsent notice with reason suggestion_closed, and never re-drafts",
          st["deadline"] == T0 + 7 * D and st_exp["state"] == "expired"
          and nt_exp["state"] == "withdrawn"
          and any(ev["reason"] == "suggestion_closed" for ev in kt2.store.events(nt["id"]))
          and len(kt2.store.query("notice")) == 1,
          {"state": st_exp["state"], "notice": nt_exp["state"],
           "reasons": [ev["reason"] for ev in kt2.store.events(nt["id"])]})

    # -- G: accept commitment suggestion ------------------------------------------------------------
    kg, hg, clockg, homeg = fresh("accept-commitment")
    due_g = utc(2026, 11, 2, 9)
    sg = suggestions.add(kg, "commitment", "chat:g-1", fields={"what": "Send the synthetic report", "quote": "send the synthetic report", "due_at": due_g, "due_kind": "reminder"}, now=T0)
    kg.tick(T0 + 1)
    ng = kg.store.query("notice", natural_key=store_keys.suggestion_notice_key(sg["id"]))[0]
    fb_g = records.feedback(kg, kg.store.get(sg["id"]), "useful", now=T0 + 10)
    g_row = kg.store.get(sg["id"])
    g_commits = [c for c in kg.store.query("commitment") if c["payload"].get("signal_ref") == "chat:g-1"]
    g_c = g_commits[0] if g_commits else None
    ng_after = kg.store.get(ng["id"])
    check("K9 feedback useful on a commitment suggestion creates exactly one matching commitment, marks the suggestion accepted, withdraws its notice and records feedback",
          fb_g == {"result": "recorded", "id": sg["id"], "state": "accepted"}
          and g_row["state"] == "accepted" and g_row["payload"]["outcome"] == "accepted"
          and g_c is not None and g_row["payload"]["commitment_id"] == g_c["id"]
          and g_row["payload"]["feedback"] == {"value": "useful", "note": "", "at": T0 + 10}
          and len(g_commits) == 1 and g_c["payload"]["what"] == "Send the synthetic report"
          and g_c["payload"]["quote"] == "send the synthetic report" and g_c["payload"]["kind"] == "reminder"
          and g_c["payload"]["due_at"] == due_g and g_c["payload"]["signal_ref"] == "chat:g-1"
          and ng_after["state"] == "withdrawn"
          and any(ev["reason"] == "suggestion:accepted" for ev in kg.store.events(ng["id"])),
          {"fb": fb_g, "payload": g_row["payload"], "commitment": g_c and g_c["payload"]})
    gv, ge = g_row["version"], len(kg.store.events(sg["id"]))
    fb_g2 = records.feedback(kg, kg.store.get(sg["id"]), "useful", now=T0 + 11)
    acc_g2 = suggestions.accept(kg, sg["id"], now=T0 + 12)
    check("K9 accept replay (records.feedback and suggestions.accept) is idempotent: no new commitment, no version bump or event",
          fb_g2 == {"result": "recorded", "id": sg["id"], "state": "accepted"} and acc_g2["id"] == sg["id"]
          and acc_g2["state"] == "accepted" and kg.store.get(sg["id"])["version"] == gv
          and len(kg.store.events(sg["id"])) == ge
          and len([c for c in kg.store.query("commitment") if c["payload"].get("signal_ref") == "chat:g-1"]) == 1,
          {"replay": fb_g2, "version": [gv, kg.store.get(sg["id"])["version"]]})
    check("K9 accepted suggestion refuses not_useful/stop and dismiss with ValueError",
          raises(ValueError, lambda: records.feedback(kg, kg.store.get(sg["id"]), "not_useful", now=T0 + 13))
          and raises(ValueError, lambda: records.feedback(kg, kg.store.get(sg["id"]), "stop", now=T0 + 13))
          and raises(ValueError, lambda: suggestions.dismiss(kg, sg["id"], "not_useful", T0 + 13))
          and kg.store.get(sg["id"])["state"] == "accepted", {})
    sg2 = suggestions.add(kg, "commitment", "chat:g-2", fields={"what": "Dismissed synthetic promise"}, now=T0 + 20)
    kg.tick(T0 + 21)
    fb_d = records.feedback(kg, kg.store.get(sg2["id"]), "not_useful", now=T0 + 22)
    check("K9 dismissed suggestion refuses useful (feedback and accept) with ValueError",
          fb_d["state"] == "dismissed"
          and raises(ValueError, lambda: records.feedback(kg, kg.store.get(sg2["id"]), "useful", now=T0 + 23))
          and raises(ValueError, lambda: suggestions.accept(kg, sg2["id"], now=T0 + 23)), {"dismiss": fb_d})
    sg3 = suggestions.add(kg, "commitment", "chat:g-3", fields={"what": "Expired synthetic promise"}, now=T0 + 30)
    patch(kg.store, sg3["id"], "expired", expect=("pending",), reason="test", now=T0 + 31)
    check("K9 expired suggestion refuses useful and not_useful with ValueError",
          raises(ValueError, lambda: records.feedback(kg, kg.store.get(sg3["id"]), "useful", now=T0 + 32))
          and raises(ValueError, lambda: records.feedback(kg, kg.store.get(sg3["id"]), "not_useful", now=T0 + 32)), {})
    check("K9 unknown suggestion id raises KeyError from accept/dismiss",
          raises(KeyError, lambda: suggestions.accept(kg, "suggestion:missing", now=T0))
          and raises(KeyError, lambda: suggestions.dismiss(kg, "suggestion:missing", "not_useful", T0)), {})

    kdup, hdup, clockdup, homedup = fresh("accept-dup")
    sd1 = suggestions.add(kdup, "commitment", "chat:dup-1", fields={"what": "Dup open promise"}, now=T0)
    sd2 = suggestions.add(kdup, "commitment", "chat:dup-2", fields={"what": "Dup dropped promise"}, now=T0 + 1)
    kdup.tick(T0 + 2)
    nd1 = kdup.store.query("notice", natural_key=store_keys.suggestion_notice_key(sd1["id"]))[0]
    nd2 = kdup.store.query("notice", natural_key=store_keys.suggestion_notice_key(sd2["id"]))[0]
    cd1 = commitments.add(kdup, "chat:dup-1", what="Already promised one", now=T0 + 3)
    cd2 = commitments.add(kdup, "chat:dup-2", what="Already promised two", now=T0 + 4)
    commitments.close(kdup, cd2["id"], "dropped", T0 + 5)
    fb_dup = records.feedback(kdup, kdup.store.get(sd1["id"]), "useful", now=T0 + 6)
    d1_row = kdup.store.get(sd1["id"])
    nd1_after = kdup.store.get(nd1["id"])
    dv, de = d1_row["version"], len(kdup.store.events(sd1["id"]))
    fb_dup_replay = records.feedback(kdup, kdup.store.get(sd1["id"]), "useful", now=T0 + 7)
    fb_dup2 = records.feedback(kdup, kdup.store.get(sd2["id"]), "useful", now=T0 + 8)
    d2_row = kdup.store.get(sd2["id"])
    check("K9 accepting a suggestion when a commitment for the same signal exists (open or dropped) dismisses it as duplicate_commitment with duplicate_of and no second commitment",
          fb_dup == {"result": "recorded", "id": sd1["id"], "state": "dismissed"}
          and d1_row["state"] == "dismissed" and d1_row["payload"]["outcome"] == "dismissed"
          and d1_row["payload"]["reason"] == "duplicate_commitment"
          and d1_row["payload"]["duplicate_of"] == cd1["id"]
          and nd1_after["state"] == "withdrawn"
          and len([c for c in kdup.store.query("commitment") if c["payload"].get("signal_ref") == "chat:dup-1"]) == 1
          and fb_dup_replay == {"result": "recorded", "id": sd1["id"], "state": "dismissed"}
          and d1_row["version"] == dv and len(kdup.store.events(sd1["id"])) == de
          and fb_dup2["state"] == "dismissed" and d2_row["payload"]["reason"] == "duplicate_commitment"
          and d2_row["payload"]["duplicate_of"] == cd2["id"]
          and kdup.store.get(nd2["id"])["state"] == "withdrawn"
          and len([c for c in kdup.store.query("commitment") if c["payload"].get("signal_ref") == "chat:dup-2"]) == 1,
          {"dup1": d1_row["payload"], "dup2": d2_row["payload"], "replay": fb_dup_replay})

    # -- H: accept project suggestion ---------------------------------------------------------------
    kh, hh, clockh, homeh = fresh("accept-project")
    m_h1 = hh.add("chat", "user", "I run the Synthetic Orchard for the synthetic town.", T0 - 50)
    m_h2 = hh.add("chat", "user", "I run the Synthetic Default Project for synthetic work.", T0 - 40)
    kh.tick()
    sh = suggestions.add(kh, "project", m_h1, fields={"name": "Synthetic Orchard", "summary": "Apples for the synthetic town",
        "questions": ["Which apples?", "When to pick?"], "weekday": 2, "hour": 14}, now=T0)
    kh.tick(T0 + 1)
    nh = kh.store.query("notice", natural_key=store_keys.suggestion_notice_key(sh["id"]))[0]
    fb_h = records.feedback(kh, kh.store.get(sh["id"]), "useful", now=T0 + 60)
    slug_h = goals.slug_for("chat:" + " ".join("Synthetic Orchard".casefold().split()))
    h_row = kh.store.get(sh["id"])
    h_goal = goals.read(homeh, slug_h)
    h_record = h_goal[0] if h_goal else {}
    research = h_record.get("research") or {}
    brief_path = homeh / "muse" / "workspace" / "goals" / slug_h / "files" / "BRIEF.md"
    brief = brief_path.read_text(encoding="utf-8") if brief_path.exists() else ""
    check("K9 feedback useful on a project suggestion creates a user goal keyed by session+normalized title with research metadata and BRIEF.md, marks accepted and withdraws its notice",
          fb_h == {"result": "recorded", "id": sh["id"], "state": "accepted"}
          and slug_h == goals.slug_for("chat:synthetic orchard")
          and h_record.get("title") == "Synthetic Orchard" and h_record.get("created_by") == "user"
          and h_record.get("source_signal") is None and h_record.get("session_id") == "chat"
          and h_record.get("status") == "active"
          and h_goal is not None and suggestions.RESEARCH_CRITERIA in h_goal[1]
          and set(research) == {"weekday", "every_days", "hour", "next_at", "last_at", "last_due", "runs", "tried_at"}
          and research["weekday"] == 2 and research["hour"] == 14 and research["next_at"] > T0
          and research["last_at"] is None and research["runs"] == 0
          and brief_path.exists() and brief.startswith("# Synthetic Orchard")
          and "Apples for the synthetic town" in brief and "Proposed schedule" in brief
          and "Wednesday at 14:00" in brief and "- Which apples?" in brief and "- When to pick?" in brief
          and h_row["state"] == "accepted" and h_row["payload"]["outcome"] == "accepted"
          and h_row["payload"]["goal_id"] == slug_h
          and h_row["payload"]["feedback"]["value"] == "useful"
          and kh.store.get(nh["id"])["state"] == "withdrawn",
          {"slug": slug_h, "research": research, "brief": brief[:300], "payload": h_row["payload"]})
    hv, hev = h_row["version"], len(kh.store.events(sh["id"]))
    brief_bytes = brief_path.read_bytes()
    fb_h2 = records.feedback(kh, kh.store.get(sh["id"]), "useful", now=T0 + 61)
    acc_h2 = suggestions.accept(kh, sh["id"], now=T0 + 62)
    check("K9 project accept replay is idempotent: no duplicate goal or BRIEF.md error, no version bump or event",
          fb_h2 == {"result": "recorded", "id": sh["id"], "state": "accepted"} and acc_h2["id"] == sh["id"]
          and kh.store.get(sh["id"])["version"] == hv and len(kh.store.events(sh["id"])) == hev
          and len(kh.store.query("goal")) == 1 and brief_path.read_bytes() == brief_bytes,
          {"replay": fb_h2, "goals": len(kh.store.query("goal"))})
    h_goal_state = kh.store.get(f"goal:{slug_h}")
    fade_hold = goals.exempt(kh, h_record, T0 + 30 * D, set())
    fade_result = goals.fade(kh, T0 + 30 * D)
    open_h = goals.open_list(kh)
    check("K9 accepted project goal is exempt from fade (no fade question) and listed in goals.open_list",
          fade_hold is True and fade_result["asked"] == 0
          and not [n for n in kh.store.query("notice") if n["payload"].get("topic") == notifier.FADE_TOPIC]
          and {"id": slug_h, "title": "Synthetic Orchard"} in open_h and h_goal_state["state"] == "active",
          {"fade": fade_result, "open": open_h})
    now2 = T0 + 100
    sh2 = suggestions.add(kh, "project", m_h2, fields={"name": "Synthetic Default Project", "summary": "Defaults for synthetic work"}, now=now2)
    kh.tick(now2 + 1)
    fb_h2p = records.feedback(kh, kh.store.get(sh2["id"]), "useful", now=now2 + 2)
    slug_h2 = goals.slug_for("chat:" + " ".join("Synthetic Default Project".casefold().split()))
    h2_record = goals.read(homeh, slug_h2)[0]
    r2 = h2_record.get("research") or {}
    brief2_path = homeh / "muse" / "workspace" / "goals" / slug_h2 / "files" / "BRIEF.md"
    brief2 = brief2_path.read_text(encoding="utf-8") if brief2_path.exists() else ""
    check("K9 project suggestion without weekday/hour defaults to created local weekday at 09:00 and writes BRIEF.md without open questions",
          fb_h2p["state"] == "accepted" and slug_h2 == goals.slug_for("chat:synthetic default project")
          and h2_record.get("source_signal") is None and h2_record.get("session_id") == "chat"
          and r2.get("weekday") == 3 and r2.get("hour") == 9
          and r2.get("next_at") == utc(2026, 11, 5, 9)
          and brief2.startswith("# Synthetic Default Project") and "Defaults for synthetic work" in brief2
          and "Proposed schedule" in brief2 and "Thursday at 09:00" in brief2 and "Open questions" not in brief2,
          {"research": r2, "brief": brief2})

    kdg, hdg, clockdg, homedg = fresh("accept-dup-goal")
    m_dg = hdg.add("chat", "user", "I run the Synthetic Existing Venture for the town.", T0 - 50)
    m_rg = hdg.add("chat", "user", "I run the Synthetic Research Venture for the town.", T0 - 40)
    kdg.tick()
    name_dg = "Synthetic Existing Venture"
    slug_dg = goals.slug_for("chat:" + " ".join(name_dg.casefold().split()))
    sdg = suggestions.add(kdg, "project", m_dg, fields={"name": name_dg, "summary": "Duplicate synthetic summary", "questions": ["Q?"]}, now=T0 + 2)
    kdg.tick(T0 + 3)
    ndg = kdg.store.query("notice", natural_key=store_keys.suggestion_notice_key(sdg["id"]))[0]
    existing_dg = goals.create(kdg, title=name_dg, criteria="Existing synthetic criteria", by="user", session_id="chat", now=T0 + 4)
    existing_path = homedg / "muse" / "workspace" / "goals" / slug_dg / "GOAL.md"
    existing_before = existing_path.read_bytes()
    brief_dg_path = homedg / "muse" / "workspace" / "goals" / slug_dg / "files" / "BRIEF.md"
    fb_dg = records.feedback(kdg, kdg.store.get(sdg["id"]), "useful", now=T0 + 5)
    sdg_row = kdg.store.get(sdg["id"])
    sdg_v, sdg_e = sdg_row["version"], len(kdg.store.events(sdg["id"]))
    fb_dg_replay = records.feedback(kdg, kdg.store.get(sdg["id"]), "useful", now=T0 + 6)
    acc_dg_replay = suggestions.accept(kdg, sdg["id"], now=T0 + 7)
    check("K9 accepting a project suggestion when a non-research goal already has the same slug dismisses it as duplicate_goal without touching the goal or writing BRIEF.md",
          existing_dg["result"] == "created" and existing_dg["goal_id"] == slug_dg
          and fb_dg == {"result": "recorded", "id": sdg["id"], "state": "dismissed"}
          and sdg_row["state"] == "dismissed" and sdg_row["payload"]["outcome"] == "dismissed"
          and sdg_row["payload"]["reason"] == "duplicate_goal"
          and sdg_row["payload"]["duplicate_of"] == slug_dg
          and sdg_row["payload"]["feedback"]["value"] == "useful"
          and kdg.store.get(ndg["id"])["state"] == "withdrawn"
          and any(ev["reason"] == "suggestion:duplicate_goal" for ev in kdg.store.events(ndg["id"]))
          and existing_path.read_bytes() == existing_before
          and not (goals.read(homedg, slug_dg) or [{}])[0].get("research")
          and not brief_dg_path.exists()
          and len(kdg.store.query("goal")) == 1
          and fb_dg_replay == {"result": "recorded", "id": sdg["id"], "state": "dismissed"}
          and acc_dg_replay["id"] == sdg["id"] and acc_dg_replay["state"] == "dismissed"
          and kdg.store.get(sdg["id"])["version"] == sdg_v and len(kdg.store.events(sdg["id"])) == sdg_e,
          {"fb": fb_dg, "payload": sdg_row["payload"], "slug": slug_dg})
    name_rg = "Synthetic Research Venture"
    slug_rg = goals.slug_for("chat:" + " ".join(name_rg.casefold().split()))
    srg = suggestions.add(kdg, "project", m_rg, fields={"name": name_rg, "summary": "Research synthetic summary", "weekday": 4, "hour": 11}, now=T0 + 8)
    kdg.tick(T0 + 9)
    nrg = kdg.store.query("notice", natural_key=store_keys.suggestion_notice_key(srg["id"]))[0]
    seeded_research = {"weekday": 5, "every_days": None, "hour": 10, "next_at": T0 + 10 * D, "last_at": None, "last_due": None, "runs": 0, "tried_at": None}
    existing_rg = goals.create(kdg, title=name_rg, criteria="Existing research criteria", by="user", session_id="chat", extra={"research": seeded_research}, now=T0 + 10)
    fb_rg = records.feedback(kdg, kdg.store.get(srg["id"]), "useful", now=T0 + 11)
    srg_row = kdg.store.get(srg["id"])
    rg_record = goals.read(homedg, slug_rg)[0]
    rg_brief = homedg / "muse" / "workspace" / "goals" / slug_rg / "files" / "BRIEF.md"
    rg_brief_text = rg_brief.read_text(encoding="utf-8") if rg_brief.exists() else ""
    check("K9 accepting a project suggestion whose existing goal already has research metadata proceeds to accepted and writes BRIEF.md",
          existing_rg["goal_id"] == slug_rg and fb_rg == {"result": "recorded", "id": srg["id"], "state": "accepted"}
          and srg_row["state"] == "accepted" and srg_row["payload"]["outcome"] == "accepted"
          and srg_row["payload"]["goal_id"] == slug_rg
          and rg_record.get("research") == seeded_research
          and rg_brief.exists() and rg_brief_text.startswith(f"# {name_rg}")
          and "Friday at 11:00" in rg_brief_text
          and kdg.store.get(nrg["id"])["state"] == "withdrawn"
          and len(kdg.store.query("goal")) == 2,
          {"fb": fb_rg, "research": rg_record.get("research"), "payload": srg_row["payload"]})

    # -- I: dismiss suggestion ----------------------------------------------------------------------
    kid, hid, clockid, homeid = fresh("dismiss")
    si1 = suggestions.add(kid, "commitment", "chat:i-1", fields={"what": "Dismiss one"}, now=T0)
    si2 = suggestions.add(kid, "commitment", "chat:i-2", fields={"what": "Dismiss two"}, now=T0 + 1)
    kid.tick(T0 + 2)
    ni1 = kid.store.query("notice", natural_key=store_keys.suggestion_notice_key(si1["id"]))[0]
    ni2 = kid.store.query("notice", natural_key=store_keys.suggestion_notice_key(si2["id"]))[0]
    fb_i1 = records.feedback(kid, kid.store.get(si1["id"]), "not_useful", now=T0 + 5)
    i1_row = kid.store.get(si1["id"])
    iv, ie = i1_row["version"], len(kid.store.events(si1["id"]))
    fb_i1_replay = records.feedback(kid, kid.store.get(si1["id"]), "not_useful", now=T0 + 6)
    fb_i2 = records.feedback(kid, kid.store.get(si2["id"]), "stop", now=T0 + 7)
    i2_row = kid.store.get(si2["id"])
    check("K9 feedback not_useful and stop dismiss a suggestion with reason, feedback mark, withdrawn notice; same-value replay is a no-op",
          fb_i1 == {"result": "recorded", "id": si1["id"], "state": "dismissed"}
          and i1_row["state"] == "dismissed" and i1_row["payload"]["outcome"] == "dismissed"
          and i1_row["payload"]["reason"] == "not_useful"
          and i1_row["payload"]["feedback"] == {"value": "not_useful", "note": "", "at": T0 + 5}
          and kid.store.get(ni1["id"])["state"] == "withdrawn"
          and fb_i1_replay == {"result": "recorded", "id": si1["id"], "state": "dismissed"}
          and kid.store.get(si1["id"])["version"] == iv and len(kid.store.events(si1["id"])) == ie
          and fb_i2 == {"result": "recorded", "id": si2["id"], "state": "dismissed"}
          and i2_row["state"] == "dismissed" and i2_row["payload"]["reason"] == "stop"
          and i2_row["payload"]["feedback"] == {"value": "stop", "note": "", "at": T0 + 7}
          and kid.store.get(ni2["id"])["state"] == "withdrawn"
          and not kid.store.query("commitment") and not kid.store.query("goal"),
          {"i1": i1_row["payload"], "i2": i2_row["payload"]})

    # -- J: records.feedback edge cases and no notice_feedback pollution ---------------------------
    kj, hj, clockj, homej = fresh("feedback-edges")
    sj = suggestions.add(kj, "commitment", "chat:j-1", fields={"what": "Edge synthetic promise"}, now=T0)
    meta_before = kj.store.meta("notice_feedback", "missing")
    errs = {
        "answered": raises(ValueError, lambda: records.feedback(kj, kj.store.get(sj["id"]), "answered", note="x", now=T0 + 1)),
        "choice": raises(ValueError, lambda: records.feedback(kj, kj.store.get(sj["id"]), "useful", choice="x", now=T0 + 1)),
        "other": raises(ValueError, lambda: records.feedback(kj, kj.store.get(sj["id"]), "other", now=T0 + 1)),
    }
    row_j = kj.store.get(sj["id"])
    check("K9 records.feedback on a suggestion refuses answered, choice with useful and unknown values with ValueError; meta.notice_feedback stays untouched",
          all(errs.values()) and row_j["state"] == "pending" and kj.store.meta("notice_feedback", "missing") == meta_before
          and not kj.store.query("commitment") and not kj.store.query("goal"),
          {"errors": errs})
    fb_j = records.feedback(kj, kj.store.get(sj["id"]), "useful", now=T0 + 2)
    check("K9 suggestion feedback does not append to meta.notice_feedback",
          fb_j["state"] == "accepted" and kj.store.meta("notice_feedback", "missing") == "missing"
          and len(kj.store.query("commitment")) == 1, {"meta": kj.store.meta("notice_feedback", "missing")})

    # -- K: forget and tombstones -------------------------------------------------------------------
    kk, hk, clockk, homek = fresh("forget")
    sk1 = suggestions.add(kk, "commitment", "chat:k-1", fields={"what": "Send the synthetic note", "quote": "send the synthetic note", "due_at": utc(2026, 11, 2, 9), "due_kind": "reminder"}, now=T0)
    kk.tick(T0 + 1)
    nk1 = kk.store.query("notice", natural_key=store_keys.suggestion_notice_key(sk1["id"]))[0]
    fg1 = records.forget(kk, kk.store.get(sk1["id"]), now=T0 + 5)
    k1_row = kk.store.get(sk1["id"])
    k1_tombs = kk.store.query("tombstone", natural_key=sk1["natural_key"])
    kv, kev = k1_row["version"], len(kk.store.events(sk1["id"]))
    fg1_again = records.forget(kk, kk.store.get(sk1["id"]), now=T0 + 6)
    check("K9 forget on a pending suggestion scrubs text, sets forgotten, dismisses, withdraws its notice and writes one tombstone; a second forget is a no-op",
          fg1 == {"result": "forgotten", "id": sk1["id"]} and k1_row["state"] == "dismissed"
          and k1_row["payload"]["title"] == "" and k1_row["payload"]["what"] == ""
          and k1_row["payload"]["quote"] == "" and k1_row["payload"]["name"] == ""
          and k1_row["payload"]["summary"] == "" and k1_row["payload"]["questions"] == []
          and k1_row["payload"]["forgotten"] is True
          and len(k1_tombs) == 1 and k1_tombs[0]["payload"] == {"kind": "suggestion", "at": T0 + 5}
          and kk.store.get(nk1["id"])["state"] == "withdrawn"
          and any(ev["reason"] == "forget" for ev in kk.store.events(nk1["id"]))
          and fg1_again == {"result": "forgotten", "id": sk1["id"]}
          and kk.store.get(sk1["id"])["version"] == kv and len(kk.store.events(sk1["id"])) == kev
          and len(kk.store.query("tombstone", natural_key=sk1["natural_key"])) == 1,
          {"forget": fg1, "payload": k1_row["payload"], "tombstones": len(k1_tombs)})
    after_tomb = suggestions.add(kk, "commitment", "chat:k-1", fields={"what": "Recreate synthetic note"}, now=T0 + 7)
    check("K9 add after a suggestion tombstone returns None", after_tomb is None, {})
    sk2 = suggestions.add(kk, "commitment", "chat:k-2", fields={"what": "Accepted synthetic promise"}, now=T0 + 10)
    kk.tick(T0 + 11)
    records.feedback(kk, kk.store.get(sk2["id"]), "useful", now=T0 + 12)
    fg2 = records.forget(kk, kk.store.get(sk2["id"]), now=T0 + 13)
    k2_row = kk.store.get(sk2["id"])
    check("K9 forget on an accepted suggestion keeps state accepted but scrubs text and feedback and writes a tombstone",
          fg2["result"] == "forgotten" and k2_row["state"] == "accepted"
          and k2_row["payload"]["title"] == "" and k2_row["payload"]["what"] == ""
          and k2_row["payload"].get("feedback") is None and k2_row["payload"]["forgotten"] is True
          and len(kk.store.query("tombstone", natural_key=sk2["natural_key"])) == 1, {"payload": k2_row["payload"]})
    sk_fb = suggestions.add(kk, "commitment", "chat:k-fb", fields={"what": "Rated synthetic promise"}, now=T0 + 14)
    kk.tick(T0 + 15)
    records.feedback(kk, kk.store.get(sk_fb["id"]), "not_useful", now=T0 + 16)
    before_fb_forget = kk.store.get(sk_fb["id"])
    fg_fb = records.forget(kk, kk.store.get(sk_fb["id"]), now=T0 + 17)
    fb_row = kk.store.get(sk_fb["id"])
    check("K9 forget clears a recorded feedback mark (None) and scrubs text on a dismissed suggestion",
          before_fb_forget["payload"]["feedback"]["value"] == "not_useful"
          and fg_fb == {"result": "forgotten", "id": sk_fb["id"]} and fb_row["state"] == "dismissed"
          and fb_row["payload"].get("feedback") is None
          and fb_row["payload"]["title"] == "" and fb_row["payload"]["what"] == "" and fb_row["payload"]["forgotten"] is True
          and len(kk.store.query("tombstone", natural_key=sk_fb["natural_key"])) == 1,
          {"before": before_fb_forget["payload"].get("feedback"), "after": fb_row["payload"]})
    sig_entity = kk.store.create("signal", "chat:sig-1", {"session_id": "chat", "source": "cli", "created": T0, "excerpt": "Maybe synthetic project", "chars": 20, "attachment": False, "pointer": {}}, now=T0)
    sk3 = suggestions.add(kk, "commitment", "chat:sig-1", fields={"what": "Derived synthetic promise"}, now=T0 + 20)
    sk4 = suggestions.add(kk, "project", "chat:sig-1", fields={"name": "Derived Synthetic Project", "summary": "Derived project"}, now=T0 + 21)
    kk.tick(T0 + 22)
    nk3 = kk.store.query("notice", natural_key=store_keys.suggestion_notice_key(sk3["id"]))[0]
    nk4 = kk.store.query("notice", natural_key=store_keys.suggestion_notice_key(sk4["id"]))[0]
    fg_sig = records.forget(kk, kk.store.get(sig_entity["id"]), now=T0 + 23)
    d3, d4 = kk.store.get(sk3["id"]), kk.store.get(sk4["id"])
    check("K9 forgetting a source signal scrubs and tombstones derived suggestions of both kinds and withdraws their notices",
          fg_sig["result"] == "forgotten" and d3["state"] == "dismissed" and d3["payload"]["forgotten"] is True
          and d3["payload"]["title"] == "" and d3["payload"]["what"] == ""
          and d4["state"] == "dismissed" and d4["payload"]["forgotten"] is True
          and d4["payload"]["name"] == "" and d4["payload"]["summary"] == "" and d4["payload"]["questions"] == []
          and len(kk.store.query("tombstone", natural_key=sk3["natural_key"])) == 1
          and len(kk.store.query("tombstone", natural_key=sk4["natural_key"])) == 1
          and kk.store.get(nk3["id"])["state"] == "withdrawn" and kk.store.get(nk4["id"])["state"] == "withdrawn"
          and kk.store.get(sig_entity["id"])["payload"]["forgotten"] is True,
          {"d3": d3["payload"], "d4": d4["payload"]})

    # -- L: live_pending ----------------------------------------------------------------------------
    kl, hl, clockl, homel = fresh("live")
    empty_live = suggestions.live_pending(kl)
    sl1 = suggestions.add(kl, "commitment", "chat:l-1", fields={"what": "Live synthetic one", "quote": "live synthetic one", "due_at": utc(2026, 11, 2, 9), "due_kind": "reminder"}, now=T0)
    before_tick = suggestions.live_pending(kl)
    check("K9 live_pending is empty before notices exist (no tick/due yet)",
          empty_live == [] and before_tick == [], {"before": before_tick})
    old_cap = suggestions.PENDING_MAX
    suggestions.PENDING_MAX = 4
    try:
        sl2 = suggestions.add(kl, "project", "chat:l-2", fields={"name": "Live Project", "summary": "Live summary", "questions": ["Q?"], "weekday": 1, "hour": 10}, now=T0 + 1)
        sl3 = suggestions.add(kl, "commitment", "chat:l-3", fields={"what": "Live synthetic three"}, now=T0 + 2)
        sl4 = suggestions.add(kl, "commitment", "chat:l-4", fields={"what": "Live synthetic four"}, now=T0 + 3)
    finally:
        suggestions.PENDING_MAX = old_cap
    kl.tick(T0 + 10)
    live = suggestions.live_pending(kl)
    check("K9 live_pending returns up to three pending rows oldest first with commitment/project fields after tick",
          [r["id"] for r in live] == [sl1["id"], sl2["id"], sl3["id"]]
          and live[0] == {"id": sl1["id"], "kind": "commitment", "title": "Live synthetic one", "created": T0,
                          "what": "Live synthetic one", "quote": "live synthetic one", "due_at": utc(2026, 11, 2, 9), "due_kind": "reminder"}
          and live[1] == {"id": sl2["id"], "kind": "project", "title": "Live Project", "created": T0 + 1,
                          "name": "Live Project", "summary": "Live summary", "questions": ["Q?"], "weekday": 1, "hour": 10},
          {"live": live})
    snap = {e["id"]: (e["version"], len(kl.store.events(e["id"]))) for e in [*kl.store.query("suggestion"), *kl.store.query("notice")]}
    _ = suggestions.live_pending(kl)
    snap_after = {e["id"]: (e["version"], len(kl.store.events(e["id"]))) for e in [*kl.store.query("suggestion"), *kl.store.query("notice")]}
    check("K9 live_pending is read-only: suggestion and notice versions and events unchanged",
          snap == snap_after, {"changed": [i for i in snap if snap[i] != snap_after.get(i)]})
    records.feedback(kl, kl.store.get(sl1["id"]), "useful", now=T0 + 11)
    records.feedback(kl, kl.store.get(sl2["id"]), "not_useful", now=T0 + 12)
    patch(kl.store, sl3["id"], "expired", expect=("pending",), reason="test", now=T0 + 13)
    live_after = suggestions.live_pending(kl)
    check("K9 live_pending excludes accepted, dismissed and expired suggestions and drops them after resolution",
          [r["id"] for r in live_after] == [sl4["id"]] and live_after[0]["title"] == "Live synthetic four",
          {"after": live_after})
    klb, hlb, clocklb, homelb = fresh("live-blocked", blocked_topics=["muse-research"])
    suggestions.add(klb, "project", "chat:lb-1", fields={"name": "Blocked Project", "summary": "Blocked"}, now=T0)
    klb.tick(T0 + 1)
    check("K9 live_pending excludes a suggestion whose notice was withdrawn by a blocked topic",
          suggestions.live_pending(klb) == [], {"notice": klb.store.query("notice")})

    # -- M: no Store schema migration (old state-v2.db works unchanged) -----------------------------
    legacy_ddl = """
CREATE TABLE entity(id TEXT PRIMARY KEY, kind TEXT NOT NULL, natural_key TEXT NOT NULL, state TEXT NOT NULL,
  state_since REAL NOT NULL, deadline REAL, attempts INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
  payload_json TEXT NOT NULL, updated REAL NOT NULL);
CREATE INDEX entity_due ON entity(kind, state, deadline);
CREATE INDEX entity_key ON entity(kind, natural_key);
CREATE TABLE event(entity_id TEXT NOT NULL, at REAL NOT NULL, from_state TEXT, to_state TEXT NOT NULL, reason TEXT NOT NULL);
CREATE INDEX event_entity ON event(entity_id, at);
CREATE INDEX event_at ON event(at);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
    legacy_home = base / "legacy-home"
    (legacy_home / "muse").mkdir(parents=True)
    legacy_path = legacy_home / "muse" / "state-v2.db"
    with sqlite3.connect(legacy_path) as db:
        db.executescript(legacy_ddl)
        db.execute("PRAGMA user_version=1")
        db.execute("INSERT INTO entity VALUES(?,?,?,?,?,?,?,?,?,?)",
                   ("signal:legacy1", "signal", "chat:legacy", "new", T0, T0 + 72 * H, 0, 1,
                    json.dumps({"session_id": "chat", "source": "cli", "created": T0, "excerpt": "Synthetic legacy",
                                "chars": 16, "attachment": False, "pointer": {}}), T0))
        db.commit()
    legacy_store = StoreClass(legacy_path, clock=lambda: T0)
    seeded = legacy_store.get("signal:legacy1")
    kleg = Kernel(legacy_home, adapter=FakeHost(lambda: T0), store=legacy_store, clock=lambda: T0)
    leg_sug = suggestions.add(kleg, "commitment", "chat:legacy-new", fields={"what": "Legacy synthetic promise"}, now=T0)
    reopened = StoreClass(legacy_path, clock=lambda: T0)
    with sqlite3.connect(legacy_path) as db:
        tables = sorted(r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'"))
        entity_cols = [r[1] for r in db.execute("PRAGMA table_info(entity)")]
        event_cols = [r[1] for r in db.execute("PRAGMA table_info(event)")]
        meta_cols = [r[1] for r in db.execute("PRAGMA table_info(meta)")]
        version = db.execute("PRAGMA user_version").fetchone()[0]
    check("K9 no Store schema migration: SCHEMA stays 1 with unchanged entity/event/meta columns; a pre-existing DB opens, keeps seeded rows and stores suggestions",
          store_module.SCHEMA == 1
          and "suggestion" not in store_module.DDL
          and entity_cols == ["id", "kind", "natural_key", "state", "state_since", "deadline", "attempts", "version", "payload_json", "updated"]
          and event_cols == ["entity_id", "at", "from_state", "to_state", "reason"]
          and meta_cols == ["key", "value"] and tables == ["entity", "event", "meta"] and version == 1
          and seeded is not None and seeded["payload"]["excerpt"] == "Synthetic legacy"
          and leg_sug is not None and leg_sug["state"] == "pending"
          and reopened.get("signal:legacy1") is not None and reopened.get(leg_sug["id"]) is not None
          and reopened.get(leg_sug["id"])["payload"]["what"] == "Legacy synthetic promise",
          {"tables": tables, "entity_cols": entity_cols, "version": version})

    # -- N: why trace on a suggestion -----------------------------------------------------------------
    trace_row = why.trace(kl.store, T0 + 30, entity_id=sl4["id"])
    check("K9 why.trace resolves a suggestion entity: shell kind suggestion with events and no error",
          trace_row["shell"]["id"] == sl4["id"] and trace_row["shell"]["kind"] == "suggestion"
          and isinstance(trace_row["events"], list) and len(trace_row["events"]) >= 1
          and trace_row["shell"]["natural_key"] == sl4["natural_key"], {"shell": trace_row["shell"]})
    return kl


def part_commitment(base):
    """K1: explicit commitments/reminders from saved intake messages, validation, updates, due notices and forget."""
    from hermes_muse.kernel import commitments
    from hermes_muse.kernel.store import keys as store_keys

    def utc(y, m, d, h=0, mi=0):
        return datetime(y, m, d, h, mi, tzinfo=UTC).timestamp()

    def prefs_file(home_dir, **changes):
        prefs = {"start_hour": 9, "end_hour": 22, "ordinary_per_day": None, "time_sensitive_per_day": None,
                 "urgent_per_day": 50, "blocked_topics": [], **changes}
        (home_dir / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps(prefs) + " -->\n# Preferences\n", encoding="utf-8")

    def raises(exc_type, fn):
        try:
            fn()
        except exc_type:
            return True
        except Exception:
            return False
        return False

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base, {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])

    m1 = host.add("chat", "user", "I promise to send the synthetic report. Review the draft carefully before noon. password: hunter2xyz", T0 - 100)
    m2 = host.add("chat", "user", "Remind me to renew the synthetic badge before the end of the month.", T0 - 95)
    m3 = host.add("chat", "user", "Remind me to call the synthetic office at 18:00. We agreed to call before the deadline.", T0 - 90)
    m4 = host.add("chat", "user", "I need to mail the synthetic parcel by Monday. They asked to mail the SYNTHETIC parcel early.", T0 - 85)
    m5 = host.add("chat", "user", "I plan to tidy the synthetic shelf this weekend.", T0 - 80)
    mval = host.add("chat", "user", "Send the synthetic summary next week. Keep alpha beta in mind.", T0 - 75)
    mroll = host.add("chat", "user", "Rollback mention only.", T0 - 70)
    mup = host.add("chat", "user", "I will update the synthetic draft and send it soon. First draft ready.", T0 - 65)
    mupd = host.add("chat", "user", "Move the synthetic draft task forward.", T0 - 60)
    mdone = host.add("chat", "user", "The synthetic report is already sent.", T0 - 55)
    mdrop = host.add("chat", "user", "Drop the synthetic shelf task.", T0 - 50)
    captured = k.tick()
    p0 = seen(k.build_packet("intake"))
    check("K1 intake starts with no open commitments and packet schema accepts a commitment",
          captured.get("signals_captured") == 11 and p0["context"]["open_commitments"] == []
          and "commitment" in p0["schema"]["intake"]["properties"],
          {"captured": captured.get("signals_captured"), "open": p0["context"]["open_commitments"]})
    cschema = p0["schema"]["intake"]["properties"]["commitment"]
    check("K1 commitment schema declares exact fields, enums and length limits",
          set(cschema["properties"]) == {"action", "ref", "kind", "what", "quote", "due", "prepare", "repeat", "every_days", "output"}
          and cschema["required"] == [] and cschema["additionalProperties"] is False
          and cschema["properties"]["action"]["enum"] == ["add", "update", "done", "drop", "suggest"]
          and cschema["properties"]["kind"]["enum"] == ["commitment", "reminder"]
          and cschema["properties"]["what"]["maxLength"] == 300
          and cschema["properties"]["quote"]["maxLength"] == 500
          and cschema["properties"]["due"]["maxLength"] == 40
          and cschema["properties"]["ref"]["maxLength"] == 200, cschema)

    def submit(packet, ref, result, now=None):
        return k.submit(packet["id"], [{"ref": ref, **result}], now=clock[0] if now is None else now)[0]

    def row_for(ref, what):
        rows = k.store.query("commitment", natural_key=store_keys.commitment_key(ref, what))
        return rows[0] if rows else None

    due1 = utc(2026, 10, 30, 9)
    out1 = submit(p0, m1, {"disposition": "saved", "facts": ["sends report"], "commitment": {
        "action": "add", "kind": "commitment", "what": " Send the synthetic report ",
        "quote": "  review   the DRAFT carefully before   noon ", "due": "2026-10-30"}})
    c1 = row_for(m1, "Send the synthetic report")
    check("K1 add creates one dated commitment with exact payload, deadline and normalized quote match; signal disposed",
          out1.get("state") == "disposed" and c1 is not None and c1["state"] == "open"
          and set(c1["payload"]) == {"what", "quote", "kind", "due_at", "signal_ref", "created", "reminded_at", "timed"}
          and c1["payload"] == {"what": "Send the synthetic report",
                                "quote": "review   the DRAFT carefully before   noon", "kind": "commitment",
                                "due_at": due1, "signal_ref": m1, "created": T0, "reminded_at": None, "timed": False}
          and c1["natural_key"] == store_keys.commitment_key(m1, "Send the synthetic report")
          and c1["natural_key"] == store_keys.commitment_key(m1, "  SEND the synthetic   report ")
          and c1["deadline"] == due1 + 7 * D
          and k.store.query("signal", natural_key=m1)[0]["state"] == "disposed"
          and "hunter2xyz" not in json.dumps(c1["payload"]),
          {"out": out1, "payload": c1["payload"], "deadline": c1["deadline"]})

    due2 = utc(2026, 10, 31, 9)
    out2 = submit(p0, m2, {"disposition": "saved", "commitment": {
        "action": "add", "kind": "reminder", "what": "Renew the synthetic badge", "due": "2026-10-31"}})
    c2 = row_for(m2, "Renew the synthetic badge")
    check("K1 date-only due is 09:00 profile local time; reminder without quote stores quote None",
          out2.get("state") == "disposed" and c2 and c2["payload"]["due_at"] == due2
          and c2["payload"]["kind"] == "reminder" and c2["payload"]["quote"] is None
          and c2["deadline"] == due2 + 7 * D,
          {"payload": c2 and c2["payload"], "due2": due2, "deadline": c2 and c2["deadline"]})

    due3 = utc(2026, 10, 30, 18)
    out3 = submit(p0, m3, {"disposition": "saved", "commitment": {
        "action": "add", "kind": "reminder", "what": "Call the synthetic office",
        "quote": "call BEFORE the deadline", "due": "2026-10-30T18:00:00"}})
    c3 = row_for(m3, "Call the synthetic office")
    check("K1 naive ISO due uses profile time; stripped quote stored redacted",
          out3.get("state") == "disposed" and c3 and c3["payload"]["due_at"] == due3
          and c3["payload"]["quote"] == "call BEFORE the deadline" and c3["deadline"] == due3 + 7 * D,
          {"due": c3 and c3["payload"]["due_at"], "quote": c3 and c3["payload"]["quote"]})

    due4 = utc(2026, 11, 1, 16)
    out4 = submit(p0, m4, {"disposition": "saved", "commitment": {
        "action": "add", "kind": "reminder", "what": "Mail the synthetic parcel",
        "quote": "mail the SYNTHETIC parcel", "due": "2026-11-01T18:00:00+02:00"}})
    c4 = row_for(m4, "Mail the synthetic parcel")
    check("K1 aware ISO due preserves its offset (converted to epoch)",
          out4.get("state") == "disposed" and c4 and c4["payload"]["due_at"] == due4
          and c4["deadline"] == due4 + 7 * D,
          {"due": c4 and c4["payload"]["due_at"], "expected": due4})

    out5 = submit(p0, m5, {"disposition": "saved", "commitment": {
        "action": "add", "what": "Tidy the synthetic shelf"}})
    c5 = row_for(m5, "Tidy the synthetic shelf")
    check("K1 undated add defaults kind commitment, due None and created+14d deadline",
          out5.get("state") == "disposed" and c5 and c5["payload"]["kind"] == "commitment"
          and c5["payload"]["due_at"] is None and c5["payload"]["quote"] is None
          and c5["deadline"] == T0 + 14 * D,
          {"payload": c5 and c5["payload"], "deadline": c5 and c5["deadline"]})

    out_mup = submit(p0, mup, {"disposition": "saved", "commitment": {
        "action": "add", "what": "Draft first", "quote": "first draft ready", "due": "2026-11-02"}})
    cu = row_for(mup, "Draft first")
    clock[0] = T0 + H  # next intake period offers the still-new messages with the open commitments in context
    p1 = seen(k.build_packet("intake"))
    listed = p1["context"]["open_commitments"]
    check("K1 intake context lists open commitments (id, what, profile-local ISO due or None) up to 20",
          [x["id"] for x in listed] == [c1["id"], c3["id"], c2["id"], c4["id"], cu["id"], c5["id"]]
          and all(set(x) == {"id", "what", "due_at"} for x in listed)
          and listed[0]["what"] == "Send the synthetic report"
          and listed[0]["due_at"] == "2026-10-30T09:00:00+00:00"
          and listed[-1]["due_at"] is None and len(listed) <= commitments.OPEN_LISTED,
          listed)

    def bad(ref_val, commitment, disposition="saved"):
        out = k.submit(p1["id"], [{"ref": ref_val, "disposition": disposition, "commitment": commitment}], now=clock[0])[0]
        return out, k.store.query("signal", natural_key=ref_val)[0]["state"]

    bad_cases = {
        "not_saved": bad(mval, {"action": "add", "what": "x"}, "context"),
        "missing_action": bad(mval, {}),
        "bad_action": bad(mval, {"action": "bogus"}),
        "reminder_no_due": bad(mval, {"action": "add", "kind": "reminder", "what": "Do thing"}),
        "what_long": bad(mval, {"action": "add", "what": "w" * 301}),
        "what_blank": bad(mval, {"action": "add", "what": "   "}),
        "what_missing": bad(mval, {"action": "add"}),
        "quote_long": bad(mval, {"action": "add", "what": "Send the synthetic summary", "quote": "q" * 501}),
        "quote_type": bad(mval, {"action": "add", "what": "Send the synthetic summary", "quote": 7}),
        "quote_missing_text": bad(mval, {"action": "add", "what": "Send the synthetic summary", "quote": "gamma delta"}),
        "due_invalid": bad(mval, {"action": "add", "what": "Send the synthetic summary", "due": "not-a-date"}),
        "due_past": bad(mval, {"action": "add", "what": "Send the synthetic summary", "due": "2026-10-27"}),
        "due_future": bad(mval, {"action": "add", "what": "Send the synthetic summary", "due": "2027-10-30"}),
        "due_basic": bad(mval, {"action": "add", "what": "Send the synthetic summary", "due": "20261029"}),
        "add_with_ref": bad(mval, {"action": "add", "ref": c1["id"], "what": "Send the synthetic summary"}),
        "unknown_field": bad(mval, {"action": "add", "what": "Send the synthetic summary", "colour": "red"}),
        "update_foreign": bad(mval, {"action": "update", "ref": "commitment:foreign", "what": "x"}),
        "update_no_fields": bad(mval, {"action": "update", "ref": c5["id"]}),
        "update_quote_missing": bad(mval, {"action": "update", "ref": c5["id"], "quote": "not in that synthetic message"}),
        "update_reminder_no_due": bad(mval, {"action": "update", "ref": c5["id"], "kind": "reminder"}),
        "done_extra": bad(mval, {"action": "done", "ref": c5["id"], "what": "x"}),
        "drop_extra": bad(mval, {"action": "drop", "ref": c5["id"], "kind": "commitment"}),
        "done_missing_ref": bad(mval, {"action": "done"}),
    }
    expected_bits = {
        "not_saved": "disposition=saved", "missing_action": "commitment.action", "bad_action": "commitment.action",
        "reminder_no_due": "commitment.due", "what_long": "300", "what_blank": "commitment.what",
        "what_missing": "commitment.what", "quote_long": "500", "quote_type": "commitment.quote",
        "quote_missing_text": "commitment.quote must be text", "due_invalid": "commitment.due",
        "due_past": "commitment.due must be between", "due_future": "commitment.due must be between",
        "due_basic": "commitment.due",
        "add_with_ref": "commitment.ref", "unknown_field": "commitment.colour",
        "update_foreign": "not in context.open_commitments", "update_no_fields": "needs one of",
        "update_quote_missing": "commitment.quote must be text",
        "update_reminder_no_due": "commitment.due is required for a reminder",
        "done_extra": "accepts only action and ref", "drop_extra": "accepts only action and ref",
        "done_missing_ref": "commitment.ref",
    }
    check("K1 commitment validation errors are per item, field-named, and leave the signal new with no commitment",
          all(out.get("error") and expected_bits[name] in out["error"] and state == "new"
              for name, (out, state) in bad_cases.items())
          and not any(x["payload"].get("signal_ref") == mval for x in k.store.query("commitment")),
          {name: out.get("error") for name, (out, _) in bad_cases.items()})

    tomb_key = store_keys.commitment_key(mroll, "Atomic rollback")
    k.store.create("tombstone", tomb_key, {"kind": "commitment", "at": T0}, now=T0)
    roll = submit(p1, mroll, {"disposition": "saved", "commitment": {"action": "add", "what": "Atomic rollback"}})
    check("K1 add refused by a forgotten natural key rolls back the signal disposal (signal stays new)",
          "forgotten" in (roll.get("error") or "") and k.store.query("signal", natural_key=mroll)[0]["state"] == "new"
          and not k.store.query("commitment", natural_key=tomb_key),
          {"out": roll, "signal": k.store.query("signal", natural_key=mroll)[0]["state"]})

    val_result = {"disposition": "saved", "commitment": {"action": "add", "what": "Send the synthetic summary"}}
    val_first = submit(p1, mval, val_result)
    cval = row_for(mval, "Send the synthetic summary")
    val_sig = k.store.query("signal", natural_key=mval)[0]
    val_again = submit(p1, mval, val_result)
    val_sig2 = k.store.query("signal", natural_key=mval)[0]
    val_second = submit(p1, mval, {"disposition": "saved", "commitment": {"action": "add", "what": "A second commitment"}})
    check("K1 add replay on a disposed signal returns the existing commitment; a second different add on one signal errors",
          val_first.get("state") == "disposed" and cval and val_again.get("state") == "disposed"
          and val_sig2["version"] == val_sig["version"] and val_sig2["state"] == "disposed"
          and len(k.store.query("commitment", natural_key=store_keys.commitment_key(mval, "A second commitment"))) == 0
          and "already has a commitment" in (val_second.get("error") or "")
          and len([x for x in k.store.query("commitment") if x["payload"].get("signal_ref") == mval]) == 1,
          {"replay": val_again, "second": val_second, "signal_version": [val_sig["version"], val_sig2["version"]]})

    open1 = {x["id"] for x in listed}
    due_upd = utc(2026, 11, 3, 10)
    update_result = {"disposition": "saved", "commitment": {
        "action": "update", "ref": cu["id"], "kind": "reminder", "what": "  Revise   the synthetic draft ",
        "quote": "  UPDATE the synthetic draft ", "due": "2026-11-03T10:00:00Z"}}
    upd = submit(p1, mupd, update_result)
    cu_after = k.store.get(cu["id"])
    cu_sig = k.store.query("signal", natural_key=mupd)[0]
    upd_again = submit(p1, mupd, update_result)
    check("K1 update changes kind/what/quote/due, recomputes deadline and keeps the natural key; replay is a no-op",
          out_mup.get("state") == "disposed" and cu["id"] in open1 and upd.get("state") == "disposed"
          and cu_after["natural_key"] == cu["natural_key"] and cu_after["payload"]["kind"] == "reminder"
          and cu_after["payload"]["what"] == "Revise   the synthetic draft"
          and cu_after["payload"]["quote"] == "UPDATE the synthetic draft"
          and cu_after["payload"]["due_at"] == due_upd and cu_after["deadline"] == due_upd + 7 * D
          and cu_after["payload"]["reminded_at"] is None and upd_again.get("state") == "disposed"
          and k.store.get(cu["id"])["version"] == cu_after["version"]
          and k.store.query("signal", natural_key=mupd)[0]["version"] == cu_sig["version"],
          {"update": upd, "payload": cu_after["payload"], "deadline": cu_after["deadline"],
           "versions": [cu_after["version"], k.store.get(cu["id"])["version"]]})

    done_res = {"disposition": "saved", "commitment": {"action": "done", "ref": c1["id"]}}
    done = submit(p1, mdone, done_res)
    c1_done = k.store.get(c1["id"])
    done_again = submit(p1, mdone, done_res)
    drop_done = submit(p1, mdrop, {"disposition": "saved", "commitment": {"action": "drop", "ref": c1["id"]}})
    check("K1 done closes open->done idempotently; a different terminal action or update on a non-open commitment is refused",
          done.get("state") == "disposed" and c1_done["state"] == "done"
          and done_again.get("state") == "disposed" and k.store.get(c1["id"])["version"] == c1_done["version"]
          and "commitment is done, not open" in (drop_done.get("error") or "")
          and k.store.query("signal", natural_key=mdrop)[0]["state"] == "new",
          {"done": done, "again": done_again, "drop": drop_done})
    upd_done = submit(p1, mroll, {"disposition": "saved", "commitment": {"action": "update", "ref": c1["id"], "what": "x"}})
    check("K1 update on a closed commitment is refused and leaves the signal new",
          "commitment is done, not open" in (upd_done.get("error") or "")
          and k.store.query("signal", natural_key=mroll)[0]["state"] == "new", upd_done)

    drop_res = {"disposition": "saved", "commitment": {"action": "drop", "ref": c5["id"]}}
    drop = submit(p1, mdrop, drop_res)
    c5_drop = k.store.get(c5["id"])
    drop_again = submit(p1, mdrop, drop_res)
    check("K1 drop closes open->dropped idempotently and replay does not bump the version",
          drop.get("state") == "disposed" and c5_drop["state"] == "dropped"
          and drop_again.get("state") == "disposed" and k.store.get(c5["id"])["version"] == c5_drop["version"],
          {"drop": drop, "state": c5_drop["state"]})

    # -- due tick, preferences, blocked topic, update clears reminded_at, TTL and concurrency ----------------
    clock_d = [T0]
    host_d = FakeHost(lambda: clock_d[0])
    home_d = make_home(base / "due", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    kd = Kernel(home_d, adapter=host_d, clock=lambda: clock_d[0])
    d1 = utc(2026, 10, 30, 18)
    d2 = utc(2026, 10, 31, 9)
    d4 = utc(2026, 11, 2, 9)
    dnew = utc(2026, 11, 4, 9)
    dm1 = host_d.add("chat", "user", "Remind me to send the synthetic tax form. Include the reference code 42.", T0 - 50)
    dm2 = host_d.add("chat", "user", "I promised to water the synthetic plants.", T0 - 45)
    dm3 = host_d.add("chat", "user", "Remind me to book the synthetic room on 2026-10-31.", T0 - 40)
    dm4 = host_d.add("chat", "user", "Remind me to check the synthetic lease on 2026-11-02.", T0 - 35)
    kd.tick()
    pd = seen(kd.build_packet("intake"))
    for ref_d, result in (
            (dm1, {"disposition": "saved", "commitment": {"action": "add", "kind": "reminder",
                "what": "Send the synthetic tax form", "quote": "include the REFERENCE code 42", "due": "2026-10-30T18:00:00"}}),
            (dm2, {"disposition": "saved", "commitment": {"action": "add", "what": "Water the synthetic plants"}}),
            (dm3, {"disposition": "saved", "commitment": {"action": "add", "kind": "reminder",
                "what": "Book the synthetic room", "due": "2026-10-31"}}),
            (dm4, {"disposition": "saved", "commitment": {"action": "add", "kind": "reminder",
                "what": "Check the synthetic lease", "due": "2026-11-02"}})):
        kd.submit(pd["id"], [{"ref": ref_d, **result}], now=clock_d[0])
    cd1 = kd.store.query("commitment", natural_key=store_keys.commitment_key(dm1, "Send the synthetic tax form"))[0]
    cd2 = kd.store.query("commitment", natural_key=store_keys.commitment_key(dm2, "Water the synthetic plants"))[0]
    cd3 = kd.store.query("commitment", natural_key=store_keys.commitment_key(dm3, "Book the synthetic room"))[0]
    cd4 = kd.store.query("commitment", natural_key=store_keys.commitment_key(dm4, "Check the synthetic lease"))[0]

    def notices_for(eid):
        evidence = f"commitment:{eid}"
        return [n for n in kd.store.query("notice") if evidence in (n["payload"].get("evidence") or ())]

    clock_d[0] = d1 - 20 * 60  # an exact-time reminder is drafted 15 minutes ahead (v0.9.3), held until due_at
    before = kd.tick()
    check("K1 before due_at nothing is reminded",
          before.get("commitments") == 0 and not notices_for(cd1["id"]) and kd.store.get(cd1["id"])["payload"]["reminded_at"] is None,
          {"report": before.get("commitments"), "notices": len(notices_for(cd1["id"]))})

    clock_d[0] = d1
    rep = kd.tick()
    n1 = next((n for n in kd.store.query("notice", natural_key=store_keys.commitment_notice_key(cd1["id"], d1))), None)
    cd1b = kd.store.get(cd1["id"])
    check("K1 at due_at the tick drafts one ordinary tell with code text, key, topic and evidence; reminded_at set",
          rep.get("commitments") == 1 and n1 is not None and n1["state"] == "scheduled"
          and n1["payload"]["topic"] == notifier.COMMITMENT_TOPIC and n1["payload"]["kind"] == "tell"
          and n1["payload"]["priority"] == "ordinary" and n1["payload"]["evidence"] == [f"commitment:{cd1['id']}"]
          and n1["payload"]["text"] == 'Reminder: Send the synthetic tax form\nYou wrote: "include the REFERENCE code 42"'
          and n1["natural_key"] == f"commitment:{cd1['id']}:{float(d1)}"
          and cd1b["payload"]["reminded_at"] == d1 and cd2["payload"]["reminded_at"] is None
          and not notices_for(cd2["id"]) and notifier.COMMITMENT_TOPIC in notifier.CODE_TOPICS,
          {"notice": n1 and n1["payload"], "reminded": cd1b["payload"]["reminded_at"]})
    again = kd.tick()
    again_direct = commitments.due(kd, d1)
    check("K1 repeated tick/due drafts no duplicate and leaves the reminded commitment unchanged",
          again.get("commitments") == 0 and again_direct == 0 and len(notices_for(cd1["id"])) == 1
          and kd.store.get(cd1["id"])["version"] == cd1b["version"],
          {"next": again.get("commitments"), "direct": again_direct, "notices": len(notices_for(cd1["id"]))})

    (home_d / "muse" / "PROACTIVE_PREFERENCES.md").write_text("<!-- hermes-muse {\"start_hour\": \"nine\"} -->\n# Broken\n", encoding="utf-8")
    clock_d[0] = d2
    broken = kd.tick()
    cd3_b = kd.store.get(cd3["id"])
    check("K1 invalid preferences fail the commitments step without marking or drafting",
          "commitments" in (broken.get("errors") or {}) and cd3_b["state"] == "open"
          and cd3_b["payload"]["reminded_at"] is None and not notices_for(cd3["id"]),
          {"errors": broken.get("errors"), "reminded": cd3_b["payload"]["reminded_at"], "notices": len(notices_for(cd3["id"]))})
    prefs_file(home_d)
    repaired = kd.tick()
    cd3_c = kd.store.get(cd3["id"])
    check("K1 after repairing preferences the next tick drafts the due reminder once",
          repaired.get("commitments") == 1 and cd3_c["payload"]["reminded_at"] == d2 and len(notices_for(cd3["id"])) == 1,
          {"report": repaired.get("commitments"), "reminded": cd3_c["payload"]["reminded_at"]})

    prefs_file(home_d, blocked_topics=["muse-commitment"])
    clock_d[0] = d4
    blocked = kd.tick()
    cd4_b = kd.store.get(cd4["id"])
    blocked_notice = next((n for n in kd.store.query("notice", natural_key=store_keys.commitment_notice_key(cd4["id"], d4))), None)
    check("K1 blocked muse-commitment withdraws the reminder draft but still sets reminded_at",
          blocked.get("commitments") == 1 and cd4_b["payload"]["reminded_at"] == d4
          and blocked_notice is not None and blocked_notice["state"] == "withdrawn"
          and "topic_blocked" in [ev["reason"] for ev in kd.store.events(blocked_notice["id"])],
          {"report": blocked.get("commitments"), "reminded": cd4_b["payload"]["reminded_at"],
           "notice": blocked_notice and blocked_notice["state"]})
    prefs_file(home_d)

    clock_d[0] = utc(2026, 11, 1, 9)
    dm5 = host_d.add("chat", "user", "Move the synthetic tax form reminder to 2026-11-04.", clock_d[0] - 10)
    kd.tick()
    p_upd = seen(kd.build_packet("intake"))
    upd_d1 = kd.submit(p_upd["id"], [{"ref": dm5, "disposition": "saved", "commitment": {
        "action": "update", "ref": cd1["id"], "due": "2026-11-04"}}], now=clock_d[0])[0]
    cd1_after = kd.store.get(cd1["id"])
    check("K1 update due_at clears reminded_at, recomputes the deadline and withdraws the old unsent reminder",
          upd_d1.get("state") == "disposed" and cd1_after["payload"]["due_at"] == dnew
          and cd1_after["payload"]["reminded_at"] is None and cd1_after["deadline"] == dnew + 7 * D
          and kd.store.get(n1["id"])["state"] == "withdrawn"
          and "commitment:updated" in [ev["reason"] for ev in kd.store.events(n1["id"])],
          {"out": upd_d1, "payload": cd1_after["payload"], "deadline": cd1_after["deadline"],
           "old_notice": kd.store.get(n1["id"])["state"], "events": kd.store.events(n1["id"])})
    clock_d[0] = dnew
    new_tick = kd.tick()
    n1_new = next((n for n in kd.store.query("notice", natural_key=store_keys.commitment_notice_key(cd1["id"], dnew))), None)
    check("K1 after due_at changed the tick reminds again under a new notice key; undated commitment never notifies",
          new_tick.get("commitments") == 1 and n1_new is not None and n1_new["state"] == "scheduled"
          and kd.store.get(cd1["id"])["payload"]["reminded_at"] == dnew and len(notices_for(cd1["id"])) == 2
          and kd.store.get(cd2["id"])["payload"]["reminded_at"] is None and not notices_for(cd2["id"]),
          {"n1": n1_new and n1_new["natural_key"], "cd2": kd.store.get(cd2["id"])["payload"]})

    clock_d[0] = d2 + 7 * D
    ttl_tick = kd.tick()
    cd3_exp = kd.store.get(cd3["id"])
    check("K1 commitment deadline expires open->expired in Store.tick with reason ttl",
          cd3_exp["state"] == "expired" and cd3_exp["deadline"] is None
          and kd.store.events(cd3["id"])[-1]["reason"] == "ttl" and ttl_tick.get("errors") is None,
          {"state": cd3_exp["state"], "events": kd.store.events(cd3["id"])})
    extra = commitments.add(kd, "extra:ttl", kind="commitment", what="Temporary expiring commitment",
                            due_at=T0 + D, now=T0)
    first_expire = commitments.expire(kd, clock_d[0])
    second_expire = commitments.expire(kd, clock_d[0])
    check("K1 commitments.expire expires due rows idempotently",
          first_expire == 1 and second_expire == 0 and kd.store.get(extra["id"])["state"] == "expired",
          {"first": first_expire, "second": second_expire})

    clock_d[0] = T0 + 15 * D
    kd.tick()
    check("K1 undated and other open commitments expire at their deadlines",
          all(kd.store.get(cid)["state"] == "expired" for cid in (cd1["id"], cd2["id"], cd4["id"])),
          {cid: kd.store.get(cid)["state"] for cid in (cd1["id"], cd2["id"], cd4["id"])})

    clock_d[0] = T0 + 16 * D
    close_me = commitments.add(kd, "close:signal", kind="reminder", what="Close the synthetic reminder",
                                due_at=clock_d[0] - 60, now=T0)
    kd.tick()
    close_notices = notices_for(close_me["id"])
    close_notice = close_notices[0] if close_notices else None
    closed = commitments.close(kd, close_me["id"], "done", clock_d[0])
    check("K1 closing a commitment withdraws its unsent reminder with reason commitment:done",
          close_notice is not None and close_notice["state"] == "scheduled" and closed["state"] == "done"
          and kd.store.get(close_notice["id"])["state"] == "withdrawn"
          and "commitment:done" in [ev["reason"] for ev in kd.store.events(close_notice["id"])],
          {"closed": closed["state"],
           "notice": kd.store.get(close_notice["id"])["state"] if close_notice else None})

    # Concurrent ticks on one home draft exactly one reminder.
    clock_c = [d1]
    home_c = make_home(base / "concurrent", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    kc = Kernel(home_c, adapter=FakeHost(lambda: clock_c[0]), clock=lambda: clock_c[0])
    cc = commitments.add(kc, "conc:signal", kind="reminder", what="Concurrent synthetic reminder", due_at=d1, now=T0)
    barrier, outcomes = threading.Barrier(2), []
    def run_tick():
        other = Kernel(home_c, adapter=FakeHost(lambda: clock_c[0]), clock=lambda: clock_c[0])
        try:
            barrier.wait(5)
            outcomes.append(other.tick())
        except Exception as exc:
            outcomes.append({"exception": f"{type(exc).__name__}: {exc}"})
    threads = [threading.Thread(target=run_tick) for _ in range(2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(10)
    conc_notices = [n for n in kc.store.query("notice") if f"commitment:{cc['id']}" in (n["payload"].get("evidence") or ())]
    conc = kc.store.get(cc["id"])
    check("K1 concurrent ticks draft exactly one reminder and set reminded_at once",
          len(outcomes) == 2 and all(isinstance(x, dict) and "exception" not in x and "errors" not in x for x in outcomes)
          and len(conc_notices) == 1 and conc["payload"]["reminded_at"] == d1
          and sum(x.get("commitments", 0) for x in outcomes) == 1,
          {"outcomes": [x.get("commitments", x.get("exception")) for x in outcomes],
           "notices": len(conc_notices), "reminded": conc["payload"]["reminded_at"]})

    # -- feedback stop, forget and derived cleanup -----------------------------------------------------------
    clock_f = [T0]
    host_f = FakeHost(lambda: clock_f[0])
    home_f = make_home(base / "forget", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    kf = Kernel(home_f, adapter=host_f, clock=lambda: clock_f[0])
    fm1 = host_f.add("chat", "user", "Remind me to call the synthetic dentist on 2026-10-30 at 09:00. Call the SYNTHETIC dentist early.", T0 - 40)
    fm2 = host_f.add("chat", "user", "I promised to file the synthetic claim by 2026-10-30. File it CAREFULLY.", T0 - 35)
    fm3 = host_f.add("chat", "user", "I promised to return the synthetic library book by 2026-10-30. Do not forget the BOOKMARK.", T0 - 30)
    kf.tick()
    pf = seen(kf.build_packet("intake"))
    for ref_f, result in (
            (fm1, {"disposition": "saved", "commitment": {"action": "add", "kind": "reminder", "what": "Call the synthetic dentist",
                "quote": "call the SYNTHETIC dentist", "due": "2026-10-30T09:00:00"}}),
            (fm2, {"disposition": "saved", "commitment": {"action": "add", "kind": "reminder", "what": "File the synthetic claim",
                "quote": "file it CAREFULLY", "due": "2026-10-30T12:00:00"}}),
            (fm3, {"disposition": "saved", "commitment": {"action": "add", "kind": "reminder", "what": "Return the synthetic library book",
                "quote": "do not forget the BOOKMARK", "due": "2026-10-30T15:00:00"}})):
        kf.submit(pf["id"], [{"ref": ref_f, **result}], now=clock_f[0])
    cf1, cf2, cf3 = (kf.store.query("commitment", natural_key=store_keys.commitment_key(ref_f, what))[0]
                     for ref_f, what in ((fm1, "Call the synthetic dentist"), (fm2, "File the synthetic claim"),
                                         (fm3, "Return the synthetic library book")))
    clock_f[0] = utc(2026, 10, 30, 16)
    kf.tick()
    def fnotices(eid):
        return [n for n in kf.store.query("notice") if f"commitment:{eid}" in (n["payload"].get("evidence") or ())]
    check("K1 setup drafts three unsent reminders",
          all(len(fnotices(c["id"])) == 1 and fnotices(c["id"])[0]["state"] == "scheduled" for c in (cf1, cf2, cf3)),
          {c["id"]: [n["state"] for n in fnotices(c["id"])] for c in (cf1, cf2, cf3)})

    stopped = records.feedback(kf, cf1, "stop", now=clock_f[0])
    cf1_s = kf.store.get(cf1["id"])
    check("K1 feedback stop drops an open commitment and withdraws its unsent reminder",
          stopped["state"] == "dropped" and cf1_s["state"] == "dropped" and cf1_s["payload"]["feedback"]["value"] == "stop"
          and fnotices(cf1["id"])[0]["state"] == "withdrawn"
          and "user_feedback" in [ev["reason"] for ev in kf.store.events(fnotices(cf1["id"])[0]["id"])],
          {"result": stopped, "notice": fnotices(cf1["id"])[0]["state"]})
    cf2_s0 = kf.store.get(cf2["id"])
    forgotten2 = records.forget(kf, cf2_s0, now=clock_f[0])
    cf2_s = kf.store.get(cf2["id"])
    tomb2 = kf.store.query("tombstone", natural_key=cf2["natural_key"])
    check("K1 forget commitment scrubs what/quote, writes tombstone, drops the row and withdraws its unsent reminder",
          forgotten2 == {"result": "forgotten", "id": cf2["id"]} and cf2_s["state"] == "dropped"
          and cf2_s["payload"]["what"] == "" and cf2_s["payload"]["quote"] == ""
          and cf2_s["payload"]["forgotten"] is True and len(tomb2) == 1
          and tomb2[0]["payload"] == {"kind": "commitment", "at": clock_f[0]}
          and fnotices(cf2["id"])[0]["state"] == "withdrawn"
          and "forget" in [ev["reason"] for ev in kf.store.events(fnotices(cf2["id"])[0]["id"])],
          {"result": forgotten2, "payload": cf2_s["payload"], "tombstone": tomb2[0]["payload"] if tomb2 else None})
    refiled = raises(ValueError, lambda: commitments.add(kf, fm2, kind="reminder", what="File the synthetic claim",
                                                         due_at=utc(2026, 10, 30, 12), now=clock_f[0]))
    check("K1 forgotten commitment natural key refuses old evidence", refiled, {})
    cf2_v, cf2_ev = kf.store.get(cf2["id"])["version"], len(kf.store.events(cf2["id"]))
    records.forget(kf, kf.store.get(cf2["id"]), now=clock_f[0] + 1)
    check("K1 replaying forget on a forgotten commitment leaves version and event log unchanged",
          kf.store.get(cf2["id"])["version"] == cf2_v and len(kf.store.events(cf2["id"])) == cf2_ev,
          {"version": [cf2_v, kf.store.get(cf2["id"])["version"]], "events": [cf2_ev, len(kf.store.events(cf2["id"]))]})

    sig3 = kf.store.query("signal", natural_key=fm3)[0]
    forgotten3 = records.forget(kf, sig3, now=clock_f[0])
    cf3_s = kf.store.get(cf3["id"])
    sig3_s = kf.store.get(sig3["id"])
    tomb3 = kf.store.query("tombstone", natural_key=cf3["natural_key"])
    check("K1 forgetting a source signal scrubs/drops its derived commitment, tombstones its key and withdraws its reminder",
          forgotten3 == {"result": "forgotten", "id": sig3["id"]} and sig3_s["state"] == "disposed"
          and sig3_s["payload"]["excerpt"] == "" and sig3_s["payload"]["forgotten"] is True
          and cf3_s["state"] == "dropped" and cf3_s["payload"]["what"] == "" and cf3_s["payload"]["quote"] == ""
          and cf3_s["payload"]["forgotten"] is True and len(tomb3) == 1
          and tomb3[0]["payload"] == {"kind": "commitment", "at": clock_f[0]}
          and fnotices(cf3["id"])[0]["state"] == "withdrawn",
          {"signal": sig3_s["payload"], "commitment": cf3_s["payload"], "tombstone": tomb3[0]["payload"] if tomb3 else None})
    sig3_v, sig3_ev = kf.store.get(sig3["id"])["version"], len(kf.store.events(sig3["id"]))
    records.forget(kf, kf.store.get(sig3["id"]), now=clock_f[0] + 1)
    check("K1 replaying forget on a forgotten source signal leaves its version and event log unchanged",
          kf.store.get(sig3["id"])["version"] == sig3_v and len(kf.store.events(sig3["id"])) == sig3_ev,
          {"version": [sig3_v, kf.store.get(sig3["id"])["version"]], "events": [sig3_ev, len(kf.store.events(sig3["id"]))]})
    readd = raises(ValueError, lambda: commitments.add(kf, fm3, kind="reminder", what="Return the synthetic library book",
                                                       due_at=utc(2026, 10, 30, 15), now=clock_f[0]))
    forg_dropped = records.forget(kf, cf1_s, now=clock_f[0] + 1)
    cf1_forget = kf.store.get(cf1["id"])
    check("K1 old evidence cannot re-add a forgotten source commitment; forgetting a terminal commitment keeps its state and scrubs it",
          readd and forg_dropped["result"] == "forgotten" and cf1_forget["state"] == "dropped"
          and cf1_forget["payload"]["what"] == "" and cf1_forget["payload"]["quote"] == ""
          and cf1_forget["payload"]["forgotten"] is True,
          {"readd": readd, "payload": cf1_forget["payload"]})

    # -- K1 extra coverage: profile timezone, range boundaries, open-list cap, redaction, existing draft -------
    from datetime import timedelta
    IST = timezone(timedelta(hours=5, minutes=30))
    class TzHost(FakeHost):
        def now(self):
            return datetime.fromtimestamp(self.clock(), IST)

    clock_tz = [T0]
    host_tz = TzHost(lambda: clock_tz[0])
    home_tz = make_home(base / "tz", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    ktz = Kernel(home_tz, adapter=host_tz, clock=lambda: clock_tz[0])
    tz1 = host_tz.add("chat", "user", "Remind me to renew the synthetic pass next week.", T0 - 20)
    tz2 = host_tz.add("chat", "user", "Remind me to call the synthetic clinic at 18:30.", T0 - 18)
    tz3 = host_tz.add("chat", "user", "Keep password: hunter2xyz for the synthetic account.", T0 - 16)
    ktz.tick()
    ptz = seen(ktz.build_packet("intake"))
    ktz.submit(ptz["id"], [
        {"ref": tz1, "disposition": "saved", "commitment": {"action": "add", "kind": "reminder",
            "what": "Renew the synthetic pass", "due": "2026-11-10"}},
        {"ref": tz2, "disposition": "saved", "commitment": {"action": "add", "kind": "reminder",
            "what": "Call the synthetic clinic", "due": "2026-11-10T18:30:00"}},
        {"ref": tz3, "disposition": "saved", "commitment": {"action": "add", "what": "Keep password: hunter2xyz",
            "quote": "password: hunter2xyz"}}], now=clock_tz[0])
    ctz1 = ktz.store.query("commitment", natural_key=store_keys.commitment_key(tz1, "Renew the synthetic pass"))[0]
    ctz2 = ktz.store.query("commitment", natural_key=store_keys.commitment_key(tz2, "Call the synthetic clinic"))[0]
    ctz3 = next(x for x in ktz.store.query("commitment") if x["payload"].get("signal_ref") == tz3)
    tz_date = datetime(2026, 11, 10, 9, 0, tzinfo=IST).timestamp()
    tz_naive = datetime(2026, 11, 10, 18, 30, tzinfo=IST).timestamp()
    tz_listed = commitments.open_list(ktz)
    check("K1 date-only 09:00 and naive ISO due use the profile timezone; open list shows profile-local offset",
          ctz1["payload"]["due_at"] == tz_date and ctz2["payload"]["due_at"] == tz_naive
          and next(x for x in tz_listed if x["id"] == ctz1["id"])["due_at"] == "2026-11-10T09:00:00+05:30"
          and next(x for x in tz_listed if x["id"] == ctz2["id"])["due_at"] == "2026-11-10T18:30:00+05:30",
          {"date": ctz1["payload"]["due_at"], "naive": ctz2["payload"]["due_at"], "listed": tz_listed[:2]})
    check("K1 commitment what and quote are redacted before storing",
          ctz3["payload"]["what"] == "Keep password: [REDACTED]"
          and ctz3["payload"]["quote"] == "password: [REDACTED]"
          and "hunter2xyz" not in json.dumps(ctz3["payload"]), ctz3["payload"])

    clock_rb = [T0]
    host_rb = FakeHost(lambda: clock_rb[0])
    home_rb = make_home(base / "range", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    krb = Kernel(home_rb, adapter=host_rb, clock=lambda: clock_rb[0])
    rb1 = host_rb.add("chat", "user", "Synthetic range lower bound accepted.", T0 - 12)
    rb2 = host_rb.add("chat", "user", "Synthetic range lower bound rejected.", T0 - 11)
    rb3 = host_rb.add("chat", "user", "Synthetic range upper bound accepted.", T0 - 10)
    rb4 = host_rb.add("chat", "user", "Synthetic range upper bound rejected.", T0 - 9)
    rb5 = host_rb.add("chat", "user", "Synthetic range due too long.", T0 - 8)
    krb.tick()
    prb = seen(krb.build_packet("intake"))
    rb_out = krb.submit(prb["id"], [
        {"ref": rb1, "disposition": "saved", "commitment": {"action": "add", "what": "Lower accepted",
            "due": "2026-10-28T10:00:00"}},
        {"ref": rb2, "disposition": "saved", "commitment": {"action": "add", "what": "Lower rejected",
            "due": "2026-10-28T09:59:59"}},
        {"ref": rb3, "disposition": "saved", "commitment": {"action": "add", "what": "Upper accepted",
            "due": "2027-10-29T10:00:00"}},
        {"ref": rb4, "disposition": "saved", "commitment": {"action": "add", "what": "Upper rejected",
            "due": "2027-10-29T10:00:01"}},
        {"ref": rb5, "disposition": "saved", "commitment": {"action": "add", "what": "Due too long",
            "due": "2026-11-10" + " " * 32}}], now=clock_rb[0])
    rb_rows = {x["payload"]["signal_ref"]: x for x in krb.store.query("commitment")}
    check("K1 due range accepts exactly now-1d and now+1y boundaries, rejects outside and strings over 40 chars",
          [x.get("state") for x in rb_out] == ["disposed", None, "disposed", None, None]
          and rb_rows.get(rb1, {}).get("payload", {}).get("due_at") == T0 - D
          and rb_rows.get(rb3, {}).get("payload", {}).get("due_at") == T0 + 365 * D
          and "between yesterday" in (rb_out[1].get("error") or "")
          and "between yesterday" in (rb_out[3].get("error") or "")
          and "1–40 characters" in (rb_out[4].get("error") or "")
          and all(krb.store.query("signal", natural_key=r)[0]["state"] == "new" for r in (rb2, rb4, rb5)),
          {"out": [x.get("error") or x.get("state") for x in rb_out], "rows": sorted(rb_rows)})

    clock_cap = [T0]
    host_cap = FakeHost(lambda: clock_cap[0])
    home_cap = make_home(base / "cap", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    kcap = Kernel(home_cap, adapter=host_cap, clock=lambda: clock_cap[0])
    host_cap.add("chat", "user", "Synthetic cap trigger message.", T0 - 5)
    for i in range(22):
        commitments.add(kcap, f"cap:signal:{i:02d}", what=f"Cap commitment {i:02d}",
                        due_at=T0 + (i + 1) * D, now=T0)
    kcap.tick()
    pcap = seen(kcap.build_packet("intake"))
    cap_listed = pcap["context"]["open_commitments"]
    check("K1 context.open_commitments caps the list at 20 ordered by due time",
          len(cap_listed) == commitments.OPEN_LISTED == 20
          and [x["what"] for x in cap_listed] == [f"Cap commitment {i:02d}" for i in range(20)]
          and all(x["due_at"] == datetime.fromtimestamp(T0 + (i + 1) * D, UTC).isoformat()
                  for i, x in enumerate(cap_listed)),
          {"count": len(cap_listed), "first": cap_listed[0], "last": cap_listed[-1]})

    clock_ex = [T0]
    host_ex = FakeHost(lambda: clock_ex[0])
    home_ex = make_home(base / "existing", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    kex = Kernel(home_ex, adapter=host_ex, clock=lambda: clock_ex[0])
    exm = host_ex.add("chat", "user", "Remind me to water the synthetic fern.", T0 - 4)
    kex.tick()
    pex = seen(kex.build_packet("intake"))
    ex_due = T0 + 2 * D
    kex.submit(pex["id"], [{"ref": exm, "disposition": "saved", "commitment": {
        "action": "add", "kind": "reminder", "what": "Water the synthetic fern", "due": "2026-10-31T10:00:00"}}],
        now=clock_ex[0])
    cex = kex.store.query("commitment", natural_key=store_keys.commitment_key(exm, "Water the synthetic fern"))[0]
    clock_ex[0] = ex_due
    first_ex = kex.tick()
    ex_notice = kex.store.query("notice", natural_key=store_keys.commitment_notice_key(cex["id"], ex_due))[0]
    cleared = commitments.update(kex, cex["id"], due_at=ex_due, now=ex_due + 1)
    clock_ex[0] = ex_due + 2
    second_ex = kex.tick()
    cex_after = kex.store.get(cex["id"])
    ex_notices = [n for n in kex.store.query("notice") if f"commitment:{cex['id']}" in (n["payload"].get("evidence") or ())]
    check("K1 an already-existing reminder notice still gets reminded_at on the next tick without a duplicate",
          cex is not None and first_ex.get("commitments") == 1 and ex_notice["state"] == "scheduled"
          and cleared["payload"]["reminded_at"] is None and cleared["deadline"] == ex_due + 7 * D
          and second_ex.get("commitments") == 1 and cex_after["payload"]["reminded_at"] == ex_due + 2
          and len(ex_notices) == 1 and ex_notices[0]["id"] == ex_notice["id"]
          and ex_notices[0]["state"] == "scheduled",
          {"first": first_ex.get("commitments"), "second": second_ex.get("commitments"),
           "reminded": cex_after["payload"]["reminded_at"], "notices": len(ex_notices)})

    clock_g = [T0]
    host_g = FakeHost(lambda: clock_g[0])
    home_g = make_home(base / "goal_touch", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    kg = Kernel(home_g, adapter=host_g, clock=lambda: clock_g[0])
    from hermes_muse.kernel import goals
    gslug = goals.create(kg, title="Synthetic goal touch", criteria="Done", by="user", session_id="chat", now=T0)["goal_id"]
    mg = host_g.add("chat", "user", "Synthetic commitment tied to goal.", T0 - 10)
    mg_bad = host_g.add("chat", "user", "Synthetic failing commitment goal hint.", T0 - 9)
    kg.tick()
    pg = seen(kg.build_packet("intake"))
    goal0 = kg.store.get(f"goal:{gslug}")
    tomb_g = store_keys.commitment_key(mg_bad, "Rollback goal touch")
    kg.store.create("tombstone", tomb_g, {"kind": "commitment", "at": T0}, now=T0)
    bad_g = kg.submit(pg["id"], [{"ref": mg_bad, "disposition": "saved", "goal_hint": gslug,
        "commitment": {"action": "add", "what": "Rollback goal touch"}}], now=T0)[0]
    goal1 = kg.store.get(f"goal:{gslug}")
    check("K1 failing commitment with goal_hint leaves signal new and goal untouched",
          "forgotten" in (bad_g.get("error") or "")
          and kg.store.query("signal", natural_key=mg_bad)[0]["state"] == "new"
          and goal1["version"] == goal0["version"] and goal1["payload"] == goal0["payload"],
          {"out": bad_g, "signal": kg.store.query("signal", natural_key=mg_bad)[0]["state"]})
    calls = []
    real_touch = goals.touch_if_open
    from hermes_muse.kernel.store import Store as KernelStore
    def spy_touch(kk, slug, now, note=None):
        separate = KernelStore.for_home(kk.home, readonly=True)
        calls.append((slug, separate.query("signal", natural_key=mg)[0]["state"],
                      getattr(kk.store._local, "db", None) is not None))
        return real_touch(kk, slug, now, note)
    goals.touch_if_open = spy_touch
    try:
        ok_g = kg.submit(pg["id"], [{"ref": mg, "disposition": "saved", "goal_hint": gslug}], now=T0)[0]
    finally:
        goals.touch_if_open = real_touch
    goal2 = kg.store.get(f"goal:{gslug}")
    check("K1 goal touch runs after the signal disposal commits",
          ok_g.get("state") == "disposed" and calls == [(gslug, "disposed", False)]
          and goal2["version"] == goal0["version"] + 1,
          {"out": ok_g, "calls": calls, "version": [goal0["version"], goal2["version"]]})

    # Update what without a due time withdraws a drafted reminder and clears reminded_at so the next tick re-drafts.
    clock_ru = [T0]
    host_ru = FakeHost(lambda: clock_ru[0])
    home_ru = make_home(base / "reminded_update", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    kru = Kernel(home_ru, adapter=host_ru, clock=lambda: clock_ru[0])
    rum1 = host_ru.add("chat", "user", "Remind me to water the synthetic fern.", T0 - 30)
    rum2 = host_ru.add("chat", "user", "Use gentler wording for the synthetic fern reminder.", T0 - 25)
    kru.tick()
    pru = seen(kru.build_packet("intake"))
    due_ru = utc(2026, 10, 31, 10)
    kru.submit(pru["id"], [{"ref": rum1, "disposition": "saved", "commitment": {
        "action": "add", "kind": "reminder", "what": "Water the synthetic fern", "due": "2026-10-31T10:00:00"}}], now=clock_ru[0])
    cru = kru.store.query("commitment", natural_key=store_keys.commitment_key(rum1, "Water the synthetic fern"))[0]
    clock_ru[0] = due_ru
    kru.tick()
    old_ru = kru.store.query("notice", natural_key=store_keys.commitment_notice_key(cru["id"], due_ru))[0]
    pru2 = seen(kru.build_packet("intake"))
    upd_ru = kru.submit(pru2["id"], [{"ref": rum2, "disposition": "saved", "commitment": {
        "action": "update", "ref": cru["id"], "what": "Water the synthetic fern gently"}}], now=clock_ru[0])[0]
    cru_mid = kru.store.get(cru["id"])
    old_ru_after = kru.store.get(old_ru["id"])
    next_ru = kru.tick()
    ru_notices = [n for n in kru.store.query("notice")
                  if f"commitment:{cru['id']}" in (n["payload"].get("evidence") or ())]
    new_ru = next((n for n in ru_notices if n["state"] == "scheduled"), None)
    cru_end = kru.store.get(cru["id"])
    check("K1 update without due clears reminded_at after withdrawing the reminder so the next tick re-drafts new text",
          upd_ru.get("state") == "disposed" and old_ru_after["state"] == "withdrawn"
          and "commitment:updated" in [ev["reason"] for ev in kru.store.events(old_ru["id"])]
          and cru_mid["payload"]["what"] == "Water the synthetic fern gently"
          and cru_mid["payload"]["due_at"] == due_ru and cru_mid["payload"]["reminded_at"] is None
          and next_ru.get("commitments") == 1 and new_ru is not None and new_ru["id"] != old_ru["id"]
          and new_ru["payload"]["text"] == "Reminder: Water the synthetic fern gently"
          and cru_end["payload"]["reminded_at"] == due_ru,
          {"out": upd_ru, "mid": cru_mid["payload"], "next": next_ru.get("commitments"),
           "old": old_ru_after["state"], "new": new_ru and new_ru["payload"]["text"],
           "reminded": cru_end["payload"]["reminded_at"]})

    # A late replay of an update submit for an already-disposed signal must not revert a later update.
    clock_rp = [T0]
    host_rp = FakeHost(lambda: clock_rp[0])
    home_rp = make_home(base / "replay_update", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    krp = Kernel(home_rp, adapter=host_rp, clock=lambda: clock_rp[0])
    rp1 = host_rp.add("chat", "user", "Remind me to update the synthetic plan.", T0 - 30)
    rp2 = host_rp.add("chat", "user", "Rename the synthetic plan to v2.", T0 - 25)
    rp3 = host_rp.add("chat", "user", "Rename the synthetic plan to v3.", T0 - 20)
    krp.tick()
    prp = seen(krp.build_packet("intake"))
    krp.submit(prp["id"], [{"ref": rp1, "disposition": "saved", "commitment": {
        "action": "add", "kind": "reminder", "what": "Synthetic plan v1", "due": "2026-10-31"}}], now=clock_rp[0])
    crp = krp.store.query("commitment", natural_key=store_keys.commitment_key(rp1, "Synthetic plan v1"))[0]
    clock_rp[0] = T0 + H  # next intake period offers the remaining signals and the open commitment in context
    prp2 = seen(krp.build_packet("intake"))
    rp_u2 = {"disposition": "saved", "commitment": {"action": "update", "ref": crp["id"], "what": "Synthetic plan v2"}}
    rp_u3 = {"disposition": "saved", "commitment": {"action": "update", "ref": crp["id"], "what": "Synthetic plan v3"}}
    krp.submit(prp2["id"], [{"ref": rp2, **rp_u2}], now=clock_rp[0])
    krp.submit(prp2["id"], [{"ref": rp3, **rp_u3}], now=clock_rp[0])
    crp_v3 = krp.store.get(crp["id"])
    replay_rp = krp.submit(prp2["id"], [{"ref": rp2, **rp_u2}], now=clock_rp[0])[0]
    crp_end = krp.store.get(crp["id"])
    check("K1 replay of an update submit from a disposed signal does not revert a later update",
          replay_rp.get("state") == "disposed" and crp_v3["payload"]["what"] == "Synthetic plan v3"
          and crp_end["payload"]["what"] == "Synthetic plan v3" and crp_end["version"] == crp_v3["version"]
          and krp.store.query("signal", natural_key=rp2)[0]["state"] == "disposed",
          {"replay": replay_rp, "what": crp_end["payload"]["what"],
           "versions": [crp_v3["version"], crp_end["version"]]})
    return k


def part_annual_dates(base):
    """K3: annual dates from saved intake messages, validation, leads, timezone/year-wrap, feedback and forget."""
    from datetime import timedelta
    from hermes_muse.kernel import dates
    from hermes_muse.kernel.store import keys as store_keys

    def utc(y, m, d, h=0, mi=0):
        return datetime(y, m, d, h, mi, tzinfo=UTC).timestamp()

    def prefs_file(home_dir, **changes):
        prefs = {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "time_sensitive_per_day": None,
                 "urgent_per_day": 50, "blocked_topics": [], **changes}
        (home_dir / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps(prefs) + " -->\n# Preferences\n", encoding="utf-8")

    def raises(exc_type, fn):
        try:
            fn()
        except exc_type:
            return True
        except Exception:
            return False
        return False

    def new_kernel(name, **prefs):
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        home = make_home(base / name, {"ordinary_per_day": None, "time_sensitive_per_day": None,
                                       "urgent_per_day": 50, **prefs})
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        return k, host, home, clock

    # -- schema, creation, normalization, replay, rollback and validation -----------------------------
    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "intake", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    m_bday = host.add("chat", "user", "My synthetic birthday is on 11-12. Remember the SYNTHETIC birthday.", T0 - 100)
    m_anniv = host.add("chat", "user", "Our synthetic anniversary is 12-24.", T0 - 96)
    m_renew = host.add("chat", "user", "The synthetic renewal is due 01-15.", T0 - 92)
    m_deadline = host.add("chat", "user", "The synthetic deadline is 10-31.", T0 - 88)
    m_repeat = host.add("chat", "user", "Again: my synthetic birthday is on 11-12.", T0 - 84)
    m_leap = host.add("chat", "user", "Synthetic leap birthday on 02-29.", T0 - 80)
    m_red = host.add("chat", "user", "My synthetic secret birthday: password: hunter2xyz on 07-04. Keep password: hunter2xyz.", T0 - 76)
    m_one = host.add("chat", "user", "Synthetic one-date message.", T0 - 72)
    m_replay = host.add("chat", "user", "Synthetic replay birthday 08-08.", T0 - 68)
    mval = host.add("chat", "user", "Synthetic annual validation message.", T0 - 64)
    mctx = host.add("chat", "user", "Synthetic context birthday 05-05.", T0 - 60)
    m_roll = host.add("chat", "user", "Synthetic rollback birthday 03-04.", T0 - 56)
    captured = k.tick()
    p0 = seen(k.build_packet("intake"))
    aschema = p0["schema"]["intake"]["properties"]["annual_date"]
    check("K3 annual_date schema declares exact fields, enums, limits and required; context open counts unaffected",
          captured.get("signals_captured") == 12 and p0["context"]["open_commitments"] == [] and "open_goals" in p0["context"]
          and set(aschema["properties"]) == {"label", "month_day", "kind", "quote"}
          and aschema["required"] == ["label", "month_day", "kind"] and aschema["additionalProperties"] is False
          and aschema["properties"]["label"]["maxLength"] == 120
          and aschema["properties"]["month_day"]["maxLength"] == 5
          and aschema["properties"]["kind"]["enum"] == ["birthday", "anniversary", "renewal", "deadline"]
          and aschema["properties"]["quote"]["maxLength"] == 500,
          {"captured": captured.get("signals_captured"), "schema": aschema, "context": list(p0["context"])})

    def submit(packet, ref, result, now=None):
        return k.submit(packet["id"], [{"ref": ref, **result}], now=clock[0] if now is None else now)[0]

    def row_for(ref):
        rows = [e for e in k.store.query("annual_date") if e["payload"].get("signal_ref") == ref]
        return rows[0] if rows else None

    out_bday = submit(p0, m_bday, {"disposition": "saved", "annual_date": {
        "label": "  Synthetic Birthday ", "month_day": "11-12", "kind": "birthday",
        "quote": "the SYNTHETIC birthday"}})
    c_bday = row_for(m_bday)
    check("K3 birthday add creates active untimed row with exact payload and key; signal disposed",
          out_bday.get("state") == "disposed" and c_bday is not None and c_bday["state"] == "active"
          and c_bday["deadline"] is None and set(c_bday["payload"]) == set(dates.FIELDS)
          and c_bday["payload"] == {"label": "Synthetic Birthday", "month": 11, "day": 12, "kind": "birthday",
                                    "quote": "the SYNTHETIC birthday", "signal_ref": m_bday, "created": T0}
          and c_bday["natural_key"] == store_keys.annual_date_key("Synthetic Birthday", 11, 12, "birthday")
          and c_bday["natural_key"] == store_keys.annual_date_key("  SYNTHETIC   birthday ", 11, 12, "birthday")
          and c_bday["natural_key"].startswith("annual:") and len(c_bday["natural_key"]) == 31
          and k.store.query("signal", natural_key=m_bday)[0]["state"] == "disposed",
          {"out": out_bday, "payload": c_bday and c_bday["payload"], "deadline": c_bday and c_bday["deadline"]})

    out_anniv = submit(p0, m_anniv, {"disposition": "saved", "annual_date": {
        "label": "Synthetic anniversary", "month_day": "12-24", "kind": "anniversary"}})
    out_renew = submit(p0, m_renew, {"disposition": "saved", "annual_date": {
        "label": "Synthetic renewal", "month_day": "01-15", "kind": "renewal"}})
    out_deadline = submit(p0, m_deadline, {"disposition": "saved", "annual_date": {
        "label": "Synthetic deadline", "month_day": "10-31", "kind": "deadline"}})
    out_leap = submit(p0, m_leap, {"disposition": "saved", "annual_date": {
        "label": "Synthetic leap", "month_day": "02-29", "kind": "birthday"}})
    c_anniv, c_renew, c_deadline, c_leap = (row_for(r) for r in (m_anniv, m_renew, m_deadline, m_leap))
    check("K3 anniversary, renewal, deadline and Feb 29 annual dates store their kind and real month/day",
          all(o.get("state") == "disposed" for o in (out_anniv, out_renew, out_deadline, out_leap))
          and [(c["payload"]["kind"], c["payload"]["month"], c["payload"]["day"], c["payload"]["quote"])
               for c in (c_anniv, c_renew, c_deadline, c_leap)]
          == [("anniversary", 12, 24, None), ("renewal", 1, 15, None), ("deadline", 10, 31, None), ("birthday", 2, 29, None)]
          and all(c["deadline"] is None and c["state"] == "active" for c in (c_anniv, c_renew, c_deadline, c_leap))
          and dates.occurrence(2027, 2, 29).isoformat() == "2027-02-28"
          and dates.occurrence(2028, 2, 29).isoformat() == "2028-02-29",
          {"rows": [(c["payload"]["kind"], c["payload"]["month"], c["payload"]["day"]) for c in (c_anniv, c_renew, c_deadline, c_leap)]})

    out_red = submit(p0, m_red, {"disposition": "saved", "annual_date": {
        "label": "Keep password: hunter2xyz", "month_day": "07-04", "kind": "birthday",
        "quote": "keep password: hunter2xyz"}})
    c_red = row_for(m_red)
    check("K3 annual_date label and quote are redacted before storing",
          out_red.get("state") == "disposed" and c_red
          and c_red["payload"]["label"] == "Keep password: [REDACTED]"
          and c_red["payload"]["quote"] == "keep password: [REDACTED]"
          and "hunter2xyz" not in json.dumps(c_red["payload"]), c_red and c_red["payload"])

    bday_count = len(k.store.query("annual_date"))
    out_repeat = submit(p0, m_repeat, {"disposition": "saved", "annual_date": {
        "label": "synthetic birthday", "month_day": "11-12", "kind": "birthday"}})
    c_bday_again = row_for(m_repeat)
    check("K3 repeat mention of the same annual date returns the existing row and disposes the signal",
          out_repeat.get("state") == "disposed" and c_bday_again is None
          and len(k.store.query("annual_date")) == bday_count
          and len(k.store.query("annual_date", natural_key=c_bday["natural_key"])) == 1,
          {"out": out_repeat, "rows": len(k.store.query("annual_date"))})

    out_one1 = submit(p0, m_one, {"disposition": "saved", "annual_date": {
        "label": "Synthetic first date", "month_day": "04-04", "kind": "anniversary"}})
    out_one2 = submit(p0, m_one, {"disposition": "saved", "annual_date": {
        "label": "Synthetic second date", "month_day": "05-05", "kind": "anniversary"}})
    check("K3 a second different annual_date on the same signal errors and creates no second row",
          out_one1.get("state") == "disposed" and "already has an annual date" in (out_one2.get("error") or "")
          and not [e for e in k.store.query("annual_date") if e["payload"].get("signal_ref") == m_one
                   and e["payload"]["label"] == "Synthetic second date"],
          {"first": out_one1, "second": out_one2})

    replay_result = {"disposition": "saved", "annual_date": {
        "label": "Synthetic replay", "month_day": "08-08", "kind": "birthday"}}
    first_rep = submit(p0, m_replay, replay_result)
    c_replay = row_for(m_replay)
    sig_rep = k.store.query("signal", natural_key=m_replay)[0]
    second_rep = submit(p0, m_replay, replay_result)
    sig_rep2 = k.store.query("signal", natural_key=m_replay)[0]
    check("K3 replay of the same annual_date submit on a disposed signal returns existing state without version churn",
          first_rep.get("state") == "disposed" and second_rep.get("state") == "disposed" and c_replay
          and k.store.get(c_replay["id"])["version"] == c_replay["version"]
          and sig_rep2["version"] == sig_rep["version"] and sig_rep2["state"] == "disposed",
          {"replay": second_rep, "signal_versions": [sig_rep["version"], sig_rep2["version"]]})

    out_ctx = submit(p0, mctx, {"disposition": "context", "annual_date": {
        "label": "Synthetic context", "month_day": "05-05", "kind": "birthday"}})
    check("K3 annual_date is allowed only with disposition=saved and leaves the signal new",
          "annual_date is allowed only with disposition=saved" in (out_ctx.get("error") or "")
          and k.store.query("signal", natural_key=mctx)[0]["state"] == "new" and row_for(mctx) is None, out_ctx)

    bad_payloads = {
        "not_object": ("not an object", "annual_date must be an object"),
        "extra_field": ({"label": "X", "month_day": "01-02", "kind": "birthday", "colour": "red"},
                        "annual_date.colour is not a field; fields: label, month_day, kind, quote"),
        "missing_label": ({"month_day": "01-02", "kind": "birthday"}, "annual_date.label is required"),
        "label_type": ({"label": 7, "month_day": "01-02", "kind": "birthday"}, "annual_date.label must be a string"),
        "label_blank": ({"label": "   ", "month_day": "01-02", "kind": "birthday"}, "annual_date.label must not be empty"),
        "label_long": ({"label": "l" * 121, "month_day": "01-02", "kind": "birthday"}, "at most 120"),
        "missing_month_day": ({"label": "X", "kind": "birthday"}, "annual_date.month_day is required"),
        "md_single": ({"label": "X", "month_day": "1-1", "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "md_year": ({"label": "X", "month_day": "2026-01-01", "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "md_slash": ({"label": "X", "month_day": "01/01", "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "md_type": ({"label": "X", "month_day": 7, "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "md_month13": ({"label": "X", "month_day": "13-01", "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "md_month00": ({"label": "X", "month_day": "00-10", "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "md_feb30": ({"label": "X", "month_day": "02-30", "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "md_apr31": ({"label": "X", "month_day": "04-31", "kind": "birthday"}, "annual_date.month_day must be MM-DD"),
        "missing_kind": ({"label": "X", "month_day": "01-02"}, "annual_date.kind is required"),
        "kind_bad": ({"label": "X", "month_day": "01-02", "kind": "holiday"},
                     "annual_date.kind must be one of birthday, anniversary, renewal, deadline"),
        "quote_type": ({"label": "X", "month_day": "01-02", "kind": "birthday", "quote": 7},
                       "annual_date.quote must be a string"),
        "quote_long": ({"label": "X", "month_day": "01-02", "kind": "birthday", "quote": "q" * 501}, "at most 500"),
        "quote_missing": ({"label": "X", "month_day": "01-02", "kind": "birthday", "quote": "gamma delta"},
                          "annual_date.quote must be text from the message excerpt"),
    }
    bad_results = {name: (submit(p0, mval, {"disposition": "saved", "annual_date": payload}), expected)
                   for name, (payload, expected) in bad_payloads.items()}
    check("K3 annual_date validation errors are per item, field-named, and leave the signal new with no row",
          all(out.get("error") and expected in out["error"] for out, expected in bad_results.values())
          and k.store.query("signal", natural_key=mval)[0]["state"] == "new" and row_for(mval) is None,
          {name: out.get("error") for name, (out, _) in bad_results.items()})

    check("K3 dates.add validates kind and real calendar month/day directly",
          raises(ValueError, lambda: dates.add(k, "direct:bad-date", label="X", month=2, day=30, kind="birthday", now=T0))
          and raises(ValueError, lambda: dates.add(k, "direct:bad-kind", label="X", month=2, day=3, kind="holiday", now=T0))
          and raises(ValueError, lambda: dates.add(k, "direct:bad-label", label="   ", month=2, day=3, kind="birthday", now=T0)),
          {})

    gres = goals.create(k, title="Synthetic annual goal", criteria="Done", by="user", session_id="chat", now=T0)
    gslug = gres["goal_id"]
    goal0 = k.store.get(f"goal:{gslug}")
    tomb_key = store_keys.annual_date_key("Rollback birthday", 3, 4, "birthday")
    k.store.create("tombstone", tomb_key, {"kind": "annual_date", "at": T0}, now=T0)
    roll = submit(p0, m_roll, {"disposition": "saved", "goal_hint": gslug, "annual_date": {
        "label": "Rollback birthday", "month_day": "03-04", "kind": "birthday"}})
    goal1 = k.store.get(f"goal:{gslug}")
    check("K3 tombstone refusal rolls back the signal disposal and leaves the goal untouched",
          "forgotten" in (roll.get("error") or "")
          and k.store.query("signal", natural_key=m_roll)[0]["state"] == "new"
          and not k.store.query("annual_date", natural_key=tomb_key)
          and goal1["version"] == goal0["version"] and goal1["payload"] == goal0["payload"],
          {"out": roll, "signal": k.store.query("signal", natural_key=m_roll)[0]["state"],
           "goal_versions": [goal0["version"], goal1["version"]]})

    # -- leads: birthday 14/1/0, once per lead/year, next occurrence year ---------------------------------
    kt, host_t, home_t, clock_t = new_kernel("leads")
    b = dates.add(kt, "sig:bday-lead", label="Synthetic birthday", month=11, day=12, kind="birthday", now=T0)
    check("K3 annual_date entity has no deadline", b["deadline"] is None and b["state"] == "active", b)
    clock_t[0] = utc(2026, 10, 29, 10)
    r14 = kt.tick()
    n14 = kt.store.query("notice", natural_key=store_keys.annual_date_notice_key(b["id"], 2026, 14))
    n = n14[0] if n14 else None
    check("K3 lead 14 drafts one ordinary tell with code text, key, topic, evidence and title",
          r14.get("dates") == 1 and len(n14) == 1 and n["state"] == "scheduled"
          and n["natural_key"] == f"annual_date:{b['id']}:2026:14"
          and n["payload"]["topic"] == notifier.DATES_TOPIC == "muse-dates"
          and notifier.DATES_TOPIC in notifier.CODE_TOPICS
          and n["payload"]["kind"] == "tell" and n["payload"]["priority"] == "ordinary"
          and n["payload"]["evidence"] == [f"annual_date:{b['id']}"]
          and n["payload"]["title"] == "Synthetic birthday"
          and n["payload"]["text"] == "Synthetic birthday: birthday in 14 days (2026-11-12)"
          and n["deadline"] is not None,
          {"report": r14.get("dates"), "notice": n and n["payload"], "key": n and n["natural_key"]})
    r_again = kt.tick()
    r_oct30 = (clock_t.__setitem__(0, utc(2026, 10, 30, 10)), kt.tick())[1]
    r_nov10 = (clock_t.__setitem__(0, utc(2026, 11, 10, 10)), kt.tick())[1]
    check("K3 repeated tick and non-lead days draft no duplicate or extra notice",
          r_again.get("dates") == 0 and r_oct30.get("dates") == 0 and r_nov10.get("dates") == 0
          and len([x for x in kt.store.query("notice")
                   if f"annual_date:{b['id']}" in (x["payload"].get("evidence") or ())]) == 1,
          {"reports": [r_again.get("dates"), r_oct30.get("dates"), r_nov10.get("dates")]})
    clock_t[0] = utc(2026, 11, 11, 10)
    r1 = kt.tick()
    clock_t[0] = utc(2026, 11, 12, 10)
    r0 = kt.tick()
    n1 = kt.store.query("notice", natural_key=store_keys.annual_date_notice_key(b["id"], 2026, 1))
    n0 = kt.store.query("notice", natural_key=store_keys.annual_date_notice_key(b["id"], 2026, 0))
    check("K3 lead 1 and lead 0 draft on their exact local days with distinct keys",
          r1.get("dates") == 1 and r0.get("dates") == 1 and len(n1) == 1 and len(n0) == 1
          and "tomorrow" in n1[0]["payload"]["text"] and "today" in n0[0]["payload"]["text"]
          and "(2026-11-12)" in n0[0]["payload"]["text"],
          {"r1": r1.get("dates"), "r0": r0.get("dates"), "texts": [n1[0]["payload"]["text"], n0[0]["payload"]["text"]]})
    clock_t[0] = utc(2026, 11, 13, 10)
    r_after = kt.tick()
    clock_t[0] = utc(2027, 10, 29, 10)
    r_next = kt.tick()
    n_next = kt.store.query("notice", natural_key=store_keys.annual_date_notice_key(b["id"], 2027, 14))
    check("K3 the day after and later non-lead days draft nothing; next year lead 14 drafts for the next occurrence year",
          r_after.get("dates") == 0 and r_next.get("dates") == 1 and len(n_next) == 1
          and n_next[0]["natural_key"] == f"annual_date:{b['id']}:2027:14"
          and "(2027-11-12)" in n_next[0]["payload"]["text"],
          {"after": r_after.get("dates"), "next": r_next.get("dates"), "key": n_next and n_next[0]["natural_key"]})

    # renewal/deadline: 7/1/0 days only
    kr, hr, home_r, clock_r = new_kernel("leads_renewal")
    dl = dates.add(kr, "sig:deadline-lead", label="Synthetic deadline", month=1, day=15, kind="deadline", now=utc(2027, 1, 1, 10))
    clock_r[0] = utc(2027, 1, 1, 10)
    rdl0 = kr.tick()
    clock_r[0] = utc(2027, 1, 8, 10)
    rdl7 = kr.tick()
    clock_r[0] = utc(2027, 1, 14, 10)
    rdl1 = kr.tick()
    clock_r[0] = utc(2027, 1, 15, 10)
    rdl_0 = kr.tick()
    dl_notices = [x for x in kr.store.query("notice") if f"annual_date:{dl['id']}" in (x["payload"].get("evidence") or ())]
    check("K3 renewal/deadline drafts only at leads 7/1/0 and never at 14",
          rdl0.get("dates") == 0 and rdl7.get("dates") == 1 and rdl1.get("dates") == 1 and rdl_0.get("dates") == 1
          and sorted(x["natural_key"] for x in dl_notices)
          == sorted(store_keys.annual_date_notice_key(dl["id"], 2027, lead) for lead in (7, 1, 0)),
          {"reports": [rdl0.get("dates"), rdl7.get("dates"), rdl1.get("dates"), rdl_0.get("dates")],
           "keys": sorted(x["natural_key"] for x in dl_notices)})

    # Feb 29: Feb 28 in non-leap 2027, Feb 29 in leap 2028
    kl, hl, home_l, clock_l = new_kernel("leap")
    leap = dates.add(kl, "sig:leap-lead", label="Synthetic leap", month=2, day=29, kind="birthday", now=utc(2027, 2, 1, 10))
    clock_l[0] = utc(2027, 2, 14, 10)
    l27_14 = kl.tick()
    clock_l[0] = utc(2027, 2, 15, 10)
    l27_13 = kl.tick()
    clock_l[0] = utc(2027, 2, 28, 10)
    l27_0 = kl.tick()
    l27n14 = kl.store.query("notice", natural_key=store_keys.annual_date_notice_key(leap["id"], 2027, 14))
    l27n0 = kl.store.query("notice", natural_key=store_keys.annual_date_notice_key(leap["id"], 2027, 0))
    check("K3 Feb 29 birthday occurs on Feb 28 in non-leap 2027 (lead 14 and 0, not 13)",
          l27_14.get("dates") == 1 and l27_13.get("dates") == 0 and l27_0.get("dates") == 1
          and len(l27n14) == 1 and "(2027-02-28)" in l27n14[0]["payload"]["text"]
          and len(l27n0) == 1 and "(2027-02-28)" in l27n0[0]["payload"]["text"],
          {"reports": [l27_14.get("dates"), l27_13.get("dates"), l27_0.get("dates")],
           "texts": [l27n14 and l27n14[0]["payload"]["text"], l27n0 and l27n0[0]["payload"]["text"]]})
    clock_l[0] = utc(2028, 2, 15, 10)
    l28_14 = kl.tick()
    clock_l[0] = utc(2028, 2, 28, 10)
    l28_1 = kl.tick()
    clock_l[0] = utc(2028, 2, 29, 10)
    l28_0 = kl.tick()
    l28n14 = kl.store.query("notice", natural_key=store_keys.annual_date_notice_key(leap["id"], 2028, 14))
    l28n1 = kl.store.query("notice", natural_key=store_keys.annual_date_notice_key(leap["id"], 2028, 1))
    l28n0 = kl.store.query("notice", natural_key=store_keys.annual_date_notice_key(leap["id"], 2028, 0))
    check("K3 Feb 29 birthday occurs on Feb 29 in leap 2028 with lead 14, 1 and 0 keys",
          l28_14.get("dates") == 1 and l28_1.get("dates") == 1 and l28_0.get("dates") == 1
          and len(l28n14) == 1 and len(l28n1) == 1 and len(l28n0) == 1
          and all("(2028-02-29)" in x[0]["payload"]["text"] for x in (l28n14, l28n1, l28n0)),
          {"reports": [l28_14.get("dates"), l28_1.get("dates"), l28_0.get("dates")],
           "keys": [x[0]["natural_key"] for x in (l28n14, l28n1, l28n0) if x]})

    # year wrap: Jan 3 from Dec 20
    kw, hw, home_w, clock_w = new_kernel("wrap")
    w = dates.add(kw, "sig:wrap", label="Synthetic new year", month=1, day=3, kind="birthday", now=utc(2026, 12, 1, 10))
    clock_w[0] = utc(2026, 12, 20, 10)
    w14 = kw.tick()
    clock_w[0] = utc(2027, 1, 2, 10)
    w1 = kw.tick()
    clock_w[0] = utc(2027, 1, 3, 10)
    w0 = kw.tick()
    w_notices = [x for x in kw.store.query("notice") if f"annual_date:{w['id']}" in (x["payload"].get("evidence") or ())]
    check("K3 year wrap: December leads draft for the next year's January occurrence",
          w14.get("dates") == 1 and w1.get("dates") == 1 and w0.get("dates") == 1
          and sorted(x["natural_key"] for x in w_notices)
          == sorted(store_keys.annual_date_notice_key(w["id"], 2027, lead) for lead in (14, 1, 0))
          and all("(2027-01-03)" in x["payload"]["text"] for x in w_notices)
          and not any(f":{w['id']}:2026:" in x["natural_key"] for x in kw.store.query("notice")),
          {"reports": [w14.get("dates"), w1.get("dates"), w0.get("dates")],
           "keys": sorted(x["natural_key"] for x in w_notices)})

    # no missed-day catch-up
    kn, hn, home_n, clock_n = new_kernel("nocatchup")
    nc = dates.add(kn, "sig:nocatch", label="Synthetic no catchup", month=11, day=12, kind="birthday", now=utc(2026, 11, 1, 10))
    clock_n[0] = utc(2026, 11, 9, 10)
    n9 = kn.tick()
    clock_n[0] = utc(2026, 11, 10, 10)
    n10 = kn.tick()
    clock_n[0] = utc(2026, 11, 11, 10)
    n11 = kn.tick()
    nc_notices = [x for x in kn.store.query("notice") if f"annual_date:{nc['id']}" in (x["payload"].get("evidence") or ())]
    check("K3 skipped lead days do not catch up; the exact lead 1 day still drafts",
          n9.get("dates") == 0 and n10.get("dates") == 0 and n11.get("dates") == 1
          and [x["natural_key"] for x in nc_notices] == [store_keys.annual_date_notice_key(nc["id"], 2026, 1)],
          {"reports": [n9.get("dates"), n10.get("dates"), n11.get("dates")], "keys": [x["natural_key"] for x in nc_notices]})

    # profile timezone boundary and DST
    class TzHost(FakeHost):
        def __init__(self, clock_fn, zone):
            super().__init__(clock_fn)
            self.zone = zone

        def now(self):
            return datetime.fromtimestamp(self.clock(), self.zone)

    IST = timezone(timedelta(hours=5, minutes=30))
    clock_z = [utc(2026, 10, 31, 18, 29)]  # 2026-10-31 23:59 +05:30
    host_z = TzHost(lambda: clock_z[0], IST)
    home_z = make_home(base / "tz", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50,
                                     "start_hour": 0, "end_hour": 24})
    kz = Kernel(home_z, adapter=host_z, clock=lambda: clock_z[0])
    z = dates.add(kz, "sig:tz", label="Synthetic tz birthday", month=11, day=1, kind="birthday", now=clock_z[0])
    z_first = kz.tick()  # local 23:59 -> lead 1
    clock_z[0] = utc(2026, 10, 31, 19, 0)  # local 2026-11-01 00:30 -> lead 0
    z_second = kz.tick()
    zn1 = kz.store.query("notice", natural_key=store_keys.annual_date_notice_key(z["id"], 2026, 1))
    zn0 = kz.store.query("notice", natural_key=store_keys.annual_date_notice_key(z["id"], 2026, 0))
    check("K3 profile timezone local day decides the lead: 23:59 local is lead 1, 00:30 next local day is lead 0",
          z_first.get("dates") == 1 and z_second.get("dates") == 1 and len(zn1) == 1 and len(zn0) == 1
          and "tomorrow" in zn1[0]["payload"]["text"] and "today" in zn0[0]["payload"]["text"]
          and "(2026-11-01)" in zn0[0]["payload"]["text"],
          {"reports": [z_first.get("dates"), z_second.get("dates")],
           "texts": [zn1 and zn1[0]["payload"]["text"], zn0 and zn0[0]["payload"]["text"]]})
    try:
        from zoneinfo import ZoneInfo
        NY = ZoneInfo("America/New_York")
    except Exception:
        NY = None
    if NY is not None:
        clock_d = [utc(2026, 11, 2, 4, 30)]  # 2026-11-01 23:30 EST (after DST fallback)
        host_d = TzHost(lambda: clock_d[0], NY)
        home_d = make_home(base / "tz_dst", {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50,
                                             "start_hour": 0, "end_hour": 24})
        kd = Kernel(home_d, adapter=host_d, clock=lambda: clock_d[0])
        dd = dates.add(kd, "sig:dst", label="Synthetic dst birthday", month=11, day=2, kind="birthday", now=clock_d[0])
        d1 = kd.tick()  # Nov 1 23:30 EST -> lead 1
        clock_d[0] = utc(2026, 11, 2, 5, 0)  # Nov 2 00:00 EST -> lead 0
        d0 = kd.tick()
        dn1 = kd.store.query("notice", natural_key=store_keys.annual_date_notice_key(dd["id"], 2026, 1))
        dn0 = kd.store.query("notice", natural_key=store_keys.annual_date_notice_key(dd["id"], 2026, 0))
        check("K3 DST boundary uses local dates after the America/New_York fallback (23:30 is lead 1, midnight is lead 0)",
              d1.get("dates") == 1 and d0.get("dates") == 1 and len(dn1) == 1 and len(dn0) == 1
              and "(2026-11-02)" in dn0[0]["payload"]["text"],
              {"reports": [d1.get("dates"), d0.get("dates")]})
    else:
        print("K3 DST boundary SKIP zoneinfo data unavailable")

    # waking hours gate, claim before eligible and at the opening; blocked topic
    kg, hg, home_g, clock_g = new_kernel("waking", start_hour=9, end_hour=22)
    clock_g[0] = utc(2026, 10, 29, 23, 30)
    gd = dates.add(kg, "sig:wake", label="Synthetic waking birthday", month=11, day=12, kind="birthday", now=clock_g[0])
    g_rep = kg.tick()
    gn_list = [x for x in kg.store.query("notice") if f"annual_date:{gd['id']}" in (x["payload"].get("evidence") or ())]
    gn = gn_list[0] if gn_list else None
    open_at = utc(2026, 10, 30, 9)
    check("K3 ordinary dates notice in quiet hours is scheduled for the next waking hour",
          g_rep.get("dates") == 1 and gn is not None and gn["state"] == "scheduled"
          and gn["payload"]["next_eligible"] == open_at,
          {"report": g_rep.get("dates"), "notice": gn and gn["payload"].get("next_eligible"), "expected": open_at})
    early_claim = notifier.claim(kg, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-early", utc(2026, 10, 30, 8, 59))
    clock_g[0] = open_at
    on_time_claim = notifier.claim(kg, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-open", open_at)
    check("K3 deliver claim before next_eligible claims nothing; at the waking hour it claims the notice",
          early_claim == [] and [x["id"] for x in on_time_claim] == ([gn["id"]] if gn else []),
          {"early": early_claim, "on_time": [x["id"] for x in on_time_claim]})

    kb, hb, home_b, clock_b = new_kernel("blocked", blocked_topics=["muse-dates"])
    bd = dates.add(kb, "sig:blocked", label="Synthetic blocked birthday", month=11, day=12, kind="birthday", now=T0)
    clock_b[0] = utc(2026, 10, 29, 10)
    b_rep = kb.tick()
    bkey = store_keys.annual_date_notice_key(bd["id"], 2026, 14)
    bn = kb.store.query("notice", natural_key=bkey)
    b_rep2 = kb.tick()
    b_events = kb.store.events(bn[0]["id"]) if bn else []
    check("K3 blocked muse-dates withdraws the draft with topic_blocked and a later tick does not redraft",
          b_rep.get("dates") == 1 and len(bn) == 1 and bn[0]["state"] == "withdrawn"
          and "topic_blocked" in [ev["reason"] for ev in b_events]
          and b_rep2.get("dates") == 0 and len(kb.store.query("notice", natural_key=bkey)) == 1,
          {"reports": [b_rep.get("dates"), b_rep2.get("dates")],
           "notice": bn and bn[0]["state"], "events": b_events})

    # feedback stop, re-mention stays removed, forget keeps removed and scrubs
    kf, hf, home_f, clock_f = new_kernel("feedback")
    fb = dates.add(kf, "sig:fb", label="Synthetic feedback birthday", month=11, day=12, kind="birthday",
                   quote="synthetic quote", now=T0)
    clock_f[0] = utc(2026, 10, 29, 10)
    kf.tick()
    fbn = [x for x in kf.store.query("notice") if f"annual_date:{fb['id']}" in (x["payload"].get("evidence") or ())]
    stopped = records.feedback(kf, kf.store.get(fb["id"]), "stop", now=clock_f[0])
    fb_s = kf.store.get(fb["id"])
    check("K3 feedback stop removes an annual date and withdraws its unsent notice",
          stopped["state"] == "removed" and fb_s["state"] == "removed"
          and fb_s["payload"]["feedback"]["value"] == "stop"
          and len(fbn) == 1 and kf.store.get(fbn[0]["id"])["state"] == "withdrawn"
          and "user_feedback" in [ev["reason"] for ev in kf.store.events(fbn[0]["id"])],
          {"result": stopped, "notice": fbn and fbn[0]["state"]})
    hf.add("chat", "user", "Again: my synthetic feedback birthday is 11-12.", clock_f[0] - 1)
    clock_f[0] += H
    kf.tick()
    pfb = seen(kf.build_packet("intake"))
    refb = next(i["ref"] for i in pfb["items"] if i["ref"].startswith("chat:"))
    again = kf.submit(pfb["id"], [{"ref": refb, "disposition": "saved", "annual_date": {
        "label": "Synthetic feedback birthday", "month_day": "11-12", "kind": "birthday"}}], now=clock_f[0])[0]
    clock_f[0] = utc(2026, 11, 11, 10)
    kf.tick()
    fb_notices = [x for x in kf.store.query("notice") if f"annual_date:{fb['id']}" in (x["payload"].get("evidence") or ())]
    check("K3 re-mention returns the removed row (no active row, no new notice); forget keeps it removed and scrubs",
          again.get("state") == "disposed" and len(kf.store.query("annual_date")) == 1
          and kf.store.get(fb["id"])["state"] == "removed" and len(fb_notices) == 1
          and records.forget(kf, kf.store.get(fb["id"]), now=clock_f[0])["result"] == "forgotten"
          and (lambda e: e["state"] == "removed" and e["payload"]["label"] == "" and e["payload"]["quote"] == ""
                          and e["payload"]["forgotten"] is True)(kf.store.get(fb["id"])),
          {"again": again, "state": kf.store.get(fb["id"])["state"], "notices": len(fb_notices)})

    # forget annual date: scrub, tombstone, withdraw; re-add refused; forget source signal cleans derived rows
    kfo, hfo, home_fo, clock_fo = new_kernel("forget")
    fo = dates.add(kfo, "sig:forget", label="Synthetic forget birthday", month=11, day=12, kind="birthday",
                   quote="forget quote", now=T0)
    clock_fo[0] = utc(2026, 10, 29, 10)
    kfo.tick()
    fon = [x for x in kfo.store.query("notice") if f"annual_date:{fo['id']}" in (x["payload"].get("evidence") or ())]
    forg = records.forget(kfo, kfo.store.get(fo["id"]), now=clock_fo[0])
    fo_s = kfo.store.get(fo["id"])
    tomb = kfo.store.query("tombstone", natural_key=fo["natural_key"])
    check("K3 forget annual_date scrubs label/quote, writes tombstone, removes it and withdraws its notice",
          forg == {"result": "forgotten", "id": fo["id"]} and fo_s["state"] == "removed"
          and fo_s["payload"]["label"] == "" and fo_s["payload"]["quote"] == ""
          and fo_s["payload"]["forgotten"] is True and len(tomb) == 1
          and tomb[0]["payload"] == {"kind": "annual_date", "at": clock_fo[0]}
          and len(fon) == 1 and kfo.store.get(fon[0]["id"])["state"] == "withdrawn"
          and "forget" in [ev["reason"] for ev in kfo.store.events(fon[0]["id"])],
          {"result": forg, "payload": fo_s["payload"], "tombstone": tomb[0]["payload"] if tomb else None})
    fo_v, fo_ev = kfo.store.get(fo["id"])["version"], len(kfo.store.events(fo["id"]))
    records.forget(kfo, kfo.store.get(fo["id"]), now=clock_fo[0] + 1)
    check("K3 replaying forget on a forgotten annual date leaves its version and event log unchanged",
          kfo.store.get(fo["id"])["version"] == fo_v and len(kfo.store.events(fo["id"])) == fo_ev,
          {"version": [fo_v, kfo.store.get(fo["id"])["version"]], "events": [fo_ev, len(kfo.store.events(fo["id"]))]})
    hfo.add("chat", "user", "My synthetic forget birthday is 11-12.", clock_fo[0] - 1)
    clock_fo[0] += H
    kfo.tick()
    pfo = seen(kfo.build_packet("intake"))
    refo = next(i["ref"] for i in pfo["items"] if i["ref"].startswith("chat:"))
    re_fo = kfo.submit(pfo["id"], [{"ref": refo, "disposition": "saved", "annual_date": {
        "label": "Synthetic forget birthday", "month_day": "11-12", "kind": "birthday"}}], now=clock_fo[0])[0]
    check("K3 old evidence cannot re-add a forgotten annual date and leaves the new signal new",
          "forgotten" in (re_fo.get("error") or "")
          and kfo.store.query("signal", natural_key=refo)[0]["state"] == "new"
          and not [x for x in kfo.store.query("annual_date") if x["payload"].get("signal_ref") == refo],
          re_fo)

    ks, hs, home_s, clock_s = new_kernel("forget_signal")
    ms = hs.add("chat", "user", "My synthetic derived birthday is 06-06.", T0 - 50)
    ks.tick()
    ps = seen(ks.build_packet("intake"))
    refs = next(i["ref"] for i in ps["items"] if i["ref"].startswith("chat:"))
    ks.submit(ps["id"], [{"ref": refs, "disposition": "saved", "annual_date": {
        "label": "Synthetic derived", "month_day": "06-06", "kind": "birthday"}}], now=T0)
    derived = next(x for x in ks.store.query("annual_date") if x["payload"].get("signal_ref") == refs)
    clock_s[0] = utc(2027, 5, 23, 10)
    ks.tick()
    dsn = [x for x in ks.store.query("notice") if f"annual_date:{derived['id']}" in (x["payload"].get("evidence") or ())]
    sig_s = ks.store.query("signal", natural_key=refs)[0]
    forgotten_s = records.forget(ks, sig_s, now=clock_s[0])
    derived_s = ks.store.get(derived["id"])
    dtomb = ks.store.query("tombstone", natural_key=derived["natural_key"])
    check("K3 forgetting a source signal scrubs and removes its derived annual date, writes tombstone and withdraws its notice",
          forgotten_s == {"result": "forgotten", "id": sig_s["id"]}
          and ks.store.get(sig_s["id"])["state"] == "disposed"
          and derived_s["state"] == "removed" and derived_s["payload"]["label"] == ""
          and derived_s["payload"]["quote"] == "" and derived_s["payload"]["forgotten"] is True
          and len(dtomb) == 1 and dtomb[0]["payload"]["kind"] == "annual_date"
          and len(dsn) == 1 and ks.store.get(dsn[0]["id"])["state"] == "withdrawn",
          {"signal": ks.store.get(sig_s["id"])["payload"], "derived": derived_s["payload"],
           "tombstone": dtomb[0]["payload"] if dtomb else None})
    check("K3 a forgotten source annual date refuses old evidence",
          raises(ValueError, lambda: dates.add(ks, "sig:new-evidence", label="Synthetic derived",
                                               month=6, day=6, kind="birthday", now=clock_s[0])), {})

    # code topic patrol refusal and invalid preferences step failure
    item = {"kind": "observed", "ref": "o1", "title": "Synthetic observed", "upstream_id": "syn-obs-1",
            "url": "https://example.invalid/syn", "source_id": "mail:test"}
    topic_refused = raises(ValueError, lambda: notifier.decide(k, item, "send", text="Synthetic", topic=notifier.DATES_TOPIC, now=T0))
    check("K3 muse-dates is a code topic: not stale, excluded from notified events, patrol send with it refused",
          notifier.DATES_TOPIC in notifier.CODE_TOPICS
          and not notifier.stale({"topic": notifier.DATES_TOPIC, "verified_at": 0}, T0)
          and topic_refused
          and all(x["topic"] not in notifier.CODE_TOPICS for x in notifier.recent(kt.store, utc(2026, 10, 29, 12))),
          {"code_topics": notifier.CODE_TOPICS, "refused": topic_refused})

    kp, hp, home_p, clock_p = new_kernel("bad_prefs")
    bp = dates.add(kp, "sig:badprefs", label="Synthetic bad prefs", month=11, day=12, kind="birthday", now=T0)
    (home_p / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
        "<!-- hermes-muse {\"start_hour\": \"nine\"} -->\n# Broken\n", encoding="utf-8")
    clock_p[0] = utc(2026, 10, 29, 10)
    broken = kp.tick()
    bp_notices = [x for x in kp.store.query("notice") if f"annual_date:{bp['id']}" in (x["payload"].get("evidence") or ())]
    prefs_file(home_p)
    repaired = kp.tick()
    bp_notices2 = [x for x in kp.store.query("notice") if f"annual_date:{bp['id']}" in (x["payload"].get("evidence") or ())]
    check("K3 invalid preferences fail the dates step and draft nothing; after repair the next tick drafts once",
          "dates" in (broken.get("errors") or {}) and not bp_notices
          and repaired.get("dates") == 1 and len(bp_notices2) == 1,
          {"errors": broken.get("errors"), "repaired": repaired.get("dates"), "notices": len(bp_notices2)})
    return k


def part_brief(base):
    """K4: opt-in daily brief drafted from the Store only, its gates, codetopic properties and delivery/retry."""
    from hermes_muse.kernel import brief, commitments, dates
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES
    from hermes_muse.kernel.store import keys as store_keys

    T = datetime(2026, 12, 20, 10, 0, tzinfo=UTC).timestamp()
    day = "2026-12-20"

    def write_prefs(home_dir, **changes):
        prefs = {"brief": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None,
                 "time_sensitive_per_day": None, "urgent_per_day": 50, "blocked_topics": [], **changes}
        (home_dir / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps(prefs) + " -->\n# Preferences\n", encoding="utf-8")

    def new_kernel(name, **changes):
        clock = [T]
        host = FakeHost(lambda: clock[0])
        home = make_home(base / name)
        write_prefs(home, **changes)
        k = Kernel(home, adapter=host, clock=lambda: clock[0])
        return k, host, home, clock

    def due_goal(k, title, now):
        slug = goals.create(k, title=title, criteria="Synthetic criteria", by="user", session_id="chat", now=now)["goal_id"]
        goals.update(k, slug, {"deadline": now - 60}, by="user", now=now)
        return slug

    check("K4 notice key helper: one key per local day",
          store_keys.brief_notice_key(day) == f"brief:{day}" and "muse-brief" in notifier.CODE_TOPICS,
          {"key": store_keys.brief_notice_key(day), "code_topics": list(notifier.CODE_TOPICS)})

    # default off: no brief with data, even inside the waking window
    clock = [T]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "default_off", {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    due_goal(k, "Ship report", T)
    check("K4 default brief is off and drafts no notice with data present",
          DEFAULT_PREFERENCES["brief"] is False and brief.due(k, T) == 0
          and not k.store.query("notice", natural_key=store_keys.brief_notice_key(day)),
          {"default": DEFAULT_PREFERENCES["brief"]})

    # Goals due uses the Goal deadline field (payload), not entity deadline (next_check)
    k, host, home, clock = new_kernel("deadline_rule")

    def field_goal(title, deadline, next_check):
        slug = goals.create(k, title=title, criteria="Synthetic criteria", by="user", session_id="chat", now=T)["goal_id"]
        changes = {"next_check_at": next_check}
        if deadline is not None:
            changes["deadline"] = deadline
        goals.update(k, slug, changes, by="user", now=T)
        return slug

    field_goal("Due A", T - 3600, T + 10 * D)
    field_goal("Overdue B", T - 2 * D, T + 5 * D)
    field_goal("Future deadline C", T + 7 * D, T - 60)
    field_goal("No deadline D", None, T - 60)
    field_due = brief.due(k, T)
    field_rows = k.store.query("notice", natural_key=store_keys.brief_notice_key(day))
    field_text = field_rows[0]["payload"]["text"] if field_rows else ""
    check("K4 Goals due filters on the Goal deadline payload field (deadline <= now), not next_check; overdue appears despite a future next_check",
          field_due == 1 and field_text == "Good morning. Here's your Sunday:\nGoals due: Overdue B; Due A"
          and "Future deadline C" not in field_text and "No deadline D" not in field_text,
          {"drafted": field_due, "text": field_text})

    # invalid brief type: tick records errors["brief"]; repairing the file drafts once
    k, host, home, clock = new_kernel("invalid_brief", brief="yes")
    due_goal(k, "Ship report", T)
    rep_bad = k.tick(T)
    write_prefs(home)
    rep_fixed = k.tick(T)
    rep_again = k.tick(T)
    bad_notices = k.store.query("notice", natural_key=store_keys.brief_notice_key(day))
    check("K4 invalid brief metadata: errors[brief], then repair drafts exactly one notice once",
          "brief" in (rep_bad.get("errors") or {}) and "invalid" in rep_bad["errors"]["brief"]
          and rep_fixed.get("brief") == 1 and rep_again.get("brief") == 0
          and len(bad_notices) == 1 and bad_notices[0]["state"] == "scheduled",
          {"bad_errors": list((rep_bad.get("errors") or {})), "fixed": rep_fixed.get("brief"),
           "again": rep_again.get("brief"), "notices": len(bad_notices)})

    # full data set with ordinary_per_day=0: sentences, redaction, deterministic text and budget exemption
    k, host, home, clock = new_kernel("full", ordinary_per_day=50, time_sensitive_per_day=50, urgent_per_day=50)

    def sent_ask(name, title, when, answered=False):
        n = notifier.draft(k, text=f"{title}?", priority="ordinary", title=title, kind="ask",
                           upstream_id=f"brief-ask-{name}", goal_id="g-ask", now=when)
        claimed = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-brief-{name}", when)
        target = next((c for c in claimed if c["id"] == n["id"]), None)
        if target is None:
            raise AssertionError(f"ask {name} was not claimed")
        notifier.apply(k, target, {"status": "sent", "outcome": "delivered"}, when)
        if answered:
            records.feedback(k, k.store.get(n["id"]), "answered", note="Yes", now=when)
        return k.store.get(n["id"])

    sent_ask("old", "Old ask", T - 8 * D)
    sent_ask("answered", "Answered ask", T - 4 * D, answered=True)
    sent_ask("a", "Recent A", T - 3 * D)
    sent_ask("b", "Recent B", T - 2 * D)
    sent_ask("c", "Recent C", T - D)
    sent_ask("d", "Recent D", T - 12 * H)

    due_slug = goals.create(k, title="Ship report password: hunter2xyz", criteria="Synthetic criteria", by="user",
                            session_id="chat", now=T)["goal_id"]
    goals.update(k, due_slug, {"deadline": T - 60}, by="user", now=T)
    wait_slug = goals.create(k, title="Wait on legal", criteria="Synthetic criteria", by="user", session_id="chat", now=T)["goal_id"]
    goals.update(k, wait_slug, {"waiting_user": True, "next_check_at": T + 3600}, by="user", now=T)

    today_midnight = datetime(2026, 12, 20, 0, 0, tzinfo=UTC).timestamp()
    commitments.add(k, "sig:brief-overdue", what="Send overdue report", due_at=today_midnight - 3600, now=T)
    commitments.add(k, "sig:brief-today", what="Renew badge token: abcdef123456", due_at=T + 1800, now=T)
    commitments.add(k, "sig:brief-tomorrow", what="Tomorrow task", due_at=datetime(2026, 12, 21, 9, 0, tzinfo=UTC).timestamp(), now=T)
    dates.add(k, "sig:brief-lead", label="Synthetic birthday", month=1, day=3, kind="birthday", now=T)
    dates.add(k, "sig:brief-nolead", label="Synthetic holiday", month=12, day=25, kind="birthday", now=T)

    work_slug = goals.create(k, title="Work goal", criteria="Synthetic criteria", by="user", session_id="chat", now=T)["goal_id"]
    wait_goal_slug = goals.create(k, title="Wait goal", criteria="Synthetic criteria", by="user", session_id="chat", now=T)["goal_id"]
    running = assignments.open(k, goal_id=work_slug, executor="agent", handle="h-run", expected_end=T + 3600, by="user", now=T)
    waiting = assignments.open(k, goal_id=wait_goal_slug, executor="agent", handle="h-wait", expected_end=T + 3600, by="user", now=T)
    assignments.report(k, waiting["id"], "waiting", by="user", now=T)

    write_prefs(home, ordinary_per_day=0)
    drafted = brief.due(k, T)
    rows = k.store.query("notice", natural_key=store_keys.brief_notice_key(day))
    b = rows[0] if rows else {}
    p = b.get("payload", {})
    expected_text = "\n".join([
        "Good morning. Here's your Sunday:",
        "Goals due: Ship report password: [REDACTED]",
        "Waiting on you: Wait on legal",
        'Open questions: "Recent A" (sent 2026-12-17); "Recent B" (sent 2026-12-18); "Recent C" (sent 2026-12-19)',
        # v0.9.8 R14: one numbered line from followups.items replaces "Commitments due" and "Dates" (a date within 14 days is listed, not only a lead day)
        "On your list:", "1. Send overdue report (overdue)", "2. Renew badge token: [REDACTED] today", "3. Tomorrow task",
        "4. Synthetic holiday's birthday in 5 days", "5. Synthetic birthday in 14 days",
        'Assignments: agent for "Work goal" (running); agent for "Wait goal" (waiting)',
    ])
    check("K4 brief with data drafts one scheduled ordinary tell notice with all sections, redacted deterministic text and ordinary_per_day=0 exemption",
          drafted == 1 and len(rows) == 1 and b.get("state") == "scheduled"
          and b.get("natural_key") == store_keys.brief_notice_key(day)
          and p.get("topic") == "muse-brief" and p.get("kind") == "tell" and p.get("priority") == "ordinary"
          and p.get("title") == "Daily brief" and not p.get("evidence")
          and p.get("next_eligible") == T and p.get("text") == expected_text and len(p.get("text", "")) <= notifier.TEXT_MAX
          and len(p.get("followups") or ()) == 5 and all(r.split(":")[0] in ("commitment", "annual_date") for r in p["followups"])
          and "hunter2xyz" not in p.get("text", "") and "abcdef123456" not in p.get("text", "")
          and "[REDACTED]" in p.get("text", ""),
          {"drafted": drafted, "state": b.get("state"), "next_eligible": p.get("next_eligible"),
           "text": p.get("text"), "expected": expected_text})
    check("K4 one brief per local day: a second tick the same day returns 0 and adds no notice",
          k.tick(T).get("brief") == 0 and brief.due(k, T) == 0
          and len(k.store.query("notice", natural_key=store_keys.brief_notice_key(day))) == 1,
          {"notices": len(k.store.query("notice", natural_key=store_keys.brief_notice_key(day)))})

    recent_items = notifier.recent(k.store, T)
    old_payload = {**p, "verified_at": 0}
    try:
        notifier.supersede(k, b["id"], text="Updated brief", evidence=["o1"], now=T)
        superseded = True
    except PermissionError:
        superseded = False
    check("K4 muse-brief is a code topic: not stale, excluded from notified events, cannot be superseded",
          not notifier.stale(old_payload, T) and not any(r.get("topic") == "muse-brief" for r in recent_items)
          and not superseded,
          {"stale": notifier.stale(old_payload, T), "recent_topics": sorted({r.get("topic") for r in recent_items}),
           "superseded": superseded})

    ordinary = notifier.draft(k, text="Ordinary note", priority="ordinary", upstream_id="brief-ordinary",
                              title="Ordinary", topic="misc", now=T)
    delivered_text = run_deliver(k, host)
    execution = f"exec-{len(host.delivered)}"
    sending = k.store.get(b["id"])
    check("K4 deliver claims the brief under ordinary_per_day=0 while an ordinary notice is withdrawn priority_off",
          ordinary["state"] == "withdrawn" and "priority_off" in [ev["reason"] for ev in k.store.events(ordinary["id"])]
          and delivered_text == expected_text and execution in host.delivered
          and sending["state"] == "sending" and sending["payload"].get("execution_id") == execution
          and sending["payload"].get("delivery_key"),
          {"ordinary": ordinary["state"], "brief": sending["state"], "execution": execution,
           "delivered": host.delivered.get(execution)})
    delivery_key = sending["payload"].get("delivery_key")
    clock[0] = T + 5
    host.receipts[execution] = {"status": "failed", "reason": "run_failed"}
    k.tick(T + 5)
    retry = k.store.get(b["id"])
    check("K4 run_failed receipt reschedules the brief once with backoff and the same delivery_key",
          retry["state"] == "scheduled" and retry["payload"].get("retries") == 1
          and retry["payload"].get("delivery_key") == delivery_key
          and retry["payload"].get("next_eligible") == T + 5 + notifier.RETRY_BACKOFF[0]
          and retry["deadline"] == T + 5 + notifier.RETRY_TTL,
          {"state": retry["state"], "retries": retry["payload"].get("retries"),
           "next_eligible": retry["payload"].get("next_eligible"), "deadline": retry["deadline"],
           "same_key": retry["payload"].get("delivery_key") == delivery_key})

    # outside the waking window: 0, then inside the next day's window drafts
    k, host, home, clock = new_kernel("waking", start_hour=9, end_hour=22, ordinary_per_day=None, time_sensitive_per_day=None,
                                      urgent_per_day=50)
    due_goal(k, "Waking goal", T)
    late = datetime(2026, 12, 20, 23, 0, tzinfo=UTC).timestamp()
    opening = datetime(2026, 12, 21, 9, 0, tzinfo=UTC).timestamp()
    quiet = brief.due(k, late)
    woke = brief.due(k, opening)
    wrow = k.store.query("notice", natural_key=store_keys.brief_notice_key("2026-12-21"))
    check("K4 outside the waking window drafts nothing; inside the next day's window drafts its own local-day brief",
          quiet == 0 and not k.store.query("notice", natural_key=store_keys.brief_notice_key("2026-12-20"))
          and woke == 1 and len(wrow) == 1 and wrow[0]["state"] == "scheduled"
          and "Good morning. Here's your Monday:" in wrow[0]["payload"]["text"],
          {"quiet": quiet, "woke": woke, "key": wrow[0]["natural_key"] if wrow else None})

    # cross-midnight window [22, 6)
    k_night, _, _, _ = new_kernel("night", start_hour=22, end_hour=6, ordinary_per_day=0)
    due_goal(k_night, "Night goal", T)
    k_early, _, _, _ = new_kernel("early", start_hour=22, end_hour=6, ordinary_per_day=0)
    due_goal(k_early, "Early goal", T)
    k_noon, _, _, _ = new_kernel("noon", start_hour=22, end_hour=6, ordinary_per_day=0)
    due_goal(k_noon, "Noon goal", T)
    at_night = brief.due(k_night, datetime(2026, 12, 20, 23, 0, tzinfo=UTC).timestamp())
    at_early = brief.due(k_early, datetime(2026, 12, 21, 3, 0, tzinfo=UTC).timestamp())
    at_noon = brief.due(k_noon, datetime(2026, 12, 20, 12, 0, tzinfo=UTC).timestamp())
    check("K4 cross-midnight waking window [22, 6): 23:00 and 03:00 draft with the ordinary budget at 0, noon does not",
          at_night == 1 and at_early == 1 and at_noon == 0
          and k_night.store.query("notice", natural_key=store_keys.brief_notice_key("2026-12-20"))
          and k_early.store.query("notice", natural_key=store_keys.brief_notice_key("2026-12-21"))
          and not k_noon.store.query("notice", natural_key=store_keys.brief_notice_key("2026-12-20")),
          {"night": at_night, "early": at_early, "noon": at_noon})

    # empty store returns 0 before preferences (even invalid metadata); blocked topic withdraws and blocks re-draft
    k_empty, _, home_empty, _ = new_kernel("empty", start_hour=25)
    empty = brief.due(k_empty, T)
    k_block, _, home_block, _ = new_kernel("blocked", blocked_topics=["muse-brief"])
    due_goal(k_block, "Blocked goal", T)
    blocked_first = brief.due(k_block, T)
    brows = k_block.store.query("notice", natural_key=store_keys.brief_notice_key(day))
    blocked_second = brief.due(k_block, T)
    check("K4 empty store returns 0 even with invalid prefs; blocked muse-brief withdraws the draft and later calls are 0",
          empty == 0 and blocked_first == 1 and len(brows) == 1 and brows[0]["state"] == "withdrawn"
          and "topic_blocked" in [ev["reason"] for ev in k_block.store.events(brows[0]["id"])]
          and blocked_second == 0,
          {"empty": empty, "blocked": brows[0]["state"] if brows else None, "again": blocked_second})

    # stale brief deferred from quiet hours is withdrawn on the next local day, never delivered beside the new one
    k_stale, host_stale, home_stale, clock_stale = new_kernel(
        "stale", start_hour=9, end_hour=22, ordinary_per_day=None, time_sensitive_per_day=None, urgent_per_day=50)
    due_goal(k_stale, "Stale brief goal", T)
    day1 = datetime(2026, 12, 20, 10, 0, tzinfo=UTC).timestamp()
    night = datetime(2026, 12, 20, 23, 0, tzinfo=UTC).timestamp()
    next_morning = datetime(2026, 12, 21, 9, 0, tzinfo=UTC).timestamp()
    clock_stale[0] = day1
    drafted_old = brief.due(k_stale, day1)
    old_rows = k_stale.store.query("notice", natural_key=store_keys.brief_notice_key("2026-12-20"))
    old_id = old_rows[0]["id"] if old_rows else None
    clock_stale[0] = night
    deferred = notifier.claim(k_stale, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-stale-night", night)
    old_deferred = k_stale.store.get(old_id) if old_id else {}
    new_due = brief.due(k_stale, next_morning)
    clock_stale[0] = next_morning
    claimed_brief = notifier.claim(k_stale, {"id": "job-deliver", "deliver": "bot-chat"}, "exec-stale-morning", next_morning)
    old_after = k_stale.store.get(old_id) if old_id else {}
    new_rows = k_stale.store.query("notice", natural_key=store_keys.brief_notice_key("2026-12-21"))
    new_after = k_stale.store.get(new_rows[0]["id"]) if new_rows else {}
    check("K4 stale daily brief deferred by quiet hours is withdrawn on the next local day; only the new day's brief is claimed",
          drafted_old == 1 and old_id is not None and deferred == []
          and old_deferred.get("payload", {}).get("next_eligible") == next_morning and new_due == 1
          and len(claimed_brief) == 1 and claimed_brief[0]["natural_key"] == store_keys.brief_notice_key("2026-12-21")
          and old_after.get("state") == "withdrawn"
          and "brief_stale" in [ev["reason"] for ev in k_stale.store.events(old_id)]
          and new_after.get("state") == "sending",
          {"drafted": drafted_old, "deferred": [c["id"] for c in deferred], "old": old_after.get("state"),
           "new": new_after.get("state"), "claimed": [c["natural_key"] for c in claimed_brief]})
    return k


def part_preferences(base):
    """K7 preferences kernel: snapshot and CAS update of PROACTIVE_PREFERENCES.md."""
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import preferences as prefs_kernel
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, preferences

    home = base / "home"
    (home / "muse").mkdir(parents=True)
    path = home / "muse" / "PROACTIVE_PREFERENCES.md"

    snap = prefs_kernel.snapshot(home)
    check("K7 snapshot of a missing preferences file is absent, parseable, valid and carries full defaults",
          snap["revision"] == "absent" and snap["values"] == DEFAULT_PREFERENCES and snap["defaults"] == DEFAULT_PREFERENCES
          and snap["parseable"] is True and snap["valid"] is True and "error" not in snap,
          {k: snap[k] for k in ("revision", "parseable", "valid")} | {"defaults": len(snap["defaults"])})

    after = prefs_kernel.update(home, {"brief": True}, expected_revision="absent")
    header_after = json.loads(path.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    check("K7 update on absent file writes only the supplied header keys, no defaults injected, and returns a fresh snapshot",
          header_after == {"briefing": True} and after["revision"] != "absent" and after["values"]["brief"] is True
          and after["defaults"]["brief"] is False and after["valid"] is True and after["parseable"] is True,
          {"header": header_after, "revision": after["revision"][:8], "brief": after["values"]["brief"]})

    path.write_text('<!-- hermes-muse {"start_hour": 8, "feed_brief": "keep me"} -->\n# Preferences\nbody stays\n', encoding="utf-8")
    before_edit = prefs_kernel.snapshot(home)
    first = prefs_kernel.update(home, {"brief": True}, expected_revision=before_edit["revision"])
    stored = json.loads(path.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    body = path.read_text(encoding="utf-8").partition("\n")[2]
    second = prefs_kernel.update(home, {"start_hour": 7}, expected_revision=first["revision"])
    stored2 = json.loads(path.read_text(encoding="utf-8").splitlines()[0][len("<!-- hermes-muse "):-4])
    body2 = path.read_text(encoding="utf-8").partition("\n")[2]
    check("K7 update preserves unknown header keys and body, validates merged header, and accepts the returned revision onward",
          stored == {"start_hour": 8, "feed_brief": "keep me", "briefing": True}
          and body == "# Preferences\nbody stays\n"
          and second["values"]["start_hour"] == 7 and second["values"]["feed_brief"] == "keep me"
          and second["values"]["brief"] is True
          and stored2 == {"start_hour": 7, "feed_brief": "keep me", "briefing": True}
          and body2 == "# Preferences\nbody stays\n",
          {"first": stored, "second": stored2, "body": body2})

    raw_before = path.read_bytes()
    current = prefs_kernel.snapshot(home)
    try:
        prefs_kernel.update(home, {"brief": False}, expected_revision=before_edit["revision"])
        conflict = None
    except DomainError as exc:
        conflict = exc
    try:
        prefs_kernel.update(home, {"start_hour": 99}, expected_revision=current["revision"])
        invalid_update = None
    except ValueError as exc:
        invalid_update = exc
    check("K7 stale revision is revision_conflict with current_revision and leaves the file; invalid merged metadata raises and leaves the file",
          conflict is not None and conflict.code == "revision_conflict"
          and conflict.details.get("current_revision") == current["revision"]
          and invalid_update is not None and "invalid" in str(invalid_update)
          and path.read_bytes() == raw_before,
          {"conflict": None if conflict is None else conflict.code,
           "current_matches": conflict is not None and conflict.details.get("current_revision") == current["revision"],
           "invalid": str(invalid_update)})

    # invalid metadata present in the file: snapshot reports raw merged values; update refuses before writing
    path.write_text('<!-- hermes-muse {"start_hour": 99, "brief": "yes"} -->\n# Preferences\nbody\n', encoding="utf-8")
    invalid_snap = prefs_kernel.snapshot(home)
    raw_invalid = path.read_bytes()
    try:
        prefs_kernel.update(home, {"brief": True}, expected_revision=invalid_snap["revision"])
        refused_invalid = False
    except ValueError:
        refused_invalid = True
    check("K7 snapshot of invalid metadata reports parseable True, valid False, error and raw values; update refuses without writing",
          invalid_snap["parseable"] is True and invalid_snap["valid"] is False and "error" in invalid_snap
          and invalid_snap["values"]["start_hour"] == 99 and invalid_snap["values"]["brief"] == "yes"
          and refused_invalid and path.read_bytes() == raw_invalid,
          {k: invalid_snap[k] for k in ("parseable", "valid", "error")} | {"values": [invalid_snap["values"]["start_hour"], invalid_snap["values"]["brief"]]})

    # unreadable header (and invalid UTF-8): snapshot is not parseable, values {}; update never overwrites it
    path.write_text("not a managed header\nbody\n", encoding="utf-8")
    unreadable = prefs_kernel.snapshot(home)
    raw_unreadable = path.read_bytes()
    try:
        prefs_kernel.update(home, {"brief": True}, expected_revision=unreadable["revision"])
        refused_unreadable = False
    except ValueError:
        refused_unreadable = True
    path.write_bytes(b"\xff\xfe\x00bad")
    binary_snap = prefs_kernel.snapshot(home)
    try:
        prefs_kernel.update(home, {"brief": True}, expected_revision=binary_snap["revision"])
        refused_binary = False
    except ValueError:
        refused_binary = True
    check("K7 unreadable or non-UTF-8 header: snapshot parseable False/valid False/values {}; update refuses and never overwrites",
          unreadable["parseable"] is False and unreadable["valid"] is False and unreadable["values"] == {}
          and "error" in unreadable and refused_unreadable and raw_unreadable == b"not a managed header\nbody\n"
          and binary_snap["parseable"] is False and binary_snap["values"] == {} and refused_binary,
          {"unreadable": {k: unreadable[k] for k in ("parseable", "valid", "error")},
           "binary_parseable": binary_snap["parseable"]})

    # common.preferences stays the delivery gate: brief must be a real bool and blocked_topics a list of strings
    path.write_text('<!-- hermes-muse {"brief": true, "blocked_topics": ["x"]} -->\n# Preferences\n', encoding="utf-8")
    gate_ok = preferences(home)["brief"] is True
    path.write_text('<!-- hermes-muse {"brief": "yes"} -->\n# Preferences\n', encoding="utf-8")
    try:
        preferences(home)
        brief_bad = False
    except ValueError:
        brief_bad = True
    path.write_text('<!-- hermes-muse {"blocked_topics": [1]} -->\n# Preferences\n', encoding="utf-8")
    try:
        preferences(home)
        topics_bad = False
    except ValueError:
        topics_bad = True
    check("K7 delivery gate preferences(): brief must be a real bool and blocked_topics items strings",
          gate_ok and brief_bad and topics_bad, {"ok": gate_ok, "brief_yes_refused": brief_bad, "topic_int_refused": topics_bad})
    host = FakeHost(lambda: T0)
    k = Kernel(home, adapter=host, clock=lambda: T0)
    return k


def part_loops(base):
    """K13-T29: open loops from the user's own private words, their lifecycle, and who owns which case."""
    from hermes_muse.content_io import revision
    from hermes_muse.kernel import claims, commitments, dates, lookback, loops, people, records, why
    from hermes_muse.kernel.common import one
    from hermes_muse.surface import Surface

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "home", {"ordinary_per_day": None})
    people_dir = home / "muse" / "memory" / "people"
    people_dir.mkdir(parents=True)
    (people_dir / "zed.md").write_text("# Zed Quill\n\nSensitive: yes\n", encoding="utf-8")
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    surface = Surface(k)

    def said(text, loop=None, **result):
        clock[0] += 60
        host.add("chat", "user", text, clock[0] - 1)
        intake.capture(k, clock[0])
        packet = k.build_packet("intake", clock[0])
        if not packet["id"]:
            clock[0] += H
            packet = k.build_packet("intake", clock[0])
        ref = packet["items"][-1]["ref"]
        answer = {"ref": ref, "disposition": "saved", **result}
        if loop:
            answer["open_loop"] = loop if loop.get("action", "add") != "add" else {"quote": text, **loop}
        return k.submit(packet["id"], [answer])[0], ref

    def waiting(what, who="", **more):
        return {"kind": "waiting_on", "what": what, **({"counterparty": who} if who else {}), **more}

    def rows(*states):
        return [e["payload"]["what"] for e in k.store.query("open_loop", state=states or ("open", "snoozed"))]

    def the(what):
        return next(e for e in k.store.query("open_loop") if e["payload"]["what"] == what)

    def notices():
        return [n for n in k.store.query("notice") if n["payload"].get("topic") == "muse-loops"]

    out, ref = said("Bob said he will send the draft contract", waiting("draft contract", "Bob"))
    e = the("draft contract")
    check("K13-T29 a waiting loop is kept with its owner, counterparty and signal, stale after 3 days",
          out.get("state") == "disposed" and "open_loop" not in out and e["state"] == "open"
          and e["payload"]["owner"] == "external" and e["payload"]["counterparty"] == "Bob"
          and e["payload"]["signal_ref"] == ref and abs(e["payload"]["check_at"] - clock[0] - 3 * D) < 5, [out, e])
    check("K13-T29 a replayed submit does not add a second loop", rows() == ["draft contract"], rows())

    refused = {}
    for label, text, loop, extra in (
            ("quote_not_own_words", "> Ann will send the slides\nfyi", waiting("slides", quote="Ann will send the slides"), {}),
            ("sensitive", "Waiting on the clinic to send my diagnosis", waiting("clinic diagnosis"), {}),
            ("private", "Zed Quill will send the photos", waiting("photos", "Zed Quill"), {}),
            ("tracked_elsewhere", "Remind me to chase Cy tomorrow", waiting("chase Cy"),
             {"commitment": {"action": "add", "what": "chase Cy"}}),
            ("tracked_elsewhere", "I should maybe chase Di", waiting("chase Di"),
             {"commitment": {"action": "suggest", "what": "chase Di"}}),
            ("tracked_elsewhere", "Still to chase Cy", {"kind": "follow_up", "what": "Chase  cy"}, {}),
            ("open_loop.due", "The demo was yesterday", {"kind": "pre_event", "what": "demo", "due": "2020-01-01"}, {})):
        try:
            out, _ = said(text, loop, **extra)
        except ValueError as exc:
            out = {"error": str(exc)}
        refused[text] = (label, out.get("open_loop_reason") or out.get("error"))
    check("K13-T29 loops are refused for quoted words, sensitive topics, Sensitive people and cases another record owns",
          rows() == ["draft contract"] and all(a in str(b) for a, b in refused.values()), [refused, rows()])
    said("Still waiting on Bob for the draft contract", waiting("Draft  contract", "Bob"))
    check("K13-T29 the same loop said again is not doubled", rows() == ["draft contract"], rows())

    out, ref = said("I need the slides ready, the board review is in five days",
                    {"kind": "pre_event", "what": "board review slides", "due": _iso(clock[0] + 5 * D, k)})
    said("Can you come back to the trip question next week", {"kind": "bot_followup", "what": "flight options"})
    check("K13-T29 a loop the user hands to Muse is owned by the bot", the("flight options")["payload"]["owner"] == "bot", rows())

    clock[0] = the("draft contract")["payload"]["check_at"] + 1
    k.tick(clock[0])
    first = notices()
    texts = sorted(notifier.text_of(n["payload"]) for n in first)
    check("K13-T29 a stale loop raises one code notice with the user's words",
          any("Still waiting on Bob: draft contract" in t and "Bob said he will" in t for t in texts), texts)
    k.tick(clock[0] + H)
    clock[0] += 2 * D
    k.tick(clock[0])
    check("K13-T29 after that one reminder the loop waits passively",
          [n["payload"]["evidence"] for n in notices()].count([f"open_loop:{the('draft contract')['id']}"]) == 1
          and the("draft contract")["state"] == "open", notices())
    check("K13-T29 a pre-event loop closes by itself once the event passed",
          (clock.__setitem__(0, the("board review slides")["payload"]["due_at"] + 1), k.tick(clock[0]))
          and the("board review slides")["state"] == "resolved", the("board review slides"))
    clock[0] += 15 * D
    k.tick(clock[0])
    check("K13-T29 an untouched loop is dropped by its deadline", the("draft contract")["state"] == "dropped",
          the("draft contract"))

    said("Eve owes me the invoice", waiting("invoice", "Eve"))
    e = the("invoice")
    loops.snooze(k, e["id"], clock[0] + D, clock[0])
    check("K13-T29 a snoozed loop raises nothing while asleep",
          (k.tick(clock[0] + H), the("invoice")["state"])[1] == "snoozed" and not [
              n for n in notices() if f"open_loop:{e['id']}" in n["payload"]["evidence"]], notices())
    clock[0] += D + 1
    k.tick(clock[0])
    check("K13-T29 a snooze that ends reopens the loop and reminds",
          the("invoice")["state"] == "open"
          and [n for n in notices() if f"open_loop:{e['id']}" in n["payload"]["evidence"]], the("invoice"))
    loops.edit(k, e["id"], what="final invoice", now=clock[0])
    check("K13-T29 an edit changes the words and withdraws the unsent reminder",
          the("final invoice")["payload"]["reminded_at"] is None and all(
              n["state"] == "withdrawn" for n in notices() if f"open_loop:{e['id']}" in n["payload"]["evidence"]), notices())
    bad = []
    for call in (lambda: loops.edit(k, e["id"], what="my diagnosis letter", now=clock[0]),
                 lambda: loops.edit(k, e["id"], what="Zed Quill letter", now=clock[0]),
                 lambda: loops.snooze(k, e["id"], clock[0] - 1, clock[0]),
                 lambda: loops.reopen(k, e["id"], clock[0])):
        try:
            call()
            bad.append(call)
        except ValueError:
            pass
    check("K13-T29 sensitive edits, a snooze into the past and reopening an open loop are refused", not bad, bad)
    out, _ = said("Eve sent it", {"action": "resolve", "ref": e["id"]})
    check("K13-T29 the user saying so in chat resolves it", the("final invoice")["state"] == "resolved", [out, the("final invoice")])
    loops.reopen(k, e["id"], clock[0])
    check("K13-T29 a closed loop can be reopened", the("final invoice")["state"] == "open", the("final invoice"))
    records.feedback(k, the("final invoice"), "stop", now=clock[0])
    check("K13-T29 feedback stop drops a loop", the("final invoice")["state"] == "dropped", the("final invoice"))

    said("Fay will confirm the venue", waiting("venue confirmation", "Fay"))
    e = the("venue confirmation")
    check("K13-T29 open loops reach the intake and look-back context",
          e["id"] in [r["id"] for r in loops.open_list(k)] and e["id"] in [r["ref"] for r in lookback.open_loops(k)], None)
    check("K13-T29 a job run reads a loop", surface.muse_manage_read({"kind": "open_loop", "id": e["id"]}, {"kind": "cron"})
          ["payload"]["what"] == "venue confirmation", None)
    (people_dir / "fay.md").write_text("# Fay\n\nSensitive: yes\n", encoding="utf-8")
    hidden = surface.muse_manage_read({"kind": "open_loop"}, {"kind": "cron"})
    seen_by_user = surface.muse_manage_read({"kind": "open_loop", "id": e["id"]}, {"kind": "user"})
    traced = why.trace(k.store, clock[0], entity_id=e["id"], view=claims.veil(k))
    check("K13-T29 a job run's trace of a hidden loop carries no words", "venue" not in json.dumps(traced), traced)
    clock[0] = e["payload"]["check_at"] + 1
    k.tick(clock[0])
    check("K13-T29 a page that turns Sensitive hides the loop from job runs and stops its reminder, not from the user",
          "venue" not in json.dumps(hidden) and seen_by_user["payload"]["what"] == "venue confirmation"
          and e["id"] not in [r["id"] for r in loops.open_list(k)]
          and not [n for n in notices() if f"open_loop:{e['id']}" in n["payload"]["evidence"]], hidden)
    (people_dir / "fay.md").unlink()

    out, ref = said("Gus will send the minutes of the offsite", waiting("offsite minutes", "Gus"))
    e = the("offsite minutes")
    clock[0] = e["payload"]["check_at"] + 1
    k.tick(clock[0])
    notice = next(n for n in notices() if f"open_loop:{e['id']}" in n["payload"]["evidence"])
    k.build_packet("intake", clock[0])
    records.forget(k, one(k.store, "signal", ref), now=clock[0])
    left = json.dumps([k.store.get(e["id"])["payload"], k.store.get(notice["id"]),
                       [p["payload"].get("context") for p in k.store.query("packet")]])
    check("K13-T29 forgetting the message scrubs its loop, the notice drafted from it and stored copies",
          "minutes" not in left and k.store.get(e["id"])["state"] == "dropped"
          and "\"forgotten\": true" in json.dumps(why.trace(k.store, clock[0], entity_id=notice["id"])), left)
    try:
        loops.add(k, ref, kind="waiting_on", what="offsite minutes", quote="x", now=clock[0])
        again = loops.add(k, ref, kind="waiting_on", what="offsite minutes", quote="x", now=clock[0])
    except ValueError as exc:
        again = str(exc)
    check("K13-T29 a forgotten loop is not rebuilt from old evidence", again == (None, "forgotten"), again)
    said("Hal will send the keys", waiting("spare keys", "Hal"))
    records.forget(k, the("spare keys"), now=clock[0])
    check("K13-T29 forget a loop scrubs it and leaves a tombstone",
          "keys" not in json.dumps([x["payload"] for x in k.store.query("open_loop")])
          and one(k.store, "tombstone", next(x for x in k.store.query("open_loop") if x["payload"].get("forgotten")
                                             and x["payload"]["signal_ref"] != ref)["natural_key"]), None)

    def reminders(e):
        return [n for n in notices() if f"open_loop:{e['id']}" in n["payload"]["evidence"]]

    def cron_sees(e):
        row = surface.muse_manage_read({"kind": "open_loop", "id": e["id"]}, {"kind": "cron"})
        return "what" in row["payload"]

    said("Ivy Stone will send the lease", waiting("lease copy", "Ivy Stone"))
    said("Jon will send the badge", waiting("badge", "Jon"))
    e, jon = the("lease copy"), the("badge")
    page = people_dir / "ivy.md"
    page.write_text("# Ivy Stone\n\nSensitive: yes\n", encoding="utf-8")
    clock[0] = e["payload"]["check_at"] + H
    k.tick(clock[0])
    records.forget_content(k, "memory/people/ivy.md", revision(page.read_bytes()), now=clock[0])
    check("K13-T29 forgetting a Sensitive page keeps the loops naming that person hidden from job runs",
          not page.exists() and not cron_sees(e) and e["id"] not in [r["id"] for r in loops.open_list(k)]
          and cron_sees(jon), [cron_sees(e), loops.open_list(k)])
    try:
        edited = loops.edit(k, e["id"], what="signed lease copy", now=clock[0])
    except ValueError as exc:
        edited = str(exc)
    check("K13-T29 the user can still reword a loop kept private, and it stays hidden",
          loops.live(k) and the("signed lease copy")["payload"]["private"] and not cron_sees(e), edited)

    said("Kim will send the roster", waiting("roster", "Kim"))
    e = the("roster")
    clock[0] = e["payload"]["check_at"] + 1
    listing = people.pages
    people.pages = lambda _k: (_ for _ in ()).throw(OSError("unreadable"))
    try:
        k.tick(clock[0])
        unread = (the("roster")["payload"]["reminded_at"], reminders(e))
    finally:
        people.pages = listing
    k.tick(clock[0] + 60)
    check("K13-T29 unreadable people pages neither remind nor mark; the reminder comes once they read again",
          unread == (None, []) and len(reminders(e)) == 1 and the("roster")["payload"]["reminded_at"], unread)

    out, ref = said("Lee will send the tickets", waiting("train tickets", "Lee"))
    e = the("train tickets")
    commitments.add(k, ref, what="book the seats", quote="x", now=clock[0])
    said("Max will confirm the date", waiting("Max  birthday", "Max"))
    other = the("Max  birthday")
    dates.add(k, "elsewhere-signal", label="max birthday", month=3, day=4, kind="birthday", quote="x", now=clock[0])
    clock[0] = the("Max  birthday")["payload"]["check_at"] + 1
    k.tick(clock[0])
    check("K13-T29 no reminder when a commitment shares the message or an annual date holds the wording",
          not reminders(e) and not reminders(other) and the("train tickets")["payload"]["reminded_at"]
          and loops.elsewhere(k.store, "anything", "elsewhere-signal"), [reminders(e), reminders(other)])

    said("Ned will send the map", waiting("map", "Ned"))
    e = the("map")
    loops.close(k, e["id"], "dropped", clock[0])
    out, _ = said("Ned sent it", {"action": "resolve", "ref": e["id"]})
    records.forget(k, the("map"), now=clock[0])
    again, _ = said("Ned really sent it", {"action": "drop", "ref": e["id"]})
    check("K13-T29 resolve or drop of a closed or forgotten loop is refused and the message is still disposed",
          all(o.get("state") == "disposed" and o.get("open_loop_reason") == "not_open" for o in (out, again)), [out, again])

    said("Oz will send the codes of conduct", waiting("conduct doc", "Oz"))
    e = the("conduct doc")
    loops.snooze(k, e["id"], clock[0] + D, clock[0])
    clock[0] += D + 1
    k.tick(clock[0])
    woken = the("conduct doc")
    check("K13-T29 a woken loop reminds and gets a 14-day passive window",
          woken["state"] == "open" and len(reminders(e)) == 1
          and abs(woken["deadline"] - woken["payload"]["check_at"] - 14 * D) < 5, woken)
    clock[0] += 30 * D
    k.tick(clock[0])  # whatever is left from before is raised or dropped first
    made = [loops.add(k, f"chat:cap{i}", kind="waiting_on", what=f"cap item {i}", quote="cap quote", counterparty="Pat", now=clock[0])[0]
            for i in range(5)]
    clock[0] += 4 * D
    k.tick(clock[0])
    first = sum(bool(reminders(e)) for e in made)
    clock[0] += D
    k.tick(clock[0])
    check("K13-T29 at most three loop reminders are raised a day, the rest wait for the next day",
          first == 3 and sum(bool(reminders(e)) for e in made) == 5, [first, [len(reminders(e)) for e in made]])
    said("I need the posters ready, the fair is in ten days",
         {"kind": "pre_event", "what": "fair posters", "due": _iso(clock[0] + 10 * D, k)})
    e = the("fair posters")
    event = e["payload"]["due_at"]
    loops.snooze(k, e["id"], clock[0] + D, clock[0])
    clock[0] += D + 1
    k.tick(clock[0])
    woken = the("fair posters")
    early = reminders(e)
    clock[0] = event - D + 1
    k.tick(clock[0])
    check("K13-T29 a snoozed pre-event loop keeps its eve reminder",
          not early and woken["payload"]["check_at"] == event - D and woken["deadline"] == event + 14 * D
          and len(reminders(e)) == 1, [woken, early, reminders(e)])
    return k


def part_timed_reminders(base):
    """R19: a reminder due with a time of day skips quiet hours; a date-only one, an old row and every other gate stay."""
    from hermes_muse.kernel import commitments, intake
    from hermes_muse.kernel.store import keys as store_keys

    night = T0 + 15 * H  # 01:00 profile time, outside the 9-22 waking window
    morning = T0 + 23 * H  # 09:00 next day
    clock = [night]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "home", {"ordinary_per_day": 5})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])

    def remind(signal, due, **kw):
        c = commitments.add(k, signal, kind="reminder", what=f"Call {signal}", due_at=due, now=T0, **kw)
        commitments.due(k, due)
        return c, next(n for n in k.store.query("notice") if f"commitment:{c['id']}" in n["payload"]["evidence"])

    c1, n1 = remind("timed", night, timed=True)
    check("R19 a timed reminder due in quiet hours is scheduled at its due time",
          n1["state"] == "scheduled" and n1["payload"]["on_time"] and n1["payload"]["next_eligible"] <= night, n1["payload"])
    got = notifier.claim(k, host.cron.job("deliver"), "exec-timed", night)
    check("R19 and claimed then, not held to 09:00", [e["id"] for e in got] == [n1["id"]], [e["state"] for e in got])
    c2, n2 = remind("dateonly", night)
    check("R19 a date-only reminder keeps the quiet-hours hold",
          not n2["payload"].get("on_time") and n2["payload"]["next_eligible"] == morning, n2["payload"].get("next_eligible"))
    check("R19 has_time reads only a time of day",
          commitments.has_time("2026-11-02T01:00") and commitments.has_time("2026-11-02 01:00")
          and not commitments.has_time("2026-11-02") and not commitments.has_time(None), None)
    made = commitments._payload
    commitments._payload = lambda *a, **kw: {key: v for key, v in made(*a, **kw).items() if key != "timed"}  # a row from before R19
    try:
        legacy = commitments.add(k, "legacy", kind="reminder", what="Call legacy", due_at=night, now=T0, timed=True)
    finally:
        commitments._payload = made
    commitments.due(k, night)
    n3 = next(n for n in k.store.query("notice") if f"commitment:{legacy['id']}" in n["payload"]["evidence"])
    check("R19 an old row without the flag is held to 09:00 as before",
          "timed" not in legacy["payload"] and not n3["payload"].get("on_time") and n3["payload"]["next_eligible"] == morning,
          n3["payload"].get("next_eligible"))
    # budget and blocked topics still apply to a timed reminder
    k2 = Kernel(make_home(base / "home2", {"ordinary_per_day": 0}), adapter=host, clock=lambda: clock[0])
    c4 = commitments.add(k2, "budget", kind="reminder", what="Call budget", due_at=night, now=T0, timed=True)
    commitments.due(k2, night)
    n4 = next(iter(k2.store.query("notice")))
    check("R19 a zero ordinary budget still withdraws a timed reminder", n4["state"] == "withdrawn", n4["state"])
    k3 = Kernel(make_home(base / "home3", {"ordinary_per_day": 1}), adapter=host, clock=lambda: clock[0])
    commitments.add(k3, "spent", kind="reminder", what="Call spent", due_at=night, now=T0, timed=True)
    commitments.add(k3, "spent2", kind="reminder", what="Call spent2", due_at=night, now=T0, timed=True)
    commitments.due(k3, night)
    first = notifier.claim(k3, host.cron.job("deliver"), "exec-b", night)
    rest = [n for n in k3.store.query("notice") if n["state"] == "scheduled"]
    check("R19 the daily budget still holds a second timed reminder to tomorrow",
          len(first) == 1 and len(rest) == 1 and rest[0]["payload"]["next_eligible"] > night, [n["payload"].get("next_eligible") for n in rest])
    k6 = Kernel(make_home(base / "home6", {"blocked_topics": [notifier.COMMITMENT_TOPIC]}), adapter=host, clock=lambda: clock[0])
    commitments.add(k6, "blocked", kind="reminder", what="Call blocked", due_at=night, now=T0, timed=True)
    commitments.due(k6, night)
    check("R19 blocked_topics still withdraws a timed reminder",
          next(iter(k6.store.query("notice")))["state"] == "withdrawn", None)
    # update path flips the flag
    c5 = commitments.add(k, "flip", kind="reminder", what="Call flip", due_at=night + D, now=T0)
    commitments.update(k, c5["id"], due_at=night + D + H, timed=True, now=T0)
    on = k.store.get(c5["id"])["payload"]["timed"]
    commitments.update(k, c5["id"], due_at=night + D + 2 * H, now=T0)
    check("R19 updating the due flips timed with it", on is True and k.store.get(c5["id"])["payload"]["timed"] is False, on)
    # timed_reminders_quiet_hours: off holds a timed reminder like a date-only one, decided at schedule and at claim
    def prefs_file(h, **changes):
        (h / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps({"ordinary_per_day": 5, **changes}) + " -->\n# Preferences\n", encoding="utf-8")
    ko = Kernel(make_home(base / "home7", {"ordinary_per_day": 5, "timed_reminders_quiet_hours": False}), adapter=host, clock=lambda: clock[0])
    commitments.add(ko, "off", kind="reminder", what="Call off", due_at=night, now=T0, timed=True)
    commitments.due(ko, night)
    n7 = next(iter(ko.store.query("notice")))
    check("R19 preference off: a timed reminder waits for the waking window at schedule time",
          n7["payload"]["on_time"] and n7["payload"]["next_eligible"] == morning, n7["payload"].get("next_eligible"))
    prefs_file(ko.home)  # key missing -> default true: it goes at the next claim
    got = notifier.claim(ko, host.cron.job("deliver"), "exec-on", night)
    check("R19 turning it on lets an already-held timed reminder go at the next claim", [e["id"] for e in got] == [n7["id"]], [e["state"] for e in got])
    kf = Kernel(make_home(base / "home8", {"ordinary_per_day": 5}), adapter=host, clock=lambda: clock[0])
    commitments.add(kf, "flip2", kind="reminder", what="Call flip2", due_at=night, now=T0, timed=True)
    commitments.due(kf, night)
    check("R19 a missing key reads as on (scheduled at its due time)",
          next(iter(kf.store.query("notice")))["payload"]["next_eligible"] <= night, None)
    prefs_file(kf.home, timed_reminders_quiet_hours=False)
    held = notifier.claim(kf, host.cron.job("deliver"), "exec-off", night)
    check("R19 turning it off holds an already-scheduled timed reminder at claim time",
          held == [] and next(iter(kf.store.query("notice")))["state"] == "scheduled", [e["state"] for e in held])
    return k


def part_v097_minutes(base):
    """v0.9.7: waking hours on the quarter hour; every window computation goes through common.window/awake/opening."""
    from hermes_muse import surface
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import brief, commitments
    at = lambda h, m=0, day=21: datetime(2026, 12, day, h, m, tzinfo=UTC).timestamp()
    clock = [at(7, 20)]
    k = Kernel(make_home(base, {"start_hour": 7, "start_minute": 30, "end_hour": 22, "end_minute": 15, "brief": True}),
               adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])
    prefs = notifier.preferences(k.home)
    gate = lambda pr, t: notifier.gate("ordinary", pr, t, UTC)
    check("v097 07:30 start: a notice at 07:20 waits until 07:30; 07:30 and 22:14 go at once; 22:15 waits until tomorrow 07:30",
          gate(prefs, at(7, 20)) == at(7, 30) and gate(prefs, at(7, 30)) == at(7, 30) and gate(prefs, at(22, 14)) == at(22, 14)
          and gate(prefs, at(22, 15)) == at(7, 30, 22), [gate(prefs, at(7, 20)), gate(prefs, at(22, 15))])
    night = {**prefs, "start_hour": 22, "start_minute": 30, "end_hour": 6, "end_minute": 15}
    inside = [notifier.awake(night, datetime.fromtimestamp(at(h, m), UTC)) for h, m in ((22, 29), (22, 30), (23, 0), (3, 0), (6, 14), (6, 15), (12, 0))]
    check("v097 a window crossing midnight with minutes (22:30-06:15): edges are to the minute; midday waits until 22:30",
          inside == [False, True, True, True, True, False, False] and gate(night, at(12)) == at(22, 30) and gate(night, at(6, 15)) == at(22, 30),
          inside)
    check("v097 next_brief respects 07:30 (waits at 07:20, now at 07:30, tomorrow after 22:15)",
          brief.next_brief(prefs, at(7, 20), UTC) == "2026-12-21T07:30:00+00:00" and brief.next_brief(prefs, at(7, 31), UTC) == "2026-12-21T07:31:00+00:00"
          and brief.next_brief(prefs, at(22, 15), UTC) == "2026-12-22T07:30:00+00:00")
    commitments.add(k, "sig:v097-brief", what="Synthetic task", due_at=at(18), now=clock[0])
    early = brief.due(k, at(7, 20))
    on_time = brief.due(k, at(7, 35))
    check("v097 the daily brief is not drafted at 07:20 and is drafted at 07:35 with a 07:30 start", early == 0 and on_time == 1, (early, on_time))
    base_pref = {**common.DEFAULT_PREFERENCES, "start_hour": 7, "start_minute": 30, "briefing": True}
    for time_, ok in (("07:15", False), ("07:29", False), ("07:30", True), ("21:59", True), ("22:00", False)):
        try:
            common.check_preferences({**base_pref, "briefing_time": time_})
            passed = True
        except ValueError as exc:
            passed = not ("briefing_time" in str(exc) and "07:30" in str(exc))  # False when it names the field and the window
        check(f"v097 Briefing {time_} with a 07:30 start is {'accepted' if ok else 'rejected naming briefing_time'}", passed == ok, time_)
    try:
        common.check_preferences({**base_pref, "end_minute": 15, "briefing_evening": "22:15"})
        evening = "accepted"
    except ValueError as exc:
        evening = str(exc)
    check("v097 an evening slot at the closing minute (end 22:15) is outside the window", "briefing_evening" in evening, evening)
    bad = []
    for change in ({"start_minute": 10}, {"end_minute": "30"}, {"start_minute": True}, {"end_minute": 60}, {"end_hour": 24, "end_minute": 15}):
        try:
            common.check_preferences({**common.DEFAULT_PREFERENCES, **change})
            bad.append(("accepted", change))
        except ValueError as exc:
            if not any(n in str(exc) for n in change if n.endswith("minute")):
                bad.append((str(exc), change))
    for change in ({"start_minute": 10}, {"end_minute": 7}):
        try:
            surface.check_preferences_changes(change)
            bad.append(("surface accepted", change))
        except DomainError as exc:
            if exc.details.get("field") != next(iter(change)):
                bad.append((str(exc), change))
    check("v097 invalid minute values are rejected with the field named (metadata check and surface)", not bad, bad)
    ok24 = common.check_preferences({**common.DEFAULT_PREFERENCES, "end_hour": 24, "end_minute": 0, "start_minute": 45})
    check("v097 end_hour 24 with end_minute 0 is valid; minutes are in defaults and the Dashboard field list",
          ok24 and common.DEFAULT_PREFERENCES["start_minute"] == 0 and {"start_minute", "end_minute"} <= set(surface.PREFERENCES_UI)
          and "start_minute" in surface.preferences_fields())
    pair = ponder.pick({"start_hour": 7, "start_minute": 30, "end_hour": 22, "end_minute": 15}, rng=lambda n: 0)
    wrap = [ponder.pick(night, rng=lambda n, v=v: n - 1 if v else 0) for v in (0, 1)]
    rnd = [ponder.pick({"start_hour": 22, "start_minute": 30, "end_hour": 6, "end_minute": 15}) for _ in range(200)]
    minute_of = lambda e: (lambda f: int(f[1]) * 60 + int(f[0]))(e.split()[:2])
    in_night = all(notifier.awake(night, datetime(2026, 12, 21, *divmod(minute_of(e), 60), tzinfo=UTC)) and True
                   for r in rnd for e in r.values())
    check("v097 ponder still works: pair starts at 07:30 and is 3h apart; a 22:30-06:15 window keeps both times inside; 5h45m window keeps defaults",
          pair == {"ponder-1": "30 7 * * *", "ponder-2": "30 10 * * *"} and all(wrap) and in_night
          and ponder.pick({"start_hour": 9, "start_minute": 30, "end_hour": 15, "end_minute": 15}) is None
          and ponder.pick({"start_hour": 9, "start_minute": 15, "end_hour": 15, "end_minute": 15}) is not None, (pair, wrap))
    old = make_home(base / "old", None)
    (old / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"start_hour": 9, "end_hour": 22} -->\n', encoding="utf-8")
    before = notifier.preferences(old)
    check("v097 an old file without the keys behaves as today (09:00-22:00, minutes 0)",
          common.window(before) == (540, 1320) and gate(before, at(8, 59)) == at(9) and gate(before, at(9)) == at(9)
          and gate(before, at(22)) == at(9, 0, 22) and before["start_minute"] == 0 and before["end_minute"] == 0)
    from hermes_muse.kernel import companion
    check("v097 first-run setup: presets write minutes 0, and Keep shows HH:MM only when minutes are set",
          all(v["start_minute"] == 0 and v["end_minute"] == 0 for v in companion.SETUP["hours"].values())
          and companion._hours({"start_hour": 9, "end_hour": 22}) == "9-22"
          and companion._hours({"start_hour": 7, "start_minute": 30, "end_hour": 22}) == "07:30-22:00"
          and companion._hours({"start_hour": 7, "end_hour": 22, "end_minute": 15}) == "07:00-22:15")
    return k
