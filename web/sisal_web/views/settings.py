"""Setup/settings view: places, zones, doors, access groups, card designs, identity
providers, admin rights, sites and security policy. Admin host, passkey, and may_setup."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import install
from ..deps import Caller, settings_caller

router = APIRouter(prefix="/api/settings")


@router.get("")
def everything(request: Request, c: Caller = Depends(settings_caller)):
    """The data behind most of the settings pages, in one answer."""
    r = request.app.state.repo
    return {"locations": r.locations, "zones": r.zones(), "doors": r.doors, "groups": r.groups,
            "designs": r.designs, "providers": r.providers, "admin_rights": r.admin_rights,
            "sites": [{**s, "last_sync": s["last_sync"].isoformat()} for s in r.sites],
            "emergency_sessions": [{**s, "at": s["at"].isoformat()} for s in r.emergency_sessions],
            "policy": r.policy}


class DirectoryIn(BaseModel):
    """An empty value removes it."""
    tenant_id: str | None = Field(default=None, max_length=40)
    ad_domain: str | None = Field(default=None, max_length=253)


@router.get("/permits")
def permits(request: Request, c: Caller = Depends(settings_caller)):
    """Driver permit levels per site and company."""
    return request.app.state.repo.permit_owners()


class LevelIn(BaseModel):
    """One level: a short code for the card, and a name."""
    code: str = Field(max_length=3)
    name: str = Field(max_length=40)
    description: str = Field(default="", max_length=200)


class LevelsIn(BaseModel):
    """All levels of one site or company. They replace the earlier ones."""
    levels: list[LevelIn] = Field(max_length=12)


@router.post("/permits/{owner}")
def set_permits(owner: str, body: LevelsIn, request: Request, c: Caller = Depends(settings_caller)):
    """Set the driver permit levels of one owner."""
    try:
        return request.app.state.repo.set_permit_levels(c.account, owner, [l.model_dump() for l in body.levels])
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/directories")
def directories(request: Request, c: Caller = Depends(settings_caller)):
    """Entra ID tenant and AD domain per organisation (own company and partners). People inherit them."""
    return request.app.state.repo.directories()


@router.post("/directories/{org}")
def set_directory(org: str, body: DirectoryIn, request: Request, c: Caller = Depends(settings_caller)):
    """Set tenant ID and AD domain. org is 'own' or a partner's id."""
    try:
        return request.app.state.repo.set_directory(c.account, org, body.tenant_id, body.ad_domain)
    except LookupError:
        raise HTTPException(404, "No such organisation")
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- database, e-mail and the installation check
@router.get("/database")
def database(request: Request, c: Caller = Depends(settings_caller)):
    """Read only: the connection comes from the server's environment, never from a browser."""
    return install.db_config(request.app.state.settings)


@router.post("/database/test")
def database_test(request: Request, c: Caller = Depends(settings_caller)):
    """Connect as both logins and check TLS and roles. Logged."""
    s = request.app.state.settings
    request.app.state.repo.log(c.account.username, "database connection tested")
    if not s.db_ca_file:
        return [install._check("db-config", "Database", "Connection settings", install.FAIL,
                               "SISAL_DB_CA_FILE is not set, so the server cannot be verified", "Set the SISAL_DB_* values in the service environment")]
    return install.db_test(s)


class SmtpIn(BaseModel):
    """An empty password keeps the current one. clear_password removes it."""
    host: str | None = Field(default=None, max_length=253, pattern=r"^[A-Za-z0-9.-]+$")
    port: int = Field(default=587, ge=1, le=65535)
    security: str = Field(default="starttls", pattern=r"^(starttls|tls)$")      # never plain text
    username: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=500)                   # write only
    clear_password: bool = False
    from_addr: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
    from_name: str | None = Field(default="SISAL", max_length=100, pattern=r"^[^<>\r\n\"]*$")


@router.get("/smtp")
def smtp(request: Request, c: Caller = Depends(settings_caller)):
    """The e-mail settings. The password is never included, only whether there is one."""
    return install.smtp_public(request.app.state.repo.smtp)


@router.post("/smtp")
def set_smtp(body: SmtpIn, request: Request, c: Caller = Depends(settings_caller)):
    """Save the e-mail settings."""
    if body.host and not body.from_addr:
        raise HTTPException(400, "Give the sender address")
    r = request.app.state.repo
    r.set_smtp(c.account, body.model_dump())
    return install.smtp_public(r.smtp)


class SmtpTestIn(BaseModel):
    """Without an address, only the connection is tested."""
    to: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


@router.post("/smtp/test")
def smtp_test(body: SmtpTestIn, request: Request, c: Caller = Depends(settings_caller)):
    """Connect to the mail server, and send a test mail if there is an address. Logged."""
    r = request.app.state.repo
    r.log(c.account.username, "e-mail tested", body.to or "connection only")
    return install.smtp_test(r.smtp, r.smtp_password(), body.to)


@router.get("/install-check")
def install_check(request: Request, live: bool = False, c: Caller = Depends(settings_caller)):
    """pass / warn / fail / info for each part. live=true also connects to the database and the SMTP server."""
    r = request.app.state.repo
    checks = install.run_checks(request.app.state.settings, r, live, r.smtp_password() if live else None)
    if live:
        r.log(c.account.username, "installation check run (live)")
    return {"checks": checks, "summary": {k: sum(x["status"] == k for x in checks) for k in ("pass", "warn", "fail", "info")},
            "live": live}


class DoorIn(BaseModel):
    """How many factors the door needs, and how long it may work offline."""
    min_factors: int = Field(ge=1, le=3)
    max_offline_hours: int = Field(ge=0, le=168)


@router.post("/doors/{door_id}")
def update_door(door_id: int, body: DoorIn, request: Request, c: Caller = Depends(settings_caller)):
    """Change one door. High security keeps at least two factors and at most one hour offline."""
    r = request.app.state.repo
    d = next((d for d in r.doors if d["id"] == door_id), None)
    if not d:
        raise HTTPException(404, "No such door")
    if d["zone"] == "High security" and (body.min_factors < 2 or body.max_offline_hours > 1):
        raise HTTPException(400, "High security doors need MFA and at most one hour offline")
    d["min_factors"], d["max_offline_hours"] = body.min_factors, body.max_offline_hours
    r.log(c.account.username, "door changed", f"{d['name']}: {body.min_factors} factors, {body.max_offline_hours} h offline")
    return d


@router.post("/admin-rights/{right_id}/confirm")
def confirm(right_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Confirm an admin right that someone else gave."""
    try:
        request.app.state.repo.confirm_admin_right(right_id, c.account)
    except (PermissionError, LookupError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/emergency/{sid}/review")
def review(sid: int, request: Request, c: Caller = Depends(settings_caller)):
    """Mark an emergency sign-in as reviewed."""
    try:
        request.app.state.repo.review_emergency(sid, c.account)
    except (PermissionError, LookupError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


class PolicyIn(BaseModel):
    """The limits are checked in DemoRepo.update_policy()."""
    user_idle: int
    user_max: int
    admin_idle: int
    admin_max: int
    offline_default_hours: int
    offline_high_security_hours: int
    totp_allowed_for_users: bool
    second_approver_cards: bool = True      # a second person approves every card order
    second_approver_access: bool = True     # a second person approves access given by an issuer
    issuer_enrolment: bool = False          # issuers may issue enrolment codes for users at their site


@router.post("/policy")
def policy(body: PolicyIn, request: Request, c: Caller = Depends(settings_caller)):
    """Save the security policy. Time limits apply to new sign-ins."""
    r = request.app.state.repo
    try:
        r.update_policy(body.model_dump(), c.account)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return r.policy


# ------------------------------------------------- systems that may verify cards (/api/verify/v1)
def _client(v):
    """A verification client for JSON. Never its key."""
    return {"id": v.id, "name": v.name, "scopes": v.scopes, "created_by": v.created_by, "created_at": v.created_at.isoformat(),
            "revoked": v.revoked_at is not None, "last_used": v.last_used.isoformat() if v.last_used else None, "checks": v.checks}


@router.get("/verify-clients")
def verify_clients(request: Request, c: Caller = Depends(settings_caller)):
    """Every system that has, or has had, a key."""
    return [_client(v) for v in request.app.state.repo.verify_clients]


class VerifyClientIn(BaseModel):
    """reason: may also see why a card is not active."""
    name: str = Field(min_length=3, max_length=60)
    reason: bool = False
    permit_clearance: bool = False          # may clear people for driver permit levels (a training system)


@router.post("/verify-clients")
def add_verify_client(body: VerifyClientIn, request: Request, c: Caller = Depends(settings_caller)):
    """The key is shown once. Only its hash is kept."""
    v, key = request.app.state.repo.add_verify_client(body.name.strip(), (["reason"] if body.reason else []) + (["permit_clearance"] if body.permit_clearance else []), c.account.username)
    return {**_client(v), "key": key}


@router.post("/verify-clients/{cid}/revoke")
def revoke_verify_client(cid: int, request: Request, c: Caller = Depends(settings_caller)):
    """Stop a key at once. It cannot be turned on again."""
    from ..repo import now
    r = request.app.state.repo
    v = next((v for v in r.verify_clients if v.id == cid and v.revoked_at is None), None)
    if not v:
        raise HTTPException(404, "No such client")
    v.revoked_at = now()
    r.log(c.account.username, "verification client revoked", v.name)
    return _client(v)
