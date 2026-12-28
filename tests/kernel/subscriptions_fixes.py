"""Kernel acceptance part: 1.0.3 review fixes for subscriptions (reminder redraft and rewording, re-keying on rename, F10 matching,
CSV round trips, amount_in, the offer scan), synthetic data only; today is frozen at 2026-12-24, a fixed UTC+4 zone."""
import time as wall
from datetime import date
from zoneinfo import ZoneInfo

from kernel._common import *  # noqa: E402,F401,F403
from datetime import time as at_time  # noqa: E402 (the star import brings the module)

DUBAI = ZoneInfo("Etc/GMT-4")


def part_subscription_fixes(base):
    from hermes_muse.calendar import local_boundary
    from hermes_muse.content_io import DomainError
    from hermes_muse.kernel import companion, dated, notifier, subscriptions as subs, suggestions
    from hermes_muse.kernel.common import one
    from hermes_muse.kernel.store import keys as store_keys

    clock = [datetime(2026, 12, 24, 12, tzinfo=DUBAI).timestamp()]

    def world(name, **prefs):
        (base / name).mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        return Kernel(make_home(base / name, {"subscriptions": True, "ordinary_per_day": None, **prefs}), adapter=host, clock=lambda: clock[0]), host

    def add(k, name, amount, day, **more):
        return subs.add(k, {"name": name, "amount": amount, "interval_count": 1, "interval_unit": "month", "next_date": day, **more},
                        source="chat", now=clock[0])[0]

    def reminders(k):
        return sorted((n for n in k.store.query("notice") if n["payload"].get("topic") == notifier.SUBSCRIPTIONS_TOPIC),
                      key=lambda n: (n["natural_key"], n["payload"].get("generation", 0)))

    # -- 1: the offer scan is linear and capped -----------------------------------------------------
    started = wall.perf_counter()
    for text in ("x" * 50000, "1," * 25000, "$1" * 25000, "a month " * 8000):
        companion.sub_hint(text)
        subs.amount_in(text, "5")
    check("subs fix: a 50k message with no match, or full of digits and commas, is scanned in under 0.2 s",
          wall.perf_counter() - started < 0.2, round(wall.perf_counter() - started, 3))
    check("subs fix: the hint still needs an amount and a cue, or signed up for; only the first 4000 characters count",
          companion.sub_hint("I pay $15.99 a month for Netflix") and companion.sub_hint("I signed up for Notion")
          and not companion.sub_hint("a $5000 budget") and not companion.sub_hint("y" * 4000 + " $15.99 a month"), None)

    # -- 2, 3: a pause then a resume, and an edit, keep the reminder -------------------------------
    k, host = world("redraft")
    row = add(k, "Netflix", "15.99", "2026-12-31")  # 7 days out: the lead-7 reminder is due today
    k.tick()
    first = reminders(k)
    subs.set_state(k, row["id"], "paused", clock[0])
    subs.set_state(k, row["id"], "active", clock[0])
    k.tick()
    after = reminders(k)
    check("subs fix: a reminder withdrawn by a pause is drafted again on resume (a new generation in the same slot)",
          len(first) == 1 and first[0]["state"] == "scheduled" and [n["state"] for n in after] == ["withdrawn", "scheduled"]
          and {n["natural_key"] for n in after} == {first[0]["natural_key"]} and after[1]["payload"]["generation"] == 1, [(n["state"], n["natural_key"]) for n in after])
    live = after[1]
    subs.update(k, row["id"], {"amount": "17.50"}, clock[0])
    now_rows = reminders(k)
    new = now_rows[-1]
    check("subs fix: a new amount rewrites the unsent reminder in place (superseded, generation +1, same expiry, new words, title kept current)",
          [n["state"] for n in now_rows] == ["withdrawn", "superseded", "scheduled"] and "17.50" in new["payload"]["text"] and "15.99" not in new["payload"]["text"]
          and new["payload"]["generation"] == 2 and new["deadline"] == live["deadline"] and new["payload"]["title"] == "Netflix", [(n["state"], n["payload"]["text"]) for n in now_rows])
    subs.update(k, row["id"], {"name": "Netflix HD"}, clock[0])
    renamed = reminders(k)[-1]
    check("subs fix: a rename rewrites the reminder with the new name, and the same-day lead is not drafted twice",
          renamed["state"] == "scheduled" and renamed["payload"]["title"] == "Netflix HD" and renamed["payload"]["text"].startswith("Netflix HD ")
          and (k.tick() or True) and len([n for n in reminders(k) if n["state"] == "scheduled"]) == 1, renamed["payload"]["text"])
    subs.update(k, row["id"], {"next_date": "2027-01-05"}, clock[0])
    check("subs fix: a new date withdraws the unsent reminder instead of rewriting it",
          [n["state"] for n in reminders(k) if n["state"] not in ("withdrawn", "superseded")] == [], [n["state"] for n in reminders(k)])
    # a rating-withdrawn (not ours) reminder is never revived
    k2, _ = world("stopped")
    other = add(k2, "Hulu", "9.99", "2026-12-31")
    k2.tick()
    mine = reminders(k2)[0]
    notifier.withdraw(k2, mine["id"], reason="feedback:stop", now=clock[0])
    k2.tick()
    check("subs fix: a reminder the user's rating or a blocked topic withdrew is not redrafted", [n["state"] for n in reminders(k2)] == ["withdrawn"], None)

    # -- 10a: the reminder expires at the end of the local day (DST-safe boundary) -------------------
    check("subs fix: a reminder expires at the local end of its day, from calendar.local_boundary",
          first[0]["deadline"] == local_boundary(datetime.combine(date(2026, 12, 25), at_time()), DUBAI).timestamp(), first[0]["deadline"])

    # -- 4: F10 matching ---------------------------------------------------------------------------
    google = {"name": "Google", "anchor": "2026-12-26", "anchor_day": 26, "interval_unit": "month", "interval_count": 1, "amount_minor": 1000, "currency": "USD", "auto_renew": True}
    day = date(2026, 12, 26)
    check("subs fix: a name covers a renewal title only as most of its significant words; plan, trial, renews are ignored",
          not subs.covers([google], "Google One renews", day) and subs.covers([google], "Google renews", day) and subs.covers([google], "Google plan renewal", day)
          and subs.covers([{**google, "name": "Google One"}], "Google One subscription renews", day) and not subs.covers([google], "Netflix renews", day), None)
    k3, _ = world("f10", renewals=True)
    add(k3, "Google", "10.00", "2026-12-26")
    at = datetime(2026, 12, 26, 9, tzinfo=DUBAI).timestamp()
    renews = k3.store.create("dated", "dated:synthetic-renews", {"type": "renews", "title": "Google renews", "at": at, "upstream_id": "u1"}, deadline=at + 86400, now=clock[0])
    trial = k3.store.create("dated", "dated:synthetic-trial", {"type": "trial_ends", "title": "Google trial ends", "at": at, "upstream_id": "u2"}, deadline=at + 86400, now=clock[0])
    listed = {e["id"] for e in dated._rows(k3, clock[0])}
    dated.tick(k3, clock[0])
    decisions = [d for d in k3.store.query("decision") if d["payload"]["reason"] == "subscription_covered"]
    check("subs fix: a covered renewal is hidden and logs one ID-only decision per day; a trial end of the same service is still listed",
          renews["id"] not in listed and trial["id"] in listed and len(decisions) == 1 and decisions[0]["payload"]["subject"] == renews["id"]
          and (dated.tick(k3, clock[0]) or True) and len([d for d in k3.store.query("decision") if d["payload"]["reason"] == "subscription_covered"]) == 1, None)

    # -- 5: a rename re-keys the row and refuses a collision ----------------------------------------
    k4, _ = world("rekey")
    a, b = add(k4, "Alpha", "5.00", "2027-01-10"), add(k4, "Beta", "6.00", "2027-01-10")
    subs.update(k4, a["id"], {"name": "Gamma"}, clock[0])
    key = store_keys.subscription_key("Gamma", "USD", 1, "month")
    try:
        subs.update(k4, b["id"], {"name": "gamma"}, clock[0])
        collided = None
    except subs.FieldError as exc:
        collided = exc.field
    again, how = subs.add(k4, {"name": "Alpha", "amount": "5.00", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-10"}, source="chat", now=clock[0])
    check("subs fix: a rename recomputes the natural key, a key another row holds is refused on field name, and the old name is a new row",
          k4.store.get(a["id"])["natural_key"] == key and collided == "name" and k4.store.get(b["id"])["payload"]["name"] == "Beta"
          and how == "created" and again["id"] not in (a["id"], b["id"])
          and subs.add(k4, {"name": "Gamma", "amount": "5.00", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-10"}, source="chat", now=clock[0])[1] == "existing", collided)
    subs.update(k4, a["id"], {"interval_unit": "year"}, clock[0])
    check("subs fix: a new interval re-keys too, so the suggestion and the intake dedupe see the same key",
          k4.store.get(a["id"])["natural_key"] == store_keys.subscription_key("Gamma", "USD", 1, "year"), None)

    # -- 6, 7: CSV round trips ----------------------------------------------------------------------
    k5, _ = world("csv")
    add(k5, "Rent Box", "10.00", "2027-01-31")
    add(k5, "=Cmd", "3.00", "2027-01-10", notes="+x")
    text = subs.export_csv(k5.store.query("subscription"), date(2026, 12, 24))
    k6, _ = world("csv2")
    done = subs.import_csv(k6, text, True, clock[0])
    imported = {e["payload"]["name"]: e["payload"] for e in k6.store.query("subscription")}
    check("subs fix: export then import keeps the 31st (anchor_day), and drops the formula guard's apostrophe again",
          done["counts"] == {"ok": 2, "existing": 0, "error": 0} and "anchor_day" in text.splitlines()[0]
          and imported["Rent Box"]["anchor_day"] == 31 and imported["Rent Box"]["anchor"] == "2027-01-31"
          and "=Cmd" in imported and imported["=Cmd"]["notes"] == "+x", {n: p["anchor_day"] for n, p in imported.items()})
    again2 = subs.import_csv(k6, subs.export_csv(k6.store.query("subscription"), date(2026, 12, 24)), True, clock[0])
    check("subs fix: a second export and import is a no-op (all existing)", again2["counts"] == {"ok": 0, "existing": 2, "error": 0}, again2["counts"])
    wrong = subs.import_csv(k6, text.replace(",31\r", ",9\r").replace("Rent Box", "Rent Two"), False, clock[0])
    check("subs fix: an anchor_day that does not fit next_date is ignored", wrong["counts"]["error"] == 0, wrong["rows"])
    # -- 10d: a row whose write fails is that row's error ---------------------------------------------
    k7, _ = world("rowfail")
    real = subs.add

    def flaky(k, raw, **kw):
        if raw["name"] == "Boom":
            raise ValueError("synthetic write failure")
        return real(k, raw, **kw)
    subs.add = flaky
    try:
        out = subs.import_csv(k7, "name,amount,interval_count,interval_unit,next_date\nFine,1.00,1,month,2027-01-10\nBoom,2.00,1,month,2027-01-10\nLast,3.00,1,month,2027-01-10\n", True, clock[0])
    finally:
        subs.add = real
    check("subs fix: a row that cannot be written is its own error; the rows around it are imported",
          [r["status"] for r in out["rows"]] == ["ok", "error", "ok"] and len(k7.store.query("subscription")) == 2, out["rows"])

    # -- 8: amount_in -------------------------------------------------------------------------------
    f = subs.amount_in
    check("subs fix: the amount must be the price: beside a symbol or code, or before a recurring cue",
          f("I pay $12.99 a month", "12.99") and f("12.99 USD", "12.99") and f("USD 12.99", "12.99") and f("12.99/mo", "12.99")
          and f("about 10 dollars monthly", "10") and f("$1,299.00 a year", "1299") and f("$12.990 a month", "12.99"), None)
    check("subs fix: a day of the month, a count, a whole number with no cue and a different price do not count",
          not f("renews on the 15th", "15") and not f("every 1 month", "1") and not f("I pay for 2 months", "2")
          and not f("I pay $12.99 on the 15th", "15") and not f("I pay 9 for Hulu", "9") and not f("I pay $12.99 a month", "13.00"), None)
    check("subs fix: 12,99 is 12.99, never 1299; a bare decimal counts only when nothing else is a price",
          f("12,99 EUR a month", "12.99") and not f("12,99 EUR a month", "1299") and f("Hulu is 9.99 now", "9.99")
          and not f("Hulu is 9.99 now, $5 a month", "9.99"), None)

    # -- 10c: a switched-off subscriptions preference hides the pending suggestion line ---------------
    k8, host8 = world("pending")
    sug = suggestions.add(k8, "subscription", "chat:1", fields={"name": "Cloud", "amount_minor": 500, "currency": "USD", "interval_count": 1,
                          "interval_unit": "month", "next_date": "2027-01-10", "quote": "I pay $5.00 a month for Cloud"}, now=clock[0])
    k8.tick()
    shown = len(suggestions.live_pending(k8))
    (k8.home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"start_hour": 0, "end_hour": 24, "subscriptions": false} -->\n', encoding="utf-8")
    check("subs fix: with subscriptions off the pending subscription suggestion is not shown to the model",
          sug is not None and shown == 1 and suggestions.live_pending(k8) == [], shown)
    # a pending suggestion is keyed like a subscription: a different message for the same service is not a second suggestion
    k9, _ = world("pending-key")
    f1 = {"name": "Cloud", "amount_minor": 500, "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-10", "quote": "I pay $5.00 a month for Cloud"}
    one_s = suggestions.add(k9, "subscription", "chat:1", fields=f1, now=clock[0])
    two_s = suggestions.add(k9, "subscription", "chat:2", fields={**f1, "name": "CLOUD!"}, now=clock[0])
    check("subs fix: the pending-suggestion dedupe uses the subscription key (case and punctuation do not make a second one)", one_s is not None and two_s is None, None)
    # -- the reserved-topic bypass is for muse-subscriptions only; a rekey is logged ----------------------------
    k10, _ = world("reserved")
    refused = {}
    for topic in (notifier.HEALTH_TOPIC, notifier.FADE_TOPIC, notifier.BRIEF_TOPIC):
        old = notifier.draft(k10, text="Synthetic", priority="ordinary", title="t", topic=topic, kind="tell", notice_key=f"x:{topic}", now=clock[0])
        try:
            notifier.supersede(k10, old["id"], text="New", evidence=["e1"], now=clock[0], expires=clock[0] + 3600)
            refused[topic] = None
        except PermissionError as exc:
            refused[topic] = str(exc)
    check("subs fix: a health, fade or brief notice superseded with `expires` is still refused", all(refused.values()) and len(refused) == 3, refused)
    rk = add(k10, "Rekeyed", "1.00", "2027-01-10")
    subs.update(k10, rk["id"], {"name": "Renamed"}, clock[0])
    check("subs fix: a rekey writes an event row (same state, reason rekey)",
          any(e["reason"] == "rekey" and e["from_state"] == e["to_state"] for e in k10.store.events(rk["id"])), None)
    return k
