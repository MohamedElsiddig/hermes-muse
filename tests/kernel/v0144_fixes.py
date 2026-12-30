"""Kernel acceptance part: 1.0.44 crash fixes (a live pending suggestion in the patrol packet; a 12h clock with a timed reminder in the day views)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0144_fixes(base):
    from hermes_muse.kernel import calendar_view, commitments, day, lookback, suggestions

    for i, clock in enumerate((None, "24h", "12h")):
        (base / f"c{i}").mkdir()
        host = FakeHost(lambda: T0)
        home = make_home(base / f"c{i}", {"start_hour": 0, "end_hour": 24, "clock": clock, "meeting_prep": True})
        k = Kernel(home, adapter=host, clock=lambda: T0)
        commitments.add(k, "chat:call", what="Call the plumber", due_at=T0 + 3 * H, timed=True, now=T0)
        sug = suggestions.add(k, "commitment", "chat:sug", fields={"what": "Water the plants"}, now=T0)
        k.tick()
        live = suggestions.live_pending(k)
        loops = lookback.open_loops(k)
        patrol = k.build_packet("patrol", T0)
        check(f"1.0.44 clock {clock}: a pending suggestion with a live notice reaches the lookback open loops and the patrol packet",
              sug is not None and len(live) == 1 and any(r["kind"] == "suggestion" and r["ref"] == live[0]["id"] and r["title"] == live[0]["title"] for r in loops)
              and patrol["id"], (live, loops))
        first = k.store.query("commitment")[0]
        item = next(i for i in calendar_view.span(k, k.tz() and datetime.fromtimestamp(T0, k.tz()).date(), datetime.fromtimestamp(T0 + D, k.tz()).date(), T0, ("reminder",))
                    if i["kind"] == "reminder")
        shown = {None: "24h"}.get(clock, clock)
        check(f"1.0.44 clock {clock}: the timed reminder carries its epoch `at` and its display time follows the preference",
              item["at"] == first["payload"]["due_at"] and (("PM" in item["time"] or "AM" in item["time"]) == (shown == "12h")), item)
        found = day.context(k, T0, T0 + 36 * H, T0)
        view = day.ponder_view(k, T0)
        check(f"1.0.44 clock {clock}: day.context and ponder_view build and list the timed reminder",
              any(r["kind"] == "reminder" and r["at"] is not None for r in found["rows"]) and view is not None, found)
    return k
