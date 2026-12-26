"""The job queue: runs downloads, tracks their state and cleans up after them."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shutil
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings
from .db import Database
from .filenames import resolve_inside, sanitize_title, unique_path
from .formats import ORIGINAL
from .runner import Event, WorkerCancelledError, WorkerError, run_worker

log = logging.getLogger("cliptron.jobs")

Job = dict[str, Any]
Runner = Callable[..., Awaitable[Event]]

ACTIVE = frozenset({"queued", "downloading", "processing"})
RETRYABLE = frozenset({"failed", "cancelled", "expired"})
MAX_WAITING = 100
MAX_HISTORY = 500
INFO_DEADLINE = 120
CLEANUP_INTERVAL = 600
SAVE_INTERVAL = 5
_JOB_ID = re.compile(r"[0-9a-f]{32}")


class JobError(Exception):
    """An action that is not possible. The message is shown to the user."""


class QueueFullError(JobError):
    pass


@dataclass
class Running:
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    done: asyncio.Event = field(default_factory=asyncio.Event)


class Broadcaster:
    """Sends job changes to every open browser tab."""

    def __init__(self) -> None:
        self._clients: set[asyncio.Queue[dict[str, Any] | None]] = set()

    @contextlib.contextmanager
    def subscribe(self):
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=500)
        self._clients.add(queue)
        try:
            yield queue
        finally:
            self._clients.discard(queue)

    def send(self, message: dict[str, Any]) -> None:
        for queue in list(self._clients):
            if queue.full():
                # Too slow to keep up. Dropping it makes the browser reconnect and resync.
                self._clients.discard(queue)
                queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(message)

    def close(self) -> None:
        for queue in list(self._clients):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(None)


class JobManager:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        proxy_url: str,
        runner: Runner = run_worker,
        retry_delays: tuple[float, ...] = (5, 30, 120),
    ) -> None:
        self._settings = settings
        self._db = database
        self._proxy_url = proxy_url
        self._runner = runner
        self._retry_delays = retry_delays
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._running: dict[str, Running] = {}
        self._live: dict[str, dict[str, Any]] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._info_slots = asyncio.Semaphore(4)
        self.events = Broadcaster()

    # Lifecycle

    @property
    def _temp_dir(self) -> Path:
        return self._settings.data_dir / "tmp"

    async def start(self) -> None:
        shutil.rmtree(self._temp_dir, ignore_errors=True)
        self._temp_dir.mkdir(parents=True, mode=0o700)
        self._settings.incomplete_dir.mkdir(parents=True, exist_ok=True)
        for job in reversed(self._db.all()):
            if job["status"] in ACTIVE:
                # Interrupted by a restart. Partial files are kept, so this resumes.
                self._db.update(job["id"], status="queued")
                self._queue.put_nowait(job["id"])
        self.cleanup()
        self._tasks = [
            asyncio.create_task(self._work()) for _ in range(self._settings.max_concurrent_jobs)
        ]
        self._tasks.append(asyncio.create_task(self._clean_regularly()))

    async def stop(self) -> None:
        """Stop without changing job states, so active jobs resume on the next start."""
        self.events.close()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    # Actions

    async def fetch_info(self, url: str) -> Event:
        async with self._info_slots:
            result = await self._runner(
                {**self._base_request(url), "task": "info"},
                lambda event: None,
                asyncio.Event(),
                INFO_DEADLINE,
            )
        return {key: value for key, value in result.items() if key != "event"}

    def create(self, url: str, quality: str, info: Event | None = None) -> Job:
        self._check_room()
        info = info or {}
        job: Job = {
            "id": uuid.uuid4().hex,
            "url": url,
            "quality": quality,
            "status": "queued",
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "percent": 0,
            "downloaded": 0,
            "total": None,
            "filename": None,
            "size": None,
            "error": None,
            "created_at": time.time(),
            "finished_at": None,
        }
        self._db.insert(job)
        self._queue.put_nowait(job["id"])
        self._publish(job["id"])
        return self.view(job)

    def list(self) -> list[Job]:
        return [self.view(job) for job in self._db.all()]

    def get(self, job_id: str) -> Job | None:
        job = self._db.get(job_id)
        return self.view(job) if job else None

    async def cancel(self, job_id: str) -> Job | None:
        job = self._db.get(job_id)
        if job is None:
            return None
        if job["status"] not in ACTIVE:
            raise JobError("This download is not running.")
        await self._stop_running(job_id)
        job = self._db.get(job_id)
        # It may have finished or been deleted while we waited.
        if job and job["status"] in ACTIVE:
            self._finish(job_id, "cancelled")
            self._remove_partial(job_id)
        return self.get(job_id)

    def retry(self, job_id: str) -> Job | None:
        job = self._db.get(job_id)
        if job is None:
            return None
        if job["status"] not in RETRYABLE:
            raise JobError("Only failed, cancelled or expired downloads can be retried.")
        self._check_room()
        self._change(
            job_id,
            status="queued",
            error=None,
            filename=None,
            size=None,
            finished_at=None,
            created_at=time.time(),
        )
        self._queue.put_nowait(job_id)
        return self.get(job_id)

    async def delete(self, job_id: str) -> bool:
        if self._db.get(job_id) is None:
            return False
        await self._stop_running(job_id)
        job = self._db.get(job_id)
        if job is None:
            return True
        self._remove_file(job)
        self._remove_partial(job_id)
        self._db.delete(job_id)
        self._live.pop(job_id, None)
        self.events.send({"type": "deleted", "id": job_id})
        return True

    def file_for(self, job_id: str) -> Path | None:
        """The finished file, or None. Notices files that were removed by hand."""
        job = self._db.get(job_id)
        if job is None or job["status"] != "completed":
            return None
        path = resolve_inside(self._settings.download_dir, job["filename"] or "")
        if path is None or not path.is_file():
            self._change(job_id, status="expired", filename=None)
            return None
        return path

    def cleanup(self, now: float | None = None) -> None:
        """Remove old files, forgotten partial downloads and very old history."""
        now = time.time() if now is None else now
        jobs = self._db.all()
        hours = self._settings.file_retention_hours
        if hours:
            cutoff = now - hours * 3600
            for job in jobs:
                if job["status"] in ACTIVE or (job["finished_at"] or now) > cutoff:
                    continue
                if job["status"] == "completed":
                    self._remove_file(job)
                    self._change(job["id"], status="expired", filename=None)
                self._remove_partial(job["id"])

        known = {job["id"] for job in jobs}
        for directory in self._settings.incomplete_dir.iterdir():
            # Only touch folders that Cliptron made.
            if _JOB_ID.fullmatch(directory.name) and directory.name not in known:
                shutil.rmtree(directory, ignore_errors=True)

        for job in jobs[MAX_HISTORY:]:
            # Never forget a job that still has a file: nothing would clean it up later.
            current = self._db.get(job["id"])
            if current and current["status"] in RETRYABLE:
                self._remove_partial(job["id"])
                self._db.delete(job["id"])
                self.events.send({"type": "deleted", "id": job["id"]})

    # Internals

    def view(self, job: Job) -> Job:
        """A job as the browser sees it, with live progress added."""
        return {**job, "speed": None, "eta": None, **self._live.get(job["id"], {})}

    def _base_request(self, url: str) -> dict[str, Any]:
        cookies = self._settings.cookies_file
        return {
            "url": url,
            "max_quality": self._settings.max_quality,
            "proxy": self._proxy_url,
            "cookies": str(cookies) if cookies.is_file() else None,
            "cache_dir": str(self._settings.data_dir / "cache"),
            "temp_dir": str(self._temp_dir),
        }

    def _check_room(self) -> None:
        if sum(job["status"] == "queued" for job in self._db.all()) >= MAX_WAITING:
            raise QueueFullError("The queue is full. Wait for some downloads to finish.")

    def _publish(self, job_id: str) -> None:
        if job := self.get(job_id):
            self.events.send({"type": "job", "job": job})

    def _change(self, job_id: str, **changes: Any) -> None:
        self._db.update(job_id, **changes)
        self._publish(job_id)

    def _finish(self, job_id: str, status: str, **changes: Any) -> None:
        self._live.pop(job_id, None)
        self._change(job_id, status=status, finished_at=time.time(), **changes)

    async def _stop_running(self, job_id: str) -> None:
        if running := self._running.get(job_id):
            running.cancel.set()
            await running.done.wait()

    def _remove_partial(self, job_id: str) -> None:
        shutil.rmtree(self._settings.incomplete_dir / job_id, ignore_errors=True)

    def _remove_file(self, job: Job) -> None:
        path = resolve_inside(self._settings.download_dir, job["filename"] or "")
        if path is not None:
            path.unlink(missing_ok=True)

    async def _clean_regularly(self) -> None:
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL)
            try:
                self.cleanup()
            except Exception:
                log.exception("Cleanup failed")

    async def _work(self) -> None:
        while True:
            job_id = await self._queue.get()
            job = self._db.get(job_id)
            # Cancelled, deleted, or already picked up through an older queue entry.
            if job is None or job["status"] != "queued":
                continue
            running = self._running[job_id] = Running()
            try:
                await self._run(job, running)
            except Exception:
                log.exception("Job %s failed", job_id)
                self._finish(job_id, "failed", error="Something went wrong. See the server log.")
            finally:
                self._running.pop(job_id, None)
                self._live.pop(job_id, None)
                running.done.set()

    async def _run(self, job: Job, running: Running) -> None:
        job_id = job["id"]
        work_dir = self._settings.incomplete_dir / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        request = {
            **self._base_request(job["url"]),
            "task": "download",
            "quality": job["quality"],
            "work_dir": str(work_dir),
            "fragments": self._settings.concurrent_fragments,
            "aria2c": self._settings.use_aria2c,
        }
        for attempt in range(len(self._retry_delays) + 1):
            self._change(job_id, status="downloading", error=None)
            try:
                result = await self._runner(request, self._event_handler(job_id), running.cancel)
            except WorkerCancelledError:
                self._finish(job_id, "cancelled")
                self._remove_partial(job_id)
                return
            except WorkerError as error:
                if not error.retryable or attempt == len(self._retry_delays):
                    self._finish(job_id, "failed", error=str(error))
                    return
                delay = self._retry_delays[attempt]
                log.info("Job %s: %s Retrying in %s s", job_id, error, delay)
                self._live.pop(job_id, None)
                self._change(job_id, error=f"{error} Retrying soon.")
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(running.cancel.wait(), delay)
                continue
            self._store_result(job_id, Path(result["path"]), result["size"])
            self._remove_partial(job_id)
            return

    def _store_result(self, job_id: str, source: Path, size: int) -> None:
        job = self._db.get(job_id) or {}
        stem = sanitize_title(job.get("title") or "video")
        if job["quality"].endswith("p") or job["quality"] == ORIGINAL:
            stem = f"{stem} [{job['quality']}]"
        target = unique_path(self._settings.download_dir, stem, source.suffix.lstrip("."))
        source.rename(target)
        self._finish(
            job_id,
            "completed",
            filename=target.name,
            size=size,
            percent=100,
            downloaded=size,
            total=size,
            error=None,
        )

    def _event_handler(self, job_id: str) -> Callable[[Event], None]:
        last_saved = 0.0

        def handle(event: Event) -> None:
            nonlocal last_saved
            kind = event["event"]
            if kind == "meta":
                self._change(
                    job_id,
                    title=event["title"],
                    thumbnail=event["thumbnail"],
                    duration=event["duration"],
                    total=event["total"],
                )
            elif kind == "processing":
                live = self._live.pop(job_id, {})
                kept = {name: live[name] for name in ("downloaded", "total") if name in live}
                self._change(job_id, status="processing", percent=100, **kept)
            elif kind == "progress":
                data = {key: value for key, value in event.items() if key != "event"}
                self._live[job_id] = data
                now = time.monotonic()
                if now - last_saved >= SAVE_INTERVAL:
                    last_saved = now
                    self._db.update(
                        job_id,
                        percent=data["percent"],
                        downloaded=data["downloaded"],
                        total=data["total"],
                    )
                self._publish(job_id)

        return handle
