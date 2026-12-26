from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.config import Settings
from app.runner import WorkerCancelledError, WorkerError


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    for name in ("downloads", "data"):
        (tmp_path / name).mkdir()
    return Settings(
        download_dir=tmp_path / "downloads",
        data_dir=tmp_path / "data",
        static_dir=tmp_path / "static",
        cookies_file=tmp_path / "cookies.txt",
        max_concurrent_jobs=1,
    )


class FakeRunner:
    """Stands in for the yt-dlp process."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.failures: list[WorkerError] = []
        self.hold = False
        self.title = "A video"
        self.running = asyncio.Event()

    async def __call__(self, request, on_event, cancel, deadline=None):
        self.requests.append(request)
        if request["task"] == "info":
            if self.failures:
                raise self.failures.pop(0)
            return {
                "event": "result",
                "title": self.title,
                "thumbnail": None,
                "duration": 60,
                "qualities": [{"id": "720p"}],
            }
        on_event(
            {
                "event": "meta",
                "title": self.title,
                "thumbnail": None,
                "duration": 60,
                "total": 1000,
            }
        )
        on_event(
            {
                "event": "progress",
                "percent": 50.0,
                "downloaded": 500,
                "total": 1000,
                "speed": 100,
                "eta": 5,
            }
        )
        partial = Path(request["work_dir"]) / "media.mp4.part"
        partial.write_bytes(b"x" * 500)
        self.running.set()
        if self.failures:
            raise self.failures.pop(0)
        if self.hold:
            await cancel.wait()
        if cancel.is_set():
            raise WorkerCancelledError
        on_event({"event": "processing"})
        partial.unlink()
        extension = request["quality"] if request["quality"] in {"mp3", "m4a"} else "mp4"
        output = Path(request["work_dir"]) / f"media.{extension}"
        output.write_bytes(b"x" * 1000)
        return {"event": "result", "path": str(output), "size": 1000}


@pytest.fixture
def runner() -> FakeRunner:
    return FakeRunner()
