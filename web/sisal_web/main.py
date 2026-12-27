"""The SISAL web API. Run behind nginx: uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log

Both flags matter. The app reads the browser's address from nginx itself (security.client_ip) and must see that the call
comes from the proxy. The access log of uvicorn would write down addresses with search words and card codes in them."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import auth, backup_file, backup_state, integrity, mailer, replies
from .config import Settings
from .crypto import KeyRing
from .repo import DemoRepo
from .quick import QuickCodes
from .seclog import Forwarder
from .security import EdgeMiddleware, RateLimiter
from .sessions import SessionStore
from .site_link import PackageSigner
from .site_pretend import start_demo, sync_all
from .views import admin, api_keys, backup, branding, consent, customer, emergency, quick, scan, schedule, settings as settings_view, site_link, site_offline, site_visits, user, verify

log = logging.getLogger("sisal")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app: check the settings, create the shared state, add the edge checks and the views.

    Demo mode fills an in-memory DemoRepo with sample data. Production mode stops here, until a PostgreSQL version
    of DemoRepo exists.
    """
    s = settings or Settings.from_env()
    s.check()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        """Run the hourly jobs and the copy of the security log for as long as the app runs."""
        app.state.repo.log("system", "SISAL started", s.mode, category="system")
        app.state.log_copy.start()
        jobs = [asyncio.create_task(_clean_up(app)), asyncio.create_task(_read_replies(app)), asyncio.create_task(_back_up(app)), asyncio.create_task(_sync_pretend(app)), asyncio.create_task(_watch_sites(app))]
        yield
        for job in jobs:
            job.cancel()
        app.state.repo.log("system", "SISAL stopped", category="system")
        await asyncio.to_thread(app.state.log_copy.stop)

    app = FastAPI(title="SISAL", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)  # no public API docs
    app.state.settings = s
    app.state.sessions = SessionStore()
    app.state.quick = QuickCodes()
    app.state.key_sessions = SessionStore()            # holders of API keys: never the same as those who sign in to SISAL
    app.state.limiter = RateLimiter(s.login_attempts_per_15min, 15 * 60)
    app.state.scan_limiter = RateLimiter(30, 60)        # card checks per IP and minute
    app.state.active_limiter = RateLimiter(60, 60)      # yes or no about a card, per holder of API keys and minute
    app.state.register_limiter = RateLimiter(1, 600)    # registrations for API keys, per e-mail address
    app.state.verify_limiter = RateLimiter(600, 60)     # per verification client and minute
    app.state.id_limiter = RateLimiter(4, 3600)    # ID documents of somebody else, per admin and person
    app.state.totp_used = {}
    if s.mode == "production":
        from .db import Database
        app.state.db = Database(s)
        raise RuntimeError("Production mode needs PgRepo (see docs/production.md); demo mode runs without a database")
    app.state.db = None
    app.state.keys = KeyRing.for_demo()
    app.state.repo = DemoRepo(app.state.keys)
    if s.restore_file:
        _start_from_backup(app.state.repo, s.restore_file, s.restore_key_file)
    else:
        from .seed import seed
        seed(app.state.repo)
    app.state.repo.backup_dir = Path(s.backup_dir) if s.backup_dir else None
    app.state.repo.scan_base = s.origin(s.public_host)
    app.state.repo.staff_base = s.origin(s.admin_host)
    app.state.repo.card_text["check_host"] = s.public_host.upper()
    if not s.restore_file:
        app.state.repo.policy.update(user_idle=s.user_idle_minutes, user_max=s.user_max_hours,
                                     admin_idle=s.admin_idle_minutes, admin_max=s.admin_max_hours)

    app.state.repo.packages = PackageSigner.from_files(s.node, s.package_key_base, s.package_root_file, os.environ.get("SISAL_KEY_PASS", "").encode()) \
        if s.package_key_base else PackageSigner.for_demo()
    app.state.pretend = {}                         # demo: attach id -> PretendSite
    if s.mode == "demo" and not s.restore_file:
        start_demo(app.state.repo, app.state.pretend)
    app.state.log_copy = Forwarder(app.state.repo.seclog, s.log_host, s.log_port, s.log_ca_file, s.log_cert_file, s.log_key_file)

    if s.release_dir:
        app.state.repo.releases = integrity.read_folder(s.release_dir)
    app.state.guard = integrity.Guard(app.state.repo, s.release_key_file)

    app.add_middleware(EdgeMiddleware, settings=s)
    for r in (auth.router, user.router, customer.router, admin.router, schedule.router, settings_view.router, backup.router, emergency.router, site_link.router, site_link.machine, site_offline.router, site_visits.router, scan.router, consent.router, api_keys.router, api_keys.setup, branding.public, branding.setup, verify.router, quick.router):
        app.include_router(r)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        """422 with the names of the fields that are wrong."""
        # Say which field is wrong, but never echo what was sent (it may be a password).
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        return JSONResponse({"detail": "Check these fields: " + ", ".join(fields)}, status_code=422)

    @app.exception_handler(Exception)
    async def crash(request: Request, exc: Exception):
        """500 without details. The error itself goes to the server log."""
        log.exception("Unhandled error")
        return JSONResponse({"detail": "Something went wrong"}, status_code=500)

    @app.get("/api/health")
    def health():
        """For monitoring. Says only that the app answers."""
        return {"ok": True}

    static = os.environ.get("SISAL_SERVE_STATIC")
    if static:   # demo convenience; in production nginx serves the built files
        _serve_static(app, static)

    return app


async def _clean_up(app: FastAPI) -> None:
    """Every hour: end expired cards, delete the details of guests, the issuing schedules, the pictures, the log entries and the sessions whose time is
    up, and check that the log is whole and that the pages and the code are those of the signed release.
    An error in one job does not stop the others, and the next hour tries again."""
    repo = app.state.repo
    jobs = (("Expired cards could not be ended", repo.end_expired_cards), ("Old guest details could not be deleted", repo.delete_old_guests), ("Old offline visits could not be deleted", repo.delete_old_site_visits), ("Old issuing schedules could not be deleted", repo.delete_old_schedules), ("Old pictures could not be deleted", repo.delete_old_photos),
            ("Old log entries could not be deleted", repo.delete_old_log),
            ("Old references for consent by e-mail could not be deleted", repo.delete_old_reply_refs),
            ("Old backups could not be deleted", repo.delete_old_backups),
            ("Old holders of API keys could not be deleted", repo.delete_old_key_holders),
            ("Old sessions could not be removed", app.state.sessions.drop_expired),
            ("Old sessions of API key holders could not be removed", app.state.key_sessions.drop_expired),
            ("The security log could not be checked", lambda: _check_log(repo)),
            ("The pages and the code could not be checked", lambda: app.state.guard.check(always_save=True)))
    while True:
        for problem, job in jobs:
            try:
                job()
            except Exception:
                log.exception(problem)
        await asyncio.sleep(3600)


async def _read_replies(app: FastAPI) -> None:
    """Every two minutes: read the replies about consent, when that option is on."""
    while True:
        await asyncio.sleep(120)
        try:
            await asyncio.to_thread(replies.check, app.state.repo)
        except Exception:
            log.exception("Replies about consent could not be read")


async def _back_up(app: FastAPI) -> None:
    """Every minute: make the backups whose time has come. A failed one is logged by the repo, and tried again in an hour."""
    repo = app.state.repo
    while True:
        await asyncio.sleep(60)
        try:
            for scope in await asyncio.to_thread(repo.backups_due):
                await asyncio.to_thread(repo.make_backup, scope)
        except Exception:
            log.exception("The scheduled backup failed")


async def _watch_sites(app: FastAPI) -> None:
    """Every minute: notice sites that are lost or back (site_offline.py), and send the alarm by e-mail to those who chose it."""
    while True:
        await asyncio.sleep(60)
        try:
            await asyncio.to_thread(app.state.repo.watch_sites)
            await asyncio.to_thread(mailer.send_site_alarms, app.state.repo)
        except Exception:
            log.exception("The site servers could not be watched")


async def _sync_pretend(app: FastAPI) -> None:
    """Demo only: every few seconds, let the pretend site servers fetch their packages."""
    while True:
        await asyncio.sleep(3)
        try:
            await asyncio.to_thread(sync_all, app.state.pretend)
        except Exception:
            log.exception("The pretend site servers could not sync")


def _start_from_backup(repo, path: str, key_path: str) -> None:
    """Fill the empty repo from a backup instead of the sample data, after everything on a server was lost. Stops the start when the
    file or the key is wrong."""
    with open(key_path, encoding="utf-8") as f:
        recovery_key = f.read()
    with open(path, "rb") as f:
        head = backup_file.read_header(f)
        state = backup_state.parse(b"".join(backup_file.contents(f, recovery_key)))
    backup_state.load(repo, state)
    repo.log("system", "started from a backup", f"{state['scope']}, {head['id']} from {head['made_at']}", category="system")


def _check_log(repo) -> None:
    """Raise the alarm, in the log itself and so on the log server, when an entry has been changed or removed."""
    v = repo.seclog.verify()
    if not v["ok"]:
        log.error("The security log has been changed: entry %s does not fit", v["first_bad"])
        repo.log("system", "the log has been changed", f"entry {v['first_bad']} does not fit", category="system", result="failed")


def _serve_static(app: FastAPI, folder: str) -> None:
    """Serve the built frontend: files as they are, and every other path as the page for this host."""
    from fastapi.responses import FileResponse
    root = Path(folder).resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def files(path: str, request: Request):
        """One file, or the page of this host so the browser router can show the path. Never outside the folder."""
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root) and not path.endswith(".html"):
            return FileResponse(target, headers={"Cache-Control": "public, max-age=31536000, immutable"}
                                if path.startswith("assets/") else None)
        page = {"admin": "admin.html", "phone": "phone.html"}.get(request.state.portal, "index.html")
        return FileResponse(root / page, headers={"Cache-Control": "no-store"})


app = create_app() if os.environ.get("SISAL_NO_AUTOAPP") != "1" else None
