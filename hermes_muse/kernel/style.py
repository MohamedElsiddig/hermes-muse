"""Style matching (1.0.26, decision D9): how long the user writes and in which script, from their own captured messages.

Computed on the fly from signal excerpts (no text and no counts are stored, so forgetting a signal and reset_learning are
reflected at once). The answer is one sentence for a packet's `context.write_like` or the main session's `[Muse style]`
line, or None when there is too little to go on. Only length and script: no tone, no emoji, and for Latin script no language
claim (English and French look alike). Texts Muse writes in code stay English.
shortcut: the hint is worked out on every call (one query of up to 150 rows), not cached, so forget and reset need no cache key; CJK has no word gaps, so its length is not judged; a tone or language model is not worth it for one hint line.
"""
import re
from collections import Counter
from statistics import median

from . import candidates, intake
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


CLEAN = re.compile(r"\[REDACTED\]|https?://\S+|www\.\S+")


def own_text(raw):
    """The user's own words of one excerpt: no quoted or forwarded blocks (intake's rule), links, redaction marks or code."""
    text = re.sub(r"```.*?(?:```|\Z)", " ", "\n".join(intake._own_blocks(raw)), flags=re.S)
    lines = (ln for ln in CLEAN.sub(" ", text).splitlines() if not ln.startswith(("    ", "\t")) and not ln.rstrip().endswith((";", "{", "}")))
    return "\n".join(lines).strip()


OFF, PAUSE = "style_off", 180 * D  # meta: until when the length part is not matched ("Not quite" on the monthly note: as long as the belief stays hidden; reset_learning clears it)


def facts(k, now):
    """(script part, length kind) of the user's last 30 days of private messages: each a sentence part or None, the kind "short", "long" or None
    (fewer than 10 messages gives (None, None)). The length is read even while it is switched off, so the monthly note can tell the two apart."""
    since = max(now - WINDOW, k.store.meta(candidates.RESET_AT) or 0)
    texts = [t for e in k.store.query("signal", since=now - WINDOW, limit=ROWS)
             if (e["payload"].get("created") or 0) > since and (t := own_text(e["payload"].get("excerpt") or ""))]
    if len(texts) < MIN_MESSAGES:
        return None, None
    votes = Counter()  # each message votes once, for its own main script: a long pasted mail cannot outvote the user
    for t in texts:
        letters = Counter(name for ch in t if (name := script_of(ch)))
        if letters:
            votes[letters.most_common(1)[0][0]] += 1
    total = sum(votes.values())
    ranked = votes.most_common(2)
    top = ranked[0][0] if total and ranked[0][1] >= DOMINANT * total else None
    mixed = len(ranked) > 1 and ranked[1][1] >= SECOND * total
    script = None
    if top and top != "Latin" and not mixed:
        name = "Chinese, Japanese or Korean" if top == "CJK" else top
        script = f"reply in {name} script (they write mostly in {name})"
    words = round(median(len(t.split()) for t in texts))
    length = None
    if votes["CJK"] < SECOND * total:  # CJK has no word gaps, so any real share of it makes the count meaningless
        length = ("short", f"keep it short (they write ~{words} words)") if words < SHORT else \
            ("long", f"fuller answers are fine (they write ~{words} words)") if words > LONG else None
    return script, length


def hint(k, now):
    """The write-like sentence for the user's last 30 days of private messages, or None (fewer than 10, nothing to say)."""
    script, length = facts(k, now)
    parts = [script, length and (k.store.meta(OFF) or 0) <= now and length[1]]
    parts = [x for x in parts if x]
    return f"Write like them: {', '.join(parts)}, unless they ask otherwise." if parts else None


def length_of(k, now):
    """"short" or "long" while the length part is matched (what the monthly note may say), else None."""
    length = facts(k, now)[1]
    return length[0] if length and (k.store.meta(OFF) or 0) <= now else None


def stop_matching(k, now):
    """The user said "Not quite" to the length note: leave length alone for PAUSE (the script part stays)."""
    k.store.set_meta(OFF, now + PAUSE)
