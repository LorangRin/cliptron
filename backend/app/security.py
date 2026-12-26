"""URL validation and network address checks (SSRF protection)."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

from .sites import site_names

MAX_URL_LENGTH = 2048
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class UrlError(ValueError):
    """The URL is not one Cliptron will fetch. The message is shown to the user."""


class BlockedAddressError(OSError):
    """A hostname points at a private or otherwise non-public address."""


def validate_url(raw: str, allowed_sites: tuple[str, ...], allow_private: bool = False) -> str:
    """Return a cleaned URL, or raise UrlError. Does not touch the network."""
    url = raw.strip()
    if not url:
        raise UrlError("Paste a video link first.")
    if len(url) > MAX_URL_LENGTH:
        raise UrlError("That link is too long.")
    # Backslashes and control characters are read differently by different URL parsers.
    if "\\" in url or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise UrlError("That link contains characters that are not allowed.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise UrlError("That does not look like a valid link.") from None

    if parts.scheme.lower() not in {"http", "https"}:
        raise UrlError("The link must start with http:// or https://.")
    if parts.username is not None or parts.password is not None:
        raise UrlError("Links with a username or password are not allowed.")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UrlError("That does not look like a valid link.")
    if not allow_private and port not in {None, 80, 443}:
        raise UrlError("Links with a custom port are not allowed.")
    if "*" not in allowed_sites and not any(
        host == site or host.endswith(f".{site}") for site in allowed_sites
    ):
        raise UrlError(
            f"This site is not enabled. Enabled sites: {', '.join(site_names(allowed_sites))}."
        )

    # The fragment never reaches the site, and yt-dlp can read hidden options from it.
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path, parts.query, ""))


def is_public_ip(value: str) -> bool:
    """True if the address is on the public internet, looking inside IPv6 wrappers."""
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = [ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())]
        if ip in _NAT64:
            embedded.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
        if any(item is not None and not is_public_ip(str(item)) for item in embedded):
            return False
        if ip.ipv4_mapped is not None:
            return True
    return ip.is_global and not ip.is_multicast


async def resolve_public(host: str, port: int, allow_private: bool = False) -> list[str]:
    """Resolve a host and return addresses that are safe to connect to, IPv4 first."""
    loop = asyncio.get_running_loop()
    try:
        found = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except UnicodeError as error:
        raise socket.gaierror(f"invalid hostname: {host}") from error
    found.sort(key=lambda item: item[0] != socket.AF_INET)
    addresses = list(dict.fromkeys(str(item[4][0]) for item in found))
    if allow_private:
        return addresses
    # One private answer is enough to refuse: a mixed reply is a sign of DNS rebinding.
    if not addresses or not all(is_public_ip(address) for address in addresses):
        raise BlockedAddressError(f"{host} does not point to a public address")
    return addresses
