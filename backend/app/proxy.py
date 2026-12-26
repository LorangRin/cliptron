"""A small local forward proxy that only connects to public addresses.

Checking the pasted URL is not enough: a page can redirect to an internal address, a
manifest can list one, and DNS can change between the check and the connection. All
traffic from yt-dlp, aria2c and ffmpeg goes through this proxy, which resolves each
hostname itself and connects to the exact address it checked.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from urllib.parse import urlsplit

from .security import BlockedAddressError, resolve_public

log = logging.getLogger("cliptron.proxy")

_CHUNK = 256 * 1024
_HEADER_TIMEOUT = 30
_CONNECT_TIMEOUT = 15


def _port_allowed(port: int) -> bool:
    return port in {80, 443} or 1024 <= port <= 65535


class GuardProxy:
    def __init__(self, allow_private: bool = False) -> None:
        self._allow_private = allow_private
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self.url = ""

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0, limit=_CHUNK)
        port = self._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None  # noqa: S101
        self._tasks.add(task)
        try:
            await self._handle(reader, writer)
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            pass
        except asyncio.CancelledError:
            pass  # Only stop() cancels these tasks.
        finally:
            self._tasks.discard(task)
            writer.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        async with asyncio.timeout(_HEADER_TIMEOUT):
            head = await reader.readuntil(b"\r\n\r\n")
        request_line, *headers = head.decode("latin-1").removesuffix("\r\n\r\n").split("\r\n")
        try:
            method, target, version = request_line.split(" ")
            if method == "CONNECT":
                parts = urlsplit(f"//{target}")
                port = parts.port or 443
            else:
                parts = urlsplit(target)
                port = parts.port or 80
                if parts.scheme != "http":
                    raise ValueError("unsupported scheme")
            host = parts.hostname
            if not host:
                raise ValueError("missing host")
        except ValueError:
            await self._reply(writer, "400 Bad Request")
            return

        if not self._allow_private and not _port_allowed(port):
            await self._reply(writer, "403 Forbidden")
            return
        try:
            upstream_reader, upstream = await self._connect(host, port)
        except BlockedAddressError as error:
            log.warning("Blocked connection: %s", error)
            await self._reply(writer, "403 Forbidden")
            return
        except (OSError, TimeoutError) as error:
            log.debug("Could not connect to %s:%s: %s", host, port, error)
            await self._reply(writer, "502 Bad Gateway")
            return

        try:
            if method == "CONNECT":
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            else:
                path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                # One request per connection, so a second request cannot reach the wrong host.
                kept = [
                    line
                    for line in headers
                    if line.split(":", 1)[0].strip().lower()
                    not in {"connection", "proxy-connection", "proxy-authorization"}
                ]
                lines = [f"{method} {path} {version}", *kept, "Connection: close", "", ""]
                upstream.write("\r\n".join(lines).encode("latin-1"))
            await self._relay(reader, writer, upstream_reader, upstream)
        finally:
            upstream.close()

    async def _connect(
        self, host: str, port: int
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        last_error: Exception = OSError("no address")
        for address in await resolve_public(host, port, self._allow_private):
            try:
                async with asyncio.timeout(_CONNECT_TIMEOUT):
                    return await asyncio.open_connection(address, port, limit=_CHUNK)
            except (OSError, TimeoutError) as error:
                last_error = error
        raise last_error

    @staticmethod
    async def _relay(
        client_reader: asyncio.StreamReader,
        client: asyncio.StreamWriter,
        upstream_reader: asyncio.StreamReader,
        upstream: asyncio.StreamWriter,
    ) -> None:
        async def pipe(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
            while data := await source.read(_CHUNK):
                sink.write(data)
                await sink.drain()

        async def upload() -> None:
            await pipe(client_reader, upstream)
            if upstream.can_write_eof():
                upstream.write_eof()

        sending = asyncio.create_task(upload())
        try:
            # The exchange is over when the server closes, whatever the client is doing.
            await pipe(upstream_reader, client)
        finally:
            sending.cancel()
            with contextlib.suppress(asyncio.CancelledError, OSError):
                await sending

    @staticmethod
    async def _reply(writer: asyncio.StreamWriter, status: str) -> None:
        writer.write(
            f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
        )
        await writer.drain()
