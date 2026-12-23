"""The issuing schedule: admins set the hours, the desk places people, and invitations."""
from __future__ import annotations

import uuid

import pytest

from conftest import ADMIN_A, ISSUER_1, ISSUER_2, NORA, NORTH, SAM, SITE_ADMIN, SOUTH

LUNCH = '[{"kind":"lunch","starts":"12:00","ends":"13:00"}]'
SAVE = "SELECT save_issuing_schedule(%s,%s,'Big day','Lobby',ARRAY[current_date+1,current_date+2],%s,%s,10,%s)"
BOOK = "SELECT book_card_time(%s,%s,%s,current_date+%s,%s,%s,%s,%s::smallint)"


@pytest.fixture
def plan(world):
    """A schedule at NORTH: tomorrow and the day after, 08 to 16, lunch at 12."""
    return world.admin(ADMIN_A, SAVE, None, NORTH, "08:00", "16:00", LUNCH)[0][0]


def book(world, plan, start, person=NORA, who=ISSUER_1, day=1, minutes=None, email=None):
    return world.admin(who, BOOK, uuid.uuid4(), plan, person, day, start, minutes, email, 1 if email else None)[0][0]


def test_admins_set_the_hours_and_the_desk_does_not(world, plan, refused):
    with refused("Only an admin"):
        world.admin(ISSUER_1, SAVE, None, NORTH, "08:00", "16:00", LUNCH)
    with refused("Only an admin"):
        world.admin(ISSUER_1, SAVE, plan, NORTH, "08:00", "16:00", LUNCH)
    with refused("not yours to delete"):
        world.admin(ISSUER_1, "SELECT delete_issuing_schedule(%s)", plan)
    with refused("Only an admin of the site"):
        world.admin(SITE_ADMIN, SAVE, None, NORTH, "08:00", "16:00", LUNCH)
    assert world.admin(SITE_ADMIN, "SELECT id FROM issuing_schedule") == []
    assert world.admin(ISSUER_1, "SELECT id FROM issuing_schedule") == [(plan,)]
    assert world.admin(SITE_ADMIN, SAVE, None, SOUTH, "08:00", "16:00", LUNCH)


@pytest.mark.parametrize("opens, closes, breaks, words", [
    ("16:00", "08:00", "[]", "check constraint"), ("08:03", "16:00", "[]", "check constraint"), ("08:00", "11:00", LUNCH, "within the opening hours"),
    ("12:00", "13:00", LUNCH, "no room"), ("08:00", "16:00", LUNCH[:-1] + ',{"kind":"break","starts":"12:30","ends":"13:30"}]', "not overlap")])
def test_impossible_hours_are_refused(world, refused, opens, closes, breaks, words):
    with refused(words):
        world.admin(ADMIN_A, SAVE, None, NORTH, opens, closes, breaks)


def test_the_desk_places_people(world, plan, refused):
    b = book(world, plan, "11:50")
    with refused("already has a time"):
        book(world, plan, "09:00")
    for start, minutes, words in (("11:45", 10, "taken"), ("11:55", 5, "taken"), ("12:55", 10, "not open"), ("15:50", 15, "not open"), ("09:01", 5, "check constraint")):
        with refused(words):
            book(world, plan, start, 104, minutes=minutes)
    with refused("not open"):
        book(world, plan, "09:00", 104, day=3)
    with refused("No such person"):
        book(world, plan, "09:00", SAM)
    with refused("own site"):
        book(world, plan, "09:00", SAM, ADMIN_A)
    with refused("No such booking"):
        world.admin(SITE_ADMIN, "SELECT remove_card_time(%s)", b)
    book(world, plan, "11:40", 104)                           # right before is free
    world.admin(ISSUER_2, "SELECT change_card_time(%s,current_date+2,'09:00',15)", b)
    book(world, plan, "11:50", 103)                           # and so is the old time


def test_no_change_of_hours_leaves_a_booked_person_outside(world, plan, refused):
    book(world, plan, "15:00")
    with refused("1 booked times do not fit"):
        world.admin(ADMIN_A, SAVE, plan, NORTH, "08:00", "15:00", "[]")
    world.admin(ADMIN_A, SAVE, plan, NORTH, "10:00", "15:10", "[]")


def test_hand_over_ends_the_time_and_the_holder_sees_only_their_own(world, plan):
    card = world.approved_card()
    b = book(world, plan, "09:00")
    mine = lambda person: world.run("web", person, "SELECT place FROM my_card_time()")
    assert mine(NORA) == [("Lobby",)] and mine(SAM) == []
    world.hand_over(card)
    assert world.owner("SELECT done_at IS NOT NULL FROM issuing_booking WHERE id = %s", b) == [(True,)] and mine(NORA) == []


def test_invitations(world, plan, refused):
    start, log = "SELECT start_invitation(%s)", "SELECT log_invitation(%s,'sent',null,current_date+1,'09:00',10,'Lobby')"
    told = lambda: world.owner("SELECT booking_told(b) FROM issuing_booking b")[0][0]
    b = book(world, plan, "09:00")
    with refused("address first"):
        world.admin(ISSUER_1, start, b)
    world.admin(ISSUER_1, "SELECT change_card_time(%s,current_date+1,'09:00',10,true,'\\x01',1::smallint)", b)
    for n in range(1, 6):
        assert world.admin(ISSUER_1, start, b) == [(n,)]
        with refused("already on its way"):
            world.admin(ISSUER_2, start, b)
        world.admin(ISSUER_1, log, b)
    with refused("5 mails"):
        world.admin(ISSUER_1, start, b)
    assert told()
    world.admin(ISSUER_1, "SELECT change_card_time(%s,current_date+1,'09:00',10,true,'\\x02',1::smallint)", b)
    assert not told()                                         # nobody at the new address has been told anything
    world.admin(ISSUER_1, "SELECT log_cancelled_invitation(%s,'sent',null)", NORTH)
    assert world.owner("SELECT kind, count(*) FROM mail_log GROUP BY 1 ORDER BY 1") == [("invitation", 5), ("invitation_cancelled", 1)]
    assert world.owner("SELECT count(*) FROM change_history WHERE table_name = 'issuing_booking' AND new_values ? 'email_enc'") == [(0,)]


def test_the_option_can_be_turned_off(world, plan, refused):
    world.admin(ADMIN_A, "SELECT set_site_policy(%s,%s)", NORTH, '{"issuing_schedule": false}')
    assert world.admin(ISSUER_1, "SELECT id FROM issuing_schedule") == []
    with refused("No such schedule"):
        book(world, plan, "09:00")
    world.admin(ADMIN_A, "UPDATE issuing_policy SET issuing_schedule = false")
    with refused("only be stricter"):
        world.admin(SITE_ADMIN, "SELECT set_site_policy(%s,%s)", SOUTH, '{"issuing_schedule": true}')
    world.admin(ADMIN_A, "SELECT set_site_policy(%s,%s)", NORTH, '{"issuing_schedule": true}')
    book(world, plan, "09:00")


def test_week_numbers(world, refused):
    """The same cases as in web/tests/test_schedule.py."""
    number = lambda d: world.admin(ISSUER_1, "SELECT week_number(%s::date)", d)[0][0]
    assert [number(d) for d in ("2026-12-23", "2027-01-03", "2027-01-04", "2024-12-30", "2023-01-01")] == [52, 53, 1, 1, 52]
    assert world.owner("SELECT count(*) FROM generate_series(date '2000-01-01', date '2040-12-31', interval '1 day') d WHERE week_number(d::date) <> extract(week FROM d)") == [(0,)]
    world.admin(ADMIN_A, "UPDATE issuing_policy SET week_start = 'sunday'")
    assert [number(d) for d in ("2027-01-03", "2027-01-02")] == [1, 52]
    world.admin(ADMIN_A, "UPDATE issuing_policy SET week_start = 'saturday'")
    assert number("2027-01-02") == 1
    with refused("check constraint"):
        world.admin(ADMIN_A, "UPDATE issuing_policy SET week_start = 'friday'")


def test_old_schedules_are_deleted(world, plan):
    book(world, plan, "09:00")
    world.owner("UPDATE issuing_schedule SET days = ARRAY[current_date - 29]")
    assert world.job("SELECT delete_old_schedules()") == [(0,)]
    world.owner("UPDATE issuing_schedule SET days = ARRAY[current_date - 32]")
    assert world.job("SELECT delete_old_schedules()") == [(1,)] and world.owner("SELECT 1 FROM issuing_booking") == []
