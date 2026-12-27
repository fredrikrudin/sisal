"""API keys, from both sides. The rules are in ../api_keys.py.

    router   /api/keys/…               public host: whoever is invited signs up, and looks after their own keys
    setup    /api/settings/api-keys/…  admin host: every key, invitation and holder

Holders are not SISAL users. They have a cookie and a session store of their own (app.state.key_sessions), so a holder's session can
never open anything else, and somebody who is signed in to SISAL in the same browser stays signed in. What needs no session is under
/api/keys/open/, which nginx limits as a sign-in."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json, verify_authentication_response,
                      verify_registration_response)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import AuthenticatorSelectionCriteria, ResidentKeyRequirement, UserVerificationRequirement

from ..api_keys import MAX_DAYS, OVERLAP_HOURS, SCOPES, KeyHolder
from ..auth import rp
from ..deps import Caller, settings_caller
from ..mailer import send_key_invite
from ..repo import Passkey, now
from ..seclog import origin
from ..security import UNSAFE, csrf_ok
from ..sessions import Session
from .settings import _run

router = APIRouter(prefix="/api/keys", tags=["api keys"])
setup = APIRouter(prefix="/api/settings/api-keys", tags=["api keys"])
COOKIE = "__Host-sisal-keys"


# ------------------------------------------------------------------ the holder's session
@dataclass
class HolderCaller:
    """Who makes this request."""
    session: Session
    holder: KeyHolder
    token: str


def holder_caller(request: Request) -> HolderCaller:
    """A holder who has signed in with their passkey. Raises 401 when the page should ask for it, and 403 without the CSRF token."""
    st, token = request.app.state, request.cookies.get(COOKIE)
    s = st.key_sessions.get(token)
    h = st.repo.holder(s.account_id) if s and s.stage == "full" else None
    if not h:
        raise HTTPException(401, "Sign in first")
    if request.method in UNSAFE and not csrf_ok(s.csrf, request.headers.get("x-csrf-token")):
        raise HTTPException(403, "Missing or wrong CSRF token")
    if o := origin.get():
        o.who = st.repo.who(h)
    return HolderCaller(s, h, token)


def fresh_holder(c: HolderCaller = Depends(holder_caller)) -> HolderCaller:
    """For a new key: the passkey was used in the last 5 minutes, so a computer that was left open is not enough."""
    if not c.session.fresh():
        raise HTTPException(403, "Confirm it's you again before you get a new key")
    return c


def _start(request: Request, response: Response, holder_id: int | None) -> Session:
    """A new session in place of any earlier one. Without a holder it only carries the challenge for the passkey."""
    st, p = request.app.state, request.app.state.repo.policy
    s = Session(holder_id, "public", "full" if holder_id else "anon", timedelta(minutes=p["user_idle"]), timedelta(hours=p["user_max"]))
    st.key_sessions.drop(request.cookies.get(COOKIE))
    response.set_cookie(COOKIE, st.key_sessions.create(s), httponly=True, secure=True, samesite="strict", path="/", max_age=int(s.max_age.total_seconds()))
    if holder_id:
        s.verified_at = now()
    return s


def _challenge(request: Request, kind: str) -> bytes:
    """The challenge that was sent to this browser. It works once."""
    s = request.app.state.key_sessions.get(request.cookies.get(COOKIE))
    if not s or s.challenge_kind != kind or not s.challenge:
        raise HTTPException(400, "Start again")
    if not csrf_ok(s.csrf, request.headers.get("x-csrf-token")):
        raise HTTPException(403, "Missing or wrong CSRF token")
    challenge, s.challenge, s.challenge_kind = s.challenge, None, None
    return challenge


def _limit(request: Request, what: str) -> None:
    """The same limit for each address as for sign-in attempts."""
    if not request.app.state.limiter.hit(f"key-{what}:{request.state.ip}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")


# ------------------------------------------------------------------ without a session
class LinkIn(BaseModel):
    """The secret from the link in the invitation."""
    link: str = Field(min_length=20, max_length=64)


class CredentialIn(BaseModel):
    """The answer from the browser."""
    credential: dict


class SignUpIn(LinkIn, CredentialIn):
    """With the new passkey."""


@router.post("/open/invitation")
def invitation(body: LinkIn, request: Request):
    """What an invitation gives. Looking at it uses nothing up."""
    if not request.app.state.scan_limiter.hit(f"key-link:{request.state.ip}"):
        raise HTTPException(429, "Too many tries. Wait a minute")
    r = request.app.state.repo
    i = _run(lambda: r.invite_by_link(body.link))
    return {"kind": i.kind, "name": r.invite_name(i), "email": r.invite_email(i), "company": i.company, "system": i.system, "scopes": i.scopes, "sites": i.sites,
            "days": i.days, "expires_at": i.expires_at.isoformat(), "known": i.kind == "key" and r.invited_holder(i) is not None}


@router.post("/open/sign-up/options")
def sign_up_options(body: LinkIn, request: Request, response: Response):
    """Start registering the passkey for an invitation."""
    _limit(request, "sign-up")
    st = request.app.state
    i = _run(lambda: st.repo.invite_by_link(body.link))
    h = st.repo.invited_holder(i)
    if i.kind == "key" and h:
        raise HTTPException(403, "You already have a passkey here. Sign in with it to accept the invitation")
    opts = generate_registration_options(
        rp_id=rp(request)[0], rp_name=st.settings.rp_name, user_name=f"{st.repo.invite_email(i)} (API keys)", user_display_name=st.repo.invite_name(i),
        user_id=(h.ref if h else i.ref).encode(),
        authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED))
    s = _start(request, response, None)
    s.challenge, s.challenge_kind = opts.challenge, "sign-up"
    return {"options": options_to_json(opts), "csrf": s.csrf}


@router.post("/open/sign-up/verify")
def sign_up_verify(body: SignUpIn, request: Request, response: Response):
    """Use the invitation. The answer has the key, which is shown only now, and the holder is signed in."""
    st = request.app.state
    challenge = _challenge(request, "sign-up")
    rp_id, own = rp(request)
    try:
        v = verify_registration_response(credential=body.credential, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=own, require_user_verification=True)
    except Exception:
        raise HTTPException(400, "The passkey could not be registered")
    h, client, key = _run(lambda: st.repo.sign_up(body.link, Passkey(v.credential_id, v.credential_public_key, v.sign_count, "Passkey")))
    st.key_sessions.drop_account(h.id)                 # a new passkey ends what was open with the old one
    s = _start(request, response, h.id)
    return {"csrf": s.csrf, "id": client.id if client else None, "key": key}


@router.post("/open/sign-in/options")
def sign_in_options(request: Request, response: Response):
    """Start a sign-in, or prove again who you are."""
    _limit(request, "sign-in")
    opts = generate_authentication_options(rp_id=rp(request)[0], user_verification=UserVerificationRequirement.REQUIRED)
    st = request.app.state
    s = st.key_sessions.get(request.cookies.get(COOKIE)) or _start(request, response, None)     # an open session stays if the person changes their mind
    s.challenge, s.challenge_kind = opts.challenge, "sign-in"
    return {"options": options_to_json(opts), "csrf": s.csrf}


@router.post("/open/sign-in/verify")
def sign_in_verify(body: CredentialIn, request: Request, response: Response):
    """Finish it. A signature counter that does not go up may mean a copied passkey, so it is refused."""
    st = request.app.state
    r, challenge = st.repo, _challenge(request, "sign-in")
    try:
        found = r.holder_by_credential(base64url_to_bytes(body.credential.get("rawId", "")))
    except Exception:
        found = None
    if not found:
        r.log("unknown", "sign-in failed", "API keys: unknown passkey", category="signin", result="failed")
        raise HTTPException(401, "That passkey has no API keys here")
    h, pk = found
    rp_id, own = rp(request)
    try:
        v = verify_authentication_response(credential=body.credential, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=own,
                                           credential_public_key=pk.public_key, credential_current_sign_count=pk.sign_count, require_user_verification=True)
        if pk.sign_count and v.new_sign_count <= pk.sign_count:
            raise ValueError
    except Exception:
        r.log(r.who(h), "sign-in failed", "API keys: the passkey could not be verified", category="signin", result="failed")
        raise HTTPException(401, "The passkey could not be verified")
    pk.sign_count, pk.last_used = v.new_sign_count, now()
    s = _start(request, response, h.id)
    r.log(r.who(h), "signed in", "API keys, via passkey", category="signin")
    return {"csrf": s.csrf}


# ------------------------------------------------------------------ the holder's own page
def _key(v) -> dict:
    """A key for JSON. Never the key itself."""
    iso = lambda t: t.isoformat() if t else None
    return {"id": v.id, "name": v.name, "scopes": v.scopes, "sites": v.sites, "status": v.status, "valid_to": iso(v.valid_to), "created_at": iso(v.created_at),
            "reissued_at": iso(v.reissued_at), "old_until": iso(v.old_until) if v.in_use and v.old_until and v.old_until > now() else None,
            "last_used": iso(v.last_used), "calls": v.checks}


@router.get("/me")
def me(request: Request, c: HolderCaller = Depends(holder_caller)):
    """Who I am, and my keys."""
    r = request.app.state.repo
    return {"csrf": c.session.csrf, "name": r.holder_name(c.holder), "email": r.holder_email(c.holder), "company": c.holder.company,
            "fresh": c.session.fresh(), "keys": [_key(v) for v in r.keys_of(c.holder)]}


@router.post("/accept")
def accept(body: LinkIn, request: Request, c: HolderCaller = Depends(fresh_holder)):
    """Take one more key, from an invitation to somebody who has signed up before. The key is shown only now."""
    v, key = _run(lambda: request.app.state.repo.accept_invite(c.holder, body.link))
    return {"id": v.id, "key": key}


class ReissueIn(BaseModel):
    """How many hours the old key works beside the new one. 0 stops it at once, as after a leak."""
    overlap: int


@router.post("/{key_id}/reissue")
def reissue(key_id: int, body: ReissueIn, request: Request, c: HolderCaller = Depends(fresh_holder)):
    """Get a new key in place of my old one. It is shown only now."""
    v, key = _run(lambda: request.app.state.repo.reissue_own_key(c.holder, key_id, body.overlap))
    return {"id": v.id, "key": key}


@router.post("/{key_id}/stop-old")
def stop_old(key_id: int, request: Request, c: HolderCaller = Depends(holder_caller)):
    """Stop the old key before its time, when the new one is in place."""
    r = request.app.state.repo
    return _key(_run(lambda: r.stop_old_key(c.holder, key_id)))


@router.post("/{key_id}/revoke")
def revoke(key_id: int, request: Request, c: HolderCaller = Depends(holder_caller)):
    """Stop my key for good. Needs no fresh proof: stopping a key gives nobody anything."""
    r = request.app.state.repo
    return _key(_run(lambda: r.revoke_own_key(c.holder, key_id)))


@router.post("/sign-out")
def sign_out(request: Request, response: Response, c: HolderCaller = Depends(holder_caller)):
    """End my session."""
    request.app.state.key_sessions.drop(c.token)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    request.app.state.repo.log(request.app.state.repo.who(c.holder), "signed out", "API keys", category="signin")
    return {"ok": True}


# ------------------------------------------------------------------ the admins
def _admin_key(v, r) -> dict:
    """A key for the admins: also who looks after it."""
    h = r.holder(v.holder_id)
    return {**_key(v), "created_by": v.created_by, "holder": {"id": h.id, "name": r.holder_name(h), "company": h.company} if h else None}


def _invite(i, r) -> dict:
    """An invitation for JSON. Never the link."""
    return {"id": i.id, "kind": i.kind, "name": r.invite_name(i), "email": r.invite_email(i), "company": i.company, "system": i.system, "scopes": i.scopes, "sites": i.sites,
            "days": i.days, "invited_by": i.invited_by, "created_at": i.created_at.isoformat(), "expires_at": i.expires_at.isoformat(), "status": r.invite_status(i), "mail": i.mail}


@setup.get("")
def overview(request: Request, c: Caller = Depends(settings_caller)):
    """Everything on the API pages: keys, invitations, holders, and what the admin may give."""
    r, a = request.app.state.repo, c.account
    return {"keys": [_admin_key(v, r) for v in r.keys_for(a)], "invitations": [_invite(i, r) for i in r.invites_for(a)],
            "holders": [{"id": h.id, "name": r.holder_name(h), "email": r.holder_email(h), "company": h.company, "since": h.created_at.isoformat(), "invited_by": h.invited_by,
                         "last_seen": max((p.last_used for p in h.passkeys if p.last_used), default=h.created_at).isoformat(),
                         "keys": sum(v.in_use for v in r.keys_of(h) if r.covers(a, v.sites))} for h in r.holders_for(a)],
            "scopes": list(SCOPES), "every_site": r.everywhere(a), "sites": r.site_names(a), "max_days": MAX_DAYS, "overlap_hours": OVERLAP_HOURS,
            "address": f"{r.staff_base}/api/verify/v1", "holder_page": f"{r.scan_base}/api-keys"}


class RightsIn(BaseModel):
    """What a key may do, and where. sites: only these; None is every site."""
    scopes: list[str] = Field(min_length=1, max_length=20)
    sites: list[str] | None = Field(default=None, max_length=200)


class KeyIn(RightsIn):
    """Without valid_to it works until it is revoked."""
    name: str = Field(max_length=60)
    valid_to: date | None = None


class InviteIn(RightsIn):
    """days: how long the key lasts, from the day the person signs up."""
    name: str = Field(max_length=100)
    email: str = Field(max_length=254)
    company: str = Field(max_length=100)
    system: str = Field(max_length=60)
    days: int = Field(default=365, ge=1, le=MAX_DAYS)


@setup.post("")
def add_key(body: KeyIn, request: Request, c: Caller = Depends(settings_caller)):
    """A key for a system that the admins look after. It is shown only now, and only its hash is kept."""
    r = request.app.state.repo
    v, key = _run(lambda: r.add_key(c.whole, body.name, body.scopes, body.sites, body.valid_to))
    return {**_admin_key(v, r), "key": key}


@setup.post("/{key_id}/change")
def change_key(key_id: int, body: KeyIn, request: Request, c: Caller = Depends(settings_caller)):
    """Change the name, the access rights, the sites or the last day. It counts at the next call."""
    r = request.app.state.repo
    return _admin_key(_run(lambda: r.change_key(c.whole, key_id, body.name, body.scopes, body.sites, body.valid_to)), r)


@setup.post("/{key_id}/reissue")
def reissue_admin(key_id: int, body: ReissueIn, request: Request, c: Caller = Depends(settings_caller)):
    """A new key in place of the old one, for a key without a holder. It is shown only now."""
    r = request.app.state.repo
    v, key = _run(lambda: r.reissue_admin_key(c.whole, key_id, body.overlap))
    return {**_admin_key(v, r), "key": key}


@setup.post("/{key_id}/revoke")
def revoke_admin(key_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Stop a key at once. It cannot be turned on again."""
    r = request.app.state.repo
    return _admin_key(_run(lambda: r.revoke_key(c.whole, key_id)), r)


def _sent(r, i, link: str) -> dict:
    """Mail the link. When that does not work the admin gets it, to hand over in another safe way."""
    out = send_key_invite(r, i, link)
    return {**_invite(i, r), "link": None if out == "sent" else link}


@setup.post("/invitations")
def invite(body: InviteIn, request: Request, c: Caller = Depends(settings_caller)):
    """Invite somebody outside to sign up for a key and look after it. The mail has a link that works once, for a week."""
    r = request.app.state.repo
    return _sent(r, *_run(lambda: r.invite_to_key(c.whole, body.name, body.email, body.company, body.system, body.scopes, body.sites, body.days)))


@setup.post("/invitations/{invite_id}/renew")
def renew(invite_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Send an invitation again, with a new link. The old link stops working."""
    r = request.app.state.repo
    return _sent(r, *_run(lambda: r.renew_invite(c.whole, invite_id)))


@setup.post("/invitations/{invite_id}/withdraw")
def withdraw(invite_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Take an invitation back. The link stops working at once."""
    r = request.app.state.repo
    return _invite(_run(lambda: r.withdraw_invite(c.whole, invite_id)), r)


@setup.post("/holders/{holder_id}/passkey")
def new_passkey(holder_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Send a holder who has lost their passkey a link to register a new one. It works once, for a day."""
    r = request.app.state.repo
    return _sent(r, *_run(lambda: r.invite_to_passkey(c.whole, holder_id)))


@setup.post("/holders/{holder_id}/remove")
def remove_holder(holder_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Revoke every key a person has, and delete their name, address and passkeys."""
    _run(lambda: request.app.state.repo.remove_holder(c.whole, holder_id))
    request.app.state.key_sessions.drop_account(holder_id)
    return {"ok": True}
