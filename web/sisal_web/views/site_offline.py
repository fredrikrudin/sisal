"""Site servers: how each is doing, for the admins of the site. The rules are in site_offline.py."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import mailer
from ..deps import Caller, admin_caller, full_admin_caller, settings_caller
from .backup import fresh_caller
from .settings import _own_site, _run

router = APIRouter()


@router.get("/api/admin/site-status")
def status(request: Request, c: Caller = Depends(full_admin_caller)):
    """The servers at the admin's sites."""
    st = request.app.state
    return {"sites": st.repo.site_status(c.account), "may_let_in": c.whole.may_setup and st.repo.everywhere(c.whole), "may_plan": c.whole.may_setup,
            "pretend": {p.node: p.online for p in st.pretend.values()}}


class ToldIn(BaseModel):
    """A card that was stopped at the site after a call."""
    site: str = Field(max_length=60)
    card_id: int


@router.post("/api/admin/site-status/told")
def told(body: ToldIn, request: Request, c: Caller = Depends(admin_caller)):
    """Note that the card has been stopped there. For issuers too, since they are the ones who call."""
    _run(lambda: request.app.state.repo.tell_site(c.whole, body.site, body.card_id))
    return {"ok": True}


class OutageIn(BaseModel):
    """0 hours ends it."""
    site: str = Field(max_length=60)
    hours: int = Field(ge=0, le=72)
    reason: str = Field(default="", max_length=200)


@router.post("/api/settings/site-outage")
def outage(body: OutageIn, request: Request, c: Caller = Depends(settings_caller)):
    """A planned outage."""
    _run(lambda: request.app.state.repo.plan_outage(c.whole, body.site, body.hours, body.reason))
    return {"ok": True}


class LetInIn(BaseModel):
    """reason: how the admin knows that it is the right server."""
    site: str = Field(max_length=60)
    reason: str = Field(max_length=200)


@router.post("/api/settings/site-let-in")
def let_in(body: LetInIn, request: Request, c: Caller = Depends(fresh_caller)):
    """Let a server that was away for long in again. Needs a passkey proven in the last five minutes."""
    _run(lambda: request.app.state.repo.let_in(c.whole, body.site, body.reason))
    return {"ok": True}


class PlugIn(BaseModel):
    """node: the name of the pretend server."""
    node: str = Field(max_length=30)
    online: bool


@router.post("/api/settings/site-plug")
def plug(body: PlugIn, request: Request, c: Caller = Depends(settings_caller)):
    """Demo only: pull out the network cable of a pretend site server, or put it back."""
    st = request.app.state
    p = next((p for p in st.pretend.values() if p.node == body.node), None)
    s = next((s for s in st.repo.sites if s["node"] == body.node), None)
    if st.settings.mode != "demo" or not p or not s or not st.repo.place_in_scope(c.whole, s["name"]):
        raise HTTPException(404, "Not found")
    p.online = body.online
    if p.online:
        _run(p.sync)
    return {"ok": True}


# ---- the alarm by e-mail (site_alarm.py)
class AlarmIn(BaseModel):
    """site: empty for the list about every site."""
    site: str | None = Field(default=None, max_length=100)
    enabled: bool
    recipients: list[Annotated[str, Field(max_length=254)]] = Field(max_length=50)
    after: str = Field(pattern=r"^(offline|down)$")
    cards: bool
    back: bool


def _alarm(r, site):
    """One list for JSON. every_on: whether the list about every site is on, without saying who is on it."""
    return {"site": site, **r.alarm_settings(site), "every_on": r.alarm_settings(None)["enabled"], "mail_ready": bool(r.smtp.get("host")) or site in r.site_smtp}


@router.get("/api/settings/site-alarm")
def alarm(request: Request, site: str | None = Query(default=None, max_length=100), c: Caller = Depends(settings_caller)):
    """Who gets the alarm about a site, or about every site."""
    r = request.app.state.repo
    _own_site(r, c, site)
    return _alarm(r, site)


@router.post("/api/settings/site-alarm")
def set_alarm(body: AlarmIn, request: Request, c: Caller = Depends(settings_caller)):
    """Turn it on or off, and choose who gets it and about what."""
    r = request.app.state.repo
    _run(lambda: r.set_alarm(c.whole, body.site, body.enabled, body.recipients, body.after, body.cards, body.back))
    return _alarm(r, body.site)


class AlarmTestIn(BaseModel):
    """site: empty for the list about every site."""
    site: str | None = Field(default=None, max_length=100)


@router.post("/api/settings/site-alarm/test")
def test_alarm(body: AlarmTestIn, request: Request, c: Caller = Depends(settings_caller)):
    """Send a test to the saved addresses, also when the alarm is off."""
    r = request.app.state.repo
    _own_site(r, c, body.site)
    if not r.alarm_settings(body.site)["recipients"]:
        raise HTTPException(400, "Save at least one address first")
    r.log(c.account.username, "e-mail alarm about sites tested", body.site or "every site", site=body.site)
    return {"status": mailer.try_site_alarm(r, body.site)}
