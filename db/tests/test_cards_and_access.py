"""The life of a card, who may give access, and what the doors at a site answer."""
from __future__ import annotations

import pytest

from conftest import (ADMIN_A, COMMON, ISSUER_1, ISSUER_2, LOBBY_DOOR, N_PARKING, NORA, NORTH, OPS, OPS_DOOR, PARKING, SECRET_DOOR, SITE_ADMIN, SOUTH)

ASK = "SELECT request_limited_access(%s,%s,%s,%s)"
DECIDE = "SELECT decide_limited_access(%s,%s)"


# ---- cards
def test_card_from_order_to_hand_over(world, refused):
    card = world.approved_card()
    assert world.admin(ISSUER_2, "SELECT card_print_data(%s)", card)
    world.admin(ISSUER_2, "SELECT card_produced(%s,'\\x11',1::smallint)", card)
    with refused("has not consented to"):
        world.admin(ISSUER_2, "SELECT hand_over_card(%s,'passport')", card)
    world.admin(ISSUER_1, "SELECT answer_consent(%s,true,true,'v1','sv','{}')", card)
    world.admin(ISSUER_2, "SELECT hand_over_card(%s,'passport')", card)
    assert world.status(card) == ("active", None)
    assert world.run("scan", 0, "SELECT scan_card(%s)", world.qr(card))


def test_second_person_approves_a_card(world, refused):
    card = world.new_id()
    world.admin(ISSUER_1, "SELECT add_photo(%s,gen_random_uuid(),%s,'\\x00',1::smallint,'camera')", card, NORA)
    world.admin(ISSUER_1, "SELECT order_card(%s,%s,'C1',%s,1,%s,'\\x01',1::smallint)", card, card, NORA, card)
    with refused("."):
        world.admin(ISSUER_1, "SELECT approve_card(%s,%s)", card, card)
    with refused("."):                                        # the picture that was seen must be named
        world.admin(ISSUER_2, "SELECT approve_card(%s)", card)
    assert world.status(card)[0] == "ordered"


def test_admin_rights_need_the_admin_login_and_a_session(world, refused):
    card = world.approved_card()
    with refused("."):                                        # an admin's number, but through the ordinary login
        world.run("web", ISSUER_2, "SELECT approve_card(%s)", card)
    with refused("."):
        world.run("portal", 9, ASK, NORA, COMMON, NORTH, 30)
    with refused("permission denied"):                        # the public scan page never gets the staff's view
        world.run("scan", 0, "SELECT scan_card_staff(%s)", world.qr(card))


def test_blocked_person_gets_neither_card_nor_access(world, refused):
    world.card()
    with refused("."):                                        # an issuer cannot block
        world.admin(ISSUER_1, "SELECT set_block(%s,null,true,'reason')", NORA)
    world.admin(ADMIN_A, "SELECT set_block(%s,null,true,'reason')", NORA)
    with refused("(?i)block"):
        world.approved_card()
    with refused("(?i)block"):
        world.admin(ISSUER_1, ASK, NORA, COMMON, NORTH, 30)
    world.admin(ADMIN_A, "SELECT set_block(%s,null,false)", NORA)
    world.admin(ISSUER_1, ASK, NORA, COMMON, NORTH, 30)


# ---- access given by an issuer
def test_issuer_gives_access_only_with_a_second_person(world, refused):
    world.card()
    with refused("row-level security"):
        world.admin(ISSUER_1, """INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by)
                                 VALUES (%s,%s,%s,now(),now()+interval '1 day',%s)""", NORA, COMMON, NORTH, ISSUER_1)
    q = world.admin(ISSUER_1, ASK, NORA, COMMON, NORTH, 200)[0][0]
    with refused("."):
        world.admin(ISSUER_1, DECIDE, q, True)
    world.admin(ISSUER_2, DECIDE, q, True)
    assert world.owner("SELECT zone_id FROM access_right WHERE person_id = %s AND revoked_at IS NULL", NORA) == [(COMMON,)]


@pytest.mark.parametrize("zone, place", [(OPS, NORTH), (COMMON, SOUTH)])
def test_issuer_cannot_ask_outside_their_zones_or_site(world, refused, zone, place):
    world.card()
    with refused("."):
        world.admin(ISSUER_1, ASK, NORA, zone, place, 30)


def test_issuers_access_follows_the_card(world, refused):
    with refused("(?i)card"):                                 # no card, no access
        world.admin(ISSUER_1, ASK, NORA, COMMON, NORTH, 200)
    card = world.approved_card(days=20)
    q = world.admin(ISSUER_1, ASK, NORA, COMMON, NORTH, 200)[0][0]
    world.admin(ISSUER_2, DECIDE, q, True)
    assert world.owner("""SELECT r.valid_to = c.valid_to FROM access_right r JOIN issued_card c ON c.person_id = r.person_id
                           WHERE c.id = %s""", card) == [(True,)]
    q = world.admin(ISSUER_1, ASK, NORA, PARKING, N_PARKING, 10)[0][0]
    world.admin(ISSUER_1, "SELECT end_card(%s,'cancelled')", card)
    with refused("(?i)card"):                                 # the card ended while the request waited
        world.admin(ISSUER_2, DECIDE, q, True)
    world.admin(ISSUER_2, DECIDE, q, False)


# ---- stop a card at the desk
END = "SELECT end_card(%s,%s)"


def test_card_in_use_is_stopped_as_lost_or_stolen(world, refused):
    card = world.card()
    with refused("A card in use"):
        world.admin(ISSUER_1, END, card, "cancelled")
    with refused("A card in use"):
        world.admin(ISSUER_1, END, card, None)
    with refused("."):                                        # SITE_ADMIN looks after the other site
        world.admin(SITE_ADMIN, END, card, "lost")
    world.admin(ISSUER_1, END, card, "stolen")
    with refused("already ended"):
        world.admin(ISSUER_1, END, card, "lost")
    assert world.status(card) == ("ended", "stolen")


def test_card_on_its_way_can_only_be_cancelled(world, refused):
    card = world.approved_card()
    with refused("only be cancelled"):
        world.admin(ISSUER_1, END, card, "lost")
    world.admin(ISSUER_1, END, card, "cancelled")
    assert world.status(card) == ("ended", "cancelled")


def test_issuer_cannot_cancel_a_held_card(world, refused):
    """Otherwise the hold could be avoided: cancel the card, and order it again without the hold."""
    card = world.new_id()
    world.admin(ISSUER_1, "SELECT add_photo(%s,gen_random_uuid(),%s,'\\x00',1::smallint,'camera')", card, NORA)
    world.admin(ISSUER_1, "SELECT order_card(%s,%s,'C1',%s,1,%s,'\\x01',1::smallint)", card, card, NORA, card)
    world.admin(ISSUER_1, "SELECT add_card_note(%s,'Came with the ID of someone else',false,true)", card)
    for issuer in (ISSUER_1, ISSUER_2):
        with refused("held"):
            world.admin(issuer, END, card, "cancelled")
    world.admin(ADMIN_A, END, card, "cancelled")
    assert world.status(card) == ("ended", "cancelled")


# ---- doors
def test_doors_follow_access_and_a_lost_card(world):
    world.connect_site()
    world.admin(ADMIN_A, """INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by)
                            VALUES (%s,%s,%s,now(),now()+interval '100 days',%s)""", NORA, OPS, NORTH, ADMIN_A)
    card = world.card()
    assert world.sync() > 0
    assert world.door(OPS_DOOR, card) == "allow"
    assert world.door(SECRET_DOOR, card, (2,)) == "no_right"
    world.approved_card()                                     # a new one on its way does not keep the lost one alive
    world.job("SELECT * FROM next_sync_job()")
    world.admin(ISSUER_2, "SELECT end_card(%s,'lost')", card)
    assert "block" in str(world.job("SELECT * FROM next_sync_job()"))      # stops go before everything else
    world.sync()
    assert world.door(OPS_DOOR, card) in ("card_blocked", "card_not_valid")
    assert world.door(LOBBY_DOOR, card) in ("card_blocked", "card_not_valid")
