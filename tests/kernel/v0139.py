"""Kernel acceptance part: 1.0.39 (the open-commitments line never asks about a reminder due later today). Synthetic data."""
from kernel._common import *  # noqa: E402,F401,F403

NOON = datetime(2026, 11, 5, 12, tzinfo=UTC).timestamp()


def part_v0139_commitments_line(base):
    """A reminder due later today is informational: the line never tells the model to ask about it, and the ask uses buttons."""
    from hermes_muse.kernel import commitments

    (base / "cl").mkdir()
    k = Kernel(make_home(base / "cl", {}), adapter=FakeHost(lambda: NOON), clock=lambda: NOON)
    later = commitments.add(k, "chat:later", what="Call the dentist", due_at=NOON + 5 * H, timed=True, now=NOON)
    over = commitments.add(k, "chat:over", what="Pay rent", due_at=NOON - H, timed=True, now=NOON)
    row = lambda c: k.store.get(c["id"])  # noqa: E731
    line = hooks.commitments_line([row(later)], NOON, k.tz())
    check("1.0.39 live: only a later-today row gives no ask instruction and says not to ask", line and "ask once" not in line and "clarify" not in line
          and "Do not ask about these" in line and "not due yet" in line, line)
    both = hooks.commitments_line([row(later), row(over)], NOON, k.tz())
    ask_at, later_at = both.index("ask once"), both.index("Later today, upcoming")  # the later rows come last, after the ask instruction
    check("1.0.39 live: an overdue row is asked about with buttons; the later row is listed apart and never asked",
          both.startswith(f'[Muse open commitments] {over["id"]} "Pay rent"') and ask_at < later_at and "Do not ask about these" in both[later_at:]
          and "ask_to_act" in both[:later_at] and '["Done","Snooze 1 hour","Drop"]' in both and "ask one plain-text question only if neither tool exists" in both
          and f'{later["id"]} "Call the dentist"' in both[later_at:] and later["id"] not in both[:later_at], both)
    check("1.0.39 live: the ask line has the clarify choices and the ask_to_act fallback and stays short", '["Not now","Done","Snooze 1 hour","Snooze until tomorrow 9"]' in both
          and len(both) < 1900, len(both))
    short = hooks.commitments_line([row(later), row(over)], NOON, k.tz(), short=True)
    check("1.0.39 live: the short form is rows and a pointer as before", short.endswith("(state done or dropped, or a new due_at).") and "ask once" not in short
          and over["id"] in short and later["id"] in short, short)
    lead = hooks.annual_date_line([], NOON, k.tz())
    check("1.0.39 live: no annual dates, no line", lead is None, lead)
    return k
