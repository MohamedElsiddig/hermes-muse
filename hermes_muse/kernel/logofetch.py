"""Icons of the services Muse has no bundled logo for, asked from each service's own website (host/logos.py) and kept on this device in
muse/logos/<sha256(domain)[:16]>.<ext>. meta.logos = {domain: {at, ok, file, sha, tries}}: a good one is refreshed after 30 days, a
failure is retried after 1, 7, then 30 days. The cache belongs to the domain, a public fact: forgetting a subscription leaves it."""
import hashlib
import re
import time

from .. import logos
from ..content_io import Files, revision
from ..locks import file_lock
from . import subscriptions
from .common import D, preferences

META, FOLDER, PER_TICK, REFRESH, BACKOFF, TICK_BUDGET = "logos", "logos", 3, 30 * D, (D, 7 * D, 30 * D), 25  # TICK_BUDGET: seconds of waiting on the network in one tick
NAME = re.compile(r"[0-9a-f]{16}\.(?:png|jpg|webp|ico)")
TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "ico": "image/x-icon"}


def _due(row, now):
    if not row:
        return True
    return now >= row["at"] + (REFRESH if row["ok"] else BACKOFF[min(row.get("tries", 1), len(BACKOFF)) - 1])


def _write(k, domain, found):
    rel = f"{FOLDER}/{hashlib.sha256(domain.encode()).hexdigest()[:16]}.{found['ext']}"
    with file_lock(k.home / "muse" / "mutations.lock"):
        try:
            before = revision(Files(k.home).read(rel))
        except FileNotFoundError:
            before = "absent"
        Files(k.home).replace(rel, found["data"], before)
    return rel.split("/")[1]


def tick(k, now):
    """Tick step: fetch the icon of up to PER_TICK active subscriptions that have no bundled logo and are due; returns how many were asked."""
    rows = subscriptions.active(k)
    if not rows or not preferences(k.home)["logo_fetch"]:  # invalid preferences raise only when there is something to fetch, as subscriptions.tick does
        return 0
    meta = k.store.meta(META) or {}
    todo = []
    for e in rows:
        d = logos.domain(e["payload"]["name"]) if not logos.slug(e["payload"]["name"]) else None
        if d and d not in todo and _due(meta.get(d), now):
            todo.append(d)
    done, deadline = {}, time.monotonic() + TICK_BUDGET
    for d in todo[:PER_TICK]:
        if time.monotonic() >= deadline:
            break
        found = k.adapter.logos.fetch(d, deadline=deadline)  # no Store transaction is open while the network is waited on
        old = meta.get(d) or {}
        if "data" in found:
            done[d] = {"at": now, "ok": True, "file": _write(k, d, found), "sha": hashlib.sha256(found["data"]).hexdigest()[:16], "tries": 0}
        else:  # an old good icon stays on the page while a refresh fails
            done[d] = {**old, "at": now, "ok": False, "tries": old.get("tries", 0) + 1, "why": found.get("error", "host_error")[:40]}
            if old.get("ok"):
                done[d].update(file=old["file"], sha=old["sha"])
            if found.get("error") in ("unreachable", "host_error"):  # offline, a proxy or a blocked site: the other domains would wait just as long, so try them on a later tick
                break
    if done:
        with k.store.atomic():
            current = k.store.meta(META) or {}
            k.store.set_meta(META, {**current, **done})
    return len(done)


def files(store):
    """{domain: file name} of the icons on this device (a read)."""
    return {d: r["file"] for d, r in (store.meta(META) or {}).items() if r.get("file")}


def file_for(cache, name):
    """The cached icon file for a subscription `name`, or None (a bundled slug is always preferred by the page)."""
    d = logos.domain(name)
    return cache.get(d) if d else None


def read(home, name):
    """(bytes, content type) of a cached icon, or None; `name` is checked against the file-name shape first."""
    if not NAME.fullmatch(name or ""):
        return None
    try:
        return Files(home).read(f"{FOLDER}/{name}"), TYPES[name.rsplit(".", 1)[1]]
    except (FileNotFoundError, OSError):
        return None
