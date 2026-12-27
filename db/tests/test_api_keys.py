"""API keys: rights and sites, invitations, the holder's own page, and what the API gets to know."""
from __future__ import annotations

import hashlib
import uuid

import pytest

from conftest import ADMIN_A, ADMIN_B, ISSUER_1, NORTH, N_OPS, SETUP, SITE_ADMIN, SOUTH

ADD, CHANGE = "SELECT add_api_key(%s,%s,%s,%s,%s)", "SELECT change_api_key(%s,%s,%s,%s,current_date+30)"
h = lambda text: hashlib.sha256(text.encode()).digest()


def use(world, key):
    """What the API is told about a key, or None."""
    r = world.central.execute("SELECT scopes, sites FROM use_api_key(%s)", (h(key),)).fetchall()
    return r[0] if r else None


def web(world, sql, *args):
    """As the public page. There is no person, so the application acts as itself."""
    return world.run("web", SETUP, sql, *args)


def invite(world, link, email="kim", sites=(SOUTH,), by=ADMIN_A, scopes=("verify",)):
    return world.admin(by, "SELECT invite_to_key(%s,'\\x01','\\x02',%s,1::smallint,'Exempel AB','Gate system',%s,%s,90)", h(link), h(email), list(scopes), list(sites) if sites else None)[0][0]


def sign_up(world, link, key, credential=b"cred"):
    return web(world, "SELECT * FROM sign_up_for_key(%s,%s,'\\x03','\\x04',1::smallint,%s,'\\x05',0,%s)", h(link), uuid.uuid4(), credential, h(key))[0]


@pytest.fixture
def kim(world):
    """(holder, key id). The key is 'k1' and works at SOUTH."""
    invite(world, "link")
    return sign_up(world, "link", "k1")


def test_rights_and_sites(world, refused):
    k = world.admin(SITE_ADMIN, ADD, "South gate", h("a"), ["verify", "reason"], [SOUTH], None)[0][0]
    assert use(world, "a") == (["verify", "reason"], [SOUTH]) and use(world, "b") is None
    for sites in (None, [NORTH], [NORTH, SOUTH], [], [N_OPS]):
        with refused("Not allowed"):
            world.admin(SITE_ADMIN, ADD, "Wider", h("b"), ["verify"], sites, None)
        with refused("Not allowed"):
            world.admin(SITE_ADMIN, CHANGE, k, "Wider", ["verify"], sites)
    with refused("Not allowed"):
        world.admin(ISSUER_1, ADD, "Mine", h("b"), ["verify"], [NORTH], None)
    for scopes in ([], ["reason"], ["everything"], None):
        with refused("scopes"):
            world.admin(ADMIN_A, ADD, "Strange", h("b"), scopes, None, None)
    world.admin(ADMIN_A, CHANGE, k, "Both gates", ["vehicles"], [NORTH, SOUTH])
    assert use(world, "a") == (["vehicles"], [NORTH, SOUTH])
    with refused("No such key"):                                        # it now reaches further than this admin does
        world.admin(SITE_ADMIN, "SELECT revoke_api_key(%s)", k)
    assert world.admin(SITE_ADMIN, "SELECT id FROM api_key") == []
    world.admin(ADMIN_A, "SELECT revoke_api_key(%s)", k)
    assert use(world, "a") is None


def test_hashes_are_never_shown(world, kim, refused):
    for sql in ("SELECT key_hash FROM api_key", "SELECT link_hash FROM key_invite", "SELECT 1 FROM key_holder_passkey"):
        with refused("permission denied"):
            world.admin(ADMIN_A, sql)
    with refused("permission denied"):
        web(world, "SELECT 1 FROM api_key")
    with refused("permission denied"):
        web(world, "SELECT 1 FROM use_api_key(%s)", h("k1"))


def test_reissue(world, refused):
    k = world.admin(ADMIN_A, ADD, "Tablet", h("a"), ["verify"], None, None)[0][0]
    again = lambda key, hours: world.admin(ADMIN_A, "SELECT reissue_api_key(%s,%s,%s)", k, h(key), hours)
    again("b", 24)
    assert use(world, "a") and use(world, "b")
    again("c", 24)
    assert use(world, "a") is None and use(world, "b") and use(world, "c")
    world.owner("UPDATE api_key SET old_until = now() - interval '1 second'")
    assert use(world, "b") is None
    again("d", 0)
    assert use(world, "c") is None and use(world, "d")
    with refused("how long"):
        again("e", 5)
    world.owner("UPDATE api_key SET valid_to = current_date - 1")
    assert use(world, "d") is None
    with refused("has ended"):
        again("e", 0)


def test_a_link_works_once(world, kim, refused):
    with refused("does not work"):
        sign_up(world, "link", "k2", b"other")
    i = invite(world, "second", "lena")
    world.admin(ADMIN_B, "SELECT renew_key_invite(%s,%s)", i, h("third"))
    with refused("does not work"):
        sign_up(world, "second", "k2", b"other")
    world.admin(ADMIN_B, "SELECT withdraw_key_invite(%s)", i)
    assert web(world, "SELECT 1 FROM key_invite_by_link(%s)", h("third")) == []
    invite(world, "old", "lena")
    world.owner("UPDATE key_invite SET expires_at = now() WHERE outcome IS NULL")
    with refused("does not work"):
        sign_up(world, "old", "k2", b"other")


def test_an_invitation_stops_when_its_admin_leaves(world, refused):
    i = invite(world, "link", by=SITE_ADMIN)
    assert web(world, "SELECT key_name, sites, known FROM key_invite_by_link(%s)", h("link")) == [("Gate system", ["S"], None)]
    world.owner("UPDATE admin_right SET revoked_at = now() WHERE account_id = 107")
    with refused("does not work"):
        sign_up(world, "link", "k1")
    world.admin(ADMIN_A, "SELECT renew_key_invite(%s,%s)", i, h("new"))
    assert sign_up(world, "new", "k1") and use(world, "k1") == (["verify"], [SOUTH])


def test_the_holder(world, kim, refused):
    holder, k = kim
    invite(world, "more")
    with refused("Sign in"):
        sign_up(world, "more", "k2", b"thief")
    assert web(world, "SELECT accept_key_invite(%s,%s,%s)", holder, h("more"), h("k2")) and use(world, "k2")
    invite(world, "lena", "lena")
    other = sign_up(world, "lena", "k3", b"lena")[0]
    invite(world, "again")
    with refused("somebody else"):
        web(world, "SELECT accept_key_invite(%s,%s,%s)", other, h("again"), h("k4"))
    for sql in ("SELECT holder_reissue_key(%s,%s,'\\x00',0)", "SELECT holder_stop_old_key(%s,%s)", "SELECT holder_revoke_key(%s,%s)"):
        with refused("No such key"):
            web(world, sql, other, k)
    with refused("Only the holder"):
        world.admin(ADMIN_A, "SELECT reissue_api_key(%s,%s,0)", k, h("x"))
    web(world, "SELECT holder_reissue_key(%s,%s,%s,24)", holder, k, h("k1b"))
    web(world, "SELECT holder_stop_old_key(%s,%s)", holder, k)
    assert use(world, "k1") is None and use(world, "k1b")
    web(world, "SELECT holder_revoke_key(%s,%s)", holder, k)
    assert use(world, "k1b") is None
    assert web(world, "SELECT status, sites, calls FROM holder_keys(%s) ORDER BY id", holder) == [("revoked", ["S"], 1), ("active", ["S"], 1)]


def test_passkeys(world, kim):
    used = lambda n, credential=b"cred": web(world, "SELECT key_passkey_used(%s,%s)", credential, n)[0][0]
    assert used(5) and not used(5) and not used(4) and used(6)
    world.admin(ADMIN_A, "SELECT invite_to_passkey(%s,%s)", kim[0], h("reset"))
    assert sign_up(world, "reset", "unused", b"new") == (kim[0], None)
    assert not used(7) and web(world, "SELECT holder_id FROM key_holder_by_credential(%s)", b"new") == [(kim[0],)]
    assert use(world, "k1") and use(world, "unused") is None


def test_remove_a_holder(world, kim, refused):
    invite(world, "north", sites=(NORTH,))
    with refused("other sites"):
        world.admin(SITE_ADMIN, "SELECT remove_key_holder(%s)", kim[0])
    assert world.admin(ADMIN_A, "SELECT remove_key_holder(%s)", kim[0]) == [(1,)]
    assert use(world, "k1") is None and world.owner("SELECT 1 FROM key_holder") == world.owner("SELECT 1 FROM key_invite") == world.owner("SELECT 1 FROM key_holder_passkey") == []
    assert world.owner("SELECT holder_id FROM api_key") == [(None,)]


def test_what_an_admin_of_one_site_sees(world, kim, refused):
    invite(world, "north", "lena", sites=(NORTH,))
    holder, k = sign_up(world, "north", "k2", b"lena")
    assert world.admin(SITE_ADMIN, "SELECT id FROM api_key") == [(kim[1],)] and world.admin(SITE_ADMIN, "SELECT id FROM key_holder") == [(kim[0],)]
    assert len(world.admin(SITE_ADMIN, "SELECT id FROM key_invite")) == 1 and len(world.admin(ADMIN_A, "SELECT id FROM key_invite")) == 2
    with refused("No such person"):
        world.admin(SITE_ADMIN, "SELECT remove_key_holder(%s)", holder)


def test_old_details_are_deleted(world, kim):
    clean = lambda: world.job("SELECT delete_old_key_holders()")[0][0]
    world.owner("UPDATE key_invite SET ended_at = now() - interval '31 days'")
    assert clean() == 0 and world.owner("SELECT 1 FROM key_invite") == [] and world.owner("SELECT idle_since FROM key_holder") == [(None,)]
    web(world, "SELECT holder_revoke_key(%s,%s)", *kim)
    assert clean() == 0 and world.owner("SELECT idle_since IS NOT NULL FROM key_holder") == [(True,)]
    world.owner("UPDATE key_holder SET idle_since = now() - interval '91 days'")
    assert clean() == 1 and world.owner("SELECT 1 FROM key_holder") == []
