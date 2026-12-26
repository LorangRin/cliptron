"""Turn yt-dlp format lists into simple quality choices, and choices into formats."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from .config import QUALITY_TIERS

Format = dict[str, Any]

AUDIO_QUALITIES = ("mp3", "m4a")
ORIGINAL = "original"
VIDEO_QUALITIES = tuple(f"{tier}p" for tier in QUALITY_TIERS)
ALL_QUALITIES = (*VIDEO_QUALITIES, ORIGINAL, *AUDIO_QUALITIES)

MP3_KBPS = 192
_MAIN_TIERS = tuple(tier for tier in QUALITY_TIERS if tier >= 480)
# H.264 plays everywhere, then AV1, then VP9, when stored in an MP4 file.
_CODEC_RANK = {"h264": 4, "av1": 3, "vp9": 2, "hevc": 1}


def codec_name(vcodec: str | None) -> str:
    codec = (vcodec or "").lower()
    for prefix, name in (
        ("avc", "h264"),
        ("h264", "h264"),
        ("av01", "av1"),
        ("av1", "av1"),
        ("vp09", "vp9"),
        ("vp9", "vp9"),
        ("hev", "hevc"),
        ("hvc", "hevc"),
    ):
        if codec.startswith(prefix):
            return name
    return codec.split(".")[0]


def tier_of(fmt: Format) -> int | None:
    """Map a resolution to its usual name: 1920x800 and 1080x1920 are both 1080p."""
    width, height = fmt.get("width") or 0, fmt.get("height") or 0
    if not height:
        return None
    effective = float(height)
    if width:
        effective = max(min(width, height), max(width, height) * 9 / 16)
    if effective > QUALITY_TIERS[0] * 1.1:
        return round(effective)
    return next((tier for tier in QUALITY_TIERS if effective >= tier * 0.95), None)


def _usable(fmt: Format) -> bool:
    return not fmt.get("has_drm") and fmt.get("protocol") != "mhtml" and bool(fmt.get("url"))


def _is_audio(fmt: Format) -> bool:
    # Some sites, such as TED, do not say which codec a separate audio track uses.
    return fmt.get("vcodec") == "none" and fmt.get("acodec") != "none"


def _has_audio(fmt: Format) -> bool:
    return fmt.get("acodec") != "none"


def _is_video(fmt: Format) -> bool:
    return fmt.get("vcodec") != "none"


def _video_rank(fmt: Format) -> tuple[Any, ...]:
    return (
        fmt.get("dynamic_range") in {None, "SDR"},
        _CODEC_RANK.get(codec_name(fmt.get("vcodec")), 0),
        "m3u8" not in (fmt.get("protocol") or ""),
        fmt.get("fps") or 0,
        fmt.get("tbr") or 0,
    )


def _audio_rank(fmt: Format) -> tuple[Any, ...]:
    return (
        fmt.get("language_preference") or 0,
        "drc" not in str(fmt.get("format_id", "")).lower(),
        (fmt.get("acodec") or "").startswith("mp4a"),
        (fmt.get("audio_channels") or 2) <= 2,
        "m3u8" not in (fmt.get("protocol") or ""),
        fmt.get("abr") or fmt.get("tbr") or 0,
    )


def _best_audio(formats: list[Format]) -> Format | None:
    return max(filter(_is_audio, formats), key=_audio_rank, default=None)


def pick_formats(formats: list[Format], quality: str) -> list[Format]:
    """Choose the formats to download: [video, audio], [single] or []."""
    usable = [fmt for fmt in formats if _usable(fmt)]
    audio = _best_audio(usable)

    if quality in AUDIO_QUALITIES:
        if audio:
            return [audio]
        combined = [fmt for fmt in usable if _is_video(fmt) and _has_audio(fmt)]
        # Without a known bitrate, trust formats that state their size. Loom lists one that does
        # not, and it always refuses the download.
        best = max(
            combined, key=lambda fmt: (fmt.get("abr") or 0, tier_of(fmt) is not None), default=None
        )
        return [best] if best else []

    videos = [fmt for fmt in usable if _is_video(fmt)]
    if quality == ORIGINAL:
        # yt-dlp sorts formats from worst to best.
        video = videos[-1] if videos else None
    else:
        limit = int(quality.removesuffix("p"))
        ranked = [(tier, fmt) for fmt in videos if (tier := tier_of(fmt)) and tier <= limit]
        best = max((tier for tier, _ in ranked), default=None)
        video = max((fmt for tier, fmt in ranked if tier == best), key=_video_rank, default=None)
    if video is None:
        return []
    if not _has_audio(video) and audio:
        return [video, audio]
    return [video]


def estimate_size(formats: list[Format], duration: float | None) -> int | None:
    """Total size in bytes, or None if any part is unknown."""
    total = 0.0
    for fmt in formats:
        size = fmt.get("filesize") or fmt.get("filesize_approx")
        if not size and fmt.get("tbr") and duration:
            size = fmt["tbr"] * 1000 / 8 * duration
        if not size:
            return None
        total += size
    return int(total) or None


def list_qualities(info: dict[str, Any], max_quality: int) -> list[dict[str, Any]]:
    """The choices to show for a video. Only qualities that really exist are listed."""
    formats = [fmt for fmt in info.get("formats") or [] if _usable(fmt)]
    duration = info.get("duration")
    tiers = {tier for fmt in formats if _is_video(fmt) and (tier := tier_of(fmt))}
    offered = [tier for tier in _MAIN_TIERS if tier in tiers and tier <= max_quality]
    if not offered:
        # Old videos may only exist below 480p, so offer the best of what there is.
        offered = sorted((tier for tier in tiers if tier < _MAIN_TIERS[-1]), reverse=True)[:1]

    names = [f"{tier}p" for tier in offered]
    if not tiers and any(_is_video(fmt) for fmt in formats):
        names = [ORIGINAL]

    result = []
    for name in names:
        chosen = pick_formats(formats, name)
        video = chosen[0]
        label = {"1440p": "2K (1440p)", ORIGINAL: "Original quality"}.get(name, name)
        result.append(
            {
                "id": name,
                "kind": "video",
                "label": label,
                "container": "mp4",
                "codec": codec_name(video.get("vcodec")) or None,
                "fps": round(video["fps"]) if video.get("fps") else None,
                "size": estimate_size(chosen, duration),
            }
        )
    for name in AUDIO_QUALITIES:
        chosen = pick_formats(formats, name)
        if not chosen:
            continue
        size = estimate_size(chosen, duration) if _is_audio(chosen[0]) else None
        if name == "mp3":
            size = int(MP3_KBPS * 1000 / 8 * duration) if duration else None
        result.append(
            {
                "id": name,
                "kind": "audio",
                "label": f"{name.upper()} audio",
                "container": name,
                "codec": None,
                "fps": None,
                "size": size,
            }
        )
    return result


def make_selector(quality: str) -> Callable[[dict[str, Any]], Iterator[Format]]:
    """Build a yt-dlp `format` function for a quality choice."""

    def select(ctx: dict[str, Any]) -> Iterator[Format]:
        chosen = pick_formats(list(ctx["formats"]), quality)
        if len(chosen) == 1:
            yield chosen[0]
        elif chosen:
            video, audio = chosen
            yield {
                "format_id": f"{video['format_id']}+{audio['format_id']}",
                "ext": "mp4",
                "requested_formats": [video, audio],
                "protocol": f"{video.get('protocol')}+{audio.get('protocol')}",
            }

    return select
