"""Setup/settings view: places, zones, doors, access groups, card designs, identity
providers, admin rights, sites and security policy. Admin host, passkey, and may_setup.

An admin of some sites sees and changes what belongs to those sites. What is the same everywhere (directories, database,
installation check, the default policy, emergency sign-ins) needs org_settings_caller."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import install, replies
from ..deps import Caller, org_settings_caller, settings_caller
from ..sites import PLACE_KINDS, ROOT

router = APIRouter(prefix="/api/settings")


@router.get("")
def everything(request: Request, c: Caller = Depends(settings_caller)):
    """The data behind most of the settings pages, in one answer."""
    r, a, every = request.app.state.repo, c.account, request.app.state.repo.everywhere(c.whole)
    inside = lambda place: r.place_in_scope(a, place)
    return {"locations": [{**l, "site": r.site_of(l["name"])} for l in r.place_tree() if l["name"] == ROOT or inside(l["name"])],
            "zones": [z for z in r.zones() if not z.get("site") or inside(z["site"])],
            "doors": [{**d, "site": r.site_of(d["place"])} for d in r.doors if inside(d["place"])],
            "groups": [g for g in r.groups if inside(g["site"])],
            "designs": r.designs, "providers": r.providers,
            "admin_rights": [_right(r, c.whole, g) for g in r.rights_for(a)], "place_kinds": PLACE_KINDS,
            "sites": [{**s, "last_sync": s["last_sync"].isoformat() if s["last_sync"] else None} for s in map(r.server_view, r.sites) if inside(s["name"])],
            "emergency_sessions": [{**s, "at": s["at"].isoformat()} for s in r.emergency_sessions] if every else [],
            "policy": {**r.policy, "issuer_zones": r.issuer_zones}, "every_site": every, "off_requests": [_off(r, c.whole, q) for q in r.off_requests_for(c.whole)],
            "my_sites": r.site_names(c.whole)}


def _right(r, admin, g):
    """An admin right for JSON, with the holder's name and what this admin may do with it. The repo checks again."""
    a, giver = r.account_by_username(g["account"]), r.account_by_username(g["given_by"])
    mine = bool(a and r.covers(admin, g["sites"]) and r.covers(admin, a.scope_sites) and a.person_id != admin.person_id)
    return {**g, "person": r.name(a.person_id) if a else None, "account_status": a.status if a else "removed",
            "may_change": mine and g["status"] != "ended",
            "may_confirm": mine and g["status"] == "waiting" and not (giver and giver.person_id == admin.person_id)}


def _off(r, admin, q):
    """A question to turn off a second approver, for JSON."""
    may = r._may_answer_off(admin, q)
    return {"id": q["id"], "key": q["key"], "site": q["site"], "asked_by": r.name(q["person_id"]), "until": q["until"].isoformat(),
            "may_drop": may, "may_confirm": may and q["person_id"] != admin.person_id}


def _run(fn):
    """Run a change, and turn its errors into HTTP answers."""
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- sites, places and zones
class SiteIn(BaseModel):
    """code is the three letters of the site."""
    name: str = Field(max_length=60)
    code: str = Field(max_length=3)


@router.post("/sites")
def add_site(body: SiteIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Add a site."""
    return _run(lambda: request.app.state.repo.add_site(c.whole, body.name, body.code))


class PlaceIn(BaseModel):
    """parent is the site or place that it lies in. zone is the zone of the place itself, if it has one."""
    name: str = Field(max_length=60)
    parent: str = Field(max_length=60)
    kind: str = Field(max_length=20)
    zone: str | None = Field(default=None, max_length=60)


@router.post("/places")
def add_place(body: PlaceIn, request: Request, c: Caller = Depends(settings_caller)):
    """Add a building, a room or another place at a site."""
    return _run(lambda: request.app.state.repo.add_place(c.whole, body.name, body.parent, body.kind, body.zone))


class ZoneIn(BaseModel):
    """Without site, the zone is shared by every site. card is the letter on the card. issuers: they may give it."""
    name: str = Field(max_length=60)
    site: str | None = Field(default=None, max_length=60)
    card: str | None = Field(default=None, max_length=1)
    mfa: bool = False
    issuers: bool = False


@router.post("/zones")
def add_zone(body: ZoneIn, request: Request, c: Caller = Depends(settings_caller)):
    """Add a zone for one site, or a shared one."""
    return _run(lambda: request.app.state.repo.add_zone(c.whole, body.name, body.site, body.card, body.mfa, body.issuers))


class ZoneNameIn(BaseModel):
    """A site's own zone."""
    name: str = Field(max_length=60)


@router.post("/zones/remove")
def remove_zone(body: ZoneNameIn, request: Request, c: Caller = Depends(settings_caller)):
    """Remove a site's own zone that nothing uses."""
    _run(lambda: request.app.state.repo.remove_zone(c.whole, body.name))
    return {"ok": True}


# ---- settings of one site
@router.get("/site-policy")
def site_policy(request: Request, c: Caller = Depends(settings_caller), site: str = Query(max_length=60)):
    """What applies at a site, the default, and which settings the site has of its own."""
    return _run(lambda: request.app.state.repo.site_policy_view(c.whole, site))


class SitePolicyIn(BaseModel):
    """Only what is sent is changed. null goes back to the default."""
    model_config = {"extra": "forbid"}
    site: str = Field(max_length=60)
    second_approver_cards: bool | None = None
    second_approver_access: bool | None = None
    second_approver_guests: bool | None = None
    issuer_enrolment: bool | None = None
    issuer_guests: bool | None = None
    host_preregister: bool | None = None
    guest_scan: bool | None = None
    issuing_schedule: bool | None = None
    guest_max_days: int | None = None
    issuer_zones: list[str] | None = Field(default=None, max_length=50)


@router.post("/site-policy")
def set_site_policy(body: SitePolicyIn, request: Request, c: Caller = Depends(settings_caller)):
    """Change settings for one site. An admin of the site can only make them stricter."""
    r = request.app.state.repo
    _run(lambda: r.set_site_policy(c.whole, body.site, body.model_dump(exclude={"site"}, exclude_unset=True)))
    return r.site_policy_view(c.whole, body.site)


class OffIn(BaseModel):
    """ok: turn the second approver off. Otherwise the question is dropped and it stays on."""
    ok: bool


@router.post("/off-requests/{rid}")
def answer_off(rid: int, body: OffIn, request: Request, c: Caller = Depends(settings_caller)):
    """Answer another admin's question to turn off a second approver, or take back one's own."""
    _run(lambda: request.app.state.repo.answer_off(c.whole, rid, body.ok))
    return {"ok": True}


class DirectoryIn(BaseModel):
    """An empty value removes it."""
    tenant_id: str | None = Field(default=None, max_length=40)
    ad_domain: str | None = Field(default=None, max_length=253)


@router.get("/permits")
def permits(request: Request, c: Caller = Depends(settings_caller)):
    """Driver permit levels per site and company. An admin of some sites sees those sites."""
    r = request.app.state.repo
    return [o for o in r.permit_owners() if r.permit_owner_in_scope(c.account, o["owner"])]


class LevelIn(BaseModel):
    """One level: a short code for the card, a name, and the symbol of a vehicle (VEHICLES in repo.py) or nothing."""
    code: str = Field(max_length=3)
    name: str = Field(max_length=40)
    description: str = Field(default="", max_length=200)
    vehicle: str = Field(default="", max_length=20)


class LevelsIn(BaseModel):
    """All levels of one site or company. They replace the earlier ones."""
    levels: list[LevelIn] = Field(max_length=12)


@router.post("/permits/{owner}")
def set_permits(owner: str, body: LevelsIn, request: Request, c: Caller = Depends(settings_caller)):
    """Set the driver permit levels of one owner."""
    try:
        return request.app.state.repo.set_permit_levels(c.whole, owner, [l.model_dump() for l in body.levels])
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- the agreement of an organisation about personal data and security (orgterms.py)
class OrgTermsIn(BaseModel):
    """The representative, and what was ticked. reference: the signed paper, when an admin enters it for a partner."""
    version: str = Field(max_length=40)
    lang: str = Field(pattern="^(sv|en)$")
    gdpr: bool
    nis: bool
    may_sign: bool
    name: str = Field(max_length=100)
    title: str = Field(max_length=100)
    reference: str = Field(default="", max_length=100)


def org_action(fn):
    """Run a rule of orgterms.py, with its refusal as an answer. Also for views/customer.py."""
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/org-agreements")
def org_agreements(request: Request, c: Caller = Depends(org_settings_caller)):
    """The own company and every partner: the agreement, how many people it covers, and its history."""
    r = request.app.state.repo
    return [{"ref": o, "name": r.org_title(o), "own": o == "own", "people": r.org_people(o), **r.org_state(o), **r.org_terms(o), "history": r.org_history(o)}
            for o in r.org_refs()]


@router.post("/org-agreements/{org}")
def accept_org_agreement(org: str, body: OrgTermsIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Record that an organisation has accepted: 'own' or a partner's id."""
    return org_action(lambda: request.app.state.repo.accept_org_terms(c.whole, org, **body.model_dump()))


@router.post("/org-agreements/{org}/end")
def end_org_agreement(org: str, request: Request, c: Caller = Depends(org_settings_caller)):
    """End an agreement."""
    return org_action(lambda: request.app.state.repo.end_org_terms(c.whole, org))


@router.get("/directories")
def directories(request: Request, c: Caller = Depends(org_settings_caller)):
    """Entra ID tenant and AD domain per organisation (own company and partners). People inherit them."""
    return request.app.state.repo.directories()


@router.post("/directories/{org}")
def set_directory(org: str, body: DirectoryIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Set tenant ID and AD domain. org is 'own' or a partner's id."""
    try:
        return request.app.state.repo.set_directory(c.account, org, body.tenant_id, body.ad_domain)
    except LookupError:
        raise HTTPException(404, "No such organisation")
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- database, e-mail and the installation check
@router.get("/database")
def database(request: Request, c: Caller = Depends(org_settings_caller)):
    """Read only: the connection comes from the server's environment, never from a browser."""
    return install.db_config(request.app.state.settings)


@router.post("/database/test")
def database_test(request: Request, c: Caller = Depends(org_settings_caller)):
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


def _own_site(r, c, site):
    """Refuse the mail server of another site, and the default for an admin of some sites."""
    if site is None and not r.everywhere(c.whole) or site is not None and site not in r.site_names(c.whole):
        raise HTTPException(404, "No such site")


def _smtp(r, site):
    """The settings for JSON. For a site without a server of its own, uses_default is true and the values are the default's."""
    return install.smtp_public(r.smtp_for(site)) | {"site": site, "uses_default": site is not None and site not in r.site_smtp}


@router.get("/smtp")
def smtp(request: Request, site: str | None = Query(default=None, max_length=100), c: Caller = Depends(settings_caller)):
    """The default e-mail settings, or a site's. The password is never included, only whether there is one."""
    _own_site(request.app.state.repo, c, site)
    return _smtp(request.app.state.repo, site)


@router.get("/smtp/sites")
def smtp_sites(request: Request, c: Caller = Depends(settings_caller)):
    """The admin's sites, and whether each has a mail server of its own."""
    r = request.app.state.repo
    return [{"site": s, "own": s in r.site_smtp} for s in r.site_names(c.account)]


@router.post("/smtp")
def set_smtp(body: SmtpIn, request: Request, c: Caller = Depends(settings_caller)):
    """Save the default e-mail settings, or a site's own."""
    if body.host and not body.from_addr:
        raise HTTPException(400, "Give the sender address")
    r = request.app.state.repo
    try:
        r.set_smtp(c.whole, body.model_dump(exclude={"site"}), body.site)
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
        r.use_default_smtp(c.whole, body.site)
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
    _own_site(r, c, body.site)
    r.log(c.account.username, "e-mail tested", f"{body.site or 'default'}, " + ("with a test mail" if body.to else "connection only"), site=body.site)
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
def reply_mail(request: Request, c: Caller = Depends(org_settings_caller)):
    """The address and mailbox for consent by reply. The password is never included."""
    return _reply_mail(request.app.state.repo)


@router.post("/consent-mail")
def set_reply_mail(body: ReplyMailIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Save the address and mailbox, and turn the option on or off."""
    r = request.app.state.repo
    try:
        r.set_reply_mail(c.whole, body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _reply_mail(r)


@router.post("/consent-mail/test")
def test_reply_mail(request: Request, c: Caller = Depends(org_settings_caller)):
    """Connect to the saved mailbox and count its mail. Nothing is read or deleted."""
    r = request.app.state.repo
    r.log(c.account.username, "consent mailbox tested")
    return install.reply_test(r.reply_mail, r.reply_password())


@router.post("/consent-mail/check")
def check_reply_mail(request: Request, c: Caller = Depends(org_settings_caller)):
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
    mails = [m for m in r.mail_log if r.everywhere(c.account) or m["site"] in r.site_names(c.account)]
    week = [m for m in mails if m["at"] > now() - timedelta(days=7)]
    return {"set_up": bool(r.smtp.get("host")) or all(s in r.site_smtp for s in r.site_names(c.account)), "week": {k: sum(m["status"] == k for m in week) for k in ("sent", "failed", "no_address", "not_set_up")},
            "mails": [{**m, "at": m["at"].isoformat()} for m in reversed(mails)][:200]}


@router.get("/install-check")
def install_check(request: Request, live: bool = False, c: Caller = Depends(org_settings_caller)):
    """pass / warn / fail / info for each part. live=true also connects to the database and the SMTP server."""
    r = request.app.state.repo
    checks = install.run_checks(request.app.state.settings, r, live, request.app.state.log_copy, request.app.state.guard)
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
    d = next((d for d in r.doors if d["id"] == door_id and r.place_in_scope(c.whole, d["place"])), None)
    if not d:
        raise HTTPException(404, "No such door")
    if d["zone"] == "High security" and (body.min_factors < 2 or body.max_offline_hours > 1):
        raise HTTPException(400, "High security doors need MFA and at most one hour offline")
    d["min_factors"], d["max_offline_hours"] = body.min_factors, body.max_offline_hours
    r.log(c.account.username, "door changed", f"{d['name']}: {body.min_factors} factors, {body.max_offline_hours} h offline", site=r.site_of(d["place"]))
    return d


# ---- admin rights
@router.get("/admin-candidates")
def admin_candidates(request: Request, q: str = Query(min_length=2, max_length=100), c: Caller = Depends(settings_caller)):
    """Employees who can get an admin account from this admin, by name."""
    r = request.app.state.repo
    have = {a.person_id for a in r.accounts.values() if a.kind == "admin" and a.admin_kind != "emergency" and a.status != "closed"}
    return [{"id": p.id, "name": r.name(p.id), "home_site": p.home_site} for p in r.people.values()
            if p.kind == "employee" and not p.blocked and p.id not in have and r.in_scope(c.whole, p.id) and q.strip().lower() in r.name(p.id).lower()][:20]


class AdminRightIn(BaseModel):
    """person_id for a new account. sites None means every site, also those that are added later."""
    username: str = Field(min_length=3, max_length=40)
    person_id: int | None = None
    role: str = Field(pattern=r"^(admin|issuer)$")
    setup: bool = False
    sites: list[str] | None = Field(max_length=200)
    days: int = Field(ge=1, le=365)


@router.post("/admin-rights")
def give_right(body: AdminRightIn, request: Request, c: Caller = Depends(settings_caller)):
    """Give someone admin rights, or change them. Anything new or wider waits for a second person."""
    r = request.app.state.repo
    return _right(r, c.whole, _run(lambda: r.give_admin_right(c.whole, body.role, body.setup, body.sites, body.days, body.username, body.person_id)))


@router.post("/admin-rights/{right_id}/confirm")
def confirm(right_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Confirm an admin right that someone else gave."""
    try:
        request.app.state.repo.confirm_admin_right(right_id, c.whole)
    except (PermissionError, LookupError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/admin-rights/{right_id}/end")
def end_right(right_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Take an admin right away. The account is closed and signed out at once."""
    closed = _run(lambda: request.app.state.repo.end_admin_right(right_id, c.whole))
    if closed:
        request.app.state.sessions.drop_account(closed.id)
    return {"ok": True}


@router.post("/emergency/{sid}/review")
def review(sid: int, request: Request, c: Caller = Depends(org_settings_caller)):
    """Mark an emergency sign-in as reviewed."""
    try:
        request.app.state.repo.review_emergency(sid, c.whole)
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
    issuing_schedule: bool = True           # the desk may plan times for issuing
    week_start: str | None = Field(default=None, max_length=10)             # left out = unchanged
    consent_gdpr: bool = True               # must be ticked before hand-over, unless the organisation has an agreement
    consent_ssl: bool = True                # must be ticked before hand-over; off = shown, but optional
    issuer_zones: list[str] | None = Field(default=None, max_length=50)     # what issuers may give; left out = unchanged
    log_retention_months: int | None = None # how long the security log is kept; left out = unchanged


@router.post("/policy")
def policy(body: PolicyIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Save the default security policy. A site can have some settings of its own, see /site-policy. Time limits apply to new sign-ins.
    Turning off a second approver only asks another admin, so the answer still says that it is on."""
    r = request.app.state.repo
    try:
        r.update_policy(body.model_dump(exclude_none=True), c.whole)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {**r.policy, "issuer_zones": r.issuer_zones}


# ------------------------------------------------- systems that may verify cards (/api/verify/v1)
def _client(v):
    """A verification client for JSON. Never its key."""
    return {"id": v.id, "name": v.name, "scopes": v.scopes, "sites": v.sites, "created_by": v.created_by, "created_at": v.created_at.isoformat(),
            "revoked": v.revoked_at is not None, "last_used": v.last_used.isoformat() if v.last_used else None, "checks": v.checks}


@router.get("/verify-clients")
def verify_clients(request: Request, c: Caller = Depends(settings_caller)):
    """Every system that has, or has had, a key and works only at the admin's sites."""
    r = request.app.state.repo
    return [_client(v) for v in r.verify_clients if r.covers(c.account, v.sites)]


class VerifyClientIn(BaseModel):
    """reason: may also see why a card is not active. sites: only these; None is every site."""
    name: str = Field(min_length=3, max_length=60)
    reason: bool = False
    permit_clearance: bool = False          # may clear people for driver permit levels (a training system)
    guests: bool = False                    # may read guests with names, whom they visit and their vehicles
    sites: list[str] | None = Field(default=None, max_length=200)


@router.post("/verify-clients")
def add_verify_client(body: VerifyClientIn, request: Request, c: Caller = Depends(settings_caller)):
    """The key is shown once. Only its hash is kept."""
    r = request.app.state.repo
    if not r.covers(c.whole, body.sites) or (body.sites is not None and (not body.sites or any(s not in r.site_names() for s in body.sites))):
        raise HTTPException(400, "Choose among your own sites")
    scopes = [k for k in ("reason", "permit_clearance", "guests") if getattr(body, k)]
    v, key = r.add_verify_client(body.name.strip(), scopes, c.account.username, sites=body.sites)
    return {**_client(v), "key": key}


@router.post("/verify-clients/{cid}/revoke")
def revoke_verify_client(cid: int, request: Request, c: Caller = Depends(settings_caller)):
    """Stop a key at once. It cannot be turned on again."""
    from ..repo import now
    r = request.app.state.repo
    v = next((v for v in r.verify_clients if v.id == cid and v.revoked_at is None and r.covers(c.whole, v.sites)), None)
    if not v:
        raise HTTPException(404, "No such client")
    v.revoked_at = now()
    r.log(c.account.username, "verification client revoked", v.name, site=r._one(v.sites))
    return _client(v)
