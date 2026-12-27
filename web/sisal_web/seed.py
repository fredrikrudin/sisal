"""Sample data for demo mode. Never used in production mode."""
from __future__ import annotations

import random
import secrets
import uuid
from datetime import time, timedelta

from argon2 import PasswordHasher

from .photos import demo_photo
from .repo import Account, Card, DemoRepo, Event, Org, Request, Right, now, today

# Demo sign-ins (demo mode only; see README). The TOTP secrets go into any authenticator app.
DEMO = {
    "anna":     ("user",     "demo-anna-2026",     "A5ISCDH3YEBPJ7XSJB5OH6Q57RVGF3B6"),
    "partner":  ("customer", "demo-partner-2026",  "2WDQRKUVREXN74TGXMPPHTDST7VT2KPN"),
    "omar":     ("user",     "demo-omar-2026",     None),     # no second factor yet: enrols with a code
    "adm-erik": ("admin",    None,                 None),     # admins have no password: enrol a passkey
    "adm-lisa": ("admin",    None,                 None),
    "adm-sara": ("admin",    None,                 None),     # issuer: guard at Site North
    "adm-maja": ("admin",    None,                 None),     # full admin with the setup right, Site South only
    "adm-nils": ("admin",    None,                 None),     # five more issuers at Site North, for the quick login screen
    "adm-elin": ("admin",    None,                 None),
    "adm-amir": ("admin",    None,                 None),
    "adm-tove": ("admin",    None,                 None),
    "adm-karl": ("admin",    None,                 None),
    "adm-karin": ("admin",   None,                 None),     # second admin with the setup right for every site
}
# One-time enrolment codes, as the service desk would hand over after an ID check. In production a
# code lives 30 minutes; the demo ones last 30 days. adm-erik's comes from the setup script.
DEMO_ENROL = {
    "adm-erik": "E7RK2-ADM1N-S3T9P-2026Q",
    "adm-lisa": "B3RG4-ADM1N-K8W2R-2026Q",
    "omar":     "0MAR5-N3WVS-R7KQ2-2026Q",
    "adm-sara": "S4RA7-GVARD-N7KQ2-2026Q",
    "adm-maja": "M4JA8-S0VTH-W3KQ2-2026Q",
    "adm-nils": "N1RS6-GVARD-K2WQ7-2026Q",
    "adm-elin": "E3RN5-GVARD-P8KQ2-2026Q",
    "adm-amir": "AM1R7-GVARD-T4KQ9-2026Q",
    "adm-tove": "T0VE2-GVARD-H6KQ3-2026Q",
    "adm-karl": "KAR12-GVARD-W5KQ8-2026Q",
    "adm-karin": "K4R1N-ADM1N-B7K2P-2026Q",
}
# Demo key for the card verification API (demo only; real keys are random and shown once)
DEMO_VERIFY_KEY = "svk_demo-reception-tablet-2026"
DEMO_TRAINING_KEY = "svk_demo-training-system-2026"     # may set driver permit clearances
DEMO_GUEST_KEY = "svk_demo-parking-barrier-2026"        # may read guests and their vehicles


def seed(repo: DemoRepo) -> None:
    """Fill the repo with sample people, cards, rights, requests and door events. Names and numbers are made up."""
    ph = PasswordHasher()
    k = repo.keys.active
    t = now()
    # Access zones. "card" = the letter printed for it (zone.card_zone_id). High security has none: never printed.
    repo.zone_list = [
        {"name": "Common areas", "color": "#F7C600", "min_factors": 1, "card": "A"},
        {"name": "Office", "color": "#7CC8F2", "min_factors": 1, "card": "B"},
        {"name": "Operations", "color": "#1B7A48", "min_factors": 1, "card": "C"},
        {"name": "Technical", "color": "#B3246F", "min_factors": 1, "card": "D"},
        {"name": "Parking", "color": "#3B2A80", "min_factors": 1, "card": "E"},
        {"name": "High security", "color": "#ef4444", "min_factors": 2, "card": None},
        # A zone that only Site South has. Its letter is that of Common areas, so the card needs no new one
        {"name": "Harbour", "color": "#F7C600", "min_factors": 1, "card": "A", "site": "Site South", "issuers": True},
    ]
    # The five printed tiles of the agreed card design (card_zone, the colours in card_zones.sql)
    repo.card_zones = [
        {"letter": "A", "name": "Common areas", "means": "Entrances, corridors, canteen", "fill": "#F7C600", "ink": "#11181F"},
        {"letter": "B", "name": "Offices", "means": "Office floors and meeting rooms", "fill": "#7CC8F2", "ink": "#11181F"},
        {"letter": "C", "name": "Operations", "means": "Work areas and stores", "fill": "#1B7A48", "ink": "#FFFFFF"},
        {"letter": "D", "name": "Technical", "means": "Workshops, ventilation, electrical rooms", "fill": "#B3246F", "ink": "#FFFFFF"},
        {"letter": "E", "name": "Vehicles", "means": "Garages, yards, staff parking", "fill": "#3B2A80", "ink": "#FFFFFF"},
    ]
    # Issuer texts on the card. Demo values; set your own company, check address, phone and post box in setup.
    repo.card_text = {"company": "COMPANY", "check_host": "", "lost_phone": "+46 10 000 00 00",
                      "return_to": "Box 100, 100 00 Stockholm"}
    repo.locations = [
        {"id": 1, "name": "Organisation", "parent": None, "level": 0, "kind": "organisation", "zone": None},
        {"id": 2, "name": "Site North", "code": "NTH", "parent": 1, "level": 1, "kind": "site", "zone": "Common areas"},
        {"id": 3, "name": "Site South", "code": "STH", "parent": 1, "level": 1, "kind": "site", "zone": "Common areas"},
        {"id": 4, "name": "Building A1", "parent": 2, "level": 2, "kind": "building", "zone": None},
        {"id": 5, "name": "Room 101", "parent": 4, "level": 3, "kind": "room", "zone": None},
        {"id": 6, "name": "Server room 102", "parent": 4, "level": 3, "kind": "room", "zone": "High security"},
        {"id": 7, "name": "Plant room", "parent": 4, "level": 3, "kind": "room", "zone": "Technical"},
        {"id": 8, "name": "Garage A", "parent": 2, "level": 2, "kind": "outdoor", "zone": "Parking"},
        {"id": 9, "name": "Building B1", "parent": 3, "level": 2, "kind": "building", "zone": None},
        # A site that waits for its server, to try the guide under Settings > Sites with
        {"id": 10, "name": "Site East", "code": "EST", "parent": 1, "level": 1, "kind": "site", "zone": "Common areas"},
        {"id": 11, "name": "Building C1", "parent": 10, "level": 2, "kind": "building", "zone": None},
    ]
    repo.doors = [
        {"id": 1, "name": "A1 main entrance", "kind": "door", "zone": "Office", "place": "Building A1", "min_factors": 1, "max_offline_hours": 24, "status": "online"},
        {"id": 2, "name": "Server room 102", "kind": "airlock", "zone": "High security", "place": "Server room 102", "min_factors": 2, "max_offline_hours": 1, "status": "online"},
        {"id": 3, "name": "Plant room", "kind": "door", "zone": "Technical", "place": "Plant room", "min_factors": 1, "max_offline_hours": 24, "status": "online"},
        {"id": 4, "name": "Garage A barrier", "kind": "barrier", "zone": "Parking", "place": "Garage A", "min_factors": 1, "max_offline_hours": 72, "status": "offline"},
        {"id": 5, "name": "B1 turnstile", "kind": "turnstile", "zone": "Office", "place": "Building B1", "min_factors": 1, "max_offline_hours": 24, "status": "online"},
        {"id": 6, "name": "C1 main entrance", "kind": "door", "zone": "Office", "place": "Building C1", "min_factors": 1, "max_offline_hours": 24, "status": "offline"},
        {"id": 7, "name": "C1 store", "kind": "door", "zone": "Operations", "place": "Building C1", "min_factors": 1, "max_offline_hours": 24, "status": "offline"},
    ]
    repo.groups = [
        {"id": 1, "name": "Building A1, not server room", "include": ["Building A1"], "exclude": ["Server room 102"], "doors": 2, "site": "Site North"},
        {"id": 2, "name": "Blue parking", "include": ["type: parking", "label: blue"], "exclude": [], "doors": 1, "site": "Site North"},
        {"id": 3, "name": "Server room", "include": ["Building A1", "zone: High security"], "exclude": [], "doors": 1, "site": "Site North"},
    ]
    # Card types of the agreed design: band colour, guilloche tint and the label under the name
    repo.designs = [
        {"id": 1, "name": "Employee", "type": "employee", "color": "#12407F", "band": "#12407F", "tint": "#D3DEEE", "label": "EMPLOYEE", "valid_years": 2, "standard": True},
        {"id": 2, "name": "Contractor", "type": "contractor", "color": "#A33B00", "band": "#A33B00", "tint": "#F5DDCF", "label": "CONTRACTOR", "valid_years": 2, "standard": True},
        {"id": 3, "name": "Visitor", "type": "visitor", "color": "#3A3F45", "band": "#3A3F45", "tint": "#DFE2E5", "label": "ESCORT ONLY", "valid_years": 0},
        # Proposal (Pezon 2026-12-22: "temporary cards, yet to be designed"): 1 to 365 days, chosen at issue
        {"id": 4, "name": "Temporary", "type": "temporary", "color": "#006D77", "band": "#006D77", "tint": "#CDE6E8", "label": "TEMPORARY",
         "valid_years": 0, "max_days": 365},
        # Proposal (Pezon 2026-12-22): driver permit, its own card; the zone area shows the permit levels instead
        {"id": 5, "name": "Driver permit", "type": "permit", "color": "#F2B705", "band": "#F2B705", "band_text": "#14171A", "label_color": "#7A5900",
         "tint": "#FBEBB5", "label": "DRIVER PERMIT", "valid_years": 2},
    ]
    repo.providers = [
        {"id": 1, "name": "Entra ID", "kind": "oidc", "use": "Employees", "status": "active"},
        {"id": 2, "name": "BankID", "kind": "oidc", "use": "Strong identity check", "status": "active"},
        {"id": 3, "name": "Freja eID", "kind": "oidc", "use": "Externals", "status": "testing"},
    ]
    repo.sites = [
        {"id": 1, "name": "Site North", "node": "north-1", "last_sync": t - timedelta(minutes=2), "pending": 0, "status": "ok"},
        {"id": 2, "name": "Site South", "node": "south-1", "last_sync": t - timedelta(hours=3), "pending": 14, "status": "late"},
        {"id": 3, "name": "Site East", "node": None, "last_sync": None, "pending": 0, "status": "not connected"},
    ]
    # Blank cards for when a site cannot reach SISAL, and a visit from the last time that Site North could not
    repo.visitor_cards = [{"ref": str(uuid.uuid4()), "site": site, "card_no": f"V-{letter}0{i}", "qr_ref": secrets.token_hex(12).upper(), "added_by": "adm-erik",
                           "added_at": t - timedelta(days=60), "retired_at": None} for site, letter in (("Site North", "N"), ("Site South", "S")) for i in (1, 2, 3)]
    ref, start = str(uuid.uuid4()), t - timedelta(hours=26)
    enc = lambda f, x: repo.keys.active.encrypt(x, f"site_visit.{f}_enc:{ref}")
    repo.site_visits = [{"ref": ref, "site": "Site North", "card": repo.visitor_cards[0]["ref"], "card_no": "V-N01", "name_enc": enc("name", "Ulla Provsson"), "host_enc": enc("host", "Anna Lindqvist"),
                         "key_id": repo.keys.active_id, "made_by": "adm-sara", "approved_by": "adm-karin", "from": start, "to": start + timedelta(hours=12), "ended": start + timedelta(hours=3),
                         "returned": True, "received": start + timedelta(hours=5), "reviewed_by": None, "reviewed_at": None, "in_order": None, "note": None}]

    anna = repo.add_person("Anna Lindqvist", "19850412-2386", "employee", "Site North")
    erik = repo.add_person("Erik Holm", "19790101-1234", "employee", "Site North")
    lisa = repo.add_person("Lisa Berg", "19900215-5670", "employee", "Site South")
    omar = repo.add_person("Omar Haddad", "19920330-4325", "employee", "Site South")
    for p, role in ((anna, "Security coordinator"), (erik, "Facilities manager"), (lisa, "Site manager"), (omar, "Technician")):
        p.role = role
    org = Org(1, "Nordbygg AB", t + timedelta(days=200), 12, ["Office", "Technical"], "CC-4410", 2500, sites=["Site North", "Site South"])
    repo.orgs[org.id] = org
    pia = repo.add_person("Pia Nordin", None, "external", "Site North", org.id)
    jon = repo.add_person("Jonas Ek", None, "external", "Site North", org.id)
    sam = repo.add_person("Sami Laine", None, "external", "Site North", org.id)

    def acct(username, person, org_id=None, admin_kind=None, may_setup=False, admin_role="admin", scope_sites=None, until=None):
        """A demo account for a person, with the password and TOTP secret from DEMO."""
        kind, pw, secret = DEMO[username]
        a = Account(repo.next_id(), username, kind, person.id, repo.next_id(), ph.hash(pw) if pw else None,
                    org_id=org_id, admin_kind=admin_kind, may_setup=may_setup, admin_role=admin_role, scope_sites=scope_sites, admin_until=until and (t + timedelta(days=until)).date())
        if secret:
            a.totp_enc = k.encrypt(secret, f"account.totp_enc:{a.ref}")
        repo.accounts[a.id] = a
        return a

    acct("anna", anna)
    acct("partner", pia, org_id=org.id)
    acct("adm-erik", erik, admin_kind="personal", may_setup=True, until=80)
    lisa_adm = acct("adm-lisa", lisa, admin_kind="personal", until=150)
    erik_adm = repo.account_by_username("adm-erik")
    omar_acc = acct("omar", omar)
    # Own company and partner directories; people inherit tenant ID and AD domain unless they have their own
    repo.own_directory = {"tenant_id": "72f988bf-86f1-41af-91ab-2d7cd011db47", "ad_domain": "corp.example.se"}
    org.tenant_id = "4d1c8a2e-7b3f-4e6a-9c1d-2f5e8b7a9c30"
    # Directory links (matching only): Anna in AD and Entra ID, Erik in AD, Jonas in the partner's HR system
    repo.directory_links += [
        {"id": repo.next_id(), "person_id": anna.id, "kind": "ad", "key": "S-1-5-21-1004336348-1177238915-682003330-1105",
         "sid": "S-1-5-21-1004336348-1177238915-682003330-1105", "object_guid": "3f2504e0-4f89-41d3-9a0c-0305e82c3301",
         "domain": None, "added_by": "setup", "added_at": "2026-12-01T09:00:00+00:00"},
        {"id": repo.next_id(), "person_id": anna.id, "kind": "entra",
         "key": "6b9f2c1e-8d4a-4e3b-9c5f-1a2b3c4d5e6f",
         "tenant_id": None, "object_id": "6b9f2c1e-8d4a-4e3b-9c5f-1a2b3c4d5e6f",
         "added_by": "setup", "added_at": "2026-12-01T09:00:00+00:00"},
        {"id": repo.next_id(), "person_id": erik.id, "kind": "ad", "key": "S-1-5-21-1004336348-1177238915-682003330-1187",
         "sid": "S-1-5-21-1004336348-1177238915-682003330-1187", "object_guid": None, "domain": "emea.corp.example.se",
         "added_by": "setup", "added_at": "2026-12-01T09:00:00+00:00"},
        {"id": repo.next_id(), "person_id": jon.id, "kind": "other", "key": "nordbygg hr/NB-20417", "system": "Nordbygg HR",
         "external_id": "NB-20417", "added_by": "setup", "added_at": "2026-12-01T09:00:00+00:00"},
    ]
    sara = repo.add_person("Sara Lund", "19880707-1124", "employee", "Site North")
    sara.role = "Security guard"
    sara_adm = acct("adm-sara", sara, admin_kind="personal", admin_role="issuer", scope_sites=["Site North"], until=60)
    maja = repo.add_person("Maja Ström", "19830512-1231", "employee", "Site South")
    maja.role = "Site security manager"
    maja_adm = acct("adm-maja", maja, admin_kind="personal", may_setup=True, scope_sites=["Site South"], until=200)
    repo.issue_enrolment(maja_adm, erik_adm, "passport", "first", timedelta(days=30), DEMO_ENROL["adm-maja"])
    repo.issue_enrolment(sara_adm, erik_adm, "passport", "first", timedelta(days=30), DEMO_ENROL["adm-sara"])
    repo.issue_enrolment(erik_adm, None, "passport", "first", timedelta(days=30), DEMO_ENROL["adm-erik"])
    repo.issue_enrolment(lisa_adm, erik_adm, "national_id", "first", timedelta(days=30), DEMO_ENROL["adm-lisa"])
    repo.add_verify_client("Reception tablet, Site North", ["verify", "reason"], "setup", DEMO_VERIFY_KEY, sites=["Site North"])
    repo.add_verify_client("Training system (demo)", ["permit_clearance"], "setup", DEMO_TRAINING_KEY)
    repo.issue_enrolment(omar_acc, erik_adm, "driving_licence", "first", timedelta(days=30), DEMO_ENROL["omar"])

    # Card numbers: 8 characters without look-alikes (0/O, 1/I), printed as XXXX-XXXX
    for p, design, n in ((anna, "Employee", "7K4M-92QX"), (erik, "Employee", "3HV8-PT6W"), (lisa, "Employee", "9RZD-4KM2"),
                         (omar, "Employee", "5QJN-8XC3"), (pia, "Contractor", "C2WF-7HR9"), (jon, "Contractor", "C6TB-3MZ4")):
        repo.cards.append(Card(repo.next_id(), n, p.id, design, "active", t + timedelta(days=400)))
    repo.cards.append(Card(repo.next_id(), "4DXP-6NB8", anna.id, "Employee", "ended", t - timedelta(days=30), "replaced"))
    repo.cards.append(Card(repo.next_id(), "C8KS-2VQ5", sam.id, "Contractor", "ordered", t + timedelta(days=365), ordered_by=pia.id))
    repo.cards.append(Card(repo.next_id(), "8MRW-5JH7", omar.id, "Employee", "approved", t + timedelta(days=700),
                           ordered_by=lisa.id, approved_by=anna.id))
    # Driver permit levels: EXAMPLE values until Pezon names the real levels and vehicle types
    ex = lambda *lv: {"levels": [{"code": c, "name": n, "description": "", "vehicle": v} for c, n, v in lv], "example": True}
    repo.permit_schemes = {
        "site:Site North": ex(("A", "Pallyftare, låglyftande", "pallet_truck"), ("B", "Motviktstruck", "forklift"),
                             ("C", "Skjutstativtruck", "forklift"), ("D", "Hjullastare", "wheel_loader"),
                             ("E", "Personbil inom området", "car")),
        "site:Site South": ex(("A", "Pallyftare, låglyftande", "pallet_truck"), ("B", "Motviktstruck", "forklift"), ("S", "Saxlift", "lift")),
        f"org:{org.id}": ex(("M", "Mobilkran", "mobile_crane"), ("T", "Teleskoplastare", "telehandler")),
    }
    jon_permit = Card(repo.next_id(), "F4RB-7KQ2", jon.id, "Driver permit", "active", t + timedelta(days=500), kind="permit",
                      permit={"owner": "site:Site North", "owner_name": "Site North",
                              "levels": [{"code": "A", "name": "Pallyftare, låglyftande", "vehicle": "pallet_truck"},
                                         {"code": "B", "name": "Motviktstruck", "vehicle": "forklift"}]})
    repo.cards.append(jon_permit)
    repo.set_clearance(pia.id, "site:Site North", "B", True, "api:Training system (demo)")      # Pia passed counterbalance training
    # Everyone has a stored picture. Sara has taken a new one of Jonas, which waits for someone else's approval
    for p in list(repo.people.values()):
        ph_ = repo._new_photo(p.id, demo_photo(repo.name(p.id), p.id * 47 % 360), "camera", None, "approved")
        ph_.taken_at = t - timedelta(days=330)
    for c in repo.cards:
        if c.status in ("active", "ended"):
            c.photo_id = repo.stored_photo(c.person_id).id
    repo._new_photo(jon.id, demo_photo(repo.name(jon.id), 30), "camera", sara.id)

    for p, zone, place, f in ((anna, "Common areas", "Organisation", 1), (erik, "Common areas", "Organisation", 1),
                              (lisa, "Common areas", "Organisation", 1), (omar, "Common areas", "Organisation", 1),
                              (pia, "Common areas", "Site North", 1), (jon, "Common areas", "Site North", 1),
                              (omar, "Operations", "Site South", 1), (omar, "Technical", "Site South", 1),
                              (anna, "Office", "Site North", 1), (anna, "Parking", "Site North", 1), (erik, "Office", "Organisation", 1),
                              (erik, "High security", "Server room 102", 2), (lisa, "Office", "Site South", 1),
                              (omar, "Office", "Site South", 1), (omar, "Operations", "Site East", 1), (lisa, "Operations", "Site East", 1), (maja, "Office", "Site South", 1), (erik, "Harbour", "Site South", 1), (pia, "Office", "Site North", 1), (pia, "Technical", "Site North", 1),
                              (jon, "Office", "Site North", 1)):
        repo.rights.append(Right(repo.next_id(), p.id, zone, place, t + timedelta(days=365 if zone == "Common areas" else random.Random(f"{p.id}{zone}").randint(100, 300)), f))

    # Guests: Maria is here now and visits Anna, who has not acknowledged it yet. Peter is pre-registered by Anna.
    # Phone numbers are from the range reserved for fiction; the plates and people are made up.
    _, guest_card = repo.register_guest(erik_adm, "Site North", "", "+46 70 174 06 05", "+46 70 174 06 08", today(), ["Common areas", "Parking"],
                                        name="Maria Sandell", company="Exempel AB", host_person_id=anna.id, plate="DEM 01A",
                                        host_email="anna.lindqvist@example.com", guest_email="maria.sandell@example.com")
    guest_card.status, guest_card.approved_by, guest_card.id_check = "active", lisa.id, "driving_licence"
    guest_card.handed_over_by = lisa.id
    repo.preregister_guest(repo.account_by_username("anna"), "Site North", "+46 70 174 06 05", "anna.lindqvist@example.com",
                           "+46 70 174 06 09", "peter.hallberg@example.com", today(), today() + timedelta(days=2),
                           "Peter Hallberg", "Provkonsult AB", "XYZ 98A")
    repo.add_verify_client("Parking barrier (demo)", ["vehicles", "guests"], "setup", DEMO_GUEST_KEY)

    # A week of issuing at Site North: the next five weekdays. Sami has a card on the way and no time yet, for the desk to place
    week = [d for d in (today() + timedelta(days=i) for i in range(1, 8)) if d.weekday() < 5]
    plan = repo.save_schedule(erik_adm, "Site North", name="New cards", place="Reception, Building A1", days=week, opens=time(8), closes=time(16), slot_minutes=10,
                              breaks=[{"kind": "break", "start": time(9, 30), "end": time(9, 45)}, {"kind": "lunch", "start": time(11, 30), "end": time(12, 30)}])
    for p, at in ((jon, time(8)), (pia, time(8, 10)), (anna, time(10, 15))):
        repo.book(erik_adm, plan.id, p.id, week[0], at, f"{repo.name(p.id).split()[0].lower()}@example.com")

    repo.requests += [
        Request(repo.next_id(), anna.id, "Access: Technical", "Site North", "Maintenance of the ventilation project", anna.id, created_at=t - timedelta(hours=5)),
        Request(repo.next_id(), sam.id, "Access: Office", "Site North", "New external staff member", pia.id, cost_center="CC-4410", created_at=t - timedelta(days=1)),
        Request(repo.next_id(), anna.id, "Access: Harbour", "Site South", "Safety round at the quay", anna.id, created_at=t - timedelta(hours=3)),
        Request(repo.next_id(), omar.id, "Access: High security", "Server room 102", "On-call rota for the server room", omar.id, created_at=t - timedelta(hours=2)),
    ]

    rnd = random.Random(7)
    for i in range(60):
        p = rnd.choice([anna, erik, lisa, omar, pia, jon])
        door = rnd.choice(repo.doors[:5])
        site = "Site South" if door["place"] == "Building B1" else "Site North"
        has = any(r.person_id == p.id and r.zone == door["zone"] and r.place in ("Organisation", site, door["place"])
                  for r in repo.rights)
        ok = has and rnd.random() > 0.05
        reason = "" if ok else ("no right" if not has else "more factors")
        repo.events.append(Event(t - timedelta(minutes=37 * (60 - i)), p.id, door["name"], "allow" if ok else "deny", reason))
    repo.events.append(Event(t - timedelta(minutes=4), None, "Server room 102", "deny", "unknown card"))

    until = lambda username: repo.account_by_username(username).admin_until.isoformat()
    repo.admin_rights = [
        {"id": 1, "account": "adm-erik", "role": "admin", "setup": True, "sites": None, "valid_to": until("adm-erik"), "given_by": "setup", "confirmed_by": "adm-lisa", "status": "active"},
        {"id": 2, "account": "adm-lisa", "role": "admin", "setup": False, "sites": None, "valid_to": until("adm-lisa"), "given_by": "adm-erik", "confirmed_by": None, "status": "waiting"},
        {"id": 3, "account": "adm-sara", "role": "issuer", "setup": False, "sites": ["Site North"], "valid_to": until("adm-sara"), "given_by": "adm-lisa", "confirmed_by": None, "status": "waiting"},
        {"id": 4, "account": "adm-maja", "role": "admin", "setup": True, "sites": ["Site South"], "valid_to": until("adm-maja"), "given_by": "adm-erik", "confirmed_by": "adm-lisa", "status": "active"},
    ]
    # What takes two admins, such as a restore, can be tried with Karin. She comes last, so that the ids above stay the same
    karin = repo.add_person("Karin Dahl", None, "employee", "Site North")
    karin.role = "IT security manager"
    karin_adm = acct("adm-karin", karin, admin_kind="personal", may_setup=True, until=300)
    repo.issue_enrolment(karin_adm, erik_adm, "passport", "first", timedelta(days=30), DEMO_ENROL["adm-karin"])
    repo.admin_rights.append({"id": 5, "account": "adm-karin", "role": "admin", "setup": True, "sites": None, "valid_to": until("adm-karin"), "given_by": "adm-lisa",
                              "confirmed_by": "adm-erik", "status": "active"})
    # Site South is stricter than the default: shorter visits
    repo.site_policy["Site South"] = {"guest_max_days": 14}
    repo.emergency_sessions = [
        {"id": 1, "account": "adm-emergency-1", "at": t - timedelta(days=2), "reason": "Main admin locked out during door controller outage", "reviewed_by": None},
    ]
    # The desk at Site North: six issuers on a quick login screen. No computer is connected to it yet
    for username, name, role in (("adm-nils", "Nils Åberg", "Security guard"), ("adm-elin", "Elin Sandberg", "Security guard"), ("adm-amir", "Amir Rahimi", "Helpdesk"),
                                 ("adm-tove", "Tove Lindgren", "Helpdesk"), ("adm-karl", "Karl Nyström", "Security guard")):
        p = repo.add_person(name, None, "employee", "Site North")
        p.role = role
        a = acct(username, p, admin_kind="personal", admin_role="issuer", scope_sites=["Site North"], until=120)
        repo.issue_enrolment(a, erik_adm, "passport", "first", timedelta(days=30), DEMO_ENROL[username])
        repo.admin_rights.append({"id": len(repo.admin_rights) + 1, "account": username, "role": "issuer", "setup": False, "sites": ["Site North"],
                                  "valid_to": until(username), "given_by": "adm-erik", "confirmed_by": "adm-lisa", "status": "active"})
    repo.save_quick_screen(erik_adm, None, "Reception", "Site North", ["adm-sara", "adm-nils", "adm-elin", "adm-amir", "adm-tove", "adm-karl"])
    # The doors to the common areas, which every guest may open. Last, so that the made-up history above has only the others
    repo.doors += [{"id": i, "name": f"{b} reception", "kind": "door", "zone": "Common areas", "place": f"Building {b}", "min_factors": 1, "max_offline_hours": 24, "status": "online"}
                   for i, b in ((8, "A1"), (9, "B1"))]
