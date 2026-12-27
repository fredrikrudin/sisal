"""Attaching a site server: the code, the checks, the number, the second admin and the first sync."""
from __future__ import annotations

import hashlib
import json

import pytest
from conftest import ADMIN_A, ADMIN_B, ISSUER_1, NORTH, N_OPS, OPS_DOOR, SITE_ADMIN, SOUTH

KEY, OTHER = b"the key of north-1", b"the key of somebody else"
CODE = hashlib.sha256(b"code").digest()
HELLO = "SELECT * FROM site_attach_hello(%s,%s,%s,'10.1.2.3')"
PASSED = json.dumps([{"id": f"c{i}", "status": "warn" if i == 0 else "pass"} for i in range(10)])
number = lambda key: hashlib.sha256(key).digest()[:10]


@pytest.fixture
def ready(world):
    """A primary central server."""
    world.primary()
    return world


def start(w, actor=ADMIN_A, place=NORTH, name="north-1", code=CODE) -> int:
    return w.admin(actor, "SELECT start_site_attach(%s,%s,%s)", place, name, code)[0][0]


def state(w, a):
    return w.owner("SELECT state FROM site_attach WHERE id = %s", a)[0][0]


def test_the_whole_way(ready):
    ready.attach_site()
    assert ready.owner("SELECT state FROM site_attach")[0][0] == "approved"
    card = ready.card()
    ready.owner("INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by) VALUES (105,3,10,now()-interval '1 hour',now()+interval '5 days',101)")
    ready.sync()
    report = ready.site.execute("SELECT site_report()").fetchone()[0]
    assert report["rights"] >= 1 and report["cards"] == 1
    ready.job("SELECT site_seen(1)")
    ready.job("SELECT site_synced(1,%s)", json.dumps(report))
    assert ready.owner("SELECT state FROM site_attach")[0][0] == "attached"
    assert ready.owner("SELECT confirmed = version AND synced_at IS NOT NULL AND seen_at IS NOT NULL FROM site_node")[0][0]
    assert ready.door(OPS_DOOR, card) == "allow"
    assert "site server attached" in [r[0] for r in ready.owner("SELECT event FROM security_event")]


def test_a_site_that_has_something_else_is_noticed(ready, refused):
    ready.attach_site()
    ready.card()
    ready.owner("INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by) VALUES (105,3,10,now()-interval '1 hour',now()+interval '5 days',101)")
    ready.sync()
    good = ready.site.execute("SELECT site_report()").fetchone()[0]
    ready.site.execute("UPDATE local_right SET min_factors = min_factors + 1")
    with refused("does not have what central sent"):
        ready.job("SELECT site_synced(1,%s)", json.dumps(ready.site.execute("SELECT site_report()").fetchone()[0]))
    ready.job("SELECT site_synced(1,%s)", json.dumps({**good, "seq": 5, "hash": "ab" * 32}))
    for bad in ({"seq": 4, "hash": "ab" * 32}, {"seq": 5, "hash": "cd" * 32}, {"seq": 0}, {"broken": 2, "seq": 6, "hash": "ab" * 32}):
        with refused("shortened or changed"):
            ready.job("SELECT site_synced(1,%s)", json.dumps({**good, **bad}))


def test_who_may_do_what(ready, refused):
    for who in (SITE_ADMIN, ISSUER_1):
        with refused("Not allowed"):
            start(ready, who)
    with refused("Choose a site"):
        start(ready, place=N_OPS)
    with refused("Another server has that name"):
        start(ready, name="central-1")
    a = start(ready)
    with refused("ux_site_attach_place"):
        start(ready, name="north-2", code=b"2" * 32)
    ready.job(HELLO, CODE, "north-1", KEY)
    with refused("checks must pass"):
        ready.admin(ADMIN_A, "SELECT confirm_site_attach(%s,%s)", a, number(KEY))
    assert ready.job("SELECT save_site_checks(%s,%s,%s)", a, KEY, PASSED)[0][0] == "checked"
    with refused("Only the admin who started"):
        ready.admin(ADMIN_B, "SELECT confirm_site_attach(%s,%s)", a, number(KEY))
    with refused("not ready"):
        ready.admin(ADMIN_B, "SELECT approve_site_attach(%s)", a)
    assert ready.admin(ADMIN_A, "SELECT confirm_site_attach(%s,%s)", a, number(OTHER)) == [(False,)]
    assert state(ready, a) == "checked"
    assert ready.admin(ADMIN_A, "SELECT confirm_site_attach(%s,%s)", a, number(KEY)) == [(True,)]
    with refused("Another admin"):
        ready.admin(ADMIN_A, "SELECT approve_site_attach(%s)", a)
    assert ready.owner("SELECT count(*) FROM site_node")[0][0] == 0
    ready.admin(ADMIN_B, "SELECT approve_site_attach(%s)", a)
    with refused("Pause or retire"):
        ready.admin(ADMIN_B, "SELECT drop_site_attach(%s)", a)
    with refused("has a server"):
        start(ready, name="north-2", code=b"3" * 32)


def test_the_number_and_the_old_way_in_are_closed(ready, refused):
    with refused("permission denied"):
        ready.admin(ADMIN_A, "SELECT public_key FROM site_attach")
    with refused("permission denied"):
        ready.admin(ADMIN_A, "SELECT add_site(1,10,'\\x01')")
    with refused("permission denied"):
        ready.admin(ADMIN_A, HELLO, CODE, "north-1", KEY)
    with refused("permission denied"):
        ready.job("SELECT approve_site_attach(1)")


def test_a_code_is_for_one_server_and_one_hour(ready):
    a = start(ready)
    error = lambda *x: ready.job(HELLO, *x)[0][3]
    assert "wrong" in error(b"x" * 32, "north-1", KEY)
    assert "another server" in error(CODE, "south-1", KEY)
    first = ready.job(HELLO, CODE, "north-1", KEY)[0]
    assert first[3] is None and first[2]["changes"] == [] and first[2]["version"] == 0
    assert error(CODE, "north-1", KEY) is None                     # the same server may try again
    assert "already used" in error(CODE, "north-1", OTHER)
    assert ready.job("SELECT save_site_checks(%s,%s,%s)", a, KEY, PASSED)[0][0] == "failed"      # nobody knows which is right
    ready.admin(ADMIN_A, "SELECT drop_site_attach(%s)", a)
    b = start(ready, code=b"4" * 32)
    ready.owner("UPDATE site_attach SET valid_to = now() WHERE id = %s", b)
    assert "time is up" in error(b"4" * 32, "north-1", KEY)
    assert state(ready, b) == "expired"
    start(ready, place=SOUTH, code=b"5" * 32)


def test_checks_that_fail_or_are_missing_stop_it(ready, refused):
    a = start(ready)
    ready.job(HELLO, CODE, "north-1", KEY)
    save = lambda checks, key=KEY: ready.job("SELECT save_site_checks(%s,%s,%s)", a, key, checks)[0][0]
    assert save("[]") == "failed" and save(json.dumps(json.loads(PASSED)[:9])) == "failed"
    assert save(PASSED.replace("warn", "fail")) == "failed" and save(PASSED.replace("warn", "?")) == "failed"
    with refused("another server"):
        save(PASSED, OTHER)
    assert save(PASSED) == "checked"
