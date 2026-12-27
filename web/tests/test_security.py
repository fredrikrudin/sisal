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
    code = code_for("anna")                    # taken once: a new code is valid as soon as the next 30 seconds begin
    answers = []
    for c in (client(app, PUBLIC), client(app, PUBLIC)):
        r = c.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]})
        answers.append(c.post("/api/auth/totp", json={"code": code}, headers={"X-CSRF-Token": r.json()["csrf"]}).status_code)
    assert answers == [200, 401]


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
    people = c.post("/api/admin/people/search", json={"q": "198504122386"}, headers={"X-CSRF-Token": csrf}).json()
    assert len(people) == 1 and people[0]["name"] == "Anna Lindqvist"
    pid = people[0]["id"]
    assert c.post(f"/api/admin/people/{pid}/pnr", json={"reason": "x"}, headers={"X-CSRF-Token": csrf}).status_code == 422
    r = c.post(f"/api/admin/people/{pid}/pnr", json={"reason": "Checking identity at reception"}, headers={"X-CSRF-Token": csrf})
    assert r.json()["pnr"] == "19850412-2386"
    assert c.get("/api/admin/log").json()["sensitive_reads"][0]["reason"] == "Checking identity at reception"


def test_admin_cannot_block_self_or_confirm_own_right(app):
    c, csrf = _admin(app)
    erik = c.post("/api/admin/people/search", json={"q": "Erik"}, headers={"X-CSRF-Token": csrf}).json()[0]["id"]
    assert c.post(f"/api/admin/people/{erik}/block", json={"blocked": True, "reason": "testing it"},
                  headers={"X-CSRF-Token": csrf}).status_code == 400
    assert c.post("/api/settings/admin-rights/2/confirm", headers={"X-CSRF-Token": csrf}).status_code == 400   # Erik gave it
    assert c.post("/api/settings/admin-rights/3/confirm", headers={"X-CSRF-Token": csrf}).status_code == 200


def test_blocking_signs_person_out(app):
    u = client(app, PUBLIC)
    sign_in(u, "anna")
    c, csrf = _admin(app)
    anna = c.post("/api/admin/people/search", json={"q": "Anna"}, headers={"X-CSRF-Token": csrf}).json()[0]["id"]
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
    c, csrf = _admin(app)
    r = c.post("/api/admin/people/search", json={"q": "19850412-2384"}, headers={"X-CSRF-Token": csrf})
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


def test_production_needs_a_client_certificate_for_admins(monkeypatch):
    rest = dict(mode="production", db_ca_file="ca.crt", data_key_base="data-keys", db_cert_file="web.crt", db_key_file="web.key")
    with pytest.raises(RuntimeError, match="SISAL_REQUIRE_ADMIN_CLIENT_CERT"):
        Settings(**rest).check()
    Settings(**rest, require_admin_client_cert=True).check()
    Settings().check()                                          # the demo does without
    monkeypatch.setenv("SISAL_REQUIRE_ADMIN_CLIENT_CERT", "1")          # as in deploy/postgresql.md
    assert Settings.from_env().require_admin_client_cert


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
def _consent(c, h, card_id, gdpr=True, ssl=True):
    """The holder answers on the desk's screen. Needed before every hand-over."""
    r = c.post(f"/api/admin/cards/{card_id}/consent", json={"gdpr": gdpr, "ssl": ssl, "lang": "sv"}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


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
    _consent(c, h, sami)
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


def test_desk_stops_a_card_without_ordering_a_new_one(app):
    """An issuer or an admin stops a card in use as lost or stolen. Never their own, and never at another site."""
    repo = app.state.repo
    c, h = _issuer(app)
    stop = lambda card, reason: c.post(f"/api/admin/cards/{card.id}/stop", json={"reason": reason}, headers=h)
    card = next(x for x in repo.cards if x.card_no == "7K4M-92QX")           # Anna's, in use
    assert c.get(f"/api/admin/cards/{card.id}").json()["may_stop"]
    assert c.post(f"/api/admin/cards/{card.id}/stop", json={"reason": "lost"}).status_code == 403      # no CSRF token
    assert stop(card, "returned").status_code == 422 and stop(card, "cancelled").status_code == 400 and card.status == "active"
    before = len(repo.cards)
    r = stop(card, "stolen").json()
    assert r["status"] == "ended" and not r["may_stop"] and card.end_reason == "stolen" and len(repo.cards) == before
    assert stop(card, "lost").status_code == 400 and card.end_reason == "stolen"         # the first reason stays
    assert any(e["what"] == "card ended (stolen)" and e["site"] == "Site North" for e in repo.audit)
    sara = next(a.person_id for a in repo.accounts.values() if a.username == "adm-sara")
    for person in (sara, _pid(app, "Lisa Berg")):                            # her own card, and one at Site South
        other = next(x for x in repo.cards if x.person_id != card.person_id and x.status == "active")
        owner, other.person_id = other.person_id, person
        assert stop(other, "lost").status_code in (400, 404) and other.status == "active"
        other.person_id = owner


def test_card_on_its_way_can_only_be_cancelled(app):
    repo = app.state.repo
    c, h, card = _omars_card(app)                                            # printed, not handed over
    url = f"/api/admin/cards/{card.id}/stop"
    assert c.post(url, json={"reason": "lost"}, headers=h).status_code == 400 and card.status == "produced"
    assert c.post(url, json={"reason": "cancelled"}, headers=h).json()["status"] == "ended"
    assert _hand_over(c, h, card).status_code == 400
    assert c.post(f"/api/admin/people/{card.person_id}/cards", json={"reason": "new"}, headers=h).status_code == 200   # free to order again


def test_held_card_is_not_cancelled_by_an_issuer(app):
    """Otherwise the hold could be avoided: cancel the card, and order it again without the hold."""
    repo = app.state.repo
    c, h = _issuer(app)
    card = c.post(f"/api/admin/people/{_pid(app, 'Jonas Ek')}/cards", headers=h,
                  json={"reason": "damaged", "note": "Came with someone else's ID", "hold": True}).json()
    url = f"/api/admin/cards/{card['id']}/stop"
    assert not card["may_stop"] and c.post(url, json={"reason": "cancelled"}, headers=h).status_code == 400
    assert repo.card(card["id"]).status == "ordered"
    adm, csrf = _admin(app)
    assert adm.post(url, json={"reason": "cancelled"}, headers={"X-CSRF-Token": csrf}).json()["status"] == "ended"


def test_guest_whose_card_is_lost_is_still_on_site(app):
    """The guest is still here without a card. Check-out works, and does not ask about a card that is gone."""
    app.state.repo.policy["second_approver_guests"] = False
    c, h = _issuer(app)
    v = c.post("/api/admin/guests", json=_guest(app), headers=h).json()
    card = v["card"]["id"]
    assert c.post(f"/api/admin/cards/{card}/print", headers=h).status_code == 200
    _consent(c, h, card)
    assert c.post(f"/api/admin/cards/{card}/hand-over", json={"id_check": "passport"}, headers=h).status_code == 200
    assert c.post(f"/api/admin/cards/{card}/stop", json={"reason": "lost"}, headers=h).json()["visit"]["status"] == "on_site"
    out = c.post(f"/api/admin/guests/{v['id']}/check-out", json={"card_returned": False}, headers=h).json()
    assert out["status"] == "ended" and app.state.repo.card(card).end_reason == "lost"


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
    found = c.post("/api/admin/people/search", json={"q": "S-1-5-21-1004336348-1177238915-682003330-1105"}, headers=h).json()
    assert [p["name"] for p in found] == ["Anna Lindqvist"]
    found = c.post("/api/admin/people/search", json={"q": "11111111222243338444555555555555"}, headers=h).json()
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
    assert ids["packages"] == "warn"                                  # a certificate made at the start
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
    assert i["role"] == "issuer" and set(i["shown"]) <= {"my_reports", "held", "consent", "lost"}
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


def test_vehicle_symbols_on_driver_permit(app):
    """A level can have a symbol, and an issued card keeps the one that is printed on it."""
    a, csrf = _admin(app)
    h, url = {"X-CSRF-Token": csrf}, "/api/settings/permits/site:Site North"
    level = {"code": "L", "name": "Lastbil", "vehicle": "lorry"}
    old = next(c for c in app.state.repo.cards if c.card_no == "F4RB-7KQ2")
    r = a.post(url, headers=h, json={"levels": [level, {"code": "X", "name": "Other"}]})
    assert r.status_code == 200 and [l["vehicle"] for l in r.json()["levels"]] == ["lorry", ""]
    assert a.post(url, headers=h, json={"levels": [{**level, "vehicle": "spaceship"}]}).status_code == 400
    assert old.permit["levels"][0]["vehicle"] == "pallet_truck"       # an issued card keeps what is printed on it
    card = a.post(f"/api/admin/people/{_pid(app, 'Pia Nordin')}/permits", headers=h, json={"owner": "site:Site North", "levels": ["L", "X"], "years": 1}).json()
    assert [l["vehicle"] for l in card["layout"]["permit"]["levels"]] == ["lorry", ""]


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
    assert [l["vehicle"] for l in s["permit"]["levels"]] == ["pallet_truck", "forklift"]
    # issuing a driver permit does not touch the ID card
    assert any(c.person_id == jon and c.kind == "id" and c.status == "active" for c in repo.cards)


# ------------------------------------------------------------------ guests
def _guest(app, **kw):
    """A valid registration for a visit until tomorrow. Keywords replace fields."""
    from datetime import timedelta
    from sisal_web.repo import LOCAL, now
    return {"name": "Greta Gäst", "company": "Besök AB", "site": "Site North", "host_name": "Erik Holm", "host_phone": "+46 70 174 06 06",
            "host_email": "erik@example.com", "guest_phone": "+46 70 174 06 10", "guest_email": "greta@example.com",
            "last_day": (now().astimezone(LOCAL).date() + timedelta(days=1)).isoformat(), "zones": ["Common areas", "Parking"], "plate": "dem12x", **kw}


def test_issuer_registers_a_guest_with_card_access_and_host(app):
    """From the desk to check-out: one registration, one approval, print, hand-over, and everything stops."""
    from sisal_web.repo import LOCAL
    repo = app.state.repo
    c, h = _issuer(app)
    r = c.post("/api/admin/guests", json=_guest(app), headers=h)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["host"] == {"name": "Erik Holm", "phone": "+46 70 174 06 06"} and v["status"] == "waiting"
    assert v["zones"] == [] and v["zones_waiting"] == ["Common areas", "Parking"]
    cid = v["card"]["id"]
    assert c.post(f"/api/admin/cards/{cid}/approve", headers=h).status_code == 400          # not by the one who ordered it
    assert not c.get(f"/api/admin/cards/{cid}").json()["may_print"]
    adm, csrf = _admin(app)
    ah = {"X-CSRF-Token": csrf}
    card = adm.post(f"/api/admin/cards/{cid}/approve", headers=ah).json()                   # card and access in one step
    assert card["may_print"] and card["visit"]["zones"] == ["Common areas", "Parking"] and card["visit"]["host"]["phone"]
    l = card["layout"]
    assert l["type"] == "temporary" and l["guest"] and l["role"] == "Guest, Besök AB" and l["photo"] is None
    assert [z["mark"] for z in l["zones"]] == ["A", "\u2013", "\u2013", "\u2013", "E"]      # printed although the visit is short
    assert l["valid_to"] == _guest(app)["last_day"]
    assert l["parking"] == "DEM 12X"                                                        # car symbol and number plate
    assert "174" not in str(l)                                                              # the host's phone is never printed
    visit = repo.last_visit(v["person_id"])
    assert visit.ends.astimezone(LOCAL).hour == 0
    assert all(x.valid_to == visit.ends for x in repo.rights_of(v["person_id"]))
    assert c.post(f"/api/admin/cards/{cid}/print", headers=h).status_code == 200
    _consent(c, h, cid)
    assert c.post(f"/api/admin/cards/{cid}/hand-over", json={"id_check": "passport"}, headers=h).status_code == 200
    door = next(d for d in repo.doors if d["name"] == "Garage A barrier")
    qr = repo.card(cid).qr_ref
    assert _verify(client(app, PUBLIC), {"qr": qr, "door": door["id"]}).json()["door"]["allowed"]
    assert next(x for x in c.get("/api/admin/guests").json()["open"] if x["id"] == v["id"])["status"] == "on_site"
    out = c.post(f"/api/admin/guests/{v['id']}/check-out", json={"card_returned": True}, headers=h).json()
    assert out["status"] == "ended" and out["zones"] == [] and repo.card(cid).end_reason == "returned"
    assert not _verify(client(app, PUBLIC), {"qr": qr, "door": door["id"]}).json()["active"]
    assert c.post(f"/api/admin/guests/{v['id']}/check-out", json={"card_returned": True}, headers=h).status_code == 404


def test_guest_details_are_encrypted_and_not_logged(app):
    c, h = _issuer(app)
    v = c.post("/api/admin/guests", json=_guest(app), headers=h).json()
    repo = app.state.repo
    x = repo.last_visit(v["person_id"])
    assert b"Erik" not in x.host_name_enc and b"174" not in x.host_phone_enc and b"12X" not in x.plate_enc
    assert not any("Greta" in str(a) or "174 06 06" in str(a) or "12X" in str(a) or "@example.com" in str(a) for a in repo.audit)


def test_guest_registration_is_checked_before_anything_is_saved(app):
    from datetime import timedelta
    from sisal_web.repo import LOCAL, now
    repo = app.state.repo
    c, h = _issuer(app)
    before = (len(repo.people), len(repo.cards), len(repo.visits), len(repo.requests))
    today = now().astimezone(LOCAL).date()
    for kw, code in (({"name": " "}, 400), ({"host_name": ""}, 400), ({"host_phone": "call reception"}, 400), ({"host_phone": "12"}, 400), ({"guest_phone": ""}, 400), ({"guest_email": "a@b.se\nBcc: x@y.se"}, 400),
                     ({"company": "see https://bad.example"}, 400),
                     ({"last_day": (today - timedelta(days=1)).isoformat()}, 400), ({"last_day": (today + timedelta(days=30)).isoformat()}, 400),
                     ({"last_day": "9999-12-31"}, 400), ({"site": "Site South"}, 403), ({"zones": ["Common areas", "Parking", "High security"]}, 403),
                     ({"plate": None}, 400), ({"plate": "<b>"}, 400), ({"zones": ["Common areas"]}, 400),
                     ({"host_person_id": _pid(app, "Lisa Berg")}, 404), ({"person_id": _pid(app, "Erik Holm")}, 404)):
        r = c.post("/api/admin/guests", json=_guest(app, **kw), headers=h)
        assert r.status_code == code, (kw, r.text)
    assert before == (len(repo.people), len(repo.cards), len(repo.visits), len(repo.requests))


def test_guest_rules_for_issuers_are_settings(app):
    c, h = _issuer(app)
    app.state.repo.policy["second_approver_guests"] = False
    v = c.post("/api/admin/guests", json=_guest(app), headers=h).json()
    assert v["status"] == "ready" and v["zones"] == ["Common areas", "Parking"]              # ready to print at once
    erik = _pid(app, "Pia Nordin")                                                           # others keep the ordinary setting
    assert c.post(f"/api/admin/people/{erik}/cards", json={"reason": "lost"}, headers=h).json()["status"] == "ordered"
    app.state.repo.policy["issuer_guests"] = False
    assert c.post("/api/admin/guests", json=_guest(app), headers=h).status_code == 403
    assert c.get("/api/admin/guests").json()["may_register"] is False
    adm, csrf = _admin(app)
    assert adm.post("/api/admin/guests", json=_guest(app), headers={"X-CSRF-Token": csrf}).status_code == 200


def test_guest_gets_nothing_beyond_the_visit(app):
    from datetime import timedelta
    from sisal_web.repo import now
    repo = app.state.repo
    repo.policy["second_approver_guests"] = False
    c, h = _issuer(app)
    v = c.post("/api/admin/guests", json=_guest(app, zones=["Common areas"], plate=None), headers=h).json()
    pid, visit = v["person_id"], repo.last_visit(v["person_id"])
    r = c.post(f"/api/admin/people/{pid}/access", json={"zone": "Parking", "place": "Site North", "days": 90}, headers=h).json()
    assert r["days"] == 2 and max(x.valid_to for x in repo.rights_of(pid)) == visit.ends
    assert c.get(f"/api/admin/people/{pid}/permit-options").json()["options"] == []          # no driver permit
    repo.card(v["card"]["id"]).status = "active"
    assert c.post(f"/api/admin/people/{pid}/cards", json={"reason": "lost", "design": "Standard"}, headers=h).status_code == 400
    new = c.post(f"/api/admin/people/{pid}/cards", json={"reason": "lost"}, headers=h).json()
    assert new["design"] == "Temporary" and repo.card(new["id"]).valid_to == visit.ends
    repo.card(new["id"]).status = "active"
    visit.ends = now() - timedelta(minutes=1)
    assert next(x for x in c.get("/api/admin/guests").json()["open"] if x["id"] == v["id"])["status"] == "overdue"
    assert c.post(f"/api/admin/people/{pid}/access", json={"zone": "Parking", "place": "Site North", "days": 1}, headers=h).status_code == 403
    again = _guest(app, person_id=pid, name=None)
    assert c.post("/api/admin/guests", json=again, headers=h).status_code == 400             # check out first
    out = c.post(f"/api/admin/guests/{v['id']}/check-out", json={"card_returned": False}, headers=h).json()
    assert out["card_returned"] is False and repo.card(new["id"]).end_reason == "lost"
    assert c.post("/api/admin/guests", json=again, headers=h).json()["person_id"] == pid     # same person, new visit
    assert len([x for x in repo.visits if x.person_id == pid]) == 2


def test_issuer_at_another_site_does_not_see_guests(app):
    c, h = _issuer(app)
    adm, csrf = _admin(app)
    v = adm.post("/api/admin/guests", json=_guest(app, site="Site South", zones=[], plate=None), headers={"X-CSRF-Token": csrf}).json()
    assert v["id"] not in [x["id"] for x in c.get("/api/admin/guests").json()["open"]]
    assert c.post(f"/api/admin/guests/{v['id']}/check-out", json={"card_returned": True}, headers=h).status_code == 404
    assert client(app, PUBLIC).get("/api/admin/guests").status_code == 404


def _anna(app):
    """anna signed in on the public site. Returns the client and the headers for changes."""
    pub = client(app, PUBLIC)
    return pub, {"X-CSRF-Token": sign_in(pub, "anna")["csrf"]}


def _pre(**kw):
    """A valid pre-registration for today and tomorrow. Keywords replace fields."""
    from datetime import timedelta
    from sisal_web.repo import today
    return {"name": "Peder Förbokad", "company": "Besök AB", "site": "Site North", "phone": "+46 70 174 06 07", "email": "anna@example.com",
            "guest_phone": "+46 70 174 06 11", "guest_email": "peder@example.com", "plate": "DEM-34Y",
            "first_day": today().isoformat(), "last_day": (today() + timedelta(days=1)).isoformat(), **kw}


def test_host_preregisters_and_the_desk_completes_it(app):
    """The host and the desk are two people, so no third one has to approve."""
    from datetime import timedelta
    from sisal_web.repo import today
    repo = app.state.repo
    pub, ph = _anna(app)
    v = pub.post("/api/user/guests", json=_pre(), headers=ph).json()
    assert v["status"] == "expected" and v["plate"] == "DEM 34Y" and v["card_no"] is None
    assert not repo.rights_of(v["person_id"]) and not repo.cards_of(v["person_id"])          # nothing before the desk has met them
    c, h = _issuer(app)
    seen = next(x for x in c.get("/api/admin/guests").json()["open"] if x["id"] == v["id"])
    assert seen["host"] == {"name": "Anna Lindqvist", "phone": "+46 70 174 06 07"} and seen["preregistered"]
    r = c.post(f"/api/admin/guests/{v['id']}/arrived", json={"plate": "dem 56z"}, headers=h).json()
    assert r["status"] == "ready" and r["zones"] == ["Common areas", "Parking"] and r["vehicle"]["plate"] == "DEM 56Z"
    card = repo.card(r["card"]["id"])
    assert card.ordered_by == repo.account_by_username("anna").person_id and card.approved_by != card.ordered_by
    assert c.post(f"/api/admin/guests/{v['id']}/arrived", json={}, headers=h).status_code == 404
    assert pub.post(f"/api/user/guests/{v['id']}/cancel", headers=ph).status_code == 400     # too late
    later = pub.post("/api/user/guests", json=_pre(first_day=(today() + timedelta(days=3)).isoformat(), last_day=(today() + timedelta(days=3)).isoformat()), headers=ph).json()
    assert c.post(f"/api/admin/guests/{later['id']}/arrived", json={}, headers=h).status_code == 400   # not yet
    assert pub.post(f"/api/user/guests/{later['id']}/cancel", headers=ph).json()["status"] == "ended"
    for kw in ({"plate": "?"}, {"phone": ""}, {"guest_email": ""}, {"email": "x"}, {"name": ""}, {"first_day": "2020-01-01"}, {"last_day": (today() + timedelta(days=60)).isoformat()}):
        assert pub.post("/api/user/guests", json=_pre(**kw), headers=ph).status_code == 400, kw
    repo.policy["host_preregister"] = False
    assert pub.post("/api/user/guests", json=_pre(), headers=ph).status_code == 403


def test_host_who_works_at_the_desk_still_needs_a_second_person(app):
    repo = app.state.repo
    sara = repo.account_by_username("adm-sara")
    from sisal_web.repo import today
    v = repo.preregister_guest(sara, "Site North", "+46 70 174 06 07", "s@example.com", "+46 70 174 06 11", "p@example.com", today(), today(), "Peder Förbokad")
    assert repo.guest_arrived(v.id, sara).status == "ordered" and repo.visit_status(v) == "waiting"


def test_host_acknowledges_or_does_not_know_the_guest(app):
    repo = app.state.repo
    pub, ph = _anna(app)
    c, h = _issuer(app)
    reg = lambda: c.post("/api/admin/guests", json=_guest(app, host_person_id=_pid(app, "Anna Lindqvist")), headers=h).json()
    a = reg()
    mine = next(x for x in pub.get("/api/user/guests").json()["visits"] if x["id"] == a["id"])
    assert mine["needs_answer"] and mine["card_no"] == a["card"]["card_no"] and mine["last_day"] == a["last_day"]
    assert pub.post(f"/api/user/guests/{a['id']}/answer", json={"known": True}, headers=ph).json()["host_answer"] == "confirmed"
    assert pub.post(f"/api/user/guests/{a['id']}/answer", json={"known": False}, headers=ph).status_code == 400
    assert repo.card(a["card"]["id"]).status == "ordered"                                    # it does not replace the approval
    b = reg()
    pub.post(f"/api/user/guests/{b['id']}/answer", json={"known": False}, headers=ph)
    repo.card(b["card"]["id"]).status = "approved"
    assert "does not know" in " ".join(c.get(f"/api/admin/cards/{b['card']['id']}").json()["print_blockers"])
    repo.card(b["card"]["id"]).status = "produced"
    assert c.post(f"/api/admin/cards/{b['card']['id']}/hand-over", json={"id_check": "passport"}, headers=h).status_code == 400
    other = c.post("/api/admin/guests", json=_guest(app), headers=h).json()                  # someone else's guest
    assert pub.post(f"/api/user/guests/{other['id']}/answer", json={"known": True}, headers=ph).status_code == 404


def test_guest_and_vehicle_api(app):
    from sisal_web.seed import DEMO_GUEST_KEY, DEMO_VERIFY_KEY
    m = TestClient(app, base_url=PUBLIC)
    k = {"Authorization": f"Bearer {DEMO_GUEST_KEY}"}
    assert m.get("/api/verify/v1/guests").status_code == 401
    assert m.get("/api/verify/v1/guests", headers={"Authorization": f"Bearer {DEMO_VERIFY_KEY}"}).status_code == 403
    assert m.post("/api/verify/v1/vehicle", json={"plate": "DEM 01A"}, headers={"Authorization": f"Bearer {DEMO_VERIFY_KEY}"}).status_code == 403
    g = {x["guest"]: x for x in m.get("/api/verify/v1/guests", params={"site": "Site North"}, headers=k).json()["guests"]}
    assert g["Maria Sandell"]["status"] == "on_site" and g["Maria Sandell"]["vehicle"] == {"plate": "DEM 01A", "parking_allowed": True}
    assert g["Maria Sandell"]["host"]["name"] == "Anna Lindqvist" and g["Peter Hallberg"]["status"] == "expected"
    assert m.get("/api/verify/v1/guests", params={"site": "Site South"}, headers=k).json()["guests"] == []
    car = lambda p, **kw: m.post("/api/verify/v1/vehicle", json={"plate": p, **kw}, headers=k).json()
    here = car("dem-01a")
    assert here["known"] and here["parking_allowed"] and "Maria" not in str(here)
    soon = car("XYZ98A")
    assert soon["expected_today"] and not soon["parking_allowed"]
    assert not car("NOP 111")["known"] and not car("DEM 01A", site="Site South")["known"]
    maria = _pid(app, "Maria Sandell")
    app.state.repo.people[maria].blocked = True
    assert not car("DEM 01A")["parking_allowed"]


def test_guest_ticket_and_host_notice_by_mail(app, monkeypatch):
    """The ticket goes out at once for a pre-registered guest, and the host hears when the card is handed over."""
    from sisal_web import mailer
    repo, sent = app.state.repo, []

    class Server:
        """A mail server that only collects."""
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def send_message(self, m): sent.append(m)
    monkeypatch.setattr(mailer, "connect", lambda cfg, pw: Server())
    pub, ph = _anna(app)
    v = pub.post("/api/user/guests", json=_pre(company="A & B"), headers=ph).json()
    assert repo.last_visit(v["person_id"]).mails == {"ticket": "not_set_up"} and not sent       # no mail server yet
    repo.smtp |= {"host": "mail.example.com", "from_addr": "sisal@example.com"}
    w = pub.post("/api/user/guests", json=_pre(company="A & B"), headers=ph).json()
    visit = repo.last_visit(w["person_id"])
    m = sent.pop()
    text, html = m.get_body(("plain",)).get_content(), m.get_body(("html",)).get_content()
    assert m["To"] == "peder@example.com" and visit.code in text and "Anna Lindqvist" in text and "DEM 34Y" in text and visit.code in html
    assert [p.get_content_type() for p in m.walk()].count("image/png") == 1
    c, h = _issuer(app)
    a = c.post(f"/api/admin/guests/{w['id']}/arrived", json={}, headers=h).json()
    assert a["code"] == visit.code and len(sent) == 1 and "/consent#" in sent[0].get_body(("plain",)).get_content()   # the consent, now that there is a card
    assert sent.pop()["To"] == "peder@example.com"
    c.post(f"/api/admin/cards/{a['card']['id']}/print", headers=h)
    _consent(c, h, a['card']['id'])
    assert c.post(f"/api/admin/cards/{a['card']['id']}/hand-over", json={"id_check": "passport"}, headers=h).status_code == 200
    assert [x["To"] for x in sent] == ["anna@example.com"] and w["last_day"] in sent[0].get_body(("plain",)).get_content()
    sent.clear()
    assert pub.post(f"/api/user/guests/{v['id']}/cancel", headers=ph).status_code == 200 and not sent     # never had a ticket
    x = pub.post("/api/user/guests", json=_pre(), headers=ph).json()
    pub.post(f"/api/user/guests/{x['id']}/cancel", headers=ph)
    assert [m["Subject"].split()[-1] for m in sent][-1] == "cancelled"
    import smtplib
    def down(cfg, pw): raise smtplib.SMTPRecipientsRefused({"peder@example.com": (550, b"peder@example.com unknown")})
    monkeypatch.setattr(mailer, "connect", down)
    y = pub.post("/api/user/guests", json=_pre(), headers=ph)
    assert y.status_code == 200 and repo.last_visit(y.json()["person_id"]).mails == {"ticket": "failed"}  # never stops the visit
    adm, csrf = _admin(app)
    r = adm.get("/api/settings/mail-log")
    page = r.json()
    assert page["set_up"] and page["mails"][0]["status"] == "failed" and page["mails"][0]["error"] == "The server refused the recipient"
    assert page["week"]["sent"] == 5 and page["week"]["not_set_up"] == 1
    assert set(page["mails"][0]) == {"id", "at", "kind", "status", "error", "site", "server"}                               # no personal data
    shown = str([{k: v for k, v in m.items() if k != "at"} for m in page["mails"]])                                        # the digits of a time can be any
    assert not any(t in shown for t in ("@", "Peder", "DEM", "174", visit.code))
    assert c.get("/api/settings/mail-log").status_code == 403


def test_each_site_has_its_own_mail_server_or_the_default(app, monkeypatch):
    """A site's own server is used for its guests only, and never gets the default server's password."""
    from sisal_web import mailer
    repo, used = app.state.repo, []

    class Server:
        """A mail server that only notes who sent what."""
        def __init__(self, cfg, pw): self.who = (cfg["host"], pw)
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def send_message(self, m): used.append((*self.who, m["From"]))
    monkeypatch.setattr(mailer, "connect", Server)
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    save = lambda **kw: c.post("/api/settings/smtp", headers=h, json={"username": "u", "from_addr": "sisal@example.se", "from_name": "SISAL", **kw})
    assert save(host="mail.example.se", password="default-pw").status_code == 200
    r = save(site="Site South", host="south.example.se", from_addr="south@example.se").json()
    assert not r["uses_default"] and not r["password_set"]                                    # not the default's password
    assert save(site="Site South", host="south.example.se", from_addr="south@example.se", password="south-pw").json()["password_set"]
    assert save(site="Nowhere", host="x.example.se").status_code == 404 and save(site="Site North", host=None).status_code == 400
    assert c.get("/api/settings/smtp", params={"site": "Site North"}).json()["uses_default"]
    assert [x["own"] for x in c.get("/api/settings/smtp/sites").json()] == [False, True, False]
    pub, ph = _anna(app)
    for site in ("Site North", "Site South"):
        assert pub.post("/api/user/guests", json=_pre(site=site), headers=ph).status_code == 200
    assert used == [("mail.example.se", "default-pw", "SISAL <sisal@example.se>"), ("south.example.se", "south-pw", "SISAL <south@example.se>")]
    assert [m["server"] for m in c.get("/api/settings/mail-log").json()["mails"]] == ["own", "default"]
    assert {"smtp", "smtp:Site South"} <= {x["id"] for x in c.get("/api/settings/install-check").json()["checks"]}
    assert not save(host="new.example.se").json()["password_set"]                             # a new server never gets the old password
    assert c.post("/api/settings/smtp/use-default", json={"site": "Site South"}, headers=h).json()["uses_default"]
    assert "Site South" not in repo.site_smtp


def test_guest_details_are_deleted_after_the_visit(app):
    """30 days after check-out by default. The host can keep a recurring guest for up to 365. The logs keep no name."""
    from datetime import timedelta
    from sisal_web.repo import Event, now
    repo = app.state.repo
    pub, ph = _anna(app)
    c, h = _issuer(app)
    v = pub.post("/api/user/guests", json=_pre(), headers=ph).json()
    assert v["keep_days"] == 30 and v["delete_at"]                       # would be deleted even if the guest never comes
    pid, visit = v["person_id"], next(x for x in repo.visits if x.id == v["id"])
    c.post(f"/api/admin/guests/{v['id']}/arrived", json={}, headers=h)
    visit.ends = now() - timedelta(days=400)
    assert repo.delete_at(visit) is None and repo.delete_old_guests() == 0  # not checked out: the card may still be out there
    c.post(f"/api/admin/guests/{v['id']}/check-out", json={"card_returned": True}, headers=h)
    repo.events.append(Event(now(), pid, "Main entrance", "allow"))
    visit.ended_at = now() - timedelta(days=29)
    assert repo.delete_old_guests() == 0

    for bad in (0, 31, 366, 10000):
        assert pub.post(f"/api/user/guests/{v['id']}/keep", json={"days": bad}, headers=ph).status_code == 400
        assert pub.post("/api/user/guests", json=_pre(keep_days=bad), headers=ph).status_code == 400
    assert pub.post(f"/api/user/guests/{v['id']}/keep", json={"days": 365}, headers=ph).json()["keep_days"] == 365
    visit.ended_at = now() - timedelta(days=364)
    assert repo.delete_old_guests() == 0
    again = pub.post("/api/user/guests", json=_pre(person_id=pid), headers=ph).json()
    assert again["keep_days"] == 365                                     # a recurring guest stays one
    visit.ended_at = now() - timedelta(days=366)
    assert len(repo.cards_of(pid)) == 1
    assert repo.delete_old_guests() == 1 and pid in repo.people          # the old visit goes, the guest is still expected
    assert not repo.cards_of(pid)                                        # the old card shows the name and number plate
    pub.post(f"/api/user/guests/{again['id']}/cancel", headers=ph)
    last = next(x for x in repo.visits if x.id == again["id"])
    last.ended_at = now() - timedelta(days=366)
    repo.people[pid].blocked = True
    assert repo.delete_old_guests() == 0                                 # a block must not disappear with the guest
    repo.people[pid].blocked = False
    assert repo.delete_old_guests() == 1 and pid not in repo.people
    assert not repo.cards_of(pid) and not any(x.person_id == pid for x in repo.rights + repo.requests)
    assert repo.name(pid) == "Deleted guest" and repo.audit[-1]["detail"] == "1 visits, 1 guests"
    assert c.get("/api/admin/guests").status_code == 200 and pub.get("/api/user/guests").status_code == 200


def test_only_the_host_chooses_how_long_a_guest_is_kept(app):
    repo = app.state.repo
    c, h = _issuer(app)
    other = next(a for a in repo.accounts.values() if a.kind != "admin" and a.username != "anna")
    v = next(x for x in repo.visits if x.host_person_id == repo.account_by_username("anna").person_id)
    import pytest as _pytest
    with _pytest.raises(LookupError):
        repo.keep_guest(other, v.id, 90)


def test_old_guests_are_deleted_while_the_app_runs(app):
    """The job in main.py starts with the app."""
    from datetime import timedelta
    from sisal_web.repo import now
    v = app.state.repo.visits[0]
    v.arrived_at, v.ended_at = v.arrived_at or now(), now() - timedelta(days=31)
    with TestClient(app):
        import time
        time.sleep(0.2)
    assert v not in app.state.repo.visits


# ---------------------------------------------------------------------- consent
def _omars_card(app):
    """Omar's card, printed and waiting for hand-over. Returns the admin client, its headers, and the card."""
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    card = next(x for x in app.state.repo.cards if x.card_no == "8MRW-5JH7")
    assert c.post(f"/api/admin/cards/{card.id}/print", headers=h).status_code == 200
    return c, h, card


def _hand_over(c, h, card):
    return c.post(f"/api/admin/cards/{card.id}/hand-over", json={"id_check": "passport"}, headers=h)


def test_no_hand_over_without_consent_which_is_saved_with_the_card(app):
    """Both parts are needed, each has its own answer, and the date and the exact text stay with the card."""
    c, h, card = _omars_card(app)
    r = _hand_over(c, h, card)
    assert r.status_code == 400 and "GDPR" in r.json()["detail"] and "säkerhetsskyddslagen" in r.json()["detail"]
    assert _consent(c, h, card.id, ssl=False)["consent"]["status"] == "partly"
    r = _hand_over(c, h, card)
    assert r.status_code == 400 and "GDPR" not in r.json()["detail"]
    out = _consent(c, h, card.id)
    assert out["consent"]["status"] == "given" and out["consent"]["at"] and out["consent"]["witness"] == "adm-erik"
    assert len(out["consent_history"]) == 2 and out["consent_missing"] is None
    assert _hand_over(c, h, card).status_code == 200
    a = card.consents[-1]
    assert a["version"] and "säkerhetsskyddslagen (2018:585)" in " ".join(a["text"]["ssl"]["body"]) and a["text"]["gdpr"]["agree"]


def test_what_consent_is_needed_is_a_setting(app):
    """Off = shown, but optional. The text must still have been shown before the hand-over."""
    c, h, card = _omars_card(app)
    p = app.state.repo.policy
    p["consent_ssl"] = False
    assert _hand_over(c, h, card).status_code == 400
    p["consent_gdpr"] = False
    assert "has not been shown" in _hand_over(c, h, card).json()["detail"]
    assert c.post(f"/api/admin/cards/{card.id}/consent/shown", headers=h).json()["consent_missing"] is None
    assert _hand_over(c, h, card).status_code == 200 and not card.consents
    r = c.post("/api/settings/policy", json={**p, "consent_gdpr": True}, headers=h)
    assert r.json()["consent_gdpr"] is True and r.json()["consent_ssl"] is False


def test_consent_by_link_without_sign_in_and_withdrawal(app, monkeypatch):
    """The mail holds both texts and a link. The link answers for that card only, and can also withdraw."""
    import re
    from sisal_web import mailer
    c, h, card = _omars_card(app)
    repo, sent = app.state.repo, []

    class Server:
        """A mail server that only collects."""
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def send_message(self, m): sent.append(m)
    monkeypatch.setattr(mailer, "connect", lambda cfg, pw: Server())
    to = {"to": "omar@example.com"}
    assert c.post(f"/api/admin/cards/{card.id}/consent/mail", json=to, headers=h).json() == {"status": "not_set_up"}
    repo.smtp |= {"host": "mail.example.com", "from_addr": "sisal@example.com"}
    assert c.post(f"/api/admin/cards/{card.id}/consent/mail", json={"to": "x"}, headers=h).status_code == 400
    assert c.post(f"/api/admin/cards/{card.id}/consent/mail", json=to, headers=h).json() == {"status": "sent"}
    body = sent[0].get_body(("plain",)).get_content()
    assert "GDPR" in body and "säkerhetsskyddslagen" in body and "Protective Security Act" in body and "Omar" not in body
    link = re.search(r"/consent#(\S+)", body).group(1)
    assert "omar@example.com" not in repr(repo.audit) + repr(repo.mail_log) and link not in repr(card)
    pub = client(app, PUBLIC)
    seen = pub.post("/api/consent/view", json={"link": link})
    assert seen.json()["card_no"] == card.card_no and seen.json()["state"]["status"] == "none" and "Omar" not in seen.text
    assert card.consents == []                                              # opening the page answers nothing
    ans = lambda ok, l=link: pub.post("/api/consent/answer", json={"link": l, "gdpr": ok, "ssl": ok, "lang": "en"})
    assert ans(True, "A" * 32).status_code == 404
    assert ans(True).json()["status"] == "given" and _hand_over(c, h, card).status_code == 200
    assert ans(False).json()["status"] == "withdrawn" and card.status == "active"     # an admin decides about the card
    d = c.get("/api/admin/secdash").json()["panels"]["consent"]
    assert d["count"] == 1 and d["items"][0]["card_no"] == card.card_no
    card.status = "ended"
    assert ans(True).status_code == 404
    assert client(app, ADMIN).post("/api/consent/view", json={"link": link}).status_code == 404


def test_consent_link_used_by_someone_else_is_logged(app):
    """Whoever has the link can answer, also the admin who made it. The signs of that are in the log and at the desk."""
    c, h, card = _omars_card(app)
    repo, link = app.state.repo, []
    make = repo.new_consent_link
    repo.new_consent_link = lambda *a: link.append(make(*a).split("#")[1]) or "https://x/#y"
    def new_link(ip):
        assert c.post(f"/api/admin/cards/{card.id}/consent/link", headers=h).status_code == 200
        card.consent_links[-1]["ip"] = ip or card.consent_links[-1]["ip"]
        return link[-1]
    def answer(pub, l):
        body = {"link": l, "gdpr": True, "ssl": True, "lang": "sv"}
        assert pub.post("/api/consent/view", json={"link": l}).status_code == 200
        r = pub.post("/api/consent/answer", json=body, headers={"X-CSRF-Token": pub.get("/api/auth/me").json().get("csrf") or ""})
        assert r.status_code == 200 and "by_other" not in r.text                # the page does not say what was noticed
        return c.get(f"/api/admin/cards/{card.id}").json()["consent_history"][-1]["by_other"]
    events = lambda: [e for e in repo.audit if e["event"].startswith("consent link opened")]
    assert answer(client(app, PUBLIC), new_link("192.0.2.7")) is None and not events()           # the holder's own phone
    assert any(e["event"] == "consent given" and "QR code from adm-erik" in e["detail"] for e in repo.audit)
    assert answer(client(app, PUBLIC), new_link(None)) == "address"
    assert len(events()) == 1 and "adm-erik" in events()[0]["detail"] and events()[0]["site"] == "Site South"
    pub, _ = _anna(app)
    assert answer(pub, new_link("192.0.2.7")) == "signed_in" and events()[-1]["who"] == "anna"


def test_consent_in_my_sisal_is_for_own_cards_only(app):
    pub, ph = _anna(app)
    cards = pub.get("/api/user/overview").json()["cards"]
    mine = next(x for x in cards if x["status"] == "active")
    assert mine["consent"]["status"] == "none"
    yes = {"gdpr": True, "ssl": True, "lang": "sv"}
    assert pub.post(f"/api/user/cards/{mine['id']}/consent", json=yes, headers=ph).json()["status"] == "given"
    other = next(x for x in app.state.repo.cards if x.card_no == "8MRW-5JH7")
    assert pub.post(f"/api/user/cards/{other.id}/consent", json=yes, headers=ph).status_code == 404 and not other.consents
    assert pub.post(f"/api/user/cards/{mine['id']}/consent", json=yes).status_code == 403          # no CSRF token


def test_nobody_records_consent_for_their_own_card_or_another_site(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    erik = next(x for x in app.state.repo.cards if x.card_no == "3HV8-PT6W")
    yes = {"gdpr": True, "ssl": True, "lang": "sv"}
    assert c.post(f"/api/admin/cards/{erik.id}/consent", json=yes, headers=h).status_code == 400
    c, h = _issuer(app)
    lisa = next(x for x in app.state.repo.cards if x.card_no == "9RZD-4KM2")       # Site South
    assert c.post(f"/api/admin/cards/{lisa.id}/consent", json=yes, headers=h).status_code == 404
    assert c.post(f"/api/admin/cards/{lisa.id}/consent/link", headers=h).status_code == 404


def test_guest_with_an_address_gets_the_consent_when_the_card_is_ordered(app, monkeypatch):
    from sisal_web import mailer
    sent = []
    monkeypatch.setattr(mailer, "send_consent", lambda r, card, to: sent.append((card.person_id, to)))
    c, h = _issuer(app)
    g = _guest(app, guest_email="guest@example.com")
    v = c.post("/api/admin/guests", json=g, headers=h).json()
    assert sent == [(v["person_id"], "guest@example.com")]


# ------------------------------------------------------- the notice that use is logged
def test_everyone_with_a_sign_in_confirms_the_logging_notice(app):
    """Asked once, saved with date and text, and asked again when the retention time changes."""
    pub, ph = _anna(app)
    assert pub.get("/api/auth/me").json()["notice_due"] is True
    n = pub.get("/api/auth/notice").json()
    assert all(law in str(n["text"]["sv"]) for law in ("2025:1506", "GDPR", "2018:585"))
    assert "IP address" in str(n["text"]["en"]) and "12 months" in str(n["text"]["en"])   # the security log's default
    months = app.state.repo.policy.pop("log_retention_months")
    bare = str(pub.get("/api/auth/notice").json()["text"]["en"])
    assert "IP" not in bare and "12 months" not in bare                                  # no promise without the log
    app.state.repo.policy["log_retention_months"] = months
    body = {"version": n["version"], "lang": "sv"}
    assert pub.post("/api/auth/notice", json=body, headers=ph).status_code == 200
    acc = app.state.repo.account_by_username("anna")
    assert pub.get("/api/auth/me").json()["notice_due"] is False and acc.notices[0]["at"] and acc.notices[0]["text"]["title"]
    app.state.repo.policy["log_retention_months"] = 18
    assert pub.get("/api/auth/me").json()["notice_due"] is True
    assert "18 months" in str(pub.get("/api/auth/notice").json()["text"]["en"])
    assert pub.post("/api/auth/notice", json=body, headers=ph).status_code == 409                                  # the old text
    assert client(app, PUBLIC).get("/api/auth/notice").status_code == 401


def test_what_i_have_agreed_to_shows_my_own_answers_with_dates(app):
    pub, ph = _anna(app)
    mine = next(x for x in pub.get("/api/user/overview").json()["cards"] if x["status"] == "active")
    pub.post(f"/api/user/cards/{mine['id']}/consent", json={"gdpr": True, "ssl": True, "lang": "sv"}, headers=ph)
    pub.post(f"/api/user/cards/{mine['id']}/consent", json={"gdpr": False, "ssl": False, "lang": "sv"}, headers=ph)
    pub.post("/api/auth/notice", json={"version": pub.get("/api/auth/notice").json()["version"], "lang": "en"}, headers=ph)
    a = pub.get("/api/auth/agreements").json()
    assert [x["card_no"] for x in a["cards"]] == [mine["card_no"]] and len(a["notices"]) == 1 and a["notices"][0]["at"]
    assert [x["withdrawn"] for x in a["cards"][0]["answers"]] == [True, False] and a["cards"][0]["answers"][0]["text"]["ssl"]["body"]
    c, csrf = _admin(app)
    assert mine["card_no"] not in c.get("/api/auth/agreements").text                       # erik sees his own only


# ------------------------------------------------------------------ change password
def test_change_password(app):
    """Needs a fresh factor, the current password and a good new one. Ends other sessions; admins have none to change."""
    from datetime import timedelta
    from sisal_web.repo import now
    pub, ph = _anna(app)
    other = client(app, PUBLIC)
    acc, old, new = app.state.repo.account_by_username("anna"), DEMO["anna"][1], "kaffe molnet cykel 41"
    post = lambda cur, nw: pub.post("/api/auth/password", json={"current": cur, "new": nw}, headers=ph)
    assert post("wrong", new).status_code == 400 and acc.failed == 1
    for bad in ("short", "anna-anna-anna-2", "aaaaaaaaaaaaaaa", old):
        assert post(old, bad).status_code == 400
    s = next(s for s in app.state.sessions._s.values() if s.account_id == acc.id)
    s.verified_at = now() - timedelta(minutes=6)
    assert post(old, new).status_code == 403                                               # no fresh proof
    s.verified_at = now()
    from sisal_web.sessions import Session
    app.state.sessions.create(Session(acc.id, "public", "full", timedelta(hours=1), timedelta(hours=1)))
    assert post(old, new).status_code == 200
    assert sum(x.account_id == acc.id for x in app.state.sessions._s.values()) == 1        # only this session is left
    login = lambda p: other.post("/api/auth/login", json={"username": "anna", "password": p}).status_code
    assert login(old) == 401 and login(new) == 200
    assert pub.get("/api/auth/me").json()["mfa"]["history"][0]["what"] == "password changed" and new not in repr(app.state.repo.audit)
    for _ in range(5):
        post("wrong", new)
    assert post(new, "another good phrase 7").status_code == 403                           # locked, as at sign-in
    c, csrf = _admin(app)
    assert c.post("/api/auth/password", json={"current": "x", "new": new}, headers={"X-CSRF-Token": csrf}).status_code == 400


# ------------------------------------------------------- scanning at the desk
def test_scan_names_the_person_only_at_the_admins_own_site(app):
    repo = app.state.repo
    c, _ = _issuer(app)
    own = next(x for x in repo.cards if repo.name(x.person_id) == "Anna Lindqvist" and x.kind == "id" and x.status == "active")
    assert c.get(f"/api/admin/scan/{own.qr_ref}").json()["person_id"] == own.person_id
    sara = repo.account_by_username("adm-sara")
    other = next(x for x in repo.cards if not repo.in_scope(sara, x.person_id))
    r = c.get(f"/api/admin/scan/{other.qr_ref}").json()
    assert r["person_id"] is None and "name" not in r and c.get(f"/api/admin/cards/{other.id}").status_code == 404


def test_guest_scan_is_off_until_an_admin_turns_it_on(app):
    repo = app.state.repo
    c, h = _issuer(app)
    v = next(v for v in repo.visits if repo.visit_status(v) == "expected")
    here = next(x for x in repo.cards if x.visit_id and x.status == "active")
    assert c.get(f"/api/admin/scan/ticket/{v.code}").status_code == 403
    assert c.get(f"/api/admin/scan/{here.qr_ref}").json()["check_out"] is None

    repo.policy["guest_scan"] = True
    r = c.get(f"/api/admin/scan/ticket/{v.code.lower()}").json()
    assert r["visit"]["id"] == v.id and r["may_check_in"] and v.arrived_at is None       # the scan itself changes nothing
    c.post(f"/api/admin/guests/{v.id}/arrived", json={}, headers=h)
    assert not c.get(f"/api/admin/scan/ticket/{v.code}").json()["may_check_in"]           # a ticket works once
    out = c.get(f"/api/admin/scan/{here.qr_ref}").json()["check_out"]
    assert out == here.visit_id
    assert c.post(f"/api/admin/guests/{out}/check-out", json={"card_returned": True}, headers=h).status_code == 200
    r = c.get(f"/api/admin/scan/{here.qr_ref}").json()
    assert not r["active"] and r["check_out"] is None


def test_ticket_from_another_site_looks_unknown(app):
    repo = app.state.repo
    repo.policy["guest_scan"] = True
    v = next(v for v in repo.visits if repo.visit_status(v) == "expected")
    v.site = next(l["name"] for l in repo.locations if l.get("code") and l["name"] != "Site North")
    c, _ = _issuer(app)
    a, b = c.get(f"/api/admin/scan/ticket/{v.code}"), c.get("/api/admin/scan/ticket/2222-2222")
    assert (a.status_code, a.json()) == (b.status_code, b.json()) == (404, a.json())


def test_only_the_setup_admin_turns_on_guest_scan(app):
    c, csrf = _admin(app)
    h = {"X-CSRF-Token": csrf}
    p = c.get("/api/settings").json()["policy"]
    assert p["guest_scan"] is False
    assert c.post("/api/settings/policy", json=p | {"guest_scan": True}, headers=h).status_code == 200
    assert app.state.repo.policy["guest_scan"] is True


def test_licence_is_compared_but_never_shown_or_logged(app):
    repo = app.state.repo
    c, h = _issuer(app)
    pid = _pid(app, "Anna Lindqvist")
    say = lambda code: c.post(f"/api/admin/people/{pid}/licence", json={"code": code}, headers=h)
    for code in ("8504122386", "198504122386"):                    # ten digits on the licence; twelve also work
        assert say(code).json() == {"result": "match"}
    assert say("8504122387").json() == {"result": "invalid"}
    assert any(x["what"] == "driving licence matched the person" and x["category"] == "read" for x in repo.audit)
    assert "8504122386" not in str(repo.audit) and "850412" not in str(repo.audit)
    guest = next(v.person_id for v in repo.visits if repo.visit_status(v) == "on_site")
    assert c.post(f"/api/admin/people/{guest}/licence", json={"code": "8504122386"}, headers=h).json() == {"result": "none"}
    assert "8504122386" not in c.post(f"/api/admin/people/{pid}/licence", json={"code": "8504122386" * 3}, headers=h).text


def test_licence_check_cannot_be_used_to_guess_the_hidden_digits(app):
    c, h = _issuer(app)
    pid = _pid(app, "Anna Lindqvist")
    other = "8112189876"                                            # valid, and somebody else's
    for _ in range(4):
        assert c.post(f"/api/admin/people/{pid}/licence", json={"code": other}, headers=h).json() == {"result": "other"}
    assert c.post(f"/api/admin/people/{pid}/licence", json={"code": "8504122386"}, headers=h).status_code == 429
    assert "driving licence did not match the person" in [x["what"] for x in app.state.repo.audit]


def test_licence_check_stays_at_the_issuers_site(app):
    repo = app.state.repo
    c, h = _issuer(app)
    sara = repo.account_by_username("adm-sara")
    away = next(p for p in repo.people if not repo.in_scope(sara, p))
    assert c.post(f"/api/admin/people/{away}/licence", json={"code": "8504122386"}, headers=h).status_code == 404
    assert c.post(f"/api/admin/people/{sara.person_id}/licence", json={"code": "8504122386"}, headers=h).status_code == 403


def _mrz(state="SWE", name="LINDQVIST<<ANNA", birth="850412", expires="350101", optional="198504122386"):
    """The two lines of a made-up passport, with right check digits."""
    from sisal_web.passport import check_digit as cd
    no, opt = "AB1234567", optional.ljust(14, "<")
    two = f"{no}{cd(no)}{state.ljust(3, '<')}{birth}{cd(birth)}F{expires}{cd(expires)}{opt}{cd(opt)}"
    return f"P<{state.ljust(3, '<')}{name}".ljust(44, "<")[:44] + two + str(cd(two[:10] + two[13:20] + two[21:43]))


def test_passport_lines_are_read_as_icao_9303_says():
    from sisal_web.passport import PassportError, parse, same_name
    # The Swedish specimen in PRADO (SWE-AP-03002): the optional data is the personnummer
    lines = "P<SWESPECIMEN<<SVEN".ljust(44, "<") + "59000005<7SWE8703145M1208021198703142391<<48"
    p = parse(lines)
    assert (p.state, p.surnames, p.given, p.birth, p.expires.isoformat(), p.optional) == \
        ("SWE", ("SPECIMEN",), ("SVEN",), "870314", "2012-08-02", "198703142391")
    assert parse("P<UTOERIKSSON<<ANNA<MARIA".ljust(44, "<") + "L898902C36UTO7408122F1204159ZE184226B<<<<<10").given == ("ANNA", "MARIA")   # Doc 9303
    for i in (44, 53, 57, 65, 72, 87):                               # one wrong character is found
        with pytest.raises(PassportError):
            parse(lines[:i] + ("1" if lines[i] != "1" else "2") + lines[i + 1:])
    assert parse(_mrz("D", "MUSTER<<ERIKA", optional="")).state == "D"

    def same(name, mrz, **kw):
        return same_name(name, parse(_mrz(name=mrz, **kw)))
    for name, mrz in (("Åsa Öberg", "OEBERG<<AASA"), ("Åsa Öberg", "OBERG<<ASA<MARIA"), ("Jürgen Groß", "GROSS<<JUERGEN"),
                      ("Anna-Lena O'Brien", "OBRIEN<<ANNA<LENA"), ("José Muñoz", "MUNOZ<GARCIA<<JOSE"), ("Søren Ærø", "AEROE<<SOEREN"),
                      ("Maximiliana Konstantinopolitanska", "KONSTANTINOPOLITANSKA<<ANNA<MAXIMILIANA")):
        assert same(name, mrz), (name, mrz)
    for name, mrz in (("Anna Lindqvist", "LINDBERG<<ANNA"), ("Anna Lindqvist", "LINDQVIST<<ERIK"), ("Anna", "LINDQVIST<<ANNA"), ("李 小龍", "LI<<XIAOLONG")):
        assert not same(name, mrz), (name, mrz)


def test_passport_is_compared_but_never_shown_or_logged(app):
    repo = app.state.repo
    c, h = _issuer(app)
    pid = _pid(app, "Anna Lindqvist")
    guest = next(v.person_id for v in repo.visits if repo.visit_status(v) == "on_site")
    say = lambda p=pid, **kw: c.post(f"/api/admin/people/{p}/passport", json={"code": _mrz(**kw)}, headers=h).json()["result"]
    assert say() == "match"
    assert say(name="NYTT<<ANNA") == "match"                                   # the number decides, a surname can be new
    assert say(state="NOR", optional="") == "details"                          # birth date and name
    assert say(state="NOR") == "details"                                       # only Sweden's optional data is a personnummer
    assert say(state="NOR", optional="", name="HANSEN<<KARI") == "name"
    assert say(expires="200101") == "expired"
    first, last = repo.name(guest).upper().split(" ", 1)
    assert say(guest, name=f"{last}<<{first}") == "name_only"
    assert say(guest, name="HANSEN<<KARI") == "name"
    assert c.post(f"/api/admin/people/{pid}/passport", json={"code": _mrz()[:-1] + "<"}, headers=h).json() == {"result": "invalid"}
    log = str(repo.audit)
    for secret in ("AB1234567", "8504122386", "850412", "LINDQVIST"):
        assert secret not in log
    assert "AB1234567" not in c.post(f"/api/admin/people/{pid}/passport", json={"code": _mrz() + "<"}, headers=h).text
    sara, away = repo.account_by_username("adm-sara"), next(p for p in repo.people if not repo.in_scope(repo.account_by_username("adm-sara"), p))
    assert c.post(f"/api/admin/people/{away}/passport", json={"code": _mrz()}, headers=h).status_code == 404
    assert c.post(f"/api/admin/people/{sara.person_id}/passport", json={"code": _mrz()}, headers=h).status_code == 403


def test_passports_and_licences_share_the_limit_on_wrong_numbers(app):
    c, h = _issuer(app)
    pid = _pid(app, "Anna Lindqvist")
    post = lambda kind, code: c.post(f"/api/admin/people/{pid}/{kind}", json={"code": code}, headers=h)
    for expires in ("350101", "200101"):                                       # an expired one is not a way around it
        assert post("passport", _mrz(optional="198112189876", expires=expires)).json() == {"result": "other"}
    assert post("passport", _mrz(state="NOR", birth="811218", optional="")).json() == {"result": "other"}
    assert post("licence", "8112189876").json() == {"result": "other"}
    assert post("passport", _mrz()).status_code == post("licence", "8504122386").status_code == 429


# ------------------------------------------------------- consent by replying to an e-mail
GDPR_SV, SSL_SV = "Jag samtycker till att mina personuppgifter behandlas", "Jag samtycker till registerkontroll och särskild personutredning"
GDPR_EN, SSL_EN = "I consent to my personal data being processed", "I consent to a register check and a special personal investigation"


@pytest.mark.parametrize("text, answer", [
    (f"{GDPR_SV}\n{SSL_SV}", ("sv", True, True)),
    (f"Hej!\n\n{GDPR_SV.upper()}.\n\nMed vänlig hälsning\nOmar Haddad\n070-123 45 67", ("sv", True, False)),
    (f"{SSL_EN}\nSent from my iPhone", ("en", False, True)),
    ("I consent to a register check and a\nspecial personal investigation", ("en", False, True)),          # broken by the mail program
    ("Jag samtycker inte", ("sv", False, False)), ("I withdraw my consent.", ("en", False, False)),
    (f"{GDPR_SV}\n\nDen ons 23 dec. 2026 kl 13:00 skrev SISAL <\nsisal@example.com>:\n> ##- Svara\n> {SSL_SV}", ("sv", True, False)),
    (f"{GDPR_EN}\n\nFrom: SISAL\nSubject: x\n\n{SSL_EN}", ("en", True, False)),                               # the quoted mail never counts
    ("", None), ("Ja", None), ("Jag samtycker", None), ("Yes, I consent to everything", None),
    (f"##- Svara ovanför den här raden\n{GDPR_SV}", None), (f"> {GDPR_SV}", None),
    (f"{GDPR_SV}\nmen bara till maj", None), (f"Jag vill inte säga att:\n{GDPR_SV}", None),
    (f"{GDPR_SV}\nJag samtycker inte", None), (f"{GDPR_SV}\nMvh Omar\nPS Jag samtycker bara i år", None),
    (f"{GDPR_SV}?", None), ("Jag är på semester till den 7 januari.", None)])
def test_only_whole_clear_sentences_are_a_consent(text, answer):
    from sisal_web.replies import read_answer
    assert read_answer(text) == answer


class _Inbox:
    """A mailbox that behaves like imaplib, for the parts that replies.py uses."""
    capabilities = ("IMAP4REV1", "UIDPLUS")

    def __init__(self): self.mails, self.flagged, self.n = {}, set(), 0
    def add(self, raw): self.n += 1; self.mails[str(self.n).encode()] = raw
    def shutdown(self): pass

    def uid(self, command, *a):
        if command == "SEARCH":
            return "OK", [b" ".join(k for k, m in self.mails.items() if a == ("ALL",) or (b"SISAL-" in m and k not in self.flagged))]
        if command == "FETCH":
            return "OK", [(b"1 (BODY[]", self.mails[a[0]]), b")"]
        if command == "STORE" and "Flagged" in a[2]:
            self.flagged.add(a[0])
        if command == "EXPUNGE":
            del self.mails[a[0]]
        return "OK", [b""]

    def response(self, code):
        return code, [b"1"]


@pytest.fixture
def by_reply(app, monkeypatch):
    """Omar's printed card, consent by reply turned on, and mail servers that only collect. ask() sends the consent mail and
    returns it; reply() puts an answer to it in the mailbox and reads the mailbox."""
    from types import SimpleNamespace
    from sisal_web import mailer, replies
    c, h, card = _omars_card(app)
    repo, sent, inbox = app.state.repo, [], _Inbox()

    class Server:
        """A mail server that only collects."""
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def send_message(self, m): sent.append(m)
    monkeypatch.setattr(mailer, "connect", lambda cfg, pw: Server())
    monkeypatch.setattr(replies, "connect", lambda cfg, pw: inbox)
    repo.smtp |= {"host": "mail.example.com", "from_addr": "sisal@example.com"}
    cfg = {"enabled": True, "address": "samtycke@example.com", "host": "imap.example.com", "username": "samtycke", "password": "S3cret-pw", "valid_days": 14}
    assert c.post("/api/settings/consent-mail", json=cfg, headers=h).status_code == 200

    def ask():
        assert c.post(f"/api/admin/cards/{card.id}/consent/mail", json={"to": "omar@example.com"}, headers=h).json() == {"status": "sent"}
        return sent.pop()

    def reply(mail, text, sender="Omar Haddad <Omar@example.com>", subject=None, html=False, **headers):
        from email.message import EmailMessage
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = sender, mail["Reply-To"], subject or f"SV: {mail['Subject']}"
        for k, v in headers.items():
            m[k.replace("_", "-")] = v
        m.set_content(text, subtype="html" if html else "plain")
        inbox.add(m.as_bytes())
        return {k: v for k, v in replies.check(repo).items() if v}
    return SimpleNamespace(c=c, h=h, card=card, repo=repo, sent=sent, inbox=inbox, ask=ask, reply=reply, cfg=cfg)


def test_consent_by_replying_to_an_email(by_reply):
    """The mail holds no personal data, a clear reply is saved with date and text, and the reply is deleted."""
    x = by_reply
    mail = x.ask()
    text, html = mail.get_body(("plain",)).get_content(), mail.get_body(("html",)).get_content()
    assert mail["Reply-To"] == "samtycke@example.com" and mail["From"].endswith("<sisal@example.com>") and str(mail["Subject"]).isascii()
    assert not any(w in str(mail["Subject"]) + text + html for w in ("Omar", "Haddad", x.card.card_no))
    assert GDPR_SV in text and "mailto:samtycke@example.com?subject=" in html and "säkerhetsskyddslagen (2018:585)" in text
    waiting = x.c.get(f"/api/admin/cards/{x.card.id}/consent").json()["reply"]
    assert waiting["sent_at"] and waiting["unclear"] == 0
    assert x.reply(mail, f"{GDPR_SV}\n{SSL_SV}\n\nMvh Omar\n\n{text}") == {"saved": 1}
    a = x.card.consents[-1]
    assert a["gdpr"] and a["ssl"] and a["how"] == "reply" and a["witness"] is None and a["at"] and a["text"]["title"] == "Samtycke för ditt kort"
    assert not x.inbox.mails and x.c.get(f"/api/admin/cards/{x.card.id}/consent").json()["reply"] is None
    receipt = x.sent.pop()
    assert receipt["To"] == "Omar@example.com" and "återkalla" in receipt.get_body(("plain",)).get_content() and "Omar" not in receipt.get_body(("plain",)).get_content()
    ref = str(mail["Subject"]).split("SISAL-")[1]
    assert not any(s in repr(x.repo.audit) + repr(x.repo.mail_log) + repr(x.card) for s in ("omar@example.com", "Omar@example.com", ref))
    assert _hand_over(x.c, x.h, x.card).status_code == 200
    # the same mail also withdraws, but can never say yes again
    assert x.reply(mail, GDPR_SV) == {"unclear": 1} and x.repo.consent_state(x.card)["status"] == "given"
    assert x.reply(receipt, "Jag återkallar mitt samtycke") == {"saved": 1} and x.repo.consent_state(x.card)["status"] == "withdrawn"
    n = len(x.card.consents)
    assert x.reply(receipt, "Jag återkallar mitt samtycke") == {"saved": 1} and len(x.card.consents) == n      # nothing new to save


def test_replies_that_are_not_a_consent(by_reply):
    """A wrong sender, a wrong or old reference, an automatic reply and an unclear one save nothing."""
    from datetime import timedelta
    x = by_reply
    mail = x.ask()
    yes = f"{GDPR_SV}\n{SSL_SV}"
    assert x.reply(mail, yes, sender="someone@example.com") == {"other_sender": 1}
    assert x.reply(mail, yes, sender="omar@example.com, someone@example.com") == {"other_sender": 1}
    assert x.reply(mail, yes, sender="mailer-daemon@example.com", Return_Path="<>") == {"automatic": 1}          # it bounced
    waiting = x.c.get(f"/api/admin/cards/{x.card.id}/consent").json()["reply"]
    assert waiting["other_sender"] == 2 and waiting["unclear"] == 0 and not x.sent                               # the desk sees it
    assert x.card.card_no in x.repo.audit[-2]["detail"] and "someone@example.com" not in repr(x.repo.audit) + repr(x.card)
    assert x.reply(mail, yes, subject="Samtycke / Consent SISAL-" + "0" * 20) == {"unknown": 1}
    assert x.reply(mail, yes, Auto_Submitted="auto-replied") == {"automatic": 1} and not x.sent
    assert x.reply(mail, yes, Precedence="bulk") == {"automatic": 1}
    for i in range(3):
        assert x.reply(mail, "Vad betyder detta?") == {"unclear": 1}
    assert len(x.sent) == 2 and "Inget samtycke har sparats" in x.sent[0].get_body(("plain",)).get_content()      # no endless exchange
    assert x.c.get(f"/api/admin/cards/{x.card.id}/consent").json()["reply"]["unclear"] == 3
    assert not x.card.consents and not x.inbox.mails and _hand_over(x.c, x.h, x.card).status_code == 400
    x.card.reply_refs[-1]["yes_until"] -= timedelta(days=15)
    assert x.reply(mail, yes) == {"unclear": 1} and not x.card.consents                                          # too late
    second = x.ask(); x.sent.clear()
    assert x.reply(second, f"<html><head><style>p{{}}</style></head><body><div>{GDPR_EN}</div><blockquote>{SSL_EN}</blockquote></body></html>", html=True) == {"saved": 1}
    assert x.repo.consent_state(x.card)["status"] == "partly"


def test_a_later_answer_beats_an_older_mail(by_reply):
    """Someone who has said no on the page does not get a yes from a mail that was on its way."""
    x = by_reply
    mail = x.ask()
    _consent(x.c, x.h, x.card.id, gdpr=False, ssl=False)
    assert x.reply(mail, f"{GDPR_SV}\n{SSL_SV}") == {"unclear": 1} and x.repo.consent_state(x.card)["status"] == "declined"
    x.card.status = "ended"
    assert x.reply(mail, "Jag samtycker inte") == {"unknown": 1}
    x.repo.delete_old_reply_refs()
    assert x.card.reply_refs == []


def test_other_mail_in_the_mailbox_is_left_alone(by_reply, monkeypatch):
    """Mail without a reference stays, and one that SISAL cannot handle is flagged and does not stop the next."""
    from sisal_web import install, replies
    x = by_reply
    x.inbox.add(b"From: a@example.com\r\nSubject: Lunch?\r\n\r\nHi")
    x.inbox.add(b"From: a@example.com\r\nSubject: SISAL-projektet\r\n\r\nHi")
    assert replies.check(x.repo) == {"saved": 0, "unclear": 0, "automatic": 0, "other_sender": 0, "unknown": 0} and len(x.inbox.mails) == 2
    t = install.reply_test(x.repo.reply_mail, "pw")
    assert t["status"] == "warn" and "1 other mails" in t["detail"]
    real = replies.read_answer
    monkeypatch.setattr(replies, "read_answer", lambda t: 1 / 0)
    assert x.reply(x.ask(), GDPR_SV) == {} and len(x.inbox.flagged) == 1 and "flagged" in x.repo.reply_status["error"]
    monkeypatch.setattr(replies, "read_answer", real)
    assert x.reply(x.ask(), GDPR_SV) == {"saved": 1} and len(x.inbox.mails) == 3


def test_consent_by_reply_is_an_option(app, monkeypatch):
    """Off from the start, only for admins with the setup right, and the password never comes back."""
    from sisal_web import replies
    monkeypatch.setattr(replies, "connect", lambda *a: pytest.fail("must not connect"))
    c, csrf = _admin(app)
    h, url, repo = {"X-CSRF-Token": csrf}, "/api/settings/consent-mail", app.state.repo
    cfg = {"enabled": True, "address": "samtycke@example.com", "host": "imap.example.com", "username": "samtycke", "password": "S3cret-pw"}
    assert c.get(url).json()["enabled"] is False and replies.check(repo) is None
    assert c.post(url + "/check", headers=h).status_code == 400
    assert c.post(url, json=cfg, headers=h).status_code == 400                                # nothing can be sent yet
    repo.smtp |= {"host": "mail.example.com", "from_addr": "sisal@example.com"}
    assert c.post(url, json={**cfg, "password": None}, headers=h).status_code == 400
    assert c.post(url, json={**cfg, "security": "none"}, headers=h).status_code == 422
    r = c.post(url, json=cfg, headers=h)
    assert r.json()["enabled"] and r.json()["password_set"] and "S3cret-pw" not in r.text + c.get(url).text and repo.reply_password() == "S3cret-pw"
    assert c.post(url, json={**cfg, "password": None}, headers=h).status_code == 200          # an empty field keeps it
    assert c.post(url, json={**cfg, "password": None, "host": "other.example.com"}, headers=h).status_code == 400
    assert c.post(url, json={**cfg, "enabled": False}, headers=h).json()["enabled"] is False and replies.check(repo) is None
    ic, ih = _issuer(app)
    assert ic.get(url).status_code == 403 and ic.post(url, json=cfg, headers=ih).status_code == 403


# ------------------------------------------------------- the agreement of a whole organisation
def _terms(version, **kw):
    """A complete acceptance. Keywords replace fields."""
    return {"version": version, "lang": "sv", "gdpr": True, "nis": True, "may_sign": True, "name": "Karin Berg", "title": "VD", **kw}


def test_partner_accepts_once_for_all_its_people(app):
    """It covers everyone in the company, also those added later, and nobody else. The name is kept encrypted."""
    repo, pub = app.state.repo, client(app, PUBLIC)
    h, url = {"X-CSRF-Token": sign_in(pub, "partner")["csrf"]}, "/api/customer/agreement"
    a = pub.get(url).json()
    assert a["status"] == "none" and "Nordbygg AB" in a["text"]["sv"]["title"] and "2025:1506" in str(a["text"]["en"]) and a["people"] == 3
    for wrong in ({"gdpr": False}, {"nis": False}, {"may_sign": False}, {"name": " "}, {"title": ""}, {"version": "x"}):
        assert pub.post(url, json=_terms(**{"version": a["version"], **wrong}), headers=h).status_code == 400
    assert not repo.org_agreements and pub.post(url + "/end", headers=h).status_code == 404
    assert pub.post(url, json=_terms(a["version"]), headers=h).json()["status"] == "accepted"
    e = repo.org_agreements[0]
    assert e["at"] and e["text"]["sv"] == a["text"]["sv"] and "Karin" not in repr(repo.org_agreements) + repr(repo.audit)
    assert pub.get(url).json()["history"][0]["name"] == "Karin Berg"
    jonas, anna = _pid(app, "Jonas Ek"), _pid(app, "Anna Lindqvist")
    assert repo.org_cover(jonas)["status"] == "accepted" and repo.org_cover(anna)["status"] == "none"
    new = repo.add_person("New Person", None, "external", "Site North", repo.people[jonas].org_id)
    assert repo.org_cover(new.id)["status"] == "accepted"                        # follows people added later
    new.org_id = None
    assert repo.org_cover(new.id)["status"] == "none"                            # and nobody who has left
    mine = pub.get("/api/auth/agreements").json()["organisation"]
    assert mine["name"] == "Nordbygg AB" and mine["text"]["sv"] and "Karin" not in str(mine)
    assert pub.post(url + "/end", headers=h).json()["status"] == "ended" and len(repo.org_agreements) == 2


def test_who_may_sign_for_an_organisation(app):
    """Admins of every site with the setup right, and for a partner only with a reference to the paper."""
    from sisal_web import orgterms
    repo, url = app.state.repo, "/api/settings/org-agreements"
    c, csrf = _admin(app)
    h, v = {"X-CSRF-Token": csrf}, orgterms.VERSION
    partner = next(x["ref"] for x in c.get(url).json() if not x["own"])
    assert c.post(f"{url}/{partner}", json=_terms(v), headers=h).status_code == 400
    assert c.post(f"{url}/{partner}", json=_terms(v, reference="Contract 2026-14"), headers=h).status_code == 200
    assert c.post(f"{url}/own", json=_terms(v), headers=h).status_code == 200 and c.post(f"{url}/999", json=_terms(v), headers=h).status_code == 404
    pub = client(app, PUBLIC)
    ph = {"X-CSRF-Token": sign_in(pub, "partner")["csrf"]}
    assert "adm-erik" not in pub.get("/api/customer/agreement").text
    maja = repo.account_by_username("adm-maja")                                  # one site only
    for acc, ref in ((maja, "own"), (repo.account_by_username("adm-sara"), partner), (repo.account_by_username("partner"), "own"), (repo.account_by_username("anna"), "own")):
        with pytest.raises(PermissionError):
            repo.end_org_terms(acc, ref)
    ic, ih = _issuer(app)
    assert ic.get(url).status_code == 403 and pub.get(url).status_code == 404
    a, ah = _anna(app)
    assert a.get("/api/customer/agreement").status_code == 403 and a.post("/api/customer/agreement", json=_terms(v), headers=ah).status_code == 403


def test_covered_people_are_shown_the_text_but_need_not_tick_it(app):
    """With the organisation's agreement the card does not wait for the tick, but the text must have been shown. An answer without a
    tick is saved as what it is: not a yes, and not a refusal."""
    from sisal_web import orgterms
    repo = app.state.repo
    repo.policy["consent_ssl"] = False
    c, h, card = _omars_card(app)
    url, ask = "/api/settings/org-agreements/own", f"/api/admin/cards/{card.id}/consent"
    assert "GDPR" in _hand_over(c, h, card).json()["detail"]
    c.post(url, json=_terms(orgterms.VERSION), headers=h)
    d = c.get(ask).json()
    assert d["required"] == {"gdpr": False, "ssl": False} and "eget avtal" in d["text"]["sv"]["gdpr"]["note"]
    assert "has not been shown" in _hand_over(c, h, card).json()["detail"]
    read = {"gdpr": False, "ssl": False, "read": True, "lang": "sv"}
    out = c.post(ask, json=read, headers=h).json()
    assert out["consent"]["status"] == "unticked" and out["consent"]["gdpr"] is False and out["consent_history"][-1]["unticked"] == ["gdpr", "ssl"]
    assert out["consent_missing"] is None and out["org_agreement"]["status"] == "accepted"
    c.post(url + "/end", headers=h)                                              # the holder's own yes is needed again
    assert "GDPR" in _hand_over(c, h, card).json()["detail"] and c.post(ask, json=read, headers=h).status_code == 400
    c.post(url, json=_terms(orgterms.VERSION), headers=h)
    assert _hand_over(c, h, card).status_code == 200 and card.org_agreement == repo.org_agreements[-1]["id"]
    panel = lambda: c.get("/api/admin/secdash").json()["panels"]["consent"]["count"]
    assert panel() == 0
    _consent(c, h, card.id, gdpr=False, ssl=False)                               # "I do not consent" is a refusal, also when optional
    assert repo.consent_state(card)["status"] == "declined" and panel() == 1
    _consent(c, h, card.id)
    assert c.post(ask, json=read, headers=h).status_code == 400                  # "I have read this" cannot take back a yes
    guest = repo.add_person("A Guest", None, "guest", "Site North")
    assert repo.org_cover(guest.id) is None


def test_the_agreement_never_covers_security_vetting(app):
    from sisal_web import orgterms
    c, h, card = _omars_card(app)
    c.post("/api/settings/org-agreements/own", json=_terms(orgterms.VERSION), headers=h)
    r = _hand_over(c, h, card).json()["detail"]
    assert "säkerhetsskyddslagen" in r and "GDPR" not in r
    out = _consent(c, h, card.id, gdpr=False)
    assert out["consent"]["status"] == "unticked" and out["consent"]["ssl"] is True and out["consent"]["gdpr"] is False
    assert _hand_over(c, h, card).status_code == 200


def test_a_new_text_asks_again_but_the_old_agreement_goes_on(app, monkeypatch):
    from sisal_web import orgterms
    repo = app.state.repo
    erik = repo.account_by_username("adm-erik")
    repo.accept_org_terms(erik, "own", **_terms(orgterms.VERSION))
    monkeypatch.setattr(orgterms, "VERSION", "2027-01-01")
    assert repo.org_state("own")["status"] == "old"
    assert repo.consent_required(repo.cards_of(_pid(app, "Anna Lindqvist"))[0])["gdpr"] is False
