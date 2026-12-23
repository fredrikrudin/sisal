"""The picture on the card: taking or importing one, using the stored one, and who may approve a new one."""
import base64
import io
from datetime import timedelta

import pytest
from conftest import ADMIN, client
from PIL import Image, ImageDraw
from test_security import _admin, _card_id, _issuer, _pid


def picture(w=600, h=800, fmt="JPEG", colour="navy", exif=None):
    """A test picture as base64, with something in it."""
    im = Image.new("RGB", (w, h), "white")
    ImageDraw.Draw(im).rectangle((0, 0, w, h // 2), fill=colour)
    out = io.BytesIO()
    im.save(out, fmt, **({"exif": exif} if exif else {}))
    return base64.b64encode(out.getvalue()).decode()


def take(c, h, pid, **more):
    """Store a picture through the API."""
    return c.post("/api/admin/photos", json={"person_id": pid, "image": picture(), "source": "camera", **more}, headers=h)


def stored_bytes(url):
    """The JPEG in a data: URL."""
    assert url.startswith("data:image/jpeg;base64,")
    return base64.b64decode(url.split(",")[1])


def test_only_the_admin_site_may_use_a_camera(app, pub, adm):
    assert "camera=()" in pub.get("/api/health").headers["permissions-policy"]
    assert "camera=(self)" in adm.get("/api/health").headers["permissions-policy"]
    assert pub.post("/api/admin/photos", json={}).status_code == 404


def test_picture_is_made_new_and_stored_encrypted(app):
    c, h = _issuer(app)
    anna = _pid(app, "Anna Lindqvist")
    exif = Image.Exif()
    exif[0x010E], exif[0x0112] = "secret place", 6                      # a description, and "turn a quarter"
    r = take(c, h, anna, image="data:image/jpeg;base64," + picture(1600, 1200, exif=exif), source="import")
    assert r.status_code == 200 and r.json()["status"] == "new" and r.json()["taken_by"] == "Sara Lund"
    jpeg = stored_bytes(r.json()["image"])
    im = Image.open(io.BytesIO(jpeg))
    assert im.size == (600, 800) and im.format == "JPEG" and not im.getexif() and b"secret" not in jpeg
    assert im.getpixel((590, 400))[0] < 60 and im.getpixel((10, 400))[0] > 200       # turned the right way up
    ph = app.state.repo.photos[r.json()["id"]]
    assert b"JFIF" not in ph.image_enc
    ph.ref = "another-row"
    with pytest.raises(Exception):
        app.state.repo.photo_url(ph)                                    # moved to another row it cannot be read


@pytest.mark.parametrize("image, text", [
    (picture(200, 260), "too small"), (picture(4100, 400), "at most 4000"), ("bm90IGEgcGljdHVyZQ==", "not a picture"), ("%%%", "not a picture"),
    (picture(fmt="GIF"), "JPEG, PNG or WebP"), (base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode(), "not a picture"),
    (picture(colour="white"), "empty")])
def test_unusable_pictures_are_refused(app, image, text):
    c, h = _issuer(app)
    r = take(c, h, _pid(app, "Anna Lindqvist"), image=image)
    assert r.status_code == 400 and text in r.json()["detail"]
    assert not app.state.repo.pending_photo(_pid(app, "Anna Lindqvist"))


def test_nobody_takes_their_own_or_a_guests_or_another_sites_picture(app):
    c, h = _issuer(app)
    assert take(c, h, _pid(app, "Sara Lund")).status_code == 403
    assert take(c, h, _pid(app, "Maria Sandell")).status_code == 400    # no picture is taken of a guest
    assert take(c, h, _pid(app, "Lisa Berg")).status_code == 404 and c.get(f"/api/admin/people/{_pid(app, 'Lisa Berg')}/photos").status_code == 404
    assert take(c, {}, _pid(app, "Anna Lindqvist")).status_code == 403  # no CSRF token
    assert client(app, ADMIN).get("/api/admin/photos").status_code == 401


def test_reissue_with_the_stored_or_a_new_picture(app):
    c, h = _issuer(app)
    repo, anna = app.state.repo, _pid(app, "Anna Lindqvist")
    before, old_card = repo.stored_photo(anna), next(x for x in repo.cards if x.card_no == "7K4M-92QX")
    new = take(c, h, anna).json()
    card = c.post(f"/api/admin/people/{anna}/cards", json={"reason": "renewal", "photo_id": new["id"]}, headers=h).json()
    assert card["layout"]["photo"] == new["image"] and card["photo"]["status"] == "new" and not card["photo"]["may_review"]
    assert card["stored_photo"] == repo.photo_url(before)               # the approver sees both
    assert repo.stored_photo(anna) is before                            # and the stored one counts until then
    assert c.post(f"/api/admin/photos/{new['id']}/review", json={"ok": True}, headers=h).status_code == 403

    adm, csrf = _admin(app)
    a = {"X-CSRF-Token": csrf}
    assert adm.get("/api/admin/photos").json()[0]["person"] == "Jonas Ek" and len(adm.get("/api/admin/photos").json()) == 1   # Anna's comes with her card
    assert adm.post(f"/api/admin/cards/{card['id']}/approve", headers=a).status_code == 400                                 # not without looking
    assert adm.post(f"/api/admin/cards/{card['id']}/approve", json={"photo_id": before.id}, headers=a).status_code == 400
    r = adm.post(f"/api/admin/cards/{card['id']}/approve", json={"photo_id": new["id"]}, headers=a).json()
    assert r["status"] == "approved" and r["photo"]["status"] == "approved" and r["may_print"]
    assert repo.stored_photo(anna).id == new["id"] and repo.card_layout(old_card)["photo"] == repo.photo_url(before)    # the old card is as it was
    printed = adm.post(f"/api/admin/cards/{card['id']}/print", headers=a).json()["layout"]
    assert printed["photo"] == new["image"] and "photo" not in repo.card(card["id"]).printed

    # Next time with the stored one, although a newer picture waits
    omar = _pid(app, "Jonas Ek")
    r = c.post(f"/api/admin/people/{omar}/cards", json={"reason": "damaged"}, headers=h).json()
    assert r["photo"]["status"] == "approved" and r["photo"]["id"] == repo.stored_photo(omar).id


def test_a_wrong_picture_stops_the_order_before_the_old_card_ends(app):
    c, h = _issuer(app)
    repo, anna = app.state.repo, _pid(app, "Anna Lindqvist")
    others = repo.stored_photo(_pid(app, "Jonas Ek")).id
    for bad in (others, 999999):
        assert c.post(f"/api/admin/people/{anna}/cards", json={"reason": "lost", "photo_id": bad}, headers=h).status_code == 400
    assert next(x for x in repo.cards if x.card_no == "7K4M-92QX").status == "active"


def test_someone_without_a_picture_gets_one_before_the_card_is_ordered(app):
    c, h = _issuer(app)
    repo = app.state.repo
    new = repo.add_person("Nils Provsson", None, "employee", "Site North")
    r = c.post(f"/api/admin/people/{new.id}/cards", json={"reason": "new"}, headers=h)
    assert r.status_code == 400 and "no picture" in r.json()["detail"]
    ph = take(c, h, new.id).json()
    assert c.post(f"/api/admin/people/{new.id}/cards", json={"reason": "new", "photo_id": ph["id"]}, headers=h).status_code == 200


def test_new_picture_on_a_card_on_its_way(app):
    c, csrf = _admin(app)
    h, repo = {"X-CSRF-Token": csrf}, app.state.repo
    cid = _card_id(c, "8MRW-5JH7")                                      # Omar's, approved with the stored picture
    omar = repo.card(cid).person_id
    first = take(c, h, omar, card_id=cid).json()
    second = take(c, h, omar, card_id=cid).json()                       # not good enough: another one
    assert first["id"] not in repo.photos and repo.card(cid).photo_id == second["id"]
    r = c.get(f"/api/admin/cards/{cid}").json()
    assert not r["may_print"] and "must be approved" in r["print_blockers"][0]
    assert take(c, h, _pid(app, "Anna Lindqvist"), card_id=cid).status_code == 404      # somebody else's card
    lisa = repo.account_by_username("adm-lisa")
    repo.review_photo(second["id"], False, lisa)                        # rejected: deleted, and the stored one is back
    assert second["id"] not in repo.photos and c.get(f"/api/admin/cards/{cid}").json()["may_print"]
    assert c.post(f"/api/admin/cards/{cid}/print", headers=h).status_code == 200
    assert take(c, h, omar, card_id=cid).status_code == 400             # printed: issue a new card


def test_without_second_approver_the_picture_is_stored_at_once(app):
    app.state.repo.policy["second_approver_cards"] = False
    c, h = _issuer(app)
    anna = _pid(app, "Anna Lindqvist")
    ph = take(c, h, anna).json()
    assert ph["status"] == "approved" and app.state.repo.stored_photo(anna).id == ph["id"]
    assert c.post(f"/api/admin/people/{anna}/cards", json={"reason": "damaged", "photo_id": ph["id"]}, headers=h).json()["may_print"]


def test_picture_on_a_held_card_waits_for_a_full_admin(app):
    c, h = _issuer(app)
    repo, anna = app.state.repo, _pid(app, "Anna Lindqvist")
    ph = take(c, h, anna).json()
    card = c.post(f"/api/admin/people/{anna}/cards", json={"reason": "damaged", "photo_id": ph["id"], "hold": True, "note": "Does not look alike"}, headers=h).json()
    photo, other_issuer = repo.photos[ph["id"]], repo.account_by_username("adm-lisa")
    other_issuer.admin_role = "issuer"
    assert not repo.may_review_photo(photo, other_issuer)
    erik = repo.account_by_username("adm-erik")
    assert repo.may_review_photo(photo, erik) and repo.approve_card(card["id"], erik, ph["id"]).status == "approved"
    assert repo.stored_photo(anna) is photo


def test_old_pictures_are_deleted(app):
    c, h = _issuer(app)
    repo, anna = app.state.repo, _pid(app, "Anna Lindqvist")
    erik, old = repo.account_by_username("adm-erik"), repo.stored_photo(anna)
    repo.review_photo(take(c, h, anna).json()["id"], True, erik)
    waiting = repo.pending_photo(_pid(app, "Jonas Ek"))
    assert old.replaced_at and repo.delete_old_photos() == 0
    old.replaced_at -= timedelta(days=31)
    waiting.taken_at -= timedelta(days=31)
    assert repo.delete_old_photos() == 1 and waiting.id not in repo.photos      # never approved
    assert old.id in repo.photos                                        # Anna's card with it still works
    for x in repo.cards_of(anna):
        x.status = "ended"
    assert repo.delete_old_photos() == 1 and old.id not in repo.photos and repo.stored_photo(anna)
    assert repo.card_layout(next(x for x in repo.cards if x.card_no == "7K4M-92QX"))["photo"] is None


def test_pictures_in_the_log(app):
    c, h = _issuer(app)
    anna = _pid(app, "Anna Lindqvist")
    c.get(f"/api/admin/people/{anna}/photos")
    ph = take(c, h, anna, source="import").json()
    app.state.repo.review_photo(ph["id"], False, app.state.repo.account_by_username("adm-erik"))
    events = [(e["who"], e["event"]) for e in app.state.repo.audit]
    assert ("adm-sara", "pictures opened") in events and ("adm-sara", "picture imported") in events and ("adm-erik", "picture rejected") in events
    assert not any("Anna" in e["detail"] for e in app.state.repo.audit if "picture" in e["event"])
