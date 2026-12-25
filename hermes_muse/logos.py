"""Brand logos for subscription names: `data/logos.json` (Simple Icons 16.41.0, CC0; nothing is fetched at run time) and the one matcher
that turns a name into a bundled slug. Presentation only: a name with no match is a letter tile."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).with_name("data") / "logos.json"
MIN_PREFIX = 4  # shorter keys match a whole name only, so "Xbox" is not X


@lru_cache(maxsize=1)
def data():
    return json.loads(PATH.read_text("utf-8"))


def slug(name):
    """The bundled slug for `name`, or None: exact slug, then alias, then the longest slug or alias of 4+ characters the name starts with."""
    n = unicodedata.normalize("NFD", str(name or "").lower().replace("+", "plus").replace("&", "and"))
    n = re.sub(r"[^a-z0-9]", "", "".join(c for c in n if not unicodedata.combining(c)))
    icons, aliases = data()["icons"], data()["aliases"]
    hit = lambda key: key if key in icons else aliases.get(key)  # noqa: E731
    if hit(n):
        return hit(n)
    keys = [key for key in (*icons, *aliases) if len(key) >= MIN_PREFIX and n.startswith(key)]
    return hit(max(keys, key=len)) if keys else None
