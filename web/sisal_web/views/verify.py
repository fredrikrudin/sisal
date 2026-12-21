"""Card verification API for other systems: door controllers, reception tablets, partner gates.

    POST /api/verify/v1/card
    Authorization: Bearer svk_...
    {"qr": "<24 hex from the QR code>"}  or  {"credential": "<uuid from the NFC chip>"}
    optional: "door": <door id>  -> also says whether this card may open that door now

Answers active or not, the card number, and (when active) the valid-to date and the zones right
now. Never the name, the photo or the personnummer. Only clients with the 'reason' scope learn
why a card is not active (ended, blocked, expired ...). Every check is logged with the client.

The card number alone is never accepted: it is printed on the card and easy to guess.
The browser's QR page (/api/scan) stays for people; this API is for machines, with a key each.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/api/verify/v1", tags=["verify"])


def verify_client(request: Request, authorization: str | None = Header(default=None)):
    st = request.app.state
    key = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
    client = st.repo.verify_client(key) if key.startswith("svk_") and len(key) < 100 else None
    if not client:                                    # wrong keys are limited per IP, so keys cannot be guessed
        if not st.scan_limiter.hit(f"verify-bad:{request.state.ip}"):
            raise HTTPException(429, "Too many requests")
        raise HTTPException(401, "A valid verification key is required", headers={"WWW-Authenticate": "Bearer"})
    if not st.verify_limiter.hit(f"verify:{client.id}"):
        raise HTTPException(429, "Too many requests for this client")
    return client


class VerifyIn(BaseModel):
    qr: str | None = Field(default=None, pattern=r"^[0-9A-Fa-f]{24}$")
    credential: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
    door: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def one_of(self):
        if (self.qr is None) == (self.credential is None):
            raise ValueError("Send qr or credential, not both")
        return self


@router.post("/card")
def verify(body: VerifyIn, request: Request, client=Depends(verify_client)):
    try:
        return request.app.state.repo.verify_card(client, body.qr, body.credential, body.door)
    except LookupError as e:
        raise HTTPException(404, str(e))
