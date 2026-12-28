"""Kernel acceptance part: 1.0.42 locale and region (midnight with the user's words, money in any currency, other-language fail-quiet, weekend days,
clock style, secrets in other languages). Synthetic data; times relative to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403
from datetime import date  # noqa: E402


def _valid_pref(**fields):
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, check_preferences
    try:
        check_preferences({**DEFAULT_PREFERENCES, **fields})
        return True
    except ValueError:
        return False


def _valid_work(days):
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, check_preferences
    try:
        check_preferences({**DEFAULT_PREFERENCES, "work_days": days})
        return True
    except ValueError:
        return False


def part_v0142_locale(base):
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES
    from hermes_muse.kernel import brief, claims, commitments, companion, dated, offers, subscriptions, touch

    n = [0]
    clock = [T0]

    def world(prefs=None):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        home = make_home(base / f"w{n[0]}", {"start_hour": 0, "end_hour": 23, **(prefs or {})})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host

    k, host = world()
    tz = k.tz()
    midnight = datetime(2026, 12, 3, 0, tzinfo=tz).timestamp()
    nine = datetime(2026, 12, 3, 9, tzinfo=tz).timestamp()
    check("1.0.42 midnight: an explicit 00:00 stays a timed midnight when the user's words are another script or accented, or name midnight in a listed language",
          all(commitments.settle(midnight, "2026-12-03T00:00", tz, said) == (midnight, True)
              for said in ("rappelle-moi à minuit", "ذكرني منتصف الليل", "recuérdame a medianoche", "Erinnere mich um Mitternacht", "remind me at 12am", "напомни в полночь")), None)
    check("1.0.42 midnight: plain ASCII words with no midnight word still read a model's T00:00 as a bare date (09:00)",
          commitments.settle(midnight, "2026-12-03T00:00", tz, "pay the bill due 27.12.2026") == (nine, False), None)
    check("1.0.42 midnight: a date with no time part is still a date (09:00), and a code value with no words keeps the 09:00 rule",
          commitments.settle(midnight, "2026-12-03", tz, "recuérdame el jueves", 9) == (nine, False)
          and commitments.settle(midnight, "2026-12-03T00:00", tz, "") == (nine, False), None)

    check("1.0.42 money: a whole-number price in any ISO currency or common symbol is a price, a day of the month is not",
          all(subscriptions.amount_in(q, a) for q, a in (("5000 KRW", "5000"), ("SEK 99.50", "99.50"), ("SEK 99 a month", "99"), ("49 kr a month", "49"), ("₹499 monthly", "499"), ("TRY 120/mo", "120")))
          and not subscriptions.amount_in("on the 15th", "15"), None)
    check("1.0.42 money: a dated title drops any currency amount, a plain word next to a number stays",
          dated.plain("Renews 300 AED SEK 99.50 ₩5000 49€ team of 5") == "Renews team of 5"
          and dated.plain("Hotel 3 nights") == "Hotel 3 nights", dated.plain("Renews 300 AED SEK 99.50 ₩5000 49€ team of 5"))
    check("1.0.42 money: the subscription hint sees a code or symbol beside an amount",
          bool(companion.sub_hint("pago 12 CHF a month")) and bool(companion.sub_hint("₩9900 per month")) and not companion.sub_hint("I have 5 and 6 apples"), None)
    check("1.0.42 sensitive: health, money, belief and document statements in the covered languages are refused, ordinary ones are not",
          all(claims.sensitive(t) for t in ("Tengo problemas de salud", "Je suis à l'hôpital", "Mein Gehalt ist hoch", "моя зарплата", "मेरा वेतन",
                                            "Il mio stipendio", "Minha senha é 4821", "Hastaneye gidiyorum", "IBAN DE89 3704 0044 0532 0130 00"))
          and not any(claims.sensitive(t) for t in ("Ich mag Katzen", "Me gusta el café", "Voglio andare al mare", "I like green tea")), None)
    samples = ("ho due figli e un cane", "Il libro costa due euro", "debo comprar leche mañana por la tarde", "ذكرني بشراء الحليب غدا", "Ich muss heute Abend noch einkaufen",
               "j'ai fini mon travail", "mi hijo ha terminado la tarea", "ho finito il lavoro", "أنهيت المهمة")
    check("1.0.42 other languages: the English reminder, goal-done and promise heuristics stay quiet (Italian \"due\" is two), English still triggers",
          not any(companion.TIME_HINT.search(t) or companion.FINISHED.search(t) or companion.PROMISE.search(t) for t in samples)
          and all(companion.TIME_HINT.search(t) for t in ("the form is due on the 14th", "rent is due tomorrow", "it's due 5 Jan", "we need to talk tonight")), None)

    # -- work days: a Sunday-to-Thursday week (Friday and Saturday off) ------------------------------------------------------------------------------
    k2, _ = world({"work_days": [6, 0, 1, 2, 3], "briefing": True, "briefing_days": "weekdays", "clock": "12h"})
    tz = k2.tz()
    fri = datetime(2026, 10, 30, 12, tzinfo=tz)  # a Friday
    names = lambda t: [n for n, *_ in brief.started(k2, preferences(k2.home), t)]
    from hermes_muse.kernel.common import preferences, work_days
    check("1.0.42 work days: a weekdays Briefing is skipped on a Friday and Saturday off, sent on Sunday", work_days(k2.home) == (6, 0, 1, 2, 3)
          and not names(fri.timestamp()) and not names((fri + timedelta(days=1)).timestamp()) and names((fri + timedelta(days=2)).timestamp()), None)
    one_rep = commitments.extras({"repeat": "weekdays"}, datetime(2026, 10, 28, 9, tzinfo=tz).timestamp(), tz, work_days(k2.home))["repeat"]  # a Wednesday
    nxt = lambda after: datetime.fromtimestamp(commitments.next_due(datetime(2026, 10, 28, 9, tzinfo=tz).timestamp(), one_rep, after, tz), tz)
    check("1.0.42 work days: an every-weekday repeat goes Thursday, then skips Friday and Saturday to Sunday; the default week still skips Saturday and Sunday",
          nxt(datetime(2026, 10, 28, 10, tzinfo=tz).timestamp()).weekday() == 3 and nxt(datetime(2026, 10, 29, 10, tzinfo=tz).timestamp()).weekday() == 6
          and "work" not in commitments.extras({"repeat": "weekdays"}, datetime(2026, 10, 28, 9, tzinfo=tz).timestamp(), tz)["repeat"]
          and datetime.fromtimestamp(commitments.next_due(datetime(2026, 10, 30, 9, tzinfo=tz).timestamp(), {"every": "weekdays", "at": "09:00"},
                                                          datetime(2026, 10, 30, 10, tzinfo=tz).timestamp(), tz), tz).weekday() == 0, None)
    check("1.0.42 work days: keep-in-touch offers land on a day off (Friday here), and every day worked still gives a time",
          datetime.fromtimestamp(touch.reach_at(k2, datetime(2026, 10, 27, 12, tzinfo=tz).timestamp(), None), tz).weekday() == 4, None)
    k3, _ = world({"work_days": [0, 1, 2, 3, 4, 5, 6]})
    check("1.0.42 work days: with seven work days an offer is still made", touch.reach_at(k3, T0, None) > T0, None)
    bad = [h for h in ([], [0, 0], [7], ["1"]) if _valid_work(h)]
    check("1.0.42 work days: none, a repeat, out of range or a string is refused", not bad, bad)

    # -- clock style -----------------------------------------------------------------------------------------------------------------------------
    at = datetime(2026, 10, 31, 20, 0, tzinfo=tz)
    item = [{"do": "remind", "args": {"what": "Pack", "due_at": at.timestamp(), "timed": True}}]
    check("1.0.42 clock: by default (null) each place keeps its old format (offers 12-hour); 24h and 12h make them all alike",
          offers.clock(at) == "8 PM" and offers.when(at.timestamp(), T0, tz) == "Sat 8 PM"
          and offers.labeled(item, T0, tz)[0]["label"] == "Remind me Sat 8 PM"
          and offers.clock(at, "24h") == "20:00" and offers.when(at.timestamp(), T0, tz, style="24h") == "Sat 20:00"
          and offers.labeled(item, T0, tz, "24h")[0]["label"] == "Remind me Sat 20:00" and offers.labeled(item, T0, tz, "12h")[0]["label"] == "Remind me Sat 8 PM", None)
    check("1.0.42 clock: a button made before the setting (no style) keeps its 12-hour words", offers._label({"do": "remind", "args": {"what": "x", "due_at": at.timestamp(), "timed": True}}, T0, tz, False) == "Remind me Sat 8 PM", None)
    pay = {"what": "Pack", "due_at": at.timestamp(), "timed": True}
    check("1.0.42 clock: a reminder confirmation and a heads-up keep 24-hour by default and follow 12h when chosen",
          commitments.confirm(pay, tz, T0).endswith("at 20:00") and commitments.confirm(pay, tz, T0, "24h").endswith("at 20:00")
          and commitments.confirm(pay, tz, T0, "12h").endswith("at 8 PM"), None)
    check("1.0.42 clock: the preference defaults to null and accepts only null, 24h and 12h",
          DEFAULT_PREFERENCES["clock"] is None and all(_valid_pref(clock=v) for v in (None, "24h", "12h")) and not any(_valid_pref(clock=v) for v in ("am", 12, "")), None)

    # -- review fixes ----------------------------------------------------------------------------------------------------------------------------
    check("1.0.42 money: the common codes match in lower case as they did before (12 usd a month, 12 eur/month, usd 12)",
          all(subscriptions.amount_in(q, "12") for q in ("I pay 12 usd a month", "12 eur/month", "usd 12", "12 EUR", "EUR12"))
          and bool(companion.sub_hint("I pay 12 usd a month")) and bool(companion.MONEY_RE.search("usd 12")), None)
    check("1.0.42 money: a code before a number needs a decimal or a recurring cue (TOP 10 picks, COP 30 flight, ALL 3 done, 3 all done are not prices); number then code is unchanged",
          not any(subscriptions.amount_in(q, n) for q, n in (("TOP 10 picks", "10"), ("COP 30 flight", "30"), ("ALL 3 done", "3"), ("3 all done", "3"), ("10 top", "10")))
          and all(dated.plain(t) == t for t in ("TOP 10 picks", "COP 30 flight", "ALL 3 done"))
          and not companion.MONEY_RE.search("TOP 10 picks") and subscriptions.amount_in("5000 KRW", "5000"), None)
    day3 = datetime(2026, 12, 3, 0, tzinfo=tz).timestamp()
    check("1.0.42 midnight: a smart apostrophe, an emoji or an accent does not make the model's T00:00 a timed midnight; another script's letters do",
          commitments.settle(day3, "2026-12-03T00:00", tz, "I\u2019ll pay rent tomorrow \U0001F600 caf\u00e9") == (nine, False)
          and commitments.settle(day3, "2026-12-03T00:00", tz, "\u0630\u0643\u0631\u0646\u064a") == (day3, True), None)
    check("1.0.42 reminder offer: English wording as in 1.0.41 (must, due today), Italian two stays quiet",
          all(companion.TIME_HINT.search(t) for t in ("Rent is due today", "I must call the bank", "it is due soon", "due now"))
          and not companion.TIME_HINT.search("ho due figli"), None)
    check("1.0.42 sensitive: word-boundaries on the new stems (Maastricht, saludos, Steuerung pass), hashes pass, a real IBAN with its checksum is refused",
          not any(claims.sensitive(t) for t in ("Maastricht trip", "saludos amigo", "Steuerung der Heizung", "5d41402abc4b2a76b9719d911017c592",
                                                "da39a3ee5e6b4b0d3255bfef95601890afd80709", "DE89 ABCD EFGH IJKL MNOP QR", "AB12 CDEF GHIJ KLMN OPQR", "мы долго ждали"))
          and all(claims.sensitive(t) for t in ("my iban is DE89 3704 0044 0532 0130 00", "GB82WEST12345698765432", "mein Gehalt", "моя зарплата", "долг 100")), None)
    from hermes_muse.host.sessions import redact as _redact
    check("1.0.42 secrets: a branch, a path and camelCase after a label are left alone; a long random value is redacted",
          all(_redact(t) == t for t in ("branch: feature/AddLoginPage2Support", "note: AddLoginPageSupportForUsers2", "path: src/aB3dE5gH7jK9mN1pQ3sTuV7w9/x"))
          and "[REDACTED]" in _redact("Zugang: aB3dE5gH7jK9mN1pQ3sTuV7w9x"), None)
    from hermes_muse.kernel import calendar_view, day as _day
    when = datetime(2026, 12, 3, 15, 0, tzinfo=tz).timestamp()
    check("1.0.42 clock: the calendar and day hints and the meeting fact check follow 12h/24h and keep the old 24-hour strings by default",
          calendar_view._local(when, tz, k)[1] == "15:00" and calendar_view._local(when, tz, k2)[1] == "3 PM" and calendar_view._local(when, tz)[1] == "15:00"
          and _day._clock(when, tz) == "15:00" and _day._clock(when, tz, "12h") == "3 PM" and _day._clock(when, tz, "24h") == "15:00", None)
    return k
