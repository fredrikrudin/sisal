"""Setup and settings > Emergency account. Only for admins of every site with the setup right (org_settings_caller). The rules are in
emergency.py.

Registering, confirming and changing need a passkey proven in the last five minutes. The two keys of a pair are registered one after
the other in the same session, and nothing is saved until both are there."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from webauthn import generate_authentication_options, generate_registration_options, options_to_json, verify_registration_response
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import (AuthenticatorAttachment, AuthenticatorSelectionCriteria, CredentialDeviceType, PublicKeyCredentialDescriptor,
                                      PublicKeyCredentialHint, ResidentKeyRequirement, UserVerificationRequirement)

from ..auth import proven_by_passkey, rp
from ..deps import Caller, org_settings_caller
from ..emergency import MAX_PAIRS, TEST_DAYS, WAIT
from ..repo import Passkey
from .backup import fresh_caller
from .settings import _run

router = APIRouter(prefix="/api/settings/emergency")


@router.get("")
def overview(request: Request, c: Caller = Depends(org_settings_caller)):
    """Everything the page shows."""
    r = request.app.state.repo
    pairs, a = r.emergency_pairs(), r.emergency_account()
    personal = c.whole.admin_kind == "personal"
    later = r.emergency["later"]
    return {"account": a and {"username": a.username, "status": a.status, "person_id": a.person_id, "person": r.name(a.person_id),
                              "person_blocked": r.people[a.person_id].blocked},
            "mine": bool(a and a.person_id == c.whole.person_id), "may_change": personal, "max_pairs": MAX_PAIRS, "test_days": TEST_DAYS,
            "later": later and {"by": later["by"], "at": later["at"].isoformat()},
            "pairs": [{"id": p["id"], "number": p["number"], "status": p["status"], "by": p["by"], "at": p["at"].isoformat(), "confirmed_by": p["confirmed_by"],
                       "until": (p["at"] + WAIT).isoformat() if p["status"] == "waiting" else None,
                       "may_confirm": personal and p["status"] == "waiting" and c.whole.person_id not in (p["person_id"], a.person_id),
                       "keys": [{"name": k.name, "place": k.place, "last_used": k.last_used.isoformat() if k.last_used else None, "late": r.emergency_key_late(k)}
                                for k in r.emergency_keys(p)]} for p in pairs]}


@router.get("/people")
def people(request: Request, q: str = Query(min_length=2, max_length=100), c: Caller = Depends(org_settings_caller)):
    """Employees who can be responsible for the account, by name."""
    r = request.app.state.repo
    _run(lambda: r._emergency_admin(c.whole))
    return [{"id": p.id, "name": r.name(p.id), "home_site": p.home_site} for p in r.people.values()
            if p.kind == "employee" and not p.blocked and p.id != c.whole.person_id and q.strip().lower() in r.name(p.id).lower()][:20]


@router.post("/later")
def later(request: Request, c: Caller = Depends(org_settings_caller)):
    """"Not now" at the first set-up."""
    _run(lambda: request.app.state.repo.emergency_later(c.whole))
    return {"ok": True}


# ---- a new pair
class StartIn(BaseModel):
    """person_id is the responsible person, needed only when there is no account yet. second asks for the second key."""
    person_id: int | None = None
    second: bool = False


@router.post("/pair/options")
def pair_options(body: StartIn, request: Request, c: Caller = Depends(fresh_caller)):
    """Start registering one of the two keys. The first one starts the pair from the beginning."""
    r, s = request.app.state.repo, c.session
    person = s.new_pair["person_id"] if body.second and s.new_pair else body.person_id
    _run(lambda: r.check_new_pair(c.whole, person))
    a = r.emergency_account()
    if body.second:
        if not s.new_pair or len(s.new_pair["keys"]) != 1:
            raise HTTPException(400, "Start again with the first key")
    else:
        s.new_pair = {"ref": a.ref if a else str(uuid.uuid4()), "person_id": body.person_id, "keys": []}
    known = [k.credential_id for p in r.emergency_pairs() for k in r.emergency_keys(p)] + [k.credential_id for k in s.new_pair["keys"]]
    opts = generate_registration_options(
        rp_id=rp(request)[0], rp_name=request.app.state.settings.rp_name, user_name=a.username if a else "adm-emergency",
        user_id=s.new_pair["ref"].encode(), user_display_name="SISAL emergency account",
        exclude_credentials=[PublicKeyCredentialDescriptor(id=k) for k in known],      # one physical key cannot be in two places
        authenticator_selection=AuthenticatorSelectionCriteria(authenticator_attachment=AuthenticatorAttachment.CROSS_PLATFORM,
                                                               resident_key=ResidentKeyRequirement.REQUIRED,
                                                               user_verification=UserVerificationRequirement.REQUIRED),
        hints=[PublicKeyCredentialHint.SECURITY_KEY])
    s.challenge, s.challenge_kind = opts.challenge, "emergency-key"
    return {"options": options_to_json(opts)}


class KeyIn(BaseModel):
    """The answer from the browser, and where the key will be kept."""
    credential: dict
    place: str = Field(min_length=3, max_length=80)


@router.post("/pair/verify")
def pair_verify(body: KeyIn, request: Request, c: Caller = Depends(fresh_caller)):
    """Take one key. After the second one the pair is saved, and waits for another admin."""
    r, s = request.app.state.repo, c.session
    if s.challenge_kind != "emergency-key" or not s.challenge or not s.new_pair:
        raise HTTPException(400, "Start again")
    challenge, s.challenge, s.challenge_kind = s.challenge, None, None
    rp_id, origin = rp(request)
    try:
        v = verify_registration_response(credential=body.credential, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origin,
                                         require_user_verification=True)
    except Exception:
        raise HTTPException(400, "The key could not be registered. It must be a security key with a PIN or fingerprint")
    if v.credential_device_type == CredentialDeviceType.MULTI_DEVICE:      # synced to a phone or an account, so it is not in one place
        raise HTTPException(400, "This passkey can be copied to other devices. Use a separate security key")
    keys, place = s.new_pair["keys"], " ".join(body.place.split())
    if len(place) < 3:
        raise HTTPException(400, "Write where the key will be kept")
    if keys and r._same_place(keys[0].place, place):
        raise HTTPException(400, "Keep the two keys in different places")
    if any(k.credential_id == v.credential_id for k in keys):
        raise HTTPException(400, "That is the same key again")
    keys.append(Passkey(v.credential_id, v.credential_public_key, v.sign_count, "Key " + "AB"[len(keys)], place=place))
    if len(keys) == 1:
        return {"saved": False}
    new, s.new_pair = s.new_pair, None
    p = _run(lambda: r.add_emergency_pair(c.whole, new["person_id"], new["ref"], keys))
    return {"saved": True, "number": p["number"]}


@router.post("/pair/{pair_id}/confirm")
def confirm(pair_id: int, request: Request, c: Caller = Depends(fresh_caller)):
    """A second admin confirms a pair."""
    _run(lambda: request.app.state.repo.confirm_emergency_pair(c.whole, pair_id))
    return {"ok": True}


@router.post("/pair/{pair_id}/remove")
def remove(pair_id: int, request: Request, c: Caller = Depends(fresh_caller)):
    """Take a pair away. An open emergency session ends."""
    st = request.app.state
    a = st.repo.emergency_account()
    _run(lambda: st.repo.remove_emergency_pair(c.whole, pair_id))
    if a:
        st.sessions.drop_account(a.id)
    return {"ok": True}


@router.post("/close")
def close(request: Request, c: Caller = Depends(fresh_caller)):
    """Close the account and sign it out."""
    st = request.app.state
    st.sessions.drop_account(_run(lambda: st.repo.close_emergency(c.whole)).id)
    return {"ok": True}


class PersonIn(BaseModel):
    """The new responsible person."""
    person_id: int


@router.post("/person")
def person(body: PersonIn, request: Request, c: Caller = Depends(fresh_caller)):
    """Choose another responsible person."""
    _run(lambda: request.app.state.repo.set_emergency_person(c.whole, body.person_id))
    return {"ok": True}


# ---- testing the keys
@router.post("/test/options")
def test_options(request: Request, c: Caller = Depends(org_settings_caller)):
    """Start a test of one key. It signs nobody in."""
    r, s = request.app.state.repo, c.session
    _run(lambda: r._emergency_admin(c.whole))
    a = r.emergency_account()
    if not a or not a.passkeys:
        raise HTTPException(400, "There is no key to test")
    opts = generate_authentication_options(rp_id=rp(request)[0], user_verification=UserVerificationRequirement.REQUIRED,
                                           allow_credentials=[PublicKeyCredentialDescriptor(id=k.credential_id) for k in a.passkeys])
    s.challenge, s.challenge_kind = opts.challenge, "emergency-test"
    return {"options": options_to_json(opts)}


class CredIn(BaseModel):
    """The answer from the browser."""
    credential: dict


@router.post("/test/verify")
def test_verify(body: CredIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """The key and its PIN work. Says which key it was."""
    r, s = request.app.state.repo, c.session
    _run(lambda: r._emergency_admin(c.whole))
    a = r.emergency_account()
    if s.challenge_kind != "emergency-test" or not a:
        raise HTTPException(400, "Start the test again")
    proven_by_passkey(request, s, body.credential, a.id)
    k = next(k for k in a.passkeys if k.credential_id == base64url_to_bytes(body.credential["rawId"]))
    p = next(p for p in r.emergency_pairs() if k.credential_id in p["keys"])
    r.log(c.whole.username, "emergency key tested", f"pair {p['number']}, {k.name}", category="admin")
    return {"number": p["number"], "name": k.name, "place": k.place}
