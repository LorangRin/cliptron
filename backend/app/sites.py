"""The platforms that work out of the box, and the domains that belong to each."""

from __future__ import annotations

from collections.abc import Iterable

# Name shown to people, and its domains. Subdomains are included.
PLATFORMS: dict[str, tuple[str, ...]] = {
    "YouTube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "Vimeo": ("vimeo.com",),
    "TikTok": ("tiktok.com",),
    "Instagram": ("instagram.com",),
    "Facebook": ("facebook.com", "fb.watch"),
    "X": ("x.com", "twitter.com"),
    "Reddit": ("reddit.com", "redd.it"),
    "Twitch": ("twitch.tv",),
    "Dailymotion": ("dailymotion.com", "dai.ly"),
    "Bluesky": ("bsky.app",),
    "Rumble": ("rumble.com",),
    "Streamable": ("streamable.com",),
    "Loom": ("loom.com",),
    "TED": ("ted.com",),
    "SoundCloud": ("soundcloud.com",),
    "Bandcamp": ("bandcamp.com",),
    "Internet Archive": ("archive.org",),
    "Wikimedia Commons": ("commons.wikimedia.org",),
}

DEFAULT_SITES = tuple(domain for domains in PLATFORMS.values() for domain in domains)


def site_names(sites: Iterable[str]) -> list[str]:
    """Readable names for a list of domains. A domain of no known platform stays as it is."""
    owner = {domain: name for name, domains in PLATFORMS.items() for domain in domains}
    return list(dict.fromkeys(owner.get(site, site) for site in sites))
