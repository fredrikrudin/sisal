"""Edge checks that run on every request, in the app as well as in nginx (defence in depth)."""
from __future__ import annotations

import hmac
import ipaddress
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .config import Settings

CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; "
       "manifest-src 'self'; upgrade-insecure-requests")
# style 'unsafe-inline' is needed by Radix (it injects small <style> tags for scroll locking).
# Scripts stay strict: only our own bundle can run.

HEADERS = {
    "Content-Security-Policy": CSP,
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), "
                          "publickey-credentials-get=(self), publickey-credentials-create=(self)",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Frame-Options": "DENY",
}

PUBLIC_PREFIXES = ("/api/user", "/api/customer", "/api/scan")
ADMIN_PREFIXES = ("/api/admin", "/api/settings")
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def client_ip(request: Request, s: Settings) -> str:
    peer = request.client.host if request.client else "0.0.0.0"
    if peer in s.trusted_proxies:
        fwd = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        try:
            return str(ipaddress.ip_address(fwd))
        except ValueError:
            pass
    return peer


def portal_of(request: Request, s: Settings) -> str | None:
    host = (request.headers.get("host") or "").split(":")[0].lower()
    return {s.public_host: "public", s.admin_host: "admin"}.get(host)


def _deny(status: int, msg: str) -> Response:
    r = JSONResponse({"detail": msg}, status_code=status)
    for k, v in HEADERS.items():
        r.headers[k] = v
    return r


class EdgeMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, settings: Settings):
        super().__init__(app)
        self.s = settings

    async def dispatch(self, request: Request, call_next):
        s, path = self.s, request.url.path
        portal = portal_of(request, s)
        if portal is None:
            return _deny(421, "Unknown host")
        if portal == "public" and path.startswith(ADMIN_PREFIXES):
            return _deny(404, "Not found")
        if portal == "admin" and path.startswith(PUBLIC_PREFIXES):
            return _deny(404, "Not found")
        if portal == "admin" and s.require_admin_client_cert:
            peer = request.client.host if request.client else ""
            if peer not in s.trusted_proxies or request.headers.get("x-ssl-client-verify") != "SUCCESS":
                return _deny(403, "A valid client certificate is required")
        if request.method in UNSAFE and path.startswith("/api/verify/"):
            # Machine API: a bearer key per system, never a cookie, so Origin/CSRF do not apply. JSON only.
            if not request.headers.get("content-type", "").startswith("application/json"):
                return _deny(415, "Send JSON")
            size = request.headers.get("content-length", "0")
            if not size.isdigit() or int(size) > 4096 or "transfer-encoding" in request.headers:
                return _deny(413, "Too large")
        elif request.method in UNSAFE:
            # The browser says where the request comes from; cross-site writes are refused
            # before the CSRF token is even looked at.
            origin = request.headers.get("origin")
            if origin != s.origin(request.headers["host"].split(":")[0]):
                return _deny(403, "Cross-site request refused")
            if request.headers.get("sec-fetch-site") not in (None, "same-origin"):
                return _deny(403, "Cross-site request refused")
            ctype = request.headers.get("content-type", "")
            has_body = request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers
            if has_body and not ctype.startswith("application/json"):
                return _deny(415, "Send JSON")
            size = request.headers.get("content-length")
            limit = 3 * 1024 * 1024 if path == "/api/settings/branding/logo" else 64 * 1024
            if "transfer-encoding" in request.headers or (size and (not size.isdigit() or int(size) > limit)):
                return _deny(413, "Too large")
        request.state.portal = portal
        request.state.ip = client_ip(request, s)
        response = await call_next(request)
        for k, v in HEADERS.items():
            response.headers.setdefault(k, v)
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")   # only the logo sets its own
        return response


def csrf_ok(expected: str, given: str | None) -> bool:
    return bool(given) and hmac.compare_digest(expected.encode(), given.encode())


class RateLimiter:
    """Sliding window per key (IP, or IP + username). nginx limits first; this is the backstop."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = defaultdict(deque)

    def hit(self, key: str) -> bool:
        t, q = time.monotonic(), self._hits[key]
        while q and t - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(t)
        return True
