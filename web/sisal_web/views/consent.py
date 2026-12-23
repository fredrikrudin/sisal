"""The consent page behind the link in the e-mail or the QR code at the desk. Public host, no sign-in.

The link holds 192 random bits after the #. The page sends them in the body, so they never end up in an address or a log.
The answer says which card it is about, but never the holder's name or anything else about them.

Whoever has the link can answer, also the admin who made it. What points to that is logged, see link_doubt() in repo.py."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import consent
from ..deps import current

router = APIRouter(prefix="/api/consent", tags=["consent"])


class LinkIn(BaseModel):
    """The secret from the link."""
    link: str = Field(min_length=20, max_length=64)


class AnswerIn(LinkIn):
    """The holder's answer to each part. Both false after a yes is a withdrawal. read: "I have read this", with nothing ticked."""
    gdpr: bool
    ssl: bool
    read: bool = False
    lang: str = Field(pattern="^(sv|en)$")


def _card(request: Request, link: str):
    """The card behind a link, the link, and what says that somebody else than the holder uses it. At most 30 tries a minute
    per address."""
    if not request.app.state.scan_limiter.hit(f"consent:{request.state.ip}"):
        raise HTTPException(429, "Too many tries. Wait a minute")
    r = request.app.state.repo
    try:
        card, x = r.card_by_consent_link(link)
    except LookupError as e:
        raise HTTPException(404, str(e))
    _, s = current(request)
    return card, x, r.link_doubt(card, x, request.state.ip, r.accounts.get(s.account_id) if s and s.stage == "full" else None)


@router.post("/view")
def view(body: LinkIn, request: Request):
    """The text in both languages, and the latest answer. Reading it answers nothing."""
    r = request.app.state.repo
    card, _, doubt = _card(request, body.link)
    if not doubt:                                        # perhaps the admin who made the link, looking at it
        r.note_consent_shown(card)
    state = {k: v for k, v in r.consent_state(card).items() if k != "witness"}      # no staff names on a public page
    return {"card_no": card.card_no, "design": card.design, "state": state, "required": r.consent_required(card),
            "text": {lang: r.consent_text(card, lang) for lang in consent.LANGS}}


@router.post("/answer")
def answer(body: AnswerIn, request: Request):
    """Save the answer with the card."""
    card, link, doubt = _card(request, body.link)
    try:
        return request.app.state.repo.answer_consent(card, body.gdpr, body.ssl, body.lang, "link", link=link, by_other=doubt, read=body.read)
    except ValueError as e:
        raise HTTPException(400, str(e))
