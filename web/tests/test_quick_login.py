"""The quick login screen: who may be on it, which computer shows it, and that only the right passkey signs in."""
import base64
import re
from datetime import timedelta

import pytest
from conftest import ADMIN, PUBLIC, client
from softkey import SoftKey
from test_security import _enroll_admin, _passkey_sign_in
from test_switch_user import me, post

from sisal_web import backup_state
from sisal_web.config import Settings
from sisal_web.main import create_app
from sisal_web.repo import DemoRepo

URL = "/api/settings/quick-screens"
CODES, POLL, OPEN, APPROVE = "quick/codes", "quick/poll", "quick/open", "quick/approve"


def send(c, path, body=None):
    return c.post(path, json=body or {}, headers={"X-CSRF-Token": me(c).get("csrf") or ""})


class Desk:
    """A computer connected as the screen Reception, with adm-sara and adm-nils who have a passkey, and a phone."""

    def __init__(self, app, admin_site=lambda app: client(app, ADMIN)):
        self.app, self.pc, self.phone = app, admin_site(app), admin_site(app)
        self.erik = _enroll_admin(admin_site(app))
        self.keys = {u: _enroll_admin(admin_site(app), u) for u in ("adm-sara", "adm-nils")}
        _passkey_sign_in(self.pc, self.erik, ADMIN)
        self.screen = self.pc.get(URL).json()["screens"][0]
        assert send(self.pc, f"{URL}/{self.screen['id']}/connect").status_code == 200
        post(self.pc, "logout")

    def id(self, username):
        return self.app.state.repo.account_by_username(username).id

    def codes(self):
        r = post(self.pc, CODES)
        assert r.status_code == 200, r.text
        return r.json()

    def code(self, username):
        return next(p["link"] for p in self.codes()["people"] if p["id"] == self.id(username)).split("#")[1]

    def approve(self, code, key):
        """Scan and approve on the phone, which has no session. Returns the answer."""
        o = self.phone.post(f"/api/auth/{OPEN}", json={"code": code})
        if o.status_code != 200:
            return o
        return self.phone.post(f"/api/auth/{APPROVE}", json={"code": code, "credential": key.get(o.json()["options"], ADMIN)})

    def login(self, username):
        assert self.approve(self.code(username), self.keys[username]).status_code == 200
        r = post(self.pc, POLL)
        assert r.status_code == 200 and r.json()["stage"] == "full", r.text


@pytest.fixture
def desk(app):
    return Desk(app)


def test_scan_approve_and_the_screen_opens(desk):
    c = desk.codes()
    assert (c["screen"], c["site"], len(c["people"])) == ("Reception", "Site North", 6)
    assert [bool(p["link"]) for p in c["people"]] == [True, True, False, False, False, False]      # the rest have no passkey yet
    code = desk.code("adm-sara")
    assert post(desk.pc, POLL).json() == {"stage": "anon", "scanned": []}
    o = desk.phone.post(f"/api/auth/{OPEN}", json={"code": code}).json()
    assert (o["name"], o["screen"], o["site"]) == ("Sara Lund", "Reception", "Site North")
    assert post(desk.pc, POLL).json()["scanned"] == [desk.id("adm-sara")]
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 200
    before = desk.pc.cookies.get("__Host-sisal")
    assert post(desk.pc, POLL).json()["stage"] == "full"
    assert me(desk.pc)["account"]["username"] == "adm-sara" and desk.pc.get("/api/admin/people").status_code == 200
    assert desk.pc.cookies.get("__Host-sisal") != before
    assert me(desk.phone)["stage"] == "anon"                       # the phone only approves
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 410      # once
    e = [e for e in desk.app.state.repo.seclog.all() if e.event == "signed in"][-1]
    assert e.who == "adm-sara" and "quick login screen Reception" in e.detail


def test_the_same_screen_switches_user(desk):
    desk.login("adm-sara")
    post(desk.pc, "switch")
    assert me(desk.pc)["quick"]
    assert [p["name"] for p in desk.codes()["people"] if p["signed_in"]] == ["Sara Lund"]
    desk.login("adm-nils")
    assert me(desk.pc)["account"]["username"] == "adm-nils" and me(desk.pc)["others_count"] == 1
    post(desk.pc, "switch")
    assert sum(p["signed_in"] for p in desk.codes()["people"]) == 2
    n = len(desk.app.state.sessions._s)
    desk.login("adm-sara")                                          # her locked session goes on; no second one is made
    assert me(desk.pc)["account"]["username"] == "adm-sara" and len(desk.app.state.sessions._s) == n - 1
    assert desk.app.state.repo.seclog.all()[-1].event == "session unlocked"


def test_only_the_persons_own_passkey(desk):
    for key in (desk.keys["adm-nils"], desk.erik, SoftKey()):
        assert desk.approve(desk.code("adm-sara"), key).status_code == 401
    assert post(desk.pc, POLL).json()["stage"] == "anon"


def test_an_answer_works_once_and_only_for_its_own_code(desk):
    a, b = desk.code("adm-sara"), desk.code("adm-sara")
    o = desk.phone.post(f"/api/auth/{OPEN}", json={"code": a}).json()
    desk.phone.post(f"/api/auth/{OPEN}", json={"code": b})
    credential = desk.keys["adm-sara"].get(o["options"], ADMIN)
    assert desk.phone.post(f"/api/auth/{APPROVE}", json={"code": b, "credential": credential}).status_code == 401
    assert desk.phone.post(f"/api/auth/{APPROVE}", json={"code": b, "credential": credential}).status_code == 400      # its challenge is used


def test_only_the_browser_that_showed_the_code(desk):
    other = client(desk.app, ADMIN)
    assert other.post(f"/api/auth/{CODES}", json={}).status_code == 404     # not a connected computer: no names and no codes
    assert "quick" not in me(other) and me(desk.pc)["quick"]
    code = desk.code("adm-sara")
    other.cookies.set("__Host-sisal-screen", desk.pc.cookies.get("__Host-sisal-screen"))
    assert post(other, CODES).status_code == 200
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 200
    assert post(other, POLL).json()["stage"] == "anon"
    assert post(desk.pc, POLL).json()["stage"] == "full"


def test_codes_end(desk):
    code = desk.code("adm-sara")
    q = desk.app.state.quick.get(code)
    q.ends -= timedelta(seconds=91)
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 410
    code = desk.code("adm-sara")                                    # approved, but the computer asks too late
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 200
    next(c for c in desk.app.state.quick._codes.values() if c.approved).ends -= timedelta(minutes=3)
    assert post(desk.pc, POLL).json()["stage"] == "anon"


def test_disconnect_and_a_new_computer(desk):
    code, admin = desk.code("adm-sara"), client(desk.app, ADMIN)
    _passkey_sign_in(admin, desk.erik, ADMIN)
    assert send(admin, f"{URL}/{desk.screen['id']}/connect").status_code == 200
    assert admin.get(URL).json()["screens"][0]["this_computer"]
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 410      # a code from the earlier computer
    assert post(desk.pc, CODES).status_code == 404
    send(admin, f"{URL}/{desk.screen['id']}/disconnect")
    post(admin, "logout")
    assert post(admin, CODES).status_code == 404 and "quick" not in me(admin)


def test_a_right_that_ends_counts_at_once(desk):
    code = desk.code("adm-sara")
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 200
    desk.app.state.repo.account_by_username("adm-sara").status = "closed"
    assert post(desk.pc, POLL).status_code == 409
    assert len(desk.codes()["people"]) == 5 and me(desk.pc)["stage"] == "anon"


def test_an_open_screen_is_no_activity(desk):
    desk.login("adm-sara")
    post(desk.pc, "switch")
    s = next(s for s in desk.app.state.sessions._s.values() if s.group and not s.parked)
    s.seen -= timedelta(minutes=9)
    seen, csrf = s.seen, {"X-CSRF-Token": s.csrf}
    for path in (CODES, POLL):
        assert desk.pc.post(f"/api/auth/{path}", json={}, headers=csrf).status_code == 200
    assert s.seen == seen
    s.seen -= timedelta(minutes=2)                                  # nobody has used it for the idle limit: she is signed out
    assert not any(p["signed_in"] for p in desk.pc.post(f"/api/auth/{CODES}", json={}, headers=csrf).json()["people"])


def test_needs_csrf_and_the_admin_host(desk):
    desk.codes()
    assert desk.pc.post(f"/api/auth/{POLL}", json={}).status_code == 403
    pub = client(desk.app, PUBLIC)
    assert pub.post(f"/api/auth/{OPEN}", json={"code": "x" * 32}).status_code == 404
    assert pub.post(f"/api/auth/{CODES}", json={}).status_code == 404


# ------------------------------------------------------------------ settings
def signed_in(app, username):
    c = client(app, ADMIN)
    _passkey_sign_in(c, _enroll_admin(c, username), ADMIN)
    return c


def test_who_may_set_it_up(app):
    for username in ("adm-sara", "adm-lisa"):                       # an issuer, and an admin without the setup right
        assert signed_in(app, username).get(URL).status_code == 403
    maja, repo = signed_in(app, "adm-maja"), app.state.repo          # Site South only
    assert maja.get(URL).json() == {"screens": [], "candidates": {"Site South": []}, "max": 6}
    sid = repo.quick_screens[0].id
    for path in ("", "/connect", "/disconnect", "/delete"):
        assert send(maja, f"{URL}/{sid}{path}", {"name": "Mine", "site": "Site North", "people": ["adm-sara"]}).status_code == 404
    assert send(maja, URL, {"name": "Mine", "site": "Site North", "people": ["adm-sara"]}).status_code == 403


def test_rules_for_a_screen(app):
    erik = signed_in(app, "adm-erik")
    new = lambda **v: send(erik, URL, {"name": "Gate", "site": "Site North", "people": ["adm-sara"], **v}).status_code
    assert new(people=[]) == 400 and new(people=["adm-sara", "adm-sara"]) == 400
    assert new(people=["adm-erik"]) == 400                          # a full admin is never shown at a desk
    assert new(people=["anna"]) == 400 and new(site="Site South") == 400
    assert new(people=["adm-sara"] * 7) == 422 and new(name="reception") == 400
    assert new() == 200
    gate = next(s for s in erik.get(URL).json()["screens"] if s["name"] == "Gate")
    assert send(erik, f"{URL}/{gate['id']}", {"name": "Gate 2", "site": "Site South", "people": ["adm-nils", "adm-sara"]}).status_code == 200
    gate = next(s for s in erik.get(URL).json()["screens"] if s["id"] == gate["id"])
    assert (gate["name"], gate["site"], [p["username"] for p in gate["people"]]) == ("Gate 2", "Site North", ["adm-nils", "adm-sara"])
    assert send(erik, f"{URL}/{gate['id']}/delete").status_code == 200 and len(erik.get(URL).json()["screens"]) == 1


# ------------------------------------------------------------------ a restored backup
@pytest.mark.parametrize("scope", ["full", "settings"])
def test_a_restore_never_connects_an_old_computer(desk, scope):
    """The screens come back, but only a computer that is connected now is still connected."""
    r = desk.app.state.repo
    erik, old = r.account_by_username("adm-erik"), r.quick_screens[0]
    old_token = desk.pc.cookies.get("__Host-sisal-screen")
    assert r.quick_screen_of(old_token) is old
    content = backup_state.dump(r, scope)
    assert base64.b64encode(old.token_hash) not in content

    def restore():
        state = backup_state.parse(content)
        backup_state.commit(r, backup_state.plan(r, state, False)[0], state)

    r.save_quick_screen(erik, old.id, "Front desk", "Site North", ["adm-sara"])
    since = r.save_quick_screen(erik, None, "New since", "Site North", ["adm-nils"])
    restore()                                                      # connected all the time: goes on
    screen = r.quick_screen_of(old_token)
    assert (screen.name, len(screen.accounts)) == ("Reception", 6)
    assert (since.id in [s.id for s in r.quick_screens]) is (scope == "settings")
    new_token = r.connect_quick_screen(erik, screen.id)
    restore()                                                      # another computer since: that one, not the old
    assert r.quick_screen_of(old_token) is None and r.quick_screen_of(new_token).name == "Reception"
    r.disconnect_quick_screen(erik, screen.id)
    restore()
    assert r.quick_screens[0].token_hash is None
    r.delete_quick_screen(erik, screen.id)
    restore()                                                      # deleted since: the settings are back, the computer is not
    assert "Reception" in [s.name for s in r.quick_screens] and not any(s.token_hash or s.connected_at for s in r.quick_screens)
    fresh = DemoRepo(r.keys)                                       # a new server
    backup_state.load(fresh, backup_state.parse(content))
    assert fresh.quick_screens[0].name == "Reception" and fresh.quick_screens[0].token_hash is None


def test_a_restore_ends_the_codes(desk):
    code = desk.code("adm-sara")
    desk.app.state.quick.drop_all()
    assert desk.approve(code, desk.keys["adm-sara"]).status_code == 410


# ------------------------------------------------------------------ the host for phones
PHONE = "https://phone.admin.localhost"


@pytest.fixture
def phones():
    """An installation where the admin site needs a client certificate, and phones have a host of their own."""
    return create_app(Settings(phone_host="phone.admin.localhost", require_admin_client_cert=True, trusted_proxies=("testclient",)))


def with_cert(app):
    c = client(app, ADMIN)
    c.headers["X-SSL-Client-Verify"] = "SUCCESS"                    # nginx says so
    return c


def test_a_phone_without_a_certificate_can_approve(phones):
    desk = Desk(phones, with_cert)
    key = desk.keys["adm-sara"]
    link = next(p["link"] for p in desk.codes()["people"] if p["id"] == desk.id("adm-sara"))
    base, code = link.split("/quick#")
    assert base == PHONE
    phone = client(phones, PHONE)
    o = phone.post(f"/api/auth/{OPEN}", json={"code": code})
    assert o.json()["name"] == "Sara Lund" and '"rpId": "admin.localhost"' in o.json()["options"]
    wrong = phone.post(f"/api/auth/{APPROVE}", json={"code": code, "credential": key.get(o.json()["options"], ADMIN)})
    assert wrong.status_code == 401                                 # an answer made on the admin host does not count here
    o = phone.post(f"/api/auth/{OPEN}", json={"code": code}).json()["options"]
    r = phone.post(f"/api/auth/{APPROVE}", json={"code": code, "credential": key.get(o, PHONE)})
    assert r.status_code == 200, r.text
    assert not r.cookies and not phone.cookies
    assert post(desk.pc, POLL).json()["stage"] == "full"
    assert desk.pc.post(f"/api/auth/{OPEN}", json={"code": code}).status_code == 404      # one way in, not two


def test_an_answer_from_the_phone_host_does_not_sign_in_on_the_admin_host(phones):
    c = with_cert(phones)
    key = _enroll_admin(c)
    o = c.post("/api/auth/passkey/options").json()
    r = c.post("/api/auth/passkey/verify", json={"credential": key.get(o["options"], PHONE)}, headers={"X-CSRF-Token": o["csrf"]})
    assert r.status_code == 401


def test_nothing_else_is_on_the_phone_host(phones):
    """Every address of the app, also those that are added later."""
    phone = client(phones, PHONE)
    phone.headers["X-SSL-Client-Verify"] = "SUCCESS"
    open_ = set()
    addresses = phones.openapi()["paths"]
    assert len(addresses) > 100
    for template, methods in addresses.items():
        path = re.sub(r"\{[^}]+\}", "1", template)
        for method in map(str.upper, methods):
            if phone.request(method, path, json={} if method == "POST" else None).status_code != 404:
                open_.add((method, path))
    assert open_ == {("POST", "/api/auth/quick/open"), ("POST", "/api/auth/quick/approve"), ("GET", "/api/branding")}
    for path in ("/", "/admin", "/settings/quick-screens", "/quick/x", "/api/auth/quick/open/", "/api/auth/quick/poll", "/assets/../api/admin/people"):
        assert phone.get(path).status_code == 404, path


def test_the_admin_host_still_needs_the_certificate(phones):
    c = client(phones, ADMIN)
    assert c.get("/api/auth/me").status_code == 403 and c.get("/quick").status_code == 403


@pytest.mark.parametrize("host", ["phone.example.com", "admin.localhost", "phoneadmin.localhost", "localhost"])
def test_the_phone_host_must_be_under_the_admin_host(host):
    with pytest.raises(RuntimeError, match="SISAL_PHONE_HOST"):
        Settings(phone_host=host).check()
