"""API keys: access rights and sites, invitations, the sign-up page, and what holders and admins may do with a key.

adm-erik works with every site, adm-maja only with Site South. Kim is invited from outside and has no SISAL account.
"""
from datetime import timedelta

import pytest
from conftest import ADMIN, PUBLIC, client, sign_in
from softkey import SoftKey
from test_sites import Admin

from sisal_web import api_keys, backup_state, mailer
from sisal_web.repo import now, today
from sisal_web.seed import DEMO_GUEST_KEY

URL, KEYS = "/api/settings/api-keys", "/api/keys"
INVITE = {"name": "Kim Berg", "email": "kim@example.com", "company": "Exempel AB", "system": "Gate system", "scopes": ["verify", "reason"], "sites": ["Site South"], "days": 90}


@pytest.fixture
def erik(app):
    return Admin(app, "adm-erik")


@pytest.fixture
def maja(app):
    return Admin(app, "adm-maja")


class Holder:
    """Somebody outside with a browser and a passkey."""
    def __init__(self, app, key=None):
        self.c, self.key, self.csrf = client(app, PUBLIC), key or SoftKey(), None

    def post(self, path, body=None):
        r = self.c.post(KEYS + path, json=body, headers={"X-CSRF-Token": self.csrf} if self.csrf else {})
        if r.status_code == 200 and "csrf" in r.json():
            self.csrf = r.json()["csrf"]
        return r

    def sign_up(self, link):
        r = self.post("/open/sign-up/options", {"link": link})
        return r if r.status_code != 200 else self.post("/open/sign-up/verify", {"link": link, "credential": self.key.create(r.json()["options"], PUBLIC)})

    def sign_in(self):
        return self.post("/open/sign-in/verify", {"credential": self.key.get(self.post("/open/sign-in/options").json()["options"], PUBLIC)})

    def keys(self):
        return self.c.get(KEYS + "/me").json()["keys"]


def invite(admin, **more):
    """Send an invitation, and return its id and the secret in the link. E-mail is not set up in the tests, so the admin gets the link."""
    r = admin.post(URL + "/invitations", {**INVITE, **more})
    assert r.status_code == 200, r.text
    assert r.json()["mail"] == "not_set_up" and r.json()["link"].startswith("https://localhost/api-keys/sign-up#")
    return r.json()["id"], r.json()["link"].split("#")[1]


@pytest.fixture
def kim(app, erik):
    """Signed up, with one key for Site South. kim.api_key is the key and kim.id its number."""
    h = Holder(app)
    r = h.sign_up(invite(erik)[1])
    assert r.status_code == 200, r.text
    h.api_key, h.id = r.json()["key"], r.json()["id"]
    return h


def call(app, key, path="/card", body=None):
    return client(app, ADMIN).post("/api/verify/v1" + path, json=body or {"qr": "A" * 24}, headers={"Authorization": f"Bearer {key}"}).status_code


# ------------------------------------------------------------------ access rights and sites
def test_each_right_opens_only_its_own_calls(app, erik):
    car, person = {"plate": "DEM 01A"}, {"person": {"ad_sid": "S-1-5-21-1111111111-2222222222-3333333333-1234"}, "owner": "own", "level": "A"}
    may = {"verify": (200, 403, 403, 403), "vehicles": (403, 200, 403, 403), "guests": (403, 200, 200, 403), "permit_clearance": (403, 403, 403, 404)}
    for scope, expected in may.items():
        key = erik.post(URL, {"name": f"Only {scope}", "scopes": [scope]}).json()["key"]
        guests = client(app, ADMIN).get("/api/verify/v1/guests", headers={"Authorization": f"Bearer {key}"}).status_code
        assert (call(app, key), call(app, key, "/vehicle", car), guests, call(app, key, "/permit-clearance", person)) == expected, scope


def test_rights_and_sites_are_checked(erik, maja):
    for body in ({"scopes": []}, {"scopes": ["everything"]}, {"scopes": ["reason"]}, {"scopes": ["verify"], "sites": []}, {"scopes": ["verify"], "sites": ["Nowhere"]},
                 {"scopes": ["verify"], "valid_to": "2020-01-01"}, {"scopes": ["verify"], "valid_to": "2099-01-01"}, {"scopes": ["verify"], "name": "x"},
                 {"scopes": ["verify"], "name": "Go to www.evil.example"}):
        assert erik.post(URL, {"name": "A system", **body}).status_code in (400, 422), body
    for sites in (None, ["Site North"], ["Site North", "Site South"]):
        assert maja.post(URL, {"name": "A system", "scopes": ["verify"], "sites": sites}).status_code == 400
        assert maja.post(URL + "/invitations", {**INVITE, "sites": sites}).status_code == 400
    assert erik.post(URL, {"name": "Two sites", "scopes": ["verify"], "sites": ["Site South", "Site North"]}).json()["sites"] == ["Site North", "Site South"]


def test_a_change_counts_at_the_next_call(app, erik, maja):
    k = erik.post(URL, {"name": "Barrier", "scopes": ["guests"], "sites": ["Site South"]}).json()
    change = lambda who, **x: who.post(f"{URL}/{k['id']}/change", {"name": "Barrier", "scopes": ["guests"], "sites": ["Site South"], **x})
    assert change(maja, scopes=["verify"]).status_code == 200 and call(app, k["key"]) == 200 and call(app, k["key"], "/vehicle", {"plate": "ABC123"}) == 403
    assert change(maja, sites=["Site North"]).status_code == 400
    assert change(erik, sites=None).status_code == 200 and change(maja).status_code == 404           # now it reaches further than maja does
    assert change(erik, valid_to=today().isoformat()).status_code == 200 and call(app, k["key"], "/vehicle", {"plate": "ABC123"}) == 200
    app.state.repo.verify_clients[-1].valid_to = today() - timedelta(days=1)
    assert call(app, k["key"], "/vehicle", {"plate": "ABC123"}) == 401
    assert next(x for x in erik.get(URL).json()["keys"] if x["id"] == k["id"])["status"] == "expired"


def test_who_reaches_the_admin_pages(app, erik, pub):
    sara = Admin(app, "adm-sara")
    assert sara.get(URL).status_code == 403 and sara.post(URL + "/invitations", INVITE).status_code == 403
    assert client(app, ADMIN).get(URL).status_code == 401 and pub.get(URL).status_code == 404
    assert erik.get(KEYS + "/me").status_code == 404                                                  # the holders' page is on the public host only


# ------------------------------------------------------------------ sign-up
def test_invited_person_signs_up_and_uses_the_key(app, erik, kim):
    assert call(app, kim.api_key) == 200
    k, = kim.keys()
    assert (k["name"], k["scopes"], k["sites"], k["valid_to"], k["calls"]) == ("Gate system", ["verify", "reason"], ["Site South"], (today() + timedelta(days=90)).isoformat(), 1)
    seen = erik.get(URL)
    assert seen.json()["holders"][0]["name"] == "Kim Berg" and seen.json()["invitations"][0]["status"] == "used"
    assert next(x for x in seen.json()["keys"] if x["id"] == kim.id)["holder"]["company"] == "Exempel AB"
    assert kim.api_key not in seen.text + kim.c.get(KEYS + "/me").text


def test_personal_data_is_encrypted_and_not_logged(app, kim):
    r = app.state.repo
    h = r.key_holders[0]
    assert b"kim" not in h.email_enc.lower() + h.name_enc.lower()
    log = " ".join(f"{e['who']} {e['detail']}" for e in r.audit)
    assert "kim@" not in log and "Kim Berg" not in log and kim.api_key not in log and f"key-holder:{h.id}" in log


def test_a_link_works_once_and_not_after_it_is_withdrawn_renewed_or_old(app, erik):
    i, link = invite(erik)
    assert Holder(app).c.post(KEYS + "/open/invitation", json={"link": link}).json()["system"] == "Gate system"
    new = erik.post(f"{URL}/invitations/{i}/renew").json()["link"].split("#")[1]
    assert Holder(app).sign_up(link).status_code == 404 and Holder(app).sign_up(new).status_code == 200
    assert Holder(app).sign_up(new).status_code == 404 and erik.post(f"{URL}/invitations/{i}/renew").status_code == 404
    i, link = invite(erik, email="b@example.com")
    assert erik.post(f"{URL}/invitations/{i}/withdraw").json()["status"] == "withdrawn" and Holder(app).sign_up(link).status_code == 404
    i, link = invite(erik, email="c@example.com")
    app.state.repo.key_invites[-1].expires_at = now()
    assert Holder(app).sign_up(link).status_code == 404


def test_an_invitation_stops_when_its_admin_leaves(app, erik, maja):
    i, link = invite(maja)
    app.state.repo.account_by_username("adm-maja").status = "closed"
    assert Holder(app).sign_up(link).status_code == 404
    assert erik.get(URL).json()["invitations"][0]["status"] == "stopped"
    assert Holder(app).sign_up(erik.post(f"{URL}/invitations/{i}/renew").json()["link"].split("#")[1]).status_code == 200


def test_the_passkey_must_verify_the_person_and_belong_to_this_browser(app, erik):
    _, link = invite(erik)
    assert Holder(app, SoftKey(uv=False)).sign_up(link).status_code == 400
    a, b = Holder(app), Holder(app)
    options = a.post("/open/sign-up/options", {"link": link}).json()["options"]
    b.post("/open/sign-up/options", {"link": link})
    assert b.post("/open/sign-up/verify", {"link": link, "credential": b.key.create(options, PUBLIC)}).status_code == 400
    a.csrf = "wrong"
    assert a.post("/open/sign-up/verify", {"link": link, "credential": a.key.create(options, PUBLIC)}).status_code == 403
    assert not app.state.repo.key_holders


def test_a_second_key_needs_the_first_passkey(app, erik, kim):
    _, link = invite(erik, email="KIM@example.com", system="Second system")
    assert kim.post("/open/invitation", {"link": link}).json()["known"]
    assert Holder(app).sign_up(link).status_code == 403                                               # a stolen link gives no way into Kim's page
    other = Holder(app)
    other.sign_up(invite(erik, email="other@example.com")[1])
    assert other.post("/accept", {"link": link}).status_code == 403
    assert kim.post("/accept", {"link": link}).status_code == 200 and [k["name"] for k in kim.keys()] == ["Second system", "Gate system"]


# ------------------------------------------------------------------ the holder's page
def test_reissue_with_and_without_overlap(app, kim):
    first = kim.api_key
    second = kim.post(f"/{kim.id}/reissue", {"overlap": 24}).json()["key"]
    assert call(app, first) == call(app, second) == 200 and kim.keys()[0]["old_until"]
    third = kim.post(f"/{kim.id}/reissue", {"overlap": 24}).json()["key"]
    assert (call(app, first), call(app, second), call(app, third)) == (401, 200, 200)                 # never more than two
    assert kim.post(f"/{kim.id}/stop-old").json()["old_until"] is None and call(app, second) == 401
    fourth = kim.post(f"/{kim.id}/reissue", {"overlap": 0}).json()["key"]
    assert call(app, third) == 401 and call(app, fourth) == 200
    assert kim.post(f"/{kim.id}/reissue", {"overlap": 9999}).status_code == 400
    kim.post(f"/{kim.id}/reissue", {"overlap": 24})
    app.state.repo.verify_clients[-1].old_until = now()
    assert call(app, fourth) == 401


def test_a_new_key_needs_a_recent_passkey(app, kim):
    for s in app.state.key_sessions._s.values():
        s.verified_at = now() - timedelta(minutes=6)
    assert kim.post(f"/{kim.id}/reissue", {"overlap": 0}).status_code == 403
    assert kim.sign_in().status_code == 200 and kim.post(f"/{kim.id}/reissue", {"overlap": 0}).status_code == 200
    kim.csrf = "wrong"
    assert kim.post(f"/{kim.id}/revoke").status_code == 403


def test_holders_reach_only_their_own_keys(app, erik, kim):
    other = Holder(app)
    other.sign_up(invite(erik, email="other@example.com")[1])
    demo = app.state.repo.verify_clients[0].id
    for i in (kim.id, demo):
        for what in ("reissue", "stop-old", "revoke"):
            assert other.post(f"/{i}/{what}", {"overlap": 0} if what == "reissue" else None).status_code == 404
    assert call(app, kim.api_key) == call(app, "svk_demo-reception-tablet-2026") == 200
    for path in ("/api/user/overview", "/api/customer/overview", "/api/auth/agreements"):
        assert kim.c.get(path).status_code in (401, 404)


def test_the_two_sign_ins_are_apart(app, erik, kim):
    """The same browser can have a SISAL user and a key holder, and neither passkey works for the other."""
    sign_in(kim.c, "anna")
    assert kim.keys() and kim.c.get("/api/user/overview").status_code == 200
    assert kim.post("/sign-out").status_code == 200 and kim.c.get(KEYS + "/me").status_code == 401
    assert kim.c.get("/api/user/overview").status_code == 200
    r = kim.c.post("/api/auth/passkey/options", headers={"X-CSRF-Token": kim.c.get("/api/auth/me").json()["csrf"]})
    assert Holder(app).sign_in().status_code == 401 and r.status_code == 200
    fresh = client(app, PUBLIC)
    o = fresh.post("/api/auth/passkey/options").json()
    assert fresh.post("/api/auth/passkey/verify", json={"credential": kim.key.get(o["options"], PUBLIC)}, headers={"X-CSRF-Token": o["csrf"]}).status_code == 401


def test_a_copied_passkey_is_refused(app, kim):
    kim.sign_in()
    kim.key.counter = 0
    assert kim.sign_in().status_code == 401


def test_the_holder_can_stop_a_key(app, kim):
    kim.post(f"/{kim.id}/reissue", {"overlap": 24})
    assert kim.post(f"/{kim.id}/revoke").json()["status"] == "revoked" and call(app, kim.api_key) == 401
    assert kim.post(f"/{kim.id}/reissue", {"overlap": 0}).status_code == 404


# ------------------------------------------------------------------ admins and holders
def test_only_the_holder_gets_a_new_key(app, erik, kim):
    assert erik.post(f"{URL}/{kim.id}/reissue", {"overlap": 0}).status_code == 403 and call(app, kim.api_key) == 200
    own = erik.post(URL, {"name": "Own system", "scopes": ["verify"]}).json()
    new = erik.post(f"{URL}/{own['id']}/reissue", {"overlap": 0}).json()["key"]
    assert call(app, own["key"]) == 401 and call(app, new) == 200
    keep = {"name": "Gate system", "scopes": ["verify"], "sites": ["Site South"]}
    assert erik.post(f"{URL}/{kim.id}/change", {**keep, "valid_to": None}).status_code == 400          # somebody outside always has a last day
    assert erik.post(f"{URL}/{kim.id}/revoke").json()["status"] == "revoked" and call(app, kim.api_key) == 401


def test_a_new_passkey_replaces_the_old_one(app, erik, kim):
    h, = erik.get(URL).json()["holders"]
    link = erik.post(f"{URL}/holders/{h['id']}/passkey").json()["link"].split("#")[1]
    assert kim.sign_in().status_code == 200                                                           # until the link is used
    again = Holder(app)
    r = again.sign_up(link)
    assert r.status_code == 200 and r.json()["key"] is None and [k["id"] for k in again.keys()] == [kim.id]
    assert kim.c.get(KEYS + "/me").status_code == 401 and kim.sign_in().status_code == 401 and again.sign_in().status_code == 200
    assert call(app, kim.api_key) == 200


def test_removing_a_holder(app, erik, maja, kim):
    h, = maja.get(URL).json()["holders"]
    more, waiting = invite(erik, sites=["Site North"])
    assert maja.post(f"{URL}/holders/{h['id']}/remove").status_code == 403                             # also invited to another site
    assert maja.post(f"{URL}/holders/{h['id']}/passkey").status_code == 403
    assert erik.post(f"{URL}/holders/{h['id']}/remove").status_code == 200
    r = app.state.repo
    assert call(app, kim.api_key) == 401 and kim.c.get(KEYS + "/me").status_code == 401 and kim.sign_in().status_code == 401
    assert not r.key_holders and not r.key_invites and Holder(app).sign_up(waiting).status_code == 404
    assert next(x for x in erik.get(URL).json()["keys"] if x["id"] == kim.id)["holder"] is None


def test_an_admin_of_one_site_sees_only_that_site(app, erik, maja, kim):
    north = Holder(app)
    north.sign_up(invite(erik, email="north@example.com", sites=["Site North"])[1])
    seen = maja.get(URL).json()
    assert [k["name"] for k in seen["keys"]] == ["Gate system"] and [h["email"] for h in seen["holders"]] == ["kim@example.com"] and len(seen["invitations"]) == 1
    holder = next(h["id"] for h in erik.get(URL).json()["holders"] if h["email"] == "north@example.com")
    assert maja.post(f"{URL}/holders/{holder}/remove").status_code == 404
    assert maja.post(f"{URL}/invitations/{app.state.repo.key_invites[-1].id}/renew").status_code == 404


def test_old_invitations_and_holders_are_deleted(app, erik, kim):
    r = app.state.repo
    r.key_invites[0].ended_at = now() - timedelta(days=api_keys.KEEP_INVITES_DAYS + 1)
    assert r.delete_old_key_holders() == 0 and not r.key_invites and r.key_holders[0].idle_since is None
    kim.post(f"/{kim.id}/revoke")
    assert r.delete_old_key_holders() == 0 and r.key_holders[0].idle_since
    r.key_holders[0].idle_since -= timedelta(days=api_keys.KEEP_HOLDER_DAYS + 1)
    assert r.delete_old_key_holders() == 1 and not r.key_holders


# ------------------------------------------------------------------ e-mail and backup
def test_the_link_is_mailed_and_then_not_shown(app, erik, monkeypatch):
    sent = []

    class Server:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def send_message(self, m): sent.append(m)
    app.state.repo.smtp |= {"host": "mail.example.org", "from_addr": "sisal@example.org"}
    monkeypatch.setattr(mailer, "connect", lambda *a: Server())
    out = erik.post(URL + "/invitations", INVITE).json()
    assert out["mail"] == "sent" and out["link"] is None
    text = sent[0].get_body(("plain",)).get_content()
    assert sent[0]["To"] == "kim@example.com" and "svk_" not in text and "Site South" in text
    link = text.split("/api-keys/sign-up#")[1].split()[0]
    assert Holder(app).sign_up(link).status_code == 200
    assert app.state.repo.mail_log[-1]["kind"] == "key_invite" and app.state.repo.mail_log[-1]["site"] == "Site South"


@pytest.mark.parametrize("scope", ["full", "settings"])
def test_a_restore_does_not_bring_back_a_replaced_key(app, erik, kim, scope):
    r = app.state.repo
    state = backup_state.parse(backup_state.dump(r, scope))
    guests = next(v for v in r.verify_clients if "guests" in v.scopes)
    guests.scopes = ["vehicles"]
    new = kim.post(f"/{kim.id}/reissue", {"overlap": 0}).json()["key"]
    backup_state.commit(r, backup_state.plan(r, state, False)[0], state)
    assert call(app, kim.api_key) == 401 and call(app, new) == 200 and len(r.key_holders) == 1
    assert client(app, ADMIN).get("/api/verify/v1/guests", headers={"Authorization": f"Bearer {DEMO_GUEST_KEY}"}).status_code == 403
