"""Visitor cards at a site that has lost central: only prepared cards, only common areas, two people, 12 hours, and a review afterwards."""
from __future__ import annotations

import json

import pytest

from conftest import ADMIN_A, ADMIN_B, ISSUER_1, ISSUER_2, LOBBY_DOOR, NORTH, OPS_DOOR, SECRET_DOOR, SITE_ADMIN, SOUTH
from test_site_admin import Local

QR = "AB" * 12


class Desk(Local):
    """The site's web server, with one visitor card and no contact with central for an hour."""

    def __init__(self, world):
        super().__init__(world)
        self.visitor = world.admin(ADMIN_A, "SELECT add_visitor_card(%s,'V-001',%s)", NORTH, QR)[0][0]
        world.sync()
        self.lose()

    def lose(self, ago="1 hour"):
        self.own("UPDATE site_contact SET last_ok = now() - %s::interval", ago)

    def register(self, by=ISSUER_1, card=None, name="Eva Test", informed=True):
        return self.web("SELECT register_visit(%s,%s,%s,'Nora Test',%s)", self.staff(by), card or self.visitor, name, informed)[0][0]

    def approve(self, visit, by=ISSUER_2):
        self.web("SELECT approve_visit(%s,%s)", self.staff(by), visit)

    def door(self, door):
        point = self.w.owner("SELECT public_ref FROM access_point WHERE id = %s", door)[0][0]
        return self.own("SELECT check_card(%s,%s)", point, self.visitor)[0][0]

    def send(self):
        """What the site program and the application do with the visits. Returns how many there were."""
        visits = self.own("SELECT visits_to_send()")[0][0]
        for v in visits:
            self.w.job("""SELECT save_site_visit(1,%s,%s,%s,%s,1::smallint,%s,%s,to_timestamp(%s),to_timestamp(%s),to_timestamp(%s),%s)""", v["ref"], v["card"],
                       v["name"].encode(), v["host"].encode(), v["made_by"], v["approved_by"], v["from"], v["to"], v["ended"], v["returned"])
        self.own("SELECT visits_sent(%s)", json.dumps(visits))
        return len(visits)


@pytest.fixture
def desk(world):
    return Desk(world)


def test_two_people_and_common_areas_only(desk, refused):
    assert desk.door(LOBBY_DOOR) == "card_not_valid"                 # a blank card opens nothing
    v = desk.register()
    assert desk.door(LOBBY_DOOR) == "card_not_valid"                 # nor one that waits for the second person
    with refused("Someone else must approve"):
        desk.approve(v, ISSUER_1)
    desk.approve(v)
    assert [desk.door(d) for d in (LOBBY_DOOR, OPS_DOOR, SECRET_DOOR)] == ["allow", "no_right", "no_right"]
    assert desk.own("SELECT person_ref FROM site_event ORDER BY seq DESC LIMIT 1") == [(v,)]
    assert desk.own("SELECT first_broken_event(), first_broken_staff_event()") == [(None, None)]
    assert "Eva" not in str(desk.own("SELECT * FROM staff_event"))
    desk.own("UPDATE visit SET valid_from = now() - interval '13 hours', valid_to = now() - interval '1 hour'")
    assert desk.door(LOBBY_DOOR) == "card_expired"


def test_only_while_central_cannot_be_reached(desk, refused):
    v = desk.register()
    desk.own("SELECT contact_ok()")
    with refused("can be reached"):
        desk.approve(v)
    with refused("can be reached"):
        desk.register()
    desk.web("SELECT end_visit(%s,%s,true)", desk.staff(ISSUER_1), v)              # ending always works
    assert desk.own("SELECT name, host FROM visit") == [(None, None)] and desk.send() == 0          # never approved, so nothing to tell


def test_what_the_desk_must_do(desk, refused):
    with refused("Check the visitor's ID"):
        desk.register(informed=False)
    with refused("visitor's name"):
        desk.register(name=" \n ")
    with refused("not one of the visitor cards"):
        desk.register(card=desk.ref)
    desk.register()
    with refused("in use or missing"):
        desk.register()
    desk.own("UPDATE visit SET made_at = now() - interval '2 hours'")
    with refused("more than an hour"):
        desk.approve(desk.own("SELECT visit_ref FROM visit")[0][0])


def test_central_decides_who_and_whether_two_are_needed(desk, refused):
    desk.w.owner("UPDATE guest_policy SET issuer_guests = false")
    desk.w.owner("UPDATE approval_policy SET second_approver = false WHERE code = 'guest'")
    desk.w.sync()
    desk.lose()
    with refused("Ask an admin"):
        desk.register()
    desk.register(ADMIN_B)
    assert desk.door(LOBBY_DOOR) == "allow"
    # Again and again: one in fifty was refused, when the start and the end of the 12 hours read the clock separately
    desk.own(f"""DO $$ BEGIN FOR i IN 1..300 LOOP
        PERFORM end_visit('{desk.staff(ADMIN_B)}', (SELECT visit_ref FROM visit WHERE ended_at IS NULL), true);
        PERFORM register_visit('{desk.staff(ADMIN_B)}', '{desk.visitor}', 'Eva Test', 'Nora Test', true); END LOOP; END $$""")


def test_the_limits_of_the_door_and_a_retired_card_still_count(desk):
    desk.approve(desk.register())
    desk.own("ALTER TABLE site_config DISABLE TRIGGER ALL")
    desk.own("UPDATE site_config SET synced_at = now() - interval '25 hours'")
    assert desk.door(LOBBY_DOOR) == "data_too_old"
    desk.w.admin(ADMIN_A, "SELECT retire_visitor_card(%s)", desk.visitor)
    desk.w.sync()
    assert desk.door(LOBBY_DOOR) == "card_not_valid"


def test_a_missing_card_is_not_used_again(desk, refused):
    v = desk.register()
    desk.approve(v)
    desk.web("SELECT end_visit(%s,%s,false)", desk.staff(ISSUER_1), v)
    assert desk.door(LOBBY_DOOR) == "card_not_valid"
    with refused("in use or missing"):
        desk.register()


def test_review_in_central(desk, refused):
    v = desk.register(ADMIN_B)
    desk.approve(v)
    assert (desk.send(), desk.send()) == (1, 0)
    assert desk.own("SELECT name FROM visit") == [("Eva Test",)]                     # the visitor is still here
    desk.web("SELECT end_visit(%s,%s,true)", desk.staff(ISSUER_1), v)
    assert desk.send() == 1 and desk.own("SELECT name, host FROM visit") == [(None, None)]
    review = "SELECT review_site_visit(%s,%s,%s)"
    for who, words in ((ISSUER_2, "No right"), (SITE_ADMIN, "No right"), (ADMIN_B, "Someone else")):
        with refused(words):
            desk.w.admin(who, review, v, True, None)
    with refused("what was not in order"):
        desk.w.admin(ADMIN_A, review, v, False, "")
    desk.w.admin(ADMIN_A, review, v, True, None)
    with refused("already been reviewed"):
        desk.w.admin(ADMIN_A, review, v, True, None)
    assert desk.w.admin(ADMIN_A, "SELECT returned, in_order FROM site_visit") == [(True, True)]
    assert desk.w.admin(SITE_ADMIN, "SELECT count(*) FROM site_visit") == [(0,)]     # another site
    desk.w.owner("UPDATE site_visit SET valid_from = now() - interval '32 days', valid_to = now() - interval '31 days', ended_at = now() - interval '31 days', reviewed_by = NULL, reviewed_at = NULL, in_order = NULL")
    assert desk.w.job("SELECT delete_old_site_visits()") == [(1,)]
    assert desk.w.owner("SELECT count(*) FROM security_event WHERE event = 'offline visit deleted without a review'") == [(1,)]


def test_central_keeps_the_cards(desk, refused):
    add = "SELECT add_visitor_card(%s,%s,%s)"
    with refused("No right"):
        desk.w.admin(ISSUER_1, add, NORTH, "V-002", "CD" * 12)
    with refused("No right"):
        desk.w.admin(SITE_ADMIN, add, NORTH, "V-002", "CD" * 12)
    with refused("in use"):
        desk.w.admin(ADMIN_A, add, NORTH, f"C{desk.card}", "CD" * 12)
    other = desk.w.admin(ADMIN_A, add, SOUTH, "V-002", "CD" * 12)[0][0]
    with refused("Not a visitor card of this site"):
        desk.w.job("SELECT save_site_visit(1,gen_random_uuid(),%s,'x','x',1::smallint,'a',null,now(),now()+interval '1 hour',null,null)", other)
    with refused("permission denied"):
        desk.web("SELECT visits_to_send()")
    with refused("permission denied"):
        desk.web("INSERT INTO visit SELECT * FROM visit")
