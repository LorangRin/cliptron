import pytest

from app.formats import list_qualities, make_selector, pick_formats, tier_of


def video(format_id, width, height, vcodec="avc1.64", acodec="none", **extra):
    return {
        "format_id": format_id,
        "url": "https://cdn.example/v",
        "ext": "mp4",
        "protocol": "https",
        "width": width,
        "height": height,
        "vcodec": vcodec,
        "acodec": acodec,
        "fps": 30,
        **extra,
    }


def audio(format_id, acodec, abr, **extra):
    return {
        "format_id": format_id,
        "url": "https://cdn.example/a",
        "ext": "m4a",
        "protocol": "https",
        "vcodec": "none",
        "acodec": acodec,
        "abr": abr,
        **extra,
    }


# In yt-dlp's order, from worst to best.
YOUTUBE = [
    {"format_id": "sb0", "url": "https://x", "protocol": "mhtml", "vcodec": "none"},
    audio("140", "mp4a.40.2", 129, filesize=10_000_000),
    audio("251", "opus", 135, filesize=9_000_000),
    audio("258", "mp4a.40.2", 388, audio_channels=6, filesize=29_000_000),
    video("134", 640, 360),
    video("135", 854, 480),
    video("136", 1280, 720),
    video("137", 1920, 1080, filesize=100_000_000),
    video("248", 1920, 1080, vcodec="vp9"),
    video("271", 2560, 1440, vcodec="vp9"),
    video("400", 2560, 1440, vcodec="av01.0.12M.08"),
    video("401", 3840, 2160, vcodec="av01.0.13M.08"),
]


def ids(formats):
    return [fmt["format_id"] for fmt in formats]


@pytest.mark.parametrize(
    ("width", "height", "tier"),
    [
        (1920, 1080, 1080),
        (1920, 800, 1080),
        (1080, 1920, 1080),
        (1440, 1080, 1080),
        (854, 480, 480),
        (2560, 1440, 1440),
        (3840, 2160, 2160),
        (None, 720, 720),
        (None, None, None),
        (100, 50, None),
    ],
)
def test_tier_of(width, height, tier):
    assert tier_of({"width": width, "height": height}) == tier


def test_lists_only_existing_qualities_up_to_2k():
    names = [item["id"] for item in list_qualities({"formats": YOUTUBE}, 1440)]
    assert names == ["1440p", "1080p", "720p", "480p", "mp3", "m4a"]


def test_max_quality_hides_higher_choices():
    names = [item["id"] for item in list_qualities({"formats": YOUTUBE}, 720)]
    assert names == ["720p", "480p", "mp3", "m4a"]


def test_missing_tiers_are_not_shown():
    formats = [fmt for fmt in YOUTUBE if fmt["format_id"] not in {"136", "271", "400"}]
    names = [item["id"] for item in list_qualities({"formats": formats}, 1440)]
    assert names == ["1080p", "480p", "mp3", "m4a"]


def test_low_resolution_video_offers_its_best():
    formats = [video("17", 176, 144, acodec="mp4a"), video("18", 640, 360, acodec="mp4a")]
    names = [item["id"] for item in list_qualities({"formats": formats}, 1440)]
    assert names == ["360p", "mp3", "m4a"]


def test_direct_file_without_details_is_original_quality():
    formats = [{"format_id": "0", "url": "https://x/a.mp4", "ext": "mp4"}]
    names = [item["id"] for item in list_qualities({"formats": formats}, 1440)]
    assert names == ["original", "mp3", "m4a"]


def test_silent_video_has_no_audio_choices():
    names = [item["id"] for item in list_qualities({"formats": [video("1", 1280, 720)]}, 1440)]
    assert names == ["720p"]


def test_drm_formats_are_ignored():
    formats = [{**fmt, "has_drm": True} for fmt in YOUTUBE]
    assert list_qualities({"formats": formats}, 1440) == []


def test_sizes():
    sizes = {
        item["id"]: item["size"]
        for item in list_qualities({"formats": YOUTUBE, "duration": 100}, 1440)
    }
    assert sizes["1080p"] == 110_000_000
    assert sizes["720p"] is None
    assert sizes["mp3"] == 2_400_000


def test_picks_the_most_compatible_formats():
    assert ids(pick_formats(YOUTUBE, "1080p")) == ["137", "140"]
    assert ids(pick_formats(YOUTUBE, "1440p")) == ["400", "140"]
    assert ids(pick_formats(YOUTUBE, "m4a")) == ["140"]


def test_falls_back_to_the_next_lower_quality():
    formats = [fmt for fmt in YOUTUBE if tier_of(fmt) != 1440]
    assert ids(pick_formats(formats, "1440p")) == ["137", "140"]
    assert pick_formats([video("1", 1920, 1080)], "720p") == []


def test_prefers_original_language_and_uncompressed_audio():
    formats = [
        audio("140-0", "mp4a", 129, language_preference=-1),
        audio("140-1", "mp4a", 129, language_preference=10),
        audio("140-drc", "mp4a", 130, language_preference=10),
    ]
    assert ids(pick_formats(formats, "m4a")) == ["140-1"]


def test_combined_format_is_not_merged():
    formats = [video("22", 1280, 720, acodec="mp4a"), audio("140", "mp4a", 129)]
    assert ids(pick_formats(formats, "720p")) == ["22"]


def test_selector_output_for_yt_dlp():
    merged = list(make_selector("1080p")({"formats": YOUTUBE}))
    assert merged[0]["format_id"] == "137+140"
    assert ids(merged[0]["requested_formats"]) == ["137", "140"]
    assert ids(make_selector("mp3")({"formats": YOUTUBE})) == ["140"]
    assert list(make_selector("mp3")({"formats": []})) == []


def test_audio_track_with_an_unknown_codec():
    """TED lists its audio this way. Without it the video would be silent."""
    formats = [audio("hls-audio", None, None), video("hls-480", 854, 480)]
    assert ids(pick_formats(formats, "480p")) == ["hls-480", "hls-audio"]
    assert ids(pick_formats(formats, "mp3")) == ["hls-audio"]


def test_audio_comes_from_a_format_with_a_known_size():
    """Loom lists a broken format without a size before the one that works."""
    formats = [
        video("hls-cdn", None, None, vcodec=None, acodec=None),
        video("hls-raw", 1280, 720, vcodec=None, acodec=None),
    ]
    assert ids(pick_formats(formats, "mp3")) == ["hls-raw"]
