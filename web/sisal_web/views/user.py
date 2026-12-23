"""User view: the card holder's own cards, access, requests and log. Only their own data."""
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import consent, mailer
from ..deps import Caller, user_caller
from ..repo import KEEP_DAYS, last_day, today
from ..schedule import week_number

router = APIRouter(prefix="/api/user")


def _card(r, c):
    """A card for JSON, with the holder's latest consent, without the internal steps behind it."""
    return {"id": c.id, "card_no": c.card_no, "design": c.design, "status": c.status,
            "valid_to": c.valid_to.isoformat(), "end_reason": c.end_reason,
            "consent": r.consent_state(c)}


def _card_time(r, pid):
    """The person's coming time to get a card, if the desk has booked one."""
    at = r.next_booking(pid)
    return {"day": at[1].day.isoformat(), "week": week_number(at[1].day, r.policy["week_start"]), "time": f"{at[1].start:%H:%M}", "place": at[0].place, "site": at[0].site} if at else None


@router.get("/overview")
def overview(request: Request, c: Caller = Depends(user_caller)):
    """Everything the user pages show, for the signed-in person only."""
    r, pid = request.app.state.repo, c.account.person_id
    return {"name": r.name(pid),
            "cards": [_card(r, x) for x in r.cards_of(pid)],
            "rights": [{"zone": x.zone, "place": x.place, "valid_to": x.valid_to.isoformat(), "mfa": x.min_factors > 1}
                       for x in r.rights_of(pid)],
            "card_time": _card_time(r, pid),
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
    return _card(request.app.state.repo, card)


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
    try:
        q = r.add_request(c.account.person_id, f"Access: {body.zone}", body.place, body.reason, c.account.person_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": q.id, "status": q.status}


@router.get("/catalog")
def catalog(request: Request, c: Caller = Depends(user_caller)):
    """The places to choose from, the organisation and its sites, and the zones that are used at each."""
    r = request.app.state.repo
    places = [l["name"] for l in r.locations if l["level"] <= 1]
    return {"zones": [z["name"] for z in r.zones()], "places": places, "zones_at": {p: r.zones_at(p) for p in places},
            "home_site": r.people[c.account.person_id].home_site}


@router.get("/cards/{card_id}/preview")
def preview(card_id: int, request: Request, c: Caller = Depends(user_caller)):
    """Your own card only, as it looks (or will look). For viewing; it cannot be printed from here."""
    r = request.app.state.repo
    card = next((x for x in r.cards_of(c.account.person_id) if x.id == card_id), None)
    if not card:
        raise HTTPException(404, "No such card")
    return {"layout": r.card_layout(card), "status": card.status}


# ------------------------------------------------------------------ consent for my cards
def _own_card(r, pid, card_id):
    """One of the person's own cards, or 404."""
    card = next((x for x in r.cards_of(pid) if x.id == card_id), None)
    if not card:
        raise HTTPException(404, "No such card")
    return card


@router.get("/cards/{card_id}/consent")
def consent_text(card_id: int, request: Request, c: Caller = Depends(user_caller)):
    """The consent text for my card in both languages, and my latest answer."""
    r = request.app.state.repo
    card = _own_card(r, c.account.person_id, card_id)
    r.note_consent_shown(card)
    return {"card_no": card.card_no, "design": card.design, "state": r.consent_state(card), "required": r.consent_required(card),
            "text": {lang: r.consent_text(card, lang) for lang in consent.LANGS}}


class ConsentIn(BaseModel):
    """My answer to each part. Both false after a yes is a withdrawal. read: "I have read this", with nothing ticked."""
    gdpr: bool
    ssl: bool
    read: bool = False
    lang: str = Field(pattern="^(sv|en)$")


@router.post("/cards/{card_id}/consent")
def consent_answer(card_id: int, body: ConsentIn, request: Request, c: Caller = Depends(user_caller)):
    """Save my answer with the card."""
    r = request.app.state.repo
    card = _own_card(r, c.account.person_id, card_id)
    try:
        return r.answer_consent(card, body.gdpr, body.ssl, body.lang, "signed_in", read=body.read)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ my guests
def _hosted(r, v):
    """A visit for the person visited: their guest, the days, and whether a card has been issued."""
    card = next((c for c in reversed(r.cards_of(v.person_id)) if c.status != "ended"), None) if v is r.last_visit(v.person_id) else None
    return {"id": v.id, "person_id": v.person_id, "guest": r.name(v.person_id), "company": v.company, "site": v.site,
            "first_day": v.first_day.isoformat(), "last_day": last_day(v).isoformat(), "status": r.visit_status(v),
            "plate": r.visit_plate(v), "preregistered": v.preregistered, "host_answer": v.host_answer,
            "needs_answer": bool(v.arrived_at and not v.ended_at and v.host_answer is None),
            "guest_phone": r.visit_contacts(v)["guest_phone"], "guest_email": r.visit_contacts(v)["guest_email"],
            "keep_days": v.keep_days, "delete_at": at.isoformat() if (at := r.delete_at(v)) else None,
            "ticket": v.mails.get("ticket"), "card_no": card.card_no if card else None}


@router.get("/guests")
def my_guests(request: Request, c: Caller = Depends(user_caller)):
    """The people who visit me, the latest 50, and what the form needs."""
    r = request.app.state.repo
    mine = r.hosted(c.account.person_id)
    last = next((v for v in mine if v.preregistered), None)      # my own details, as I gave them last
    return {"visits": [_hosted(r, v) for v in mine[:50]], "may_preregister": r.may_preregister(c.account),
            "sites": [s for s in r.site_names() if r.may_preregister(c.account, s)], "home_site": r.people[c.account.person_id].home_site,
            "today": today().isoformat(), "max_days": {s: r.policy_for(s)["guest_max_days"] for s in r.site_names()}, "keep_choices": KEEP_DAYS,
            "phone": r.visit_host(last)["phone"] if last else "", "email": r.visit_contacts(last)["host_email"] if last else ""}


class PreregisterIn(BaseModel):
    """name for a new guest, or person_id for one of my earlier guests. plate when they need parking."""
    name: str | None = Field(default=None, max_length=100)
    person_id: int | None = None
    company: str | None = Field(default=None, max_length=100)
    site: str = Field(max_length=100)
    phone: str = Field(max_length=30)             # mine
    email: str = Field(max_length=254)
    guest_phone: str = Field(max_length=30)
    guest_email: str = Field(max_length=254)      # the ticket goes here
    first_day: date
    last_day: date
    plate: str | None = Field(default=None, max_length=15)
    keep_days: int | None = None                  # for a recurring guest; None = as before, or the default


def _guest_action(r, fn):
    """Run a guest action, and turn its errors into HTTP answers."""
    try:
        return _hosted(r, fn())
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/guests")
def preregister(body: PreregisterIn, request: Request, tasks: BackgroundTasks, c: Caller = Depends(user_caller)):
    """Register a guest before they come, and send them a ticket. The rules are in DemoRepo.preregister_guest()."""
    r = request.app.state.repo

    def add():
        """Save the visit, then send the ticket after the answer."""
        v = r.preregister_guest(c.account, body.site, body.phone, body.email, body.guest_phone, body.guest_email, body.first_day,
                                body.last_day, body.name, body.company, body.plate, body.person_id, body.keep_days)
        tasks.add_task(mailer.send, r, v, "ticket")
        return v
    return _guest_action(r, add)


class KeepIn(BaseModel):
    """One of KEEP_DAYS in repo.py."""
    days: int


@router.post("/guests/{vid}/keep")
def keep(vid: int, body: KeepIn, request: Request, c: Caller = Depends(user_caller)):
    """How long the details of a recurring guest of mine are kept after a visit."""
    r = request.app.state.repo
    return _guest_action(r, lambda: r.keep_guest(c.account, vid, body.days))


class AnswerIn(BaseModel):
    """False means: I do not know this guest."""
    known: bool


@router.post("/guests/{vid}/answer")
def answer(vid: int, body: AnswerIn, request: Request, c: Caller = Depends(user_caller)):
    """Acknowledge that my guest has a card and how long it lasts, or say that I do not know them."""
    r = request.app.state.repo
    return _guest_action(r, lambda: r.host_answers(c.account, vid, body.known))


@router.post("/guests/{vid}/cancel")
def cancel(vid: int, request: Request, tasks: BackgroundTasks, c: Caller = Depends(user_caller)):
    """Cancel a guest who has not come yet. They are told, if they had a ticket."""
    r = request.app.state.repo

    def end():
        """Cancel, then send the mail after the answer."""
        v = r.cancel_visit(c.account, vid)
        if v.mails.get("ticket") == "sent":
            tasks.add_task(mailer.send, r, v, "cancelled")
        return v
    return _guest_action(r, end)
