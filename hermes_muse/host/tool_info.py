"""What Hermes can prove about a tool being read-only: a trusted MCP server's `readOnlyHint`. Hermes keeps it in
private module state, so every step is looked up at run time; anything absent or odd means "not proven"."""
import importlib

from . import Part, tolerant


def mcp_parts():
    """(provenance store, name builder, Hermes's own trusted-read-only test); raises on a Hermes without them."""
    return (importlib.import_module("tools.mcp.models")._store,
            importlib.import_module("tools.mcp.schema").mcp_prefixed_tool_name,
            importlib.import_module("tools.mcp.policy")._tool_is_read_only)


class ToolInfo(Part):
    @tolerant(lambda: False)
    def read_only(self, name):
        if not str(name).startswith("mcp__"):
            return False
        store, prefixed, trusted_read_only = mcp_parts()
        with self.scope():
            with store.lock:
                server = store.tool_server_names.get(name)
                raw = [tool for hints in store.tool_read_only_hints.values() for tool in hints]
            # the hint is keyed by the server's own tool name; the registered name is derived from it
            return bool(server) and any(prefixed(server, tool) == name and trusted_read_only(server, tool) is True
                                        for tool in raw)

    @tolerant(None)
    def toolset(self, name):
        """The toolset Hermes registered `name` in, or None when it is not registered or cannot be read (fail closed)."""
        registry = importlib.import_module("tools.registry").registry
        with self.scope():
            found = registry.get_toolset_for_tool(str(name))
        return found if isinstance(found, str) else None

    @tolerant(lambda: False)
    def available(self, name):
        """Whether `name` is a tool this profile can call now (registered, and its own check passes); False when unknown."""
        registry = importlib.import_module("tools.registry").registry
        with self.scope():
            return bool(registry.get_definitions({str(name)}, quiet=True))
