"""A service's own icon, fetched from the service's own website (the only network code for logos). https only, public addresses only,
no third-party logo service. The answer is {"ext", "data"} or {"error": <short code>}: a failure is never an empty answer."""
import http.client
import re
import socket
import ssl
import struct
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from . import Part, tolerant
from .net import public_addresses

PAGE_MAX, ICON_MAX, TIMEOUT, BUDGET, REDIRECTS, TRIES, MIN_SIDE, MAX_SIDE, CHUNK = 512 * 1024, 256 * 1024, 8, 20, 3, 4, 32, 2048, 8192
MAGIC = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"\x00\x00\x01\x00", "ico"))  # no SVG, no HTML: bytes decide, never the header
DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")


class _Pinned(http.client.HTTPSConnection):
    """Connects to an address already checked as public, with the site's name for SNI and certificate checks (no rebinding between check and use)."""
    def __init__(self, host, ips, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self.ips = ips

    def connect(self):
        failure = OSError("no address")
        for ip in self.ips:  # the next address when one does not answer
            try:
                self.sock = self._context.wrap_socket(socket.create_connection((ip, 443), self.timeout), server_hostname=self.host)
                return
            except OSError as exc:
                failure = exc
        raise failure


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        rel = (a.get("rel") or "").lower().split()
        if tag == "link" and a.get("href") and ("icon" in rel or "apple-touch-icon" in rel):
            side = max([int(m.group(1)) for m in re.finditer(r"(\d+)x\d+", a.get("sizes") or "")] or [0])
            self.found.append((side, "apple-touch-icon" in rel, a["href"]))


def kind(raw):
    """png, jpg, webp or ico by magic bytes, else None."""
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return next((ext for magic, ext in MAGIC if raw.startswith(magic)), None)


def side(raw, ext):
    """The larger side in pixels of a raster image, or 0 when it cannot be read."""
    try:
        if ext == "png":
            return max(struct.unpack(">II", raw[16:24]))
        if ext == "ico":
            return max(((raw[6 + 16 * i] or 256) for i in range(struct.unpack("<H", raw[4:6])[0])), default=0)
        if ext == "webp":
            tag = raw[12:16]
            if tag == b"VP8X":
                return max(int.from_bytes(raw[24:27], "little"), int.from_bytes(raw[27:30], "little")) + 1
            if tag == b"VP8L":
                bits = int.from_bytes(raw[21:25], "little")
                return max(bits & 0x3FFF, (bits >> 14) & 0x3FFF) + 1
            return max(struct.unpack("<HH", raw[26:30])) & 0x3FFF  # VP8
        i = 2  # jpeg: walk the segments to the frame header
        while i + 9 < len(raw):
            if raw[i] != 0xFF:
                return 0
            if 0xC0 <= raw[i + 1] <= 0xCF and raw[i + 1] not in (0xC4, 0xC8, 0xCC):
                return max(struct.unpack(">HH", raw[i + 5:i + 9]))
            i += 2 + struct.unpack(">H", raw[i + 2:i + 4])[0]
    except (struct.error, IndexError):
        pass
    return 0


def _own(host, domain):
    return host == domain or host.endswith("." + domain)  # shortcut: an icon on another domain (a CDN) is not taken; upgrade if real sites need it


def _get(url, domain, limit, deadline):
    """The body (at most `limit` bytes) of https `url` on `domain`'s own site, following up to REDIRECTS redirects, each checked again."""
    for _ in range(REDIRECTS + 1):
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        if parts.scheme != "https" or parts.port not in (None, 443) or parts.username or not _own(host, domain):
            raise ValueError("not an https URL on the service's own site")
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("budget")
        conn = _Pinned(host, public_addresses(host, timeout=min(5, left)), min(TIMEOUT, left))
        try:
            conn.request("GET", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
                         headers={"Host": host, "User-Agent": "Mozilla/5.0 (compatible; icon-fetch)", "Accept": "image/*,text/html;q=0.8",
                                  "Accept-Encoding": "identity"})
            res = conn.getresponse()
            if res.status in (301, 302, 303, 307, 308) and res.getheader("Location"):
                url = urljoin(url, res.getheader("Location"))
                continue
            if res.status != 200:
                raise ValueError(f"status {res.status}")
            body = b""
            while len(body) <= limit:  # the deadline holds while the body arrives: a slow server cannot stretch it
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("budget")
                conn.sock.settimeout(min(TIMEOUT, left))
                chunk = res.read(min(CHUNK, limit + 1 - len(body)))
                if not chunk:
                    break
                body += chunk
        finally:
            conn.close()
        if len(body) > limit:
            raise ValueError("too large")
        return body
    raise ValueError("too many redirects")


class Logos(Part):
    @tolerant(lambda: {"error": "host_error"})
    def fetch(self, domain, deadline=None):
        """{"ext", "data"} of the largest-looking icon of `domain` (apple-touch-icon or icon link on its home page, else /apple-touch-icon.png,
        /favicon.ico), from MIN_SIDE to MAX_SIDE pixels, or {"error": "no_icon" | "unreachable"}. Direct connections only (no proxy settings are read)."""
        if not isinstance(domain, str) or not DOMAIN.fullmatch(domain):
            return {"error": "bad_domain"}
        deadline, why, links = min(time.monotonic() + BUDGET, deadline or float("inf")), "no_icon", []
        try:
            html = _get(f"https://{domain}/", domain, PAGE_MAX, deadline)
            parser = _Links()
            parser.feed(html.decode("utf-8", "replace"))
            links = [urljoin(f"https://{domain}/", href) for _, _, href in sorted(parser.found, key=lambda t: (-t[0], not t[1]))]
        except TimeoutError:
            return {"error": "unreachable"}  # out of time: nothing more is asked of this domain, and the caller stops for this tick
        except (OSError, http.client.HTTPException):
            why = "unreachable"  # offline, DNS, a proxy-only network or TLS: quiet, retried later; no message of a remote host is kept
        except ValueError:
            pass  # a refused or missing home page: the usual icon paths are still tried
        for url in [*links, f"https://{domain}/apple-touch-icon.png", f"https://{domain}/favicon.ico"][:TRIES]:
            try:
                raw = _get(url, domain, ICON_MAX, deadline)
            except TimeoutError:
                return {"error": "unreachable"}
            except (OSError, ValueError, http.client.HTTPException):
                continue
            ext = kind(raw)
            if ext and MIN_SIDE <= side(raw, ext) <= MAX_SIDE:
                return {"ext": ext, "data": raw}
        return {"error": why}
