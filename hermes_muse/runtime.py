"""Plugin registration: the model surface, the Skill and system prompt section, the hooks, the /muse command, then install/upgrade.

register() only builds objects and registers: Hermes abandons a load that passes its deadline (import +
register), and install waits on profile locks, SQLite writers and the host's cron lock. Install therefore runs
in a background thread after the registrations, and only when this code has not finished installing yet; its
migration marker keeps jobs, the background tick and the tools quiet until it is done. Whether this process's load counted is recorded for launchers and Health.
The model surface (tool schemas and handlers, design 2.6) is `surface.register`; tools and hooks classify
their caller with the same HostAdapter.caller() from host kwargs, never from tool arguments.
"""
import threading
from pathlib import Path

from . import command, surface
from .hooks import Hooks
from .host import HostAdapter
from .install import upgrade
from .host.ui import UI
from .kernel import Kernel
from .kernel.common import preferences
from .ui import Bridge

REQUIRED = ("register_tool", "register_skill", "register_system_prompt_section", "register_hook", "on_unload")


def ingest_on(home):
    """Read once, at load: any handler of pre_gateway_dispatch takes Hermes off its idle relay path for everyone."""
    try:
        return preferences(home)["ingest"]
    except (OSError, ValueError):
        return False


def register(ctx, *, plugin_root):
    if any(not callable(getattr(ctx, name, None)) for name in REQUIRED):
        raise RuntimeError("Hermes Muse needs Hermes 0.22.3+ with prompt sections, plugin skills and unload hooks")
    root = Path(plugin_root).resolve()
    adapter = HostAdapter()
    kernel = Kernel(adapter.home, adapter=adapter)
    hooks = Hooks(kernel, execution=getattr(ctx, "current_cron_execution", None),
                  bridge=Bridge(kernel, UI(ctx, adapter.home)))
    prompt = ((root / "prompts" / "system.md").read_text(encoding="utf-8")
              .replace("{{MUSE_HOME}}", str(adapter.home / "muse")).replace("{{HERMES_HOME}}", str(adapter.home)))
    ctx.register_skill("companion", root / "skills" / "companion" / "SKILL.md",
                       description="Goals, interests, proactive reminders, reflection, Feed and the Muse tool")
    ctx.register_system_prompt_section("hermes-muse.companion", prompt, position="after_memory", max_chars=5000)
    surface.register(ctx, kernel)
    command.register(ctx, kernel)
    ctx.register_hook("pre_llm_call", hooks.pre_turn)
    ctx.register_hook("post_llm_call", hooks.post_turn)
    ctx.register_hook("pre_tool_call", hooks.pre_tool)
    ctx.register_hook("post_tool_call", hooks.post_tool)
    ctx.register_hook("post_api_request", hooks.post_api)
    ctx.register_hook("on_session_end", hooks.turn_end)
    if ingest_on(adapter.home):  # a change of the preference applies at the next plugin or gateway reload
        ctx.register_hook("pre_gateway_dispatch", hooks.pre_dispatch)  # an older Hermes warns and never calls it
    ctx.on_unload(hooks.close)
    adapter.loaded(not getattr(ctx, "_load_abandoned", False))  # set by Hermes when the load passed its deadline
    # not a daemon: a short-lived process (a CLI command loads plugins too) finishes install before it exits,
    # instead of leaving the marker behind and every job silent
    threading.Thread(target=upgrade, args=(adapter, root), name="hermes-muse-install").start()
    return hooks

