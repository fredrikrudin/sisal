"""Sign-in with MFA.

Public site (customer and user): password + TOTP or passkey, or a passkey alone
(a passkey with user verification is two factors: the device, plus PIN or biometrics).

Admin site: a passkey with user verification, nothing else.

Registering a second factor (enrolment) is never possible with a password alone:
- The first factor, and a replacement for lost factors, needs a one-time enrolment code that an
  admin hands over after checking an ID document in person (or, for the very first admin, the
  setup script on the server). The code lets the holder register one factor and nothing else,
  then signs them out. A replacement removes every older factor and ends all sessions.
- Adding or removing a factor later needs a fresh proof (step-up) with an existing factor
  within the last 5 minutes, so a stolen session cannot add the thief's passkey.
- Every change is logged and shown to the account holder.

The emergency account (emergency.py) needs both security keys of a pair, one after the other. After the first key the session has the
stage 'mfa', which opens nothing.

Several people can be signed in in the same browser. "Switch user" locks the open session and shows the sign-in page, with those
who are signed in as a list. Someone in the list continues with their second factor, and someone new signs in as usual. Nobody
gets back in without a second factor, not even the person who just left.

In production the full admin session is opened in the database with open_admin_session(),
which itself refuses fewer than two factors.
"""
from __future__ import annotations

import base64
import secrets
from datetime import timedelta

import pyotp
import segno
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                      ResidentKeyRequirement, UserVerificationRequirement)

from .deps import Caller, current, enroll_or_full_caller, any_full_caller, fresh_or_enroll
from .repo import Account, Passkey, now
from .sessions import COOKIE, Session

router = APIRouter(prefix="/api/auth")
ph = PasswordHasher()               # argon2id with the library's current recommended cost
_DUMMY = ph.hash("not a real password")
FACTOR = {"know": 1, "have": 2, "are": 3}   # as in open_admin_session(p_factors)
KINDS = {"public": ("user", "customer"), "admin": ("admin",)}
GENERIC = "Wrong username or password"


# ------------------------------------------------------------------ helpers
def _st(request: Request):
    """The shared app state."""
    return request.app.state


def _cookie(response: Response, token: str, s: Session) -> None:
    """Set the session cookie. __Host- requires Secure, path / and no domain."""
    # Always Secure: browsers also treat http://localhost as secure, so development works too.
    response.set_cookie(COOKIE, token, httponly=True, secure=True, samesite="strict", path="/",
                        max_age=int(s.max_age.total_seconds()))


def _limits(st, portal: str, kind: str | None = None) -> tuple[timedelta, timedelta]:
    """Idle and absolute time limits, from the security policy. Emergency accounts get a shorter absolute limit."""
    p = st.repo.policy
    if portal == "admin":
        hours = st.settings.emergency_max_hours if kind == "emergency" else p["admin_max"]
        return timedelta(minutes=p["admin_idle"]), timedelta(hours=hours)
    return timedelta(minutes=p["user_idle"]), timedelta(hours=p["user_max"])


def new_session(request: Request, response: Response, account: Account | None, stage: str) -> tuple[str, Session]:
    """Drop any earlier session and start a new one at this stage. Returns the token and the session."""
    st = _st(request)
    old, was = current(request)
    idle, max_age = _limits(st, request.state.portal, account.admin_kind if account else None)
    s = Session(account.id if account else None, request.state.portal, stage, idle, max_age)
    s.group = was.group if was else None        # others who are signed in in this browser still are
    token = st.sessions.create(s)
    st.sessions.drop(old)                       # never reuse a token across a change of privilege
    _cookie(response, token, s)
    return token, s


def _step_up(request: Request, response: Response, token: str, s: Session, stage: str) -> None:
    """Move the session to a new stage, with a new token."""
    st = _st(request)
    s.stage = stage
    new = st.sessions.rotate(token)
    _cookie(response, new, s)


def _end(st, s: Session) -> None:
    """End a session, also in the database, and log it if the person was signed in."""
    acc = st.repo.accounts.get(s.account_id)
    if s.db_admin_token and st.db is not None:
        try:
            st.db.end_admin_session(acc.actor_id, s.db_admin_token)
        except Exception:
            pass
    if s.stage == "full":
        st.repo.log(acc.username, "signed out", s.portal, category="signin")
    st.sessions.end(s)


def _leave(request: Request, response: Response) -> None:
    """The open session has ended or is about to. If others are signed in in this browser, the sign-in page keeps the list of
    them. Otherwise the cookie goes. The caller ends the session itself after this."""
    _, s = current(request)
    if s and _st(request).sessions.parked(s.group):
        new_session(request, response, None, "anon")
    else:
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def _origin(request: Request) -> str:
    """The origin WebAuthn answers must come from."""
    st = _st(request)
    return st.settings.origin(request.headers["host"].split(":")[0])


def _start_again(s: Session) -> None:
    """Forget who was signing in. The session itself stays, since others may be signed in in the same browser."""
    s.account_id, s.stage, s.factors, s.method, s.reason, s.first_key = None, "anon", set(), None, None, None


def _complete(request: Request, response: Response, token: str, s: Session, acc: Account, method: str, where: str = "",
              keys: list[bytes] | None = None) -> dict:
    """MFA done. where is for the log, and keys are the two of an emergency sign-in. Admins get their database session here."""
    st = _st(request)
    s.method = method
    if s.portal == "admin" and method != "passkey":
        _start_again(s)
        raise HTTPException(403, "Admins sign in with a passkey")
    if s.portal == "admin" and st.db is not None:
        try:
            if acc.admin_kind == "emergency":
                s.db_admin_token = st.db.open_emergency_session(acc.actor_id, acc.id, keys, s.reason)
            else:
                s.db_admin_token = st.db.open_admin_session(acc.actor_id, acc.id, "passkey",
                                                            sorted(FACTOR[f] for f in s.factors), s.reason)
        except Exception:
            _start_again(s)
            raise HTTPException(403, "The database refused the admin session")
    _step_up(request, response, token, s, "full")
    s.verified_at = now()
    for other in st.sessions.parked(s.group):
        if other.account_id == acc.id:          # signed in from the start again instead of choosing the name in the list
            _end(st, other)
    if not (method == "passkey" and _locked(acc)):       # a passkey does not give someone who guesses the password new tries
        acc.failed, acc.locked_until = 0, None
    st.repo.log(acc.username, "signed in", f"{s.portal} via {method}" + (f", {where}" if where else "") + (f", emergency: {s.reason}" if acc.admin_kind == "emergency" else ""),
                category="signin")
    return {"stage": "full"}


def _refused(st, acc: Account | None, why: str) -> None:
    """Log a sign-in that did not work. An unknown username is never written down: people sometimes type their password
    in that field."""
    st.repo.log(acc.username if acc else "unknown account", "sign-in failed", why, category="signin", result="failed")


def _fail(st, acc: Account | None, why: str) -> None:
    """Log and count a failed attempt. Five in a row lock the account for 15 minutes."""
    _refused(st, acc, why)
    if acc:
        acc.failed += 1
        if acc.failed >= 5:
            acc.locked_until = now() + timedelta(minutes=15)
            st.repo.log(acc.username, "locked", "too many failed sign-ins", category="signin", result="denied")


def _usable(acc: Account | None, portal: str, passkey: bool = False) -> bool:
    """May this account sign in on this host now? Active, right kind, not locked, and an admin right that has not ended.

    The lock is there to stop guessing. A passkey cannot be guessed, so it works although the account is locked. Otherwise anyone
    who knows a username could keep its owner out with wrong passwords."""
    return bool(acc and acc.in_use and acc.kind in KINDS[portal] and (passkey or not _locked(acc)))


def _locked(acc: Account) -> bool:
    """Have there been too many wrong passwords or app codes?"""
    return bool(acc.locked_until and acc.locked_until > now())


def check_csrf(s: Session, request: Request) -> None:
    """For endpoints that do not go through a *_caller, because the person is not fully signed in yet."""
    from .security import csrf_ok
    if not csrf_ok(s.csrf, request.headers.get("x-csrf-token")):
        raise HTTPException(403, "Missing or wrong CSRF token")


# ------------------------------------------------------------------- state
@router.get("/me")
def me(request: Request):
    """What the browser needs to choose a page: the stage, the CSRF token and, when signed in, the account, its
    sign-in methods and its latest changes. The frontend asks for this on every page change."""
    st = _st(request)
    _, s = current(request)
    quick = request.state.portal == "admin" and bool(st.repo.quick_screen_of(request.cookies.get("__Host-sisal-screen")))
    if not s:
        return {"stage": "anon", "portal": request.state.portal, **({"quick": True} if quick else {})}
    others = st.sessions.parked(s.group)
    acc = st.repo.accounts.get(s.account_id) if s.account_id else None
    out = {"stage": s.stage, "portal": s.portal, "csrf": s.csrf, "others_count": len(others)}
    if s.stage == "anon":
        out["quick"] = quick                    # this computer shows the quick login screen
        out["others"] = [{"ref": o.ref, "username": a.username, "name": st.repo.name(a.person_id), "methods": _methods(st, a, o.portal)}
                         for o in others if (a := st.repo.accounts.get(o.account_id))]
    if acc and s.stage in ("full", "enroll"):
        out["account"] = {"username": acc.username, "kind": acc.kind, "name": st.repo.name(acc.person_id),
                          "may_setup": acc.may_setup and acc.admin_role == "admin", "admin_kind": acc.admin_kind,
                          "admin_role": acc.admin_role if acc.kind == "admin" else None, "every_site": acc.kind == "admin" and st.repo.everywhere(acc),
                          "sites": st.repo.site_names(acc) if acc.kind == "admin" else None,
                          "org": st.repo.orgs[acc.org_id].name if acc.org_id else None}
        if acc.kind == "admin":
            out["tampered"] = st.guard.alarm            # the latest check of pages and code; every admin gets the warning
        out["mfa"] = {"totp": bool(acc.totp_enc), "password": bool(acc.password_hash),
                      "passkeys": [{"id": bytes_to_base64url(p.credential_id), "name": p.name,
                                    "created_at": p.created_at.isoformat(),
                                    "last_used": p.last_used.isoformat() if p.last_used else None}
                                   for p in acc.passkeys]}
        out["mfa"]["fresh"] = s.stage == "enroll" or s.fresh()
        out["mfa"]["history"] = [{"at": e["at"].isoformat(), "what": e["what"], "by": e["by"]}
                                 for e in reversed(st.repo.factor_events) if e["account_id"] == acc.id][:10]
        out["notice_due"] = s.stage == "full" and st.repo.notice(acc)["due"]
        out["emergency_due"] = s.stage == "full" and st.repo.emergency_due(acc)
        if s.stage == "enroll":
            e = next(e for e in st.repo.enrolments if e.id == s.enrolment_id)
            out["enrol"] = {"purpose": e.purpose, "totp_allowed": acc.kind != "admin"}
        out["expires_in"] = int(min(s.idle.total_seconds(), (s.created + s.max_age - now()).total_seconds()))
    elif acc and s.stage == "mfa":
        out |= {k: v for k, v in me_after(request, s, acc).items() if k in ("methods", "second_key")}
    return out


# ---------------------------------------------------------------- password
class LoginIn(BaseModel):
    """reason is needed for emergency accounts only."""
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=200)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    """First step with a password. It never signs anyone in by itself: the session gets the stage 'mfa'.

    An unknown user, a wrong password and an account for the other site all get the same answer.
    """
    st, portal = _st(request), request.state.portal
    if not st.limiter.hit(f"ip:{request.state.ip}") or not st.limiter.hit(f"user:{body.username.lower()}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")
    acc = st.repo.account_by_username(body.username)
    try:
        ph.verify(acc.password_hash if acc and acc.password_hash else _DUMMY, body.password)  # same time either way
        ok = bool(acc and acc.password_hash)
    except (VerifyMismatchError, InvalidHashError):
        ok = False
    if not ok:
        _fail(st, acc, "wrong password")
        raise HTTPException(401, GENERIC)
    if not _usable(acc, portal):
        _refused(st, acc, "right password, but the account is locked, closed or for the other site")
        raise HTTPException(401, GENERIC)
    if not acc.has_mfa:
        _refused(st, acc, "right password, but no second factor yet")
        raise HTTPException(403, "This account has no second factor yet. Use the enrolment code you got at the service desk.")
    if acc.admin_kind == "emergency" and len((body.reason or "").strip()) < 10:
        raise HTTPException(400, "Emergency accounts must state a reason of at least 10 characters")
    if portal == "admin" and acc.passkeys:
        raise HTTPException(400, "Admins sign in with their passkey")
    _, s = new_session(request, response, acc, "mfa")
    s.factors, s.reason = {"know"}, body.reason
    return me_after(request, s, acc)


def me_after(request: Request, s: Session, acc: Account) -> dict:
    """The answer after the password: which second factors this account can use now."""
    return {"stage": "mfa", "csrf": s.csrf, "methods": _methods(_st(request), acc, s.portal), "second_key": bool(s.first_key)}


def _methods(st, acc: Account, portal: str) -> dict:
    """The second factors that this account can use on this site."""
    return {"totp": bool(acc.totp_enc) and portal == "public" and st.repo.policy["totp_allowed_for_users"],
            "passkey": bool(acc.passkeys)}


# --------------------------------------------------------------- enrolment
class EnrolIn(BaseModel):
    """The code may be typed with dashes, spaces or lower case."""
    username: str = Field(min_length=1, max_length=100)
    code: str = Field(min_length=20, max_length=40, pattern=r"^[0-9A-Za-z\- ]+$")


@router.post("/enrol")
def enrol(body: EnrolIn, request: Request, response: Response):
    """Redeem a one-time enrolment code. The session may only register one second factor."""
    st, portal = _st(request), request.state.portal
    if not st.limiter.hit(f"ip:{request.state.ip}") or not st.limiter.hit(f"enrol:{body.username.lower()}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")
    acc = st.repo.account_by_username(body.username)
    if not _usable(acc, portal) or st.repo.people[acc.person_id].blocked:
        acc = None
    e = st.repo.redeem_enrolment(acc, body.code)
    if not e:
        _refused(st, acc, "wrong or expired enrolment code")
        raise HTTPException(401, "Wrong username or code, or the code has expired. Ask the service desk for a new one.")
    _, s = new_session(request, response, acc, "enroll")
    s.enrolment_id = e.id
    return {"stage": "enroll", "csrf": s.csrf}


def _finish_enrol(request: Request, response: Response, c: Caller, keep: bytes | None, what: str) -> dict:
    """End an enrolment: log it, remove older methods if it was a replacement, and sign out.

    keep is the credential ID of the new passkey, or None when an app was added.
    """
    st = _st(request)
    e = next(e for e in st.repo.enrolments if e.id == c.session.enrolment_id)
    st.repo.factor_event(c.account, what + " (enrolment code, ID checked by " + e.issued_by + ")")
    st.repo.finish_enrolment(c.account, e, keep)
    _leave(request, response)               # sign in again with the new factor
    st.sessions.drop(c.token)
    if e.purpose == "recovery":
        st.sessions.drop_account(c.account.id)
    return {"ok": True, "signed_out": True}


# -------------------------------------------------------------------- TOTP
class CodeIn(BaseModel):
    """Six digits from an authenticator app."""
    code: str = Field(pattern=r"^\d{6}$")


def _totp(st, acc: Account) -> pyotp.TOTP:
    """The account's TOTP generator, from its encrypted secret."""
    secret = st.keys.active.decrypt_str(acc.totp_enc, f"account.totp_enc:{acc.ref}")
    return pyotp.TOTP(secret)


def _check_code(st, acc: Account, code: str, secret: str | None = None) -> bool:
    """Check a TOTP code, allowing 30 seconds of clock difference each way. secret is given while the app is being
    set up."""
    totp = pyotp.TOTP(secret) if secret else _totp(st, acc)
    t = now().timestamp()
    for step in (-1, 0, 1):
        counter = int(t // 30) + step
        if secrets.compare_digest(totp.at(counter * 30), code):
            if counter <= st.totp_used.get(acc.id, -1):
                return False                    # each code works once
            st.totp_used[acc.id] = counter
            return True
    return False


@router.post("/totp")
def totp_verify(body: CodeIn, request: Request, response: Response):
    """Second step with an authenticator app, after the password."""
    st = _st(request)
    token, s = current(request)
    if not s or s.stage != "mfa":
        raise HTTPException(401, "Sign in with your password first")
    check_csrf(s, request)
    acc = st.repo.accounts[s.account_id]
    if not st.limiter.hit(f"totp:{acc.id}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")
    if not acc.totp_enc or (s.portal == "public" and not st.repo.policy["totp_allowed_for_users"]):
        raise HTTPException(400, "Use your passkey")
    if not _usable(acc, s.portal):            # locked by wrong codes, or closed since the password
        _refused(st, acc, "app code, but the account is locked or closed")
        raise HTTPException(401, "This account cannot sign in now. Wait 15 minutes, or ask the service desk")
    if not _check_code(st, acc, body.code):
        _fail(st, acc, "wrong app code")
        raise HTTPException(401, "Wrong code")
    s.factors.add("have")
    return _complete(request, response, token, s, acc, "totp")


@router.post("/reauth/totp")
def reauth_totp(body: CodeIn, request: Request, c: Caller = Depends(any_full_caller)):
    """Step-up before a change to the second factors."""
    st = _st(request)
    if not st.limiter.hit(f"totp:{c.account.id}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")
    if not c.account.totp_enc or c.account.kind == "admin":
        raise HTTPException(400, "Use your passkey")
    if not _check_code(st, c.account, body.code):
        _fail(st, c.account, "wrong app code when confirming who it is")
        raise HTTPException(401, "Wrong code")
    c.session.verified_at = now()
    return {"ok": True}


@router.post("/totp/setup")
def totp_setup(request: Request, c: Caller = Depends(fresh_or_enroll)):
    """Start adding an authenticator app: a new secret and its QR code. Nothing is saved until totp_confirm()."""
    st = _st(request)
    if c.account.kind == "admin":
        raise HTTPException(400, "Admins use passkeys")
    secret = pyotp.random_base32()
    c.session.challenge, c.session.challenge_kind = secret.encode(), "totp-setup"
    uri = pyotp.TOTP(secret).provisioning_uri(name=c.account.username, issuer_name="SISAL")
    qr = segno.make(uri, error="m")
    svg = qr.svg_data_uri(scale=5, border=2)
    return {"secret": secret, "qr": svg}


@router.post("/totp/confirm")
def totp_confirm(body: CodeIn, request: Request, response: Response, c: Caller = Depends(fresh_or_enroll)):
    """Save the app once the person has shown a correct code from it."""
    st, s = _st(request), c.session
    if s.challenge_kind != "totp-setup" or not s.challenge:
        raise HTTPException(400, "Start the setup again")
    secret = s.challenge.decode()
    if not _check_code(st, c.account, body.code, secret):
        raise HTTPException(400, "Wrong code. Check the time on your phone and try again.")
    if c.account.kind == "admin":
        raise HTTPException(400, "Admins use passkeys")
    c.account.totp_enc = st.keys.active.encrypt(secret, f"account.totp_enc:{c.account.ref}")
    s.challenge = s.challenge_kind = None
    if s.stage == "enroll":
        return _finish_enrol(request, response, c, None, "authenticator app added")
    st.repo.factor_event(c.account, "authenticator app added")
    return {"ok": True}


@router.post("/totp/remove")
def totp_remove(request: Request, c: Caller = Depends(fresh_or_enroll)):
    """Remove the app. Refused if it is the only second factor. Signs the account out everywhere else."""
    if c.session.stage != "full":
        raise HTTPException(403, "Not allowed")
    if not c.account.passkeys:
        raise HTTPException(400, "Add a passkey before you remove your only second factor")
    c.account.totp_enc = None
    st = _st(request)
    st.repo.factor_event(c.account, "authenticator app removed")
    st.sessions.drop_others(c.account.id, c.token)
    return {"ok": True}


# ----------------------------------------------------------------- passkeys
def rp(request: Request) -> tuple[str, str]:
    """Each site is its own relying party, so an admin passkey only ever works on the admin host, and on the host for phones, which
    is a name under it. The origin is the host that was asked, so an answer made on one of them does not count on the other."""
    st = _st(request)
    host = st.settings.public_host if request.state.portal == "public" else st.settings.admin_host
    return host, _origin(request)


@router.post("/passkey/options")
def passkey_options(request: Request, response: Response):
    """Sign-in options. After a password: only this account's keys. Before: passwordless."""
    st = _st(request)
    if not st.limiter.hit(f"pk:{request.state.ip}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")
    token, s = current(request)
    allow, kind = None, "auth"
    if s and s.stage in ("mfa", "full"):          # full: step-up before a change to the factors
        check_csrf(s, request)
        acc = st.repo.accounts[s.account_id]
        allow = [PublicKeyCredentialDescriptor(id=p.credential_id) for p in acc.passkeys]
        if s.first_key:                           # the emergency account: only the other key of the same pair
            allow = [PublicKeyCredentialDescriptor(id=k) for k in [st.repo.emergency_partner(acc, s.first_key)] if k]
            if not allow:
                raise HTTPException(401, "The key pair has been removed")
        kind = "auth" if s.stage == "mfa" else "reauth"
    else:
        token, s = new_session(request, response, None, "anon")
    rp_id, _ = rp(request)
    opts = generate_authentication_options(rp_id=rp_id, allow_credentials=allow,
                                           user_verification=UserVerificationRequirement.REQUIRED)
    s.challenge, s.challenge_kind = opts.challenge, kind
    return {"options": options_to_json(opts), "csrf": s.csrf}


class CredIn(BaseModel):
    """The answer from the browser. name is for registration and reason for emergency accounts."""
    credential: dict
    name: str | None = Field(default=None, max_length=60)
    reason: str | None = Field(default=None, max_length=200)


def proven_by_passkey(request: Request, s, credential: dict, account_id: int | None) -> Account:
    """Check the answer to the challenge in s, a session or a quick login code, and return the account it belongs to. With account_id
    it must be that one. The caller has checked the CSRF token, if there is a session.

    The challenge works once. A signature counter that does not go up may mean a copied key, so it is refused.
    """
    st = _st(request)
    if not s.challenge:
        raise HTTPException(400, "Start the sign-in again")
    challenge, s.challenge, s.challenge_kind = s.challenge, None, None     # one try per challenge
    try:
        found = st.repo.account_by_credential(base64url_to_bytes(credential.get("rawId", "")))
    except Exception:
        found = None
    if not found:
        _refused(st, None, "unknown passkey")
        raise HTTPException(401, "Unknown passkey")
    acc, pk = found
    if account_id is not None and account_id != acc.id:
        _refused(st, acc, "passkey of another account than the one signing in")
        raise HTTPException(401, "That passkey belongs to another account")
    if not _usable(acc, s.portal, passkey=True):
        _refused(st, acc, "passkey, but the account is closed or for the other site")
        raise HTTPException(401, "This account cannot sign in here")
    rp_id, origin = rp(request)
    try:
        v = verify_authentication_response(credential=credential, expected_challenge=challenge,
                                           expected_rp_id=rp_id, expected_origin=origin,
                                           credential_public_key=pk.public_key,
                                           credential_current_sign_count=pk.sign_count,
                                           require_user_verification=True)
    except Exception:
        _refused(st, acc, "passkey could not be verified")       # not counted: it is no guess
        raise HTTPException(401, "The passkey could not be verified")
    if pk.sign_count and v.new_sign_count <= pk.sign_count:
        st.repo.log(acc.username, "passkey counter went backwards", "possible clone; refused", category="signin", result="denied")
        raise HTTPException(401, "The passkey could not be verified")
    pk.sign_count, pk.last_used = v.new_sign_count, now()
    return acc


@router.post("/passkey/verify")
def passkey_verify(body: CredIn, request: Request, response: Response):
    """Finish a passkey sign-in, or a step-up when the person was already signed in."""
    st = _st(request)
    token, s = current(request)
    if not s or s.challenge_kind not in ("auth", "reauth"):
        raise HTTPException(400, "Start the sign-in again")
    check_csrf(s, request)
    reauth = s.challenge_kind == "reauth"
    acc = proven_by_passkey(request, s, body.credential, s.account_id)
    if reauth:
        if s.account_id != acc.id:
            raise HTTPException(401, "That passkey belongs to another account")
        s.verified_at = now()
        return {"ok": True, "stage": s.stage}
    if acc.admin_kind == "emergency":
        return _emergency_key(request, response, token, s, acc, body)
    if s.account_id is None:              # passwordless
        _belongs_to(st, s, acc)
    s.factors |= {"have", "are"}          # device + user verification (PIN or biometrics)
    return _complete(request, response, token, s, acc, "passkey")


FIRST_KEY_MINUTES = 10                    # time to fetch the other person with the second key


def _emergency_key(request: Request, response: Response, token: str, s: Session, acc: Account, body: CredIn) -> dict:
    """One key of the emergency account is right. The first one only leads on to the second, which must be the other key of the same
    pair. The reason is given with the first."""
    st, used = _st(request), base64url_to_bytes(body.credential["rawId"])
    partner = st.repo.emergency_partner(acc, used)
    if st.repo.people[acc.person_id].blocked:
        _refused(st, acc, "emergency key, but the responsible person is blocked")
        _start_again(s)
        raise HTTPException(401, "This account cannot sign in: its responsible person is blocked")
    if s.first_key is None:
        if len((body.reason or "").strip()) < 10:
            raise HTTPException(400, "Emergency accounts must state a reason of at least 10 characters")
        if not partner:
            _refused(st, acc, "emergency key without its pair")
            raise HTTPException(401, "This key has no pair in use")
        _belongs_to(st, s, acc)
        s.reason, s.first_key, s.verified_at = body.reason.strip(), used, now()
        _step_up(request, response, token, s, "mfa")
        st.repo.log(acc.username, "first emergency key accepted", s.reason, category="signin")
        return {"stage": "mfa"}
    if partner != s.first_key or not s.fresh(FIRST_KEY_MINUTES):
        _refused(st, acc, "the second emergency key is not the other key of the pair, or came too late")
        _start_again(s)
        raise HTTPException(401, "Both keys of the same pair are needed within 10 minutes. Start again with the first one")
    s.first_key = None
    s.factors |= {"have", "are"}
    out = _complete(request, response, token, s, acc, "passkey", "both keys of a pair", [partner, used])
    st.repo.emergency_used(acc, s.reason)
    return out


def sign_in_with_passkey(request: Request, response: Response, token: str, s: Session, acc: Account, where: str) -> dict:
    """Sign in somebody whose passkey was checked on their phone, for the quick login screen. If they are already signed in in this
    browser, their locked session goes on."""
    st = _st(request)
    parked = next((p for p in st.sessions.parked(s.group) if p.account_id == acc.id), None)
    if parked:
        return _resume(request, response, token, parked, acc, "passkey", where)
    _belongs_to(st, s, acc)
    s.factors |= {"have", "are"}
    return _complete(request, response, token, s, acc, "passkey", where)


def _belongs_to(st, s: Session, acc: Account) -> None:
    """The session of a browser where nobody was signed in becomes this account's. _complete() gives it a new token."""
    s.account_id, s.created = acc.id, now()
    s.idle, s.max_age = _limits(st, s.portal, acc.admin_kind)


@router.post("/passkey/register/options")
def register_options(request: Request, c: Caller = Depends(fresh_or_enroll)):
    """Start registering a passkey. Needs an enrolment session or a recent proof."""
    rp_id, _ = rp(request)
    st = _st(request)
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=st.settings.rp_name, user_name=c.account.username,
        user_id=c.account.ref.encode(), user_display_name=st.repo.name(c.account.person_id),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=p.credential_id) for p in c.account.passkeys],
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED))
    c.session.challenge, c.session.challenge_kind = opts.challenge, "register"
    return {"options": options_to_json(opts)}


@router.post("/passkey/register/verify")
def register_verify(body: CredIn, request: Request, response: Response, c: Caller = Depends(fresh_or_enroll)):
    """Save the new passkey. In an enrolment session this also ends the session."""
    st, s = _st(request), c.session
    if s.challenge_kind != "register" or not s.challenge:
        raise HTTPException(400, "Start again")
    challenge, s.challenge, s.challenge_kind = s.challenge, None, None
    rp_id, origin = rp(request)
    try:
        v = verify_registration_response(credential=body.credential, expected_challenge=challenge,
                                         expected_rp_id=rp_id, expected_origin=origin,
                                         require_user_verification=True)
    except Exception:
        raise HTTPException(400, "The passkey could not be registered")
    if st.repo.account_by_credential(v.credential_id):
        raise HTTPException(400, "That passkey is already registered")
    name = (body.name or "Passkey").strip()[:60] or "Passkey"
    c.account.passkeys.append(Passkey(v.credential_id, v.credential_public_key, v.sign_count, name))
    if s.stage == "enroll":
        return _finish_enrol(request, response, c, v.credential_id, f"passkey added: {name}")
    st.repo.factor_event(c.account, f"passkey added: {name}")
    return {"ok": True}


class IdIn(BaseModel):
    """The credential ID, base64url."""
    id: str = Field(max_length=400)


@router.post("/passkey/remove")
def passkey_remove(body: IdIn, request: Request, c: Caller = Depends(fresh_or_enroll)):
    """Remove a passkey. The last second factor cannot be removed. Signs the account out everywhere else."""
    if c.session.stage != "full":
        raise HTTPException(403, "Not allowed")
    keep = [p for p in c.account.passkeys if bytes_to_base64url(p.credential_id) != body.id]
    if len(keep) == len(c.account.passkeys):
        raise HTTPException(404, "No such passkey")
    if not keep and (c.account.kind == "admin" or not c.account.totp_enc):
        raise HTTPException(400, "You cannot remove your last second factor")
    gone = next(p.name for p in c.account.passkeys if bytes_to_base64url(p.credential_id) == body.id)
    c.account.passkeys = keep
    st = _st(request)
    st.repo.factor_event(c.account, f"passkey removed: {gone}")
    st.sessions.drop_others(c.account.id, c.token)
    return {"ok": True}


# ------------------------------------------------------------------ logout
@router.post("/logout")
def logout(request: Request, response: Response):
    """Sign out the person who uses the browser now. Others who are signed in in it stay locked in the list."""
    st = _st(request)
    _, s = current(request)
    if s:
        check_csrf(s, request)
    _leave(request, response)
    if s:
        _end(st, s)
    return {"ok": True}


# ------------------------------------------------------------------ several users in one browser
@router.post("/switch")
def switch(request: Request, response: Response, c: Caller = Depends(any_full_caller)):
    """Lock my session and show the sign-in page, so that somebody else can use the browser. I stay signed in."""
    st = _st(request)
    if c.account.admin_kind == "emergency":      # one key would be enough to come back
        raise HTTPException(400, "The emergency account cannot be left signed in. Sign out instead")
    idle, max_age = _limits(st, c.session.portal)
    s = Session(None, c.session.portal, "anon", idle, max_age)
    token = st.sessions.park(c.token, s)
    if not token:
        raise HTTPException(401, "Sign in first")
    _cookie(response, token, s)
    st.repo.log(c.account.username, "session locked", f"{s.portal}, to switch user", category="signin")
    return {"ok": True}


class ResumeIn(BaseModel):
    """ref is the person chosen in the list, from /me."""
    ref: str = Field(min_length=1, max_length=40)


class ResumeCodeIn(ResumeIn, CodeIn):
    """With the code from that person's app."""


def _chosen(request: Request, ref: str) -> tuple[str, Session, Session, Account]:
    """The open session and its token, and the locked session with its account. Only from the sign-in page of the same browser."""
    st = _st(request)
    token, s = current(request)
    if not s or s.stage != "anon":
        raise HTTPException(401, "Sign in first")
    check_csrf(s, request)
    parked = next((p for p in st.sessions.parked(s.group) if p.ref == ref), None)
    if not parked:
        raise HTTPException(410, "That session has ended. Sign in again")
    return token, s, parked, st.repo.accounts[parked.account_id]


def _resume(request: Request, response: Response, token: str, parked: Session, acc: Account, method: str, where: str = "") -> dict:
    """The second factor was right: this person now uses the browser."""
    st = _st(request)
    new = st.sessions.resume(token, parked)
    if not new:
        raise HTTPException(410, "That session has ended. Sign in again")
    parked.verified_at = now()
    _cookie(response, new, parked)
    st.repo.log(acc.username, "session unlocked", f"{parked.portal} via {method}, switched user" + (f", {where}" if where else ""), category="signin")
    return {"stage": "full"}


@router.post("/resume/totp")
def resume_totp(body: ResumeCodeIn, request: Request, response: Response):
    """Continue as a person in the list, with a code from their app."""
    st = _st(request)
    token, _, parked, acc = _chosen(request, body.ref)
    if not st.limiter.hit(f"totp:{acc.id}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")
    if not _methods(st, acc, parked.portal)["totp"]:
        raise HTTPException(400, "Use your passkey")
    if not _usable(acc, parked.portal):
        _refused(st, acc, "app code when switching user, but the account is locked or closed")
        raise HTTPException(401, "This account cannot sign in now. Wait 15 minutes, or ask the service desk")
    if not _check_code(st, acc, body.code):
        _fail(st, acc, "wrong app code when switching user")
        raise HTTPException(401, "Wrong code")
    acc.failed = 0
    return _resume(request, response, token, parked, acc, "totp")


@router.post("/resume/options")
def resume_options(body: ResumeIn, request: Request):
    """Continue as a person in the list, with one of their passkeys. No other passkey is accepted."""
    st = _st(request)
    if not st.scan_limiter.hit(f"resume:{request.state.ip}"):      # wider than for a sign-in: people at a desk switch often
        raise HTTPException(429, "Too many attempts. Wait a minute.")
    _, s, _, acc = _chosen(request, body.ref)
    if not acc.passkeys:
        raise HTTPException(400, "This account has no passkey")
    opts = generate_authentication_options(rp_id=rp(request)[0], user_verification=UserVerificationRequirement.REQUIRED,
                                           allow_credentials=[PublicKeyCredentialDescriptor(id=p.credential_id) for p in acc.passkeys])
    s.challenge, s.challenge_kind, s.resuming = opts.challenge, "resume", body.ref
    return {"options": options_to_json(opts)}


@router.post("/resume/verify")
def resume_verify(body: CredIn, request: Request, response: Response):
    """Finish what resume_options() started."""
    _, s = current(request)
    if not s or s.challenge_kind != "resume" or not s.resuming:
        raise HTTPException(400, "Start the sign-in again")
    token, s, parked, acc = _chosen(request, s.resuming)      # also checks the CSRF token
    proven_by_passkey(request, s, body.credential, acc.id)
    return _resume(request, response, token, parked, acc, "passkey")


@router.post("/logout-all")
def logout_all(request: Request, response: Response):
    """Sign out everybody in this browser. Needs no second factor: ending a session gives nobody anything."""
    st = _st(request)
    _, s = current(request)
    if s:
        check_csrf(s, request)
        for other in [*st.sessions.parked(s.group), s]:
            _end(st, other)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}


# ------------------------------------------------------------------ change password
class PasswordIn(BaseModel):
    """The current password as well, so a borrowed screen is not enough. The rules are checked in change_password()."""
    current: str = Field(min_length=1, max_length=200)
    new: str = Field(min_length=1, max_length=200)


@router.post("/password")
def change_password(body: PasswordIn, request: Request, c: Caller = Depends(fresh_or_enroll)):
    """Change my own password. Needs the current one and a factor proven in the last 5 minutes. Signs me out everywhere else.
    Wrong tries count towards the lock, as at sign-in."""
    st, acc = _st(request), c.account
    if c.session.stage != "full":
        raise HTTPException(403, "Sign in first")
    if not acc.password_hash:
        raise HTTPException(400, "This account has no password. It signs in with a passkey")
    if not _usable(acc, c.session.portal):
        raise HTTPException(403, "Too many wrong tries. Wait 15 minutes")
    try:
        ph.verify(acc.password_hash, body.current)
    except (VerifyMismatchError, InvalidHashError):
        _fail(st, acc, "wrong current password when changing it")
        raise HTTPException(400, "The current password is wrong")
    if len(body.new) < 12:
        raise HTTPException(400, "Use at least 12 characters. A few unrelated words are easy to remember")
    if acc.username.lower() in body.new.lower() or len(set(body.new)) < 5:
        raise HTTPException(400, "The password is too easy to guess")
    if body.new == body.current:
        raise HTTPException(400, "Choose a password you do not use now")
    acc.password_hash, acc.failed = ph.hash(body.new), 0
    st.sessions.drop_others(acc.id, c.token)
    st.repo.factor_event(acc, "password changed")
    return {"ok": True}


# ------------------------------------------------------------------ notice at the first sign-in, and what I have agreed to
@router.get("/agreements")
def agreements(request: Request, c: Caller = Depends(any_full_caller)):
    """What I have confirmed and consented to, with dates."""
    return _st(request).repo.agreements(c.account)


@router.get("/notice")
def notice(request: Request, c: Caller = Depends(any_full_caller)):
    """The notice, and when I confirmed it."""
    return _st(request).repo.notice(c.account)


class NoticeIn(BaseModel):
    """The version that was shown, so nobody confirms a text they have not seen."""
    version: str = Field(max_length=40)
    lang: str = Field(pattern="^(sv|en)$")


@router.post("/notice")
def read_notice(body: NoticeIn, request: Request, c: Caller = Depends(any_full_caller)):
    """I have read the notice."""
    try:
        _st(request).repo.read_notice(c.account, body.version, body.lang)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}
