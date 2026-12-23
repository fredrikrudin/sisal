"""Customer view: a partner organisation sees its agreement, its staff, its orders and its costs.
It can register people and order access, but never grant access (design concept, chapter 6)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..deps import Caller, customer_caller
from .settings import OrgTermsIn, org_action

router = APIRouter(prefix="/api/customer")


@router.get("/overview")
def overview(request: Request, c: Caller = Depends(customer_caller)):
    """Everything the customer pages show, for their own company only."""
    r = request.app.state.repo
    org = r.orgs[c.account.org_id]
    staff = r.staff_of(org.id)
    ids = {p.id for p in staff}
    return {
        "org": {"name": org.name, "agreement_ends": org.agreement_ends.isoformat(), "max_people": org.max_people,
                "zones": org.zones, "cost_center": org.cost_center,
                "sites": [{"name": s, "zones": [z for z in org.zones if z in r.zones_at(s)]} for s in org.sites]},
        "staff": [{"id": p.id, "name": r.name(p.id), "site": p.home_site, "blocked": p.blocked,
                   "cards": [{"card_no": x.card_no, "status": x.status, "valid_to": x.valid_to.isoformat()} for x in r.cards_of(p.id)],
                   "zones": [x.zone for x in r.rights_of(p.id)]} for p in staff],
        "orders": [{"id": q.id, "person": r.name(q.person_id), "what": q.what, "place": q.place, "status": q.status,
                    "created_at": q.created_at.isoformat()} for q in r.requests if q.person_id in ids],
        "costs": r.costs_of(org.id),
        "agreement": r.org_state(str(org.id)),
    }


@router.get("/agreement")
def agreement(request: Request, c: Caller = Depends(customer_caller)):
    """The company's agreement about personal data and security: the text, how it stands, and its history."""
    r, org = request.app.state.repo, str(c.account.org_id)
    return {"ref": org, "name": r.org_title(org), "own": False, "people": r.org_people(org), **r.org_state(org), **r.org_terms(org),
            "history": [{**x, "by": None} if x["how"] == "admin" else x for x in r.org_history(org)]}      # no names of admin accounts


@router.post("/agreement")
def accept_agreement(body: OrgTermsIn, request: Request, c: Caller = Depends(customer_caller)):
    """Accept for the own company. It covers all its people from now on."""
    return org_action(lambda: request.app.state.repo.accept_org_terms(c.account, str(c.account.org_id), **body.model_dump()))


@router.post("/agreement/end")
def end_agreement(request: Request, c: Caller = Depends(customer_caller)):
    """End the own company's agreement."""
    return org_action(lambda: request.app.state.repo.end_org_terms(c.account, str(c.account.org_id)))


class StaffIn(BaseModel):
    """The zone and the site must be part of the company's agreement. Without a site, the first one."""
    name: str = Field(min_length=2, max_length=100)
    zone: str = Field(min_length=2, max_length=60)
    site: str | None = Field(default=None, max_length=60)


@router.post("/staff")
def register(body: StaffIn, request: Request, c: Caller = Depends(customer_caller)):
    """Register a new staff member. This creates a request that an admin decides on."""
    try:
        q = request.app.state.repo.register_staff(c.account.org_id, body.name.strip(), c.account.person_id, body.zone, body.site)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    request.app.state.repo.log(c.account.username, "staff registered", f"request #{q.id}", site=request.app.state.repo.site_of(q.place))
    return {"request_id": q.id, "status": q.status}
