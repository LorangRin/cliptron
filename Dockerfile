# syntax=docker/dockerfile:1

# 1. Build the frontend. The output is the same for every architecture.
FROM --platform=$BUILDPLATFORM node:26-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. Install the Python packages.
FROM python:3.12-alpine AS packages
RUN python -m venv /opt/venv
COPY backend/requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir --only-binary :all: -r /tmp/requirements.txt

# 3. The final image.
FROM python:3.12-alpine
# deno runs the JavaScript that yt-dlp needs for YouTube.
RUN apk add --no-cache aria2 deno ffmpeg su-exec tini \
    && addgroup -g 1000 cliptron \
    && adduser -D -u 1000 -G cliptron -h /data cliptron \
    && mkdir -p /downloads /config \
    && chown cliptron:cliptron /data /downloads
COPY --from=packages /opt/venv /opt/venv
COPY backend/app /app/app
COPY --from=frontend /build/dist /app/static
COPY --chmod=755 docker/entrypoint.sh /usr/local/bin/entrypoint.sh

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/data \
    DENO_DIR=/data/cache/deno
WORKDIR /app
VOLUME ["/data", "/downloads"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=150s --start-interval=2s \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1

# The entrypoint starts as root to fix folder ownership and update yt-dlp, then switches to
# the unprivileged user before the app starts.
ENTRYPOINT ["entrypoint.sh"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080", \
     "--timeout-graceful-shutdown", "3", "--no-server-header"]
