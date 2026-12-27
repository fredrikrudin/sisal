"""The admin site at each site: who gets in, what they may stop, and that they can never open anything."""
from __future__ import annotations

import json

import pytest

from conftest import ADMIN_A, ADMIN_B, ISSUER_1, ISSUER_2, LOBBY_DOOR, NORA, NORTH, OPS, OPS_DOOR, SITE_ADMIN

CODE, OTHER = b"c" * 32, b"x" * 32


class Local:
    """Acts in the site's database as its web server does."""

    def __init__(self, world):
        self.w = world
        world.connect_site()
        world.admin(ADMIN_A, """INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by)
                                VALUES (%s,%s,%s,now(),now()+interval '100 days',%s)""", NORA, OPS, NORTH, ADMIN_A)
        self.card = world.card()
        world.sync()
        if not world.site.execute("SELECT 1 FROM pg_roles WHERE rolname = 'sisal_test_site_web'").fetchone():
            world.site.execute("CREATE ROLE sisal_test_site_web NOLOGIN")
        world.site.execute("GRANT site_web TO sisal_test_site_web")
        self.ref = self.card_ref(self.card)

    def card_ref(self, card):
        return self.w.owner("SELECT k.public_ref FROM credential k JOIN issued_card c ON c.credential_id = k.id WHERE c.id = %s", card)[0][0]

    def web(self, sql, *args):
        with self.w.site.transaction():
            self.w.site.execute("SET LOCAL SESSION AUTHORIZATION sisal_test_site_web")
            r = self.w.site.execute(sql, args or None)
            return r.fetchall() if r.description else r.rowcount

    def own(self, sql, *args):
        r = self.w.site.execute(sql, args or None)
        return r.fetchall() if r.description else r.rowcount

    def staff(self, actor):
        return self.w.owner("SELECT public_ref FROM admin_account WHERE id = %s", actor - 1000)[0][0]

    def events(self):
        return [r[0] for r in self.own("SELECT what FROM staff_event ORDER BY seq")]


@pytest.fixture
def local(world):
    return Local(world)


def test_central_decides_who_may_sign_in(local):
    assert dict(local.web("SELECT username, role FROM staff_now")) == {"adm101": "admin", "adm102": "admin", "adm103": "issuer", "adm104": "issuer"}   # not adm107, of the other site
    local.w.owner("UPDATE admin_account SET status = 'closed' WHERE id = 103")
    assert local.w.owner("SELECT kind FROM sync_job WHERE done_at IS NULL") == [("revoke",)]          # sooner than an ordinary sync
    local.w.sync()
    assert "adm103" not in dict(local.web("SELECT username, role FROM staff_now"))


def test_a_right_that_ends_while_offline_ends_here_too(local, refused):
    local.own("UPDATE staff SET valid_to = now() - interval '1 second' WHERE username = 'adm103'")
    with refused("no longer work"):
        local.web("SELECT stop_card(%s,%s,'found in the car park')", local.staff(ISSUER_1), local.ref)


def test_the_package_has_no_names_and_labels_the_doors(local):
    p = local.w.job("SELECT fetch_package(1,0,1)")[0][0]
    assert set(p["site_admin"]) == {"staff", "doors", "cards", "visitors"}
    assert [c["card_no"] for c in p["site_admin"]["cards"]] == [f"C{local.card}"]
    assert set(p["site_admin"]["cards"][0]) == {"ref", "card_no", "qr_ref"}
    assert "door 1" in [d["name"] for d in p["site_admin"]["doors"]] and "door 3" not in [d["name"] for d in p["site_admin"]["doors"]]
    with pytest.raises(Exception, match="permission denied"):
        local.w.job("SELECT fetch_rights(1,0,1)")


def test_stop_and_lift(local, refused):
    issuer, admin = local.staff(ISSUER_1), local.staff(ADMIN_A)
    assert local.w.door(OPS_DOOR, local.card) == "allow"
    local.web("SELECT stop_card(%s,%s,'found in the car park')", issuer, local.ref)
    assert local.w.door(OPS_DOOR, local.card) == "card_blocked"
    local.w.site.execute("SELECT apply_package(%s)", (json.dumps(local.w.job("SELECT fetch_package(1,0,1)")[0][0]),))      # even a full sync leaves the stop
    assert local.w.door(OPS_DOOR, local.card) == "card_blocked"
    with refused("Only an admin"):
        local.web("SELECT lift_card_stop(%s,%s,'the owner came back')", issuer, local.ref)
    with refused("already stopped"):
        local.web("SELECT stop_card(%s,%s,'once more please')", admin, local.ref)
    with refused("Give a reason"):
        local.web("SELECT lift_card_stop(%s,%s,' ')", admin, local.ref)
    local.web("SELECT lift_card_stop(%s,%s,'the owner came back')", admin, local.ref)
    assert local.w.door(OPS_DOOR, local.card) == "allow"
    assert local.events()[-2:] == ["card stopped", "card stop lifted"]


def test_lifting_cannot_open_what_central_closed(local, refused):
    """Central ends the card. Whatever is lifted here, the door stays shut."""
    local.web("SELECT stop_card(%s,%s,'reported lost')", local.staff(ISSUER_1), local.ref)
    local.w.admin(ISSUER_2, "SELECT end_card(%s,'lost')", local.card)
    local.w.sync()
    local.web("SELECT lift_card_stop(%s,%s,'the owner came back')", local.staff(ADMIN_A), local.ref)
    assert local.w.door(OPS_DOOR, local.card) == "card_not_valid"
    with refused("No such card"):
        local.web("SELECT stop_card(%s,%s,'reported lost')", local.staff(ISSUER_1), local.ref)


def test_stop_a_person_everywhere_here(local, refused):
    with refused("Only an admin"):
        local.web("SELECT stop_person(%s,%s,'threatened a guard')", local.staff(ISSUER_1), local.ref)
    local.web("SELECT stop_person(%s,%s,'threatened a guard')", local.staff(ADMIN_A), local.ref)
    assert {local.w.door(d, local.card) for d in (LOBBY_DOOR, OPS_DOOR)} == {"blocked"}
    person = local.own("SELECT person_ref FROM local_block")[0][0]
    local.web("SELECT lift_person_stop(%s,%s,'it was somebody else')", local.staff(ADMIN_B), person)
    assert local.w.door(OPS_DOOR, local.card) == "allow"


def test_nobody_decides_about_themselves(local, refused):
    """The issuer's own card, and a stopped member of staff, who loses the admin site as well."""
    own = local.own("SELECT person_ref FROM staff WHERE username = 'adm101'")[0][0]
    local.own("UPDATE local_card SET person_ref = %s", own)
    for sql in ("stop_card", "lift_card_stop", "stop_person"):
        with refused("yourself|your own card"):
            local.web(f"SELECT {sql}(%s,%s,'my own business')", local.staff(ADMIN_A), local.ref)
    local.web("SELECT stop_person(%s,%s,'left with the keys')", local.staff(ADMIN_B), local.ref)
    assert "adm101" not in dict(local.web("SELECT username, role FROM staff_now"))
    with refused("no longer work"):
        local.web("SELECT lift_person_stop(%s,%s,'let me in again')", local.staff(ADMIN_A), own)


def test_a_passkey_needs_a_code_from_someone_else(local, refused):
    admin, issuer = local.staff(ADMIN_A), local.staff(ISSUER_1)
    save = "SELECT save_passkey(%s,%s,'\\x02',0,'Key')"
    with refused("Start again"):
        local.web(save, issuer, b"id1")
    with refused("for themselves"):
        local.web("SELECT add_staff_code(%s,%s,%s,'passport')", admin, admin, CODE)
    with refused("Only an admin"):
        local.web("SELECT add_staff_code(%s,%s,%s,'passport')", issuer, admin, CODE)
    with refused("ID document"):
        local.web("SELECT add_staff_code(%s,%s,%s,'a friend')", admin, issuer, CODE)
    with refused("permission denied"):
        local.web("SELECT add_server_code('adm101',%s)", CODE)
    local.web("SELECT add_staff_code(%s,%s,%s,'passport')", admin, issuer, CODE)
    use = "SELECT use_staff_code('adm103',%s)"
    assert local.web(use, OTHER) == [(None,)]
    assert local.web(use, CODE) == [(issuer,)]
    assert local.web(use, CODE) == [(None,)]                                      # once
    local.web(save, issuer, b"id1")
    with refused("Start again"):
        local.web(save, issuer, b"id2")
    assert local.web("SELECT use_passkey('id1',5), use_passkey('id1',5)") == [(True, False)]        # a copied key


def test_five_wrong_tries_end_a_code(local):
    local.own("SELECT add_server_code('adm101',%s)", CODE)
    for _ in range(5):
        assert local.web("SELECT use_staff_code('adm101',%s)", OTHER) == [(None,)]
    assert local.web("SELECT use_staff_code('adm101',%s)", CODE) == [(None,)]
    assert local.events()[-1] == "code for a passkey ended"


def test_losing_the_right_removes_the_passkey(local):
    local.own("SELECT add_server_code('adm103',%s)", CODE)
    local.web("SELECT use_staff_code('adm103',%s)", CODE)
    local.web("SELECT save_passkey(%s,'id1','\\x02',0,'Key')", local.staff(ISSUER_1))
    local.w.sync()
    assert local.own("SELECT count(*) FROM staff_passkey") == [(1,)]              # an ordinary sync keeps it
    local.w.owner("UPDATE admin_account SET status = 'closed' WHERE id = 103")
    local.w.sync()
    assert local.own("SELECT count(*) FROM staff_passkey") == [(0,)]


def test_the_web_server_can_only_call_its_functions(local, refused):
    for sql in ("INSERT INTO local_right SELECT * FROM local_right", "UPDATE local_card SET valid_to = 'infinity'", "DELETE FROM local_card_block",
                "UPDATE staff_passkey SET sign_count = 0", "DELETE FROM staff_event", "SELECT * FROM staff_code", "SELECT apply_package('{}')",
                "SELECT apply_rights('{}')", "INSERT INTO staff SELECT * FROM staff", "UPDATE site_config SET synced_at = now()"):
        with refused("permission denied"):
            local.web(sql)


def test_the_staff_log_shows_a_change(local, refused):
    local.web("SELECT add_staff_event('adm101','signed in',E'a\\nb')")
    local.web("SELECT add_staff_event('adm101','signed out')")
    assert local.own("SELECT detail FROM staff_event WHERE seq = 1") == [("a b",)]
    assert local.web("SELECT first_broken_staff_event()") == [(None,)]
    for sql in ("DELETE FROM staff_event", "UPDATE staff_event SET who = 'x'", "TRUNCATE staff_event"):
        with refused("cannot be changed"):
            local.own(sql)
    local.own("ALTER TABLE staff_event DISABLE TRIGGER trg_protect")
    local.own("UPDATE staff_event SET who = 'somebody' WHERE seq = 1")
    assert local.web("SELECT first_broken_staff_event()") == [(1,)]


def test_owner_functions_at_the_site_are_safe(local):
    r = local.own("""SELECT p.proname, COALESCE(array_to_string(p.proconfig, ','), '') LIKE '%search_path=%', has_function_privilege('public', p.oid, 'execute')
                       FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef""")
    assert len(r) > 10 and all(path and not public for _, path, public in r)
