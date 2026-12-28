"""Kernel acceptance part: 1.0.42 locale and region (midnight with the user's words, money in any currency, other-language fail-quiet, weekend days,
clock style, secrets in other languages). Synthetic data; times relative to the pinned test clock T0 (2026-10-29 10:00 UTC, a Thursday)."""
from kernel._common import *  # noqa: E402,F401,F403
from datetime import date  # noqa: E402


def _valid_work(days):
    from hermes_muse.kernel.common import DEFAULT_PREFERENCES, check_preferences
    try:
        check_preferences({**DEFAULT_PREFERENCES, "work_days": days})
        return True
    except ValueError:
        return False


def part_v0142_locale(base):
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
          all(subscriptions.amount_in(q, a) for q, a in (("5000 KRW", "5000"), ("SEK 99", "99"), ("49 kr a month", "49"), ("₹499 monthly", "499"), ("TRY 120", "120")))
          and not subscriptions.amount_in("on the 15th", "15"), None)
    check("1.0.42 money: a dated title drops any currency amount, a plain word next to a number stays",
          dated.plain("Renews 300 AED SEK 99 ₩5000 49€ team of 5") == "Renews team of 5"
          and dated.plain("Hotel 3 nights") == "Hotel 3 nights", dated.plain("Renews 300 AED SEK 99 ₩5000 49€ team of 5"))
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
    check("1.0.42 clock: 24h by default, 12h on request, in offer labels and the day word",
          offers.clock(at) == "20:00" and offers.clock(at, "12h") == "8 PM" and offers.when(at.timestamp(), T0, tz) == "Sat 20:00"
          and offers.when(at.timestamp(), T0, tz, style="12h") == "Sat 8 PM"
          and offers.labeled([{"do": "remind", "args": {"what": "Pack", "due_at": at.timestamp(), "timed": True}}], T0, tz)[0]["label"] == "Remind me Sat 20:00"
          and offers.labeled([{"do": "remind", "args": {"what": "Pack", "due_at": at.timestamp(), "timed": True}}], T0, tz, "12h")[0]["label"] == "Remind me Sat 8 PM", None)
    check("1.0.42 clock: a button made before the setting (no style) keeps its 12-hour words", offers._label({"do": "remind", "args": {"what": "x", "due_at": at.timestamp(), "timed": True}}, T0, tz, False) == "Remind me Sat 8 PM", None)
    check("1.0.42 clock: a reminder confirmation follows the style",
          commitments.confirm({"what": "Pack", "due_at": at.timestamp(), "timed": True}, tz, T0, "12h").endswith("at 8 PM")
          and commitments.confirm({"what": "Pack", "due_at": at.timestamp(), "timed": True}, tz, T0).endswith("at 20:00"), None)

    from hermes_muse.host.sessions import redact
    check("1.0.42 secrets: a password or key labelled in another language, a provider token shape and a long mixed value after any label are redacted",
          all("[REDACTED]" in redact(t) for t in ("Passwort: Hund1234x", "mot de passe: correcthorse", "contraseña = abc12345", "كلمة المرور: 12ab34cd", "пароль: qwerty123",
                                                  "Meine Zugangsdaten: aB3dE5gH7jK9mN1pQ3sT", "key sk_live_abcdefghijklmnop1234")), None)
    check("1.0.42 secrets: prose, URLs, commit hashes and short numbers are left alone",
          all(redact(t) == t for t in ("Ich mag Katzen und Hunde: 1234567", "See https://example.com/path/aB3dE5gH7jK9mN1pQ3sT here", "token: when",
                                       "commit: 3f2a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f2a", "Das Passwort ist wichtig")), None)
    from hermes_muse.kernel import brief as _brief
    check("1.0.42 brief: a title with no Latin letters, or with the ISO date in it, gets no English day suffix; an English one without a day still does",
          _brief.names_day("اجتماع", date(2026, 11, 2), date(2026, 10, 30)) and _brief.names_day("Pago 2026-11-02", date(2026, 11, 2), date(2026, 10, 30))
          and not _brief.names_day("Pay rent", date(2026, 11, 2), date(2026, 10, 30)), None)
    return k
