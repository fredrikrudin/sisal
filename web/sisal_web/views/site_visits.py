"""Visitor cards that a site hands out while it cannot reach SISAL, and the review afterwards. The rules are in site_visits.py.
The site sends the visits to POST /api/site/v1/visits, which is in site_link.py with its other addresses."""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..deps import Caller, full_admin_caller
from .settings import _run

router = APIRouter(prefix="/api/admin/offline-visits")


@router.get("")
def everything(request: Request, c: Caller = Depends(full_admin_caller)):
    """The visits and the cards at the admin's sites. Opening it is logged, since it has names."""
    r = request.app.state.repo
    visits = r.offline_visits(c.account)
    if visits:
        r.log(c.account.username, "offline visits opened", f"{len(visits)} visits", category="read")
    return {"visits": visits, "sites": r.site_names(c.account),
            "cards": [{k: x[k] for k in ("ref", "site", "card_no", "added_by", "added_at", "retired_at")} for x in r.visitor_cards if r.place_in_scope(c.account, x["site"])]}


class CardIn(BaseModel):
    """The number that is printed on the card."""
    site: str = Field(max_length=60)
    card_no: str = Field(min_length=3, max_length=20)


@router.post("/cards")
def add(body: CardIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Add a blank card to a site."""
    _run(lambda: request.app.state.repo.add_visitor_card(c.whole, body.site, body.card_no))
    return {"ok": True}


@router.post("/cards/{ref}/retire")
def retire(ref: str, request: Request, c: Caller = Depends(full_admin_caller)):
    """The card is lost or worn out."""
    _run(lambda: request.app.state.repo.retire_visitor_card(c.whole, ref))
    return {"ok": True}


class ReviewIn(BaseModel):
    """note is required when something was not in order."""
    in_order: bool
    note: str = Field(default="", max_length=200)


@router.post("/{ref}/review")
def review(ref: str, body: ReviewIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Say whether a visit was in order."""
    _run(lambda: request.app.state.repo.review_visit(c.whole, ref, body.in_order, body.note))
    return {"ok": True}
