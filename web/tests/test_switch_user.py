"""Several people signed in in the same browser: who is locked, who may continue, and when everybody is signed out."""
from datetime import timedelta

import pytest
from conftest import ADMIN, PUBLIC, client, code_for, sign_in
from softkey import SoftKey
from test_security import _enroll_admin, _passkey_sign_in

COOKIE = "__Host-sisal"


def me(c):
    return c.get("/api/auth/me").json()


def post(c, path, body=None):
    """POST with the CSRF token of the session that the browser has now."""
    return c.post(f"/api/auth/{path}", json=body or {}, headers={"X-CSRF-Token": me(c).get("csrf") or ""})


def ref(c, username):
    return next(o["ref"] for o in me(c)["others"] if o["username"] == username)


def unused_code(app, username):
    """A code works once. Forget the earlier one instead of waiting 30 seconds."""
    app.state.totp_used.clear()
    return code_for(username)


@pytest.fixture
def two(app, pub):
    """anna is locked and partner uses the browser."""
    sign_in(pub, "anna")
    assert post(pub, "switch").status_code == 200
    sign_in(pub, "partner")
    return pub


def test_switch_locks_the_session_and_keeps_the_person_in_the_list(pub):
    sign_in(pub, "anna")
    old = pub.cookies.get(COOKIE)
    assert post(pub, "switch").status_code == 200
    m = me(pub)
    assert m["stage"] == "anon" and "account" not in m
    assert [(o["username"], o["methods"]) for o in m["others"]] == [("anna", {"totp": True, "passkey": False})]
    assert pub.get("/api/user/overview").status_code == 401
    pub.cookies.clear()
    pub.cookies.set(COOKIE, old)                    # the token from before the switch opens nothing
    assert pub.get("/api/user/overview").status_code == 401


def test_two_users_and_back_with_mfa(app, two):
    m = me(two)
    assert m["account"]["username"] == "partner" and m["others_count"] == 1 and "others" not in m
    assert two.get("/api/customer/overview").status_code == 200 and two.get("/api/user/overview").status_code == 403
    post(two, "switch")
    assert {o["username"] for o in me(two)["others"]} == {"anna", "partner"}
    before = two.cookies.get(COOKIE)
    r = post(two, "resume/totp", {"ref": ref(two, "anna"), "code": unused_code(app, "anna")})
    assert r.status_code == 200, r.text
    m = me(two)
    assert m["account"]["username"] == "anna" and m["others_count"] == 1 and two.cookies.get(COOKIE) != before
    assert two.get("/api/user/overview").status_code == 200 and two.get("/api/customer/overview").status_code == 403


def test_the_factor_must_be_that_persons_own(app, two):
    post(two, "switch")
    assert post(two, "resume/totp", {"ref": ref(two, "anna"), "code": unused_code(app, "partner")}).status_code == 401
    assert post(two, "resume/totp", {"ref": "made-up", "code": code_for("anna")}).status_code == 410
    assert me(two)["stage"] == "anon"
    e = next(e for e in reversed(app.state.repo.seclog.all()) if e.event == "sign-in failed")
    assert e.who == "anna" and "switching user" in e.detail


def test_wrong_codes_lock_the_account(app, pub):
    sign_in(pub, "anna")
    post(pub, "switch")
    for _ in range(5):
        assert post(pub, "resume/totp", {"ref": ref(pub, "anna"), "code": "000000"}).status_code == 401
    assert post(pub, "resume/totp", {"ref": ref(pub, "anna"), "code": unused_code(app, "anna")}).status_code == 401


def test_needs_csrf_and_the_same_browser(app, pub):
    sign_in(pub, "anna")
    assert pub.post("/api/auth/switch").status_code == 403
    post(pub, "switch")
    r = ref(pub, "anna")
    code = unused_code(app, "anna")
    assert pub.post("/api/auth/resume/totp", json={"ref": r, "code": code}).status_code == 403
    other = client(app, PUBLIC)
    sign_in(other, "partner")
    post(other, "switch")
    assert post(other, "resume/totp", {"ref": r, "code": code}).status_code == 410


def test_cannot_resume_while_somebody_is_signed_in(app, two):
    parked = next(s for s in app.state.sessions._s.values() if s.parked)
    assert post(two, "resume/totp", {"ref": parked.ref, "code": unused_code(app, "anna")}).status_code == 401
    assert me(two)["account"]["username"] == "partner"


def test_sign_out_leaves_the_others_and_sign_out_all_does_not(app, two):
    post(two, "logout")
    m = me(two)
    assert m["stage"] == "anon" and [o["username"] for o in m["others"]] == ["anna"]
    assert post(two, "logout-all").status_code == 200
    assert me(two) == {"stage": "anon", "portal": "public"} and not app.state.sessions._s


def test_signing_in_from_the_start_replaces_the_locked_session(app, pub):
    sign_in(pub, "anna")
    post(pub, "switch")
    app.state.totp_used.clear()
    sign_in(pub, "anna")
    assert me(pub)["others_count"] == 0 and len(app.state.sessions._s) == 1


def test_wrong_password_keeps_the_list(pub):
    sign_in(pub, "anna")
    post(pub, "switch")
    assert pub.post("/api/auth/login", json={"username": "partner", "password": "wrong"}).status_code == 401
    assert [o["username"] for o in me(pub)["others"]] == ["anna"]


def test_block_ends_a_locked_session(app, two):
    app.state.sessions.drop_account(app.state.repo.account_by_username("anna").id)
    post(two, "switch")
    assert [o["username"] for o in me(two)["others"]] == ["partner"]


def test_time_limits(app, two):
    store = app.state.sessions
    anna = next(s for s in store._s.values() if s.parked)
    anna.seen -= timedelta(hours=1)                 # locked longer than the idle limit: still signed in
    assert me(two)["others_count"] == 1
    anna.created -= timedelta(hours=9)              # but never past the absolute limit
    assert me(two)["others_count"] == 0


def test_idle_browser_signs_everybody_out(app, two):
    store = app.state.sessions
    anna = next(s for s in store._s.values() if s.parked)
    next(s for s in store._s.values() if not s.parked).seen -= timedelta(minutes=16)
    assert store.sessions_of(anna.account_id) == []
    assert me(two) == {"stage": "anon", "portal": "public"}
    store.drop_expired()
    assert not store._s


def test_admins_switch_with_their_own_passkeys(app, adm):
    erik = _enroll_admin(adm)
    lisa = _enroll_admin(adm, "adm-lisa")
    _passkey_sign_in(adm, erik, ADMIN)
    post(adm, "switch")
    r = adm.post("/api/auth/passkey/options", json={}).json()          # lisa signs in as usual, and erik stays in the list
    assert adm.post("/api/auth/passkey/verify", json={"credential": lisa.get(r["options"], ADMIN)},
                    headers={"X-CSRF-Token": r["csrf"]}).status_code == 200
    assert me(adm)["others_count"] == 1 and adm.get("/api/settings").status_code == 403
    post(adm, "switch")

    options = lambda: post(adm, "resume/options", {"ref": ref(adm, "adm-erik")}).json()["options"]
    assert post(adm, "resume/verify", {"credential": lisa.get(options(), ADMIN)}).status_code == 401      # not her session
    assert post(adm, "resume/verify", {"credential": SoftKey().get(options(), ADMIN)}).status_code == 401
    assert post(adm, "passkey/verify", {"credential": erik.get(options(), ADMIN)}).status_code == 400     # the challenge is for a switch only
    assert post(adm, "resume/totp", {"ref": ref(adm, "adm-erik"), "code": "123456"}).status_code == 400
    credential = erik.get(options(), ADMIN)
    assert post(adm, "resume/verify", {"credential": credential}).status_code == 200
    assert me(adm)["account"]["username"] == "adm-erik" and adm.get("/api/settings").status_code == 200
    assert post(adm, "resume/verify", {"credential": credential}).status_code == 400                      # once


def test_switching_is_logged(app, two):
    post(two, "switch")
    post(two, "resume/totp", {"ref": ref(two, "anna"), "code": unused_code(app, "anna")})
    got = [(e.who, e.event) for e in app.state.repo.seclog.all() if e.event.startswith("session ")]
    assert got == [("anna", "session locked"), ("partner", "session locked"), ("anna", "session unlocked")]


def test_database_session_of_an_admin(app, adm):
    """Stays open while locked, and is closed when everybody is signed out. A refusal does not touch the others."""
    class Db:
        opened, ended, refuse = 0, [], False

        def open_admin_session(self, *a):
            if self.refuse:
                raise RuntimeError
            self.opened += 1
            return f"t{self.opened}"

        def end_admin_session(self, actor, token):
            self.ended.append(token)

        def close(self):
            pass

    erik, lisa = _enroll_admin(adm), _enroll_admin(adm, "adm-lisa")
    db = app.state.db = Db()
    _passkey_sign_in(adm, erik, ADMIN)
    post(adm, "switch")
    db.refuse = True
    r = adm.post("/api/auth/passkey/options", json={}).json()
    assert adm.post("/api/auth/passkey/verify", json={"credential": lisa.get(r["options"], ADMIN)},
                    headers={"X-CSRF-Token": r["csrf"]}).status_code == 403
    assert [o["username"] for o in me(adm)["others"]] == ["adm-erik"] and db.ended == []
    post(adm, "logout-all")
    assert db.ended == ["t1"]
