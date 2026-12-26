"""Safe filenames and paths."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

_MAX_BYTES = 180
_FORBIDDEN = re.compile(r'[<>:"/\\|?*]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.IGNORECASE)


def sanitize_title(title: str) -> str:
    """Turn a video title into a name that is safe on Linux, macOS and Windows."""
    text = unicodedata.normalize("NFC", title)
    text = _FORBIDDEN.sub(" ", text)
    # Drop control, format (such as right-to-left override), surrogate and private characters.
    text = "".join(char if not unicodedata.category(char).startswith("C") else " " for char in text)
    text = " ".join(text.split()).strip(". ")
    text = text.encode()[:_MAX_BYTES].decode(errors="ignore").rstrip(". ")
    if not text:
        return "video"
    return f"_{text}" if _RESERVED.match(text) else text


def unique_path(directory: Path, stem: str, extension: str) -> Path:
    """Return a path in directory that does not exist yet, adding (1), (2)... if needed."""
    candidate = directory / f"{stem}.{extension}"
    number = 1
    while candidate.exists() or candidate.is_symlink():
        candidate = directory / f"{stem} ({number}).{extension}"
        number += 1
    return candidate


def resolve_inside(directory: Path, name: str) -> Path | None:
    """Resolve a stored filename, or return None if it would leave the directory."""
    if not name or "/" in name or "\\" in name or "\0" in name or name.startswith("."):
        return None
    base = directory.resolve()
    path = (base / name).resolve()
    return path if path.parent == base else None
