"""Sites without contact: the states, the alarms, stopped cards that a site does not know about, and coming back.

The time is moved by turning back the times in the site's row. test_the_real_site_... uses tools/sisal_site.py and a real PostgreSQL, and is
skipped without SISAL_TEST_PG, as in test_site_link.py."""
from datetime import timedelta

import pytest
from test_site_link import Admin, attach, erik, karin, real, west  # noqa: F401  (fixtures)
from test_site_link import site_row, start

from sisal_web.site_link import LinkRefused, now

SOUTH = "Site South"


@pytest.fixture
def maja(app):
    return Admin(app, "adm-maja")


def card_of(app, name):
    r = app.state.repo
    return next(c for c in r.cards if r.name(c.person_id) == name and c.status == "active" and c.kind == "id")


def quiet(s, **time):
    """The last contact was this long ago."""
    d = timedelta(**time)
    s["last_seen"], s["last_sync"], s["contact"]["packaged_at"] = (now() - d,) * 3


def events(app, text):
    return [e for e in app.state.repo.audit if text in e["what"]]


def status(a, site=SOUTH):
    return next(s for s in a.c.get("/api/admin/site-status").json()["sites"] if s["name"] == site)


def south(app):
    return app.state.pretend["demo-south-1"]


# ------------------------------------------------------------------ states and alarms
@pytest.mark.parametrize("time, state", [({"seconds": 20}, "online"), ({"minutes": 6}, "late"), ({"minutes": 16}, "offline"), ({"hours": 5}, "down")])
def test_the_states(app, time, state):
    s = site_row(app, "Site North")
    quiet(s, **time)
    assert app.state.repo.server_view(s)["status"] == state


def test_in_contact_but_not_up_to_date(app):
    r, s = app.state.repo, site_row(app, "Site North")
    quiet(s, minutes=20)
    s["last_seen"] = now()
    assert r.server_view(s)["status"] == "failing"
    s["contact"]["back_at"] = now()
    assert r.server_view(s)["status"] == "catching up"


def test_the_alarm_is_raised_once_and_ends(app):
    r, s = app.state.repo, site_row(app, SOUTH)
    r.watch_sites()
    assert not events(app, "a site is")                       # SISAL has just started, so the silence can be its own
    r._watch_from = now() - timedelta(days=1)
    r.watch_sites()
    r.watch_sites()
    assert [e["what"] for e in events(app, "a site is")] == ["a site is offline"]
    quiet(s, hours=6)
    r.watch_sites()
    south(app).sync()
    r.watch_sites()
    assert [e["what"] for e in events(app, "a site is")] == ["a site is offline", "a site is down", "a site is back"]
    assert {e["site"] for e in events(app, "a site is")} == {SOUTH}


def test_a_planned_outage_is_quiet_but_not_about_cards(app, maja):
    r = app.state.repo
    r._watch_from = now() - timedelta(days=1)
    post = lambda **b: maja.c.post("/api/settings/site-outage", json=b, headers={"X-CSRF-Token": maja.csrf}).status_code
    assert post(site="Site North", hours=2, reason="moving the server") == 404
    assert post(site=SOUTH, hours=2) == 400 and post(site=SOUTH, hours=100, reason="moving the server") == 422
    assert post(site=SOUTH, hours=2, reason="moving the server") == 200
    card_of(app, "Omar Haddad").status = "ended"
    r.watch_sites()
    assert not events(app, "a site is") and len(events(app, "a stopped card can still open doors")) == 1
    assert status(maja)["planned"]["reason"] == "moving the server"
    assert post(site=SOUTH, hours=0) == 200
    r.watch_sites()
    assert events(app, "a site is offline")


# ------------------------------------------------------------------ stopped cards
def test_a_card_stopped_while_the_site_is_offline(app, maja):
    r, c, s = app.state.repo, card_of(app, "Omar Haddad"), site_row(app, SOUTH)
    assert status(maja)["open"] == []
    post = lambda path, **b: maja.c.post(path, json=b, headers={"X-CSRF-Token": maja.csrf})
    a = post(f"/api/admin/cards/{c.id}/stop", reason="stolen")
    assert a.status_code == 200, a.text
    x, = a.json()["open_at"]
    assert (x["site"], x["doors"], x["why"], x["told"]) == (SOUTH, ["B1 reception", "B1 turnstile"], "stolen", None)
    assert r.still_open(s)[0]["until"] == s["last_sync"] + timedelta(hours=24)        # the door's limit, from the latest package
    assert maja.c.get(f"/api/admin/people/{c.person_id}").json()["open_at"][0]["card_no"] == c.card_no
    r.watch_sites()
    r.watch_sites()
    assert len(events(app, "a stopped card can still open doors")) == 1
    assert "Omar" not in str(r.audit)
    assert post("/api/admin/site-status/told", site=SOUTH, card_id=c.id).status_code == 200
    assert status(maja)["open"][0]["told"]["by"] == "adm-maja"
    assert post("/api/admin/site-status/told", site=SOUTH, card_id=card_of(app, "Lisa Berg").id).status_code == 404
    quiet(s, hours=25)
    assert r.still_open(s) == []                              # the site's doors have stopped by themselves
    quiet(s, hours=3)
    south(app).sync()
    assert r.still_open(s) == [] and s["contact"]["told"] == {} and status(maja)["pending"] == 0


def test_a_block_and_lost_access_count_too(app):
    r, s = app.state.repo, site_row(app, SOUTH)
    omar, lisa = card_of(app, "Omar Haddad"), card_of(app, "Lisa Berg")
    r.people[omar.person_id].blocked = True
    r.rights = [x for x in r.rights if x.person_id != lisa.person_id]
    assert {(x["card_no"], x["why"]) for x in r.unreached(s)} == {(omar.card_no, "blocked"), (lisa.card_no, "access ended")}


def test_a_site_in_contact_is_no_news(app):
    r, c = app.state.repo, card_of(app, "Anna Lindqvist")
    c.status, c.end_reason = "ended", "lost"
    assert "Site North" not in {x["site"] for x in r.open_elsewhere(c.person_id)} and r.still_open(site_row(app, "Site North"))


def test_a_package_without_an_answer_counts(app):
    """The site fetched a package with a new card and was cut off before it could say so. It can have the card."""
    r, p, s = app.state.repo, south(app), site_row(app, SOUTH)
    omar = r.people[card_of(app, "Omar Haddad").person_id]
    omar.blocked = True
    p.sync()
    omar.blocked = False
    p._send("package", r.site_package, {"since": p.version, "term": p.term})
    omar.blocked = True
    quiet(s, hours=1)
    assert [x["why"] for x in r.unreached(s)] == ["blocked"]


def test_who_sees_what(app, maja, erik):
    assert [s["name"] for s in maja.c.get("/api/admin/site-status").json()["sites"]] == [SOUTH]
    assert {"Site North", SOUTH} <= {s["name"] for s in erik.c.get("/api/admin/site-status").json()["sites"]}
    assert Admin(app, "adm-sara").c.get("/api/admin/site-status").status_code == 403
    assert "public_key" not in erik.c.get("/api/admin/site-status").text and '"held"' not in erik.c.get("/api/admin/site-status").text


def test_the_open_page_is_no_activity(app, maja):
    s = next(iter(x for x in app.state.sessions._s.values() if x.account_id == app.state.repo.account_by_username("adm-maja").id))
    before = s.seen
    status(maja)
    assert s.seen == before
    maja.c.get("/api/admin/dashboard")
    assert s.seen > before


# ------------------------------------------------------------------ coming back
def test_stops_made_at_the_site(app, maja):
    r, p, c = app.state.repo, south(app), card_of(app, "Lisa Berg")
    p.stops = [{"kind": "card", "ref": c.credential_ref, "reason": "found\non the floor", "by": "guard1", "at": "2026-12-26T10:00:00+00:00"},
               {"kind": "card", "ref": "x' OR 1=1", "reason": "bad"}, {"kind": "door", "ref": c.credential_ref}, "junk"]
    p.sync()
    p.sync()
    x, = status(maja)["stops"]
    assert (x["what"], x["reason"], x["person_id"]) == (f"card {c.card_no}", "found on the floor", c.person_id)
    assert c.status == "active" and len(events(app, "card stopped at the site")) == 1     # shown, but SISAL decides nothing by itself
    p.stops = []
    p.sync()
    assert status(maja)["stops"] == [] and len(events(app, "card stop at the site lifted")) == 1


def test_a_server_that_was_away_for_long_is_let_in_by_an_admin(app, erik, maja):
    r, p, s = app.state.repo, south(app), site_row(app, SOUTH)
    quiet(s, days=31)
    for _ in range(2):
        with pytest.raises(LinkRefused, match="let it in"):
            p.sync()
    assert status(erik)["status"] == "away" and len(events(app, "came back after a long time")) == 1
    post = lambda a, **b: a.c.post("/api/settings/site-let-in", json=b, headers={"X-CSRF-Token": a.csrf}).status_code
    assert post(maja, site=SOUTH, reason="I saw it myself") == 403
    assert post(erik, site=SOUTH, reason="") == 400 and post(erik, site="Site North", reason="I saw it myself") == 400
    assert post(erik, site=SOUTH, reason="I saw it myself") == 200
    p.sync()
    assert status(erik)["status"] == "online"


def test_the_plug_of_the_demo(app, erik):
    post = lambda **b: erik.c.post("/api/settings/site-plug", json=b, headers={"X-CSRF-Token": erik.csrf}).status_code
    assert post(node="south-1", online=True) == 200 and status(erik)["status"] == "online"
    assert post(node="south-1", online=False) == 200 and not south(app).online
    assert post(node="nothing", online=False) == 404


def test_a_backup_keeps_the_contact(app):
    from sisal_web.backup_state import dump, parse
    s = site_row(app, SOUTH)
    kept = next(x for x in parse(dump(app.state.repo, "settings"))["data"]["sites"] if x["name"] == SOUTH)
    assert kept["contact"] == s["contact"] and kept["last_seen"] == s["last_seen"]


# ------------------------------------------------------------------ the real program
def test_the_real_site_works_offline_and_catches_up(app, west, erik, karin, real):
    module, site = real
    r, a = app.state.repo, start(erik)
    site.attach(a["code"], r.packages.root_hash)
    with site.connect() as con:
        erik.post(f"/{a['id']}/confirm", {"number": module.number(site.public)})
        karin.post(f"/{a['id']}/approve")
        site.sync(con)
        c, s = card_of(app, "Anna Lindqvist"), site_row(app)
        one = lambda q, *v: con.execute(q, v).fetchone()[0]
        door = lambda: one("SELECT check_card(%s,%s)", r._ref("door", 77), c.credential_ref)
        assert door() == "allow" and one("SELECT site_connection()")["state"] == "online"
        # The cable is out: the pauses grow, and a card that SISAL stops goes on working, as still_open() says
        pauses = [site.failed(OSError("no route"), con) for _ in range(6)]
        assert all(low <= p <= low * 1.25 + 0.1 for low, p in zip((10, 20, 40, 80, 120, 120), pauses))
        c.status, c.end_reason = "ended", "stolen"
        quiet(s, minutes=20)
        assert [x["doors"] for x in r.unreached(s)] == [["West entrance"]] and door() == "allow"
        # The guard stops it there
        con.execute("INSERT INTO local_card_block (card_ref, reason, made_by) VALUES (%s,'phone call','guard')", (c.credential_ref,))
        assert door() == "card_blocked"
        con.execute("DELETE FROM local_card_block")
        # A clock that is turned back does not keep the doors open, and neither does time
        con.execute("UPDATE site_contact SET clock_mark = now() + interval '1 hour'")
        assert door() == "clock_wrong"
        con.execute("UPDATE site_contact SET clock_mark = now()")
        con.execute("UPDATE site_config SET synced_at = now() - interval '25 hours'")
        assert door() == "data_too_old" and one("SELECT site_connection()")["limits"][0]["stopped"]
        # Back again: one round, and everything is right, also what the guard has stopped
        con.execute("INSERT INTO local_block (person_ref, reason) VALUES (%s,'phone call')", (r.people[c.person_id].ref,))
        site.sync(con)
        assert door() == "card_not_valid" and r.still_open(s) == [] and one("SELECT failures FROM site_contact") == 0
        assert [x["kind"] for x in s["contact"]["stops"]] == ["person"]
