"""Visitor cards that a site hands out while it cannot reach SISAL: the package, what the site tells, and the review."""
import json
import uuid
from datetime import timedelta

import pytest
from test_site_link import Admin, erik, karin  # noqa: F401  (fixtures)

from sisal_web.site_link import LinkRefused, now

NORTH, SOUTH = "Site North", "Site South"
V = "/api/admin/offline-visits"


class Page(Admin):
    def send(self, path, body=None, status=200):
        r = self.c.post(V + path, json=body or {}, headers={"X-CSRF-Token": self.csrf})
        assert r.status_code == status, r.text
        return r.json()

    def see(self):
        return self.c.get(V).json()


@pytest.fixture
def boss(app):
    return Page(app, "adm-erik")


def server(app, node="north-1"):
    return next(p for p in app.state.pretend.values() if p.node == node)


def told(app, **change):
    """What a site sends about one visit."""
    t, card = now().timestamp(), next(k["ref"] for k in app.state.repo.visitor_cards if k["site"] == NORTH)
    return {"ref": str(uuid.uuid4()), "rev": 1, "card": card, "name": "Eva Test", "host": "Nora Test", "made_by": "adm-sara", "approved_by": "adm-karin", "from": t - 60, "to": t + 3600,
            "ended": None, "returned": None, **change}


def send(app, *visits, node="north-1"):
    return server(app, node)._send("visits", app.state.repo.take_visits, {"visits": list(visits)})


def test_the_package_has_the_cards_and_the_doors_for_guests(app):
    r = app.state.repo
    v = r.site_admin_data(NORTH)["visitors"]
    assert v["issuers"] and v["second"] and [c["card_no"] for c in v["cards"]] == ["V-N01", "V-N02", "V-N03"]
    doors = {r._ref("door", d["id"]): d for d in r.doors}
    assert v["doors"] and all(doors[d["ref"]]["zone"] == "Common areas" and r.site_of(doors[d["ref"]]["place"]) == NORTH for d in v["doors"])
    assert "staff" in r.site_admin_data(NORTH)


def test_cards_are_added_and_retired_by_admins_of_the_site(app, boss):
    boss.send("/cards", {"site": SOUTH, "card_no": "v-s04"})
    boss.send("/cards", {"site": SOUTH, "card_no": "V-S04"}, 400)
    card = next(c for c in boss.see()["cards"] if c["card_no"] == "V-S04")
    boss.send(f"/cards/{card['ref']}/retire")
    boss.send(f"/cards/{card['ref']}/retire", status=400)
    assert "V-S04" not in [c["card_no"] for c in app.state.repo.site_admin_data(SOUTH)["visitors"]["cards"]]
    maja = Page(app, "adm-maja")                                       # Site South only
    maja.send("/cards", {"site": NORTH, "card_no": "V-N09"}, 404)
    assert maja.see()["visits"] == [] and {c["site"] for c in maja.see()["cards"]} == {SOUTH}
    assert Page(app, "adm-sara").c.get(V).status_code == 403          # an issuer


def test_a_visit_comes_twice_and_is_reviewed(app, boss, karin):
    r = app.state.repo
    r.site_visits.clear()
    v = told(app)
    assert send(app, v) == {"taken": 1}
    send(app, v)
    assert len(r.site_visits) == 1 and "Eva" not in str(r.site_visits)
    send(app, {**v, "name": "Somebody Else", "ended": now().timestamp(), "returned": False})
    row = boss.see()["visits"][0]
    assert (row["name"], row["returned"], row["reviewed_at"]) == ("Eva Test", False, None)
    assert karin.c.post(f"{V}/{v['ref']}/review", json={"in_order": True}, headers={"X-CSRF-Token": karin.csrf}).status_code == 403      # approved it
    boss.send(f"/{v['ref']}/review", {"in_order": False}, 400)
    boss.send(f"/{v['ref']}/review", {"in_order": False, "note": "The card is missing"})
    boss.send(f"/{v['ref']}/review", {"in_order": True}, 400)
    log = str([e["what"] + e["detail"] for e in r.audit])
    assert "visitor card not handed back" in log and "Eva" not in log


def test_a_site_cannot_tell_about_another_site_or_nonsense(app):
    with pytest.raises(ValueError, match="cannot be read"):
        send(app, told(app), node="south-1")
    for bad in ({"to": now().timestamp() + 86400}, {"ref": "x"}, {"name": None}, {"returned": True}, {"from": "now"}, {"card": str(uuid.uuid4())}, {"from": float(10 ** 30)}):
        with pytest.raises(ValueError, match="cannot be read"):
            send(app, told(app, **bad))
    v = told(app)
    send(app, v)
    with pytest.raises(ValueError, match="another"):
        send(app, {**v, "card": app.state.repo.visitor_cards[1]["ref"]})
    m = {"visits": [told(app)], "node": "north-1", "at": now().timestamp(), "nonce": "x"}
    with pytest.raises(LinkRefused):
        app.state.repo.take_visits(json.dumps(m), "AAAA")


def test_a_blocked_guest_is_pointed_out_and_old_visits_go(app, boss):
    r = app.state.repo
    person = next(p for p in r.people.values() if not p.blocked)
    person.blocked = True
    send(app, told(app, name=r.name(person.id).upper()))
    assert [v["same_name_blocked"] for v in boss.see()["visits"]].count(True) == 1
    for v in r.site_visits:
        v["from"], v["to"], v["ended"] = (now() - timedelta(days=d) for d in (32, 31, 31))
    assert r.delete_old_site_visits() == 2 and r.site_visits == []
    assert sum("without a review" in e["what"] for e in r.audit) == 2
