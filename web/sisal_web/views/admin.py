"""Admin view: people, cards, approvals, blocks and logs. Admin host only, passkey only."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..deps import Caller, admin_caller

router = APIRouter(prefix="/api/admin")


def _person(r, p, full=False):
    out = {"id": p.id, "name": r.name(p.id), "kind": p.kind, "home_site": p.home_site, "blocked": p.blocked,
           "org": r.orgs[p.org_id].name if p.org_id else None, "has_pnr": p.pnr_enc is not None}
    if full:
        out["cards"] = [{"id": c.id, "card_no": c.card_no, "status": c.status, "design": c.design,
                         "valid_to": c.valid_to.isoformat(), "end_reason": c.end_reason} for c in r.cards_of(p.id)]
        out["rights"] = [{"zone": x.zone, "place": x.place, "valid_to": x.valid_to.isoformat()} for x in r.rights_of(p.id)]
        out["events"] = [{"at": e.at.isoformat(), "door": e.door, "result": e.result, "reason": e.reason}
                         for e in r.events_of(p.id, 20)]
    return out


@router.get("/dashboard")
def dashboard(request: Request, c: Caller = Depends(admin_caller)):
    r = request.app.state.repo
    return {"pending": len(r.pending_requests()),
            "blocked": sum(p.blocked for p in r.people.values()),
            "active_cards": sum(x.status == "active" for x in r.cards),
            "denied_today": sum(e.result == "deny" for e in r.events),
            "unreviewed_emergency": sum(not s["reviewed_by"] for s in r.emergency_sessions),
            "recent": [{"at": e.at.isoformat(), "person": r.name(e.person_id) if e.person_id else "Unknown card",
                        "door": e.door, "result": e.result, "reason": e.reason} for e in list(reversed(r.events))[:10]]}


@router.get("/people")
def people(request: Request, q: str = Query("", max_length=100), c: Caller = Depends(admin_caller)):
    r = request.app.state.repo
    return [_person(r, p) for p in r.search_people(q)][:100]


@router.get("/people/{pid}")
def person(pid: int, request: Request, c: Caller = Depends(admin_caller)):
    r = request.app.state.repo
    p = r.people.get(pid)
    if not p:
        raise HTTPException(404, "No such person")
    return _person(r, p, full=True)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=10, max_length=200)


@router.post("/people/{pid}/pnr")
def read_pnr(pid: int, body: ReasonIn, request: Request, c: Caller = Depends(admin_caller)):
    try:
        return {"pnr": request.app.state.repo.read_pnr(c.account, pid, body.reason)}
    except (PermissionError, LookupError, KeyError) as e:
        raise HTTPException(400, str(e))


class BlockIn(BaseModel):
    blocked: bool
    reason: str = Field(default="", max_length=200)


@router.post("/people/{pid}/block")
def block(pid: int, body: BlockIn, request: Request, c: Caller = Depends(admin_caller)):
    r = request.app.state.repo
    if pid not in r.people:
        raise HTTPException(404, "No such person")
    try:
        r.set_block(pid, body.blocked, c.account, body.reason)
    except (PermissionError, ValueError) as e:
        raise HTTPException(400, str(e))
    if body.blocked:      # a blocked person is signed out everywhere at once
        for a in r.accounts.values():
            if a.person_id == pid:
                request.app.state.sessions.drop_account(a.id)
    return {"ok": True}


@router.get("/requests")
def requests(request: Request, c: Caller = Depends(admin_caller)):
    r = request.app.state.repo
    return [{"id": q.id, "person": r.name(q.person_id), "what": q.what, "place": q.place, "reason": q.reason,
             "requested_by": r.name(q.requested_by), "cost_center": q.cost_center, "status": q.status,
             "created_at": q.created_at.isoformat(),
             "own": c.account.person_id in (q.person_id, q.requested_by)} for q in reversed(r.requests)]


class DecideIn(BaseModel):
    approve: bool


@router.post("/requests/{qid}")
def decide(qid: int, body: DecideIn, request: Request, c: Caller = Depends(admin_caller)):
    try:
        q = request.app.state.repo.decide(qid, body.approve, c.account)
    except (PermissionError, LookupError) as e:
        raise HTTPException(400, str(e))
    return {"id": q.id, "status": q.status}


@router.get("/log")
def log(request: Request, c: Caller = Depends(admin_caller)):
    r = request.app.state.repo
    return {"changes": [{**a, "at": a["at"].isoformat()} for a in reversed(r.audit)][:200],
            "sensitive_reads": [{**a, "at": a["at"].isoformat(), "person": r.name(a["person"])}
                                for a in reversed(r.sensitive_reads)][:200]}
