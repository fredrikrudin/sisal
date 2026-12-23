"""Data access for the four views.

DemoRepo keeps sample data in memory so the views can be shown and tested without the
central database. Personal data is still stored encrypted (crypto.DataKey) and personnummer
is found by blind index, exactly as the PostgreSQL schema does, so the views use the same
calls in both modes. PgRepo, the PostgreSQL version of the same methods, is planned but not written yet;
until it is, production mode does not start (see main.create_app()).
"""
from __future__ import annotations

import re
import itertools
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .crypto import KeyRing, normalise_pnr
from .personnummer import parse as parse_pnr

now = lambda: datetime.now(timezone.utc)


# ------------------------------------------------------------------ models
@dataclass
class Passkey:
    """A registered WebAuthn credential. sign_count is used to detect copies."""
    credential_id: bytes
    public_key: bytes
    sign_count: int
    name: str
    created_at: datetime = field(default_factory=now)
    last_used: datetime | None = None


@dataclass
class Account:
    """A login. Admin accounts are separate from ordinary logins, as in admin_accounts.sql."""
    id: int
    username: str
    kind: str                         # 'user' | 'customer' | 'admin'
    person_id: int
    actor_id: int
    password_hash: str | None = None
    totp_enc: bytes | None = None     # TOTP secret, encrypted with the data key
    passkeys: list[Passkey] = field(default_factory=list)
    org_id: int | None = None         # customer accounts: their organisation
    admin_kind: str | None = None     # 'personal' | 'emergency'
    may_setup: bool = False           # admins: may use the setup/settings view
    admin_role: str = "admin"         # admins: 'admin' (full) | 'issuer' (guard or helpdesk)
    scope_site: str | None = None     # issuers: the site they work for; None = everywhere
    status: str = "active"
    failed: int = 0
    locked_until: datetime | None = None
    ref: str = field(default_factory=lambda: str(uuid.uuid4()))

    @property
    def has_mfa(self) -> bool:
        """Has at least one second factor."""
        return bool(self.totp_enc or self.passkeys)


@dataclass
class Person:
    """A person. The name and personnummer are encrypted; use DemoRepo.name() and read_pnr() to read them."""
    id: int
    ref: str
    name_enc: bytes
    pnr_enc: bytes | None
    pnr_bidx: bytes | None
    kind: str                         # 'employee' | 'external'
    home_site: str
    org_id: int | None = None
    blocked: bool = False
    photo_status: str | None = "approved"   # None = no photo, 'new' = waiting for review
    role: str | None = None           # printed under the name on employee cards


@dataclass
class Enrolment:
    """A one-time code to register a second factor, given after an in-person ID check.
    Only the SHA-256 of the code is kept (100 random bits, so a hash is enough)."""
    id: int
    account_id: int
    code_hash: bytes
    issued_by: str                    # admin username, or 'setup' for the first admin
    id_check: str
    purpose: str                      # 'first' | 'recovery' (replaces every old factor)
    expires_at: datetime
    created_at: datetime = field(default_factory=now)
    used_at: datetime | None = None
    tries: int = 0


@dataclass
class VerifyClient:
    """A system allowed to verify cards: a door controller, a reception tablet, a partner gate.
    Only the SHA-256 of its key is kept. Scope 'reason' also returns why a card is not active."""
    id: int
    name: str
    key_hash: bytes
    scopes: list[str]
    created_by: str
    created_at: datetime = field(default_factory=now)
    revoked_at: datetime | None = None
    last_used: datetime | None = None
    checks: int = 0


@dataclass
class Card:
    """An ID card or a driver permit, as issued_card in the database. Status goes ordered, approved, produced, active,
    ended."""
    id: int
    card_no: str
    person_id: int
    design: str
    status: str                       # ordered approved produced active ended
    valid_to: datetime
    end_reason: str | None = None
    ordered_by: int | None = None     # person ids, as in issued_card
    approved_by: int | None = None
    produced_by: int | None = None
    handed_over_by: int | None = None
    id_check: str | None = None
    print_count: int = 0
    printed: dict | None = None       # exactly what was printed; never changes afterwards
    note: str | None = None           # the issuer's note; staff only, never shown to the holder
    held: bool = False                # held until a full admin approves (issuer's choice)
    kind: str = "id"                  # 'id' = the ID card; 'permit' = driver permit, never opens doors
    permit: dict | None = None        # permits: {"owner", "owner_name", "levels": [{"code", "name"}]}
    # 96 random bits for the QR code (new_qr_ref() in card_scan.sql). Not the card number, which is easy to guess.
    qr_ref: str = field(default_factory=lambda: secrets.token_hex(12).upper())
    # The NFC credential's public reference (credential.public_ref), what a reader gets from the chip
    credential_ref: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class Right:
    """Access to one zone within one place, until valid_to."""
    id: int
    person_id: int
    zone: str
    place: str
    valid_to: datetime
    min_factors: int = 1


@dataclass
class Request:
    """An access request waiting for a decision. what is 'Access: <zone>'."""
    id: int
    person_id: int
    what: str
    place: str
    reason: str
    requested_by: int                 # person id
    status: str = "pending"           # pending approved denied
    decided_by: int | None = None
    cost_center: str | None = None
    created_at: datetime = field(default_factory=now)
    days: int = 180                   # how long the access lasts once approved


@dataclass
class Event:
    """Someone used a card at a door. person_id is None for an unknown card."""
    at: datetime
    person_id: int | None
    door: str
    result: str                       # allow deny
    reason: str = ""


@dataclass
class Org:
    """A partner company and its agreement: how many people, which zones and until when."""
    id: int
    name: str
    agreement_ends: datetime
    max_people: int
    zones: list[str]
    cost_center: str
    monthly_fee: int
    tenant_id: str | None = None      # Entra ID tenant; people of the org inherit it
    ad_domain: str | None = None      # AD domain (DNS name); people of the org inherit it


# --------------------------------------------------------------- the repo
class DemoRepo:
    """All data and all business rules, in memory.

    Methods raise LookupError when something does not exist, PermissionError when a rule forbids it and ValueError
    when the input is wrong. The messages are shown to the user, and the views turn them into HTTP codes. Most
    changes also write a line to the log (log()); reading a personnummer goes to its own log, sensitive_reads.
    """
    def __init__(self, keys: KeyRing):
        """An empty repo. seed.py fills it with sample data."""
        self.keys = keys
        self._lock = threading.RLock()
        self._ids = itertools.count(1000)
        self.accounts: dict[int, Account] = {}
        self.people: dict[int, Person] = {}
        self.cards: list[Card] = []
        self.rights: list[Right] = []
        self.requests: list[Request] = []
        self.events: list[Event] = []
        self.orgs: dict[int, Org] = {}
        self.sensitive_reads: list[dict] = []
        self.audit: list[dict] = []
        self.locations: list[dict] = []
        self.doors: list[dict] = []
        self.groups: list[dict] = []
        self.designs: list[dict] = []
        self.card_zones: list[dict] = []    # the five printed letters (card_zone in card_zones.sql)
        self.card_text: dict = {}           # issuer texts on the card; set in setup
        self.branding = {"scale": 100, "card_style": "white"}   # company name lives in card_text
        self.logo = None                    # branding.Logo, or None
        self.scan_base = ""                 # https://public-host, where the QR code points
        self.staff_base = ""                # https://admin-host, where staff see the photo
        self.scans: list[dict] = []         # card_scan: no IP or anything else about who scanned
        self.enrolments: list[Enrolment] = []
        self.verify_clients: list[VerifyClient] = []
        self.factor_events: list[dict] = [] # per account: second factors added, removed, replaced
        self.providers: list[dict] = []
        self.admin_rights: list[dict] = []
        self.sites: list[dict] = []
        self.emergency_sessions: list[dict] = []
        self.own_directory = {"tenant_id": None, "ad_domain": None}   # the own company; employees inherit it
        self.smtp: dict = {"host": None, "port": 587, "security": "starttls", "username": None, "password_enc": None,
                           "from_addr": None, "from_name": "SISAL"}   # password encrypted with the data key
        self.dashboard_prefs: dict[int, list[str]] = {}   # account id -> security dashboard panels, in order
        self.dashboard_defaults: dict[str, list[str]] = {}  # role -> panels; empty = built-in default
        # Driver permit: levels per site or company. owner = "site:<name>", "org:<id>" or "own"
        self.permit_schemes: dict[str, dict] = {}
        # Who is cleared for which level: by an admin, or by another system through the API. Issuers need this.
        self.permit_clearances: list[dict] = []
        self.security_reports: list[dict] = []   # raised by issuers at the desk; followed up by full admins
        self.directory_links: list[dict] = []   # person <-> AD / Entra ID / other system (matching only, no sign-in)
        self.issuer_zones = ["Common areas", "Parking"]   # what an issuer may give: public areas and parking
        self.policy = {"second_approver_cards": True, "second_approver_access": True,
                       "issuer_enrolment": False,     # issuers may issue enrolment codes for users at their site
                       "user_idle": 15, "user_max": 8, "admin_idle": 10, "admin_max": 4,
                       "passkey_required_for_admin": True, "totp_allowed_for_users": True,
                       "offline_default_hours": 24, "offline_high_security_hours": 1}

    def next_id(self) -> int:
        """A new id, unique across all kinds of object."""
        return next(self._ids)

    # ---- personal data, always through the key ring
    def add_person(self, name: str, pnr: str | None, kind: str, home_site: str, org_id: int | None = None) -> Person:
        """Create a person. The name and personnummer are encrypted, and the personnummer is checked first."""
        pid, ref = self.next_id(), str(uuid.uuid4())
        k = self.keys.active
        p = Person(pid, ref, k.encrypt(name, f"person.name_enc:{ref}"),
                   k.encrypt(normalise_pnr(pnr), f"person.pnr_enc:{ref}") if pnr else None,
                   k.blind_index(normalise_pnr(pnr), "person.pnr") if pnr else None,
                   kind, home_site, org_id)
        self.people[pid] = p
        return p

    def name(self, person_id: int) -> str:
        """The person's name, decrypted."""
        p = self.people[person_id]
        return self.keys.active.decrypt_str(p.name_enc, f"person.name_enc:{p.ref}")

    def find_by_pnr(self, pnr: str) -> Person | None:
        """Exact match through the blind index. Raises PersonnummerError if the number is not valid."""
        idx = self.keys.active.blind_index(normalise_pnr(pnr), "person.pnr")
        return next((p for p in self.people.values() if p.pnr_bidx == idx), None)

    def search_people(self, text: str) -> list[Person]:
        """Search by name, personnummer, SID or GUID. The form of the text decides which.
        Empty text gives everyone."""
        text = text.strip()
        if not text:
            return list(self.people.values())
        if text.upper().startswith("S-1-") or re.fullmatch(r"\{?[0-9a-fA-F-]{32,36}\}?", text):
            return self.find_by_directory_id(text)
        if sum(c.isdigit() for c in text) >= 10:      # a personnummer: must be valid, then exact match only
            p = self.find_by_pnr(text)                  # PersonnummerError says what is wrong
            return [p] if p else []
        t = text.lower()   # names are encrypted, so name search decrypts in memory (small sets only)
        return [p for p in self.people.values() if t in self.name(p.id).lower()]

    def read_pnr(self, reader: Account, person_id: int, reason: str) -> str:
        """One person at a time, with a reason, always logged (read_personnummer in the SQL)."""
        if len(reason.strip()) < 10:
            raise PermissionError("State a reason of at least 10 characters")
        p = self.people[person_id]
        if not p.pnr_enc:
            raise LookupError("No personnummer stored")
        self.sensitive_reads.append({"at": now(), "by": reader.username, "person": person_id, "reason": reason.strip()})
        v = self.keys.active.decrypt_str(p.pnr_enc, f"person.pnr_enc:{p.ref}")
        return f"{v[:8]}-{v[8:]}"

    # ---- accounts
    def account_by_username(self, username: str) -> Account | None:
        """Upper and lower case do not matter."""
        u = username.strip().lower()
        return next((a for a in self.accounts.values() if a.username == u), None)

    def account_by_credential(self, credential_id: bytes) -> tuple[Account, Passkey] | None:
        """The account and passkey for a WebAuthn credential ID."""
        for a in self.accounts.values():
            for pk in a.passkeys:
                if pk.credential_id == credential_id:
                    return a, pk
        return None

    def log(self, who: str, what: str, detail: str = "") -> None:
        """Add a line to the log that admins see."""
        self.audit.append({"at": now(), "who": who, "what": what, "detail": detail})

    # ---- registering second factors (MFA enrolment)
    ID_CHECKS = ("passport", "national_id", "driving_licence")
    _ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"     # Crockford base32: no I, L, O, U

    @staticmethod
    def _code_hash(code: str) -> bytes:
        """Hash of an enrolment code. Look-alikes (O and 0, I, L and 1), case and dashes do not matter."""
        import hashlib
        clean = code.upper().replace("-", "").replace(" ", "").replace("O", "0").replace("I", "1").replace("L", "1")
        return hashlib.sha256(b"sisal-enrol:" + clean.encode()).digest()

    def factor_event(self, acc: Account, what: str, by: str | None = None) -> None:
        """A sign-in method changed. Shown to the account holder, and written to the log. by is who did it, if not
        themselves."""
        self.factor_events.append({"account_id": acc.id, "at": now(), "what": what, "by": by or acc.username})
        self.log(by or acc.username, what, acc.username)

    def issue_enrolment(self, acc: Account, issuer: Account | None, id_check: str, purpose: str,
                        valid: timedelta = timedelta(minutes=30), code: str | None = None) -> tuple[Enrolment, str]:
        """issuer None = the setup script on the server, for the very first admin only."""
        if id_check not in self.ID_CHECKS:
            raise ValueError("Choose the ID document you checked")
        if purpose not in ("first", "recovery"):
            raise ValueError("Choose first factor or replace lost factors")
        if acc.status != "active" or self.people[acc.person_id].blocked:
            raise PermissionError("The account is blocked or not active")
        if issuer is not None:
            if issuer.person_id == acc.person_id:
                raise PermissionError("Nobody can issue a code for themselves")
            if self.is_issuer(issuer):
                if not self.policy["issuer_enrolment"]:
                    raise PermissionError("Issuers cannot issue enrolment codes here (setting is off)")
                if acc.kind == "admin":
                    raise PermissionError("An issuer cannot issue a code for an admin account")
                if not self.in_scope(issuer, acc.person_id):
                    raise PermissionError("The person is not at your site")
            if acc.kind == "admin" and not issuer.may_setup:
                raise PermissionError("Only an admin with the setup right can issue a code for another admin")
        if purpose == "first" and acc.has_mfa:
            raise ValueError("The account already has a second factor. Use replace lost factors")
        for e in self.enrolments:                     # one live code per account
            if e.account_id == acc.id and e.used_at is None:
                e.used_at = now()
        code = code or "-".join("".join(secrets.choice(self._ALPHABET) for _ in range(5)) for _ in range(4))
        e = Enrolment(self.next_id(), acc.id, self._code_hash(code), issuer.username if issuer else "setup",
                      id_check, purpose, now() + valid)
        self.enrolments.append(e)
        self.log(e.issued_by, "enrolment code issued", f"{acc.username}, {purpose}, ID checked: {id_check}")
        return e, code

    def redeem_enrolment(self, acc: Account | None, code: str) -> Enrolment | None:
        """Single use. Wrong codes count against the live code; five wrong ones end it."""
        live = [e for e in self.enrolments if acc and e.account_id == acc.id and e.used_at is None and e.expires_at > now()]
        h = self._code_hash(code)
        hit = next((e for e in live if secrets.compare_digest(e.code_hash, h)), None)
        if not hit:
            for e in live:
                e.tries += 1
                if e.tries >= 5:
                    e.used_at = now()
                    self.log(acc.username, "enrolment code ended", "five wrong tries")
            return None
        hit.used_at = now()
        self.log(acc.username, "enrolment code used", hit.purpose)
        return hit

    def finish_enrolment(self, acc: Account, e: Enrolment, keep: bytes | None) -> None:
        """After the new factor is registered. Recovery removes every older factor."""
        if e.purpose == "recovery":
            acc.passkeys = [p for p in acc.passkeys if p.credential_id == keep]
            if keep is not None:
                acc.totp_enc = None
            self.factor_event(acc, "all older second factors removed (recovery)", e.issued_by)
        if acc.kind == "admin":
            acc.password_hash = acc.totp_enc = None   # admins: passkey only from now on

    # ---- user view
    def cards_of(self, person_id: int) -> list[Card]:
        """All the person's cards, also ended ones and driver permits."""
        return [c for c in self.cards if c.person_id == person_id]

    def rights_of(self, person_id: int) -> list[Right]:
        """The person's access that has not ended."""
        return [r for r in self.rights if r.person_id == person_id and r.valid_to > now()]

    def requests_of(self, person_id: int) -> list[Request]:
        """The person's access requests, whatever their status."""
        return [r for r in self.requests if r.person_id == person_id]

    def events_of(self, person_id: int, limit: int = 50) -> list[Event]:
        """The person's door events, newest first."""
        return [e for e in reversed(self.events) if e.person_id == person_id][:limit]

    def report_card(self, person_id: int, card_id: int, reason: str, who: str) -> Card:
        """The holder reports their own card as lost, stolen or damaged. It stops at once."""
        if reason not in ("lost", "stolen", "damaged"):
            raise ValueError("Unknown reason")
        c = next((c for c in self.cards if c.id == card_id and c.person_id == person_id), None)
        if not c or c.status == "ended":
            raise LookupError("No such active card")
        c.status, c.end_reason = "ended", reason
        self.log(who, "card ended", f"{c.card_no} {reason}")
        return c

    def add_request(self, person_id: int, what: str, place: str, reason: str, by: int, cost_center: str | None = None) -> Request:
        """Ask for access. by is the person who asks, who may be someone other than the receiver."""
        if len(reason.strip()) < 5:
            raise ValueError("Say briefly why the access is needed")
        r = Request(self.next_id(), person_id, what, place, reason.strip(), by, cost_center=cost_center)
        self.requests.append(r)
        return r

    # ---- customer view
    def staff_of(self, org_id: int) -> list[Person]:
        """The people of a partner company."""
        return [p for p in self.people.values() if p.org_id == org_id]

    def register_staff(self, org_id: int, name: str, requested_by: int, zone: str) -> Request:
        """A partner confirms facts but never grants access: this only creates a request."""
        org = self.orgs[org_id]
        if len(self.staff_of(org_id)) >= org.max_people:
            raise PermissionError("The agreement does not allow more people")
        if zone not in org.zones:
            raise PermissionError("That zone is not part of the agreement")
        if now() > org.agreement_ends:
            raise PermissionError("The agreement has ended")
        p = self.add_person(name, None, "external", "Site North", org_id)
        return self.add_request(p.id, f"Access: {zone}", "Site North", "New external staff member",
                                requested_by, org.cost_center)

    def costs_of(self, org_id: int) -> list[dict]:
        """The partner's monthly costs, as lines for the cost page."""
        org = self.orgs[org_id]
        staff = self.staff_of(org_id)
        active_cards = sum(1 for c in self.cards if c.status == "active" and c.person_id in {p.id for p in staff})
        return [{"item": "Agreement fee", "qty": 1, "unit": org.monthly_fee, "total": org.monthly_fee},
                {"item": "Active cards", "qty": active_cards, "unit": 45, "total": 45 * active_cards}]

    # ---- admin view
    def pending_requests(self) -> list[Request]:
        """Requests that wait for a decision."""
        return [r for r in self.requests if r.status == "pending"]

    def decide(self, request_id: int, approve: bool, admin: Account) -> Request:
        """Approve or deny a request. Approval gives the access. Nobody decides on a request they made or gain from.
        """
        r = next((r for r in self.requests if r.id == request_id), None)
        if not r or r.status != "pending":
            raise LookupError("No such pending request")
        if admin.person_id in (r.person_id, r.requested_by):
            raise PermissionError("You cannot decide on your own request, or one you made")
        if not self.may_decide(admin, r):
            raise PermissionError("An issuer may only decide on public areas and parking at their own site")
        r.status, r.decided_by = ("approved" if approve else "denied"), admin.person_id
        if approve:
            zone = r.what.split(":", 1)[-1].strip()
            self.rights.append(Right(self.next_id(), r.person_id, zone, r.place, now() + timedelta(days=r.days)))
        self.log(admin.username, f"request {r.status}", f"#{r.id}")
        return r

    def set_block(self, person_id: int, blocked: bool, admin: Account, reason: str = "") -> None:
        """Block a person, or lift the block. A block needs a reason. The view also ends their sessions."""
        if admin.person_id == person_id:
            raise PermissionError("You cannot block or unblock yourself")
        if blocked and len(reason.strip()) < 5:
            raise ValueError("State why the person is blocked")
        self.people[person_id].blocked = blocked
        self.log(admin.username, "blocked" if blocked else "block lifted", f"person {person_id} {reason}".strip())

    # ---- ID cards: preview, approval, printing, hand-over (issued_cards.sql, card_zones.sql)
    def card(self, card_id: int) -> Card:
        """One card by id. Raises LookupError."""
        c = next((c for c in self.cards if c.id == card_id), None)
        if not c:
            raise LookupError("No such card")
        return c

    def zone_letters(self, person_id: int, site: str, min_days: int = 90) -> str:
        """Card letters for zones the person can open at the site for at least min_days.
        High security has no card letter and is never printed."""
        until = now() + timedelta(days=min_days)
        places = {"Organisation"} | {l["name"] for l in self.locations if self._under(l["name"], site)}
        names = {r.zone for r in self.rights if r.person_id == person_id and r.valid_to >= until and r.place in places}
        return "".join(sorted({z["card"] for z in self.zone_list if z["name"] in names and z.get("card")}))

    def zone_tiles(self, letters: str) -> list[dict]:
        """The five tiles in card order, as card_print_data() returns them: held = letter, else a dash."""
        return [{"mark": z["letter"], "fill": z["fill"], "ink": z["ink"], "held": True} if z["letter"] in letters
                else {"mark": "\u2013", "fill": "#FFFFFF", "ink": "#6A747D", "held": False} for z in self.card_zones]

    def _under(self, place: str, site: str) -> bool:
        """Is the place the site itself, or somewhere below it?"""
        by = {l["name"]: l for l in self.locations}
        ids = {l["id"]: l for l in self.locations}
        l = by.get(place)
        while l:
            if l["name"] == site:
                return True
            l = ids.get(l["parent"])
        return False

    def scan_url(self, c: Card) -> str:
        """The address in the QR code."""
        return f"{self.scan_base}/scan/{c.qr_ref}"

    def card_layout(self, c: Card) -> dict:
        """Everything printed on the card, as the agreed SISAL ID card design needs it."""
        if c.printed:
            return c.printed
        p = self.people[c.person_id]
        design = next(d for d in self.designs if d["name"] == c.design)
        site = next(l for l in self.locations if l["name"] == p.home_site)
        valid = c.valid_to.date()
        role = self.orgs[p.org_id].name if p.org_id else (p.role or "")
        return {"card_no": c.card_no, "name": self.name(p.id), "type": design["type"], "design": design["name"],
                "band": design["band"], "tint": design["tint"], "label": design["label"], "role": role,
                "site": site["name"], "site_code": site["code"],
                "valid_to": valid.isoformat(), "valid_day": f"{valid.day} {valid.strftime('%b')}", "valid_year": str(valid.year),
                "zones": [] if c.kind == "permit" else self.zone_tiles(self.zone_letters(p.id, p.home_site)),
                "permit": c.permit, "band_text": design.get("band_text", "#ffffff"), "label_color": design.get("label_color"),
                "qr": qr_path(self.scan_url(c)),
                "photo": None if p.photo_status != "approved" else self.photo(p.id),
                "logo": self.card_logo(), "logo_scale": self.branding["scale"],
                **self.card_text}

    def card_logo(self) -> str | None:
        """The card version of the logo, embedded so a printed layout never changes afterwards."""
        from .branding import data_url
        if not self.logo:
            return None
        return data_url(self.logo.card_white if self.branding["card_style"] == "white" else self.logo.card)

    def scan(self, qr_ref: str) -> dict:
        """scan_card(): active or not, card number and zones right now. Never name, photo or reason."""
        c = next((c for c in self.cards if c.qr_ref == qr_ref.upper()), None)
        ok = bool(c and c.status == "active" and c.valid_to > now() and not self.people[c.person_id].blocked)
        self.scans.append({"card_id": c.id if c else None, "active": ok, "at": now()})
        out = {"active": ok, "card_no": c.card_no if c else None, "checked_at": now().isoformat(),
               "security_phone": self.card_text.get("lost_phone", "")}
        if ok and c.kind == "permit":          # a driver permit shows the levels, never door access
            out |= {"kind": "permit", "permit": {"owner_name": c.permit["owner_name"], "levels": c.permit["levels"]},
                    "staff_url": f"{self.staff_base}/admin/scan/{c.qr_ref}"}
        elif ok:
            p = self.people[c.person_id]
            out |= {"kind": "id", "site": p.home_site, "zones": self.zone_tiles(self.zone_letters(p.id, p.home_site, 0)),
                    "staff_url": f"{self.staff_base}/admin/scan/{c.qr_ref}"}
        return out

    # ---- verification API for other systems (readers, reception, partner gates)
    def card_result(self, c: Card | None) -> str:
        """card_result() in issued_cards.sql: is this card good right now?"""
        if not c:
            return "unknown"
        if c.status == "ended":
            return c.end_reason or "ended"
        if c.status != "active":
            return "not_handed_over"
        if c.valid_to <= now():
            return "expired"
        if self.people[c.person_id].blocked:
            return "blocked"
        return "ok"

    def may_open(self, person_id: int, door: dict) -> bool:
        """Has the person a right to the zone of this door, at its place or above? Does not check the card."""
        return any(r.person_id == person_id and r.zone == door["zone"] and r.valid_to > now()
                   and (r.place == "Organisation" or self._under(door["place"], r.place)) for r in self.rights)

    @staticmethod
    def _key_hash(key: str) -> bytes:
        """Hash of a verification key."""
        import hashlib
        return hashlib.sha256(b"sisal-verify:" + key.encode()).digest()

    def add_verify_client(self, name: str, scopes: list[str], by: str, key: str | None = None) -> tuple[VerifyClient, str]:
        """Register a system that may verify cards. Returns it with its key, which cannot be shown again."""
        key = key or "svk_" + secrets.token_urlsafe(32)
        vc = VerifyClient(self.next_id(), name, self._key_hash(key), sorted(set(scopes) | {"verify"}), by)
        self.verify_clients.append(vc)
        self.log(by, "verification client added", f"{name} ({', '.join(vc.scopes)})")
        return vc, key

    def verify_client(self, key: str) -> VerifyClient | None:
        """The system that owns this key, or None if it is unknown or revoked."""
        h = self._key_hash(key)
        return next((v for v in self.verify_clients if v.revoked_at is None and secrets.compare_digest(v.key_hash, h)), None)

    def verify_card(self, client: VerifyClient, qr: str | None, credential: str | None, door_id: int | None) -> dict:
        """The answer for POST /api/verify/v1/card. Give qr or credential, and optionally a door.

        Raises LookupError for an unknown door only: an unknown card is an ordinary 'not active' answer.
        """
        c = next((c for c in self.cards if (qr and c.qr_ref == qr.upper()) or (credential and c.credential_ref == credential.lower())), None)
        result = self.card_result(c)
        ok = result == "ok"
        client.last_used, client.checks = now(), client.checks + 1
        self.scans.append({"card_id": c.id if c else None, "active": ok, "at": now(), "client": client.name})
        out = {"active": ok, "card_no": c.card_no if c else None, "checked_at": now().isoformat()}
        if "reason" in client.scopes:
            out["result"] = result
        if c and ok and c.kind == "permit":
            out |= {"kind": "permit", "valid_to": c.valid_to.isoformat(), "permit": {"owner": c.permit["owner"], "levels": c.permit["levels"]}}
        elif c and ok:
            p = self.people[c.person_id]
            out |= {"kind": "id", "valid_to": c.valid_to.isoformat(), "site": p.home_site,
                    "zones": self.zone_tiles(self.zone_letters(p.id, p.home_site, 0))}
        if door_id is not None:
            door = next((d for d in self.doors if d["id"] == door_id), None)
            if not door:
                raise LookupError("No such door")
            allowed = bool(c and ok and c.kind == "id" and self.may_open(c.person_id, door))   # a driver permit opens nothing
            out["door"] = {"id": door["id"], "name": door["name"], "allowed": allowed,
                           "factors_needed": door["min_factors"] if allowed else None}
        return out

    def scan_staff(self, qr_ref: str, admin: Account) -> dict:
        """scan_card_staff(): for signed-in staff, the card itself and why it is not active."""
        c = next((c for c in self.cards if c.qr_ref == qr_ref.upper()), None)
        if not c:
            raise LookupError("Unknown card code")
        p = self.people[c.person_id]
        reason = ("ok" if c.status == "active" and c.valid_to > now() and not p.blocked else
                  "blocked" if p.blocked else "expired" if c.valid_to <= now() else c.end_reason or c.status)
        self.scans.append({"card_id": c.id, "active": reason == "ok", "at": now(), "by_staff": admin.person_id})
        self.log(admin.username, "card checked by staff", c.card_no)
        return {"card_id": c.id, "active": reason == "ok", "reason": reason, "card_no": c.card_no}

    def photo(self, person_id: int) -> str | None:
        """Demo: a drawn stand-in with the initials. Production decrypts person_photo.image_enc to a data: URL."""
        import base64
        ini = "".join(w[0] for w in self.name(person_id).split()[:2]).upper()
        hue = (person_id * 47) % 360
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 98 130"><rect width="98" height="130" fill="hsl({hue},25%,82%)"/>'
               f'<circle cx="49" cy="50" r="24" fill="hsl({hue},20%,62%)"/><path d="M8 130c4-30 22-42 41-42s37 12 41 42z" fill="hsl({hue},20%,62%)"/>'
               f'<text x="49" y="58" font-family="sans-serif" font-size="20" font-weight="700" text-anchor="middle" fill="#fff">{ini}</text></svg>')
        return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()

    # ---- directory links (AD, Entra ID, other)
    def org_directory(self, person_id: int) -> dict:
        """Tenant ID and AD domain the person inherits: from their partner organisation, else the own company.
        Live: a change on the organisation reaches everyone who has no value of their own."""
        p = self.people[person_id]
        if p.org_id:
            o = self.orgs[p.org_id]
            return {"tenant_id": o.tenant_id, "ad_domain": o.ad_domain, "from": o.name}
        return {**self.own_directory, "from": self.card_text.get("company") or "Own company"}

    def links_of(self, person_id: int) -> list[dict]:
        """The person's directory links, with the tenant ID or domain that applies and whether it is inherited."""
        inh = self.org_directory(person_id)
        out = []
        for l in self.directory_links:
            if l["person_id"] != person_id:
                continue
            x = dict(l)
            if l["kind"] == "entra":
                x["tenant_effective"], x["tenant_inherited"] = (l.get("tenant_id") or inh["tenant_id"]), not l.get("tenant_id")
            if l["kind"] == "ad":
                x["domain_effective"], x["domain_inherited"] = (l.get("domain") or inh["ad_domain"]), not l.get("domain")
            x["inherited_from"] = inh["from"]
            out.append(x)
        return out

    def set_directory(self, admin: Account, org: str, tenant_id: str | None, ad_domain: str | None) -> dict:
        """org: "own" for the own company, or a partner organisation id."""
        from .directory_ids import domain, guid
        t = guid(tenant_id, "The tenant ID") if tenant_id and tenant_id.strip() else None
        d = domain(ad_domain) if ad_domain and ad_domain.strip() else None
        if org == "own":
            self.own_directory = {"tenant_id": t, "ad_domain": d}
            name = "own company"
        else:
            o = self.orgs.get(int(org)) if org.isdigit() else None
            if not o:
                raise LookupError("No such organisation")
            o.tenant_id, o.ad_domain, name = t, d, o.name
        self.log(admin.username, "directory settings changed", f"{name}: tenant {t or '-'}, domain {d or '-'}")
        return {"tenant_id": t, "ad_domain": d}

    def directories(self) -> list[dict]:
        """Tenant ID and AD domain for the own company and each partner, for the settings page."""
        own = {"ref": "own", "name": self.card_text.get("company") or "Own company", "kind": "own", **self.own_directory,
               "people": sum(1 for p in self.people.values() if not p.org_id)}
        return [own] + [{"ref": str(o.id), "name": o.name, "kind": "partner", "tenant_id": o.tenant_id, "ad_domain": o.ad_domain,
                         "people": sum(1 for p in self.people.values() if p.org_id == o.id)} for o in self.orgs.values()]

    def add_directory_link(self, admin: Account, person_id: int, kind: str, fields: dict) -> dict:
        """Link a person to an account in a directory. One account can belong to one person only."""
        from .directory_ids import normalise
        if person_id not in self.people:
            raise LookupError("No such person")
        link = normalise(kind, fields)
        if kind == "entra" and not link["tenant_id"] and not self.org_directory(person_id)["tenant_id"]:
            raise ValueError("Give the tenant ID, or set it on the organisation first")
        other = next((l for l in self.directory_links if l["kind"] == kind and l["key"] == link["key"]), None)
        if other:
            raise ValueError("That account is already linked to " + ("this person" if other["person_id"] == person_id else "another person"))
        if kind == "ad" and link["object_guid"] and any(l["kind"] == "ad" and l.get("object_guid") == link["object_guid"] for l in self.directory_links):
            raise ValueError("That objectGUID is already linked")
        link |= {"id": self.next_id(), "person_id": person_id, "added_by": admin.username, "added_at": now().isoformat()}
        self.directory_links.append(link)
        self.log(admin.username, "directory link added", f"person {person_id}: {kind} {link['key']}")
        return link

    def remove_directory_link(self, admin: Account, person_id: int, link_id: int) -> None:
        """Remove a link. The log keeps what it was."""
        l = next((l for l in self.directory_links if l["id"] == link_id and l["person_id"] == person_id), None)
        if not l:
            raise LookupError("No such link")
        self.directory_links.remove(l)
        self.log(admin.username, "directory link removed", f"person {person_id}: {l['kind']} {l['key']}")

    def find_by_directory_id(self, text: str) -> list[Person]:
        """Exact match on a SID or a GUID (AD objectGUID or Entra object ID)."""
        from .directory_ids import DirectoryIdError, guid, sid
        t = text.strip()
        try:
            v = sid(t) if t.upper().startswith("S-1-") else guid(t)
        except DirectoryIdError:
            return []
        ids = {l["person_id"] for l in self.directory_links
               if v in (l.get("sid"), l.get("object_guid"), l.get("object_id"))}
        return [self.people[i] for i in ids]

    def pnr_masked(self, person_id: int) -> str | None:
        """YYYYMMDD-X**X (Pezon 2026-12-22): birth date and the first and last of the four final digits.
        Masked here on the server, so the full number never reaches the browser."""
        p = self.people[person_id]
        if not p.pnr_enc:
            return None
        v = self.keys.active.decrypt_str(p.pnr_enc, f"person.pnr_enc:{p.ref}")
        return parse_pnr(v).masked

    def identity_check(self, admin: Account, person_id: int) -> dict:
        """What the person at the desk can be checked against: the photo on file, their latest card as printed,
        and facts SISAL already holds. The personnummer only masked (YYYYMMDD-X**X). Every look is logged."""
        if person_id not in self.people or not self.in_scope(admin, person_id):
            raise LookupError("No such person")
        p = self.people[person_id]
        cards = sorted((c for c in self.cards_of(person_id) if c.kind == "id"), key=lambda c: c.id)
        old = next((c for c in reversed(cards) if c.status == "active"), None) \
            or next((c for c in reversed(cards) if c.status == "ended"), None)
        who = lambda pid: self.name(pid) if pid in self.people else None
        accounts = [a for a in self.accounts.values() if a.person_id == person_id and a.kind != "admin"]
        self.log(admin.username, "identity details shown", f"person {person_id}")
        return {
            "photo": self.photo(person_id) if p.photo_status == "approved" else None,
            "photo_status": p.photo_status,
            "old_card": None if not old else {"status": old.status, "end_reason": old.end_reason, "card_no": old.card_no,
                                              "layout": self.card_layout(old), "handed_over_by": who(old.handed_over_by),
                                              "id_check": old.id_check},
            "facts": {"name": self.name(person_id), "pnr_masked": self.pnr_masked(person_id), "kind": p.kind, "org": self.orgs[p.org_id].name if p.org_id else None,
                      "role": p.role, "home_site": p.home_site,
                      "cards": [{"card_no": c.card_no, "status": c.status, "valid_to": c.valid_to.isoformat(), "end_reason": c.end_reason}
                                for c in reversed(cards)],
                      "accounts": [{"username": a.username, "passkeys": len(a.passkeys), "app": bool(a.totp_enc)} for a in accounts],
                      "zones": sorted({r.zone for r in self.rights_of(person_id)}),
                      "blocked": p.blocked},
        }

    def print_blockers(self, c: Card, admin: Account) -> list[str]:
        """Why this admin cannot print this card now, as messages. Empty means it can be printed."""
        p = self.people[c.person_id]
        out = []
        if admin.person_id == c.person_id:
            out.append("Nobody can handle their own card")
        if not self.in_scope(admin, c.person_id):
            out.append("The person is not at your site")
        if c.status not in ("approved", "produced"):
            out.append({"ordered": "The order must be approved first",
                        "active": "The card is already in use. Issue a new card instead",
                        "ended": "The card has ended"}[c.status])
        if p.blocked:
            out.append("The person is blocked")
        if p.photo_status != "approved":
            out.append("An approved photo is required")
        if c.valid_to <= now():
            out.append("The card is no longer valid")
        return out

    def approve_card(self, card_id: int, admin: Account) -> Card:
        """Approve an ordered card. The second-approver setting decides if it must be someone else; a held card always
        needs a full admin who did not order it."""
        c = self.card(card_id)
        if c.status != "ordered":
            raise LookupError("Only an ordered card can be approved")
        if admin.person_id == c.person_id:
            raise PermissionError("Nobody can handle their own card")
        if admin.person_id == c.ordered_by and self.policy["second_approver_cards"]:
            raise PermissionError("The person who ordered the card, or gets it, cannot approve it")
        if not self.in_scope(admin, c.person_id):
            raise PermissionError("The person is not at your site")
        if c.held:
            if self.is_issuer(admin) or admin.person_id == c.ordered_by:
                raise PermissionError("This card is held: an admin other than the one who held it must approve it")
            c.held = False
            self.log(admin.username, "held card released", c.card_no)
        c.status, c.approved_by = "approved", admin.person_id
        self.log(admin.username, "card approved", c.card_no)
        return c

    # ---- driver permit
    def permit_owner_name(self, owner: str) -> str:
        """The name of a driver permit owner: 'own', 'site:<name>' or 'org:<id>'."""
        if owner == "own":
            return self.card_text.get("company") or "Own company"
        kind, _, ref = owner.partition(":")
        if kind == "site" and any(s["name"] == ref for s in self.locations if s.get("code")):
            return ref
        if kind == "org" and ref.isdigit() and int(ref) in self.orgs:
            return self.orgs[int(ref)].name
        raise LookupError("No such site or company")

    def permit_owners(self) -> list[dict]:
        """Every site and company that can have driver permit levels, with the levels they have."""
        owners = ["own"] + [f"site:{s['name']}" for s in self.locations if s.get("code")] + [f"org:{o}" for o in self.orgs]
        return [{"owner": o, "name": self.permit_owner_name(o), "kind": o.split(":")[0],
                 **{k: v for k, v in self.permit_schemes.get(o, {"levels": [], "example": False}).items()}} for o in owners]

    def set_permit_levels(self, admin: Account, owner: str, levels: list[dict]) -> dict:
        """Replace the levels of one owner. Cards that are already issued keep what is printed on them."""
        import re as _re
        self.permit_owner_name(owner)
        clean, seen = [], set()
        for l in levels:
            code, name = (l.get("code") or "").strip().upper(), (l.get("name") or "").strip()
            if not _re.fullmatch(r"[A-Z0-9ÅÄÖ]{1,3}", code):
                raise ValueError(f"Level code {code or '(empty)'}: 1 to 3 letters or digits")
            if not 2 <= len(name) <= 40:
                raise ValueError(f"Level {code}: name 2 to 40 characters")
            if code in seen:
                raise ValueError(f"Level code {code} is used twice")
            seen.add(code)
            clean.append({"code": code, "name": name, "description": (l.get("description") or "").strip()[:200]})
        if len(clean) > 12:
            raise ValueError("At most 12 levels")
        self.permit_schemes[owner] = {"levels": clean, "example": False}
        self.log(admin.username, "driver permit levels changed", f"{self.permit_owner_name(owner)}: {', '.join(x['code'] for x in clean) or 'none'}")
        return self.permit_schemes[owner]

    def permit_options(self, person_id: int) -> list[dict]:
        """Who can give this person a driver permit: their home site, their partner company, the own company.
        Each level says whether the person is cleared for it."""
        p = self.people[person_id]
        owners = [f"site:{p.home_site}", f"org:{p.org_id}" if p.org_id else "own"]
        out = []
        for o in self.permit_owners():
            if o["owner"] in owners and o["levels"]:
                o = dict(o)
                o["levels"] = [{**l, "clearance": self.clearance(person_id, o["owner"], l["code"])} for l in o["levels"]]
                out.append(o)
        return out

    def clearance(self, person_id: int, owner: str, code: str) -> dict | None:
        """The person's valid clearance for a level, or None."""
        c = next((c for c in reversed(self.permit_clearances) if c["person_id"] == person_id and c["owner"] == owner
                  and c["code"] == code and c["revoked_at"] is None and (c["valid_to"] is None or c["valid_to"] > now())), None)
        return None if not c else {"source": c["source"], "at": c["at"].isoformat(),
                                   "valid_to": c["valid_to"].isoformat() if c["valid_to"] else None}

    def set_clearance(self, person_id: int, owner: str, code: str, cleared: bool, source: str,
                      valid_to: datetime | None = None, note: str = "") -> dict:
        """source: 'admin:<username>' or 'api:<system name>'. Every change is logged with its source."""
        if person_id not in self.people:
            raise LookupError("No such person")
        levels = self.permit_schemes.get(owner, {}).get("levels", [])
        if not any(l["code"] == code for l in levels):
            raise ValueError(f"{self.permit_owner_name(owner)} has no level {code}")
        for c in self.permit_clearances:
            if c["person_id"] == person_id and c["owner"] == owner and c["code"] == code and c["revoked_at"] is None:
                c["revoked_at"], c["revoked_by"] = now(), source
        if cleared:
            self.permit_clearances.append({"id": self.next_id(), "person_id": person_id, "owner": owner, "code": code, "source": source,
                                           "at": now(), "valid_to": valid_to, "note": note[:200], "revoked_at": None, "revoked_by": None})
        self.log(source, "driver permit clearance " + ("given" if cleared else "removed"),
                 f"person {person_id}: {self.permit_owner_name(owner)} {code}" + (f", to {valid_to.date()}" if valid_to else ""))
        return {"cleared": cleared, "clearance": self.clearance(person_id, owner, code)}

    def person_by_directory(self, kind: str, value: str, system: str | None = None) -> int | None:
        """For other systems: find a person by a directory account (never by name or personnummer)."""
        from .directory_ids import guid, other, sid
        if kind == "entra":
            v = guid(value, "The object ID")
            hit = [l for l in self.directory_links if l["kind"] == "entra" and l["object_id"] == v]
        elif kind == "ad":
            v = sid(value)
            hit = [l for l in self.directory_links if l["kind"] == "ad" and l["sid"] == v]
        else:
            s, v = other(system or "", value)
            hit = [l for l in self.directory_links if l["kind"] == "other" and l["key"] == f"{s.lower()}/{v}"]
        return hit[0]["person_id"] if hit else None

    def order_permit(self, person_id: int, admin: Account, owner: str, codes: list[str], years: int) -> Card:
        """Admins issue any level. An issuer (own site only) issues a level only when the person is cleared
        for it, by an admin or by another system through the API."""
        if person_id not in self.people:
            raise LookupError("No such person")
        if not self.in_scope(admin, person_id):
            raise PermissionError("The person is not at your site")
        if self.is_issuer(admin):
            missing = [c for c in codes if not self.clearance(person_id, owner, c)]
            if missing:
                raise PermissionError("Not cleared for " + ", ".join(missing) + ": an admin or the training system must clear it first")
        p = self.people[person_id]
        if admin.person_id == person_id:
            raise PermissionError("Nobody can handle their own card")
        if p.blocked:
            raise PermissionError("The person is blocked")
        if owner not in [o["owner"] for o in self.permit_options(person_id)]:
            raise PermissionError("That site or company has no driver permit for this person")
        scheme = self.permit_schemes[owner]["levels"]
        chosen = [l for l in scheme if l["code"] in set(codes)]
        if not chosen or len(chosen) != len(set(codes)):
            raise ValueError("Choose at least one level from the list")
        if len(chosen) > 5:
            raise ValueError("At most 5 levels fit on the card")
        if not 1 <= years <= 5:
            raise ValueError("A driver permit is valid 1 to 5 years")
        if any(c.person_id == person_id and c.kind == "permit" and c.permit["owner"] == owner
               and c.status in ("ordered", "approved", "produced") for c in self.cards):
            raise ValueError("A driver permit from there is already on its way")
        valid = now() + timedelta(days=365 * years)
        if self.card_until(person_id):                       # never longer than the ID card
            valid = min(valid, self.card_until(person_id))
        else:
            raise ValueError("The person needs an ID card first")
        c = Card(self.next_id(), self.new_card_no(), person_id, "Driver permit", "ordered", valid, ordered_by=admin.person_id,
                 kind="permit", permit={"owner": owner, "owner_name": self.permit_owner_name(owner),
                                        "levels": [{"code": l["code"], "name": l["name"]} for l in chosen]})
        self.cards.append(c)
        self.log(admin.username, "driver permit ordered", f"{c.card_no}: {', '.join(l['code'] for l in chosen)} ({c.permit['owner_name']})")
        if not self.policy["second_approver_cards"]:
            c.status, c.approved_by = "approved", admin.person_id
        return c

    def set_smtp(self, admin: Account, values: dict) -> None:
        """A new password replaces the old one; an empty one keeps it; clear_password removes it."""
        cfg = dict(self.smtp)
        for k in ("host", "port", "security", "username", "from_addr", "from_name"):
            if k in values:
                cfg[k] = values[k]
        if values.get("clear_password"):
            cfg["password_enc"] = None
        elif values.get("password"):
            cfg["password_enc"] = self.keys.active.encrypt(values["password"], "smtp.password")
        self.smtp = cfg
        self.log(admin.username, "e-mail settings changed", f"{cfg['host']}:{cfg['port']} {cfg['security']}")

    def smtp_password(self) -> str | None:
        """The SMTP password, decrypted, or None. Only for connecting; never send it to a browser."""
        e = self.smtp.get("password_enc")
        return self.keys.active.decrypt_str(e, "smtp.password") if e else None

    def close_security_report(self, admin: Account, report_id: int, outcome: str) -> dict:
        """Close a report with what was done. Not by the person who raised it."""
        rep = next((x for x in self.security_reports if x["id"] == report_id), None)
        if not rep or rep["status"] != "open":
            raise LookupError("No open report")
        if admin.username == rep["by"]:
            raise PermissionError("The person who raised the report cannot close it")
        if len(outcome.strip()) < 10:
            raise ValueError("Write what was done (at least 10 characters)")
        rep |= {"status": "closed", "closed_by": admin.username, "closed_at": now(), "outcome": outcome.strip()}
        self.log(admin.username, "security report closed", f"report {report_id}")
        return rep

    def print_card(self, card_id: int, admin: Account) -> dict:
        """Record a print and return the layout. The first print freezes the layout, so a reprint is identical."""
        c = self.card(card_id)
        blockers = self.print_blockers(c, admin)
        if blockers:
            raise PermissionError(blockers[0])
        if c.printed is None:
            c.printed = self.card_layout(c)          # freeze exactly what goes on the plastic
        c.status, c.produced_by = "produced", c.produced_by or admin.person_id
        c.print_count += 1
        self.log(admin.username, "card printed" if c.print_count == 1 else f"card reprinted ({c.print_count})", c.card_no)
        return c.printed

    def hand_over(self, card_id: int, admin: Account, id_check: str) -> Card:
        """Give the card to its holder after an ID check. It becomes active, and the active ID card it replaces
        ends (for a driver permit: the older one from the same owner)."""
        c = self.card(card_id)
        if id_check not in ("passport", "national_id", "driving_licence"):
            raise ValueError("Choose the ID document you checked")
        if c.status != "produced":
            raise LookupError("Only a printed card can be handed over")
        if admin.person_id == c.person_id:
            raise PermissionError("Nobody can handle their own card")
        if not self.in_scope(admin, c.person_id):
            raise PermissionError("The person is not at your site")
        if self.people[c.person_id].blocked:
            raise PermissionError("The person is blocked")
        for o in self.cards:                          # an older card of the same kind stops
            if o.person_id == c.person_id and o.status == "active" and o.id != c.id and o.kind == c.kind \
                    and (c.kind == "id" or o.permit["owner"] == c.permit["owner"]):
                o.status, o.end_reason = "ended", "replaced"
        c.status, c.handed_over_by, c.id_check = "active", admin.person_id, id_check
        self.log(admin.username, "card handed over", f"{c.card_no}, {id_check}")
        return c

    # ---- the issuer role (guard or helpdesk): cards and everyday access, nothing else
    def is_issuer(self, acc: Account) -> bool:
        """Is this an admin with the narrower issuer role?"""
        return acc.kind == "admin" and acc.admin_role == "issuer"

    def place_in_scope(self, acc: Account, place: str) -> bool:
        """May the admin work with this place? Issuers: their own site and everything below it."""
        if not self.is_issuer(acc) or acc.scope_site is None:
            return True
        return place == acc.scope_site or self._under(place, acc.scope_site)

    def in_scope(self, acc: Account, person_id: int) -> bool:
        """May the admin work with this person? Decided by the person's home site."""
        return self.place_in_scope(acc, self.people[person_id].home_site)

    def grantable_zones(self, acc: Account) -> list[str]:
        """The zones this admin may give access to."""
        if self.is_issuer(acc):
            return list(self.issuer_zones)
        return [z["name"] for z in self.zone_list]

    def grantable_places(self, acc: Account) -> list[str]:
        """The places this admin may give access to."""
        return [l["name"] for l in self.locations if self.place_in_scope(acc, l["name"])
                and (not self.is_issuer(acc) or l["name"] != "Organisation")]

    def may_decide(self, acc: Account, r: Request) -> bool:
        """May this admin decide on the request? Does not check if it is their own; decide() does."""
        zone = r.what.split(":", 1)[-1].strip()
        return not self.is_issuer(acc) or (zone in self.issuer_zones and self.place_in_scope(acc, r.place))

    def new_card_no(self) -> str:
        """A free card number, XXXX-XXXX, without characters that look alike."""
        while True:
            n = "".join(secrets.choice(self._ALPHABET[2:]) for _ in range(8))   # no 0 or 1 either
            n = n[:4] + "-" + n[4:]
            if not any(c.card_no == n for c in self.cards):
                return n

    def issuable_designs(self, acc: Account) -> list[str]:
        """Issuers: the standard card (2 years) and the temporary card (1 to 365 days)."""
        if self.is_issuer(acc):
            return ["Standard", "Temporary"]
        return ["Standard"] + [d["name"] for d in self.designs if d["type"] != "permit"]

    def card_until(self, person_id: int) -> datetime | None:
        """The latest end of a card the person has, or has on its way."""
        ends = [c.valid_to for c in self.cards if c.person_id == person_id and c.kind == "id"
                and c.status in ("ordered", "approved", "produced", "active")]
        return max(ends) if ends else None

    def order_card(self, person_id: int, admin: Account, reason: str, design: str | None = None, days: int | None = None,
                   note: str | None = None, report_security: bool = False, hold: bool = False) -> Card:
        """Issue a first card, or reissue one. A lost or stolen card stops at once;
        a renewed or damaged one keeps working until the new card is handed over."""
        if person_id not in self.people:
            raise LookupError("No such person")
        p = self.people[person_id]
        if admin.person_id == person_id:
            raise PermissionError("Nobody can handle their own card")
        if not self.in_scope(admin, person_id):
            raise PermissionError("The person is not at your site")
        if p.blocked:
            raise PermissionError("The person is blocked")
        if reason not in ("new", "lost", "stolen", "damaged", "renewal"):
            raise ValueError("Choose why the card is issued")
        design = design or "Standard"
        if design not in self.issuable_designs(admin):
            raise PermissionError("An issuer can issue a standard or a temporary card")
        if design == "Standard":
            design = "Contractor" if p.kind == "external" else "Employee"
        d = next((d for d in self.designs if d["name"] == design), None)
        if not d:
            raise ValueError("Unknown card design")
        if d.get("max_days") and not (days and 1 <= days <= d["max_days"]):
            raise ValueError(f"A temporary card lasts 1 to {d['max_days']} days")
        note = (note or "").strip() or None
        if (report_security or hold) and (not note or len(note) < 10):
            raise ValueError("Write in the note what happened (at least 10 characters)")
        if any(c.person_id == person_id and c.kind == "id" and c.status in ("ordered", "approved", "produced") for c in self.cards):
            raise ValueError("A card is already on its way for this person")
        if reason in ("lost", "stolen"):
            for o in self.cards:
                if o.person_id == person_id and o.kind == "id" and o.status == "active":
                    o.status, o.end_reason = "ended", reason
                    self.log(admin.username, f"card ended ({reason})", o.card_no)
        if d.get("max_days"):
            valid = now() + timedelta(days=days)
        else:
            valid = now() + (timedelta(days=365 * d["valid_years"]) if d["valid_years"] else timedelta(days=1))
        if p.org_id and self.orgs[p.org_id].agreement_ends < valid:     # never beyond the partner agreement
            valid = self.orgs[p.org_id].agreement_ends
        c = Card(self.next_id(), self.new_card_no(), person_id, design, "ordered", valid, ordered_by=admin.person_id,
                 note=note, held=hold)
        self.cards.append(c)
        self.log(admin.username, "card ordered" if reason == "new" else f"card reissued ({reason})", c.card_no)
        if hold:
            self.log(admin.username, "card held until an admin approves", c.card_no)
        if report_security:
            rep = {"id": self.next_id(), "card_id": c.id, "card_no": c.card_no, "person_id": person_id, "by": admin.username,
                   "site": admin.scope_site, "note": note, "held": hold, "at": now(), "status": "open",
                   "closed_by": None, "closed_at": None, "outcome": None}
            self.security_reports.append(rep)
            self.log(admin.username, "security report raised", f"{c.card_no}, report {rep['id']}")
        if not self.policy["second_approver_cards"] and not hold:
            c.status, c.approved_by = "approved", admin.person_id
            self.log(admin.username, "card approved", f"{c.card_no}, no second approver (policy)")
        return c

    def give_access(self, person_id: int, zone: str, place: str, days: int, admin: Account) -> dict:
        """Give access directly from the desk. For an issuer it ends with the card at the latest and, when the
        second-approver setting is on, becomes a request. Returns status 'given' or 'pending', and the number of
        days."""
        if person_id not in self.people:
            raise LookupError("No such person")
        if admin.person_id == person_id:
            raise PermissionError("Nobody can give access to themselves")
        if self.people[person_id].blocked:
            raise PermissionError("The person is blocked")
        if zone not in self.grantable_zones(admin):
            raise PermissionError("An issuer may only give access to public areas and parking")
        if place not in self.grantable_places(admin) or not self.in_scope(admin, person_id):
            raise PermissionError("That place is not at your site")
        if not 1 <= days <= 365:
            raise ValueError("Access can be given for 1 to 365 days")
        if self.is_issuer(admin):                    # access from an issuer never outlasts the card
            until = self.card_until(person_id)
            if not until:
                raise ValueError("Issue a card first. Access from an issuer ends with the card")
            days = max(1, min(days, (until - now()).days))
        if self.is_issuer(admin) and self.policy["second_approver_access"]:
            q = Request(self.next_id(), person_id, f"Access: {zone}", place, f"Given at the desk by {admin.username}",
                        admin.person_id, days=days)
            self.requests.append(q)
            self.log(admin.username, "access asked for (second approver)", f"{zone}, {place}, {days} days")
            return {"status": "pending", "request_id": q.id, "days": days}
        self.rights.append(Right(self.next_id(), person_id, zone, place, now() + timedelta(days=days)))
        self.log(admin.username, "access given", f"person {person_id}: {zone}, {place}, {days} days")
        return {"status": "given", "days": days}

    # ---- settings view
    def confirm_admin_right(self, right_id: int, admin: Account) -> None:
        """The second person confirms an admin right. Not the giver or the receiver."""
        g = next((g for g in self.admin_rights if g["id"] == right_id), None)
        if not g or g["confirmed_by"]:
            raise LookupError("Nothing to confirm")
        if admin.username in (g["account"], g["given_by"]):
            raise PermissionError("The person who gives or receives the right cannot confirm it")
        g["confirmed_by"] = admin.username
        self.log(admin.username, "admin right confirmed", f"{g['account']} {g['role']} {g['place']}")

    def review_emergency(self, sid: int, admin: Account) -> None:
        """Mark an emergency sign-in as reviewed. Not your own."""
        s = next((s for s in self.emergency_sessions if s["id"] == sid), None)
        if not s or s["reviewed_by"]:
            raise LookupError("Nothing to review")
        if s["account"] == admin.username:
            raise PermissionError("You cannot review your own emergency use")
        s["reviewed_by"] = admin.username
        self.log(admin.username, "emergency use reviewed", f"session {sid}")

    def update_policy(self, values: dict, admin: Account) -> None:
        """Change the security policy. Values outside the limits raise ValueError and nothing is saved.

        Settings that are left out keep their value, except totp_allowed_for_users: left out means off.
        """
        limits = {"user_idle": (5, 60), "user_max": (1, 12), "admin_idle": (5, 30), "admin_max": (1, 4),
                  "offline_default_hours": (1, 168), "offline_high_security_hours": (0, 24)}
        new = dict(self.policy)
        for k, (lo, hi) in limits.items():
            if k in values:
                v = int(values[k])
                if not lo <= v <= hi:
                    raise ValueError(f"{k} must be between {lo} and {hi}")
                new[k] = v
        new["totp_allowed_for_users"] = bool(values.get("totp_allowed_for_users"))
        for k in ("second_approver_cards", "second_approver_access", "issuer_enrolment"):
            if k in values:
                new[k] = bool(values[k])
        self.policy = new
        self.log(admin.username, "security settings changed")


def _zones(self) -> list[dict]:
    """Attached to DemoRepo as zones(), below."""
    return self.zone_list


DemoRepo.zones = _zones


def qr_path(text: str) -> dict:
    """QR code as one SVG path (no markup, nothing to inject). Medium error correction survives wear."""
    import segno
    q = segno.make(text, error="m", micro=False)
    rows = list(q.matrix)
    d = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(rows) for x, v in enumerate(row) if v)
    return {"size": len(rows), "d": d}
