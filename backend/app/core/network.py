import ipaddress
import socket
from urllib.parse import urlparse

from app.core.errors import AppError

_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
}


def assert_public_https(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise AppError(400, "Only public HTTPS URLs are allowed")
    if parsed.username or parsed.password:
        raise AppError(400, "URLs must not include credentials")
    if parsed.port not in (None, 443):
        raise AppError(400, "Only HTTPS on port 443 is allowed")

    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in _BLOCKED_HOSTS or hostname.endswith(".local") or hostname.endswith(".internal"):
        raise AppError(400, "That URL is not allowed")

    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        _reject_ip(literal)
        return url

    try:
        addresses = socket.getaddrinfo(hostname, 443)
    except socket.gaierror as exc:
        raise AppError(400, "The host could not be resolved") from exc
    if not addresses:
        raise AppError(400, "The host could not be resolved")
    for info in addresses:
        _reject_ip(ipaddress.ip_address(info[4][0]))
    return url


def _reject_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        raise AppError(400, "That URL is not allowed")
