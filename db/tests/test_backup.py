"""The schedule and the log of backups, and a real backup of the database that is put into an empty one."""
from __future__ import annotations

import shutil
import subprocess
import sys

import psycopg
import pytest

from conftest import ADMIN_A, DB, ISSUER_1, SITE_ADMIN, connect

sys.path.insert(0, str(DB.parent / "web"))
SET = "SELECT set_backup_policy(true, %s, '03:15', 6, %s)"


def test_only_admins_of_every_site_set_the_schedule(world, refused):
    world.admin(ADMIN_A, SET, "12h", 60)
    assert world.admin(ADMIN_A, "SELECT every, keep_days FROM backup_policy") == [("12h", 60)]
    for who in (SITE_ADMIN, ISSUER_1):
        with refused("Not allowed"):
            world.admin(who, SET, "day", 30)
        assert world.admin(who, "SELECT * FROM backup_policy") == []
    with refused("keep_days"):
        world.admin(ADMIN_A, SET, "day", 6)
    with refused("permission denied"):
        world.admin(ADMIN_A, "UPDATE backup_policy SET enabled = false")


def test_backups_are_logged_by_the_program_only(world, refused):
    log = "SELECT log_backup(%s,%s,%s,%s)"
    with refused("permission denied"):
        world.admin(ADMIN_A, log, "0" * 16, "A" * 16, 10, None)
    late = lambda: world.admin(ADMIN_A, "SELECT backup_late()")[0][0]
    assert not late()
    world.owner("UPDATE backup_policy SET since = now() - interval '3 days'")
    assert late()
    world.run("backup", 1, log, None, None, None, "disk full")
    assert late()
    world.run("backup", 1, log, "0" * 16, "A" * 16, 10, None)
    assert not late()
    assert world.owner("SELECT event, result FROM security_event ORDER BY seq DESC LIMIT 2") == [("backup made", "ok"), ("backup failed", "failed")]


@pytest.fixture
def program(world, tmp_path, monkeypatch):
    """The backup program with a key and a folder, signed in to the copy of the database without TLS."""
    server = world.central.info.server_version // 10000
    found = shutil.which("pg_dump") and int(subprocess.run(["pg_dump", "--version"], capture_output=True, text=True).stdout.split()[2].split(".")[0])
    if not found or found < server:
        pytest.skip(f"needs pg_dump {server} or later")
    from sisal_web import backup_db, db
    from sisal_web.config import Settings
    if not world.owner("SELECT 1 FROM pg_roles WHERE rolname = 'sisal_test_dump'"):
        world.owner("CREATE ROLE sisal_test_dump LOGIN IN ROLE app_backup")
    world.owner("ALTER ROLE sisal_test_dump BYPASSRLS")
    monkeypatch.setattr(db, "conninfo", lambda s, user: f"dbname={world.central.info.dbname} user=sisal_test_dump options='-c statement_timeout=5000'")
    (tmp_path / "files").mkdir(mode=0o700)
    backup_db.recovery_key = backup_db.new_key(str(tmp_path / "key"))
    return backup_db, Settings(backup_dir=str(tmp_path / "files"), backup_key_file=str(tmp_path / "key")), tmp_path / "files"


@pytest.fixture
def empty():
    """An empty database to restore into."""
    name = "sisal_test_restore"
    with connect("postgres") as con:
        con.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        con.execute(f"CREATE DATABASE {name} TEMPLATE template0")
        yield name
        con.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def test_backup_and_restore_of_the_database(world, program, empty):
    db, settings, folder = program
    card = world.card()
    assert db.run(settings, True) == "Nothing to do"
    world.owner("UPDATE backup_policy SET since = now() - interval '3 days'")
    assert "made" in db.run(settings, True) and db.run(settings, True) == "Nothing to do"
    file, = folder.iterdir()
    assert b"CREATE TABLE" not in file.read_bytes() and b"PGDMP" not in file.read_bytes()
    with pytest.raises(db.BackupError):
        db.restore(str(file), empty, db.backup_file.new_recovery_key())
    db.restore(str(file), empty, db.recovery_key)
    with connect(empty) as con:
        assert con.execute("SELECT status FROM issued_card WHERE id = %s", (card,)).fetchone() == ("active",)
        assert con.execute("SELECT verify_security_log()").fetchone() == (None,)
        for table in ("person", "change_history", "issued_card"):
            assert con.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == world.owner(f"SELECT count(*) FROM {table}")[0][0] > 0
        with pytest.raises(psycopg.Error, match="cannot be changed"):
            con.execute("UPDATE change_history SET changed_at = now()")
    with pytest.raises(db.BackupError, match="not empty"):
        db.restore(str(file), empty, db.recovery_key)


def test_login_that_cannot_read_every_row_gives_no_backup(world, program):
    """Without BYPASSRLS, pg_dump must stop and not leave rows out."""
    db, settings, folder = program
    world.owner("ALTER ROLE sisal_test_dump NOBYPASSRLS")
    with pytest.raises(db.BackupError, match="pg_dump failed"):
        db.run(settings, False)
    assert list(folder.iterdir()) == [] and world.owner("SELECT ok FROM backup_run") == [(False,)]
