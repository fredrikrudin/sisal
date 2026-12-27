"""The emergency account: two admins, both keys of a pair, and what it may do when nobody else is left."""
import pytest

from conftest import ADMIN_A, ADMIN_B, ISSUER_1, NORA, ORG, SITE_ADMIN

ACCOUNT, ACTOR = 500, 1500                                        # the emergency account, whose responsible person is NORA
PAIR = "SELECT add_emergency_pair(%s,500,%s,%s,'\\x01',0,%s,%s,%s,'\\x02',0,%s)"
REASON = "adm101: nobody can sign in"
OPEN = "SELECT open_emergency_session(500,%s,%s,%s)"


def pair(w, n: int, who: int = ADMIN_A, places=("Safe", "Bank")):
    """Register pair number n, with the credentials a<n> and b<n>."""
    w.admin(who, PAIR, n, n * 10, b"a%d" % n, places[0], n * 10 + 1, b"b%d" % n, places[1])


@pytest.fixture
def ready(world):
    """An account with one confirmed pair."""
    world.owner("UPDATE emergency_policy SET role_id = 90")
    world.admin(ADMIN_A, "SELECT add_emergency_account(500,1500,'adm-emergency',%s)", NORA)
    pair(world, 1)
    world.admin(ADMIN_B, "SELECT confirm_emergency_pair(1,600)")
    return world


def break_glass(w, a=b"a1", b=b"b1"):
    w.sessions[ACTOR] = str(w.run("portal", ACTOR, OPEN, a, b, REASON)[0][0])


def test_two_admins_make_it(world, refused):
    add = "SELECT add_emergency_account(500,1500,'adm-emergency',%s)"
    with refused("choose the role"):
        world.admin(ADMIN_A, add, NORA)
    world.owner("UPDATE emergency_policy SET role_id = 90")
    for who in (SITE_ADMIN, ISSUER_1):
        with refused("Not allowed"):
            world.admin(who, add, NORA)
    with refused("Somebody else"):
        world.admin(ADMIN_A, add, 101)
    with refused("add_emergency_account"):
        world.admin(ADMIN_A, "SELECT add_admin_account(500,1500,'x','emergency',105,now()+interval '1 day')")
    world.admin(ADMIN_A, add, NORA)
    with refused("needs a confirmed pair"):
        world.admin(ADMIN_B, "SELECT set_admin_account(500,'active')")
    with refused("different places"):
        pair(world, 1, places=("Safe  1", "safe 1"))
    pair(world, 1)
    with refused("credential_id"):
        world.admin(ADMIN_A, PAIR, 2, 20, b"a1", "X yz", 21, b"b2", "Y yz")
    with refused("cannot be used"):
        world.run("portal", ACTOR, OPEN, b"a1", b"b1", REASON)
    with refused("Neither"):
        world.admin(ADMIN_A, "SELECT confirm_emergency_pair(1,600)")
    world.admin(ADMIN_B, "SELECT confirm_emergency_pair(1,600)")
    with refused("Nothing to confirm"):
        world.admin(ADMIN_B, "SELECT confirm_emergency_pair(1,600)")
    with refused("ux_admin_emergency"):
        world.admin(ADMIN_A, "SELECT add_emergency_account(501,1501,'adm-emergency-2',106)")
    break_glass(world)


def test_a_pair_waits_a_week_at_most(ready, refused):
    pair(ready, 2, places=("Safe 2", "Bank 2"))
    ready.owner("ALTER TABLE emergency_pair DISABLE TRIGGER trg_stamp")
    ready.owner("UPDATE emergency_pair SET created_at = now() - interval '8 days' WHERE id = 2")
    with refused("Nothing to confirm"):
        ready.admin(ADMIN_B, "SELECT confirm_emergency_pair(2,601)")


def test_both_keys_of_the_same_pair(ready, refused):
    pair(ready, 2, places=("Safe 2", "Bank 2"))
    ready.admin(ADMIN_B, "SELECT confirm_emergency_pair(2,601)")
    for a, b in ((b"a1", b"a1"), (b"a1", b"b2"), (b"a1", b"x"), (b"a1", None)):
        with refused("Both keys"):
            ready.run("portal", ACTOR, OPEN, a, b, REASON)
    with refused("require a reason"):
        ready.run("portal", ACTOR, OPEN, b"a1", b"b1", "help")
    with refused("open_emergency_session"):
        ready.run("portal", ACTOR, "SELECT open_admin_session(500,'passkey','{2,3}',%s)", REASON)
    with refused("permission denied"):
        ready.run("web", NORA, OPEN, b"a1", b"b1", REASON)
    break_glass(ready, b"b2", b"a2")                               # the order does not matter
    assert ready.admin(ACTOR, "SELECT may_everywhere('admin','update')") == [(True,)]
    assert ready.owner("SELECT expires_at - opened_at <= interval '1 hour' FROM admin_session WHERE account_id = 500") == [(True,)]


def test_it_cannot_handle_itself(ready, refused):
    break_glass(ready)
    for sql in ("SELECT remove_emergency_pair(1)", "SELECT emergency_later()", "SELECT set_admin_account(500,'closed')", "SELECT confirm_emergency_pair(1,1)"):
        with refused("Not allowed"):
            ready.admin(ACTOR, sql)
    with refused("Not allowed"):
        pair(ready, 2, ACTOR)
    with refused("permission denied"):
        ready.admin(ACTOR, "UPDATE emergency_key SET place = 'my pocket'")


def test_removing_and_closing(ready, refused):
    with refused("only pair"):
        ready.admin(ADMIN_A, "SELECT remove_emergency_pair(1)")
    pair(ready, 2, places=("Safe 2", "Bank 2"))
    with refused("only pair"):
        ready.admin(ADMIN_A, "SELECT remove_emergency_pair(1)")
    ready.admin(ADMIN_B, "SELECT confirm_emergency_pair(2,601)")
    break_glass(ready)
    ready.admin(ADMIN_A, "SELECT remove_emergency_pair(1)")
    assert ready.admin(ACTOR, "SELECT may_everywhere('admin','read')") == [(False,)]      # signed out
    with refused("Both keys"):
        break_glass(ready)
    break_glass(ready, b"a2", b"b2")
    ready.admin(ADMIN_A, "SELECT set_admin_account(500,'closed')")
    with refused("cannot be used"):
        break_glass(ready, b"a2", b"b2")


def test_copied_key_is_noticed(ready, refused):
    used = "SELECT emergency_key_used(%s,%s)"
    for n in (0, 0, 5, 6):
        ready.run("portal", ACTOR, used, b"a1", n)
    for n in (6, 0):
        with refused("did not go up"):
            ready.run("portal", ACTOR, used, b"a1", n)
    assert bytes(ready.run("portal", ACTOR, "SELECT other_key FROM emergency_key_for(%s)", b"a1")[0][0]) == b"b1"
    assert ready.admin(ISSUER_1, "SELECT * FROM emergency_key") == []


def test_when_nobody_else_is_left(ready, refused):
    """The emergency account makes a new admin. With others left, one of them must confirm."""
    break_glass(ready)
    account = "SELECT add_admin_account(%s,%s,%s,'personal',106,now()+interval '30 days')"
    ready.admin(ACTOR, account, 510, 1510, "adm-new")
    with refused("second person"):
        ready.admin(ACTOR, "SELECT set_admin_account(510,'active')")
    ready.owner("UPDATE admin_account SET status = 'closed' WHERE id IN (101,102)")
    ready.owner("UPDATE data_role SET two_person = true WHERE id = 91")
    ready.admin(ACTOR, "SELECT set_admin_account(510,'active')")
    ready.admin(ACTOR, "INSERT INTO admin_right (id,account_id,role_id,location_id,valid_from,valid_to) VALUES (610,510,91,%s,now(),now()+interval '30 days')", ORG)
    ready.admin(ACTOR, "UPDATE admin_right SET approved_by = %s WHERE id = 610", NORA)
    assert ready.admin(1510, "SELECT may_everywhere('admin','update')") == [(True,)]
    ready.owner("UPDATE admin_account SET status = 'closed' WHERE id = 104")
    ready.admin(ACTOR, "SELECT add_admin_account(511,1511,'adm-more','personal',104,now()+interval '30 days')")
    with refused("second person"):                                 # somebody is left again
        ready.admin(ACTOR, "SELECT set_admin_account(511,'active')")


def test_use_is_reviewed_by_somebody_else(ready, refused):
    break_glass(ready)
    s = ready.owner("SELECT id FROM admin_session WHERE account_id = 500")[0][0]
    with refused("your own use"):
        ready.admin(ACTOR, "SELECT review_emergency(%s)", s)
    ready.admin(ADMIN_A, "SELECT review_emergency(%s)", s)
