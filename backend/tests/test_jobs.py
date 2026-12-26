from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest

from app.db import Database
from app.jobs import MAX_WAITING, JobError, JobManager, QueueFullError
from app.runner import WorkerError

URL = "https://youtu.be/abc"


@asynccontextmanager
async def running(settings, runner, delays=(0, 0)):
    database = Database(settings.database)
    manager = JobManager(settings, database, "http://127.0.0.1:1", runner, delays)
    await manager.start()
    try:
        yield manager
    finally:
        await manager.stop()
        database.close()


async def wait_for(manager, job_id, *statuses):
    async with asyncio.timeout(5):
        while (job := manager.get(job_id))["status"] not in statuses:
            await asyncio.sleep(0.005)
    return job


async def test_job_completes(settings, runner):
    runner.title = "../My: video"
    async with running(settings, runner) as jobs:
        job = await wait_for(jobs, jobs.create(URL, "720p")["id"], "completed")
        assert job["filename"] == "My video [720p].mp4"
        assert (job["size"], job["percent"]) == (1000, 100)
        assert jobs.file_for(job["id"]).read_bytes() == b"x" * 1000
        assert list(settings.incomplete_dir.iterdir()) == []


async def test_same_video_twice_keeps_both_files(settings, runner):
    async with running(settings, runner) as jobs:
        first = await wait_for(jobs, jobs.create(URL, "mp3")["id"], "completed")
        second = await wait_for(jobs, jobs.create(URL, "mp3")["id"], "completed")
    assert (first["filename"], second["filename"]) == ("A video.mp3", "A video (1).mp3")


async def test_retries_connection_problems(settings, runner):
    runner.failures = [WorkerError("lost", retryable=True)] * 2
    async with running(settings, runner) as jobs:
        await wait_for(jobs, jobs.create(URL, "720p")["id"], "completed")
    assert len(runner.requests) == 3
    assert len({request["work_dir"] for request in runner.requests}) == 1


async def test_gives_up_after_the_last_retry(settings, runner):
    runner.failures = [WorkerError("lost", retryable=True)] * 3
    async with running(settings, runner) as jobs:
        job = await wait_for(jobs, jobs.create(URL, "720p")["id"], "failed")
        assert job["error"] == "lost"
        # The partial file stays, so a manual retry can resume.
        assert (settings.incomplete_dir / job["id"] / "media.mp4.part").exists()
        jobs.retry(job["id"])
        await wait_for(jobs, job["id"], "completed")


async def test_permanent_errors_are_not_retried(settings, runner):
    runner.failures = [WorkerError("private")]
    async with running(settings, runner) as jobs:
        await wait_for(jobs, jobs.create(URL, "720p")["id"], "failed")
    assert len(runner.requests) == 1


async def test_crash_in_a_job_does_not_stop_the_queue(settings, runner):
    runner.failures = [RuntimeError("bug")]
    async with running(settings, runner) as jobs:
        await wait_for(jobs, jobs.create(URL, "720p")["id"], "failed")
        await wait_for(jobs, jobs.create(URL, "720p")["id"], "completed")


async def test_cancel_running_and_queued(settings, runner):
    runner.hold = True
    async with running(settings, runner) as jobs:
        first, second = jobs.create(URL, "720p"), jobs.create(URL, "720p")
        await runner.running.wait()
        assert jobs.get(first["id"])["speed"] == 100
        assert jobs.get(second["id"])["status"] == "queued"
        assert (await jobs.cancel(second["id"]))["status"] == "cancelled"
        assert (await jobs.cancel(first["id"]))["status"] == "cancelled"
        assert list(settings.incomplete_dir.iterdir()) == []
        with pytest.raises(JobError):
            await jobs.cancel(first["id"])
    assert len(runner.requests) == 1


async def test_cancel_while_waiting_to_retry(settings, runner):
    runner.failures = [WorkerError("lost", retryable=True)]
    async with running(settings, runner, delays=(60,)) as jobs:
        job = jobs.create(URL, "720p")
        await runner.running.wait()
        assert (await jobs.cancel(job["id"]))["status"] == "cancelled"


async def test_delete_removes_the_file(settings, runner):
    async with running(settings, runner) as jobs:
        job = await wait_for(jobs, jobs.create(URL, "720p")["id"], "completed")
        path = jobs.file_for(job["id"])
        assert await jobs.delete(job["id"])
        assert not path.exists()
        assert jobs.list() == []
        assert not await jobs.delete(job["id"])


async def test_delete_running_job(settings, runner):
    runner.hold = True
    async with running(settings, runner) as jobs:
        job = jobs.create(URL, "720p")
        await runner.running.wait()
        assert await jobs.delete(job["id"])
        assert list(settings.incomplete_dir.iterdir()) == []


async def test_restart_resumes_interrupted_jobs(settings, runner):
    runner.hold = True
    async with running(settings, runner) as jobs:
        job = jobs.create(URL, "720p")
        await runner.running.wait()
    runner.hold = False
    partial = settings.incomplete_dir / job["id"] / "media.mp4.part"
    assert partial.exists()
    async with running(settings, runner) as jobs:
        await wait_for(jobs, job["id"], "completed")


async def test_cleanup_removes_old_files_but_keeps_history(settings, runner):
    async with running(settings, runner) as jobs:
        job = await wait_for(jobs, jobs.create(URL, "720p")["id"], "completed")
        path = jobs.file_for(job["id"])
        jobs.cleanup(job["finished_at"] + 71 * 3600)
        assert path.exists()
        jobs.cleanup(job["finished_at"] + 73 * 3600)
        assert not path.exists()
        assert jobs.get(job["id"])["status"] == "expired"


async def test_retention_zero_keeps_files(settings, runner):
    async with running(replace(settings, file_retention_hours=0), runner) as jobs:
        job = await wait_for(jobs, jobs.create(URL, "720p")["id"], "completed")
        jobs.cleanup(job["finished_at"] + 10**9)
        assert jobs.file_for(job["id"])


async def test_cleanup_only_touches_its_own_folders(settings, runner):
    orphan = settings.incomplete_dir / ("a" * 32)
    other = settings.incomplete_dir / "my-folder"
    orphan.mkdir(parents=True)
    other.mkdir()
    async with running(settings, runner):
        assert not orphan.exists()
        assert other.exists()


async def test_file_removed_by_hand(settings, runner):
    async with running(settings, runner) as jobs:
        job = await wait_for(jobs, jobs.create(URL, "720p")["id"], "completed")
        jobs.file_for(job["id"]).unlink()
        assert jobs.file_for(job["id"]) is None
        assert jobs.get(job["id"])["status"] == "expired"


async def test_queue_limit(settings, runner):
    runner.hold = True
    async with running(settings, runner) as jobs:
        jobs.create(URL, "720p")
        await runner.running.wait()
        for _ in range(MAX_WAITING):
            jobs.create(URL, "720p")
        with pytest.raises(QueueFullError):
            jobs.create(URL, "720p")


async def test_events_reach_subscribers(settings, runner):
    async with running(settings, runner) as jobs:
        with jobs.events.subscribe() as queue:
            job = jobs.create(URL, "720p")
            await wait_for(jobs, job["id"], "completed")
            await jobs.delete(job["id"])
            messages = [queue.get_nowait() for _ in range(queue.qsize())]
    statuses = [message["job"]["status"] for message in messages if message["type"] == "job"]
    assert list(dict.fromkeys(statuses)) == ["queued", "downloading", "processing", "completed"]
    assert messages[-1] == {"type": "deleted", "id": job["id"]}
