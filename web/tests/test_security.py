"""Security and business rules, tested through the HTTP API on demo data.

The order follows the app: edge checks, sign-in, roles, passkeys, business rules, crypto, cards, QR codes, enrolment,
logo, verification API, and the issuer role with what was built on it. A test's name says which rule it protects.
"""
import pytest
from fastapi.testclient import TestClient
from conftest import ADMIN, PUBLIC, client, code_for, sign_in
from softkey import SoftKey

from sisal_web.config import Settings
from sisal_web.crypto import DataKey, normalise_pnr
from sisal_web.db import conninfo
from sisal_web.seed import DEMO, DEMO_ENROL


# ------------------------------------------------------------- headers and hosts
def test_security_headers(pub):
    r = pub.get("/api/health")
    h = r.headers
    assert "script-src 'self'" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["strict-transport-security"].startswith("max-age=63072000")
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert h["cache-control"] == "no-store"


def test_unknown_host_refused(app):
    assert client(app, "https://evil.example").get("/api/health").status_code == 421


def test_admin_api_not_on_public_host(pub, adm):
    assert pub.get("/api/admin/dashboard").status_code == 404
    assert pub.get("/api/settings").status_code == 404
    assert adm.get("/api/user/overview").status_code == 404


def test_cross_site_post_refused(app):
    c = client(app, PUBLIC)
    r = c.post("/api/auth/login", json={"username": "anna", "password": "x"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/api/auth/login", json={"username": "anna", "password": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_form_posts_refused(pub):
    r = pub.post("/api/auth/login", data={"username": "anna", "password": "x"})
    assert r.status_code == 415


def test_admin_client_cert_required_when_configured(app):
    from sisal_web.main import create_app
    a = create_app(Settings(require_admin_client_cert=True))
    assert client(a, ADMIN).get("/api/health").status_code == 403
    assert client(a, PUBLIC).get("/api/health").status_code == 200


# ---------------------------------------------------------------------- sign-in
def test_password_alone_is_not_enough(pub):
    r = pub.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
    assert r.status_code == 200 and r.json()["stage"] == "mfa"
    assert pub.get("/api/user/overview").status_code == 401


def test_wrong_password_generic(pub):
    r1 = pub.post("/api/auth/login", json={"username": "anna", "password": "wrong"})
    r2 = pub.post("/api/auth/login", json={"username": "nobody", "password": "wrong"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()


def test_password_not_echoed_on_validation_error(pub):
    r = pub.post("/api/auth/login", json={"username": "anna", "password": "x" * 500})
    assert r.status_code == 422 and "xxxx" not in r.text


def test_lockout_after_failures(pub):
    for _ in range(5):
        pub.post("/api/auth/login", json={"username": "anna", "password": "wrong"})
    r = pub.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
    assert r.status_code == 401


def test_totp_flow_and_session_rotation(pub):
    r = pub.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
    first = pub.cookies.get("__Host-sisal")
    csrf = r.json()["csrf"]
    assert pub.post("/api/auth/totp", json={"code": "000000"}, headers={"X-CSRF-Token": csrf}).status_code == 401
    r = pub.post("/api/auth/totp", json={"code": code_for("anna")}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200 and r.json()["stage"] == "full"
    assert pub.cookies.get("__Host-sisal") != first          # new token after MFA
    assert pub.get("/api/user/overview").status_code == 200


def test_cookie_flags(pub):
    r = pub.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
    sc = r.headers["set-cookie"]
    assert sc.startswith("__Host-sisal=") and "HttpOnly" in sc and "Secure" in sc and "SameSite=strict" in sc and "Path=/" in sc
    assert "Domain" not in sc


def test_totp_code_works_once(app):
    a, b = client(app, PUBLIC), client(app, PUBLIC)
    sign_in(a, "anna")
    r = b.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
    r = b.post("/api/auth/totp", json={"code": code_for("anna")}, headers={"X-CSRF-Token": r.json()["csrf"]})
    assert r.status_code == 401


def test_csrf_required_after_sign_in(pub):
    me = sign_in(pub, "anna")
    card = pub.get("/api/user/overview").json()["cards"][0]["id"]
    assert pub.post("/api/user/cards/report", json={"card_id": card, "reason": "lost"}).status_code == 403
    r = pub.post("/api/user/cards/report", json={"card_id": card, "reason": "lost"}, headers={"X-CSRF-Token": me["csrf"]})
    assert r.status_code == 200 and r.json()["status"] == "ended"


def test_logout_kills_session(pub):
    me = sign_in(pub, "anna")
    token = pub.cookies.get("__Host-sisal")
    pub.post("/api/auth/logout", headers={"X-CSRF-Token": me["csrf"]})
    pub.cookies.set("__Host-sisal", token)
    assert pub.get("/api/user/overview").status_code == 401


# ------------------------------------------------------------------ roles apart
def test_user_cannot_use_customer_view(pub):
    sign_in(pub, "anna")
    assert pub.get("/api/customer/overview").status_code == 403


def test_customer_cannot_use_user_view(pub):
    sign_in(pub, "partner")
    assert pub.get("/api/customer/overview").status_code == 200
    assert pub.get("/api/user/overview").status_code == 403


def test_admin_cannot_sign_in_on_public_site(pub):
    r = pub.post("/api/auth/login", json={"username": "adm-erik", "password": "anything"})
    assert r.status_code == 401


def test_user_cannot_sign_in_on_admin_site(adm):
    r = adm.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
    assert r.status_code == 401


# ------------------------------------------------------------- passkeys, admin
def enrol(c, username, code=None):
    """Redeem a demo enrolment code. The session can then only register a sign-in method."""
    r = c.post("/api/auth/enrol", json={"username": username, "code": code or DEMO_ENROL[username]})
    assert r.status_code == 200, r.text
    return c.get("/api/auth/me").json()


def _enroll_admin(adm, username="adm-erik"):
    """Register a passkey for a demo admin with their enrolment code. Returns the key."""
    me = enrol(adm, username)
    assert me["stage"] == "enroll"
    assert adm.get("/api/admin/dashboard").status_code == 401     # bootstrap cannot do admin work
    key = SoftKey()
    opts = adm.post("/api/auth/passkey/register/options", headers={"X-CSRF-Token": me["csrf"]}).json()["options"]
    r = adm.post("/api/auth/passkey/register/verify", json={"credential": key.create(opts, ADMIN), "name": "YubiKey"},
                 headers={"X-CSRF-Token": me["csrf"]})
    assert r.status_code == 200 and r.json()["signed_out"]
    return key


def _passkey_sign_in(c, key, origin, rp_id=None):
    """Sign in with a passkey, as from a fresh browser. Returns the answer, so refusals can be tested too."""
    c.cookies.clear()                       # a fresh browser
    r = c.post("/api/auth/passkey/options", json={})
    body = r.json()
    cred = key.get(body["options"], origin, rp_id)
    return c.post("/api/auth/passkey/verify", json={"credential": cred}, headers={"X-CSRF-Token": body["csrf"]})


def test_admin_bootstrap_then_passkey(adm):
    key = _enroll_admin(adm)
    # The enrolment code worked once; admins have no password at all
    assert adm.post("/api/auth/enrol", json={"username": "adm-erik", "code": DEMO_ENROL["adm-erik"]}).status_code == 401
    assert adm.post("/api/auth/login", json={"username": "adm-erik", "password": "anything"}).status_code == 401
    r = _passkey_sign_in(adm, key, ADMIN)
    assert r.status_code == 200 and r.json()["stage"] == "full"
    assert adm.get("/api/admin/dashboard").status_code == 200
    assert adm.get("/api/settings").status_code == 200


def test_admin_without_setup_right_cannot_open_settings(adm):
    key = _enroll_admin(adm, "adm-lisa")
    _passkey_sign_in(adm, key, ADMIN)
    assert adm.get("/api/admin/dashboard").status_code == 200
    assert adm.get("/api/settings").status_code == 403


def test_passkey_from_wrong_origin_refused(adm):
    key = _enroll_admin(adm)
    assert _passkey_sign_in(adm, key, "https://evil.example").status_code == 401


def test_passkey_without_user_verification_refused(adm):
    key = _enroll_admin(adm)
    key.uv = False
    assert _passkey_sign_in(adm, key, ADMIN).status_code == 401


def test_passkey_challenge_single_use(adm):
    key = _enroll_admin(adm)
    body = adm.post("/api/auth/passkey/options", json={}).json()
    cred = key.get(body["options"], ADMIN)
    h = {"X-CSRF-Token": body["csrf"]}
    assert adm.post("/api/auth/passkey/verify", json={"credential": cred}, headers=h).status_code == 200
    assert adm.post("/api/auth/passkey/verify", json={"credential": cred}, headers=h).status_code in (400, 401, 403)


def test_cloned_passkey_counter_refused(adm):
    key = _enroll_admin(adm)
    assert _passkey_sign_in(adm, key, ADMIN).status_code == 200
    key.counter = 0                         # a copy of the key with an old counter
    assert _passkey_sign_in(adm, key, ADMIN).status_code == 401


def test_user_passwordless_passkey(pub):
    me = sign_in(pub, "anna")
    key = SoftKey()
    opts = pub.post("/api/auth/passkey/register/options", headers={"X-CSRF-Token": me["csrf"]}).json()["options"]
    assert pub.post("/api/auth/passkey/register/verify", json={"credential": key.create(opts, PUBLIC)},
                    headers={"X-CSRF-Token": me["csrf"]}).status_code == 200
    pub.post("/api/auth/logout", headers={"X-CSRF-Token": me["csrf"]})
    assert _passkey_sign_in(pub, key, PUBLIC).json()["stage"] == "full"
    assert pub.get("/api/user/overview").status_code == 200


# --------------------------------------------------------------- business rules
def _admin(app):
    """adm-erik signed in (admin with the setup right). Returns the client and the CSRF token."""
    c = client(app, ADMIN)
    key = _enroll_admin(c)
    _passkey_sign_in(c, key, ADMIN)
    return c, c.get("/api/auth/me").json()["csrf"]


def test_customer_cannot_exceed_agreement(pub):
    me = sign_in(pub, "partner")
    r = pub.post("/api/customer/staff", json={"name": "New Person", "zone": "High security"}, headers={"X-CSRF-Token": me["csrf"]})
    assert r.status_code == 403
    r = pub.post("/api/customer/staff", json={"name": "New Person", "zone": "Office"}, headers={"X-CSRF-Token": me["csrf"]})
    assert r.status_code == 200 and r.json()["status"] == "pending"    # only a request, never access


def test_pnr_needs_reason_and_is_logged(app):
    c, csrf = _admin(app)
    people = c.get("/api/admin/people", params={"q": "198504122386"}).json()
    assert len(people) == 1 and people[0]["name"] == "Anna Lindqvist"
    pid = people[0]["id"]
    assert c.post(f"/api/admin/people/{pid}/pnr", json={"reason": "x"}, headers={"X-CSRF-Token": csrf}).status_code == 422
    r = c.post(f"/api/admin/people/{pid}/pnr", json={"reason": "Checking identity at reception"}, headers={"X-CSRF-Token": csrf})
    assert r.json()["pnr"] == "19850412-2386"
    assert c.get("/api/admin/log").json()["sensitive_reads"][0]["reason"] == "Checking identity at reception"


def test_admin_cannot_block_self_or_confirm_own_right(app):
    c, csrf = _admin(app)
    erik = c.get("/api/admin/people", params={"q": "Erik"}).json()[0]["id"]
    assert c.post(f"/api/admin/people/{erik}/block", json={"blocked": True, "reason": "testing it"},
                  headers={"X-CSRF-Token": csrf}).status_code == 400
    assert c.post("/api/settings/admin-rights/2/confirm", headers={"X-CSRF-Token": csrf}).status_code == 400   # Erik gave it
    assert c.post("/api/settings/admin-rights/3/confirm", headers={"X-CSRF-Token": csrf}).status_code == 200


def test_blocking_signs_person_out(app):
    u = client(app, PUBLIC)
    sign_in(u, "anna")
    c, csrf = _admin(app)
    anna = c.get("/api/admin/people", params={"q": "Anna"}).json()[0]["id"]
    assert c.post(f"/api/admin/people/{anna}/block", json={"blocked": True, "reason": "Card misuse report"},
                  headers={"X-CSRF-Token": csrf}).status_code == 200
    assert u.get("/api/user/overview").status_code == 401


def test_high_security_door_rules(app):
    c, csrf = _admin(app)
    r = c.post("/api/settings/doors/2", json={"min_factors": 1, "max_offline_hours": 1}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 400


# -------------------------------------------------------------- crypto and db
def test_field_encryption_bound_to_place():
    k = DataKey(b"\x01" * 32)
    blob = k.encrypt("Anna", "person.name_enc:row-1")
    assert k.decrypt_str(blob, "person.name_enc:row-1") == "Anna"
    with pytest.raises(Exception):
        k.decrypt(blob, "person.name_enc:row-2")          # moved to another row
    with pytest.raises(Exception):
        k.decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), "person.name_enc:row-1")   # changed


def test_compatible_with_sisal_keys():
    """Same secret gives the same blind index as DataKey in sisal_keys.py."""
    import hashlib, hmac
    secret = b"\x02" * 32
    idx_key = hmac.new(secret, b"SISAL blind index", hashlib.sha256).digest()
    expected = hmac.new(idx_key, b"person.pnr\x00198504122384", hashlib.sha256).digest()
    assert DataKey(secret).blind_index("198504122384", "person.pnr") == expected


def test_pnr_normalised():
    assert normalise_pnr("19850412-2386") == "198504122386"
    assert normalise_pnr("850412-2386") == "198504122386"       # ten digits: century from "-"
    with pytest.raises(ValueError):
        normalise_pnr("19850412-2384")                          # wrong check digit


def test_personnummer_vectors():
    """The same vectors are run against frontend/src/lib/personnummer.ts (npm run test:pnr)."""
    import json, pathlib
    from datetime import date
    from sisal_web.personnummer import parse, PersonnummerError
    v = json.loads((pathlib.Path(__file__).parent / "personnummer_vectors.json").read_text())
    today = date.fromisoformat(v["today"])
    for x in v["valid"]:
        p = parse(x["in"], today)
        assert (p.digits, p.masked, p.coordination, p.sex) == (x["digits"], x["masked"], x["coordination"], x["sex"]), x
    for x in v["invalid"]:
        with pytest.raises(PersonnummerError, match=x["why"]):
            parse(x["in"], today)


def test_invalid_personnummer_search_says_why(app):
    c, _ = _admin(app)
    r = c.get("/api/admin/people", params={"q": "19850412-2384"})
    assert r.status_code == 400 and "check digit" in r.json()["detail"]
    with pytest.raises(ValueError):
        app.state.repo.add_person("Test Person", "19900230-0003", "employee", "Site North")


def test_db_connection_always_verified_tls(tmp_path):
    s = Settings(db_ca_file="/etc/sisal/ca.crt", db_cert_file="/etc/sisal/c.crt", db_key_file="/etc/sisal/c.key")
    info = conninfo(s, "sisal_web_user")
    assert "sslmode=verify-full" in info and "ssl_min_protocol_version=TLSv1.3" in info and "sslcert=" in info
    pw = tmp_path / "pw"
    pw.write_text("secret")
    info = conninfo(Settings(db_ca_file="/ca", db_password_file=str(pw)), "u")
    assert "channel_binding=require" in info
    with pytest.raises(RuntimeError):
        conninfo(Settings(), "u")


def test_production_refuses_weak_settings():
    with pytest.raises(RuntimeError):
        Settings(mode="production").check()
    with pytest.raises(RuntimeError):
        Settings(public_host="a.example.com", admin_host="b.example.com", scheme="http").check()


def test_public_passkey_does_not_work_on_admin_site(app):
    pub, adm = client(app, PUBLIC), client(app, ADMIN)
    _enroll_admin(adm)
    key = SoftKey()
    # Even a valid admin credential, signed for the public site's RP ID, is refused on the admin site
    me = sign_in(pub, "anna")
    opts = pub.post("/api/auth/passkey/register/options", headers={"X-CSRF-Token": me["csrf"]}).json()["options"]
    pub.post("/api/auth/passkey/register/verify", json={"credential": key.create(opts, PUBLIC)}, headers={"X-CSRF-Token": me["csrf"]})
    assert _passkey_sign_in(adm, key, ADMIN, rp_id="localhost").status_code == 401


# ------------------------------------------------------------------ ID cards
def _card_id(c, card_no):
    """The id of a card in the print queue, from its card number."""
    return next(x["id"] for x in c.get("/api/admin/cards").json() if x["card_no"] == card_no)


def test_card_print_flow(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    sami = _card_id(c, "C8KS-2VQ5")
    assert c.post(f"/api/admin/cards/{sami}/print", headers=h).status_code == 400      # not approved yet
    assert c.post(f"/api/admin/cards/{sami}/approve", headers=h).json()["status"] == "approved"
    r = c.post(f"/api/admin/cards/{sami}/print", headers=h)
    assert r.status_code == 200 and r.json()["layout"]["name"] == "Sami Laine" and r.json()["print_count"] == 1
    assert c.post(f"/api/admin/cards/{sami}/print", headers=h).json()["print_count"] == 2   # reprint, logged
    assert c.post(f"/api/admin/cards/{sami}/hand-over", json={"id_check": "passport"}, headers=h).json()["status"] == "active"
    assert c.post(f"/api/admin/cards/{sami}/print", headers=h).status_code == 400      # in use: issue a new card
    log = [x["what"] for x in c.get("/api/admin/log").json()["changes"]]
    assert "card printed" in log and "card reprinted (2)" in log and "card handed over" in log


def test_printed_card_is_frozen(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    omar = _card_id(c, "8MRW-5JH7")
    printed = c.post(f"/api/admin/cards/{omar}/print", headers=h).json()["layout"]
    app.state.repo.people[app.state.repo.card(omar).person_id].home_site = "Site North"
    assert c.get(f"/api/admin/cards/{omar}").json()["layout"] == printed


def test_high_security_never_printed(app):
    c, _ = _admin(app)
    erik_card = next(x for x in app.state.repo.cards if x.card_no == "3HV8-PT6W")
    tiles = app.state.repo.card_layout(erik_card)["zones"]
    # Erik has Common areas, Office and High security. The card always has the five tiles A-E;
    # High security has no letter, so it is never printed.
    assert [z["mark"] for z in tiles] == ["A", "B", "\u2013", "\u2013", "\u2013"]


def test_cannot_approve_own_order(app):
    c, csrf = _admin(app)
    repo = app.state.repo
    erik_pid = next(a.person_id for a in repo.accounts.values() if a.username == "adm-erik")
    from sisal_web.repo import Card, now
    from datetime import timedelta
    repo.cards.append(Card(9999, "X1", repo.people[next(iter(repo.people))].id, "Employee", "ordered",
                           now() + timedelta(days=10), ordered_by=erik_pid))
    assert c.post("/api/admin/cards/9999/approve", headers={"X-CSRF-Token": csrf}).status_code == 400


def test_user_sees_only_own_card_preview(app):
    u = client(app, PUBLIC)
    sign_in(u, "anna")
    own = u.get("/api/user/overview").json()["cards"][0]["id"]
    assert u.get(f"/api/user/cards/{own}/preview").json()["layout"]["name"] == "Anna Lindqvist"
    other = next(x.id for x in app.state.repo.cards if x.card_no == "3HV8-PT6W")
    assert u.get(f"/api/user/cards/{other}/preview").status_code == 404


# ------------------------------------------------------------------ QR code on the card
def test_card_layout_matches_agreed_design(app):
    repo = app.state.repo
    anna = next(x for x in repo.cards if x.card_no == "7K4M-92QX")
    l = repo.card_layout(anna)
    assert (l["type"], l["band"], l["label"], l["site_code"]) == ("employee", "#12407F", "EMPLOYEE", "NTH")
    assert l["role"] == "Security coordinator" and l["valid_year"] == str(anna.valid_to.year)
    assert [z["fill"] for z in l["zones"]][:2] == ["#F7C600", "#7CC8F2"]
    assert l["qr"]["size"] >= 21 and l["qr"]["d"].startswith("M")
    pia = next(x for x in repo.cards if x.card_no == "C2WF-7HR9")
    assert repo.card_layout(pia)["label"] == "CONTRACTOR" and repo.card_layout(pia)["role"] == "Nordbygg AB"


def test_scan_shows_only_status_number_and_zones(app):
    repo = app.state.repo
    anna = next(x for x in repo.cards if x.card_no == "7K4M-92QX")
    pub = client(app, PUBLIC)
    r = pub.get(f"/api/scan/{anna.qr_ref}").json()
    assert r["active"] and r["card_no"] == "7K4M-92QX" and len(r["zones"]) == 5
    assert "name" not in r and "photo" not in r and "Anna" not in str(r)
    ended = next(x for x in repo.cards if x.card_no == "4DXP-6NB8")
    assert pub.get(f"/api/scan/{ended.qr_ref}").json()["active"] is False
    assert set(pub.get(f"/api/scan/{ended.qr_ref}").json()) == {"active", "card_no", "checked_at", "security_phone"}
    assert pub.get("/api/scan/" + "0" * 24).json()["active"] is False      # unknown: same shape, no hint
    assert pub.get("/api/scan/7K4M-92QX").status_code == 404                # the card number is not the code
    assert client(app, ADMIN).get(f"/api/scan/{anna.qr_ref}").status_code == 404


def test_scan_is_rate_limited(app):
    pub = client(app, PUBLIC)
    codes = [pub.get("/api/scan/" + "A" * 24).status_code for _ in range(32)]
    assert 429 in codes


def test_staff_scan_needs_admin_and_is_logged(app):
    repo = app.state.repo
    jon = next(x for x in repo.cards if x.card_no == "C6TB-3MZ4")
    c, _ = _admin(app)
    r = c.get(f"/api/admin/scan/{jon.qr_ref}").json()
    assert r["card_id"] == jon.id and r["reason"] == "ok"
    assert "card checked by staff" in [x["what"] for x in c.get("/api/admin/log").json()["changes"]]
    assert client(app, ADMIN).get(f"/api/admin/scan/{jon.qr_ref}").status_code == 401


# ------------------------------------------------------- registering a second factor
def _register_passkey(c, origin, csrf, name="Key"):
    """Register a passkey in the current session. Returns the key and the answer."""
    key = SoftKey()
    opts = c.post("/api/auth/passkey/register/options", headers={"X-CSRF-Token": csrf})
    assert opts.status_code == 200, opts.text
    r = c.post("/api/auth/passkey/register/verify", json={"credential": key.create(opts.json()["options"], origin), "name": name},
               headers={"X-CSRF-Token": csrf})
    return key, r


def test_password_alone_cannot_register_a_factor(pub):
    r = pub.post("/api/auth/login", json={"username": "omar", "password": DEMO["omar"][1]})
    assert r.status_code == 403 and "enrolment code" in r.json()["detail"]
    r = pub.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
    h = {"X-CSRF-Token": r.json()["csrf"]}
    assert pub.post("/api/auth/passkey/register/options", headers=h).status_code == 401     # stage mfa
    assert pub.post("/api/auth/totp/setup", headers=h).status_code == 401


def test_enrolment_session_can_only_register(pub):
    me = enrol(pub, "omar")
    assert me["stage"] == "enroll" and me["enrol"]["totp_allowed"]
    assert pub.get("/api/user/overview").status_code == 401
    h = {"X-CSRF-Token": me["csrf"]}
    setup = pub.post("/api/auth/totp/setup", headers=h).json()
    import pyotp
    r = pub.post("/api/auth/totp/confirm", json={"code": pyotp.TOTP(setup["secret"]).now()}, headers=h)
    assert r.status_code == 200 and r.json()["signed_out"]
    assert pub.get("/api/auth/me").json()["stage"] == "anon"
    # Now a normal sign-in with password + the new app works, and the code is spent
    r = pub.post("/api/auth/login", json={"username": "omar", "password": DEMO["omar"][1]})
    assert r.status_code == 200 and r.json()["methods"]["totp"]
    assert pub.post("/api/auth/enrol", json={"username": "omar", "code": DEMO_ENROL["omar"]}).status_code == 401


def test_enrolment_code_wrong_tries_end_it(pub):
    for _ in range(5):
        assert pub.post("/api/auth/enrol", json={"username": "omar", "code": "AAAAA-BBBBB-CCCCC-DDDDD"}).status_code == 401
    assert pub.post("/api/auth/enrol", json={"username": "omar", "code": DEMO_ENROL["omar"]}).status_code == 401


def test_enrolment_code_expires(app):
    from datetime import timedelta
    from sisal_web.repo import now
    for e in app.state.repo.enrolments:
        e.expires_at = now() - timedelta(seconds=1)
    assert client(app, PUBLIC).post("/api/auth/enrol", json={"username": "omar", "code": DEMO_ENROL["omar"]}).status_code == 401


def test_adding_a_factor_needs_a_fresh_proof(app):
    pub = client(app, PUBLIC)
    me = sign_in(pub, "anna")
    s = next(iter(app.state.sessions._s.values()))
    from datetime import timedelta
    s.verified_at -= timedelta(minutes=6)                 # signed in 6 minutes ago, or a stolen cookie
    h = {"X-CSRF-Token": me["csrf"]}
    assert pub.post("/api/auth/passkey/register/options", headers=h).status_code == 403
    assert pub.post("/api/auth/totp/remove", headers=h).status_code == 403
    assert pub.post("/api/auth/reauth/totp", json={"code": code_for("anna", offset=30)}, headers=h).status_code == 200
    key, r = _register_passkey(pub, PUBLIC, h["X-CSRF-Token"], "Laptop")
    assert r.status_code == 200
    hist = pub.get("/api/auth/me").json()["mfa"]["history"]
    assert hist[0]["what"] == "passkey added: Laptop"


def test_passkey_step_up(app):
    pub = client(app, PUBLIC)
    me = sign_in(pub, "anna")
    key, _ = _register_passkey(pub, PUBLIC, me["csrf"])
    s = next(iter(app.state.sessions._s.values()))
    from datetime import timedelta
    s.verified_at -= timedelta(minutes=6)
    body = pub.post("/api/auth/passkey/options", headers={"X-CSRF-Token": me["csrf"]}).json()
    r = pub.post("/api/auth/passkey/verify", json={"credential": key.get(body["options"], PUBLIC)}, headers={"X-CSRF-Token": body["csrf"]})
    assert r.status_code == 200 and r.json()["stage"] == "full"                  # same session, now fresh
    assert pub.get("/api/auth/me").json()["mfa"]["fresh"]


def test_recovery_code_replaces_old_factors(app):
    adm, csrf = _admin(app)
    anna_pid = next(a.person_id for a in app.state.repo.accounts.values() if a.username == "anna")
    old = client(app, PUBLIC)
    sign_in(old, "anna")                                  # e.g. a session on the lost phone
    r = adm.post(f"/api/admin/people/{anna_pid}/enrolment", json={"username": "anna", "id_check": "passport", "purpose": "first"},
                 headers={"X-CSRF-Token": csrf})
    assert r.status_code == 400                           # she has a factor: only a replacement is possible
    r = adm.post(f"/api/admin/people/{anna_pid}/enrolment", json={"username": "anna", "id_check": "passport", "purpose": "recovery"},
                 headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    code = r.json()["code"]
    assert app.state.repo.enrolments[-1].code_hash != code.encode()   # only the hash is kept
    pub = client(app, PUBLIC)
    me = enrol(pub, "anna", code.lower())                # typed in lower case: still fine
    _, r = _register_passkey(pub, PUBLIC, me["csrf"], "New phone")
    assert r.json()["signed_out"]
    acc = app.state.repo.account_by_username("anna")
    assert acc.totp_enc is None and [p.name for p in acc.passkeys] == ["New phone"]
    assert old.get("/api/user/overview").status_code == 401                     # every old session ended
    assert "enrolment code issued" in [x["what"] for x in adm.get("/api/admin/log").json()["changes"]]


def test_nobody_issues_a_code_for_themselves(app):
    adm, csrf = _admin(app)
    erik = next(a for a in app.state.repo.accounts.values() if a.username == "adm-erik")
    r = adm.post(f"/api/admin/people/{erik.person_id}/enrolment",
                 json={"username": "adm-erik", "id_check": "passport", "purpose": "recovery"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 403


def test_admin_without_setup_right_cannot_issue_admin_codes(app):
    adm = client(app, ADMIN)
    key = _enroll_admin(adm, "adm-lisa")
    _passkey_sign_in(adm, key, ADMIN)
    csrf = adm.get("/api/auth/me").json()["csrf"]
    erik = next(a for a in app.state.repo.accounts.values() if a.username == "adm-erik")
    r = adm.post(f"/api/admin/people/{erik.person_id}/enrolment",
                 json={"username": "adm-erik", "id_check": "passport", "purpose": "first"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 403
    omar = app.state.repo.account_by_username("omar")
    r = adm.post(f"/api/admin/people/{omar.person_id}/enrolment",
                 json={"username": "omar", "id_check": "passport", "purpose": "first"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200 and len(r.json()["code"]) == 23


def test_admin_enrolment_offers_no_authenticator_app(adm):
    me = enrol(adm, "adm-erik")
    assert me["enrol"]["totp_allowed"] is False
    assert adm.post("/api/auth/totp/setup", headers={"X-CSRF-Token": me["csrf"]}).status_code == 400


# ------------------------------------------------------------------ company logo
def _png_b64(w=400, h=100, fmt="PNG"):
    """A test logo as base64, with an empty margin around it."""
    import base64, io
    from PIL import Image, ImageDraw
    im = Image.new("RGBA" if fmt == "PNG" else "RGB", (w, h), (255, 255, 255, 0) if fmt == "PNG" else "white")
    ImageDraw.Draw(im).rectangle((40, 20, w - 40, h - 20), fill=(18, 64, 127, 255) if fmt == "PNG" else (18, 64, 127))
    out = io.BytesIO(); im.save(out, fmt)
    return base64.b64encode(out.getvalue()).decode()


def test_logo_upload_scale_and_delete(app):
    adm, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    r = adm.post("/api/settings/branding/logo", json={"image": _png_b64()}, headers=h)
    assert r.status_code == 200, r.text
    v = r.json()["logo"]["version"]
    assert (r.json()["logo"]["width"], r.json()["logo"]["height"]) == (321, 61)     # empty margins trimmed
    pub = client(app, PUBLIC)
    img = pub.get(f"/api/branding/logo/web.png?v={v}")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png" and "immutable" in img.headers["cache-control"]
    assert img.headers["x-content-type-options"] == "nosniff"
    from PIL import Image
    import io
    assert max(Image.open(io.BytesIO(img.content)).size) <= 512
    assert Image.open(io.BytesIO(pub.get("/api/branding/logo/card.png").content)).size[1] <= 80
    r = adm.post("/api/settings/branding", json={"company": "Nordvik AB", "scale": 80, "card_style": "colour"}, headers=h)
    assert r.json()["scale"] == 80
    card = next(x for x in app.state.repo.cards if x.card_no == "7K4M-92QX")
    l = app.state.repo.card_layout(card)
    assert l["company"] == "Nordvik AB" and l["logo"].startswith("data:image/png;base64,") and l["logo_scale"] == 80
    assert adm.post("/api/settings/branding/logo/delete", headers=h).json()["logo"] is None
    assert pub.get("/api/branding/logo/web.png").status_code == 404


def test_logo_refuses_svg_and_junk(app):
    import base64
    adm, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>').decode()
    assert adm.post("/api/settings/branding/logo", json={"image": svg}, headers=h).status_code == 400
    assert adm.post("/api/settings/branding/logo", json={"image": "not base64!"}, headers=h).status_code == 400
    gif = base64.b64encode(b"GIF89a" + b"\0" * 20).decode()
    assert adm.post("/api/settings/branding/logo", json={"image": gif}, headers=h).status_code == 400
    assert adm.post("/api/settings/branding/logo", json={"image": _png_b64(4100, 60)}, headers=h).status_code == 400
    assert adm.post("/api/settings/branding/logo", json={"image": _png_b64(fmt="JPEG")}, headers=h).status_code == 200


def test_logo_change_needs_setup_right(app):
    adm = client(app, ADMIN)
    key = _enroll_admin(adm, "adm-lisa")
    _passkey_sign_in(adm, key, ADMIN)
    csrf = adm.get("/api/auth/me").json()["csrf"]
    assert adm.post("/api/settings/branding/logo", json={"image": _png_b64()}, headers={"X-CSRF-Token": csrf}).status_code == 403
    pub = client(app, PUBLIC)
    assert pub.post("/api/settings/branding/logo", json={"image": _png_b64()}).status_code == 404   # not on the public host


def test_large_bodies_refused(app):
    pub = client(app, PUBLIC)
    r = pub.post("/api/auth/login", content=b"{" + b" " * 70000 + b"}", headers={"Content-Type": "application/json"})
    assert r.status_code == 413


# ------------------------------------------------------- card verification API
def _verify(c, body, key=None):
    """Call the card verification API with the demo key, or another one."""
    from sisal_web.seed import DEMO_VERIFY_KEY
    return c.post("/api/verify/v1/card", json=body, headers={"Authorization": f"Bearer {key or DEMO_VERIFY_KEY}", "Origin": ""})


def test_verify_api_by_qr_and_credential(app):
    repo = app.state.repo
    anna = next(x for x in repo.cards if x.card_no == "7K4M-92QX")
    machine = TestClient(app, base_url=PUBLIC)                 # no browser headers, no cookie
    r = _verify(machine, {"qr": anna.qr_ref})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["active"] and j["result"] == "ok" and j["card_no"] == "7K4M-92QX" and len(j["zones"]) == 5
    assert "name" not in j and "Anna" not in r.text
    assert _verify(machine, {"credential": anna.credential_ref}).json()["active"]
    ended = next(x for x in repo.cards if x.card_no == "4DXP-6NB8")
    assert _verify(machine, {"credential": ended.credential_ref}).json() | {"checked_at": 0} == \
        {"active": False, "card_no": "4DXP-6NB8", "result": "replaced", "checked_at": 0}


def test_verify_api_door_decision(app):
    repo = app.state.repo
    erik = next(x for x in repo.cards if x.card_no == "3HV8-PT6W")       # Erik holds High security
    anna = next(x for x in repo.cards if x.card_no == "7K4M-92QX")
    machine = TestClient(app, base_url=ADMIN)
    server_room = next(d["id"] for d in repo.doors if d["name"] == "Server room 102")
    e = _verify(machine, {"qr": erik.qr_ref, "door": server_room}).json()["door"]
    assert e["allowed"] and e["factors_needed"] == 2
    assert _verify(machine, {"qr": anna.qr_ref, "door": server_room}).json()["door"]["allowed"] is False
    assert _verify(machine, {"qr": anna.qr_ref, "door": 9999}).status_code == 404


def test_verify_api_needs_a_key_and_hides_reason_without_scope(app):
    repo = app.state.repo
    anna = next(x for x in repo.cards if x.card_no == "7K4M-92QX")
    machine = TestClient(app, base_url=PUBLIC)
    assert _verify(machine, {"qr": anna.qr_ref}, key="svk_wrong").status_code == 401
    assert machine.post("/api/verify/v1/card", json={"qr": anna.qr_ref}).status_code == 401
    assert _verify(machine, {"card_no": "7K4M-92QX"}).status_code == 422        # the card number is not accepted
    assert _verify(machine, {"qr": anna.qr_ref, "credential": anna.credential_ref}).status_code == 422
    adm, csrf = _admin(app)
    r = adm.post("/api/settings/verify-clients", json={"name": "Door B1", "reason": False}, headers={"X-CSRF-Token": csrf}).json()
    key = r["key"]
    ended = next(x for x in repo.cards if x.card_no == "4DXP-6NB8")
    assert "result" not in _verify(machine, {"qr": ended.qr_ref}, key=key).json()
    adm.post(f"/api/settings/verify-clients/{r['id']}/revoke", headers={"X-CSRF-Token": csrf})
    assert _verify(machine, {"qr": ended.qr_ref}, key=key).status_code == 401
    assert any(s.get("client") == "Door B1" for s in repo.scans)


def test_verify_api_wrong_keys_are_limited(app):
    machine = TestClient(app, base_url=PUBLIC)
    codes = [_verify(machine, {"qr": "A" * 24}, key=f"svk_guess{i}").status_code for i in range(32)]
    assert 429 in codes


# ------------------------------------------------------- issuer role (guard or helpdesk)
def _issuer(app):
    """adm-sara signed in (issuer at Site North). Returns the client and the headers for changes."""
    c = client(app, ADMIN)
    key = _enroll_admin(c, "adm-sara")
    _passkey_sign_in(c, key, ADMIN)
    return c, {"X-CSRF-Token": c.get("/api/auth/me").json()["csrf"]}


def _pid(app, name):
    """The id of a person, from their name."""
    return next(p.id for p in app.state.repo.people.values() if app.state.repo.name(p.id) == name)


def test_issuer_cannot_do_full_admin_work(app):
    c, h = _issuer(app)
    anna = _pid(app, "Anna Lindqvist")
    assert c.get("/api/admin/dashboard").status_code == 403
    assert c.get("/api/admin/log").status_code == 403
    assert c.get("/api/settings").status_code == 403
    assert c.post(f"/api/admin/people/{anna}/pnr", json={"reason": "just curious, really"}, headers=h).status_code == 403
    assert c.post(f"/api/admin/people/{anna}/block", json={"blocked": True, "reason": "test test"}, headers=h).status_code == 403
    assert c.post(f"/api/admin/people/{anna}/enrolment", json={"username": "anna", "id_check": "passport", "purpose": "recovery"},
                  headers=h).status_code == 403
    p = c.get(f"/api/admin/people/{anna}").json()
    assert "events" not in p and "accounts" not in p
    assert c.get("/api/auth/me").json()["account"]["admin_role"] == "issuer"
    # No way to create a person: there is no such endpoint on the admin host at all
    assert c.post("/api/admin/people", json={"name": "New"}, headers=h).status_code in (404, 405)


def test_issuer_sees_only_own_site(app):
    c, h = _issuer(app)
    names = {p["name"] for p in c.get("/api/admin/people").json()}
    assert "Anna Lindqvist" in names and "Lisa Berg" not in names            # Lisa is at Site South
    assert c.get(f"/api/admin/people/{_pid(app, 'Lisa Berg')}").status_code == 404
    assert c.post(f"/api/admin/people/{_pid(app, 'Lisa Berg')}/cards", json={"reason": "new"}, headers=h).status_code == 400


def test_issuer_reissues_lost_card_with_second_approver(app):
    c, h = _issuer(app)
    repo = app.state.repo
    anna = _pid(app, "Anna Lindqvist")
    r = c.post(f"/api/admin/people/{anna}/cards", json={"reason": "lost"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "ordered" and r.json()["layout"]["label"] == "EMPLOYEE"
    old = next(x for x in repo.cards if x.card_no == "7K4M-92QX")
    assert old.status == "ended" and old.end_reason == "lost"               # a lost card stops at once
    new_id = r.json()["id"]
    assert c.post(f"/api/admin/cards/{new_id}/approve", headers=h).status_code == 400   # not her own order
    assert c.post(f"/api/admin/people/{anna}/cards", json={"reason": "new"}, headers=h).status_code == 400  # one at a time
    adm, csrf = _admin(app)
    assert adm.post(f"/api/admin/cards/{new_id}/approve", headers={"X-CSRF-Token": csrf}).json()["status"] == "approved"


def test_second_approver_for_cards_can_be_turned_off(app):
    app.state.repo.policy["second_approver_cards"] = False
    c, h = _issuer(app)
    jon = _pid(app, "Jonas Ek")
    r = c.post(f"/api/admin/people/{jon}/cards", json={"reason": "damaged"}, headers=h).json()
    assert r["status"] == "approved" and r["layout"]["label"] == "CONTRACTOR"
    assert next(x for x in app.state.repo.cards if x.card_no == "C6TB-3MZ4").status == "active"   # damaged: works until hand-over


def test_issuer_gives_only_public_areas_and_parking(app):
    c, h = _issuer(app)
    repo = app.state.repo
    omar = _pid(app, "Jonas Ek")
    opts = c.get("/api/admin/grant-options").json()
    assert opts["zones"] == ["Common areas", "Parking"] and "Site South" not in opts["places"] and opts["second_approver_access"]
    assert c.post(f"/api/admin/people/{omar}/access", json={"zone": "Technical", "place": "Site North", "days": 30}, headers=h).status_code == 403
    assert c.post(f"/api/admin/people/{omar}/access", json={"zone": "High security", "place": "Server room 102", "days": 30}, headers=h).status_code == 403
    assert c.post(f"/api/admin/people/{omar}/access", json={"zone": "Parking", "place": "Site South", "days": 30}, headers=h).status_code == 403
    r = c.post(f"/api/admin/people/{omar}/access", json={"zone": "Parking", "place": "Garage A", "days": 30}, headers=h).json()
    assert r["status"] == "pending"                                          # second approver is on
    assert c.post(f"/api/admin/requests/{r['request_id']}", json={"approve": True}, headers=h).status_code == 400   # not her own
    adm, csrf = _admin(app)
    assert adm.post(f"/api/admin/requests/{r['request_id']}", json={"approve": True}, headers={"X-CSRF-Token": csrf}).json()["status"] == "approved"
    right = [x for x in repo.rights if x.person_id == omar and x.zone == "Parking"][-1]
    from sisal_web.repo import now
    assert 29 <= (right.valid_to - now()).days <= 30
    repo.policy["second_approver_access"] = False
    assert c.post(f"/api/admin/people/{omar}/access", json={"zone": "Common areas", "place": "Site North", "days": 90}, headers=h).json()["status"] == "given"


def test_issuer_cannot_decide_other_zones(app):
    c, h = _issuer(app)
    reqs = c.get("/api/admin/requests").json()
    assert all(q["what"] in ("Access: Common areas", "Access: Parking") for q in reqs)
    tech = next(q for q in app.state.repo.requests if q.what == "Access: Technical")
    assert c.post(f"/api/admin/requests/{tech.id}", json={"approve": True}, headers=h).status_code == 400


def test_issuer_card_types_standard_and_temporary(app):
    c, h = _issuer(app)
    repo = app.state.repo
    from sisal_web.repo import now
    assert c.get("/api/admin/grant-options").json()["designs"] == ["Standard", "Temporary"]
    sara_site = _pid(app, "Erik Holm")
    assert c.post(f"/api/admin/people/{sara_site}/cards", json={"reason": "lost", "design": "Visitor"}, headers=h).status_code == 400
    assert c.post(f"/api/admin/people/{sara_site}/cards", json={"reason": "lost", "design": "Temporary"}, headers=h).status_code == 400  # days needed
    r = c.post(f"/api/admin/people/{sara_site}/cards", json={"reason": "lost", "design": "Temporary", "days": 14}, headers=h).json()
    assert r["layout"]["label"] == "TEMPORARY" and r["layout"]["type"] == "temporary"
    card = repo.card(r["id"])
    assert 13 <= (card.valid_to - now()).days <= 14
    # Access from an issuer ends with the card, even when asked for longer
    repo.policy["second_approver_access"] = False
    g = c.post(f"/api/admin/people/{sara_site}/access", json={"zone": "Parking", "place": "Site North", "days": 200}, headers=h).json()
    assert g["status"] == "given" and g["days"] <= 14
    anna = _pid(app, "Anna Lindqvist")
    r = c.post(f"/api/admin/people/{anna}/cards", json={"reason": "renewal", "design": "Standard"}, headers=h).json()
    assert r["layout"]["label"] == "EMPLOYEE" and 729 <= (repo.card(r["id"]).valid_to - now()).days <= 730


def test_issuer_access_needs_a_card(app):
    c, h = _issuer(app)
    app.state.repo.policy["second_approver_access"] = False
    omar = _pid(app, "Omar Haddad")          # Site South, out of scope anyway
    sam = _pid(app, "Sami Laine")
    for x in app.state.repo.cards:
        if x.person_id == sam:
            x.status = "ended"
    r = c.post(f"/api/admin/people/{sam}/access", json={"zone": "Parking", "place": "Site North", "days": 10}, headers=h)
    assert r.status_code == 400 and "card" in r.json()["detail"]


def test_issuer_enrolment_codes_are_a_setting(app):
    c, h = _issuer(app)
    repo = app.state.repo
    anna = _pid(app, "Anna Lindqvist")
    body = {"username": "anna", "id_check": "passport", "purpose": "recovery"}
    assert "accounts" not in c.get(f"/api/admin/people/{anna}").json()
    assert c.post(f"/api/admin/people/{anna}/enrolment", json=body, headers=h).status_code == 403   # off by default
    repo.policy["issuer_enrolment"] = True
    accs = c.get(f"/api/admin/people/{anna}").json()["accounts"]
    assert [a["username"] for a in accs] == ["anna"]
    r = c.post(f"/api/admin/people/{anna}/enrolment", json=body, headers=h)
    assert r.status_code == 200 and r.json()["code"]
    # never an admin account, never another site, never themselves
    erik = _pid(app, "Erik Holm")
    assert all(a["kind"] != "admin" for a in c.get(f"/api/admin/people/{erik}").json()["accounts"])
    assert c.post(f"/api/admin/people/{erik}/enrolment", json={**body, "username": "adm-erik"}, headers=h).status_code == 403
    omar = _pid(app, "Omar Haddad")
    assert c.post(f"/api/admin/people/{omar}/enrolment", json={**body, "username": "omar", "purpose": "first"}, headers=h).status_code in (403, 404)


def test_issuer_sees_identity_details_without_pnr(app):
    c, h = _issuer(app)
    anna = _pid(app, "Anna Lindqvist")
    r = c.get(f"/api/admin/people/{anna}/identity").json()
    assert r["photo"].startswith("data:image/") and r["old_card"]["card_no"] == "7K4M-92QX"
    assert r["facts"]["name"] == "Anna Lindqvist"
    import re
    m = r["facts"]["pnr_masked"]
    assert re.fullmatch(r"\d{8}-\d\*\*\d", m)
    full = app.state.repo.read_pnr(app.state.repo.account_by_username("adm-erik"), anna, "test of the masking only")
    assert full not in str(r) and full.replace("-", "") not in str(r) and m[:8] == full[:8] and m[-1] == full[-1]
    assert any(e for e in app.state.repo.audit if "identity details shown" in str(e))
    omar = _pid(app, "Omar Haddad")       # other site
    assert c.get(f"/api/admin/people/{omar}/identity").status_code == 404


def test_directory_ids_validated():
    from sisal_web.directory_ids import DirectoryIdError, guid, normalise, sid
    assert sid("s-1-5-21-1004336348-1177238915-682003330-1105") == "S-1-5-21-1004336348-1177238915-682003330-1105"
    assert guid("{3F2504E0-4F89-41D3-9A0C-0305E82C3301}") == "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
    assert guid("3F2504E04F8941D39A0C0305E82C3301") == "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
    for bad in ("S-1-5-18", "S-1-5-21-1-2-3-500", "S-1-5-21-1-2-3-99999999999", "S-1-5-32-544", "not a sid"):
        with pytest.raises(DirectoryIdError):
            sid(bad)
    for bad in ("00000000-0000-0000-0000-000000000000", "3f2504e0-4f89-41d3-9a0c", "zzzzzzzz-4f89-41d3-9a0c-0305e82c3301"):
        with pytest.raises(DirectoryIdError):
            guid(bad)
    with pytest.raises(DirectoryIdError):
        normalise("other", {"system": "HR", "external_id": "a\x00b"})
    with pytest.raises(DirectoryIdError):
        normalise("ad", {"sid": "S-1-5-21-1-2-3-1105", "domain": "not a domain!"})


def test_directory_links_admin_only_unique_and_searchable(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    omar = _pid(app, "Omar Haddad")
    anna = _pid(app, "Anna Lindqvist")
    r = c.post(f"/api/admin/people/{omar}/directory-links", headers=h,
               json={"kind": "entra", "tenant_id": "72F988BF-86F1-41AF-91AB-2D7CD011DB47", "object_id": "{11111111-2222-4333-8444-555555555555}"})
    assert r.status_code == 200 and r.json()["object_id"] == "11111111-2222-4333-8444-555555555555"
    assert r.json()["tenant_id"] == "72f988bf-86f1-41af-91ab-2d7cd011db47"           # own value, as given
    # the same AD account cannot belong to two people
    r = c.post(f"/api/admin/people/{omar}/directory-links", headers=h,
               json={"kind": "ad", "sid": "S-1-5-21-1004336348-1177238915-682003330-1105"})
    assert r.status_code == 400 and "another person" in r.json()["detail"]
    assert c.post(f"/api/admin/people/{omar}/directory-links", headers=h, json={"kind": "ad", "sid": "S-1-5-18"}).status_code == 400
    # search by SID or GUID finds the person
    found = c.get("/api/admin/people", params={"q": "S-1-5-21-1004336348-1177238915-682003330-1105"}).json()
    assert [p["name"] for p in found] == ["Anna Lindqvist"]
    found = c.get("/api/admin/people", params={"q": "11111111222243338444555555555555"}).json()
    assert [p["name"] for p in found] == ["Omar Haddad"]
    links = c.get(f"/api/admin/people/{anna}").json()["directory_links"]
    assert {l["kind"] for l in links} == {"ad", "entra"}
    lid = links[0]["id"]
    assert c.delete(f"/api/admin/people/{anna}/directory-links/{lid}", headers=h).status_code == 200
    # issuers neither see nor change them
    ic, ih = _issuer(app)
    assert "directory_links" not in ic.get(f"/api/admin/people/{anna}").json()
    assert ic.post(f"/api/admin/people/{anna}/directory-links", headers=ih, json={"kind": "other", "system": "HR", "external_id": "1"}).status_code == 403


def test_tenant_and_domain_inherited_from_the_organisation(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    anna, jon = _pid(app, "Anna Lindqvist"), _pid(app, "Jonas Ek")
    links = {l["kind"]: l for l in c.get(f"/api/admin/people/{anna}").json()["directory_links"]}
    assert links["entra"]["tenant_inherited"] and links["entra"]["tenant_effective"] == "72f988bf-86f1-41af-91ab-2d7cd011db47"
    assert links["ad"]["domain_inherited"] and links["ad"]["domain_effective"] == "corp.example.se"
    # live: a change on the own company reaches Anna at once
    orgs = {o["ref"]: o for o in c.get("/api/settings/directories").json()}
    assert orgs["own"]["ad_domain"] == "corp.example.se" and orgs["1"]["name"] == "Nordbygg AB"
    assert c.post("/api/settings/directories/own", headers=h, json={"tenant_id": "{AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE}", "ad_domain": "NEW.Example.se"}).status_code == 200
    links = {l["kind"]: l for l in c.get(f"/api/admin/people/{anna}").json()["directory_links"]}
    assert links["entra"]["tenant_effective"] == "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee" and links["ad"]["domain_effective"] == "new.example.se"
    assert c.post("/api/settings/directories/own", headers=h, json={"tenant_id": "nope"}).status_code == 400
    # a partner's person inherits the partner's tenant; with no tenant anywhere, Entra needs one
    r = c.post(f"/api/admin/people/{jon}/directory-links", headers=h, json={"kind": "entra", "object_id": "22222222-3333-4444-8555-666666666666"})
    assert r.status_code == 200
    jl = [l for l in c.get(f"/api/admin/people/{jon}").json()["directory_links"] if l["kind"] == "entra"][0]
    assert jl["tenant_effective"] == "4d1c8a2e-7b3f-4e6a-9c1d-2f5e8b7a9c30" and jl["inherited_from"] == "Nordbygg AB"
    assert c.post("/api/settings/directories/1", headers=h, json={"tenant_id": None, "ad_domain": None}).status_code == 200
    r = c.post(f"/api/admin/people/{_pid(app, 'Sami Laine')}/directory-links", headers=h, json={"kind": "entra", "object_id": "33333333-3333-4444-8555-666666666666"})
    assert r.status_code == 400 and "organisation" in r.json()["detail"]


def test_issuer_note_security_report_and_hold(app):
    c, h = _issuer(app)
    repo = app.state.repo
    repo.policy["second_approver_cards"] = False            # even then, a held card waits for an admin
    jon = _pid(app, "Jonas Ek")
    base = {"reason": "lost", "design": "Standard"}
    assert c.post(f"/api/admin/people/{jon}/cards", headers=h, json={**base, "report_security": True, "note": "odd"}).status_code == 400
    r = c.post(f"/api/admin/people/{jon}/cards", headers=h,
               json={**base, "note": "Came with someone else's ID, left when asked", "report_security": True, "hold": True}).json()
    assert r["status"] == "ordered" and r["held"] and r["report"]["status"] == "open" and not r["may_approve"]
    assert "note" not in r["layout"]                         # never printed on the card
    assert c.post(f"/api/admin/cards/{r['id']}/approve", headers=h).status_code in (400, 403)   # issuer cannot release
    assert c.get("/api/admin/security-reports").status_code == 403                               # admins only
    a, csrf = _admin(app)
    ah = {"X-CSRF-Token": csrf}
    reps = a.get("/api/admin/security-reports").json()
    assert reps[0]["person"] == "Jonas Ek" and reps[0]["by"] == "adm-sara" and reps[0]["card_held"]
    assert a.get("/api/admin/dashboard").json()["security_reports"] == 1
    assert a.post(f"/api/admin/cards/{r['id']}/approve", headers=ah).status_code == 200
    assert not repo.card(r["id"]).held and repo.card(r["id"]).status == "approved"
    assert a.post(f"/api/admin/security-reports/{reps[0]['id']}/close", headers=ah, json={"outcome": "Called Nordbygg, identity confirmed"}).status_code == 200
    assert a.get("/api/admin/security-reports").json()[0]["status"] == "closed"


def test_database_smtp_and_install_check(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    d = c.get("/api/settings/database").json()
    assert d["sslmode"] == "verify-full" and d["in_use"] is False
    assert "password" not in str(d).lower().replace("password_file", "")
    t = c.post("/api/settings/database/test", headers=h).json()
    assert t[0]["status"] == "fail"                                   # no CA configured in demo
    # SMTP: plain text refused, password write-only and encrypted
    assert c.post("/api/settings/smtp", headers=h, json={"host": "smtp.example.se", "security": "none", "from_addr": "a@example.se"}).status_code == 422
    r = c.post("/api/settings/smtp", headers=h, json={"host": "smtp.example.se", "port": 587, "security": "starttls",
                                                     "username": "sisal", "password": "S3cret-pw", "from_addr": "sisal@example.se"}).json()
    assert r["password_set"] and "S3cret-pw" not in str(r) and "password_enc" not in r
    assert app.state.repo.smtp["password_enc"] != b"S3cret-pw" and app.state.repo.smtp_password() == "S3cret-pw"
    r = c.post("/api/settings/smtp", headers=h, json={"host": "smtp.example.se", "from_addr": "sisal@example.se"}).json()
    assert r["password_set"]                                          # empty keeps the old one
    assert "S3cret-pw" not in c.get("/api/settings/smtp").text
    chk = c.get("/api/settings/install-check").json()
    ids = {x["id"]: x["status"] for x in chk["checks"]}
    assert ids["mode"] == "warn" and ids["hosts"] == "pass" and ids["keys"] == "warn" and ids["demo-secrets"] == "warn"
    assert set(chk["summary"]) == {"pass", "warn", "fail", "info"}
    ic, ih = _issuer(app)
    assert ic.get("/api/settings/install-check").status_code == 403


def test_smtp_test_refuses_plaintext_server():
    """A local server without STARTTLS is refused, never used in plain text."""
    import socket, threading
    from sisal_web.install import smtp_test
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    port = srv.getsockname()[1]
    def serve():
        """A mail server that does not offer STARTTLS."""
        conn, _ = srv.accept()
        f = conn.makefile("rwb")
        conn.sendall(b"220 test ESMTP\r\n")
        while True:
            line = f.readline()
            if not line:
                break
            if line.upper().startswith((b"EHLO", b"HELO")):
                conn.sendall(b"250-test\r\n250 AUTH PLAIN\r\n")
            elif line.upper().startswith(b"QUIT"):
                conn.sendall(b"221 bye\r\n"); break
            else:
                conn.sendall(b"250 ok\r\n")
        conn.close()
    threading.Thread(target=serve, daemon=True).start()
    r = smtp_test({"host": "127.0.0.1", "port": port, "security": "starttls", "username": "u", "from_addr": "a@b.se"}, "pw", timeout=3)
    srv.close()
    assert r["status"] == "fail" and "STARTTLS" in r["detail"]


def test_security_dashboard_is_role_based_and_flexible(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    d = c.get("/api/admin/secdash").json()
    assert d["role"] == "setup" and "pnr" in d["shown"] and "install" in d["panels"]
    ic, ih = _issuer(app)
    i = c2 = ic.get("/api/admin/secdash").json()
    assert i["role"] == "issuer" and set(i["shown"]) <= {"my_reports", "held", "lost"}
    assert not {"pnr", "denied", "install", "reports"} & {p["id"] for p in i["available"]}
    assert i["role_defaults"] is None
    # an issuer cannot add panels beyond the role, nor change role defaults
    assert ic.post("/api/admin/secdash/prefs", headers=ih, json={"panels": ["pnr"]}).status_code == 403
    assert ic.post("/api/admin/secdash/defaults", headers=ih, json={"role": "issuer", "panels": ["held"]}).status_code == 403
    assert ic.post("/api/admin/secdash/prefs", headers=ih, json={"panels": ["lost", "held"]}).status_code == 200
    assert ic.get("/api/admin/secdash").json()["shown"] == ["lost", "held"]
    # setup admin sets what issuers see by default; an issuer's own choice wins until reset
    assert c.post("/api/admin/secdash/defaults", headers=h, json={"role": "issuer", "panels": ["held"]}).status_code == 200
    assert c.post("/api/admin/secdash/defaults", headers=h, json={"role": "issuer", "panels": ["pnr"]}).status_code == 403
    assert ic.get("/api/admin/secdash").json()["shown"] == ["lost", "held"]
    assert ic.post("/api/admin/secdash/prefs", headers=ih, json={"panels": None}).status_code == 200
    assert ic.get("/api/admin/secdash").json()["shown"] == ["held"]


def test_driver_permit_card_clearance_and_api(app):
    from sisal_web.seed import DEMO_TRAINING_KEY, DEMO_VERIFY_KEY
    repo = app.state.repo
    a, csrf = _admin(app)
    ah = {"X-CSRF-Token": csrf}
    ic, ih = _issuer(app)
    pia, jon, anna = _pid(app, "Pia Nordin"), _pid(app, "Jonas Ek"), _pid(app, "Anna Lindqvist")
    # options: Site North levels, Pia cleared for B by the training system
    o = ic.get(f"/api/admin/people/{pia}/permit-options").json()
    north = next(x for x in o["options"] if x["owner"] == "site:Site North")
    assert north["example"] and {l["code"]: bool(l["clearance"]) for l in north["levels"]}["B"]
    assert not o["may_clear"]
    # issuer: only cleared levels
    r = ic.post(f"/api/admin/people/{pia}/permits", headers=ih, json={"owner": "site:Site North", "levels": ["B", "C"]})
    assert r.status_code == 403 and "C" in r.json()["detail"]
    r = ic.post(f"/api/admin/people/{pia}/permits", headers=ih, json={"owner": "site:Site North", "levels": ["B"], "years": 2})
    assert r.status_code == 200
    card = r.json()
    assert card["layout"]["type"] == "permit" and card["layout"]["zones"] == [] and card["layout"]["permit"]["levels"][0]["code"] == "B"
    assert repo.card(card["id"]).valid_to <= repo.card_until(pia)       # never longer than the ID card
    # issuer cannot clear; admin can
    assert ic.post(f"/api/admin/people/{anna}/permit-clearances", headers=ih, json={"owner": "site:Site North", "code": "C", "cleared": True}).status_code == 403
    assert a.post(f"/api/admin/people/{anna}/permit-clearances", headers=ah, json={"owner": "site:Site North", "code": "C", "cleared": True}).status_code == 200
    # API: only a key with the scope, person by directory account
    api = client(app, PUBLIC)
    body = {"person": {"ad_sid": "S-1-5-21-1004336348-1177238915-682003330-1105"}, "owner": "site:Site North", "level": "D"}
    assert api.post("/api/verify/v1/permit-clearance", json=body, headers={"Authorization": f"Bearer {DEMO_VERIFY_KEY}"}).status_code == 403
    r = api.post("/api/verify/v1/permit-clearance", json=body, headers={"Authorization": f"Bearer {DEMO_TRAINING_KEY}"})
    assert r.status_code == 200 and r.json()["cleared"]
    assert repo.clearance(anna, "site:Site North", "D")["source"] == "api:Training system (demo)"
    assert any(e["who"] == "api:Training system (demo)" for e in repo.audit)
    body["level"] = "Z"
    assert api.post("/api/verify/v1/permit-clearance", json=body, headers={"Authorization": f"Bearer {DEMO_TRAINING_KEY}"}).status_code == 400
    body["person"] = {"entra_object_id": "99999999-9999-4999-8999-999999999999"}; body["level"] = "D"
    assert api.post("/api/verify/v1/permit-clearance", json=body, headers={"Authorization": f"Bearer {DEMO_TRAINING_KEY}"}).status_code == 404
    # a driver permit never opens a door, and its scan shows levels, not zones
    jp = next(c for c in repo.cards if c.card_no == "F4RB-7KQ2")
    v = api.post("/api/verify/v1/card", json={"qr": jp.qr_ref, "door": repo.doors[0]["id"]}, headers={"Authorization": f"Bearer {DEMO_VERIFY_KEY}"}).json()
    assert v["active"] and v["kind"] == "permit" and v["door"]["allowed"] is False and "zones" not in v
    s = api.get(f"/api/scan/{jp.qr_ref}").json()
    assert s["kind"] == "permit" and [l["code"] for l in s["permit"]["levels"]] == ["A", "B"]
    # issuing a driver permit does not touch the ID card
    assert any(c.person_id == jon and c.kind == "id" and c.status == "active" for c in repo.cards)
