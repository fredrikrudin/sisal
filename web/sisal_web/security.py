"""Edge checks that run on every request, in the app as well as in nginx (defence in depth)."""
from __future__ import annotations

import hmac
import ipaddress
import time
from collections import deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .config import Settings
from .seclog import Origin, origin
from .sessions import COOKIE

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
                          "publickey-credentials-get=(self), publickey-credentials-create=(self)",   # admin: see headers()
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Frame-Options": "DENY",
}



def headers(portal: str | None) -> dict[str, str]:
    """The security headers for a host. Only the admin site may use a camera, for the picture on the card."""
    if portal != "admin":
        return HEADERS
    return {**HEADERS, "Permissions-Policy": HEADERS["Permissions-Policy"].replace("camera=()", "camera=(self)")}


# Addresses that take a picture, and so a larger request than the rest: at most 2 MB, sent as base64
PICTURES = {"/api/settings/branding/logo", "/api/admin/photos"}
# For machines: no cookie, so the checks for browsers do not apply. The value is the largest request
MACHINES = {"/api/verify/": 4096, "/api/site/": 65536}
PUBLIC_PREFIXES = ("/api/user", "/api/customer", "/api/scan", "/api/consent", "/api/keys/")
ADMIN_PREFIXES = ("/api/admin", "/api/settings")
# All there is on the host for phones, which may be reached without a client certificate (config.phone_host). Add nothing that needs
# or gives a session, and keep it the same as in deploy/nginx/sisal.conf
PHONE_API = {("POST", "/api/auth/quick/open"), ("POST", "/api/auth/quick/approve"), ("GET", "/api/branding"), ("GET", "/api/branding/logo/web.png")}
ADMIN_ONLY = (*ADMIN_PREFIXES, "/api/site/")
# Look-ups of protected data that go in the security log. The repo itself logs shown personnummer, identity checks and
# staff scans.
SEARCH = "/api/admin/people/search"        # a POST that changes nothing: the search words must not be in the address
READS = {
    "/api/admin/people": "people listed", SEARCH: "people searched", "/api/admin/people/{pid}": "person opened", "/api/admin/cards/{card_id}": "card opened", "/api/admin/cards/{card_id}/consent": "consent opened",
    "/api/admin/people/{pid}/photos": "pictures opened", "/api/admin/photos": "pictures to review opened",
    "/api/admin/cards": "card queue opened", "/api/admin/requests": "access requests opened",
    "/api/settings/api-keys": "API keys and their holders opened", "/api/admin/guests": "guests opened", "/api/admin/schedules/{schedule_id}": "issuing schedule opened", "/api/admin/security-reports": "security reports opened", "/api/admin/log": "log opened",
    "/api/verify/v1/guests": "guests read by a system", "/api/verify/v1/vehicle": "vehicle looked up by a system",
}
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def client_ip(request: Request, s: Settings) -> str:
    """The address of the browser. Forwarded headers count only when the request comes from a trusted proxy, so a
    client cannot choose its own address."""
    peer = request.client.host if request.client else "0.0.0.0"
    if peer in s.trusted_proxies:
        fwd = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        try:
            return str(ipaddress.ip_address(fwd))
        except ValueError:
            pass
    return peer


def portal_of(request: Request, s: Settings) -> str | None:
    """'public', 'admin' or 'phone' from the Host header, or None for an unknown host."""
    host = (request.headers.get("host") or "").split(":")[0].lower()
    return {s.phone_host or "": "phone", s.public_host: "public", s.admin_host: "admin"}.get(host) if host else None


def on_phone_host(method: str, path: str) -> bool:
    """Is this one of the few things on the host for phones? nginx serves the page and the assets in production."""
    return (method, path) in PHONE_API or (method == "GET" and (path in ("/quick", "/favicon.svg") or path.startswith("/assets/")))


def _deny(status: int, msg: str) -> Response:
    """An error answer with the same security headers as every other answer."""
    r = JSONResponse({"detail": msg}, status_code=status)
    for k, v in HEADERS.items():
        r.headers[k] = v
    return r


def refuse_write(request: Request, own_origin: str, limit: int) -> Response | None:
    """The checks of a change that comes from a browser, or None when it may go on. The admin site of a site server uses it too.
    The browser says where the request comes from; cross-site writes are refused before the CSRF token is even looked at."""
    if request.headers.get("origin") != own_origin:
        return _deny(403, "Cross-site request refused")
    if request.headers.get("sec-fetch-site") not in (None, "same-origin"):
        return _deny(403, "Cross-site request refused")
    has_body = request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers
    if has_body and not request.headers.get("content-type", "").startswith("application/json"):
        return _deny(415, "Send JSON")
    size = request.headers.get("content-length")
    if "transfer-encoding" in request.headers or (size and (not size.isdigit() or int(size) > limit)):
        return _deny(413, "Too large")
    return None


class EdgeMiddleware(BaseHTTPMiddleware):
    """Runs before every endpoint: known host, right API for the host, client certificate, same origin, JSON only
    and size limits. Sets request.state.portal and request.state.ip, and adds the security headers to the answer.
    """
    def __init__(self, app, settings: Settings):
        """settings: host names, trusted proxies and whether admins need a client certificate."""
        super().__init__(app)
        self.s = settings

        self.refusals = RateLimiter(30, 60)     # per address; the rest of the minute becomes one entry
        self.refusals_more = RateLimiter(1, 60)
        self.reads = RateLimiter(1, 300)        # the same look-up again within 5 minutes is the same use

    async def dispatch(self, request: Request, call_next):
        """Runs the checks and the endpoint, and then writes to the security log what they did not write themselves."""
        repo, sessions = request.app.state.repo, request.app.state.sessions
        o = Origin(client_ip(request, self.s), portal_of(request, self.s) or "")
        ses = sessions.peek(request.cookies.get(COOKIE))
        if ses and ses.portal == o.portal and ses.stage != "anon" and ses.account_id in repo.accounts:
            o.who = repo.accounts[ses.account_id].username
        mark = origin.set(o)
        try:
            response = await self._answer(request, call_next)
            self._note(request, response.status_code, o, repo)
            return response
        except Exception as e:
            repo.log(o.who, "server error", f"{self._what(request)}: {type(e).__name__}", category="system", result="failed")
            raise
        finally:
            origin.reset(mark)

    @staticmethod
    def _what(request: Request) -> str:
        """The method and address of a request for the log. Only numbers are filled in, since the QR reference of a card
        should not be written down."""
        path = getattr(request.scope.get("route"), "path", None)
        if path is None:
            return f"{request.method} {request.url.path[:100]}"
        for k, v in request.path_params.items():
            if str(v).isdigit():
                path = path.replace("{" + k + "}", str(v))
        return f"{request.method} {path}"

    def _note(self, request: Request, status: int, o: Origin, repo) -> None:
        """Log refused requests, changes on the admin site and look-ups of protected data, unless an entry was already
        written during the request."""
        if o.written or not request.url.path.startswith("/api/"):
            return
        route, admin = getattr(request.scope.get("route"), "path", ""), o.portal == "admin"
        site = repo.site_of_request(request.path_params)
        change = request.method in UNSAFE and admin and route.startswith(ADMIN_PREFIXES) and route != SEARCH
        if status in (401, 403, 421, 429) or (status == 404 and not route) or (status in (400, 404) and change):
            if self.refusals.hit(o.ip):
                repo.log(o.who, "request refused", f"{self._what(request)}: {status}", category="refused", result="denied", site=site)
            elif self.refusals_more.hit(o.ip):
                repo.log(o.who, "many requests refused", "more than 30 in a minute; the rest of them are not listed", category="refused", result="denied")
        elif status < 400 and change:
            repo.log(o.who, "admin action", self._what(request), category="admin", site=site)
        elif status < 400 and route in READS and self.reads.hit(f"{o.who} {self._what(request)}"):
            repo.log(o.who, READS[route], self._what(request), category="read", site=site)

    async def _answer(self, request: Request, call_next):
        """The checks, in order. /api/verify/ and /api/site/ are for machines with a key, so they have rules of their own."""
        s, path = self.s, request.url.path
        machine = next((limit for p, limit in MACHINES.items() if path.startswith(p)), None)
        portal = portal_of(request, s)
        if portal is None:
            return _deny(421, "Unknown host")
        if portal == "public" and path.startswith(ADMIN_ONLY):
            return _deny(404, "Not found")
        if portal == "admin" and path.startswith(PUBLIC_PREFIXES):
            return _deny(404, "Not found")
        if portal == "phone" and not on_phone_host(request.method, path):
            return _deny(404, "Not found")
        if portal == "admin" and s.require_admin_client_cert:
            peer = request.client.host if request.client else ""
            if peer not in s.trusted_proxies or request.headers.get("x-ssl-client-verify") != "SUCCESS":
                return _deny(403, "A valid client certificate is required")
        if request.method in UNSAFE and machine:
            # Machine API: a bearer key per system or a signed message per site server, never a cookie, so Origin/CSRF do not apply. JSON only.
            if not request.headers.get("content-type", "").startswith("application/json"):
                return _deny(415, "Send JSON")
            size = request.headers.get("content-length", "0")
            if not size.isdigit() or int(size) > machine or "transfer-encoding" in request.headers:
                return _deny(413, "Too large")
        elif request.method in UNSAFE:
            limit = 3 * 1024 * 1024 if path in PICTURES else 64 * 1024
            if no := refuse_write(request, s.origin(request.headers["host"].split(":")[0]), limit):
                return no
        request.state.portal = portal
        request.state.ip = client_ip(request, s)
        response = await call_next(request)
        for k, v in headers(portal).items():
            response.headers.setdefault(k, v)
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")   # only the logo sets its own
        return response


def csrf_ok(expected: str, given: str | None) -> bool:
    """Compares the session's CSRF token with the header, in constant time."""
    return bool(given) and hmac.compare_digest(expected.encode(), given.encode())


class RateLimiter:
    """Sliding window per key (IP, or IP + username). nginx limits first; this is the backstop."""

    def __init__(self, limit: int, window: float):
        """At most `limit` hits per key in `window` seconds."""
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = {}
        self._swept = time.monotonic()

    def full(self, key: str) -> bool:
        """Is the limit reached? Counts nothing. For limits where only some attempts count."""
        t, q = time.monotonic(), self._hits.get(key, ())
        return sum(t - x <= self.window for x in q) >= self.limit

    def hit(self, key: str) -> bool:
        """Count one attempt. False means too many: refuse it."""
        t = time.monotonic()
        if t - self._swept > self.window:          # forget keys that are no longer used: a caller can make up new ones
            self._swept = t
            self._hits = {k: q for k, q in self._hits.items() if q and t - q[-1] <= self.window}
        q = self._hits.setdefault(key, deque())
        while q and t - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(t)
        return True
