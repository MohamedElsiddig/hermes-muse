"""Kernel acceptance part: 1.0.5 review fixes for subscription discovery (the gated bare-number price, the card's Yes, blanked prices,
forgetting a name blocks related names, the interval check when a subscription closes a suggestion, mail kinds). Synthetic data only;
today is frozen at 2026-12-24, a fixed UTC+4 zone."""
from zoneinfo import ZoneInfo

from kernel._common import *  # noqa: E402,F401,F403

DUBAI = ZoneInfo("Etc/GMT-4")


def part_subscription_discovery_review(base):
    from hermes_muse import hooks, surface
    from hermes_muse.kernel import cards, sources, subscriptions as subs, suggestions
    from hermes_muse.kernel.common import one, patch
    from hermes_muse.kernel.store import keys as store_keys

    clock = [datetime(2026, 12, 24, 12, tzinfo=DUBAI).timestamp()]
    charge = datetime(2026, 12, 18, 12, tzinfo=DUBAI).timestamp()
    n = [0]

    def world(**prefs):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        k = Kernel(make_home(base / f"w{n[0]}", {"subscriptions": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None, **prefs}), adapter=host, clock=lambda: clock[0])
        return k, host, k.build_packet("patrol", clock[0])

    def mail(k, pk, name, unit="month", source="mail:work", **hint):
        n[0] += 1
        k.observe(pk["id"], source, [{"title": f"Receipt {name}", "upstream_id": f"u{n[0]}", "ts": charge,
                                      "subscription": {"name": name, "interval_count": 1, "interval_unit": unit, "on": charge, **hint}}], now=clock[0])

    def pending(k):
        return k.store.query("suggestion", state="pending")

    def call(ui, action, data):
        return ui.handle("muse_manage", {"action": action, "data": data}, {"kind": "user", "session_id": "chat"})

    def create(ui, host, reply, **fields):
        host.sessions.live_turn = lambda session_id: {"ref": "chat:1", "text": reply, "machinery": False}
        return call(ui, "subscription_create", {"name": "Hulu", "amount": "15", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18", "quote": reply, **fields})

    # -- W1: a bare number is a price only as the answer to a priceless mail suggestion, in the profile currency, on create ----------
    k, host, pk = world()
    ui = surface.Surface(k)
    plain = create(ui, host, "3", amount="3")
    check("bare number: '3' with no pending suggestion is refused (field amount) and nothing is saved",
          not plain["ok"] and plain["field"] == "data.amount" and not k.store.query("subscription"), plain)
    mail(k, pk, "Hulu")
    k.tick()
    other = create(ui, host, "15", name="Disney")
    cur = create(ui, host, "15", currency="AED")
    check("bare number: '15' for an unrelated name, or in another currency than subscription_currency, is refused",
          not other["ok"] and other["field"] == "data.amount" and not cur["ok"] and cur["field"] == "data.amount" and not k.store.query("subscription"), [other, cur])
    upd_made = subs.add(k, {"name": "Disney", "amount": "9.00", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])[0]
    host.sessions.live_turn = lambda session_id: {"ref": "chat:2", "text": "15", "machinery": False}
    upd = call(ui, "subscription_update", {"id": upd_made["id"], "amount": "15", "quote": "15"})
    check("bare number: never accepted for subscription_update", not upd["ok"] and upd["field"] == "data.amount" and k.store.get(upd_made["id"])["payload"]["amount_minor"] == 900, upd)
    # the waiting priceless "Hulu" suggestion is monthly; a yearly Hulu subscription is related by name but does not close it
    hulu = subs.add(k, {"name": "Hulu", "amount": "9.00", "interval_count": 1, "interval_unit": "year", "next_date": "2027-01-18"}, source="chat", now=clock[0])[0]
    host.sessions.live_turn = lambda session_id: {"ref": "chat:3", "text": "15", "machinery": False}
    upd2 = call(ui, "subscription_update", {"id": hulu["id"], "amount": "15", "quote": "15"})
    check("bare number: refused for subscription_update even with a related priceless suggestion waiting",
          len(pending(k)) == 1 and not upd2["ok"] and upd2["field"] == "data.amount" and k.store.get(hulu["id"])["payload"]["amount_minor"] == 900, upd2)
    good = create(ui, host, "15")
    sug = [e for e in k.store.query("suggestion") if e["payload"]["name"] == "Hulu"][0]
    check("bare number: '15' for the waiting mail suggestion in the profile currency saves it and closes the suggestion",
          good["ok"] and good["result"]["result"] == "created" and k.store.get(sug["id"])["state"] == "accepted"
          and k.store.get(good["result"]["id"])["payload"]["amount_minor"] == 1500, good)

    # -- W2: the line asks for the price and date; the card has no Yes without a price --------------------------------------------
    k, host, pk = world()
    mail(k, pk, "Hulu")
    mail_priced = k.store.query("suggestion")[0]
    k.tick()
    line = hooks.suggestion_line(suggestions.live_pending(k)[0], DUBAI)
    check("hook line without a price: the question must state the date and that no price is known, and a bare 'Track Hulu?' is never a yes",
          "the next renewal date 2027-01-18 and that no price is known" in line and 'bare "Track Hulu?"' in line, line)
    notice = [e for e in k.store.query("notice") if e["payload"].get("evidence") == [f"suggestion:{mail_priced['id']}"]][0]
    check("card: a mail suggestion without a price offers only No (no Yes)", [a["label"] for a in cards._offered(k.store, notice["payload"])] == ["No"], cards._offered(k.store, notice["payload"]))
    patch(k.store, notice["id"], "sending", reason="test", payload={"ui_chat": "chat"}, now=clock[0])
    patch(k.store, notice["id"], "sent", reason="test", payload={"sent_at": clock[0]}, now=clock[0])
    k.adapter.command_caller = lambda session_id=None, **kw: "user"
    try:
        cards.press(k, store_keys.card_id(notice["id"]), action="accept", now=clock[0])
        refused = None
    except cards.Refused as exc:
        refused = str(exc)
    check("card: a forced Yes says to tell the price in chat first, never the model instruction",
          refused == "Tell me the price in chat first." and k.store.get(mail_priced["id"])["state"] == "pending", refused)
    k2, host2, pk2 = world()
    mail(k2, pk2, "Hulu", amount="9.99", currency="USD")
    k2.tick()
    line2 = hooks.suggestion_line(suggestions.live_pending(k2)[0], DUBAI)
    note2 = [e for e in k2.store.query("notice") if e["payload"].get("topic") == "muse-subscriptions"][0]
    check("hook line with a price: states the mail price and date; the card keeps Yes and No",
          "USD 9.99 and the next renewal date 2027-01-18" in line2 and [a["label"] for a in cards._offered(k2.store, note2["payload"])] == ["Yes", "No"], line2)

    # -- S1: a dismissed or expired suggestion keeps no price --------------------------------------------------------------------
    k3, host3, pk3 = world()
    mail(k3, pk3, "Hulu", amount="9.99", currency="USD")
    s3 = pending(k3)[0]
    suggestions.dismiss(k3, s3["id"], "not_useful", clock[0])
    suggestions.dismiss(k3, s3["id"], "not_useful", clock[0])
    p3 = k3.store.get(s3["id"])["payload"]
    check("blank: dismissing clears the proposed amount and currency, and a second dismissal is a no-op", p3["amount_minor"] is None and p3["currency"] is None and p3["name"] == "Hulu", p3)
    k4, host4, pk4 = world()
    mail(k4, pk4, "Disney", amount="9.99", currency="USD")
    s4 = pending(k4)[0]
    clock[0] += 8 * D
    k4.store.tick(clock[0])
    expired = k4.store.get(s4["id"])
    held = expired["payload"]["amount_minor"]
    k4.tick()
    k4.tick()
    after = k4.store.get(s4["id"])
    check("blank: an expired suggestion keeps its price until the tick step clears it, which is idempotent",
          expired["state"] == "expired" and held == 999 and after["payload"]["amount_minor"] is None and after["payload"]["currency"] is None
          and after["version"] == k4.store.get(s4["id"])["version"], [expired["state"], held, after["payload"]])
    clock[0] -= 8 * D

    # -- S2: forgetting a name blocks related names without keeping the name --------------------------------------------------------
    for label, how in (("suggestion", lambda kk, e: records.forget(kk, e, now=clock[0])), ("subscription", None)):
        kk, hh, pp = world()
        if how:
            mail(kk, pp, "Netflix")
            target = pending(kk)[0]
            how(kk, target)
        else:
            made = subs.add(kk, {"name": "Netflix", "amount": "15.00", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])[0]
            records.forget(kk, kk.store.get(made["id"]), now=clock[0])
        mail(kk, pp, "Netflix Premium")
        mail(kk, pp, "The Netflix Kids")
        tombs = [t for t in kk.store.query("tombstone") if t["natural_key"].startswith("suggest-head:")]
        check(f"forget {label}: related names ('Netflix Premium') are never asked about, and no tombstone holds the name",
              not pending(kk) and len(tombs) == 1 and "netflix" not in json.dumps(tombs).lower() and one(kk.store, "tombstone", store_keys.subscription_head_key("Netflix Premium")), tombs)
    check("forget: a name with no word of 3 letters has no head key", store_keys.subscription_head_key("X1") is None, None)

    # -- S3: a subscription closes only the suggestion with the same interval --------------------------------------------------------
    k5, host5, pk5 = world()
    mail(k5, pk5, "Apple TV", unit="month")
    subs.add(k5, {"name": "Apple", "amount": "9.99", "interval_count": 1, "interval_unit": "year", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    still = pending(k5)
    subs.add(k5, {"name": "Apple", "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    check("tracked: a yearly 'Apple' leaves a pending monthly 'Apple TV' open; a monthly one closes it",
          len(still) == 1 and not pending(k5) and k5.store.get(still[0]["id"])["state"] == "accepted", [s["payload"]["name"] for s in still])

    # -- S4: every mail kind is a mail source with the mail interval --------------------------------------------------------------------
    kinds = ("gmail", "proton", "icloud", "fastmail", "yahoo", "zoho", "mail")
    check("mail kinds: each is a mail source and has the 30-minute mail interval, from one shared set",
          all(sources.is_mail(f"{kd}:me") and sources.interval(f"{kd}:me") == sources.interval("mail:me") == 1800 for kd in kinds)
          and sources.interval("web:x") == 6 * H and sources.interval("slack:x") == sources.DEFAULT_INTERVAL, None)

    # -- S5: quotes and newlines never reach a stored name ------------------------------------------------------------------------------
    k6, host6, pk6 = world()
    mail(k6, pk6, 'Net"flix\n"Plus\u201d \'x\'')
    check("name: quote characters and newlines are stripped from the captured name", [e["payload"]["name"] for e in pending(k6)] == ["Netflix Plus x"], [e["payload"]["name"] for e in pending(k6)])
    return k
