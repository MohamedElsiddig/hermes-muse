"""What a `pre_gateway_dispatch` event is, in Muse's terms. Reads only the event Hermes passes in."""
import hashlib


def webhook_event(event):
    """A webhook delivery Hermes already authorized, as names and text; None for anything else.

    `chat_type == "webhook"` is what Hermes's webhook adapter builds. A relay message carries the user's underlying
    platform and chat type, so a chat never qualifies; internal and media messages stay Hermes's too.
    """
    source = getattr(event, "source", None)
    platform = getattr(getattr(source, "platform", None), "value", None)
    if not (getattr(source, "chat_type", None) == "webhook"
            and (platform == "webhook" or platform == "relay" and source.delivered_via_upstream_relay)):
        return None
    route, text = source.user_id, str(event.text or "").strip()
    if event.internal or event.media_urls or not route or not text:
        return None
    # the route, not the chat id: that one is new for every delivery and encodes it
    route_hash = hashlib.sha256(f"{platform}|{route}".encode()).hexdigest()[:16]
    return {"platform": platform, "route_hash": route_hash, "message_id": event.message_id,
            "title": f"{source.user_name or platform}: {text.splitlines()[0]}", "text": text}
