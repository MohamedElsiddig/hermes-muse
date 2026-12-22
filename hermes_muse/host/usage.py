"""The provider's own account usage windows (agent.account_usage, public plugin API). A network call."""
from . import Part, tolerant


class Account(Part):
    @tolerant(lambda: None)
    def windows(self, provider, base_url=None):
        """[{label, used_percent, reset_at}] or None when unknown. read_only: never rotates a credential to read."""
        from agent.account_usage import fetch_account_usage
        with self.scope():
            found = fetch_account_usage(provider, base_url=base_url or None, read_only=True)
        if found is None or not found.available:
            return None
        return [{"label": w.label, "used_percent": w.used_percent,
                 "reset_at": w.reset_at and w.reset_at.timestamp()} for w in found.windows]
