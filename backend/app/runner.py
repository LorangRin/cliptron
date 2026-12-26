"""Starts worker processes and relays their events."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("cliptron.worker")

Event = dict[str, Any]
EventHandler = Callable[[Event], None]

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_PASSED_ENV = ("PATH", "HOME", "LANG", "TZ", "TMPDIR", "DENO_DIR", "SSL_CERT_FILE")


class WorkerError(Exception):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class WorkerCancelledError(Exception):
    """The caller asked for the task to stop."""


async def run_worker(
    request: dict[str, Any],
    on_event: EventHandler,
    cancel: asyncio.Event,
    deadline: float | None = None,
) -> Event:
    """Run one task and return its result event. Downloads pass no deadline."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.worker",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=_BACKEND_DIR,
        # The login and other settings stay out of the worker's environment.
        env={name: os.environ[name] for name in _PASSED_ENV if name in os.environ},
        start_new_session=True,
        limit=4 * 1024 * 1024,
    )
    final: Event | None = None

    async def read_events() -> None:
        nonlocal final
        assert process.stdout is not None  # noqa: S101
        async for line in process.stdout:
            event = json.loads(line)
            if event["event"] in {"result", "error"}:
                final = event
            else:
                on_event(event)

    async def read_log() -> None:
        assert process.stderr is not None  # noqa: S101
        while chunk := await process.stderr.read(4096):
            log.info("%s", chunk.decode(errors="replace").strip())

    reading = asyncio.create_task(read_events())
    logging_task = asyncio.create_task(read_log())
    cancelling = asyncio.create_task(cancel.wait())
    try:
        assert process.stdin is not None  # noqa: S101
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            process.stdin.write(json.dumps(request).encode())
            await process.stdin.drain()
        process.stdin.close()

        done, _ = await asyncio.wait(
            {reading, cancelling}, timeout=deadline, return_when=asyncio.FIRST_COMPLETED
        )
        if cancelling in done:
            raise WorkerCancelledError
        if reading not in done:
            raise WorkerError("The site took too long to answer. Try again.", retryable=True)
        reading.result()
    finally:
        # Ends the worker and anything it started, such as ffmpeg or aria2c.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        for task in (reading, cancelling):
            task.cancel()
        await asyncio.gather(reading, cancelling, logging_task, return_exceptions=True)
        await process.wait()

    if final is None:
        # Usually the kernel's out-of-memory killer.
        raise WorkerError("The download process stopped unexpectedly.", retryable=True)
    if final["event"] == "error":
        raise WorkerError(final["message"], final["retryable"])
    return final
