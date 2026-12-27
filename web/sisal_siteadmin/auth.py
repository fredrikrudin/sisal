"""Sign-in at a site server: a passkey with a PIN or biometrics, and nothing else, as for admins in central.

Central decides who may sign in and for how long; the list comes with every package (db/site_staff.sql). The passkey is another
one than for central, since a passkey belongs to one host name. Registering it takes a one-time code: from an admin here who has
checked an ID document, or for the first one from the command on the server (code.py).

The addresses and answers are those of sisal_web/auth.py, so that the pages can use the same sign-in form."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.rows import dict_row
from pydantic import BaseModel, Field
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json, verify_authentication_response,
                      verify_registration_response)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import AuthenticatorSelectionCriteria, ResidentKeyRequirement, UserVerificationRequirement

from sisal_web.security import UNSAFE, csrf_ok
from sisal_web.sessions import COOKIE, Session, now

router = APIRouter(prefix="/api/auth")
RP_NAME = "SISAL site administration"
LOOKALIKE = str.maketrans({"O": "0", "I": "1", "L": "1", "-": None, " ": None})


def code_hash(code: str) -> bytes:
    """What a code is stored as. Look-alikes (O and 0, I, L and 1), case and dashes do not matter."""
    return hashlib.sha256(code.upper().translate(LOOKALIKE).encode()).digest()


@contextmanager
def db(request: Request):
    """A connection to the site's database. Rows are dicts."""
    with request.app.state.db.connection() as c:
        c.row_factory = dict_row
        yield c


def note(request: Request, who: str, what: str, detail: str = "") -> None:
    """Write to the log of what staff did, with the address the request came from."""
    with db(request) as c:
        c.execute("SELECT add_staff_event(%s, %s, %s)", (who, what, ", ".join(x for x in (detail, f"from {request.state.ip}") if x)))


# ------------------------------------------------------------ who is asking
@dataclass
class Caller:
    """A signed-in member of staff, as the database knows them at this moment."""
    ref: UUID
    username: str
    role: str
    session: Session
    token: str


def _staff(request: Request, ref: str | None) -> dict | None:
    """The member of staff, or None when the right has ended or the person is stopped here."""
    if not ref:
        return None
    with db(request) as c:
        return c.execute("SELECT staff_ref, username, role, valid_to FROM staff_now WHERE staff_ref = %s", (ref,)).fetchone()


def _signed_in(request: Request, stage: str) -> Caller:
    """Asked at every call, so that somebody who loses the right is out at once and not when the session ends."""
    token = request.cookies.get(COOKIE)
    s = request.app.state.sessions.get(token)
    if not s or s.stage != stage:
        raise HTTPException(401, "Sign in first")
    if request.method in UNSAFE and not csrf_ok(s.csrf, request.headers.get("x-csrf-token")):
        raise HTTPException(403, "Missing or wrong CSRF token")
    who = _staff(request, s.account_id)
    if not who:
        request.app.state.sessions.drop(token)
        raise HTTPException(401, "You no longer work at this site")
    return Caller(who["staff_ref"], who["username"], who["role"], s, token)


def staff_caller(request: Request) -> Caller:
    """Anyone who is signed in: admins and issuers."""
    return _signed_in(request, "full")


def admin_caller(c: Caller = Depends(staff_caller)) -> Caller:
    """Admins only."""
    if c.role != "admin":
        raise HTTPException(403, "Only an admin can do that")
    return c


def enroll_caller(request: Request) -> Caller:
    """Someone who has just used a code, and may register a passkey and nothing else."""
    return _signed_in(request, "enroll")


def _new_session(request: Request, response: Response, ref: str | None, stage: str) -> Session:
    """End the session of this browser and start another, so that a token never lives through a sign-in."""
    st = request.app.state
    st.sessions.drop(request.cookies.get(COOKIE))
    s = Session(ref, "site", stage, timedelta(minutes=st.settings.idle_minutes), timedelta(hours=st.settings.max_hours))
    response.set_cookie(COOKIE, st.sessions.create(s), httponly=True, secure=True, samesite="strict", path="/", max_age=int(s.max_age.total_seconds()))
    return s


def _limit(request: Request, key: str) -> None:
    """At most ten tries in 15 minutes."""
    if not request.app.state.limiter.hit(key):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")


# ------------------------------------------------------------------- state
@router.get("/me")
def me(request: Request):
    """What the pages need to choose what to show."""
    s = request.app.state.sessions.get(request.cookies.get(COOKIE))
    who = _staff(request, s.account_id) if s and s.stage in ("full", "enroll") else None
    if not who:
        return {"stage": "anon", "portal": "site"}
    left = min(s.idle.total_seconds(), (s.created + s.max_age - now()).total_seconds())
    return {"stage": s.stage, "portal": "site", "csrf": s.csrf, "expires_in": int(left), "enrol": {"purpose": "first", "totp_allowed": False},
            "account": {"username": who["username"], "name": who["username"], "kind": "admin", "admin_role": who["role"], "may_setup": False,
                        "admin_kind": "personal", "every_site": False, "sites": None, "org": None}}


# ----------------------------------------------------------------- sign in
@router.post("/passkey/options")
def options(request: Request, response: Response):
    """A challenge for any passkey of this site. The browser shows which ones it has."""
    _limit(request, f"pk:{request.state.ip}")
    s = _new_session(request, response, None, "anon")
    o = generate_authentication_options(rp_id=request.app.state.settings.host, user_verification=UserVerificationRequirement.REQUIRED)
    s.challenge, s.challenge_kind = o.challenge, "auth"
    return {"options": options_to_json(o), "csrf": s.csrf}


class CredIn(BaseModel):
    """The answer from the browser. name is for registration."""
    credential: dict
    name: str = Field(default="Passkey", max_length=60)


def _challenge(request: Request, s: Session | None, kind: str) -> bytes:
    """The challenge of this session. It works once."""
    if not s or s.challenge_kind != kind or not s.challenge:
        raise HTTPException(400, "Start again")
    if not csrf_ok(s.csrf, request.headers.get("x-csrf-token")):
        raise HTTPException(403, "Missing or wrong CSRF token")
    c, s.challenge, s.challenge_kind = s.challenge, None, None
    return c


@router.post("/passkey/verify")
def verify(body: CredIn, request: Request, response: Response):
    """Check the answer and sign in. Every refusal says the same, and the log says why."""
    st = request.app.state
    challenge = _challenge(request, st.sessions.get(request.cookies.get(COOKIE)), "auth")

    def no(who: str, why: str):
        """Write it down and refuse."""
        note(request, who, "sign-in failed", why)
        raise HTTPException(401, "This passkey cannot sign in here")

    try:
        cred = base64url_to_bytes(body.credential.get("rawId", ""))
    except Exception:
        cred = b""
    with db(request) as c:
        k = c.execute("SELECT k.*, s.username FROM staff_passkey k LEFT JOIN staff_now s USING (staff_ref) WHERE credential_id = %s", (cred,)).fetchone()
    if not k:
        no("-", "unknown passkey")
    if not k["username"]:
        no("-", "the right to work here has ended, or the person is stopped at this site")
    try:
        # The counter is compared by the database, in one step with saving it
        v = verify_authentication_response(credential=body.credential, expected_challenge=challenge, expected_rp_id=st.settings.host,
                                           expected_origin=st.settings.origin, credential_public_key=k["public_key"],
                                           credential_current_sign_count=0, require_user_verification=True)
    except Exception:
        no(k["username"], "the passkey could not be verified")
    with db(request) as c:
        fresh = c.execute("SELECT use_passkey(%s, %s) AS ok", (cred, v.new_sign_count)).fetchone()["ok"]
    if not fresh:
        no(k["username"], "the counter of the passkey went backwards, which may mean a copy")
    s = _new_session(request, response, str(k["staff_ref"]), "full")
    s.method, s.verified_at = "passkey", now()
    note(request, k["username"], "signed in")
    return {"stage": "full"}


@router.post("/logout")
def logout(request: Request, response: Response):
    """End the session here and delete the cookie."""
    token = request.cookies.get(COOKIE)
    s = request.app.state.sessions.get(token)
    if s:
        if not csrf_ok(s.csrf, request.headers.get("x-csrf-token")):
            raise HTTPException(403, "Missing or wrong CSRF token")
        request.app.state.sessions.drop(token)
        who = _staff(request, s.account_id) if s.stage == "full" else None
        if who:
            note(request, who["username"], "signed out")
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}


# --------------------------------------------------------- the first passkey
class EnrolIn(BaseModel):
    """The code may be typed with dashes, spaces or lower case."""
    username: str = Field(min_length=1, max_length=100)
    code: str = Field(min_length=20, max_length=40, pattern=r"^[0-9A-Za-z\- ]+$")


@router.post("/enrol")
def enrol(body: EnrolIn, request: Request, response: Response):
    """Redeem a code. The session may register one passkey, and see nothing."""
    _limit(request, f"ip:{request.state.ip}")
    _limit(request, f"enrol:{body.username}")
    with db(request) as c:
        ref = c.execute("SELECT use_staff_code(%s, %s) AS ref", (body.username, code_hash(body.code))).fetchone()["ref"]
    if not ref:
        note(request, "-", "sign-in failed", "wrong or expired code")      # not the username: people type passwords there
        raise HTTPException(401, "Wrong username or code, or the code has expired. Ask an admin at the site for a new one.")
    return {"stage": "enroll", "csrf": _new_session(request, response, str(ref), "enroll").csrf}


@router.post("/passkey/register/options")
def register_options(request: Request, c: Caller = Depends(enroll_caller)):
    """A challenge to register a passkey for this host name."""
    o = generate_registration_options(rp_id=request.app.state.settings.host, rp_name=RP_NAME, user_name=c.username, user_id=c.ref.bytes,
                                      user_display_name=c.username, authenticator_selection=AuthenticatorSelectionCriteria(
                                          resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED))
    c.session.challenge, c.session.challenge_kind = o.challenge, "register"
    return {"options": options_to_json(o)}


@router.post("/passkey/register/verify")
def register_verify(body: CredIn, request: Request, response: Response, c: Caller = Depends(enroll_caller)):
    """Save the passkey instead of the older one, end every session of the person, and let them sign in with it."""
    st = request.app.state
    challenge = _challenge(request, c.session, "register")
    try:
        v = verify_registration_response(credential=body.credential, expected_challenge=challenge, expected_rp_id=st.settings.host,
                                         expected_origin=st.settings.origin, require_user_verification=True)
    except Exception:
        raise HTTPException(400, "The passkey could not be registered") from None
    with db(request) as con:
        con.execute("SELECT save_passkey(%s, %s, %s, %s, %s)",
                    (c.ref, v.credential_id, v.credential_public_key, v.sign_count, body.name.strip() or "Passkey"))
    st.sessions.drop_account(str(c.ref))
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True, "signed_out": True}
