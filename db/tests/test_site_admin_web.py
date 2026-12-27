"""The program behind the admin site at a site (web/sisal_siteadmin), against a real site database: who gets in, and what each may do."""
from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

WEB = Path(__file__).resolve().parents[2] / "web"
sys.path[:0] = [str(WEB), str(WEB / "tests")]

from fastapi.testclient import TestClient  # noqa: E402
from softkey import SoftKey  # noqa: E402

from conftest import ADMIN_A, ISSUER_1, ISSUER_2, LOBBY_DOOR, OPS_DOOR  # noqa: E402
from sisal_siteadmin import code  # noqa: E402
from sisal_siteadmin.config import Settings  # noqa: E402
from sisal_siteadmin.main import app  # noqa: E402
from test_site_visitors import QR, Desk  # noqa: E402

HOST = "site.localhost"
HERE = f"https://{HOST}"
DB = "dbname=sisal_test_copy_site"


@pytest.fixture
def desk(world):
    d = Desk(world)
    if not d.own("SELECT 1 FROM pg_roles WHERE rolname = 'sisal_test_site_login'"):
        d.own("CREATE ROLE sisal_test_site_login LOGIN")
    d.own("GRANT site_web TO sisal_test_site_login")
    return d


@pytest.fixture
def site(desk):
    """The running program. Its database login may only call the functions."""
    with TestClient(app(Settings(database=f"{DB} user=sisal_test_site_login", require_client_cert=False)), base_url=HERE) as c:
        yield c


class Browser:
    """One person at the site with a browser and a security key."""

    def __init__(self, site, desk, name):
        self.site, self.name, self.key, self.cookies, self.csrf = site, name, SoftKey(), httpx.Cookies(), ""
        self.code = code.new_code()
        desk.own("SELECT add_server_code(%s,%s)", name, code.code_hash(self.code))

    def ask(self, method, path, body=None, headers=None):
        self.site.cookies = self.cookies
        r = self.site.request(method, path, json=body, headers={"Origin": HERE, "Sec-Fetch-Site": "same-origin", "X-CSRF-Token": self.csrf, **(headers or {})})
        self.cookies = self.site.cookies
        return r

    def post(self, path, body=None):
        return self.ask("POST", path, body or {})

    def get(self, path):
        return self.ask("GET", path)

    def enrol(self):
        self.csrf = self.post("/api/auth/enrol", {"username": self.name, "code": self.code.lower()}).json()["csrf"]
        o = self.post("/api/auth/passkey/register/options").json()["options"]
        return self.post("/api/auth/passkey/register/verify", {"credential": self.key.create(o, HERE), "name": "Key"})

    def sign_in(self, origin=HERE):
        a = self.post("/api/auth/passkey/options").json()
        self.csrf = a["csrf"]
        r = self.post("/api/auth/passkey/verify", {"credential": self.key.get(a["options"], origin)})
        self.csrf = self.get("/api/auth/me").json().get("csrf", "")
        return r


@pytest.fixture
def person(site, desk):
    def make(name):
        b = Browser(site, desk, name)
        assert b.enrol().status_code == 200
        assert b.sign_in().status_code == 200
        return b
    return make


def test_the_whole_way_in(site, desk):
    b = Browser(site, desk, "adm101")
    assert b.get("/api/site/status").status_code == 401
    assert b.enrol().json()["signed_out"]
    assert b.get("/api/site/status").status_code == 401                          # a code does not sign anyone in
    assert b.post("/api/auth/enrol", {"username": "adm101", "code": b.code}).status_code == 401       # and works once
    assert b.sign_in("https://evil.example").status_code == 401
    assert b.sign_in().status_code == 200
    me = b.get("/api/auth/me").json()
    assert (me["stage"], me["portal"], me["account"]["admin_role"]) == ("full", "site", "admin")
    s = b.get("/api/site/status").json()
    assert s["connection"]["state"] == "offline" and s["cards"] == 1 and s["logs"] == {"doors": None, "staff": None}
    assert b.post("/api/auth/logout").status_code == 200 and b.get("/api/site/status").status_code == 401
    assert desk.events()[-3:] == ["sign-in failed", "signed in", "signed out"]


def test_another_page_or_host_gets_nothing(site, person):
    b = person("adm101")
    assert b.ask("POST", "/api/site/sync", {}, {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert b.ask("POST", "/api/site/sync", {}, {"X-CSRF-Token": "x"}).status_code == 403
    assert b.ask("GET", "/api/site/status", headers={"Host": "admin.localhost"}).status_code == 421
    r = b.get("/api/site/status")
    assert r.headers["cache-control"] == "no-store" and "default-src" in r.headers["content-security-policy"]


def test_a_client_certificate_is_required_unless_turned_off(desk):
    with TestClient(app(Settings(database=f"{DB} user=sisal_test_site_login")), base_url=HERE) as c:
        assert c.get("/api/auth/me").status_code == 403


def test_a_database_login_with_too_many_rights_is_refused(desk):
    with pytest.raises(RuntimeError, match="too many rights"):
        with TestClient(app(Settings(database=DB, require_client_cert=False)), base_url=HERE):
            pass


def test_stop_and_lift(desk, person):
    issuer, admin = person("adm103"), person("adm101")
    found = issuer.post("/api/site/card", {"text": f"c{desk.card}"}).json()
    assert found["state"] == "active" and not found["mine"]
    assert issuer.post("/api/site/stops", {"card": found["card_ref"], "kind": "card", "reason": "found outside"}).status_code == 200
    assert desk.w.door(OPS_DOOR, desk.card) == "card_blocked"
    assert issuer.post("/api/site/card", {"text": f"https://sisal.example/scan/{desk.w.qr(desk.card)}"}).json()["state"] == "card_stopped"
    assert issuer.post("/api/site/stops/lift", {"kind": "card", "ref": found["card_ref"], "reason": "came back"}).status_code == 403
    assert issuer.post("/api/site/stops", {"card": found["card_ref"], "kind": "person", "reason": "found outside"}).json()["detail"] == "Only an admin can do that"
    for path in ("events", "log", "staff"):
        assert issuer.get(f"/api/site/{path}").status_code == 403 and admin.get(f"/api/site/{path}").status_code == 200
    assert admin.get("/api/site/events").json()[0]["result"] == "card_blocked"
    assert [x["made_by"] for x in issuer.get("/api/site/stops").json()] == ["adm103"]
    assert admin.post("/api/site/stops/lift", {"kind": "card", "ref": found["card_ref"], "reason": "came back"}).status_code == 200
    assert desk.w.door(OPS_DOOR, desk.card) == "allow"
    assert issuer.post("/api/site/card", {"text": "nothing"}).status_code == 404
    assert "not attached" in issuer.post("/api/site/sync").json()["detail"]
    desk.own("INSERT INTO site_link (node, site_name, central) VALUES ('north-1','North','https://central.example')")
    assert issuer.post("/api/site/sync").status_code == 200 and issuer.get("/api/site/status").json()["sync_waiting"]


def test_a_visitor(desk, person):
    a, b = person("adm103"), person("adm104")
    page = a.get("/api/site/visits").json()
    assert page["offline"] and page["allowed"] and page["second"] and page["doors"] == ["door 1"]
    form = {"card": page["free"][0]["card_ref"], "name": "Eva Test", "host": "Nora Test", "informed": True}
    assert a.post("/api/site/visits", {**form, "informed": False}).status_code == 400
    assert a.post("/api/site/visits", form).status_code == 200
    v = b.get("/api/site/visits").json()["visits"][0]
    assert not v["mine"] and a.post(f"/api/site/visits/{v['visit_ref']}/approve").status_code == 400
    assert a.post("/api/site/card", {"text": "V-001"}).json()["state"] == "visitor_unused"
    assert b.post(f"/api/site/visits/{v['visit_ref']}/approve").status_code == 200
    assert desk.door(LOBBY_DOOR) == "allow"
    r = a.post("/api/site/card", {"text": QR}).json()
    assert r["state"] == "visitor" and r["used"][0]["door"] == "door 1" and "Eva" not in str(r)
    assert person("adm101").get("/api/site/events").json()[0]["card_no"] == "V-001"
    assert a.post(f"/api/site/visits/{v['visit_ref']}/end", {"returned": True}).status_code == 200
    assert desk.door(LOBBY_DOOR) == "card_not_valid"


def test_a_code_from_a_colleague_and_a_lost_right(desk, site, person):
    admin, new = person("adm101"), Browser(site, desk, "adm103")
    new.code = admin.post(f"/api/site/staff/{desk.staff(ISSUER_1)}/code", {"id_check": "passport"}).json()["code"]
    assert new.enrol().status_code == 200 and new.sign_in().status_code == 200
    assert admin.post(f"/api/site/staff/{desk.staff(ADMIN_A)}/code", {"id_check": "passport"}).status_code == 400         # not for oneself
    desk.own("UPDATE staff SET valid_to = now() WHERE username = 'adm103'")
    assert new.get("/api/site/status").status_code == 401                         # at once, not when the session ends
    assert desk.staff(ISSUER_2)
