"""Sample data for demo mode. Never used in production mode."""
from __future__ import annotations

import random
from datetime import timedelta

from argon2 import PasswordHasher

from .repo import Account, Card, DemoRepo, Event, Org, Request, Right, now

# Demo sign-ins (demo mode only; see README). The TOTP secrets go into any authenticator app.
DEMO = {
    "anna":     ("user",     "demo-anna-2026",     "A5ISCDH3YEBPJ7XSJB5OH6Q57RVGF3B6"),
    "partner":  ("customer", "demo-partner-2026",  "2WDQRKUVREXN74TGXMPPHTDST7VT2KPN"),
    "adm-erik": ("admin",    "demo-erik-2026",     "JTHSAX67IQG4M6BBMP6W3X7F3YJPC37O"),   # bootstrap: then register a passkey
    "adm-lisa": ("admin",    "demo-lisa-2026",     "3OZJ73B4XNVWMNSDC4DN74A3D2BCR6GL"),
}


def seed(repo: DemoRepo) -> None:
    ph = PasswordHasher()
    k = repo.keys.active
    t = now()
    repo.zone_list = [
        # letter/fill/ink = card_zone in card_zones.sql. High security has no letter: never printed.
        {"name": "Office", "color": "#3b82f6", "min_factors": 1, "letter": "A", "fill": "#2563EB", "ink": "#FFFFFF"},
        {"name": "Technical", "color": "#f59e0b", "min_factors": 1, "letter": "T", "fill": "#F59E0B", "ink": "#11181F"},
        {"name": "High security", "color": "#ef4444", "min_factors": 2, "letter": None},
        {"name": "Parking", "color": "#64748b", "min_factors": 1, "letter": "P", "fill": "#475569", "ink": "#FFFFFF"},
    ]
    repo.locations = [
        {"id": 1, "name": "Organisation", "parent": None, "level": 0, "kind": "organisation", "zone": None},
        {"id": 2, "name": "Site A", "parent": 1, "level": 1, "kind": "site", "zone": "Office"},
        {"id": 3, "name": "Site B", "parent": 1, "level": 1, "kind": "site", "zone": "Office"},
        {"id": 4, "name": "Building A1", "parent": 2, "level": 2, "kind": "building", "zone": None},
        {"id": 5, "name": "Room 101", "parent": 4, "level": 3, "kind": "room", "zone": None},
        {"id": 6, "name": "Server room 102", "parent": 4, "level": 3, "kind": "room", "zone": "High security"},
        {"id": 7, "name": "Plant room", "parent": 4, "level": 3, "kind": "room", "zone": "Technical"},
        {"id": 8, "name": "Garage A", "parent": 2, "level": 2, "kind": "outdoor", "zone": "Parking"},
        {"id": 9, "name": "Building B1", "parent": 3, "level": 2, "kind": "building", "zone": None},
    ]
    repo.doors = [
        {"id": 1, "name": "A1 main entrance", "kind": "door", "zone": "Office", "place": "Building A1", "min_factors": 1, "max_offline_hours": 24, "status": "online"},
        {"id": 2, "name": "Server room 102", "kind": "airlock", "zone": "High security", "place": "Server room 102", "min_factors": 2, "max_offline_hours": 1, "status": "online"},
        {"id": 3, "name": "Plant room", "kind": "door", "zone": "Technical", "place": "Plant room", "min_factors": 1, "max_offline_hours": 24, "status": "online"},
        {"id": 4, "name": "Garage A barrier", "kind": "barrier", "zone": "Parking", "place": "Garage A", "min_factors": 1, "max_offline_hours": 72, "status": "offline"},
        {"id": 5, "name": "B1 turnstile", "kind": "turnstile", "zone": "Office", "place": "Building B1", "min_factors": 1, "max_offline_hours": 24, "status": "online"},
    ]
    repo.groups = [
        {"id": 1, "name": "Building A1, not server room", "include": ["Building A1"], "exclude": ["Server room 102"], "doors": 2},
        {"id": 2, "name": "Blue parking", "include": ["type: parking", "label: blue"], "exclude": [], "doors": 1},
        {"id": 3, "name": "Server room", "include": ["Building A1", "zone: High security"], "exclude": [], "doors": 1},
    ]
    repo.designs = [
        {"id": 1, "name": "Employee", "color": "#0f766e", "valid_years": 3},
        {"id": 2, "name": "External", "color": "#b45309", "valid_years": 1},
        {"id": 3, "name": "Visitor", "color": "#6b7280", "valid_years": 0},
    ]
    repo.providers = [
        {"id": 1, "name": "Entra ID", "kind": "oidc", "use": "Employees", "status": "active"},
        {"id": 2, "name": "BankID", "kind": "oidc", "use": "Strong identity check", "status": "active"},
        {"id": 3, "name": "Freja eID", "kind": "oidc", "use": "Externals", "status": "testing"},
    ]
    repo.sites = [
        {"id": 1, "name": "Site A", "node": "site-a-1", "last_sync": t - timedelta(minutes=2), "pending": 0, "status": "ok"},
        {"id": 2, "name": "Site B", "node": "site-b-1", "last_sync": t - timedelta(hours=3), "pending": 14, "status": "late"},
    ]

    anna = repo.add_person("Anna Lindqvist", "19850412-2384", "employee", "Site A")
    erik = repo.add_person("Erik Holm", "19790101-1234", "employee", "Site A")
    lisa = repo.add_person("Lisa Berg", "19900215-5678", "employee", "Site B")
    omar = repo.add_person("Omar Haddad", "19920330-4321", "employee", "Site B")
    org = Org(1, "Nordbygg AB", t + timedelta(days=200), 12, ["Office", "Technical"], "CC-4410", 2500)
    repo.orgs[org.id] = org
    pia = repo.add_person("Pia Nordin", None, "external", "Site A", org.id)
    jon = repo.add_person("Jonas Ek", None, "external", "Site A", org.id)
    sam = repo.add_person("Sami Laine", None, "external", "Site A", org.id)

    def acct(username, person, org_id=None, admin_kind=None, may_setup=False):
        kind, pw, secret = DEMO[username]
        a = Account(repo.next_id(), username, kind, person.id, repo.next_id(), ph.hash(pw),
                    org_id=org_id, admin_kind=admin_kind, may_setup=may_setup)
        a.totp_enc = k.encrypt(secret, f"account.totp_enc:{a.ref}")
        repo.accounts[a.id] = a
        return a

    acct("anna", anna)
    acct("partner", pia, org_id=org.id)
    acct("adm-erik", erik, admin_kind="personal", may_setup=True)
    acct("adm-lisa", lisa, admin_kind="personal")

    for p, design, n in ((anna, "Employee", "100231"), (erik, "Employee", "100198"), (lisa, "Employee", "100244"),
                         (omar, "Employee", "100250"), (pia, "External", "E20011"), (jon, "External", "E20012")):
        repo.cards.append(Card(repo.next_id(), n, p.id, design, "active", t + timedelta(days=400)))
    repo.cards.append(Card(repo.next_id(), "100102", anna.id, "Employee", "ended", t - timedelta(days=30), "replaced"))
    repo.cards.append(Card(repo.next_id(), "E20013", sam.id, "External", "ordered", t + timedelta(days=365), ordered_by=pia.id))
    repo.cards.append(Card(repo.next_id(), "100251", omar.id, "Employee", "approved", t + timedelta(days=700),
                           ordered_by=lisa.id, approved_by=anna.id))
    jon_photo = repo.people[jon.id]
    jon_photo.photo_status = "new"

    for p, zone, place, f in ((anna, "Office", "Site A", 1), (anna, "Parking", "Site A", 1), (erik, "Office", "Organisation", 1),
                              (erik, "High security", "Server room 102", 2), (lisa, "Office", "Site B", 1),
                              (omar, "Office", "Site B", 1), (pia, "Office", "Site A", 1), (pia, "Technical", "Site A", 1),
                              (jon, "Office", "Site A", 1)):
        repo.rights.append(Right(repo.next_id(), p.id, zone, place, t + timedelta(days=random.randint(30, 300)), f))

    repo.requests += [
        Request(repo.next_id(), anna.id, "Access: Technical", "Site A", "Maintenance of the ventilation project", anna.id, created_at=t - timedelta(hours=5)),
        Request(repo.next_id(), sam.id, "Access: Office", "Site A", "New external staff member", pia.id, cost_center="CC-4410", created_at=t - timedelta(days=1)),
        Request(repo.next_id(), omar.id, "Access: High security", "Server room 102", "On-call rota for the server room", omar.id, created_at=t - timedelta(hours=2)),
    ]

    rnd = random.Random(7)
    for i in range(60):
        p = rnd.choice([anna, erik, lisa, omar, pia, jon])
        door = rnd.choice(repo.doors)
        site = "Site B" if door["place"] == "Building B1" else "Site A"
        has = any(r.person_id == p.id and r.zone == door["zone"] and r.place in ("Organisation", site, door["place"])
                  for r in repo.rights)
        ok = has and rnd.random() > 0.05
        reason = "" if ok else ("no right" if not has else "more factors")
        repo.events.append(Event(t - timedelta(minutes=37 * (60 - i)), p.id, door["name"], "allow" if ok else "deny", reason))
    repo.events.append(Event(t - timedelta(minutes=4), None, "Server room 102", "deny", "unknown card"))

    repo.admin_rights = [
        {"id": 1, "account": "adm-erik", "role": "Chief", "place": "Organisation", "valid_to": (t + timedelta(days=80)).date().isoformat(), "given_by": "setup", "confirmed_by": "adm-lisa"},
        {"id": 2, "account": "adm-lisa", "role": "Site administrator", "place": "Site B", "valid_to": (t + timedelta(days=150)).date().isoformat(), "given_by": "adm-erik", "confirmed_by": None},
        {"id": 3, "account": "adm-omar", "role": "Reception", "place": "Site B", "valid_to": (t + timedelta(days=60)).date().isoformat(), "given_by": "adm-lisa", "confirmed_by": None},
    ]
    repo.emergency_sessions = [
        {"id": 1, "account": "adm-emergency-1", "at": t - timedelta(days=2), "reason": "Main admin locked out during door controller outage", "reviewed_by": None},
    ]
