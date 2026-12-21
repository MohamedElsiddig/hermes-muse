"""Interactive `/muse` slash command (design 2.3): rate a recent sent notice from a chat choice prompt.

Thin inbound surface: Hermes passes the command's host kwargs; HostAdapter.command_caller applies the same
private-user rules as caller() and fails closed. The handler reads this profile's Store for up to 5 recent sent
model-category notices (last 7 days), asks the user to pick one and a rating with ctx.ask_choice, and calls the
kernel feedback writer records.feedback. No model turn, no tool call, no direct Store write, no raw-args use.
Registered only where Hermes 0.22.5+ provides both ctx.register_command and ctx.ask_choice; older Hermes skips it.
"""
import logging

from .host.sessions import redact
from .install import migrating
from .kernel import notifier, records

log = logging.getLogger(__name__)
NAME = "muse"
DESCRIPTION = "Rate a recent Muse notice (useful, not useful, stop)."
RECENT = 7 * 86400
SHOWN = 5
TITLE_MAX = 60
RATINGS = (("useful", "Useful"), ("not_useful", "Not useful"), ("stop", "Stop"))
DENIED = "Muse ratings are only available in your private chat."
EMPTY = "No recent Muse notices to rate."
CANCELLED = "Rating cancelled; nothing changed."


def label(e):
    """Short redacted choice label: clipped title (or text, else "Notice") and notice category."""
    p = e["payload"]
    title = " ".join(redact(str(p.get("title") or p.get("text") or "Notice")).split()) or "Notice"
    if len(title) > TITLE_MAX:
        title = title[:TITLE_MAX - 1].rstrip() + "\u2026"
    return f"{title} ({notifier.category(p)})"


def recent(kernel, now):
    """Up to 5 most recent sent notices from the last 7 days whose category is not a code category."""
    out = []
    for e in kernel.store.query("notice", state="sent", since=now - RECENT):
        p = e["payload"]
        if (p.get("sent_at") or e["state_since"] or 0) < now - RECENT:
            continue
        if notifier.category(p) in notifier.CODE_CATEGORIES:
            continue
        out.append(e)
        if len(out) == SHOWN:
            break
    return out


def make_handler(kernel, ctx):
    """Sync command handler `(raw_args, source, session_id, session_key, platform)`: pick a notice, then a rating."""
    def handler(raw_args, source=None, session_id=None, session_key=None, platform=None):
        kind = kernel.adapter.command_caller(source=source, session_id=session_id or "",
                                             session_key=session_key or "", platform=platform or "")
        if kind != "user":
            return DENIED
        marker = migrating(kernel.home)
        if marker and not marker.get("error"):
            return "Muse is installing or upgrading; try again in a minute."
        now = kernel.clock()
        notices = recent(kernel, now)
        if not notices:
            return EMPTY
        picked = ctx.ask_choice("Which recent Muse notice do you want to rate?",
                                [{"value": e["id"], "label": label(e)} for e in notices])
        if picked not in {e["id"] for e in notices}:
            return CANCELLED
        entity = kernel.store.get(picked)
        if entity is None:
            return CANCELLED
        rating = ctx.ask_choice(f"How useful was \"{label(entity)}\"?",
                                [{"value": value, "label": text} for value, text in RATINGS])
        if rating not in notifier.FEEDBACK_VALUES:
            return CANCELLED
        records.feedback(kernel, entity, rating, now=now)
        return f"Recorded {rating.replace('_', ' ')} for \"{label(entity)}\"."
    return handler


def register(ctx, kernel):
    """Register `/muse` when the host provides both register_command and ask_choice; otherwise skip silently."""
    if not (callable(getattr(ctx, "register_command", None)) and callable(getattr(ctx, "ask_choice", None))):
        return False
    ctx.register_command(NAME, make_handler(kernel, ctx), description=DESCRIPTION)
    return True
