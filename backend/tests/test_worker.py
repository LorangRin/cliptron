import asyncio
import time
from pathlib import Path

import pytest

from app import worker
from app.errors import explain
from app.runner import WorkerCancelledError, WorkerError, run_worker
from app.worker import Progress, TaskError, check_video, download_options, watch_files


def status(format_id, done, total=None, **extra):
    return {
        "status": "downloading",
        "info_dict": {"format_id": format_id},
        "downloaded_bytes": done,
        "total_bytes": total,
        **extra,
    }


def test_progress_covers_video_and_audio():
    progress = Progress({"v": 900, "a": 100})
    data = progress.update(status("v", 450, 900))
    assert (data["percent"], data["total"]) == (45.0, 1000)
    data = progress.update({**status("v", 900, 900), "status": "finished"})
    assert data["percent"] == 90.0
    assert progress.update(status("a", 50, 100))["percent"] == 95.0


def test_speed_is_an_average():
    now = [0.0]
    progress = Progress({"v": 1000}, clock=lambda: now[0])
    # Bytes from before a resume must not count as speed.
    assert progress.update(status("v", 500))["speed"] is None
    now[0] = 2
    data = progress.update(status("v", 600))
    assert (data["speed"], data["eta"]) == (50, 8)
    now[0] = 60
    assert progress.update(status("v", 600))["speed"] is None


def test_known_size_beats_a_fragment_estimate():
    progress = Progress({"v": 1000})
    data = progress.update(status("v", 100, total_bytes_estimate=9000))
    assert (data["percent"], data["total"]) == (10.0, 1000)


def test_progress_never_goes_backwards():
    progress = Progress({"v": None})
    assert progress.update(status("v", 50, total_bytes_estimate=100))["percent"] == 50.0
    assert progress.update(status("v", 60, 600))["percent"] == 50.0


def test_progress_with_unknown_size():
    data = Progress({"v": None}).update(status("v", 50))
    assert (data["percent"], data["downloaded"], data["total"]) == (0.0, 50, None)


@pytest.mark.parametrize(
    "info",
    [
        None,
        {"_type": "playlist"},
        {"is_live": True},
        {"live_status": "is_upcoming"},
        {"live_status": "post_live"},
    ],
)
def test_unsupported_videos(info):
    with pytest.raises(TaskError):
        check_video(info)


def test_file_watcher_counts_used_space(tmp_path):
    (tmp_path / "media.f1.mp4.part").write_bytes(b"x" * 10_000)
    (tmp_path / "media.f1.mp4.part.aria2").write_bytes(b"x" * 90_000)
    seen = []
    with watch_files(tmp_path, {"1": 10_000, "2": None}, seen.append):
        time.sleep(1.3)
    assert [item["info_dict"]["format_id"] for item in seen] == ["1"]
    assert 0 < seen[0]["downloaded_bytes"] <= 10_000


def request(**changes):
    return {
        "proxy": "http://127.0.0.1:1",
        "cache_dir": "/tmp/cache",
        "work_dir": "/tmp/work",
        "fragments": 8,
        "aria2c": False,
        "quality": "1080p",
        **changes,
    }


def test_download_options():
    options = download_options(request())
    assert options["concurrent_fragment_downloads"] == 8
    assert options["merge_output_format"] == "mp4"
    assert options["proxy"] == "http://127.0.0.1:1"
    assert "external_downloader" not in options
    assert "cookiefile" not in options
    assert "allow_unplayable_formats" not in options


def test_download_options_for_aria2c_and_mp3():
    options = download_options(request(aria2c=True, fragments=32, quality="mp3"))
    assert options["external_downloader"] == {"default": "aria2c"}
    assert options["external_downloader_args"]["aria2c"][:2] == ["-x", "16"]
    assert options["postprocessors"][0]["preferredcodec"] == "mp3"


@pytest.mark.parametrize(
    ("raw", "part", "retryable"),
    [
        ("ERROR: [youtube] aqz-KE-bpKQ: Private video. Sign in", "private", False),
        ("Sign in to confirm you’re not a bot", "bot", False),
        ("[Errno 28] No space left on device", "disk is full", False),
        ("This video is DRM protected", "DRM", False),
        ("HTTP Error 403: Forbidden", "refused", True),
        ("Read timed out.", "connection", True),
        ("ERROR: [site] abcdefgh: Some new problem; please report this", "Some new problem", False),
        ("", "Something went wrong", False),
    ],
)
def test_explain(raw, part, retryable):
    message, can_retry = explain(raw)
    assert part.lower() in message.lower()
    assert can_retry is retryable


def real_request(tmp_path):
    return {
        "task": "info",
        "url": "http://unused.example/",
        "max_quality": 1440,
        # Nothing listens here, so the real worker fails with a connection error.
        "proxy": "http://127.0.0.1:9",
        "cookies": None,
        "cache_dir": str(tmp_path),
        "temp_dir": str(tmp_path),
    }


async def test_real_worker_process_reports_errors(tmp_path):
    with pytest.raises(WorkerError) as caught:
        await run_worker(real_request(tmp_path), lambda event: None, asyncio.Event(), 50)
    assert caught.value.retryable


async def test_real_worker_process_can_be_cancelled(tmp_path):
    cancel = asyncio.Event()
    cancel.set()
    with pytest.raises(WorkerCancelledError):
        await run_worker(real_request(tmp_path), lambda event: None, cancel)


@pytest.mark.parametrize(
    ("codecs", "expected"),
    [
        ({"video": "h264", "audio": "aac"}, None),
        ({"video": "h264"}, None),
        ({"video": "vp9", "audio": "aac"}, ("libx264", "copy")),
        ({"video": "vp9", "audio": "opus"}, ("libx264", "aac")),
        ({"video": "h264", "audio": "opus"}, ("copy", "aac")),
    ],
)
def test_make_playable(tmp_path, monkeypatch, codecs, expected):
    path = tmp_path / "media.mp4"
    path.write_bytes(b"original")
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        Path(command[-1]).write_bytes(b"converted")

    monkeypatch.setattr(worker, "stream_codecs", lambda path: codecs)
    monkeypatch.setattr(worker.subprocess, "run", run)
    events = []
    worker.make_playable(path, events.append)
    if expected is None:
        assert (commands, events, path.read_bytes()) == ([], [], b"original")
        return
    [command] = commands
    assert (command[command.index("-c:v") + 1], command[command.index("-c:a") + 1]) == expected
    assert (events, path.read_bytes()) == (["processing"], b"converted")
    assert list(tmp_path.iterdir()) == [path]


def test_make_playable_keeps_the_original_after_an_error(tmp_path, monkeypatch):
    path = tmp_path / "media.mp4"
    path.write_bytes(b"original")

    def run(command, **kwargs):
        Path(command[-1]).write_bytes(b"half")
        raise worker.subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(worker, "stream_codecs", lambda path: {"video": "vp9"})
    monkeypatch.setattr(worker.subprocess, "run", run)
    worker.make_playable(path, lambda event: None)
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]
