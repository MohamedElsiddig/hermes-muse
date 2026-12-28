"""Subscriptions (1.0.3, pref `subscriptions`, default off): each subscription is stored once as a rule, and code works out every renewal.

A `subscription` payload is {name, amount_minor, currency, interval_count, interval_unit, anchor, anchor_day, category, color,
payment_label, notes, auto_renew, heads_up_days, source, created}. Only the user's own words create or change one (chat, the
Dashboard or a CSV import, or a yes to a suggestion): a price Muse read from mail is only a proposal on a pending suggestion (1.0.5). `amount_minor` is an integer in the currency's minor units, never
a float, and amounts of different currencies are never converted or added. The natural key is `sub:<sha256(name|currency|interval)>`.
`anchor` is the first renewal date entered (nothing falls before it); every date is computed from it directly (`nth`), so the
clamp of a 31st never drifts. Forget scrubs the row, leaves a tombstone and withdraws its reminders; the user's own later add
of the same subscription revives the row.

The tick step `subscriptions` drafts one code `tell` per renewal and lead (`heads_up_days` and 1 day), topic `muse-subscriptions`,
key `subscription:<id>:<date>:<lead>`; a lead that was missed is never sent late. An active subscription that matches a F10
`renews`/`trial_ends` row (`covers`) silences that row (kernel.dated), and the morning Briefing gets one `Renewals:` line.
Muse only reminds: it never pays, cancels or changes a plan, and the model repeats the kernel's totals and never calculates.
"""
import csv
import io
import re
from calendar import month_name, monthrange
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction

from ..calendar import local_boundary
from ..content_io import DomainError
from ..host.sessions import redact
from . import dates, notifier
from .common import D, MONEY_CODE, MONEY_SYMBOL, money_code_first, one, patch, preferences
from .store import keys

UNITS, STATES, SOURCES = ("week", "month", "year"), ("active", "paused", "cancelled"), ("chat", "dashboard", "import", "suggestion")
FIELDS = ("name", "amount", "currency", "interval_count", "interval_unit", "next_date", "category", "color", "payment_label", "notes",
          "auto_renew", "heads_up_days")
REQUIRED = ("name", "amount", "interval_count", "interval_unit", "next_date")
COLUMNS = (*FIELDS[:6], "state", *FIELDS[6:], "anchor_day")  # the CSV, both ways; anchor_day keeps a 31st on the 31st
NAME_MAX, SHORT_MAX, NOTES_MAX, MAX_MINOR, MAX_ROWS = 80, 40, 500, 10 ** 11, 200
NO_DECIMALS = {"JPY", "KRW", "VND", "CLP", "ISK", "UGX", "XAF", "XOF", "XPF", "PYG", "RWF", "KMF", "GNF", "DJF", "VUV", "BIF"}
THREE_DECIMALS = {"BHD", "KWD", "OMR", "JOD", "TND", "LYD", "IQD"}
AMOUNT, CURRENCY, DAY, COLOR, CARD = (re.compile(p) for p in (r"\d{1,12}(?:\.\d+)?", r"[A-Z]{3}", r"\d{4}-\d{2}-\d{2}", r"#[0-9a-f]{6}", r"\d{12,}"))
REVISE = ("anchor", "interval_count", "interval_unit", "heads_up_days")  # a change here withdraws the unsent reminders (the tick redrafts what is still due)
REWORD = ("name", "amount_minor", "currency", "auto_renew")  # a change here rewrites them
STOP = {"the", "a", "an", "of", "your", "my", "and", "for", "to", "renew", "renews", "renewal", "renewing", "plan", "subscription",
        "trial", "ends", "ending", "end", "expires", "membership"}  # words that name the event, not the service
LOOK_AHEAD = 3  # days the Briefing's Renewals line covers after today
FORMULA = ("=", "+", "-", "@", "\t", "\r")


class FieldError(ValueError):
    def __init__(self, message, field):
        super().__init__(message)
        self.field = field


def exponent(currency):
    return 0 if currency in NO_DECIMALS else 3 if currency in THREE_DECIMALS else 2


def minor(text, currency):
    """Decimal text such as "12.99" as integer minor units; more decimals than the currency allows, or a float, is refused."""
    if not isinstance(text, str) or not AMOUNT.fullmatch(text.strip()):
        raise FieldError("amount must be decimal text such as 12.99 (digits and optional decimals, no sign)", "amount")
    value, places = Decimal(text.strip()), exponent(currency)
    if -value.as_tuple().exponent > places:
        raise FieldError(f"amount has more decimals than {currency} allows ({places})", "amount")
    out = int(value.scaleb(places))
    if out > MAX_MINOR:
        raise FieldError("amount is too large", "amount")
    return out


def amount_text(value, currency):
    places = exponent(currency)
    return f"{value // 10 ** places}.{value % 10 ** places:0{places}d}" if places else str(value)


def money(value, currency):
    """The one formatter of an amount, e.g. "USD 12.99"; the model repeats it and never formats amounts itself."""
    return f"{currency} {amount_text(value, currency)}"


# -- validation ---------------------------------------------------------------------------------------
def _text(value, field, limit, *, required=False):
    try:
        return dates.text(value, field, limit, required=required) or ""
    except ValueError as exc:
        raise FieldError(str(exc), field) from None


def _day(value, today):
    if not isinstance(value, str) or not DAY.fullmatch(value):
        raise FieldError("next_date must be YYYY-MM-DD", "next_date")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise FieldError("next_date must be a real calendar date (YYYY-MM-DD)", "next_date") from None
    if not today - timedelta(days=366) <= day <= today + timedelta(days=1826):
        raise FieldError("next_date must be within a year back and 5 years ahead", "next_date")
    return day


def _no_card(value, field):
    if CARD.search(re.sub(r"[\s-]", "", value)):
        raise FieldError(f"{field} must not hold a card number (a payment label such as \"Visa 4321\" is fine)", field)
    return value


def check(raw, today, currency, *, partial=False):
    """The kept payload fields of `raw` (create: all required fields present, defaults filled; partial: only the given ones).
    `currency` is used when `raw` names none. Every error is a FieldError that names its field."""
    extra = sorted(set(raw) - set(FIELDS))
    if extra:
        raise FieldError(f"{extra[0]} is not a subscription field; fields: {', '.join(FIELDS)}", extra[0])
    for f in () if partial else REQUIRED:
        if raw.get(f) in (None, ""):
            raise FieldError(f"{f} is required", f)
    out = {} if partial else {"category": "", "color": "", "payment_label": "", "notes": "", "auto_renew": True, "heads_up_days": 7}
    if "currency" in raw:
        currency = raw["currency"]
        if not isinstance(currency, str) or not CURRENCY.fullmatch(currency):
            raise FieldError("currency must be a 3-letter ISO code such as USD", "currency")
    if "currency" in raw or not partial:
        out["currency"] = currency
    if "name" in raw:
        out["name"] = _text(raw["name"], "name", NAME_MAX, required=True)
    if "amount" in raw:
        out["amount_minor"] = minor(raw["amount"], currency)
    if "interval_count" in raw and not (type(raw["interval_count"]) is int and 1 <= raw["interval_count"] <= 60):
        raise FieldError("interval_count must be a whole number from 1 to 60", "interval_count")
    if "interval_unit" in raw and raw["interval_unit"] not in UNITS:
        raise FieldError(f"interval_unit must be one of {', '.join(UNITS)}", "interval_unit")
    if "next_date" in raw:
        out["anchor"] = _day(raw["next_date"], today).isoformat()
    for f in ("interval_count", "interval_unit"):
        if f in raw:
            out[f] = raw[f]
    for f, limit in (("category", SHORT_MAX), ("payment_label", SHORT_MAX), ("notes", NOTES_MAX)):
        if f in raw:
            out[f] = _text(raw[f], f, limit)
            if f != "category":
                _no_card(out[f], f)
    if "color" in raw:
        if not isinstance(raw["color"], str) or raw["color"] and not COLOR.fullmatch(raw["color"]):
            raise FieldError("color must be a lower-case hex colour such as #1d9bf0", "color")
        out["color"] = raw["color"]
    if "auto_renew" in raw:
        if type(raw["auto_renew"]) is not bool:
            raise FieldError("auto_renew must be true or false", "auto_renew")
        out["auto_renew"] = raw["auto_renew"]
    if "heads_up_days" in raw:
        if not (type(raw["heads_up_days"]) is int and 0 <= raw["heads_up_days"] <= 30):
            raise FieldError("heads_up_days must be a whole number from 0 to 30", "heads_up_days")
        out["heads_up_days"] = raw["heads_up_days"]
    return out


_NUM = r"\d[\d,]{0,15}(?:\.\d+)?"
_WORD = rf"(?:{MONEY_CODE}|dollars?|euros?|pounds?|dirhams?|bucks|kr|zł|Kč|Rs|lei|ريال|درهم)(?![A-Za-z])"
_CUE = r"(?:/\s?(?:mo|month|yr|year|wk|week)\b|(?:per|a|each|every)\s+(?:month|year|week)\b|(?:month|year|week)ly\b|annual\w*)"
PRICE = re.compile(rf"{MONEY_SYMBOL}\s?({_NUM})|({_NUM})\s?(?:{_WORD}|{MONEY_SYMBOL})|{money_code_first(_NUM, _CUE)}|({_NUM})\s?{_CUE}", re.I)


def amount_in(quote, amount):
    """Whether the number `amount` ("12.99") is the price written in the user's words `quote`: a number beside a currency symbol or
    code, or followed by a recurring cue ("a month", "/mo"). Only when there is none, a bare decimal counts; never a whole number
    such as a day of the month ("15th") or a count ("every 1 month"). 12,99 reads as 12.99, never 1299. Keeps a price from mail out."""
    try:
        want = Decimal(str(amount).strip())
    except ArithmeticError:
        return False
    text = str(quote)[:4000]
    tokens = [next(g for g in m.groups() if g) for m in PRICE.finditer(text)] or re.findall(r"\b\d+[.,]\d+\b", text)
    for token in tokens:
        token = token.rstrip(",.")
        try:
            if Decimal(re.sub(r"\.", "", token).replace(",", ".") if re.search(r",\d{1,2}$", token) else token.replace(",", "")) == want:
                return True
        except ArithmeticError:
            pass
    return False


def bare_number(quote, amount):
    """Whether the whole reply `quote` is just the number `amount` ("15"). Only a price asked for in the same breath may be a bare
    number (see surface.own_amount); `amount_in` never accepts one."""
    text = str(quote)[:200]
    try:
        return bool(re.fullmatch(rf"\s*{_NUM}\s*", text)) and Decimal(text.strip().replace(",", "")) == Decimal(str(amount).strip())
    except ArithmeticError:
        return False


def mentioned(k, message):
    """Whether the message names one of the user's subscriptions that is not forgotten (a run of its name's words): it is about
    that one already, so no one offers to track it again."""
    words = _tokens(message)
    for e in k.store.query("subscription"):
        name = _tokens(e["payload"].get("name") or "")
        if len("".join(name)) >= 3 and any(words[i:i + len(name)] == name for i in range(len(words) - len(name) + 1)):
            return True
    return False


def related(a, b):
    """Whether two service names are one service: the words of the shorter are a run of the longer's ("Netflix" and "Netflix Premium")."""
    x, y = sorted((_tokens(a), _tokens(b)), key=len)
    return len("".join(x)) >= 3 and any(y[i:i + len(x)] == x for i in range(len(y) - len(x) + 1))


HINT = ("name", "interval_count", "interval_unit", "on", "amount", "currency")


def capture(raw, path):
    """The kept form of a patrol's `subscription` hint on a charge, receipt or renewal mail: {name, interval_count, interval_unit, on,
    [amount_minor, currency]}; None when the name is empty once amounts and codes are stripped. A malformed hint is a ValueError that
    names the field. The price is only a proposal the user confirms: a bad or incomplete one is dropped and the hint kept."""
    from . import dated  # dated imports this module
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be an object")
    extra = sorted(set(raw) - set(HINT))
    if extra:
        raise ValueError(f"{path}.{extra[0]} is not a field; fields: {', '.join(HINT)}")
    if not (type(raw.get("interval_count")) is int and 1 <= raw["interval_count"] <= 60):
        raise ValueError(f"{path}.interval_count must be a whole number from 1 to 60")
    if raw.get("interval_unit") not in UNITS:
        raise ValueError(f"{path}.interval_unit must be one of {', '.join(UNITS)}")
    on = raw.get("on")
    if on is not None and (type(on) not in (int, float) or on != on or abs(on) == float("inf")):
        raise ValueError(f"{path}.on must be a number (epoch seconds)")
    name = " ".join(re.sub(r"[\"'`\u2018\u2019\u201c\u201d]", "", dated.plain(redact(str(raw.get("name") or "")))).split())[:NAME_MAX]
    if not name:
        return None
    out = {"name": name, "interval_count": raw["interval_count"], "interval_unit": raw["interval_unit"], "on": None if on is None else float(on)}
    if raw.get("amount") is not None and isinstance(raw.get("currency"), str) and CURRENCY.fullmatch(raw["currency"]):
        try:
            cents = minor(raw["amount"], raw["currency"])
            if cents > 0:
                out.update(amount_minor=cents, currency=raw["currency"])
        except FieldError:
            pass
    return out


# -- maths (pure: payload dicts and profile-local dates) ----------------------------------------------
def _months(p):
    return p["interval_count"] * (12 if p["interval_unit"] == "year" else 1)


def nth(p, i):
    """The i-th renewal date (i >= 0), computed from the anchor so a clamped 31st never drifts."""
    anchor = date.fromisoformat(p["anchor"])
    if p["interval_unit"] == "week":
        return anchor + timedelta(days=7 * p["interval_count"] * i)
    year, month = divmod(anchor.year * 12 + anchor.month - 1 + _months(p) * i, 12)
    return date(year, month + 1, min(p["anchor_day"], monthrange(year, month + 1)[1]))


def _index(p, day):
    """The smallest i >= 0 with nth(p, i) >= day."""
    anchor = date.fromisoformat(p["anchor"])
    if day <= anchor:
        return 0
    if p["interval_unit"] == "week":
        return -(-(day - anchor).days // (7 * p["interval_count"]))
    i = max(0, ((day.year - anchor.year) * 12 + day.month - anchor.month) // _months(p))  # never past the answer
    while nth(p, i) < day:
        i += 1
    return i


def next_on_or_after(p, day):
    return nth(p, _index(p, day))


def occurrences(p, start, end):
    """Every renewal in [start, end); none before the anchor. Callers pass active rows only."""
    out, i = [], _index(p, start)
    while (day := nth(p, i)) < end:
        out.append(day)
        i += 1
    return out


def month_total(ps, year, month, today):
    """(label, {currency: minor}): this month's remaining, a future month's whole (due) or a past month's whole (paid)."""
    here, there = (today.year, today.month), (year, month)
    first, after = date(year, month, 1), date(year + (month == 12), month % 12 + 1, 1)
    label = "Remaining this month" if there == here else f"{'Due' if there > here else 'Paid'} in {month_name[month]}"
    start, totals = today if there == here else first, {}
    for p in ps:
        n = len(occurrences(p, start, after))
        if n:
            totals[p["currency"]] = totals.get(p["currency"], 0) + p["amount_minor"] * n
    return label, totals


def monthly_equivalent(ps):
    """{currency: minor}: weekly x 52/12, monthly / count, yearly / (12 x count), summed exactly and rounded half-up once."""
    total = {}
    for p in ps:
        each = Fraction(p["amount_minor"], p["interval_count"])
        each = each * 52 / 12 if p["interval_unit"] == "week" else each / 12 if p["interval_unit"] == "year" else each
        total[p["currency"]] = total.get(p["currency"], 0) + each
    return {c: (2 * v.numerator + v.denominator) // (2 * v.denominator) for c, v in total.items()}


def next_12_months(ps, today):
    out = []
    for i in range(12):
        year, month = divmod(today.year * 12 + today.month - 1 + i, 12)
        out.append((f"{year}-{month + 1:02d}", month_total(ps, year, month + 1, today)[1]))
    return out


def roll(p, today):
    """Reactivation: the anchor moves to the next renewal on or after today; the days in between are not reminded or counted."""
    return {**p, "anchor": next_on_or_after(p, today).isoformat()}


def _tokens(value):
    return re.findall(r"[^\W_]+", str(value).casefold())


def _significant(value):
    return [w for w in _tokens(value) if w not in STOP]


def covers(ps, title, day):
    """Whether one of the active subscriptions `ps` is the renewal `title` of local day `day`: its name (stop words such as renews,
    plan, trial ignored) is a run of the title's significant words and is at least two thirds of them, so "Google" does not cover
    "Google One", and it renews within 3 days of `day`."""
    words = _significant(title)
    for p in ps:
        name = _significant(p["name"])
        if len("".join(name)) >= 3 and 3 * len(name) >= 2 * len(words) and any(words[i:i + len(name)] == name for i in range(len(words) - len(name) + 1)) \
                and next_on_or_after(p, day - timedelta(days=3)) <= day + timedelta(days=3):
            return True
    return False


def _short(day):
    return f"{day.strftime('%a')} {day.day} {day.strftime('%b')}"


def _long(day):
    return f"{day.strftime('%A')} {day.day} {day.strftime('%b')} {day.year}"


def plain_day(iso, today):
    """A date in words, with the year only when it is not this one."""
    day = date.fromisoformat(iso)
    return _short(day) + (f" {day.year}" if day.year != today.year else "")


def facts(p, today):
    """What a list shows of one row; code-made text the model repeats."""
    count, unit = p["interval_count"], p["interval_unit"]
    return {"price": money(p["amount_minor"], p["currency"]), "every": f"every {unit}" if count == 1 else f"every {count} {unit}s",
            "next": next_on_or_after(p, today).isoformat()}


def today_of(k, now):
    return datetime.fromtimestamp(now, k.tz()).date()


def active(k):
    return k.store.query("subscription", state="active")


def summary(k, now):
    """The totals the model repeats: this month's remaining per currency, the monthly equivalent, the next renewal, the next 12
    months and what is still to come this month. With no active rows one zero total in `subscription_currency`."""
    today, rows = today_of(k, now), active(k)
    ps = [e["payload"] for e in rows]
    label, totals = month_total(ps, today.year, today.month, today)
    currencies = sorted({p["currency"] for p in ps}) or [preferences(k.home)["subscription_currency"]]

    def lines(by):
        return [{"currency": c, "minor": by.get(c, 0), "text": money(by.get(c, 0), c)} for c in currencies]
    after = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    coming = sorted(((day, e) for e in rows for day in occurrences(e["payload"], today, after)), key=lambda t: (t[0], t[1]["payload"]["name"]))
    nxt = min(((next_on_or_after(e["payload"], today), e["payload"]["name"], e) for e in rows), key=lambda t: t[:2], default=None)
    return {"today": today.isoformat(), "month": f"{today.year}-{today.month:02d}", "label": label, "totals": lines(totals),
            "monthly_equivalent": lines(monthly_equivalent(ps)),
            "next_renewal": nxt and {"id": nxt[2]["id"], "name": nxt[1], "date": nxt[0].isoformat(),
                                     "text": f"{nxt[1]} {money(nxt[2]['payload']['amount_minor'], nxt[2]['payload']['currency'])} on {_long(nxt[0])}"},
            "next_12_months": [{"month": m, "totals": lines(t)} for m, t in next_12_months(ps, today)],
            "upcoming": [{"id": e["id"], "name": e["payload"]["name"], "date": day.isoformat(),
                          "text": f"{e['payload']['name']} {money(e['payload']['amount_minor'], e['payload']['currency'])} on {_short(day)}"}
                         for day, e in coming]}


# -- writes -------------------------------------------------------------------------------------------
def _row(k, entity_id):
    e = k.store.get(entity_id)
    if e is None or e["kind"] != "subscription" or e["payload"].get("forgotten"):
        raise KeyError(f"unknown subscription {entity_id!r}; list them with read(kind=subscription)")
    return e


def withdraw_notices(k, entity_id, reason, now):
    """Withdraw the unsent reminders of a subscription (evidence is its id); returns how many."""
    count = 0
    with k.store.atomic():
        for n in k.store.query("notice", state=notifier.UNSENT):
            if entity_id in (n["payload"].get("evidence") or ()):
                patch(k.store, n["id"], payload={"sub_withdrawn": True}, now=now, reason="subscription:mark")  # the tick may redraft it if it is due again
                count += bool(notifier.withdraw(k, n["id"], reason=reason, now=now, by_code=True))
    return count


def _anchor_day(anchor, wanted):
    """The day of month renewals aim for: `wanted` (an imported file's anchor_day, so a 31st stays a 31st) when it fits the first date."""
    first = date.fromisoformat(anchor)
    return wanted if type(wanted) is int and 1 <= wanted <= 31 and first.day == min(wanted, monthrange(first.year, first.month)[1]) else first.day


def add(k, raw, *, source, now, anchor_day=None):
    """(entity, "created" | "existing" | "revived"): idempotent by natural key. A forgotten row comes back only through the user's own
    add (its tombstone stays, so nothing else can rebuild it). Errors name their field."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    default = None if "currency" in raw else preferences(k.home)["subscription_currency"]
    p = check(raw, today_of(k, now), default)
    payload = {**p, "anchor_day": _anchor_day(p["anchor"], anchor_day), "source": source, "created": now}
    key = keys.subscription_key(p["name"], p["currency"], p["interval_count"], p["interval_unit"])
    with k.store.atomic():
        row = one(k.store, "subscription", key)
        if row is None:
            made, result = k.store.create("subscription", key, payload, now=now, reason=f"subscription:{source}"), "created"
        elif not row["payload"].get("forgotten"):
            made, result = row, "existing"
        else:
            made, result = patch(k.store, row["id"], "active", expect=("cancelled",), reason="subscription:revive", payload={**payload, "forgotten": False}, now=now), "revived"
        if source != "suggestion":  # a yes to a suggestion closes it itself
            from . import suggestions  # suggestions imports this module
            suggestions.tracked(k, made, now)
        return made, result


def update(k, entity_id, fields, now):
    """(entity, "updated" | "unchanged"): change the given fields. A new date, interval or lead withdraws the unsent reminders (the tick
    redrafts what is still due); a new name, amount, currency or auto_renew rewrites them in place. A change of name, currency or
    interval re-keys the row; a key another row holds is refused (field `name`)."""
    today = today_of(k, now)
    with k.store.atomic():
        e = _row(k, entity_id)
        p = e["payload"]
        if fields.get("currency", p["currency"]) != p["currency"] and "amount" not in fields:
            raise FieldError("a new currency needs amount too, in that currency", "amount")
        change = check(fields, today, p["currency"], partial=True)
        if "anchor" in change:
            change["anchor_day"] = date.fromisoformat(change["anchor"]).day
        change = {f: v for f, v in change.items() if p.get(f) != v}
        if not change:
            return e, "unchanged"
        after = {**p, **change}
        key = keys.subscription_key(after["name"], after["currency"], after["interval_count"], after["interval_unit"])
        if key != e["natural_key"]:
            if one(k.store, "subscription", key) is not None:
                raise FieldError("another subscription already has this name, currency and interval; use a different name", "name")
            k.store.rekey(e["id"], key, now)
        moved = patch(k.store, e["id"], reason="subscription:update", payload=change, now=now)
        if change.keys() & set(REVISE):
            withdraw_notices(k, e["id"], "subscription_edited", now)
        elif change.keys() & set(REWORD):
            for n in k.store.query("notice", state=notifier.UNSENT):
                if e["id"] in (n["payload"].get("evidence") or ()) and not n["payload"].get("price_change"):
                    _reword(k, n, moved["payload"], today, now)
    return moved, "updated"


def _reword(k, old, p, today, now):
    """Replace a reminder with the same one in the current words: a new generation in the same slot and with the same expiry."""
    day = date.fromisoformat(old["natural_key"].split(":")[-2])
    new = notifier.supersede(k, old["id"], text=_reminder(p, day, today), evidence=[old["payload"]["evidence"][0]], now=now, expires=old["deadline"])
    return patch(k.store, new["id"], payload={"title": p["name"], "sub_withdrawn": False}, now=now, reason="subscription:reword") or new


def set_state(k, entity_id, state, now):
    """(entity, "changed" | "unchanged"). Active <-> paused, either -> cancelled, cancelled -> active; going active rolls the anchor
    forward, so a missed date is neither counted nor reminded late."""
    if state not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}")
    with k.store.atomic():
        e = _row(k, entity_id)
        if e["state"] == state:
            return e, "unchanged"
        if state == "paused" and e["state"] != "active":
            raise ValueError(f"a {e['state']} subscription cannot be paused; make it active first")
        rolled = {"anchor": roll(e["payload"], today_of(k, now))["anchor"]} if state == "active" else None
        moved = patch(k.store, e["id"], state, expect=(e["state"],), reason=f"subscription:{state}", payload=rolled, now=now)
        if state != "active":  # going active has nothing unsent to withdraw; the tick drafts what is due
            withdraw_notices(k, e["id"], "subscription_edited", now)
    return moved, "changed"


# -- reminders ----------------------------------------------------------------------------------------
def _reminder(p, day, today):
    from . import dated  # dated imports this module
    verb = "renews" if p["auto_renew"] else "is due"
    return f"{p['name']} {verb} {dated._when(day, today)}: {money(p['amount_minor'], p['currency'])}. {dated.ENDING['renews']}"[:notifier.TEXT_MAX]


def tick(k, now):
    """Tick step: one code reminder per active subscription, renewal and lead (heads_up_days and 1) falling exactly on that lead
    local day; each expires at the end of its day, so a missed one is never sent late. Invalid preferences raise."""
    rows = active(k)
    if not rows or not preferences(k.home)["subscriptions"]:
        return 0
    tz, drafted = k.tz(), 0
    today = datetime.fromtimestamp(now, tz).date()
    midnight = local_boundary(datetime.combine(today + timedelta(days=1), time()), tz).timestamp()  # the end of the local day, DST-safe
    for row in rows:
        for lead in {row["payload"]["heads_up_days"], 1} - {0}:
            day = today + timedelta(days=lead)
            key = keys.subscription_notice_key(row["id"], day.isoformat(), lead)
            with k.store.atomic():
                e = k.store.get(row["id"])
                if e["state"] != "active" or next_on_or_after(e["payload"], day) != day:
                    continue
                held = max(k.store.query("notice", natural_key=key), key=lambda n: n["payload"].get("generation", 0), default=None)  # the newest generation
                if held is not None:
                    if held["state"] == "withdrawn" and held["payload"].get("sub_withdrawn"):  # withdrawn by a pause or an edit, due again
                        new = notifier.supersede(k, held["id"], text=_reminder(e["payload"], day, today), evidence=[e["id"]], now=now, expires=midnight)
                        patch(k.store, new["id"], payload={"sub_withdrawn": False}, now=now, reason="subscription:redraft")
                        drafted += 1
                    continue
                notifier.draft(k, text=_reminder(e["payload"], day, today), priority="ordinary", title=e["payload"]["name"], notice_key=key,
                               topic=notifier.SUBSCRIPTIONS_TOPIC, kind="tell", evidence=[e["id"]], expires=midnight, now=now)
                drafted += 1
    return drafted


# -- price changes found in mail (compare and tell) -------------------------------------------------------
PRICE_LABELS = ("Update it", "Keep mine")


def price_change(k, hint, now):
    """A charge, receipt or renewal mail (`hint`, from `capture`) shows a price that differs from the one tracked for the same service,
    currency and billing interval: draft one code notice asking whether to update it. Nothing is stored on the subscription: the mail's
    amount lives only in that notice's `price_change` (cleared when answered, and blanked with the notice by retention or forget), and
    only the user's "Update it" writes it, through `update`. One notice per subscription and amount, ever (any state of one with that key
    counts). Silent unless exactly one active subscription is related to the name, the switches are on and the mail showed a price in
    the same currency; the source can be any mail tool the model reads, Muse never reads mail itself."""
    if "amount_minor" not in hint:
        return None
    try:
        prefs = preferences(k.home)
        if not (prefs["subscriptions"] and prefs["subscription_discovery"]):
            return None
        rows = [e for e in active(k) if related(hint["name"], e["payload"].get("name") or "")]
        p = rows[0]["payload"] if len(rows) == 1 else None
        if (p is None or hint["currency"] != p["currency"] or hint["amount_minor"] == p["amount_minor"]
                or (hint["interval_unit"], hint["interval_count"]) != (p["interval_unit"], p["interval_count"])
                # shortcut: a one-off charge (an extra seat, tax, an add-on) can still look like a price change; a difference under 3% or an exact multiple
                # (a year paid at once, two months) is ignored, anything else is asked once and Keep mine is final for that amount; upgrade with real misses
                or abs(hint["amount_minor"] - p["amount_minor"]) * 100 < 3 * p["amount_minor"] or hint["amount_minor"] % p["amount_minor"] == 0):
            return None
        key = keys.price_notice_key(rows[0]["id"], hint["amount_minor"], hint["currency"])
        if k.store.query("notice", natural_key=key):
            return None
        for n in k.store.query("notice", state=tuple(notifier.LIVE), contains='"price_change": {'):  # one live question per subscription: the next waits for the answer
            c = n["payload"].get("price_change") or {}
            if c.get("sub") == rows[0]["id"] and not c.get("answer"):
                return None
        return notifier.draft(
            k, text=f"{p['name']}: the email says {money(hint['amount_minor'], p['currency'])}, you track {money(p['amount_minor'], p['currency'])}. Update the amount?",
            priority="ordinary", title=p["name"], notice_key=key, topic=notifier.SUBSCRIPTIONS_TOPIC, kind="tell", evidence=[rows[0]["id"]],
            extra={"price_change": {"sub": rows[0]["id"], "amount_minor": hint["amount_minor"], "currency": hint["currency"]}}, now=now)
    except ValueError:  # invalid preferences or text: Health reports the former; a price question is never worth failing the patrol's observe
        return None


def answer_price(k, notice_id, label, now):
    """The user's tap on a price-change notice: "Update it" writes the mail's amount through `update`, "Keep mine" writes nothing; either way
    the notice keeps only the answer (the amount is dropped). Returns "unchanged" for the same answer again; another answer, or a
    subscription that is gone or no longer active, raises (ValueError, KeyError)."""
    if label not in PRICE_LABELS:
        raise ValueError(f"choose one of {', '.join(PRICE_LABELS)}")
    with k.store.atomic():
        c = (k.store.get(notice_id)["payload"].get("price_change") or {})
        if c.get("answer"):
            if c["answer"] == label:
                return "unchanged"
            raise ValueError("this was already answered")
        row = k.store.get(c.get("sub") or "")
        if row is None or row["kind"] != "subscription" or row["payload"].get("forgotten"):
            raise KeyError("that subscription is gone")
        if row["state"] != "active":
            raise ValueError("that subscription is no longer active")
        if label == PRICE_LABELS[0]:
            update(k, c["sub"], {"amount": amount_text(c["amount_minor"], c["currency"])}, now)
        patch(k.store, notice_id, reason="price_change:answered", now=now,  # the mail's amount leaves the notice's text too
              payload={"price_change": {"sub": c["sub"], "answer": label, "at": now}, "text": "Price question answered"})
    return label


def brief_line(k, now, tz):
    """The Briefing's `Renewals:` line (today and the next 3 days, active rows), as a list of 0 or 1 lines. Switch off or invalid
    preferences: none."""
    try:
        if not preferences(k.home)["subscriptions"]:
            return []
    except ValueError:  # invalid preferences hold every notice anyway
        return []
    today = datetime.fromtimestamp(now, tz).date()
    found = sorted(((day, e["payload"]) for e in active(k) for day in occurrences(e["payload"], today, today + timedelta(days=LOOK_AHEAD + 1))),
                   key=lambda t: (t[0], t[1]["name"]))
    return ["Renewals: " + "; ".join(f"{p['name']} {money(p['amount_minor'], p['currency'])} {'today' if day == today else _short(day)}"
                                     for day, p in found)] if found else []


# -- CSV ----------------------------------------------------------------------------------------------
def _unsafe(value):
    """The undo of _safe: one leading apostrophe before a formula character is dropped, so export then import is idempotent."""
    return value[1:] if value[:1] == "'" and value[1:2] and value[1] in FORMULA else value


def _cells(row):
    """One CSV row as the raw fields check() takes: empty cells are absent, numbers and booleans are read, state is split off."""
    if None in row:
        raise FieldError("the row has more cells than the header", "csv")
    raw = {f: _unsafe(v).strip() for f, v in row.items() if v is not None and v.strip()}
    state, day = raw.pop("state", "active"), raw.pop("anchor_day", None)
    if state not in STATES:
        raise FieldError(f"state must be one of {', '.join(STATES)}", "state")
    for f in ("interval_count", "heads_up_days"):
        if f in raw:
            raw[f] = int(raw[f]) if raw[f].isascii() and raw[f].isdigit() else raw[f]  # check() names the field of a bad number
    if "auto_renew" in raw:
        raw["auto_renew"] = {"true": True, "false": False}.get(raw["auto_renew"].casefold(), raw["auto_renew"])
    return raw, state, int(day) if day and day.isascii() and day.isdigit() else None


def import_csv(k, text, confirm, now):
    """Preview (confirm False: writes nothing) or import (confirm True: validates again, adds only the ok rows, source import). A
    bad header, or more than 200 rows, is one error on field `csv`; every row has its own status ok, existing or error."""
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff"), newline=""))
    lines = []  # the file's own line number of each row (a multi-line cell or a blank line moves the count)
    try:
        header = reader.fieldnames or []
        wrong = [c for c in header if c not in COLUMNS] + [f"missing {c}" for c in REQUIRED if c not in header]
        if wrong or len(set(header)) != len(header):
            raise DomainError("invalid_argument", f"the header must use these columns: {', '.join(COLUMNS)} ({', '.join(wrong) or 'a column repeats'})", field="csv")
        data = []
        for row in reader:
            data.append(row)
            lines.append(reader.line_num)
    except csv.Error as exc:
        raise DomainError("invalid_argument", f"not a readable CSV file: {exc}", field="csv") from None
    if len(data) > MAX_ROWS:
        raise DomainError("invalid_argument", f"at most {MAX_ROWS} rows per file; this has {len(data)}", field="csv")
    today, default, seen, out = today_of(k, now), preferences(k.home)["subscription_currency"], set(), []
    for line, row in zip(lines, data):
        if not any(isinstance(v, str) and v.strip() for v in row.values()):
            continue
        try:
            raw, state, day = _cells(row)
            p = check(raw, today, raw.get("currency", default))
            key = keys.subscription_key(p["name"], p["currency"], p["interval_count"], p["interval_unit"])
            known = one(k.store, "subscription", key)
            dup = key in seen or known is not None and not known["payload"].get("forgotten")
            seen.add(key)
            result = {"line": line, "status": "existing" if dup else "ok", "name": p["name"]}
            if confirm and not dup:
                add(k, raw, source="import", now=now, anchor_day=day)
                if state != "active":
                    set_state(k, one(k.store, "subscription", key)["id"], state, now)
        except (ValueError, DomainError) as exc:  # a row that cannot be written is that row's error, never a failed file after earlier rows landed
            result = {"line": line, "status": "error", "field": getattr(exc, "field", None) or "csv", "error": str(exc)}
        out.append(result)
    counts = {s: sum(r["status"] == s for r in out) for s in ("ok", "existing", "error")}
    return {"confirmed": bool(confirm), "rows": out, "counts": counts}


def _safe(value):
    """A cell a spreadsheet would run as a formula gets a leading apostrophe."""
    value = str(value)
    return "'" + value if value.startswith(FORMULA) else value


def export_csv(rows, today):
    """Every row that was not forgotten, in any state, as CSV text that imports back (next_date is its next renewal from today)."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    for e in rows:
        p = e["payload"]
        if p.get("forgotten"):
            continue
        cells = {**p, "amount": amount_text(p["amount_minor"], p["currency"]), "next_date": next_on_or_after(p, today).isoformat(),
                 "state": e["state"], "auto_renew": "true" if p["auto_renew"] else "false"}
        writer.writerow([_safe(cells[c]) for c in COLUMNS])
    return buf.getvalue()
