"""Consent by link and by reply, and what shows that somebody else than the holder has answered."""
from __future__ import annotations

import hashlib

import pytest

from conftest import ADMIN_A, ISSUER_1, NORA

DESK, PHONE = "192.0.2.1", "198.51.100.7"
ANSWER = "SELECT answer_consent_by_link(%s,true,true,'v1','sv','{}',%s)"


def digest(text: str) -> bytes:
    return hashlib.sha256(text.encode()).digest()


@pytest.mark.parametrize("actor, address, expected", [(0, PHONE, None), (0, DESK, "address"), (NORA, PHONE, None), (106, PHONE, "signed_in")])
def test_link_used_by_someone_else_is_marked(world, actor, address, expected):
    card, link = world.approved_card(), digest("secret")
    world.admin(ISSUER_1, "SELECT new_consent_link(%s,%s,%s)", card, link, DESK)
    assert world.run("scan", actor, "SELECT link_doubt(%s,%s)", link, address) == [(expected,)]
    world.run("scan", actor, ANSWER, link, address)
    assert world.owner("SELECT gdpr, how, by_other FROM card_consent WHERE card_id = %s", card) == [(True, "link", expected)]


def test_link_and_answers_are_protected(world, refused):
    card, link = world.approved_card(), digest("secret")
    world.admin(ISSUER_1, "SELECT new_consent_link(%s,%s,%s)", card, link, DESK)
    with refused("does not work"):
        world.run("scan", 0, ANSWER, digest("a guess"), PHONE)
    world.run("scan", 0, ANSWER, link, PHONE)
    with refused("never changed"):                            # not even by the owner of the table
        world.owner("UPDATE card_consent SET gdpr = false")
    world.admin(ISSUER_1, "SELECT end_card(%s,'cancelled')", card)
    with refused("does not work"):
        world.run("scan", 0, ANSWER, link, PHONE)


@pytest.fixture
def mailed(world):
    """A card whose holder has been asked by e-mail, with consent by reply turned on."""
    world.admin(ADMIN_A, """UPDATE consent_reply_mail SET enabled = true, address = 'x@example.com', host = 'imap.example.com', username = 'x',
                            password_enc = '\\x01', key_id = 1""")
    card = world.approved_card()
    world.admin(ISSUER_1, "SELECT new_consent_reply_ref(%s,%s,%s,'v1','{}','{\"a\": 1}')", card, digest("ref"), digest("holder"))
    return card


def test_reply_counts_only_from_the_right_address(world, mailed, refused):
    reply = "SELECT answer_consent_by_reply(%s,%s,true,true,'sv')"
    wait = lambda: world.admin(ISSUER_1, "SELECT unclear, other_sender FROM consent_reply_wait(%s)", mailed)
    with refused("does not work"):
        world.job(reply, digest("ref"), digest("someone else"))
    assert world.job("SELECT consent_reply_from_other(%s)", digest("ref")) == [(mailed,)]
    assert world.job("SELECT consent_reply_from_other(%s)", digest("wrong")) == [(None,)]
    assert wait() == [(0, 1)]                                 # the desk is told
    assert world.job(reply, digest("ref"), digest("holder")) == [("saved",)]
    assert wait() == []
    assert world.job(reply, digest("ref"), digest("holder")) == [("not_counted",)]        # a yes counts once
