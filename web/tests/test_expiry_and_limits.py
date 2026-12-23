"""Rules where two parts meet: cards that expire, blocks at one site, and limits on guessing."""
from datetime import timedelta

import pytest

from conftest import ADMIN, PUBLIC, client, code_for
from sisal_web.repo import Card, now
from sisal_web.seed import DEMO, DEMO_GUEST_KEY, DEMO_TRAINING_KEY
from test_security import _admin, _anna, _enroll_admin, _guest, _Inbox, _issuer, _passkey_sign_in, _pid


def _overdue_guest(app):
    """A guest whose card was handed over, and whose visit and card ended yesterday. Returns the issuer, headers and visit."""
    repo = app.state.repo
    repo.policy.update(second_approver_guests=False, guest_scan=True)
    c, h = _issuer(app)
    v = c.post("/api/admin/guests", json=_guest(app), headers=h).json()
    card, visit = repo.card(v["card"]["id"]), repo.visits[-1]
    card.status, card.handed_over_by = "active", visit.registered_by
    card.valid_to = visit.ends = now() - timedelta(days=1)
    return c, h, visit, card


# ------------------------------------------------------------------ cards that expire
@pytest.mark.parametrize("returned, reason", [(True, "returned"), (False, "lost")])
def test_overdue_guest_gives_the_card_back_after_it_expired(app, returned, reason):
    repo = app.state.repo
    c, h, visit, card = _overdue_guest(app)
    assert repo.end_expired_cards() >= 1 and (card.status, card.end_reason) == ("ended", "expired")
    shown = next(v for v in c.get("/api/admin/guests").json()["open"] if v["id"] == visit.id)
    assert shown["status"] == "overdue" and shown["card"]["with_guest"]
    assert c.get(f"/api/admin/scan/{card.qr_ref}").json()["check_out"] == visit.id
    c.post(f"/api/admin/guests/{visit.id}/check-out", json={"card_returned": returned}, headers=h)
    assert visit.card_returned is returned and card.end_reason == reason


def test_card_stops_when_the_host_does_not_know_the_guest(app):
    repo = app.state.repo
    repo.policy.update(second_approver_guests=False, guest_scan=True)
    c, h = _issuer(app)
    host, hh = _anna(app)
    v = c.post("/api/admin/guests", json=_guest(app, host_person_id=_pid(app, "Anna Lindqvist")), headers=h).json()
    card, visit = repo.card(v["card"]["id"]), repo.visits[-1]
    card.status, card.handed_over_by = "active", visit.registered_by
    assert client(app, PUBLIC).get(f"/api/scan/{card.qr_ref}").json()["active"]
    assert host.post(f"/api/user/guests/{v['id']}/answer", json={"known": False}, headers=hh).status_code == 200
    assert not client(app, PUBLIC).get(f"/api/scan/{card.qr_ref}").json()["active"]
    shown = next(x for x in c.get("/api/admin/guests").json()["open"] if x["id"] == v["id"])
    assert shown["status"] == "on_site" and shown["card"]["with_guest"] and shown["host_answer"] == "denied"
    assert c.get(f"/api/admin/scan/{card.qr_ref}").json()["check_out"] == v["id"]
    c.post(f"/api/admin/guests/{v['id']}/check-out", json={"card_returned": False}, headers=h)
    assert card.end_reason == "lost" and visit.card_returned is False


def test_expired_order_does_not_stand_in_the_way(app):
    """A card that was ordered but never handed over ends on its last day, and a new one can be ordered."""
    repo = app.state.repo
    c, csrf = _admin(app)
    h, pia = {"X-CSRF-Token": csrf}, _pid(app, "Pia Nordin")
    order = lambda: c.post(f"/api/admin/people/{pia}/cards", json={"reason": "renewal"}, headers=h)
    first = order().json()["id"]
    assert order().status_code == 400
    repo.card(first).valid_to = now() - timedelta(minutes=1)
    assert order().status_code == 200 and repo.card(first).end_reason == "expired"


def test_no_card_after_the_partner_agreement_has_ended(app):
    repo = app.state.repo
    c, csrf = _admin(app)
    p = next(p for p in repo.people.values() if p.org_id and repo.stored_photo(p.id))
    repo.orgs[p.org_id].agreement_ends = now() - timedelta(days=1)
    r = c.post(f"/api/admin/people/{p.id}/cards", json={"reason": "renewal"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 400 and "agreement" in r.json()["detail"]


def test_access_from_an_issuer_ends_with_the_card_also_when_it_waited(app):
    """The days count from the approval, which can be long after the issuer asked."""
    repo = app.state.repo
    c, h = _issuer(app)
    pia = _pid(app, "Pia Nordin")
    for card in repo.cards_of(pia):
        card.valid_to = min(card.valid_to, now() + timedelta(days=5))
    ask = lambda zone: c.post(f"/api/admin/people/{pia}/access", json={"zone": zone, "place": "Site North", "days": 90}, headers=h).json()
    q = ask("Parking")
    assert q["status"] == "pending" and q["days"] <= 5
    late = ask("Common areas")
    until = now() + timedelta(days=1)
    for card in repo.cards_of(pia):
        card.valid_to = until                                    # the time has gone, and one day is left
    a, csrf = _admin(app)
    assert a.post(f"/api/admin/requests/{q['request_id']}", json={"approve": True}, headers={"X-CSRF-Token": csrf}).status_code == 200
    assert repo.rights[-1].zone == "Parking" and repo.rights[-1].valid_to == until
    for card in repo.cards_of(pia):
        card.valid_to = now()
    r = a.post(f"/api/admin/requests/{late['request_id']}", json={"approve": True}, headers={"X-CSRF-Token": csrf})
    assert r.status_code >= 400 and "no card" in r.json()["detail"]


# ------------------------------------------------------------------ blocks at one site
def test_block_at_a_site_counts_for_parking_and_hosts(app):
    repo = app.state.repo
    repo.policy["second_approver_guests"] = False
    c, h = _issuer(app)
    v = c.post("/api/admin/guests", json=_guest(app), headers=h).json()
    repo.card(v["card"]["id"]).status = "active"
    park = lambda: client(app, ADMIN).post("/api/verify/v1/vehicle", json={"plate": "DEM12X"}, headers={"Authorization": f"Bearer {DEMO_GUEST_KEY}"}).json()["parking_allowed"]
    assert park()
    repo.people[v["person_id"]].blocked_sites = ["Site North"]
    assert not park()
    host = _pid(app, "Anna Lindqvist")
    new = _guest(app, host_person_id=host, name="Gun Gäst", plate="DEM34X")
    repo.people[host].blocked_sites = ["Site North"]
    assert c.post("/api/admin/guests", json=new, headers=h).status_code == 403
    repo.people[host].blocked_sites = ["Site South"]
    assert c.post("/api/admin/guests", json=new, headers=h).status_code == 200


# ------------------------------------------------------------------ guessing, and what ends up in logs
def test_hidden_digits_cannot_be_found_by_searching(app):
    """An issuer sees 19850412-2**6. Other numbers that fit are limited; ordinary searches are not."""
    from sisal_web.personnummer import is_valid
    c, h = _issuer(app)
    find = lambda q: c.post("/api/admin/people/search", json={"q": q}, headers=h)
    fits = [n for i in range(100) if is_valid(n := f"19850412-2{i:02}6") and n != "19850412-2386"]
    assert len(fits) == 9
    for _ in range(6):
        assert find("19811228-9874").json() == []                 # fits nobody here: not a guess
    assert [find(n).status_code for n in fits[:5]] == [200] * 4 + [429]
    assert find("19850412-2386").status_code == 429               # the right one no longer answers either
    assert find("Anna").status_code == 200
    assert find("S-1-5-21-1004336348-1177238915-682003330-1105").status_code == 200


def test_search_words_are_not_in_an_address(app):
    c, _ = _admin(app)
    assert len(c.get("/api/admin/people", params={"q": "Anna"}).json()) > 1       # not read from the address any more
    assert client(app, PUBLIC).post("/api/admin/people/search", json={"q": "Anna"}).status_code == 404


def test_locked_account_cannot_finish_with_the_app(app):
    c = client(app, PUBLIC)
    csrf = c.post("/api/auth/login", json={"username": "anna", "password": DEMO["anna"][1]}).json()["csrf"]
    h = {"X-CSRF-Token": csrf}
    right = code_for("anna")
    wrong = "000000" if right != "000000" else "111111"
    for _ in range(5):
        assert c.post("/api/auth/totp", json={"code": wrong}, headers=h).status_code == 401
    assert c.post("/api/auth/totp", json={"code": code_for("anna")}, headers=h).status_code == 401
    assert c.get("/api/auth/me").json()["stage"] == "mfa"


def test_wrong_passwords_do_not_lock_out_a_passkey(app):
    owner, stranger, acc = client(app, ADMIN), client(app, PUBLIC), app.state.repo.account_by_username("adm-erik")
    key = _enroll_admin(owner)
    for _ in range(5):
        app.state.limiter._hits.clear()
        assert stranger.post("/api/auth/login", json={"username": "adm-erik", "password": "a guess"}).status_code == 401
    assert acc.locked_until > now()
    r = _passkey_sign_in(owner, key, ADMIN)
    assert r.status_code == 200 and r.json()["stage"] == "full"
    assert acc.locked_until > now()                             # passwords and app codes still wait
    acc.status = "closed"                                       # a closed account is closed for passkeys too
    assert _passkey_sign_in(owner, key, ADMIN).status_code == 401


def test_limiter_forgets_old_keys(monkeypatch):
    from sisal_web import security
    t = [1000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: t[0])
    lim = security.RateLimiter(2, 60)
    for i in range(500):
        lim.hit(f"user:{i}")
    assert not lim.full("someone") and len(lim._hits) == 500      # looking adds nothing
    t[0] += 30
    assert lim.hit("kept") and lim.hit("kept") and not lim.hit("kept")
    t[0] += 31
    assert not lim.hit("kept") and set(lim._hits) == {"kept"}


def test_expired_sessions_are_removed(app):
    c = client(app, PUBLIC)
    c.post("/api/auth/passkey/options", json={})
    store = app.state.sessions
    assert store.drop_expired() == 0 and len(store._s) == 1
    for s in store._s.values():
        s.seen = s.created = now() - timedelta(days=1)
    assert store.drop_expired() == 1 and not store._s


# ------------------------------------------------------------------ the rest
def test_driver_permit_ends_with_its_clearance(app):
    repo, north = app.state.repo, "site:Site North"
    (ic, ih), pia = _issuer(app), _pid(app, "Pia Nordin")
    def training(level, **kw):
        repo.set_clearance(pia, north, level, source="api:training", **{"cleared": True, **kw})
    def permit(*levels):
        r = ic.post(f"/api/admin/people/{pia}/permits", headers=ih, json={"owner": north, "levels": levels, "years": 1})
        assert r.status_code == 200, r.text
        return repo.card(r.json()["id"])
    soon, sooner = now() + timedelta(days=20), now() + timedelta(days=10)
    training("B", valid_to=soon)
    training("C")
    card = permit("B", "C")
    assert card.valid_to == soon                                  # not longer than the clearance
    training("B", valid_to=sooner)
    assert card.valid_to == sooner and card.status != "ended"     # renewed with an earlier end: the permit follows
    training("B", valid_to=soon)
    assert card.valid_to == sooner                                # never extended: the date is printed
    training("D", cleared=False)
    assert card.status != "ended"                                 # a level that is not on it
    before = repo.card_until(pia)
    training("C", cleared=False)
    assert (card.status, card.end_reason) == ("ended", "clearance") and repo.card_until(pia) == before     # the ID card stays
    assert any(e["event"] == "card ended (clearance)" and card.card_no in e["detail"] for e in repo.audit)
    assert ic.post(f"/api/admin/people/{pia}/permits", headers=ih, json={"owner": north, "levels": ["C"]}).status_code == 403
    training("B", valid_to=now() - timedelta(days=1))             # cleared, but the date has passed
    assert repo.clearance(pia, north, "B") is None


def test_clearance_with_an_impossible_date_is_refused(app):
    r = client(app, ADMIN).post("/api/verify/v1/permit-clearance", headers={"Authorization": f"Bearer {DEMO_TRAINING_KEY}"},
        json={"person": {"ad_sid": "S-1-5-21-1004336348-1177238915-682003330-1105"}, "owner": "own", "level": "A", "valid_to": "2027-02-31"})
    assert r.status_code == 400


def test_dashboards_count_today_and_cards_that_are_still_held(app):
    repo = app.state.repo
    c, _ = _admin(app)
    before = c.get("/api/admin/dashboard").json()["denied_today"]
    e = next(e for e in repo.events if e.result == "deny")
    old = type(e)(**{**vars(e), "at": now() - timedelta(days=3)})
    repo.events.append(old)
    assert c.get("/api/admin/dashboard").json()["denied_today"] == before
    held = Card(repo.next_id(), "HELD-0001", _pid(app, "Pia Nordin"), "Employee", "ordered", now() + timedelta(days=9), held=True)
    repo.cards.append(held)
    count = lambda: c.get("/api/admin/secdash").json()["panels"]["held"]["count"]
    n = count()
    held.status = "ended"
    assert count() == n - 1


def test_sender_name_with_a_comma_is_one_address():
    from sisal_web.mailer import sender
    from email.message import EmailMessage
    m = EmailMessage()
    m["From"] = sender({"from_name": "Bygg, Norr AB", "from_addr": "sisal@example.com"})
    assert [(a.display_name, a.addr_spec) for a in m["From"].addresses] == [("Bygg, Norr AB", "sisal@example.com")]


def test_other_mail_does_not_stop_the_replies(app, monkeypatch):
    """Mail that only looks like a reply stays in the mailbox, but does not take the place of real ones."""
    from sisal_web import replies
    repo, inbox = app.state.repo, _Inbox()
    repo.reply_mail.update(enabled=True, address="a@example.com", host="imap.example.com", username="a")
    monkeypatch.setattr(repo, "reply_ready", lambda: True)
    monkeypatch.setattr(repo, "reply_password", lambda: "x")
    monkeypatch.setattr(replies, "connect", lambda cfg, pw: inbox)
    monkeypatch.setattr(replies, "MAX_MAILS", 3)
    for _ in range(4):
        inbox.add(b"From: x@example.com\r\nSubject: SISAL-news\r\n\r\nhi")
    inbox.add(b"From: x@example.com\r\nSubject: SISAL-" + b"A" * 20 + b"\r\n\r\nhi")
    assert replies.check(repo)["unknown"] == 0
    assert replies.check(repo)["unknown"] == 1 and len(inbox.mails) == 4
