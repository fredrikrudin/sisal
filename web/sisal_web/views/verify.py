"""API for other systems: door controllers, reception tablets, partner gates. Cards first; driver permit clearances
and guests with their vehicles are further down, each with a key scope of its own.

    POST /api/verify/v1/active   {"qr": ...} or {"credential": ...} -> {"active": true}. Every key may ask this
    POST /api/verify/v1/card
    Authorization: Bearer svk_...
    {"qr": "<24 hex from the QR code>"}  or  {"credential": "<uuid from the NFC chip>"}
    optional: "door": <door id>  -> also says whether this card may open that door now

Answers active or not, the card number, and (when active) the valid-to date and the zones right
now. Never the name, the photo or the personnummer. Only clients with the 'reason' scope learn
why a card is not active (ended, blocked, expired ...). A key can be limited to some sites: then it knows only their doors,
guests and people. Whether a card is active is the same everywhere. Every check is logged with the client.

The card number alone is never accepted: it is printed on the card and easy to guess.
The browser's QR page (/api/scan) stays for people; this API is for machines, with a key each.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator

from ..repo import now
from ..seclog import origin

router = APIRouter(prefix="/api/verify/v1", tags=["verify"])


def verify_client(request: Request, authorization: str | None = Header(default=None)):
    """The system behind the bearer key. Raises 401 for a wrong key and 429 for too many requests."""
    st = request.app.state
    key = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
    client = st.repo.verify_client(key) if key.startswith("svk_") and len(key) < 100 else None
    if not client:                                    # wrong keys are limited per IP, so keys cannot be guessed
        if not st.scan_limiter.hit(f"verify-bad:{request.state.ip}"):
            raise HTTPException(429, "Too many requests")
        raise HTTPException(401, "A valid verification key is required", headers={"WWW-Authenticate": "Bearer"})
    if o := origin.get():
        o.who = client.who                             # for the security log
    if not st.verify_limiter.hit(f"verify:{client.id}"):
        raise HTTPException(429, "Too many requests for this client")
    client.last_used, client.checks = now(), client.checks + 1
    return client


def active_client(request: Request, client=Depends(verify_client)):
    """Every key. One that somebody outside looks after may ask once a second, all their keys together: anyone can register for one."""
    if client.holder_id and not request.app.state.active_limiter.hit(f"active:{client.holder_id}"):
        raise HTTPException(429, "Too many requests. Wait a minute")
    return client


def card_client(client=Depends(verify_client)):
    """A system whose key may check cards."""
    if "verify" not in client.scopes:
        raise HTTPException(403, "This key may not check cards")
    return client


class CardIn(BaseModel):
    """Exactly one of qr and credential."""
    qr: str | None = Field(default=None, pattern=r"^[0-9A-Fa-f]{24}$")
    credential: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

    @model_validator(mode="after")
    def one_of(self):
        """Refuse both, and neither."""
        if (self.qr is None) == (self.credential is None):
            raise ValueError("Send qr or credential, not both")
        return self


class VerifyIn(CardIn):
    """Perhaps with a door."""
    door: int | None = Field(default=None, ge=1)


@router.post("/active")
def active(body: CardIn, request: Request, client=Depends(active_client)):
    """Is this card active? The answer is only yes or no, also for a card that does not exist, and every key may ask. This is the only
    address here that nginx also serves on the public host."""
    return {"active": request.app.state.repo.verify_active(client, body.qr, body.credential)}


@router.post("/card")
def verify(body: VerifyIn, request: Request, client=Depends(card_client)):
    """Check one card. See the module text for the answer."""
    try:
        return request.app.state.repo.verify_card(client, body.qr, body.credential, body.door)
    except LookupError as e:
        raise HTTPException(404, str(e))


# ---------------------------------------------------------------- driver permit clearance from other systems
class PersonRef(BaseModel):
    """The person, by a directory account linked in SISAL. Never by name or personnummer."""
    entra_object_id: str | None = Field(default=None, max_length=40)
    ad_sid: str | None = Field(default=None, max_length=100)
    system: str | None = Field(default=None, max_length=50)
    external_id: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def one_of(self):
        """Exactly one way of naming the person."""
        given = [x for x in (self.entra_object_id, self.ad_sid, self.external_id) if x]
        if len(given) != 1 or (self.external_id and not self.system):
            raise ValueError("Send one of entra_object_id, ad_sid, or system + external_id")
        return self


class ClearanceApiIn(BaseModel):
    """valid_to is a date; the clearance ends as that day begins (UTC)."""
    person: PersonRef
    owner: str = Field(max_length=120, description='"site:<name>", "org:<id>" or "own"')
    level: str = Field(pattern=r"^[A-Za-z0-9ÅÄÖåäö]{1,3}$")
    cleared: bool = True
    valid_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.post("/permit-clearance")
def permit_clearance(body: ClearanceApiIn, request: Request, client=Depends(verify_client)):
    """POST /api/verify/v1/permit-clearance, for a training system: the person passed (or lost) a driver permit level.
    Needs a key with the 'permit_clearance' scope. Logged as api:<system name>. A lost level ends the permits that show it."""
    from datetime import datetime, timezone
    if "permit_clearance" not in client.scopes:
        raise HTTPException(403, "This key may not set driver permit clearances")
    r = request.app.state.repo
    p = body.person
    try:
        pid = (r.person_by_directory("entra", p.entra_object_id) if p.entra_object_id else
               r.person_by_directory("ad", p.ad_sid) if p.ad_sid else r.person_by_directory("other", p.external_id, p.system))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if pid is None:
        raise HTTPException(404, "No person is linked to that account")
    try:
        vt = datetime.fromisoformat(body.valid_to).replace(tzinfo=timezone.utc) if body.valid_to else None     # ValueError: no such day
        out = r.set_clearance(pid, body.owner, body.level.upper(), body.cleared, client.who, vt, sites=client.sites)
    except (LookupError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "cleared": out["cleared"], "level": body.level.upper(), "owner": body.owner}


# ---------------------------------------------------------------- guests and their vehicles
def guest_client(client=Depends(verify_client)):
    """A system whose key has the 'guests' scope. The answers hold names and phone numbers, so few should have it."""
    if "guests" not in client.scopes:
        raise HTTPException(403, "This key may not read guests")
    return client


@router.get("/guests")
def guests(request: Request, site: str | None = Query(default=None, max_length=100), client=Depends(guest_client)):
    """GET /api/verify/v1/guests, optionally ?site=Site North: everyone who is here or expected, whom they visit and
    their vehicle. The status values are those of DemoRepo.visit_status()."""
    from ..repo import last_day
    r = request.app.state.repo
    out = []
    for v in r.visits_open(client, site):
        plate = r.visit_plate(v)
        out.append({"ref": v.ref, "guest": r.name(v.person_id), "company": v.company, "site": v.site, "host": r.visit_host(v),
                    "status": r.visit_status(v), "first_day": v.first_day.isoformat(), "last_day": last_day(v).isoformat(),
                    "vehicle": {"plate": plate, "parking_allowed": r.parking_allowed(v)} if plate else None})
    return {"checked_at": now().isoformat(), "guests": out}


def vehicle_client(client=Depends(verify_client)):
    """A system whose key may look up vehicles. One that may read guests sees their vehicles there, so it may too."""
    if not {"vehicles", "guests"} & set(client.scopes):
        raise HTTPException(403, "This key may not look up vehicles")
    return client


class VehicleIn(BaseModel):
    """A number plate, as a camera or a person reads it. Spaces, dashes and case do not matter."""
    plate: str = Field(min_length=2, max_length=15)
    site: str | None = Field(default=None, max_length=100)


@router.post("/vehicle")
def vehicle(body: VehicleIn, request: Request, client=Depends(vehicle_client)):
    """POST /api/verify/v1/vehicle, for a barrier or a parking attendant: does this car belong to a guest?
    parking_allowed = the guest is here and may park. expected_today = pre-registered, but not at the desk yet.
    No names. An unknown car gets the same shape with both false."""
    from ..repo import last_day
    r = request.app.state.repo
    try:
        v = r.find_vehicle(client, body.plate, body.site)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"checked_at": now().isoformat(), "known": v is not None, "parking_allowed": bool(v and r.parking_allowed(v)),
            "expected_today": bool(v and r.expected_today(v)), "site": v.site if v else None,
            "last_day": last_day(v).isoformat() if v else None}
