import asyncio
from contextlib import asynccontextmanager

import pytest

from app.proxy import GuardProxy
from app.runner import WorkerError, run_worker
from app.security import resolve_public


@asynccontextmanager
async def environment(allow_private):
    received = []

    async def origin(reader, writer):
        received.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(origin, "127.0.0.1", 0)
    proxy = GuardProxy(allow_private)
    await proxy.start()
    try:
        yield proxy, server.sockets[0].getsockname()[1], received
    finally:
        await proxy.stop()
        server.close()


async def send(proxy, data):
    reader, writer = await asyncio.open_connection("127.0.0.1", int(proxy.url.rsplit(":", 1)[1]))
    writer.write(data)
    async with asyncio.timeout(5):
        answer = await reader.read()
    writer.close()
    return answer


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]", "169.254.169.254"])
@pytest.mark.parametrize("template", ["CONNECT {0}:{1} HTTP/1.1", "GET http://{0}:{1}/ HTTP/1.1"])
async def test_blocks_private_targets(host, template):
    async with environment(allow_private=False) as (proxy, port, received):
        answer = await send(proxy, f"{template.format(host, port)}\r\n\r\n".encode())
        assert answer.startswith(b"HTTP/1.1 403")
        assert received == []


async def test_forwards_plain_http():
    async with environment(allow_private=True) as (proxy, port, received):
        request = (
            f"GET http://127.0.0.1:{port}/a?b=1 HTTP/1.1\r\nHost: x\r\n"
            "Proxy-Connection: keep-alive\r\n\r\n"
        )
        answer = await send(proxy, request.encode())
    assert answer.endswith(b"ok")
    assert received == [b"GET /a?b=1 HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"]


async def test_tunnels_connect():
    async with environment(allow_private=True) as (proxy, port, received):
        request = f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\nGET / HTTP/1.1\r\n\r\n"
        answer = await send(proxy, request.encode())
    assert b"200 Connection Established" in answer
    assert answer.endswith(b"ok")
    assert received == [b"GET / HTTP/1.1\r\n\r\n"]


@pytest.mark.parametrize(
    "line", ["nonsense", "GET /path HTTP/1.1", "GET ftp://a.example/ HTTP/1.1"]
)
async def test_bad_requests(line):
    async with environment(allow_private=False) as (proxy, _, _):
        assert (await send(proxy, f"{line}\r\n\r\n".encode())).startswith(b"HTTP/1.1 400")


async def test_mail_port_is_blocked():
    async with environment(allow_private=False) as (proxy, _, _):
        answer = await send(proxy, b"CONNECT 1.1.1.1:25 HTTP/1.1\r\n\r\n")
        assert answer.startswith(b"HTTP/1.1 403")


@pytest.mark.parametrize("allow_private", [False, True])
async def test_real_download_cannot_follow_a_redirect_inside(monkeypatch, tmp_path, allow_private):
    """A public page redirects yt-dlp to a private address. Only the page may be reached."""
    paths = []

    async def site(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        paths.append(head.split(b" ")[1].decode())
        target = f"http://127.0.0.1:{port}/secret"
        writer.write(f"HTTP/1.1 302 Found\r\nLocation: {target}\r\n\r\n".encode())
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(site, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    async def resolve(host, port, allow_private):
        if host == "public.example":
            return ["127.0.0.1"]
        return await resolve_public(host, port, allow_private)

    monkeypatch.setattr("app.proxy.resolve_public", resolve)
    proxy = GuardProxy(allow_private)
    await proxy.start()
    request = {
        "task": "info",
        "url": f"http://public.example:{port}/page",
        "max_quality": 1440,
        "proxy": proxy.url,
        "cookies": None,
        "cache_dir": str(tmp_path),
        "temp_dir": str(tmp_path),
    }
    try:
        with pytest.raises(WorkerError):
            await run_worker(request, lambda event: None, asyncio.Event(), 50)
    finally:
        await proxy.stop()
        server.close()
    assert "/page" in paths
    # The second case shows that the redirect works when nothing blocks it.
    assert ("/secret" in paths) is allow_private
