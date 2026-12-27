"""Style matching (1.0.26, decision D9): how long the user writes and in which script, from their own captured messages.

Computed on the fly from signal excerpts (no text and no counts are stored, so forgetting a signal and reset_learning are
reflected at once). The answer is one sentence for a packet's `context.write_like` or the main session's `[Muse style]`
line, or None when there is too little to go on. Only length and script: no tone, no emoji, and for Latin script no language
claim (English and French look alike). Texts Muse writes in code stay English.
shortcut: CJK has no word gaps, so its length is not judged; a tone or language model is not worth it for one hint line.
"""
from statistics import median

from . import candidates
from .common import D

WINDOW, ROWS, MIN_MESSAGES = 30 * D, 150, 10
SHORT, LONG, DOMINANT, SECOND = 12, 40, 0.6, 0.2  # words; shares of the letters
SCRIPTS = {"Arabic": ((0x600, 0x6FF), (0x750, 0x77F), (0x8A0, 0x8FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)),
           "Latin": ((0x41, 0x5A), (0x61, 0x7A), (0xC0, 0x24F), (0x1E00, 0x1EFF)),
           "CJK": ((0x3040, 0x30FF), (0x4E00, 0x9FFF), (0xAC00, 0xD7AF)),
           "Cyrillic": ((0x400, 0x4FF),), "Devanagari": ((0x900, 0x97F),), "Hebrew": ((0x590, 0x5FF),), "Greek": ((0x370, 0x3FF),)}


def script_of(ch):
    o = ord(ch)
    return next((name for name, spans in SCRIPTS.items() if any(a <= o <= b for a, b in spans)), None)


def hint(k, now):
    """The write-like sentence for the user's last 30 days of private messages, or None (fewer than 10, nothing to say)."""
    since = max(now - WINDOW, k.store.meta(candidates.RESET_AT) or 0)
    texts = [t for e in k.store.query("signal", since=now - WINDOW, limit=ROWS)
             if (e["payload"].get("created") or 0) > since and (t := e["payload"].get("excerpt"))]
    if len(texts) < MIN_MESSAGES:
        return None
    letters = {}
    for t in texts:
        for ch in t:
            if name := script_of(ch):
                letters[name] = letters.get(name, 0) + 1
    total = sum(letters.values())
    ranked = sorted(letters.items(), key=lambda kv: -kv[1])
    top = ranked[0][0] if total and ranked[0][1] >= DOMINANT * total else None
    mixed = len(ranked) > 1 and ranked[1][1] >= SECOND * total
    parts = []
    if top and top != "Latin" and not mixed:
        name = "Chinese, Japanese or Korean" if top == "CJK" else top
        parts.append(f"reply in {name} script (they write mostly in {name})")
    words = round(median(len(t.split()) for t in texts))
    if top != "CJK":
        if words < SHORT:
            parts.append(f"keep it short (they write ~{words} words)")
        elif words > LONG:
            parts.append(f"fuller answers are fine (they write ~{words} words)")
    return f"Write like them: {', '.join(parts)}, unless they ask otherwise." if parts else None
