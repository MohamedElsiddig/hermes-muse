"""Brand logos for subscription names: `data/logos.json` (Simple Icons 16.42.0, CC0) and the one matcher that turns a name into a bundled
slug, or into the service's own domain (`data/domains.json`, for the icon Muse may fetch from that site). Presentation only: a name
with no match is a letter tile."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).with_name("data") / "logos.json"
DOMAINS = PATH.with_name("domains.json")
MIN_PREFIX = 4  # shorter keys match a whole name only, so "Xbox" is not X
MIN_INSIDE = 6  # shortcut: a key is found inside a longer word only from this length ("Duplex" is not plex), a table of names is the check; upgrade if a real miss shows up


@lru_cache(maxsize=1)
def data():
    return json.loads(PATH.read_text("utf-8"))


def _fold(text):
    text = unicodedata.normalize("NFD", str(text or "").lower().replace("+", "plus").replace("&", "and"))
    return "".join(c for c in text if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _slugs():
    return {**data()["aliases"], **{k: k for k in data()["icons"]}}


@lru_cache(maxsize=1)
def _domains():
    return json.loads(DOMAINS.read_text("utf-8"))["domains"]


def _lookup(name, table):
    """The value of `table` for the key that is the whole name; else the longest key of 4+ characters that is a whole word of it, starts
    the name, or (6+ characters) sits inside one word of it, so "Apple iCloud" is icloud, not apple."""
    folded = _fold(name)
    n = re.sub(r"[^a-z0-9]", "", folded)
    if n in table:
        return table[n]
    words = re.findall(r"[a-z0-9]+", folded)
    keys = [key for key in table if len(key) >= MIN_PREFIX
            and (n.startswith(key) or key in words or len(key) >= MIN_INSIDE and any(key in w for w in words))]
    return table[max(keys, key=len)] if keys else None


def slug(name):
    """The bundled slug for `name`, or None."""
    return _lookup(name, _slugs())


def domain(name):
    """The service's own domain for `name` (data/domains.json), or None."""
    return _lookup(name, _domains())
