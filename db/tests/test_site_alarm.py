"""The alarm by e-mail about sites: who sets it up, who is told what, once, and what happens when a mail cannot be sent."""
from __future__ import annotations

import pytest
from conftest import ADMIN_A, ISSUER_1, SITE_ADMIN, SOUTH
from test_site_offline import events, north, quiet, synced  # noqa: F401  (north is a fixture)

NEW = "INSERT INTO site_alarm (location_id, enabled, recipients_enc, key_id, lost_after) VALUES (%s,%s,'\\x01',1::smallint,%s)"


def watch(w):
    w.job("SELECT watch_sites()")


def next_mail(w):
    """(place, what) of the next mail, or None. The ids are kept for done()."""
    r = w.job("SELECT alarm_id, location_id, mails FROM next_site_alarm()")
    if not r:
        return None
    w.alarm, w.mails = r[0][0], [m["id"] for m in r[0][2]]
    return r[0][1], [m["state"] or m["kind"] for m in r[0][2]]


def done(w, status="sent", error=None):
    w.job("SELECT site_alarm_sent(%s,%s,%s,%s)", w.alarm, w.mails, status, error)


def test_it_is_off_until_somebody_turns_it_on(north):
    quiet(north, "20 minutes")
    watch(north)
    assert next_mail(north) is None and events(north, "a site is offline")
    north.admin(ADMIN_A, NEW, None, True, "offline")                                 # and then what is lost already is news
    assert next_mail(north) == (None, ["offline"])
    done(north)
    watch(north)
    assert next_mail(north) is None                                                  # once
    assert north.owner("SELECT status FROM mail_log WHERE kind = 'site_alarm'") == [("sent",)]
    assert events(north, "e-mail alarm about sites changed")


def test_who_may_set_it(north, refused):
    with refused("row-level security"):
        north.admin(SITE_ADMIN, NEW, None, True, "offline")
    with refused("row-level security"):
        north.admin(SITE_ADMIN, NEW, 10, True, "offline")                            # NORTH is not theirs
    with refused("permission denied|row-level security"):
        north.admin(ISSUER_1, NEW, 10, True, "offline")
    north.admin(SITE_ADMIN, NEW, SOUTH, True, "offline")
    north.admin(ADMIN_A, NEW, None, True, "offline")
    assert north.admin(SITE_ADMIN, "SELECT location_id FROM site_alarm") == [(SOUTH,)]
    assert north.admin(SITE_ADMIN, "UPDATE site_alarm SET enabled = false") == 1     # only their own
    with refused("site_alarm_check"):
        north.admin(ADMIN_A, "INSERT INTO site_alarm (enabled) VALUES (true)")       # on, but to nobody
    with refused("Not a site"):
        north.admin(ADMIN_A, NEW, 11, True, "offline")


def test_after_four_hours_and_back_again(north):
    north.admin(ADMIN_A, NEW, None, True, "offline")
    north.admin(ADMIN_A, NEW, 10, True, "down")
    quiet(north, "20 minutes")
    watch(north)
    assert next_mail(north) == (None, ["offline"])
    done(north)
    assert next_mail(north) is None                                                  # the site's own list waits for four hours
    synced(north)
    watch(north)
    assert next_mail(north) == (None, ["back"])                                      # only to those who were told
    done(north)
    assert next_mail(north) is None
    quiet(north, "5 hours")
    watch(north)
    assert next_mail(north) == (None, ["down"])
    done(north)
    assert next_mail(north) == (10, ["down"])


def test_stopped_cards(north):
    north.admin(ADMIN_A, NEW, None, True, "down")
    quiet(north, "20 minutes")
    north.admin(ISSUER_1, "SELECT end_card(%s,'stolen')", north.nora)
    watch(north)
    (mails,), = north.job("SELECT mails FROM next_site_alarm()")
    assert [(m["kind"], m["cards"], m["until"] is not None) for m in mails] == [("cards", 1, True)]
    north.admin(ADMIN_A, "UPDATE site_alarm SET about_cards = false")
    assert north.owner("SELECT count(*) FROM site_alarm_mail") == [(1,)]


def test_a_failed_mail_is_tried_again_five_times(north):
    north.admin(ADMIN_A, NEW, None, True, "offline")
    quiet(north, "20 minutes")
    watch(north)
    waits = []
    for _ in range(5):
        assert next_mail(north) == (None, ["offline"])
        done(north, "failed", "Could not connect to the server")
        assert next_mail(north) is None
        waits += north.owner("SELECT round(extract(epoch FROM next_try - now()) / 60) FROM site_alarm_mail WHERE done_at IS NULL")
        north.owner("UPDATE site_alarm_mail SET next_try = now()")
    assert [int(m) for m, in waits] == [1, 5, 15, 60]
    assert next_mail(north) is None and events(north, "an alarm could not be sent")
    assert north.owner("SELECT count(*) FROM mail_log WHERE status = 'failed'") == [(5,)]


def test_turned_off_means_no_mail(north):
    north.admin(ADMIN_A, NEW, None, True, "offline")
    quiet(north, "20 minutes")
    watch(north)
    north.admin(ADMIN_A, "UPDATE site_alarm SET enabled = false")
    assert next_mail(north) is None and north.owner("SELECT count(*) FROM site_alarm_mail") == [(0,)]


@pytest.mark.parametrize("call", ["SELECT * FROM next_site_alarm()", "SELECT site_alarm_sent(1,'{}','sent')", "SELECT queue_site_alarm(1,'back')"])
def test_only_the_job_sends(north, refused, call):
    with refused("permission denied"):
        north.admin(ADMIN_A, call)
