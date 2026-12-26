import socket

import pytest

from app.security import (
    BlockedAddressError,
    UrlError,
    is_public_ip,
    resolve_public,
    validate_url,
)
from app.sites import DEFAULT_SITES, PLATFORMS

YOUTUBE = PLATFORMS["YouTube"]


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
        "http://youtube.com/watch?v=aqz-KE-bpKQ&list=PL123",
        "https://youtu.be/aqz-KE-bpKQ?t=10",
        "https://m.youtube.com/shorts/abc",
        "https://YOUTUBE.com:443/watch?v=abc",
    ],
)
def test_accepts_youtube_links(url):
    assert validate_url(url, YOUTUBE) == url


def test_trims_spaces_and_drops_the_fragment():
    smuggled = "  https://youtu.be/abc#__youtubedl_smuggle=%7B%7D \n"
    assert validate_url(smuggled, YOUTUBE) == "https://youtu.be/abc"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a link",
        "youtube.com/watch?v=abc",
        "ytsearch:cats",
        "file:///etc/passwd",
        "ftp://youtube.com/a",
        "javascript:alert(1)",
        "https://",
        "https://user:secret@youtube.com/watch",
        "https://youtube.com@evil.example/",
        "https://youtube.com:22/",
        "https://youtube.com:99999/",
        "https://youtube.com\\@evil.example/",
        "https://youtube.com/\r\nHost: evil.example",
        "https://[::1/",
        "https://youtube.com/" + "a" * 3000,
    ],
)
def test_rejects_bad_links(url):
    with pytest.raises(UrlError):
        validate_url(url, ("*",))


@pytest.mark.parametrize(
    "url", ["https://vimeo.com/1", "https://notyoutube.com/", "https://youtube.com.evil.example/"]
)
def test_rejects_sites_that_are_not_enabled(url):
    with pytest.raises(UrlError, match="not enabled"):
        validate_url(url, YOUTUBE)
    assert validate_url(url, ("*",)) == url


@pytest.mark.parametrize(
    "url",
    [
        "https://vimeo.com/1084537",
        "https://vm.tiktok.com/abc/",
        "https://twitter.com/a/status/1",
        "https://v.redd.it/abc",
        "https://clips.twitch.tv/abc",
        "https://artist.bandcamp.com/track/abc",
        "https://commons.wikimedia.org/wiki/File:A.webm",
    ],
)
def test_default_platforms(url):
    assert validate_url(url, DEFAULT_SITES) == url


@pytest.mark.parametrize(
    "url",
    ["https://example.com/", "https://netflix.com/", "https://dropbox.com/", "https://notx.com/"],
)
def test_default_refuses_other_sites_by_name(url):
    with pytest.raises(UrlError, match="YouTube, Vimeo") as caught:
        validate_url(url, DEFAULT_SITES)
    assert "youtu.be" not in str(caught.value)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.17.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::",
        "::1",
        "fe80::1%eth0",
        "fd00::1",
        "::ffff:127.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
        "not-an-ip",
    ],
)
def test_private_addresses(address):
    assert not is_public_ip(address)


@pytest.mark.parametrize("address", ["1.1.1.1", "2606:4700:4700::1111", "::ffff:1.1.1.1"])
def test_public_addresses(address):
    assert is_public_ip(address)


def fake_dns(monkeypatch, *addresses):
    def lookup(host, port, *args, **kwargs):
        return [
            (
                socket.AF_INET6 if ":" in address else socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (address, port),
            )
            for address in addresses
        ]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)


async def test_resolve_prefers_ipv4(monkeypatch):
    fake_dns(monkeypatch, "2606:4700:4700::1111", "1.1.1.1")
    assert await resolve_public("site.example", 443) == ["1.1.1.1", "2606:4700:4700::1111"]


async def test_resolve_refuses_any_private_answer(monkeypatch):
    fake_dns(monkeypatch, "1.1.1.1", "10.0.0.5")
    with pytest.raises(BlockedAddressError):
        await resolve_public("rebind.example", 443)
    assert await resolve_public("rebind.example", 443, allow_private=True)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "2130706433"])
async def test_resolve_refuses_loopback_spellings(host):
    with pytest.raises((BlockedAddressError, socket.gaierror)):
        await resolve_public(host, 80)
