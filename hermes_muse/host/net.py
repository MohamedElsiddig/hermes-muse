"""Which web hosts Muse may talk to: public ones only. Shared by the job fence (vision URLs) and the logo fetch."""
import ipaddress
import socket
import threading
from urllib.parse import urlsplit

LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".localdomain")


EMBEDS_V4 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("2002::/16"))  # NAT64 and 6to4 carry any IPv4 address, private ones too


def _global(host):
    addr = ipaddress.ip_address(host)
    addr = getattr(addr, "ipv4_mapped", None) or addr
    return addr.is_global and not (addr.version == 6 and any(addr in net for net in EMBEDS_V4))


def public_url(url):
    """True for an http(s) URL whose host is not this machine or a private network: no localhost or local-suffix names,
    no single-label names, no IP literal that is not global (loopback, private, link-local, CGNAT, multicast; IPv4-mapped
    IPv6 and the legacy `2130706433` / `0x7f.1` spellings included).
    shortcut: a public-looking name that resolves to a private address is not caught (no DNS in a hook), nor a redirect;
    upgrade by resolving the name and checking every address when a lookup in the hook is acceptable (`public_addresses`)."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # noqa: B018  (raises on a bad port)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        try:
            return _global(host)
        except ValueError:
            return _global(socket.inet_ntoa(socket.inet_aton(host)))  # legacy IPv4 spellings
    except (ValueError, OSError):
        return "." in host and not host.endswith(LOCAL_SUFFIXES)


def _resolve(host, port, timeout):
    """getaddrinfo with a hard wait: it has no timeout of its own, so it runs in a thread nobody joins past `timeout` seconds (TimeoutError)."""
    box = []
    worker = threading.Thread(target=lambda: box.append(_try(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)), daemon=True)
    worker.start()
    worker.join(timeout)
    if not box:
        raise TimeoutError("name lookup took too long")
    if isinstance(box[0], Exception):
        raise box[0]
    return box[0]


def _try(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001  (handed back to the caller's thread)
        return exc


def public_addresses(host, port=443, timeout=5):
    """The addresses `host` resolves to, all of which must be global; ValueError when none resolves or any is not, TimeoutError when the lookup is slow."""
    found = {info[4][0] for info in _resolve(host, port, timeout)}
    if not found or not all(_global(a.split("%")[0]) for a in found):
        raise ValueError("host does not resolve to public addresses only")
    return sorted(found)
