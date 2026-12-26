"""Login, cross-site request protection and security headers.

Written as plain ASGI so that event streams and large files are passed through untouched.
"""

from __future__ import annotations

import base64
import binascii
import secrets
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings
from .ratelimit import RateLimiter

HEALTH_PATH = "/healthz"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' https: data:; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}


def _is_cross_site(headers: Headers) -> bool:
    """True if another website made the browser send this request."""
    if site := headers.get("sec-fetch-site"):
        return site not in {"same-origin", "none"}
    if origin := headers.get("origin"):
        return urlsplit(origin).netloc.lower() != headers.get("host", "").lower()
    return False  # Not a browser, for example curl.


class SecurityMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self._app = app
        self._settings = settings
        self._failures = RateLimiter(limit=10)

    def _login_ok(self, headers: Headers) -> bool:
        scheme, _, encoded = headers.get("authorization", "").partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            user, _, password = base64.b64decode(encoded, validate=True).partition(b":")
        except (binascii.Error, ValueError):
            return False
        # Compare both every time, so timing does not reveal which one is wrong.
        user_ok = secrets.compare_digest(user, self._settings.basic_auth_user.encode())
        password_ok = secrets.compare_digest(password, self._settings.basic_auth_password.encode())
        return user_ok and password_ok

    def _refuse(self, scope: Scope) -> JSONResponse | None:
        headers = Headers(scope=scope)
        if self._settings.auth_enabled and scope["path"] != HEALTH_PATH:
            client = scope["client"][0] if scope.get("client") else "unknown"
            if self._failures.blocked(client):
                return JSONResponse(
                    {"detail": "Too many failed logins. Wait a minute."},
                    429,
                    {"Retry-After": "60"},
                )
            if not self._login_ok(headers):
                # A browser's first request has no login yet, so only count real attempts.
                if "authorization" in headers:
                    self._failures.hit(client)
                return JSONResponse(
                    {"detail": "Login required."},
                    401,
                    {"WWW-Authenticate": 'Basic realm="Cliptron", charset="UTF-8"'},
                )
        if scope["method"] not in _SAFE_METHODS and _is_cross_site(headers):
            return JSONResponse({"detail": "Cross-site requests are not allowed."}, 403)
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _HEADERS.items():
                    headers.setdefault(name, value)
                if scope["path"].startswith("/assets/"):
                    # Built files have a content hash in their name.
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"
                else:
                    headers.setdefault("Cache-Control", "no-cache")
            await send(message)

        refusal = self._refuse(scope)
        await (refusal or self._app)(scope, receive, send_with_headers)
