"""Hermes dashboard host calls: serving profile, profile listing and selection, request token. Read-only."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from . import PLUGIN

# GET /models single flight per profile home: a request that times out, or arrives while a build runs, joins it.
_flights = {}
_flights_lock = threading.Lock()
_STALE = 60.0  # a build older than this is presumed hung; the next request starts a fresh one


class Unavailable(LookupError):
    """The selected profile is unknown, or Muse is not installed and enabled there."""


def selection_enabled(home):
    # PM's public selection reader neither seeds backups nor mutates process globals; load_config does.
    from pm.plugins_state import read_home_selection
    selection = (read_home_selection(home) or {}).get("plugins", {})
    return PLUGIN in selection.get("enabled", []) and PLUGIN not in selection.get("disabled", [])


def version(home):
    from hermes_cli.plugins import parse_manifest_file
    path = Path(home) / "plugins" / PLUGIN
    manifest = parse_manifest_file(path / "plugin.yaml", path, "user", "") if (path / "plugin.yaml").is_file() else None
    return manifest.version if manifest else None


def resolve(name):
    from hermes_cli.profiles import get_profile_dir, list_profile_names, normalize_profile_name
    from hermes_constants import get_default_hermes_root, get_hermes_home
    if not isinstance(name, str) or normalize_profile_name(name) != name or name not in list_profile_names():
        raise Unavailable("Select a registered profile on this Hermes host")
    home = get_profile_dir(name).resolve()
    if name == "default" and home != get_default_hermes_root(home=get_hermes_home()).resolve():
        raise Unavailable("Default root resolution changed")
    return home


def state(name):
    home = resolve(name)
    installed = version(home)
    return {"name": name, "installed": installed is not None, "enabled": bool(installed and selection_enabled(home)),
            "version": installed, "managed_by": "Hermes", "read_only": True,
            "initialized": (home / "muse" / "state-v2.db").is_file()}


def profiles():
    from hermes_cli.profiles import list_profile_names
    return {"profiles": [state(name) for name in list_profile_names()],
            "host_scope": "This Hermes instance only; select a profile before viewing its content"}


def home_for(selected_profile=None):
    """Profile home whose Muse content the dashboard may show; raises Unavailable otherwise."""
    if selected_profile is not None:
        if not state(selected_profile)["enabled"]:
            raise Unavailable("Muse is not installed and enabled in this profile")
        return resolve(selected_profile)
    from hermes_constants import get_hermes_home
    home = Path(get_hermes_home())
    if not selection_enabled(home) or version(home) is None:
        raise Unavailable("Muse is not installed and enabled in this profile")
    return home


def require_token(request):
    from hermes_cli.web_server import _require_token  # private: probe `symbols` reports when it moves
    _require_token(request)


def _picker_payload():
    from hermes_cli.inventory import build_models_payload, load_picker_context
    # cache only: no live probe, no pricing/usage, so nothing is written to config.yaml
    return build_models_payload(load_picker_context(), for_picker=True, non_blocking_catalogs=True,
                                probe_custom_providers=False, probe_current_custom_provider=False)


def _model_id(value):
    # same rule as the background_model preference (common.check_preferences)
    return isinstance(value, str) and 0 < len(value) <= 200 and value.isprintable() and not any(c.isspace() for c in value)


def model_options(home, budget=10.0):
    """Providers this profile is signed in to and their cached models, for the Hermes profile scope of the caller.

    Returns {"providers": [{id, label, current, models, total}], "main": {provider, model}}. Only those named fields
    leave: Hermes rows can also carry key_env, api_url, usage and e-mails. Raises on failure or when over budget.
    One build per home at a time (a cold first build takes seconds); it runs in a daemon thread, so an abandoned
    build never holds up process exit."""
    import contextvars
    key = str(home)
    with _flights_lock:
        flight = _flights.get(key)
        if flight is None or time.monotonic() - flight["at"] > _STALE:
            flight = _flights[key] = {"done": threading.Event(), "at": time.monotonic()}
            scope = contextvars.copy_context()  # the request's profile scope (home and secrets) reaches the worker

            def build(flight=flight):
                try:
                    flight["payload"] = scope.run(_picker_payload)
                except Exception as exc:  # handed to every waiter
                    flight["error"] = exc
                except BaseException as exc:  # SystemExit and the like: still an unavailable list, never a 500
                    flight["error"] = RuntimeError(f"Hermes model list stopped: {type(exc).__name__}")
                finally:
                    with _flights_lock:
                        if _flights.get(key) is flight:  # a late, replaced build never removes its replacement
                            del _flights[key]  # the next request builds afresh from the warmed caches
                    flight["done"].set()
            try:
                threading.Thread(target=build, name="muse-model-options", daemon=True).start()
            except BaseException:
                del _flights[key]  # no thread: nobody may join this flight
                raise
    if not flight["done"].wait(budget):
        raise TimeoutError(f"Hermes model list took over {budget:g}s")
    if "error" in flight:
        raise flight["error"]
    payload = flight["payload"]
    providers, slugs = [], set()
    for row in payload.get("providers") or []:
        slug = str(row.get("slug") or "").strip()
        if not slug or slug in slugs:  # the select needs one option per provider id
            continue
        slugs.add(slug)
        # shortcut: models capped at 1000 per provider, raise if a provider lists more
        models = [m for m in row.get("models") or [] if _model_id(m)][:1000]
        total = row.get("total_models")
        providers.append({"id": slug, "label": str(row.get("name") or slug), "current": bool(row.get("is_current")),
                          "models": models, "total": total if type(total) is int else len(models)})
    return {"providers": providers,
            "main": {"provider": str(payload.get("provider") or ""), "model": str(payload.get("model") or "")}}
