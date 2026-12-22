"""What anyone sees when they scan the QR code on a card (scan_card() in card_scan.sql).

No sign-in: a guard, a receptionist or a colleague checks the card with their phone camera.
The answer is the same shape for ended, blocked and unknown cards, and never shows the name,
the photo or why a card is not active. The code is 96 random bits, so cards cannot be guessed."""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/scan", tags=["scan"])
REF = re.compile(r"^[0-9A-Fa-f]{24}$")


@router.get("/{qr_ref}")
def scan(qr_ref: str, request: Request):
    """Check a card by its QR code. At most 30 checks a minute per address."""
    if not request.app.state.scan_limiter.hit(f"scan:{request.state.ip}"):
        raise HTTPException(429, "Too many checks. Wait a minute")
    if not REF.match(qr_ref):
        raise HTTPException(404, "Not a SISAL card code")
    return request.app.state.repo.scan(qr_ref)
