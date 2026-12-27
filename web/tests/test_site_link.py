"""Attaching a site server: the code, the checks, the number, the second admin, and the packages.

The tests with `real` run the program tools/sisal_site.py against the demo and a real, empty PostgreSQL database. They are skipped without
SISAL_TEST_PG, for example "host=127.0.0.1 user=postgres"; the user must be allowed to create databases. The last test uses it over http."""
import base64
import json
import os
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import ADMIN, client
from test_security import _enroll_admin, _passkey_sign_in

from sisal_web import site_link
from sisal_web.backup_state import plan
from sisal_web.site_link import LinkRefused, PackageSigner, seal
from sisal_web.site_pretend import PretendSite, sync_all

S = "/api/settings/site-servers"
PG = os.environ.get("SISAL_TEST_PG")
TOOLS = Path(__file__).resolve().parents[2] / "tools"


class Admin:
    """A signed-in admin with a browser of their own."""

    def __init__(self, app, username):
        self.c = client(app, ADMIN)
        assert _passkey_sign_in(self.c, _enroll_admin(self.c, username), ADMIN).status_code == 200
        self.csrf = self.c.get("/api/auth/me").json()["csrf"]

    def post(self, path="", body=None, status=200):
        r = self.c.post(S + path, json=body or {}, headers={"X-CSRF-Token": self.csrf})
        assert r.status_code == status, r.text
        return r.json()

    def get(self, path=""):
        return self.c.get(S + path).json()


@pytest.fixture
def erik(app):
    return Admin(app, "adm-erik")


@pytest.fixture
def karin(app):
    return Admin(app, "adm-karin")


@pytest.fixture
def west(app, erik):
    """A new site with one door, and somebody who may open it."""
    r = app.state.repo
    adm = r.account_by_username("adm-erik")
    r.add_site(adm, "Site West", "WST")
    r.doors.append({"id": 77, "name": "West entrance", "kind": "door", "zone": "Office", "place": "Site West", "min_factors": 1, "max_offline_hours": 24, "status": "online"})
    anna = r.account_by_username("anna").person_id
    r.rights.append(type(r.rights[0])(r.next_id(), anna, "Office", "Site West", site_link.now() + timedelta(days=30)))
    return "Site West"


def start(erik, site="Site West", node="west-1"):
    return erik.post(body={"site": site, "node": node})


def number_on(screen: str) -> str:
    return screen.split("The number of this server:")[1].split()[0]


def site_row(app, name="Site West"):
    return next(s for s in app.state.repo.sites if s["name"] == name)


def test_the_whole_way_with_the_pretend_server(app, west, erik, karin):
    a = start(erik)
    assert a["state"] == "waiting" and "--root " + app.state.repo.packages.root_hash in a["command"] and a["code"] not in a["command"]
    screen = erik.post(f"/{a['id']}/pretend", {"code": a["code"].lower().replace("-", " ")})["screen"]
    now_ = erik.get(f"/{a['id']}")
    assert now_["state"] == "checked" and {c["status"] for c in now_["checks"]} == {"pass", "warn"}      # http in the test
    number = number_on(screen)
    assert number not in json.dumps(now_)                                       # SISAL never shows it
    erik.post(f"/{a['id']}/confirm", {"number": "AAAA-BBBB-CCCC-DDDD"}, 400)
    karin.post(f"/{a['id']}/confirm", {"number": number}, 403)                   # only the one who started
    karin.post(f"/{a['id']}/approve", status=400)                                # not before the number
    erik.post(f"/{a['id']}/confirm", {"number": number.lower()})
    erik.post(f"/{a['id']}/approve", status=403)                                 # nobody approves alone
    sync_all(app.state.pretend)
    assert site_row(app)["node"] is None                                         # nothing before the approval
    assert karin.post(f"/{a['id']}/approve")["state"] == "approved"
    sync_all(app.state.pretend)
    done = erik.get(f"/{a['id']}")
    assert done["state"] == "attached" and done["first"]["rights"] >= 1 and done["first"]["cards"] >= 1 and done["first"]["doors"] == 1
    row = next(s for s in erik.c.get("/api/settings").json()["sites"] if s["name"] == west)
    assert (row["status"], row["node"], row["pending"]) == ("online", "west-1", 0)
    assert "public_key" not in row and "held" not in row
    assert app.state.repo.seclog.verify()["ok"]
    assert [e["what"] for e in app.state.repo.audit if "site server" in e["what"]][-1] == "site server attached"


def attach(app, west, erik, karin):
    """A pretend server that is attached. Returns it."""
    a = start(erik)
    screen = erik.post(f"/{a['id']}/pretend", {"code": a["code"]})["screen"]
    erik.post(f"/{a['id']}/confirm", {"number": number_on(screen)})
    karin.post(f"/{a['id']}/approve")
    p = app.state.pretend[a["id"]]
    p.sync()
    return p


def test_a_block_and_an_ended_card_reach_the_site(app, west, erik, karin):
    r, p = app.state.repo, attach(app, west, erik, karin)
    anna = r.people[r.account_by_username("anna").person_id]
    assert any(anna.ref in x for x in p.rows)
    anna.blocked = True
    assert r.server_view(site_row(app))["pending"] > 0
    p.sync()
    assert not any(anna.ref in x for x in p.rows) and r.server_view(site_row(app))["pending"] == 0
    assert site_row(app)["held"] == p.rows and site_row(app)["confirmed"] == site_row(app)["version"] == 2


def test_who_may_start(app, west, erik):
    maja = Admin(app, "adm-maja")                                               # Site South only
    maja.post(body={"site": "Site South", "node": "south-2"}, status=403)
    assert maja.c.get(S).status_code == 403
    for body in ({"site": "Site North", "node": "north-2"}, {"site": west, "node": "north-1"}, {"site": west, "node": "central-1"}, {"site": west, "node": "a b"}):
        erik.post(body=body, status=400)
    erik.post(body={"site": "Nowhere", "node": "x-1"}, status=404)
    start(erik)
    erik.post(body={"site": west, "node": "west-2"}, status=400)                 # one at a time


def test_starting_and_approving_need_a_fresh_passkey(app, west, erik, monkeypatch):
    monkeypatch.setattr("sisal_web.sessions.Session.fresh", lambda self, *a: False)
    erik.post(body={"site": west, "node": "west-1"}, status=403)
    erik.post("/1/approve", status=403)


def test_code_is_for_one_server_and_one_hour(app, west, erik):
    r = app.state.repo
    a = start(erik)
    with pytest.raises(LinkRefused, match="wrong"):
        PretendSite(r, "west-1").attach("AAAABBBBCCCCDDDD")
    with pytest.raises(LinkRefused, match="for the server west-1"):
        PretendSite(r, "west-9").attach(a["code"])
    first = PretendSite(r, "west-1")
    first.attach(a["code"])
    first.attach(a["code"])                                                      # the same server may try again
    with pytest.raises(LinkRefused, match="Another server"):
        PretendSite(r, "west-1").attach(a["code"])
    seen = erik.get(f"/{a['id']}")
    assert seen["state"] == "failed" and next(c for c in seen["checks"] if c["id"] == "once")["status"] == "fail"
    first.attach(a["code"])                                                      # nobody knows which is the right one: start again
    assert erik.get(f"/{a['id']}")["state"] == "failed"
    erik.post(f"/{a['id']}/drop")
    b = start(erik)
    r.site_attach[-1]["until"] = site_link.now()
    with pytest.raises(LinkRefused, match="time is up"):
        PretendSite(r, "west-1").attach(b["code"])


@pytest.mark.parametrize("bad, check", [
    ({"postgres": 120005}, "postgres"), ({"site": "x"}, "database"), ({"broken": 3}, "database"), ({"version": 5}, "package"), ({"rights": 1}, "package"),
    ({"forged": "accepted"}, "forged"), ({"doors": ["not_genuine", "allow"]}, "doors"), ({"key_mode": "644"}, "file"), ({"postgres": "x", "doors": None}, "postgres")])
def test_a_failed_check_stops_it(app, west, erik, bad, check):
    r = app.state.repo
    a = start(erik)
    p = PretendSite(r, "west-1")
    report = r.site_facts
    r.site_facts = lambda m, s: report(**dict(zip(("message", "signature"), seal(p.key, "report", {**json.loads(m), **bad}).values())))
    p.attach(a["code"])
    seen = erik.get(f"/{a['id']}")
    assert seen["state"] == "failed" and check in [c["id"] for c in seen["checks"] if c["status"] == "fail"]
    erik.post(f"/{a['id']}/confirm", {"number": site_link.server_number(p.public)}, 400)
    r.site_facts = report
    p.version = 0
    p.attach(a["code"])                                                          # put right, and run again
    assert erik.get(f"/{a['id']}")["state"] == "checked"


def test_a_wrong_clock_is_noticed(app, west, erik, monkeypatch):
    a = start(erik)
    p = PretendSite(app.state.repo, "west-1")
    real = seal
    monkeypatch.setattr("sisal_web.site_pretend.seal", lambda k, w, m: _late(real, k, w, m))
    p.attach(a["code"])
    c = next(c for c in erik.get(f"/{a['id']}")["checks"] if c["id"] == "clock")
    assert c["status"] == "fail" and "slow" in c["detail"]


def _late(real, key, what, message):
    """A message from a server whose clock is 100 seconds slow."""
    before = site_link.now
    site_link.now = lambda: before() - timedelta(seconds=100)
    try:
        return real(key, what, message)
    finally:
        site_link.now = before


def test_messages_cannot_be_forged_or_used_again(app, west, erik, karin):
    r, p = app.state.repo, attach(app, west, erik, karin)
    m = seal(p.key, "package", {"node": "west-1", "since": 0, "term": 1})
    machine = client(app, ADMIN)
    assert machine.post("/api/site/v1/package", json=m).status_code == 200
    assert machine.post("/api/site/v1/package", json=m).status_code == 401        # a copy
    m = seal(p.key, "package", {"node": "west-1"})
    assert machine.post("/api/site/v1/synced", json=m).status_code == 401         # for another address
    m["message"] = m["message"].replace("west-1", "north-1")
    assert machine.post("/api/site/v1/package", json=m).status_code == 401        # a sample row without a key
    other = PretendSite(r, "west-1")
    assert machine.post("/api/site/v1/package", json=seal(other.key, "package", {"node": "west-1"})).status_code == 401
    old = json.loads(seal(p.key, "state", {"node": "west-1"})["message"]) | {"at": time.time() - 400}
    text = json.dumps(old)
    sig = p.key.sign(site_link.MESSAGE + b"state\0" + text.encode(), site_link.ec.ECDSA(site_link.hashes.SHA256()))
    assert machine.post("/api/site/v1/state", json={"message": text, "signature": base64.b64encode(sig).decode()}).status_code == 401


def test_machine_address_is_only_on_the_admin_host_and_limited(app, pub, west, erik):
    p = PretendSite(app.state.repo, "west-1")
    m = {**seal(p.key, "hello", {"node": "west-1", "code": "AAAABBBBCCCCDDDD"}), "public": base64.b64encode(p.public).decode()}
    assert pub.post("/api/site/v1/hello", json=m).status_code == 404
    machine = client(app, ADMIN)
    assert machine.post("/api/site/v1/hello", json={**m, "message": "x" * 70_000}).status_code == 413
    codes = [machine.post("/api/site/v1/hello", json=m).status_code for _ in range(32)]
    assert codes[0] == 401 and codes[-1] == 429


def test_a_shortened_site_log_raises_the_alarm(app, west, erik, karin):
    p = attach(app, west, erik, karin)
    good = p._report
    p._report = lambda: {**good(), "seq": 1}
    with pytest.raises(ValueError, match="shortened"):
        p.sync()
    assert any(e["what"] == "the log of a site has been changed" for e in app.state.repo.audit)


def test_stopping_lets_the_server_go(app, west, erik, karin):
    a = start(erik)
    screen = erik.post(f"/{a['id']}/pretend", {"code": a["code"]})["screen"]
    erik.post(f"/{a['id']}/confirm", {"number": number_on(screen)})
    karin.post(f"/{a['id']}/approve")
    p = app.state.pretend[a["id"]]
    erik.post(f"/{a['id']}/drop")
    assert site_row(app)["node"] is None and west in erik.get()["free_sites"]
    with pytest.raises(LinkRefused):
        p._send("package", app.state.repo.site_package, {"since": 0, "term": 1})


def test_a_restore_keeps_the_servers(app, west, erik, karin):
    """An older backup knows nothing of the server. It must neither cut it off nor bring back one that was let go."""
    from sisal_web.backup_state import dump, parse
    r = app.state.repo
    before = {scope: dump(r, scope) for scope in ("settings", "full")}
    attach(app, west, erik, karin)
    for scope, content in before.items():
        new, _ = plan(r, parse(content), False)
        assert next(s for s in new["sites"] if s["name"] == west)["public_key"] == site_row(app)["public_key"], scope
    parse(dump(r, "full"))


def test_signer_from_files_must_fit(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    monkeypatch.setenv("SISAL_KEY_PASS", "a long test passphrase")
    if not (TOOLS / "sisal_keys.py").exists():
        pytest.skip("tools/ is not in the test image")
    import sisal_keys
    for ca in ("ca", "ca2"):
        sisal_keys.init_ca(str(tmp_path / ca))
    base = sisal_keys.issue(str(tmp_path / "ca"), "package-signing", "central-1", str(tmp_path / "out"))
    word, root = b"a long test passphrase", str(tmp_path / "ca" / "root.crt")
    s = PackageSigner.from_files("central-1", base, root, word)
    assert json.loads(sisal_keys.verify_package(s.root, "central-1", json.dumps(s.sign({"node": "central-1"})).encode())) == {"node": "central-1"}
    with pytest.raises(ValueError, match="another server"):
        PackageSigner.from_files("central-2", base, root, word)
    with pytest.raises(ValueError, match="not issued"):
        PackageSigner.from_files("central-1", base, str(tmp_path / "ca2" / "root.crt"), word)


# ------------------------------------------------------------------ the real program
@pytest.fixture
def real(app, tmp_path, monkeypatch):
    """tools/sisal_site.py with an empty database, calling the demo directly instead of over the network."""
    if not PG or not TOOLS.exists():
        pytest.skip("SISAL_TEST_PG is not set")
    import psycopg
    monkeypatch.syspath_prepend(str(TOOLS))
    import sisal_site
    name = "sisal_test_attach"
    with psycopg.connect(f"{PG} dbname=postgres", autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {name}")
    http = client(app, ADMIN)

    class Direct(sisal_site.Site):
        def call(self, what, message, **more):
            text = json.dumps({**message, "node": self.s["node"], "at": time.time(), "nonce": os.urandom(8).hex()})
            sig = self.key.sign(sisal_site.MESSAGE + what.encode() + b"\0" + text.encode(), sisal_site.ec.ECDSA(sisal_site.hashes.SHA256()))
            r = http.post(f"/api/site/v1/{what}", json={"message": text, "signature": base64.b64encode(sig).decode(), **more})
            if r.status_code != 200:
                raise sisal_site.Refused(r.json()["detail"])
            return r.json()
    yield sisal_site, Direct(str(tmp_path / "site"), {"central": "http://admin.localhost", "node": "west-1", "db": f"{PG} dbname={name}"})
    with psycopg.connect(f"{PG} dbname=postgres", autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    sys.modules.pop("sisal_site", None)


def test_the_real_program_attaches_and_the_doors_obey(app, west, erik, karin, real):
    module, site = real
    r, a = app.state.repo, start(erik)
    with pytest.raises(module.Stopped, match="root certificate"):
        site.attach(a["code"], "0" * 64)
    got = site.attach(a["code"], app.state.repo.packages.root_hash)
    assert got["state"] == "checked", got
    with site.connect() as con:
        with pytest.raises(module.Refused, match="not been approved"):
            site.sync(con)
        assert con.execute("SELECT count(*) FROM local_right").fetchone()[0] == 0
        erik.post(f"/{a['id']}/confirm", {"number": module.number(site.public)})
        karin.post(f"/{a['id']}/approve")
        site.sync(con)
        assert erik.get(f"/{a['id']}")["state"] == "attached"
        anna = r.people[r.account_by_username("anna").person_id]
        card = next(c for c in r.cards if c.person_id == anna.id and c.status == "active" and c.kind == "id")
        door = lambda: con.execute("SELECT check_card(%s,%s)", (r._ref("door", 77), card.credential_ref)).fetchone()[0]
        assert door() == "allow"
        site.sync(con)                                                           # nothing new, and the log has grown
        anna.blocked = True
        site.sync(con)
        assert door() == "card_not_valid"
        assert con.execute("SELECT last_ok IS NOT NULL AND last_error IS NULL FROM site_link").fetchone()[0]
        con.execute("DELETE FROM local_right")                                   # what the site has no longer fits: everything is sent again
        site.sync(con)
        # A package that was changed on the way never reaches the database
        signed = site.call("package", {"since": 0, "term": 1})
        with pytest.raises(module.sisal_keys.KeyError_):
            site.verified({**signed, "package": base64.b64encode(base64.b64decode(signed["package"]).replace(b'"full": true', b'"full": 1111')).decode()})


# ------------------------------------------------------------------ the set-up script
def test_the_script_is_filled_in_and_holds_no_secret(app, west, erik):
    a = start(erik)
    r = erik.c.get(f"{S}/{a['id']}/script")
    assert r.status_code == 200 and "sisal-site-west-1.sh" in r.headers["content-disposition"]
    text = r.text
    assert a["code"] not in text and a["code"].replace("-", "") not in text
    assert "NODE=west-1\n" in text and "SITE='Site West'\n" in text and "CENTRAL=https://admin.localhost\n" in text and app.state.repo.packages.root_hash in text
    assert not __import__("re").search(r"^[^#]*@[A-Z_]+@", text.split("SISAL_END_OF_FILE")[0], __import__("re").M)
    import hashlib
    assert a["script"] == {"name": "sisal-site-west-1.sh", "sha256": hashlib.sha256(r.content).hexdigest()}
    erik.post(f"/{a['id']}/drop")
    assert erik.c.get(f"{S}/{a['id']}/script").status_code == 404
    assert client(app, ADMIN).get(f"{S}/{a['id']}/script").status_code == 401


def test_a_name_cannot_become_a_command(tmp_path):
    import subprocess
    from sisal_web import site_script
    text = site_script.build("Bo's $(touch x) & `id`\nrm", "west-1", "https://a.example", "ab" * 32)
    assert "\nrm" not in text.split("umask")[0]                                  # the name stays on its line in the comment
    f = tmp_path / "s.sh"
    f.write_text("SITE=" + text.split("\nSITE=")[1].split("\nCENTRAL=")[0] + '\nprintf %s "$SITE"')
    assert subprocess.run(["bash", str(f)], cwd=tmp_path, capture_output=True, text=True).stdout == "Bo's $(touch x) & `id`\nrm" and not (tmp_path / "x").exists()
    f.write_text(text)
    assert subprocess.run(["bash", "-n", str(f)]).returncode == 0


def test_the_script_has_every_file_the_program_needs():
    """Also a script for the site database that is added later."""
    import re
    from sisal_web import site_script
    program = site_script.content("sisal_site.py")
    assert set(re.findall(r'"(\w+\.sql)"', program)) <= set(site_script.FILES)
