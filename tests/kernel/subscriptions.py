"""Kernel acceptance part: 1.0.3 subscriptions (the maths and the build brief's fixture, reminders, the F10 overlap, the Briefing line,
forget and revive, CSV import and export), synthetic data only; today is frozen at 2026-12-24, a fixed UTC+4 zone."""
import csv
import io
from datetime import date
from zoneinfo import ZoneInfo

from kernel._common import *  # noqa: E402,F401,F403

DUBAI = ZoneInfo("Etc/GMT-4")


def part_subscriptions(base):
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import brief, dated, subscriptions as subs
    from hermes_muse.kernel.common import one

    def local(y, m, d, hour=12):
        return datetime(y, m, d, hour, tzinfo=DUBAI).timestamp()

    clock = [local(2026, 12, 24)]

    def world(name, **prefs):
        (base / name).mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        return Kernel(make_home(base / name, {"subscriptions": True, "ordinary_per_day": None, **prefs}), adapter=host, clock=lambda: clock[0]), host

    def add(k, name, amount, day, unit="month", count=1, now=None, **more):
        return subs.add(k, {"name": name, "amount": amount, "interval_count": count, "interval_unit": unit, "next_date": day, **more},
                        source="chat", now=now or clock[0])[0]

    def rule(anchor, unit="month", count=1, amount=1000, currency="USD"):
        a = date.fromisoformat(anchor)
        return {"anchor": anchor, "anchor_day": a.day, "interval_unit": unit, "interval_count": count, "amount_minor": amount, "currency": currency}

    def refused(fn, field):
        try:
            fn()
        except subs.FieldError as exc:
            return exc.field == field and field in str(exc)
        return False

    def reminders(k):
        return [n for n in k.store.query("notice") if n["payload"].get("topic") == notifier.SUBSCRIPTIONS_TOPIC]

    # -- the brief's fixture: four monthly USD rows, today 24 Dec -------------------------------------------
    k, host = world("fixture")
    for name, amount, day in (("Spotify", "12.99", "2026-12-18"), ("Figma", "16.00", "2026-12-21"), ("Dropbox", "11.99", "2026-12-24"),
                              ("Netflix", "17.99", "2026-12-28")):
        add(k, name, amount, day)
    s = subs.summary(k, clock[0])
    check("subs fixture: December remaining $29.98, monthly equivalent $58.97, upcoming Dropbox then Netflix, next renewal Dropbox today",
          s["label"] == "Remaining this month" and [t["text"] for t in s["totals"]] == ["USD 29.98"]
          and [t["text"] for t in s["monthly_equivalent"]] == ["USD 58.97"] and [u["name"] for u in s["upcoming"]] == ["Dropbox", "Netflix"]
          and s["next_renewal"]["name"] == "Dropbox" and s["next_renewal"]["date"] == "2026-12-24", s)
    ps, today = [e["payload"] for e in subs.active(k)], date(2026, 12, 24)
    jan = subs.month_total(ps, 2027, 1, today)
    check("subs fixture: January is due $58.97 on Jan 18, 21, 24 and 28; going back to December gives $29.98 again",
          jan == ("Due in January", {"USD": 5897}) and sorted(d.day for p in ps for d in subs.occurrences(p, date(2027, 1, 1), date(2027, 2, 1))) == [18, 21, 24, 28]
          and subs.month_total(ps, 2026, 12, today) == ("Remaining this month", {"USD": 2998}), jan)
    check("subs fixture: a month before the first renewal is empty (nothing before the anchor), and a past month counts whole",
          subs.month_total(ps, 2026, 11, today) == ("Paid in November", {}) and subs.month_total(ps, 2026, 12, date(2027, 1, 5)) == ("Paid in December", {"USD": 5897}), None)
    twelve = subs.next_12_months(ps, today)
    check("subs fixture: next 12 months starts with the remaining December, then whole months",
          len(twelve) == 12 and twelve[0] == ("2026-12", {"USD": 2998}) and twelve[1] == ("2027-01", {"USD": 5897}) and twelve[-1][0] == "2027-11", twelve[:2])

    # -- the date maths ---------------------------------------------------------------------------------
    jan31 = rule("2027-01-31")
    check("subs maths: Jan 31 monthly clamps to Feb 28 2027 and comes back to Mar 31; Jan 31 2028 goes to Feb 29",
          [subs.nth(jan31, i).isoformat() for i in (1, 2)] == ["2027-02-28", "2027-03-31"] and subs.nth(rule("2028-01-31"), 1).isoformat() == "2028-02-29", None)
    leap = rule("2028-02-29", "year")
    check("subs maths: yearly Feb 29 2028 goes to Feb 28 2029 and back to Feb 29 2032",
          [subs.nth(leap, i).isoformat() for i in (1, 4)] == ["2029-02-28", "2032-02-29"], None)
    check("subs maths: quarterly Dec 15 goes to Mar 15, Jun 15, Sep 15",
          [subs.nth(rule("2026-12-15", count=3), i).isoformat() for i in (1, 2, 3)] == ["2027-03-15", "2027-06-15", "2027-09-15"], None)
    check("subs maths: weekly and biweekly cross the year end",
          [d.isoformat() for d in subs.occurrences(rule("2026-12-28", "week"), date(2026, 12, 28), date(2027, 1, 12))] == ["2026-12-28", "2027-01-04", "2027-01-11"]
          and [d.isoformat() for d in subs.occurrences(rule("2026-12-28", "week", 2), date(2026, 12, 28), date(2027, 1, 12))] == ["2026-12-28", "2027-01-11"], None)
    wrong = []
    for r in (jan31, leap, rule("2026-12-15", count=3), rule("2026-12-28", "week", 2), rule("2026-03-30", "month", 5), rule("2024-02-29", "year", 2)):
        brute, i = [], 0
        while len(brute) < 40:
            brute.append(subs.nth(r, i))
            i += 1
        first = date.fromisoformat(r["anchor"])
        for step in range(-5, 2200, 13):
            day = first + timedelta(days=step)
            want = next((d for d in brute if d >= day), None)
            if want is not None and subs.next_on_or_after(r, day) != want:
                wrong.append((r, day))
    check("subs maths: next_on_or_after agrees with stepping through nth for every rule shape", not wrong, wrong[:2])
    yearly = rule("2027-03-10", "year", amount=12000)
    check("subs maths: a yearly plan is due only in its month and gives 1/12 per month",
          subs.month_total([yearly], 2027, 3, today)[1] == {"USD": 12000} and subs.month_total([yearly], 2027, 1, today)[1] == {}
          and subs.monthly_equivalent([yearly]) == {"USD": 1000} and subs.monthly_equivalent([rule("2027-01-01", "week", amount=1200)]) == {"USD": 5200}, None)
    mixed = [rule("2027-01-05", amount=1000), rule("2027-01-06", amount=4000, currency="AED")]
    check("subs maths: AED and USD stay separate and are never converted", subs.month_total(mixed, 2027, 1, today)[1] == {"USD": 1000, "AED": 4000}
          and subs.monthly_equivalent(mixed) == {"USD": 1000, "AED": 4000}, None)
    check("subs maths: money() is the one formatter, with the currency's own decimals",
          subs.money(1299, "USD") == "USD 12.99" and subs.money(1500, "JPY") == "JPY 1500" and subs.money(1500, "KWD") == "KWD 1.500", None)

    # -- paused and cancelled rows project nothing; reactivation rolls forward ----------------------------
    netflix = one(k.store, "subscription", subs.keys.subscription_key("Netflix", "USD", 1, "month"))
    subs.set_state(k, netflix["id"], "paused", clock[0])
    check("subs state: a paused row leaves the totals and the upcoming list",
          [t["text"] for t in subs.summary(k, clock[0])["totals"]] == ["USD 11.99"], subs.summary(k, clock[0])["totals"])
    check("subs state: paused -> same state is unchanged, cancelled -> paused is refused, cancelled -> active works",
          subs.set_state(k, netflix["id"], "paused", clock[0])[1] == "unchanged" and subs.set_state(k, netflix["id"], "cancelled", clock[0])[1] == "changed"
          and subs.summary(k, clock[0])["totals"][0]["minor"] == 1199, None)
    try:
        subs.set_state(k, netflix["id"], "paused", clock[0])
        cancelled_pause = False
    except ValueError:
        cancelled_pause = True
    later = local(2027, 2, 1)
    subs.set_state(k, netflix["id"], "active", later)
    back = k.store.get(netflix["id"])
    check("subs state: a cancelled row cannot be paused; reactivating after its date rolls the anchor to the next renewal (28 Feb), keeping day 28",
          cancelled_pause and back["state"] == "active" and back["payload"]["anchor"] == "2027-02-28" and back["payload"]["anchor_day"] == 28, back["payload"])

    # -- validation: every error names its field ----------------------------------------------------------
    good = {"name": "Test", "amount": "1.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-30"}
    chk = lambda **more: (lambda: subs.check({**good, **more}, today, "USD"))  # noqa: E731
    check("subs check: floats, signs, exponents and more decimals than the currency allows are refused",
          refused(chk(amount=12.99), "amount") and refused(chk(amount="-1"), "amount") and refused(chk(amount="1e3"), "amount")
          and refused(chk(amount="1.234"), "amount") and refused(chk(amount="100.5", currency="JPY"), "amount")
          and subs.check({**good, "amount": "1.234", "currency": "KWD"}, today, "USD")["amount_minor"] == 1234, None)
    check("subs check: the interval, the date window and the colour are validated",
          refused(chk(interval_count=0), "interval_count") and refused(chk(interval_count=61), "interval_count") and refused(chk(interval_unit="day"), "interval_unit")
          and refused(chk(next_date="2026-02-30"), "next_date") and refused(chk(next_date="2024-01-01"), "next_date") and refused(chk(next_date="2035-01-01"), "next_date")
          and refused(chk(next_date="20261230"), "next_date") and refused(chk(color="#FFF"), "color") and refused(chk(heads_up_days=31), "heads_up_days")
          and refused(chk(auto_renew="yes"), "auto_renew") and refused(chk(currency="usd"), "currency") and refused(chk(surprise=1), "surprise")
          and refused(lambda: subs.check({k_: v for k_, v in good.items() if k_ != "amount"}, today, "USD"), "amount"), None)
    check("subs check: a card number is refused in the payment label and notes, a label such as Visa 4321 is fine",
          refused(chk(payment_label="4111 1111 1111 1111"), "payment_label") and refused(chk(notes="card 4111-1111-1111-1111"), "notes")
          and subs.check({**good, "payment_label": "Visa 4321"}, today, "USD")["payment_label"] == "Visa 4321", None)
    check("subs check: a name is redacted and 1 to 80 characters; today's window allows a date a few days back",
          refused(chk(name=""), "name") and refused(chk(name="x" * 81), "name") and subs.check({**good, "next_date": "2026-12-18"}, today, "USD")["anchor"] == "2026-12-18", None)

    # -- add: idempotent, the user's own add revives ------------------------------------------------------
    again, result = subs.add(k, {**good, "name": "Spotify", "amount": "12.99", "next_date": "2026-12-18"}, source="chat", now=clock[0])
    other = subs.add(k, {**good, "name": "spotify!", "amount": "9.00", "next_date": "2027-01-02"}, source="dashboard", now=clock[0])
    check("subs add: the same name, currency and interval returns the existing row; letters and digits decide the name",
          result == "existing" and other[1] == "existing" and other[0]["id"] == again["id"] and other[0]["payload"]["amount_minor"] == 1299, result)
    check("subs add: without a currency the preference is used", add(k, "Gym", "30.00", "2026-12-30")["payload"]["currency"] == "USD"
          and subs.add(k, {**good, "name": "Local", "currency": "AED"}, source="chat", now=clock[0])[0]["payload"]["currency"] == "AED", None)
    spotify = again

    # -- update ---------------------------------------------------------------------------------------------
    up, did = subs.update(k, spotify["id"], {"amount": "13.99"}, clock[0])
    check("subs update: an amount edit changes amount_minor, keeps the key; the same value again is unchanged",
          did == "updated" and up["payload"]["amount_minor"] == 1399 and up["natural_key"] == spotify["natural_key"]
          and subs.update(k, spotify["id"], {"amount": "13.99"}, clock[0])[1] == "unchanged", up["payload"])
    check("subs update: a new currency needs an amount; an unknown id is not found",
          refused(lambda: subs.update(k, spotify["id"], {"currency": "EUR"}, clock[0]), "amount")
          and subs.update(k, spotify["id"], {"currency": "EUR", "amount": "13.99"}, clock[0])[0]["payload"]["currency"] == "EUR", None)
    try:
        subs.update(k, "subscription:nope", {"notes": "x"}, clock[0])
        missing = False
    except KeyError:
        missing = True
    check("subs update: an unknown id is KeyError", missing, None)

    # -- reminders ---------------------------------------------------------------------------------------
    r, host_r = world("reminders")
    n1 = add(r, "Netflix", "17.99", "2026-12-28")
    n2 = add(r, "Hulu", "9.00", "2026-12-28")
    add(r, "Later", "5.00", "2027-02-10")
    clock[0] = local(2026, 12, 21, 3)
    r.tick()
    check("subs reminders: the 7-day lead (21 Dec) is drafted once per renewal; a second tick adds none",
          len(reminders(r)) == 2 and r.tick() and len(reminders(r)) == 2, [n["natural_key"] for n in reminders(r)])
    first = reminders(r)[0]
    check("subs reminders: code topic, evidence is the row id, key subscription:<id>:<date>:<lead>, held for the waking hours, expiry at the end of that day",
          first["payload"]["topic"] == "muse-subscriptions" and first["payload"]["evidence"] in ([n1["id"]], [n2["id"]])
          and first["natural_key"] in (f"subscription:{n1['id']}:2026-12-28:7", f"subscription:{n2['id']}:2026-12-28:7")
          and first["payload"]["next_eligible"] >= local(2026, 12, 21, 9) and first["deadline"] <= local(2026, 12, 22, 0) + 1, [first["payload"], first["deadline"]])
    clock[0] = local(2026, 12, 27, 12)
    r.tick()
    new = [n for n in reminders(r) if n["natural_key"].endswith(":1")]
    texts = sorted(n["payload"]["text"] for n in new)
    check("subs reminders: the 1-day lead says renews tomorrow, the amount and that Muse never changes anything",
          len(new) == 2 and texts[0].startswith("Hulu renews tomorrow (Monday 28 Dec): USD 9.00. Keep it or cancel it, your call; I can't change subscriptions.")
          and "Netflix renews tomorrow" in texts[1] and "USD 17.99" in texts[1], texts)
    msg = run_deliver(r, host_r)
    check("subs reminders: same-day renewals are separate notices that muse-deliver joins into one message", "Hulu renews" in msg and "Netflix renews" in msg and msg.count("USD") >= 2, msg)
    clock[0] = local(2026, 12, 28, 12)
    r.tick()
    check("subs reminders: nothing is drafted on the day itself (a lead is only 7 or 1 days before), and a missed lead is never sent late",
          len(reminders(r)) == 4, len(reminders(r)))
    off, _ = world("off", subscriptions=False)
    clock[0] = local(2026, 12, 24)
    add(off, "Netflix", "17.99", "2026-12-28")
    clock[0] = local(2026, 12, 27, 12)
    off.tick()
    check("subs reminders: with the switch off nothing is drafted, the Renewals line is empty and rows are still stored",
          reminders(off) == [] and subs.brief_line(off, clock[0], DUBAI) == [] and len(off.store.query("subscription")) == 1, None)
    # an edit withdraws the unsent reminders of that row, and the new date makes a new key
    e, host_e = world("edit")
    clock[0] = local(2026, 12, 24)
    row = add(e, "Cloud", "5.00", "2026-12-31", heads_up_days=7)
    e.tick()
    held = reminders(e)
    subs.update(e, row["id"], {"next_date": "2027-01-15"}, clock[0])
    check("subs reminders: a new date withdraws the unsent reminder, and it is drafted afresh for the new date",
          len(held) == 1 and e.store.get(held[0]["id"])["state"] == "withdrawn", [n["state"] for n in held])
    clock[0] = local(2027, 1, 14, 12)
    e.tick()
    check("subs reminders: the reminder for the new date comes on its lead day", any(n["natural_key"].endswith("2027-01-15:1") for n in reminders(e)), [n["natural_key"] for n in reminders(e)])
    # reactivation after a missed date sends nothing late
    clock[0] = local(2026, 12, 24)
    late = add(e, "Paused", "3.00", "2026-12-25", now=clock[0])
    subs.set_state(e, late["id"], "paused", clock[0])
    clock[0] = local(2027, 3, 1)
    subs.set_state(e, late["id"], "active", clock[0])
    before = len(reminders(e))
    e.tick()
    check("subs reminders: reactivating past the anchor rolls forward and drafts no late reminder",
          e.store.get(late["id"])["payload"]["anchor"] == "2027-03-25" and len(reminders(e)) == before, e.store.get(late["id"])["payload"]["anchor"])

    # -- F10 overlap -----------------------------------------------------------------------------------------
    f, host_f = world("overlap", renewals=True)
    clock[0] = local(2026, 12, 24)
    pk = f.build_packet("patrol", clock[0])
    f.observe(pk["id"], "mail:work", [{"title": "iCloud+ plan renews", "upstream_id": "i1", "dated": {"type": "renews", "at": local(2026, 12, 30)}}], now=clock[0])
    icloud = add(f, "iCloud", "2.99", "2026-12-30")
    clock[0] = local(2026, 12, 29, 12)
    f.tick()
    said = [n for n in f.store.query("notice") if n["payload"].get("topic") in (notifier.DATES_TOPIC, notifier.SUBSCRIPTIONS_TOPIC) and n["state"] != "withdrawn"]
    check("subs F10: a renewal a subscription covers is reminded once, by the subscription, and the Follow-ups row is gone",
          [n["payload"]["topic"] for n in said] == ["muse-subscriptions"] and dated.items(f, clock[0]) == [], [(n["payload"]["topic"], n["natural_key"]) for n in said])
    subs.set_state(f, icloud["id"], "paused", clock[0])
    f.tick()
    check("subs F10: pausing the subscription brings the F10 reminder back, and the Follow-ups row too",
          any(n["natural_key"].startswith("dated:") for n in f.store.query("notice")) and len(dated.items(f, clock[0])) == 1, None)
    g, _ = world("overlap-off", renewals=True, subscriptions=False)
    clock[0] = local(2026, 12, 24)
    pk = g.build_packet("patrol", clock[0])
    g.observe(pk["id"], "mail:work", [{"title": "iCloud renews", "upstream_id": "i1", "dated": {"type": "renews", "at": local(2026, 12, 30)}}], now=clock[0])
    add(g, "iCloud", "2.99", "2026-12-30")
    check("subs F10: with subscriptions off the mail row is not silenced, and a name under 3 letters or 4 days away never matches",
          len(dated.items(g, clock[0])) == 1 and not subs.covers([rule("2026-12-30") | {"name": "AB"}], "AB plan renews", date(2026, 12, 30))
          and not subs.covers([rule("2026-12-30") | {"name": "iCloud"}], "iCloud renews", date(2026, 12, 20))
          and subs.covers([rule("2026-12-30") | {"name": "iCloud"}], "iCloud+ plan renews", date(2026, 12, 27)), None)

    # -- the Briefing line ---------------------------------------------------------------------------------
    clock[0] = local(2026, 12, 24)
    check("subs brief: one Renewals line for today and the next 3 days, from code; Gym (30 Dec) is out of range",
          subs.brief_line(k, clock[0], DUBAI) == ["Renewals: Dropbox USD 11.99 today"], subs.brief_line(k, clock[0], DUBAI))
    clock[0] = local(2026, 12, 26)
    check("subs brief: two days later both 28 Dec renewals are named, by date then name, and the morning Briefing sections carry the line",
          subs.brief_line(r, clock[0], DUBAI) == ["Renewals: Hulu USD 9.00 Mon 28 Dec; Netflix USD 17.99 Mon 28 Dec"]
          and subs.brief_line(r, clock[0], DUBAI)[0] in brief.sections(r, clock[0], DUBAI, "morning", []), subs.brief_line(r, clock[0], DUBAI))

    # -- forget and revive ---------------------------------------------------------------------------------
    clock[0] = local(2026, 12, 21, 3)
    h, host_h = world("forget")
    clock[0] = local(2026, 12, 24)
    doomed = add(h, "Secretflix", "17.99", "2026-12-28", notes="my notes")
    clock[0] = local(2026, 12, 27, 12)
    h.tick()
    note = reminders(h)[0]
    records.forget(h, h.store.get(doomed["id"]), now=clock[0])
    gone = h.store.get(doomed["id"])
    check("subs forget: the row is scrubbed and cancelled, a tombstone is left, the reminder text is blanked and nothing is listed",
          gone["state"] == "cancelled" and gone["payload"]["name"] == "" and gone["payload"]["amount_minor"] is None and gone["payload"]["notes"] == ""
          and one(h.store, "tombstone", doomed["natural_key"]) is not None and "Secretflix" not in notifier.text_of(h.store.get(note["id"])["payload"])
          and h.store.get(note["id"])["state"] in ("withdrawn", "superseded", "expired") and subs.summary(h, clock[0])["upcoming"] == []
          and subs.export_csv(h.store.query("subscription"), date(2026, 12, 27)).count("\n") == 1, [gone["payload"], h.store.get(note["id"])["state"]])
    revived, how = subs.add(h, {**good, "name": "Secretflix", "amount": "18.50", "next_date": "2026-12-29"}, source="chat", now=clock[0])
    check("subs forget: the user's own later add brings the row back, new payload, same id, tombstone kept",
          how == "revived" and revived["id"] == doomed["id"] and revived["state"] == "active" and revived["payload"]["amount_minor"] == 1850
          and not revived["payload"]["forgotten"] and one(h.store, "tombstone", doomed["natural_key"]) is not None, revived["payload"])

    # -- CSV -------------------------------------------------------------------------------------------------
    c, _ = world("csv")
    clock[0] = local(2026, 12, 24)
    add(c, "Existing", "1.00", "2026-12-30")
    head = ",".join(subs.COLUMNS)
    body = ("\ufeff" + head + "\r\n"
            "Alpha,12.99,USD,1,month,2026-12-30,,Fun,#aabbcc,Visa 4321,note,true,5\r\n"
            "Beta,abc,USD,1,month,2026-12-30,,,,,,,\r\n"
            "Existing,1.00,USD,1,month,2026-12-30,,,,,,,\r\n"
            "Gamma,50,AED,1,year,2027-03-01,paused,,,,,false,\r\n"
            "Alpha,12.99,USD,1,month,2026-12-30,,,,,,,\r\n"
            "Delta,5.00,USD,x,month,2026-12-30,,,,,,,\r\n")
    preview = subs.import_csv(c, body, False, clock[0])
    status = {r["line"]: r["status"] for r in preview["rows"]}
    check("subs csv: a preview reports ok, error and existing per line with the field of an error, and writes nothing",
          status == {2: "ok", 3: "error", 4: "existing", 5: "ok", 6: "existing", 7: "error"} and preview["counts"] == {"ok": 2, "existing": 2, "error": 2}
          and preview["rows"][1]["field"] == "amount" and preview["rows"][5]["field"] == "interval_count" and len(c.store.query("subscription")) == 1, preview)
    done = subs.import_csv(c, body, True, clock[0])
    rows = {e["payload"]["name"]: e for e in c.store.query("subscription")}
    check("subs csv: confirm imports only the ok rows (source import), a non-active state is applied, and the same file again imports nothing",
          done["counts"] == {"ok": 2, "existing": 2, "error": 2} and set(rows) == {"Existing", "Alpha", "Gamma"} and rows["Alpha"]["payload"]["source"] == "import"
          and rows["Gamma"]["state"] == "paused" and rows["Gamma"]["payload"]["auto_renew"] is False and rows["Alpha"]["payload"]["heads_up_days"] == 5
          and subs.import_csv(c, body, True, clock[0])["counts"]["ok"] == 0, done["counts"])

    def header_error(text):
        try:
            subs.import_csv(c, text, False, clock[0])
        except DomainError as exc:
            return exc.details.get("field") == "csv"
        return False

    check("subs csv: an unknown or missing column, a repeated column and more than 200 rows are one whole-file error on csv",
          header_error("name,amount,evil\r\nA,1,2\r\n") and header_error("name,amount\r\nA,1\r\n") and header_error(head + ",name\r\n")
          and header_error(head + "\r\n" + "A,1.00,USD,1,month,2026-12-30,,,,,,,\r\n" * 201) and header_error(""), None)
    exported = subs.export_csv(c.store.query("subscription"), date(2026, 12, 24))
    parsed = list(csv.DictReader(io.StringIO(exported)))
    check("subs csv: the export lists every row in any state with its next renewal and imports back to the same rows",
          {r["name"] for r in parsed} == {"Existing", "Alpha", "Gamma"} and {r["name"]: r["state"] for r in parsed}["Gamma"] == "paused" and {r["name"]: r["amount"] for r in parsed}["Alpha"] == "12.99", parsed)
    c2, _ = world("csv2")
    again = subs.import_csv(c2, exported, True, clock[0])
    check("subs csv: an export imports back into an empty profile with no error",
          again["counts"] == {"ok": 3, "existing": 0, "error": 0} and len(c2.store.query("subscription")) == 3, again["counts"])
    c3, _ = world("csv3")
    add(c3, "=HYPERLINK(1)", "1.00", "2026-12-30")
    add(c3, "Plain", "2.00", "2026-12-30", notes="@home")
    cells = {row[0].lstrip("'"): row for row in csv.reader(io.StringIO(subs.export_csv(c3.store.query("subscription"), date(2026, 12, 24))))}
    check("subs csv: a cell a spreadsheet would run as a formula gets a leading apostrophe",
          cells["=HYPERLINK(1)"][0] == "'=HYPERLINK(1)" and cells["Plain"][10] == "'@home" and cells["Plain"][0] == "Plain", cells)

    # -- isolation ---------------------------------------------------------------------------------------------
    check("subs isolation: another profile sees none of these rows", len(c3.store.query("subscription")) == 2 and len(world("clean")[0].store.query("subscription")) == 0, None)
    clock[0] = local(2026, 12, 24)
    return k


def part_subscription_pickup(base):
    """1.0.3 natural pickup: the in-turn offer (its gates, one by one) and the intake suggestion (validation, notice, accept,
    duplicate, offered in the turn, switch off), synthetic data only."""
    import hashlib
    from hermes_muse.kernel import companion, subscriptions as subs, suggestions
    from hermes_muse.kernel.common import one
    from hermes_muse.kernel.store import keys as store_keys

    clock = [T0]

    def world(name, **prefs):
        (base / name).mkdir()
        host = FakeHost(lambda: clock[0])
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        home = make_home(base / name, {"start_hour": 0, "end_hour": 24, "ordinary_per_day": None, **prefs})
        return Kernel(home, adapter=host, clock=lambda: clock[0]), host, home

    def turn_of(host, ref="s1:1", machinery=False):
        host.sessions.live_turn = lambda session_id: {"ref": ref, "text": "", "machinery": machinery}

    def offer(k, host, text, ref="s1:1", history=(), taken=(), machinery=False, session="s1"):
        turn_of(host, ref, machinery)
        return companion.subscription_offer(k, session, text, list(history), clock[0], taken)

    k, host, home = world("offer")
    said = "I pay $15.99 a month for Netflix"
    hits = ["I pay $15.99 a month for Netflix", "My gym membership is 30.00 AED per month", "I just signed up for Notion", "it is €4,99/mo for the cloud plan",
            "I subscribed to a newsletter, 12 USD yearly"]
    misses = ["What is the weather like today?", "The budget is $5000 for the whole trip", "I need to renew the domain next week", "Thanks, that is great"]
    check("subs offer: the hint needs an amount and a recurring cue, or signed up for / subscribed to",
          all(companion.sub_hint(t) for t in hits) and not any(companion.sub_hint(t) for t in misses),
          [t for t in hits if not companion.sub_hint(t)] + [t for t in misses if companion.sub_hint(t)])
    first = offer(k, host, said)
    marks = k.store.meta(companion.SUB_OFFERS) or {}
    check("subs offer: a live private message gets the line once, with Not now first and subscription_create, and the message is marked (id and time only)",
          first and first.startswith("[Muse subscription offer]") and '["Not now","Yes","No","Change details"]' in first and "subscription_create" in first
          and list(marks) == ["s1:1"] and set(marks["s1:1"]) == {"at"} and offer(k, host, said) is None, marks)
    check("subs offer: a reply or another message in the same session within 10 minutes gets none, and after 10 minutes it does",
          offer(k, host, "I also pay $9.99 a month for Hulu", ref="s1:2") is None
          and (clock.__setitem__(0, T0 + 700) or offer(k, host, "I also pay $9.99 a month for Hulu", ref="s1:3")) is not None, None)
    clock[0] = T0
    gates = {}
    k2, h2, _ = world("offer-off", subscriptions=False)
    gates["switch off"] = offer(k2, h2, said)
    k3, h3, _ = world("offer-quiet", proactive=False)
    gates["proactive off"] = offer(k3, h3, said)
    k4, h4, _ = world("offer-blocked", blocked_topics=["muse-subscriptions"])
    gates["blocked topic"] = offer(k4, h4, said)
    k5, h5, _ = world("offer-gates")
    gates["machinery"] = offer(k5, h5, said, machinery=True)
    h5.sessions.live_turn = lambda session_id: None
    gates["no live row"] = companion.subscription_offer(k5, "s1", said, [], clock[0])
    gates["answers a Muse delivery"] = offer(k5, h5, said, history=[{"role": "user", "display_kind": "internal_notification",
                                                                    "content": '[Cronjob "muse-deliver" output — scheduled job]\n\nNetflix renews tomorrow'}])
    gates["budget"] = offer(k5, h5, said, taken=["x" * 1450])
    add_k, _ = subs.add(k5, {"name": "Netflix", "amount": "15.99", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-15"}, source="chat", now=clock[0])
    gates["names a tracked subscription"] = offer(k5, h5, said)
    check("subs offer: the switch, proactive, a blocked muse-subscriptions topic, a machinery turn, no live row, a reply to a delivery, a full budget and an already tracked name each give no offer and no mark",
          all(v is None for v in gates.values()) and not (k2.store.meta(companion.SUB_OFFERS) or {}) and not (k5.store.meta(companion.SUB_OFFERS) or {}), gates)
    host.add("s1", "user", said, T0)
    check("subs offer: companion.offered finds the message a subscription offer was made for, so the quote of subscription_create may come from it",
          (companion.offered(k, "s1", T0 + 60) or {}).get("text") == said and companion.offered(k, "s1", T0 + 1400) is None, companion.offered(k, "s1", T0 + 60))

    # -- intake suggestion ---------------------------------------------------------------------------------
    k, host, home = world("pickup")
    m1 = host.add("chat", "user", "I pay $15.99 a month for Netflix, it renews on 2026-11-15.", T0 - 100)
    m2 = host.add("chat", "user", "I pay for Spotify, about fifteen bucks a month.", T0 - 90)
    m3 = host.add("chat", "user", "I pay $9.00 a month for Hulu.", T0 - 80)
    m4 = host.add("chat", "user", "Netflix is $15.99 a month and renews 2026-11-15 as I said.", T0 - 70)
    m5 = host.add("chat", "user", "I pay $5.00 a month for Cloudy, renews 2026-11-20.", T0 - 60)
    m6 = host.add("chat", "user", "Still paying $15.99 a month for Netflix.", T0 - 10)
    k.tick()
    pk = k.build_packet("intake")
    sub = {"name": "Netflix", "amount": "15.99", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-15", "quote": "I pay $15.99 a month for Netflix"}
    submit = lambda ref, result: k.submit(pk["id"], [{"ref": ref, **result}])[0]  # noqa: E731
    check("subs pickup: the intake schema carries a subscription object with the amount and the quote required",
          packets.SCHEMAS["intake"]["properties"]["subscription"]["required"] == ["name", "amount", "interval_count", "interval_unit", "quote"], None)
    noamount = submit(m2, {"disposition": "saved", "subscription": {**sub, "name": "Spotify", "quote": "I pay for Spotify"}})
    notmine = submit(m2, {"disposition": "saved", "subscription": {**sub, "name": "Spotify", "quote": "fifteen bucks forever", "amount": "15.00"}})
    notsaved = submit(m2, {"disposition": "context", "subscription": sub})
    check("subs pickup: a quote without the amount, a quote that is not the user's words and a disposition other than saved are errors that name the field; the signal stays new",
          "subscription.amount" in noamount.get("error", "") and "subscription.quote" in notmine.get("error", "") and "disposition=saved" in notsaved.get("error", "")
          and k.store.query("signal", natural_key=m2)[0]["state"] == "new" and not k.store.query("suggestion"), [noamount, notmine, notsaved])
    nodate = submit(m3, {"disposition": "saved", "subscription": {**sub, "name": "Hulu", "amount": "9.00", "next_date": None, "quote": "I pay $9.00 a month for Hulu"}})
    check("subs pickup: without a renewal date nothing is suggested or guessed; the signal is still disposed and the result says why",
          nodate["state"] == "disposed" and nodate["subscription"] == "skipped" and nodate["subscription_reason"] == "no_date" and not k.store.query("suggestion"), nodate)
    made = submit(m1, {"disposition": "saved", "subscription": sub})
    rows = k.store.query("suggestion")
    key = "suggest:subscription:" + hashlib.sha256(m1.encode()).hexdigest()[:24]
    check("subs pickup: a saved message with a subscription makes one pending suggestion with the exact key; no subscription yet",
          made["state"] == "disposed" and len(rows) == 1 and rows[0]["natural_key"] == key and rows[0]["state"] == "pending"
          and rows[0]["payload"]["kind"] == "subscription" and rows[0]["payload"]["amount_minor"] == 1599 and rows[0]["payload"]["next_date"] == "2026-11-15"
          and not k.store.query("subscription"), rows[0]["payload"] if rows else made)
    k.tick()
    notice = [n for n in k.store.query("notice") if n["payload"].get("evidence") == [f"suggestion:{rows[0]['id']}"]]
    check("subs pickup: the tick asks once under the muse-subscriptions topic, in code-made words",
          len(notice) == 1 and notice[0]["payload"]["topic"] == "muse-subscriptions"
          and notice[0]["payload"]["text"] == "You mentioned Netflix at USD 15.99 per month. Want me to track it and remind you before it renews?"
          and suggestions.live_pending(k)[0]["amount_minor"] == 1599, notice[0]["payload"] if notice else None)
    dup = submit(m4, {"disposition": "saved", "subscription": {**sub, "quote": "Netflix is $15.99 a month"}})
    check("subs pickup: the same subscription mentioned again while one is pending creates no second suggestion", dup["state"] == "disposed" and len(k.store.query("suggestion")) == 1, dup)
    done = records.feedback(k, k.store.get(rows[0]["id"]), "useful", now=clock[0])
    made_sub = k.store.query("subscription")
    check("subs pickup: feedback useful creates the subscription (source suggestion, the stated price and date) and closes the suggestion",
          len(made_sub) == 1 and made_sub[0]["payload"]["amount_minor"] == 1599 and made_sub[0]["payload"]["anchor"] == "2026-11-15" and made_sub[0]["payload"]["source"] == "suggestion"
          and k.store.get(rows[0]["id"])["state"] == "accepted" and k.store.get(rows[0]["id"])["payload"]["subscription_id"] == made_sub[0]["id"], done)
    again = submit(m6, {"disposition": "saved", "subscription": {**sub, "quote": "paying $15.99 a month for Netflix"}})
    check("subs pickup: a subscription that is already tracked is not suggested again", again["state"] == "disposed" and len(k.store.query("suggestion")) == 1, again)
    # a duplicate made in chat after the suggestion was asked: accepting it dismisses it
    pend = submit(m5, {"disposition": "saved", "subscription": {
        **sub, "name": "Cloudy", "amount": "5.00", "next_date": "2026-11-20", "quote": "I pay $5.00 a month for Cloudy"}})
    cloudy = [e for e in k.store.query("suggestion", state="pending")]
    subs.add(k, {"name": "Cloudy", "amount": "5.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-11-20"}, source="chat", now=clock[0])
    out = records.feedback(k, cloudy[0], "useful", now=clock[0])
    check("subs pickup: accepting a suggestion whose subscription now exists dismisses it as a duplicate and creates nothing new",
          pend["state"] == "disposed" and k.store.get(cloudy[0]["id"])["state"] == "dismissed" and k.store.get(cloudy[0]["id"])["payload"]["reason"] == "duplicate_subscription"
          and len(k.store.query("subscription")) == 2, out)

    # -- offered in the turn: intake does not ask again; the switch off silences everything --------------------
    k, host, home = world("offered")
    m = host.add("chat", "user", "I pay $12.00 a month for Cloudbox, renews 2026-11-12.", T0 - 50)
    k.tick()
    k.store.set_meta(companion.SUB_OFFERS, {m: {"at": T0 - 40}})
    pk = k.build_packet("intake")
    skipped = k.submit(pk["id"], [{"ref": m, "disposition": "saved", "subscription": {**sub, "name": "Cloudbox", "amount": "12.00", "next_date": "2026-11-12", "quote": "I pay $12.00 a month for Cloudbox"}}])[0]
    check("subs pickup: a message already offered in the turn gets no suggestion (offered_in_turn); the signal is disposed",
          skipped["state"] == "disposed" and skipped["subscription_reason"] == "offered_in_turn" and not k.store.query("suggestion"), skipped)
    k, host, home = world("switch")
    m = host.add("chat", "user", "I pay $12.00 a month for Cloudbox, renews 2026-11-12.", T0 - 50)
    m7 = host.add("chat", "user", "I pay $7.00 a month for Quickbox, renews 2026-11-12.", T0 - 45)
    k.tick()
    pk = k.build_packet("intake")
    body = lambda name, amount: {"disposition": "saved", "subscription": {**sub, "name": name, "amount": amount, "next_date": "2026-11-12", "quote": f"I pay ${amount} a month for {name}"}}  # noqa: E731
    k.submit(pk["id"], [{"ref": m, **body("Cloudbox", "12.00")}])
    (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"start_hour": 0, "end_hour": 24, "subscriptions": false} -->\n', encoding="utf-8")
    k.tick()
    silent = k.submit(pk["id"], [{"ref": m7, **body("Quickbox", "7.00")}])[0]
    pending = k.store.query("suggestion", state="pending")
    check("subs pickup: with the switch off a pending suggestion is not asked, and a new one is left out (subscriptions_off)",
          len(pending) == 1 and pending[0]["payload"]["notified_at"] is None and silent["subscription_reason"] == "subscriptions_off"
          and not [n for n in k.store.query("notice") if n["payload"].get("topic") == "muse-subscriptions"], silent)
    return k


def part_subscriptions_more(base):
    """1.0.3 extra coverage of the build brief's section 8: the maths at the edges, lifecycle, reminder exactly-once and quiet hours,
    the Briefing line, forget (sent notices, Briefings, suggestions), CSV edge cases and profile isolation; synthetic data only."""
    from hermes_muse.kernel import brief, subscriptions as subs, suggestions
    from hermes_muse.kernel.common import one

    def local(y, m, d, hour=12):
        return datetime(y, m, d, hour, tzinfo=DUBAI).timestamp()

    clock = [local(2026, 12, 24)]

    def world(name, **prefs):
        (base / name).mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        return Kernel(make_home(base / name, {"subscriptions": True, "ordinary_per_day": None, **prefs}), adapter=host, clock=lambda: clock[0]), host

    def add(k, name, amount, day, unit="month", count=1, **more):
        return subs.add(k, {"name": name, "amount": amount, "interval_count": count, "interval_unit": unit, "next_date": day, **more},
                        source="chat", now=clock[0])[0]

    def rule(anchor, unit="month", count=1, amount=1000, currency="USD"):
        return {"anchor": anchor, "anchor_day": int(anchor[-2:]), "interval_unit": unit, "interval_count": count, "amount_minor": amount, "currency": currency}

    def reminders(k):
        return [n for n in k.store.query("notice") if n["payload"].get("topic") == notifier.SUBSCRIPTIONS_TOPIC]

    today = date(2026, 12, 24)
    # -- maths at the edges -----------------------------------------------------------------------------------
    jan31 = rule("2027-01-31")
    check("subs more maths: Jan 31 monthly lists Feb 28 and Mar 31 in a window; nothing falls before the anchor, and the next renewal of an earlier day is the anchor",
          [d.isoformat() for d in subs.occurrences(jan31, date(2027, 2, 1), date(2027, 4, 1))] == ["2027-02-28", "2027-03-31"]
          and subs.occurrences(jan31, date(2026, 1, 1), date(2027, 1, 31)) == [] and subs.next_on_or_after(jan31, date(2020, 1, 1)) == date(2027, 1, 31)
          and subs.month_total([jan31], 2027, 1, today) == ("Due in January", {"USD": 1000}) and subs.month_total([jan31], 2026, 12, today)[1] == {}, None)
    check("subs more maths: a yearly Feb 29 2028 plan lists Feb 28 2029, Feb 28 2030, Feb 28 2031 and Feb 29 2032; every-2-years Feb 29 2028 lands on Feb 29 2032",
          [d.isoformat() for d in subs.occurrences(rule("2028-02-29", "year"), date(2029, 1, 1), date(2033, 1, 1))] == ["2029-02-28", "2030-02-28", "2031-02-28", "2032-02-29"]
          and [subs.nth(rule("2028-02-29", "year", 2), i).isoformat() for i in (1, 2)] == ["2030-02-28", "2032-02-29"], None)
    check("subs more maths: quarterly Dec 15 lists Mar, Jun, Sep, Dec of the next year; weekly and biweekly cross 31 Dec into leap-free 2027",
          [d.isoformat() for d in subs.occurrences(rule("2026-12-15", count=3), date(2027, 1, 1), date(2028, 1, 1))] == ["2027-03-15", "2027-06-15", "2027-09-15", "2027-12-15"]
          and [d.isoformat() for d in subs.occurrences(rule("2026-12-30", "week"), date(2026, 12, 30), date(2027, 1, 14))] == ["2026-12-30", "2027-01-06", "2027-01-13"]
          and [d.isoformat() for d in subs.occurrences(rule("2026-12-30", "week", 2), date(2026, 12, 30), date(2027, 2, 1))] == ["2026-12-30", "2027-01-13", "2027-01-27"], None)
    check("subs more maths: the monthly equivalent is exact and rounds half-up once (two yearly 5-cent rows give 1, not 0), quarterly /3, biweekly x52/12/2, yearly every 2 years /24",
          subs.monthly_equivalent([rule("2027-01-01", "year", amount=5), rule("2027-01-02", "year", amount=5)]) == {"USD": 1}
          and subs.monthly_equivalent([rule("2027-01-01", "year", amount=6)]) == {"USD": 1} and subs.monthly_equivalent([rule("2027-01-01", "year", amount=5)]) == {"USD": 0}
          and subs.monthly_equivalent([rule("2027-01-01", count=3, amount=1000)]) == {"USD": 333} and subs.monthly_equivalent([rule("2027-01-01", "week", 2, amount=1200)]) == {"USD": 2600}
          and subs.monthly_equivalent([rule("2027-01-01", "year", 2, amount=24000)]) == {"USD": 1000}, None)
    k, host = world("more-maths", subscription_currency="EUR")
    empty = subs.summary(k, clock[0])
    add(k, "Cloud", "10.00", "2026-12-30", currency="AED")
    add(k, "Radio", "5.00", "2026-12-28", currency="USD")
    add(k, "Zero", "0", "2026-12-26")
    add(k, "Yen", "1500", "2026-12-27", currency="JPY")
    two = subs.summary(k, clock[0])
    check("subs more maths: with no rows the summary is one zero total in subscription_currency and no next renewal; mixed AED/EUR/JPY/USD stay separate, sorted, a zero price is a row in the default currency",
          [t["text"] for t in empty["totals"]] == ["EUR 0.00"] and empty["next_renewal"] is None and empty["upcoming"] == []
          and [t["text"] for t in two["totals"]] == ["AED 10.00", "EUR 0.00", "JPY 1500", "USD 5.00"] and [t["text"] for t in two["monthly_equivalent"]] == ["AED 10.00", "EUR 0.00", "JPY 1500", "USD 5.00"]
          and two["next_renewal"]["name"] == "Zero" and [u["name"] for u in two["upcoming"]] == ["Zero", "Yen", "Radio", "Cloud"], [empty, two["totals"]])

    # -- lifecycle: a clamped 31st survives a reactivation, cancelled rows project and remind nothing ---------------
    life, host_l = world("more-life")
    clock[0] = local(2026, 12, 24)
    row = add(life, "Rent31", "100.00", "2027-01-31", heads_up_days=7)
    subs.set_state(life, row["id"], "paused", clock[0])
    clock[0] = local(2027, 2, 10)
    subs.set_state(life, row["id"], "active", clock[0])
    back = life.store.get(row["id"])
    check("subs more lifecycle: reactivating a Jan 31 row in February rolls to Feb 28 but remembers day 31, so March is the 31st again",
          back["payload"]["anchor"] == "2027-02-28" and back["payload"]["anchor_day"] == 31 and subs.nth(back["payload"], 1).isoformat() == "2027-03-31", back["payload"])
    clock[0] = local(2026, 12, 24)
    keep = add(life, "Keeper", "9.00", "2027-03-05")
    subs.set_state(life, keep["id"], "active", clock[0])
    check("subs more lifecycle: reactivating before the anchor leaves the anchor alone; active -> active is unchanged",
          life.store.get(keep["id"])["payload"]["anchor"] == "2027-03-05" and subs.set_state(life, keep["id"], "active", clock[0])[1] == "unchanged", None)
    dead = add(life, "Gone", "7.00", "2026-12-28")
    subs.set_state(life, dead["id"], "cancelled", clock[0])
    clock[0] = local(2026, 12, 27, 12)
    life.tick()
    check("subs more lifecycle: a cancelled row has no reminder, no Renewals line, no upcoming entry, but the export still lists it with its state",
          not [n for n in reminders(life) if "Gone" in n["payload"]["text"]] and "Gone" not in " ".join(subs.brief_line(life, clock[0], DUBAI))
          and all(u["name"] != "Gone" for u in subs.summary(life, clock[0])["upcoming"])
          and "Gone,7.00,USD,1,month,2026-12-28,cancelled" in subs.export_csv(life.store.query("subscription"), date(2026, 12, 27)).replace("\r", ""), None)

    # -- reminders: exactly once even after delivery, quiet hours, switches ----------------------------------------
    r, host_r = world("more-remind")
    clock[0] = local(2026, 12, 24)
    add(r, "Netflix", "17.99", "2026-12-28")
    clock[0] = local(2026, 12, 21, 3)
    r.tick()
    quiet = run_deliver(r, host_r)
    clock[0] = local(2026, 12, 21, 10)
    first = run_deliver(r, host_r)
    for execution in host_r.delivered:
        host_r.receipts.setdefault(execution, {"status": "sent", "outcome": "delivered"})
    r.tick()
    clock[0] = local(2026, 12, 21, 18)
    r.tick()
    again = run_deliver(r, host_r)
    check("subs more reminders: drafted at 03:00 it is held for the waking hours (nothing delivered), arrives at 10:00, and neither later ticks nor deliveries repeat it",
          quiet == "" and "Netflix renews" in first and again == "" and len(reminders(r)) == 1 and reminders(r)[0]["state"] == "sent", [quiet, first, again, [n["state"] for n in reminders(r)]])
    b, host_b = world("more-blocked", blocked_topics=["muse-subscriptions"])
    clock[0] = local(2026, 12, 24)
    add(b, "Netflix", "17.99", "2026-12-28")
    clock[0] = local(2026, 12, 21, 10)
    b.tick()
    check("subs more reminders: a blocked muse-subscriptions topic is withdrawn, never delivered", all(n["state"] == "withdrawn" for n in reminders(b)) and run_deliver(b, host_b) == "", [n["state"] for n in reminders(b)])
    leads, _ = world("more-leads")
    clock[0] = local(2026, 12, 24)
    one_day = add(leads, "Daily", "1.00", "2026-12-30", heads_up_days=1)
    zero = add(leads, "Zero", "1.00", "2026-12-30", heads_up_days=0, auto_renew=False)
    far = add(leads, "Far", "1.00", "2027-01-23", heads_up_days=30)
    for day in (23, 29):
        clock[0] = local(2026, 12, day, 10)
        leads.tick()
    clock[0] = local(2026, 12, 24, 10)
    leads.tick()
    by = sorted((":".join(n["natural_key"].rsplit(":", 2)[1:]), "is due" if " is due " in n["payload"]["text"] else "renews") for n in reminders(leads))
    check("subs more reminders: heads_up_days 1 gives one reminder, 0 only the 1-day one, 30 a reminder a month ahead; auto_renew false says is due",
          by == [("2026-12-30:1", "is due"), ("2026-12-30:1", "renews"), ("2027-01-23:30", "renews")], by)
    paid, host_p = world("more-bundle")
    clock[0] = local(2026, 12, 24)
    for name in ("Aa1", "Bb2", "Cc3"):
        add(paid, name, "3.00", "2026-12-28")
    clock[0] = local(2026, 12, 27, 12)
    said = run_deliver(paid, host_p)
    check("subs more reminders: three same-day renewals are three notices that muse-deliver joins into one message", len(reminders(paid)) == 3 and all(n in said for n in ("Aa1", "Bb2", "Cc3")), said)
    capped, host_c = world("more-capped", ordinary_per_day=1)
    clock[0] = local(2026, 12, 24)
    for name in ("Aa1", "Bb2", "Cc3"):
        add(capped, name, "3.00", "2026-12-28")
    clock[0] = local(2026, 12, 27, 12)
    first = run_deliver(capped, host_c)
    waiting = [n for n in reminders(capped) if n["state"] == "scheduled"]
    check("subs more reminders: ordinary_per_day=1 does not hold same-day renewals (they expire at the end of their day), like the Briefing: all three go out",
          all(first.count(n) == 1 for n in ("Aa1", "Bb2", "Cc3")) and not waiting, first)
    check("subs more reminders: a renewal reminder is never scheduled past the end of its day", all(n["payload"]["next_eligible"] < n["deadline"] for n in reminders(capped)),
          [(n["payload"]["next_eligible"], n["deadline"]) for n in reminders(capped)])

    # -- pause then resume, or a date kept by an interval edit: the held lead is not lost ----------------------------
    q, _ = world("more-resume")
    clock[0] = local(2026, 12, 24)
    sub = add(q, "Resume", "4.00", "2026-12-30", heads_up_days=5)
    clock[0] = local(2026, 12, 25, 10)
    q.tick()
    held = reminders(q)
    subs.set_state(q, sub["id"], "paused", clock[0])
    subs.set_state(q, sub["id"], "active", clock[0])
    q.tick()
    live = [n for n in reminders(q) if n["state"] not in ("withdrawn", "expired", "superseded")]
    check("subs more reminders: pause then resume the same day keeps the 5-day reminder", len(held) == 1 and len(live) == 1, [n["state"] for n in reminders(q)])
    edit, _ = world("more-edit")
    clock[0] = local(2026, 12, 24)
    sub = add(edit, "Edited", "4.00", "2026-12-30", heads_up_days=5)
    clock[0] = local(2026, 12, 25, 10)
    edit.tick()
    subs.update(edit, sub["id"], {"interval_count": 2}, clock[0])
    edit.tick()
    check("subs more reminders: editing the interval while keeping the date keeps the held reminder", any(n["state"] not in ("withdrawn",) for n in reminders(edit)), [n["state"] for n in reminders(edit)])

    # -- the Briefing: only renewals is content, morning only, paused out ---------------------------------------------
    bk, host_k = world("more-brief", briefing=True)
    clock[0] = local(2026, 12, 24)
    dropbox = add(bk, "Dropbox", "11.99", "2026-12-24")
    clock[0] = local(2026, 12, 24, 10)
    made = brief.due(bk, clock[0])
    note = [n for n in bk.store.query("notice") if n["payload"].get("topic") == notifier.BRIEF_TOPIC]
    text = notifier.text_of(note[0]["payload"]) if note else ""
    check("subs more brief: a morning with only a renewal still drafts a Briefing that carries the Renewals line; midday and evening sections do not",
          made == 1 and "Renewals: Dropbox USD 11.99 today" in text
          and not any("Renewals:" in line for slot in ("midday", "evening") for line in brief.sections(bk, clock[0], DUBAI, slot, [])), text)
    subs.set_state(bk, dropbox["id"], "paused", clock[0])
    check("subs more brief: a paused row leaves the Renewals line", subs.brief_line(bk, clock[0], DUBAI) == [], None)
    subs.set_state(bk, dropbox["id"], "active", clock[0])
    records.forget(bk, bk.store.get(dropbox["id"]), now=clock[0])
    sent_text = notifier.text_of(bk.store.get(note[0]["id"])["payload"]) if note else "x"
    check("subs more forget: a Briefing that listed the subscription is blanked when it is forgotten", "Dropbox" not in sent_text and "Renewals" not in sent_text, sent_text)

    # -- forget: a sent reminder, the tombstone, the scrubbed suggestion ---------------------------------------------------
    f, host_f = world("more-forget")
    clock[0] = local(2026, 12, 24)
    doomed = add(f, "Secretflix", "17.99", "2026-12-28", notes="family", payment_label="Visa 4321")
    clock[0] = local(2026, 12, 27, 12)
    deliver_all(f, host_f)
    sent = reminders(f)[0]
    out = records.forget(f, f.store.get(doomed["id"]), now=clock[0])
    gone = f.store.get(doomed["id"])
    check("subs more forget: a reminder already sent is blanked, the row holds no name, amount, notes or label, and forgetting again is harmless",
          sent["state"] == "sent" and "Secretflix" not in json.dumps(f.store.get(sent["id"])["payload"]) and out["result"] == "forgotten"
          and (gone["payload"]["name"], gone["payload"]["amount_minor"], gone["payload"]["notes"], gone["payload"]["payment_label"]) == ("", None, "", "")
          and records.forget(f, f.store.get(doomed["id"]), now=clock[0])["result"] == "forgotten", [gone["payload"], f.store.get(sent["id"])["payload"]])
    errors = []
    for call in (lambda: subs.update(f, doomed["id"], {"notes": "x"}, clock[0]), lambda: subs.set_state(f, doomed["id"], "active", clock[0])):
        try:
            call()
        except KeyError:
            errors.append(True)
    check("subs more forget: a forgotten row cannot be edited or reactivated (not found), is not mentioned, and never covers a renewal",
          errors == [True, True] and not subs.mentioned(f, "Secretflix again") and subs.summary(f, clock[0])["upcoming"] == [], None)
    s_k, s_host = world("more-forget-suggestion")
    msg = s_host.add("chat", "user", "I pay $15.99 a month for Netflix, it renews on 2026-12-30.", clock[0] - 100)
    s_k.tick()
    pk = s_k.build_packet("intake")
    s_k.submit(pk["id"], [{"ref": msg, "disposition": "saved", "subscription": {
        "name": "Netflix", "amount": "15.99", "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-30", "quote": "I pay $15.99 a month for Netflix"}}])
    s_k.tick()
    sug = s_k.store.query("suggestion")[0]
    asked = [n for n in s_k.store.query("notice") if n["payload"].get("evidence") == [f"suggestion:{sug['id']}"]][0]
    records.forget(s_k, s_k.store.get(sug["id"]), now=clock[0])
    wiped = s_k.store.get(sug["id"])
    ask_text = json.dumps(s_k.store.get(asked["id"])["payload"])
    check("subs more forget: forgetting a subscription suggestion clears its name, price and date, dismisses it, blanks the question and leaves a tombstone",
          wiped["state"] == "dismissed" and wiped["payload"]["amount_minor"] is None and wiped["payload"]["next_date"] is None and wiped["payload"]["title"] == ""
          and "Netflix" not in ask_text and one(s_k.store, "tombstone", sug["natural_key"]) is not None and suggestions.live_pending(s_k) == [], [wiped["payload"], ask_text])
    # the same message forgotten as a signal takes its subscription suggestion with it
    t_k, t_host = world("more-forget-signal")
    msg = t_host.add("chat", "user", "I pay $15.99 a month for Netflix, it renews on 2026-12-30.", clock[0] - 100)
    t_k.tick()
    pk = t_k.build_packet("intake")
    t_k.submit(pk["id"], [{"ref": msg, "disposition": "saved", "subscription": {
        "name": "Netflix", "amount": "15.99", "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-30", "quote": "I pay $15.99 a month for Netflix"}}])
    t_k.tick()
    records.forget(t_k, t_k.store.query("signal")[0], now=clock[0])
    left = t_k.store.query("suggestion")[0]
    check("subs more forget: forgetting the signal a subscription suggestion came from clears its name, price and date",
          left["payload"].get("name") == "" and left["payload"].get("amount_minor") is None and left["payload"].get("next_date") is None, left["payload"])

    # -- CSV edge cases -----------------------------------------------------------------------------------------------------
    c, _ = world("more-csv")
    clock[0] = local(2026, 12, 24)
    head = ",".join(subs.COLUMNS)

    def rows_of(text, confirm=False):
        return {r["line"]: r for r in subs.import_csv(c, text, confirm, clock[0])["rows"]}
    sheet = (head + "\r\n"
             "Usd,1.00,usd,1,month,2026-12-30,,,,,,,\r\n"             # currency
             "State,1.00,USD,1,month,2026-12-30,frozen,,,,,,\r\n"     # state
             "Lead,1.00,USD,1,month,2026-12-30,,,,,,,abc\r\n"          # heads_up_days
             "Bool,1.00,USD,1,month,2026-12-30,,,,,,maybe,\r\n"        # auto_renew
             "Yen,1.50,JPY,1,month,2026-12-30,,,,,,,\r\n"              # amount decimals
             "Wide,1.00,USD,1,month,2026-12-30,,,,,,,,,extra\r\n"      # more cells than the header (14 columns since anchor_day)
             "\r\n"                                                   # blank: skipped
             ",1.00,USD,1,month,2026-12-30,,,,,,,\r\n"                 # no name
             "Card,1.00,USD,1,month,2026-12-30,,,,4111 1111 1111 1111,,,\r\n"  # card number
             "Ok,\"1.00\",USD,1,month,2026-12-30,,\"Fun, games\",,,\"two\nlines\",,\r\n")  # quoted cells
    bad = list(rows_of(sheet).values())
    check("subs more csv: each bad cell is its own row error naming the field (currency, state, heads_up_days, auto_renew, amount, csv, name, payment_label); blank lines skipped; quoted commas and newlines are fine",
          [r.get("field") for r in bad[:-1]] == ["currency", "state", "heads_up_days", "auto_renew", "amount", "csv", "name", "payment_label"]
          and bad[-1]["status"] == "ok" and not c.store.query("subscription"), [(r["status"], r.get("field")) for r in bad])
    check("subs more csv: an error is reported on the physical line of the file even after a blank line (the Wide row is line 7, the nameless row line 9)",
              [r["line"] for r in bad if r.get("field") in ("csv", "name")] == [7, 9], [(r["line"], r.get("field")) for r in bad])
    full = head + "\r\n" + "".join(f"S{n:03d},1.00,USD,1,month,2026-12-30,,,,,,,\r\n" for n in range(200))
    check("subs more csv: exactly 200 rows are accepted and 201 are one whole-file error; the CSV text may be bare LF and has no BOM",
          subs.import_csv(c, full, False, clock[0])["counts"]["ok"] == 200 and subs.import_csv(c, full.replace("\r\n", "\n"), False, clock[0])["counts"]["ok"] == 200, None)
    g, _ = world("more-csv-formula")
    for name, notes in (("-minus", "+plus"), ("+plus", ""), ("@at", "\tTab"), ("Plain", "=1+1")):
        add(g, name, "1.00", "2026-12-30", notes=notes, category="-cat")
    cells = [c_ for row in csv.reader(io.StringIO(subs.export_csv(g.store.query("subscription"), today))) for c_ in row]
    check("subs more csv: names, notes and categories starting with - + @ = or a tab all get a leading apostrophe; ordinary cells and the header are untouched",
          all(x in cells for x in ("'-minus", "'+plus", "'@at", "'=1+1", "'-cat")) and "Plain" in cells and subs.COLUMNS[0] in cells
          and not any(x for x in cells if x[:1] in ("=", "+", "-", "@", "\t")), cells)
    h, _ = world("more-csv-forgotten")
    gone_row = add(h, "Phoenix", "3.00", "2026-12-30")
    records.forget(h, h.store.get(gone_row["id"]), now=clock[0])
    pre = subs.import_csv(h, head + "\r\nPhoenix,4.00,USD,1,month,2026-12-30,,,,,,,\r\n", False, clock[0])
    done = subs.import_csv(h, head + "\r\nPhoenix,4.00,USD,1,month,2026-12-30,,,,,,,\r\n", True, clock[0])
    back = h.store.get(gone_row["id"])
    check("subs more csv: a row for a forgotten subscription previews ok and, once confirmed, revives it (the user's own import); the tombstone stays",
          pre["counts"]["ok"] == 1 and done["counts"]["ok"] == 1 and back["state"] == "active" and back["payload"]["name"] == "Phoenix" and back["payload"]["source"] == "import"
          and one(h.store, "tombstone", gone_row["natural_key"]) is not None, back["payload"])
    exported = subs.export_csv(g.store.query("subscription"), today)
    round_trip, _ = world("more-csv-round")
    redo = subs.import_csv(round_trip, exported, True, clock[0])
    names = sorted(e["payload"]["name"] for e in round_trip.store.query("subscription"))
    check("subs more csv: an exported name that was guarded with an apostrophe imports back without it", names == sorted(e["payload"]["name"] for e in g.store.query("subscription")), names)

    # -- the user's own price, in the kernel's own words ------------------------------------------------------------------------
    check("subs more amount_in: symbols, thousands commas, trailing zeros and a decimal comma match; a different number, or a digit inside another number, does not",
          subs.amount_in("I pay $1,299 a month", "1299.00") and subs.amount_in("12,99 EUR", "12.99") and subs.amount_in("only 12.990 ok", "12.99")
          and not subs.amount_in("I pay $129 a month", "12.9") and not subs.amount_in("$1,299", "1.299") and not subs.amount_in("no number here", "5") and not subs.amount_in("$5", "abc"), None)

    # -- pickup edges: the pending cap, an unreadable host, accepting after the subscription was forgotten -------------------------
    from hermes_muse.host import HOST_ERROR
    from hermes_muse.kernel import companion
    p_k, p_host = world("more-pickup")
    clock[0] = local(2026, 12, 24)
    refs = [p_host.add("chat", "user", f"I pay $5.00 a month for Svc{n}, renews 2026-12-30.", clock[0] - 100 + n) for n in range(4)]
    p_k.tick()
    pk = p_k.build_packet("intake")
    made = [p_k.submit(pk["id"], [{"ref": ref, "disposition": "saved", "subscription": {
        "name": f"Svc{n}", "amount": "5.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-30", "quote": f"I pay $5.00 a month for Svc{n}"}}])[0]
        for n, ref in enumerate(refs)]
    check("subs more pickup: at most 3 subscription suggestions are pending; the fourth message is still disposed and nothing is queued for it",
          all(m["state"] == "disposed" for m in made) and len(p_k.store.query("suggestion", state="pending")) == 3, [m["state"] for m in made])
    p_host.sessions.live_turn = lambda session_id: {"status": HOST_ERROR}
    check("subs more pickup: when the host cannot read the live turn there is no offer and no mark",
          companion.subscription_offer(p_k, "s1", "I pay $15.99 a month for Netflix", [], clock[0]) is None and not (p_k.store.meta(companion.SUB_OFFERS) or {}), None)
    first = p_k.store.query("suggestion", state="pending")[0]
    name = first["payload"]["name"]
    subs.add(p_k, {"name": name, "amount": "5.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-30"}, source="chat", now=clock[0])
    records.forget(p_k, one(p_k.store, "subscription", subs.keys.subscription_key(name, "USD", 1, "month")), now=clock[0])
    accepted = records.feedback(p_k, p_k.store.get(first["id"]), "useful", now=clock[0])
    row = one(p_k.store, "subscription", subs.keys.subscription_key(name, "USD", 1, "month"))
    check("subs more pickup: accepting a suggestion for a subscription that was forgotten meanwhile is the user's own yes: the row comes back (source suggestion), the tombstone stays",
          row["state"] == "active" and row["payload"]["name"] == name and row["payload"]["source"] == "suggestion" and one(p_k.store, "tombstone", row["natural_key"]) is not None
          and p_k.store.get(first["id"])["state"] == "accepted", accepted)

    # -- isolation: two profiles never see each other's rows, forgets, reminders or exports ----------------------------------------
    one_k, _ = world("iso-a")
    two_k, _ = world("iso-b")
    a_row = add(one_k, "Shared", "5.00", "2026-12-28")
    b_row = add(two_k, "Shared", "9.00", "2026-12-28")
    records.forget(one_k, one_k.store.get(a_row["id"]), now=clock[0])
    clock[0] = local(2026, 12, 27, 12)
    one_k.tick()
    two_k.tick()
    check("subs more isolation: forgetting a subscription in one profile leaves the same-named one in the other (row, tombstone, reminder, export, summary) untouched",
          two_k.store.get(b_row["id"])["state"] == "active" and two_k.store.get(b_row["id"])["payload"]["amount_minor"] == 900 and one(two_k.store, "tombstone", b_row["natural_key"]) is None
          and len(reminders(one_k)) == 0 and len(reminders(two_k)) == 1 and "Shared,9.00" in subs.export_csv(two_k.store.query("subscription"), date(2026, 12, 27))
          and subs.summary(one_k, clock[0])["upcoming"] == [] and len(subs.summary(two_k, clock[0])["upcoming"]) == 1, None)
    clock[0] = local(2026, 12, 24)
    return one_k


def part_subscription_discovery(base):
    """1.0.5 discovery: the patrol's `subscription` hint on a mail becomes one pending suggestion with a proposed price the user confirms;
    gates, dedupe, closing, forget, followups and the hook line. Synthetic mail only; today is frozen at 2026-12-24, a fixed UTC+4 zone."""
    from hermes_muse import hooks
    from hermes_muse.kernel import followups, subscriptions as subs, suggestions
    from hermes_muse.kernel.common import one
    from hermes_muse.kernel.store import keys as store_keys

    def local(y, m, d, hour=12):
        return datetime(y, m, d, hour, tzinfo=DUBAI).timestamp()

    clock = [local(2026, 12, 24)]

    def world(name, **prefs):
        (base / name).mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        k = Kernel(make_home(base / name, {"subscriptions": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None, **prefs}), adapter=host, clock=lambda: clock[0])
        return k, k.build_packet("patrol", clock[0])

    charge = local(2026, 12, 18)

    def mail(k, pk, name, source="mail:work", n=[0], **hint):  # noqa: B006
        n[0] += 1
        body = {"name": name, "interval_count": 1, "interval_unit": "month", "on": charge, **hint}
        return k.observe(pk["id"], source, [{"title": f"Receipt from {name}", "upstream_id": f"m{n[0]}", "ts": charge, "subscription": body}], now=clock[0])

    def pending(k):
        return k.store.query("suggestion", state="pending")

    def refused(fn):
        try:
            fn()
        except ValueError as exc:
            return str(exc)
        return None

    k, pk = world("on")
    mail(k, pk, "Netflix", amount="17.99", currency="USD")
    rows = k.store.query("suggestion")
    p = rows[0]["payload"] if rows else {}
    check("discovery: a charge mail makes one pending suggestion with the proposed price, next renewal from today, no quote or signal",
          len(rows) == 1 and rows[0]["state"] == "pending" and rows[0]["natural_key"] == store_keys.subscription_suggestion_key("netflix")
          and p["kind"] == "subscription" and p["source"] == "email" and p["amount_minor"] == 1799 and p["currency"] == "USD"
          and p["next_date"] == "2027-01-18" and p["signal_ref"] is None and "quote" not in p and not k.store.query("subscription"), p)
    check("discovery: the hint is never kept in the packet", "subscription" not in k.store.get(pk["id"])["payload"]["observed"][0], k.store.get(pk["id"])["payload"]["observed"][0])
    k.tick()
    notice = [n for n in k.store.query("notice") if n["payload"].get("evidence") == [f"suggestion:{rows[0]['id']}"]]
    check("discovery: the tick asks once under muse-subscriptions in code-made words with the price and the next date",
          len(notice) == 1 and notice[0]["payload"]["topic"] == "muse-subscriptions"
          and notice[0]["payload"]["text"] == "Want me to track Netflix? Your mail shows USD 17.99 every month, next on Mon 18 Jan. Is that the right price?",
          notice[0]["payload"] if notice else None)
    live = suggestions.live_pending(k)
    line = hooks.suggestion_line(live[0], DUBAI) if live else ""
    check("discovery: the chat line names the mail, the unconfirmed price and the clarify choices, and never lets mail set the price",
          'found in mail: "Netflix"' in line and "USD 17.99" in line and "not yet confirmed" in line and '["Not now","Yes","No"]' in line
          and 'value="useful"' in line and "subscription_create" in line, line)
    row = [r for r in followups.SOURCES["suggestion"].items(k, clock[0])]
    check("discovery: the Follow-ups row offers only Drop and carries the prefill for the Dashboard form with the proposed price",
          row and row[0]["verbs"] == ["drop"] and row[0]["track"] == {"name": "Netflix", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18",
                                                                       "amount": "17.99", "currency": "USD"}, row)
    mail(k, pk, "Spotify")
    check("discovery: one mail suggestion is pending at a time", len(pending(k)) == 1, len(pending(k)))
    done = records.feedback(k, k.store.get(rows[0]["id"]), "useful", now=clock[0])
    made = k.store.query("subscription")
    check("discovery: yes tracks it at the proposed price (source suggestion) and closes the suggestion",
          len(made) == 1 and made[0]["payload"]["amount_minor"] == 1799 and made[0]["payload"]["anchor"] == "2027-01-18" and made[0]["payload"]["source"] == "suggestion"
          and k.store.get(rows[0]["id"])["state"] == "accepted" and k.store.get(rows[0]["id"])["payload"]["subscription_id"] == made[0]["id"], done)
    mail(k, pk, "Netflix Premium")
    mail(k, pk, "Netflix")
    check("discovery: mail about a service the user already tracks asks nothing, whatever the wording", len(k.store.query("suggestion")) == 1, len(k.store.query("suggestion")))
    # 1.0.33: a receipt charged today is paid; its next renewal is the day after today's interval, never today
    k2, pk2 = world("charged-today")
    mail(k2, pk2, "Hulu", on=clock[0], amount="9.00", currency="USD")
    row2 = k2.store.query("suggestion")[0]
    check("discovery 1.0.33: a receipt charged today proposes next month, not today", row2["payload"]["next_date"] == "2027-01-24", row2["payload"])
    clock[0] = local(2027, 1, 24)  # unanswered until the proposed renewal day itself
    records.feedback(k2, k2.store.get(row2["id"]), "useful", now=clock[0])
    saved = k2.store.query("subscription")
    check("discovery 1.0.33: accepting it on that day anchors the next renewal in the future", len(saved) == 1 and saved[0]["payload"]["anchor"] == "2027-02-24", saved)
    clock[0] = local(2026, 12, 24)

    # -- a user who says no is never asked about that name again; another name is asked ---------------------
    mail(k, pk, "Spotify", amount="12.99", currency="USD")
    spotify = pending(k)[0]
    records.feedback(k, spotify, "not_useful", now=clock[0])
    mail(k, pk, "Spotify")
    mail(k, pk, "Spotify Family")
    check("discovery: after No the same name is never asked again, even in other words", not pending(k) and len(k.store.query("suggestion")) == 2, len(k.store.query("suggestion")))
    mail(k, pk, "Hulu")
    check("discovery: another name is asked", [e["payload"]["name"] for e in pending(k)] == ["Hulu"], pending(k))

    # -- no price, bad price, and the amount the user must give -------------------------------------------------
    hulu = pending(k)[0]
    check("discovery: a mail without a price proposes none, and yes without a price is refused with the way forward",
          "amount_minor" not in hulu["payload"] and "needs its amount" in (refused(lambda: records.feedback(k, hulu, "useful", now=clock[0])) or "")
          and hulu["state"] == "pending" and not [s for s in k.store.query("subscription") if s["payload"]["name"] == "Hulu"], hulu["payload"])
    check("discovery: the ask without a price says so",
          suggestions.notice_text(k, hulu) == "Want me to track Hulu? Your mail shows it renews every month, next on Mon 18 Jan. Tell me the amount and I'll add it.", suggestions.notice_text(k, hulu))
    added, _ = subs.add(k, {"name": "Hulu", "amount": "9.00", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    after = k.store.get(hulu["id"])
    check("discovery: adding the subscription from chat (the user's own price) closes the pending suggestion with its id and withdraws the ask",
          after["state"] == "accepted" and after["payload"]["subscription_id"] == added["id"]
          and not [n for n in k.store.query("notice", state=notifier.UNSENT) if f"suggestion:{hulu['id']}" in (n["payload"].get("evidence") or ())], after["payload"])

    for label, hint in (("bad amount", {"amount": "abc", "currency": "USD"}), ("no currency", {"amount": "5.00"}), ("zero", {"amount": "0", "currency": "USD"}),
                        ("too many decimals", {"amount": "5.999", "currency": "USD"}), ("lower-case currency", {"amount": "5.00", "currency": "usd"})):
        k2, pk2 = world(f"bad-{label.replace(' ', '-')}")
        mail(k2, pk2, "Cloudbox", **hint)
        got = pending(k2)
        check(f"discovery: {label} is dropped and the suggestion kept without a price", len(got) == 1 and "amount_minor" not in got[0]["payload"] and "currency" not in got[0]["payload"], got[0]["payload"] if got else None)

    # -- the gates ---------------------------------------------------------------------------------------------
    for label, prefs in (("switch off", {"subscription_discovery": False}), ("subscriptions off", {"subscriptions": False})):
        k3, pk3 = world(f"gate2-{label.replace(' ', '-')}", **prefs)
        mail(k3, pk3, "Netflix")
        check(f"discovery: {label} stores nothing and the packet does not ask for the field",
              not k3.store.query("suggestion") and "capture" not in k3.build_packet("patrol", clock[0])["context"], k3.store.query("suggestion"))
    k4, pk4 = world("kinds")
    mail(k4, pk4, "Calendarbox", source="calendar:home")
    mail(k4, pk4, "Gmailbox", source="gmail:me")
    check("discovery: any mail-like kind counts (gmail) and a calendar source is ignored", [e["payload"]["name"] for e in k4.store.query("suggestion")] == ["Gmailbox"], k4.store.query("suggestion"))
    check("discovery: the default patrol asks for the field", k4.build_packet("patrol", clock[0])["context"].get("capture") == ["subscription"], k4.build_packet("patrol", clock[0])["context"].get("capture"))

    # -- validation ---------------------------------------------------------------------------------------------
    k5, pk5 = world("valid")
    check("discovery: an unknown key, a bad interval or a non-object is an error that names the field",
          "subscription.card" in (refused(lambda: mail(k5, pk5, "X1", card="4111")) or "") and "interval_unit" in (refused(lambda: mail(k5, pk5, "X2", interval_unit="day")) or "")
          and "interval_count" in (refused(lambda: mail(k5, pk5, "X3", interval_count=0)) or "") and "must be an object" in (refused(
              lambda: k5.observe(pk5["id"], "mail:work", [{"title": "t", "subscription": "Netflix"}], now=clock[0])) or "") and not k5.store.query("suggestion"), None)
    mail(k5, pk5, "Zed $9.99 plan ABCD1234")
    check("discovery: an amount or a booking code in the name is stripped", [e["payload"]["name"] for e in pending(k5)] == ["Zed plan"], pending(k5))
    k6, pk6 = world("dates")
    k6.observe(pk6["id"], "mail:work", [{"title": "Receipt", "upstream_id": "a", "subscription": {"name": "Early", "interval_count": 1, "interval_unit": "month"}}], now=clock[0])
    check("discovery: with no date and no mail time nothing is suggested", not k6.store.query("suggestion"), None)
    k6.observe(pk6["id"], "mail:work", [{"title": "Receipt", "upstream_id": "b", "ts": charge, "subscription": {"name": "Early", "interval_count": 1, "interval_unit": "month"}},
                                         {"title": "Old", "upstream_id": "c", "ts": charge, "subscription": {"name": "Ancient", "interval_count": 1, "interval_unit": "month", "on": local(2020, 1, 1)}},
                                         {"title": "Far", "upstream_id": "d", "ts": charge, "subscription": {"name": "Distant", "interval_count": 1, "interval_unit": "month", "on": local(2040, 1, 1)}}], now=clock[0])
    check("discovery: without `on` the mail's own time is used; a date out of range is skipped", [e["payload"]["name"] for e in k6.store.query("suggestion")] == ["Early"], k6.store.query("suggestion"))
    k7, pk7 = world("private")
    page = k7.home / "muse" / "memory" / "people"
    page.mkdir(parents=True)
    (page / "secretia.md").write_text("# Secretia Voss\nSensitive: yes\n", encoding="utf-8")
    mail(k7, pk7, "Secretia Voss Club")
    mail(k7, pk7, "Therapy diagnosis app")
    check("discovery: a name that is Sensitive or names a hidden person is dropped", not k7.store.query("suggestion"), k7.store.query("suggestion"))

    # -- F10 coexistence, the cap, forget -------------------------------------------------------------------------
    k8, pk8 = world("dated", renewals=True)
    k8.observe(pk8["id"], "mail:work", [{"title": "Disney renews soon", "upstream_id": "r1", "ts": charge, "dated": {"type": "renews", "at": clock[0] + 5 * D},
                                          "subscription": {"name": "Disney", "interval_count": 1, "interval_unit": "month", "on": charge}}], now=clock[0])
    check("discovery: a renewal mail keeps its dated row and also gets the suggestion", len(k8.store.query("dated")) == 1 and len(pending(k8)) == 1, None)
    k9, pk9 = world("cap")
    for i in range(3):
        k9.store.create("suggestion", f"filler{i}", {"kind": "commitment", "title": "x", "signal_ref": f"s{i}", "created": clock[0], "notified_at": None}, now=clock[0])
    mail(k9, pk9, "Netflix")
    check("discovery: with the cap of pending suggestions reached nothing is added", len(pending(k9)) == 3, len(pending(k9)))

    k10, pk10 = world("forget")
    mail(k10, pk10, "Netflix", amount="17.99", currency="USD")
    sug = pending(k10)[0]
    records.forget(k10, k10.store.get(sug["id"]), now=clock[0])
    mail(k10, pk10, "Netflix")
    check("discovery: forgetting the suggestion scrubs it (name, price) and later mail asks nothing", not pending(k10) and k10.store.get(sug["id"])["payload"]["name"] == ""
          and k10.store.get(sug["id"])["payload"]["amount_minor"] is None and len(k10.store.query("suggestion")) == 1, k10.store.get(sug["id"])["payload"])
    k11, pk11 = world("forget-sub")
    made, _ = subs.add(k11, {"name": "Netflix", "amount": "15.00", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    records.forget(k11, k11.store.get(made["id"]), now=clock[0])
    mail(k11, pk11, "Netflix")
    check("discovery: forgetting a subscription also blocks a mail suggestion for it", not k11.store.query("suggestion") and one(k11.store, "tombstone", store_keys.subscription_suggestion_key("Netflix")), None)

    check("discovery: a whole reply that is only a number is a bare number (gated by the surface), a day of the month is not, and amount_in never takes one",
          subs.bare_number("15", "15") and subs.bare_number(" 15.50 ", "15.50") and not subs.bare_number("15th", "15") and not subs.bare_number("on the 15th", "15")
          and not subs.amount_in("15", "15") and subs.amount_in("$15 a month", "15"), None)
    return k


def part_subscription_discovery_e2e(base):
    """1.0.5 end to end through patrol observe + submit, the tick, feedback and the calendar read; every row comes from a writer function.
    A realistic renewal mail from a made-up service; today is frozen at 2026-12-24, a fixed UTC+4 zone."""
    from hermes_muse.kernel import calendar_view, subscriptions as subs, suggestions

    def local(y, m, d, hour=12):
        return datetime(y, m, d, hour, tzinfo=DUBAI).timestamp()

    clock = [local(2026, 12, 24)]
    renews = local(2026, 12, 27)

    def world(name, **prefs):
        (base / name).mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        k = Kernel(make_home(base / name, {"subscriptions": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None, "renewals": True, **prefs}),
                   adapter=host, clock=lambda: clock[0])
        return k, k.build_packet("patrol", clock[0])

    def mail(k, pk, uid, name="OpenCode Go", source="mail:me@example.com", title="Go in Default renews on Dec 27", **hint):
        body = {"name": name, "interval_count": 1, "interval_unit": "month", "on": renews, **hint}
        return k.observe(pk["id"], source, [{"title": title, "upstream_id": uid, "ts": clock[0] - 3600, "subscription": body}], now=clock[0])

    def pending(k):
        return k.store.query("suggestion", state="pending")

    def asks(k):
        return [n for n in k.store.query("notice") if n["payload"].get("topic") == notifier.SUBSCRIPTIONS_TOPIC or n["payload"].get("topic") == "muse-commitment-suggestion"]

    def refused(fn):
        try:
            fn()
        except ValueError as exc:
            return str(exc)
        return None

    # 1. a renewal mail, both mail source kinds: observe + submit, one suggestion, one ask, yes, tracked, closed, a second mail asks nothing
    for source in ("mail:me@example.com", "himalaya:me@example.com"):
        k, pk = world("flow-" + source.partition(":")[0])
        got = mail(k, pk, "m1", source=source, amount="10.00", currency="USD")
        out = k.submit(pk["id"], [{"candidate_ref": r["ref"], "verdict": "skip"} for r in k.store.get(pk["id"])["payload"]["observed"]], now=clock[0])
        rows = k.store.query("suggestion")
        p = rows[0]["payload"] if rows else {}
        check(f"discovery e2e {source.partition(':')[0]}: observe + skip-submit leave exactly one pending suggestion with the price, no hint kept, nothing tracked yet",
              out[0].get("error") is None and len(rows) == 1 and rows[0]["state"] == "pending" and p["amount_minor"] == 1000 and p["currency"] == "USD" and p["next_date"] == "2026-12-27" and p["name"] == "OpenCode Go"
              and "subscription" not in k.store.get(pk["id"])["payload"]["observed"][0] and not k.store.query("subscription"), [got, out, p])
        k.tick()
        k.tick()
        check(f"discovery e2e {source.partition(':')[0]}: two ticks draft exactly one ask, with the mail's price", len(asks(k)) == 1 and "USD 10.00" in asks(k)[0]["payload"]["text"], [n["payload"] for n in asks(k)])
        done = records.feedback(k, k.store.get(rows[0]["id"]), "useful", now=clock[0])
        subs_ = k.store.query("subscription")
        listed = calendar_view.subscription_list(k, clock[0])
        check(f"discovery e2e {source.partition(':')[0]}: yes tracks it at that price, it is in the calendar read with its next renewal, the suggestion closes",
              len(subs_) == 1 and subs_[0]["payload"]["amount_minor"] == 1000 and subs_[0]["state"] == "active"
              and [(i["name"], i["amount"]) for i in listed["items"]] == [("OpenCode Go", "10.00")] and listed["summary"]["next_renewal"]["date"] == "2026-12-27"
              and k.store.get(rows[0]["id"])["state"] == "accepted", [done, listed["summary"]])
        pk2 = k.build_packet("patrol", clock[0])
        mail(k, pk2, "m2")
        mail(k, pk2, "m3", name="OpenCode")
        k.tick()
        check(f"discovery e2e {source.partition(':')[0]}: a second mail for the same name asks nothing (one suggestion row, one notice)", len(k.store.query("suggestion")) == 1 and len(asks(k)) == 1, None)

    # 2. already tracked by the user -> nothing
    k, pk = world("tracked")
    subs.add(k, {"name": "OpenCode Go", "amount": "10.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-27"}, source="chat", now=clock[0])
    mail(k, pk, "t1")
    k.tick()
    check("discovery e2e: a renewal mail for a subscription the user already tracks makes no suggestion and no ask", not k.store.query("suggestion") and not asks(k), None)

    # 3. no price, and bad prices: kept without one; yes refused; subscription_create path closes it (kernel side of the user's own price)
    k, pk = world("noprice")
    mail(k, pk, "n1", amount="ten dollars", currency="USD")
    sug = pending(k)[0]
    err = refused(lambda: records.feedback(k, k.store.get(sug["id"]), "useful", now=clock[0]))
    check("discovery e2e: no/bad price -> suggestion without one; yes is refused asking for the amount and nothing is tracked",
          "amount_minor" not in sug["payload"] and err and "amount" in err and not k.store.query("subscription") and k.store.get(sug["id"])["state"] == "pending", [err, sug["payload"]])
    subs.add(k, {"name": "OpenCode Go", "amount": "15.00", "interval_count": 1, "interval_unit": "month", "next_date": "2026-12-27"}, source="chat", now=clock[0])
    check("discovery e2e: the user's own price from chat then closes the suggestion", k.store.get(sug["id"])["state"] == "accepted", None)

    # 4. No -> never again, even after the 7-day expiry; and an unanswered one that expires is not asked again either
    k, pk = world("no")
    mail(k, pk, "o1")
    first = pending(k)[0]
    records.feedback(k, k.store.get(first["id"]), "not_useful", now=clock[0])
    clock[0] += 8 * D
    k.tick()
    pk = k.build_packet("patrol", clock[0])
    mail(k, pk, "o2")
    check("discovery e2e: after No the name is not asked again, not even after 8 days", not pending(k) and len(k.store.query("suggestion")) == 1, k.store.query("suggestion"))
    k, pk = world("expire")
    mail(k, pk, "e1")
    k.tick()
    clock[0] += 8 * D
    k.tick()
    st = k.store.query("suggestion")[0]["state"]
    pk = k.build_packet("patrol", clock[0])
    mail(k, pk, "e2", on=clock[0] + 3 * D)
    check("discovery e2e: an ask that nobody answered expires after 7 days and the name is still never asked a second time",
          st == "expired" and not pending(k) and len(k.store.query("suggestion")) == 1 and len(asks(k)) == 1, [st, k.store.query("suggestion")])
    clock[0] = local(2026, 12, 24)

    # 5. forget -> later mail asks nothing (already in the main part; here through a tick and a new packet too)
    k, pk = world("forget")
    mail(k, pk, "f1", amount="10.00", currency="USD")
    records.forget(k, k.store.get(pending(k)[0]["id"]), now=clock[0])
    k.tick()
    pk = k.build_packet("patrol", clock[0])
    mail(k, pk, "f2")
    check("discovery e2e: forget the suggestion, tick, a later mail in a new packet asks nothing", not pending(k) and len(k.store.query("suggestion")) == 1 and all(n["state"] in ("withdrawn", "expired") for n in asks(k)), [n["state"] for n in asks(k)])

    # 6. switches
    for label, prefs in (("subscription_discovery off", {"subscription_discovery": False}), ("subscriptions off", {"subscriptions": False})):
        k, pk = world("sw-" + label.replace(" ", "-").replace("_", "-"), **prefs)
        mail(k, pk, "s1", amount="10.00", currency="USD")
        k.tick()
        check(f"discovery e2e: {label} -> no suggestion, no ask", not k.store.query("suggestion") and not asks(k), None)

    # 8. a dated row from the same mail never stores an amount
    k, pk = world("dated")
    k.observe(pk["id"], "mail:me@example.com", [{"title": "Go in Default renews on Dec 27", "upstream_id": "d1", "ts": clock[0] - 3600, "dated": {"type": "renews", "at": renews},
                                                  "subscription": {"name": "OpenCode Go", "interval_count": 1, "interval_unit": "month", "on": renews, "amount": "10.00", "currency": "USD"}}],
              now=clock[0])
    rows = k.store.query("dated")
    flat = json.dumps([r["payload"] for r in rows])
    check("discovery e2e: the dated row keeps its date and no amount, price or currency (the suggestion holds it)",
          len(rows) == 1 and "amount" not in flat and "10.00" not in flat and "1000" not in flat and "USD" not in flat and pending(k)[0]["payload"]["amount_minor"] == 1000, rows[0]["payload"] if rows else None)

    # 9. two mails in one packet for different services: one pending email ask; the second waits and is asked after the first is answered
    k, pk = world("two")
    k.observe(pk["id"], "mail:me@example.com", [
        {"title": "OpenCode renews", "upstream_id": "w1", "ts": clock[0], "subscription": {"name": "OpenCode Go", "interval_count": 1, "interval_unit": "month", "on": renews}},
        {"title": "Mapbox renews", "upstream_id": "w2", "ts": clock[0], "subscription": {"name": "Mapbox Pro", "interval_count": 1, "interval_unit": "month", "on": renews}}], now=clock[0])
    k.tick()
    check("discovery e2e: two services in one packet -> one pending email ask, one notice", [e["payload"]["name"] for e in pending(k)] == ["OpenCode Go"] and len(asks(k)) == 1, pending(k))
    records.feedback(k, k.store.get(pending(k)[0]["id"]), "not_useful", now=clock[0])
    mail(k, pk, "w3", name="Mapbox Pro")
    k.tick()
    check("discovery e2e: once the first is answered the second service is asked on its next mail", [e["payload"]["name"] for e in pending(k)] == ["Mapbox Pro"] and len(asks(k)) == 2, pending(k))

    # 10. restart safety: the same observe and the same submit again
    k, pk = world("restart")
    mail(k, pk, "r1", amount="10.00", currency="USD")
    refs = [{"candidate_ref": r["ref"], "verdict": "skip"} for r in k.store.get(pk["id"])["payload"]["observed"]]
    k.submit(pk["id"], refs, now=clock[0])
    again = mail(k, pk, "r1", amount="10.00", currency="USD")
    k.submit(pk["id"], refs, now=clock[0])
    k.tick()
    k.tick()
    check("discovery e2e: the same mail observed again and the same submit rerun add no second suggestion or ask",
          len(k.store.query("suggestion")) == 1 and len(asks(k)) == 1, [again, k.store.query("suggestion")])

    # the bare-number price rule: amount_in never takes a bare number; bare_number only the whole reply equal to the amount
    ok, bare = subs.amount_in, subs.bare_number
    check("discovery e2e: amount_in never accepts a bare whole number; bare_number accepts only a whole reply equal to the amount",
          not ok("15", "15") and not ok("15th", "15") and ok("$15 a month", "15") and ok("1,5", "1.5")
          and bare("15", "15") and bare(" 15 ", "15.00") and bare("1,5", "1.5") is False and not bare("15", "1.5") and not bare("15", "5") and not bare("15 days", "15")
          and not bare("the 15", "15") and not bare("15th", "15") and not bare("15 16", "15") and not bare("", "15") and not bare("renews on 27", "27"), None)
    # awaiting_price: only while a priceless mail suggestion has a live ask, and only in the profile's own currency
    k, pk = world("awaiting")
    mail(k, pk, "a1", amount="lots", currency="USD")
    before = suggestions.awaiting_price(k, "OpenCode Go", None)
    k.tick()
    after = suggestions.awaiting_price(k, "OpenCode Go", None)
    check("discovery e2e: a bare number can only answer a priceless mail suggestion whose ask is live, for that name, in the profile currency",
          before is False and after is True and suggestions.awaiting_price(k, "OpenCode", "USD") and not suggestions.awaiting_price(k, "Mapbox Pro", None)
          and not suggestions.awaiting_price(k, "OpenCode Go", "EUR"), [before, after])
    kp, pkp = world("awaiting-price")
    mail(kp, pkp, "a2", amount="10.00", currency="USD")
    kp.tick()
    check("discovery e2e: a suggestion that already has a price is not awaiting one", not suggestions.awaiting_price(kp, "OpenCode Go", None), None)
    return k
