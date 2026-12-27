"""The provider's own account usage windows (agent.account_usage, public plugin API). A network call."""
from . import Part, tolerant


class Account(Part):
    @tolerant(lambda: {"error": "host_error"})
    def windows(self, provider, base_url=None):
        """{"windows": [{label, used_percent, reset_at}]}, {"unsupported": True} when Hermes has no usage source for
        this provider (not a failure), or {"error": <short cause>}. read_only: never rotates a credential to read."""
        from agent.account_usage import fetch_account_usage
        from agent.account_usage_cache import has_account_usage
        if not has_account_usage(provider):
            return {"unsupported": True}
        errors = []
        with self.scope():
            found = fetch_account_usage(provider, base_url=base_url or None, read_only=True, on_error=errors.append)
        if errors:
            return {"error": type(errors[0]).__name__}  # the class only: a message can carry a credential
        if found is None:
            return {"error": "no_credential"}
        if found.unavailable_reason or not found.windows:
            return {"error": "no_windows"}
        return {"windows": [{"label": w.label, "used_percent": w.used_percent,
                             "reset_at": w.reset_at and w.reset_at.timestamp()} for w in found.windows]}
