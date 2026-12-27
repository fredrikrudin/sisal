"""The alarm by e-mail about site servers: an option, who may set it, who is told what, and what happens when a mail cannot be sent."""
import smtplib
from datetime import timedelta

import pytest
from test_site_link import erik, site_row  # noqa: F401  (erik is a fixture)
from test_site_offline import SOUTH, card_of, events, maja, quiet, south  # noqa: F401  (maja is a fixture)

from sisal_web import install, mailer
from sisal_web.site_link import now

URL = "/api/settings/site-alarm"


class Post:
    """Stands in for the mail servers. down: the hosts that do not answer. refuse: addresses that the server does not take."""
    def __init__(self):
        self.sent, self.down, self.refuse = [], set(), {}

    def connect(self, cfg, password, timeout=8):
        if cfg["host"] in self.down:
            raise ConnectionRefusedError()
        self.host = cfg["host"]
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def send_message(self, m):
        self.sent.append((self.host, m))
        return self.refuse

    def subjects(self):
        out = [m["Subject"] for _, m in self.sent]
        self.sent.clear()
        return out


@pytest.fixture
def post(app, monkeypatch):
    p, r = Post(), app.state.repo
    monkeypatch.setattr(mailer, "connect", p.connect)
    r.smtp |= {"host": "mail.example.com", "from_addr": "sisal@example.com"}
    r._watch_from = now() - timedelta(days=1)             # Site South is without contact from the start of the demo
    return p


def save(a, **kw):
    body = {"site": None, "enabled": True, "recipients": ["duty@example.com"], "after": "offline", "cards": True, "back": True, **kw}
    return a.c.post(URL, json=body, headers={"X-CSRF-Token": a.csrf})


def minute(app):
    """What _watch_sites() in main.py does every minute."""
    app.state.repo.watch_sites()
    mailer.send_site_alarms(app.state.repo)


def test_it_is_an_option_and_off_from_the_start(app, erik, post):
    assert erik.c.get(URL).json()["enabled"] is False
    minute(app)
    assert post.sent == [] and events(app, "a site is offline")
    assert save(erik, recipients=[]).status_code == 400                  # on, but to nobody
    assert save(erik, recipients=["duty@example.com\nBcc: x@example.com"]).status_code == 400
    r = save(erik, recipients=["duty@example.com", " Duty@example.com", "guard@example.com"])
    assert r.status_code == 200 and r.json()["recipients"] == ["Duty@example.com", "guard@example.com"]
    minute(app)                                                          # a site that is lost already is news to a new list
    (host, m), = post.sent
    assert host == "mail.example.com" and "guard@example.com" in m["To"] and m["Subject"] == "SISAL: Site South: no contact"
    minute(app)
    assert len(post.sent) == 1                                           # once
    assert save(erik, enabled=False).json()["recipients"]                # the addresses are kept
    quiet(site_row(app, SOUTH), hours=6)
    minute(app)
    assert len(post.sent) == 1 and events(app, "a site is down")


def test_addresses_are_encrypted_and_never_logged(app, erik, post):
    save(erik)
    r = app.state.repo
    minute(app)
    assert b"duty" not in r.site_alarm[""]["recipients_enc"] and "duty@" not in str(r.audit) + str(r.mail_log)
    assert r.mail_log[-1]["kind"] == "site_alarm" and r.mail_log[-1]["status"] == "sent"


def test_who_may_set_it(app, erik, maja, post):
    assert maja.c.get(URL).status_code == 404 and save(maja).status_code == 404
    assert maja.c.get(URL, params={"site": "Site North"}).status_code == 404 and save(maja, site="Site North").status_code == 404
    assert save(erik).status_code == 200
    a = save(maja, site=SOUTH, recipients=["south@example.com"]).json()
    assert a["every_on"] is True and a["recipients"] == ["south@example.com"]      # not who is on the list about every site
    minute(app)
    assert sorted(m["To"] for _, m in post.sent) == ["duty@example.com", "south@example.com"]
    save(maja, site=SOUTH, enabled=False)
    assert app.state.repo.alarm_settings(None)["enabled"]                          # a site's admin cannot turn off the other list


def test_after_four_hours_and_back_again(app, erik, maja, post):
    save(erik)
    save(maja, site=SOUTH, after="down")
    minute(app)
    assert post.subjects() == ["SISAL: Site South: no contact"]
    south(app).sync()
    minute(app)
    assert post.subjects() == ["SISAL: Site South is back"]                        # only to those who were told
    quiet(site_row(app, SOUTH), hours=5)
    minute(app)
    assert len(post.subjects()) == 2
    save(erik, back=False)
    south(app).sync()
    minute(app)
    assert len(post.sent) == 1


def test_a_stopped_card_in_the_mail_has_no_name_or_number(app, erik, post):
    save(erik)
    c = card_of(app, "Omar Haddad")
    c.status, c.end_reason = "ended", "stolen"
    minute(app)
    (_, m), = post.sent                                                             # one mail about both
    assert m["Subject"] == "SISAL: Site South: no contact, and 1 more"
    text = m.get_body(("plain",)).get_content()
    assert "1 card that has been stopped" in text and "/admin/site-status" in text
    assert "Omar" not in str(m) and c.card_no not in str(m)
    save(erik, cards=False)
    card_of(app, "Lisa Berg").status = "ended"
    minute(app)
    assert len(post.sent) == 1


def test_a_planned_outage_sends_nothing(app, erik, post):
    save(erik)
    r = app.state.repo
    r.plan_outage(next(a for a in r.accounts.values() if a.username == "adm-erik"), SOUTH, 2, "moving the server")
    minute(app)
    assert post.sent == []


def test_tried_again_and_then_given_up(app, erik, post):
    r = app.state.repo
    save(erik)
    post.down = {"mail.example.com"}
    waits = []
    for _ in range(5):
        minute(app)
        waits += [round((m["next"] - now()).total_seconds() / 60) for m in r.site_alarm_mail]
        for m in r.site_alarm_mail:
            m["next"] = now()
    assert waits == [1, 5, 15, 60] and r.site_alarm_mail == []
    assert [m["error"] for m in r.mail_log] == ["Could not connect to the server"] * 5
    assert len(events(app, "an alarm could not be sent")) == 1


def test_the_sites_own_server_is_the_second_choice(app, erik, maja, post):
    r = app.state.repo
    r.site_smtp[SOUTH] = {**r.smtp, "host": "mail.south.example"}
    save(maja, site=SOUTH)
    minute(app)
    assert [h for h, _ in post.sent] == ["mail.example.com"]
    post.down = {"mail.example.com"}
    r.site_alarm_told.clear()
    site_row(app, SOUTH)["contact"]["announced"] = "online"
    minute(app)
    assert [h for h, _ in post.sent] == ["mail.example.com", "mail.south.example"]
    assert [(m["status"], m["server"]) for m in r.mail_log] == [("sent", "default"), ("failed", "default"), ("sent", "own")]


def test_test_mail_refused_address_and_no_server(app, erik, post):
    r = app.state.repo
    test = lambda: erik.c.post(URL + "/test", json={}, headers={"X-CSRF-Token": erik.csrf})
    assert test().status_code == 400                                                # nobody to send to yet
    save(erik, enabled=False)
    assert test().json() == {"status": "sent"} and post.subjects() == ["SISAL: Test of the alarm about sites"]
    post.refuse = {"duty@example.com": (550, b"unknown")}
    assert test().json() == {"status": "partly"} and r.mail_log[-1]["status"] == "failed" and "duty" not in str(r.mail_log)
    r.smtp["host"] = None
    save(erik)
    minute(app)
    assert r.mail_log[-1]["status"] == "not_set_up" and r.site_alarm_mail == []
    check = lambda: next(x for x in install.run_checks(app.state.settings, r, False, app.state.log_copy, app.state.guard) if x["id"] == "site-alarm")["status"]
    assert check() == install.FAIL
    save(erik, enabled=False)
    assert check() == install.INFO


def test_a_mail_that_cannot_be_made_does_not_stop_the_others(app, erik, maja, post, monkeypatch):
    save(erik)
    save(maja, site=SOUTH)
    real = post.send_message
    def first_fails(m):
        monkeypatch.setattr(post, "send_message", real)
        raise smtplib.SMTPRecipientsRefused({"duty@example.com": (550, b"no")})
    monkeypatch.setattr(post, "send_message", first_fails)
    minute(app)
    assert len(post.sent) == 1 and [m["list"] for m in app.state.repo.site_alarm_mail] == [""]
