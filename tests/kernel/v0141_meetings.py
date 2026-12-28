"""Kernel acceptance part: 1.0.41 (one meeting seen as two calendar events: Outlook global ids that differ only in a zero run, or the same normalised
title the same day, get one capture question and one prep offer; different meetings and series occurrences stay apart). Synthetic data; times are relative
to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403

UUID = "11111111-2222-3333-4444-555555555555"
GUID = "71D4CFEC83F82D42B1C4CA027A2E085C"


def part_v0141_meetings(base):
    from hermes_muse.kernel import meetings

    n = [0]
    clock = [T0]

    def world():
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, "ordinary_per_day": None, "time_sensitive_per_day": None, "daily_max": None,
                                             "min_gap_minutes": 0, "meeting_prep": True, "meeting_capture": True})
        return Kernel(home, adapter=host, clock=lambda: clock[0])

    def goid(zeros):
        return f"{UUID}:040000008200E00074C5B7101A82E0080000000085FAE11C8393DD01{'0' * zeros}10000000{GUID}"

    def see(k, title, uid, start, mins=90, external=1, eid=None):
        for e in k.store.query("packet", state="issued"):
            k.submit(e["id"], [], clock[0])
        pk = k.build_packet("patrol", clock[0])
        k.observe(pk["id"], "calendar:work", [{"title": title, "upstream_id": uid, "event": {"id": eid or uid, "start": start, "end": start + mins * 60,
                                                                                            "attendees": 2, "external": external, "response": "accepted"}}], now=clock[0])

    def captures(k, until):
        clock[0] = until
        meetings.tick(k, clock[0])
        return [e for e in k.store.query("notice") if e["payload"].get("meeting") == "capture"]

    a, b = goid(25), goid(24)
    check("1.0.41 ident: Outlook ids that differ only in the zero run are one identity; a different GUID is not",
          meetings.ident({"upstream_id": a}) == meetings.ident({"upstream_id": b}) and meetings.ident({"upstream_id": a}) != meetings.ident({"upstream_id": a.replace("71D4", "71D5")}),
          [meetings.ident({"upstream_id": a}), meetings.ident({"upstream_id": b})])
    check("1.0.41 ident: a plain id loses its revision suffix", meetings.ident({"upstream_id": "abc@google.com_20261228T090000Z"}) == "abc", None)

    k = world()
    start = T0 + 1 * H
    see(k, "FW: Vendor X demo (Mon 28 Dec 11:00, Microsoft Teams)", a, start)
    see(k, "FW: Vendor X demo", b, start + 2 * H, external=0)
    check("1.0.41 two rows exist for the two events", len(k.store.query("meeting")) == 2, None)
    got = captures(k, start + 4 * H)
    check("1.0.41 the two Outlook-id variants produce one capture question", len(got) == 1, [g["payload"].get("title") for g in got])
    rows = k.store.query("meeting")
    check("1.0.41 the second row is linked to the first, done", sorted(r["payload"]["capture_notice"] == "duplicate" for r in rows) == [False, True]
          and all(r["state"] == "done" for r in rows) and any(r["payload"].get("same_as") for r in rows), [r["payload"].get("capture_notice") for r in rows])
    check("1.0.41 a later tick asks nothing more", len(captures(k, start + 6 * H)) == 1, None)

    k = world()
    see(k, "FW: Vendor X demo (Mon 28 Dec 11:00, Teams)", "aaa@one", start)
    see(k, "Vendor X demo", "bbb@two", start + H)
    check("1.0.41 same normalised title, same day, different ids: one question", len(captures(k, start + 5 * H)) == 1, None)

    k = world()
    see(k, "Vendor X demo", "aaa@one", start)
    see(k, "Vendor X demo", "bbb@two", start + 5 * H)
    captures(k, start + 2 * H)  # the first has ended and is asked about before its window closes
    check("1.0.41 similar titles far apart the same day are two meetings, two questions", len(captures(k, start + 7 * H)) == 2, None)

    k = world()
    see(k, "Weekly sync", goid(20), start, eid="occ1")
    see(k, "Weekly sync", goid(20), start + 24 * H, eid="occ2")
    captures(k, start + 2 * H)
    check("1.0.41 a series' occurrences on different days stay separate", len(captures(k, start + 26 * H)) == 2, None)

    k = world()
    see(k, "FW: Vendor X demo (Teams)", a, T0 + 2 * H)
    see(k, "FW: Vendor X demo", b, T0 + 2 * H + 20 * 60, external=1)
    clock[0] = T0 + 2 * H - 30 * 60
    items = meetings.items(k, clock[0])
    check("1.0.41 a prep is offered once for the two copies", len(items) == 1, [i["title"] for i in items])
    return k
