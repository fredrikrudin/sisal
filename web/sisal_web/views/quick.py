"""The quick login screen. The rules are in quick.py.

    /api/settings/quick-screens…   an admin with the setup right chooses who is on the screens and connects the computers
    /api/auth/quick/codes, /poll   called by the connected computer, with its cookie
    /api/auth/quick/open, /approve called by the phone that scanned a code. It has no session: the code says what it is about

The phone uses the host in config.phone_host, which has nothing else and needs no client certificate. Without one it uses the admin host.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from webauthn import generate_authentication_options, options_to_json
from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement

from ..auth import check_csrf, new_session, proven_by_passkey, rp, sign_in_with_passkey
from ..deps import Caller, current, settings_caller
from ..quick import MAX_PEOPLE, NEW_CODES, QuickCode, QuickScreen
from ..repo import qr_path

router = APIRouter()
SCREEN_COOKIE = "__Host-sisal-screen"
YEAR = 365 * 24 * 3600


# ------------------------------------------------------------------ settings
class ScreenIn(BaseModel):
    """site counts only for a new screen."""
    name: str = Field(max_length=60)
    site: str = Field(max_length=60)
    people: list[str] = Field(max_length=MAX_PEOPLE)


def _run(fn):
    """Run a change, and turn its errors into HTTP answers."""
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _cookie(response: Response, token: str) -> None:
    """The cookie that makes this computer a quick login screen. It signs nobody in."""
    response.set_cookie(SCREEN_COOKIE, token, httponly=True, secure=True, samesite="strict", path="/", max_age=YEAR)


@router.get("/api/settings/quick-screens")
def screens(request: Request, c: Caller = Depends(settings_caller)):
    """The screens at the admin's sites, and who can be chosen at each site."""
    r = request.app.state.repo
    here = r.quick_screen_of(request.cookies.get(SCREEN_COOKIE))
    person = lambda a: {"username": a.username, "name": r.name(a.person_id), "passkey": bool(a.passkeys)}
    return {"screens": [{"id": s.id, "name": s.name, "site": s.site, "connected_at": s.connected_at.isoformat() if s.connected_at else None,
                         "this_computer": s is here, "people": [person(a) for a in r.quick_people(s)]} for s in r.quick_screens_for(c.account)],
            "candidates": {site: [person(a) for a in r.quick_candidates(site)] for site in r.site_names(c.account)}, "max": MAX_PEOPLE}


@router.post("/api/settings/quick-screens")
def add(body: ScreenIn, request: Request, c: Caller = Depends(settings_caller)):
    """Add a screen."""
    return {"id": _run(lambda: request.app.state.repo.save_quick_screen(c.account, None, body.name, body.site, body.people)).id}


@router.post("/api/settings/quick-screens/{screen_id}")
def change(screen_id: int, body: ScreenIn, request: Request, c: Caller = Depends(settings_caller)):
    """Change the name and the people."""
    _run(lambda: request.app.state.repo.save_quick_screen(c.account, screen_id, body.name, body.site, body.people))
    return {"ok": True}


@router.post("/api/settings/quick-screens/{screen_id}/connect")
def connect(screen_id: int, request: Request, response: Response, c: Caller = Depends(settings_caller)):
    """Make the computer that this is called from show the screen."""
    _cookie(response, _run(lambda: request.app.state.repo.connect_quick_screen(c.account, screen_id)))
    return {"ok": True}


@router.post("/api/settings/quick-screens/{screen_id}/disconnect")
def disconnect(screen_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """The connected computer goes back to the ordinary sign-in page."""
    _run(lambda: request.app.state.repo.disconnect_quick_screen(c.account, screen_id))
    return {"ok": True}


@router.post("/api/settings/quick-screens/{screen_id}/delete")
def delete(screen_id: int, request: Request, c: Caller = Depends(settings_caller)):
    """Remove a screen."""
    _run(lambda: request.app.state.repo.delete_quick_screen(c.account, screen_id))
    return {"ok": True}


# ------------------------------------------------------------------ the computer
def _screen(request: Request) -> QuickScreen:
    """The screen that this computer is connected as."""
    s = request.app.state.repo.quick_screen_of(request.cookies.get(SCREEN_COOKIE)) if request.state.portal == "admin" else None
    if not s:
        raise HTTPException(404, "This computer is not a quick login screen")
    return s


@router.post("/api/auth/quick/codes")
def codes(request: Request, response: Response):
    """New QR codes for everybody on the screen, and who of them is signed in on this computer. The page calls it by itself, so it
    does not count as activity: a screen that nobody uses still signs everybody out in the end."""
    st, screen = request.app.state, _screen(request)
    _, s = current(request, touch=False)
    if s:
        check_csrf(s, request)
        if s.stage != "anon":
            raise HTTPException(409, "Somebody is signing in")
    else:
        _, s = new_session(request, response, None, "anon")
    _cookie(response, request.cookies[SCREEN_COOKIE])            # lasts as long as the screen is in use
    parked = {p.account_id for p in st.sessions.parked(s.group)}
    base = st.settings.origin(st.settings.phone_host or st.settings.admin_host)
    people = []
    for a in st.repo.quick_people(screen):
        link = f"{base}/quick#{st.quick.add(QuickCode(screen, screen.token_hash, a.id, s))}" if a.passkeys else None
        people.append({"id": a.id, "name": st.repo.name(a.person_id), "signed_in": a.id in parked, "link": link, "qr": qr_path(link) if link else None})
    return {"screen": screen.name, "site": screen.site, "people": people, "others_count": len(parked), "seconds": int(NEW_CODES.total_seconds()), "csrf": s.csrf}


@router.post("/api/auth/quick/poll")
def poll(request: Request, response: Response):
    """Has anybody approved? Then this browser is signed in as that person. Otherwise: who has scanned and is about to."""
    st, screen = request.app.state, _screen(request)
    token, s = current(request, touch=False)
    if not s or s.stage != "anon":
        raise HTTPException(409, "Ask for new codes")
    check_csrf(s, request)
    hit = st.quick.take(s)
    if hit:
        acc = st.repo.accounts.get(hit.account_id)
        if hit.screen is not screen or acc not in st.repo.quick_people(screen):
            raise HTTPException(409, "Ask for new codes")
        return sign_in_with_passkey(request, response, token, s, acc, f"quick login screen {screen.name}")
    return {"stage": "anon", "scanned": [c.account_id for c in st.quick.of(s)]}


# ------------------------------------------------------------------ the phone
class CodeIn(BaseModel):
    """The part of the link after the #. It is sent in the body, so it is never in an address or a log."""
    code: str = Field(min_length=20, max_length=64)


class ApproveIn(CodeIn):
    """With the answer from the passkey."""
    credential: dict


def _scanned(request: Request, code: str) -> tuple[QuickCode, object]:
    """The code and its account, if both still count."""
    st = request.app.state
    if request.state.portal != ("phone" if st.settings.phone_host else "admin"):
        raise HTTPException(404, "Not found")
    if not st.scan_limiter.hit(f"quick:{request.state.ip}"):
        raise HTTPException(429, "Too many tries. Wait a minute")
    q = st.quick.get(code)
    acc = st.repo.accounts.get(q.account_id) if q else None
    if not q or acc not in st.repo.quick_people(q.screen):
        raise HTTPException(410, "The code has ended. Scan the new one on the screen")
    return q, acc


@router.post("/api/auth/quick/open")
def scanned(body: CodeIn, request: Request):
    """What the phone shows after the scan: who signs in and where, and the options for their passkey."""
    st = request.app.state
    q, acc = _scanned(request, body.code)
    st.quick.open(q)
    opts = generate_authentication_options(rp_id=rp(request)[0], user_verification=UserVerificationRequirement.REQUIRED,
                                           allow_credentials=[PublicKeyCredentialDescriptor(id=p.credential_id) for p in acc.passkeys])
    q.challenge, q.challenge_kind = opts.challenge, "quick"
    return {"name": st.repo.name(acc.person_id), "screen": q.screen.name, "site": q.screen.site, "options": options_to_json(opts)}


@router.post("/api/auth/quick/approve")
def approve(body: ApproveIn, request: Request):
    """The passkey on the phone. The computer is signed in at its next question, and the phone is not."""
    q, acc = _scanned(request, body.code)
    proven_by_passkey(request, q, body.credential, acc.id)
    q.approved = True
    request.app.state.repo.log(acc.username, "quick login approved", f"screen {q.screen.id}, {q.screen.name}", category="signin", site=q.screen.site)
    return {"ok": True}
