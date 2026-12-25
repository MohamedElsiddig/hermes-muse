"""Subscriptions (1.0.3, pref `subscriptions`, default off): each subscription is stored once as a rule, and code works out every renewal.

A `subscription` payload is {name, amount_minor, currency, interval_count, interval_unit, anchor, anchor_day, category, color,
payment_label, notes, auto_renew, heads_up_days, source, created}. Only the user's own words create or change one (chat, the
Dashboard or a CSV import); Muse never takes an amount from mail. `amount_minor` is an integer in the currency's minor units, never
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

from ..content_io import DomainError
from . import dates, notifier
from .common import D, one, patch, preferences
from .store import keys

UNITS, STATES, SOURCES = ("week", "month", "year"), ("active", "paused", "cancelled"), ("chat", "dashboard", "import", "suggestion")
FIELDS = ("name", "amount", "currency", "interval_count", "interval_unit", "next_date", "category", "color", "payment_label", "notes",
          "auto_renew", "heads_up_days")
REQUIRED = ("name", "amount", "interval_count", "interval_unit", "next_date")
COLUMNS = (*FIELDS[:6], "state", *FIELDS[6:])  # the CSV, both ways
NAME_MAX, SHORT_MAX, NOTES_MAX, MAX_MINOR, MAX_ROWS = 80, 40, 500, 10 ** 11, 200
NO_DECIMALS = {"JPY", "KRW", "VND", "CLP", "ISK", "UGX", "XAF", "XOF", "XPF", "PYG", "RWF", "KMF", "GNF", "DJF", "VUV", "BIF"}
THREE_DECIMALS = {"BHD", "KWD", "OMR", "JOD", "TND", "LYD", "IQD"}
AMOUNT, CURRENCY, DAY, COLOR, CARD = (re.compile(p) for p in (r"\d{1,12}(?:\.\d+)?", r"[A-Z]{3}", r"\d{4}-\d{2}-\d{2}", r"#[0-9a-f]{6}", r"\d{12,}"))
REVISE = ("anchor", "interval_count", "interval_unit", "heads_up_days")  # a change here makes the unsent reminders stale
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


def amount_in(quote, amount):
    """Whether the number `amount` ("12.99") is written in the user's words `quote`: symbols, thousands commas and trailing zeros
    are ignored, and 12,99 reads as 12.99 too. The check that keeps a price from mail out of a subscription."""
    try:
        want = Decimal(str(amount).strip())
    except ArithmeticError:
        return False
    for token in re.findall(r"\d[\d,]*(?:\.\d+)?", str(quote)):
        for text in (token.replace(",", ""), re.sub(r",(\d{1,2})$", r".\1", token.replace(".", "")) if re.search(r",\d{1,2}$", token) else ""):
            try:
                if text and Decimal(text) == want:
                    return True
            except ArithmeticError:
                pass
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


def covers(ps, title, day):
    """Whether one of the active subscriptions `ps` is the dated item `title` of local day `day`: its name is a run of words of the
    title (3 letters or more) and it renews within 3 days of `day`."""
    words = _tokens(title)
    for p in ps:
        name = _tokens(p["name"])
        if len("".join(name)) >= 3 and any(words[i:i + len(name)] == name for i in range(len(words) - len(name) + 1)) \
                and next_on_or_after(p, day - timedelta(days=3)) <= day + timedelta(days=3):
            return True
    return False


def _short(day):
    return f"{day.strftime('%a')} {day.day} {day.strftime('%b')}"


def _long(day):
    return f"{day.strftime('%A')} {day.day} {day.strftime('%b')} {day.year}"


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
    return sum(1 for n in k.store.query("notice", state=notifier.UNSENT)
               if entity_id in (n["payload"].get("evidence") or ()) and notifier.withdraw(k, n["id"], reason=reason, now=now, by_code=True))


def add(k, raw, *, source, now):
    """(entity, "created" | "existing" | "revived"): idempotent by natural key. A forgotten row comes back only through the user's own
    add (its tombstone stays, so nothing else can rebuild it). Errors name their field."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    default = None if "currency" in raw else preferences(k.home)["subscription_currency"]
    p = check(raw, today_of(k, now), default)
    payload = {**p, "anchor_day": date.fromisoformat(p["anchor"]).day, "source": source, "created": now}
    key = keys.subscription_key(p["name"], p["currency"], p["interval_count"], p["interval_unit"])
    with k.store.atomic():
        row = one(k.store, "subscription", key)
        if row is None:
            return k.store.create("subscription", key, payload, now=now, reason=f"subscription:{source}"), "created"
        if not row["payload"].get("forgotten"):
            return row, "existing"
        return patch(k.store, row["id"], "active", expect=("cancelled",), reason="subscription:revive", payload={**payload, "forgotten": False}, now=now), "revived"


def update(k, entity_id, fields, now):
    """(entity, "updated" | "unchanged"): change the given fields; the key never changes. A new date, interval or lead withdraws
    the unsent reminders (shortcut: one drafted before an amount or name edit keeps the old words; upgrade if users notice)."""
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
        moved = patch(k.store, e["id"], reason="subscription:update", payload=change, now=now)
        if change.keys() & set(REVISE):
            withdraw_notices(k, e["id"], "subscription_edited", now)
    return moved, "updated"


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
    midnight = datetime.combine(today, time.min, tz).timestamp() + D
    for row in rows:
        for lead in {row["payload"]["heads_up_days"], 1} - {0}:
            day = today + timedelta(days=lead)
            key = keys.subscription_notice_key(row["id"], day.isoformat(), lead)
            with k.store.atomic():
                e = k.store.get(row["id"])
                if e["state"] != "active" or next_on_or_after(e["payload"], day) != day or one(k.store, "notice", key) is not None:
                    continue
                notifier.draft(k, text=_reminder(e["payload"], day, today), priority="ordinary", title=e["payload"]["name"], notice_key=key,
                               topic=notifier.SUBSCRIPTIONS_TOPIC, kind="tell", evidence=[e["id"]], expires=midnight, now=now)
                drafted += 1
    return drafted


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
def _cells(row):
    """One CSV row as the raw fields check() takes: empty cells are absent, numbers and booleans are read, state is split off."""
    if None in row:
        raise FieldError("the row has more cells than the header", "csv")
    raw = {f: v.strip() for f, v in row.items() if v is not None and v.strip()}
    state = raw.pop("state", "active")
    if state not in STATES:
        raise FieldError(f"state must be one of {', '.join(STATES)}", "state")
    for f in ("interval_count", "heads_up_days"):
        if f in raw:
            raw[f] = int(raw[f]) if raw[f].isascii() and raw[f].isdigit() else raw[f]  # check() names the field of a bad number
    if "auto_renew" in raw:
        raw["auto_renew"] = {"true": True, "false": False}.get(raw["auto_renew"].casefold(), raw["auto_renew"])
    return raw, state


def import_csv(k, text, confirm, now):
    """Preview (confirm False: writes nothing) or import (confirm True: validates again, adds only the ok rows, source import). A
    bad header, or more than 200 rows, is one error on field `csv`; every row has its own status ok, existing or error."""
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff"), newline=""))
    try:
        header = reader.fieldnames or []
        wrong = [c for c in header if c not in COLUMNS] + [f"missing {c}" for c in REQUIRED if c not in header]
        if wrong or len(set(header)) != len(header):
            raise DomainError("invalid_argument", f"the header must use these columns: {', '.join(COLUMNS)} ({', '.join(wrong) or 'a column repeats'})", field="csv")
        data = list(reader)
    except csv.Error as exc:
        raise DomainError("invalid_argument", f"not a readable CSV file: {exc}", field="csv") from None
    if len(data) > MAX_ROWS:
        raise DomainError("invalid_argument", f"at most {MAX_ROWS} rows per file; this has {len(data)}", field="csv")
    today, default, seen, out = today_of(k, now), preferences(k.home)["subscription_currency"], set(), []
    for line, row in enumerate(data, 2):
        if not any(isinstance(v, str) and v.strip() for v in row.values()):
            continue
        try:
            raw, state = _cells(row)
            p = check(raw, today, raw.get("currency", default))
            key = keys.subscription_key(p["name"], p["currency"], p["interval_count"], p["interval_unit"])
            known = one(k.store, "subscription", key)
            dup = key in seen or known is not None and not known["payload"].get("forgotten")
            seen.add(key)
            result = {"line": line, "status": "existing" if dup else "ok", "name": p["name"]}
            if confirm and not dup:
                add(k, raw, source="import", now=now)
                if state != "active":
                    set_state(k, one(k.store, "subscription", key)["id"], state, now)
        except FieldError as exc:
            result = {"line": line, "status": "error", "field": exc.field, "error": str(exc)}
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
