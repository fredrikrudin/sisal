"""Admin view: people, cards, approvals, blocks and logs. Admin host only, passkey only."""
import base64
import binascii
from collections.abc import Callable
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .. import consent, mailer
from ..deps import Caller, admin_caller, full_admin_caller, org_settings_caller
from ..repo import LOCAL, Account, clean_email, is_pnr, last_day, now, qr_path, today

router = APIRouter(prefix="/api/admin")
SCANNER_TEST = "SISAL-TEST:https://sisal.test/0123456789/azqwyAZQWY_?&"


def _person(r, p, admin, full=False):
    """A person for JSON. full adds cards, access, door events and accounts. An issuer gets less, and so does an admin of
    another site than the person's own (limited): only what concerns that admin's sites."""
    issuer, limited = r.is_issuer(admin), not r.in_scope(admin, p.id)
    mine = r.site_names(admin)
    out = {"id": p.id, "name": r.name(p.id), "kind": p.kind, "home_site": p.home_site, "blocked": p.blocked, "limited": limited,
           "blocked_sites": [s for s in p.blocked_sites if s in mine],
           "org": r.orgs[p.org_id].name if p.org_id else None, "has_pnr": p.pnr_enc is not None and not limited}
    if full:                              # stopped cards that a site without contact does not know about
        out["open_at"] = [x for x in r.open_elsewhere(p.id) if not limited or x["site"] in mine]
    if full and limited:
        return out | {"cards": [], "accounts": [], "sites": mine,
                      "rights": [{"zone": x.zone, "place": x.place, "valid_to": x.valid_to.isoformat()} for x in r.rights_of(p.id)
                                 if r.access_here(admin, x.place)],
                      "events": [{"at": e.at.isoformat(), "door": e.door, "result": e.result, "reason": e.reason}
                                 for e in r.events_of(p.id, 1000) if r.event_in_scope(admin, e)][:20]}
    if full:
        out["sites"] = mine
        v = r.last_visit(p.id)
        out["visit"] = _visit(r, v) if v else None
        out["cards"] = [{"id": c.id, "card_no": c.card_no, "status": c.status, "design": c.design, "kind": c.kind,
                         "valid_to": c.valid_to.isoformat(), "end_reason": c.end_reason,
                         "consent": r.consent_state(c)["status"]} for c in r.cards_of(p.id)]
        out["rights"] = [{"zone": x.zone, "place": x.place, "valid_to": x.valid_to.isoformat()} for x in r.rights_of(p.id)]
        out["events"] = [{"at": e.at.isoformat(), "door": e.door, "result": e.result, "reason": e.reason}
                         for e in r.events_of(p.id, 20)]
        if issuer:                    # cards and access only: no door log, no personnummer
            del out["events"]
            out["has_pnr"] = False
            if not r.policy_for(p.home_site)["issuer_enrolment"]:          # user accounts only, and only when the setting is on
                return out
        if not issuer:
            out["directory_links"] = r.links_of(p.id)
            out["directory_defaults"] = r.org_directory(p.id)      # what links inherit unless they have their own
        out["accounts"] = [{"username": a.username, "kind": a.kind, "emergency": a.admin_kind == "emergency", "status": a.status, "passkeys": len(a.passkeys), "totp": bool(a.totp_enc),
                            "code_pending": any(e.account_id == a.id and e.used_at is None and e.expires_at > now()
                                                for e in r.enrolments)}
                           for a in r.accounts.values() if a.person_id == p.id and not (issuer and a.kind == "admin")]
    return out


def _visit(r, v):
    """A guest's visit for JSON, with the host's phone number and the car."""
    card = next((c for c in reversed(r.cards_of(v.person_id)) if c.status != "ended" or (v.ended_at is None and r.with_guest(c) and c.visit_id == v.id)), None) if v is r.last_visit(v.person_id) else None
    plate = r.visit_plate(v)
    return {"id": v.id, "person_id": v.person_id, "guest": r.name(v.person_id), "company": v.company, "site": v.site,
            "host": r.visit_host(v), **r.visit_contacts(v), "code": v.code, "mails": v.mails, "host_in_sisal": v.host_person_id is not None, "host_answer": v.host_answer,
            "preregistered": v.preregistered, "first_day": v.first_day.isoformat(), "last_day": last_day(v).isoformat(),
            "arrived_at": v.arrived_at.isoformat() if v.arrived_at else None, "ended_at": v.ended_at.isoformat() if v.ended_at else None,
            "status": r.visit_status(v), "card_returned": v.card_returned, "registered_by": r.name(v.registered_by),
            "delete_at": at.isoformat() if (at := r.delete_at(v)) else None,
            "vehicle": {"plate": plate, "parking_allowed": r.parking_allowed(v)} if plate else None,
            "card": {"id": card.id, "card_no": card.card_no, "status": card.status, "with_guest": r.with_guest(card)} if card else None,
            "zones": [] if v.ended_at else sorted({x.zone for x in r.rights_of(v.person_id)}) if v.arrived_at else [],
            "zones_waiting": v.zones if not v.arrived_at else [] if v.ended_at
                             else sorted({q.what.split(":", 1)[-1].strip() for q in r.guest_requests(v.person_id)})}


@router.get("/dashboard")
def dashboard(request: Request, c: Caller = Depends(full_admin_caller)):
    """Counts and the ten latest door events at the admin's sites, for the overview."""
    r, a = request.app.state.repo, c.account
    events = [e for e in r.events if r.event_in_scope(a, e)]
    return {"pending": sum(r.may_decide(a, q) for q in r.pending_requests()),
            "security_reports": sum(x["status"] == "open" and r.in_scope(a, x["person_id"]) for x in r.security_reports),
            "blocked": sum(p.blocked and r.in_scope(a, p.id) for p in r.people.values()),
            "active_cards": sum(x.status == "active" and r.in_scope(a, x.person_id) for x in r.cards),
            "denied_today": sum(e.result == "deny" and e.at.astimezone(LOCAL).date() == today() for e in events),
            "unreviewed_emergency": sum(not s["reviewed_by"] for s in r.emergency_sessions) if r.everywhere(c.whole) else 0,
            "recent": [{"at": e.at.isoformat(), "person": r.name(e.person_id) if e.person_id else "Unknown card",
                        "door": e.door, "result": e.result, "reason": e.reason} for e in list(reversed(events))[:10]]}


@router.get("/people")
def people(request: Request, c: Caller = Depends(admin_caller)):
    """The first 100 people that the admin may see."""
    return _found(request, c, "")


class SearchIn(BaseModel):
    """A name, a personnummer or a directory account. In the body, so it never lands in an address or a log."""
    q: str = Field(default="", max_length=100)


@router.post("/people/search")
def search_people(body: SearchIn, request: Request, c: Caller = Depends(admin_caller)):
    """Search among the people that the admin may see."""
    return _found(request, c, body.q)


def _found(request: Request, c: Caller, q: str) -> list[dict]:
    """Personnummer and directory accounts only find people that belong to the admin's sites. A name also finds, for full
    admins, people from other sites who have access here or ask for it.

    Four guesses in an hour is the limit for a personnummer that only differs in the hidden digits from that of somebody here:
    those digits are shown masked, and must not be found by trying."""
    st, key = request.app.state, f"search:{c.account.username}"
    r = st.repo
    try:
        found = r.search_people(q)
        guess = not any(r.in_scope(c.account, p.id) for p in found) and r.guesses_hidden_digits(c.account, q)
    except ValueError as e:                             # not a valid personnummer or samordningsnummer
        raise HTTPException(400, str(e))
    if is_pnr(q) and st.id_limiter.full(key) or guess and not st.id_limiter.hit(key):
        raise HTTPException(429, "Too many personnummer that almost match. Search by name, or try again in an hour")
    named = q.strip().lower()
    return [_person(r, p, c.account) for p in found
            if r.in_scope(c.account, p.id) or (named in r.name(p.id).lower() and r.may_see(c.account, p.id))][:100]


@router.get("/people/{pid}")
def person(pid: int, request: Request, c: Caller = Depends(admin_caller)):
    """One person with everything this admin may see. Someone who has nothing to do with the admin's sites gives 404, as if
    they did not exist."""
    r = request.app.state.repo
    p = r.people.get(pid)
    if not p or not r.may_see(c.account, pid):
        raise HTTPException(404, "No such person")
    return _person(r, p, c.account, full=True)


class EnrolmentIn(BaseModel):
    """purpose: 'first' for a first sign-in method, 'recovery' to replace lost ones."""
    username: str = Field(min_length=1, max_length=100)
    id_check: str = Field(pattern=r"^(passport|national_id|driving_licence)$")
    purpose: str = Field(pattern=r"^(first|recovery)$")


class LinkIn(BaseModel):
    """Which fields are needed depends on kind. directory_ids.normalise() checks them."""
    kind: str = Field(pattern=r"^(ad|entra|other)$")
    sid: str | None = Field(default=None, max_length=100)
    object_guid: str | None = Field(default=None, max_length=40)
    domain: str | None = Field(default=None, max_length=253)
    tenant_id: str | None = Field(default=None, max_length=40)
    object_id: str | None = Field(default=None, max_length=40)
    system: str | None = Field(default=None, max_length=50)
    external_id: str | None = Field(default=None, max_length=200)


@router.post("/people/{pid}/directory-links")
def add_link(pid: int, body: LinkIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Link the person to their AD, Entra ID or other account. For matching and sync, never for sign-in."""
    try:
        return request.app.state.repo.add_directory_link(c.account, pid, body.kind, body.model_dump(exclude={"kind"}))
    except LookupError:
        raise HTTPException(404, "No such person")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/people/{pid}/directory-links/{link_id}")
def remove_link(pid: int, link_id: int, request: Request, c: Caller = Depends(full_admin_caller)):
    """Remove a directory link."""
    try:
        request.app.state.repo.remove_directory_link(c.account, pid, link_id)
    except LookupError:
        raise HTTPException(404, "No such link")
    return {"ok": True}


# ---- driver permit
@router.get("/people/{pid}/permit-options")
def permit_options(pid: int, request: Request, c: Caller = Depends(admin_caller)):
    """Which driver permits this person can get, from whom, and which levels they are cleared for."""
    r = request.app.state.repo
    if pid not in r.people or not r.in_scope(c.account, pid):
        raise HTTPException(404, "No such person")
    return {"options": r.permit_options(pid), "may_clear": not r.is_issuer(c.account), "issuer": r.is_issuer(c.account)}


class PermitIn(BaseModel):
    """owner is 'own', 'site:<name>' or 'org:<id>'."""
    owner: str = Field(max_length=120)
    levels: list[str] = Field(min_length=1, max_length=5)
    years: int = Field(default=2, ge=1, le=5)


@router.post("/people/{pid}/permits")
def order_permit(pid: int, body: PermitIn, request: Request, c: Caller = Depends(admin_caller)):
    """Order a driver permit. The rules are in DemoRepo.order_permit()."""
    r = request.app.state.repo
    try:
        card = r.order_permit(pid, c.account, body.owner, body.levels, body.years)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _card_out(r, card, c.account)


class ClearanceIn(BaseModel):
    """cleared=False takes the clearance away."""
    owner: str = Field(max_length=120)
    code: str = Field(max_length=3)
    cleared: bool
    note: str = Field(default="", max_length=200)


@router.post("/people/{pid}/permit-clearances")
def set_clearance(pid: int, body: ClearanceIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """An admin clears (or un-clears) a person for a level, so an issuer may then issue it."""
    r = request.app.state.repo
    if pid == c.account.person_id:
        raise HTTPException(403, "Nobody can clear themselves")
    try:
        return r.set_clearance(pid, body.owner, body.code.upper(), body.cleared, f"admin:{c.account.username}", note=body.note, sites=c.whole.scope_sites)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/secdash")
def security_dashboard(request: Request, c: Caller = Depends(admin_caller)):
    """Panels this admin's role may see, in the order the admin chose. Role-based on the server."""
    from .. import secdash
    return secdash.build(request.app.state.repo, c.account, request.app.state.settings, request.app.state.log_copy, c.whole, request.app.state.guard)


class PanelsIn(BaseModel):
    """Panel ids in the order to show them."""
    panels: list[str] | None = Field(default=None, max_length=20)     # None = back to the role's default


@router.post("/secdash/prefs")
def secdash_prefs(body: PanelsIn, request: Request, c: Caller = Depends(admin_caller)):
    """Save which dashboard panels this admin sees."""
    from .. import secdash
    try:
        secdash.set_prefs(request.app.state.repo, c.whole, body.panels)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    return {"ok": True}


class RoleDefaultIn(BaseModel):
    """Panel ids for everyone in the role who has not made a choice."""
    role: str = Field(pattern=r"^(issuer|admin|setup)$")
    panels: list[str] = Field(max_length=20)


@router.post("/secdash/defaults")
def secdash_defaults(body: RoleDefaultIn, request: Request, c: Caller = Depends(admin_caller)):
    """Set the default panels of a role. secdash checks for the setup right."""
    from .. import secdash
    try:
        secdash.set_role_default(request.app.state.repo, c.whole, body.role, body.panels)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/security-reports")
def security_reports(request: Request, c: Caller = Depends(full_admin_caller)):
    """Reports raised at the desk. Full admins only; the person never sees them."""
    r = request.app.state.repo
    out = []
    for x in sorted(r.security_reports, key=lambda x: (x["status"] != "open", -x["at"].timestamp())):
        if not r.in_scope(c.account, x["person_id"]):
            continue
        card = r.card(x["card_id"])
        out.append({**x, "at": x["at"].isoformat(), "closed_at": x["closed_at"].isoformat() if x["closed_at"] else None,
                    "person": r.name(x["person_id"]), "card_status": card.status, "card_held": card.held})
    return out


class CloseReportIn(BaseModel):
    """What was done about it."""
    outcome: str = Field(min_length=10, max_length=1000)


@router.post("/security-reports/{rid}/close")
def close_report(rid: int, body: CloseReportIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Close a security report."""
    try:
        r = request.app.state.repo.close_security_report(c.account, rid, body.outcome)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "status": r["status"]}


@router.get("/people/{pid}/identity")
def identity(pid: int, request: Request, c: Caller = Depends(admin_caller)):
    """For checking the person at the desk before a card or a code: photo, latest card, known facts. Logged."""
    try:
        return request.app.state.repo.identity_check(c.account, pid)
    except LookupError:
        raise HTTPException(404, "No such person")


class LicenceIn(BaseModel):
    """What the scanner read from the back of a driving licence. In the body, so it never lands in an address or a log."""
    code: str = Field(min_length=10, max_length=20)


class PassportIn(BaseModel):
    """The two machine-readable lines of a passport, without a break between them. In the body, as for a licence."""
    code: str = Field(min_length=88, max_length=88)


def _compare_id(request: Request, c: Caller, pid: int, compare: Callable[[Account, int, str], str], code: str) -> dict:
    """Is this document the ID of the person at the desk? Four documents of somebody else for one person in an hour is
    the limit, licences and passports together: an issuer sees a masked personnummer, and must not find the hidden
    digits by trying."""
    st, key = request.app.state, f"{c.account.username}:{pid}"
    if st.id_limiter.full(key):
        raise HTTPException(429, "Too many ID documents that did not match. Compare by eye, or try again in an hour")
    try:
        result = compare(c.account, pid, code)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    if result == "other":
        st.id_limiter.hit(key)
    return {"result": result}


@router.post("/people/{pid}/licence")
def compare_licence(pid: int, body: LicenceIn, request: Request, c: Caller = Depends(admin_caller)):
    """Compare a scanned driving licence with the person."""
    return _compare_id(request, c, pid, request.app.state.repo.compare_licence, body.code)


@router.post("/people/{pid}/passport")
def compare_passport(pid: int, body: PassportIn, request: Request, c: Caller = Depends(admin_caller)):
    """Compare a scanned passport with the person."""
    return _compare_id(request, c, pid, request.app.state.repo.compare_passport, body.code)


@router.post("/people/{pid}/enrolment")
def issue_enrolment(pid: int, body: EnrolmentIn, request: Request, c: Caller = Depends(admin_caller)):
    """After checking an ID document in person: a one-time code to register a second factor.
    Shown once, valid 30 minutes, never stored in clear."""
    r = request.app.state.repo
    acc = r.account_by_username(body.username)
    if not acc or acc.person_id != pid:
        raise HTTPException(404, "No such account for this person")
    try:
        e, code = r.issue_enrolment(acc, c.whole, body.id_check, body.purpose)
    except PermissionError as x:
        raise HTTPException(403, str(x))
    except ValueError as x:
        raise HTTPException(400, str(x))
    host = request.app.state.settings.admin_host if acc.kind == "admin" else request.app.state.settings.public_host
    return {"code": code, "expires_at": e.expires_at.isoformat(), "username": acc.username,
            "where": request.app.state.settings.origin(host)}


class ReasonIn(BaseModel):
    """Why the personnummer is needed. It is logged."""
    reason: str = Field(min_length=10, max_length=200)


@router.post("/people/{pid}/pnr")
def read_pnr(pid: int, body: ReasonIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Show one full personnummer. Needs a reason, and is always logged."""
    try:
        return {"pnr": request.app.state.repo.read_pnr(c.account, pid, body.reason)}
    except (PermissionError, LookupError, KeyError) as e:
        raise HTTPException(400, str(e))


class BlockIn(BaseModel):
    """A reason is needed to block, not to lift a block. site: only at that site, otherwise everywhere."""
    blocked: bool
    reason: str = Field(default="", max_length=200)
    site: str | None = Field(default=None, max_length=100)


@router.post("/people/{pid}/block")
def block(pid: int, body: BlockIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Block a person or lift the block. Someone who is blocked everywhere is also signed out everywhere."""
    r = request.app.state.repo
    try:
        r.set_block(pid, body.blocked, c.whole, body.reason, body.site)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (PermissionError, ValueError) as e:
        raise HTTPException(400, str(e))
    if body.blocked and not body.site:      # a blocked person is signed out everywhere at once
        for a in r.accounts.values():
            if a.person_id == pid:
                request.app.state.sessions.drop_account(a.id)
    return {"ok": True}


@router.get("/requests")
def requests(request: Request, c: Caller = Depends(admin_caller)):
    """Access requests of the kind this admin may decide on, newest first, decided ones too. own marks those that
    someone else must decide."""
    r = request.app.state.repo
    return [{"id": q.id, "person": r.name(q.person_id), "what": q.what, "place": q.place, "site": r.site_of(q.place),
             "home_site": r._home(q.person_id), "reason": q.reason,
             "requested_by": r.name(q.requested_by), "cost_center": q.cost_center, "status": q.status,
             "created_at": q.created_at.isoformat(),
             "own": c.account.person_id in (q.person_id, q.requested_by), "days": q.days}
            for q in reversed(r.requests) if r.may_decide(c.account, q)]


class DecideIn(BaseModel):
    """False means deny."""
    approve: bool


@router.post("/requests/{qid}")
def decide(qid: int, body: DecideIn, request: Request, c: Caller = Depends(admin_caller)):
    """Approve or deny an access request."""
    try:
        q = request.app.state.repo.decide(qid, body.approve, c.account)
    except (PermissionError, LookupError) as e:
        raise HTTPException(400, str(e))
    return {"id": q.id, "status": q.status}


@router.get("/log")
def log(request: Request, category: str | None = Query(None, max_length=10), problems: bool = False, q: str = Query("", max_length=100),
        before: int | None = Query(None, ge=1), c: Caller = Depends(full_admin_caller)):
    """The security log, newest first, 200 entries at a time, and the latest 200 personnummer readings, as far as they concern
    the admin's sites. problems: only what failed or was refused. before: the entries older than this number."""
    r, q = request.app.state.repo, q.strip().lower()
    found = [e for e in reversed(r.log_for(c.account)) if category in (None, e["category"]) and (not problems or e["result"] != "ok")
             and (before is None or e["seq"] < before) and (not q or q in f"{e['who']} {e['event']} {e['detail']} {e['ip']}".lower())]
    return {"changes": found[:200], "more": len(found) > 200,
            "sensitive_reads": [{**a, "at": a["at"].isoformat(), "person": r.name(a["person"])}
                                for a in reversed(r.sensitive_reads)
                                if r.everywhere(c.account) or (a["person"] in r.people and r.in_scope(c.account, a["person"]))][:200]}


@router.get("/log/status")
def log_status(request: Request, c: Caller = Depends(full_admin_caller)):
    """Is the log whole, how long is it kept, and does the copy on the other server work?"""
    st = request.app.state
    months = st.repo.policy["log_retention_months"]
    return {"chain": st.repo.seclog.verify(), "months": months, "hold": st.repo.seclog.hold(months), "copy": st.log_copy.status(),
            "may_export": c.whole.may_setup and st.repo.everywhere(c.whole)}


@router.get("/log/export")
def log_export(request: Request, c: Caller = Depends(org_settings_caller)):
    """The whole log as a file, one JSON object per line. `python -m sisal_web.seclog <file>` checks it anywhere."""
    r = request.app.state.repo
    r.log(c.account.username, "log exported", category="read")
    return PlainTextResponse(r.seclog.export(), media_type="application/x-ndjson",
                             headers={"Content-Disposition": f'attachment; filename="sisal-log-{now():%Y%m%d-%H%M}.jsonl"'})


# ------------------------------------------------------------------ pictures for the card
def _photo(r, ph, admin):
    """A picture for JSON, without the image itself."""
    return {"id": ph.id, "status": ph.status, "source": ph.source, "taken_at": ph.taken_at.isoformat(),
            "taken_by": r.name(ph.taken_by) if ph.taken_by else None, "may_review": r.may_review_photo(ph, admin)}


@router.get("/people/{pid}/photos")
def person_photos(pid: int, request: Request, c: Caller = Depends(admin_caller)):
    """The person's stored picture, and a new one that waits for approval. may_take: may this admin take a new one? Logged."""
    r = request.app.state.repo
    if pid not in r.people or not r.in_scope(c.account, pid):
        raise HTTPException(404, "No such person")
    return {k: {**_photo(r, ph, c.account), "image": r.photo_url(ph)} if ph else None
            for k, ph in (("stored", r.stored_photo(pid)), ("pending", r.pending_photo(pid)))} \
        | {"may_take": pid != c.account.person_id and r.people[pid].kind != "guest"}


@router.get("/photos")
def photos_to_review(request: Request, c: Caller = Depends(admin_caller)):
    """New pictures that no ordered card brings along for approval, each with the stored one to compare with."""
    r = request.app.state.repo
    return [{**_photo(r, ph, c.account), "image": r.photo_url(ph), "person": r.name(ph.person_id), "person_id": ph.person_id,
             "stored": r.photo_url(r.stored_photo(ph.person_id))} for ph in r.photos_to_review(c.account)]


class PhotoIn(BaseModel):
    """image is the framed picture as base64, with or without data: in front. card_id for a card that is not printed yet."""
    person_id: int
    image: str = Field(max_length=3 * 1024 * 1024)
    source: str = Field(pattern=r"^(camera|import)$")
    card_id: int | None = None


@router.post("/photos")
def add_photo(body: PhotoIn, request: Request, c: Caller = Depends(admin_caller)):
    """Store a picture that the desk has said yes to. The rules are in DemoRepo.add_photo()."""
    r = request.app.state.repo
    try:
        data = base64.b64decode(body.image.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "That file is not a picture SISAL can read")
    try:
        ph = r.add_photo(c.account, body.person_id, data, body.source, body.card_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {**_photo(r, ph, c.account), "image": r.photo_url(ph)}


class ReviewPhotoIn(BaseModel):
    """False means reject, which deletes the picture."""
    ok: bool


@router.post("/photos/{photo_id}/review")
def review_photo(photo_id: int, body: ReviewPhotoIn, request: Request, c: Caller = Depends(admin_caller)):
    """Approve or reject a new picture. Not by the person who took it, while cards need a second approver."""
    try:
        request.app.state.repo.review_photo(photo_id, body.ok, c.account)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    return {"ok": True}


# ------------------------------------------------------------------ ID cards
def _card_out(r, c, admin):
    """A card for JSON, with what this admin may do with it. The may_* values only decide which buttons are shown;
    the repo checks again when a button is used."""
    blockers, photo = r.print_blockers(c, admin), r.card_photo(c)
    return {"id": c.id, "card_no": c.card_no, "status": c.status, "person": r.name(c.person_id),
            "person_id": c.person_id, "design": c.design, "print_count": c.print_count,
            "layout": r.card_layout(c), "frozen": c.printed is not None,
            "may_print": not blockers, "print_blockers": blockers,
            "note": c.note, "held": c.held, "open_at": [x for x in r.open_elsewhere(c.person_id) if x["card_id"] == c.id] if c.status == "ended" else [],
            "photo": _photo(r, photo, admin) if photo else None,
            "stored_photo": r.photo_url(r.stored_photo(c.person_id)) if photo and photo.status == "new" else None,   # to compare with
            "visit": _visit(r, r.last_visit(c.person_id)) if r.last_visit(c.person_id) else None,
            "report": next(({"id": x["id"], "status": x["status"]} for x in r.security_reports if x["card_id"] == c.id), None),
            "may_approve": c.status == "ordered" and admin.person_id != c.person_id
                           and r.may_release(c, admin)
                           and (admin.person_id != c.ordered_by or (not r.needs_second_for_card(c.person_id) and not c.held)),
            "may_change_photo": c.status in ("ordered", "approved") and admin.person_id != c.person_id
                                and r.people[c.person_id].kind != "guest",
            "may_hand_over": c.status == "produced" and admin.person_id != c.person_id,
            "may_stop": c.status != "ended" and admin.person_id != c.person_id and r.may_release(c, admin),
            "org_agreement": r.org_cover(c.person_id),
            "consent": r.consent_state(c), "consent_missing": r.consent_missing(c), "consent_required": r.consent_required(c),
            "consent_shown": c.consent_shown.isoformat() if c.consent_shown else None, "consent_history": [
                {"at": x["at"].isoformat(), "gdpr": x["gdpr"], "ssl": x["ssl"], "unticked": x["unticked"], "withdrawn": x["withdrawn"], "how": x["how"],
                 "witness": x["witness"], "version": x["version"], "by_other": x["by_other"]} for x in c.consents]}


@router.get("/cards")
def card_queue(request: Request, c: Caller = Depends(admin_caller)):
    """Cards on their way: ordered, approved or printed but not yet handed over."""
    r = request.app.state.repo
    return [_card_out(r, x, c.account) for x in r.cards
            if x.status in ("ordered", "approved", "produced") and r.in_scope(c.account, x.person_id)]


# ------------------------------------------------- issue cards and give everyday access
@router.get("/grant-options")
def grant_options(request: Request, person: int | None = None, c: Caller = Depends(admin_caller)):
    """What this admin may give, for the forms: the places, and the zones at each. Issuers: public areas and parking at their
    site. The rules about cards and codes are those of the person's home site, or the default without a person."""
    r = request.app.state.repo
    known = person in r.people and r.may_see(c.account, person)
    p, places = r.policy_for(r._home(person) if known else None), r.grantable_places(c.account)
    return {"role": c.account.admin_role, "zones": r.grantable_zones(c.account), "places": places,
            "zones_at": {x: r.grantable_zones(c.account, x) for x in places}, "designs": r.issuable_designs(c.account),
            "second_approver_cards": p["second_approver_cards"], "issuer_enrolment": p["issuer_enrolment"],
            "second_approver_guests": p["second_approver_guests"],
            "second_approver_access": r.is_issuer(c.account) and p["second_approver_access"]}


class OrderIn(BaseModel):
    """days is needed for a temporary card. report_security and hold need a note."""
    reason: str = Field(pattern=r"^(new|lost|stolen|damaged|renewal)$")
    design: str | None = Field(default=None, max_length=30)
    days: int | None = Field(default=None, ge=1, le=365)      # temporary cards only
    note: str | None = Field(default=None, max_length=1000)   # staff only, never shown to the holder
    report_security: bool = False                             # something suspicious at the desk
    hold: bool = False                                        # hold the card until an admin approves
    photo_id: int | None = None                               # a new picture; without it the stored one is used


@router.post("/people/{pid}/cards")
def order_card(pid: int, body: OrderIn, request: Request, c: Caller = Depends(admin_caller)):
    """Issue or reissue a card. The rules are in DemoRepo.order_card()."""
    r = request.app.state.repo
    try:
        card = r.order_card(pid, c.account, body.reason, body.design, body.days, body.note, body.report_security, body.hold, body.photo_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (PermissionError, ValueError) as e:
        raise HTTPException(400, str(e))
    return _card_out(r, card, c.account)


class AccessIn(BaseModel):
    """The zone and place must be among the grant options."""
    zone: str = Field(max_length=60)
    place: str = Field(max_length=100)
    days: int = Field(ge=1, le=365)


@router.post("/people/{pid}/access")
def give_access(pid: int, body: AccessIn, request: Request, c: Caller = Depends(admin_caller)):
    """Give access at the desk. It may become a request, see DemoRepo.give_access()."""
    try:
        return request.app.state.repo.give_access(pid, body.zone, body.place, body.days, c.account)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ guests
@router.get("/guests")
def guests(request: Request, c: Caller = Depends(admin_caller)):
    """Open visits at the admin's sites, the 100 latest ended ones, and what each site allows."""
    r = request.app.state.repo
    vs = r.visits_for(c.account)
    return {"open": [_visit(r, v) for v in vs if not v.ended_at],
            "ended": [_visit(r, v) for v in vs if v.ended_at][:100],
            "may_register": r.may_register_guests(c.account), "today": today().isoformat(),
            "sites": [{"name": s, "max_days": p["guest_max_days"], "second_approver": p["second_approver_guests"],
                       "zones": r.grantable_zones(c.account, s)}
                      for s in r.site_names(c.account) if r.may_register_guests(c.account, s) for p in [r.policy_for(s)]]}


class GuestIn(BaseModel):
    """name for a new guest, or person_id for one who has been here before. host_person_id when the host was picked
    from SISAL; then the name comes from there."""
    name: str | None = Field(default=None, max_length=100)
    person_id: int | None = None
    company: str | None = Field(default=None, max_length=100)
    site: str = Field(max_length=100)
    host_name: str = Field(default="", max_length=100)
    host_person_id: int | None = None
    host_phone: str = Field(max_length=30)
    host_email: str | None = Field(default=None, max_length=254)    # for the notice that the card is issued
    guest_phone: str = Field(max_length=30)
    guest_email: str | None = Field(default=None, max_length=254)   # for the ticket
    last_day: date
    zones: list[str] = Field(default_factory=list, max_length=20)
    plate: str | None = Field(default=None, max_length=15)      # needed with parking, and only then


@router.post("/guests")
def register_guest(body: GuestIn, request: Request, tasks: BackgroundTasks, c: Caller = Depends(admin_caller)):
    """Register a guest with a temporary card and access. The rules are in DemoRepo.register_guest()."""
    r = request.app.state.repo
    try:
        v, _ = r.register_guest(c.account, body.site, body.host_name, body.host_phone, body.guest_phone, body.last_day, body.zones,
                                body.name, body.company, body.host_person_id, body.person_id, body.plate, body.host_email, body.guest_email)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    tasks.add_task(mailer.guest_consent, r, v.person_id)
    return _visit(r, v)


class ArrivedIn(BaseModel):
    """plate only when it differs from the pre-registered one."""
    plate: str | None = Field(default=None, max_length=15)


@router.post("/guests/{vid}/arrived")
def guest_arrived(vid: int, body: ArrivedIn, request: Request, tasks: BackgroundTasks, c: Caller = Depends(admin_caller)):
    """A pre-registered guest is at the desk: order the card and give the access."""
    r = request.app.state.repo
    try:
        card = r.guest_arrived(vid, c.account, body.plate)
        tasks.add_task(mailer.guest_consent, r, card.person_id)
        return _visit(r, r.visit(vid, c.account))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class CheckOutIn(BaseModel):
    """False when the guest left without giving the card back."""
    card_returned: bool


@router.post("/guests/{vid}/check-out")
def check_out(vid: int, body: CheckOutIn, request: Request, c: Caller = Depends(admin_caller)):
    """End the visit. The card and the access stop at once."""
    r = request.app.state.repo
    try:
        return _visit(r, r.end_visit(vid, c.account, body.card_returned))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))


@router.get("/scan/ticket/{code}")
def scan_ticket(code: str, request: Request, c: Caller = Depends(admin_caller)):
    """Staff scanned the ticket a guest got by e-mail: the visit, and whether the guest can be checked in now."""
    r = request.app.state.repo
    try:
        v = r.scan_ticket(code, c.account)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    return {"visit": _visit(r, v), "today": today().isoformat(),
            "may_check_in": r.visit_status(v) == "expected" and v.first_day <= today() and r.may_register_guests(c.account, v.site)}


@router.get("/scanner-test")
def scanner_test(c: Caller = Depends(admin_caller)):
    """The code for the scanner test. It has the characters that a wrong keyboard layout or Caps Lock changes, and none
    that are dead keys on a Swedish keyboard. It is no card and no ticket, so a scan of it does nothing else."""
    return {"text": SCANNER_TEST, "qr": qr_path(SCANNER_TEST)}


@router.get("/scan/{qr_ref}")
def staff_scan(qr_ref: str, request: Request, c: Caller = Depends(admin_caller)):
    """Staff opened the QR link on the admin host: the card with photo and the reason. Logged."""
    try:
        return request.app.state.repo.scan_staff(qr_ref, c.account)
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.get("/cards/{card_id}")
def card_detail(card_id: int, request: Request, c: Caller = Depends(admin_caller)):
    """One card with its layout."""
    r = request.app.state.repo
    try:
        card = r.card(card_id)
        if not r.in_scope(c.account, card.person_id):
            raise LookupError("No such card")
        return _card_out(r, card, c.account)
    except LookupError as e:
        raise HTTPException(404, str(e))


def _card_action(fn):
    """Run a card action, and turn its errors into HTTP answers."""
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    except (PermissionError, ValueError) as e:
        raise HTTPException(400, str(e))


class ApproveIn(BaseModel):
    """The picture that was on the screen. Needed when it is new."""
    photo_id: int | None = None


@router.post("/cards/{card_id}/approve")
def card_approve(card_id: int, request: Request, body: ApproveIn | None = None, c: Caller = Depends(admin_caller)):
    """Approve an ordered card, and with it a new picture."""
    r = request.app.state.repo
    _card_action(lambda: r.approve_card(card_id, c.account, body.photo_id if body else None))
    return _card_out(r, r.card(card_id), c.account)


@router.post("/cards/{card_id}/print")
def card_print(card_id: int, request: Request, c: Caller = Depends(admin_caller)):
    """Records the print and returns the frozen layout. The browser then prints it at CR80 size."""
    r = request.app.state.repo
    layout = _card_action(lambda: r.print_card(card_id, c.account))
    return {"layout": layout, "print_count": r.card(card_id).print_count}


# ---- consent from the holder
def _consent_card(r, card_id, admin):
    """The card, for an admin who may handle it. Raises LookupError or PermissionError."""
    card = r.card(card_id)
    if not r.in_scope(admin, card.person_id):
        raise LookupError("No such card")
    if admin.person_id == card.person_id:
        raise PermissionError("Nobody can handle their own card")
    return card


@router.get("/cards/{card_id}/consent")
def consent_text(card_id: int, request: Request, c: Caller = Depends(admin_caller)):
    """The text in both languages, to show on the desk's screen, and the guest's address if there is one."""
    r = request.app.state.repo
    card = _card_action(lambda: _consent_card(r, card_id, c.account))
    v = r.open_visit(card.person_id)
    return {"card_no": card.card_no, "design": card.design, "state": r.consent_state(card), "required": r.consent_required(card), "reply": r.reply_wait(card), "email": r.visit_contacts(v)["guest_email"] if v else None,
            "text": {lang: r.consent_text(card, lang) for lang in consent.LANGS}}


@router.post("/cards/{card_id}/consent/shown")
def consent_shown(card_id: int, request: Request, c: Caller = Depends(admin_caller)):
    """The desk has turned the text to the holder. Enough for a hand-over when no part must be ticked."""
    r = request.app.state.repo
    card = _card_action(lambda: _consent_card(r, card_id, c.account))
    if card.status == "ended":
        raise HTTPException(400, "The card has ended")
    if not card.consent_shown:
        r.note_consent_shown(card)
        r.log(c.account.username, "consent text shown", card.card_no, site=r._home(card.person_id))
    return _card_out(r, card, c.account)


class ConsentIn(BaseModel):
    """The holder's own answer to each part, given on the desk's screen. read: "I have read this", with nothing ticked."""
    gdpr: bool
    ssl: bool
    read: bool = False
    lang: str = Field(pattern="^(sv|en)$")


@router.post("/cards/{card_id}/consent")
def consent_answer(card_id: int, body: ConsentIn, request: Request, c: Caller = Depends(admin_caller)):
    """Save the answer. The signed-in admin is recorded as the witness."""
    r = request.app.state.repo
    _card_action(lambda: r.answer_consent(_consent_card(r, card_id, c.account), body.gdpr, body.ssl, body.lang, "desk", c.account, read=body.read))
    return _card_out(r, r.card(card_id), c.account)


@router.post("/cards/{card_id}/consent/link")
def consent_link(card_id: int, request: Request, c: Caller = Depends(admin_caller)):
    """A new link as a QR code, for the holder's own phone."""
    r = request.app.state.repo
    url = _card_action(lambda: r.new_consent_link(_consent_card(r, card_id, c.account), c.account, request.state.ip, "QR code"))
    r.log(c.account.username, "consent link shown", r.card(card_id).card_no, site=r._home(r.card(card_id).person_id))
    return {"qr": qr_path(url)}


class ConsentMailIn(BaseModel):
    """Where to send it. The address is used once and not saved."""
    to: str = Field(max_length=254)


@router.post("/cards/{card_id}/consent/mail")
def consent_mail(card_id: int, body: ConsentMailIn, request: Request, c: Caller = Depends(admin_caller)):
    """Send the text and a link to the holder. Waits for the mail server, so the desk sees whether it went."""
    r = request.app.state.repo
    card = _card_action(lambda: _consent_card(r, card_id, c.account))
    if card.status == "ended":
        raise HTTPException(400, "The card has ended")
    to = _card_action(lambda: clean_email(body.to, "the card holder"))
    out = mailer.send_consent(r, card, to, c.account, request.state.ip)
    r.log(c.account.username, "consent e-mail", f"{card.card_no}: {out}", site=r._home(card.person_id))
    return {"status": out}


class HandOverIn(BaseModel):
    """The ID document that was checked."""
    id_check: str = Field(pattern="^(passport|national_id|driving_licence)$")


class StopIn(BaseModel):
    """lost or stolen for a card in use, cancelled for a card on its way."""
    reason: str = Field(pattern=r"^(lost|stolen|cancelled)$")


@router.post("/cards/{card_id}/stop")
def stop_card(card_id: int, body: StopIn, request: Request, c: Caller = Depends(admin_caller)):
    """Stop a card at once, without ordering a new one."""
    r = request.app.state.repo
    return _card_action(lambda: _card_out(r, r.stop_card(card_id, c.account, body.reason), c.account))


@router.post("/cards/{card_id}/hand-over")
def card_hand_over(card_id: int, body: HandOverIn, request: Request, tasks: BackgroundTasks, c: Caller = Depends(admin_caller)):
    """Hand over a printed card. It starts to work now. For a guest, the person visited gets an e-mail."""
    r = request.app.state.repo
    card = _card_action(lambda: r.hand_over(card_id, c.account, body.id_check))
    tasks.add_task(mailer.card_handed_over, r, card.person_id)
    return _card_out(r, r.card(card_id), c.account)
