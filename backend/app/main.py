"""The web application: API routes and the built frontend."""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .config import QUALITY_TIERS, Settings
from .db import Database
from .formats import ALL_QUALITIES
from .jobs import JobError, JobManager, QueueFullError, Runner
from .middleware import HEALTH_PATH, SecurityMiddleware
from .proxy import GuardProxy
from .ratelimit import RateLimiter
from .runner import WorkerError, run_worker
from .security import BlockedAddressError, UrlError, resolve_public, validate_url
from .sites import site_names

INFO_CACHE_SECONDS = 600
HEARTBEAT_SECONDS = 15

JobId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def get_jobs(request: Request) -> JobManager:
    return request.app.state.jobs


Jobs = Annotated[JobManager, Depends(get_jobs)]


class InfoRequest(BaseModel):
    url: str = Field(max_length=4096)


class JobRequest(InfoRequest):
    quality: str = Field(max_length=16)


class HideHealthChecks(logging.Filter):
    """Keeps the container's own health checks out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        return HEALTH_PATH not in record.getMessage()


class InfoCache:
    """Remembers fetched videos for a while, so a new job has its title right away."""

    def __init__(self, size: int = 200) -> None:
        self._items: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._size = size

    def get(self, url: str) -> dict[str, Any] | None:
        stored, info = self._items.get(url, (0.0, None))
        return info if info and time.monotonic() - stored < INFO_CACHE_SECONDS else None

    def put(self, url: str, info: dict[str, Any]) -> None:
        self._items[url] = (time.monotonic(), info)
        self._items.move_to_end(url)
        while len(self._items) > self._size:
            self._items.popitem(last=False)


def create_app(settings: Settings | None = None, runner: Runner = run_worker) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("uvicorn.access").addFilter(HideHealthChecks())

    cache = InfoCache()
    limiter = RateLimiter(settings.rate_limit_per_minute)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.download_dir.mkdir(parents=True, exist_ok=True)
        database = Database(settings.database)
        proxy = GuardProxy(settings.allow_private_networks)
        await proxy.start()
        app.state.jobs = JobManager(settings, database, proxy.url, runner)
        await app.state.jobs.start()
        try:
            yield
        finally:
            await app.state.jobs.stop()
            await proxy.stop()
            database.close()

    app = FastAPI(
        title="Cliptron",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(SecurityMiddleware, settings=settings)

    def limit_rate(request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        if not limiter.hit(client):
            raise HTTPException(429, "Too many requests. Wait a minute.", {"Retry-After": "60"})

    async def check_url(raw: str) -> str:
        try:
            url = validate_url(raw, settings.allowed_sites, settings.allow_private_networks)
            host = urlsplit(url).hostname or ""
            await resolve_public(host, 443, settings.allow_private_networks)
        except UrlError as error:
            raise HTTPException(422, str(error)) from None
        except BlockedAddressError:
            raise HTTPException(422, "Links to private networks are not allowed.") from None
        except socket.gaierror:
            raise HTTPException(422, "That site could not be found.") from None
        return url

    def found(value: Any) -> Any:
        if not value:
            raise HTTPException(404, "This download no longer exists.")
        return value

    @app.get(HEALTH_PATH)
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    async def config() -> dict[str, Any]:
        return {
            "version": __version__,
            "ytdlp_version": version("yt-dlp"),
            "max_quality": settings.max_quality,
            "retention_hours": settings.file_retention_hours,
            "allowed_sites": settings.allowed_sites,
            "site_names": site_names(settings.allowed_sites),
            "cookies": settings.cookies_file.is_file(),
        }

    @app.post("/api/info", dependencies=[Depends(limit_rate)])
    async def info(body: InfoRequest, jobs: Jobs) -> dict[str, Any]:
        url = await check_url(body.url)
        if cached := cache.get(url):
            return cached
        try:
            result = await jobs.fetch_info(url)
        except WorkerError as error:
            raise HTTPException(502 if error.retryable else 422, str(error)) from None
        result["url"] = url
        cache.put(url, result)
        return result

    @app.get("/api/jobs")
    async def list_jobs(jobs: Jobs) -> list[dict[str, Any]]:
        return jobs.list()

    @app.post("/api/jobs", status_code=201, dependencies=[Depends(limit_rate)])
    async def create_job(body: JobRequest, jobs: Jobs) -> dict[str, Any]:
        if body.quality not in ALL_QUALITIES:
            raise HTTPException(422, "Unknown quality.")
        tiers = {f"{tier}p": tier for tier in QUALITY_TIERS}
        if tiers.get(body.quality, 0) > settings.max_quality:
            raise HTTPException(422, f"The highest quality here is {settings.max_quality}p.")
        url = await check_url(body.url)
        try:
            return jobs.create(url, body.quality, cache.get(url))
        except QueueFullError as error:
            raise HTTPException(429, str(error)) from None

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: JobId, jobs: Jobs) -> dict[str, Any]:
        return found(jobs.get(job_id))

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: JobId, jobs: Jobs) -> dict[str, Any]:
        try:
            return found(await jobs.cancel(job_id))
        except JobError as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/api/jobs/{job_id}/retry", dependencies=[Depends(limit_rate)])
    async def retry_job(job_id: JobId, jobs: Jobs) -> dict[str, Any]:
        try:
            return found(jobs.retry(job_id))
        except QueueFullError as error:
            raise HTTPException(429, str(error)) from None
        except JobError as error:
            raise HTTPException(409, str(error)) from None

    @app.delete("/api/jobs/{job_id}", status_code=204)
    async def delete_job(job_id: JobId, jobs: Jobs) -> Response:
        found(await jobs.delete(job_id))
        return Response(status_code=204)

    @app.get("/api/jobs/{job_id}/file")
    async def get_file(job_id: JobId, jobs: Jobs) -> FileResponse:
        path = found(jobs.file_for(job_id))
        # Supports range requests, so browsers can pause and resume.
        return FileResponse(path, filename=path.name, content_disposition_type="attachment")

    @app.get("/api/events")
    async def events(jobs: Jobs) -> StreamingResponse:
        async def stream() -> AsyncIterator[str]:
            with jobs.events.subscribe() as queue:
                yield _sse({"type": "snapshot", "jobs": jobs.list()})
                while True:
                    try:
                        message = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    if message is None:
                        return
                    yield _sse(message)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    if settings.static_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="frontend")
    return app


def _sse(message: dict[str, Any]) -> str:
    return f"data: {json.dumps(message)}\n\n"
