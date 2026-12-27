"""Tests for several sites in one installation: what an admin of one site sees and may do, settings and zones per site, and
how admin rights are given.

adm-erik works with every site and has the setup right. adm-maja has the same rights, but only at Site South. Omar and Lisa
belong to Site South. Anna, Erik and the partner's staff belong to Site North.
"""
from datetime import timedelta

import pytest
from conftest import ADMIN, PUBLIC, client, sign_in
from test_security import _mrz, _enroll_admin, _passkey_sign_in

from sisal_web.repo import now, today
from sisal_web.seed import DEMO_ENROL, DEMO_GUEST_KEY, DEMO_VERIFY_KEY


class Admin:
    """A signed-in admin. site is the choice in the site selector."""
    def __init__(self, app, username):
        self.c, self.site = client(app, ADMIN), None
        _passkey_sign_in(self.c, _enroll_admin(self.c, username), ADMIN)
        self.me = self.c.get("/api/auth/me").json()

    def _h(self):
        return {"X-CSRF-Token": self.me["csrf"], **({"X-Sisal-Site": self.site} if self.site else {})}

    def get(self, path, **params):
        return self.c.get(path, params=params, headers=self._h())

    def post(self, path, body=None):
        return self.c.post(path, json=body, headers=self._h())


@pytest.fixture
def erik(app):
    return Admin(app, "adm-erik")


@pytest.fixture
def maja(app):
    return Admin(app, "adm-maja")


def person(app, name):
    r = app.state.repo
    return next(p for p in r.people.values() if r.name(p.id) == name)


def account(app, username):
    return app.state.repo.account_by_username(username)


# ------------------------------------------------------------------ what a site admin sees
def test_me_lists_the_sites(erik, maja):
    assert erik.me["account"]["every_site"] and erik.me["account"]["sites"] == ["Site North", "Site South", "Site East"]
    assert not maja.me["account"]["every_site"] and maja.me["account"]["sites"] == ["Site South"]


def test_site_admin_finds_own_people_only(app, maja):
    names = {p["name"] for p in maja.get("/api/admin/people").json()}
    assert {"Omar Haddad", "Lisa Berg", "Maja Ström"} <= names and "Pia Nordin" not in names and "Jonas Ek" not in names
    assert maja.post("/api/admin/people/search", {"q": "198504122386"}).json() == []          # Anna, by personnummer: no answer at all
    assert maja.post("/api/admin/people/search", {"q": "S-1-5-21-1004336348-1177238915-682003330-1105"}).json() == []


def test_visitor_is_shown_limited(app, maja):
    """Anna asks for a zone at Site South, so Maja sees that she exists, and only what concerns Site South."""
    anna = person(app, "Anna Lindqvist")
    p = maja.get(f"/api/admin/people/{anna.id}").json()
    assert p["limited"] and not p["has_pnr"] and p["cards"] == [] and p["accounts"] == [] and "directory_links" not in p
    assert {r["place"] for r in p["rights"]} == {"Organisation"} and all(e["door"] == "B1 turnstile" for e in p["events"])


def test_every_page_about_a_person_or_card_is_closed_for_another_site(app, maja):
    r = app.state.repo
    pia, sami, anna = (person(app, n) for n in ("Pia Nordin", "Sami Laine", "Anna Lindqvist"))
    card = next(c.id for c in r.cards if c.person_id == sami.id)
    before = len(r.cards), len(r.rights), len(r.photos), len(r.directory_links)
    for pid in (pia.id, sami.id, anna.id):
        for path in ("identity", "photos", "permit-options"):
            assert maja.get(f"/api/admin/people/{pid}/{path}").status_code == 404, path
        for path, body in (("cards", {"reason": "lost"}), ("licence", {"code": "198504122386"}), ("pnr", {"reason": "Because I would like to"}),
                           ("enrolment", {"username": "anna", "id_check": "passport", "purpose": "recovery"}),
                           ("permits", {"owner": "site:Site North", "levels": ["A"]}),
                           ("permit-clearances", {"owner": "site:Site North", "code": "A", "cleared": True}),
                           ("access", {"zone": "Common areas", "place": "Site North", "days": 5}),
                           ("directory-links", {"kind": "other", "system": "HR", "external_id": "1"})):
            assert maja.post(f"/api/admin/people/{pid}/{path}", body).status_code in (400, 403, 404), path
    assert maja.get(f"/api/admin/people/{pia.id}").status_code == 404
    assert maja.post(f"/api/admin/people/{pia.id}/block", {"blocked": True, "reason": "testing"}).status_code == 404
    assert maja.get(f"/api/admin/cards/{card}").status_code == maja.get(f"/api/admin/cards/{card}/consent").status_code == 404
    for path, body in (("approve", {}), ("print", None), ("hand-over", {"id_check": "passport"}), ("consent/link", None),
                       ("consent", {"gdpr": True, "ssl": True, "lang": "sv"}), ("consent/mail", {"to": "a@example.com"})):
        assert maja.post(f"/api/admin/cards/{card}/{path}", body).status_code in (400, 404), path
    assert before == (len(r.cards), len(r.rights), len(r.photos), len(r.directory_links))
    assert r.card(card).status == "ordered" and not pia.blocked and not anna.blocked


def test_lists_hold_only_the_own_site(app, erik, maja):
    north = {"Anna Lindqvist", "Erik Holm", "Pia Nordin", "Jonas Ek", "Sami Laine", "Maria Sandell", "Peter Hallberg"}
    for path in ("cards", "photos", "guests", "security-reports"):
        text = maja.get(f"/api/admin/{path}").text
        assert not any(n in text for n in north), path
    assert {q["place"] for q in maja.get("/api/admin/requests").json()} == {"Site South"}
    assert {q["site"] for q in erik.get("/api/admin/requests").json()} == {"Site North", "Site South"}
    mine, all_ = maja.get("/api/admin/dashboard").json(), erik.get("/api/admin/dashboard").json()
    assert mine["pending"] == 1 and all_["pending"] == 4 and mine["active_cards"] < all_["active_cards"]
    assert {e["door"] for e in mine["recent"]} <= {"B1 turnstile"} and mine["unreviewed_emergency"] == 0 < all_["unreviewed_emergency"]


def test_security_dashboard_per_site(app, erik, maja):
    r = app.state.repo
    account(app, "anna").locked_until = account(app, "omar").locked_until = now() + timedelta(minutes=10)
    d = maja.get("/api/admin/secdash").json()
    assert {"emergency", "install"}.isdisjoint({p["id"] for p in d["available"]}) and d["role_defaults"] is None
    assert [x["username"] for x in d["panels"]["locked"]["locked"]] == ["omar"]
    assert d["panels"]["keys"] == {"active": 0, "unused_30d": [], "ends_30d": [], "invited": 0, "asked": 0}
    assert {x["door"] for x in d["panels"]["denied"]["doors"]} <= {"B1 turnstile"}
    assert maja.post("/api/admin/secdash/prefs", {"panels": ["install"]}).status_code == 403
    assert maja.post("/api/admin/secdash/defaults", {"role": "admin", "panels": []}).status_code == 403
    assert "install" in erik.get("/api/admin/secdash").json()["panels"]


def test_log_per_site(app, erik, maja):
    r = app.state.repo
    r.log("adm-erik", "test north", "", site="Site North")
    r.log("adm-erik", "test everywhere")
    r.log("adm-erik", "test south", "", site="Site South")
    r.read_pnr(account(app, "adm-erik"), person(app, "Anna Lindqvist").id, "Checking identity again")
    log = maja.get("/api/admin/log").json()
    whats = {e["what"] for e in log["changes"]}
    assert "test south" in whats and not {"test north", "test everywhere"} & whats and {e["site"] for e in log["changes"]} == {"Site South"}
    assert log["sensitive_reads"] == [] and len(erik.get("/api/admin/log").json()["sensitive_reads"]) == 1
    assert maja.get("/api/admin/log/export").status_code == 403 and not maja.get("/api/admin/log/status").json()["may_export"]
    assert r.seclog.verify()["ok"]


# ------------------------------------------------------------------ the site selector
def test_site_selector_narrows_and_never_widens(app, erik, maja):
    erik.site = "Site South"
    assert {q["place"] for q in erik.get("/api/admin/requests").json()} == {"Site South"}
    assert {l["name"] for l in erik.get("/api/settings").json()["locations"]} == {"Organisation", "Site South", "Building B1"}
    assert erik.get("/api/settings/database").status_code == 200                  # still an admin of every site
    maja.site = "Site North"
    assert maja.get("/api/admin/people").status_code == 403
    maja.site = "Site%20South"                                                     # names are sent percent-encoded
    assert maja.get("/api/admin/people").status_code == 200


def test_block_while_a_site_is_chosen_is_still_the_organisations(app, erik, maja):
    omar = person(app, "Omar Haddad")
    erik.site = "Site South"
    assert erik.post(f"/api/admin/people/{omar.id}/block", {"blocked": True, "reason": "Investigation"}).status_code == 200
    assert maja.post(f"/api/admin/people/{omar.id}/block", {"blocked": False}).status_code == 400 and omar.blocked


# ------------------------------------------------------------------ approvals
def test_the_site_of_the_place_decides(app, erik, maja):
    r = app.state.repo
    south = next(q for q in r.requests if q.place == "Site South")
    room = next(q for q in r.requests if q.place == "Server room 102")            # Omar belongs to Site South, the room does not
    assert maja.post(f"/api/admin/requests/{room.id}", {"approve": True}).status_code == 400 and room.status == "pending"
    assert maja.post(f"/api/admin/requests/{south.id}", {"approve": True}).status_code == 200
    anna = south.person_id
    assert any(x.zone == "Harbour" and x.place == "Site South" for x in r.rights_of(anna))
    assert erik.post(f"/api/admin/requests/{room.id}", {"approve": False}).status_code == 200


def test_access_to_the_whole_organisation_needs_an_admin_of_every_site(app, erik, maja):
    omar = person(app, "Omar Haddad").id
    body = {"zone": "Parking", "place": "Organisation", "days": 5}
    assert maja.post(f"/api/admin/people/{omar}/access", body).status_code == 403
    assert "Organisation" not in maja.get("/api/admin/grant-options").json()["places"]
    assert erik.post(f"/api/admin/people/{omar}/access", body).status_code == 200


def test_block_at_one_site(app, maja, erik):
    r, anna = app.state.repo, person(app, "Anna Lindqvist")
    north, south = r.doors[0], r.doors[4]
    assert maja.post(f"/api/admin/people/{anna.id}/block", {"blocked": True, "reason": "Trouble at the gate"}).status_code == 400
    r.rights.append(type(r.rights[0])(r.next_id(), anna.id, "Office", "Site South", now() + timedelta(days=5)))
    assert r.may_open(anna.id, north) and r.may_open(anna.id, south)
    assert maja.post(f"/api/admin/people/{anna.id}/block", {"blocked": True, "reason": "Trouble at the gate", "site": "Site North"}).status_code == 404
    assert maja.post(f"/api/admin/people/{anna.id}/block", {"blocked": True, "reason": "Trouble at the gate", "site": "Site South"}).status_code == 200
    assert r.may_open(anna.id, north) and not r.may_open(anna.id, south) and not anna.blocked
    q = next(q for q in r.requests if q.place == "Site South")
    assert maja.post(f"/api/admin/requests/{q.id}", {"approve": True}).status_code == 400
    assert erik.post(f"/api/admin/people/{anna.id}/block", {"blocked": False, "site": "Site South"}).status_code == 200
    assert r.may_open(anna.id, south)


def test_site_admin_cannot_take_over_through_a_wider_admin(app, maja):
    """Lisa's home is Site South, but her admin account works everywhere."""
    lisa = person(app, "Lisa Berg").id
    r = maja.post(f"/api/admin/people/{lisa}/enrolment", {"username": "adm-lisa", "id_check": "passport", "purpose": "recovery"})
    assert r.status_code == 403
    assert maja.post(f"/api/admin/people/{lisa}/block", {"blocked": True, "reason": "Trying it out"}).status_code == 400


# ------------------------------------------------------------------ settings, zones and places
ORG_ONLY = [("get", "database"), ("get", "directories"), ("get", "install-check"), ("get", "smtp"), ("post", "database/test"),
            ("post", "directories/own"), ("post", "branding"), ("post", "branding/logo"), ("post", "branding/logo/delete"),
            ("post", "policy"), ("post", "emergency/1/review"), ("post", "sites"), ("post", "smtp"), ("post", "smtp/test")]


def test_what_is_the_same_everywhere_needs_an_admin_of_every_site(app, maja):
    policy = dict(app.state.repo.policy)
    bodies = {"branding": {"company": "X", "scale": 80, "card_style": "white"}, "branding/logo": {"image": "x"}, "directories/own": {},
              "policy": {k: policy[k] for k in ("user_idle", "user_max", "admin_idle", "admin_max", "offline_default_hours",
                                                "offline_high_security_hours", "totp_allowed_for_users")} | {"second_approver_cards": False},
              "sites": {"name": "Site West", "code": "WST"}, "smtp": {"host": "mail.example.com", "from_addr": "a@example.com"}, "smtp/test": {}}
    for method, path in ORG_ONLY:
        r = maja.get(f"/api/settings/{path}") if method == "get" else maja.post(f"/api/settings/{path}", bodies.get(path))
        assert r.status_code in (403, 404), (path, r.status_code)
    assert app.state.repo.policy == policy and not app.state.repo.smtp.get("host")


def test_settings_page_shows_own_site(maja):
    s = maja.get("/api/settings").json()
    assert {d["name"] for d in s["doors"]} == {"B1 turnstile", "B1 reception"} and s["groups"] == [] and [x["name"] for x in s["sites"]] == ["Site South"]
    assert {g["account"] for g in s["admin_rights"]} == {"adm-maja"} and s["emergency_sessions"] == [] and "Harbour" in {z["name"] for z in s["zones"]}
    assert [o["owner"] for o in maja.get("/api/settings/permits").json()] == ["site:Site South"]
    assert maja.post("/api/settings/permits/site:Site North", {"levels": []}).status_code == 404
    assert maja.post("/api/settings/doors/1", {"min_factors": 1, "max_offline_hours": 100}).status_code == 404
    assert maja.post("/api/settings/doors/5", {"min_factors": 2, "max_offline_hours": 10}).status_code == 200


def test_site_setting_can_only_be_stricter(app, erik, maja):
    r, url = app.state.repo, "/api/settings/site-policy"
    south = lambda: r.policy_for("Site South")
    assert south()["guest_max_days"] == 14 and r.policy_for("Site North")["guest_max_days"] == 30
    assert maja.post(url, {"site": "Site South", "second_approver_cards": False}).status_code == 403
    assert maja.post(url, {"site": "Site South", "guest_max_days": 60}).status_code == 403
    assert maja.post(url, {"site": "Site North", "issuer_guests": False}).status_code == 404
    assert maja.post(url, {"site": "Site South", "admin_idle": 30}).status_code == 422        # not a setting of a site
    assert maja.post(url, {"site": "Site South", "issuer_guests": False, "issuer_zones": ["Common areas"]}).status_code == 200
    assert not south()["issuer_guests"] and south()["issuer_zones"] == ["Common areas"] and r.policy["issuer_guests"]
    out = maja.post(url, {"site": "Site South", "guest_max_days": None}).json()               # back to the default
    assert out["values"]["guest_max_days"] == 30 and "guest_max_days" not in out["own"]
    # An admin of every site can also allow more, and that replaces the site's own choice
    assert erik.post(url, {"site": "Site South", "issuer_guests": True}).status_code == 200 and south()["issuer_guests"]


# ------------------------------------------------------------------ turning off a second approver takes two people
@pytest.fixture
def lisa(app):
    """A second admin of every site with the setup right."""
    account(app, "adm-lisa").may_setup = True
    return Admin(app, "adm-lisa")


def test_one_admin_cannot_turn_off_the_second_approver(app, erik, lisa, maja):
    r = app.state.repo
    waiting = lambda who: who.get("/api/settings").json()["off_requests"]
    page = erik.get("/api/settings").json()["policy"]
    out = erik.post("/api/settings/policy", page | {"second_approver_cards": False, "guest_max_days": 20}).json()
    assert out["second_approver_cards"] and out["guest_max_days"] == 20           # the rest is saved at once
    q = waiting(erik)[0]
    assert (q["key"], q["site"], q["may_confirm"], q["may_drop"]) == ("second_approver_cards", None, False, True)
    url = f"/api/settings/off-requests/{q['id']}"
    assert erik.post(url, {"ok": True}).status_code == 403 and maja.post(url, {"ok": True}).status_code == 404 and waiting(maja) == []
    assert r.policy["second_approver_cards"]
    assert waiting(lisa)[0]["may_confirm"] and lisa.post(url, {"ok": True}).status_code == 200
    assert not r.policy["second_approver_cards"] and waiting(lisa) == []
    assert erik.post("/api/settings/policy", page).json()["second_approver_cards"]        # on again needs nobody
    logged = [e["event"] for e in r.audit]
    assert "asked to turn off a second approver" in logged and "second approver turned off" in logged


def test_turning_it_off_at_one_site_also_waits(app, erik, lisa, maja):
    r, url = app.state.repo, "/api/settings/site-policy"
    south = lambda: r.policy_for("Site South")["second_approver_cards"]
    assert erik.post(url, {"site": "Site South", "second_approver_cards": False}).json()["values"]["second_approver_cards"]
    q = maja.get("/api/settings").json()["off_requests"][0]                       # the site's admin sees it, but cannot answer
    assert not q["may_confirm"] and not q["may_drop"] and maja.post(f"/api/settings/off-requests/{q['id']}", {"ok": False}).status_code == 404
    assert lisa.post(f"/api/settings/off-requests/{q['id']}", {"ok": True}).status_code == 200
    assert not south() and r.policy["second_approver_cards"]
    # The site's admin turns it on alone, and then cannot turn it off alone either
    assert maja.post(url, {"site": "Site South", "second_approver_cards": True}).status_code == 200 and south()
    assert maja.post(url, {"site": "Site South", "second_approver_cards": None}).status_code == 200 and south()
    q = erik.get("/api/settings").json()["off_requests"][0]
    assert q["may_confirm"] and erik.post(f"/api/settings/off-requests/{q['id']}", {"ok": False}).status_code == 200 and south()


def test_question_to_turn_it_off_does_not_live_forever(app, erik, lisa):
    r = app.state.repo
    def ask():
        r.ask_off(account(app, "adm-erik"), "second_approver_guests", None, False, True)
        return f"/api/settings/off-requests/{r.off_requests[-1]['id']}"
    url = ask()
    r.off_requests[-1]["until"] = now() - timedelta(seconds=1)
    assert lisa.post(url, {"ok": True}).status_code == 404
    url = ask()
    account(app, "adm-erik").status = "closed"                                    # an admin who has gone turns nothing off
    assert lisa.post(url, {"ok": True}).status_code == 404 and r.policy["second_approver_guests"]


def test_default_that_becomes_stricter_wins(app):
    r = app.state.repo
    r.policy["guest_max_days"] = 7
    assert r.policy_for("Site South")["guest_max_days"] == 7


def test_second_approver_follows_the_home_site(app, erik):
    r = app.state.repo
    omar, anna, a = person(app, "Omar Haddad").id, person(app, "Anna Lindqvist").id, account(app, "adm-erik")
    r.site_policy_org["Site South"] = {"second_approver_cards": False}
    for c in r.cards:
        if c.person_id in (omar, anna):
            c.status = "ended"
    assert r.order_card(omar, a, "lost").status == "approved" and r.order_card(anna, a, "lost").status == "ordered"


def test_own_zone_works_only_at_its_site(app, erik, maja):
    r = app.state.repo
    omar, anna = person(app, "Omar Haddad").id, person(app, "Anna Lindqvist").id
    give = lambda who, pid, zone, place: who.post(f"/api/admin/people/{pid}/access", {"zone": zone, "place": place, "days": 5}).status_code
    assert give(maja, omar, "Harbour", "Site South") == 200 and give(erik, anna, "Harbour", "Site North") == 403
    z = {"name": "Quay office", "site": "Site South", "card": "B"}
    assert maja.post("/api/settings/zones", z).status_code == 200
    assert maja.post("/api/settings/zones", z).status_code == 400                             # each name once
    assert maja.post("/api/settings/zones", {"name": "Shared one"}).status_code == 403
    assert maja.post("/api/settings/zones", {"name": "Other", "site": "Site North"}).status_code == 404
    assert maja.post("/api/settings/zones", {"name": "Vault", "site": "Site South", "mfa": True, "issuers": True}).status_code == 400
    assert "Quay office" in r.zones_at("Building B1") and "Quay office" not in r.zones_at("Building A1")
    assert give(maja, omar, "Quay office", "Building B1") == 200 and "B" in r.zone_letters(omar, "Site South", 0)
    assert maja.post("/api/settings/zones/remove", {"name": "Quay office"}).status_code == 400    # in use
    assert maja.post("/api/settings/zones/remove", {"name": "Office"}).status_code == 404          # shared
    assert erik.post("/api/settings/zones", {"name": "Laboratory", "card": "D"}).status_code == 200
    assert "Laboratory" in r.zones_at("Site North") and "Laboratory" in r.zones_at("Site South")


def test_new_site_and_places(app, erik, maja):
    r = app.state.repo
    assert erik.post("/api/settings/sites", {"name": "Site West", "code": "NTH"}).status_code == 400
    assert erik.post("/api/settings/sites", {"name": "Site West", "code": "wst"}).json()["code"] == "WST"
    assert r.policy_for("Site West")["guest_max_days"] == 30 and "Common areas" in r.zones_at("Site West")
    assert "Site West" in erik.c.get("/api/auth/me").json()["account"]["sites"]                  # every site, also new ones
    assert maja.post("/api/settings/places", {"name": "Building W1", "parent": "Site West", "kind": "building"}).status_code == 404
    assert maja.post("/api/settings/places", {"name": "Quay 1", "parent": "Site South", "kind": "area", "zone": "Harbour"}).status_code == 200
    assert erik.post("/api/settings/places", {"name": "Quay 2", "parent": "Site North", "kind": "area", "zone": "Harbour"}).status_code == 400
    assert erik.post("/api/settings/places", {"name": "Anywhere", "parent": "Organisation", "kind": "area"}).status_code == 400
    assert r.site_of("Quay 1") == "Site South"
    names = [l["name"] for l in erik.get("/api/settings").json()["locations"]]                   # each place below the one it lies in
    assert names.index("Garage A") < names.index("Site South") < names.index("Quay 1") < names.index("Site West")
    assert erik.get("/api/settings").status_code == erik.get("/api/settings/install-check").status_code == 200


def test_site_mail_server(app, maja):
    smtp = {"site": "Site South", "host": "mail.south.example", "from_addr": "sisal@south.example"}
    assert maja.post("/api/settings/smtp", smtp).status_code == 200 and "Site South" in app.state.repo.site_smtp
    assert maja.post("/api/settings/smtp", {**smtp, "site": "Site North"}).status_code == 404
    assert maja.post("/api/settings/smtp/use-default", {"site": "Site North"}).status_code == 404
    assert [s["site"] for s in maja.get("/api/settings/smtp/sites").json()] == ["Site South"]


# ------------------------------------------------------------------ admin rights
def _right(username, sites, role="admin", setup=False, days=90, **kw):
    return {"username": username, "sites": sites, "role": role, "setup": setup, "days": days, **kw}


def test_site_admin_gives_rights_only_at_own_site(app, maja):
    r, url = app.state.repo, "/api/settings/admin-rights"
    omar, anna = person(app, "Omar Haddad").id, person(app, "Anna Lindqvist").id
    assert maja.post(url, _right("adm-omar", None, person_id=omar)).status_code == 403              # every site
    assert maja.post(url, _right("adm-omar", ["Site North"], person_id=omar)).status_code == 403
    assert maja.post(url, _right("adm-omar", ["Site North", "Site South"], person_id=omar)).status_code == 403
    assert maja.post(url, _right("adm-anna", ["Site South"], person_id=anna)).status_code == 404    # not her person
    assert maja.post(url, _right("adm-maja", None, setup=True)).status_code == 403                  # herself
    assert maja.post(url, _right("adm-maja", ["Site South"], setup=True, days=365)).status_code == 403
    assert maja.post(url, _right("adm-lisa", ["Site South"])).status_code == 404                    # works at more sites
    assert maja.post(url, _right("adm-sara", ["Site South"], "issuer")).status_code == 404
    assert account(app, "adm-omar") is None and account(app, "adm-maja").scope_sites == ["Site South"]


def test_new_admin_works_only_after_a_second_person(app, erik, maja):
    r, url = app.state.repo, "/api/settings/admin-rights"
    omar = person(app, "Omar Haddad").id
    g = maja.post(url, _right("adm-omar", ["Site South"], "issuer", person_id=omar)).json()
    acc = account(app, "adm-omar")
    assert g["status"] == "waiting" and acc.status == "pending" and not g["may_confirm"]
    code = {"username": "adm-omar", "id_check": "passport", "purpose": "first"}
    assert erik.post(f"/api/admin/people/{omar}/enrolment", code).status_code == 403                # not before it is confirmed
    assert maja.post(f"{url}/{g['id']}/confirm").status_code == 400                                  # she gave it
    assert erik.post(f"{url}/{g['id']}/confirm").status_code == 200
    assert acc.in_use and acc.scope_sites == ["Site South"] and acc.admin_role == "issuer"
    assert erik.post(f"/api/admin/people/{omar}/enrolment", code).status_code == 200


def test_wider_waits_and_narrower_counts_at_once(app, erik):
    url, sara = "/api/settings/admin-rights", account(app, "adm-sara")
    wide = erik.post(url, _right("adm-sara", ["Site North", "Site South"], "issuer")).json()
    assert wide["status"] == "waiting" and sara.scope_sites == ["Site North"]
    assert erik.post(f"{url}/{wide['id']}/confirm").status_code == 400
    assert erik.post(url, _right("adm-sara", ["Site North"], "issuer", days=5)).json()["status"] == "active"
    assert sara.admin_until == (now() + timedelta(days=5)).date()
    assert erik.post(url, _right("adm-erik", None, setup=True)).status_code == 403                   # nobody changes their own


def test_ended_right_signs_out(app, erik, maja):
    url = "/api/settings/admin-rights"
    gid = next(g["id"] for g in erik.get("/api/settings").json()["admin_rights"] if g["account"] == "adm-maja")
    assert maja.post(f"{url}/{gid}/end").status_code == 403                                           # her own
    assert erik.post(f"{url}/{gid}/end").status_code == 200
    assert maja.get("/api/admin/people").status_code == 401 and account(app, "adm-maja").status == "closed"


def test_right_stops_after_its_last_day(app, maja):
    account(app, "adm-maja").admin_until = today() - timedelta(days=1)
    assert maja.get("/api/admin/people").status_code == 403
    c = client(app, ADMIN)
    account(app, "adm-sara").admin_until = today() - timedelta(days=1)
    assert c.post("/api/auth/enrol", json={"username": "adm-sara", "code": DEMO_ENROL["adm-sara"]}).status_code == 401


# ------------------------------------------------------------------ guests, partners, users and other systems
def test_guest_rules_of_the_chosen_site(app, erik):
    sites = {s["name"]: s for s in erik.get("/api/admin/guests").json()["sites"]}
    assert sites["Site South"]["max_days"] == 14 and "Harbour" in sites["Site South"]["zones"] and "Harbour" not in sites["Site North"]["zones"]
    g = {"name": "Eva Test", "host_name": "Lisa Berg", "host_phone": "+46 70 174 06 05", "guest_phone": "+46 70 174 06 08",
         "last_day": (today() + timedelta(days=19)).isoformat()}
    assert erik.post("/api/admin/guests", {**g, "site": "Site South"}).status_code == 400
    assert erik.post("/api/admin/guests", {**g, "site": "Site North"}).status_code == 200


def test_host_and_user_get_what_each_site_offers(app):
    u = client(app, PUBLIC)
    h = {"X-CSRF-Token": sign_in(u, "anna")["csrf"]}
    app.state.repo.set_site_policy(account(app, "adm-maja"), "Site South", {"host_preregister": False})
    assert u.get("/api/user/guests").json()["sites"] == ["Site North", "Site East"]
    at = u.get("/api/user/catalog").json()["zones_at"]
    assert "Harbour" in at["Site South"] and "Harbour" not in at["Site North"]
    ask = {"zone": "Harbour", "reason": "Safety round"}
    assert u.post("/api/user/requests", json={**ask, "place": "Site North"}, headers=h).status_code == 400
    assert u.post("/api/user/requests", json={**ask, "place": "Site South"}, headers=h).status_code == 200


def test_partner_orders_for_a_site_in_the_agreement(app, maja):
    p = client(app, PUBLIC)
    h = {"X-CSRF-Token": sign_in(p, "partner")["csrf"]}
    staff = lambda **kw: p.post("/api/customer/staff", json={"name": "Nils Ny", "zone": "Office", **kw}, headers=h)
    assert staff(site="Site West").status_code == 403
    assert staff(site="Site South").status_code == 200
    assert person(app, "Nils Ny").home_site == "Site South" and "Nils Ny" in maja.get("/api/admin/requests").text


def test_system_key_for_one_site(app, erik, maja):
    c = client(app, PUBLIC)
    r, h = app.state.repo, {"Authorization": f"Bearer {DEMO_VERIFY_KEY}"}
    card = next(x for x in r.cards if x.card_no == "7K4M-92QX")
    ask = lambda door: c.post("/api/verify/v1/card", json={"qr": card.qr_ref, "door": door}, headers=h)
    assert ask(1).json()["door"]["allowed"] and ask(5).status_code == 404                             # the key is for Site North
    r.people[card.person_id].blocked_sites = ["Site North"]
    out = ask(1).json()
    assert not out["active"] and out["result"] == "blocked" and not out["door"]["allowed"]
    assert maja.post("/api/settings/api-keys", {"name": "Everywhere", "scopes": ["verify"]}).status_code == 400
    assert maja.post("/api/settings/api-keys", {"name": "North", "scopes": ["verify"], "sites": ["Site North"]}).status_code == 400
    key = maja.post("/api/settings/api-keys", {"name": "South gate", "sites": ["Site South"], "scopes": ["guests"]}).json()["key"]
    assert [v["name"] for v in maja.get("/api/settings/api-keys").json()["keys"]] == ["South gate"]
    assert c.get("/api/verify/v1/guests", headers={"Authorization": f"Bearer {key}"}).json()["guests"] == []
    assert len(c.get("/api/verify/v1/guests", headers={"Authorization": f"Bearer {DEMO_GUEST_KEY}"}).json()["guests"]) == 2
    other = next(v["id"] for v in erik.get("/api/settings/api-keys").json()["keys"] if v["name"].startswith("Reception"))
    assert maja.post(f"/api/settings/api-keys/{other}/revoke").status_code == 404


def test_consent_mailbox_is_for_admins_of_every_site(app, erik, maja):
    """One mailbox serves every site. What happens to a reply is in the log of the holder's home site."""
    url = "/api/settings/consent-mail"
    cfg = {"address": "consent@example.org", "host": "imap.example.org", "username": "consent", "password": "x"}
    assert erik.get(url).status_code == 200 and erik.post(url, cfg).status_code == 200
    assert [maja.get(url).status_code, maja.post(url, cfg).status_code, maja.post(f"{url}/test").status_code,
            maja.post(f"{url}/check").status_code] == [403] * 4
    r = app.state.repo
    for c in [next(c for c in r.cards if r.people[c.person_id].home_site == s) for s in ("Site North", "Site South")]:
        r.unclear_reply(c, {"unclear": 0})
    seen = [e for e in r.log_for(account(app, "adm-maja")) if e["event"] == "consent reply not counted"]
    assert [e["site"] for e in seen] == ["Site South"]


def test_passport_is_compared_only_at_the_home_site(app, erik, maja):
    """Anna visits Site South, but belongs to Site North. Only admins there may compare a passport with her."""
    url = f"/api/admin/people/{person(app, 'Anna Lindqvist').id}/passport"
    assert maja.post(url, {"code": _mrz()}).status_code == 404
    assert erik.post(url, {"code": _mrz()}).json() == {"result": "match"}
    r = app.state.repo
    assert [e["site"] for e in r.log_for(account(app, "adm-erik")) if e["event"] == "passport matched the person"] == ["Site North"]
    assert not [e for e in r.log_for(account(app, "adm-maja")) if "passport" in e["event"]]
