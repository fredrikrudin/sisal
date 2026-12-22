"""User view: the card holder's own cards, access, requests and log. Only their own data."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..deps import Caller, user_caller

router = APIRouter(prefix="/api/user")


def _card(c):
    """A card for JSON, without the internal steps behind it."""
    return {"id": c.id, "card_no": c.card_no, "design": c.design, "status": c.status,
            "valid_to": c.valid_to.isoformat(), "end_reason": c.end_reason}


@router.get("/overview")
def overview(request: Request, c: Caller = Depends(user_caller)):
    """Everything the user pages show, for the signed-in person only."""
    r, pid = request.app.state.repo, c.account.person_id
    return {"name": r.name(pid),
            "cards": [_card(x) for x in r.cards_of(pid)],
            "rights": [{"zone": x.zone, "place": x.place, "valid_to": x.valid_to.isoformat(), "mfa": x.min_factors > 1}
                       for x in r.rights_of(pid)],
            "requests": [{"id": x.id, "what": x.what, "place": x.place, "status": x.status,
                          "created_at": x.created_at.isoformat()} for x in r.requests_of(pid)],
            "events": [{"at": e.at.isoformat(), "door": e.door, "result": e.result} for e in r.events_of(pid, 20)]}


class ReportIn(BaseModel):
    """Which card, and what happened to it."""
    card_id: int
    reason: str = Field(pattern="^(lost|stolen|damaged)$")


@router.post("/cards/report")
def report(body: ReportIn, request: Request, c: Caller = Depends(user_caller)):
    """Report your own card. It stops at once."""
    try:
        card = request.app.state.repo.report_card(c.account.person_id, body.card_id, body.reason, c.account.username)
    except (LookupError, ValueError) as e:
        raise HTTPException(400, str(e))
    return _card(card)


class RequestIn(BaseModel):
    """Ask for a zone at a place, and say why."""
    zone: str = Field(min_length=2, max_length=60)
    place: str = Field(min_length=2, max_length=60)
    reason: str = Field(min_length=5, max_length=300)


@router.post("/requests")
def new_request(body: RequestIn, request: Request, c: Caller = Depends(user_caller)):
    """Ask for access. An admin decides."""
    r = request.app.state.repo
    if body.zone not in {z["name"] for z in r.zones()} or body.place not in {l["name"] for l in r.locations}:
        raise HTTPException(400, "Unknown zone or place")
    q = r.add_request(c.account.person_id, f"Access: {body.zone}", body.place, body.reason, c.account.person_id)
    return {"id": q.id, "status": q.status}


@router.get("/catalog")
def catalog(request: Request, c: Caller = Depends(user_caller)):
    """The zones and places to choose from: the organisation and its sites."""
    r = request.app.state.repo
    return {"zones": [z["name"] for z in r.zones()], "places": [l["name"] for l in r.locations if l["level"] <= 1]}


@router.get("/cards/{card_id}/preview")
def preview(card_id: int, request: Request, c: Caller = Depends(user_caller)):
    """Your own card only, as it looks (or will look). For viewing; it cannot be printed from here."""
    r = request.app.state.repo
    card = next((x for x in r.cards_of(c.account.person_id) if x.id == card_id), None)
    if not card:
        raise HTTPException(404, "No such card")
    return {"layout": r.card_layout(card), "status": card.status}
