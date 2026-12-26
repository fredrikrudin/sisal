"""Signed releases: who may register one, that they cannot be changed, and that an alarm reaches the security log."""
from __future__ import annotations

import json

from conftest import ADMIN_A, ISSUER_1, NORA, SITE_ADMIN

SIG = b"s" * 64
ADD = "SELECT add_release(%s,%s)"
SAVE = "SELECT save_release_check(%s,'1',3,%s)"


def body(version: str, created: str = "2026-12-01T00:00:00Z", kind: str = "sisal-release") -> bytes:
    return json.dumps({"kind": kind, "version": version, "created": created, "files": {"pages/index.html": "0" * 64}}).encode()


def test_only_the_owner_registers_a_release(world, refused):
    for act in (lambda: world.admin(ADMIN_A, ADD, body("1"), SIG), lambda: world.job(ADD, body("1"), SIG), lambda: world.run("web", NORA, ADD, body("1"), SIG),
                lambda: world.admin(ADMIN_A, "INSERT INTO app_release (version, made_at, body, signature) VALUES ('1',now(),'x',%s)", SIG)):
        with refused("permission denied"):
            act()
    world.owner(ADD, body("1"), SIG)
    assert bytes(world.job("SELECT body FROM app_release")[0][0]) == body("1")            # byte for byte, or the signature fails
    with refused("permission denied"):
        world.run("web", NORA, "SELECT * FROM app_release")


def test_releases_only_go_forward_and_stay(world, refused):
    world.owner(ADD, body("2", "2026-12-02T00:00:00Z"), SIG)
    with refused("newer release is already"):
        world.owner(ADD, body("1"), SIG)
    with refused("not a SISAL release"):
        world.owner(ADD, body("3", "2026-12-03T00:00:00Z", kind="x"), SIG)
    for sql in ("UPDATE app_release SET signature = signature", "DELETE FROM app_release", "TRUNCATE app_release"):
        with refused("cannot be changed or removed"):
            world.owner(sql)


def test_an_alarm_goes_to_the_security_log(world, refused):
    alarms = "SELECT detail FROM security_event WHERE event LIKE 'pages or code%' AND result = 'failed'"
    world.job(SAVE, "ok", "")
    assert world.owner(alarms) == []
    world.job(SAVE, "changed", "1 changed")
    assert world.owner(alarms) == [("changed: 1 changed",)]
    assert len(world.admin(ADMIN_A, "SELECT * FROM release_check")) == 2
    assert world.admin(ISSUER_1, "SELECT * FROM release_check") == [] == world.admin(SITE_ADMIN, "SELECT * FROM release_check")
    with refused("cannot be changed"):
        world.owner("UPDATE release_check SET status = 'ok'")
    with refused("before its time"):
        world.owner("DELETE FROM release_check")
    with refused("permission denied"):
        world.run("web", NORA, SAVE, "ok", "")
    assert world.job("SELECT delete_old_release_checks()") == [(0,)]
