"""Kernel acceptance part: 1.0.42 locale and region (midnight with the user's words, money in any currency, other-language fail-quiet, weekend days,
clock style, secrets in other languages). Synthetic data; times relative to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0142_locale(base):
    from hermes_muse.kernel import commitments

    n = [0]
    clock = [T0]

    def world(prefs=None):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host

    k, host = world()
    tz = k.tz()
    midnight = datetime(2026, 12, 3, 0, tzinfo=tz).timestamp()
    nine = datetime(2026, 12, 3, 9, tzinfo=tz).timestamp()
    check("1.0.42 midnight: with the user's words in any language an explicit 00:00 stays a timed midnight",
          all(commitments.settle(midnight, "2026-12-03T00:00", tz, said) == (midnight, True)
              for said in ("rappelle-moi à minuit", "recuérdame a medianoche", "ذكرني منتصف الليل", "remind me at 12am")), None)
    check("1.0.42 midnight: a date with no time part is still a date (09:00), and a code value with no words keeps the 09:00 rule",
          commitments.settle(midnight, "2026-12-03", tz, "recuérdame el jueves", 9) == (nine, False)
          and commitments.settle(midnight, "2026-12-03T00:00", tz, "") == (nine, False), None)
    return k
