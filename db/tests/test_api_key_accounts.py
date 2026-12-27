"""People who register for API keys by themselves: confirming the address, their own keys, and what an admin lets them do."""
from __future__ import annotations

import uuid

import pytest

from conftest import ADMIN_A, ISSUER_1, NORTH, SITE_ADMIN, SOUTH
from test_api_keys import CHANGE, h, use, web

ACCESS = "SELECT set_key_access(%s,%s,%s,current_date+30)"


def register(world, link, email="lena"):
    return web(world, "SELECT register_for_keys(%s,%s,'\\x01','\\x02',%s,1::smallint,'Falk AB')", h(link), uuid.uuid4(), h(email))[0][0]


def confirm(world, link, credential=b"lena"):
    return web(world, "SELECT confirm_key_registration(%s,%s,'\\x03','\\x04',1::smallint,%s,'\\x05',0)", h(link), uuid.uuid4(), credential)[0][0]


def make(world, holder, key):
    return web(world, "SELECT make_own_key(%s,'South gate',%s)", holder, h(key))[0][0]


@pytest.fixture
def lena(world):
    """(holder, key id). The key is 'k1', and nobody has given any access."""
    assert register(world, "link")
    holder = confirm(world, "link")
    return holder, make(world, holder, "k1")


def test_a_new_key_only_gets_yes_or_no(world, lena):
    assert use(world, "k1") == ([], None)
    assert web(world, "SELECT own, scopes, status, valid_to - current_date FROM holder_keys(%s)", lena[0]) == [(True, [], "active", 365)]


def test_the_link_works_once_and_the_latest_counts(world, refused):
    register(world, "first"), register(world, "second")
    with refused("does not work"):
        confirm(world, "first")
    assert confirm(world, "second")
    with refused("does not work"):
        confirm(world, "second", b"other")
    assert register(world, "third") is False and web(world, "SELECT 1 FROM key_registration_by_link(%s)", h("third")) == []
    register(world, "old", "kim")
    world.owner("UPDATE key_registration SET expires_at = now()")
    with refused("does not work"):
        confirm(world, "old", b"other")
    assert world.job("SELECT delete_old_key_registrations()") == [(1,)]


def test_registration_can_be_closed(world, lena, refused):
    with refused("Not allowed"):
        world.admin(SITE_ADMIN, "SELECT set_key_registration(false)")
    world.admin(ADMIN_A, "SELECT set_key_registration(false)")
    with refused("closed"):
        register(world, "x", "kim")
    assert use(world, "k1")


def test_an_admin_decides_about_more(world, lena, refused):
    holder, k = lena
    with refused("No such person"):
        world.admin(SITE_ADMIN, ACCESS, holder, ["vehicles"], [SOUTH])
    assert world.admin(SITE_ADMIN, "SELECT id FROM key_holder") == []
    with refused("wanted"):
        web(world, "SELECT ask_for_key_access(%s,%s,'\\x09')", holder, ["everything"])
    web(world, "SELECT ask_for_key_access(%s,%s,'\\x09')", holder, ["vehicles"])
    assert use(world, "k1") == ([], None)
    assert world.admin(SITE_ADMIN, "SELECT wanted FROM key_holder") == [(["vehicles"],)] and world.admin(ISSUER_1, "SELECT id FROM key_holder") == []
    with refused("No such person"):
        world.admin(ISSUER_1, ACCESS, holder, ["vehicles"], [NORTH])
    with refused("Not allowed"):
        world.admin(SITE_ADMIN, ACCESS, holder, ["vehicles"], None)
    with refused("Another site"):
        world.admin(SITE_ADMIN, ACCESS, holder, [], None)
    world.admin(SITE_ADMIN, ACCESS, holder, ["vehicles"], [SOUTH])
    make(world, holder, "k2")
    assert use(world, "k1") == use(world, "k2") == (["vehicles"], [SOUTH]) and world.owner("SELECT wanted, purpose_enc FROM key_holder") == [([], None)]
    with refused("holder made this key"):
        world.admin(ADMIN_A, CHANGE, k, "Other", ["guests"], None)
    with refused("permission denied"):
        world.admin(ADMIN_A, "SELECT change_given_key(%s,'Other','{guests}',NULL,NULL)", k)
    world.admin(ADMIN_A, ACCESS, holder, ["vehicles"], [NORTH, SOUTH])
    with refused("No such person"):                                     # the access now reaches further than this admin does
        world.admin(SITE_ADMIN, ACCESS, holder, ["vehicles"], [SOUTH])


def test_access_ends_and_the_key_still_gets_yes_or_no(world, lena):
    world.admin(ADMIN_A, ACCESS, lena[0], ["guests"], None)
    world.owner("UPDATE key_holder SET valid_to = current_date - 2")
    assert use(world, "k1") == ([], None)
    assert world.job("SELECT end_old_key_access()") == [(1,)] and world.owner("SELECT scopes, sites FROM api_key") == [([], None)]


def test_keys_are_revoked_and_limited(world, lena, refused):
    holder, k = lena
    with refused("No such key"):
        world.admin(SITE_ADMIN, "SELECT revoke_api_key(%s)", k)
    world.admin(ADMIN_A, "SELECT revoke_api_key(%s)", k)
    assert use(world, "k1") is None
    for n in range(10):
        make(world, holder, f"n{n}")
    with refused("10 keys"):
        make(world, holder, "one more")
    assert world.admin(ADMIN_A, "SELECT remove_key_holder(%s)", holder) == [(10,)] and use(world, "n1") is None
