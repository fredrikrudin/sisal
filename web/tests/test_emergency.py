"""The emergency account: two admins make it, both keys of a pair sign in, and one use leaves no way back in."""
import json
from datetime import timedelta

import pytest
from conftest import ADMIN, client
from softkey import SoftKey
from test_security import _enroll_admin, _passkey_sign_in

from sisal_web import backup_state
from sisal_web.repo import now

E = "/api/settings/emergency"
REASON = "adm-erik: nobody can sign in after the server move"


class Browser:
    """A browser at the admin site, and the CSRF token of whoever is signed in."""
    def __init__(self, app, username=None):
        self.app, self.c, self.csrf = app, client(app, ADMIN), None
        if username:
            self.key = _enroll_admin(self.c, username)
            assert _passkey_sign_in(self.c, self.key, ADMIN).status_code == 200
            self.csrf = self.me()["csrf"]

    def me(self):
        return self.c.get("/api/auth/me").json()

    def post(self, path, status=200, **body):
        r = self.c.post(path if path.startswith("/api") else E + path, json=body, headers={"X-CSRF-Token": self.csrf or ""})
        assert r.status_code == status, r.text
        return r.json()

    def get(self):
        return self.c.get(E).json()

    def register(self, key, place, second=False, status=200, person_id=None):
        o = self.post("/pair/options", second=second, person_id=person_id)["options"]
        return self.post("/pair/verify", status, credential=key.create(o, ADMIN), place=place)

    def pair(self, person_id=None, places=("Safe, Site North", "Bank box, Solna")):
        keys = SoftKey(), SoftKey()
        self.register(keys[0], places[0], person_id=person_id)
        assert self.register(keys[1], places[1], second=True)["saved"]
        return keys

    def touch(self, key, status=200, reason=None):
        """Use one key on the sign-in page."""
        r = self.post("/api/auth/passkey/options")
        self.csrf = r["csrf"]
        out = self.post("/api/auth/passkey/verify", status, credential=key.get(r["options"], ADMIN), **({"reason": reason} if reason else {}))
        self.csrf = self.me().get("csrf")
        return out

    def break_glass(self, keys):
        assert self.touch(keys[0], reason=REASON) == {"stage": "mfa"}
        assert self.touch(keys[1]) == {"stage": "full"}
        return self


@pytest.fixture
def erik(app):
    return Browser(app, "adm-erik")


@pytest.fixture
def karin(app):
    return Browser(app, "adm-karin")


@pytest.fixture
def anna(app):
    """The responsible person."""
    return app.state.repo.account_by_username("anna").person_id


@pytest.fixture
def keys(erik, karin, anna):
    """An account with one confirmed pair."""
    k = erik.pair(anna)
    karin.post(f"/pair/{karin.get()['pairs'][0]['id']}/confirm")
    return k


# ------------------------------------------------------------------ setting it up
def test_asked_once_at_set_up(app, erik, karin):
    assert erik.me()["emergency_due"] and karin.me()["emergency_due"]
    assert not Browser(app, "adm-lisa").me()["emergency_due"] and not Browser(app, "adm-maja").me()["emergency_due"]
    erik.post("/later")
    assert not erik.me()["emergency_due"] and not karin.me()["emergency_due"] and erik.get()["later"]["by"] == "adm-erik"
    assert app.state.repo.emergency_status()[0] == "warn"


def test_a_pair_waits_for_a_second_admin(app, erik, karin, anna):
    k = erik.pair(anna)
    p = erik.get()["pairs"][0]
    assert erik.get()["account"]["status"] == "pending" and not p["may_confirm"] and [x["place"] for x in p["keys"]] == ["Safe, Site North", "Bank box, Solna"]
    erik.post(f"/pair/{p['id']}/confirm", 403)
    Browser(app).touch(k[0], 401, REASON)                             # nothing works until then
    assert karin.get()["pairs"][0]["may_confirm"]
    karin.post(f"/pair/{p['id']}/confirm")
    karin.post(f"/pair/{p['id']}/confirm", 404)
    assert erik.get()["account"]["status"] == "active" and erik.get()["pairs"][0]["confirmed_by"] == "adm-karin"
    Browser(app).break_glass(k)


def test_a_waiting_pair_goes_away(app, erik, karin, anna, monkeypatch):
    r = app.state.repo
    erik.pair(anna)
    erik.post(f"/pair/{erik.get()['pairs'][0]['id']}/remove")
    assert r.emergency_account() is None and r.account_by_username("adm-emergency") is None
    erik.pair(anna)
    with monkeypatch.context() as m:                                  # its maker is no longer an admin
        m.setattr(r.account_by_username("adm-erik"), "status", "closed")
        assert karin.get()["pairs"] == [] and karin.get()["account"] is None
    erik.pair(anna)
    monkeypatch.setattr("sisal_web.emergency.now", lambda: now() + timedelta(days=8))
    assert r.emergency_pairs() == [] and r.emergency_account() is None


def test_who_may_set_it_up(app, erik, karin, anna):
    for name in ("adm-lisa", "adm-maja", "adm-sara"):
        b = Browser(app, name)
        assert b.c.get(E).status_code == 403
        b.post("/pair/options", 403, person_id=anna)
    r = app.state.repo
    me = r.account_by_username("adm-erik").person_id
    erik.post("/pair/options", 403, person_id=me)                     # somebody else is responsible
    erik.post("/pair/options", 400)
    erik.pair(r.account_by_username("adm-karin").person_id)
    karin.post(f"/pair/{erik.get()['pairs'][0]['id']}/confirm", 403)    # not the responsible person
    r.people[anna].blocked = True
    erik.post("/close")
    erik.post("/pair/options", 403, person_id=anna)


def test_which_keys_are_taken(erik, anna):
    a = SoftKey()
    erik.register(SoftKey(synced=True), "Safe", person_id=anna, status=400)
    erik.register(SoftKey(uv=False), "Safe", person_id=anna, status=400)
    erik.post("/pair/options", 400, second=True, person_id=anna)
    erik.register(a, "Safe", person_id=anna)
    erik.register(a, "Bank", second=True, person_id=anna, status=400)
    erik.register(SoftKey(), " sAFE ", second=True, person_id=anna, status=400)
    assert erik.get()["pairs"] == []                                  # nothing is saved with one key
    assert erik.register(SoftKey(), "Bank", second=True, person_id=anna)["saved"]
    erik.register(a, "Safe")
    erik.register(SoftKey(), "Bank", second=True, status=400)         # the first one is in the other pair already


def test_changes_need_a_fresh_passkey(app, erik, keys, anna):
    for s in app.state.sessions._s.values():
        s.verified_at = now() - timedelta(minutes=6)
    p = erik.get()["pairs"][0]["id"]
    for path in ("/pair/options", f"/pair/{p}/confirm", f"/pair/{p}/remove", "/close"):
        erik.post(path, 403)
    erik.post("/person", 403, person_id=anna)


# ------------------------------------------------------------------ signing in
def test_one_key_opens_nothing(app, keys):
    b = Browser(app)
    b.touch(keys[0], 400)                                             # no reason
    b.touch(keys[0], reason=REASON)
    assert b.me()["stage"] == "mfa" and b.me()["second_key"] and "account" not in b.me()
    assert b.c.get("/api/admin/dashboard").status_code == 401 and b.c.get(E).status_code == 401
    b.touch(keys[0], 401)                                             # the same key twice
    assert b.me()["stage"] == "anon" and b.c.get("/api/admin/dashboard").status_code == 401
    b.touch(keys[1], reason=REASON)                                   # either one can be first
    assert b.touch(keys[0])["stage"] == "full"


def test_the_keys_must_be_a_pair(app, erik, karin, keys):
    second = erik.pair(places=("Safe, Site South", "Lawyer"))
    karin.post(f"/pair/{karin.get()['pairs'][1]['id']}/confirm")
    b = Browser(app)
    b.touch(keys[0], reason=REASON)
    assert len(json.loads(b.post("/api/auth/passkey/options")["options"])["allowCredentials"]) == 1
    b.touch(second[1], 401)
    assert b.me()["stage"] == "anon"
    b.touch(keys[0], reason=REASON)
    b.touch(erik.key, 401)                                            # somebody's own passkey is no second key
    assert b.me()["stage"] != "full"
    Browser(app).break_glass(second)


def test_the_second_key_cannot_come_too_late(app, keys, monkeypatch):
    b = Browser(app)
    b.touch(keys[0], reason=REASON)
    for s in app.state.sessions._s.values():
        if s.first_key:
            s.verified_at = now() - timedelta(minutes=11)
    b.touch(keys[1], 401)
    assert b.me()["stage"] == "anon"


def test_every_use_is_reviewed_and_short(app, erik, karin, keys):
    r = app.state.repo
    b = Browser(app).break_glass(keys)
    assert b.me()["account"]["admin_kind"] == "emergency" and b.me()["expires_in"] <= 3600
    s = r.emergency_sessions[-1]
    assert s["account"] == "adm-emergency" and s["reason"] == REASON and s["reviewed_by"] is None
    b.post(f"/api/settings/emergency/{s['id']}/review", 400)
    erik.post(f"/api/settings/emergency/{s['id']}/review")
    assert s["reviewed_by"] == "adm-erik"
    assert any(e["what"] == "signed in" and e["who"] == "adm-emergency" and REASON in e["detail"] for e in r.audit)


def test_a_use_leaves_no_way_back_in(app, keys, anna):
    b = Browser(app).break_glass(keys)
    b.post("/api/auth/passkey/register/options", 403)
    b.post("/api/auth/switch", 400)                                   # one key would be enough to come back
    p = b.get()["pairs"][0]["id"]
    assert not b.get()["may_change"]
    for path in ("/pair/options", "/close", f"/pair/{p}/remove", f"/pair/{p}/confirm"):
        b.post(path, 403)
    r = app.state.repo
    with pytest.raises(PermissionError, match="only uses its key pairs"):
        r.issue_enrolment(r.emergency_account(), r.account_by_username("adm-erik"), "passport", "recovery")


def test_it_helps_a_locked_out_admin(app, keys):
    r = app.state.repo
    b, karin = Browser(app).break_glass(keys), r.account_by_username("adm-karin")
    e, code = r.issue_enrolment(karin, r.account_by_username("adm-emergency"), "passport", "recovery")
    assert code and e.issued_by == "adm-emergency"
    omar = r.account_by_username("omar").person_id
    right = {"username": "adm-omar", "person_id": omar, "role": "admin", "setup": True, "sites": None, "days": 30}
    assert b.post("/api/settings/admin-rights", **right)["status"] == "waiting"      # others are left who can confirm
    r.account_by_username("adm-omar").status = "closed"
    r.account_by_username("adm-erik").status = karin.status = "closed"
    assert b.post("/api/settings/admin-rights", **{**right, "username": "adm-omar2"})["status"] == "active"
    assert r.account_by_username("adm-omar2").in_use
    assert any("No other admin is left" in x["detail"] for x in r.audit)


# ------------------------------------------------------------------ looking after it
def test_lost_key_and_closing(app, erik, karin, keys):
    p = erik.get()["pairs"][0]["id"]
    erik.post(f"/pair/{p}/remove", 400)                               # the only one
    second = erik.pair(places=("Safe, Site South", "Lawyer"))
    erik.post(f"/pair/{p}/remove", 400)                               # the other one is not confirmed yet
    karin.post(f"/pair/{karin.get()['pairs'][1]['id']}/confirm")
    assert app.state.repo.emergency_status()[0] == "pass"
    b = Browser(app).break_glass(keys)
    erik.post(f"/pair/{p}/remove")
    assert b.me()["stage"] == "anon"
    Browser(app).touch(keys[0], 401, REASON)
    b = Browser(app).break_glass(second)
    erik.post("/close")
    assert b.me()["stage"] == "anon" and erik.get()["account"] is None and not erik.me()["emergency_due"]
    Browser(app).touch(second[0], 401, REASON)


def test_testing_a_key(app, erik, keys, monkeypatch):
    status = app.state.repo.emergency_status
    second = erik.pair(places=("Safe, Site South", "Lawyer"))
    o = erik.post("/test/options")["options"]
    assert erik.post("/test/verify", credential=keys[1].get(o, ADMIN)) == {"number": 1, "name": "Key B", "place": "Bank box, Solna"}
    erik.post("/test/verify", 400, credential=keys[1].get(o, ADMIN))
    o = erik.post("/test/options")["options"]
    erik.post("/test/verify", 401, credential=second[0].get(o, ADMIN))      # not confirmed
    o = erik.post("/test/options")["options"]                              # a test cannot be turned into a step-up
    erik.post("/api/auth/passkey/verify", 400, credential=keys[0].get(o, ADMIN))
    assert erik.me()["account"]["username"] == "adm-erik" and status()[0] == "warn"
    app.state.repo.emergency["pairs"][1].update(status="active")
    app.state.repo.emergency_account().passkeys += app.state.repo.emergency["pairs"][1]["waiting_keys"]
    app.state.repo.emergency["pairs"][1]["waiting_keys"] = []
    assert status()[0] == "pass"
    monkeypatch.setattr("sisal_web.emergency.now", lambda: now() + timedelta(days=91))
    assert "Not tested" in status()[1]


def test_responsible_person_is_blocked_or_changed(app, erik, karin, keys, anna):
    r = app.state.repo
    r.people[anna].blocked = True
    assert r.emergency_status()[0] == "fail"
    Browser(app).touch(keys[0], 401, REASON)
    omar = r.account_by_username("omar").person_id
    erik.post("/person", 403, person_id=r.account_by_username("adm-erik").person_id)
    karin.post("/person", 403, person_id=r.account_by_username("adm-erik").person_id)     # registered the keys
    karin.post("/person", person_id=omar)
    Browser(app).break_glass(keys)


def test_a_restore_never_brings_old_keys_back(app, erik, karin, keys):
    r = app.state.repo
    state = backup_state.parse(backup_state.dump(r, "full"))
    second = erik.pair(places=("Safe, Site South", "Lawyer"))
    karin.post(f"/pair/{karin.get()['pairs'][1]['id']}/confirm")
    erik.post(f"/pair/{erik.get()['pairs'][0]['id']}/remove")
    new, _ = backup_state.plan(r, state, True)
    backup_state.commit(r, new, state)
    assert {k.credential_id for k in r.emergency_account().passkeys} == {k.cred_id for k in second}
    Browser(app).break_glass(second)
    Browser(app).touch(keys[0], 401, REASON)


def test_a_new_server_from_a_backup_has_the_keys(app, keys):
    from sisal_web.main import create_app
    from sisal_web.config import Settings
    state = backup_state.parse(backup_state.dump(app.state.repo, "settings"))
    fresh = create_app(Settings())
    backup_state.load(fresh.state.repo, state)
    Browser(fresh).break_glass(keys)
