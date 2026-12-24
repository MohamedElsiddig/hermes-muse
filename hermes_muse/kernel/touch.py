"""Keep in touch (F7): scaffold stub, WP4 fills it. `tick` is the tick step (once a day); `items`, `act` and `undo` are the Follow-ups provider
(kernel.followups.SOURCES, interface in its docstring). Switch `keep_in_touch`, default off: with it off nothing here runs or is stored."""


def tick(k, now):
    return 0


def items(k, now):
    return []


def act(k, entity_id, verb, now):
    raise ValueError("this follow-up is not available yet")


def undo(k, entity_id, now):
    raise ValueError("this follow-up is not available yet")
