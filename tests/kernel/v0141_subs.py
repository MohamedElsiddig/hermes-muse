"""Kernel acceptance part: 1.0.41 subscription logos fetched from each service's own site (matcher, host fetch rules, tick step, cache, view).
Synthetic data only; no network: the host fetch is driven through injected responses."""
import struct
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
        def __init__(self, status, body=b"", location=None):
            self.status, self.body, self.location = status, body, location

        def getheader(self, name):
            return self.location

        def read(self, n):
            return self.body[:n]

    class Conn:
        sent = []

        def __init__(self, host, ip):
            self.host, self.ip = host, ip

        def request(self, method, path, headers=None):
            Conn.sent.append((self.host, path))
            self.res = Conn.plan[(self.host, path)]

        def getresponse(self):
            return self.res

        def close(self):
            pass

    def run_get(plan, url, domain="example.com", limit=1000, addresses=lambda host: ["93.184.216.34"]):
        Conn.plan, Conn.sent = plan, []
        with mock.patch.object(host_logos, "_Pinned", Conn), mock.patch.object(host_logos, "public_addresses", addresses):
            try:
                return host_logos._get(url, domain, limit, time.monotonic() + 30)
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
    private = run_get({("example.com", "/"): Res(200, b"x")}, "https://example.com/", addresses=lambda host: (_ for _ in ()).throw(ValueError("not public")))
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

    # -- the tick step ------------------------------------------------------------------------------------------------------
    clock = [datetime(2026, 12, 28, 12, tzinfo=DUBAI).timestamp()]
    host = FakeHost(lambda: clock[0])
    host.now = lambda: datetime.fromtimestamp(clock[0], DUBAI)
    asked = []
    answers = {}

    def fetch(domain):
        asked.append(domain)
        return answers.get(domain, {"data": png(64), "ext": "png"})

    host.logos = SimpleNamespace(fetch=fetch)
    k = Kernel(make_home(base / "tick" if (base / "tick").mkdir() is None else base, {"subscriptions": True}), adapter=host, clock=lambda: clock[0])
    names = ["Netflix", "Hulu", "Disney+", "Slack", "Canva", "Xbox", "Neighbourhood Co-op"]
    for name in names:
        subs.add(k, {"name": name, "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    report = k.tick(clock[0])
    check("logos step: only active subscriptions without a bundled logo and with a known domain, at most 3 a tick, in the tick's report",
          len(set(asked)) == 3 and set(asked) <= {"canva.com", "disneyplus.com", "hulu.com", "slack.com", "xbox.com"} and report.get("logos") == 3 and "logos" not in report.get("errors", {}), [asked, report.get("logos")])
    meta = k.store.meta("logos")
    rel = {d: r["file"] for d, r in meta.items()}
    check("logos step: meta.logos records at/ok/file/sha/tries and the file is under muse/logos/<sha256(domain)[:16]>.png",
          all(r["ok"] and r["tries"] == 0 and r["at"] == clock[0] for r in meta.values())
          and rel[asked[0]] == hashlib.sha256(asked[0].encode()).hexdigest()[:16] + ".png" and (k.home / "muse" / "logos" / rel[asked[0]]).read_bytes() == png(64), rel)
    k.tick(clock[0] + 70)
    rel = {d: r["file"] for d, r in k.store.meta("logos").items()}
    check("logos step: the next tick takes the rest (slack, xbox); nothing is asked twice and Netflix and the unknown name never are",
          sorted(asked) == ["canva.com", "disneyplus.com", "hulu.com", "slack.com", "xbox.com"], asked)
    before = len(asked)
    k.tick(clock[0] + 29 * D)
    check("logos step: a good icon is not refreshed before 30 days", len(asked) == before, asked[before:])
    clock[0] += 31 * D
    k.tick(clock[0])
    k.tick(clock[0] + 70)
    check("logos step: after 30 days each icon is asked again (three a tick)", len(asked) == before + 5 and len(set(asked[before:])) == 5, asked[before:])

    asked.clear()
    k4 = Kernel(make_home(base / "backoff" if (base / "backoff").mkdir() is None else None, {"subscriptions": True}), adapter=host, clock=lambda: clock[0])
    subs.add(k4, {"name": "Hulu", "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    k4.tick(clock[0])
    good = k4.store.meta("logos")["hulu.com"]["file"]
    answers["hulu.com"] = {"error": "no_icon"}
    clock[0] += 31 * D
    k4.tick(clock[0])
    row = k4.store.meta("logos")["hulu.com"]
    check("logos step: a failed refresh keeps the old good icon and counts a try", row["ok"] is False and row["tries"] == 1 and row["file"] == good and row["why"] == "no_icon", row)
    gaps = []
    for expected in (D, 7 * D, 30 * D):
        clock[0] += expected - 60
        k4.tick(clock[0])
        early = asked.count("hulu.com")
        clock[0] += 120
        k4.tick(clock[0])
        gaps.append((early, asked.count("hulu.com")))
    check("logos step: a failure is retried after 1, 7 and then 30 days, not sooner", [b - a for a, b in gaps] == [1, 1, 1] and gaps[0][0] == gaps[0][1] - 1, gaps)
    answers.pop("hulu.com")
    asked.clear()
    k2 = Kernel(make_home(base / "off", {"subscriptions": True, "logo_fetch": False}) if (base / "off").mkdir() is None else None, adapter=host, clock=lambda: clock[0])
    subs.add(k2, {"name": "Hulu", "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-01-18"}, source="chat", now=clock[0])
    k2.tick(clock[0])
    check("logos step: logo_fetch off asks nobody", asked == [] and k2.store.meta("logos") is None, asked)

    asked.clear()
    answers.update({d: {"error": "unreachable"} for d in ("canva.com", "disneyplus.com", "hulu.com", "slack.com", "xbox.com")})
    k3 = Kernel(make_home(base / "off2" if (base / "off2").mkdir() is None else None, {"subscriptions": True}), adapter=host, clock=lambda: clock[0])
    for name in ("Hulu", "Slack", "Xbox"):
        subs.add(k3, {"name": name, "amount": "9.99", "interval_count": 1, "interval_unit": "month", "next_date": "2027-02-18"}, source="chat", now=clock[0])
    k3.tick(clock[0])
    row3 = next(iter(k3.store.meta("logos").values()))
    check("logos step: offline (or behind a proxy that blocks direct connections) one domain is tried per tick, recorded as a quiet failure with backoff, and no error is raised",
          len(asked) == 1 and len(k3.store.meta("logos")) == 1 and row3["ok"] is False and row3["why"] == "unreachable" and "logos" not in k3.tick(clock[0] + 1).get("errors", {}), asked)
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
