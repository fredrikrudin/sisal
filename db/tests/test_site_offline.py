"""Sites without contact: states and alarms, stopped cards that a site does not know about, coming back, and what the site does by itself."""
from __future__ import annotations

import json

import pytest
from conftest import ADMIN_A, ISSUER_1, LOBBY_DOOR, NORA, NORTH, SITE_ADMIN

OTHER = 102                                           # another employee at NORTH
RIGHT = """INSERT INTO access_right (person_id, zone_id, location_id, valid_from, valid_to, approved_by)
           VALUES (%s,1,10,now()-interval '1 hour',now()+interval '5 days',101)"""


@pytest.fixture
def north(world):
    """The server at NORTH is attached and up to date, and NORA has a card for the lobby."""
    world.connect_site()
    world.owner(RIGHT, NORA)
    world.nora = world.card()
    synced(world)
    assert world.door(LOBBY_DOOR, world.nora) == "allow"
    return world


def synced(w, stops=None):
    """One whole round, as the application and the site program do it."""
    w.job("SELECT site_seen(1)")
    w.sync()
    w.job("SELECT site_synced(1,%s)", json.dumps(w.site.execute("SELECT site_report()").fetchone()[0]))
    if stops is not None:
        w.job("SELECT save_site_stops(1,%s)", json.dumps(stops))


def quiet(w, time):
    """The last contact was this long ago."""
    w.owner("ALTER TABLE site_node DISABLE TRIGGER trg_up_to_date")
    w.owner("UPDATE site_node SET seen_at = now()-%s::interval, synced_at = now()-%s::interval, fetched_at = now()-%s::interval", time, time, time)
    w.owner("ALTER TABLE site_node ENABLE TRIGGER trg_up_to_date")


def state(w):
    return w.owner("SELECT site_contact_state(1)")[0][0]


def events(w, text):
    return [e for e, in w.owner("SELECT event FROM security_event WHERE event LIKE %s ORDER BY seq", f"%{text}%")]


def open_cards(w):
    return w.owner("SELECT * FROM site_open_cards(1)")


@pytest.mark.parametrize("time, expected", [("20 seconds", "online"), ("6 minutes", "late"), ("16 minutes", "offline"), ("5 hours", "down")])
def test_the_states(north, time, expected):
    quiet(north, time)
    assert state(north) == expected
    assert north.admin(ADMIN_A, "SELECT state FROM site_servers()") == [(expected,)]
    assert north.admin(SITE_ADMIN, "SELECT state FROM site_servers()") == []         # looks after SOUTH only


def test_the_alarm_is_raised_once_and_ends(north):
    quiet(north, "20 minutes")
    assert north.job("SELECT watch_sites(now())") == [(0,)]                          # central has just started
    assert north.job("SELECT watch_sites()") == [(1,)] and north.job("SELECT watch_sites()") == [(0,)]
    synced(north)
    north.job("SELECT watch_sites()")
    assert events(north, "a site is") == ["a site is offline", "a site is back"]


def test_a_planned_outage_is_quiet(north, refused):
    with refused("Not allowed"):
        north.admin(SITE_ADMIN, "SELECT plan_site_outage(10,2,'moving the server')")
    with refused("briefly why"):
        north.admin(ADMIN_A, "SELECT plan_site_outage(10,2)")
    with refused("1 to 72"):
        north.admin(ADMIN_A, "SELECT plan_site_outage(10,100,'moving the server')")
    north.admin(ADMIN_A, "SELECT plan_site_outage(10,2,'moving the server')")
    quiet(north, "20 minutes")
    north.admin(ISSUER_1, "SELECT end_card(%s,'stolen')", north.nora)
    assert north.job("SELECT watch_sites()") == [(1,)]                               # only about the card
    north.admin(ADMIN_A, "SELECT plan_site_outage(10,0)")
    assert north.job("SELECT watch_sites()") == [(1,)] and events(north, "a site is") == ["a site is offline"]


def test_a_card_stopped_while_the_site_is_offline(north, refused):
    assert open_cards(north) == []
    quiet(north, "20 minutes")
    north.admin(ISSUER_1, "SELECT end_card(%s,'stolen')", north.nora)
    assert north.door(LOBBY_DOOR, north.nora) == "allow"                             # the site cannot know
    (site, card, doors, until, told), = north.admin(ISSUER_1, "SELECT * FROM open_elsewhere(%s)", NORA)
    assert (site, card, len(doors), told) == (NORTH, north.nora, 1, None)
    assert north.owner("SELECT %s = fetched_at + interval '24 hours' FROM site_node", until) == [(True,)]
    with refused("does not open anything"):
        north.admin(ISSUER_1, "SELECT tell_site(20,%s)", north.nora)
    north.admin(ISSUER_1, "SELECT tell_site(10,%s)", north.nora)
    assert north.admin(ISSUER_1, "SELECT told_at IS NOT NULL FROM open_elsewhere(%s)", NORA) == [(True,)]
    with refused("Not allowed"):
        north.admin(SITE_ADMIN, "SELECT * FROM open_elsewhere(%s)", NORA)
    quiet(north, "25 hours")
    assert open_cards(north) == []                                                   # the doors have stopped by themselves
    quiet(north, "1 hour")
    assert len(open_cards(north)) == 1
    synced(north)
    assert north.door(LOBBY_DOOR, north.nora) == "card_not_valid"
    assert open_cards(north) == [] and north.owner("SELECT count(*) FROM site_card_warning") == [(0,)]


def test_a_block_counts_and_so_does_a_package_without_an_answer(north):
    north.owner(RIGHT, OTHER)
    other = north.card(OTHER)
    north.sync()                                                                     # saved at the site, which was cut off before it could say so
    quiet(north, "1 hour")
    for p in (OTHER, NORA):
        north.owner("INSERT INTO person_block (person_id, reason) VALUES (%s,'stolen bag')", p)
    assert len(open_cards(north)) == 2 and north.door(LOBBY_DOOR, other) == "allow"
    north.owner("UPDATE site_node SET status = 'paused'")
    assert len(open_cards(north)) == 2                                               # a paused site gets nothing either


def test_a_lost_site_does_not_hold_up_the_queue(north):
    north.owner("UPDATE sync_job SET done_at = now(), started_at = now()")
    quiet(north, "1 hour")
    north.admin(ISSUER_1, "SELECT end_card(%s,'stolen')", north.nora)
    assert north.job("SELECT * FROM next_sync_job()") == []
    north.job("SELECT site_seen(1)")
    assert north.job("SELECT kind FROM next_sync_job()") == [("block",)]
    synced(north)
    assert north.owner("SELECT count(*) FROM sync_job WHERE done_at IS NULL") == [(0,)]


def test_a_server_that_was_away_for_long(north, refused):
    quiet(north, "31 days")
    north.job("SELECT site_seen(1)")
    assert state(north) == "away" and len(events(north, "after a long time")) == 1
    with refused("disabled site"):
        north.sync()
    with refused("Not allowed"):
        north.admin(SITE_ADMIN, "SELECT let_site_in(1,'saw it myself')")
    with refused("how you know"):
        north.admin(ADMIN_A, "SELECT let_site_in(1,'')")
    north.admin(ADMIN_A, "SELECT let_site_in(1,'saw it myself')")
    assert state(north) == "catching up" and events(north, "let in again")
    synced(north)
    assert state(north) == "online"
    with refused("does not wait"):
        north.admin(ADMIN_A, "SELECT let_site_in(1,'saw it myself')")


def test_stops_made_at_the_site(north, refused):
    key = north.owner("SELECT k.public_ref::text FROM credential k JOIN issued_card c ON c.credential_id = k.id WHERE c.id = %s", north.nora)[0][0]
    north.site.execute("INSERT INTO local_card_block (card_ref, reason) VALUES (%s,'found on the floor')", (key,))
    assert north.door(LOBBY_DOOR, north.nora) == "card_blocked"
    stops = north.site.execute("SELECT local_stops()").fetchone()[0]
    synced(north, stops)
    synced(north, stops)
    assert north.admin(ADMIN_A, "SELECT kind, reason FROM site_stop") == [("card", "found on the floor")]
    assert north.admin(SITE_ADMIN, "SELECT kind FROM site_stop") == []
    assert north.status(north.nora) == ("active", None) and events(north, "card stop") == ["card stopped at the site"]
    synced(north, [])
    assert events(north, "card stop") == ["card stopped at the site", "card stop at the site lifted"]
    with refused("Not a list"):
        north.job("SELECT save_site_stops(1,'{}')")


# ------------------------------------------------------------------ at the site
def test_the_doors_stop_when_the_package_is_too_old(north):
    north.site.execute("UPDATE site_config SET synced_at = now() - interval '25 hours'")
    assert north.door(LOBBY_DOOR, north.nora) == "data_too_old"
    c = north.site.execute("SELECT site_connection()").fetchone()[0]
    assert c["limits"][0]["stopped"] and c["limits"][0]["hours"] == 24


def test_a_clock_that_is_turned_back_locks_the_doors(north):
    north.site.execute("UPDATE site_contact SET clock_mark = clock_mark + interval '7 minutes'")        # as if the clock now shows less
    assert north.door(LOBBY_DOOR, north.nora) == "clock_wrong"
    north.sync()                                                                     # a signed package says what time it is
    assert north.door(LOBBY_DOOR, north.nora) == "allow"


def test_the_pauses_grow(north):
    one = lambda q: north.site.execute(q).fetchone()[0]
    pauses = [float(one("SELECT contact_failed('no route')")) for _ in range(7)]
    assert all(low <= p <= low * 1.25 + 0.1 for low, p in zip((10, 20, 40, 80, 120, 120, 120), pauses))
    assert one("SELECT site_connection()")["last_error"] == "no route"
    north.site.execute("SELECT contact_ok()")
    c = one("SELECT site_connection()")
    assert (c["state"], c["failures"], c["next_try"], c["clock_ok"]) == ("online", 0, None, True)
