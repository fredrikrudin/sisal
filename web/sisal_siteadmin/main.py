"""The admin site of one site server. Run behind nginx, next to the site program (tools/sisal_site.py):

    uvicorn sisal_siteadmin.main:app --factory --host 127.0.0.1 --port 8100 --no-proxy-headers --no-access-log

It only talks to the site's own database, so it works the same when central SISAL cannot be reached. It never calls central and
holds none of the keys. The rules are in db/site_admin.sql: the database checks each of them, whatever this program does.

    /api/auth    sign-in with a passkey (auth.py)
    /api/site    status, cards, stops, logs and staff (views.py)
"""
from __future__ import annotations

import contextlib
import logging
import os
from pathlib import Path

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from starlette.middleware.base import BaseHTTPMiddleware

from sisal_web.security import HEADERS, UNSAFE, RateLimiter, client_ip, refuse_write
from sisal_web.sessions import SessionStore

from . import auth, views
from .config import Settings

log = logging.getLogger("sisal")


class Edge(BaseHTTPMiddleware):
    """Before every endpoint: the right host, a client certificate, same origin, JSON only and a size limit. The same checks as on
    the central admin site (sisal_web/security.py)."""

    async def dispatch(self, request: Request, call_next):
        """The answer always gets the security headers, also when it is a refusal."""
        r = self._refuse(request) or await call_next(request)
        for k, v in HEADERS.items():
            r.headers.setdefault(k, v)
        if request.url.path.startswith("/api/"):
            r.headers.setdefault("Cache-Control", "no-store")
        return r

    @staticmethod
    def _refuse(request: Request):
        """The refusal, or None."""
        s: Settings = request.app.state.settings
        request.state.ip = client_ip(request, s)
        if (request.headers.get("host") or "").split(":")[0].lower() != s.host:
            return JSONResponse({"detail": "Unknown host"}, 421)
        if s.require_client_cert:
            peer = request.client.host if request.client else ""
            if peer not in s.trusted_proxies or request.headers.get("x-ssl-client-verify") != "SUCCESS":
                return JSONResponse({"detail": "A valid client certificate is required"}, 403)
        return refuse_write(request, s.origin, 16 * 1024) if request.method in UNSAFE else None


def _check_login(c: psycopg.Connection) -> None:
    """Refuse a database login that could do more than the pages may. Otherwise a mistake in the set-up would go unnoticed."""
    if not c.execute("SELECT pg_has_role(session_user, 'site_web', 'member')").fetchone()[0]:
        raise RuntimeError("The database login must be a member of site_web")
    if c.execute("SELECT has_table_privilege(session_user, 'local_right', 'INSERT') OR has_table_privilege(session_user, 'local_block', 'DELETE')").fetchone()[0]:
        raise RuntimeError("The database login has too many rights. Use one that is only a member of site_web")


def app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Fails at the start when the database cannot be reached or its login has too many rights."""
    s = settings or Settings.from_env()
    s.check()

    @contextlib.asynccontextmanager
    async def lifespan(a: FastAPI):
        """One small pool: a site has a handful of staff."""
        options = {"autocommit": True, "options": "-c statement_timeout=5000 -c application_name=sisal-siteadmin"}
        with ConnectionPool(s.database, min_size=1, max_size=5, open=False, kwargs=options, check=ConnectionPool.check_connection) as pool:
            pool.wait(timeout=15)
            with pool.connection() as c:
                _check_login(c)
                c.row_factory = dict_row
            a.state.db = pool
            yield

    a = FastAPI(title="SISAL site", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    a.state.settings = s
    a.state.sessions = SessionStore()
    a.state.limiter = RateLimiter(10, 15 * 60)        # sign-in and code attempts
    a.add_middleware(Edge)
    a.include_router(auth.router)
    a.include_router(views.router)

    @a.exception_handler(psycopg.errors.RaiseException)
    async def refused(request: Request, exc: psycopg.errors.RaiseException):
        """The database said no. Its messages are written for the person at the desk."""
        return JSONResponse({"detail": exc.diag.message_primary}, 400)

    @a.exception_handler(psycopg.OperationalError)
    async def no_database(request: Request, exc: psycopg.OperationalError):
        """Without the database nothing can be shown or stopped, and the doors do not answer either."""
        log.error("The site's database does not answer: %s", exc)
        return JSONResponse({"detail": "The site's own database does not answer. Tell whoever looks after the server"}, 503)

    @a.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        """The names of the fields that are wrong, never what was sent."""
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        return JSONResponse({"detail": "Check these fields: " + ", ".join(fields)}, 422)

    @a.get("/api/health")
    def health():
        """For monitoring. Says only that the program answers."""
        return {"ok": True}

    if static := os.environ.get("SISAL_SERVE_STATIC"):      # for a demo; otherwise nginx serves the built pages
        _serve_static(a, Path(static).resolve())
    return a


def _serve_static(a: FastAPI, root: Path) -> None:
    """The built files, and site.html for every other path."""

    @a.get("/{path:path}", include_in_schema=False)
    def files(path: str):
        """Never outside the folder, and never the pages of the central sites."""
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root) and target.suffix != ".html":
            return FileResponse(target)
        return FileResponse(root / "site.html", headers={"Cache-Control": "no-store"})
