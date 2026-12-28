"""Kernel acceptance part: 1.0.41 subscription logos fetched from each service's own site (matcher, host fetch rules, tick step, cache, view).
Synthetic data only; no network: the host fetch is driven through injected responses."""
import struct
import time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from kernel._common import *  # noqa: E402,F401,F403

DUBAI = ZoneInfo("Asia/Dubai")


def png(side):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", side, side) + b"\x08\x06\x00\x00\x00" + b"\0" * 8


def ico(side):
    return b"\x00\x00\x01\x00" + struct.pack("<H", 1) + bytes([side % 256, side % 256]) + b"\0" * 14


def part_v0141_logos(base):
    from hermes_muse import logos
    from hermes_muse.host import logos as host_logos, net
    from hermes_muse.kernel import fence, logofetch, subscriptions as subs, calendar_view

    # -- the matcher: bundled slug first, own domain for what Simple Icons lacks ------------------------------------------
    check("matcher: a bundled brand keeps its slug and has no domain entry; the missing ones map to their own site",
          logos.slug("Netflix") == "netflix" and logos.domain("Netflix") is None
          and [logos.domain(n) for n in ("Prime Video", "Amazon Prime", "ChatGPT Plus", "Microsoft 365", "Disney+", "Hulu", "Slack", "Xbox Game Pass", "LinkedIn Premium")]
          == ["primevideo.com", "amazon.com", "chatgpt.com", "microsoft.com", "disneyplus.com", "hulu.com", "slack.com", "xbox.com", "linkedin.com"]
          and logos.slug("Apple iCloud") == "icloud" and logos.domain("Duplex") is None and logos.domain("My gym") is None, None)

    # -- host rules: magic bytes, size, own site, https, public addresses --------------------------------------------------
    svg, html = b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"<!doctype html><html>"
    check("host: png/ico/jpg/webp are told by magic bytes; svg and html are not images; side is read from the header",
          host_logos.kind(png(64)) == "png" and host_logos.kind(ico(48)) == "ico" and host_logos.kind(b"\xff\xd8\xff\xe0") == "jpg"
          and host_logos.kind(b"RIFF\0\0\0\0WEBPVP8X") == "webp" and host_logos.kind(svg) is None and host_logos.kind(html) is None
          and host_logos.side(png(64), "png") == 64 and host_logos.side(ico(48), "ico") == 48 and host_logos.side(ico(0), "ico") == 256
          and host_logos.side(b"\x89PNG", "png") == 0, None)

    class Res:
        def __init__(self, status, body=b"", location=None, pause=0):
            self.status, self.body, self.location, self.pause = status, body, location, pause

        def getheader(self, name):
            return self.location

        def read(self, n):
            time.sleep(self.pause)
            chunk, self.body = self.body[:n], self.body[n:]
            return chunk

    class Conn:
        sent = []

        def __init__(self, host, ips, timeout):
            self.host, self.ips, self.sock = host, ips, SimpleNamespace(settimeout=lambda t: None)

        def request(self, method, path, headers=None):
            Conn.sent.append((self.host, path))
            self.res = Conn.plan[(self.host, path)]

        def getresponse(self):
            return self.res

        def close(self):
            pass

    def run_get(plan, url, domain="example.com", limit=1000, within=30, addresses=lambda host, timeout=5: ["93.184.216.34"]):
        Conn.plan, Conn.sent = plan, []
        with mock.patch.object(host_logos, "_Pinned", Conn), mock.patch.object(host_logos, "public_addresses", addresses):
            try:
                return host_logos._get(url, domain, limit, time.monotonic() + within)
            except Exception as exc:  # noqa: BLE001
                return exc

    ok = run_get({("example.com", "/"): Res(200, b"hi")}, "https://example.com/")
    check("host get: an https page on the service's own site is read", ok == b"hi", ok)
    refused = {u: run_get({}, u) for u in ("http://example.com/", "https://example.org/", "https://user@example.com/", "https://example.com:8443/", "https://evil-example.com/", "file:///etc/passwd")}
    check("host get: http, another domain (also a look-alike), userinfo, another port and other schemes are refused before any connection",
          all(isinstance(v, ValueError) for v in refused.values()) and not Conn.sent, {u: str(v) for u, v in refused.items()})
    sub_ok = run_get({("www.example.com", "/"): Res(200, b"w")}, "https://www.example.com/")
    check("host get: a subdomain of the service is its own site", sub_ok == b"w", sub_ok)
    hop = run_get({("example.com", "/"): Res(302, location="http://example.com/x")}, "https://example.com/")
    cross = run_get({("example.com", "/"): Res(301, location="https://other.test/")}, "https://example.com/")
    chain = {("example.com", f"/{n}"): Res(302, location=f"/{n + 1}") for n in range(6)}
    many = run_get(chain, "https://example.com/0")
    chain_ok = run_get({**{("example.com", f"/{n}"): Res(302, location=f"/{n + 1}") for n in range(3)}, ("example.com", "/3"): Res(200, b"x")}, "https://example.com/0")
    check("host get: every redirect is checked again (to http or another site: refused), at most 3 are followed",
          isinstance(hop, ValueError) and isinstance(cross, ValueError) and isinstance(many, ValueError) and "redirects" in str(many) and chain_ok == b"x", [hop, cross, many, chain_ok])
    private = run_get({("example.com", "/"): Res(200, b"x")}, "https://example.com/", addresses=lambda host, timeout=5: (_ for _ in ()).throw(ValueError("not public")))
    big = run_get({("example.com", "/"): Res(200, b"x" * 20)}, "https://example.com/", limit=10)
    bad = run_get({("example.com", "/"): Res(404)}, "https://example.com/")
    check("host get: a name that resolves to a private address, a body over the limit and a non-200 are errors, never an empty answer",
          isinstance(private, ValueError) and isinstance(big, ValueError) and isinstance(bad, ValueError), [private, big, bad])
    with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443)), (2, 1, 6, "", ("10.0.0.5", 443))]):
        mixed = None
        try:
            net.public_addresses("example.com")
        except ValueError as exc:
            mixed = str(exc)
    with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]):
        good = net.public_addresses("example.com")
    check("net: a host is public only when every address it resolves to is global", mixed and good == ["93.184.216.34"], [mixed, good])
    check("net: the job fence still uses the same public check",
          fence.public_url("https://example.com/a.png") and not fence.public_url("http://127.0.0.1/a.png") and not fence.public_url("http://2130706433/") and fence.public_url is net.public_url, None)

    # -- the fetch: icon links of the home page, then the usual paths; at least 32 px; one failed answer is an error --------
    adapter = HostAdapter(make_home(base))
    page = (b"<html><head><link rel='icon' href='/small.png' sizes='16x16'><link rel='apple-touch-icon' href='/touch.png' sizes='180x180'>"
            b"<link rel='icon' href='https://cdn.other.test/x.png'></head></html>")
    files = {"/": page, "/small.png": png(16), "/touch.png": png(180), "/apple-touch-icon.png": png(64), "/favicon.ico": ico(48)}
    calls = []

    def fake_get(url, domain, limit, deadline):
        calls.append(url)
        path = url.split("example.com", 1)[1] if "example.com" in url else None
        if path not in files:
            raise ValueError("status 404")
        return files[path]

    with mock.patch.object(host_logos, "_get", fake_get):
        first = adapter.logos.fetch("example.com")
        files["/touch.png"] = svg
        second = adapter.logos.fetch("example.com")
        del files["/"]
        third = adapter.logos.fetch("example.com")
        files.pop("/apple-touch-icon.png")
        files["/favicon.ico"] = png(16)
        fourth = adapter.logos.fetch("example.com")
    check("fetch: the largest declared icon wins; an svg or a too-small image is skipped for the next; no home page still tries the usual paths",
          first["ext"] == "png" and host_logos.side(first["data"], "png") == 180 and host_logos.side(second["data"], "png") == 64 and third["data"] == png(64) and "error" in fourth, [first.get("ext"), second.get("ext"), third.get("ext"), fourth])
    with mock.patch.object(host_logos, "_get", side_effect=OSError("network is unreachable")):
        offline = adapter.logos.fetch("example.com")
    check("fetch: no network is {error: unreachable} without a recorded fault", offline == {"error": "unreachable"} and adapter.fault_count == 0, offline)
    check("fetch: a bad domain is refused without a request", adapter.logos.fetch("../etc") == {"error": "bad_domain"} and adapter.logos.fetch("localhost") == {"error": "bad_domain"}, None)
    with mock.patch.object(host_logos, "_get", side_effect=RuntimeError("boom")):
        broken = adapter.logos.fetch("example.com")
    check("fetch: an unexpected host failure is {error: host_error} and a recorded fault, not a raise", broken == {"error": "host_error"} and adapter.fault_count == 1, broken)
    # -- the wait is bounded: slow bodies, slow lookups, huge or empty images, addresses that embed another one ---------------
    slow = run_get({("example.com", "/"): Res(200, b"x" * 40000, pause=0.1)}, "https://example.com/", limit=100000, within=0.15)
    check("host get: the deadline holds while the body arrives (a slow server cannot stretch it)", isinstance(slow, TimeoutError), slow)
    spent = run_get({("example.com", "/"): Res(200, b"x")}, "https://example.com/", within=-1)
    check("host get: no request starts after the deadline", isinstance(spent, TimeoutError) and not Conn.sent, spent)
    with mock.patch("socket.getaddrinfo", side_effect=lambda *a, **kw: time.sleep(1)):
        began = time.monotonic()
        try:
            net.public_addresses("example.com", timeout=0.1)
            lookup = None
        except TimeoutError as exc:
            lookup = exc
    check("net: a slow name lookup is given up after its timeout", lookup is not None and time.monotonic() - began < 0.8, lookup)
    check("net: NAT64 and 6to4 addresses (they carry any IPv4 address) are not public, ordinary IPv6 is",
          not net._global("64:ff9b::a00:1") and not net._global("2002:7f00:1::1") and net._global("2606:4700::1111"), None)
    empty_ico = b"\0\0\1\0\0\0"
    check("host: an icon file with no images has side 0 instead of raising", host_logos.side(empty_ico, "ico") == 0, None)
    with mock.patch.object(host_logos, "_get", lambda url, domain, limit, deadline: {"/": b"<html></html>", "/apple-touch-icon.png": png(4096), "/favicon.ico": ico(48)}.get(url.split("example.com", 1)[1]) or (_ for _ in ()).throw(ValueError("404"))):
        huge = adapter.logos.fetch("example.com")
    check("fetch: an image declaring more than 2048 px a side is skipped for the next one", huge.get("ext") == "ico", huge)
    tried = []

    def timing_out(url, domain, limit, deadline):
        tried.append(url)
        raise TimeoutError("budget")

    with mock.patch.object(host_logos, "_get", timing_out):
        late = adapter.logos.fetch("example.com")
    check("fetch: a timeout ends the domain at once (one request, {error: unreachable})", late == {"error": "unreachable"} and len(tried) == 1, [late, tried])
    seen = []

    class Two:
        def __init__(self, host, ips, timeout):
            seen.append(ips)
            self.ips, self.timeout = ips, timeout

    refusing = []
    real = host_logos.socket.create_connection

    def create(addr, timeout):
        refusing.append(addr[0])
        if addr[0] == "1.1.1.1":
            raise OSError("refused")
        raise OSError("second tried")

    with mock.patch.object(host_logos.socket, "create_connection", create):
        conn = host_logos._Pinned("example.com", ["1.1.1.1", "9.9.9.9"], 1)
        try:
            conn.connect()
        except OSError:
            pass
    check("host: when the first address does not answer the next resolved one is tried", refusing == ["1.1.1.1", "9.9.9.9"], refusing)

    # -- the tick step ------------------------------------------------------------------------------------------------------
    clock = [datetime(2026, 12, 28, 12, tzinfo=DUBAI).timestamp()]
    host = FakeHost(lambda: clock[0])
    host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
    asked = []
    answers = {}

    def fetch(domain, deadline=None):
        asked.append(domain)
        return answers.get(domain, {"data": png(64), "ext": "png"})

    host.logos = SimpleNamespace(fetch=fetch)
    k = Kernel(make_home(base / "tick" if (base / "tick").mkdir() is None else base, {"subscriptions": True}), adapter=host, clock=lambda: clock[0])
    names = ["Netflix", "Hulu", "Disney+", "Slack", "Canva", "Xbox", "Neighbourhood Co-op"]
    for name in names:
        subs.add(k, {"name": name, "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    report = k.tick(clock[0], logos=True)
    check("logos step: only active subscriptions without a bundled logo and with a known domain, at most 3 a tick, in the tick's report",
          len(set(asked)) == 3 and set(asked) <= {"canva.com", "disneyplus.com", "hulu.com", "slack.com", "xbox.com"} and report.get("logos") == 3 and "logos" not in report.get("errors", {}), [asked, report.get("logos")])
    meta = k.store.meta("logos")
    rel = {d: r["file"] for d, r in meta.items()}
    check("logos step: meta.logos records at/ok/file/sha/tries and the file is under muse/logos/<sha256(domain)[:16]>.png",
          all(r["ok"] and r["tries"] == 0 and r["at"] == clock[0] for r in meta.values())
          and rel[asked[0]] == hashlib.sha256(asked[0].encode()).hexdigest()[:16] + ".png" and (k.home / "muse" / "logos" / rel[asked[0]]).read_bytes() == png(64), rel)
    k.tick(clock[0] + 70, logos=True)
    rel = {d: r["file"] for d, r in k.store.meta("logos").items()}
    check("logos step: the next tick takes the rest (slack, xbox); nothing is asked twice and Netflix and the unknown name never are",
          sorted(asked) == ["canva.com", "disneyplus.com", "hulu.com", "slack.com", "xbox.com"], asked)
    before = len(asked)
    k.tick(clock[0] + 29 * D, logos=True)
    check("logos step: a good icon is not refreshed before 30 days", len(asked) == before, asked[before:])
    clock[0] += 31 * D
    k.tick(clock[0], logos=True)
    k.tick(clock[0] + 70, logos=True)
    check("logos step: after 30 days each icon is asked again (three a tick)", len(asked) == before + 5 and len(set(asked[before:])) == 5, asked[before:])

    asked.clear()
    k4 = Kernel(make_home(base / "backoff" if (base / "backoff").mkdir() is None else None, {"subscriptions": True}), adapter=host, clock=lambda: clock[0])
    subs.add(k4, {"name": "Hulu", "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    k4.tick(clock[0], logos=True)
    good = k4.store.meta("logos")["hulu.com"]["file"]
    answers["hulu.com"] = {"error": "no_icon"}
    clock[0] += 31 * D
    k4.tick(clock[0], logos=True)
    row = k4.store.meta("logos")["hulu.com"]
    check("logos step: a failed refresh keeps the old good icon and counts a try", row["ok"] is False and row["tries"] == 1 and row["file"] == good and row["why"] == "no_icon", row)
    gaps = []
    for expected in (D, 7 * D, 30 * D):
        clock[0] += expected - 60
        k4.tick(clock[0], logos=True)
        early = asked.count("hulu.com")
        clock[0] += 120
        k4.tick(clock[0], logos=True)
        gaps.append((early, asked.count("hulu.com")))
    check("logos step: a failure is retried after 1, 7 and then 30 days, not sooner", [b - a for a, b in gaps] == [1, 1, 1] and gaps[0][0] == gaps[0][1] - 1, gaps)
    answers.pop("hulu.com")
    asked.clear()
    k2 = Kernel(make_home(base / "off", {"subscriptions": True, "logo_fetch": False}) if (base / "off").mkdir() is None else None, adapter=host, clock=lambda: clock[0])
    subs.add(k2, {"name": "Hulu", "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    k2.tick(clock[0], logos=True)
    check("logos step: logo_fetch off asks nobody", asked == [] and k2.store.meta("logos") is None, asked)

    asked.clear()
    answers.update({d: {"error": "unreachable"} for d in ("canva.com", "disneyplus.com", "hulu.com", "slack.com", "xbox.com")})
    k3 = Kernel(make_home(base / "off2" if (base / "off2").mkdir() is None else None, {"subscriptions": True}), adapter=host, clock=lambda: clock[0])
    for name in ("Hulu", "Slack", "Xbox"):
        subs.add(k3, {"name": name, "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-02-18"}, source="chat", now=clock[0])
    k3.tick(clock[0])
    plain = list(asked)
    k3.tick(clock[0] + 61, logos=True)
    check("logos step: a tick without logos=True (delivery, hooks, the Dashboard worker) never reaches the network", plain == [] and asked != [], [plain, asked])
    row3 = next(iter(k3.store.meta("logos").values()))
    check("logos step: offline (or behind a proxy that blocks direct connections) one domain is tried per tick, recorded as a quiet failure with backoff, and no error is raised",
          len(asked) == 1 and len(k3.store.meta("logos")) == 1 and row3["ok"] is False and row3["why"] == "unreachable" and "logos" not in k3.tick(clock[0] + 1, logos=True).get("errors", {}), asked)
    for d in list(answers):
        answers.pop(d)

    # -- the view and the cached file ---------------------------------------------------------------------------------------
    listing = calendar_view.subscription_list(k, clock[0])["items"]
    by = {r["name"]: r for r in listing}
    check("subscription list: bundled slug where there is one, else the cached file name; none for an unknown or never-fetched name",
          by["Netflix"]["logo"] == "netflix" and "logo_file" not in by["Netflix"] and by["Slack"]["logo"] is None and by["Slack"].get("logo_file") == k.store.meta("logos")["slack.com"]["file"]
          and "logo_file" not in by["Neighbourhood Co-op"], {n: (r["logo"], r.get("logo_file")) for n, r in by.items()})
    items = calendar_view.month(k, "2027-01", clock[0])["items"]
    check("calendar items carry the cached file too", {i["title"]: i.get("logo_file") for i in items}.get("Canva") == k.store.meta("logos")["canva.com"]["file"], None)
    data, kind = logofetch.read(k.home, by["Slack"]["logo_file"])
    check("read: bytes and image type of a cached icon; a name that is not a cache file name, a path or a missing file is None",
          data == png(64) and kind == "image/png" and logofetch.read(k.home, "../PROACTIVE_PREFERENCES.md") is None and logofetch.read(k.home, "0000000000000000.png") is None
          and logofetch.read(k.home, "") is None, None)
    subs.set_state(k, by["Slack"]["id"], "cancelled", clock[0])
    check("a subscription that is forgotten or cancelled leaves the shared domain cache (public data) in place", (k.home / "muse" / "logos" / by["Slack"]["logo_file"]).is_file(), None)
    return k


def part_v0141_price(base):
    """1.0.41: a price a mail shows for a tracked subscription becomes one question; nothing is stored on the subscription until the tap."""
    from hermes_muse.kernel import calendar_view, cards, notifier, recheck, subscriptions as subs, suggestions
    clock = [datetime(2026, 12, 28, 12, tzinfo=DUBAI).timestamp()]
    n = [0]

    def world(**prefs):
        n[0] += 1
        (base / f"w{n[0]}").mkdir()
        host = FakeHost(lambda: clock[0])
        host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
        host.cron_jobs["deliver"] = {"id": "job-deliver", "enabled": True}
        k = Kernel(make_home(base / f"w{n[0]}", {"subscriptions": True, "start_hour": 0, "end_hour": 24, "ordinary_per_day": None, **prefs}), adapter=host, clock=lambda: clock[0])
        row = subs.add(k, {"name": "Netflix", "amount": "15.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])[0]
        return k, row

    def hint(name="Netflix", amount="17.99", currency="USD", unit="month"):
        return subs.capture({"name": name, "interval_count": 1, "interval_unit": unit, "amount": amount, "currency": currency}, "h")

    def notices(k):
        return [e for e in k.store.query("notice") if (e["payload"].get("price_change") or {})]

    def tell(k, h, ts=None):
        suggestions.from_mail(k, h, ts or clock[0], clock[0])

    k, row = world()
    tell(k, hint())
    got = notices(k)
    p = got[0]["payload"] if got else {}
    check("price change: a mail showing another price for the tracked service drafts one code notice (topic muse-subscriptions, a tell) naming both prices, and nothing is stored on the subscription",
          len(got) == 1 and p["topic"] == notifier.SUBSCRIPTIONS_TOPIC and p["kind"] == "tell" and p["text"] == "Netflix: the email says USD 17.99, you track USD 15.99. Update the amount?"
          and p["price_change"] == {"sub": row["id"], "amount_minor": 1799, "currency": "USD"} and k.store.get(row["id"])["payload"]["amount_minor"] == 1599
          and not k.store.query("suggestion"), p)
    tell(k, hint())
    tell(k, hint(amount="19.99"))
    check("price change: one live question per subscription (a repeat is nothing; another amount waits for the answer)", len(notices(k)) == 1, len(notices(k)))
    for label, h in (("the same price", hint(amount="15.99")), ("another currency", hint(currency="EUR")), ("another billing interval", hint(unit="year")), ("no price", subs.capture({"name": "Netflix", "interval_count": 1, "interval_unit": "month"}, "h"))):
        k2, _ = world()
        tell(k2, h)
        check(f"price change: {label} is silent", not notices(k2) and not k2.store.query("suggestion"), None)
    k3, _ = world(subscriptions=False)
    tell(k3, hint())
    k4, _ = world()
    subs.add(k4, {"name": "Netflix Kids", "amount": "5.99", "currency": "USD", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    tell(k4, hint())
    k5, row5 = world()
    subs.set_state(k5, row5["id"], "paused", clock[0])
    tell(k5, hint())
    check("price change: silent with Subscriptions off, with two related subscriptions (no guessing) and for a paused one", not notices(k3) and not notices(k4) and not notices(k5), None)

    k6, _ = world(subscription_discovery=False)
    tell(k6, hint())
    k7, _ = world()
    for amount in ("16.20", "31.98", "47.97"):  # under 3%, two months, three months
        tell(k7, hint(amount=amount))
    check("price change: silent with discovery off, under 3% and for an exact multiple of the tracked price (one-off charges)", not notices(k6) and not notices(k7), [len(notices(k6)), len(notices(k7))])

    # -- the taps -------------------------------------------------------------------------------------------------------------
    e = got[0]
    found = cards.taps(k.store, e["payload"], e["natural_key"], clock[0])
    labels = [a["label"] for a in cards._offered(k.store, e["payload"])]
    check("taps: Update it and Keep mine, in the tap table and as the Desktop card's two choice buttons (no subscription buttons, no ratings)",
          found and found[0] == "price" and found[2] == ["Update it", "Keep mine"] and labels == ["Update it", "Keep mine"]
          and cards.chat_choices(k.store, e["payload"], e["natural_key"], clock[0]) == ["Update it", "Keep mine"], [found and found[2], labels])
    kept = cards.tap(k, k.store.get(e["id"]), e["natural_key"], "Keep mine", clock[0])
    after = k.store.get(e["id"])["payload"]
    check("tap Keep mine: recorded, the tracked price stays, the notice keeps only the answer (the mail's amount is gone) and no card is offered any more",
          kept[0] == "recorded" and k.store.get(row["id"])["payload"]["amount_minor"] == 1599 and after["price_change"].get("answer") == "Keep mine" and "amount_minor" not in after["price_change"]
          and cards.taps(k.store, after, e["natural_key"], clock[0]) is None and cards._offered(k.store, after) == [], [kept, after["price_change"]])
    check("tap Keep mine: the notice text no longer holds the email's amount", "17.99" not in after.get("text", "") and "1799" not in str(after) and "Price question answered" in after.get("text", ""), after.get("text"))
    kept_again = cards.tap(k, k.store.get(e["id"]), e["natural_key"], "Update it", clock[0])
    check("tap after an answer: another label is not offered", kept_again is None, kept_again)
    tell(k, hint())
    only = len(notices(k))
    tell(k, hint(amount="19.99"))
    check("price change: Keep mine is final for that amount (the next mail showing it asks nothing); once answered another amount is asked", only == 1 and len(notices(k)) == 2, [only, len(notices(k))])
    e2 = next(x for x in notices(k) if x["payload"]["price_change"].get("amount_minor") == 1999)
    done = cards.tap(k, e2, e2["natural_key"], "Update it", clock[0])
    sub_now = k.store.get(row["id"])["payload"]
    check("tap Update it: the amount is written through the subscription writer only now, the notice keeps only the answer",
          done[0] == "recorded" and sub_now["amount_minor"] == 1999 and k.store.get(e2["id"])["payload"]["price_change"] == {"sub": row["id"], "answer": "Update it", "at": clock[0]}, [done, sub_now["amount_minor"]])
    check("tap Update it: the notice text no longer holds the email's amount either", "19.99" not in k.store.get(e2["id"])["payload"].get("text", "") and "1999" not in str(k.store.get(e2["id"])["payload"]), k.store.get(e2["id"])["payload"].get("text"))
    gone = subs.price_change(k, hint(amount="21.00"), clock[0])
    from hermes_muse.kernel import records
    records.forget(k, k.store.get(row["id"]), now=clock[0])
    forgotten = cards.tap(k, k.store.get(gone["id"]), gone["natural_key"], "Update it", clock[0])
    check("a price question whose subscription was forgotten is withdrawn, and a late tap is not a write",
          k.store.get(gone["id"])["state"] == "withdrawn" and forgotten is None, [k.store.get(gone["id"])["state"], forgotten])

    # -- the card button, retention, rewording, the spend view -----------------------------------------------------------------
    k6, row6 = world()
    tell(k6, hint())
    e6 = notices(k6)[0]
    with mock.patch.object(cards, "_blocked", lambda store, adapter, e: None):
        pressed = cards.press(k6, cards.keys.card_id(e6["id"]), choice="Update it", now=clock[0])
        again = cards.press(k6, cards.keys.card_id(e6["id"]), choice="Update it", now=clock[0])
        other = None
        try:
            cards.press(k6, cards.keys.card_id(e6["id"]), choice="Keep mine", now=clock[0])
        except cards.Refused as exc:
            other = str(exc)
    check("card button: Update it through press writes the amount once; the same press is unchanged; the other choice afterwards is refused",
          pressed["result"] == "recorded" and k6.store.get(row6["id"])["payload"]["amount_minor"] == 1799 and again["result"] == "unchanged" and other, [pressed, again, other])
    check("retention and forget blank the stored amount with the notice (price_change is in TEXTLESS)", recheck.TEXTLESS.get("price_change", 1) is None, None)
    k7, row7 = world()
    tell(k7, hint())
    e7 = notices(k7)[0]
    text_before = e7["payload"]["text"]
    subs.update(k7, row7["id"], {"amount": "16.50"}, clock[0])
    now7 = k7.store.get(e7["id"])
    check("editing the tracked amount does not reword an unsent price question as a renewal reminder", now7["state"] in notifier.UNSENT and now7["payload"]["text"] == text_before and now7["natural_key"] == e7["natural_key"], now7["payload"]["text"])

    k8, row8 = world(subscription_currency="EUR")
    tell(k8, hint())
    spend = calendar_view.spend(k8, clock[0])
    check("spend: next 30 days lists the renewal with its sum, the price change is listed with both prices, the monthly equivalent is the tracked one",
          [i["name"] for i in spend["next"]["items"]] == ["Netflix"] and spend["next"]["totals"][0]["text"] == "USD 15.99" and spend["monthly_equivalent"][0]["text"] == "USD 15.99"
          and spend["price_changes"] == [{"ref": row8["id"], "name": "Netflix", "tracked": "USD 15.99", "email": "USD 17.99"}] and spend["days"] == 30, spend)
    sub_k = notices(k8)[0]
    cards.tap(k8, sub_k, sub_k["natural_key"], "Keep mine", clock[0])
    check("spend: an answered price change leaves the list", calendar_view.spend(k8, clock[0])["price_changes"] == [], None)
    k9 = Kernel(make_home(base / "empty" if (base / "empty").mkdir() is None else None, {"subscription_currency": "EUR"}), adapter=FakeHost(lambda: clock[0]), clock=lambda: clock[0])
    k9.adapter.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
    empty = calendar_view.spend(k9, clock[0])
    check("spend: with no subscription the monthly equivalent is a zero line in the subscription_currency setting (nothing hardcoded)",
          empty["monthly_equivalent"][0]["currency"] == "EUR" and empty["next"]["items"] == [] and empty["price_changes"] == [], empty)
    return k
