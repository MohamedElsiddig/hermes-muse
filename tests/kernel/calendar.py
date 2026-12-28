"""Kernel acceptance part: 1.0.4 calendar view (the build brief's section 8 "Calendar merge" fixture on top of the subscription fixture)
and the logo matcher, synthetic data only; today is frozen at 2026-12-24, a fixed UTC+4 zone."""
from zoneinfo import ZoneInfo

from kernel._common import *  # noqa: E402,F401,F403

DUBAI = ZoneInfo("Etc/GMT-4")


def part_calendar(base):
    from hermes_muse.kernel import calendar_view as cal, commitments, dates, followups, subscriptions as subs

    def local(y, m, d, hour=12):
        return datetime(y, m, d, hour, tzinfo=DUBAI).timestamp()

    clock = [local(2026, 12, 24)]

    def world(name, **prefs):
        (base / name).mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        return Kernel(make_home(base / name, {"subscriptions": True, "renewals": True, "ordinary_per_day": None, **prefs}), adapter=host, clock=lambda: clock[0])

    def add(k, name, amount, day, **more):
        return subs.add(k, {"name": name, "amount": amount, "interval_count": 1, "interval_unit": "month", "next_date": day, **more}, source="chat", now=clock[0])[0]

    def view(k, month="2026-12"):
        return cal.month(k, month, clock[0])

    def of(v, kind=None):
        return [i for i in v["items"] if kind in (None, i["kind"])]

    def titles(v, ids):
        by = {i["id"]: i for i in v["items"]}
        return [by[i]["title"] for i in ids]

    k = world("merge")
    for name, amount, day in (("Spotify", "12.99", "2026-12-18"), ("Figma", "16.00", "2026-12-21"), ("Dropbox", "11.99", "2026-12-24"), ("Netflix", "17.99", "2026-12-28")):
        add(k, name, amount, day)
    rent = commitments.add(k, "chat:rent", what="Pay rent", due_at=local(2026, 12, 26, 9), timed=True, now=clock[0])
    pk = k.build_packet("patrol", clock[0])
    k.observe(pk["id"], "mail:work", [{"title": "iCloud", "upstream_id": "i1", "dated": {"type": "renews", "at": local(2026, 12, 30)}}], now=clock[0])
    dates.add(k, "chat:sam", label="Sam birthday", month=12, day=31, kind="birthday", now=clock[0])
    slug = goals.create(k, title="Ship the report", criteria="done", session_id="s1", by="user", now=clock[0], extra={"deadline": local(2026, 12, 27)})["goal_id"]
    v = view(k)
    by_day = {(i["date"], i["kind"]): i for i in v["items"]}
    check("calendar merge: December lists all four kinds on their days (subscriptions 18, 21, 24, 28; rent 26 09:00; iCloud 30; Sam 31; goal 27)",
          [(i["date"][8:], i["kind"]) for i in v["items"]] == [("18", "subscription"), ("21", "subscription"), ("24", "subscription"), ("26", "reminder"), ("27", "goal"),
                                                              ("28", "subscription"), ("30", "renewal"), ("31", "date")]
          and by_day[("2026-12-26", "reminder")]["time"] == "09:00" and by_day[("2026-12-30", "renewal")]["says"] == "Renews", [(i["date"], i["kind"]) for i in v["items"]])
    check("calendar merge: the total stays $29.98 (only subscriptions count), labelled Remaining this month, monthly equivalent $58.97",
          v["label"] == "Remaining this month" and [t["text"] for t in v["totals"]] == ["USD 29.98"] and [t["text"] for t in v["monthly_equivalent"]] == ["USD 58.97"] and not v["empty"], v["totals"])
    check("calendar merge: Spotify and Figma are paid, Dropbox (today) and Netflix are not; the amounts are code-made text",
          [i["paid"] for i in of(v, "subscription")] == [True, True, False, False] and of(v, "subscription")[3]["amount"] == "17.99" and of(v, "subscription")[3]["logo"] == "netflix", None)
    check("calendar merge: Upcoming is Dropbox, Pay rent, Ship the report, Netflix, iCloud, Sam birthday",
          titles(v, v["upcoming"]) == ["Dropbox", "Pay rent", "Ship the report", "Netflix", "iCloud", "Sam birthday"], titles(v, v["upcoming"]))
    check("calendar merge: each kind carries its filter group and the actions the existing routes offer (reminder done/snooze/drop on its entity id, renewal done/drop/track with name and date only, date drop, goal open/done/cancel on its slug)",
          {i["kind"]: i["group"] for i in v["items"]} == {"subscription": "money", "reminder": "reminders", "goal": "goals", "renewal": "reminders", "date": "reminders"}
          and by_day[("2026-12-26", "reminder")]["ref"] == rent["id"] and by_day[("2026-12-26", "reminder")]["actions"] == ["done", "snooze", "drop"]
          and by_day[("2026-12-30", "renewal")]["actions"] == ["done", "drop", "track"] and by_day[("2026-12-30", "renewal")]["track"] == {"name": "iCloud", "next_date": "2026-12-30"}
          and by_day[("2026-12-31", "date")]["actions"] == ["drop"] and by_day[("2026-12-31", "date")]["date_kind"] == "birthday"
          and by_day[("2026-12-27", "goal")]["ref"] == slug and by_day[("2026-12-27", "goal")]["actions"] == ["open", "done", "cancel"]
          and "amount" not in by_day[("2026-12-30", "renewal")], None)
    jan = view(k, "2027-01")
    check("calendar merge: January is Due in January $58.97 with the four subscriptions on 18, 21, 24, 28 and nothing paid; going back to December gives $29.98",
          jan["label"] == "Due in January" and [t["text"] for t in jan["totals"]] == ["USD 58.97"] and [i["date"][8:] for i in of(jan, "subscription")] == ["18", "21", "24", "28"]
          and not any(i["paid"] for i in jan["items"]) and not jan["current"] and view(k)["totals"][0]["minor"] == 2998
          and view(k, "2026-11")["label"] == "Paid in November" and of(view(k, "2026-11")) == [], jan["totals"])
    check("calendar merge: the filter groups split the month (money = subscriptions only, goals = the goal, reminders = rent, iCloud, Sam)",
          {g: [i["title"] for i in v["items"] if i["group"] == g] for g in ("money", "goals", "reminders")}
          == {"money": ["Spotify", "Figma", "Dropbox", "Netflix"], "goals": ["Ship the report"], "reminders": ["Pay rent", "iCloud", "Sam birthday"]}, None)

    # a goal past its deadline and still open: red (overdue), first in Upcoming of the current month; done hides it
    late = goals.create(k, title="Draft the Q1 plan", criteria="done", session_id="s1", by="user", now=clock[0], extra={"deadline": local(2026, 12, 20)})["goal_id"]
    w = view(k)
    flag = next(i for i in w["items"] if i["title"] == "Draft the Q1 plan")
    old = goals.create(k, title="Old goal", criteria="done", session_id="s1", by="user", now=clock[0], extra={"deadline": local(2026, 11, 3)})["goal_id"]
    x = view(k)
    check("calendar merge: an open goal past its deadline is overdue, and Upcoming lists overdue goals first (also one from an earlier month, which has no day in December)",
          flag["overdue"] is True and flag["date"] == "2026-12-20" and titles(w, w["upcoming"])[0] == "Draft the Q1 plan" and not next(i for i in w["items"] if i["title"] == "Ship the report")["overdue"]
          and titles(x, x["upcoming"])[:2] == ["Old goal", "Draft the Q1 plan"] and "Old goal" not in titles(view(k, "2027-01"), view(k, "2027-01")["upcoming"]), titles(x, x["upcoming"]))
    goals.update(k, late, {"status": "done", "evidence": "shipped"}, by="user", now=clock[0])
    goals.update(k, old, {"status": "cancelled"}, by="user", now=clock[0])
    y = view(k)
    check("calendar merge: marking the goal done (or cancelling it) hides its flag", "Draft the Q1 plan" not in [i["title"] for i in y["items"]] and "Old goal" not in titles(y, y["upcoming"]), titles(y, y["upcoming"]))

    # a deadline date that belongs to a cancelled goal is no upcoming date; one with no goal stays
    dates.add(k, "chat:old", label="Old goal deadline", month=12, day=29, kind="deadline", now=clock[0])
    dates.add(k, "chat:free", label="Visa form deadline", month=12, day=29, kind="deadline", now=clock[0])
    t = [i["title"] for i in view(k)["items"] if i["kind"] == "date"]
    check("calendar merge: a deadline date of a cancelled goal is not listed, one without a goal is", "Old goal deadline" not in t and "Visa form deadline" in t, t)

    # a reminder marked Done from the calendar goes; Undo brings it back
    followups.act(k, rent["id"], "done", clock[0])
    gone = "Pay rent" not in [i["title"] for i in view(k)["items"]]
    followups.act(k, rent["id"], "undo", clock[0])
    check("calendar merge: Done on the reminder (the follow-ups route) removes it, Undo brings it back", gone and "Pay rent" in [i["title"] for i in view(k)["items"]], None)

    # the iCloud subscription covers the mail renewal: one item, the subscription
    add(k, "iCloud", "2.99", "2026-12-30")
    z = view(k)
    on30 = [(i["kind"], i["title"]) for i in z["items"] if i["date"] == "2026-12-30"]
    check("calendar merge: adding the iCloud subscription (monthly, 30 Dec) turns the mail item into that one subscription item, and the total counts it",
          on30 == [("subscription", "iCloud")] and [t["text"] for t in z["totals"]] == ["USD 32.97"], on30)
    off = world("off-mail", renewals=True)
    pko = off.build_packet("patrol", clock[0])
    off.observe(pko["id"], "mail:work", [{"title": "Hulu", "upstream_id": "h1", "dated": {"type": "renews", "at": local(2026, 12, 30)}}], now=clock[0])
    shown = [i["title"] for i in of(view(off), "renewal")]
    off_prefs = Kernel(make_home(base / "off-mail-home", {"renewals": False, "ordinary_per_day": None}), adapter=off.adapter, clock=lambda: clock[0], store=off.store)
    check("calendar merge: a mail renewal shows with the switch on and is hidden with it off (same Store)",
          shown == ["Hulu"] and of(view(off_prefs), "renewal") == [], [shown, of(view(off_prefs), "renewal")])

    # a repeating reminder gives one item per occurrence, only the current one has actions; forgotten and closed rows never show
    wk = world("series")
    extra = commitments.extras({"repeat": "week"}, local(2026, 12, 28, 18), wk.tz())
    series = commitments.add(wk, "chat:gym", what="Gym", due_at=local(2026, 12, 28, 18), timed=True, extra=extra, now=clock[0])
    s = view(wk, "2027-01")
    check("calendar series: a weekly reminder shows every Monday of January, only the current occurrence (28 Dec) offers actions, and later occurrences carry none",
          [i["date"][8:] for i in of(s, "reminder")] == ["04", "11", "18", "25"] and all(i["actions"] == [] for i in of(s, "reminder"))
          and of(view(wk), "reminder")[0]["actions"] == ["done", "snooze", "drop"] and of(view(wk), "reminder")[0]["series"] is True, [i["date"] for i in of(s, "reminder")])
    # a spaced review is one item, not a daily series; a malformed repeat cannot break the month
    sp = world("spaced")
    due = local(2026, 12, 29, 9)
    commitments.add(sp, "chat:spaced", what="Keep Spanish fresh", due_at=due, timed=True, extra=commitments.extras({"repeat": "spaced"}, due, sp.tz()), now=clock[0])
    bd = local(2026, 12, 30, 9)
    bad = commitments.add(sp, "chat:bad", what="Broken series", due_at=bd, timed=True, extra=commitments.extras({"repeat": "week"}, bd, sp.tz()), now=clock[0])
    patch(sp.store, bad["id"], payload={"repeat": {"at": "09:00"}}, reason="test", now=clock[0])  # a row some other writer left malformed
    svw, sjan = view(sp), view(sp, "2027-01")
    check("calendar series: a spaced review is one item (also in later months, where it has none) and a malformed repeat shows its current occurrence only, the month still renders",
          [i["title"] for i in of(svw, "reminder")] == ["Keep Spanish fresh", "Broken series"] and of(sjan, "reminder") == [], [i["title"] for i in of(svw, "reminder")])
    # with `subscriptions` off the calendar, like the tick, does not let a subscription cover the mail renewal
    nosub = world("cover-off", subscriptions=False)
    pkc = nosub.build_packet("patrol", clock[0])
    nosub.observe(pkc["id"], "mail:work", [{"title": "iCloud", "upstream_id": "i1", "dated": {"type": "renews", "at": local(2026, 12, 30)}}], now=clock[0])
    add(nosub, "iCloud", "2.99", "2026-12-30")
    check("calendar merge: with the subscriptions switch off the mail renewal is not covered (both items show, as the tick agrees)",
          sorted(k_ for k_, _ in [(i["kind"], i["title"]) for i in view(nosub)["items"] if i["date"] == "2026-12-30"]) == ["renewal", "subscription"], None)
    # a second currency stays on its own line; the profile currency leads
    two = world("two", subscription_currency="USD")
    add(two, "Desk", "40.00", "2026-12-29", currency="AED")
    add(two, "Netflix", "17.99", "2026-12-28")
    t = view(two)
    only_aed = world("only-aed")
    add(only_aed, "Desk", "40.00", "2026-12-29", currency="AED")
    check("calendar totals: the profile currency leads and a second currency follows on its own line (never converted); only AED means AED alone",
          [x["text"] for x in view(two)["totals"]] == ["USD 17.99", "AED 40.00"] and [x["text"] for x in view(only_aed)["totals"]] == ["AED 40.00"], t["totals"])
    empty = view(world("empty"))
    check("calendar empty: no subscription and nothing else is a zero total in the profile currency, no items", empty["empty"] and empty["items"] == [] and empty["upcoming"] == [] and empty["totals"][0]["text"] == "USD 0.00", empty["totals"])
    def bad(m):
        try:
            cal.parse_month(m)
        except ValueError as exc:
            return "YYYY-MM" in str(exc)
        return False
    check("calendar month: a bad month names the form", all(bad(m) for m in ("2026-13", "2026-1", "x", "", None, "0000-01")) and cal.parse_month("2026-12") == (2026, 12), None)
    paused = world("paused")
    p1 = add(paused, "Dropbox", "11.99", "2026-12-24")
    subs.set_state(paused, p1["id"], "paused", clock[0])
    check("calendar manage list: paused rows leave the calendar but stay in the Manage list; the list has the summary and the active count",
          of(view(paused)) == [] and [r["state"] for r in cal.subscription_list(paused, clock[0])["items"]] == ["paused"] and cal.subscription_list(paused, clock[0])["summary"]["active"] == 0, None)
    # reading writes nothing
    before = [(e["id"], e["version"]) for kind in ("subscription", "commitment", "goal", "dated", "annual_date", "notice") for e in k.store.query(kind)]
    view(k), view(k, "2027-01"), cal.subscription_list(k, clock[0])
    check("calendar view: reading writes nothing", before == [(e["id"], e["version"]) for kind in ("subscription", "commitment", "goal", "dated", "annual_date", "notice") for e in k.store.query(kind)], None)
    part_logos()
    return k


def part_logos():
    from hermes_muse import logos
    cases = (("YouTube Premium", "youtube"), ("Google One", "google"), ("Paramount+", "paramountplus"), ("Proton VPN", "protonvpn"), ("Proton Mail", "protonmail"),
             ("X Premium", "x"), ("Twitter", "x"), ("Max", "hbomax"), ("HBO", "hbomax"), ("iCloud+", "icloud"), ("Claude Pro", "claude"), ("NÉTFLIX", "netflix"),
             ("Apple Music", "applemusic"), ("Xbox", None), ("Gym membership", None), ("Adobe Creative Cloud", None), ("", None), (None, None),
             # the live misses: a brand as a word, the most specific of several (icloud over apple), aliases, and brands Simple Icons does not carry
             ("Anthropic Claude", "anthropic"), ("Claude Max", "claude"), ("OpenCode", "opencode"), ("Opencode Zen", "opencode"), ("Zoho", "zoho"), ("Zoho Mail", "zoho"),
             ("Apple iCloud", "icloud"), ("Apple One", "apple"), ("Apple TV+", "appletv"), ("Google Drive 2TB", "googledrive"), ("Gemini Advanced", "googlegemini"),
             ("PS Plus", "playstation"), ("Notion AI", "notion"), ("Cursor Pro", "cursor"), ("Amazon Prime", None), ("OpenAI", None), ("ChatGPT Plus", None),
             ("Microsoft 365", None), ("Adobe", None), ("Canva", None), ("LinkedIn", None), ("Disney+", None), ("Prime Video", None), ("ChatGPT Max", None),
             # false-positive guards: a key inside a longer word, and short keys, never match
             ("Netflix Premium", "netflix"), ("Openai Cloud", None), ("Duplex rent", None), ("Spring water", None), ("Otherwise Ltd", None), ("Kickstarter", None), ("Xbox Game Pass", None), ("Maximum gym", None))
    got = [(n, logos.slug(n)) for n, _ in cases]
    check("logos: exact slugs, aliases (googleone, max, hbo, twitter, xpremium), the longest key of 4+ characters that is a word, a start or (6+) inside the name wins (Anthropic Claude, Apple iCloud is icloud not apple), accents fold, short keys match the whole name only (Xbox is not X, Duplex is not plex), and brands Simple Icons lacks stay None",
          got == list(cases), [g for g, c in zip(got, cases) if g != c])
    data = logos.data()
    check("logos: 269 bundled icons, each with a hex colour and a path; every alias and quick pick resolves to a bundled icon",
          len(data["icons"]) == 269 and all(len(v["hex"]) == 6 and v["path"][:1] in ("M", "m") for v in data["icons"].values())
          and all(a in data["icons"] for a in data["aliases"].values()) and all(logos.slug(p["name"]) in data["icons"] for p in data["picks"]), None)
    check("logos: every quick pick carries the slug the matcher gives its name, so the browser never matches names itself",
          all(p.get("slug") == logos.slug(p["name"]) for p in data["picks"]), [p["name"] for p in data["picks"] if p.get("slug") != logos.slug(p["name"])])
