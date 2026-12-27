"""Set-up for the tests of the database scripts. See README.md in this folder.

The scripts run once, in the order that db/README.md gives, into two template databases: one central and one site database.
Every test then gets its own copies of them, so tests never see each other's rows and can run in any order.

The server is found as psql finds it (PGHOST, PGPORT, PGUSER, PGPASSWORD). The user must be a superuser, since the tests act as
the application's roles, so use a server that holds nothing else. Only databases named sisal_test_* are made and removed.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import re
import uuid
from pathlib import Path

import psycopg
import pytest

DB = Path(__file__).resolve().parent.parent
ORDER = re.findall(r"^\| \d+ \| \[(\w+)\]\(\1\.md\)", (DB / "README.md").read_text(encoding="utf-8"), re.M)
SITE_ORDER = ["site_database", "site_offline_local", "site_admin", "site_visitors"]     # each site's own database
OPTIONS = "-c client_min_messages=warning -c sisal.node=central-1"
SETUP = 1                                             # the actor that the set-up runs as
# Who signs in to the database as what. Members of the roles, as in a real installation, and never the owner of a table
LOGINS = {"portal": "app_admin", "web": "app_user", "job": "app_sync", "scan": "app_scan", "backup": "app_backup"}

# ---- the people of the small world below. Admin accounts have the same number as their person, and act as 1000 + that number
ADMIN_A, ADMIN_B, ISSUER_1, ISSUER_2, SITE_ADMIN = 1101, 1102, 1103, 1104, 1107     # SITE_ADMIN looks after SOUTH only
NORA, SAM = 105, 106                                  # employees at NORTH and at SOUTH
ORG, NORTH, SOUTH, N_OPS, N_PARKING, N_SECRET = 1, 10, 20, 11, 12, 13
COMMON, PARKING, OPS, SECRET = 1, 2, 3, 4             # zones
LOBBY_DOOR, OPS_DOOR, SECRET_DOOR = 1, 2, 4


def connect(name: str) -> psycopg.Connection:
    return psycopg.connect(dbname=name, options=OPTIONS, autocommit=True)


def run_script(con: psycopg.Connection, path: Path) -> None:
    """Run a whole file, as psql would. The scripts have their own BEGIN and COMMIT."""
    try:
        con.execute(path.read_text(encoding="utf-8"))
    except psycopg.Error as e:
        raise AssertionError(f"{path.name}: {e}") from e


@pytest.fixture(scope="session")
def templates():
    """The two template databases, with every script run and the small world filled in."""
    central, site = "sisal_test_central", "sisal_test_site"
    with connect("postgres") as server:
        for name in (central, site):
            server.execute(f"DROP DATABASE IF EXISTS {name}")
            server.execute(f"CREATE DATABASE {name} TEMPLATE template0 ENCODING 'UTF8'")
        with connect(central) as con:
            con.execute(f"SELECT set_config('app.actor_id', '{SETUP}', false)")
            run_script(con, DB / "tests" / "base_schema.sql")
            for name in ORDER:
                run_script(con, DB / f"{name}.sql")
            for login, role in LOGINS.items():
                if not con.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (f"sisal_test_{login}",)).fetchone():
                    con.execute(f"CREATE ROLE sisal_test_{login} NOLOGIN")
                con.execute(f"GRANT {role} TO sisal_test_{login}")
            fill(con)
        with connect(site) as con:
            for name in SITE_ORDER:
                run_script(con, DB / f"{name}.sql")
        yield central, site
        for name in (central, site):
            server.execute(f"DROP DATABASE {name} WITH (FORCE)")


def fill(con: psycopg.Connection) -> None:
    """Two sites, four zones, seven people and five admins."""
    q = con.execute
    q("""INSERT INTO zone (id, name, guest_default, is_parking, min_factors, explicit_only) VALUES
         (1,'Common areas',true,false,1,false), (2,'Parking',false,true,1,false), (3,'Operations',false,false,1,false), (4,'Secret',false,false,2,true)""")
    q("""INSERT INTO card_zone (id, letter, name, fill, ink, sort_order) VALUES
         (1,'A','Common','#F7C600','#11181F',1), (2,'B','Operations','#7CC8F2','#11181F',2), (3,'P','Parking','#1B7A48','#FFFFFF',3)""")
    q("UPDATE zone SET card_zone_id = CASE id WHEN 1 THEN 1 WHEN 2 THEN 3 WHEN 3 THEN 2 END WHERE id < 4")
    for i, parent, kind, code, zone in [(ORG, None, 1, "ORG", None), (NORTH, 1, 2, "N", COMMON), (SOUTH, 1, 2, "S", COMMON), (N_OPS, 10, 3, "N-ops", OPS),
                                        (N_PARKING, 10, 7, "N-park", PARKING), (N_SECRET, 10, 6, "N-secret", SECRET), (21, 20, 3, "S-ops", OPS)]:
        q("INSERT INTO location (id, parent_id, type_id, code, name, environment, zone_id) VALUES (%s,%s,%s,%s,%s,'indoor',%s)", (i, parent, kind, code, code, zone))
    for i, a, b in [(LOBBY_DOOR, ORG, NORTH), (OPS_DOOR, NORTH, N_OPS), (3, ORG, SOUTH), (SECRET_DOOR, NORTH, N_SECRET), (5, NORTH, N_PARKING)]:
        q("INSERT INTO access_point (id, name, kind, from_location_id, to_location_id) VALUES (%s,%s,'door',%s,%s)", (i, f"door {i}", a, b))
    for p in range(101, 108):
        q("INSERT INTO person (id, name_enc, key_id) VALUES (%s,'\\x01',1)", (p,))
        q("INSERT INTO employment (person_id, manager_id, valid_from) VALUES (%s,101,current_date-10)", (p,))
        q("INSERT INTO person_location (person_id, location_id) VALUES (%s,%s)", (p, SOUTH if p in (106, 107) else NORTH))
        q("INSERT INTO actor (id, kind, person_id, name) VALUES (%s,2,%s,'user')", (p, p))
    q("INSERT INTO credential_type (id) VALUES (1), (2)")
    q("INSERT INTO card_design (id, code, version, credential_type_id, layout, kind) VALUES (1,'emp',1,1,'{}','id'), (2,'permit',1,2,'{}','permit')")
    issuer = q("SELECT id FROM data_role WHERE code = 'issuer'").fetchone()[0]
    q("INSERT INTO data_role (id, code, name, can_delegate, two_person, max_days) VALUES (90,'admin','Admin',true,false,365), (91,'siteadmin','Site admin',true,false,365)")
    q("""INSERT INTO data_role_permission (role_id, class_code, action)
         SELECT r, c.code, a FROM unnest(ARRAY[90,91]) r, data_class c, unnest(ARRAY['read','create','update']) a""")
    q("INSERT INTO data_role_inclusion (role_id, includes_id) VALUES (90,91), (91,%s)", (issuer,))
    q("INSERT INTO data_role_zone (role_id, zone_id) VALUES (%s,1), (%s,2)", (issuer, issuer))
    for p, role, place in [(101, 90, ORG), (102, 90, ORG), (103, issuer, NORTH), (104, issuer, NORTH), (107, 91, SOUTH)]:
        q("INSERT INTO admin_account (id, code, kind, owner_id, status, valid_to) VALUES (%s,%s,'personal',%s,'active',now()+interval '300 days')", (p, f"adm{p}", p))
        q("INSERT INTO actor (id, kind, person_id, name, admin_account_id) VALUES (%s,4,%s,'admin',%s)", (p + 1000, p, p))
        q("""INSERT INTO admin_right (id, account_id, role_id, location_id, valid_from, valid_to, approved_by)
             VALUES (%s,%s,%s,%s,now()-interval '1 day',now()+interval '300 days',101)""", (p, p, role, place))


class World:
    """A copy of the central database and of a site database, and short ways to act in them."""

    def __init__(self, central: psycopg.Connection, site: psycopg.Connection):
        self.central, self.site, self.sessions, self._ids = central, site, {}, itertools.count(1000)

    def new_id(self) -> int:
        return next(self._ids)

    # ---- acting
    def owner(self, sql: str, *args) -> list:
        """Run as the owner of the tables, whom no access rule stops. For the set-up, and to look at the result."""
        with self.central.transaction():
            self.central.execute("SELECT set_config('app.actor_id', %s, true)", (str(SETUP),))
            r = self.central.execute(sql, args or None)
            return r.fetchall() if r.description else []

    def run(self, login: str, actor: int, sql: str, *args):
        """Run one statement as the application would: signed in as `login`, for `actor`. Returns rows, or how many were changed."""
        with self.central.transaction():
            self.central.execute(f"SET LOCAL SESSION AUTHORIZATION sisal_test_{login}")
            self.central.execute("SELECT set_config('app.actor_id', %s, true), set_config('app.admin_session', %s, true)",
                                 (str(actor), self.sessions.get(actor, "")))
            r = self.central.execute(sql, args or None)
            return r.fetchall() if r.description else r.rowcount

    def admin(self, actor: int, sql: str, *args):
        """As run(), for an admin or issuer, with an open admin session."""
        if actor not in self.sessions:
            self.sessions[actor] = str(self.run("portal", actor, "SELECT open_admin_session(%s, 'passkey', '{1,3}')", actor - 1000)[0][0])
        return self.run("portal", actor, sql, *args)

    def job(self, sql: str, *args):
        """As the nightly jobs and the sync."""
        return self.run("job", SETUP, sql, *args)

    # ---- everyday work
    def approved_card(self, person: int = NORA, days: int = 300, design: int = 1) -> int:
        """Picture, order by one issuer and approval by the other. Returns the card's id."""
        card = self.new_id()
        self.admin(ISSUER_1, "SELECT add_photo(%s,%s,%s,'\\x00',1::smallint,'camera')", card, uuid.uuid4(), person)
        self.admin(ISSUER_1, "SELECT order_card(%s,%s,%s,%s,%s,%s,'\\x01',1::smallint,now(),now()+make_interval(days => %s))",
                   card, card, f"C{card}", person, design, card, days)
        self.admin(ISSUER_2, "SELECT approve_card(%s,%s)", card, card)
        return card

    def hand_over(self, card: int) -> int:
        """Produce an approved card, take the consent at the desk, and hand it over."""
        self.admin(ISSUER_2, "SELECT card_produced(%s,%s,1::smallint)", card, b"key %d" % card)
        self.admin(ISSUER_1, "SELECT answer_consent(%s,true,true,'v1','sv','{}')", card)
        self.admin(ISSUER_2, "SELECT hand_over_card(%s,'passport')", card)
        return card

    def card(self, person: int = NORA, days: int = 300) -> int:
        """A card in use."""
        return self.hand_over(self.approved_card(person, days))

    def status(self, card: int) -> tuple:
        """(status, end_reason) of a card."""
        return self.owner("SELECT status, end_reason FROM issued_card WHERE id = %s", card)[0]

    def qr(self, card: int):
        return self.owner("SELECT qr_ref FROM issued_card WHERE id = %s", card)[0][0]

    def guest(self, zones: str = "{1}") -> int:
        """Register a guest of NORA at NORTH. Returns the visit's id."""
        return self.admin(ISSUER_1, """SELECT register_guest(%s,null,%s,'\\x01',10,105,'\\x01','\\x01','\\x01','\\x01','\\x01',null,null,null,
                                       1::smallint,current_date+2,%s::int[])""", uuid.uuid4(), self.new_id(), zones)[0][0]

    def guest_card(self, visit: int) -> int:
        """A guest's card in use."""
        card = self.new_id()
        self.admin(ISSUER_1, "SELECT order_guest_card(%s,%s,%s,%s,1,'\\x01',1::smallint)", card, card, f"G{card}", visit)
        self.admin(ISSUER_2, "SELECT approve_card(%s)", card)
        return self.hand_over(card)

    # ---- a site with doors
    def primary(self) -> None:
        """Make this central server the primary."""
        self.owner("INSERT INTO central_node VALUES (1,'central-1','\\x01',1)")
        self.owner("INSERT INTO central_term (term, node_id, reason, started_at) VALUES (1,1,'first',now())")

    def connect_site(self) -> None:
        """Connect the site database as the server at NORTH."""
        self.primary()
        self.attach_site()

    def attach_site(self) -> None:
        """Attach the server: started and confirmed by one admin, approved by another. The messages from the server are made up."""
        key, code = b"key of north-1", hashlib.sha256(b"code").digest()
        a = self.admin(ADMIN_A, "SELECT start_site_attach(10,'north-1',%s)", code)[0][0]
        self.job("SELECT site_attach_hello(%s,'north-1',%s,'10.1.2.3')", code, key)
        self.job("SELECT save_site_checks(%s,%s,%s)", a, key, json.dumps([{"id": str(i), "status": "pass"} for i in range(10)]))
        self.admin(ADMIN_A, "SELECT confirm_site_attach(%s,%s)", a, hashlib.sha256(key).digest()[:10])
        self.admin(ADMIN_B, "SELECT approve_site_attach(%s,1)", a)
        self.site.execute("INSERT INTO site_config (site_ref) VALUES (%s)", self.owner("SELECT public_ref FROM location WHERE id = 10")[0])

    def sync(self) -> int:
        """Fetch what has changed to the site, and return how many changes there were."""
        version, term = self.site.execute("SELECT version, term FROM site_config").fetchone()
        package = self.job("SELECT fetch_package(1,%s,%s)", version, term)[0][0]
        self.site.execute("SELECT apply_package(%s)", (json.dumps(package),))
        return len(package["changes"])

    def door(self, door: int, card: int, extra_factors: tuple = ()) -> str:
        """What the site answers when a card is held to a door."""
        point = self.owner("SELECT public_ref FROM access_point WHERE id = %s", door)[0][0]
        key = self.owner("SELECT k.public_ref FROM credential k JOIN issued_card c ON c.credential_id = k.id WHERE c.id = %s", card)[0][0]
        r = self.site.execute("SELECT check_card(%s,%s,%s::smallint[])", (point, key, list(extra_factors))).fetchone()[0]
        return str(r)


@pytest.fixture
def world(templates):
    """A World of its own for each test."""
    names = ["sisal_test_copy_central", "sisal_test_copy_site"]
    with connect("postgres") as server:
        for name, template in zip(names, templates):
            server.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
            server.execute(f"CREATE DATABASE {name} TEMPLATE {template}")
        try:
            with connect(names[0]) as central, connect(names[1]) as site:
                yield World(central, site)
        finally:
            for name in names:
                server.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def refused():
    """`with refused("words"):` the database must refuse, with these words in the message."""
    return lambda words: pytest.raises(psycopg.Error, match=words)
