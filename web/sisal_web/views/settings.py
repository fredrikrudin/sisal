"""Setup/settings view: places, zones, doors, access groups, card designs, identity
providers, admin rights, sites and security policy. Admin host, passkey, and may_setup."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import install, replies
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
    """An empty password keeps the current one, unless the server changes. clear_password removes it. Without site, this
    is the default server."""
    site: str | None = Field(default=None, max_length=100)
    host: str | None = Field(default=None, max_length=253, pattern=r"^[A-Za-z0-9.-]+$")
    port: int = Field(default=587, ge=1, le=65535)
    security: str = Field(default="starttls", pattern=r"^(starttls|tls)$")      # never plain text
    username: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=500)                   # write only
    clear_password: bool = False
    from_addr: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
    from_name: str | None = Field(default="SISAL", max_length=100, pattern=r"^[^<>\r\n\"]*$")


def _smtp(r, site):
    """The settings for JSON. For a site without a server of its own, uses_default is true and the values are the default's."""
    return install.smtp_public(r.smtp_for(site)) | {"site": site, "uses_default": site is not None and site not in r.site_smtp}


@router.get("/smtp")
def smtp(request: Request, site: str | None = Query(default=None, max_length=100), c: Caller = Depends(settings_caller)):
    """The default e-mail settings, or a site's. The password is never included, only whether there is one."""
    return _smtp(request.app.state.repo, site)


@router.get("/smtp/sites")
def smtp_sites(request: Request, c: Caller = Depends(settings_caller)):
    """Every site, and whether it has a mail server of its own."""
    r = request.app.state.repo
    return [{"site": l["name"], "own": l["name"] in r.site_smtp} for l in r.locations if l.get("code")]


@router.post("/smtp")
def set_smtp(body: SmtpIn, request: Request, c: Caller = Depends(settings_caller)):
    """Save the default e-mail settings, or a site's own."""
    if body.host and not body.from_addr:
        raise HTTPException(400, "Give the sender address")
    r = request.app.state.repo
    try:
        r.set_smtp(c.account, body.model_dump(exclude={"site"}), body.site)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _smtp(r, body.site)


class SmtpSiteIn(BaseModel):
    """The site that goes back to the default."""
    site: str = Field(max_length=100)


@router.post("/smtp/use-default")
def smtp_use_default(body: SmtpSiteIn, request: Request, c: Caller = Depends(settings_caller)):
    """Delete a site's own mail server, so that it uses the default."""
    r = request.app.state.repo
    try:
        r.use_default_smtp(c.account, body.site)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return _smtp(r, body.site)


class SmtpTestIn(BaseModel):
    """Without an address, only the connection is tested. site: test the server that site uses."""
    to: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
    site: str | None = Field(default=None, max_length=100)


@router.post("/smtp/test")
def smtp_test(body: SmtpTestIn, request: Request, c: Caller = Depends(settings_caller)):
    """Connect to the mail server, and send a test mail if there is an address. Logged, without the address."""
    r = request.app.state.repo
    r.log(c.account.username, "e-mail tested", f"{body.site or 'default'}, " + ("with a test mail" if body.to else "connection only"))
    cfg = r.smtp_for(body.site)
    out = install.smtp_test(cfg, r.smtp_password(body.site), body.to)
    if body.to:
        status = "sent" if out["status"] == install.PASS else "failed" if cfg.get("host") else "not_set_up"
        r.log_mail("test", status, "See the test result on the page E-mail" if status == "failed" else None, body.site)
    return out


class ReplyMailIn(BaseModel):
    """Consent by replying to an e-mail. An empty password keeps the current one, unless the server or the user changes."""
    enabled: bool = False
    address: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
    host: str | None = Field(default=None, max_length=253, pattern=r"^[A-Za-z0-9.-]+$")
    port: int = Field(default=993, ge=1, le=65535)
    security: str = Field(default="tls", pattern=r"^(starttls|tls)$")             # never plain text
    username: str | None = Field(default=None, max_length=200, pattern=r"^[^\r\n]*$")
    password: str | None = Field(default=None, max_length=500, pattern=r"^[^\r\n]*$")      # write only
    valid_days: int = Field(default=14, ge=1, le=60)


def _reply_mail(r):
    """The settings and how it has gone since SISAL started, for JSON. No names or addresses of card holders."""
    s = r.reply_status
    return {**install.reply_public(r.reply_mail), "status": {**s, "checked_at": s["checked_at"].isoformat() if s["checked_at"] else None}}


@router.get("/consent-mail")
def reply_mail(request: Request, c: Caller = Depends(settings_caller)):
    """The address and mailbox for consent by reply. The password is never included."""
    return _reply_mail(request.app.state.repo)


@router.post("/consent-mail")
def set_reply_mail(body: ReplyMailIn, request: Request, c: Caller = Depends(settings_caller)):
    """Save the address and mailbox, and turn the option on or off."""
    r = request.app.state.repo
    try:
        r.set_reply_mail(c.account, body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _reply_mail(r)


@router.post("/consent-mail/test")
def test_reply_mail(request: Request, c: Caller = Depends(settings_caller)):
    """Connect to the saved mailbox and count its mail. Nothing is read or deleted."""
    r = request.app.state.repo
    r.log(c.account.username, "consent mailbox tested")
    return install.reply_test(r.reply_mail, r.reply_password())


@router.post("/consent-mail/check")
def check_reply_mail(request: Request, c: Caller = Depends(settings_caller)):
    """Read the replies now, instead of waiting for the next time."""
    r = request.app.state.repo
    if replies.check(r) is None:
        raise HTTPException(400, "Turn it on first")
    return _reply_mail(r)


@router.get("/mail-log")
def mail_log(request: Request, c: Caller = Depends(settings_caller)):
    """Sent e-mail: what kind, when and how it went. No names, addresses or text, so nothing here is personal data."""
    from datetime import timedelta
    from ..repo import now
    r = request.app.state.repo
    week = [m for m in r.mail_log if m["at"] > now() - timedelta(days=7)]
    return {"set_up": bool(r.smtp.get("host")) or all(l["name"] in r.site_smtp for l in r.locations if l.get("code")), "week": {k: sum(m["status"] == k for m in week) for k in ("sent", "failed", "no_address", "not_set_up")},
            "mails": [{**m, "at": m["at"].isoformat()} for m in reversed(r.mail_log)][:200]}


@router.get("/install-check")
def install_check(request: Request, live: bool = False, c: Caller = Depends(settings_caller)):
    """pass / warn / fail / info for each part. live=true also connects to the database and the SMTP server."""
    r = request.app.state.repo
    checks = install.run_checks(request.app.state.settings, r, live, request.app.state.log_copy)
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
    issuer_guests: bool = True              # issuers may register guests at their site
    second_approver_guests: bool = True     # a second person approves a guest's card and access
    guest_max_days: int = 30                # the longest visit
    host_preregister: bool = True           # employees may pre-register their own guests
    guest_scan: bool = False                # guests are checked in by scanning the ticket, and out by the card
    consent_gdpr: bool = True               # hand-over needs the holder's consent under the GDPR
    consent_ssl: bool = True                # hand-over needs the holder's consent to security vetting
    log_retention_months: int | None = None # how long the security log is kept; left out = unchanged


@router.post("/policy")
def policy(body: PolicyIn, request: Request, c: Caller = Depends(settings_caller)):
    """Save the security policy. Time limits apply to new sign-ins."""
    r = request.app.state.repo
    try:
        r.update_policy(body.model_dump(exclude_none=True), c.account)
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
    guests: bool = False                    # may read guests with names, whom they visit and their vehicles


@router.post("/verify-clients")
def add_verify_client(body: VerifyClientIn, request: Request, c: Caller = Depends(settings_caller)):
    """The key is shown once. Only its hash is kept."""
    v, key = request.app.state.repo.add_verify_client(body.name.strip(), (["reason"] if body.reason else []) + (["permit_clearance"] if body.permit_clearance else []) + (["guests"] if body.guests else []), c.account.username)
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
