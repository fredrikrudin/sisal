"""The agreement of a whole organisation, and consents that are shown but need not be ticked."""
from __future__ import annotations

import hashlib
import uuid

import pytest

from conftest import ADMIN_A, ISSUER_1, ISSUER_2, NORA, SAM, SITE_ADMIN

OWN, PARTNER = 1, 2
ACCEPT = "SELECT accept_org_agreement(%s,'v1','sv','{\"a\": 1}','{\"b\": 1}',%s,'\\x01',1::smallint,'CEO','Contract 14')"
ANSWER = "SELECT answer_consent(%s,%s,%s,'v1','sv','{}')"
READ = "SELECT read_consent(%s,'v1','sv','{}')"


@pytest.fixture
def orgs(world):
    """The own company and a partner. accept() is an admin entering an agreement."""
    world.owner("INSERT INTO organisation (id) VALUES (1), (2)")
    world.accept = lambda org=OWN: world.admin(ADMIN_A, ACCEPT, org, uuid.uuid4())
    return world


def produced(world, org=OWN):
    """A printed card for NORA, who belongs to the organisation."""
    card = world.approved_card()
    world.admin(ISSUER_2, "SELECT card_produced(%s,%s,1::smallint)", card, b"key %d" % card)
    if org:
        world.admin(ISSUER_1, "SELECT set_card_org(%s,%s)", card, org)
    return card


def give(world, card):
    world.admin(ISSUER_2, "SELECT hand_over_card(%s,'passport')", card)
    return world.status(card)[0]


def last(world, card):
    return world.owner("SELECT gdpr, ssl, withdrawn, unticked FROM card_consent WHERE card_id = %s ORDER BY id DESC LIMIT 1", card)[0]


def test_who_may_sign(orgs, refused):
    for actor in (SITE_ADMIN, ISSUER_1):
        with refused("Not allowed to sign"):
            orgs.admin(actor, ACCEPT, OWN, uuid.uuid4())
    with refused("Not allowed"):
        orgs.admin(SITE_ADMIN, "SELECT set_org_signer(2,106,true)")
    with refused("Not allowed to sign"):
        orgs.run("web", SAM, ACCEPT, PARTNER, uuid.uuid4())
    orgs.admin(ADMIN_A, "SELECT set_org_signer(2,106,true)")
    orgs.run("web", SAM, ACCEPT, PARTNER, uuid.uuid4())
    with refused("Not allowed to sign"):                       # only for the own organisation
        orgs.run("web", SAM, ACCEPT, OWN, uuid.uuid4())
    assert orgs.run("web", SAM, "SELECT what, how FROM org_agreement") == [("accepted", "portal")]
    assert orgs.run("web", NORA, "SELECT 1 FROM org_agreement") == []
    orgs.admin(ADMIN_A, "SELECT set_org_signer(2,106,false)")
    with refused("Not allowed to sign"):
        orgs.run("web", SAM, "SELECT end_org_agreement(2)")
    with refused("never changed"):
        orgs.owner("DELETE FROM org_agreement")


def test_covered_card_does_not_wait_for_the_gdpr_tick(orgs, refused):
    orgs.accept()
    card = produced(orgs)
    with refused("not consented to: ssl"):                     # security vetting is never covered
        give(orgs, card)
    orgs.admin(ISSUER_1, ANSWER, card, False, True)
    assert last(orgs, card) == (False, True, False, ["gdpr"])  # a no, but not a refusal
    assert give(orgs, card) == "active"
    assert orgs.owner("SELECT agreement_id IS NOT NULL FROM card_org WHERE card_id = %s", card) == [(True,)]
    assert orgs.owner("SELECT 1 FROM consent_to_follow_up") == []
    assert orgs.run("web", NORA, "SELECT org_id, status FROM card_agreement(%s)", card) == [(OWN, "accepted")]
    assert orgs.run("web", SAM, "SELECT 1 FROM card_agreement(%s)", card) == []
    with refused("already handed over"):
        orgs.admin(ISSUER_1, "SELECT set_card_org(%s,2)", card)


@pytest.mark.parametrize("org", [None, PARTNER])
def test_agreement_of_another_organisation_covers_nobody(orgs, refused, org):
    orgs.accept()
    card = produced(orgs, org)
    orgs.admin(ISSUER_1, ANSWER, card, False, True)
    assert last(orgs, card)[3] == []
    with refused("not consented to: gdpr"):
        give(orgs, card)


def test_ended_agreement_covers_nobody(orgs, refused):
    with refused("no agreement to end"):
        orgs.admin(ADMIN_A, "SELECT end_org_agreement(1)")
    orgs.accept()
    card = produced(orgs)
    orgs.admin(ISSUER_1, ANSWER, card, False, True)
    orgs.admin(ADMIN_A, "SELECT end_org_agreement(1)")
    with refused("not consented to: gdpr"):
        give(orgs, card)


def test_nothing_required_but_the_text_must_be_shown(orgs, refused):
    orgs.admin(ADMIN_A, "UPDATE consent_policy SET ssl_required = false")
    card = produced(orgs)
    with refused("Say yes or no"):                             # gdpr is still required
        orgs.admin(ISSUER_1, READ, card)
    orgs.accept()
    with refused("not been shown"):
        give(orgs, card)
    with refused("Not allowed"):
        orgs.run("web", SAM, "SELECT note_consent_shown(%s)", card)
    orgs.run("web", NORA, READ, card)
    assert last(orgs, card) == (False, False, False, ["gdpr", "ssl"]) and give(orgs, card) == "active"
    assert orgs.owner("SELECT 1 FROM consent_to_follow_up") == []
    orgs.run("web", NORA, ANSWER, card, False, False)          # "I do not consent" is a refusal
    assert last(orgs, card)[3] == [] and len(orgs.owner("SELECT 1 FROM consent_to_follow_up")) == 1
    with refused("Say yes or no"):                             # and cannot be read away
        orgs.run("web", NORA, READ, card)


@pytest.mark.parametrize("address, shown", [("192.0.2.1", False), ("198.51.100.7", True)])
def test_link_counts_as_shown_unless_the_admin_opened_it(orgs, address, shown):
    card, link = produced(orgs), hashlib.sha256(b"secret").digest()
    orgs.admin(ISSUER_1, "SELECT new_consent_link(%s,%s,'192.0.2.1')", card, link)
    orgs.run("scan", 0, "SELECT note_consent_shown_by_link(%s,%s)", link, address)
    assert bool(orgs.owner("SELECT 1 FROM card_consent_shown WHERE card_id = %s", card)) is shown


def test_guest_belongs_to_no_organisation(orgs, refused):
    card, visit = orgs.new_id(), orgs.guest()
    orgs.admin(ISSUER_1, "SELECT order_guest_card(%s,%s,%s,%s,1,'\\x01',1::smallint)", card, card, f"G{card}", visit)
    with refused("belongs to no organisation"):
        orgs.admin(ISSUER_2, "SELECT set_card_org(%s,1)", card)
