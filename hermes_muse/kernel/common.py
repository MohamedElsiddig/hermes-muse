"""Helpers shared by the kernel business modules: CAS patch, managed-file headers, preferences, clipping."""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from .. import fence_rules
from .store import machine

H, D = 3600, 86400

# Money, one place (1.0.42): any ISO 4217 code (upper case, next to a number) or a common currency symbol; no region is assumed.
CURRENCY_CODES = tuple("AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWL".split())
CURRENCY_SYMBOLS = "$€£¥₹₩₽₺₪₫฿₴₦₱₡₲₸₼₾₵₭₮₨"
_COMMON, _ANY = "USD|EUR|GBP|AED|CAD|AUD|JPY|CHF|SAR|INR", "|".join(CURRENCY_CODES)
# Number then code ("5000 KRW"): the ten codes people write most match in any case ("12 usd"), the others only in capitals ("3 all" is not money).
MONEY_CODE = f"(?:{_COMMON}|(?-i:{_ANY}))"


def money_code_first(number, cue):
    """Code then number: the ten common codes ("usd 12", "EUR12") as before; any other code only with a decimal ("SEK 99.50") or a recurring `cue`
    after the number, so "TOP 10 picks" and "COP 30 flight" are not prices. Three capture groups, one of them is the number."""
    return rf"\b(?:(?:{_COMMON})\s?({number})|(?-i:{_ANY})\s?(?:(\d[\d,]{{0,15}}\.\d{{2}})\b|({number})(?=\s?{cue})))"
MONEY_SYMBOL = f"[{CURRENCY_SYMBOLS}]"
PREFIX = "<!-- hermes-muse "
DEFAULT_PREFERENCES = {"start_hour": 9, "end_hour": 22, "start_minute": 0, "end_minute": 0, "ordinary_per_day": None, "time_sensitive_per_day": 3, "urgent_per_day": 2,
                       "blocked_topics": [], "brief": False, "deliver": None, "goal_dormant_days": 3, "goal_fade_days": 3,
                       "fade_question": None, "daily_max": 3, "min_gap_minutes": 180, "bundle_max": 3,
                       "proactive": True, "recheck": "off", "shadow": False, "editions": False, "edition_editor": "off",
                       "topic_pause_after": 2, "topic_pause_days": 14, "lookback": False, "ingest": False,
                       "usage_probe": False, "token_daily_max": None, "native_ui": False, "weather_context": False, "fence": True, "fence_allow": None,
                       "fence_jobs": {}, "fence_commands": [], "fence_tools": [], "fence_web_jobs": list(fence_rules.WEB_JOBS),
                       "checkin_enabled": False, "checkin_time": "09:00", "checkin_days": "daily", "midday_checkin": False,
                       "midday_time": "13:00", "evening_lookahead": False, "evening_time": "20:30", "checkin_all_clear": False,
                       "timed_reminders_quiet_hours": True, "meeting_prep": False, "meeting_capture": False, "reply_debt": False,
                       "runway": False, "drafts": False, "interactive": True, "fence_hq": False,
                       "keep_in_touch": False, "decision_review": False, "renewals": False, "subscriptions": True, "subscription_discovery": True, "logo_fetch": True, "routines": True, "subscription_currency": "USD", "travel": False, "background_model": None, "background_provider": None,
                       "briefing": False, "briefing_time": None, "briefing_midday": None, "briefing_evening": None, "briefing_days": "daily",
                       "briefing_live": True, "briefing_all_clear": False, "briefing_weekly": None, "calendar_guard": False, "checks": [],
                       "work_days": [0, 1, 2, 3, 4], "clock": None}
# The nine keys the Briefing replaced (v0.9.9). They stay valid in old files and are read as aliases; the first write of a briefing* key drops them.
LEGACY_BRIEFING = ("brief", "checkin_enabled", "checkin_time", "checkin_days", "midday_checkin", "midday_time", "evening_lookahead",
                   "evening_time", "checkin_all_clear")
# "How chatty" presets (decision D39): the one table the first-run setup and the Dashboard's preset buttons share.
PACE = {"Quiet": {"daily_max": 1, "min_gap_minutes": 240, "bundle_max": 2, "ordinary_per_day": 5, "time_sensitive_per_day": 2, "urgent_per_day": 1},
        "Normal": {"daily_max": 3, "min_gap_minutes": 180, "bundle_max": 3, "ordinary_per_day": None, "time_sensitive_per_day": 3, "urgent_per_day": 2},
        "Chatty": {"daily_max": 6, "min_gap_minutes": 60, "bundle_max": 4, "ordinary_per_day": None, "time_sensitive_per_day": 6, "urgent_per_day": 3}}
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def header(text):
    """JSON metadata on the first line of a managed Muse file, or None."""
    first = text.partition("\n")[0].strip()
    if not (first.startswith(PREFIX) and first.endswith(" -->")):
        return None
    try:
        value = json.loads(first[len(PREFIX):-4])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def render(record, body):
    return (PREFIX + json.dumps(record, ensure_ascii=False, allow_nan=False) + " -->\n" + body).encode()


def check_preferences(prefs):
    """Validate effective preferences; raises ValueError on invalid metadata instead of guessing."""
    ranges = (("start_hour", 0, 23), ("end_hour", 0, 24), ("urgent_per_day", 0, 50), ("min_gap_minutes", 0, 1440),
              ("bundle_max", 1, 5), ("topic_pause_after", 0, 10), ("topic_pause_days", 8, 90))
    bools = ("brief", "proactive", "shadow", "editions", "lookback", "ingest", "usage_probe", "native_ui", "weather_context", "checkin_enabled",
             "midday_checkin", "evening_lookahead", "checkin_all_clear", "timed_reminders_quiet_hours",
             "meeting_prep", "meeting_capture", "reply_debt", "runway", "drafts", "interactive", "fence_hq",
             "keep_in_touch", "decision_review", "renewals", "subscriptions", "subscription_discovery", "logo_fetch", "routines", "travel", "briefing", "briefing_live", "briefing_all_clear", "calendar_guard")
    modes = (("recheck", "off", ("off", "shadow", "on")), ("edition_editor", "off", ("off", "shadow", "on")),
             ("checkin_days", "daily", ("daily", "weekdays")), ("briefing_days", "daily", ("daily", "weekdays")),
             ("clock", None, (None, "24h", "12h")))
    ok = {k: type(prefs[k]) is int and low <= prefs[k] <= high for k, low, high in ranges}
    for n in ("start_minute", "end_minute"):
        ok[n] = type(prefs.get(n, 0)) is int and prefs.get(n, 0) in (0, 15, 30, 45)
    ok["end_minute"] = ok["end_minute"] and not (prefs["end_hour"] == 24 and prefs.get("end_minute", 0))  # 24:15 is not a time
    ok["daily_max"] = prefs["daily_max"] is None or type(prefs["daily_max"]) is int and 0 <= prefs["daily_max"] <= 50
    ok.update({k: prefs[k] is None or type(prefs[k]) is int and prefs[k] >= 0 for k in ("ordinary_per_day", "time_sensitive_per_day")})
    ok["blocked_topics"] = isinstance(prefs["blocked_topics"], list) and all(isinstance(t, str) for t in prefs["blocked_topics"])
    ok.update({n: type(prefs.get(n, DEFAULT_PREFERENCES[n])) is bool for n in bools})
    ok.update({n: prefs.get(n, default) in allowed for n, default, allowed in modes})
    ok.update({n: isinstance(prefs.get(n, DEFAULT_PREFERENCES[n]), str) and bool(CLOCK.fullmatch(prefs.get(n, DEFAULT_PREFERENCES[n])))
               for n in ("checkin_time", "midday_time", "evening_time")})
    ok.update({n: prefs.get(n) is None or isinstance(prefs[n], str) and bool(CLOCK.fullmatch(prefs[n]))
               for n in ("briefing_time", "briefing_midday", "briefing_evening")})
    ok["subscription_currency"] = isinstance(prefs.get("subscription_currency"), str) and bool(re.fullmatch(r"[A-Z]{3}", prefs["subscription_currency"]))
    days = prefs.get("work_days", DEFAULT_PREFERENCES["work_days"])  # Monday is 0; at least one, so "weekdays" always has a day
    ok["work_days"] = isinstance(days, list) and 1 <= len(days) == len(set(days)) and all(type(d) is int and 0 <= d <= 6 for d in days)
    ok["briefing_weekly"] = prefs.get("briefing_weekly") is None or type(prefs["briefing_weekly"]) is int and 0 <= prefs["briefing_weekly"] <= 6
    ok["token_daily_max"] = (prefs.get("token_daily_max") is None
                             or type(prefs["token_daily_max"]) is int and 0 <= prefs["token_daily_max"] <= 10_000_000)
    for n in ("background_model", "background_provider"):  # Hermes writes both as one plain string each (cron `model`, `provider`)
        v = prefs.get(n)
        ok[n] = v is None or isinstance(v, str) and 0 < len(v) <= 200 and v.isprintable() and not any(c.isspace() for c in v)
    ok["background_provider"] = ok["background_provider"] and (prefs.get("background_provider") is None or prefs.get("background_model") is not None)
    bad = [n for n, good in ok.items() if not good]
    from .fence import BUILTINS, HQ  # imported here: fence reads these preferences
    wrong = fence_rules.problem(prefs, BUILTINS, tuple(HQ)) or fence_rules.checks_problem(prefs)
    if wrong:
        raise ValueError(f"PROACTIVE_PREFERENCES.md {wrong[0]} {wrong[1]}; notices wait until it is repaired")
    if bad:
        raise ValueError(f"PROACTIVE_PREFERENCES.md metadata is invalid ({', '.join(bad)}); notices wait until it is repaired")
    if prefs.get("briefing"):  # a slot outside the waking window would only ever wait for it
        start, end = window(prefs)
        for name in ("briefing_time", "briefing_midday", "briefing_evening"):
            clock = prefs.get(name)
            if clock is not None and not _inside(start, end, int(clock[:2]) * 60 + int(clock[3:])):
                raise ValueError(f"{name} {clock} is outside the waking window "
                                 f"{start // 60:02d}:{start % 60:02d} to {end // 60:02d}:{end % 60:02d}; move the time or the window")
    return prefs


def work_days(home):
    """The profile's working days as a tuple of weekday numbers (Monday is 0): the `work_days` preference, Monday to Friday when it cannot be read."""
    try:
        return tuple(preferences(home)["work_days"])
    except ValueError:
        return tuple(DEFAULT_PREFERENCES["work_days"])


def clock_style(home):
    """The profile's `clock` preference: None (as before 1.0.42, each place keeps its own format), "24h" or "12h"; None when it cannot be read."""
    try:
        return preferences(home)["clock"]
    except ValueError:
        return None


def clock_text(at, style=None, legacy="24h"):
    """A time of day for the user: 18:30 (24h) or 6:30 PM (12h; 8 PM on the hour, 12 PM noon, 12 AM midnight). `style` None keeps
    the format this place always had (`legacy`). `at` is a datetime or time."""
    if (style or legacy) == "12h":
        return f"{at.hour % 12 or 12}{f':{at.minute:02d}' if at.minute else ''} {'AM' if at.hour < 12 else 'PM'}"
    return f"{at.hour:02d}:{at.minute:02d}"


def window(prefs):
    """The waking window as (start, end) minutes after local midnight; the one place start_hour/start_minute are read."""
    return (prefs["start_hour"] * 60 + prefs.get("start_minute", 0), prefs["end_hour"] * 60 + prefs.get("end_minute", 0))


def _inside(start, end, minute):  # circular [start, end); start == end is the whole day
    return start <= minute < end if start < end else minute >= start or minute < end


def awake(prefs, local):
    """Whether a profile-local datetime falls in the waking window, to the minute."""
    return _inside(*window(prefs), local.hour * 60 + local.minute)


def opening(prefs, local):
    """The next waking-window start after `local` (profile-local datetime)."""
    start = window(prefs)[0]
    at = local.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
    return at if at > local else at + timedelta(days=1)


def effective(stored):
    """Defaults, then the stored header, with each briefing* key the file lacks read from the legacy brief and check-in keys
    (a file holding none of them is new: plain defaults; `brief` mirrors `briefing`). Nothing is written; a brief-only file stays code-only (no live part)."""
    if not any(n in stored for n in LEGACY_BRIEFING):
        return {**DEFAULT_PREFERENCES, **stored, "brief": stored.get("briefing", DEFAULT_PREFERENCES["briefing"])}
    old = {**DEFAULT_PREFERENCES, **stored}
    on = old["checkin_enabled"]
    moved = {"briefing": old["brief"] or on, "briefing_time": old["checkin_time"] if on else None,
             "briefing_midday": old["midday_time"] if old["midday_checkin"] and on else None,
             "briefing_evening": old["evening_time"] if old["evening_lookahead"] and on else None,
             "briefing_days": old["checkin_days"], "briefing_live": on, "briefing_all_clear": old["checkin_all_clear"] and on}
    out = {**old, **{n: v for n, v in moved.items() if n not in stored}}
    return {**out, "brief": out["briefing"]}  # `brief` reads as the master switch: the current Dashboard switch shows it until the Briefing card replaces it


def preferences(home):
    """PROACTIVE_PREFERENCES.md header over defaults; invalid metadata blocks delivery rather than guessing."""
    try:
        stored = header((Path(home) / "muse" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8"))
    except FileNotFoundError:
        stored = {}
    if stored is None:
        raise ValueError("PROACTIVE_PREFERENCES.md metadata is invalid; notices wait until it is repaired")
    return check_preferences(effective(stored))


def patch(store, entity_id, to_state=None, *, reason, payload=None, deadline=None, expect=None, now=None):
    """One CAS step inside a write transaction, so it cannot lose a race; None when the entity left `expect`.

    `payload` may be a function of the current entity (read-modify-write); a caller-owned deadline carries over.
    """
    with store.atomic():
        current = store.get(entity_id)
        if current is None or (expect and current["state"] not in expect):
            return None
        to_state = to_state or current["state"]
        ttl = machine(current["kind"]).ttl
        if deadline is None and to_state in ttl and ttl[to_state][0] is None:
            deadline = current["deadline"]
        data = payload(current) if callable(payload) else payload
        return store.transition(entity_id, to_state, state=current["state"], version=current["version"],
                                reason=reason, payload=data, deadline=deadline, now=now)


def one(store, kind, natural_key):
    """Latest entity with this natural key."""
    rows = store.query(kind, natural_key=natural_key, limit=1)
    return rows[0] if rows else None


def one_line(value, limit):
    return " ".join(str(value or "").split())[:limit]


def clip(text, limit):
    """Head and tail of `text` within `limit` characters."""
    text = str(text or "")
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n…[{len(text) - limit} chars omitted]…\n{text[-half:]}"


def local_midnight(now, tz):
    return datetime.fromtimestamp(now, tz).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def local_day(now, tz):
    return datetime.fromtimestamp(now, tz).date().isoformat()


def count_today(store, name, now, tz, limit):
    """Increment the per-day counter `name` unless it reached `limit`; True when incremented."""
    day = local_day(now, tz)
    with store.atomic():
        counts = store.meta(name, {})
        if counts.get(day, 0) >= limit:
            return False
        store.set_meta(name, {day: counts.get(day, 0) + 1})
    return True
