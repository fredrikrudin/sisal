"""Company name and logo. Anyone may read them (the sign-in page shows the logo);
only an admin of every site with the setup right may change them (admin host, passkey)."""
from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..branding import make_logo
from ..deps import Caller, org_settings_caller

public = APIRouter(prefix="/api/branding", tags=["branding"])
setup = APIRouter(prefix="/api/settings/branding", tags=["branding"])


def _out(r) -> dict:
    """The branding for JSON. The pictures have their own URLs."""
    l = r.logo
    return {"company": r.card_text.get("company", ""), "scale": r.branding["scale"], "card_style": r.branding["card_style"],
            "logo": {"version": l.version, "width": l.width, "height": l.height, "updated_by": l.updated_by,
                     "updated_at": l.updated_at.isoformat()} if l else None}


@public.get("")
def branding(request: Request):
    """Company name, scale and logo version. No sign-in needed."""
    return _out(request.app.state.repo)


@public.get("/logo/{variant}.png")
def logo(variant: str, request: Request):
    """The picture itself. variant is web, card or card-white."""
    l = request.app.state.repo.logo
    data = {"web": l.web, "card": l.card, "card-white": l.card_white}.get(variant) if l else None
    if data is None:
        raise HTTPException(404, "No logo")
    # The URL carries ?v=<version>, so a new logo is a new URL and the old one may be cached for good
    return Response(data, media_type="image/png", headers={"Cache-Control": "public, max-age=31536000, immutable",
                                                           "Content-Disposition": "inline"})


class BrandingIn(BaseModel):
    """scale is a percentage, used on the web pages and on the card."""
    company: str = Field(min_length=1, max_length=40)
    scale: int = Field(ge=50, le=100)
    card_style: str = Field(pattern=r"^(white|colour)$")


@setup.post("")
def update(body: BrandingIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Change the company name, the scale and the card style."""
    r = request.app.state.repo
    r.card_text["company"] = body.company.strip()
    r.branding.update(scale=body.scale, card_style=body.card_style)
    r.log(c.account.username, "branding changed", f"{body.company.strip()}, {body.scale} %, {body.card_style}")
    return _out(r)


class LogoIn(BaseModel):
    """A data: URL is also accepted."""
    image: str = Field(max_length=3 * 1024 * 1024)     # base64 of the file


@setup.post("/logo")
def upload(body: LogoIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Replace the logo. The file is decoded and encoded again, see branding.py."""
    r = request.app.state.repo
    try:
        data = base64.b64decode(body.image.split(",", 1)[-1], validate=True)
        r.logo = make_logo(data, c.account.username)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(400, str(e) if isinstance(e, ValueError) and not isinstance(e, binascii.Error) else "Not a valid file")
    r.log(c.account.username, "logo uploaded", r.logo.version)
    return _out(r)


@setup.post("/logo/delete")
def delete(request: Request, c: Caller = Depends(org_settings_caller)):
    """Remove the logo. The company name is shown instead."""
    r = request.app.state.repo
    if not r.logo:
        raise HTTPException(404, "No logo")
    r.logo = None
    r.log(c.account.username, "logo deleted")
    return _out(r)
