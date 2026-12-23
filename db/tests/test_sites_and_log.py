"""What an admin of one site can reach, and the security log."""
from __future__ import annotations

import pytest

from conftest import ADMIN_A, ADMIN_B, ISSUER_1, NORA, NORTH, SAM, SITE_ADMIN, SOUTH

RIGHT = """INSERT INTO admin_right (id, account_id, role_id, location_id, valid_from, valid_to)
           VALUES (900,103,(SELECT id FROM data_role WHERE code = %s),%s,now(),now()+interval '1 day')"""


def test_site_admin_makes_rules_stricter_only_and_only_at_home(world, refused):
    policy = "SELECT set_site_policy(%s,%s)"
    with refused("Not allowed"):
        world.admin(SITE_ADMIN, policy, NORTH, '{"max_days": 3}')
    with refused("only be stricter"):
        world.admin(SITE_ADMIN, policy, SOUTH, '{"card_order": false}')
    world.admin(SITE_ADMIN, policy, SOUTH, '{"max_days": 3}')
    assert world.owner("SELECT max_days FROM site_rules(%s)", SOUTH) == [(3,)]


def test_two_admins_turn_off_the_second_approver(world, refused):
    ask, answer = "SELECT set_approval_policy('guest', %s)", "SELECT answer_second_off(%s,%s)"
    question = lambda: world.owner("SELECT id FROM second_off_request WHERE answered_at IS NULL")[0][0]
    on = lambda: world.owner("SELECT needs_second('guest', %s)", NORTH)[0][0]
    world.admin(ADMIN_A, ask, False)
    assert on()
    with refused("Another admin must confirm"):
        world.admin(ADMIN_A, answer, question(), True)
    with refused("No such question"):                         # not for the admin of one site
        world.admin(SITE_ADMIN, answer, question(), True)
    assert world.admin(SITE_ADMIN, "SELECT id FROM second_off_request") == []
    world.admin(ADMIN_B, answer, question(), True)
    assert not on()
    world.admin(ADMIN_B, ask, True)                           # on again takes one
    assert on()
    world.admin(ADMIN_A, ask, False)
    world.owner("UPDATE admin_account SET status = 'paused' WHERE id = 101")
    with refused("no longer an admin"):
        world.admin(ADMIN_B, answer, question(), True)
    world.admin(ADMIN_B, answer, question(), False)
    assert on()


def test_turning_it_off_at_one_site_also_takes_two(world, refused):
    policy, answer = "SELECT set_site_policy(%s,%s)", "SELECT answer_second_off(%s,%s)"
    question = lambda: world.owner("SELECT id FROM second_off_request WHERE answered_at IS NULL")[0][0]
    now = lambda: world.owner("SELECT card_order, max_days FROM site_rules(%s)", SOUTH)[0]
    world.admin(ADMIN_A, policy, SOUTH, '{"card_order": false, "max_days": 60}')
    assert now() == (True, 60)                                # the rest is saved at once
    with refused("No such question"):
        world.admin(SITE_ADMIN, answer, question(), True)
    world.admin(ADMIN_B, answer, question(), True)
    assert now() == (False, 60)
    world.admin(SITE_ADMIN, policy, SOUTH, '{"card_order": true}')
    world.admin(SITE_ADMIN, policy, SOUTH, '{"card_order": null}')            # the site's own choice, but still not alone
    assert now() == (True, 60)
    world.admin(ADMIN_A, answer, question(), True)
    assert now() == (False, 60)


def test_people_of_another_site_are_out_of_reach(world, refused):
    pnr = "SELECT read_personnummer(%s,'because of a test')"
    with refused("."):
        world.admin(SITE_ADMIN, pnr, NORA)
    world.admin(SITE_ADMIN, pnr, SAM)
    with refused("."):
        world.admin(SITE_ADMIN, "SELECT order_card(9,9,'C9',%s,1,1,'\\x01',1::smallint)", NORA)
    with refused("No such person"):                           # not even that the person exists
        world.admin(SITE_ADMIN, "SELECT set_block(%s,%s,true,'reason')", NORA, SOUTH)
    assert (NORA,) not in world.admin(SITE_ADMIN, "SELECT id FROM person")
    assert (SAM,) not in world.admin(ISSUER_1, "SELECT id FROM person")
    assert world.run("web", NORA, "SELECT id FROM person") == [(NORA,)]


@pytest.mark.parametrize("role, place", [("admin", SOUTH), ("issuer", NORTH)])
def test_site_admin_cannot_give_more_than_they_have(world, refused, role, place):
    with refused("."):
        world.admin(SITE_ADMIN, RIGHT, role, place)
    with refused("."):
        world.admin(SITE_ADMIN, "SELECT set_admin_account(101,'paused')")


def test_security_log_cannot_be_changed(world, refused):
    for i in range(3):
        world.admin(ADMIN_A, "SELECT log_security_event('change','x','ok','adm','192.0.2.1','admin',%s,%s)", f"detail {i}", NORTH)
    count = "SELECT count(*) FROM security_event"
    assert world.admin(ADMIN_A, count)[0][0] >= 3
    assert world.admin(SITE_ADMIN, count) == [(0,)] == world.admin(ISSUER_1, count)
    with refused("."):                                        # not even by the owner of the table
        world.owner("UPDATE security_event SET detail = 'z' WHERE seq = 2")
    assert world.admin(ADMIN_A, "SELECT * FROM verify_security_log()")
