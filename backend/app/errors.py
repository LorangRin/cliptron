"""Translate yt-dlp errors into messages people can act on."""

from __future__ import annotations

import re

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_PREFIX = re.compile(r"^(ERROR:\s*)?(\[[^\]]+\]\s*)?([\w-]{6,}:\s+)?")

# (pattern, message, worth retrying)
_RULES: tuple[tuple[str, str, bool], ...] = (
    (
        r"no space left|errno 28",
        "The disk is full. Delete some files, then retry.",
        False,
    ),
    (
        r"permission denied|errno 13",
        "Cliptron cannot write to the download folder. Check its permissions.",
        False,
    ),
    (r"\bdrm\b", "This video is DRM protected, and Cliptron does not support that.", False),
    (
        r"confirm you.re not a bot",
        "The site thinks this server is a bot. Add a cookies.txt file (see the README), "
        "or try again later.",
        False,
    ),
    (
        r"confirm your age|age.restricted|inappropriate for some users",
        "This video is age restricted. Add a cookies.txt file from a signed-in account.",
        False,
    ),
    (r"private video", "This video is private. Add a cookies.txt file if you have access.", False),
    (
        r"members.only|join this channel|login required|sign in|log in|cookies",
        "This video needs a signed-in account. Add a cookies.txt file (see the README).",
        False,
    ),
    (
        r"not available in your country|geo.?restrict|blocked it in your country",
        "This video is not available in this server's country.",
        False,
    ),
    (
        r"video unavailable|has been removed|no longer available|account .* terminated",
        "This video is unavailable or was removed.",
        False,
    ),
    (r"unsupported url|no video formats|no suitable", "No downloadable video was found.", False),
    (
        r"requested format is not available",
        "This quality is not available. Fetch the video again and pick another one.",
        False,
    ),
    (r"http error 429|too many requests", "The site is limiting requests. Try again later.", True),
    (
        r"http error 403",
        "The site refused the download. yt-dlp may be out of date: restart the container to "
        "update it.",
        True,
    ),
    (
        r"timed? ?out|connection|http error 5\d\d|incomplete|network|temporary failure|"
        r"name resolution|remote end|eof occurred|unable to download|bad gateway|"
        r"bytes read|fragment|proxy|aria2c exited",
        "The connection to the site failed.",
        True,
    ),
)


def explain(raw: str) -> tuple[str, bool]:
    """Return (message for the user, whether retrying may help)."""
    text = _ANSI.sub("", raw).strip()
    for pattern, message, retryable in _RULES:
        if re.search(pattern, text, re.IGNORECASE):
            return message, retryable
    first_line = _PREFIX.sub("", text.splitlines()[0] if text else "").split("; please report")[0]
    return (first_line[:300] or "Something went wrong."), False
