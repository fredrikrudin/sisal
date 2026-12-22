"""Shared request dependencies: who is calling, and may they do this?"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from .repo import Account
from .security import UNSAFE, csrf_ok
from .sessions import COOKIE, Session


@dataclass
class Caller:
    """Who makes this request: their session, their account and the session token."""
    session: Session
    account: Account
    token: str


def app_state(request: Request):
    """The objects create_app() put on the app: settings, sessions, repo, keys and rate limiters."""
    return request.app.state


def current(request: Request) -> tuple[str | None, Session | None]:
    """The token and session from the cookie, or None. Does not check the stage: use a *_caller for that."""
    st = request.app.state
    token = request.cookies.get(COOKIE)
    s = st.sessions.get(token)
    if s and s.portal != request.state.portal:   # a cookie never crosses hosts, but check anyway
        return None, None
    return token, s


def _caller(request: Request, kinds: tuple[str, ...], stages=("full",)) -> Caller:
    """The common check behind every *_caller: signed in, right stage, CSRF token on changes, active account of an
    allowed kind, and not blocked. Raises 401 when the browser should sign in, else 403."""
    token, s = current(request)
    if not s or s.stage not in stages or s.account_id is None:
        raise HTTPException(401, "Sign in first")
    if request.method in UNSAFE and not csrf_ok(s.csrf, request.headers.get("x-csrf-token")):
        raise HTTPException(403, "Missing or wrong CSRF token")
    acc = request.app.state.repo.accounts.get(s.account_id)
    if not acc or acc.status != "active" or acc.kind not in kinds:
        raise HTTPException(403, "Not allowed")
    person = request.app.state.repo.people.get(acc.person_id)
    if person and person.blocked:
        request.app.state.sessions.drop(token)
        raise HTTPException(403, "The account is blocked")
    return Caller(s, acc, token)


def user_caller(request: Request) -> Caller:
    """A signed-in card holder."""
    return _caller(request, ("user",))


def customer_caller(request: Request) -> Caller:
    """A signed-in partner company account."""
    return _caller(request, ("customer",))


def admin_caller(request: Request) -> Caller:
    """Any admin, issuers included, signed in with a passkey. Use full_admin_caller to keep issuers out."""
    c = _caller(request, ("admin",))
    if c.session.method != "passkey":
        raise HTTPException(403, "Admin work needs a passkey sign-in")
    return c


def full_admin_caller(c: Caller = Depends(admin_caller)) -> Caller:
    """Everything an issuer (guard or helpdesk) may not do: blocks, personnummer, the log.
    Enrolment codes are a setting (issuer_enrolment), checked in the repo."""
    if c.account.admin_role != "admin":
        raise HTTPException(403, "Your role cannot do this")
    return c


def settings_caller(c: Caller = Depends(admin_caller)) -> Caller:
    """A full admin with the setup right."""
    if not c.account.may_setup or c.account.admin_role != "admin":
        raise HTTPException(403, "You have no right to change settings")
    return c


def any_full_caller(request: Request) -> Caller:
    """Anyone who is fully signed in."""
    return _caller(request, ("user", "customer", "admin"))


def enroll_or_full_caller(request: Request) -> Caller:
    """Anyone fully signed in, or in an enrolment session."""
    return _caller(request, ("user", "customer", "admin"), stages=("full", "enroll"))


def fresh_or_enroll(request: Request) -> Caller:
    """Changes to second factors: an enrolment session, or a full session whose holder proved a
    factor in the last 5 minutes (step-up)."""
    c = _caller(request, ("user", "customer", "admin"), stages=("full", "enroll"))
    if c.session.stage == "full" and not c.session.fresh():
        raise HTTPException(403, "Confirm it's you again before you change your sign-in methods")
    return c
