"""Backups: the file format, what is saved, the two admins, restore, and starting a new server from a backup."""
import io
import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from conftest import ADMIN, client, sign_in
from test_security import _enroll_admin, _passkey_sign_in

from sisal_web import backup_file, backup_state, backups
from sisal_web.backup_file import BackupError, contents, new_recovery_key, read_recovery_key, seal_key, verify, Writer
from sisal_web.config import Settings
from sisal_web.main import create_app
from sisal_web.repo import DemoRepo
from sisal_web.seed import DEMO_ENROL

B = "/api/settings/backup"


# ------------------------------------------------------------------ the file
def make(content: bytes, text: str, **header) -> bytes:
    f = io.BytesIO()
    w = Writer(f, seal_key(text), {"id": "1", **header})
    w.write(content)
    w.finish()
    return f.getvalue()


def test_recovery_key_forgives_look_alikes_but_not_mistakes():
    k = new_recovery_key()
    assert re.fullmatch(r"([0-9A-HJKMNP-TV-Z]{4}-){13}[0-9A-HJKMNP-TV-Z]{4}", k)
    assert read_recovery_key(k.lower().replace("-", " ").replace("0", "o").replace("1", "l")) == read_recovery_key(k)
    with pytest.raises(BackupError, match="mistyped"):
        read_recovery_key(("2" if k[0] != "2" else "3") + k[1:])
    with pytest.raises(BackupError, match="14 groups"):
        read_recovery_key(k[:-1])


@pytest.mark.parametrize("size", [0, 1, backup_file.PIECE, 3 * backup_file.PIECE + 17])
def test_file_round_trip(size):
    import os
    k, data = new_recovery_key(), os.urandom(size)
    assert b"".join(contents(io.BytesIO(make(data, k)), k)) == data


def test_file_says_nothing_and_needs_the_right_key():
    k = new_recovery_key()
    raw = make(b"Anna Lindqvist" * 100, k)
    assert b"Anna" not in raw
    with pytest.raises(BackupError, match="another recovery key"):
        list(contents(io.BytesIO(raw), new_recovery_key()))
    assert read_recovery_key(k) not in b"".join([seal_key(k).public, seal_key(k).signer])


def test_any_change_to_the_file_is_noticed():
    k = new_recovery_key()
    raw = make(b"x" * 1000, k)
    for i in {*range(0, len(raw), 97), 8, 12, len(raw) - 70, len(raw) - 1}:
        bad = bytearray(raw)
        bad[i] ^= 1
        with pytest.raises(BackupError):
            list(contents(io.BytesIO(bytes(bad)), k))
    for cut in (raw[:-1], raw[:-65], raw[:20], b"", raw + b"\0"):
        with pytest.raises(BackupError):
            list(contents(io.BytesIO(cut), k))


def test_somebody_with_the_public_key_cannot_forge_a_backup():
    """The public half can seal a file, but the signature is missing."""
    import os
    k = new_recovery_key()
    forged = backup_file.SealKey(seal_key(k).public, os.urandom(32))
    f = io.BytesIO()
    w = Writer(f, forged, {"id": "1"})
    w.write(b"{}")
    w.finish()
    raw = f.getvalue().replace(forged.key_id.encode(), seal_key(k).key_id.encode())
    with pytest.raises(BackupError, match="not made with this key"):
        list(contents(io.BytesIO(raw), k))
    with pytest.raises(BackupError):
        verify(io.BytesIO(raw), seal_key(k).verifier)


# ------------------------------------------------------------------ what is saved
def test_every_attribute_of_the_repo_is_placed(app):
    """A new kind of data must be put in one of the groups in backup_state.py."""
    groups = [backup_state.SETTINGS, backup_state.ACCOUNTS, backup_state.DATA, backup_state.HISTORY, backup_state.OWN, backup_state.NOT_SAVED]
    names = {k for k in vars(app.state.repo) if not k.startswith("_")}
    assert set().union(*groups) == names and sum(map(len, groups)) == len(names)


def test_full_backup_comes_back_exactly(app):
    r = app.state.repo
    r.log("system", "something")
    state = backup_state.parse(backup_state.dump(r, "full"))
    from sisal_web.crypto import KeyRing
    fresh = DemoRepo(KeyRing.for_demo())
    backup_state.load(fresh, state)
    assert backup_state.saved(fresh, "full") == backup_state.saved(r, "full")
    assert fresh.seclog.verify()["ok"] and fresh.seclog.all() == r.seclog.all()
    assert fresh.name(next(iter(fresh.people))) == "Anna Lindqvist" and fresh.next_id() > max(r.people)


def test_unknown_type_stops_the_backup():
    with pytest.raises(TypeError):
        backup_state.encode({"x": object()})


def test_settings_backup_has_only_settings_and_accounts_that_are_not_federated(app):
    r = app.state.repo
    omar = r.account_by_username("omar")
    omar.provider = 1                                   # as if he signed in through Entra ID
    assert r.links_of(r.account_by_username("anna").person_id)      # Anna is linked to AD, but signs in with SISAL
    d = backup_state.parse(backup_state.dump(r, "settings"))
    assert d["log"] is None and not {"cards", "photos", "visits", "events", "sensitive_reads"} & set(d["data"])
    names = {a.username for a in d["data"]["accounts"].values()}
    assert {"anna", "partner", "adm-erik", "adm-karin"} <= names and "omar" not in names
    assert set(d["data"]["people"]) == {a.person_id for a in d["data"]["accounts"].values()}


# ------------------------------------------------------------------ when
def test_schedule_follows_local_time_through_the_change_to_summer_time():
    plan = {"every": "day", "at": "02:30", "weekday": 6}
    t = datetime(2027, 3, 27, 12, tzinfo=timezone.utc)
    found = []
    for _ in range(3):
        t = backups.next_slot(plan, t)
        found.append(t)
        assert backups.last_slot(plan, t) == t and backups.last_slot(plan, t + timedelta(hours=1)) == t
    assert [x.day for x in found] == [28, 29, 30] and found[2].hour == 0            # 02:30 is 00:30 UTC in summer
    six = {"every": "6h", "at": "20:00", "weekday": 0}
    assert backups.next_slot(six, datetime(2027, 1, 5, 2, tzinfo=timezone.utc)) == datetime(2027, 1, 5, 7, tzinfo=timezone.utc)
    week = {"every": "week", "at": "01:00", "weekday": 0}
    assert backups.next_slot(week, datetime(2027, 1, 5, tzinfo=timezone.utc)) == datetime(2027, 1, 11, tzinfo=timezone.utc)


# ------------------------------------------------------------------ in the admin
class Admin:
    """A signed-in admin with short ways to call the backup pages."""

    def __init__(self, app, name):
        self.c, self.name = client(app, ADMIN), name
        self.key = _enroll_admin(self.c, name)
        self.sign_in()

    def sign_in(self):
        _passkey_sign_in(self.c, self.key, ADMIN)
        self.h = {"X-CSRF-Token": self.c.get("/api/auth/me").json()["csrf"]}

    def post(self, path, status=200, **body):
        r = self.c.post(B + path, json=body, headers=self.h)
        assert r.status_code == status, r.text
        return r.json()

    def get(self):
        r = self.c.get(B)
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def folder(app, tmp_path):
    d = tmp_path / "backup"
    d.mkdir(mode=0o700)
    app.state.repo.backup_dir = d
    return d


@pytest.fixture
def erik(app, folder):
    return Admin(app, "adm-erik")


@pytest.fixture
def karin(app, folder):
    return Admin(app, "adm-karin")


@pytest.fixture
def key(erik, karin):
    """A recovery key in use, made by Erik and approved by Karin."""
    k = erik.post("/key")
    erik.post("/key/confirm", recovery_key=k["recovery_key"])
    karin.post("/key/approve", key_id=k["key_id"])
    return k["recovery_key"]


def restore(asker, other, key, file, status=200, **more):
    q = asker.post("/restore", file=file, reason="Data was lost by mistake", **more)
    return other.post(f"/restore/{q['id']}/run", status, recovery_key=key)


def test_recovery_key_takes_two_admins(app, erik, karin):
    assert erik.get()["key"] is None
    erik.post("/run", 400, scope="full")
    k = erik.post("/key")
    karin.post("/key/approve", 400, key_id=k["key_id"])                             # not saved yet
    karin.post("/key/confirm", 403, recovery_key=k["recovery_key"])
    erik.post("/key/confirm", 400, recovery_key=new_recovery_key())
    erik.post("/key/confirm", recovery_key=k["recovery_key"])
    erik.post("/key/approve", 403, key_id=k["key_id"])                              # not alone
    karin.post("/key/approve", 400, key_id="0" * 16)
    karin.post("/key/approve", key_id=k["key_id"])
    d = karin.get()
    assert d["key"]["key_id"] == k["key_id"] and d["plans"]["full"]["on"] and d["plans"]["settings"]["on"]
    everything = json.dumps([str(vars(app.state.repo)), app.state.repo.seclog.export(), d])
    assert k["recovery_key"] not in everything and k["recovery_key"].replace("-", "") not in everything


def test_only_setup_admins_of_every_site(app, folder):
    for name in ("adm-lisa", "adm-maja", "adm-sara"):
        a = Admin(app, name)
        assert a.c.get(B).status_code == 403
        a.post("/key", 403)
        a.post("/run", 403, scope="full")
    assert client(app, "https://localhost").get(B).status_code == 404


def test_restore_and_key_need_a_fresh_passkey(app, erik, karin, key):
    f = erik.post("/run", scope="full")["id"]
    for s in app.state.sessions._s.values():
        s.verified_at -= timedelta(minutes=6)
    erik.post("/key", 403)
    erik.post("/restore", 403, file=f, reason="Data was lost by mistake")


def test_backup_file_download_and_test(app, erik, key, folder):
    x = erik.post("/run", scope="full")
    assert x["problem"] is None and x["kind"] == "manual"
    erik.post("/run", 400, scope="full")                                            # not again within a minute
    p = folder / x["name"]
    assert p.stat().st_mode & 0o777 == 0o600 and b"Anna" not in p.read_bytes()
    r = erik.c.get(f"{B}/files/{x['id']}")
    assert r.content == p.read_bytes() and x["name"] in r.headers["content-disposition"]
    before = len(app.state.repo.cards)
    t = erik.post("/test", file=x["id"], recovery_key=key)
    assert t["cards"] == before == len(app.state.repo.cards) and t["cards_gone"] == 0
    erik.post("/test", 400, file=x["id"], recovery_key=new_recovery_key())


def test_damaged_foreign_and_linked_files_cannot_be_used(erik, key, folder):
    x = erik.post("/run", scope="full")
    p = folder / x["name"]
    raw = bytearray(p.read_bytes())
    raw[len(raw) // 2] ^= 1
    p.write_bytes(raw)
    other = folder / "sisal-full-20260101T000000Z-00112233445566aa.sisalbackup"
    other.write_bytes(make(b"{}", new_recovery_key()))
    (folder / "sisal-full-20260101T000000Z-00112233445566bb.sisalbackup").symlink_to("/etc/passwd")
    (folder / "something.txt").write_text("not ours")
    files = erik.get()["files"]
    assert len(files) == 2 and all(f["problem"] for f in files)
    for f in files:
        assert erik.c.get(f"{B}/files/{f['id']}").status_code == 404
        erik.post("/restore", 404, file=f["id"], reason="Data was lost by mistake")


def test_restore_takes_two_admins_and_can_be_undone(app, erik, karin, key):
    r = app.state.repo
    f = erik.post("/run", scope="full")["id"]
    n = len(r.cards)
    r.cards, r.rights = r.cards[:2], []                                            # a mistake
    q = erik.post("/restore", file=f, reason="Data was lost by mistake")
    erik.post(f"/restore/{q['id']}/run", 403, recovery_key=key)                     # not alone
    karin.post(f"/restore/{q['id']}/run", 400, recovery_key=new_recovery_key())
    assert len(r.cards) == 2
    log = len(r.audit)
    s = karin.post(f"/restore/{q['id']}/run", recovery_key=key)
    assert len(r.cards) == n == s["cards"] and r.rights
    assert len(r.audit) > log and r.seclog.verify()["ok"] and r.audit[-1]["what"] == "backup restored"
    assert erik.c.get(B).status_code == 401                                         # everybody is signed out
    karin.sign_in()
    d = karin.get()
    assert d["restore"] is None and d["key"] and [x["kind"] for x in d["files"]].count("before_restore") == 1
    karin.post(f"/restore/{q['id']}/run", 404, recovery_key=key)


def test_failed_safety_backup_stops_the_restore(app, erik, karin, key, monkeypatch):
    f = erik.post("/run", scope="full")["id"]
    app.state.repo.cards = []
    monkeypatch.setattr(backups, "write_file", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    assert "No space" in restore(erik, karin, key, f, 400)["detail"]
    assert app.state.repo.cards == []


def test_what_was_stopped_stays_stopped(app, erik, karin, key):
    r = app.state.repo
    anna, omar, jonas = (next(p for p in r.people.values() if r.name(p.id).startswith(n)) for n in ("Anna", "Omar", "Jonas"))
    f = erik.post("/run", scope="full")["id"]
    lost = next(c for c in r.cards if c.person_id == anna.id and c.status == "active")
    r.stop_card(lost.id, r.account_by_username("adm-erik"), "stolen")
    r.set_block(omar.id, True, r.account_by_username("adm-erik"), "left the company")
    r.set_block(jonas.id, True, r.account_by_username("adm-erik"), "left the site", "Site South")
    client_ = r.verify_clients[0]
    client_.revoked_at = backups.now()
    guest = next(v for v in r.visits if v.arrived_at)
    guest.ended_at, guest.keep_days = backups.now() - timedelta(days=40), 30
    assert r.delete_old_guests() == 1
    s = restore(erik, karin, key, f)
    assert s["kept_stopped"] == 4 and s["guests_left_out"] == 1
    assert next(c for c in r.cards if c.card_no == lost.card_no).end_reason == "stolen" and r.scan(lost.qr_ref)["active"] is False
    assert r.people[omar.id].blocked and r.people[jonas.id].blocked_sites == ["Site South"]
    assert r.verify_clients[0].revoked_at and guest.person_id not in r.people
    assert not any(c.person_id == guest.person_id for c in r.cards)


@pytest.mark.parametrize("too", [False, True])
@pytest.mark.parametrize("scope", ["full", "settings"])
def test_accounts_only_go_back_when_both_admins_choose_it(app, erik, karin, key, scope, too):
    r = app.state.repo
    lisa = r.account_by_username("adm-lisa")
    Admin(app, "adm-lisa")
    stolen = lisa.passkeys[0].credential_id
    f = erik.post("/run", scope=scope)["id"]
    lisa.passkeys, lisa.status = [], "closed"
    person = r.add_person("Nils New", None, "employee", "Site North")
    r.give_admin_right(r.account_by_username("adm-erik"), "admin", True, None, 30, "adm-nils2", person.id)
    s = restore(erik, karin, key, f, accounts_too=too)
    a = r.account_by_username("adm-lisa")
    assert (a.status, len(a.passkeys)) == (("active", 1) if too else ("closed", 0)) and bool(r.account_by_credential(stolen)) is too
    new = r.account_by_username("adm-nils2")                                        # made since: stays, with its person and right
    assert r.name(new.person_id) == "Nils New" and any(g["account"] == "adm-nils2" for g in r.admin_rights) and s["accounts_since"] == 1


def test_settings_restore_leaves_people_and_cards_alone(app, erik, karin, key):
    r = app.state.repo
    f = erik.post("/run", scope="settings")["id"]
    admin = r.account_by_username("adm-erik")
    cards, people = list(r.cards), dict(r.people)
    r.policy = {**r.policy, "guest_max_days": 3}
    r.doors, r.card_text = [], {}
    r.add_site(admin, "Site West", "WST")
    omar = r.account_by_username("omar")
    del r.accounts[omar.id]
    s = restore(erik, karin, key, f)
    assert s["cards"] is None and s["accounts_back"] == 1 and r.account_by_username("omar")
    assert r.policy["guest_max_days"] == 30 and len(r.doors) == 5 and r.card_text["company"] == "COMPANY"
    assert r.cards == cards and r.people == people and "Site West" in r.site_names()


def test_second_approver_and_log_time_are_not_loosened(app, erik, karin, key):
    r = app.state.repo
    r.policy["second_approver_cards"], r.policy["log_retention_months"] = False, 6
    f = erik.post("/run", scope="settings")["id"]
    r.policy["second_approver_cards"], r.policy["log_retention_months"] = True, 24
    restore(erik, karin, key, f)
    assert r.policy["second_approver_cards"] and r.seclog.hold(6)["months"] == 24


def test_schedule_runs_catches_up_and_deletes(app, erik, key, folder, monkeypatch):
    r = app.state.repo
    start = datetime(2027, 1, 4, 12, tzinfo=timezone.utc)
    clock = [start]
    monkeypatch.setattr(backups, "now", lambda: clock[0])
    for p in r.backup["plans"].values():
        p.update(since=start, keep_days=7)
    assert r.backups_due() == []
    clock[0] = start + timedelta(hours=14)                                          # 03:00 local time, after both
    assert r.backups_due() == ["full", "settings"]
    for scope in r.backups_due():
        r.make_backup(scope)
    assert r.backups_due() == [] and not r.backup_late("full")
    clock[0] = start + timedelta(days=3)                                            # the server was off: once, not three times
    assert r.backup_late("full") and r.backups_due() == ["full", "settings"]
    r.make_backup("full")
    assert r.backups_due() == ["settings"]
    clock[0] = start + timedelta(days=60)
    r.set_backup_plan(r.account_by_username("adm-erik"), "full", {**r.backup["plans"]["full"], "keep_days": 365})
    assert r.delete_old_backups() == 1                                              # the newest of each kind is never deleted
    assert sorted(x["scope"] for x in r.backup_files()) == ["full", "settings"]


def test_failure_shows_and_is_tried_again_later(app, erik, key, monkeypatch):
    r = app.state.repo
    for p in r.backup["plans"].values():
        p["since"] = backups.now() - timedelta(days=9)
    with monkeypatch.context() as m:
        m.setattr(backups, "write_file", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
        with pytest.raises(ValueError):
            r.make_backup("full")
    assert erik.get()["plans"]["full"]["error"]["error"] == "No space left on device"
    assert any(e["what"] == "backup failed" and e["result"] == "failed" for e in r.audit)
    checks = {x["id"]: x["status"] for x in erik.c.get("/api/settings/install-check").json()["checks"]}
    assert checks["backup-full"] == "fail" and checks["backup-key"] == "pass"
    assert r.backups_due() == ["settings"]
    r.backup_errors["full"]["at"] -= timedelta(hours=2)
    assert r.backups_due() == ["full", "settings"]


def test_old_files_still_work_after_a_new_key(app, erik, karin, key):
    f = erik.post("/run", scope="full")["id"]
    k = karin.post("/key")
    karin.post("/key/confirm", recovery_key=k["recovery_key"])
    erik.post("/key/approve", key_id=k["key_id"])
    assert erik.post("/test", file=f, recovery_key=key)["cards"]
    assert erik.post("/run", scope="settings")["key_id"] == k["key_id"]


@pytest.mark.parametrize("scope", ["full", "settings"])
def test_new_server_starts_from_a_backup(app, pub, erik, karin, key, folder, tmp_path, scope):
    x = erik.post("/run", scope=scope)
    (tmp_path / "key").write_text(key + "\n")
    s = Settings(backup_dir=str(folder), restore_file=str(folder / x["name"]), restore_key_file=str(tmp_path / "key"))
    fresh = create_app(s)
    r = fresh.state.repo
    assert bool(r.cards) is (scope == "full") and r.seclog.verify()["ok"]
    assert r.backup["key"]["key_id"] == x["key_id"] and r.backup_files()[0]["problem"] is None
    sign_in(client(fresh, "https://localhost"), "anna")                             # password and app work as before
    c = client(fresh, ADMIN)
    _passkey_sign_in(c, erik.key, ADMIN)
    assert c.get(B).status_code == 200
    (tmp_path / "key").write_text(new_recovery_key())
    with pytest.raises(BackupError):
        create_app(s)


def test_backup_of_another_installation_is_refused(app, erik, karin, key, folder):
    other = create_app(Settings())
    state = backup_state.parse(backup_state.dump(other.state.repo, "full"))
    with pytest.raises(BackupError, match="another installation"):
        backup_state.plan(app.state.repo, state, False)


def test_restore_file_needs_its_key():
    with pytest.raises(RuntimeError):
        Settings(restore_file="/x").check()


def test_demo_admin_has_a_code():
    assert "adm-karin" in DEMO_ENROL
