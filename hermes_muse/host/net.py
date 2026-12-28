"""Which web hosts Muse may talk to: public ones only. Shared by the job fence (vision URLs) and the logo fetch."""
import ipaddress
import socket
from urllib.parse import urlsplit

LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".localdomain")


def _global(host):
    addr = ipaddress.ip_address(host)
    return (getattr(addr, "ipv4_mapped", None) or addr).is_global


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


def public_addresses(host, port=443):
    """The addresses `host` resolves to, all of which must be global; ValueError when none resolves or any is not."""
    found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not found or not all(_global(a.split("%")[0]) for a in found):
        raise ValueError("host does not resolve to public addresses only")
    return sorted(found)
