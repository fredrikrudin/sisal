"""Quick login screens: who sets them up, who can be on one, and what the connected computer learns."""
from __future__ import annotations

import pytest

from conftest import ADMIN_A, ISSUER_1, NORTH, N_OPS, SITE_ADMIN, SOUTH

FULL, ONE, TWO, SOUTH_ADMIN = 101, 103, 104, 107        # accounts: an admin, two issuers at NORTH, the admin of SOUTH
SAVE = "SELECT save_quick_screen(%s,%s,%s,%s)"
CONNECT = "SELECT connect_quick_screen(%s,sha256(%s))"
PEOPLE = "SELECT account_id FROM quick_screen_people(sha256(%s))"


@pytest.fixture
def screen(world):
    """A screen at NORTH with both issuers, connected."""
    i = world.admin(ADMIN_A, SAVE, None, NORTH, "Reception", [TWO, ONE])[0][0]
    world.admin(ADMIN_A, CONNECT, i, b"computer")
    return i


def people(world, token=b"computer"):
    return [x for x, in world.run("portal", 1, PEOPLE, token)]      # before anyone has signed in: no admin session


def test_who_may_set_it_up(world, screen, refused):
    with refused("Not allowed"):
        world.admin(ISSUER_1, SAVE, None, NORTH, "Mine", [ONE])
    with refused("Not allowed"):
        world.admin(SITE_ADMIN, SAVE, None, NORTH, "Mine", [ONE])
    for actor in (ISSUER_1, SITE_ADMIN):
        for sql, *args in ((SAVE, screen, None, "Mine", [ONE]), (CONNECT, screen, b"mine"), ("SELECT end_quick_screen(%s)", screen)):
            with refused("No such screen"):
                world.admin(actor, sql, *args)
        assert world.admin(actor, "SELECT id FROM quick_screen") == world.admin(actor, "SELECT 1 FROM quick_screen_person") == []
    with refused("permission denied"):
        world.admin(ADMIN_A, "SELECT token_hash FROM quick_screen")
    with refused("permission denied"):
        world.run("web", 105, PEOPLE, b"computer")


def test_who_can_be_on_it(world, refused):
    for accounts in ([], None, [ONE, ONE], list(range(1, 8))):
        with refused("Choose 1 to 6"):
            world.admin(ADMIN_A, SAVE, None, NORTH, "Gate", accounts)
    for site, account in ((NORTH, FULL), (NORTH, SOUTH_ADMIN), (SOUTH, ONE), (NORTH, 999), (NORTH, None)):
        with refused("Only issuers|Choose"):
            world.admin(ADMIN_A, SAVE, None, site, "Gate", [account])
    with refused("No such site"):
        world.admin(ADMIN_A, SAVE, None, N_OPS, "Gate", [ONE])
    world.admin(ADMIN_A, SAVE, None, NORTH, "Gate", [ONE])
    with refused("ux_quick_screen_name"):
        world.admin(ADMIN_A, SAVE, None, NORTH, "gate", [TWO])


def test_the_connected_computer(world, screen):
    assert people(world) == [TWO, ONE] and people(world, b"another") == []
    world.admin(ADMIN_A, SAVE, screen, None, "Reception 2", [ONE])
    assert people(world) == [ONE]
    world.admin(ADMIN_A, CONNECT, screen, b"new")
    assert people(world) == [] and people(world, b"new") == [ONE]
    world.admin(ADMIN_A, "SELECT connect_quick_screen(%s,NULL)", screen)
    assert people(world, b"new") == []


def test_what_ends_counts_at_once(world, screen, refused):
    world.owner("UPDATE admin_account SET status = 'paused' WHERE id = %s", ONE)
    assert people(world) == [TWO]
    world.owner("UPDATE admin_right SET revoked_at = now() WHERE account_id = %s", TWO)
    assert people(world) == []
    world.admin(ADMIN_A, "SELECT end_quick_screen(%s)", screen)
    with refused("No such screen"):
        world.admin(ADMIN_A, CONNECT, screen, b"computer")


def test_a_blocked_issuer_is_not_shown(world, screen):
    world.admin(ADMIN_A, "SELECT set_block(103,NULL,true,'Lost her keys')")
    assert people(world) == [TWO]
