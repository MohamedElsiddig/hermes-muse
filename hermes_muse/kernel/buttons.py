"""Did the assistant use buttons? (1.0.41) After a user or delivery turn, count the turn's clarify / ask_to_act calls, and when it made none and its
reply ends with a plain-words question that has clear answers ("X, Y, or Z?", "X or Y?", "Want me to ...?"), count a miss. Rows of meta `buttons` hold
counts, the turn id and the notice ids the turn answered, never text. The next user turn is told once per miss, and the weekly digest gets the 7-day counts.
shortcut: English wording only and conservative (an open question like "what time works?" is never a miss); widen the patterns if misses are not seen.
"""
import re

from . import companion, recheck
from .common import D

META, WINDOW, MAX, BUTTONS = "buttons", 30 * D, 300, ("clarify", "ask_to_act")
LINE = ("[Muse buttons] Your last reply asked a question with clear answers in plain words; next time use buttons: clarify here, "
        "ask_to_act in a delivery turn.")
YES_NO = re.compile(r"(?:(?:so|ok|okay|also|and)[, ]+)?(?:want me to|shall i|should i|would you like me to|do you want me to)\b", re.I)
WH = re.compile(r"\b(?:what|when|where|which|who|whom|whose|why|how)\b", re.I)
OPEN_END = re.compile(r"(?:something|anything|else|otherwise|whatever|not)\b", re.I)


def last_question(text):
    """The last sentence of the reply when the reply ends with a question mark, else ''; code and quoted lines are not the reply's own words."""
    text = re.sub(r"```.*?(?:```|\Z)", " ", str(text or "").replace("\u2019", "'"), flags=re.S)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(">")]
    line = re.sub(r"[\s\"')\]*_~]+$", "", lines[-1]) if lines else ""
    return re.split(r"(?<=[.!?:;])\s+", line)[-1] if line.endswith("?") else ""


def clear_answers(question):
    """Whether a question offers two or three clear answers: a yes/no "Want me to ...?", or two or three short options joined by "or"."""
    s = question.rstrip("?").strip()
    if not s or len(s) > 200:
        return False
    if YES_NO.match(s):
        return True
    parts = [x.strip() for x in re.split(r",\s*(?:or\s+)?|\s+or\s+", s) if x.strip()]
    return (" or " in f" {s} " and not WH.search(s) and 2 <= len(parts) <= 3 and all(len(x.split()) <= 6 for x in parts)
            and not OPEN_END.match(parts[-1]))


def button_calls(history):
    """How many clarify / ask_to_act calls the assistant made since the last user row (this turn); an unreadable shape counts none."""
    rows = [m for m in history or [] if isinstance(m, dict)]
    start = max((n for n, m in enumerate(rows) if m.get("role") == "user"), default=-1) + 1
    return sum(isinstance(c, dict) and isinstance(c.get("function"), dict) and c["function"].get("name") in BUTTONS
               for m in rows[start:] if m.get("role") == "assistant" for c in m.get("tool_calls") or ())


def record(k, response, history, turn_id, now):
    """Count this turn: buttons used, or a plain-words question with clear answers. Nothing is written for any other turn."""
    used = button_calls(history)
    plain = not used and clear_answers(last_question(response))
    if not (used or plain):
        return
    rows = [m for m in history or [] if isinstance(m, dict)]
    last = next((m for m in reversed(rows) if m.get("role") == "user"), None)
    shown = companion._shown(k, last, now) if plain and last and companion._delivery(last) else []  # a delivery turn names the notices it showed
    row = {"at": now, "turn": str(turn_id or "")[:40], "buttons": used, "plain": int(plain), **({"notice": [e["id"] for e in shown][:5]} if shown else {})}
    with k.store.atomic(wait=recheck.HOOK_WAIT):
        k.store.set_meta(META, [*[r for r in k.store.meta(META) or [] if now - r["at"] < WINDOW], row][-MAX:])


def line(k, now, room):
    """The one-time nudge for the plain-words misses of the last day, when `room` characters are left; marks them told only when it is shown."""
    if len(LINE) >= room or not any(r["plain"] and not r.get("told") and now - r["at"] < D for r in k.store.meta(META) or []):
        return None
    with k.store.atomic(wait=recheck.HOOK_WAIT):
        rows, shown = k.store.meta(META) or [], False
        for r in rows:
            if r["plain"] and not r.get("told") and now - r["at"] < D:
                r["told"], shown = True, True
        if shown:
            k.store.set_meta(META, rows)
    return LINE if shown else None


def week(store, now):
    """7-day counts for the weekly digest: turns that used buttons, and turns that asked a clear question in plain words."""
    rows = [r for r in store.meta(META) or [] if now - r["at"] < 7 * D]
    return {"asked_with_buttons": sum(bool(r["buttons"]) for r in rows), "plain_words": sum(r["plain"] for r in rows)}
