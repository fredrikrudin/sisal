"""Signed releases: the check of pages and code, the warning to admins, and the tool that makes and verifies releases."""
import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from conftest import ADMIN, client, sign_in
from sisal_web import integrity
from sisal_web.config import Settings
from sisal_web.main import create_app
from test_seclog import admin_with_passkey, last

TOOL = Path(__file__).resolve().parents[2] / "tools" / "sisal_release.py"


class Installation:
    """A small installation of its own, with a release key, that a test can tamper with."""

    def __init__(self, tmp: Path):
        self.key, self.tmp = Ed25519PrivateKey.generate(), tmp
        self.where = {"code": tmp / "code", "pages": tmp / "pages"}
        for f, text in {"code/main.py": "x = 1", "pages/index.html": "<p>hello", "pages/assets/a.js": "run()"}.items():
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            (tmp / f).write_text(text)
        (tmp / "list").mkdir()
        self.pub = tmp / "release.pub"
        self.pub.write_bytes(self.key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))

    def release(self, version="1", created="2026-12-01T00:00:00Z", **other) -> tuple[bytes, bytes]:
        """A signed list of the files as they are now."""
        body = json.dumps({"kind": "sisal-release", "version": version, "created": created, "files": integrity.checksums(self.where), **other}).encode()
        return body, self.key.sign(body)

    def guard(self, app, *releases):
        """Put the guard of this installation in the app."""
        app.state.repo.releases = list(releases)
        app.state.guard = integrity.Guard(app.state.repo, str(self.pub), self.where)
        return app.state.guard


@pytest.fixture
def inst(tmp_path):
    return Installation(tmp_path)


# ---------------------------------------------------------------- the check
def test_untouched_files_match(app, inst):
    r = inst.guard(app, inst.release()).check()
    assert (r["status"], r["version"], r["files"]) == ("ok", "1", 3) and not app.state.guard.alarm


def test_changed_missing_and_planted_files_are_named(app, inst):
    g = inst.guard(app, inst.release())
    (inst.tmp / "pages/index.html").write_text("<p>evil")
    (inst.tmp / "code/main.py").unlink()
    (inst.tmp / "pages/assets/.hidden.js").write_text("steal()")
    (inst.tmp / "code/link").symlink_to("/etc")                       # a link to a folder is not skipped
    r = g.check()
    assert r["status"] == "changed" and r["count"] == 4 and g.alarm
    assert (r["changed"], r["missing"], r["added"]) == (["pages/index.html"], ["code/main.py"], ["code/link", "pages/assets/.hidden.js"])


def test_a_list_that_was_changed_to_fit_is_refused(app, inst):
    _, sig = inst.release()
    (inst.tmp / "pages/index.html").write_text("<p>evil")
    body, _ = inst.release()                                          # page and checksum changed together
    assert inst.guard(app, (body, sig)).check()["status"] == "bad_signature"
    other = Installation(inst.tmp / "other")                          # signed with another key
    assert inst.guard(app, (body, other.key.sign(body))).check()["status"] == "bad_signature"


def test_a_signature_on_something_else_is_no_release(app, inst):
    assert inst.guard(app, inst.release(kind="other")).check()["status"] == "bad_signature"


def test_an_old_release_is_noticed(app, inst):
    first = inst.release("1")
    (inst.tmp / "code/main.py").write_text("x = 2")
    second = inst.release("2", "2026-12-02T00:00:00Z")
    g = inst.guard(app, first, second)
    assert g.check()["status"] == "ok"
    (inst.tmp / "code/main.py").write_text("x = 1")
    r = g.check()
    assert r["status"] == "old" and "Release 1 is running, but 2" in r["problem"]


@pytest.mark.parametrize("key, status", [(None, "not_set_up"), ("missing.pub", "bad_signature")])
def test_without_a_key(app, inst, key, status):
    app.state.repo.releases = [inst.release()]
    assert integrity.Guard(app.state.repo, key, inst.where).check()["status"] == status


def test_no_release_is_an_alarm_when_a_key_is_set(app, inst):
    g = inst.guard(app)
    assert g.check()["status"] == "no_release" and g.alarm


def test_folder_is_read_in_order_and_a_missing_signature_is_refused(inst, app):
    for name, created in (("a", "2026-12-02T00:00:00Z"), ("b", "2026-12-01T00:00:00Z")):
        body, sig = inst.release(name, created)
        (inst.tmp / f"list/{name}.json").write_bytes(body)
        (inst.tmp / f"list/{name}.json.sig").write_bytes(sig)
    releases = integrity.read_folder(str(inst.tmp / "list"))
    assert [json.loads(b)["version"] for b, _ in releases] == ["b", "a"]
    (inst.tmp / "list/a.json.sig").unlink()
    assert inst.guard(app, *integrity.read_folder(str(inst.tmp / "list"))).check()["status"] == "bad_signature"


# ---------------------------------------------------- the alarm and the admin
def test_alarm_is_logged_once_and_then_every_hour(app, inst):
    g = inst.guard(app, inst.release())
    g.check()
    n = app.state.repo.seclog.last_seq
    (inst.tmp / "pages/index.html").write_text("<p>evil")
    g.check(), g.check()                                              # two admins open the dashboard
    assert app.state.repo.seclog.last_seq == n + 1
    e = last(app)
    assert (e.category, e.result, e.event) == ("system", "failed", "pages or code do not match the release") and "1 changed" in e.detail
    g.check(always_save=True)                                         # the hourly job
    assert app.state.repo.seclog.last_seq == n + 2 and [x["status"] for x in app.state.repo.release_checks] == ["ok", "changed", "changed"]


def test_admins_are_warned_on_every_page(app, adm, pub, inst):
    g = inst.guard(app, inst.release())
    g.check()
    c, _ = admin_with_passkey(app, adm)
    state = lambda: c.get("/api/auth/me").json()["tampered"]
    row = lambda: next(x for x in c.get("/api/settings/install-check").json()["checks"] if x["id"] == "release")
    assert state() is False and row()["status"] == "pass"
    panel = c.get("/api/admin/secdash").json()["panels"]["release"]
    assert panel["status"] == "ok" and panel["last_bad"] is None
    (inst.tmp / "pages/index.html").write_text("<p>evil")
    assert row()["status"] == "fail" and state() is True              # opening the page checks at once
    panel = c.get("/api/admin/secdash").json()["panels"]["release"]
    assert panel["changed"] == ["pages/index.html"] and panel["last_bad"]
    assert "tampered" not in sign_in(pub, "anna")                     # not told on the public site


def test_the_demo_without_a_release_warns_but_raises_no_alarm(app, adm):
    c, _ = admin_with_passkey(app, adm)
    row = next(x for x in c.get("/api/settings/install-check").json()["checks"] if x["id"] == "release")
    assert row["status"] == "warn" and c.get("/api/auth/me").json()["tampered"] is False


def test_the_app_reads_the_release_and_checks_itself_at_the_start(tmp_path):
    inst = Installation(tmp_path)
    body = json.dumps({"kind": "sisal-release", "version": "7", "created": "x", "files": integrity.checksums()}).encode()
    (tmp_path / "list/release.json").write_bytes(body)
    (tmp_path / "list/release.json.sig").write_bytes(inst.key.sign(body))
    app = create_app(replace(Settings(), release_key_file=str(inst.pub), release_dir=str(tmp_path / "list")))
    with client(app, ADMIN):
        assert app.state.guard.last["status"] == "ok" and app.state.guard.last["version"] == "7"


# ------------------------------------------------------------------ the tool
def tool(*args, folder):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], cwd=folder, capture_output=True, text=True,
                          env={"SISAL_RELEASE_PASS": "a long test passphrase", "PATH": "/usr/bin:/bin:/usr/local/bin"})


@pytest.mark.skipif(not shutil.which("openssl") or not TOOL.is_file(), reason="needs openssl and tools/")
def test_the_tool_signs_and_refuses(app, inst):
    import hashlib
    d, f = inst.tmp, inst.tmp / "out"
    f.mkdir()
    assert tool("keygen", "k", folder=d).returncode == 0 and (d / "k.key").stat().st_mode & 0o777 == 0o600
    assert b"ENCRYPTED" in (d / "k.key").read_bytes()
    assert tool("keygen", "k", folder=d).returncode == 1               # never overwrites a key
    (f / "image.tar").write_bytes(b"image")
    body, _ = inst.release(image="sisal:1", image_sha256=hashlib.sha256(b"image").hexdigest())
    (f / "release.json").write_bytes(body)
    assert tool("verify", f, "k.pub", folder=d).returncode == 2        # not signed yet
    assert tool("sign", f, "k.key", folder=d).returncode == 0
    assert tool("verify", f, "k.pub", folder=d).returncode == 0
    inst.pub = d / "k.pub"                                             # the app accepts what the tool signed
    assert inst.guard(app, ((f / "release.json").read_bytes(), (f / "release.json.sig").read_bytes())).check()["status"] == "ok"
    assert tool("verify", f, inst.tmp / "release.pub", folder=d).returncode == 2     # another key
    (f / "image.tar").write_bytes(b"evil!")
    r = tool("start", f, "k.pub", folder=d)
    assert r.returncode == 2 and "not the one that was signed" in r.stderr
    (f / "image.tar").write_bytes(b"image")
    (f / "release.json").write_bytes(body + b" ")
    r = tool("start", f, "k.pub", folder=d)
    assert r.returncode == 2 and "signature is wrong" in r.stderr
