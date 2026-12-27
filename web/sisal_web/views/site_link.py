"""Attaching site servers: Settings > Sites > Attach a server for the admins, and /api/site/v1 for the program on the site server.

    POST /api/site/v1/hello     the one-time code and the server's public key; gives the root certificate and a signed test package
    POST /api/site/v1/report    what the server found when it tested itself; gives the checks
    POST /api/site/v1/state     how far the approval has come
    POST /api/site/v1/package   a signed package with what is new. Only after the approval
    POST /api/site/v1/synced    what the site has now, to compare
    POST /api/site/v1/visits    visitor cards that it handed out while it could not reach SISAL

Every message is text signed with the server's own key (site_link.py), so there is no cookie and no bearer key to steal. Admin host
only, like the rest of what is for the internal network. Starting and approving need a passkey proven in the last five minutes."""
import base64
import binascii

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import site_link, site_script
from ..deps import Caller, org_settings_caller
from ..seclog import origin
from .backup import fresh_caller
from .settings import _run

router = APIRouter(prefix="/api/settings/site-servers")
machine = APIRouter(prefix="/api/site/v1", tags=["site"])


# ------------------------------------------------------------------ the admin's side
def _view(request: Request, c: Caller, a: dict) -> dict:
    """One attach for the page. The number of the server is never here: the admin must get it from the server's own screen."""
    r, mine, iso = request.app.state.repo, a["person_id"] == c.whole.person_id, lambda t: t and t.isoformat()
    return {**{k: a[k] for k in ("id", "site", "node", "state", "by", "address", "checks", "approved_by")}, "mine": mine, "at": iso(a["at"]), "until": iso(a["until"]), "checked_at": iso(a["checked_at"]),
            "first": a["first"] and {**a["first"], "at": iso(a["first"]["at"])}, "doors": sum(r.site_of(d["place"]) == a["site"] for d in r.doors),
            "pretend": a["id"] in request.app.state.pretend, "script": {"name": f"sisal-site-{a['node']}.sh", "sha256": site_script.checksum(_script(request, a))}}


def _script(request: Request, a: dict) -> str:
    """The set-up script for this server."""
    st = request.app.state
    return site_script.build(a["site"], a["node"], st.settings.origin(st.settings.admin_host), st.repo.packages.root_hash)


@router.get("")
def overview(request: Request, c: Caller = Depends(org_settings_caller)):
    """What the first step needs, and the servers that are on their way in."""
    r = request.app.state.repo
    return {"free_sites": r.free_sites(), "ready": bool(r.packages and r.packages.valid), "signed_until": r.packages and r.packages.cert.not_valid_after_utc.isoformat(),
            "demo": request.app.state.settings.mode == "demo", "open": [_view(request, c, a) for a in r.attaches() if a["state"] in site_link.OPEN]}


@router.get("/{attach_id}")
def one(attach_id: int, request: Request, c: Caller = Depends(org_settings_caller)):
    """One attach, also when it is finished or stopped. The page asks every few seconds."""
    a = next((a for a in request.app.state.repo.attaches() if a["id"] == attach_id), None)
    if not a:
        raise HTTPException(404, "There is no such server on its way in")
    return _view(request, c, a)


@router.get("/{attach_id}/script")
def script(attach_id: int, request: Request, c: Caller = Depends(org_settings_caller)):
    """The set-up script, filled in for this server. It holds no secret: the code is asked for when it runs."""
    r = request.app.state.repo
    r._expire_attach()
    a = _run(lambda: r._attach(attach_id))
    r.log(c.account.username, "set-up script for a site server downloaded", f"{a['site']}, {a['node']}", category="admin", site=a["site"])
    return Response(_script(request, a), media_type="application/x-sh", headers={"Content-Disposition": f'attachment; filename="sisal-site-{a["node"]}.sh"'})


class StartIn(BaseModel):
    """The site, and the name of its new server."""
    site: str = Field(max_length=60)
    node: str = Field(max_length=30)


@router.post("")
def start(body: StartIn, request: Request, c: Caller = Depends(fresh_caller)):
    """Make a code. This answer is the only time it is shown."""
    st = request.app.state
    a, code = _run(lambda: st.repo.start_attach(c.whole, body.site, body.node))
    command = f"python3 sisal_site.py attach {st.settings.origin(st.settings.admin_host)} {a['node']} --root {st.repo.packages.root_hash}"
    return {**_view(request, c, a), "code": code, "command": command}


class NumberIn(BaseModel):
    """The number on the server's own screen, as it was typed."""
    number: str = Field(min_length=16, max_length=40)


@router.post("/{attach_id}/confirm")
def confirm(attach_id: int, body: NumberIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """The admin who started shows that it is the right server."""
    return _view(request, c, _run(lambda: request.app.state.repo.confirm_attach(c.whole, attach_id, body.number)))


@router.post("/{attach_id}/approve")
def approve(attach_id: int, request: Request, c: Caller = Depends(fresh_caller)):
    """Another admin lets the server in."""
    return _view(request, c, _run(lambda: request.app.state.repo.approve_attach(c.whole, attach_id)))


@router.post("/{attach_id}/drop")
def drop(attach_id: int, request: Request, c: Caller = Depends(org_settings_caller)):
    """Stop."""
    _run(lambda: request.app.state.repo.drop_attach(c.whole, attach_id))
    request.app.state.pretend.pop(attach_id, None)
    return {"ok": True}


class CodeIn(BaseModel):
    """The code, for the pretend server of the demo."""
    code: str = Field(min_length=16, max_length=40)


@router.post("/{attach_id}/pretend")
def pretend(attach_id: int, body: CodeIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Demo only: SISAL plays the site server too, so that the wizard can be tried without one. Gives what would be on its screen."""
    st = request.app.state
    if st.settings.mode != "demo":
        raise HTTPException(404, "Not found")
    from ..site_pretend import PretendSite
    a = _run(lambda: st.repo._attach(attach_id))
    p = st.pretend.setdefault(attach_id, PretendSite(st.repo, a["node"]))
    try:
        return {"screen": p.attach(body.code)}
    except site_link.LinkRefused as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ the server's side
class MessageIn(BaseModel):
    """message is JSON as text, exactly as it was signed. signature is in base64."""
    message: str = Field(max_length=60_000)          # the stops at a site are in it
    signature: str = Field(max_length=200)


class HelloIn(MessageIn):
    """public: the server's public key, in base64."""
    public: str = Field(max_length=400)


def _answer(request: Request, fn):
    """Run fn for a site server. Refusals are limited per address, so that nobody can try codes."""
    st, key = request.app.state, f"site-bad:{request.state.ip}"
    if o := origin.get():
        o.who = "site server"
    if st.scan_limiter.full(key):
        raise HTTPException(429, "Too many requests")
    try:
        return fn(st.repo)
    except site_link.LinkRefused as e:
        st.scan_limiter.hit(key)
        raise HTTPException(401, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@machine.post("/hello")
def hello(body: HelloIn, request: Request):
    """The first call of a new server."""
    try:
        public = base64.b64decode(body.public, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "The public key cannot be read") from None
    s = request.app.state.settings
    return _answer(request, lambda r: r.site_hello(body.message, body.signature, public, request.state.ip, s.scheme == "https")[1])


@machine.post("/report")
def report(body: MessageIn, request: Request):
    """The facts, and back come the checks."""
    return _answer(request, lambda r: r.site_facts(body.message, body.signature))


@machine.post("/state")
def state(body: MessageIn, request: Request):
    """Is it approved yet?"""
    return _answer(request, lambda r: r.site_state(body.message, body.signature))


@machine.post("/package")
def package(body: MessageIn, request: Request):
    """What is new for the site."""
    return _answer(request, lambda r: r.site_package(body.message, body.signature))


@machine.post("/synced")
def synced(body: MessageIn, request: Request):
    """The site shows what it has."""
    return _answer(request, lambda r: r.site_synced(body.message, body.signature))


@machine.post("/visits")
def visits(body: MessageIn, request: Request):
    """Visitor cards that the site handed out while it could not reach SISAL (site_visits.py)."""
    return _answer(request, lambda r: r.take_visits(body.message, body.signature))
