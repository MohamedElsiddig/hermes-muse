"""Kernel acceptance parts: people_claims (moved unchanged from tests/kernel_acceptance.py)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_people(base):
    """K13-T9: code ranks people pages; the nightly batch offers changed maintenance areas; only derived files are written."""
    from hermes_muse.kernel import commitments, maintenance, people
    from hermes_muse.surface import Surface

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "main")
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    muse = home / "muse"

    def page(rel, text):
        (muse / rel).parent.mkdir(parents=True, exist_ok=True)
        (muse / rel).write_text(text, encoding="utf-8")

    def said(n, text):
        ref = host.add("chat", "user", text, clock[0] - 100 + n)
        intake.capture(k, clock[0])
        return ref

    def maint(packet):
        return [i for i in packet["items"] if i["kind"] == "maintenance"]

    page("memory/people/INDEX.md", "# Index\n\nQuillon Vantrell\n")
    quiet = k.build_packet("nightly", T0)
    check("K13-T9 no input: no maintenance item and no model call", quiet["id"] is None and quiet["items"] == [], quiet["items"])

    for i in range(1, 7):
        page(f"memory/people/p{i}.md", f"# Testperson{i}\n\n- Aliases: Nick{i}\n")
    page("memory/groups/garden-club.md", "# Garden Club\n")
    page("memory/people/hidden.md", "# Secretia\n\nSensitive: yes\n")
    for i in range(1, 7):
        for n in range(i):
            said(i * 10 + n, f"spoke with Nick{i} about plan {n}")
    said(90, "the garden club meets")
    said(91, "Secretia and Testperson1 had a private matter")
    commitments.add(k, "chat:ref-1", what="send Testperson1 the notes", now=clock[0])
    ranked = people.top(k, clock[0])
    check("K13-T9 ranking is deterministic, top 5, aliases and open loops count, sensitive pages and text naming them excluded",
          [r["name"] for r in ranked] == ["Testperson6", "Testperson5", "Testperson1", "Testperson4", "Testperson3"]
          or [r["name"] for r in ranked] == ["Testperson6", "Testperson5", "Testperson4", "Testperson1", "Testperson3"],
          ranked)
    check("K13-T9 ranking carries counts only: no relationship is inferred and no sensitive name appears",
          ranked == people.top(k, clock[0]) and all(set(r) == {"name", "kind", "score", "mentions", "open_loops"} for r in ranked)
          and next(r for r in ranked if r["name"] == "Testperson1")["mentions"] == 1
          and next(r for r in ranked if r["name"] == "Testperson1")["open_loops"] == 1 and "Secretia" not in json.dumps(ranked),
          ranked)
    page("DECISIONS.md", "# Decisions\n\n- 2026-10-28: no calls before ten.\n")
    for n in range(12):
        write_goal(home, f"g{n}", title=f"Goal {n}")
    goals.sync(k, clock[0])
    patrol, ponder_packet = seen(k.build_packet("patrol", clock[0])), seen(k.build_packet("ponder", clock[0]))
    check("K13-T9 patrol and ponder carry the same context.people, ranked with the open goals",
          patrol["context"]["people"] == people.top(k, clock[0]) == ponder_packet["context"]["people"], patrol["context"].get("people"))
    packet = seen(k.build_packet("nightly", clock[0]))
    offered = maint(packet)
    check("K13-T9 two reserved slots lead a full nightly batch of at most 10, bookkeeping hidden from the model",
          [i["area"] for i in offered] == ["alignment", "relationships"] and packet["items"][:2] == offered
          and len(packet["items"]) == 10 and packet["items"][2]["kind"] == "goal"
          and "maintenance" in packet["schema"] and all("seen" not in i for i in packet["items"])
          and "Secretia" not in json.dumps(offered) and len(json.dumps(offered)) < 2 * maintenance.AREA_MAX,
          [i["kind"] for i in packet["items"]])

    k.start_run("nightly", job_id="job-n", execution_id="m-fail", packet_id=packet["id"])
    host.outcomes["m-fail"] = {"status": "failed", "execution_id": "m-fail"}
    k.tick(clock[0])
    again = k.build_packet("nightly", clock[0])
    check("K13-T9 a failed run releases its maintenance items", [i["ref"] for i in maint(again)] == ["maint:alignment", "maint:relationships"],
          [i["ref"] for i in again["items"]])

    files = {p: p.read_bytes() for p in (muse / "memory").rglob("*.md")}
    told = len(k.store.query("notice"))
    bad = k.submit(again["id"], [
        {"candidate_ref": "maint:alignment", "area": "relationships", "decision": "record", "summary": "x"},
        {"candidate_ref": "maint:relationships", "area": "relationships", "decision": "record", "summary": "x",
         "source_refs": ["person:hidden"]}], clock[0])
    pending = k.store.meta("maintenance", {})
    good = k.submit(again["id"], [
        {"candidate_ref": "maint:alignment", "area": "alignment", "decision": "no_change"},
        {"candidate_ref": "maint:relationships", "area": "relationships", "decision": "record", "title": "Open loops",
         "summary": "Testperson1 waits for notes.", "source_refs": ["person:p1"]}], clock[0])
    derived = muse / maintenance.rel("relationships")
    check("K13-T9 per-item errors leave the watermark; record writes only the derived file, no_change only advances",
          all("error" in r for r in bad) and pending == {} and [r.get("result") for r in good] == ["no_change", "recorded"]
          and derived.read_text(encoding="utf-8").startswith("# Open loops")
          and not (muse / maintenance.rel("alignment")).exists() and sorted(k.store.meta("maintenance", {})) == ["alignment", "relationships"]
          and files == {p: p.read_bytes() for p in (muse / "memory").rglob("*.md")}
          and not (home / "memories").exists() and len(k.store.query("notice")) == told,
          {"bad": bad, "good": good})

    for n in range(12):  # the goals area (K13-T14) has its own part; here only the people areas are watched
        goals.update(k, f"g{n}", {"status": "cancelled"}, by="user", now=clock[0])
    clock[0] = T0 + D
    unchanged = k.build_packet("nightly", clock[0])
    page("DECISIONS.md", "# Decisions\n\n- 2026-10-29: mornings are for writing.\n")
    clock[0] = T0 + 2 * D
    changed = k.build_packet("nightly", clock[0])
    check("K13-T9 an unchanged area is not offered again; a changed one is",
          maint(unchanged) == [] and [i["area"] for i in maint(changed)] == ["alignment"],
          {"unchanged": [i["ref"] for i in maint(unchanged)], "changed": [i["ref"] for i in maint(changed)]})

    s = Surface(k)
    revision_of = people.Files(home).read("memory/people/p1.md")
    from hermes_muse.content_io import revision
    user, job = {"kind": "user", "session_id": "chat"}, {"kind": "cron", "session_id": "cron"}
    gone = s.handle("muse_manage", {"action": "forget", "data": {"kind": "note", "id": "person:p1",
                                                                 "expected_revision": revision(revision_of)}}, user)
    write = {"action": "content_write", "data": {"kind": "note", "id": "person:p1", "body": "# Testperson1\n", "expected_revision": "absent"}}
    refused, allowed = s.handle("muse_manage", write, job), s.handle("muse_manage", write, user)
    stones = k.store.query("tombstone")
    check("K13-T9 forgetting a page removes it and what was derived, leaves a nameless tombstone, and no job run recreates it",
          gone["ok"] and not derived.exists() and len(stones) == 1 and "p1" not in json.dumps(stones)
          and not refused["ok"] and refused["code"] == "permission_denied" and allowed["ok"],
          {"gone": gone, "refused": refused, "allowed": allowed})

    clock[0] = T0 + 3 * D
    again = k.build_packet("nightly", clock[0])
    k.submit(again["id"], [{"candidate_ref": "maint:relationships", "area": "relationships", "decision": "record",
                            "summary": "Testperson6 is busy."}], clock[0])
    had = derived.exists()
    page("memory/people/p6.md", "# Testperson6\n\nSensitive: yes\n")
    clock[0] = T0 + 4 * D
    rebuilt = k.build_packet("nightly", clock[0])
    check("K13-T9 a page turned sensitive drops the summary that may name it, and offers the area again without it",
          had and not derived.exists() and "relationships" in [i["area"] for i in maint(rebuilt)]
          and "Testperson6" not in json.dumps(maint(rebuilt)), maint(rebuilt))

    clock[0] = T0 + 5 * D
    before = k.build_packet("nightly", clock[0])
    records.forget(k, k.store.query("signal")[0], now=clock[0] + 1)
    late = k.submit(before["id"], [{"candidate_ref": "maint:relationships", "area": "relationships", "decision": "record",
                                    "summary": "old"}], clock[0] + 2)
    check("K13-T9 an answer offered before a forget is refused and writes nothing",
          "error" in late[0] and not derived.exists() and k.store.meta("maintenance", {}) == {}, late)
    held = json.dumps([e["payload"] for e in k.store.query("packet")])
    check("K13-T9 forget also clears the people copies held in packets", '"mentions"' not in held and "Testperson5" not in held, held[:300])

    record = k.submit(before["id"], [{"candidate_ref": "maint:alignment", "area": "alignment", "decision": "no_change"}], clock[0] + 2)
    check("K13-T9 the refusal covers every area offered before the forget", "error" in record[0], record)

    pk = Kernel(make_home(base / "private", {"ordinary_per_day": None}), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    pk.adapter.private["telegram:1"] = True  # the host resolved it to a direct, unshared chat
    results = {}
    for n, route in enumerate(("room:family", "all", "", "origin", "telegram:1,room:x", "bot-chat", "local", "telegram:1")):
        e = notifier.draft(pk, text=f"private {n}", upstream_id=f"private-{n}", now=T0)
        patch(pk.store, e["id"], reason="test", payload={"private": True}, now=T0)
        notifier.claim(pk, {"id": "j", "deliver": route}, f"x{n}", T0)
        results[route] = pk.store.get(e["id"])["state"]
    check("K13-T9 a private notice is claimed only for a route the user reads alone",
          [results[r] for r in results] == ["withdrawn"] * 5 + ["sending"] * 3
          and any(d["payload"]["reason"] == "private_context_wrong_channel" for d in pk.store.query("decision")), results)
    return k


def part_people_private(base):
    """K13-T9 review: the Sensitive filter fails closed, whatever the page looks like."""
    from hermes_muse.content_io import revision
    from hermes_muse.kernel import commitments, maintenance, people
    from hermes_muse.surface import Surface

    def setup(name):
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        home = make_home(base / name)
        k = Kernel(home, adapter=host, clock=lambda: clock[0])

        def page(rel, text):
            (home / "muse" / rel).parent.mkdir(parents=True, exist_ok=True)
            (home / "muse" / rel).write_bytes(text if isinstance(text, bytes) else text.encode())

        def said(text, at=None):
            clock[0] = at or clock[0]
            host.add("chat", "user", text, clock[0] - 1)
            intake.capture(k, clock[0])

        page("memory/people/bob.md", "# Bob\n")
        return k, home, page, said, clock

    def shown(k, at=T0):
        return json.dumps([people.top(k, at), maintenance.items(k, at, frozenset())], ensure_ascii=False)

    def answer(k, at, *areas):
        packet = k.build_packet("nightly", at)
        return packet, k.submit(packet["id"], [{"candidate_ref": f"maint:{a}", "area": a, "decision": "record",
                                                "summary": "kept"} for a in areas], at)

    def derived(home):
        return sorted(a for a in maintenance.AREAS if (home / "muse" / maintenance.rel(a)).exists())

    hide = "Sensitive: yes\n"
    cases = {
        "line past 8000 chars": ("alice.md", "# Alice\n" + "x\n" * 4100 + hide, "Bob and Alice: diagnosis"),
        "name inside Chinese": ("alice.md", "# Alice\n" + hide, "和Alice聊了她的病情 diagnosis, Bob"),
        "alias ending in )": ("al.md", "# Zed Secretname\nAliases: Al (ex), Jr.\n" + hide, "Bob: Al (ex) diagnosis"),
        "heading ending in )": ("zz.md", "# Secretia (sister)\n" + hide, "Bob: Secretia (sister) diagnosis"),
        "file name with a space": ("Alice Doe.md", "# A\n" + hide, "Bob and Alice Doe diagnosis"),
        "non-ASCII file name": ("\u5f20\u4f1f.md", "# Z\n" + hide, "Bob \u548c\u5f20\u4f1f diagnosis"),
        "alias list": ("a.md", "# Alice Doe\nAliases:\n- Ally\n" + hide, "Bob: Ally diagnosis"),
        "byte order mark": ("a.md", "\ufeffSensitive: yes\n# Alice\n", "Bob: Alice diagnosis"),
        "CR line ends": ("a.md", "# Alice\r" + hide.strip() + "\r", "Bob: Alice diagnosis"),
        "marker heading": ("alice.md", "# Alice\n\n## Sensitive\n\nyes\n", "Bob: Alice diagnosis"),
        "marker heading, list value": ("alice.md", "# Alice\n**Notes**\n### Sensitive (health) ###\n- true\n", "Bob: Alice diagnosis"),
        "marker heading first": ("alice.md", "## Sensitive\ntrue\n# Alice Cooper\n", "Bob: Alice Cooper diagnosis"),
        "aliases heading": ("a.md", "# Zed Secretname\n## Aliases\n- Ally\n" + hide, "Bob: Ally diagnosis"),
        "not UTF-8": ("alice.md", "# Alice\nSensitive: yes \xe9\n".encode("latin-1"), "Bob: Alice diagnosis"),
        "over 1 MB": ("alice.md", "# Alice\n" + "x" * (1024 * 1024 + 1), "Bob: Alice diagnosis"),
    }
    leaked = []
    for n, (label, (name, text, message)) in enumerate(cases.items()):
        k, home, page, said, clock = setup(f"leak{n}")
        page("memory/people/" + name, text)
        said("saw Bob")
        said(message)
        if "diagnosis" in shown(k) or "Bob" not in shown(k):
            leaked.append(label)
    check("K13-T9 text naming a sensitive page stays out, however the page is written or unreadable", not leaked, leaked)

    k, home, page, said, clock = setup("cap")
    for n in range(101):
        page(f"memory/people/c{n:03}.md", f"# Person{n:03}\n")
    page("memory/people/zed.md", "# Zelda\n" + hide)
    said("Bob and Zelda: diagnosis")
    check("K13-T9 the page cap limits ranking, never the sensitive check", "diagnosis" not in shown(k), shown(k)[:300])

    k, home, page, said, clock = setup("folder")
    page("DECISIONS.md", "# Decisions\n\n- no calls.\n")
    (home / "muse" / "memory" / "groups").write_text("not a folder")
    said("saw Bob")
    patrol = k.build_packet("patrol", T0)
    health_item = invariants.people_pages(home)
    check("K13-T9 a folder that cannot be listed: no people context, no maintenance, and Health says so",
          people.top(k, T0) == [] and "people" not in patrol["context"] and maintenance.items(k, T0, frozenset()) == []
          and health_item["level"] == "medium" and health_item["fix"], health_item)
    k, home, page, said, clock = setup("unreadable")
    fine = invariants.people_pages(home)
    page("memory/people/secretname.md", b"\xff")
    broken = invariants.people_pages(home)
    check("K13-T9 Health counts unreadable pages without naming them",
          fine["level"] == "ok" and broken["level"] == "medium" and "secretname" not in json.dumps(broken), [fine, broken])

    k, home, page, said, clock = setup("decisions")
    page("memory/people/alice.md", "# Alice\n" + hide)
    page("memory/groups/circle.md", "# Alice support circle\nAliases: garden\n")
    page("memory/people/bob.md", "# Bob\n- lunch on Friday\n- worried about Alice\n")
    page("DECISIONS.md", "# Decisions\n\n- never mention Alice's diagnosis\n- no calls before ten\n")
    said("saw Bob at the garden")
    packet = k.build_packet("nightly", T0)
    text = json.dumps([packet, [e["payload"] for e in k.store.query("packet")]])
    check("K13-T9 decision and page lines naming a hidden person are dropped; a page named after one is skipped",
          "Alice" not in text and "no calls before ten" in text and "lunch on Friday" in text
          and [r["name"] for r in people.top(k, T0)] == ["Bob"], text[:600])
    out = k.submit(packet["id"], [
        {"candidate_ref": "maint:alignment", "area": "alignment", "decision": "record", "summary": "Alice has a diagnosis"},
        {"candidate_ref": "maint:relationships", "area": "relationships", "decision": "record", "title": "About Alice",
         "summary": "ok"}], T0)
    check("K13-T9 a summary or title naming a hidden person is refused without repeating the name",
          all("error" in r and "Alice" not in r["error"] for r in out) and derived(home) == [], out)

    s, user = Surface(k), {"kind": "user", "session_id": "chat"}
    goals.create(k, title="Synthetic goal", criteria="c", by="user", now=T0)
    slug = k.store.query("goal")[0]["natural_key"]
    kept = []
    for kind, key, rel in (("note", "daily:2026-10-29", "memory/2026-10-29.md"), ("dream", "2026-10-29", "dreams/2026-10-29.md"),
                           ("goal_file", f"{slug}/a.md", f"workspace/goals/{slug}/files/a.md")):
        page(rel, "x\n")
        for area in maintenance.AREAS:
            page(maintenance.rel(area), "old\n")
        got = s.handle("muse_manage", {"action": "forget", "data": {"kind": kind, "id": key, "expected_revision": revision(b"x\n")}}, user)
        if not got["ok"] or derived(home):
            kept.append([kind, got])
    check("K13-T9 forgetting a daily note, dream or goal file drops the derived summaries too", not kept, kept)

    k, home, page, said, clock = setup("aging")
    page("memory/people/carl.md", "# Carl\n")
    said("saw Bob")
    said("saw Carl", T0 + 10 * D)
    answer(k, T0 + 10 * D, "relationships")
    check("K13-T9 a signal ageing out alone re-offers nothing", maintenance.items(k, T0 + 31 * D, frozenset()) == [],
          maintenance.items(k, T0 + 31 * D, frozenset()))

    k, home, page, said, clock = setup("gone")
    commitments.add(k, "chat:r", what="call Bob", now=T0)
    said("saw Bob")
    answer(k, T0, "relationships")
    before = maintenance.items(k, T0 + 1, frozenset())
    commitments.update  # closing is the change: nothing new appears
    patch(k.store, k.store.query("commitment")[0]["id"], "done", reason="test", now=T0 + 1)
    after = maintenance.items(k, T0 + 2, frozenset())
    check("K13-T9 a closed open item re-offers the area", before == [] and [i["area"] for i in after] == ["relationships"], after)

    k, home, page, said, clock = setup("turned")
    page("memory/people/carl.md", "# Carl\n")
    page("DECISIONS.md", "# Decisions\n\n- no calls before ten\n")
    said("saw Bob and Carl")
    said("saw Bob alone")
    answer(k, T0, "alignment", "relationships")
    both = derived(home)
    page("memory/people/carl.md", "# Carl\n" + hide)
    again = maintenance.items(k, T0 + 1, frozenset())
    check("K13-T9 a page turned sensitive drops both summaries and offers both areas again",
          both == ["alignment", "relationships"] and derived(home) == [] and [i["area"] for i in again] == both, [both, again])
    answer(k, T0 + D, "alignment", "relationships")
    both_again = derived(home)
    page("memory/people/new.md", "# Dana\n" + hide)
    maintenance.items(k, T0 + D + 1, frozenset())
    check("K13-T9 a new sensitive page drops both summaries too", both_again == both and derived(home) == [], [both_again, derived(home)])

    k, home, page, said, clock = setup("speed")
    for n in range(200):
        page(f"memory/{'people' if n < 100 else 'groups'}/n{n:03}.md", f"# Person Number{n}\nAliases: Pn{n}, Nn{n}\n")
    for n in range(200):
        k.adapter.add("chat", "user", f"msg {n} with Pn{n % 50} " + "lorem ipsum dolor sit amet " * 60, T0 - 1000 + n)
    for _ in range(10):
        intake.capture(k, T0)
    started = time.perf_counter()
    people.top(k, T0)
    took = time.perf_counter() - started
    check("K13-T9 ranking 200 pages against 200 signals is quick", len(k.store.query("signal")) == 200 and took < 3, round(took, 2))

    hide = "Sensitive: yes\n"
    spelled = {"curly apostrophe in the text": ("# Mary O'Brien\n" + hide, "Mary O\u2019Brien"),
               "curly apostrophe in the page": ("# Mary O\u2019Brien\n" + hide, "Mary O'Brien"),
               "hyphen written as a space": ("# Jean-Luc Roux\n" + hide, "Jean Luc Roux"),
               "double space": ("# Qori Zed\n" + hide, "Qori  Zed"),
               "task box": ("# Qori Zed\n- [x] Sensitive: yes\n", "Qori Zed"),
               "qualified marker": ("# Qori Zed\nSensitive (health): yes\n", "Qori Zed"),
               "numbered aliases": ("# Qori Zed\nAliases:\n1. Ally\n2) Bo\n" + hide, "Ally")}
    leaked = []
    for n, (label, (text, message)) in enumerate(spelled.items()):
        k, home, page, said, clock = setup(f"spelled{n}")
        page("memory/people/zq.md", text)
        said("saw Bob")
        said(f"Bob and {message}: diagnosis")
        if "diagnosis" in shown(k) or "Bob" not in shown(k):
            leaked.append(label)
    check("K13-T9 other spellings of a marker or a name still hide", not leaked, leaked)

    k, home, page, said, clock = setup("between")
    page("memory/people/alice.md", "# Alice\nworks at X\n")
    said("Alice is unwell")
    packet = k.build_packet("nightly", T0)
    page("memory/people/alice.md", "# Alice\n" + hide)
    out = k.submit(packet["id"], [{"candidate_ref": "maint:relationships", "area": "relationships", "decision": "record",
                                   "summary": "She is unwell.", "source_refs": ["person:alice"]}], T0)
    check("K13-T9 an answer is refused when a page turned sensitive since it was offered",
          "error" in out[0] and derived(home) == [], out)

    k, home, page, said, clock = setup("bytes")
    folder = os.fsencode(home / "muse" / "memory" / "people")
    with open(folder + b"/Jos\xe9.md", "wb") as stream:
        stream.write(b"Aliases: Pepe\n")
    page("DECISIONS.md", "# Decisions\n\n- no calls.\n")
    said("saw Bob")
    said("Pepe: diagnosis")
    said("Jos\u00e9: diagnosis")
    built = {}
    for job in ("patrol", "ponder", "nightly"):
        try:
            packet = k.build_packet(job, T0)  # review items and recent messages are not filtered
            built[job] = json.dumps([[i for i in packet["items"] if i["kind"] == "maintenance"],
                                     (packet.get("context") or {}).get("people")], ensure_ascii=False)
        except Exception as exc:  # the point of the check: no build may fail
            built[job] = f"diagnosis {type(exc).__name__}"
    item = invariants.people_pages(home)
    check("K13-T9 a file name that is not UTF-8 is hidden, reported and breaks no packet",
          all("diagnosis" not in v for v in built.values()) and "Bob" in built["nightly"] and item["level"] == "medium",
          [built["nightly"][:200], item])

    k, home, page, said, clock = setup("retry")
    s, user = Surface(k), {"kind": "user", "session_id": "chat"}
    page("memory/people/alice.md", "# Alice\n")
    (home / "muse" / maintenance.rel("relationships")).mkdir(parents=True)
    forget = {"action": "forget", "data": {"kind": "note", "id": "person:alice", "expected_revision": revision(b"# Alice\n")}}
    first = s.handle("muse_manage", forget, user)
    there = (home / "muse" / "memory" / "people" / "alice.md").exists()
    (home / "muse" / maintenance.rel("relationships")).rmdir()
    second = s.handle("muse_manage", forget, user)
    check("K13-T9 a page forget that fails keeps the page, so it can simply be retried",
          not first["ok"] and there and second["ok"] and k.store.query("tombstone"), [first, second])
    return k


def part_claims(base):
    """K13-T8: user_stated claims from the user's own private messages, bounded, replaced not rewritten, forgettable."""
    from hermes_muse.kernel import claims, records, recheck
    from hermes_muse.kernel.common import one
    from hermes_muse.surface import Surface

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    home = make_home(base / "home")
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    surface = Surface(k)

    def said(text, claim=None, at=None, submit=True, **result):
        clock[0] = at or clock[0] + 60
        host.add("chat", "user", text, clock[0] - 1)
        intake.capture(k, clock[0])
        packet = k.build_packet("intake", clock[0])
        if not packet["id"]:
            clock[0] += H
            packet = k.build_packet("intake", clock[0])
        ref = packet["items"][-1]["ref"]
        if not submit:
            return packet, ref
        answer = {"ref": ref, "disposition": "saved", **result}
        if claim:
            answer["claim"] = dict(zip(("subject", "predicate", "value", "quote"), (*claim, text)))
        return k.submit(packet["id"], [answer])[0], ref

    def rows(state="active"):
        return [e["payload"]["value"] for e in k.store.query("claim", state=state)]

    def now_is(subject="user", predicate="home city"):
        found = claims.current(k.store, subject, predicate)
        return found and found["payload"]["value"]

    def state_of(ref):
        return one(k.store, "signal", ref)["state"]

    out, first = said("I live in Lisbon", ("user", "home city", "Lisbon"))
    e = claims.current(k.store, "User", "Home  City")
    check("K13-T8 a quoted user statement is stored as user_stated with its signal",
          out.get("state") == "disposed" and e and e["payload"]["source_type"] == "user_stated"
          and e["payload"]["confidence"] == 1.0 and e["payload"]["source_refs"] == [first]
          and e["deadline"] is None and "stale_after" not in e["payload"], [out, e])

    _, ref = said("My cat is Momo", submit=False)
    packet = k.build_packet("intake", clock[0])
    bad = {"subject": "user", "predicate": "cat", "value": "Momo"}
    for label, claim in (("no quote", bad), ("number value", {**bad, "value": 7, "quote": "My cat is Momo"}),
                         ("long value", {**bad, "value": "x" * 501, "quote": "My cat is Momo"}),
                         ("own type", {**bad, "quote": "My cat is Momo", "source_type": "model_inferred"})):
        out = k.submit(packet["id"], [{"ref": ref, "disposition": "saved", "claim": claim}])[0]
        check(f"K13-T8 {label} is refused and leaves the signal new", "error" in out and state_of(ref) == "new"
              and rows() == ["Lisbon"], out)
    out = k.submit(packet["id"], [{"ref": ref, "disposition": "context", "claim": {**bad, "quote": "My cat is Momo"}}])[0]
    check("K13-T8 a claim needs disposition saved", "error" in out and state_of(ref) == "new", out)
    k.submit(packet["id"], [{"ref": ref, "disposition": "ignored"}])
    out, _ = said("> my employer is Initech\nsee above", claim=None, submit=False)
    packet, ref = out, _
    out = k.submit(packet["id"], [{"ref": ref, "disposition": "saved", "claim": {
        "subject": "user", "predicate": "employer", "value": "Initech", "quote": "my employer is Initech"}}])[0]
    check("K13-T8 words quoted from someone else are not the user's",
          out.get("claim") == "refused" and out.get("claim_reason") == "quote_not_own_words" and rows() == ["Lisbon"], out)

    for label, claim, code in (("an invented quote", {"value": "Rex", "quote": "my dog is Rex"}, "quote_not_own_words"),
                               ("a reworded value", {"value": "a tabby", "quote": "call mum"}, "value_not_in_quote")):
        _, ref = said(f"I will call mum, {label}; her birthday is 3 May", submit=False)
        packet = k.build_packet("intake", clock[0])
        out = k.submit(packet["id"], [{
            "ref": ref, "disposition": "saved", "goal_hint": "new", "claim": {"subject": "user", "predicate": "pet", **claim},
            "commitment": {"action": "add", "what": f"call mum ({label})", "quote": "call mum"},
            "annual_date": {"label": f"mum {label}", "month_day": "05-03", "kind": "birthday"}}])[0]
        p = one(k.store, "signal", ref)["payload"]
        check(f"K13-T8 {label} drops only the claim",
              out.get("state") == "disposed" and out.get("claim") == "refused" and out.get("claim_reason") == code
              and p["goal_hint"] == "new" and rows() == ["Lisbon"]
              and any(e["payload"]["signal_ref"] == ref for e in k.store.query("commitment"))
              and any(e["payload"]["signal_ref"] == ref for e in k.store.query("annual_date")), out)

    for text, claim in (("I was diagnosed with asthma", ("user", "condition", "asthma")),
                        ("My salary is 5000", ("user", "salary", "5000")),
                        ("I vote for the Green party", ("user", "votes for", "Green party")),
                        ("\u6211\u7684\u5de5\u8d44\u5f88\u4f4e", ("user", "pay", "\u5f88\u4f4e")),
                        ("The token: abc123def456 is mine", ("user", "token", "token: abc123def456"))):
        out, ref = said(text, claim)
        check(f"K13-T8 sensitive topic is not stored: {claim[1]}", out.get("state") == "disposed" and rows() == ["Lisbon"],
              [out, rows()])

    _, second = said("I moved, I live in Porto now", ("user", "home city", "Porto"))
    old = claims.current(k.store, "user", "home city")
    chain = k.store.query("claim", state="superseded")
    check("K13-T8 a newer statement replaces the older and keeps it",
          now_is() == "Porto" and rows("superseded") == ["Lisbon"] and chain[0]["payload"]["superseded_by"] == old["id"]
          and old["payload"]["supersedes"] == chain[0]["id"], [rows(), rows("superseded")])
    version = old["version"]
    k.submit(k.store.query("packet")[-1]["id"], [{"ref": second, "disposition": "saved", "claim": {
        "subject": "user", "predicate": "home city", "value": "Porto", "quote": "I live in Porto now"}}])
    check("K13-T8 a replayed submit changes nothing", now_is() == "Porto" and k.store.get(old["id"])["version"] == version)
    k.submit(one(k.store, "packet", k.store.query("packet")[0]["natural_key"])["id"], [{"ref": first, "disposition": "saved", "claim": {
        "subject": "user", "predicate": "home city", "value": "Lisbon", "quote": "I live in Lisbon"}}])
    check("K13-T8 replaying an old signal never brings its claim back", now_is() == "Porto", rows())
    _, third = said("Back home: I live in Lisbon", ("user", "home city", "Lisbon"))
    check("K13-T8 restating an old value revives it and supersedes the newer one",
          now_is() == "Lisbon" and rows("superseded") == ["Porto"]
          and claims.current(k.store, "user", "home city")["payload"]["source_refs"] == [first, third],
          [rows(), rows("superseded")])

    since = clock[0]
    said("Sam prefers tea", ("Sam", "drink", "tea"))
    said("Alex prefers coffee", ("Alex", "drink", "coffee"))
    (home / "muse" / "memory" / "people").mkdir(parents=True, exist_ok=True)
    (home / "muse" / "memory" / "people" / "alex.md").write_text("# Alex\n## Sensitive\nyes\n")
    notice = {"generated_at": since}
    delta = recheck.delta(k, notice, clock[0])
    listed = [c["value"] for c in delta["claims_changed"]]
    check("K13-T8 the recheck delta lists new claims, citable, and never a sensitive person's",
          listed == ["tea"] and delta["claims_changed"][0]["ref"] in delta["delta_refs"], delta["claims_changed"])
    read = lambda who, **d: surface.handle("muse_manage", {"action": "read", "data": {"kind": "claim", **d}}, {"kind": who, "session_id": "chat"})
    alex = claims.current(k.store, "Alex", "drink")["id"]
    check("K13-T8 a job run is never shown a sensitive person's claim; the user is",
          "coffee" not in json.dumps([read("cron"), read("cron", id=alex)]) and "coffee" in json.dumps(read("user"))
          and "coffee" in json.dumps(read("user", id=alex)), [read("cron"), read("cron", id=alex)])

    sam = claims.current(k.store, "Sam", "drink")
    k.store.create("packet", "recheck:copy", {"job": "recheck", "items": [{"kind": "recheck", "ref": "n1", "delta": delta}],
                                              "context": {}}, deadline=clock[0] + H, now=clock[0])
    out = surface.handle("muse_manage", {"action": "forget", "data": {"kind": "claim", "id": sam["id"]}},
                         {"kind": "user", "session_id": "chat"})
    gone = k.store.get(sam["id"])
    copies = json.dumps([i["delta"]["claims_changed"] for e in k.store.query("packet")
                         if e["payload"].get("job") == "recheck" for i in e["payload"]["items"]])
    check("K13-T8 forget removes the text, the stored copies, and blocks it from coming back",
          out["ok"] and gone["state"] == "retracted" and "tea" not in json.dumps(gone["payload"])
          and "tea" not in copies and one(k.store, "tombstone", sam["natural_key"])
          and claims.assert_(k, {"subject": "Sam", "predicate": "drink", "value": "tea"}, "s", clock[0], clock[0]) is None,
          [out, gone, copies])

    signal = one(k.store, "signal", third)
    records.forget(k, signal, now=clock[0])
    payloads = json.dumps([e["payload"] for e in k.store.query("claim")])
    check("K13-T8 forgetting a source signal removes every claim it stated, and its stored excerpts",
          now_is() is None and "Lisbon" not in payloads and "Porto" in payloads
          and "Back home" not in json.dumps([e["payload"] for e in k.store.query("packet")]), payloads)
    return k


def part_provenance(base):
    """K13-T19: claims the nightly maintenance takes from saved messages and Feed articles: ranked below what the
    user stated, labelled, expiring, forgettable with their source."""
    from hermes_muse.kernel import claims, records, recheck
    from hermes_muse.surface import Surface

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    home = make_home(base / "home")
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    surface = Surface(k)

    def said(text, claim=None):
        clock[0] += H + 60
        host.add("chat", "user", text, clock[0] - 1)
        intake.capture(k, clock[0])
        packet = k.build_packet("intake", clock[0])
        ref = packet["items"][-1]["ref"]
        answer = {"ref": ref, "disposition": "saved"}
        if claim:
            answer["claim"] = dict(zip(("subject", "predicate", "value", "quote"), (*claim, text)))
        k.submit(packet["id"], [answer])
        return ref

    def article(topic, body, url):
        interest = records.remember(k, "interest", topic, now=clock[0])
        return packets.feed_result(k, {"ref": interest["id"], "kind": "interest"},
                                   {"article": {"title": topic, "body": body, "source_refs": [url]}}, clock[0])["feed"]

    def offer():
        clock[0] += D
        packet = k.build_packet("nightly", clock[0])
        item = next((i for i in packet["items"] if i["ref"] == "maint:claims"), None)
        return packet, item

    def answer(packet, claims_=(), retractions=(), decision="record", **more):
        r = {"candidate_ref": "maint:claims", "area": "claims", "decision": decision, **more}
        if claims_:
            r["claims"] = list(claims_)
        if retractions:
            r["retractions"] = list(retractions)
        return k.submit(packet["id"], [r], clock[0])[0]

    def made(predicate, value, source_type, ref, subject="user", **more):
        return {"subject": subject, "predicate": predicate, "value": value, "source_type": source_type,
                "source_ref": ref, **more}

    def claim(value):
        return next((e for e in k.store.query("claim") if e["payload"]["value"] == value), None)

    def current(predicate):
        found = claims.current(k.store, "user", predicate)
        return found and (found["payload"]["value"], found["payload"]["source_type"])

    first = said("I live in Lisbon", ("user", "home city", "Lisbon"))
    plain = said("I always take the early train on Mondays")
    said("> I am moving to Madrid\nwhat do you make of this")
    said("my salary went up and I enjoy rowing")
    (home / "muse" / "memory" / "people").mkdir(parents=True)
    (home / "muse" / "memory" / "people" / "hidden.md").write_text("# Secretia\n\nSensitive: yes\n", encoding="utf-8")
    said("Secretia rows with me\nI like green tea")
    feed = article("River towns", "Many people who row move to Porto for the river.", "https://example.com/porto")

    packet, item = offer()
    shown = json.dumps(item)
    check("K13-T19 the claims area offers the user's own saved lines and Feed text; quoted, sensitive-topic and hidden "
          "lines stay out",
          item and {i["type"] for i in item["inputs"]} == {"signal", "feed"} and "early train" in shown
          and "Porto" in shown and "green tea" in shown and "Madrid" not in shown and "salary" not in shown
          and "Secretia" not in shown and len(shown) < 2 * 8000, item)

    bad = [answer(packet, [made("likes", "rowing", "model_inferred", "nope:1")]),
           answer(packet, [made("likes", "rowing", "user_stated", feed)]),
           answer(packet, [made("likes", "rowing", "guess", plain)]),
           answer(packet, retractions=["claim:nope"]),
           answer(packet, [made("likes", "rowing", "model_inferred", plain)] * 6)]
    check("K13-T19 an unknown source, a wrong source kind, a bad type, a foreign retraction and too many claims are "
          "per-item errors that write nothing",
          all("error" in r for r in bad) and len(k.store.query("claim")) == 1
          and "claims" not in k.store.meta("maintenance", {}), bad)

    out = answer(packet, [made("home city", "Porto", "source_read", feed),
                          made("commute", "early train", "model_inferred", plain),
                          made("pet", "a parrot", "source_read", feed),
                          made("tea", "green tea", "user_stated", item["inputs"][0]["id"], quote="never said"),
                          made("friend", "Secretia", "model_inferred", plain)])
    porto, lisbon = claim("Porto"), claim("Lisbon")
    check("K13-T19 a source read that contradicts the user is kept beside it and flagged; invented and hidden values "
          "are refused",
          out.get("result") == "recorded" and len(out["refused"]) == 3 and len(k.store.query("claim")) == 3
          and porto["state"] == "active" and porto["payload"]["conflicts_with"] == lisbon["id"]
          and porto["payload"]["confidence"] == 0.7 and lisbon["state"] == "active"
          and current("home city") == ("Lisbon", "user_stated")
          and claim("early train")["payload"]["confidence"] == 0.4, [out, k.store.query("claim")])

    listed = surface.handle("muse_manage", {"action": "read", "data": {"kind": "claim"}}, {"kind": "cron", "session_id": "x"})
    titles = json.dumps(listed)
    check("K13-T19 what was not user stated is labelled wherever it is listed",
          "[model_inferred] user commute early train" in titles and "[source_read] user home city Porto" in titles
          and '"user home city Lisbon"' in titles, listed)
    changed = recheck.delta(k, {"generated_at": T0}, clock[0])["claims_changed"]
    check("K13-T19 the recheck delta shows source type and conflict",
          any(c["ref"] == porto["id"] and c["source_type"] == "source_read" and c["conflicts_with"] == lisbon["id"]
              for c in changed), changed)

    quoted = said("I think about trains")
    packet, item = offer()
    ids = [i["id"] for i in item["inputs"] if i["type"] == "claim"]
    refused = answer(packet, retractions=[lisbon["id"]])
    again = answer(packet, [made("commute", "early train", "model_inferred", plain),
                            made("home city", "Lisbon", "model_inferred", quoted),
                            made("hobby", "trains", "user_stated", quoted, quote="I think about trains")])
    check("K13-T19 only non-user claims are offered for retraction; the same evidence adds nothing; a guess never "
          "touches a user claim; a quoted own sentence becomes user_stated",
          porto["id"] in ids and lisbon["id"] not in ids and "error" in refused and again.get("result") == "recorded"
          and claim("Lisbon")["payload"]["source_type"] == "user_stated"
          and claim("Lisbon")["payload"]["source_refs"] == [first] and current("hobby") == ("trains", "user_stated")
          and len([e for e in k.store.query("claim") if e["payload"]["value"] == "early train"]) == 1
          and "stale_after" not in claim("trains")["payload"], [ids, refused, again, k.store.query("claim")])

    moved = said("I live in Porto now", ("user", "home city", "Porto"))
    porto = claim("Porto")
    check("K13-T19 the user saying it upgrades the claim, supersedes the old value and drops the source's refs",
          current("home city") == ("Porto", "user_stated") and porto["payload"]["source_refs"] == [moved]
          and porto["payload"]["confidence"] == 1.0 and porto["payload"].get("conflicts_with") is None
          and porto["payload"].get("stale_after") is None and claim("Lisbon")["state"] == "superseded",
          [porto, claim("Lisbon")])

    third = said("tell me about boats")
    packet, item = offer()
    answer(packet, [made("boat", "a skiff", "model_inferred", third),
                    made("river", "the river", "source_read", feed)])
    since = clock[0]
    clock[0] += 15 * D
    k.tick(clock[0])
    stale = (claim("a skiff")["state"], claim("early train")["state"], claim("the river")["state"], claim("trains")["state"])
    changed = recheck.delta(k, {"generated_at": since}, clock[0])["claims_changed"]
    check("K13-T19 an inferred claim expires after 14 days, a source read after 90, a user statement never",
          stale == ("retracted", "retracted", "active", "active") and any(c["state"] == "retracted" for c in changed),
          [stale, changed])
    clock[0] += 76 * D
    k.tick(clock[0])
    check("K13-T19 a source read expires after 90 days", claim("the river")["state"] == "retracted", claim("the river"))

    fourth = said("boats again, I row on Sundays")
    fresh = article("Boat sheds", "The boat shed opens on Sundays.", "https://example.com/shed")
    packet, item = offer()
    answer(packet, [made("rowing day", "Sundays", "model_inferred", fourth),
                    made("shed", "opens on Sundays", "source_read", fresh)])
    packet, item = offer()
    fifth = said("sheds are on my mind")
    packet, item = offer()
    seen_id = claim("Sundays")["id"]
    out = answer(packet, retractions=[seen_id])
    check("K13-T19 the model can retract its own claim", claim("Sundays")["state"] == "retracted", [out, item])

    records.forget(k, claim("opens on Sundays"), now=clock[0])
    records.forget(k, records.one(k.store, "signal", fourth), now=clock[0])
    sixth = said("boats and sheds once more")
    packet, item = offer()
    answer(packet, [made("shed", "opens on Sundays", "model_inferred", sixth)])
    check("K13-T19 forgetting a claim or the message behind it empties it, and a guess cannot bring it back",
          claim("opens on Sundays") is None and claim("Sundays") is None, k.store.query("claim"))

    boats = article("Old boats", "Cedar skiffs are common.", "https://example.com/cedar")
    seventh = said("more boats")
    packet, item = offer()
    answer(packet, [made("boat wood", "Cedar", "source_read", boats)])
    had = claim("Cedar")
    records.forget(k, k.store.get(boats), now=clock[0])
    check("K13-T19 forgetting a Feed article empties the claims read from it; nothing wrote native memory",
          had and claim("Cedar") is None and k.store.get(had["id"])["state"] == "retracted"
          and not (home / "memories").exists(), [had, k.store.query("claim")])

    late = article("Late news", "Oak skiffs are rare.", "https://example.com/oak")
    said("and oak")
    packet, item = offer()
    records.delete_feed(k, k.store.get(late), now=clock[0])
    out = answer(packet, [made("boat wood", "Oak", "source_read", late)])
    check("K13-T19 an article deleted after it was offered gives no claim",
          claim("Oak") is None and out["refused"] == [{"claim": 0, "reason": "source_gone"}], out)

    for value, kind, at in (("red", "model_inferred", 0), ("blue", "model_inferred", 0), ("green", "user_stated", 0),
                            ("red", "user_stated", -1000)):
        claims.assert_(k, {"subject": "user", "predicate": "colour", "value": value}, f"ref:{value}:{kind}",
                       clock[0] + at, clock[0], kind)
    check("K13-T19 an older user message about a replaced guess stays history, as the user's own",
          current("colour") == ("green", "user_stated") and claim("red")["state"] == "superseded"
          and claim("red")["payload"]["source_type"] == "user_stated", k.store.query("claim"))
    return k


def part_provenance_review(base):
    """K13-T19 review: a forgotten claim stays forgotten, one claim per signal, hidden people in articles, the input
    cap, retracting the guesses that contradicted a forgotten statement."""
    from hermes_muse.kernel import claims, maintenance, records

    def world(name):
        clock = [T0]
        host = FakeHost(lambda: clock[0])
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        home = make_home(base / name)
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host, clock, home

    def said(k, host, clock, text, claim=None):
        clock[0] += H + 60
        host.add("chat", "user", text, clock[0] - 1)
        intake.capture(k, clock[0])
        packet = k.build_packet("intake", clock[0])
        ref = packet["items"][-1]["ref"]
        answer = {"ref": ref, "disposition": "saved"}
        if claim:
            answer["claim"] = dict(zip(("subject", "predicate", "value", "quote"), (*claim, text)))
        return ref, k.submit(packet["id"], [answer])[0]

    def article(k, clock, topic, body, url):
        interest = records.remember(k, "interest", topic, now=clock[0])
        return packets.feed_result(k, {"ref": interest["id"], "kind": "interest"},
                                   {"article": {"title": topic, "body": body, "source_refs": [url]}}, clock[0])["feed"]

    def offer(k, clock):
        clock[0] += D
        packet = k.build_packet("nightly", clock[0])
        return packet, next((i for i in packet["items"] if i["ref"] == "maint:claims"), None)

    def answer(k, clock, packet, claims_=(), retractions=()):
        r = {"candidate_ref": "maint:claims", "area": "claims", "decision": "record", "claims": list(claims_)}
        if retractions:
            r["retractions"] = list(retractions)
        return k.submit(packet["id"], [r], clock[0])[0]

    def made(predicate, value, source_type, ref, subject="user", **more):
        return {"subject": subject, "predicate": predicate, "value": value, "source_type": source_type, "source_ref": ref, **more}

    def rows(k):
        return {e["payload"]["value"]: e for e in k.store.query("claim") if e["payload"]["value"]}

    # a forgotten claim is not re-inferred from the message it came from, whatever the wording
    k, host, clock, home = world("forgotten")
    first, _ = said(k, host, clock, "I live in Lisbon", ("user", "home city", "Lisbon"))
    lisbon = rows(k)["Lisbon"]
    records.forget(k, lisbon, now=clock[0])
    tomb = [t for t in k.store.query("tombstone") if t["natural_key"] == lisbon["natural_key"]][0]
    packet, item = offer(k, clock)
    out = answer(k, clock, packet, [made("home city", "Lisbon", "model_inferred", first),
                                    made("lives in", "Lisbon, Portugal", "model_inferred", first)])
    check("K13-T19 a forgotten claim keeps only its source ids in its tombstone, and no guess from that message returns",
          tomb["payload"].get("source_refs") == [first] and "Lisbon" not in json.dumps(tomb["payload"])
          and not rows(k) and len(out.get("refused") or []) == 2, [tomb["payload"], out])

    # at most one claim per signal, user stated or not; the same claim again reports no change
    k, host, clock, home = world("one-per-signal")
    a, _ = said(k, host, clock, "I keep bees and I like jazz", ("user", "hobby", "bees"))
    b, _ = said(k, host, clock, "I cycle to work")
    packet, item = offer(k, clock)
    out = answer(k, clock, packet, [made("music", "jazz", "model_inferred", a),
                                    made("hobby", "bees", "user_stated", a, quote="I keep bees and I like jazz"),
                                    made("transport", "bike", "model_inferred", b),
                                    made("transport2", "cycling", "model_inferred", b),
                                    made("music2", "jazz", "user_stated", a, quote="I keep bees and I like jazz")])
    check("K13-T19 a signal that has an active claim gets no second one; an unchanged restatement is no change",
          sorted(rows(k)) == ["bees", "bike"] and sorted((r["claim"], r["reason"]) for r in out["refused"]) ==
          [(0, "not_kept"), (1, "unchanged"), (3, "not_kept"), (4, "not_kept")], [out, sorted(rows(k))])
    packet, item = offer(k, clock)
    k.submit(packet["id"], [{"candidate_ref": "maint:claims", "area": "claims", "decision": "record",
                             "claims": [made("hobby", "bees", "user_stated", a, quote="I keep bees and I like jazz")]}], clock[0])
    again = k.store.query("claim", natural_key=rows(k)["bees"]["natural_key"])[0]
    check("K13-T19 an unchanged restatement writes nothing", again["version"] == rows(k)["bees"]["version"], None)

    # hidden people: an article that names one is left out whole, a message only loses the line
    k, host, clock, home = world("hidden")
    (home / "muse" / "memory" / "people").mkdir(parents=True)
    (home / "muse" / "memory" / "people" / "hidden.md").write_text("# Secretia\n\nSensitive: yes\n", encoding="utf-8")
    article(k, clock, "Shops", "Secretia opens a shop.\nThe harbour market sells fresh fish daily.", "https://example.com/a")
    article(k, clock, "Markets", "The old market sells fresh bread daily.", "https://example.com/b")
    said(k, host, clock, "Secretia rows with me\nI like green tea")
    packet, item = offer(k, clock)
    shown = json.dumps(item)
    check("K13-T19 an article that names a hidden person anywhere is skipped whole; a message loses only that line",
          item and "old market" in shown and "harbour" not in shown and "Secretia" not in shown and "green tea" in shown, item)

    # the sensitive-word check reads what the model would see: the clipped text
    k, host, clock, home = world("clipped")
    calm = "calm water. " * 300
    said(k, host, clock, f"I enjoy rowing. {calm}my salary went up. {calm}")
    packet, item = offer(k, clock)
    shown = json.dumps(item)
    check("K13-T19 a sensitive word the clip cuts away does not hide the rest; one the model would see still does",
          item and "rowing" in shown and "salary" not in shown, item)
    said(k, host, clock, "my salary went up and I enjoy cycling")
    packet, item = offer(k, clock)
    check("K13-T19 a sensitive word inside the shown text drops the message", item and "cycling" not in json.dumps(item), item)

    # the input cap keeps the evidence and trims the guesses; only what was offered counts as seen
    k, host, clock, home = world("cap")
    for n in range(5):
        said(k, host, clock, f"note {n}: " + ("boats and rivers and gardens " * 70))
    for n in range(5):
        article(k, clock, f"Topic {n}", f"article {n}: " + ("harbours and markets and bridges " * 30), f"https://example.com/{n}")
    for n in range(5):
        claims.assert_(k, {"subject": "user", "predicate": f"guess {n}", "value": f"value {n}"}, f"ref:{n}", clock[0], clock[0], "model_inferred")
    packet, item = offer(k, clock)
    kept = k.store.get(packet["id"])["payload"]["items"]
    stored = next(i for i in kept if i["ref"] == "maint:claims")
    types = [i["type"] for i in item["inputs"]]
    evidence = [i for i in item["inputs"] if i["type"] != "claim"]
    atoms = [a for a in stored["seen"] if a.startswith(("signal:", "feed:"))]
    check("K13-T19 the input cap keeps the evidence first, trims the guesses to what is left, and sees only what was offered",
          sum(len(str(i)) for i in item["inputs"]) <= maintenance.AREA_MAX and len(item["inputs"]) <= maintenance.INPUTS
          and "claim" not in types[:len(evidence)] and types[:len(evidence)] == [t for t in types if t != "claim"]
          and len(evidence) < 10 and len(atoms) == len(evidence), [types, len(atoms)])

    # forgetting a user's statement retracts the guesses that contradicted it
    k, host, clock, home = world("conflict")
    said(k, host, clock, "I live in Lisbon", ("user", "home city", "Lisbon"))
    feed = article(k, clock, "River towns", "Many people who row move to Porto for the river.", "https://example.com/porto")
    packet, item = offer(k, clock)
    answer(k, clock, packet, [made("home city", "Porto", "source_read", feed)])
    porto = rows(k)["Porto"]
    records.forget(k, rows(k)["Lisbon"], now=clock[0])
    check("K13-T19 forgetting a user's claim retracts the guesses that were kept beside it",
          porto["payload"]["conflicts_with"] and k.store.get(porto["id"])["state"] == "retracted", k.store.get(porto["id"]))

    # a value shorter than three characters proves nothing about the words that held it
    k, host, clock, home = world("short")
    ref, out = said(k, host, clock, "I use vi for notes", ("user", "editor", "vi"))
    check("K13-T19 a claim value under three characters is refused at intake", out.get("claim") == "refused" and out.get("claim_reason") == "value_too_short" and not rows(k), out)
    feed = article(k, clock, "Editors", "Many people use vi for notes and vim for code.", "https://example.com/vi")
    packet, item = offer(k, clock)
    out = answer(k, clock, packet, [made("editor", "vi", "source_read", feed)])
    check("K13-T19 a source read value under three characters is refused", out.get("refused") == [{"claim": 0, "reason": "value_too_short"}], out)
    return k


def part_claims_review(base):
    """K13-T8 privacy review: hidden people stay hidden, the word list, restating after forget, quoted text."""
    from hermes_muse.content_io import revision
    from hermes_muse.kernel import claims, people, records
    from hermes_muse.kernel.common import one
    from hermes_muse.kernel.store import keys
    from hermes_muse.surface import Surface

    missed = [t for t in CLAIMS_REFUSED if not claims.sensitive(t)]
    check("K13-T8 every sensitive example is refused", not missed, missed)
    over = [t for t in CLAIMS_ALLOWED if claims.sensitive(t)]
    check("K13-T8 ordinary facts pass the word list", not over, over)

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "home")
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    surface = Surface(k)
    folder = home / "muse" / "memory" / "people"
    folder.mkdir(parents=True)

    def said(text, claim, quote=None):
        clock[0] += H + 60
        host.add("chat", "user", text, clock[0] - 1)
        intake.capture(k, clock[0])
        packet = k.build_packet("intake", clock[0])
        ref = packet["items"][-1]["ref"]
        answer = {"ref": ref, "disposition": "saved",
                  "claim": {**dict(zip(("subject", "predicate", "value"), claim)), "quote": quote or text}}
        out = k.submit(packet["id"], [answer])[0]
        if "error" in out:
            k.submit(packet["id"], [{"ref": ref, "disposition": "ignored"}])
        return out, ref

    def cron():
        return json.dumps(surface.handle("muse_manage", {"action": "read", "data": {"kind": "claim"}},
                                         {"kind": "cron", "session_id": "x"}), ensure_ascii=False)

    def seen(*words):
        text = cron()
        return [w for w in words if w in text]

    def values(state="active"):
        return [e["payload"]["value"] for e in k.store.query("claim", state=state)]

    (folder / "alex_m.md").write_text("# Alex Morgan\nSensitive: yes\n")
    (folder / "a.md").write_text("# إِيمَان\nSensitive: yes\n")
    (folder / "r.md").write_text("# Ren\u00e9e\nSensitive: yes\n")
    (folder / "s.md").write_text("# The Smiths\nSensitive: yes\n")
    said("Alex likes jazz", ("Alex", "music", "jazz"))
    said("my friend is Alex", ("user", "friend", "Alex"))
    said("my neighbours are the Smiths", ("user", "neighbours", "Smiths"))
    said("my hobby is the theatre", ("user", "hobby", "the theatre"))
    said("my cousin is Alexandra", ("user", "cousin", "Alexandra"))
    said("ايمان تحب الشاي", ("ايمان", "مشروب", "الشاي"))
    said("Renee likes chess", ("Renee", "game", "chess"))
    said("Alex Morgan likes golf", ("Alex Morgan", "sport", "golf"))
    said("Bo likes rugby", ("Bo", "team", "rugby"))
    check("K13-T8 a first name, another spelling or missing marks still name a sensitive person",
          seen("jazz", "الشاي", "chess", "golf", "rugby") == ["rugby"], cron())

    check("K13-T8 a value naming a hidden person by first word is hidden; articles name nobody",
          seen('"Alex"', "Smiths", "theatre", "Alexandra") == ["theatre", "Alexandra"], cron())

    records.forget_content(k, "memory/people/alex_m.md", revision((folder / "alex_m.md").read_bytes()), now=clock[0])
    hidden = seen("jazz", "golf")
    said("Alex likes blues now", ("Alex", "music", "blues"))
    said("Alex likes jazz again", ("Alex", "music", "jazz"))
    check("K13-T8 forgetting a sensitive page keeps its claims private, through supersede and revive",
          hidden == [] and seen("jazz", "golf") == [] and claims.current(k.store, "Alex", "music")["payload"]["value"] == "jazz",
          [hidden, cron()])

    said("I live in Porto", ("user", "home city", "Porto"))
    stated = clock[0]
    records.forget(k, claims.current(k.store, "user", "home city"), now=clock[0])
    old = claims.assert_(k, {"subject": "user", "predicate": "home city", "value": "Porto"}, "old", stated, clock[0])
    check("K13-T8 an old message or replay never brings a forgotten claim back", old is None and "Porto" not in values(), old)
    _, ref = said("Again: I live in Porto", ("user", "home city", "Porto"))
    e = claims.current(k.store, "user", "home city")
    check("K13-T8 a forgotten claim stated anew is stored again, the tombstone kept",
          e and e["payload"]["value"] == "Porto" and e["payload"]["source_refs"] == [ref]
          and one(k.store, "tombstone", e["natural_key"]), e)
    records.forget(k, e, now=clock[0])
    again = claims.assert_(k, {"subject": "user", "predicate": "home city", "value": "Porto"}, ref,
                           e["payload"]["stated_at"], clock[0])
    check("K13-T8 a second forget blocks the statements before it", again is None, again)
    said("I moved to Faro", ("user", "home city", "Faro"))
    late = claims.assert_(k, {"subject": "user", "predicate": "home city", "value": "Porto"}, "late", clock[0] - 2,
                          clock[0])
    check("K13-T8 a forgotten claim restated before a newer value comes back as history",
          late and late["state"] == "superseded" and late["payload"]["value"] == "Porto" and "Faro" in values(), late)

    for label, claim, text, quote in (
            ("a value that is not in the quote", ("user", "employer", "Initech"), "Thanks, ok do it", "ok"),
            ("a forwarded message", ("user", "city", "Oslo"), "FYI\n---------- Forwarded message ---------\nMy city is Oslo",
             "My city is Oslo"),
            ("an original message", ("user", "city", "Oslo"), "see\n-----Original Message-----\nMy city is Oslo",
             "My city is Oslo"),
            ("a From/Sent header", ("user", "city", "Oslo"), "see\nFrom: Eve\nSent: Monday\n\nMy city is Oslo",
             "My city is Oslo"),
            ("a quote joined across quoted lines", ("user", "likes", "Globex"), "I love\n> not mine\nGlobex", "I love Globex")):
        out, _ = said(text, claim, quote)
        check(f"K13-T8 refused: {label}", out.get("claim") == "refused" and claim[2] not in values(), out)
    out, _ = said("From: now on I drink oolong", ("user", "drink", "Oolong"))
    check("K13-T8 a value matches the quote after folding, and a lone From: is the user's",
          "error" not in out and "claim" not in out and "Oolong" in values(), out)
    check("K13-T8 claim keys cannot collide on a separator",
          keys.claim_key("x|y", "z", "w") != keys.claim_key("x", "y|z", "w")
          and keys.claim_key("x\x00y", "z", "w") != keys.claim_key("x", "y\x00z", "w"))
    def stored():
        return json.dumps([e["payload"] for e in k.store.query("packet")], ensure_ascii=False)

    host.sessions.transcript_tail = lambda session_id, since, limit=5: []
    clock[0] += 7 * H
    host.add("chat", "user", "Remember the zanzibar trip", clock[0] - 2)
    host.add("chat", "user", "And water the plants", clock[0] - 1)
    intake.capture(k, clock[0])
    ref = next(e["natural_key"] for e in k.store.query("signal") if "zanzibar" in e["payload"]["excerpt"])
    k.build_packet("patrol", clock[0])
    tail = [{"ref": ref, "role": "user", "at": clock[0] - 2, "text": "Remember the zanzibar trip"}]
    k.store.create("packet", "recheck:tail", {"job": "recheck", "context": {}, "items": [
        {"kind": "recheck", "ref": "n", "delta": {"transcript_tail": tail}}]}, deadline=clock[0] + H, now=clock[0])
    held = "zanzibar" in stored()
    records.forget(k, one(k.store, "signal", ref), now=clock[0])
    check("K13-T8 forgetting a message blanks it in stored patrol and recheck packets, and only it",
          held and "zanzibar" not in stored() and "water the plants" in stored(), stored()[-600:])
    clock[0] += H
    patrol = k.build_packet("patrol", clock[0])
    check("K13-T8 a forgotten message is not copied into a later patrol packet",
          "zanzibar" not in json.dumps(patrol) and "water the plants" in json.dumps(patrol), patrol["context"])

    before = people.pages
    try:
        people.pages = lambda k: (_ for _ in ()).throw(AssertionError("read"))
        empty = Kernel(make_home(base / "empty"), adapter=host, clock=lambda: clock[0])
        rows = claims.changed_since(empty, 0)
    finally:
        people.pages = before
    check("K13-T8 no pages are read when there is no claim to judge", rows == [], rows)

    class Page:
        def __init__(self, text):
            self.text = text

        def read(self, rel, listed=False):
            return self.text.encode()

    bad = [text for text, name, hide in (
        ("# Zed\n## Aliases\nAlly, Zeddy\n", "zeddy", False),
        ("# Zed\n## Sensitive information\nyes\n", "zed", True),
        ("## Sensitive data: medical\n# Zed\n", "zed", True),
        ("# Zed\n## Sensitive\n\n## Notes\nx\n", "zed", True),
        ("# Zed\n## Sensitive: no\n", "zed", False))
        if (page := people.page_of(Page(text), "person", "memory/people/q.md"))["sensitive"] is not hide
        or name not in page["names"] or page["name"] != "Zed"]
    check("K13-T8 marker headings: comma aliases, any Sensitive heading", not bad, bad)
    return k


def part_w1_review(base):
    """Review and QA findings on K13-W1: revise, artifacts, stale approvals, sweep, suppress, pause, clips, skip logs."""
    from hermes_muse.kernel import artifacts, candidates, recheck, records
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    seq = [0]

    def world(name, mode="on", **prefs):
        (base / name).mkdir()
        clock = [day + 10 * H]
        host = FakeHost(lambda: clock[0])
        host.sessions.transcript_tail = lambda session_id, since, limit=5: [{"ref": "s1:1", "role": "user", "at": since + 1, "text": "PRIVATE CLIP"}]
        off = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50, "recheck": mode, **prefs}
        return Kernel(make_home(base / name, off), adapter=host, clock=lambda: clock[0]), clock

    def add(k, now, contract=None, **extra):
        seq[0] += 1
        extra.setdefault("notice_key", f"src:w1-{seq[0]}")
        extra.setdefault("text", f"Notice {seq[0]} with some room to be shortened")
        return notifier.draft(k, title=f"N{seq[0]}", contract={"urgent_reason": "synthetic harm", **(contract or {})},
                              evidence=["o1"], origin={"packet_id": "packet:synthetic", "item_ref": "o1"}, now=now, **extra)

    def claim(k, now):
        seq[0] += 1
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-{seq[0]}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def verdict(k, packet, e, verdict="send", reason="still_true", **extra):
        return k.submit(packet["id"], [{"notice_ref": e["id"], "verdict": verdict, "reason": reason, **extra}])[0]

    def reasons(k, e):
        return [d["reason"] for d in candidates.decisions_of(k.store, e["id"])]

    original = {"text": "Bank e.g. notes.txt v3.11.2: see https://bank.com/x and https://example.com.au/page, long enough to revise",
                "sources": ["https://example.com.au/page"]}
    attacks = ("https://bank.co", "https://example.co", "https://ex", "MEDIA: /home/u/n.txt", 'media : "/home/u/n.txt"',
               "Media:/tmp/a.md", "ftp://evil.example/x", "evil.example/pay", "evil.example.net", "mail x@evil.example",
               "/home/u/notes.pdf", "see https://bank.com/x more " + "x" * 200)
    through = []
    for attack in attacks:
        try:
            recheck.revised(original, attack)
            through.append(attack)
        except ValueError:
            pass
    fine = [recheck.revised(original, t) for t in ("Bank e.g. notes.txt v3.11.2: https://bank.com/x.", "See (https://example.com.au/page), v3.11.2")]
    check("W1-1 a revision adds no attachment, link, domain or path, and is never longer than the original", not through and len(fine) == 2, through)

    k, clock = world("artifact", "off")
    ready = {"kind": "draft", "title": "T", "body": "delivered body", "decision_needed": "choose"}
    notice = dict(text="t", title="T", evidence=["o1"], origin={"packet_id": "p", "item_ref": "o1"}, notice_key="src:again")
    first = artifacts.draft(k, "src:again", ready, contract={}, now=clock[0], **notice)
    claim(k, clock[0])
    path = k.home / "muse" / first["payload"]["artifact"]["path"]
    kept = path.read_bytes()
    clock[0] += 8 * D
    score = dict.fromkeys(candidates.COMPONENTS, 0.0)
    gated = artifacts.draft(k, "src:again", {**ready, "body": "NEVER SENT"}, contract={"score": 0.0, "components": score}, now=clock[0], **notice)
    k.tick()
    again = artifacts.draft(k, "src:again", {**ready, "body": "second round"}, contract={}, now=clock[0], **notice)
    notifier.withdraw(k, again["id"], reason="test", now=clock[0])
    k.tick()
    check("W1-2 neither a gated nor a later recurrence overwrites or removes a delivered file",
          gated["state"] == "withdrawn" and path.read_bytes() == kept and len(list(path.parent.glob("*.md"))) == 1
          and again["payload"]["artifact"]["path"] != first["payload"]["artifact"]["path"],
          [gated["state"], sorted(f.name for f in path.parent.glob("*.md"))])

    k, clock = world("approval", min_gap_minutes=180)
    a = add(k, clock[0])
    verdict(k, k.build_packet("recheck"), a)
    claim(k, clock[0])
    clock[0] += 60
    b = add(k, clock[0])
    verdict(k, k.build_packet("recheck"), b)
    held = claim(k, clock[0])
    clock[0] = k.store.get(b["id"])["payload"]["next_eligible"] + 1
    k.tick()
    stale_approval = claim(k, clock[0])
    packet = k.build_packet("recheck")
    offered = [i["ref"] for i in packet["items"]]
    check("W1-3 an approval does not survive a later hold: the notice is offered again and waits for the new answer",
          held == [] and stale_approval == [] and offered == [b["id"]], [held, stale_approval, offered])
    verdict(k, packet, b)
    check("W1-3 and goes out once answered", claim(k, clock[0]) == [b["id"]])
    c = add(k, clock[0])
    results = []
    for _ in range(3):
        clock[0] = max(clock[0], k.store.get(c["id"])["payload"]["next_eligible"])
        results.append(verdict(k, k.build_packet("recheck"), c, "defer", "user_active",
                               defer_until=datetime.fromtimestamp(clock[0] + H, UTC).isoformat())["result"])
        claim(k, clock[0])  # the gap may hold it too
        clock[0] += H
    sent = []
    for _ in range(40):
        clock[0] += 600
        k.tick()
        sent += claim(k, clock[0])
    check("W1-3 two defers per notice in all, however often it is approved and held: it is sent, not looped",
          results[:2] == ["deferred", "deferred"] and results[2] == "approved" and (c["id"] in sent or k.store.get(c["id"])["state"] == "sent")
          and k.store.get(c["id"])["payload"]["recheck_defers"] == 2, [results, sent])

    k, clock = world("dead_job", min_gap_minutes=180)
    add(k, clock[0], priority="urgent")
    a = add(k, clock[0])
    verdict(k, k.build_packet("recheck"), a)
    claim(k, clock[0])
    b = add(k, clock[0], kind="ask")
    clock[0] += 900
    k.tick()  # nobody answers: let through
    held = claim(k, clock[0])
    clock[0] = k.store.get(b["id"])["payload"]["next_eligible"]
    k.tick()
    check("W1-3 with the job dead, a notice let through and then held goes out at its new time, with no second wait",
          held == [] and claim(k, clock[0]) == [b["id"]], [held, reasons(k, b)])

    k, clock = world("sweep", "off")
    pair = [artifacts.draft(k, f"src:sw{i}", ready, contract={}, now=clock[0], **{**notice, "notice_key": f"src:sw{i}"}) for i in range(2)]
    files = [k.home / "muse" / e["payload"]["artifact"]["path"] for e in pair]
    order = sorted(range(2), key=lambda i: pair[i]["id"])
    files[order[0]].unlink()
    files[order[0]].symlink_to(k.home / "muse" / "PROACTIVE_PREFERENCES.md")
    for e in pair:
        notifier.withdraw(k, e["id"], reason="test", now=clock[0])
    report = k.tick()
    check("W1-4 an unsafe file is skipped and the other ended notices are still cleaned",
          "errors" not in report and not files[order[1]].exists() and files[order[0]].is_symlink(), report.get("errors"))

    k, clock = world("suppress")
    work = add(k, clock[0], assignment_id="assignment:synthetic")
    ask = add(k, clock[0], kind="ask")
    waited = add(k, clock[0], contract={"type": "awaited"})
    news = add(k, clock[0])
    packet = k.build_packet("recheck")
    got = [verdict(k, packet, e, "suppress", "not_worth_interrupting")["result"] for e in (work, ask, waited, news)]
    kept_hash = k.store.get(work["id"])["payload"]["recheck"]["delta_hash"]
    clock[0] += 1800
    cited = verdict(k, k.build_packet("recheck"), ask, "suppress", "superseded", delta_ref="s1:1")
    check("W1-5 suppressing something the user waits for needs a cited delta ref, else it is deferred",
          got == ["deferred", "deferred", "deferred", "suppressed"] and reasons(k, work)[-1] == "recheck_uncited", [got, cited])
    stored = json.dumps(packet)  # as offered to the model
    k.tick()
    cleared = k.store.get(packet["id"])["payload"]
    unanswered = add(k, clock[0])
    clock[0] += 400
    second = k.build_packet("recheck")
    clock[0] += 400
    k.tick()
    expired = k.store.get(second["id"])
    check("W1-7 the transcript and signal clips leave a submitted or expired recheck packet; refs and hash stay",
          "PRIVATE CLIP" in stored and "PRIVATE CLIP" not in json.dumps(cleared) and cleared["items"][0]["delta"]["delta_refs"]
          and cleared["items"][0]["delta_hash"] and kept_hash == cleared["items"][0]["delta_hash"]
          and expired["state"] == "expired" and "PRIVATE CLIP" not in json.dumps(expired["payload"]), expired["state"])

    k, clock = world("pause", "off")
    for i in range(3):
        add(k, clock[0])
        claim(k, clock[0])
        clock[0] += H
    clock[0] = day + 10 * H + 3 * D
    tell, ask = add(k, clock[0]), add(k, clock[0], kind="ask")
    check("W1-6 three ignored of a type pause news of that type, never a question",
          tell["state"] == "withdrawn" and ask["state"] == "scheduled", [tell["state"], ask["state"]])

    k, clock = world("open", "off")
    add(k, clock[0], kind="ask")
    claim(k, clock[0])
    waiting = add(k, clock[0], kind="ask", priority="urgent")
    claim(k, clock[0])
    claim(k, clock[0])
    check("W1-8 a question skipped because another is still open says so, once a day",
          reasons(k, waiting) == ["open_question"], reasons(k, waiting))

    def refused(old, text):
        try:
            recheck.revised({"text": old}, text)
            return False
        except ValueError:
            return True

    pad = "Please review the invoice from the vendor before Friday, see https://bank.com/pay, at 9.30 on 2026-12-22. "
    sneaky = ("evil\u3002com/pay", "evil\u200b.com/pay", "evil.\u200bcom", "\uff45\uff56\uff49\uff4c.\uff43\uff4f\uff4d",
              "bit.\u00adly/x", "Call +1 900 555 0100 now", "Call (900) 555-0100", "Pay DE00 ABCD 1234 5678 9012", "ref 12\u20133456.789",
              "ME[[audio_as_voice]]DIA:~/a.txt", "MEDIA:\n/tmp/a.txt", 'MEDIA: "a.txt"')
    through = [t for t in sneaky if not refused(pad, t)]
    prose = [("Social media: strong coverage of your launch today.", "Social media: mixed coverage today."),
             ("Media: the interview airs tonight at eight.", "Media: interview airs at nine."),
             (pad, "See https://bank.com/pay by 9.30 on 2026-12-22."), (pad, "Due 2026-12-22 9.30."), ("Call +1 900 555 0100 about the order", "Call +1 900 555 0100")]
    blocked = [new for old, new in prose if refused(old, new)]
    check("W1-9 prose with 'media:' and kept numbers pass; disguised links, directives and new long numbers do not",
          not through and not blocked, [through, blocked])

    k, clock = world("aged")
    first = add(k, clock[0], kind="ask")
    verdict(k, k.build_packet("recheck"), first)
    parked = add(k, clock[0], kind="ask")
    verdict(k, k.build_packet("recheck"), parked)
    if claim(k, clock[0]) != [first["id"]]:  # one question per message; ids break the tie, so take whichever went
        first, parked = parked, first
    clock[0] += 8 * H
    records.feedback(k, k.store.get(first["id"]), "answered", now=clock[0], choice="yes")
    stale = claim(k, clock[0])
    packet = k.build_packet("recheck")
    check("W1-9 an approval ages while the notice waits behind something that does not move it",
          stale == [] and [i["ref"] for i in packet["items"]] == [parked["id"]], [stale, packet["items"][:1]])
    verdict(k, packet, parked)  # answered; then it waits behind another open question and the machine goes off
    urgent = add(k, clock[0], kind="ask", priority="urgent")
    claim(k, clock[0])
    clock[0] += 2 * H
    records.feedback(k, k.store.get(urgent["id"]), "answered", now=clock[0], choice="yes")
    k.tick()
    check("W1-9 after a gap with no runs, the first tick leaves the job its turn instead of releasing at once",
          parked["id"] not in claim(k, clock[0]) and [i["ref"] for i in k.build_packet("recheck")["items"]] == [parked["id"]], reasons(k, parked))

    k, clock = world("slow_deliver")
    a = add(k, clock[0] - 60)
    k.store.transition(a["id"], "scheduled", state="scheduled", version=k.store.get(a["id"])["version"], reason="test",
                       payload={"next_eligible": clock[0] + 890}, now=clock[0])
    verdict(k, k.build_packet("recheck"), a)
    clock[0] += 890 + 590
    k.tick()
    check("W1-9 an approval asked early still holds at a deliver run ten minutes after the notice is due", claim(k, clock[0]) == [a["id"]])

    k, clock = world("aged_dead")
    blocker = add(k, clock[0], kind="ask")
    verdict(k, k.build_packet("recheck"), blocker)
    claim(k, clock[0])
    waiting = add(k, clock[0], kind="ask")
    for _ in range(24):
        clock[0] += 600
        k.tick()
        claim(k, clock[0])
    records.feedback(k, k.store.get(blocker["id"]), "answered", now=clock[0], choice="yes")
    sent = []
    for _ in range(3):
        clock[0] += 600
        k.tick()
        sent += claim(k, clock[0])
    check("W1-9 with the job dead a parked question still goes out by a logged timeout once it is free",
          sent == [waiting["id"]] and "recheck_fallback" in reasons(k, waiting)
          and not k.store.get(waiting["id"])["payload"].get("recheck_defers"), [sent, reasons(k, waiting)])

    for name, verdict_, reason in (("late_defer", "defer", "user_active"), ("late_uncited", "suppress", "already_handled")):
        k, clock = world(name)
        a = add(k, clock[0], kind="ask", expires=clock[0] + H + 60)
        packet = k.build_packet("recheck")
        extra = {"defer_until": datetime.fromtimestamp(clock[0] + H, UTC).isoformat()} if verdict_ == "defer" else {}
        clock[0] += 0 if verdict_ == "defer" else 1800
        got = verdict(k, packet, a, verdict_, reason, **extra)["result"]
        check(f"W1-9 a {verdict_} too close to expiry sends instead", got == "approved" and claim(k, clock[0]) == [a["id"]], got)

    for name, alive in (("parked_alive", True), ("parked_dead", False)):
        k, clock = world(name, min_gap_minutes=0)
        blocker = add(k, clock[0], kind="ask")
        verdict(k, k.build_packet("recheck"), blocker)
        claim(k, clock[0])
        waiting = add(k, clock[0], kind="ask", expires=clock[0] + 3 * D)
        news = add(k, clock[0])
        deadline, offers, sent = waiting["deadline"], [], []
        for _ in range(48):
            clock[0] += 600
            k.tick()
            if alive or not offers:
                packet = k.build_packet("recheck")
                for i in packet["items"]:
                    offers.append(i["ref"])
                    verdict(k, packet, news)
            sent += claim(k, clock[0])
        now = k.store.get(waiting["id"])
        check(f"W1-10 {name}: nothing offered, deferred or released in 8h behind an open question; other notices unaffected",
              set(offers) == {news["id"]} and sent == [news["id"]] and now["deadline"] == deadline
              and not now["payload"].get("recheck_defers") and set(reasons(k, waiting)) == {"open_question"},
              [offers, sent, reasons(k, waiting)])
        records.feedback(k, k.store.get(blocker["id"]), "answered", now=clock[0], choice="yes")
        k.tick()
        first = claim(k, clock[0])
        if alive:
            packet = k.build_packet("recheck")
            offered = [i["ref"] for i in packet["items"]]
            verdict(k, packet, waiting)
            sent = claim(k, clock[0])
            check("W1-10 once the question is answered the parked one is offered in the next run and only then sent",
                  first == [] and offered == [waiting["id"]] and sent == [waiting["id"]], [first, offered, sent])
        else:
            sent = []
            for _ in range(3):
                clock[0] += 600
                k.tick()
                sent += claim(k, clock[0])
            check("W1-10 with the job dead the freed question still gets the job's turn, then goes by a logged timeout",
                  first == [] and sent == [waiting["id"]] and "recheck_fallback" in reasons(k, waiting), [first, sent, reasons(k, waiting)])

    k, clock = world("late_quiet")
    clock[0] = day + 21.5 * H
    a = add(k, clock[0], kind="ask", expires=day + 23 * H)
    got = verdict(k, k.build_packet("recheck"), a, "defer", "user_active",
                  defer_until=datetime.fromtimestamp(day + 22 * H + 60, UTC).isoformat())["result"]
    check("W1-9 a defer into quiet hours that would outlast the notice sends instead",
          got == "approved" and claim(k, clock[0]) == [a["id"]], got)

    k, clock = world("tight")
    a = add(k, clock[0], kind="ask", expires=clock[0] + H + 960)
    verdict(k, k.build_packet("recheck"), a, "defer", "user_active", defer_until=datetime.fromtimestamp(clock[0] + H, UTC).isoformat())
    clock[0] += H + 540
    k.tick()
    check("W1-9 job dead after a defer close to expiry: the timeout acts while a deliver run can still send",
          claim(k, clock[0]) == [a["id"]], reasons(k, a))
    return k


def part_guard_people(base):
    """K13-T9 with T11: maintenance items do not feed the breaker, a Sensitive page stays out of the counts and Health,
    and forgetting works while shadow mode is on."""
    from hermes_muse import surface
    from hermes_muse.kernel import funnel, maintenance, records
    clock = [datetime(2026, 11, 9, 3, 30, tzinfo=UTC).timestamp()]
    host = FakeHost(lambda: clock[0])
    k = Kernel(make_home(base, {"shadow": True}), adapter=host, clock=lambda: clock[0])
    (k.home / "muse" / "memory" / "people").mkdir(parents=True)
    page = lambda name, text: (k.home / "muse" / "memory" / "people" / f"{name}.md").write_text(text, encoding="utf-8")
    page("Quillon", "# Quillon\nSensitive: yes\nSynthetic private note.\n")
    page("Bram", "# Bram\nSynthetic note.\n")
    (k.home / "muse" / "memory" / "people" / "Ossery.md").write_bytes(b"# Ossery\n\xff\xfe\n")
    for who in ("Bram", "Quillon"):
        host.add("s1", "user", f"Lunch with {who} went fine", clock[0] - H)
    k.tick()

    offered = []
    for n in range(3):
        packet = k.build_packet("nightly")
        offered += [i["ref"] for i in packet["items"] if i["kind"] == "maintenance"]
        execution = f"nightly-{n}"
        host.outcomes[execution] = {"status": "completed"}  # the host run is fine, the model answered nothing
        k.start_run("nightly", job_id="job-nightly", execution_id=execution, packet_id=packet["id"], now=clock[0])
        clock[0] += D
        k.tick()
    check("K13-T9/T11 unanswered maintenance items make a run degraded, which never trips the breaker",
          len(offered) == 3 and {r["state"] for r in k.store.query("run")} == {"degraded"} and not k.store.meta("circuit"),
          [offered, k.store.meta("circuit")])

    packet = k.build_packet("nightly")
    k.submit(packet["id"], [{"candidate_ref": i["ref"], "area": i["area"], "decision": "record", "summary": "Bram and lunch",
                             "source_refs": []} for i in packet["items"] if i["kind"] == "maintenance"])
    notifier.draft(k, text="Synthetic news", title="News", notice_key="src:news", evidence=["o1"], model_text=True,
                   sources=["https://example.org/news"], now=clock[0])
    k.tick()
    shown = json.dumps([funnel.report(k.store, clock[0], 30), k.store.meta("funnel"), surface.Surface(k).status(),
                        [check_(k.store, clock[0]) for check_ in invariants.STORE_CHECKS],
                        invariants.people_pages(k.home)], ensure_ascii=False, default=str)
    check("K13-T9/T11 names on a Sensitive or unreadable page, and any page name, stay out of funnel, status and Health",
          not any(name in shown for name in ("Quillon", "Ossery", "Bram", "Synthetic private")) and "people" in shown, shown[:400])

    derived = k.home / "muse" / maintenance.rel("relationships")
    made = derived.exists()
    interest = records.remember(k, "interest", "Synthetic sailing", now=clock[0])
    records.forget(k, k.store.get(interest["id"]), now=clock[0])
    rel = "memory/people/Bram.md"
    records.forget_content(k, rel, surface.revision(surface.Files(k.home).read(rel)), now=clock[0])
    withheld = surface.Surface(k).status()["shadow"]["withheld"]
    check("K13-T9/T11 forgetting works while shadow mode is on and leaves the shadow count alone",
          made and not derived.exists() and records.page_forgotten(k, rel) and withheld == 1
          and k.store.query("tombstone"), [made, withheld])
    return k


def part_w2_together(base):
    """K13-T11 and T9 with T5, T3 and T7: shadow against windows, look-back and the topic pause; the breaker and
    forgetting against ready look-back slots; Sensitive names in a look-back excerpt."""
    from hermes_muse.kernel import candidates, funnel, lookback, maintenance, packets, records
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    on = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50}
    said = "Why does the synthetic quarterly widget report keep failing on the runner?"
    seq = [0]

    def world(name, **prefs):
        (base / name).mkdir()
        clock = [day + 8 * H]
        host = FakeHost(lambda: clock[0])
        host.sessions.conversation_activity = quiet_activity(host)
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        k = Kernel(make_home(base / name, {**on, **prefs}), adapter=host, clock=lambda: clock[0])

        def turn_on(**more):
            (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
                "<!-- hermes-muse " + json.dumps({"start_hour": 9, "end_hour": 22, "blocked_topics": [], "daily_max": None,
                                                  "min_gap_minutes": 0, "bundle_max": 5, **on, **prefs, **more}) + " -->\n",
                encoding="utf-8")
        return k, clock, host, turn_on

    def add(k, now, model=True, **extra):
        seq[0] += 1
        extra.setdefault("notice_key", f"src:w2-{seq[0]}")
        return notifier.draft(k, text=f"Synthetic together notice {seq[0]}", title=f"W{seq[0]}", evidence=["o1"],
                              sources=[f"https://example.org/w2/{seq[0]}"],
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"} if model else None, now=now, **extra)

    def claim(k, now):
        seq[0] += 1
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-w2-{seq[0]}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def quiet(k, clock, host, text=said, session="s1"):
        host.add(session, "user", text, clock[0])
        host.add(session, "assistant", "I will look later.", clock[0] + 1)
        k.tick()
        clock[0] += 31 * 60
        k.tick()

    def looked(k):
        got = k.build_packet("patrol")
        return got, [i for i in got["items"] if i["kind"] == "lookback"]

    def send(k, got, item):
        return k.submit(got["id"], [{"candidate_ref": item["ref"], "verdict": "send", "type": "followup",
                                     "decision_needed": "rerun or drop it", "topic": "widget report",
                                     "text": "The runner ran out of disk; freeing it is the next step."}])[0]

    k, clock, host, prefs = world("editions", editions=True)
    held = add(k, clock[0])
    claim(k, clock[0])
    prefs(shadow=True)
    clock[0] = day + 9 * H + 50 * 60  # the morning window is open
    under = add(k, clock[0])
    reminder = add(k, clock[0], model=False, topic=notifier.DATES_TOPIC)
    out = claim(k, clock[0])
    rows = {e["state"] for e in k.store.query("edition")}
    prefs(shadow=False)
    after = add(k, clock[0])
    check("K13-W2 shadow and editions: what is withheld, held for a window or new, uses none; the window stays for later",
          out == [reminder["id"]] and "delivered" not in rows
          and {k.store.get(e["id"])["state"] for e in (held, under)} == {"withdrawn"}
          and claim(k, clock[0]) == [after["id"]] and k.store.get(after["id"])["payload"]["edition"].startswith("edition:2026-11-05:morning"),
          [out, reminder["id"], rows, after["id"], k.store.get(after["id"])["state"], k.store.get(after["id"])["payload"].get("edition")])

    k, clock, host, prefs = world("shadowed", lookback=True, shadow=True)
    clock[0] = day + 10 * H
    quiet(k, clock, host)
    got, items = looked(k)
    result = send(k, got, items[0])
    quiet(k, clock, host, session="s2")  # ready while shadow is on, never answered
    k.tick()
    hidden = json.dumps([funnel.report(k.store, clock[0], 30), k.store.meta("funnel"), k.store.meta("shadow"),
                         [d["payload"] for d in k.store.query("decision")]])
    withheld = k.store.meta("shadow")["withheld"]
    check("K13-W2 shadow and look-back: withheld and counted, no conversation or notice text in the funnel or decisions",
          result["state"] == "withdrawn" and withheld == 1 and "widget" not in hidden and "disk" not in hidden
          and '"shadow/shadow": 1' in hidden, [result, withheld, hidden[:300]])
    clock[0] += 2 * D
    prefs(shadow=False)
    k.tick()
    got, items = looked(k)
    check("K13-W2 nothing about an old conversation is raised once shadow is off",
          items == [] and claim(k, clock[0]) == [] and {e["state"] for e in k.store.query("lookback")} == {"done", "expired"},
          [items, [e["state"] for e in k.store.query("lookback")]])

    k, clock, host, prefs = world("pause", shadow=True)
    clock[0] = day + 10 * H
    for _ in range(2):
        add(k, clock[0], topic="gym")
        clock[0] += 3 * D
    prefs(shadow=False)
    third = add(k, clock[0], topic="gym")
    check("K13-W2 the ignored-topic pause does not count notices shadow withheld",
          claim(k, clock[0]) == [third["id"]], candidates.decisions_of(k.store, third["id"]))

    k, clock, host, _ = world("breaker", lookback=True)
    clock[0] = day + 10 * H
    packets.trip(k, "patrol", "failed_runs", clock[0])
    quiet(k, clock, host)
    quiet(k, clock, host, session="s2")
    paused_id = looked(k)[0]["id"]
    clock[0] += 61 * 60
    k.tick()
    states = {e["state"] for e in k.store.query("lookback")}
    clock[0] = day + D + 10 * H
    k.tick()
    got, items = looked(k)
    check("K13-W2 look-back slots expire quietly under a patrol breaker pause and do not pile up after it",
          paused_id is None and states == {"expired"} and items == [] and got["id"] and not k.store.query("notice"),
          [paused_id, states, items])

    k, clock, host, _ = world("sensitive", lookback=True)
    people = k.home / "muse" / "memory" / "people"
    people.mkdir(parents=True)
    (people / "Quillon.md").write_text("# Quillon\nSensitive: yes\n", encoding="utf-8")
    clock[0] = day + 10 * H
    quiet(k, clock, host, text="Quillon told me about the diagnosis.\nAlso the synthetic widget report fails.")
    quiet(k, clock, host, text="Why does the synthetic gadget report keep failing on the new build runner?", session="s2")
    got, items = looked(k)
    (people / "Gadget.md").write_text("# gadget\nSensitive: yes\n", encoding="utf-8")  # marked after the offer
    quoted = k.submit(got["id"], [{"candidate_ref": items[0]["ref"], "verdict": "send", "type": "followup", "decision_needed": "x",
                                   "text": "user: Why does the synthetic gadget report keep failing on the new build runner?\n\nassistant: I will look later. So I did."}])[0]
    check("K13-W2 a turn naming a Sensitive person is withheld whole from look-back, and the quote check still reads it",
          len(items) == 1 and "gadget" in items[0]["excerpt"] and "Quillon" not in json.dumps(items) and "diagnosis" not in json.dumps(items)
          and "quote" in quoted.get("error", ""), [items, quoted])

    k, clock, host, _ = world("forget", lookback=True)
    people = k.home / "muse" / "memory" / "people"
    people.mkdir(parents=True)
    (people / "Bram.md").write_text("# Bram\nSynthetic Bram page line.\n", encoding="utf-8")
    clock[0] = day + 10 * H
    quiet(k, clock, host, text="Bram and I fixed the synthetic widget report.")
    looked(k)
    k.build_packet("nightly")

    def copies():
        found = []
        for e in k.store.query("packet"):
            p = e["payload"]
            found += [i["excerpt"] for i in p["items"] if i["kind"] == "lookback" and "excerpt" in i]
            found += [i["inputs"] for i in p["items"] if i["kind"] == "maintenance" and i["inputs"]]
            found += (p.get("context") or {}).get("people", [])
        return found

    before = json.dumps(copies())
    records.forget(k, k.store.query("signal")[0], now=clock[0])
    check("K13-W2 forgetting a signal clears the look-back, people and maintenance copies together",
          "widget report" in before and "page line" in before and "Bram" in before and copies() == []
          and not (k.home / "muse" / maintenance.rel("relationships")).exists(), [before[:400], copies()])
    return k


def part_w2_together(base):
    """K13-T11 and T9 with T5, T3 and T7: shadow against windows, look-back and the topic pause; the breaker and
    forgetting against ready look-back slots; Sensitive names in a look-back excerpt."""
    from hermes_muse.kernel import candidates, funnel, lookback, maintenance, packets, records
    day = datetime(2026, 11, 5, tzinfo=UTC).timestamp()
    on = {"ordinary_per_day": None, "time_sensitive_per_day": None, "urgent_per_day": 50}
    said = "Why does the synthetic quarterly widget report keep failing on the runner?"
    seq = [0]

    def world(name, **prefs):
        (base / name).mkdir()
        clock = [day + 8 * H]
        host = FakeHost(lambda: clock[0])
        host.sessions.conversation_activity = quiet_activity(host)
        host.sessions.transcript_tail = lambda session_id, since, limit=5: []
        k = Kernel(make_home(base / name, {**on, **prefs}), adapter=host, clock=lambda: clock[0])

        def turn_on(**more):
            (k.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
                "<!-- hermes-muse " + json.dumps({"start_hour": 9, "end_hour": 22, "blocked_topics": [], "daily_max": None,
                                                  "min_gap_minutes": 0, "bundle_max": 5, **on, **prefs, **more}) + " -->\n",
                encoding="utf-8")
        return k, clock, host, turn_on

    def add(k, now, model=True, **extra):
        seq[0] += 1
        extra.setdefault("notice_key", f"src:w2-{seq[0]}")
        return notifier.draft(k, text=f"Synthetic together notice {seq[0]}", title=f"W{seq[0]}", evidence=["o1"],
                              sources=[f"https://example.org/w2/{seq[0]}"],
                              origin={"packet_id": "packet:synthetic", "item_ref": "o1"} if model else None, now=now, **extra)

    def claim(k, now):
        seq[0] += 1
        out = notifier.claim(k, {"id": "job-deliver", "deliver": "bot-chat"}, f"exec-w2-{seq[0]}", now)
        for e in out:
            notifier.apply(k, e, {"status": "sent", "outcome": "delivered"}, now)
        return [e["id"] for e in out]

    def quiet(k, clock, host, text=said, session="s1"):
        host.add(session, "user", text, clock[0])
        host.add(session, "assistant", "I will look later.", clock[0] + 1)
        k.tick()
        clock[0] += 31 * 60
        k.tick()

    def looked(k):
        got = k.build_packet("patrol")
        return got, [i for i in got["items"] if i["kind"] == "lookback"]

    def send(k, got, item):
        return k.submit(got["id"], [{"candidate_ref": item["ref"], "verdict": "send", "type": "followup",
                                     "decision_needed": "rerun or drop it", "topic": "widget report",
                                     "text": "The runner ran out of disk; freeing it is the next step."}])[0]

    k, clock, host, prefs = world("editions", editions=True)
    held = add(k, clock[0])
    claim(k, clock[0])
    prefs(shadow=True)
    clock[0] = day + 9 * H + 50 * 60  # the morning window is open
    under = add(k, clock[0])
    reminder = add(k, clock[0], model=False, topic=notifier.DATES_TOPIC)
    out = claim(k, clock[0])
    rows = {e["state"] for e in k.store.query("edition")}
    prefs(shadow=False)
    after = add(k, clock[0])
    check("K13-W2 shadow and editions: what is withheld, held for a window or new, uses none; the window stays for later",
          out == [reminder["id"]] and "delivered" not in rows
          and {k.store.get(e["id"])["state"] for e in (held, under)} == {"withdrawn"}
          and claim(k, clock[0]) == [after["id"]] and k.store.get(after["id"])["payload"]["edition"].startswith("edition:2026-11-05:morning"),
          [out, reminder["id"], rows, after["id"], k.store.get(after["id"])["state"], k.store.get(after["id"])["payload"].get("edition")])

    k, clock, host, prefs = world("shadowed", lookback=True, shadow=True)
    clock[0] = day + 10 * H
    quiet(k, clock, host)
    got, items = looked(k)
    result = send(k, got, items[0])
    quiet(k, clock, host, session="s2")  # ready while shadow is on, never answered
    k.tick()
    hidden = json.dumps([funnel.report(k.store, clock[0], 30), k.store.meta("funnel"), k.store.meta("shadow"),
                         [d["payload"] for d in k.store.query("decision")]])
    withheld = k.store.meta("shadow")["withheld"]
    check("K13-W2 shadow and look-back: withheld and counted, no conversation or notice text in the funnel or decisions",
          result["state"] == "withdrawn" and withheld == 1 and "widget" not in hidden and "disk" not in hidden
          and '"shadow/shadow": 1' in hidden, [result, withheld, hidden[:300]])
    clock[0] += 2 * D
    prefs(shadow=False)
    k.tick()
    got, items = looked(k)
    check("K13-W2 nothing about an old conversation is raised once shadow is off",
          items == [] and claim(k, clock[0]) == [] and {e["state"] for e in k.store.query("lookback")} == {"done", "expired"},
          [items, [e["state"] for e in k.store.query("lookback")]])

    k, clock, host, prefs = world("pause", shadow=True)
    clock[0] = day + 10 * H
    for _ in range(2):
        add(k, clock[0], topic="gym")
        clock[0] += 3 * D
    prefs(shadow=False)
    third = add(k, clock[0], topic="gym")
    check("K13-W2 the ignored-topic pause does not count notices shadow withheld",
          claim(k, clock[0]) == [third["id"]], candidates.decisions_of(k.store, third["id"]))

    k, clock, host, _ = world("breaker", lookback=True)
    clock[0] = day + 10 * H
    packets.trip(k, "patrol", "failed_runs", clock[0])
    quiet(k, clock, host)
    quiet(k, clock, host, session="s2")
    paused_id = looked(k)[0]["id"]
    clock[0] += 61 * 60
    k.tick()
    states = {e["state"] for e in k.store.query("lookback")}
    clock[0] = day + D + 10 * H
    k.tick()
    got, items = looked(k)
    check("K13-W2 look-back slots expire quietly under a patrol breaker pause and do not pile up after it",
          paused_id is None and states == {"expired"} and items == [] and got["id"] and not k.store.query("notice"),
          [paused_id, states, items])

    k, clock, host, _ = world("sensitive", lookback=True)
    people = k.home / "muse" / "memory" / "people"
    people.mkdir(parents=True)
    (people / "Quillon.md").write_text("# Quillon\nSensitive: yes\n", encoding="utf-8")
    clock[0] = day + 10 * H
    quiet(k, clock, host, text="Quillon told me about the diagnosis.\nAlso the synthetic widget report fails.")
    quiet(k, clock, host, text="Why does the synthetic gadget report keep failing on the new build runner?", session="s2")
    got, items = looked(k)
    (people / "Gadget.md").write_text("# gadget\nSensitive: yes\n", encoding="utf-8")  # marked after the offer
    quoted = k.submit(got["id"], [{"candidate_ref": items[0]["ref"], "verdict": "send", "type": "followup", "decision_needed": "x",
                                   "text": "user: Why does the synthetic gadget report keep failing on the new build runner?\n\nassistant: I will look later. So I did."}])[0]
    check("K13-W2 a turn naming a Sensitive person is withheld whole from look-back, and the quote check still reads it",
          len(items) == 1 and "gadget" in items[0]["excerpt"] and "Quillon" not in json.dumps(items) and "diagnosis" not in json.dumps(items)
          and "quote" in quoted.get("error", ""), [items, quoted])

    k, clock, host, _ = world("forget", lookback=True)
    people = k.home / "muse" / "memory" / "people"
    people.mkdir(parents=True)
    (people / "Bram.md").write_text("# Bram\nSynthetic Bram page line.\n", encoding="utf-8")
    clock[0] = day + 10 * H
    quiet(k, clock, host, text="Bram and I fixed the synthetic widget report.")
    looked(k)
    k.build_packet("nightly")

    def copies():
        found = []
        for e in k.store.query("packet"):
            p = e["payload"]
            found += [i["excerpt"] for i in p["items"] if i["kind"] == "lookback" and "excerpt" in i]
            found += [i["inputs"] for i in p["items"] if i["kind"] == "maintenance" and i["inputs"]]
            found += (p.get("context") or {}).get("people", [])
        return found

    before = json.dumps(copies())
    records.forget(k, k.store.query("signal")[0], now=clock[0])
    check("K13-W2 forgetting a signal clears the look-back, people and maintenance copies together",
          "widget report" in before and "page line" in before and "Bram" in before and copies() == []
          and not (k.home / "muse" / maintenance.rel("relationships")).exists(), [before[:400], copies()])
    return k
