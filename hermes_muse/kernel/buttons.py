"""Did the assistant use buttons? (1.0.41) After a user or delivery turn, count the turn's clarify / ask_to_act calls, and when it made none and its
reply ends with a plain-words question that has clear answers ("X, Y, or Z?", "X or Y?", "Want me to ...?"), count a miss. Rows of meta `buttons` hold
counts, the turn id, the button tools that existed and the notice ids the turn answered, never text. A miss counts only when Hermes has a button
tool is registered in Hermes and was already used earlier in the session (`available`; clarify, and ask_to_act from a plugin): with none, or when that cannot be read, nothing is counted or said. Any chat, platform or CLI. The next user turn is told once per miss, and the weekly digest gets the 7-day counts.
shortcut: English wording only and conservative (an open question like "what time works?" is never a miss); widen the patterns if misses are not seen.
"""
import re

from . import cards, companion, recheck
from .common import D

META, WINDOW, MAX, BUTTONS = "buttons", 30 * D, 300, ("clarify", "ask_to_act")
HEAD = "[Muse buttons] Your last reply asked a question with clear answers in plain words; next time use buttons: "
SILENT = "[SILENT]"
SILENT_HEAD = "[Muse unanswered] You answered [SILENT] to a delivery that asked the user something; ask it now with clarify (plain words if it is unavailable): "
USE = {"clarify": "clarify here", "ask_to_act": "ask_to_act in a delivery turn"}  # worded for the tools this Hermes really has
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


def _called(history):
    """Names of the tools the assistant called anywhere in the visible conversation; an unreadable shape counts none."""
    return [c["function"].get("name") for m in history or [] if isinstance(m, dict) and m.get("role") == "assistant" for c in m.get("tool_calls") or ()
            if isinstance(c, dict) and isinstance(c.get("function"), dict)]


def button_calls(history):
    """How many clarify / ask_to_act calls the assistant made since the last user row (this turn)."""
    rows = [m for m in history or [] if isinstance(m, dict)]
    start = max((n for n, m in enumerate(rows) if m.get("role") == "user"), default=-1) + 1
    return sum(name in BUTTONS for name in _called(rows[start:]))


def available(k, history):
    """The button tools this session can really use: registered in Hermes AND already called earlier in this conversation. Hermes passes a hook no list
    of the tools it offered the model, and a registered tool may be off for this platform or profile, so a tool never seen working here is not counted
    (no nag for a button the user may not have). Unreadable means none.
    shortcut: a new session, or one where the assistant never used buttons, is never nagged; use the turn's tool list if Hermes ever passes it to hooks."""
    info = getattr(k.adapter, "tool_info", None)
    used = set(_called(history))
    try:
        return [t for t in BUTTONS if t in used and info and info.toolset(t)]
    except Exception:
        return []


def record(k, response, history, turn_id, now, who="user"):
    """Count this turn: buttons used, or a plain-words question with clear answers while a button tool was usable. Nothing is written for any other turn;
    an automation turn counts only when it answers a Muse delivery."""
    rows = [m for m in history or [] if isinstance(m, dict)]
    last = next((m for m in reversed(rows) if m.get("role") == "user"), None)
    if who == "automation" and not (last and companion._delivery(last)):
        return
    used = button_calls(history)
    if who == "automation" and not used and str(response or "").strip() == SILENT:
        return _silent(k, last, turn_id, now)
    tools = available(k, history) if not used and clear_answers(last_question(response)) else []
    plain = bool(tools)
    if not (used or plain):
        return
    shown = companion._shown(k, last, now) if plain and last and companion._delivery(last) else []  # a delivery turn names the notices it showed
    row = {"at": now, "turn": str(turn_id or "")[:40], "buttons": used, "plain": int(plain), **({"tools": tools} if plain else {}), **({"notice": [e["id"] for e in shown][:5]} if shown else {})}
    with k.store.atomic(wait=recheck.HOOK_WAIT):
        k.store.set_meta(META, [*[r for r in k.store.meta(META) or [] if now - r["at"] < WINDOW], row][-MAX:])


def _silent(k, last, turn_id, now):
    """A delivery that asked something (a Choices line, kind=ask) answered with a bare [SILENT] drops the question: record the notice ids (no text)
    as a miss; `line` has the next user turn ask it."""
    ids = [e["id"] for e in companion._shown(k, last, now, ("sending", "sent")) if e["payload"].get("kind") == "ask" or last_question(e["payload"].get("text"))
           or set(e["payload"].get("choices") or ()) - {label for _, label in cards.RATINGS}]
    if not ids:
        return
    row = {"at": now, "turn": str(turn_id or "")[:40], "buttons": [], "plain": 1, "silent": True, "notice": ids[:5]}
    with k.store.atomic(wait=recheck.HOOK_WAIT):
        k.store.set_meta(META, [*[r for r in k.store.meta(META) or [] if now - r["at"] < WINDOW], row][-MAX:])


def _unanswered(k, rows):
    """The questions of the silenced deliveries in `rows`, from their notices' own text (a notice since forgotten has none)."""
    out = []
    for r in rows:
        for i in r["notice"]:
            e = k.store.get(i)
            q = e and not e["payload"].get("forgotten") and not e["payload"].get("answer") and last_question(e["payload"].get("text"))
            out += [q[:200]] if q else []
    return out


def line(k, now, room):
    """The one-time nudge for the plain-words misses of the last day, when `room` characters are left; marks them told only when it is shown."""
    miss = lambda r: r["plain"] and not r.get("told") and now - r["at"] < D  # noqa: E731
    if len(HEAD) + 60 >= room or not any(miss(r) for r in k.store.meta(META) or []):
        return None
    with k.store.atomic(wait=recheck.HOOK_WAIT):
        rows = k.store.meta(META) or []
        tools = [t for t in BUTTONS if any(miss(r) and t in r.get("tools", ()) for r in rows)]
        silent = _unanswered(k, [r for r in rows if miss(r) and r.get("silent")])
        for r in rows:
            if miss(r):
                r["told"] = True
        if tools or silent:
            k.store.set_meta(META, rows)
    out = [HEAD + ", ".join(USE[t] for t in tools) + "."] if tools else []
    if silent:
        out.append(SILENT_HEAD + " ".join(f'"{q}"' for q in silent[:3]))
    return " ".join(out)[:max(room, 0)] or None


def week(store, now):
    """7-day counts for the weekly digest: turns that used buttons, and turns that asked a clear question in plain words."""
    rows = [r for r in store.meta(META) or [] if now - r["at"] < 7 * D]
    return {"asked_with_buttons": sum(bool(r["buttons"]) for r in rows), "plain_words": sum(r["plain"] for r in rows)}
