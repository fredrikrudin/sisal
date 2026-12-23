"""Driver permits: the levels on them, and that they end with the clearance."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from conftest import ADMIN_A, NORA, NORTH

PERMIT = 2                                            # the card design for permits


@pytest.fixture
def permit(world):
    """Levels B and C at NORTH, and permit(): a permit for NORA with both, in use."""
    world.admin(ADMIN_A, "INSERT INTO permit_level (owner_site, code, name) VALUES (%s,'B','Truck'), (%s,'C','Loader')", NORTH, NORTH)

    def make() -> int:
        card = world.approved_card(design=PERMIT)
        world.admin(ADMIN_A, "INSERT INTO issued_card_level (card_id, level_id, position) SELECT %s, id, id FROM permit_level", card)
        return world.hand_over(card)
    return make


def clear(world, code: str, days: int) -> None:
    """Replace the clearance for a level, in one transaction as the application does."""
    world.owner(f"""DO $$ DECLARE l int := (SELECT id FROM permit_level WHERE code = '{code}');
                    BEGIN
                      UPDATE permit_clearance SET revoked_at = now(), revoked_by = 'api:training' WHERE level_id = l AND revoked_at IS NULL;
                      INSERT INTO permit_clearance (person_id, level_id, source, valid_to)
                      VALUES ({NORA}, l, 'api:training', now() + interval '{days} days');
                    END $$""")


def days_left(world, card: int) -> int:
    return world.owner("SELECT round(extract(epoch FROM valid_to - now()) / 86400)::int FROM issued_card WHERE id = %s", card)[0][0]


def test_vehicle_symbol_is_a_known_one_or_none(world, permit, refused):
    world.admin(ADMIN_A, "UPDATE permit_level SET vehicle = 'forklift' WHERE code = 'B'")
    with refused("permit_level_vehicle_check"):
        world.admin(ADMIN_A, "UPDATE permit_level SET vehicle = 'spaceship' WHERE code = 'C'")
    assert world.owner("SELECT vehicle FROM permit_level ORDER BY code") == [("forklift",), (None,)]


def test_vehicle_symbols_are_the_same_in_the_web_app():
    root = Path(__file__).resolve().parents[2]
    def names(path: str, part: str, name: str) -> list[str]:
        return re.findall(name, re.search(part, (root / path).read_text("utf-8"), re.S | re.M).group(1), re.M)
    sql = names("db/driver_permit.sql", r"CHECK \(vehicle IN \((.*?)\)\)", r"'(\w+)'")
    assert sql == names("web/sisal_web/repo.py", r"^VEHICLES = \((.*?)\)", r'"(\w+)"')
    assert sql == names("web/frontend/src/shared/vehicles.tsx", r"VEHICLES: (.*?)^}", r"^  (\w+): \{ label:")


def test_only_a_permit_has_levels(world, permit, refused):
    permit()
    with refused("Only a driver permit"):
        world.admin(ADMIN_A, "INSERT INTO issued_card_level (card_id, level_id, position) SELECT %s, min(id), 1 FROM permit_level", world.approved_card())


def test_permit_ends_with_the_clearance(world, permit):
    id_card = world.card()
    clear(world, "B", 100)
    card = permit()
    assert days_left(world, card) == 100                      # from the start: not longer than the clearance
    clear(world, "C", 50)
    assert days_left(world, card) == 50                       # replacing one does not end the permit
    clear(world, "C", 200)
    assert days_left(world, card) == 50                       # never extended
    world.admin(ADMIN_A, """UPDATE permit_clearance SET revoked_at = now(), revoked_by = 'admin:adm101'
                             WHERE revoked_at IS NULL AND level_id = (SELECT id FROM permit_level WHERE code = 'B')""")
    assert world.status(card) == ("ended", "clearance")
    assert world.status(id_card) == ("active", None)


def test_clearance_that_has_run_out_ends_the_permit(world, permit):
    card = permit()                                           # given by an admin, without a clearance
    assert days_left(world, card) == 300
    clear(world, "B", -1)
    assert world.status(card) == ("ended", "clearance")
