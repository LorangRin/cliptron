from __future__ import annotations

import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ratelimit import RateLimiter
from app.runner import WorkerError

URL = "https://www.youtube.com/watch?v=abc"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    async def resolve(host, port, allow_private=False):
        return ["1.1.1.1"]

    monkeypatch.setattr("app.main.resolve_public", resolve)


@pytest.fixture
def client(settings, runner):
    with TestClient(create_app(settings, runner)) as client:
        yield client


def finish(client, job_id):
    for _ in range(500):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"completed", "failed"}:
            return job
        time.sleep(0.01)
    raise AssertionError("the job did not finish")


def test_whole_flow(client, runner):
    runner.title = "Café / 日本"
    info = client.post("/api/info", json={"url": URL}).json()
    assert (info["title"], info["url"]) == ("Café / 日本", URL)

    created = client.post("/api/jobs", json={"url": URL, "quality": "720p"})
    assert created.status_code == 201
    assert created.json()["title"] == "Café / 日本"
    job = finish(client, created.json()["id"])
    assert job["filename"] == "Café 日本 [720p].mp4"

    path = f"/api/jobs/{job['id']}/file"
    saved = client.get(path)
    assert saved.content == b"x" * 1000
    assert saved.headers["content-disposition"].startswith("attachment")
    part = client.get(path, headers={"Range": "bytes=0-9"})
    assert (part.status_code, len(part.content)) == (206, 10)

    assert client.delete(f"/api/jobs/{job['id']}").status_code == 204
    assert client.get(path).status_code == 404
    assert client.get("/api/jobs").json() == []


def test_config_names_the_sites(settings, runner):
    limited = replace(settings, allowed_sites=("youtube.com", "youtu.be", "video.example"))
    with TestClient(create_app(limited, runner)) as client:
        assert client.get("/api/config").json()["site_names"] == ["YouTube", "video.example"]


def test_info_is_cached(client, runner):
    for _ in range(3):
        assert client.post("/api/info", json={"url": URL}).status_code == 200
    assert len(runner.requests) == 1


def test_info_errors_are_readable(client, runner):
    runner.failures = [WorkerError("This video is private.")]
    response = client.post("/api/info", json={"url": URL})
    assert (response.status_code, response.json()["detail"]) == (422, "This video is private.")


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1/", "file:///etc/passwd", "https://example.com/1"]
)
def test_bad_urls(client, runner, url):
    assert client.post("/api/info", json={"url": url}).status_code == 422
    assert client.post("/api/jobs", json={"url": url, "quality": "720p"}).status_code == 422
    assert runner.requests == []


def test_quality_checks(settings, runner):
    with TestClient(create_app(replace(settings, max_quality=720), runner)) as client:
        for quality in ("9000p", "1080p", "best[height<2000]"):
            response = client.post("/api/jobs", json={"url": URL, "quality": quality})
            assert response.status_code == 422


def test_unknown_jobs(client):
    assert client.get(f"/api/jobs/{'0' * 32}").status_code == 404
    assert client.get("/api/jobs/..%2f..%2fetc/file").status_code in {404, 422}
    assert client.post(f"/api/jobs/{'0' * 32}/retry").status_code == 404


def test_actions_in_the_wrong_state(client):
    job_id = client.post("/api/jobs", json={"url": URL, "quality": "mp3"}).json()["id"]
    finish(client, job_id)
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 409
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 409


def test_rate_limit(settings, runner):
    with TestClient(create_app(replace(settings, rate_limit_per_minute=2), runner)) as client:
        codes = [client.post("/api/info", json={"url": URL}).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        assert client.get("/api/jobs").status_code == 200


def test_rate_limit_window():
    now = [0.0]
    limiter = RateLimiter(1, window=60, clock=lambda: now[0])
    assert limiter.hit("a")
    assert not limiter.hit("a")
    assert limiter.hit("b")
    now[0] = 61
    assert limiter.hit("a")
    assert all(RateLimiter(0).hit("a") for _ in range(5))


def test_login(settings, runner):
    secured = replace(settings, basic_auth_user="me", basic_auth_password="pass:wörd")
    with TestClient(create_app(secured, runner)) as client:
        assert client.get("/healthz").status_code == 200
        response = client.get("/api/jobs")
        assert response.status_code == 401
        assert response.headers["www-authenticate"].startswith("Basic")
        good = {"Authorization": "Basic bWU6cGFzczp3w7ZyZA=="}
        assert client.get("/api/jobs", headers=good).status_code == 200
        for _ in range(10):
            assert client.get("/api/jobs", auth=("me", "wrong")).status_code == 401
        assert client.get("/api/jobs", headers=good).status_code == 429


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
    ],
)
def test_other_websites_cannot_send_requests(client, headers):
    response = client.post("/api/jobs", json={"url": URL, "quality": "mp3"}, headers=headers)
    assert response.status_code == 403


def test_same_origin_is_allowed(client):
    headers = {"Origin": "http://testserver"}
    assert client.post("/api/info", json={"url": URL}, headers=headers).status_code == 200


def test_security_headers(client):
    headers = client.get("/api/config").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
