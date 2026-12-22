"""What a `pre_gateway_dispatch` event is, in Muse's terms. Reads the event and the webhook adapter's route table."""
import hashlib


def webhook_event(event, gateway):
    """A webhook delivery Hermes already authorized, as names and text; None for anything else.

    Only the gateway's own webhook platform: a relayed message carries the user's underlying platform and chat type.
    Internal and media messages, and routes with `skills` (their prompt is instructions for an agent turn), stay
    Hermes's, as does a route whose configuration cannot be read.
    """
    source = getattr(event, "source", None)
    platform = getattr(getattr(source, "platform", None), "value", None)
    if not (platform == "webhook" and getattr(source, "chat_type", None) == "webhook"
            and not getattr(source, "delivered_via_upstream_relay", False)):
        return None
    route, text = str(source.user_id or ""), str(event.text or "").strip()
    if event.internal or event.media_urls or not route.startswith("webhook:") or not text:
        return None
    try:  # the adapter Hermes itself asks for this source, and its route table
        config = gateway._adapter_for_source(source)._routes[route[len("webhook:"):]]
        if config.get("skills"):
            return None
    except (AttributeError, KeyError, TypeError):
        return None
    # the route, not the chat id: that one is new for every delivery and encodes it
    route_hash = hashlib.sha256(f"{platform}|{route}".encode()).hexdigest()[:16]
    return {"platform": platform, "route_hash": route_hash, "route_name": source.user_name, "message_id": event.message_id,
            "title": f"{source.user_name or platform}: {text.splitlines()[0]}", "text": text}
