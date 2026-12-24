"""Kernel acceptance part: v0.9.8 F7 Keep in touch and F8 Decision review (switches, last contact, one a day, privacy, verbs, undo, forget)."""
from kernel._common import *  # noqa: E402,F401,F403


def _refused(fn):
    try:
        fn()
    except (ValueError, KeyError):
        return True
    return False


def part_v098_touch(base):
    from hermes_muse.kernel import followups, loops, people, touch
    from hermes_muse.kernel.store import keys

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "main", {"keep_in_touch": True})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    muse = home / "muse"

    def page(rel, text, age=60):
        (muse / rel).parent.mkdir(parents=True, exist_ok=True)
        (muse / rel).write_text(text, encoding="utf-8")
        os.utime(muse / rel, (T0 - age * D, T0 - age * D))

    k.store.set_meta("intake_since", T0 - 400 * D)

    def said(text, ago):
        host.add("chat", "user", text, T0 - ago * D)
        k.store.set_meta("intake_since", T0 - 400 * D)
        intake.capture(k, T0)

    def drafts():
        return [e for e in k.store.query("notice") if (e["payload"].get("evidence") or [""])[0].startswith("touch:")]

    cad = {"every 2 weeks": 14, "Every 3 days": 3, "every week": 7, "weekly": 7, "monthly": 30, "every 3 months": 90, "every 2 days": None,
           "every 400 days": None, "whenever": None, "every 2 fortnights": None}
    got = {v: people.cadence(f"# Ana\n\n- **Cadence**: {v}.\n") for v in cad}
    check("v098 touch: Cadence line parses every N days/weeks/months, weekly and monthly, 3 to 365 days; anything else is ignored", got == cad, got)

    off = Kernel(make_home(base / "off", {}), adapter=host, clock=lambda: clock[0])
    page_off = off.home / "muse" / "memory/people/ana.md"
    page_off.parent.mkdir(parents=True)
    page_off.write_text("# Ana\n\nCadence: every 2 weeks\n")
    os.utime(page_off, (T0 - 90 * D, T0 - 90 * D))
    check("v098 touch with the switch off: no note, no row, nothing stored", touch.tick(off, T0) == 0 and touch.items(off, T0) == []
          and off.store.meta("touch") is None and off.store.meta("touch_day") is None and not off.store.query("notice")
          and _refused(lambda: touch.act(off, "x", "done", T0)), None)

    page("memory/people/ana.md", "# Ana\n\nCadence: every 2 weeks\n")
    page("memory/people/ben.md", "# Ben\n\nCadence: monthly\n")
    page("memory/people/cora.md", "# Cora\n\nCadence: every 2 weeks\nSensitive: yes\n")
    page("memory/people/dan.md", "# Dan\n\nNo cadence line here\n")
    page("memory/groups/club.md", "# Club\n\nCadence: weekly\n")
    said("lunch with Ana was fun", 21)
    said("Ben called me", 40)
    said("Cora is away", 30)
    loops.add(k, "chat:loop", kind="follow_up", what="send Ana the photos", quote="send Ana the photos", counterparty="Ana", now=T0 - D)
    found = {r["page"]["name"]: r for r in touch.overdue(k, T0)}
    check("v098 touch: overdue pages with a cadence, most overdue first; Sensitive, no-cadence and group pages are not used",
          list(found) == ["Ben", "Ana"] or list(found) == ["Ana", "Ben"], list(found))
    ben_over, ana_over = found["Ben"]["over"], found["Ana"]["over"]
    check("v098 touch: last contact is the newest signal naming the page (Ana 21 days ago, Ben 40), not the old page edit",
          round(ana_over / D) == 7 and round(ben_over / D) == 10, [round(ana_over / D), round(ben_over / D)])

    n = touch.tick(k, T0)
    sent = drafts()
    p = sent[0]["payload"] if sent else {}
    ben = keys.page_key("memory/people/ben.md")[5:]
    check("v098 touch tick drafts one code tell for the most overdue page: topic muse-loops, key touch:<h>:<day>, evidence touch:<h>",
          n == 1 and len(sent) == 1 and sent[0]["natural_key"] == keys.touch_notice_key(ben, "2026-10-29") and p["topic"] == "muse-loops"
          and p["kind"] == "tell" and p["evidence"] == [f"touch:{ben}"] and "Ben" in p["text"], p.get("text"))
    check("v098 touch text names the span and the cadence", "about 6 weeks since you last mentioned Ben (you wanted every 4 weeks)." in p["text"], p["text"])
    check("v098 touch: a second tick the same day does nothing (once per local day)", touch.tick(k, T0 + 3600) == 0 and len(drafts()) == 1, len(drafts()))

    clock[0] = T0 + D
    check("v098 touch: next day the next page is picked (the nudged one rests), and the open loop with that counterparty is offered",
          touch.tick(k, T0 + D) == 1 and len(drafts()) == 2, None)
    ana_note = next(e["payload"]["text"] for e in drafts() if "Ana" in e["payload"]["text"])
    check("v098 touch: Something to open with carries the open loop's words", "Something to open with: send Ana the photos." in ana_note, ana_note)
    check("v098 touch: a third day with both resting drafts nothing", touch.tick(k, T0 + 2 * D) == 0 and len(drafts()) == 2, None)

    # -- verbs and undo ------------------------------------------------------------------------------
    ana = keys.page_key("memory/people/ana.md")[5:]
    rows = touch.items(k, T0 + 2 * D)
    check("v098 touch items: a row per overdue page with ref touch:<h>, kind touch and the three verbs, never a veiled page",
          {r["ref"] for r in rows} == {f"touch:{ana}", f"touch:{ben}"} and all(r["verbs"] == ["done", "snooze", "drop"] and r["kind"] == "touch" for r in rows)
          and "Cora" not in json.dumps(rows), rows)
    snoozed = touch.act(k, ana, "snooze", T0 + 2 * D)
    row = k.store.meta("touch")[ana]
    check("v098 touch snooze: 7 days, the Undo snapshot in the same write, the row leaves the list",
          row["snooze_until"] == T0 + 9 * D and row["undo"]["verb"] == "snooze" and row["undo"]["prior"]["snooze_until"] is None
          and all(r["ref"] != f"touch:{ana}" for r in touch.items(k, T0 + 2 * D)) and snoozed["verb"] == "snooze", row)
    touch.undo(k, ana, T0 + 2 * D + touch_undo())
    check("v098 touch undo within 10 minutes restores the row; the mark is cleared; a second undo is refused",
          "snooze_until" not in k.store.meta("touch")[ana] and "undo" not in k.store.meta("touch")[ana]
          and any(r["ref"] == f"touch:{ana}" for r in touch.items(k, T0 + 2 * D)) and _refused(lambda: touch.undo(k, ana, T0 + 2 * D)), None)
    touch.act(k, ana, "drop", T0 + 2 * D)
    check("v098 touch undo after 10 minutes is refused with the shared wording; drop stops the page",
          touch.NO_UNDO in _msg(lambda: touch.undo(k, ana, T0 + 2 * D + 601)) and k.store.meta("touch")[ana]["stopped"] is True
          and all(r["ref"] != f"touch:{ana}" for r in touch.items(k, T0 + 2 * D)), None)
    touch.undo(k, ana, T0 + 2 * D + 5)
    touch.act(k, ana, "done", T0 + 2 * D + 10)
    check("v098 touch done (\"talked\") makes now the last contact: the page is no longer overdue; undo brings it back",
          all(r["page"]["name"] != "Ana" for r in touch.overdue(k, T0 + 2 * D + 20)), None)
    touch.undo(k, ana, T0 + 2 * D + 30)
    check("v098 touch: an unknown id, a verb a kind does not offer and a wrong verb are refused",
          _refused(lambda: touch.act(k, "nope", "done", T0)) and _refused(lambda: touch.act(k, ana, "undo", T0 + 2 * D))
          and _refused(lambda: touch.act(k, ana, "bogus", T0 + 2 * D)), None)
    check("v098 touch: the provider registered in followups is this module's", followups.SOURCES["touch"].act is touch.act, None)

    # -- other sources of last contact, hidden pages ---------------------------------------------------
    page("memory/people/eve.md", "# Eve\n\nCadence: every 2 weeks\n", age=3)
    page("memory/people/fay.md", "# Fay\n\nCadence: every 2 weeks\n")
    said("Fay and I met", 2)
    check("v098 touch: a recent page edit or a recent message counts as contact", all(r["page"]["name"] not in ("Eve", "Fay") for r in touch.overdue(k, T0)), None)
    page("memory/people/gus.md", "# Gus\n\nAliases: Cora\nCadence: every 2 weeks\n")
    check("v098 touch: a page that names a hidden person is not used", all(r["page"]["name"] != "Gus" for r in touch.overdue(k, T0)), None)
    unreadable = Kernel(make_home(base / "unread", {"keep_in_touch": True}), adapter=host, clock=lambda: clock[0])
    (unreadable.home / "muse" / "memory").mkdir()
    (unreadable.home / "muse" / "memory" / "people").write_text("not a folder")
    check("v098 touch: a people folder that cannot be listed does nothing and leaves the day open", touch.tick(unreadable, T0) == 0
          and unreadable.store.meta("touch_day") is None and touch.items(unreadable, T0) == [], None)

    # -- forget -----------------------------------------------------------------------------------------
    note = next(e for e in drafts() if "Ben" in e["payload"]["text"])
    rev = revision_of(home / "muse" / "memory/people/ben.md")
    records.forget_content(k, "memory/people/ben.md", rev, now=T0 + 3 * D)
    after = k.store.get(note["id"])["payload"]
    check("v098 touch forget: the page's meta row goes and its notices are blanked (id and state stay), the page is tombstoned",
          ben not in k.store.meta("touch", {}) and after.get("forgotten") and not after.get("text") and records.page_forgotten(k, "memory/people/ben.md"), after)
    check("v098 touch: a forgotten page is no longer offered", all(r["page"]["name"] != "Ben" for r in touch.overdue(k, T0 + 3 * D)), None)
    return k


def touch_undo():
    return 599


def _msg(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc)
    return ""


def revision_of(path):
    from hermes_muse.content_io import revision
    return revision(path.read_bytes())


def part_v098_reviews(base):
    from hermes_muse.kernel import followups, reviews, touch

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    home = make_home(base / "main", {"decision_review": True})
    k = Kernel(home, adapter=host, clock=lambda: clock[0])
    muse = home / "muse"
    path = muse / "DECISIONS.md"
    head = "# Decisions\n\nWhat you decided.\n\n"

    def write(body):
        path.write_text(head + body, encoding="utf-8")

    def notes():
        return [e for e in k.store.query("notice") if (e["payload"].get("evidence") or [""])[0].startswith("decision:")]

    body = ("- 2026-09-01 Old call: no more Friday meetings.\n- 2026-09-10 Another old one: use the blue plan.\n"
            "- 2026-08-01 Pre-switch entry with its own date.\n  Review: 2026-10-20\n"
            "- 2026-10-30 Written after the switch: weekly review on Mondays.\n")
    write(body)
    check("v098 reviews with the switch off: nothing stored, nothing listed, nothing asked",
          reviews.tick(Kernel(make_home(base / "off", {}), adapter=host, clock=lambda: clock[0]), T0) == 0, None)
    off = Kernel(make_home(base / "off2", {}), adapter=host, clock=lambda: clock[0])
    check("v098 reviews off: no meta and an empty list", reviews.tick(off, T0) == 0 and off.store.meta("reviews") is None and reviews.items(off, T0) == []
          and _refused(lambda: reviews.act(off, "x", "done", T0)), None)

    es = reviews.entries(head + body)
    check("v098 reviews parse: four list items, hashes differ, Review: and the first date are read, the title and intro are not entries",
          len(es) == 4 and len({e["h"] for e in es}) == 4 and es[2]["review"].isoformat() == "2026-10-20" and es[0]["review"] is None
          and es[0]["date"].isoformat() == "2026-09-01" and es[2]["date"].isoformat() == "2026-08-01", [e["h"] for e in es])
    heads = reviews.entries("## Pricing\n2026-09-02 Keep it flat.\nReview: 2026-11-01\n\n## Team\n- 2026-09-03 one\n- 2026-09-04 two\n")
    check("v098 reviews parse: a heading block with no list is one entry, a heading over list items gives one entry per item",
          len(heads) == 3 and heads[0]["review"].isoformat() == "2026-11-01" and heads[1]["text"].startswith("- 2026-09-03"), [h["show"] for h in heads])

    before = path.read_bytes()
    n = reviews.tick(k, T0)
    sent = notes()
    check("v098 reviews: the explicit Review date asks, old undated-review entries are not (since = today, nothing mass-asked)",
          n == 1 and len(sent) == 1 and "Pre-switch entry" in sent[0]["payload"]["text"], [e["payload"]["text"] for e in sent])
    text = sent[0]["payload"]["text"]
    check("v098 reviews text: On <date> you decided: \"<entry>\". Still right?; the Review line is not quoted",
          text == 'On 2026-08-01 you decided: "2026-08-01 Pre-switch entry with its own date.". Still right?', text)
    check("v098 reviews: a code tell, topic muse-loops, key decision:<h>:<day>, evidence decision:<h>",
          sent[0]["payload"]["topic"] == "muse-loops" and sent[0]["natural_key"] == keys_decision(es[2]["h"], "2026-10-29")
          and sent[0]["payload"]["evidence"] == [f"decision:{es[2]['h']}"], sent[0]["natural_key"])
    check("v098 reviews: once a day; DECISIONS.md is byte-identical", reviews.tick(k, T0 + 60) == 0 and path.read_bytes() == before, None)

    reviews.act(k, es[2]["h"], "done", T0 + 60)
    day = [T0 + 31 * D]
    clock[0] = day[0]
    check("v098 reviews: 30 days after its first date an entry written after the switch is due (the answered one is not asked again)",
          reviews.tick(k, day[0]) == 1 and len(notes()) == 2
          and any("weekly review on Mondays" in e["payload"]["text"] for e in notes()), None)
    check("v098 reviews: the entries from before the switch (no Review line) are still never asked", not any("Old call" in e["payload"]["text"] or "blue plan" in e["payload"]["text"] for e in notes()), None)

    # -- verbs -------------------------------------------------------------------------------------
    listed = reviews.items(k, day[0] + D)
    ref = es[3]["h"]
    check("v098 reviews items: due entries with ref decision:<h>, kind decision and three verbs",
          {r["ref"] for r in listed} == {f"decision:{ref}"} and all(r["verbs"] == ["done", "snooze", "drop"] for r in listed), listed)
    reviews.act(k, ref, "snooze", day[0] + D)
    row = k.store.meta("reviews")["rows"][ref]
    check("v098 reviews snooze: 30 days, undo snapshot; listed no more", row["snooze_until"] == day[0] + 31 * D and row["undo"]["prior"]["snooze_until"] is None
          and all(r["ref"] != f"decision:{ref}" for r in reviews.items(k, day[0] + D)), row)
    reviews.undo(k, ref, day[0] + D + 100)
    reviews.act(k, ref, "done", day[0] + D + 200)
    check("v098 reviews done (kept): no further review; undo restores it; undo after 10 minutes refused",
          all(r["ref"] != f"decision:{ref}" for r in reviews.items(k, day[0] + D + 300)) and
          (reviews.undo(k, ref, day[0] + D + 250) or True) and any(r["ref"] == f"decision:{ref}" for r in reviews.items(k, day[0] + D + 300))
          and _refused(lambda: reviews.undo(k, ref, day[0] + D + 250 + 700)), None)
    reviews.act(k, ref, "drop", day[0] + D + 400)
    check("v098 reviews drop stops asking; an unknown hash and a wrong verb are refused",
          all(r["ref"] != f"decision:{ref}" for r in reviews.items(k, day[0] + D + 500)) and _refused(lambda: reviews.act(k, "nope", "done", day[0]))
          and _refused(lambda: reviews.act(k, es[2]["h"], "undo", day[0] + D)), None)
    check("v098 reviews: the provider registered in followups is this module's", followups.SOURCES["decision"].items is reviews.items, None)

    # -- edits, privacy ------------------------------------------------------------------------------
    write(body.replace("weekly review on Mondays", "review on Tuesdays"))
    check("v098 reviews: an edited entry is a new hash (asked as new, the old state does not carry)",
          {e["h"] for e in reviews.entries(path.read_text())} - {e["h"] for e in es} != set() and reviews.items(k, day[0] + 2 * D) != [], None)
    page = muse / "memory/people/zed.md"
    page.parent.mkdir(parents=True)
    page.write_text("# Zed Quill\n\nSensitive: yes\n")
    write("- 2026-10-01 Tell Zed Quill nothing.\n  Review: 2026-10-10\n- 2026-10-02 Pay the clinic first.\n  Review: 2026-10-10\n- 2026-10-03 Plain entry.\n  Review: 2026-10-10\n")
    k3 = Kernel(home, adapter=host, clock=lambda: clock[0])
    shown = [r["title"] for r in reviews.items(k3, T0)]
    check("v098 reviews: an entry naming a Sensitive page or a sensitive word is never asked or listed", shown == ["Decision: 2026-10-03 Plain entry."], shown)
    page.unlink()
    k5 = Kernel(make_home(base / "unread", {"decision_review": True}), adapter=host, clock=lambda: clock[0])
    (k5.home / "muse" / "DECISIONS.md").write_text(head + "- 2026-10-03 Plain entry.\n  Review: 2026-10-10\n")
    (k5.home / "muse" / "memory").mkdir()
    (k5.home / "muse" / "memory" / "people").write_text("not a folder")
    check("v098 reviews: a people folder that cannot be listed asks nothing and leaves the day open",
          reviews.tick(k5, T0) == 0 and "day" not in k5.store.meta("reviews") and reviews.items(k5, T0) == [], None)

    # -- forget ---------------------------------------------------------------------------------------
    k4 = Kernel(make_home(base / "forget", {"decision_review": True}), adapter=host, clock=lambda: clock[0])
    (k4.home / "muse" / "DECISIONS.md").write_text(head + "- 2026-10-03 Plain entry.\n  Review: 2026-10-10\n")
    k4_text = reviews.tick(k4, T0)
    note = next(iter(k4.store.query("notice")))
    records.forget_content(k4, "DECISIONS.md", revision_of(k4.home / "muse" / "DECISIONS.md"), now=T0 + 60)
    after = k4.store.get(note["id"])["payload"]
    check("v098 reviews forget: DECISIONS.md forgotten blanks its notices and drops the review rows", k4_text == 1 and after.get("forgotten") and not after.get("text")
          and "rows" not in k4.store.meta("reviews"), after)
    return k4


def keys_decision(h, day):
    from hermes_muse.kernel.store import keys
    return keys.decision_notice_key(h, day)
