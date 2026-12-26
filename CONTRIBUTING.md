# Contributing

Thank you for helping. Bug reports, ideas and pull requests are all welcome. For a large change,
please open an issue first, so we can agree on the approach before you spend time on it.

## Project structure

```text
backend/app/
  main.py        Web server and API routes
  config.py      Settings from environment variables
  jobs.py        Job queue, retries and cleanup
  runner.py      Starts and stops worker processes
  worker.py      Runs yt-dlp for one job, in its own process
  formats.py     Turns yt-dlp formats into quality choices
  security.py    URL and address checks
  sites.py       Supported platforms and their domains
  proxy.py       Local proxy that blocks private addresses
  middleware.py  Login, cross-site protection and headers
  ratelimit.py   Rate limits
  filenames.py   Safe filenames
  errors.py      Readable error messages
  db.py          SQLite storage
backend/tests/   Tests
frontend/src/    React and Tailwind web page
docker/          Container entrypoint
```

A few rules keep the design simple:

- yt-dlp runs only in `worker.py`, never in the web server. This makes every job easy to stop.
- All outgoing traffic goes through the proxy in `proxy.py`. New code must not go around it.
- No extra services such as Redis, and no paid APIs.
- No features that bypass DRM.

## Set up

To run everything, Docker is enough: `docker compose up -d --build`.

To work on the code you need Python 3.12 and Node 22.

```bash
# Backend tests and checks
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

```bash
# Frontend with live reload. It uses the backend in Docker on port 8080.
cd frontend
npm ci
npm run dev
```

## Pull requests

1. Create a branch from `main`.
2. Add a test for each bug fix or new behavior. Tests must not contact real sites.
3. Run the checks above and `npm run build`.
4. If you changed downloads, do the checks in [docs/TESTING.md](docs/TESTING.md).
5. Update the README and `.env.example` if you changed a setting.

By contributing, you agree that your work is released under the [MIT license](LICENSE).

## Releases

Maintainers set the version in `backend/app/__init__.py`, `backend/pyproject.toml` and
`frontend/package.json`, then push a tag:

```bash
git tag v0.1.0
git push origin v0.1.0
```

GitHub Actions then builds and publishes the image. After the first release, make the package
public in its settings on GitHub.
