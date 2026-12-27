"""The buttons of one delivered notice card (K13-T22): what it offers now and what a press does.

Every press goes through an existing writer (records.feedback, commitments.close, suggestions) and there is no state
of its own. Authority comes from the conversation the card was posted into, judged by the host adapter, never from
what the button sends. A forged, replayed or stale press writes nothing.
"""
import time

from ..content_io import DomainError
from ..host.sessions import clean
from . import commitments, deck, notifier, offers, records, suggestions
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
    elif notifier.category(p) not in notifier.CODE_CATEGORIES and not p.get("feedback"):
        actions = RATINGS
    else:
        actions = tuple((a, b[5]) for a, b in SUBJECT_BUTTONS.items()
                        if (row := _subject(store, p, b[0], b[1])) and row["state"] in b[2])
    return out + [{"label": label, "body": {"action": action}} for action, label in actions]


def asks(store, p):
    """The labels of the buttons a notice offers besides ratings: what it waits for the user to answer."""
    return [o["label"] for o in _offered(store, p) if o["body"].get("action") not in dict(RATINGS)]


ASK_TOOL_CHOICES, ASK_TOOL_LABEL = (2, 3), 40  # hermes-hq-push's ask_to_act: two or three choices of at most 40 characters


def chat_choices(store, p):
    """The labels to show as `Choices:` in a text delivery: the notice's asks when they fit a tap card (2-3, each short), else none and the
    model asks in plain words or with clarify, which takes any number."""
    labels = asks(store, p)
    return labels if len(labels) in ASK_TOOL_CHOICES and all(len(label) <= ASK_TOOL_LABEL for label in labels) else []


def chat_ratings(store, p):
    """`Choices:` for a model-category notice that waits for no answer: the rating labels (what `_offered` draws on a card). A question never gets them, nor does a Start card (it has its own Start/Hide reply)."""
    return [] if p.get("kind") == "ask" or p.get("card") or asks(store, p) else [o["label"] for o in _offered(store, p)]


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
