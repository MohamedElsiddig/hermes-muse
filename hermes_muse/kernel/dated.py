"""Dated items from sources (F9/F10): scaffold stub, WP5 fills it. `tick` is the tick step; `items`, `act` and `undo` are the Follow-ups provider
(kernel.followups.SOURCES, interface in its docstring). Switch `travel` or `renewals`, default off: with it off nothing here runs or is stored."""


# dated.type by the switch that keeps it (design 6); WP5 adds LEADS, the capture check and the reminders.
TYPES = {"travel": ("departure", "check_in_opens", "hotel_check_in", "return"),
         "renewals": ("trial_ends", "renews", "expires")}


def tick(k, now):
    return 0


def items(k, now):
    return []


def act(k, entity_id, verb, now):
    raise ValueError("this follow-up is not available yet")


def undo(k, entity_id, now):
    raise ValueError("this follow-up is not available yet")
