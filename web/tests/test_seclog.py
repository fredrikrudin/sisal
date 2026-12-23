"""The security log: what is logged, that changes show, how long it is kept, and the copy on another server."""
import json
import socket
import ssl
import threading
import time
from dataclasses import replace
from datetime import timedelta

import pytest

from conftest import ADMIN, PUBLIC, client, sign_in
from sisal_web import seclog
from sisal_web.config import Settings
from sisal_web.main import create_app
from sisal_web.seclog import Forwarder, SecurityLog, check_export
from test_security import _enroll_admin, _passkey_sign_in


def last(app, category=None):
    """The newest entry, of one category if given."""
    return [e for e in app.state.repo.seclog.all() if category in (None, e.category)][-1]


def admin_with_passkey(app, adm):
    """The admin client signed in as adm-erik, and its CSRF token."""
    assert _passkey_sign_in(adm, _enroll_admin(adm), ADMIN).status_code == 200
    return adm, adm.get("/api/auth/me").json()["csrf"]


# ------------------------------------------------------------- what is logged
def test_sign_in_and_out_with_address(app, pub):
    me = sign_in(pub, "anna")
    e = last(app)
    assert (e.category, e.event, e.result, e.who, e.portal) == ("signin", "signed in", "ok", "anna", "public") and e.ip and e.at.endswith("Z")
    pub.post("/api/auth/logout", headers={"X-CSRF-Token": me["csrf"]})
    assert last(app).event == "signed out"


def test_failed_sign_ins_never_hold_what_was_typed(app, pub):
    pub.post("/api/auth/login", json={"username": "anna", "password": "wrong-secret-1"})
    e = last(app)
    assert (e.event, e.result, e.who, e.detail) == ("sign-in failed", "failed", "anna", "wrong password")
    pub.post("/api/auth/login", json={"username": "MyPassword99", "password": "x"})     # a password in the wrong field
    assert last(app).who == "unknown account"
    assert "wrong-secret-1" not in app.state.repo.seclog.export() and "ypassword99" not in app.state.repo.seclog.export().lower()


def test_refused_requests(app, pub, adm):
    n = app.state.repo.seclog.last_seq
    assert adm.get("/api/admin/people/1").status_code == 401
    assert last(app).detail == "GET /api/admin/people/1: 401" and last(app).category == "refused"
    pub.get("/api/admin/people")                                       # wrong site
    client(app, "https://evil.example").get("/api/health")             # unknown host
    pub.post("/api/auth/login", json={"username": "anna", "password": "x"}, headers={"Origin": "https://evil.example"})
    assert app.state.repo.seclog.last_seq == n + 4 and last(app).result == "denied"


def test_refused_requests_cannot_flood_the_log(app, adm):
    n = app.state.repo.seclog.last_seq
    for _ in range(80):
        adm.get("/api/admin/people")
    assert app.state.repo.seclog.last_seq == n + 31 and last(app).event == "many requests refused"


def test_admin_look_ups_changes_and_other_actions(app, adm):
    c, csrf = admin_with_passkey(app, adm)
    h, pid = {"X-CSRF-Token": csrf}, next(p.id for p in app.state.repo.people.values())
    n = app.state.repo.seclog.last_seq
    c.get(f"/api/admin/people/{pid}")
    c.get(f"/api/admin/people/{pid}")                                  # the same use: one entry
    assert app.state.repo.seclog.last_seq == n + 1
    assert last(app).event == "person opened" and str(pid) in last(app).detail and last(app).who == "adm-erik"
    c.post("/api/admin/people/search", json={"q": "Anna"}, headers=h)
    assert last(app).event == "people searched" and "Anna" not in last(app).detail
    assert c.post("/api/admin/secdash/prefs", json={"panels": ["held"]}, headers=h).status_code == 200   # the repo logs nothing here
    assert last(app).category == "admin" and last(app).detail == "POST /api/admin/secdash/prefs"
    assert c.post(f"/api/admin/people/{pid}/block", json={"blocked": True, "reason": "x"}, headers=h).status_code >= 400
    assert last(app).category == "refused"


def test_qr_reference_is_not_written(app):
    ref = "A" * 24
    app.state.scan_limiter.limit = 0
    assert client(app, PUBLIC).get(f"/api/scan/{ref}").status_code == 429
    assert last(app).detail == "GET /api/scan/{qr_ref}: 429"


def test_server_error_is_logged(app):
    app.state.repo.scan = lambda ref: 1 / 0
    with pytest.raises(ZeroDivisionError):
        client(app, PUBLIC).get("/api/scan/" + "B" * 24)
    assert last(app).category == "system" and "ZeroDivisionError" in last(app).detail


def test_control_characters_cannot_forge_a_line(app):
    app.state.repo.log("a\nb", "x\x1fy", "c\r\nd")
    e = last(app)
    assert (e.who, e.event, e.detail) == ("a b", "x y", "c  d")


# ------------------------------------------------------------------ integrity
def filled(n=5):
    """A log with n entries."""
    s = SecurityLog()
    for i in range(n):
        s.write("change", f"event {i}", who="adm")
    return s


@pytest.mark.parametrize("tamper", [
    lambda s: s._entries.__setitem__(2, replace(s._entries[2], who="someone else")),
    lambda s: s._entries.__delitem__(2),
    lambda s: s._entries.popleft(),
    lambda s: s._entries.pop(),
])
def test_a_changed_or_missing_entry_shows(tamper):
    s = filled()
    assert s.verify()["ok"]
    tamper(s)
    assert not s.verify()["ok"] and s.verify()["first_bad"]


def test_export_can_be_checked_elsewhere(app, adm):
    c, _ = admin_with_passkey(app, adm)
    r = c.get("/api/admin/log/export")
    lines = r.text.splitlines()
    assert r.status_code == 200 and check_export(lines) == (len(lines) - 1, None)
    row = json.loads(lines[3])
    lines[3] = json.dumps(row | {"result": "ok", "who": "nobody"})
    assert check_export(lines)[1] == row["seq"]
    assert last(app).event == "log exported"


def test_file_from_a_log_server_can_be_checked():
    rows = filled(6).export().splitlines()[3:]                         # starts in the middle
    assert check_export(rows[:3] + rows[1:]) == (4, None)               # with some sent twice after a reconnect
    assert check_export(rows[:1] + rows[2:])[1] == 4 and check_export([]) == (0, None)


def test_only_full_admins_read_and_only_setup_exports(app, pub, adm):
    assert pub.get("/api/admin/log").status_code == 404 and adm.get("/api/admin/log").status_code == 401
    c, _ = admin_with_passkey(app, adm)
    app.state.repo.account_by_username("adm-erik").may_setup = False
    assert c.get("/api/admin/log/status").status_code == 200 and c.get("/api/admin/log/export").status_code == 403


def test_no_call_changes_or_deletes_the_log(app, adm):
    c, csrf = admin_with_passkey(app, adm)
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in ("/api/admin/log", "/api/admin/log/status", "/api/admin/log/export"):
            assert c.request(method, path, headers={"X-CSRF-Token": csrf}).status_code == 405


# ------------------------------------------------------------------ retention
def test_retention_setting(app, adm):
    c, csrf = admin_with_passkey(app, adm)
    p = c.get("/api/settings").json()["policy"]
    assert p["log_retention_months"] == 12
    post = lambda m: c.post("/api/settings/policy", json=p | {"log_retention_months": m}, headers={"X-CSRF-Token": csrf}).status_code
    assert post(5) == 400 and post(121) == 400 and post(24) == 200
    assert last(app).detail == "log_retention_months: 12 -> 24"
    del p["log_retention_months"]                                       # an older page that does not know the setting
    assert c.post("/api/settings/policy", json=p, headers={"X-CSRF-Token": csrf}).status_code == 200
    assert app.state.repo.policy["log_retention_months"] == 24


def test_old_entries_go_and_the_chain_still_holds(monkeypatch):
    s, real = SecurityLog(), seclog.now
    monkeypatch.setattr(seclog, "now", lambda: real() - timedelta(days=400))
    s.write("change", "old", who="adm")
    monkeypatch.setattr(seclog, "now", real)
    s.write("change", "new", who="adm")
    assert s.prune(24) == 0 and s.prune(12) == 1
    assert [e.event for e in s.all()] == ["new", "old log entries deleted"] and s.verify()["ok"]
    assert check_export(s.export().splitlines()) == (2, None)


def test_a_shorter_time_waits_30_days(monkeypatch):
    s, real = SecurityLog(), seclog.now
    monkeypatch.setattr(seclog, "now", lambda: real() - timedelta(days=250))
    s.write("change", "traces", who="adm")
    monkeypatch.setattr(seclog, "now", real)
    s.shorten(12, 6)
    s.shorten(6, 6)
    assert s.prune(6) == 0 and s.hold(6)["months"] == 12
    monkeypatch.setattr(seclog, "now", lambda: real() + timedelta(days=31))
    assert s.hold(6) is None and s.prune(6) == 1


def test_months_before():
    from datetime import datetime, timezone
    assert seclog.months_before(datetime(2027, 5, 31, tzinfo=timezone.utc), 3).date().isoformat() == "2027-02-28"
    assert seclog.months_before(datetime(2027, 1, 15, tzinfo=timezone.utc), 12).date().isoformat() == "2026-01-15"


# --------------------------------------------------------- copy on another server
@pytest.fixture(scope="module")
def cert(tmp_path_factory):
    """A certificate for localhost, made for the test."""
    from datetime import datetime, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    d, key, t = tmp_path_factory.mktemp("tls"), ec.generate_private_key(ec.SECP256R1()), datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(t - timedelta(hours=1)).not_valid_after(t + timedelta(days=1))
         .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
         .add_extension(x509.BasicConstraints(True, None), True).sign(key, hashes.SHA256()))
    (d / "c.pem").write_bytes(c.public_bytes(serialization.Encoding.PEM))
    (d / "k.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return d


class LogServer:
    """A small syslog server over TLS. got holds the entries; drop() hangs up, as in a restart."""

    def __init__(self, cert, port=0):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert / "c.pem", cert / "k.pem")
        self.ctx, self.got, self.conns = ctx, [], []
        self.srv = socket.create_server(("127.0.0.1", port))
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                raw, _ = self.srv.accept()
            except OSError:
                return
            try:
                c = self.ctx.wrap_socket(raw, server_side=True)
                self.conns.append(c)
                buf = b""
                while data := c.recv(65536):
                    buf += data
                    while b" " in buf and len(buf) > (end := (i := buf.index(b" ")) + 1 + int(buf[:i])) - 1:
                        msg, buf = buf[i + 1:end], buf[end:]
                        self.got.append(json.loads(msg.split(b" - ", 2)[2]))
            except OSError:
                pass

    def drop(self):
        self.srv.close()
        for c in self.conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
                c.close()
            except OSError:
                pass


def wait_for(ok, seconds=8):
    """Wait until ok() is true."""
    end = time.monotonic() + seconds
    while not ok():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def test_copy_is_complete_and_survives_a_broken_connection(cert):
    s, srv = filled(3), LogServer(cert)
    f = Forwarder(s, "localhost", srv.port, str(cert / "c.pem"))
    f.start()
    wait_for(lambda: len(srv.got) == 3)
    srv.drop()
    s.write("change", "while down", who="adm")
    wait_for(lambda: f.error)
    srv2 = LogServer(cert, srv.port)
    wait_for(lambda: f.error is None and f.sent == s.last_seq)
    f.stop()
    wait_for(lambda: len({e["seq"] for e in srv2.got}) == s.last_seq)
    assert seclog.check_chain(srv2.got, seclog.START, 0) is None        # sent again from the start: nothing is missing
    assert {"while down", "log copy failed", "log copy works again"} <= {e["event"] for e in srv2.got}
    srv2.drop()


def test_copy_refuses_a_server_with_the_wrong_certificate(cert):
    s, srv = filled(1), LogServer(cert)
    f = Forwarder(s, "localhost", srv.port)                             # not signed by a CA we trust
    f.start()
    wait_for(lambda: f.error)
    f.stop()
    assert f.error == "SSLCertVerificationError" and not srv.got and f.status()["waiting"] >= 1
    srv.drop()


def test_app_sends_its_log(cert):
    srv = LogServer(cert)
    a = create_app(Settings(log_host="localhost", log_port=srv.port, log_ca_file=str(cert / "c.pem")))
    with client(a, PUBLIC) as c:
        c.post("/api/auth/login", json={"username": "anna", "password": "wrong"})
        wait_for(lambda: any(e["event"] == "sign-in failed" for e in srv.got))
    wait_for(lambda: any(e["event"] == "SISAL stopped" for e in srv.got))
    srv.drop()
