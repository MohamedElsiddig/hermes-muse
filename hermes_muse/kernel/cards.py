"""The buttons of one delivered notice card (K13-T22): what it offers now and what a press does.

Every press goes through an existing writer (records.feedback, commitments.close, suggestions) and there is no state
of its own. Authority comes from the conversation the card was posted into, judged by the host adapter, never from
what the button sends. A forged, replayed or stale press writes nothing.
"""
import time

from ..content_io import DomainError
from ..host.sessions import clean
from . import commitments, deck, followups, goals, meetings, notifier, offers, promises, records, reviews, subscriptions, suggestions
from .store import keys

NOTE_MAX = 2000
RATINGS = (("useful", "Useful"), ("not_useful", "Not useful"), ("stop", "Stop"))
COMMITMENT = (("done", "Done"), ("dropped", "Drop"))
SUGGESTION = (("accept", "Yes"), ("dismiss", "No"))
DONE = {"done": "done", "dropped": "dropped", "accept": "accepted", "dismiss": "dismissed"}
# open loop and annual date buttons: their ids differ from the rating ids, or a press would rate the notice instead
# action: (code topic, subject kind, open states, value for records.feedback, state it ends in, label)
SUBJECT_BUTTONS = {"loop_done": (notifier.LOOP_TOPIC, "open_loop", ("open", "snoozed"), "useful", "resolved", "Done"),
                   "loop_drop": (notifier.LOOP_TOPIC, "open_loop", ("open", "snoozed"), "stop", "dropped", "Drop"),
                   "date_stop": (notifier.DATES_TOPIC, "annual_date", ("active",), "stop", "removed", "Stop")}


class Refused(ValueError):
    """The press changes nothing; the message says why."""


def _notice(store, card):
    e = store.get(keys.notice_of_card(card))
    return e if e and e["kind"] == "notice" and not e["payload"].get("forgotten") else None


def _forgotten(store, card):
    """A forgotten notice's card says so, so Desktop takes down the text it kept from the post."""
    e = store.get(keys.notice_of_card(card))
    if not e or e["kind"] != "notice" or not e["payload"].get("forgotten"):
        return None
    return {"id": keys.card_id(e["id"]), "status": e["state"], "kind": e["payload"].get("kind"), "forgotten": True,
            "text": "", "recommendation": "", "answer": "", "rating": None, "actions": [],
            "note": "This notice was forgotten."}


def _subject(store, p, topic, kind):
    """The commitment or suggestion a code notice is about, from its own evidence; only code writes these topics."""
    if p.get("topic") != topic:
        return None
    ref = next((r for r in p.get("evidence") or () if str(r).startswith(kind + ":")), None)
    e = store.get(str(ref).split(":", 1)[1]) if ref else None
    return e if e and e["kind"] == kind else None


def _blocked(store, adapter, e):
    """Why this card may not be acted on, as (exception type, message); None when it may."""
    chat = e["payload"].get("ui_chat")
    if not chat or adapter.command_caller(session_id=chat) != "user":
        return PermissionError, "Buttons work only on a card in your private Bot Chat."
    if e["state"] != "sent":
        if e["state"] in ("sending", "unknown"):
            return Refused, "Delivery is not confirmed yet."
        return Refused, f"This notice is {e['state']}."
    if notifier.replaced(store, e):
        return Refused, "A newer update replaced this notice."
    return None


def _needs_price(suggestion):
    """A subscription found in mail without a price: there is nothing to say yes to until the user gives it in chat."""
    p = suggestion["payload"]
    return p.get("source") == "email" and p.get("amount_minor") is None


def _offered(store, p):
    """The request bodies the card's buttons send, with their labels."""
    if p.get("price_change"):  # its own two buttons (the answer body is a choice, like a question's), none once answered
        return [{"label": x, "body": {"choice": x}} for x in (_rule_price(store, p, "", 0) or (0, 0, []))[2]]
    out = []
    if p.get("kind") == "ask" and not p.get("answer"):
        out += [{"label": str(o), "body": {"choice": str(o)}} for o in p.get("options") or () if str(o)]
    suggestion = _subject(store, p, notifier.COMMITMENT_SUGGESTION_TOPIC, "suggestion") or \
        _subject(store, p, notifier.RESEARCH_TOPIC, "suggestion") or _subject(store, p, notifier.SUBSCRIPTIONS_TOPIC, "suggestion")
    commitment = _subject(store, p, notifier.COMMITMENT_TOPIC, "commitment")
    actions = []
    if suggestion and suggestion["state"] == "pending":
        actions = SUGGESTION[1:] if _needs_price(suggestion) else SUGGESTION
    elif commitment and commitment["state"] == "open":
        actions = COMMITMENT
    elif notifier.category(p) not in notifier.CODE_CATEGORIES and not p.get("feedback") and not _no_ratings(p):
        actions = RATINGS
    else:
        actions = tuple((a, b[5]) for a, b in SUBJECT_BUTTONS.items()
                        if (row := _subject(store, p, b[0], b[1])) and row["state"] in b[2])
    return out + [{"label": label, "body": {"action": action}} for action, label in actions]


def asks(store, p):
    """The labels of the buttons a notice offers besides ratings: what it waits for the user to answer."""
    return [o["label"] for o in _offered(store, p) if o["body"].get("action") not in dict(RATINGS)]


def _no_ratings(p):
    """A goal or assignment question, or a deadline or runway nudge, is answered, not rated (1.0.37)."""
    return bool(p.get("kind") == "ask" and (p.get("goal_id") or p.get("assignment_id")) or p.get("deadline_fire") or p.get("runway"))


# -- tap labels for a text delivery (1.0.37) -------------------------------------------------------------
# One table: a rule picks a notice, gives its (at most 3, each at most 40 characters) labels, and HANDLERS says what a tap on each does.
# A handler is (call, then): `call(k, e, row, label, now)` writes through the existing writer and returns what it recorded (the tap is
# the user's own choice in their own turn, as for a rating), or None when only the model can do it (it needs the user's words or evidence);
# `then` tells the model which call that is. Asks never mix with ratings.
ASK_TOOL_CHOICES, ASK_TOOL_LABEL = (2, 3), 40  # hermes-hq-push's ask_to_act: two or three choices of at most 40 characters
SNOOZE = 3600


def _evidence_row(store, p, kind):
    """The row of `kind` a notice's evidence names by its id (subscriptions and meetings), else None."""
    for ref in p.get("evidence") or ():
        row = store.get(str(ref))
        if row and row["kind"] == kind and not row["payload"].get("forgotten"):
            return row
    return None


def _goal_row(store, p):
    row = store.get(f"goal:{p['goal_id']}") if p.get("goal_id") else None
    return row if row and row["kind"] == "goal" and row["state"] in goals.OPEN else None


def _rule_offers(store, p, key, now):
    if not p.get("offer_items") or p.get("learned"):
        return None
    live, taken = offers.live(p, now), {t["label"] for t in p.get("taken") or ()}
    return "offers", None, [i["label"] for i in p["offer_items"] if i["label"] not in taken and (i["do"] in offers.ANSWERS or i in live)]


def _rule_price(store, p, key, now):
    """A price a mail showed for a tracked subscription (1.0.41): Update it writes the mail's amount, Keep mine nothing; once answered, no card."""
    c = p.get("price_change")
    row = store.get(c["sub"]) if c and not c.get("answer") else None
    return ("price", row, list(subscriptions.PRICE_LABELS)) if row and row["kind"] == "subscription" and row["state"] == "active" else None


def _rule_subscription(store, p, key, now):
    row = _evidence_row(store, p, "subscription") if p.get("topic") == notifier.SUBSCRIPTIONS_TOPIC and p.get("kind") != "ask" and not p.get("price_change") else None
    return ("subscription", row, ["Keep it", "I cancelled it", "Pause it"]) if row and row["state"] == "active" else None


def _rule_meeting(store, p, key, now):
    row = _evidence_row(store, p, "meeting") if p.get("topic") == notifier.MEETING_TOPIC and p.get("meeting") == "prep" else None
    return ("meeting", row, ["Keep prepping these", "Not important"]) if row else None


def _rule_date(store, p, key, now):
    row = _subject(store, p, notifier.DATES_TOPIC, "annual_date")
    return ("date", row, ["Keep", "Stop"]) if row and row["state"] == "active" else None


def _rule_loop(store, p, key, now):
    row = _subject(store, p, notifier.LOOP_TOPIC, "open_loop")
    return ("loop", row, ["Done", "Drop"]) if row and row["state"] in ("open", "snoozed") else None


def _rule_commitment(store, p, key, now):  # four choices on a card (Done, two snoozes, Drop) become three here
    row = _subject(store, p, notifier.COMMITMENT_TOPIC, "commitment")
    return ("commitment", row, ["Done", "Snooze 1 hour", "Drop"]) if row and row["state"] == "open" else None


def _rule_goal(store, p, key, now):
    row = _goal_row(store, p)
    if not row or p.get("answer") or p.get("assignment_id"):
        return None
    if p.get("runway"):  # the goal nudge from the deadline detector; it also carries `deadline_fire`, so it comes first
        return "runway", row, ["On track", "Need help"]
    if p.get("topic") == notifier.FADE_TOPIC:
        return "fade", row, ["Still on it", "Done", "Cancel it"]
    if p.get("topic") == notifier.DONE_TOPIC or ":maint-complete:" in key:
        return "done", row, ["Yes, it's done", "Not yet"]
    if ":deadline:" in key or p.get("deadline_fire"):
        return "deadline", row, ["Done", "Move the deadline", "Cancel it"]
    return None


def _rule_assignment(store, p, key, now):
    row = _goal_row(store, p)
    held = key.rsplit(":", 2)[-2:-1] in (["failed"], ["stalled"])
    return ("assignment", row, ["Retry", "Give up"]) if row and held and p.get("kind") == "ask" and not p.get("answer") and p.get("assignment_id") else None


def _rule_research(store, p, key, now):
    ref = next((str(r) for r in p.get("evidence") or () if str(r).startswith("research:")), "")
    row = store.get(f"goal:{ref.split(':')[1]}") if p.get("topic") == notifier.RESEARCH_TOPIC and ref else None
    return ("research", row, ["Keep them coming", "Stop the briefs"]) if row and row["state"] in goals.OPEN else None


def _rule_deck(store, p, key, now):
    card = p.get("card")
    if not card or card.get("hidden") or card.get("started") or card.get("edited") or "to" not in card.get("draft", {"to": 1}):
        return None
    return ("draft", None, ["Send", "Edit", "Don't send"]) if "draft" in card else ("start", None, ["Start", "Hide"])


def _rule_decision(store, p, key, now):  # the decision review's "Still right?": the row is the Follow-ups ref, there is no entity
    ref = next((str(r) for r in p.get("evidence") or () if str(r).startswith("decision:")), "")
    saved = ((store.meta(reviews.META, {}) or {}).get(reviews.SUB) or {}).get(ref.partition(":")[2]) or {}
    if p.get("topic") != notifier.LOOP_TOPIC or not ref or saved.get("done_at") or saved.get("stopped") or (saved.get("snooze_until") or 0) > now:
        return None
    return "decision", {"id": ref}, ["Still right", "Revisit it", "Stop asking"]


def _rule_dated(store, p, key, now):  # a trip or renewal found in mail; dated.act offers done and drop only
    row = _evidence_row(store, p, "dated") if p.get("topic") == notifier.DATES_TOPIC and p.get("kind") != "ask" else None
    return ("dated", row, ["Handled", "Not relevant"]) if row and row["state"] == "upcoming" and not row["payload"].get("handled") else None


ROUTINES_MAX = 3  # more routine rows than one tap card holds stay in the numbered Follow-ups list


def _routine_label(p):
    """"Make "Pay rent" monthly" for a repeat offer, "Use 08:00 for date-only" for an hour offer; the reminder's words are cut to fit 40 characters."""
    if "hour" in p:
        return f"Use {p['hour']:02d}:00 for date-only"
    every = p["repeat"]["every"]
    word = "monthly" if every == "month" else "weekly" if every == "week" else f"every {p['repeat']['n']} days"
    what = " ".join(str(p.get("what") or "").split())
    room = ASK_TOOL_LABEL - len(f'Make "" {word}')
    return f'Make "{what if len(what) <= room else what[:room - 1] + chr(0x2026)}" {word}'


def _rule_routines(store, p, key, now):
    """The routine offers (suggestions of kind routine) a Briefing lists in its numbered Follow-ups, as taps: one label per row (and Not now when
    there is room), at most ROUTINES_MAX rows; {label: row} is the subject."""
    rows = [r for ref in p.get("followups") or () if (r := store.get(str(ref))) and r["kind"] == "suggestion" and r["state"] == "pending"
            and r["payload"].get("kind") == "routine" and not r["payload"].get("forgotten")]
    labels = {_routine_label(r["payload"]): r for r in rows}
    return ("routines", labels, [*labels, "Not now"]) if rows and len(rows) <= ROUTINES_MAX and len(labels) == len(rows) else None


def _rule_promise(store, p, key, now):  # the assistant's own promise coming back; the row is the meta promise, there is no entity
    ref = p.get("promise_id") if p.get("topic") == notifier.PROMISE_TOPIC else None
    return ("promise", {"id": ref}, ["Do it now", "Drop"]) if ref and promises.open_row(store, ref, now) else None


RULES = (_rule_price, _rule_offers, _rule_subscription, _rule_meeting, _rule_date, _rule_loop, _rule_commitment, _rule_goal, _rule_assignment, _rule_research,
         _rule_deck, _rule_decision, _rule_dated, _rule_routines, _rule_promise)


def taps(store, p, key="", now=None, k=None):
    """(handler group, subject row, labels) of a notice's tap card, else None: 2 or 3 labels, each short enough for ask_to_act. A question
    with its own options is not here (its options are its choices, see `asks`)."""
    now = time.time() if now is None else now
    if p.get("kind") == "ask" and p.get("options"):
        return None
    for rule in RULES:
        found = rule(store, p, key, now)
        if found and found[0] == "decision" and k is not None and not reviews.askable(k, found[1]["id"], now):
            return None  # the entry is gone or the switch is off: a stale card never shows a dead button
        labels = found[2][:ASK_TOOL_CHOICES[1]] if found else []  # an offers card of three plus Not now keeps the first three
        if len(labels) >= ASK_TOOL_CHOICES[0] and all(len(x) <= ASK_TOOL_LABEL for x in labels):
            return found[0], found[1], labels
    return None


# What a tap does. `call` returns what it recorded; the question's own tap is its answer, so a question is marked answered first.
def _answered(k, e, label, now):
    if e["payload"].get("kind") == "ask" and not e["payload"].get("answer"):
        records.feedback(k, e, "answered", now=now, choice=label)


def _nothing(k, e, row, label, now):
    return "nothing to change"


def _offer(k, e, row, label, now):
    return f"the answer {label!r}, and its reminder if it was one" if records.feedback(k, e, "answered", now=now, choice=label)["result"] != "unchanged" else None


def _rate(value, said):
    return lambda k, e, row, label, now: records.feedback(k, row, value, now=now) and said


def _sub(state):
    return lambda k, e, row, label, now: subscriptions.set_state(k, row["id"], state, now) and f"the subscription is now {state}"


def _price(k, e, row, label, now):
    done = subscriptions.answer_price(k, e["id"], label, now)
    return None if done == "unchanged" else "the subscription now has the email's price" if label == subscriptions.PRICE_LABELS[0] else "the tracked price stays"


def _commit(state):
    return lambda k, e, row, label, now: commitments.close(k, row["id"], state, now) and f"the reminder is {state}"


def _snooze(k, e, row, label, now):
    commitments.update(k, row["id"], due_at=now + SNOOZE, timed=True, now=now)
    return "the reminder moved one hour later"


def _goal(changes, said, *, evidence=False):
    def call(k, e, row, label, now):
        change = {**changes, **({"evidence": (e["payload"].get("sources") or [""])[0]} if evidence else {})}
        if evidence and not str(change["evidence"]).strip():
            return None  # the question carried no evidence: the model asks the user for one
        goals.update(k, row["natural_key"], change, by="user", now=now, only_from=goals.OPEN)  # first: a refusal leaves the question open
        _answered(k, e, label, now)
        return said
    return call


def _not_yet(k, e, row, label, now):
    _answered(k, e, label, now)
    return "the question is answered, the goal stays open"


def _followup(verb, said):
    """A tap that is a Follow-ups verb (`followups.act`, the writer a numbered reply uses): a decision review, a trip or renewal, a routine offer."""
    def call(k, e, row, label, now):
        followups.act(k, row["id"], verb, now)
        return said
    return call


def _promise(value):
    return lambda k, e, row, label, now: promises.respond(k, row["id"], value, now)["note"]


def _start(k, e, row, label, now):
    got = deck.start(k, e["id"], now)
    return f"Start is taken. Now only prepare this, send and change nothing: {got['prompt']} ({got['policy']})"


def _hide(k, e, row, label, now):
    deck.hide(k, e["id"], now)
    return "the card is hidden"


# `then` is formatted with the notice id {id}, the subject row {row} and the goal {goal}
ANSWER = "First muse_manage feedback kind=notice id={id} value=answered choice=<the label>. "
EVIDENCE = "Ask them for one checkable piece of evidence, then "
HANDLERS = {
    "offers": {"*": (_offer, "feedback kind=notice id={id} value=answered choice=<the label>")},
    "subscription": {"Keep it": (_nothing, "write nothing"),
                     "I cancelled it": (_sub("cancelled"), "subscription_update id={row} state=cancelled"),
                     "Pause it": (_sub("paused"), "subscription_update id={row} state=paused")},
    "price": {"Update it": (_price, "ask the user to say the new price in their own words (the notice shows it), then subscription_update id={row} amount=<their price>"),
              "Keep mine": (_price, "write nothing")},
    "meeting": {"Keep prepping these": (_rate("useful", "meetings of this kind keep being prepared"), "feedback kind=meeting id={row} value=useful"),
                "Not important": (_rate("stop", "meetings of this kind are no longer prepared"), "feedback kind=meeting id={row} value=stop")},
    "date": {"Keep": (_nothing, "write nothing"), "Stop": (_rate("stop", "the date is removed"), "feedback kind=annual_date id={row} value=stop")},
    "loop": {"Done": (_rate("useful", "the open loop is done"), "feedback kind=open_loop id={row} value=useful (never commitment_update)"),
             "Drop": (_rate("stop", "the open loop is dropped"), "feedback kind=open_loop id={row} value=stop (never commitment_update)")},
    "commitment": {"Done": (_commit("done"), "commitment_update id={row} state=done"),
                   "Snooze 1 hour": (_snooze, "commitment_update id={row} due_at=<one hour from now, local time>"),
                   "Drop": (_commit("dropped"), "commitment_update id={row} state=dropped")},
    "fade": {"Still on it": (_goal({"status": "active", "progress_note": "Still on it (tapped)"}, "the goal stays open"),
                             ANSWER + "goal_update id={goal} status=active progress_note=<their words>"),
             "Done": (None, ANSWER + EVIDENCE + "goal_update id={goal} status=done evidence=<it>"),
             "Cancel it": (_goal({"status": "cancelled"}, "the goal is cancelled"), ANSWER + "goal_update id={goal} status=cancelled")},
    "deadline": {"Done": (None, ANSWER + EVIDENCE + "goal_update id={goal} status=done evidence=<it>"),
                 "Move the deadline": (None, ANSWER + "ask for the date, then goal_update id={goal} deadline=<date>"),
                 "Cancel it": (_goal({"status": "cancelled"}, "the goal is cancelled"), ANSWER + "goal_update id={goal} status=cancelled")},
    "runway": {"On track": (_nothing, "write nothing"),
               "Need help": (None, "read(kind=goal id={goal}), then offer ONE read-only check or draft and write nothing until they pick it")},
    "done": {"Yes, it's done": (_goal({"status": "done"}, "the goal is done", evidence=True),
                                ANSWER + "goal_update id={goal} status=done with the evidence in the notice (read(kind=notice id={id}))"),
             "Not yet": (_not_yet, ANSWER.rstrip())},
    "assignment": {"Retry": (None, ANSWER + "relaunch with the rule's run template, then assignment_record"),
                   "Give up": (_goal({"status": "cancelled"}, "the goal is cancelled"), ANSWER + "goal_update id={goal} status=cancelled")},
    "research": {"Keep them coming": (_nothing, "write nothing"),
                 "Stop the briefs": (_goal({"research": None}, "the weekly briefs are stopped"), "goal_update id={goal} research=null")},
    "decision": {"Still right": (_followup("done", "the decision stands and is not asked again"), "feedback kind=review id={row} value=useful"),
                 "Revisit it": (_followup("snooze", "the decision comes back for review in 30 days"), "feedback kind=review id={row} value=not_useful"),
                 "Stop asking": (_followup("drop", "the decision is not asked about again"), "feedback kind=review id={row} value=stop")},
    "dated": {"Handled": (_followup("done", "the item is marked handled"), "feedback kind=dated id={row} value=useful"),
              "Not relevant": (_followup("drop", "the item is dropped"), "feedback kind=dated id={row} value=stop")},
    "routines": {"Not now": (_nothing, "write nothing"),
                 "*": (_followup("done", "the routine is accepted"), "feedback kind=suggestion id={row} value=useful")},
    "promise": {"Do it now": (_promise("useful"), "feedback kind=promise id={row} value=useful, then do what you promised, read-only or as a draft"),
                "Drop": (_promise("stop"), "feedback kind=promise id={row} value=stop")},
    "start": {"Start": (_start, "feedback kind=notice id={id} value=start, then only prepare what it returns"),
              "Hide": (_hide, "feedback kind=notice id={id} value=hide")},
}


def _subject_of(found, label):
    """The row a label of this tap card is about: one row, or (routines) the row of that label."""
    return found[1].get(label) if found[0] == "routines" else found[1]


def _then(handler, e, row):
    return handler[1].format(id=e["id"], row=row["id"] if row else "", goal=e["payload"].get("goal_id") or "")


def then_map(store, e, key, now):
    """What each label of this notice's tap card means as a call, for a tap code could not map: "Done: ...; Cancel it: ..." ('' when none)."""
    found = taps(store, e["payload"], key, now)
    group = HANDLERS.get(found[0], {}) if found else {}
    return "; ".join(f"{label}: {_then(group[label] if label in group else group['*'], e, _subject_of(found, label))}"
                     for label in found[2] if label in group or "*" in group) if found else ""


def tap(k, e, key, label, now):
    """What a tap on `label` of notice `e` does: ("recorded", what) when code wrote it through the existing writer, ("model", the call to make)
    when only the model can (it needs the user's words or evidence), else None (not one of this card's labels). A writer that refuses says so."""
    found = taps(k.store, e["payload"], key, now, k)
    handler = found and label in found[2] and HANDLERS.get(found[0], {}).get(label, HANDLERS.get(found[0], {}).get("*"))
    if not handler:
        return None
    row = _subject_of(found, label)
    then = _then(handler, e, row)
    if handler[0] is None:
        return "model", then
    try:
        said = handler[0](k, e, row, label, now)
    except (ValueError, KeyError, PermissionError) as exc:
        return "refused", str(exc)
    return ("recorded", said) if said else ("model", then)


def chat_choices(store, p, key="", now=None, k=None):
    """The labels to show as `Choices:` in a text delivery: the tap table's, else the notice's asks when they fit a tap card (2-3, each short);
    else none and the model asks in plain words or with clarify, which takes any number."""
    if found := taps(store, p, key, now, k):
        return found[2]
    labels = asks(store, p)
    return labels if len(labels) in ASK_TOOL_CHOICES and all(len(label) <= ASK_TOOL_LABEL for label in labels) else []


def chat_ratings(store, p):
    """`Choices:` for a model-category notice that waits for no answer: the rating labels (what `_offered` draws on a card). A question never gets them, nor does a Start card (it has its own Start/Hide reply)."""
    return [] if p.get("kind") == "ask" or p.get("card") or _no_ratings(p) or asks(store, p) else [o["label"] for o in _offered(store, p)]


def _deck(e, now):
    """Hide while a Start card is ready (a draft card says "Don't send") and Undo for ten minutes after it; Start and Send
    are the user's own chat turn: a press is not a turn, so there is no Send button."""
    state = deck.state(e, now)
    if state == "ready":
        return [{"label": "Don't send" if "draft" in e["payload"]["card"] else "Hide", "body": {"action": "hide"}}]
    if state == "hidden" and now - e["payload"]["card"]["hidden"] <= deck.UNDO:
        return [{"label": "Undo", "body": {"action": "undo"}}]
    return []


def view(store, adapter, card, *, home, now=None):
    """Read-only projection for one card, or None when there is no such notice."""
    e = _notice(store, card)
    if e is None:
        return _forgotten(store, card)
    p = e["payload"]
    blocked = _blocked(store, adapter, e)
    answer = p.get("answer") or {}
    now = time.time() if now is None else now
    return {"id": keys.card_id(e["id"]), "status": e["state"], "kind": p.get("kind"),
            "text": clean(notifier.message([e], home=home)),
            "recommendation": clean(p.get("recommendation")),
            "answer": clean(answer.get("choice") or answer.get("note")),
            "rating": (p.get("feedback") or {}).get("value"),
            "actions": [] if blocked else clean([*offers.buttons(p, now, adapter.now().tzinfo), *_offered(store, p), *_deck(e, now)]),
            "note": blocked[1] if blocked else offers.note(p, now, adapter.now().tzinfo),
            **({"offers": True} if p.get("offer_items") and not blocked else {})}


def press(k, card, *, action=None, choice=None, note=None, now):
    """One button: an `action` id, or an answer (`choice` and/or `note`) to a question. Returns
    {"result": "recorded" | "unchanged", "id"}; raises KeyError, PermissionError, Refused or DomainError."""
    choice, note = str(choice or "").strip(), str(note or "").strip()
    if bool(action) == bool(choice or note):
        raise DomainError("invalid_argument", "send either action, or choice and/or note")
    if len(note) > NOTE_MAX:
        raise DomainError("invalid_argument", f"note must be at most {NOTE_MAX} characters")
    e = _notice(k.store, card)
    if e is None:
        raise KeyError(f"unknown notice card {card!r}")
    done = {"result": "recorded", "id": keys.card_id(e["id"])}
    unchanged = {**done, "result": "unchanged"}
    if action in ("hide", "undo"):  # deck.hide/undo take the lock and check the card's state themselves
        blocked = _blocked(k.store, k.adapter, e)
        if blocked:
            raise blocked[0](blocked[1])
        if not e["payload"].get("card"):
            raise Refused("This card does not offer that.")
        try:
            return done if deck.ACTIONS[action](k, e["id"], now)["result"] != "unchanged" else unchanged
        except ValueError as exc:
            raise Refused(str(exc)) from exc
    if action in SUBJECT_BUTTONS:  # records.feedback takes its own lock and checks the state
        topic, kind, live, value, ended, _ = SUBJECT_BUTTONS[action]
        blocked = _blocked(k.store, k.adapter, e)
        if blocked:
            raise blocked[0](blocked[1])
        subject = _subject(k.store, e["payload"], topic, kind)
        if subject is None:
            raise Refused("This card does not offer that.")
        if subject["state"] == ended:
            return unchanged
        if subject["state"] not in live:
            raise Refused(f"That {kind.replace('_', ' ')} is already {subject['state']}.")
        try:
            records.feedback(k, subject, value, now=now)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        return done
    # The commitment and suggestion writers take their own locks and check the state themselves.
    if action in DONE:
        blocked = _blocked(k.store, k.adapter, e)
        if blocked:
            raise blocked[0](blocked[1])
        p = e["payload"]
        if action in ("done", "dropped"):
            subject = _subject(k.store, p, notifier.COMMITMENT_TOPIC, "commitment")
        else:
            subject = _subject(k.store, p, notifier.COMMITMENT_SUGGESTION_TOPIC, "suggestion") or \
                _subject(k.store, p, notifier.RESEARCH_TOPIC, "suggestion") or _subject(k.store, p, notifier.SUBSCRIPTIONS_TOPIC, "suggestion")
        if subject is None:
            raise Refused("This card does not offer that.")
        if subject["state"] == DONE[action]:
            return unchanged
        if action == "accept" and _needs_price(subject):
            raise Refused("Tell me the price in chat first.")
        if subject["state"] != ("open" if subject["kind"] == "commitment" else "pending"):
            raise Refused(f"That {subject['kind']} is already {subject['state']}.")
        try:
            if subject["kind"] == "commitment":
                commitments.close(k, subject["id"], action, now)
            else:
                records.feedback(k, subject, "useful" if action == "accept" else "not_useful", now=now)
        except ValueError as exc:  # it moved between the check and the write
            raise Refused(str(exc)) from exc
        return done
    with k.store.atomic():
        e = k.store.get(e["id"])
        blocked = _blocked(k.store, k.adapter, e)
        if blocked:
            raise blocked[0](blocked[1])
        p = e["payload"]
        offered = [a["body"] for a in _offered(k.store, p)]
        if action:
            if (p.get("feedback") or {}).get("value") == action:
                return unchanged
            if p.get("feedback"):
                raise Refused("This notice is already rated.")
            if {"action": action} not in offered:
                raise Refused("This card does not offer that.")
            records.feedback(k, e, action, now=now)
            return done
        if choice and not note and p.get("offer_items"):  # a Briefing's or pack's offers: make or move the reminder
            try:
                return done if offers.take(k, e["id"], choice, now) == "recorded" else unchanged
            except ValueError as exc:
                raise Refused(str(exc)) from exc
        if choice and not note and p.get("price_change"):
            if {"choice": choice} not in offered:  # answered, or the subscription is gone
                if (p["price_change"].get("answer")) == choice:
                    return unchanged
                raise Refused("This card does not offer that.")
            try:
                return done if subscriptions.answer_price(k, e["id"], choice, now) != "unchanged" else unchanged
            except (ValueError, KeyError) as exc:
                raise Refused(str(exc)) from exc
        given = p.get("answer")
        if given:
            if (given.get("choice"), given.get("note")) == (choice, note):
                return unchanged
            raise Refused("This question was already answered.")
        if p.get("kind") != "ask":
            raise Refused("This card does not ask a question.")
        if choice and p.get("options") and {"choice": choice} not in offered:
            raise DomainError("invalid_argument", "choice must be one of the offered options", field="choice")
        try:
            records.feedback(k, e, "answered", note, now=now, choice=choice)
        except ValueError as exc:
            raise DomainError("invalid_argument", str(exc), field="choice") from exc
        return done
