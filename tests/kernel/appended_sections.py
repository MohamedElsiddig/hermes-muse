"""Kernel acceptance part: Hermes-appended context sections stay out of user turns (upstream #35). Synthetic data."""
from kernel._common import *  # noqa: E402,F401,F403


BLOCK = ("📎 @file:attachments/shot.jpg (image/jpeg, 92.5 KB) — binary file, not inlined as text. It is available on disk "
         "at `/synthetic/shot.jpg`. Use your tools to work with it; do not tell the user the file type is unsupported.")
ATTACHED = "\n\n--- Attached Context ---\n\n" + BLOCK
WARNINGS = "\n\n--- Context Warnings ---\n- @file:a.txt: file not found\n- @file:b.txt: file not found"
LOOKALIKES = ("Above\n\n---\n\nBelow", "Why does it print --- Attached Context --- there?",
              "Notes\n--- Attached Context ---\n\nmy own list", "Notes\n\n--- Attached Context ---\nmy own list",
              "Log\n\n--- Context Warnings ---\nno list here", "Log\n\n--- Context Warnings ---\n- quoted\n\nWhat does it mean?")


def part_appended_sections(base):
    """The real sessions reader over a synthetic state.db; only the two predicates that import Hermes are replaced."""
    home = make_home(base)
    asked = "Look at @file:attachments/shot.jpg please"
    long_text = "word " * 2000 + "end"
    both = asked + WARNINGS + ATTACHED
    rows = [("user", asked + ATTACHED, asked), ("user", asked + WARNINGS, asked), ("user", both, asked),
            ("user", asked + ATTACHED + "\n\n📄 @file:notes.md\n\nBody" + ATTACHED, asked),
            ("user", asked + "\n\n--- Attached Context ---\n\nText of another reference plugin", asked),
            ("user", long_text + ATTACHED, long_text), ("user", asked, asked), *(("user", t, t) for t in LOOKALIKES),
            ("user", ATTACHED.strip(), None), ("user", (WARNINGS + ATTACHED).strip(), None),
            ("assistant", both, both), ("tool", both, both)]
    db = sqlite3.connect(home / "state.db")
    db.execute("CREATE TABLE sessions (id, source, chat_type, title, archived)")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id, role, content, timestamp, tool_name, message_uid, "
               "display_kind, active, compacted)")
    db.execute("INSERT INTO sessions VALUES ('chat', 'cli', 'dm', 'Bot Chat', 0)")
    db.executemany("INSERT INTO messages VALUES (?, 'chat', ?, ?, ?, NULL, NULL, NULL, 1, 0)",
                   [(i, role, content, T0 - 100 + i) for i, (role, content, _) in enumerate(rows, 1)])
    db.commit()
    db.close()
    want = {f"chat:{i}": text for i, (_, _, text) in enumerate(rows, 1) if text is not None}
    faults, host = [], FakeHost(lambda: T0)
    host.sessions = reader = host_sessions.Sessions(SimpleNamespace(home=home, fault=lambda *a: faults.append(a)))
    with mock.patch.object(host_sessions, "private_user", lambda db: ("s.source", "s.source = ?", ("cli",))), \
            mock.patch.object(host_sessions, "machinery", lambda *a: False):
        got = {t["ref"]: t for t in reader.user_turns(0, roles=("user", "assistant", "tool"))}
        pages = {ref: reader.read(ref) for ref in got}
        reads = list(faults)  # later faults are the fake adapter's, which has no cron
        main_turns = reader.main_sessions(0)[0]["turns"]
        k = Kernel(home, adapter=host, clock=lambda: T0)
        k.tick()
        issued = [seen(k.build_packet("intake")), seen(k.build_packet("patrol"))]
    check("K9 user turns hold only what the user wrote; lookalikes and other roles unchanged; attachment-only turns skipped",
          {ref: t["text"] for ref, t in got.items()} == {ref: excerpt(text) for ref, text in want.items()} and not reads,
          {"differ": sorted(ref for ref in want.keys() | got.keys()
                            if ref not in got or got[ref]["text"] != excerpt(want.get(ref, ""))), "faults": reads})
    check("K9 read serves the same text: its total is the turn's chars",
          want.keys() <= got.keys() and all(pages[ref]["text"] == text[:12000] and pages[ref]["total"] == got[ref]["chars"] == len(text)
                                            for ref, text in want.items()),
          {ref: (t["chars"], pages[ref].get("total")) for ref, t in got.items()})
    check("K9 Health counts the main-session turns the reader returns",
          len(main_turns) == sum(ref in want and t["role"] == "user" for ref, t in got.items()), len(main_turns))
    blocked = re.compile(r"do\s+not\s+tell\s+the\s+user")  # what Hermes' cron scanner refuses in a prompt
    check("K9 intake and patrol packets carry no appended section",
          issued[0]["items"] and issued[1]["context"]["recent_user_messages"]
          and not any(blocked.search(json.dumps(p, ensure_ascii=False)) for p in issued))

    # Signals stored before the reader dropped the sections: cleaned when handed out, their rows left alone.
    k = Kernel(make_home(base / "stored"), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    stored = {"short": asked + ATTACHED, "long": asked + ATTACHED + "x" * 9000, "plain": asked, "empty": ATTACHED.strip(),
              "parked": asked + ATTACHED}
    for name, text in stored.items():
        k.store.create("signal", f"chat:{name}", {
            "session_id": "chat", "source": "cli", "created": T0, "excerpt": excerpt(text), "chars": len(text),
            "attachment": len(text) > 8000, "pointer": {"ref": f"chat:{name}"}}, state="parked" if name == "parked" else "new", now=T0)
    parked = k.store.query("signal", state="parked")
    items = {i["ref"]: (i["excerpt"], i["chars"], i["attachment"]) for i in seen(k.build_packet("intake"))["items"]}
    check("K10 waiting signals stored with the sections are handed out without them; parked ones stay as they are",
          items == {**{f"chat:{name}": (asked, len(asked), False) for name in ("short", "long", "plain")}, "chat:empty": ("", 0, False)}
          and parked and k.store.query("signal", state="parked") == parked, items)
    return k


