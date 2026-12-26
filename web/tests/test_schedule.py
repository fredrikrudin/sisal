"""Tests for the issuing schedule: the timetable, placing people by hand, sites, invitations and deletion.

The demo has one schedule at Site North, with Jonas, Pia and Anna booked on its first day. Sami has a card on the way and no time.
"""
from dataclasses import replace
from datetime import date, time, timedelta

import pytest
from conftest import PUBLIC, client, sign_in
from test_sites import Admin, person

from sisal_web import mailer
from sisal_web.repo import today
from sisal_web.schedule import KEEP_SCHEDULE, fits, week_number

URL = "/api/admin/schedules"
LUNCH = {"kind": "lunch", "start": "12:00", "end": "13:00"}


@pytest.fixture
def erik(app):
    return Admin(app, "adm-erik")


@pytest.fixture
def sara(app):
    """An issuer: the desk at Site North."""
    return Admin(app, "adm-sara")


@pytest.fixture
def sent(app, monkeypatch):
    """Every mail that would have been sent."""
    out = []

    class Server:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def send_message(self, m): out.append(m)

    monkeypatch.setattr(mailer, "connect", lambda *a, **k: Server())
    app.state.repo.smtp |= {"host": "mail.example.com", "from_addr": "sisal@example.com"}
    return out


def day(n=1):
    return (today() + timedelta(days=n)).isoformat()


def plan(**more):
    return {"name": "Big day", "site": "Site North", "place": "Room 101", "days": [day()], "opens": "08:00", "closes": "16:00",
            "breaks": [LUNCH], "slot_minutes": 15, **more}


def demo(app):
    return app.state.repo.schedules[0]


def ics(mail):
    part = next(p for p in mail.walk() if p.get_content_type() == "text/calendar")
    return part.get_content().replace("\r\n", "\n").replace("\n ", ""), part


# ------------------------------------------------------------------ the timetable
@pytest.mark.parametrize("start, minutes, ok", [("08:00", 15, True), ("07:55", 10, False), ("11:50", 10, True), ("11:50", 15, False), ("12:55", 5, False),
                                                ("13:00", 5, True), ("15:45", 15, True), ("15:50", 15, False)])
def test_a_time_stays_clear_of_breaks_and_closing(start, minutes, ok):
    v = {"opens": time(8), "closes": time(16), "breaks": [{"kind": "lunch", "start": time(12), "end": time(13)}]}
    assert fits(v, time.fromisoformat(start), minutes) == ok


@pytest.mark.parametrize("day_, start, number", [
    ("2026-12-23", "monday", 52), ("2027-01-03", "monday", 53), ("2027-01-04", "monday", 1), ("2024-12-30", "monday", 1), ("2023-01-01", "monday", 52),
    ("2027-01-03", "sunday", 1), ("2027-01-02", "sunday", 52), ("2027-01-02", "saturday", 1)])
def test_week_numbers(day_, start, number):
    """The same cases are in frontend/scripts/check-timetable.mjs."""
    assert week_number(date.fromisoformat(day_), start) == number


def test_weeks_from_monday_are_the_swedish_ones():
    for n in range(0, 15000):
        d = date(2000, 1, 1) + timedelta(days=n)
        assert week_number(d) == d.isocalendar().week


def test_an_admin_chooses_the_first_day_of_the_week(app, erik, sara):
    r = app.state.repo
    assert sara.get(URL).json()["week_start"] == "monday"
    policy = dict(r.policy)
    assert erik.post("/api/settings/policy", {**policy, "week_start": "friday"}).status_code == 400
    assert erik.post("/api/settings/policy", {**policy, "week_start": "sunday"}).status_code == 200
    assert sara.get(f"{URL}/{demo(app).id}").json()["week_start"] == "sunday"
    policy.pop("week_start")
    assert erik.post("/api/settings/policy", policy).status_code == 200 and r.policy["week_start"] == "sunday"       # left out = unchanged


def test_admins_set_the_hours_and_the_desk_does_not(app, erik, sara):
    s = erik.post(URL, plan(days=[day(2), day(1), day(1)])).json()
    assert s["days"] == [day(1), day(2)] and s["may_plan"] and s["slot_minutes"] == 15 and s["bookings"] == []
    assert sara.post(URL, plan()).status_code == 403 and sara.post(f"{URL}/{s['id']}", plan()).status_code == 403
    assert sara.c.delete(f"{URL}/{s['id']}", headers=sara._h()).status_code == 403
    assert not sara.get(f"{URL}/{s['id']}").json()["may_plan"] and len(app.state.repo.schedules) == 2


@pytest.mark.parametrize("wrong, words", [
    ({"slot_minutes": 20}, "5, 10 or 15"), ({"opens": "16:00"}, "before it closes"), ({"days": []}, "1 to 31 days"),
    ({"days": [day(-1)]}, "from today"), ({"breaks": [LUNCH, {"kind": "break", "start": "12:30", "end": "13:30"}]}, "not overlap"),
    ({"breaks": [{**LUNCH, "end": "11:00"}]}, "within the opening hours"), ({"breaks": [{"kind": "lunch", "start": "07:00", "end": "09:00"}]}, "within"),
    ({"breaks": [{"kind": "lunch", "start": "08:00", "end": "16:00"}]}, "no room"), ({"opens": "08:03"}, "end in 0 or 5"), ({"name": "See www.example.com"}, "link")])
def test_impossible_schedules_are_refused(erik, wrong, words):
    r = erik.post(URL, plan(**wrong))
    assert r.status_code == 400 and words in r.json()["detail"]


def test_a_change_never_leaves_a_booked_person_without_a_time(app, erik):
    s = demo(app)
    same = {"name": s.name, "place": s.place, "days": [d.isoformat() for d in s.days], "breaks": [], "slot_minutes": 10}
    r = erik.post(f"{URL}/{s.id}", plan(**{**same, "opens": "09:00"}))
    assert r.status_code == 400 and "2 booked times do" in r.json()["detail"] and s.opens == time(8)
    assert erik.post(f"{URL}/{s.id}", plan(**{**same, "days": same["days"][1:]})).status_code == 400
    ok = plan(**same) | {"closes": "18:00", "breaks": [{"kind": "break", "start": "09:30", "end": "09:45"}, LUNCH]}
    assert erik.post(f"{URL}/{s.id}", ok).status_code == 200 and s.closes == time(18)


# ------------------------------------------------------------------ people
def test_desk_places_a_person_by_hand(app, sara):
    s, sami = demo(app), person(app, "Sami Laine")
    url, first = f"{URL}/{s.id}/bookings", s.days[0].isoformat()
    assert [w["name"] for w in sara.get(f"{URL}/{s.id}").json()["waiting"]] == ["Sami Laine"]
    put = lambda **k: sara.post(url, {"person_id": sami.id, "day": first, "start": "08:20", **k})
    assert all("taken" in put(start=x, minutes=10).json()["detail"] for x in ("08:00", "08:05", "08:15"))
    assert "not open" in put(start="12:00").json()["detail"] and "0 or 5" in put(start="09:01").json()["detail"]
    assert "5, 10 or 15" in put(minutes=20).json()["detail"]
    r = put(minutes=5).json()
    b = next(b for b in r["bookings"] if b["person_id"] == sami.id)
    assert (b["start"], b["minutes"]) == ("08:20", 5) and b["card"]["status"] == "ordered" and r["waiting"] == []
    assert "already has a time" in put(start="08:30").json()["detail"]
    assert sara.post(f"{url}/{b['id']}", {"day": first, "start": "08:10"}).status_code == 400      # Pia's
    assert sara.post(f"{url}/{b['id']}", {"day": first, "start": "08:20", "minutes": 15}).status_code == 200       # longer, same start
    assert sara.post(f"{url}/{b['id']}", {"day": first, "start": "09:00"}).status_code == 200 and s.bookings[-1].minutes == 15
    assert sara.c.delete(f"{url}/{b['id']}", headers=sara._h()).status_code == 200
    assert put().status_code == 200


def test_who_cannot_be_placed(app, erik, sara):
    s, r = demo(app), app.state.repo
    put = lambda who, name: who.post(f"{URL}/{s.id}/bookings", {"person_id": person(app, name).id, "day": s.days[0].isoformat(), "start": "09:00"})
    assert put(sara, "Omar Haddad").status_code == 404           # another site
    assert "belongs to Site South" in put(erik, "Omar Haddad").json()["detail"]
    assert "Guests" in put(erik, "Maria Sandell").json()["detail"]
    person(app, "Sami Laine").blocked = True
    assert put(erik, "Sami Laine").status_code == 403
    assert "Sami Laine" not in [x["name"] for x in erik.get(f"{URL}/{s.id}").json()["waiting"]]
    assert len(s.bookings) == 3 and r.next_booking(person(app, "Omar Haddad").id) is None


def test_a_time_that_has_passed_cannot_be_booked(app, erik):
    s = demo(app)
    s.days.insert(0, today() - timedelta(days=1))
    r = erik.post(f"{URL}/{s.id}/bookings", {"person_id": person(app, "Sami Laine").id, "day": s.days[0].isoformat(), "start": "09:00"})
    assert "passed" in r.json()["detail"]


def test_hand_over_ticks_off_the_time(app, sara):
    s, r, jonas = demo(app), app.state.repo, person(app, "Jonas Ek")
    b = next(b for b in s.bookings if b.person_id == jonas.id)
    card = next(c for c in r.cards_of(jonas.id) if c.kind == "id")
    card.status = "produced"
    r.policy |= {"consent_gdpr": False, "consent_ssl": False}
    r.note_consent_shown(card)
    assert sara.post(f"/api/admin/cards/{card.id}/hand-over", {"id_check": "passport"}).status_code == 200 and b.done_at
    url = f"{URL}/{s.id}/bookings/{b.id}/done"
    assert sara.post(url, {"done": False}).status_code == 200 and not b.done_at


def test_the_holder_sees_the_time(app, pub):
    sign_in(pub, "anna")
    assert pub.get("/api/user/overview").json()["card_time"] == {"day": demo(app).days[0].isoformat(), "week": demo(app).days[0].isocalendar().week, "time": "10:15", "place": "Reception, Building A1", "site": "Site North"}
    omar = person(app, "Omar Haddad")
    assert app.state.repo.next_booking(omar.id) is None


# ------------------------------------------------------------------ sites, the setting, the log
def test_schedules_follow_the_site(app):
    maja, s = Admin(app, "adm-maja"), demo(app)
    b = s.bookings[0]
    assert maja.get(URL).json()["schedules"] == [] and maja.get(f"{URL}/{s.id}").status_code == 404
    assert maja.post(URL, plan()).status_code == 404
    assert maja.post(f"{URL}/{s.id}", plan()).status_code == 404
    assert maja.post(f"{URL}/{s.id}/bookings/{b.id}", {"day": day(), "start": "09:00"}).status_code == 404
    for path in (f"{URL}/{s.id}", f"{URL}/{s.id}/bookings/{b.id}"):
        assert maja.c.delete(path, headers=maja._h()).status_code == 404
    assert client(app, PUBLIC).get(URL).status_code == 404 and len(s.bookings) == 3


def test_the_option_can_be_turned_off_for_a_site(app, erik, sara):
    assert erik.post("/api/settings/site-policy", {"site": "Site North", "issuing_schedule": False}).status_code == 200
    r = sara.get(URL).json()
    assert r["schedules"] == [] and r["sites"] == []
    assert erik.post(URL, plan()).status_code == 403 and sara.get(f"{URL}/{demo(app).id}").status_code == 404
    assert erik.get(URL).json()["sites"] == ["Site South", "Site East"]


def test_the_log_has_no_names(app, sara):
    s = demo(app)
    sara.get(f"{URL}/{s.id}")
    sara.post(f"{URL}/{s.id}/bookings", {"person_id": person(app, "Sami Laine").id, "day": s.days[0].isoformat(), "start": "09:00", "email": "sami@example.com"})
    log = [e for e in app.state.repo.audit if "schedule" in e["what"] or "time booked" in e["what"]]
    assert {"issuing schedule opened", "time booked for a card"} <= {e["what"] for e in log}
    assert not any(x in str(log) for x in ("Sami", "@", s.name)) and all(e["site"] == "Site North" for e in log)


# ------------------------------------------------------------------ invitations
def test_no_mail_unless_the_desk_asks(app, sara, sent):
    s = demo(app)
    url = f"{URL}/{s.id}/bookings"
    body = {"person_id": person(app, "Sami Laine").id, "day": s.days[0].isoformat(), "start": "09:00"}
    assert sara.post(url, {**body, "invite": True}).status_code == 400 and len(s.bookings) == 3       # no address
    assert sara.post(url, {**body, "email": "sami@example.com"}).status_code == 200 and sent == []


def test_invitation_moves_and_is_cancelled(app, sara, sent):
    s, r = demo(app), app.state.repo
    url, first = f"{URL}/{s.id}/bookings", s.days[0].isoformat()
    state = lambda: next((b["invite"] for b in sara.get(f"{URL}/{s.id}").json()["bookings"] if b["name"] == "Sami Laine"), None)
    sara.post(url, {"person_id": person(app, "Sami Laine").id, "day": first, "start": "09:00", "email": "sami@example.com", "invite": True})
    b = s.bookings[-1]
    assert state() == "sent" and len(sent) == 1
    text, part = ics(sent[0])
    at = r.booking_starts(b).strftime("%Y%m%dT%H%M%SZ")
    assert sent[0]["To"] == "sami@example.com" and f"DTSTART:{at}" in text and "SEQUENCE:1" in text and "LOCATION:Reception\\, Building A1" in text
    assert part.get_param("method") == "REQUEST" and all(len(x.encode()) <= 75 for x in part.get_content().splitlines())
    assert "Sami" not in str(sent[0]) and "09:00" in sent[0].get_body(("plain",)).get_content()
    # Moved without a mail: the desk sees that the person has the old time
    sara.post(f"{url}/{b.id}", {"day": first, "start": "10:40", "email": "sami@example.com"})
    assert state() == "outdated" and len(sent) == 1
    sara.post(f"{url}/{b.id}", {"day": first, "start": "10:40", "email": "sami@example.com", "invite": True})
    assert state() == "sent" and "SEQUENCE:2" in ics(sent[1])[0]
    # Another address: the old one is told, and the new one has no invitation yet
    sara.post(f"{url}/{b.id}", {"day": first, "start": "10:40", "email": "sami.laine@example.com"})
    assert state() == "none" and sent[2]["To"] == "sami@example.com" and "METHOD:CANCEL" in ics(sent[2])[0]
    sara.post(f"{url}/{b.id}", {"day": first, "start": "10:40", "email": "sami.laine@example.com", "invite": True})
    sara.c.delete(f"{url}/{b.id}", headers=sara._h())
    assert len(sent) == 5 and sent[4]["To"] == "sami.laine@example.com" and "METHOD:CANCEL" in ics(sent[4])[0]
    assert [m["kind"] for m in r.mail_log] == ["invitation", "invitation", "invitation_cancelled", "invitation", "invitation_cancelled"]
    assert "@" not in str(r.mail_log)


def test_deleting_a_schedule_tells_only_those_who_were_invited(app, erik, sara, sent):
    s = demo(app)
    b = s.bookings[0]
    sara.post(f"{URL}/{s.id}/bookings/{b.id}", {"day": b.day.isoformat(), "start": f"{b.start:%H:%M}", "email": "jonas@example.com", "invite": True})
    assert erik.c.delete(f"{URL}/{s.id}", headers=erik._h()).json()["told"] == 1
    assert [m["To"] for m in sent] == ["jonas@example.com"] * 2 and app.state.repo.schedules == []


def test_at_most_five_mails_about_a_time(app, sara, sent):
    s = demo(app)
    b = s.bookings[0]
    send = lambda: sara.post(f"{URL}/{s.id}/bookings/{b.id}", {"day": b.day.isoformat(), "start": f"{b.start:%H:%M}", "email": "jonas@example.com", "invite": True})
    assert [send().status_code for _ in range(6)] == [200] * 5 + [403] and len(sent) == 5


def test_removed_while_the_mail_was_on_its_way(app, sent):
    """The mail arrives after the time was removed, so a cancellation follows."""
    r, s = app.state.repo, demo(app)
    admin, b = r.account_by_username("adm-erik"), s.bookings[0]
    r.start_invitation(admin, s.id, b.id)
    r.remove_booking(admin, s.id, b.id)
    assert not r.must_cancel(b)
    mailer.send_invitation(r, s, b)
    assert ["METHOD:CANCEL" in ics(m)[0] for m in sent] == [False, True]


def test_without_a_mail_server_the_booking_still_works(app, sara):
    s = demo(app)
    r = sara.post(f"{URL}/{s.id}/bookings", {"person_id": person(app, "Sami Laine").id, "day": s.days[0].isoformat(), "start": "09:00", "email": "s@example.com", "invite": True})
    assert r.status_code == 200 and not r.json()["mail_set_up"] and s.bookings[-1].invite == "not_set_up"


# ------------------------------------------------------------------ deletion
def test_old_schedules_are_deleted(app):
    r, s = app.state.repo, demo(app)
    s.days = [today() - timedelta(days=KEEP_SCHEDULE)]
    assert r.delete_old_schedules() == 0
    r.schedules.append(replace(s, id=1, days=[today() - timedelta(days=KEEP_SCHEDULE + 1)]))
    assert r.delete_old_schedules() == 1 and r.schedules == [s]
