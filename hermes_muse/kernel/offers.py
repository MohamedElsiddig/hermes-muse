"""Buttons on what Muse sends (1.0.21): a notice may carry up to 3 offers, each one a reminder to make or to move.

The model gives an offer only as {action, ref?, what?, due}; code checks it, makes the label ("Remind me tonight 8 PM",
"Move to 7:45 AM") and stores `offer_items` on the notice, then one more item, "Not now", last. The user answers by a card
button or in chat (`feedback value=answered choice=<label>`); both come to `take`, which acts through the existing writers
(commitments.add / commitments.update) and records `taken` in the same transaction. Offers only create or move reminders:
never done, drop, send, book or pay. Nothing here reads or writes a file.
"""
import hashlib
from datetime import datetime, time

from ..calendar import local_boundary
from ..content_io import DomainError
from . import claims, commitments
from .common import clock_text, patch

ACTIONS = ("remind", "move")
MAX_OFFERS = 3  # a card holds 4 buttons, Not now being one
NOT_NOW = "Not now"
ANSWERS = ("none", "keep")  # items that only record the answer: Not now / All good, and the learned note's All right (settles every live item)
SUBJECT_MAX, LABEL_MAX, WHAT_MAX = 14, 40, 120
NONE = {"label": NOT_NOW, "do": "none", "args": {}}
ALL_GOOD = {"label": "All good", "do": "none", "args": {}}
FOLLOW_UP = "Need a follow-up"


def after(title, private=False):
    """The three buttons of an after-event question (1.0.22). The follow-up reminder is date-only and its day is worked out when it is
    taken (tomorrow, at the learned hour or 09:00), so `fixed` keeps the label and leaves `due_at` out of the item. `private` (1.0.23, a
    sensitive appointment): the reminder says "Follow up on your appointment", never the title, and is a private reminder."""
    what = "Follow up on your appointment" if private else f'Follow up on "{" ".join(str(title).split())[:WHAT_MAX - 20]}"'
    return [ALL_GOOD, {"label": FOLLOW_UP, "do": "remind", "fixed": True, "args": {"what": what, **({"private": True} if private else {})}}, NONE]


def tomorrow(k, now):
    """Tomorrow at the hour a date-only reminder comes at (learned, else 09:00), as an epoch."""
    day = datetime.fromtimestamp(now, k.tz()).date().toordinal() + 1
    return local_boundary(datetime.combine(datetime.fromordinal(day), time(commitments.learned_hour(k) or 9)), k.tz()).timestamp()


def clock(at, style=None):
    """A time of day in the user's `clock` style: 20:00, or 8 PM / 7:45 AM (12 PM is noon, 12 AM midnight)."""
    return clock_text(at, style, "12h")  # offers were always 12-hour


def when(due, now, tz, *, plain=False, style=None):
    """"tonight 8 PM", "tomorrow 5 AM", "Wed 6 PM", "Mon 4 Jan 6 PM" (24h: "tonight 20:00"); `plain` leaves out "today"/"tonight" ("8 PM")."""
    at, here = datetime.fromtimestamp(due, tz), datetime.fromtimestamp(now, tz)
    days = (at.date() - here.date()).days
    day = ("" if plain else "tonight" if at.hour >= 18 else "today") if days <= 0 else "tomorrow" if days == 1 \
        else f"{at:%a}" if days < 7 else f"{at:%a} {at.day} {at:%b}"
    return f"{day} {clock(at, style)}".strip()


def _subject(what):
    words = " ".join(str(what or "").split())
    words = words if len(words) <= SUBJECT_MAX else words[:SUBJECT_MAX].rsplit(" ", 1)[0] or words[:SUBJECT_MAX]
    return words[:1].upper() + words[1:]


def _label(i, now, tz, named):
    a = i["args"]
    same_day = i["do"] == "move" and a.get("was") is not None and datetime.fromtimestamp(a["was"], tz).date() == datetime.fromtimestamp(a["due_at"], tz).date()
    style = i.get("style", "12h")  # an item made before the clock setting was written in 12 hours
    at = clock(datetime.fromtimestamp(a["due_at"], tz), style) if same_day else when(a["due_at"], now, tz, style=style)
    return f"{_subject(a['what'])} · {at}"[:LABEL_MAX] if named else (f"Remind me {at}" if i["do"] == "remind" or a.get("was") is None else f"Move to {at}")[:LABEL_MAX]


def labeled(found, now, tz, style=None):
    """`offer_items` for these checked offers (see `check`): labels made, a repeat dropped, at most MAX_OFFERS, then Not now.
    Two offers that would read alike get the subject in front ("Pack · tonight 8 PM"), so every label is its own."""
    found = [{**i, "style": style or "12h"} for i in found]
    plain = [_label(i, now, tz, False) for i in found]
    out = {}
    for i, label in zip(found, plain):
        label = _label(i, now, tz, plain.count(label) > 1)
        out.setdefault(label, {**i, "label": label})
    return [*list(out.values())[:MAX_OFFERS], NONE] if out else []


def merge(now, tz, *lists):
    """One offer list from several (each as `labeled` or `after` made it), the first list winning: the live items of each, then Not now. An item
    with the same label and args as one already there is dropped; the same label with other args relabels both with their subject (Q12). A later
    list that would take the buttons past MAX_OFFERS is left out whole (the quiet-day pick never crowds out the model's offers)."""
    out = {}
    for found in lists:
        mine = [i for i in found if i["do"] != "none"]
        fresh = [i for i in mine if not any(i["label"] == o["label"] and i["args"] == o["args"] for o in out.values())]
        if len(out) + len(fresh) > MAX_OFFERS:
            continue
        for i in fresh:
            if (o := out.get(i["label"])) is not None:
                out.pop(i["label"])
                for x in (o, i):
                    x = {**x, "label": _label(x, now, tz, True)}
                    out[x["label"]] = x
            else:
                out[i["label"]] = i
    return [*out.values(), NONE] if out else []


def check(k, offer, refs, now, *, moves=True):
    """(offer item without its label, None) for one model offer, or (None, why) when it is dropped and the text stays.
    A malformed offer raises ValueError, which teaches the model what to send. `refs` are the packet's context refs."""
    if not isinstance(offer, dict) or offer.get("action") not in ACTIONS or (offer["action"] == "move" and not moves):
        raise ValueError(f"offer.action must be {' or '.join(ACTIONS if moves else ACTIONS[:1])}: Muse offers only to set or move a reminder")
    tz, action, iso = k.tz(), offer["action"], offer.get("due")
    try:
        at = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"offer.due {iso!r} is not an ISO 8601 local time, for example 2026-12-27T18:00") from None
    due, timed = commitments.settle((at if at.tzinfo else at.replace(tzinfo=tz)).timestamp(), str(iso), tz, "", commitments.learned_hour(k) or 9)
    try:
        commitments.check_due(due, timed, now, tz)
    except ValueError as exc:
        raise ValueError(f"offer.due: {exc}") from None
    if due <= now:  # it was ahead when the run wrote it and passed while it worked: only the offer goes
        return None, "passed"
    if action == "move":
        ref = str(offer.get("ref") or "")
        if not ref.startswith("commitment:") or ref not in refs:
            raise ValueError("a move offer needs offer.ref, the commitment ref of this packet it moves")
        e = k.store.get(ref.split(":", 1)[1])
        if not e or e["kind"] != "commitment" or e["state"] != "open" or e["payload"].get("forgotten") or e["payload"].get("due_at") is None:
            return None, "gone"
        what, extra = e["payload"]["what"], {"commitment": e["id"], "was": e["payload"]["due_at"]}
    else:
        what = commitments.text(offer.get("what"), "offer.what", WHAT_MAX, required=True)
        if commitments.request_like(what) or commitments.answer_like(what):
            raise ValueError("offer.what is a short subject in your own words (e.g. 'Pay the electricity bill'), not the user's request or answer")
        extra = {}
        if commitments.similar(k, what, due, timed, tz):
            return None, "twin"
    if claims.sensitive(what) or not claims.offerable(k)({"payload": {"subject": what}}):
        return None, "sensitive"
    return {"do": action, "args": {"what": what, "due_at": due, "timed": timed, **extra}}, None


def live(p, now):
    """The offers not yet taken whose time is still ahead (the ones a button can still do)."""
    done = {t["label"] for t in p.get("taken") or ()}
    return [i for i in p.get("offer_items") or () if i["do"] not in ANSWERS and i["label"] not in done and (i.get("fixed") or i["args"]["due_at"] > now)]


def buttons(p, now, tz):
    """The card's buttons for this notice: each live offer, then Not now; none once nothing is left to answer. The words are worked out
    again for now ("tomorrow 6 PM" written last night reads "tonight 6 PM" today); the stored label is what a press sends."""
    items = live(p, now)
    return [{"label": i["label"] if i["do"] in ANSWERS or i.get("fixed") else _label(i, now, tz, " · " in i["label"]), "body": {"choice": i["label"]}}
            for i in p.get("offer_items") or () if items and (i["do"] in ANSWERS or i in items)]


def note(p, now, tz):
    """The card's lines in words, or None for a notice without offers: what each answer did, then the offers that came too late."""
    items = {i["label"]: i for i in p.get("offer_items") or ()}
    if not items:
        return None
    said = {"set": "Reminder set for {}.", "moved": "Moved to {}.", "twin": "You already have this reminder."}
    out = []
    for t in p.get("taken") or ():
        a = items.get(t["label"], {"args": None})["args"]
        if t["result"] == "talked":
            out.append("Noted, I'll count that as in touch.")
            continue
        if t["result"] == "left":
            out.append(t["said"])
            continue
        if t["result"] == "unlearned":  # the learned note (1.0.28): what the answer did, in the words code stored with the button
            out.append(items[t["label"]]["said"])
            continue
        if t["result"] == "kept":
            out.append("Thanks \u2014 I'll keep the rest." if any(x["result"] == "unlearned" for x in p["taken"]) else "Thanks \u2014 I'll keep these.")
            continue
        if t["result"] == "none" or t["result"] == "skipped" and items[t["label"]].get("fixed"):
            continue
        if t["result"] == "skipped":
            out.append(f"Okay, no reminder {when(a['due_at'], t['at'], tz, plain=True, style=items[t['label']].get('style', '12h'))}." if items[t["label"]]["do"] == "remind"
                       else "Okay, leaving that reminder where it is.")
        elif t["result"] in said:
            out.append(said[t["result"]].format(when(t.get("due_at") or a["due_at"], t["at"], tz, plain=True, style=items[t["label"]].get("style", "12h"))))
    done = {t["label"] for t in p.get("taken") or ()}
    out += [f"Too late for the {clock(datetime.fromtimestamp(i['args']['due_at'], tz), i.get('style', '12h'))} reminder." for l, i in items.items()
            if i["do"] not in ANSWERS and l not in done and not i.get("fixed") and i["args"]["due_at"] <= now]
    return "\n".join(out) or None


def _hash(label):
    return hashlib.sha256(label.encode("utf-8")).hexdigest()[:16]


def take(k, notice_id, label, now):
    """Answer the offer `label` of a sent notice: "recorded", or "unchanged" when it was taken before. Not now settles every live
    offer. The reminder is made or moved in the same transaction as `taken`; a refused one (too late, the reminder is closed)
    raises ValueError and writes nothing."""
    from . import learned  # learned imports this module
    with k.store.atomic():
        e = k.store.get(notice_id)
        p = e["payload"]
        items = {i["label"]: i for i in p.get("offer_items") or ()}
        if any(t.get("was") == _hash(label) for t in p.get("taken") or ()):  # the button's old name, before its words were blanked: already answered
            return "unchanged"
        if label not in items:
            raise DomainError("invalid_argument", f"choice must be one of this notice's offers: {', '.join(items)}", field="choice")
        taken = p.get("taken") or []
        if any(t["label"] == label for t in taken):
            return "unchanged"
        item, new, more = items[label], [], {}
        if item["do"] in ANSWERS:
            rest = live(p, now)
            new = [{"label": i["label"], "at": now, "result": "skipped"} for i in rest]
            if not new:
                return "unchanged"
            new.append({"label": label, "at": now, "result": "none" if item["do"] == "none" else "kept"})
            if item["do"] == "keep":
                learned.seen(k, [i["args"]["belief"] for i in rest], "keep", now)
        elif item["do"] == "unlearn":  # the learned note's "Not quite": undo that belief with its own writer
            belief = item["args"]["belief"]
            left = learned.undo(k, belief, now)
            if left:  # it no longer holds as the card said, or the writer refused: nothing was changed, and the answer says so
                new = [{"label": label, "at": now, "result": "left", "said": left}]
            else:
                learned.seen(k, [belief], "unlearn", now)
                new = [{"label": label, "at": now, "result": "unlearned"}]
                if belief.startswith("claim:"):  # the guess is forgotten: its words leave this note too, not only the Store
                    new[0]["was"] = _hash(label)  # a hash: the old label carries the guess's words
                    label, fields = learned.blank(p, label, belief)
                    new[0]["label"] = label
                    more = fields
        elif item["do"] == "touch":  # a people nudge's "We talked recently": a Done on that page (kernel.touch)
            from . import touch
            touch.apply(k, touch.META, None, item["args"]["page"], item["args"]["verb"], now, touch.SNOOZE_DAYS)
            new = [{"label": label, "at": now, "result": "talked"}]
        else:
            a = {**item["args"], "due_at": tomorrow(k, now), "timed": False} if item.get("fixed") else item["args"]
            if a["due_at"] <= now:
                raise ValueError(f"The {clock(datetime.fromtimestamp(a['due_at'], k.tz()))} reminder time has passed.")
            if item["do"] == "remind":
                twin = commitments.similar(k, a["what"], a["due_at"], a["timed"], k.tz())
                made = twin or commitments.add(k, f"offer:{notice_id}:{list(items).index(label)}", kind="reminder", what=a["what"], due_at=a["due_at"],
                                               timed=a["timed"], origin="offer", extra={"private": True} if a.get("private") else None, now=now)
                result = "twin" if twin else "set"
            else:
                c = k.store.get(a["commitment"])
                if not c or c["state"] != "open" or c["payload"].get("forgotten"):
                    raise ValueError("That reminder is already closed.")
                if c["payload"].get("due_at") != a["was"]:
                    raise ValueError("That reminder has already changed.")
                commitments.update(k, c["id"], due_at=a["due_at"], timed=a["timed"], now=now)
                result = "moved"
            new = [{"label": label, "at": now, "result": result, **({"due_at": a["due_at"], "commitment": made["id"]} if item["do"] == "remind" else {})}]
        patch(k.store, notice_id, reason="offer:taken", payload={"taken": [*taken, *new], **more}, now=now)
        return "recorded"
