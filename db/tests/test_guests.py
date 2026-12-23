"""Guests: registered, let in, stopped, checked out and deleted."""
from __future__ import annotations

import uuid

import pytest

from conftest import ISSUER_1, ISSUER_2, LOBBY_DOOR, NORA, OPS_DOOR, SAM

ANSWER = "SELECT answer_visit(%s,%s)"
CHECK_OUT = "SELECT check_out_guest(%s,%s)"


def later(world, sql: str, *args) -> None:
    """Change rows as if time had passed, without the triggers that protect them."""
    for on in ("DISABLE", "ENABLE"):
        for t in ("issued_card", "credential", "guest_visit"):
            world.owner(f"ALTER TABLE {t} {on} TRIGGER USER")
        if on == "DISABLE":
            world.owner(sql, *args)


def test_guest_gets_only_the_zones_of_the_visit(world, refused):
    world.connect_site()
    with refused("."):
        world.guest(zones="{3}")                              # Operations is not for guests
    card = world.guest_card(world.guest())
    world.sync()
    assert (world.door(LOBBY_DOOR, card), world.door(OPS_DOOR, card)) == ("allow", "no_right")


def test_second_person_approves_a_guests_card(world, refused):
    visit, card = world.guest(), world.new_id()
    world.admin(ISSUER_1, "SELECT order_guest_card(%s,%s,'G1',%s,1,'\\x01',1::smallint)", card, card, visit)
    with refused("."):
        world.admin(ISSUER_1, "SELECT approve_card(%s)", card)
    world.admin(ISSUER_2, "SELECT approve_card(%s)", card)


def test_card_stops_when_the_host_does_not_know_the_guest(world, refused):
    world.connect_site()
    visit = world.guest()
    card = world.guest_card(visit)
    world.sync()
    world.job("SELECT * FROM next_sync_job()")
    with refused("."):
        world.run("web", SAM, ANSWER, visit, False)           # only the host answers
    world.run("web", NORA, ANSWER, visit, False)
    world.sync()
    assert world.door(LOBBY_DOOR, card) in ("card_blocked", "card_not_valid")
    # The guest still has the card and is still here, so the desk asks for it back
    assert world.status(card) == ("ended", "cancelled")
    assert world.owner("SELECT visit_status(%s)", visit) == [("on_site",)]
    world.admin(ISSUER_2, CHECK_OUT, visit, True)
    assert world.owner("SELECT card_returned FROM guest_visit WHERE id = %s", visit) == [(True,)]


def test_guest_whose_card_is_lost_is_still_on_site(world):
    visit = world.guest()
    card = world.guest_card(visit)
    world.admin(ISSUER_1, "SELECT end_card(%s,'lost')", card)
    assert world.owner("SELECT visit_status(%s)", visit) == [("on_site",)]
    world.admin(ISSUER_2, CHECK_OUT, visit, False)
    assert world.status(card) == ("ended", "lost")


@pytest.mark.parametrize("returned", [True, False])
def test_overdue_guest_is_checked_out_after_the_card_expired(world, returned):
    visit = world.guest()
    card = world.guest_card(visit)
    world.owner("UPDATE guest_policy SET guest_scan = true")
    later(world, "UPDATE issued_card SET valid_from=now()-interval '2 days', valid_to=now()-interval '1 hour', handed_over_at=now()-interval '2 days' WHERE id=%s", card)
    later(world, "UPDATE guest_visit SET first_day=current_date-2, ends=now()-interval '1 hour', arrived_at=now()-interval '2 days' WHERE id=%s", visit)
    world.job("SELECT end_expired_cards()")
    assert world.admin(ISSUER_2, "SELECT visit_to_check_out(%s)", world.qr(card)) == [(visit,)]
    world.admin(ISSUER_2, CHECK_OUT, visit, returned)
    assert world.status(card)[1] == ("returned" if returned else "lost")
    assert world.owner("SELECT card_returned FROM guest_visit WHERE id = %s", visit) == [(returned,)]


def test_guest_is_deleted_when_the_time_is_up(world):
    visit = world.guest()
    card = world.guest_card(visit)
    person = world.owner("SELECT person_id FROM issued_card WHERE id = %s", card)[0][0]
    world.admin(ISSUER_2, CHECK_OUT, visit, True)
    world.job("SELECT delete_old_guests()")
    name = "SELECT length(name_enc) > 0 FROM person WHERE id = %s"
    assert world.owner(name, person) == [(True,)]             # kept for the days that the host chose
    later(world, "UPDATE guest_visit SET ended_at = now() - interval '40 days'")
    world.job("SELECT delete_old_guests()")
    assert world.owner(name, person) == [(False,)]            # shown as "Deleted guest"
    assert world.owner("SELECT 1 FROM issued_card WHERE id = %s", card) == []
