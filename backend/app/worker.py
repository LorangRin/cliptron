"""Runs yt-dlp for one task in its own process.

The server starts `python -m app.worker`, writes one JSON request to stdin, and reads JSON
events from stdout. A separate process means a job can be stopped at any moment, together
with ffmpeg and aria2c, and a crash cannot take the server down.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path
from typing import Any

from .errors import explain
from .formats import AUDIO_QUALITIES, MP3_KBPS, estimate_size, list_qualities, make_selector

PROGRESS_INTERVAL = 0.5
SPEED_WINDOW = 10
# What QuickTime, phones and TVs can play from an MP4 file.
PLAYABLE_VIDEO = frozenset({"h264", "hevc"})
PLAYABLE_AUDIO = frozenset({"aac", "mp3"})


class TaskError(Exception):
    """A problem with a message that is ready to show to the user."""


class Emitter:
    """Writes events to the real stdout and sends every other print to stderr."""

    def __init__(self) -> None:
        self._out = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)

    def __call__(self, event: str, **data: Any) -> None:
        self._out.write(json.dumps({"event": event, **data}) + "\n")
        self._out.flush()


class StderrLogger:
    def debug(self, message: str) -> None:
        # yt-dlp sends all normal output here. Only retries are worth a line in the log.
        if "Retrying" in message or "Got error" in message:
            print(message, file=sys.stderr)

    def info(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        print(message, file=sys.stderr)

    def error(self, message: str) -> None:
        print(message, file=sys.stderr)


class Progress:
    """Adds up separate video and audio downloads into one progress figure."""

    def __init__(
        self, expected: dict[str, int | None], clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._clock = clock
        self._samples: deque[tuple[float, int]] = deque()
        self._total = dict(expected)
        self._done: dict[str, int] = {}
        self._percent = 0.0

    def update(self, status: dict[str, Any]) -> dict[str, Any]:
        format_id = str((status.get("info_dict") or {}).get("format_id"))
        # The size from the format list is close to exact. yt-dlp's estimate for a file in
        # fragments is a guess that is far off at the start.
        total = (
            status.get("total_bytes")
            or self._total.get(format_id)
            or status.get("total_bytes_estimate")
        )
        done = int(status.get("downloaded_bytes") or 0)
        if status.get("status") == "finished":
            done = int(status.get("total_bytes") or done or total or 0)
            total = done
        if total:
            self._total[format_id] = int(total)
        self._done[format_id] = done

        known = all(self._total.values())
        overall = sum(size or 0 for size in self._total.values()) if known else None
        downloaded = sum(self._done.values())
        if overall:
            # Size estimates move around, so never let the bar go backwards.
            self._percent = max(self._percent, min(100.0, downloaded / overall * 100))
        speed = self._speed(downloaded)
        eta = None
        if overall and speed:
            eta = int(max(0, overall - downloaded) / speed)
        return {
            "percent": round(self._percent, 1),
            "downloaded": downloaded,
            "total": max(overall, downloaded) if overall else None,
            "speed": speed,
            "eta": eta,
        }

    def _speed(self, downloaded: int) -> int | None:
        """Average over the last seconds. yt-dlp's own figure jumps with every fragment."""
        now = self._clock()
        self._samples.append((now, downloaded))
        while now - self._samples[0][0] > SPEED_WINDOW:
            self._samples.popleft()
        start, before = self._samples[0]
        if now - start < 1:
            return None
        return int(max(0, downloaded - before) / (now - start))


def build_options(request: dict[str, Any]) -> dict[str, Any]:
    """yt-dlp options shared by both tasks."""
    options: dict[str, Any] = {
        "quiet": True,
        "noprogress": True,
        "logger": StderrLogger(),
        "color": "never",
        "noplaylist": True,
        "extract_flat": "in_playlist",
        "playlist_items": "1",
        "proxy": request["proxy"],
        # Detects a dead connection. There is no limit on how long a download may take.
        "socket_timeout": 30,
        "retries": 10,
        "fragment_retries": 10,
        "extractor_retries": 3,
        "cachedir": request["cache_dir"],
    }
    if request.get("cookies"):
        options["cookiefile"] = request["cookies"]
    return options


def download_options(request: dict[str, Any]) -> dict[str, Any]:
    quality = request["quality"]
    options = build_options(request) | {
        "format": make_selector(quality),
        "outtmpl": {"default": str(Path(request["work_dir"]) / "media.%(ext)s")},
        "merge_output_format": "mp4",
        "continuedl": True,
        "overwrites": False,
        # A missing piece would leave a silent gap in the video, so fail and retry instead.
        "skip_unavailable_fragments": False,
        "concurrent_fragment_downloads": request["fragments"],
        "retry_sleep_functions": {
            "http": lambda n: min(2**n, 30),
            "fragment": lambda n: min(2**n, 30),
        },
        "updatetime": False,
    }
    if quality in AUDIO_QUALITIES:
        extract = {"key": "FFmpegExtractAudio", "preferredcodec": quality}
        if quality == "mp3":
            extract["preferredquality"] = str(MP3_KBPS)
        options["postprocessors"] = [extract, {"key": "FFmpegMetadata"}]
    else:
        options["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]

    if request["aria2c"]:
        connections = str(min(16, request["fragments"]))
        options["external_downloader"] = {"default": "aria2c"}
        options["external_downloader_args"] = {
            "aria2c": ["-x", connections, "-s", connections, "-j", str(request["fragments"])]
        }
    else:
        # YouTube serves each format as one file. This splits it into pieces, which is what
        # makes concurrent fragments work there.
        options["extractor_args"] = {"youtube": {"formats": ["dashy"]}}
    return options


def check_video(info: dict[str, Any] | None) -> dict[str, Any]:
    if not info:
        raise TaskError("No downloadable video was found.")
    if info.get("_type") in {"playlist", "multi_video"}:
        raise TaskError("Playlists and channels are not supported yet. Paste a single video link.")
    if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming"}:
        raise TaskError("Live streams can be downloaded after they end.")
    if info.get("live_status") == "post_live":
        raise TaskError("This stream just ended and is still being processed. Try again later.")
    return info


def summarize(info: dict[str, Any]) -> dict[str, Any]:
    thumbnail = info.get("thumbnail")
    if not str(thumbnail or "").startswith(("http://", "https://")):
        thumbnail = None
    return {
        "title": str(info.get("title") or "Untitled video"),
        "thumbnail": thumbnail,
        "duration": int(info["duration"]) if info.get("duration") else None,
        "uploader": info.get("uploader") or info.get("channel"),
        "site": info.get("extractor_key"),
    }


def run_info(request: dict[str, Any], emit: Emitter) -> None:
    from yt_dlp import YoutubeDL

    # Formats are chosen later, so do not fail here if yt-dlp's default choice is missing.
    with YoutubeDL(build_options(request) | {"format": "all/best"}) as ydl:
        info = check_video(ydl.extract_info(request["url"], download=False))
        qualities = list_qualities(info, request["max_quality"])
        if not qualities:
            raise TaskError("No downloadable video was found.")
        emit("result", **summarize(info), qualities=qualities)


@contextmanager
def watch_files(
    work_dir: Path, sizes: dict[str, int | None], report: Callable[[dict[str, Any]], None]
) -> Iterator[None]:
    """Report progress for aria2c, which yt-dlp runs without telling us how far it is."""
    stop = threading.Event()

    def look() -> None:
        while not stop.wait(1):
            for format_id, size in sizes.items():
                pattern = f"media.f{format_id}.*" if len(sizes) > 1 else "media.*"
                done = 0
                for path in work_dir.glob(pattern):
                    with suppress(FileNotFoundError):
                        if path.suffix != ".aria2":
                            # aria2c fills the file from several places at once, so its
                            # length says little. Count the space that is really used.
                            done += path.stat().st_blocks * 512
                if done:
                    report(
                        {
                            "status": "downloading",
                            "info_dict": {"format_id": format_id},
                            "downloaded_bytes": min(done, size or done),
                        }
                    )

    thread = threading.Thread(target=look, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def stream_codecs(path: Path) -> dict[str, str]:
    """The codec of the video and audio in a file, such as {"video": "vp9", "audio": "aac"}."""
    command = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name"]
    found = subprocess.run(
        [*command, "-of", "json", str(path)], capture_output=True, check=True, text=True
    )
    return {
        stream["codec_type"]: stream.get("codec_name", "")
        for stream in json.loads(found.stdout).get("streams", [])
        if "codec_type" in stream
    }


def make_playable(path: Path, emit: Emitter) -> None:
    """Convert to H.264 and AAC if needed. Many players show no picture for VP9 in an MP4."""
    converted = path.with_name("converted.mp4")
    try:
        codecs = stream_codecs(path)
        keep_video = codecs.get("video") in PLAYABLE_VIDEO
        keep_audio = codecs.get("audio", "aac") in PLAYABLE_AUDIO
        if "video" not in codecs or (keep_video and keep_audio):
            return
        emit("processing")
        video = ["-c:v", "copy"]
        if not keep_video:
            video = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
            # H.264 in this common pixel format needs an even width and height.
            video += ["-pix_fmt", "yuv420p", "-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2"]
        audio = ["-c:a", "copy"] if keep_audio else ["-c:a", "aac", "-b:a", "192k"]
        command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(path)]
        command += ["-map", "0:v:0", "-map", "0:a:0?", *video, *audio]
        command += ["-movflags", "+faststart", str(converted)]
        subprocess.run(command, check=True)
        converted.replace(path)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        # The original still plays in VLC, so it is better than no file at all.
        print(f"Could not convert the video: {error}", file=sys.stderr)
        converted.unlink(missing_ok=True)


def run_download(request: dict[str, Any], emit: Emitter) -> None:
    from yt_dlp import YoutubeDL

    work_dir = Path(request["work_dir"])
    progress = Progress({})
    processing = False
    last_sent = 0.0
    lock = threading.Lock()

    def match_filter(info: dict[str, Any], *, incomplete: bool = False) -> None:
        if not incomplete:
            check_video(info)

    def on_progress(status: dict[str, Any]) -> None:
        nonlocal last_sent
        with lock:
            if processing:
                return
            data = progress.update(status)
            now = time.monotonic()
            if status.get("status") == "finished" or now - last_sent >= PROGRESS_INTERVAL:
                last_sent = now
                emit("progress", **data)

    def on_postprocess(status: dict[str, Any]) -> None:
        nonlocal processing
        if status.get("status") == "started" and status.get("postprocessor") != "MoveFiles":
            with lock:
                processing = True
                emit("processing")

    options = download_options(request) | {
        "progress_hooks": [on_progress],
        "postprocessor_hooks": [on_postprocess],
        "match_filter": match_filter,
    }
    with YoutubeDL(options) as ydl:
        # Two steps, so the title and size are known before the first byte arrives.
        info = check_video(ydl.extract_info(request["url"], download=False))
        chosen = info.get("requested_formats") or [info]
        duration = info.get("duration")
        sizes = {str(fmt.get("format_id")): estimate_size([fmt], duration) for fmt in chosen}
        progress = Progress(sizes)
        emit("meta", **summarize(info), total=estimate_size(chosen, duration))
        watching = watch_files(work_dir, sizes, on_progress) if request["aria2c"] else nullcontext()
        with watching:
            ydl.process_info(info)

    extension = request["quality"] if request["quality"] in AUDIO_QUALITIES else "mp4"
    output = work_dir / f"media.{extension}"
    if not output.is_file() or output.stat().st_size == 0:
        raise TaskError("The download finished, but no file was produced.")
    # 1440p is kept as it is: sites offer it only as AV1 or VP9, and converting takes very long.
    if request["quality"] not in {*AUDIO_QUALITIES, "1440p"}:
        make_playable(output, emit)
    emit("result", path=str(output), size=output.stat().st_size)


def main() -> int:
    emit = Emitter()
    request = json.load(sys.stdin)
    private_cookies: Path | None = None
    try:
        if request.get("cookies"):
            # yt-dlp writes cookies back when it exits, so give it a copy of its own.
            private_cookies = Path(request["temp_dir"]) / f"cookies-{os.getpid()}.txt"
            private_cookies.touch(mode=0o600)
            shutil.copyfile(request["cookies"], private_cookies)
            request["cookies"] = str(private_cookies)
        {"info": run_info, "download": run_download}[request["task"]](request, emit)
        return 0
    except TaskError as error:
        emit("error", message=str(error), retryable=False)
    except Exception as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        message, retryable = explain(str(error))
        emit("error", message=message, retryable=retryable)
    finally:
        if private_cookies:
            private_cookies.unlink(missing_ok=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
