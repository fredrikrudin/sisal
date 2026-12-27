"""Data access for the four views.

DemoRepo keeps sample data in memory so the views can be shown and tested without the
central database. Personal data is still stored encrypted (crypto.DataKey) and personnummer
is found by blind index, exactly as the PostgreSQL schema does, so the views use the same
calls in both modes. PgRepo, the PostgreSQL version of the same methods, is planned but not written yet;
until it is, production mode does not start (see main.create_app()).
"""
from __future__ import annotations

import hashlib
import hmac
import re
import itertools
import secrets
import threading
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .api_keys import ApiKeyRules
from .emergency import EmergencyRules
from . import consent, passport, photos
from .backups import BackupRules
from .crypto import KeyRing, normalise_pnr
from .orgterms import OrgTerms
from .personnummer import parse as parse_pnr
from .quick import QuickRules
from .schedule import WEEK_STARTS, ScheduleRules
from .seclog import RETENTION, SecurityLog
from .site_alarm import SiteAlarm
from .site_link import SiteLink
from .site_offline import SiteOffline
from .site_visits import SiteVisits
from .sites import ROOT, SECOND, SITE_POLICY, SiteRules

now = lambda: datetime.now(timezone.utc)
LOCAL = ZoneInfo("Europe/Stockholm")      # a visit ends when the day ends here, as in the SQL
KEEP_DAYS = (30, 60, 90, 180, 270, 365)   # how long a guest's details are kept after the visit; the first is the default
# The symbols a driver permit level can have. Drawn in frontend/src/shared/vehicles.tsx; the same names are in db/driver_permit.sql
VEHICLES = ("car", "van", "lorry", "bus", "tractor", "forklift", "pallet_truck", "wheel_loader", "excavator", "mobile_crane",
            "telehandler", "lift")
PARKING = "Parking"                       # the zone a guest needs for a car; then the number plate goes on the card


def day_end(day: date) -> datetime:
    """The moment a day ends, local time."""
    return datetime.combine(day + timedelta(days=1), time(), LOCAL).astimezone(timezone.utc)


def last_day(v: Visit) -> date:
    """The last day of a visit, local time."""
    return (v.ends - timedelta(hours=12)).astimezone(LOCAL).date()


def today() -> date:
    """Today's date, local time."""
    return now().astimezone(LOCAL).date()


def is_directory_id(text: str) -> bool:
    """Is this search text a SID or a GUID?"""
    return text.strip().upper().startswith("S-1-") or bool(re.fullmatch(r"\{?[0-9a-fA-F-]{32,36}\}?", text.strip()))


def is_pnr(text: str) -> bool:
    """Is this search text meant as a personnummer? Ten digits or more, and not a directory account."""
    return sum(c.isdigit() for c in text) >= 10 and not is_directory_id(text)


def clean_phone(text: str | None, whose: str) -> str:
    """A phone number with single spaces. Raises ValueError, naming whose number it is."""
    t = " ".join((text or "").split())
    if not re.fullmatch(r"\+?[0-9 ()\-]+", t) or not 6 <= sum(ch.isdigit() for ch in t) <= 15:
        raise ValueError(f"Write a phone number to {whose}: 6 to 15 digits, for example +46 70 123 45 67")
    return t


def clean_email(text: str | None, whose: str) -> str | None:
    """An e-mail address, or None when it is empty. Raises ValueError, naming whose address it is."""
    t = (text or "").strip()
    if t and (len(t) > 254 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}", t)):
        raise ValueError(f"The e-mail address to {whose} is not valid")
    return t or None


def clean_mail_text(text: str | None, what: str) -> str:
    """A name that goes into an e-mail. Links are refused, so SISAL cannot be used to send them to strangers."""
    t = " ".join((text or "").split())
    if re.search(r"[<>@]|://|www\.", t, re.I):
        raise ValueError(f"{what} cannot contain a link or an address")
    return t


def clean_plate(text: str | None) -> str | None:
    """A number plate in capitals, with single spaces. Swedish plates get their space: 'abc12d' gives 'ABC 12D'.
    Foreign plates are accepted. Empty gives None, and anything that cannot be a plate raises ValueError."""
    t = " ".join((text or "").upper().split())
    if not t:
        return None
    short = t.replace(" ", "").replace("-", "")
    if not re.fullmatch(r"[A-Z0-9ÅÄÖÜ]{2,10}", short) or not re.fullmatch(r"[A-Z0-9ÅÄÖÜ]+([ -][A-Z0-9ÅÄÖÜ]+)*", t):
        raise ValueError("Write the number plate with 2 to 10 letters and digits, for example ABC 123")
    return f"{short[:3]} {short[3:]}" if re.fullmatch(r"[A-Z]{3}\d\d[A-Z0-9]", short) else t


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
    place: str = ""                   # keys of the emergency account: where the key is kept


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
    scope_sites: list[str] | None = None   # admins and issuers: the sites they work with; None = every site
    admin_until: date | None = None   # admins: the last day of their admin right; None = no end
    status: str = "active"            # active pending (a new admin nobody has confirmed) closed
    failed: int = 0
    locked_until: datetime | None = None
    ref: str = field(default_factory=lambda: str(uuid.uuid4()))
    # The identity provider (providers) it signs in through. None = with SISAL's own password, app or passkey, which is every account
    # today: sign-in through Entra ID, BankID or Freja is not built. A directory link is only for matching and does not count here
    provider: int | None = None
    notices: list[dict] = field(default_factory=list)   # when the holder read that use is logged. See read_notice()

    @property
    def in_use(self) -> bool:
        """Active, and for an admin with an end date, not past it."""
        return self.status == "active" and (self.admin_until is None or self.admin_until >= today())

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
    kind: str                         # 'employee' | 'external' | 'guest'
    home_site: str
    org_id: int | None = None
    blocked: bool = False             # everywhere
    blocked_by_org: bool = False      # by an admin of every site, so an admin of one site cannot lift it
    blocked_sites: list[str] = field(default_factory=list)   # shut out of these sites only
    role: str | None = None           # printed under the name on employee cards


@dataclass
class Photo:
    """A picture for the card (person_photo in the database). The newest approved one that is not replaced is the person's
    stored picture. A new one waits until someone else has approved it, alone or together with a card."""
    id: int
    ref: str
    person_id: int
    image_enc: bytes                  # JPEG, encrypted. Read it with photo_url()
    key_id: int
    source: str                       # 'camera' | 'import'
    taken_by: int | None              # person id of the admin or issuer; None for sample data
    status: str = "new"               # new approved. A rejected picture is deleted at once
    taken_at: datetime = field(default_factory=now)
    approved_by: int | None = None
    replaced_at: datetime | None = None   # when a newer picture was approved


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
    """A system with an API key: a door controller, a reception tablet, a partner gate. scopes are its access rights, see
    api_keys.SCOPES. Only the SHA-256 of its key is kept."""
    id: int
    name: str
    key_hash: bytes
    scopes: list[str]
    created_by: str
    created_at: datetime = field(default_factory=now)
    revoked_at: datetime | None = None
    last_used: datetime | None = None
    checks: int = 0                   # calls that were let in
    sites: list[str] | None = None    # the sites it works for; None = every site
    valid_to: date | None = None      # the last day; None = until it is revoked
    holder_id: int | None = None      # who looks after it (api_keys.KeyHolder); None = the admins
    reissued_at: datetime | None = None
    old_hash: bytes | None = None     # the key before the latest reissue, which works until old_until
    old_until: datetime | None = None
    own: bool = False                 # made by its holder: has the access of the holder, see api_keys.py

    @property
    def who(self) -> str:
        """The system in the logs. With a number when somebody outside chose the name, which may be that of another system."""
        return f"api:{self.name}" + (f" #{self.id}" if self.own else "")

    @property
    def in_use(self) -> bool:
        """Neither revoked nor past its last day."""
        return self.revoked_at is None and (self.valid_to is None or self.valid_to >= today())

    @property
    def status(self) -> str:
        """active, expired or revoked."""
        return "revoked" if self.revoked_at else "active" if self.in_use else "expired"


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
    printed: dict | None = None       # exactly what was printed, without the picture; never changes afterwards
    photo_id: int | None = None       # the picture on the card. None until print = follows the stored picture
    note: str | None = None           # the issuer's note; staff only, never shown to the holder
    held: bool = False                # held until a full admin approves (issuer's choice)
    kind: str = "id"                  # 'id' = the ID card; 'permit' = driver permit, never opens doors
    permit: dict | None = None        # permits: {"owner", "owner_name", "levels": [{"code", "name", "vehicle"}]}
    visit_id: int | None = None       # a guest's card belongs to one visit, and is deleted with it
    # The holder's answers about consent, oldest first; the last one counts and none is ever changed. See answer_consent()
    consents: list[dict] = field(default_factory=list)
    consent_shown: datetime | None = None    # when the text was first shown or e-mailed to the holder, see note_consent_shown()
    # Links to the consent page: SHA-256 of the secret, who made it, from which address and how it was sent. See new_consent_link()
    consent_links: list[dict] = field(default_factory=list)
    org_agreement: int | None = None  # the organisation's agreement (orgterms.py) that applied at the hand-over
    # Consent mails that can be answered by a reply (replies.py): hash of the reference, keyed hash of the address, the texts
    reply_refs: list[dict] = field(default_factory=list)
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
    ends_with_card: bool = False      # asked for by an issuer: never outlasts the person's card


@dataclass
class Visit:
    """A guest's visit: who they visit and how to reach that person. The guest is a Person of kind 'guest'.
    Contact details and the number plate are encrypted; use visit_host(), visit_contacts() and visit_plate().
    A host can pre-register a visit; then it has no card or access until the guest arrives (arrived_at)."""
    id: int
    ref: str
    person_id: int                    # the guest
    site: str
    company: str | None               # where the guest comes from
    host_name_enc: bytes
    host_phone_enc: bytes
    host_email_enc: bytes | None
    guest_phone_enc: bytes
    guest_email_enc: bytes | None
    code: str                         # on the ticket: the desk finds the visit by it. Opens nothing
    first_day: date
    ends: datetime                    # end of the last day: the card and all access end here at the latest
    zones: list[str]                  # access asked for, for the whole site
    registered_by: int                # person id
    host_person_id: int | None = None # when the host was picked from SISAL
    plate_enc: bytes | None = None    # the car, when the guest needs parking
    plate_bidx: bytes | None = None   # blind index, to find a visit by number plate
    preregistered: bool = False       # by the host, before the guest came
    host_answer: str | None = None    # 'confirmed' | 'denied' (does not know the guest) | None = no answer yet
    created_at: datetime = field(default_factory=now)
    arrived_at: datetime | None = None
    mails: dict = field(default_factory=dict)   # 'ticket' | 'notice' | 'cancelled' -> how it went (mailer.send)
    ended_at: datetime | None = None  # checked out
    ended_by: int | None = None
    card_returned: bool | None = None
    keep_days: int = KEEP_DAYS[0]     # days after the visit until the details are deleted; the host can choose longer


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
    sites: list[str] = field(default_factory=list)   # where the agreement lets its staff work


# --------------------------------------------------------------- the repo
class DemoRepo(ApiKeyRules, SiteVisits, SiteRules, ScheduleRules, OrgTerms, QuickRules, BackupRules, EmergencyRules, SiteAlarm, SiteOffline, SiteLink):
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
        # A new attribute with data must be listed in backup_state.py, or a test fails
        self.accounts: dict[int, Account] = {}
        self.people: dict[int, Person] = {}
        self.cards: list[Card] = []
        self.photos: dict[int, Photo] = {}
        self.rights: list[Right] = []
        self.requests: list[Request] = []
        self.visits: list[Visit] = []
        self.events: list[Event] = []
        self.orgs: dict[int, Org] = {}
        self.sensitive_reads: list[dict] = []
        self.seclog = SecurityLog()         # everything log() writes; see seclog.py
        self.releases: list[tuple[bytes, bytes]] = []   # signed lists of checksums, newest last (integrity.py). Nothing here changes them
        self.release_checks: deque[dict] = deque(maxlen=9000)    # the result of each check; a year of hourly ones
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
        self.sites: list[dict] = []         # the site servers and their sync; who works where is in sites.py
        self.init_sites()
        self.init_schedules()
        self.init_quick()
        self.init_org_terms()
        self.init_backup()
        self.init_emergency()
        self.init_site_link()
        self.init_site_offline()
        self.init_site_visits()
        self.init_site_alarm()
        self.init_api_keys()
        self.emergency_sessions: list[dict] = []
        self.own_directory = {"tenant_id": None, "ad_domain": None}   # the own company; employees inherit it
        self.mail_log: list[dict] = []      # sent e-mail: time, kind, site, outcome. Never who, to whom or what it said
        self.smtp: dict = {"host": None, "port": 587, "security": "starttls", "username": None, "password_enc": None,
                           "from_addr": None, "from_name": "SISAL"}   # password encrypted with the data key
        self.site_smtp: dict[str, dict] = {}      # sites with a mail server of their own; the others use self.smtp
        # Consent by replying to an e-mail (replies.py): one address and mailbox for the whole installation
        self.reply_mail: dict = {"enabled": False, "address": None, "host": None, "port": 993, "security": "tls", "username": None,
                                 "password_enc": None, "valid_days": 14}
        self.reply_skip: tuple = (None, set())          # the mailbox, and the ids of mails in it that are not for SISAL
        self.reply_status: dict = {"checked_at": None, "error": None, "saved": 0, "unclear": 0, "automatic": 0, "other_sender": 0, "unknown": 0}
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
                       "issuer_guests": True,         # issuers may register guests at their site
                       "second_approver_guests": True,   # guests' cards and access; replaces the two settings above
                       "guest_max_days": 30,
                       "host_preregister": True,      # employees may pre-register their own guests
                       "guest_scan": False,           # check guests in by scanning the ticket, and out by the card
                       "issuing_schedule": True,      # the desk may plan times for issuing (schedule.py)
                       "week_start": "monday",        # the first day of the week, which also decides the week numbers
                       "consent_gdpr": True,          # must be ticked before hand-over, unless the holder's organisation has an agreement
                       "consent_ssl": True,           # the same for security vetting (säkerhetsskyddslagen). Off = shown, but optional
                       "user_idle": 15, "user_max": 8, "admin_idle": 10, "admin_max": 4,
                       "passkey_required_for_admin": True, "totp_allowed_for_users": True,
                       "offline_default_hours": 24, "offline_high_security_hours": 1,
                       "key_registration": True,      # anyone may register for a key that only answers yes or no (api_keys.py)
                       "log_retention_months": 12}    # how long the security log is kept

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
        """The person's name, decrypted. The door log can still point at a guest whose details are deleted."""
        p = self.people.get(person_id)
        if not p:
            return "Deleted guest"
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
        if is_directory_id(text):
            return self.find_by_directory_id(text)
        if is_pnr(text):                              # a personnummer: must be valid, then exact match only
            p = self.find_by_pnr(text)                  # PersonnummerError says what is wrong
            return [p] if p else []
        t = text.lower()   # names are encrypted, so name search decrypts in memory (small sets only)
        return [p for p in self.people.values() if t in self.name(p.id).lower()]

    def guesses_hidden_digits(self, admin: Account, text: str) -> bool:
        """Does the text look like the masked personnummer of somebody at the admin's sites? For a search that found nobody."""
        if not is_pnr(text):
            return False
        masked = parse_pnr(text).masked
        return any(p.pnr_enc and self.in_scope(admin, p.id) and self.pnr_masked(p.id) == masked for p in self.people.values())

    def read_pnr(self, reader: Account, person_id: int, reason: str) -> str:
        """One person at a time, with a reason, always logged (read_personnummer in the SQL)."""
        if len(reason.strip()) < 10:
            raise PermissionError("State a reason of at least 10 characters")
        p = self.people.get(person_id)
        if not p or not self.in_scope(reader, person_id):
            raise LookupError("No such person")
        if not p.pnr_enc:
            raise LookupError("No personnummer stored")
        self.sensitive_reads.append({"at": now(), "by": reader.username, "person": person_id, "reason": reason.strip()})
        self.log(reader.username, "personnummer shown", f"person {person_id}", category="read", site=p.home_site)   # the reason may hold names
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

    def log(self, who: str, what: str, detail: str = "", category: str = "change", result: str = "ok",
            site: str | None = None) -> None:
        """Add an entry to the security log (seclog.py), which nobody can change. Write people as "person 12", never a
        name, a personnummer or a secret. site is where it happened: the admins of that site can read the entry. Without
        it the entry gets the site of whoever did it, see log_site()."""
        self.seclog.write(category, what, result, who, detail, site or self.log_site(who) or "")

    @property
    def audit(self) -> list[dict]:
        """The security log as plain dicts, oldest first. A copy: changing it does not change the log."""
        return [{**asdict(e), "what": e.event} for e in self.seclog.all()]

    def delete_old_log(self) -> int:
        """Delete log entries, and personnummer readings, older than the retention time. main.py runs it every hour."""
        months = self.policy["log_retention_months"]
        limit = self.seclog.cutoff(months)
        self.sensitive_reads = [x for x in self.sensitive_reads if x["at"] >= limit]
        return self.seclog.prune(months)

    def save_release_check(self, r: dict) -> None:
        """Keep the result of a check of the pages and the code. Anything but ok is an alarm in the log, and so on the log server."""
        self.release_checks.append(r)
        if r["status"] != "ok":
            self.log("system", "pages or code do not match the release", f"{r['status']}: {r['problem']}", category="system", result="failed")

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
        self.log(by or acc.username, what, acc.username, category="signin", site=self.log_site(acc.username))

    def issue_enrolment(self, acc: Account, issuer: Account | None, id_check: str, purpose: str,
                        valid: timedelta = timedelta(minutes=30), code: str | None = None) -> tuple[Enrolment, str]:
        """issuer None = the setup script on the server, for the very first admin only."""
        if id_check not in self.ID_CHECKS:
            raise ValueError("Choose the ID document you checked")
        if purpose not in ("first", "recovery"):
            raise ValueError("Choose first factor or replace lost factors")
        if acc.status != "active" or self.people[acc.person_id].blocked:
            raise PermissionError("The account is blocked or not active")
        if acc.admin_kind == "emergency":
            raise PermissionError("The emergency account only uses its key pairs. See Settings > Emergency account")
        if issuer is not None:
            if issuer.person_id == acc.person_id:
                raise PermissionError("Nobody can issue a code for themselves")
            if not self.in_scope(issuer, acc.person_id):
                raise PermissionError("The person is not at your site")
            if not acc.in_use:
                raise PermissionError("The account waits for a second person to confirm its admin right" if acc.status == "pending"
                                      else "The account is closed")
            if acc.kind == "admin" and not self.covers(issuer, acc.scope_sites):
                raise PermissionError("The account works at more sites than you do. An admin of every site must issue the code")
            if self.is_issuer(issuer):
                if not self.policy_for(self._home(acc.person_id))["issuer_enrolment"]:
                    raise PermissionError("Issuers cannot issue enrolment codes here (setting is off)")
                if acc.kind == "admin":
                    raise PermissionError("An issuer cannot issue a code for an admin account")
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
        self.log(e.issued_by, "enrolment code issued", f"{acc.username}, {purpose}, ID checked: {id_check}", category="signin", site=self.log_site(acc.username))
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
                    self.log(acc.username, "enrolment code ended", "five wrong tries", category="signin", result="denied")
            return None
        hit.used_at = now()
        self.log(acc.username, "enrolment code used", hit.purpose, category="signin")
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
        """The person's access that has not ended. Someone who is blocked keeps it, so check blocked_at() too."""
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
        self.log(who, "card ended", f"{c.card_no} {reason}", site=self._home(c.person_id))
        return c

    def may_release(self, c: Card, admin: Account) -> bool:
        """May this admin decide about a held card? An admin who is not an issuer, and not the one who held it.
        True for a card that is not held."""
        return not c.held or (not self.is_issuer(admin) and admin.person_id != c.ordered_by)

    def stop_card(self, card_id: int, admin: Account, reason: str) -> Card:
        """The desk stops a card at once, without ordering a new one. A card in use is stopped as lost or stolen, and a
        card on its way is cancelled. A held card can be cancelled only by someone who may release it. Otherwise an issuer
        could cancel it and order the same card again without the hold. end_card() in db/ has the same rules."""
        c = self.card(card_id)
        if admin.person_id == c.person_id:
            raise PermissionError("Nobody can handle their own card")
        if not self.in_scope(admin, c.person_id):
            raise PermissionError("The person is not at your site")
        if c.status == "ended":
            raise LookupError("The card has already ended")
        if reason not in (("lost", "stolen") if c.status == "active" else ("cancelled",)):
            raise ValueError("A card in use is stopped as lost or stolen" if c.status == "active" else "A card that is not handed over can only be cancelled")
        if not self.may_release(c, admin):
            raise PermissionError("The card is held: an admin other than the one who held it must decide")
        c.status, c.end_reason = "ended", reason
        self.log(admin.username, f"card ended ({reason})", c.card_no, site=self._home(c.person_id))
        return c

    def add_request(self, person_id: int, what: str, place: str, reason: str, by: int, cost_center: str | None = None) -> Request:
        """Ask for access. by is the person who asks, who may be someone other than the receiver."""
        if what.split(":", 1)[-1].strip() not in self.zones_at(place):
            raise ValueError("That zone is not used at that site")
        if len(reason.strip()) < 5:
            raise ValueError("Say briefly why the access is needed")
        r = Request(self.next_id(), person_id, what, place, reason.strip(), by, cost_center=cost_center)
        self.requests.append(r)
        return r

    # ---- customer view
    def staff_of(self, org_id: int) -> list[Person]:
        """The people of a partner company."""
        return [p for p in self.people.values() if p.org_id == org_id]

    def register_staff(self, org_id: int, name: str, requested_by: int, zone: str, site: str | None = None) -> Request:
        """A partner confirms facts but never grants access: this only creates a request, which the admins of the site decide
        on. site is one of the sites in the agreement, and becomes the person's home site. Without it, the first one."""
        org = self.orgs[org_id]
        site = site or next(iter(org.sites), None)
        if site not in org.sites:
            raise PermissionError("That site is not part of the agreement")
        if len(self.staff_of(org_id)) >= org.max_people:
            raise PermissionError("The agreement does not allow more people")
        if zone not in org.zones or zone not in self.zones_at(site):
            raise PermissionError("That zone is not part of the agreement")
        if now() > org.agreement_ends:
            raise PermissionError("The agreement has ended")
        p = self.add_person(name, None, "external", site, org_id)
        return self.add_request(p.id, f"Access: {zone}", site, "New external staff member",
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
            raise PermissionError("An issuer may only decide on public areas and parking at their own site" if self.is_issuer(admin)
                                  else "The admins of that site decide on its access")
        if approve and self.blocked_at(r.person_id, r.place):
            raise PermissionError("The person is blocked there")
        ends = self.access_end(r.person_id, r.days) if approve else None      # refuses a guest whose visit is over
        if approve and r.ends_with_card:
            until = self.card_until(r.person_id)         # the card may have changed since the issuer asked
            if not until:
                raise PermissionError("The person has no card any more. Access from an issuer ends with the card")
            ends = min(ends, until)
        r.status, r.decided_by = ("approved" if approve else "denied"), admin.person_id
        if approve:
            zone = r.what.split(":", 1)[-1].strip()
            self.rights.append(Right(self.next_id(), r.person_id, zone, r.place, ends))
        self.log(admin.username, f"request {r.status}", f"#{r.id}, person {r.person_id}: {r.what}, {r.place}, {r.days} days", site=self.site_of(r.place))
        return r

    def set_block(self, person_id: int, blocked: bool, admin: Account, reason: str = "", site: str | None = None) -> None:
        """Block a person, or lift the block. A block needs a reason.

        Without site it counts everywhere, and is for the admins of the person's home site. The view also ends their
        sessions. With site the person is only shut out of that site, which its own admins can do to anyone. An admin of a
        site can neither lift a block set by an admin of every site, nor block someone with wider admin rights everywhere."""
        if admin.person_id == person_id:
            raise PermissionError("You cannot block or unblock yourself")
        if blocked and len(reason.strip()) < 5:
            raise ValueError("State why the person is blocked")
        if person_id not in self.people or not self.may_see(admin, person_id):
            raise LookupError("No such person")
        p = self.people[person_id]
        if site is not None:
            if site not in self.site_names(admin):
                raise LookupError("No such site")
            p.blocked_sites = [s for s in p.blocked_sites if s != site] + ([site] if blocked else [])
            self.log(admin.username, "blocked at a site" if blocked else "block at a site lifted", f"person {person_id}, {site} {reason}".strip(), site=site)
            return
        if not self.in_scope(admin, person_id):
            raise PermissionError("Only an admin of the person's home site can do that. You can block them at your own site")
        if self.outranked(admin, person_id):
            raise PermissionError("The person is an admin at more sites than you are. Block them at your own site, or ask an admin of every site")
        if p.blocked_by_org and not self.everywhere(admin):
            raise PermissionError("An admin of every site set this block, and must lift it")
        p.blocked, p.blocked_by_org = blocked, blocked and self.everywhere(admin)
        self.log(admin.username, "blocked" if blocked else "block lifted", f"person {person_id} {reason}".strip(), site=p.home_site)

    # ---- ID cards: preview, approval, printing, hand-over (issued_cards.sql, card_zones.sql)
    def card(self, card_id: int) -> Card:
        """One card by id. Raises LookupError."""
        c = next((c for c in self.cards if c.id == card_id), None)
        if not c:
            raise LookupError("No such card")
        return c

    def zone_letters(self, person_id: int, site: str, min_days: int = 90, until: datetime | None = None) -> str:
        """Card letters for zones the person can open at the site for at least min_days, or until the given time.
        High security has no card letter and is never printed."""
        if site in self.people[person_id].blocked_sites:
            return ""
        until = until or now() + timedelta(days=min_days)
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
        if c.printed:                            # the picture is kept in one place only, so that it can be deleted
            return {**c.printed, "photo": self.photo_url(self.card_photo(c))}
        p = self.people[c.person_id]
        design = next(d for d in self.designs if d["name"] == c.design)
        site = next(l for l in self.locations if l["name"] == p.home_site)
        valid = c.valid_to.date()
        role = self.orgs[p.org_id].name if p.org_id else (p.role or "")
        letters = self.zone_letters(p.id, p.home_site)
        if p.kind == "guest":                    # a visit is short: print what the guest can open for the whole visit
            v = self.last_visit(p.id)
            role = f"Guest, {v.company}" if v and v.company else "Guest"
            letters = self.zone_letters(p.id, p.home_site, until=c.valid_to)
        parking = v and PARKING in {x.zone for x in self.rights_of(p.id)} | {self._zone_of(q) for q in self.guest_requests(p.id)} \
            if p.kind == "guest" else False
        return {"guest": p.kind == "guest", "parking": self.visit_plate(v) if parking else None,
                "card_no": c.card_no, "name": self.name(p.id), "type": design["type"], "design": design["name"],
                "band": design["band"], "tint": design["tint"], "label": design["label"], "role": role,
                "site": site["name"], "site_code": site["code"],
                "valid_to": valid.isoformat(), "valid_day": f"{valid.day} {valid.strftime('%b')}", "valid_year": str(valid.year),
                "zones": [] if c.kind == "permit" else self.zone_tiles(letters),
                "permit": c.permit, "band_text": design.get("band_text", "#ffffff"), "label_color": design.get("label_color"),
                "qr": qr_path(self.scan_url(c)),
                "photo": self.photo_url(self.card_photo(c)),
                "logo": self.card_logo(), "logo_scale": self.branding["scale"],
                **self.card_text}

    def card_logo(self) -> str | None:
        """The card version of the logo, embedded so a printed layout never changes afterwards."""
        from .branding import data_url
        if not self.logo:
            return None
        return data_url(self.logo.card_white if self.branding["card_style"] == "white" else self.logo.card)

    def end_expired_cards(self, person_id: int | None = None) -> int:
        """End the cards whose last day has passed, also those that were never handed over: they would otherwise stand in the
        way of a new card. main.py runs it every hour, and an order runs it for that person. The same as
        end_expired_cards() in issued_cards.sql. Returns how many."""
        old = [c for c in self.cards if c.status != "ended" and c.valid_to <= now() and person_id in (None, c.person_id)]
        for c in old:
            c.status, c.end_reason = "ended", "expired"
            self.log("system", "card ended (expired)", c.card_no, category="system", site=self._home(c.person_id))
        return len(old)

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
        return not self.blocked_at(person_id, door["place"]) and any(r.person_id == person_id and r.zone == door["zone"] and r.valid_to > now()
                   and (r.place == "Organisation" or self._under(door["place"], r.place)) for r in self.rights)

    @staticmethod
    def _key_hash(key: str) -> bytes:
        """Hash of a verification key."""
        import hashlib
        return hashlib.sha256(b"sisal-verify:" + key.encode()).digest()

    def add_verify_client(self, name: str, scopes: list[str], by: str, key: str | None = None, sites: list[str] | None = None,
                          holder_id: int | None = None, valid_to: date | None = None) -> tuple[VerifyClient, str]:
        """Register a system that may use the API, for some sites or for all of them. Returns it with its key, which cannot be shown again.
        The caller has checked the rights with check_key_rights()."""
        key = key or "svk_" + secrets.token_urlsafe(32)
        vc = VerifyClient(self.next_id(), name, self._key_hash(key), scopes, by, sites=sites, holder_id=holder_id, valid_to=valid_to)
        self.verify_clients.append(vc)
        if holder_id is None:                         # otherwise the holder did it, and _accept() says so
            self.log(by, "API key added", self._key_text(vc), site=self._one(sites))
        return vc, key

    def verify_client(self, key: str) -> VerifyClient | None:
        """The system that owns this key, or None if it is unknown, revoked or past its last day. An old key works for as long as was
        chosen when it was replaced."""
        self.end_old_access()
        h = self._key_hash(key)
        return next((v for v in self.verify_clients if v.in_use and (secrets.compare_digest(v.key_hash, h)
                     or (v.old_hash is not None and v.old_until > now() and secrets.compare_digest(v.old_hash, h)))), None)

    def verify_active(self, client: VerifyClient, qr: str | None, credential: str | None) -> bool:
        """The answer for POST /api/verify/v1/active: is the card active, yes or no. An unknown card is no."""
        return self.verify_card(client, qr, credential, None)["active"]

    def verify_card(self, client: VerifyClient, qr: str | None, credential: str | None, door_id: int | None) -> dict:
        """The answer for POST /api/verify/v1/card. Give qr or credential, and optionally a door.

        Raises LookupError for an unknown door only: an unknown card is an ordinary 'not active' answer.
        """
        c = next((c for c in self.cards if (qr and c.qr_ref == qr.upper()) or (credential and c.credential_ref == credential.lower())), None)
        result = self.card_result(c)
        if result == "ok" and self.shut_out(c.person_id, client.sites):
            result = "blocked"
        ok = result == "ok"
        self.scans.append({"card_id": c.id if c else None, "active": ok, "at": now(), "client": client.who[4:]})
        out = {"active": ok, "card_no": c.card_no if c else None, "checked_at": now().isoformat()}
        if "reason" in client.scopes:
            out["result"] = result
        if c and ok and c.kind == "permit":
            out |= {"kind": "permit", "valid_to": c.valid_to.isoformat(), "permit": {"owner": c.permit["owner"], "levels": c.permit["levels"]}}
        elif c and ok:
            site = self._one(client.sites) or self._home(c.person_id)      # a system at one site needs the zones there
            out |= {"kind": "id", "valid_to": c.valid_to.isoformat(), "site": site,
                    "zones": self.zone_tiles(self.zone_letters(c.person_id, site, 0))}
        if door_id is not None:
            door = next((d for d in self.doors if d["id"] == door_id and (client.sites is None or self.site_of(d["place"]) in client.sites)), None)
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
        blocked = p.blocked or self.shut_out(p.id, admin.scope_sites)
        reason = ("ok" if c.status == "active" and c.valid_to > now() and not blocked else
                  "blocked" if blocked else "expired" if c.valid_to <= now() else c.end_reason or c.status)
        self.scans.append({"card_id": c.id, "active": reason == "ok", "at": now(), "by_staff": admin.person_id})
        self.log(admin.username, "card checked by staff", c.card_no, category="read", site=self._home(c.person_id))
        out = {"card_id": c.id, "active": reason == "ok", "reason": reason, "card_no": c.card_no, "kind": c.kind,
               "person_id": None, "check_out": None}
        if self.in_scope(admin, c.person_id):       # at another site: active or not and why, but not who it is
            out["person_id"] = c.person_id
            v = self.open_or_overdue_visit(c)
            if v and self.policy_for(v.site)["guest_scan"]:
                out["check_out"] = v.id
        return out

    def open_or_overdue_visit(self, c: Card) -> Visit | None:
        """The visit a guest's card was issued for, while the guest has not been checked out. Only for a card that has
        been handed over: before that the guest is still on the way in."""
        v = next((v for v in self.visits if v.id == c.visit_id), None)
        return v if v and v.ended_at is None and self.with_guest(c) else None

    @staticmethod
    def with_guest(c: Card) -> bool:
        """Does the guest still have this card? Also when it has stopped, because it expired or because the host does not know
        the guest: it must be given back."""
        return c.status == "active" or (c.end_reason in ("expired", "cancelled") and c.handed_over_by is not None)

    def scan_ticket(self, code: str, admin: Account) -> Visit:
        """The visit behind a scanned ticket. It only finds the visit: guest_arrived() still decides whether the guest
        gets a card. Off until an admin turns it on (policy guest_scan). db/guest_scan.sql has the same rule."""
        if not self.policy_any(admin, "guest_scan"):
            raise PermissionError("Checking guests in and out by scan is turned off")
        v = next((v for v in self.visits if v.code == code.upper()), None)
        if not v or not self.place_in_scope(admin, v.site):       # the same answer, so other sites' guests stay unknown
            raise LookupError("No visit with this ticket at your site")
        if not self.policy_for(v.site)["guest_scan"]:
            raise PermissionError(f"Checking guests in and out by scan is turned off at {v.site}")
        self.log(admin.username, "guest ticket scanned", f"visit {v.id}", category="read", site=v.site)
        return v

    # ---- pictures for the card (card_photo.sql)
    def stored_photo(self, person_id: int) -> Photo | None:
        """The person's approved picture, used for the next card unless a new one is taken."""
        return next((x for x in self.photos.values() if x.person_id == person_id and x.status == "approved" and not x.replaced_at), None)

    def pending_photo(self, person_id: int) -> Photo | None:
        """A new picture that waits for approval. There is at most one."""
        return next((x for x in self.photos.values() if x.person_id == person_id and x.status == "new"), None)

    def card_photo(self, c: Card) -> Photo | None:
        """The picture on this card. Until the print, a card without a picture of its own follows the person's."""
        if c.photo_id or c.printed or c.status == "ended":
            return self.photos.get(c.photo_id)
        return self.stored_photo(c.person_id) or self.pending_photo(c.person_id)

    def photo_url(self, ph: Photo | None) -> str | None:
        """The picture, decrypted, as a data: URL. None when there is none, or it has been deleted."""
        return photos.data_url(self.keys.get(ph.key_id).decrypt(ph.image_enc, f"person_photo.image_enc:{ph.ref}")) if ph else None

    def _new_photo(self, person_id: int, jpeg: bytes, source: str, taken_by: int | None, status: str = "new") -> Photo:
        """Encrypt and store a finished JPEG."""
        ref = str(uuid.uuid4())
        ph = Photo(self.next_id(), ref, person_id, self.keys.active.encrypt(jpeg, f"person_photo.image_enc:{ref}"), self.keys.active_id,
                   source, taken_by, status)
        self.photos[ph.id] = ph
        return ph

    def add_photo(self, admin: Account, person_id: int, data: bytes, source: str, card_id: int | None = None) -> Photo:
        """Store a picture that the desk took or imported, and said yes to. Someone else must approve it, unless the second
        approver for cards is turned off. The stored picture stays in use until then. card_id puts it on a card that is not
        printed yet; otherwise order_card() does."""
        if person_id not in self.people or not self.in_scope(admin, person_id):
            raise LookupError("No such person")
        if admin.person_id == person_id:
            raise PermissionError("Nobody can handle their own picture")
        if self.people[person_id].kind == "guest":
            raise ValueError("No picture is taken of a guest")
        if source not in ("camera", "import"):
            raise ValueError("Take the picture with the camera, or import it")
        card = self.card(card_id) if card_id else None
        if card and card.person_id != person_id:
            raise LookupError("No such card")
        if card and card.status not in ("ordered", "approved"):
            raise ValueError("The card is already printed. Issue a new card instead")
        jpeg = photos.make_photo(data)
        old = self.pending_photo(person_id)
        ph = self._new_photo(person_id, jpeg, source, admin.person_id)
        if old:                                       # never approved, so nothing needs it
            for c in self.cards:
                if c.photo_id == old.id:
                    c.photo_id = ph.id
            del self.photos[old.id]
        if card:
            card.photo_id = ph.id
        self.log(admin.username, "picture taken" if source == "camera" else "picture imported",
                 f"person {person_id}, picture {ph.id}" + (f", {card.card_no}" if card else ""), site=self._home(person_id))
        if self.may_review_photo(ph, admin):          # only when no second person is needed
            self._approve_photo(ph, admin)
        return ph

    def may_review_photo(self, ph: Photo, admin: Account) -> bool:
        """May this admin approve the picture? Never of themselves, and not the one who took it while cards need a second
        person. A picture on a held card waits for the full admin who releases the card."""
        held = any(c.photo_id == ph.id and c.held and c.status == "ordered" for c in self.cards)
        return (ph.status == "new" and self.in_scope(admin, ph.person_id) and admin.person_id != ph.person_id
                and not (admin.person_id == ph.taken_by and (held or self.needs_second_for_card(ph.person_id)))
                and not (held and self.is_issuer(admin)))

    def _approve_photo(self, ph: Photo, admin: Account) -> None:
        """Make it the person's stored picture. The earlier one is replaced, and deleted later by delete_old_photos()."""
        if old := self.stored_photo(ph.person_id):
            old.replaced_at = now()
        ph.status, ph.approved_by = "approved", admin.person_id
        self.log(admin.username, "picture approved", f"person {ph.person_id}, picture {ph.id}", site=self._home(ph.person_id))

    def _approve_card_photo(self, c: Card, admin: Account) -> None:
        """Whoever approves a card has seen the new picture on it, so it is approved in the same step. If that is the person
        who took the picture, it still waits for someone else, and the card cannot be printed before that."""
        ph = self.card_photo(c)
        if ph and self.may_review_photo(ph, admin):
            self._approve_photo(ph, admin)

    def review_photo(self, photo_id: int, ok: bool, admin: Account) -> None:
        """Approve a new picture, or reject it. A rejected one is deleted at once, and the card needs another."""
        ph = self.photos.get(photo_id)
        if not ph or ph.status != "new" or not self.in_scope(admin, ph.person_id):
            raise LookupError("No such picture to review")
        if not self.may_review_photo(ph, admin):
            raise PermissionError("Someone else must approve the picture")
        if ok:
            self._approve_photo(ph, admin)
            return
        for c in self.cards:
            if c.photo_id == ph.id:
                c.photo_id = None
        del self.photos[ph.id]
        self.log(admin.username, "picture rejected", f"person {ph.person_id}, picture {ph.id}", site=self._home(ph.person_id))

    def photos_to_review(self, admin: Account) -> list[Photo]:
        """New pictures of people this admin may work with, except those that an ordered card brings along for approval."""
        on_order = {ph.id for c in self.cards if c.status == "ordered" and (ph := self.card_photo(c))}
        return [x for x in self.photos.values() if x.status == "new" and x.id not in on_order and self.in_scope(admin, x.person_id)]

    def delete_old_photos(self) -> int:
        """Delete pictures that were replaced, or never approved, more than KEEP_OLD_DAYS ago. main.py runs it every hour. A
        picture on a card that has not ended is kept. Returns how many were deleted."""
        limit = now() - timedelta(days=photos.KEEP_OLD_DAYS)
        used = {c.photo_id for c in self.cards if c.status != "ended"}
        old = [x.id for x in self.photos.values() if x.id not in used and (x.replaced_at or (x.taken_at if x.status == "new" else now())) < limit]
        for i in old:
            del self.photos[i]
        if old:
            self.log("system", "old pictures deleted", f"{len(old)}", category="system")
        return len(old)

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
        if person_id not in self.people or not self.in_scope(admin, person_id):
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
        self.log(admin.username, "directory link added", f"person {person_id}: {kind} {link['key']}", site=self._home(person_id))
        return link

    def remove_directory_link(self, admin: Account, person_id: int, link_id: int) -> None:
        """Remove a link. The log keeps what it was."""
        l = next((l for l in self.directory_links if l["id"] == link_id and l["person_id"] == person_id), None)
        if not l or not self.in_scope(admin, person_id):
            raise LookupError("No such link")
        self.directory_links.remove(l)
        self.log(admin.username, "directory link removed", f"person {person_id}: {l['kind']} {l['key']}", site=self._home(person_id))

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

    def compare_licence(self, admin: Account, person_id: int, code: str) -> str:
        """Compare the code on the back of a Swedish driving licence with the person, when the licence is their ID.
        The code holds only the personnummer or samordningsnummer, usually ten digits (TSFS 2012:60, 7 §).
        Answers 'match', 'other' (another person's number), 'invalid' (not a personnummer) or 'none' (SISAL holds no
        number for this person). It says nothing about whether the licence is genuine or still valid.
        The scanned number is never stored, logged or returned."""
        if person_id not in self.people or not self.in_scope(admin, person_id):
            raise LookupError("No such person")
        p = self.people[person_id]
        if admin.person_id == person_id:
            raise PermissionError("Nobody can check their own ID")
        if not p.pnr_enc:
            return "none"
        try:
            scanned = parse_pnr(code).digits
        except ValueError:
            return "invalid"
        held = self.keys.active.decrypt_str(p.pnr_enc, f"person.pnr_enc:{p.ref}")
        # The last ten digits: the code has no century, and no sign for someone over 100
        same = hmac.compare_digest(scanned[-10:].encode(), held[-10:].encode())
        self.log(admin.username, "driving licence matched the person" if same else "driving licence did not match the person",
                 f"person {person_id}", category="read", result="ok" if same else "failed", site=p.home_site)
        return "match" if same else "other"

    def compare_passport(self, admin: Account, person_id: int, code: str) -> str:
        """Compare the machine-readable lines of a passport with the person, when the passport is their ID. Answers:
          invalid    the lines were not read correctly
          other      another personnummer or birth date than this person's
          expired    this person's, as far as can be told, but the last day has passed
          match      the personnummer in a Swedish passport is this person's
          details    no personnummer to compare; birth date and name agree
          name_only  SISAL holds no personnummer, and so no birth date; the name agrees
          name       nothing else is wrong, but the name does not agree
        It says nothing about whether the passport is genuine. What was scanned is never stored, logged or returned."""
        if person_id not in self.people or not self.in_scope(admin, person_id):
            raise LookupError("No such person")
        if admin.person_id == person_id:
            raise PermissionError("Nobody can check their own ID")
        try:
            doc = passport.parse(code)
        except passport.PassportError:
            return "invalid"
        p = self.people[person_id]
        held = parse_pnr(self.keys.active.decrypt_str(p.pnr_enc, f"person.pnr_enc:{p.ref}")) if p.pnr_enc else None
        try:
            number = parse_pnr(doc.optional).digits if doc.state == "SWE" else None
        except ValueError:
            number = None
        same_name = passport.same_name(self.name(person_id), doc)
        if held and number:
            result = "match" if hmac.compare_digest(number.encode(), held.digits.encode()) else "other"
        elif held and any(a != b for a, b in zip(doc.birth, f"{held.birth_date:%y%m%d}") if a != "<"):
            result = "other"
        elif not same_name:
            result = "name"
        else:
            result = "details" if held and "<" not in doc.birth else "name_only"
        if result != "other" and doc.expires < today():
            result = "expired"
        what, ok = {"match": ("passport matched the person", "ok"), "details": ("passport matched the person", "ok"),
                    "name_only": ("passport matched the person's name", "ok"), "name": ("passport had another name than the person", "failed"),
                    "other": ("passport did not match the person", "failed"), "expired": ("passport had expired", "failed")}[result]
        self.log(admin.username, what, f"person {person_id}", category="read", result=ok, site=p.home_site)
        return result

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
        self.log(admin.username, "identity details shown", f"person {person_id}", category="read", site=self._home(person_id))
        return {
            "photo": self.photo_url(self.stored_photo(person_id)),
            "photo_status": "new" if self.pending_photo(person_id) else "approved" if self.stored_photo(person_id) else None,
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
        if p.kind == "guest":                    # no photo: the card says GUEST, and the ID is checked at hand-over
            if self.guest_requests(p.id):        # the zones are printed, so they must be decided first
                out.append("The guest's access must be approved first")
            if self.host_denied(p.id):
                out.append("The person visited does not know this guest")
        elif not (ph := self.card_photo(c)):
            out.append("There is no picture of the person. Take or import one")
        elif ph.status != "approved":
            out.append("The new picture must be approved by someone else than the one who took it")
        if c.valid_to <= now():
            out.append("The card is no longer valid")
        return out

    def approve_card(self, card_id: int, admin: Account, photo_id: int | None = None) -> Card:
        """Approve an ordered card. The second-approver setting decides if it must be someone else; a held card always
        needs a full admin who did not order it. photo_id is the picture the approver was shown. It must be given when the
        picture is new, so that a picture that was changed in the meantime is never approved unseen."""
        c = self.card(card_id)
        if c.status != "ordered":
            raise LookupError("Only an ordered card can be approved")
        if admin.person_id == c.person_id:
            raise PermissionError("Nobody can handle their own card")
        if admin.person_id == c.ordered_by and self.needs_second_for_card(c.person_id):
            raise PermissionError("The person who ordered the card, or gets it, cannot approve it")
        if not self.in_scope(admin, c.person_id):
            raise PermissionError("The person is not at your site")
        if self.people[c.person_id].kind == "guest" and not self.open_visit(c.person_id):
            raise PermissionError("The visit has ended")
        ph = self.card_photo(c)
        if ph and ph.status == "new" and ph.id != photo_id:
            raise PermissionError("The card has a new picture. Look at it before you approve")
        if c.held:
            if self.is_issuer(admin) or admin.person_id == c.ordered_by:
                raise PermissionError("This card is held: an admin other than the one who held it must approve it")
            c.held = False
            self.log(admin.username, "held card released", c.card_no, site=self._home(c.person_id))
        c.status, c.approved_by = "approved", admin.person_id
        self.log(admin.username, "card approved", c.card_no, site=self._home(c.person_id))
        self._approve_card_photo(c, admin)
        for q in self.guest_requests(c.person_id):    # a guest's card and access are approved in one step
            if admin.person_id != q.requested_by and self.may_decide(admin, q):
                self.decide(q.id, True, admin)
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

    def permit_owner_in_scope(self, admin: Account, owner: str) -> bool:
        """May the admin set the levels of this owner? A site's own admins may; a company belongs to every site."""
        return self.everywhere(admin) or (owner.startswith("site:") and self.place_in_scope(admin, owner[5:]))

    def set_permit_levels(self, admin: Account, owner: str, levels: list[dict]) -> dict:
        """Replace the levels of one owner. Cards that are already issued keep what is printed on them."""
        import re as _re
        self.permit_owner_name(owner)
        if not self.permit_owner_in_scope(admin, owner):
            raise LookupError("No such site or company")
        clean, seen = [], set()
        for l in levels:
            code, name = (l.get("code") or "").strip().upper(), (l.get("name") or "").strip()
            if not _re.fullmatch(r"[A-Z0-9ÅÄÖ]{1,3}", code):
                raise ValueError(f"Level code {code or '(empty)'}: 1 to 3 letters or digits")
            if not 2 <= len(name) <= 40:
                raise ValueError(f"Level {code}: name 2 to 40 characters")
            vehicle = l.get("vehicle") or ""
            if vehicle and vehicle not in VEHICLES:
                raise ValueError(f"Level {code}: no such vehicle symbol")
            if code in seen:
                raise ValueError(f"Level code {code} is used twice")
            seen.add(code)
            clean.append({"code": code, "name": name, "description": (l.get("description") or "").strip()[:200], "vehicle": vehicle})
        if len(clean) > 12:
            raise ValueError("At most 12 levels")
        self.permit_schemes[owner] = {"levels": clean, "example": False}
        self.log(admin.username, "driver permit levels changed", f"{self.permit_owner_name(owner)}: {', '.join(x['code'] for x in clean) or 'none'}",
                 site=owner[5:] if owner.startswith("site:") else None)
        return self.permit_schemes[owner]

    def permit_options(self, person_id: int) -> list[dict]:
        """Who can give this person a driver permit: their home site, their partner company, the own company.
        Each level says whether the person is cleared for it."""
        p = self.people[person_id]
        if p.kind == "guest":
            return []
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
                      valid_to: datetime | None = None, note: str = "", sites: list[str] | None = None) -> dict:
        """source: 'admin:<username>' or 'api:<system name>'. Every change is logged with its source. sites: the ones that the
        source works for. The person must belong to one of them, and so must the levels unless they are a company's.

        A driver permit never outlasts a clearance for a level on it, see _follow_clearance(). permits_ended in the answer
        is how many stopped now."""
        if person_id not in self.people or (sites is not None and self._home(person_id) not in sites):
            raise LookupError("No such person")
        if sites is not None and owner.startswith("site:") and owner[5:] not in sites:
            raise LookupError("No such site or company")
        levels = self.permit_schemes.get(owner, {}).get("levels", [])
        if not any(l["code"] == code for l in levels):
            raise ValueError(f"{self.permit_owner_name(owner)} has no level {code}")
        changed = cleared
        for c in self.permit_clearances:
            if c["person_id"] == person_id and c["owner"] == owner and c["code"] == code and c["revoked_at"] is None:
                c["revoked_at"], c["revoked_by"], changed = now(), source, True
        if cleared:
            self.permit_clearances.append({"id": self.next_id(), "person_id": person_id, "owner": owner, "code": code, "source": source,
                                           "at": now(), "valid_to": valid_to, "note": note[:200], "revoked_at": None, "revoked_by": None})
        self.log(source, "driver permit clearance " + ("given" if cleared else "removed"),
                 f"person {person_id}: {self.permit_owner_name(owner)} {code}" + (f", to {valid_to.date()}" if valid_to else ""), site=self._home(person_id))
        ended = self._follow_clearance(person_id, owner, code) if changed else 0
        return {"cleared": cleared, "clearance": self.clearance(person_id, owner, code), "permits_ended": ended}

    def _follow_clearance(self, person_id: int, owner: str, code: str) -> int:
        """The clearance for a level has changed. Without a valid one, every permit with that level ends at once, also when an
        admin issued it without a clearance: somebody has now said that the person may not drive. The whole permit ends, since
        the level is printed on it. An earlier end date shortens the permits, and a later one never extends them. The same as
        follow_clearance() in driver_permit.sql. Returns how many ended."""
        x, n = self.clearance(person_id, owner, code), 0
        for c in self.cards:
            if c.person_id != person_id or c.kind != "permit" or c.status == "ended" or c.permit["owner"] != owner \
                    or code not in [l["code"] for l in c.permit["levels"]]:
                continue
            if not x:
                c.status, c.end_reason, n = "ended", "clearance", n + 1
                self.log("system", "card ended (clearance)", f"{c.card_no}: no longer cleared for {code}", site=self._home(person_id))
            elif x["valid_to"]:
                c.valid_to = min(c.valid_to, datetime.fromisoformat(x["valid_to"]))
        return n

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
        self.end_expired_cards(person_id)
        if any(c.person_id == person_id and c.kind == "permit" and c.permit["owner"] == owner
               and c.status in ("ordered", "approved", "produced") for c in self.cards):
            raise ValueError("A driver permit from there is already on its way")
        valid = now() + timedelta(days=365 * years)
        if self.card_until(person_id):                       # never longer than the ID card
            valid = min(valid, self.card_until(person_id))
        else:
            raise ValueError("The person needs an ID card first")
        cleared = [self.clearance(person_id, owner, l["code"]) for l in chosen]     # nor than a clearance that has an end date
        valid = min([valid, *(datetime.fromisoformat(x["valid_to"]) for x in cleared if x and x["valid_to"])])
        c = Card(self.next_id(), self.new_card_no(), person_id, "Driver permit", "ordered", valid, ordered_by=admin.person_id,
                 kind="permit", permit={"owner": owner, "owner_name": self.permit_owner_name(owner),
                                        "levels": [{"code": l["code"], "name": l["name"], "vehicle": l["vehicle"]} for l in chosen]})
        self.cards.append(c)
        self.log(admin.username, "driver permit ordered", f"{c.card_no}: {', '.join(l['code'] for l in chosen)} ({c.permit['owner_name']})", site=self._home(c.person_id))
        if not self.policy_for(p.home_site)["second_approver_cards"]:
            c.status, c.approved_by = "approved", admin.person_id
        return c

    def smtp_for(self, site: str | None) -> dict:
        """The e-mail settings that apply: the site's own, else the default. None gives the default."""
        return self.site_smtp.get(site, self.smtp) if site else self.smtp

    def _known_site(self, site: str | None) -> None:
        """Raises LookupError for a name that is not a site. None, the default, is fine."""
        if site is not None and site not in [l["name"] for l in self.locations if l.get("code")]:
            raise LookupError("No such site")

    def set_smtp(self, admin: Account, values: dict, site: str | None = None) -> None:
        """Save the default e-mail server, or a server of its own for a site. A new password replaces the old one; an
        empty one keeps it; clear_password removes it. A site never borrows the default server's password."""
        self._known_site(site)
        self._own_smtp(admin, site)
        cfg = dict(self.smtp if site is None else self.site_smtp.get(site) or {**self.smtp, "username": None, "password_enc": None})
        if values.get("host") != cfg["host"]:         # another server must never be sent the old one's password
            cfg["password_enc"] = None
        for k in ("host", "port", "security", "username", "from_addr", "from_name"):
            if k in values:
                cfg[k] = values[k]
        if values.get("clear_password"):
            cfg["password_enc"] = None
        elif values.get("password"):
            cfg["password_enc"] = self.keys.active.encrypt(values["password"], self._smtp_place(site))
        if site is None:
            self.smtp = cfg
        else:
            if not cfg["host"]:
                raise ValueError("Give the server, or let the site use the default")
            self.site_smtp[site] = cfg
        self.log(admin.username, "e-mail settings changed", f"{site or 'default'}: {cfg['host']}:{cfg['port']} {cfg['security']}", site=site)

    def use_default_smtp(self, admin: Account, site: str) -> None:
        """The site goes back to the default server. Its own settings and password are deleted."""
        self._known_site(site)
        self._own_smtp(admin, site)
        if self.site_smtp.pop(site, None):
            self.log(admin.username, "e-mail settings changed", f"{site}: uses the default", site=site)

    @staticmethod
    def _smtp_place(site: str | None) -> str:
        """Where the password is stored, which is part of its encryption."""
        return f"smtp.password:{site}" if site else "smtp.password"

    def smtp_password(self, site: str | None = None) -> str | None:
        """The password for smtp_for(site), decrypted, or None. Only for connecting; never send it to a browser."""
        e = self.smtp_for(site).get("password_enc")
        return self.keys.active.decrypt_str(e, self._smtp_place(site if site in self.site_smtp else None)) if e else None

    def _own_smtp(self, admin: Account, site: str | None) -> None:
        """Raises LookupError for the server of another site, and for the default when the admin works at some sites only."""
        if not (self.everywhere(admin) if site is None else self.place_in_scope(admin, site)):
            raise LookupError("No such site")

    def log_mail(self, kind: str, status: str, error: str | None = None, site: str | None = None, own: bool | None = None) -> None:
        """One line on the page Sent e-mail. own: through the site's own server, when it is not the one that applies. error is one of SISAL's own texts, never the server's, because servers
        repeat the address in their answers. The latest 1,000 are kept."""
        self.mail_log.append({"id": self.next_id(), "at": now(), "kind": kind, "status": status, "error": error, "site": site,
                              "server": "own" if (site in self.site_smtp if own is None else own) else "default"})
        del self.mail_log[:-1000]

    def close_security_report(self, admin: Account, report_id: int, outcome: str) -> dict:
        """Close a report with what was done. Not by the person who raised it."""
        rep = next((x for x in self.security_reports if x["id"] == report_id and self.in_scope(admin, x["person_id"])), None)
        if not rep or rep["status"] != "open":
            raise LookupError("No open report")
        if admin.username == rep["by"]:
            raise PermissionError("The person who raised the report cannot close it")
        if len(outcome.strip()) < 10:
            raise ValueError("Write what was done (at least 10 characters)")
        rep |= {"status": "closed", "closed_by": admin.username, "closed_at": now(), "outcome": outcome.strip()}
        self.log(admin.username, "security report closed", f"report {report_id}", site=self._home(rep["person_id"]))
        return rep

    def print_card(self, card_id: int, admin: Account) -> dict:
        """Record a print and return the layout. The first print freezes the layout, so a reprint is identical."""
        c = self.card(card_id)
        blockers = self.print_blockers(c, admin)
        if blockers:
            raise PermissionError(blockers[0])
        if c.printed is None:
            c.photo_id = self.card_photo(c).id if self.card_photo(c) else None      # guests have none
            c.printed = {k: v for k, v in self.card_layout(c).items() if k != "photo"}   # freeze exactly what goes on the plastic
        c.status, c.produced_by = "produced", c.produced_by or admin.person_id
        c.print_count += 1
        self.log(admin.username, "card printed" if c.print_count == 1 else f"card reprinted ({c.print_count})", c.card_no, site=self._home(c.person_id))
        return self.card_layout(c)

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
        if c.valid_to <= now():
            raise PermissionError("The card is no longer valid")
        if self.host_denied(c.person_id):
            raise PermissionError("The person visited does not know this guest")
        if missing := self.consent_missing(c):
            raise PermissionError(missing)
        agreement = self.org_agreement(self.org_of(c.person_id))
        c.org_agreement = agreement["id"] if agreement else None
        for o in self.cards:                          # an older card of the same kind stops
            if o.person_id == c.person_id and o.status == "active" and o.id != c.id and o.kind == c.kind \
                    and (c.kind == "id" or o.permit["owner"] == c.permit["owner"]):
                o.status, o.end_reason = "ended", "replaced"
        c.status, c.handed_over_by, c.id_check = "active", admin.person_id, id_check
        self.log(admin.username, "card handed over", f"{c.card_no}, {id_check}", site=self._home(c.person_id))
        self._card_received(c.person_id)
        return c

    # ---- consent from the holder, saved with the card (card_consent.sql)
    def consent_text(self, c: Card, lang: str) -> dict:
        """The text for this card's holder, with the company and where to turn. Never the holder's name."""
        guest = self.people[c.person_id].kind == "guest"
        v = self.last_visit(c.person_id) if guest else None
        t, need = consent.text(lang, self.card_text.get("company") or "SISAL", self._contact(), guest, v.keep_days if v else None), self.consent_required(c)
        for k in ("gdpr", "ssl"):
            covered = k == "gdpr" and self.org_agreement(self.org_of(c.person_id))
            t[k]["note"] = consent.NOTE[lang]["needed" if need[k] else "covered" if covered else "optional"]
        return t

    def consent_required(self, c: Card) -> dict[str, bool]:
        """Which parts the holder must tick before the card is handed over. The rest are shown, but optional.

        Admins choose for each part (consent_gdpr and consent_ssl). The part about personal data is also optional for as long
        as the holder's organisation has an agreement in force (orgterms.py)."""
        return {"gdpr": self.policy["consent_gdpr"] and not self.org_agreement(self.org_of(c.person_id)), "ssl": self.policy["consent_ssl"]}

    def note_consent_shown(self, c: Card) -> None:
        """The holder has been shown the text, or it has been e-mailed to them. Only the first time counts."""
        c.consent_shown = c.consent_shown or now()

    def consent_state(self, c: Card) -> dict:
        """The latest answer. status: 'none' (not answered), 'given' (both parts), 'unticked' (shown, but a part that was
        optional was left without a tick, which is never a yes), 'partly', 'declined' or 'withdrawn'."""
        a = c.consents[-1] if c.consents else None
        if not a:
            return {"status": "none", "gdpr": False, "ssl": False, "at": None, "how": None, "witness": None, "version": None, "lang": None}
        status = "withdrawn" if a["withdrawn"] else "given" if a["gdpr"] and a["ssl"] else \
            "unticked" if all(a[k] or k in a["unticked"] for k in ("gdpr", "ssl")) else "partly" if a["gdpr"] or a["ssl"] else "declined"
        return {"status": status, **{k: a[k] for k in ("gdpr", "ssl", "how", "witness", "version", "lang")}, "at": a["at"].isoformat()}

    def consent_missing(self, c: Card) -> str | None:
        """Why the card cannot be handed over, or None. The parts that are optional are
        only said to be missing when the holder has not been shown the text at all."""
        s, need = self.consent_state(c), self.consent_required(c)
        parts = [name for key, name in (("gdpr", "personal data (GDPR)"), ("ssl", "security vetting (säkerhetsskyddslagen)"))
                 if need[key] and not s[key]]
        if parts:
            return f"The holder has not consented to: {' and '.join(parts)}"
        return None if c.consents or c.consent_shown else "The holder has not been shown the text about personal data and security vetting"

    def answer_consent(self, c: Card, gdpr: bool, ssl: bool, lang: str, how: str, witness: Account | None = None,
                       sent: dict | None = None, link: dict | None = None, by_other: str | None = None, read: bool = False) -> dict:
        """Save the holder's answer with the card: the time, each part, and the exact text they saw.

        how is 'link' (from an e-mail or QR code), 'reply' (to an e-mail), 'signed_in' (My SISAL) or 'desk' (on the
        desk's screen, with the admin there as witness). sent is the mail that a reply answers, with its version and texts.
        link is the link that was used, and by_other a sign that somebody else than the holder may have used it, see
        link_doubt(). A later answer is added after the earlier ones. Two noes after a yes is a withdrawal. It does not end
        a card in use: that is for an admin to decide, who sees it on the security dashboard.

        An optional part without a tick is saved as no, and listed in "unticked", so that it is neither taken for a yes nor for
        a refusal. read is for the button "I have read this" with no tick at all: it is not a refusal either, it is only for a
        text where every part is optional, and it cannot replace an earlier yes or no."""
        if c.status == "ended":
            raise ValueError("The card has ended")
        if witness and witness.person_id == c.person_id:
            raise PermissionError("Nobody can handle their own card")
        if witness and not self.in_scope(witness, c.person_id):
            raise PermissionError("The person is not at your site")
        before = self.consent_state(c)
        need = self.consent_required(c)
        if read and (gdpr or ssl or any(need.values()) or before["status"] not in ("none", "unticked") or before["ssl"] or before["gdpr"]):
            raise ValueError("Say yes or no to the consent")
        said_no = not (gdpr or ssl or read)
        unticked = [k for k, yes in (("gdpr", gdpr), ("ssl", ssl)) if not (yes or said_no or need[k] or before[k])]
        version, shown = (sent["version"], sent["text"][lang]) if sent else (consent.VERSION, self.consent_text(c, lang))
        withdrawn = said_no and (before["gdpr"] or before["ssl"] or before["status"] == "withdrawn")
        c.consents.append({"at": now(), "gdpr": gdpr, "ssl": ssl, "unticked": unticked, "withdrawn": withdrawn, "lang": lang, "version": version,
                           "text": shown, "how": how, "witness": witness.username if witness else None, "by_other": by_other})
        for x in c.reply_refs:                        # an old mail cannot turn this answer into a yes
            x["used"] = True
        state = self.consent_state(c)
        self.log(witness.username if witness else "holder", f"consent {state['status']}", f"{c.card_no}, {how}, text {version}" + self._link_made(link), site=self._home(c.person_id))
        return state

    def new_consent_link(self, c: Card, by: Account | None = None, ip: str | None = None, sent_as: str = "e-mail") -> str:
        """An address to the consent page for this card. It works until the card ends, so the holder can also withdraw there.
        The secret is after the #, which browsers never send, so it stays out of server logs. Only its hash is kept.

        by and ip are the admin who asked for it, and their address. They are kept with the link, because that admin could
        open it and answer in the holder's place. Nothing for a link that SISAL sends by itself."""
        if c.status == "ended":
            raise ValueError("The card has ended")
        secret = secrets.token_urlsafe(24)
        c.consent_links.append({"hash": hashlib.sha256(secret.encode()).digest(), "by": by.username if by else None, "ip": ip,
                                "sent_as": sent_as, "noted": set()})
        del c.consent_links[:-10]                     # the ten latest work
        return f"{self.scan_base}/consent#{secret}"

    def card_by_consent_link(self, secret: str) -> tuple[Card, dict]:
        """The card a consent link belongs to, and the link. Raises LookupError for a wrong one, and when the card has ended."""
        h = hashlib.sha256(secret.encode()).digest()
        found = next(((c, x) for c in self.cards if c.status != "ended" and c.valid_to > now() for x in c.consent_links if x["hash"] == h), None)
        if not found:
            raise LookupError("The link does not work, or the card has ended")
        return found

    @staticmethod
    def _link_made(link: dict | None) -> str:
        """For the log: who made a link."""
        return f", {link['sent_as']} from {link['by']}" if link and link["by"] else ""

    def link_doubt(self, c: Card, link: dict, ip: str | None, signed_in: Account | None) -> str | None:
        """Is somebody else than the holder using this link? 'signed_in': the browser is signed in as another person.
        'address': it comes from the same network address as the admin who made the link. That is a sign and no proof, since
        the holder can be on the same network. Written to the log the first time for each link.

        An admin who uses another network is not seen. The strongest answer is still the one given at the desk."""
        doubt = "signed_in" if signed_in and signed_in.person_id != c.person_id else "address" if link["by"] and ip and link["ip"] == ip else None
        if doubt and doubt not in link["noted"]:
            link["noted"].add(doubt)
            self.log(signed_in.username if doubt == "signed_in" else "unknown",
                     "consent link opened by someone else" if doubt == "signed_in" else "consent link opened from the admin's address",
                     c.card_no + self._link_made(link), category="read", site=self._home(c.person_id))
        return doubt

    # ---- consent by replying to an e-mail (consent_reply.sql). What a reply means is decided in replies.py
    def set_reply_mail(self, admin: Account, values: dict) -> None:
        """Save the address and the mailbox, which every site shares. An empty password keeps the old one, unless the server or
        the user changes."""
        if not self.everywhere(admin):
            raise PermissionError("Only an admin of every site can change this")
        cfg = dict(self.reply_mail)
        if any(values[k] != cfg[k] for k in ("host", "username")):
            cfg["password_enc"] = None
        cfg |= {k: values[k] for k in ("enabled", "address", "host", "port", "security", "username", "valid_days")}
        if values.get("password"):
            cfg["password_enc"] = self.keys.active.encrypt(values["password"], "consent_reply_mail.password")
        if cfg["enabled"]:
            if not all(cfg[k] for k in ("address", "host", "username", "password_enc")):
                raise ValueError("Give the address, the server, the user name and the password first")
            if not self.smtp["host"] and not self.site_smtp:
                raise ValueError("Set up the server that sends e-mail first")
        self.reply_mail = cfg
        self.log(admin.username, "consent by e-mail reply changed", f"{'on' if cfg['enabled'] else 'off'}, {cfg['host']}:{cfg['port']} {cfg['security']}, {cfg['valid_days']} days")

    def reply_ready(self) -> bool:
        """Is consent by reply turned on?"""
        return bool(self.reply_mail["enabled"])

    def reply_password(self) -> str | None:
        """The password for the mailbox, decrypted, or None. Never send it to a browser."""
        e = self.reply_mail["password_enc"]
        return self.keys.active.decrypt_str(e, "consent_reply_mail.password") if e else None

    def _reply_sender(self, address: str) -> bytes:
        """A keyed hash of an address: enough to see that a reply comes from it, without keeping the address."""
        return self.keys.active.blind_index(address.strip().lower(), "consent_reply_ref.sender")

    def new_reply_ref(self, c: Card, to: str) -> str:
        """A reference for the subject of a consent mail: 100 random bits, tied to this card and address. Only its hash is
        kept, with the texts of the mail, so that the answer is saved with what the person was sent."""
        ref = "".join(secrets.choice(self._ALPHABET) for _ in range(20))
        c.reply_refs.append({"hash": hashlib.sha256(ref.encode()).digest(), "sender": self._reply_sender(to), "sent_at": now(), "used": False, "unclear": 0, "other_sender": 0,
                             "yes_until": now() + timedelta(days=self.reply_mail["valid_days"]), "version": consent.VERSION,
                             "text": {lang: self.consent_text(c, lang) for lang in consent.LANGS}})
        del c.reply_refs[:-10]                        # the ten latest work
        return ref

    def find_reply_ref(self, ref: str, sender: str) -> tuple[Card, dict] | None:
        """The card and the mail a reply belongs to. None for a wrong reference, another sender, or a card that has ended."""
        h, s = hashlib.sha256(ref.upper().encode()).digest(), self._reply_sender(sender)
        return next(((c, x) for c in self.cards if c.status != "ended" and c.valid_to > now()
                     for x in c.reply_refs if x["hash"] == h and x["sender"] == s), None)

    def reply_from_other(self, ref: str) -> tuple[Card, dict] | None:
        """When find_reply_ref() found nothing: the card and the mail, if only the sender is wrong."""
        h = hashlib.sha256(ref.upper().encode()).digest()
        return next(((c, x) for c in self.cards if c.status != "ended" and c.valid_to > now() for x in c.reply_refs if x["hash"] == h), None)

    def note_other_sender(self, c: Card, ref: dict) -> None:
        """Note that a reply with the right reference came from another address, for the desk to see. It never counts. The
        holder may have several addresses, or someone else may have got hold of the mail. The address is not saved."""
        ref["other_sender"] += 1
        self.log("system", "consent reply not counted", f"{c.card_no}: from another address than the mail was sent to", result="failed", site=self._home(c.person_id))

    def answer_by_reply(self, c: Card, ref: dict, lang: str, gdpr: bool, ssl: bool) -> bool | None:
        """Save a clear reply. True = saved, False = that no was already saved, None = a yes that does not count, because
        the mail is too old or the card has had an answer since."""
        if gdpr or ssl:
            if ref["used"] or ref["yes_until"] <= now():
                return None
        elif self.consent_state(c)["status"] in ("declined", "withdrawn"):
            return False
        self.answer_consent(c, gdpr, ssl, lang, "reply", sent=ref)
        return True

    def unclear_reply(self, c: Card, ref: dict) -> int:
        """Note that a reply could not be counted, for the desk to see. Returns how many there have been to this mail."""
        ref["unclear"] += 1
        self.log("system", "consent reply not counted", f"{c.card_no}: unclear, too old or already answered", result="failed", site=self._home(c.person_id))
        return ref["unclear"]

    def reply_wait(self, c: Card) -> dict | None:
        """The latest consent mail that can still be answered with a yes: when it was sent, until when, and how many replies
        were unclear or came from another address."""
        x = next((x for x in reversed(c.reply_refs) if not x["used"] and x["yes_until"] > now()), None) if self.reply_ready() else None
        return {"sent_at": x["sent_at"].isoformat(), "until": x["yes_until"].isoformat(), "unclear": x["unclear"], "other_sender": x["other_sender"]} if x else None

    def delete_old_reply_refs(self) -> None:
        """Forget the references, and with them the hashed addresses, of cards that have ended. main.py runs it every hour."""
        for c in self.cards:
            if c.status == "ended" or c.valid_to <= now():
                c.reply_refs.clear()

    def _contact(self) -> str:
        """Where to write or call about personal data: the address and phone number on the back of the card."""
        return ", ".join(x for x in (self.card_text.get("return_to"), self.card_text.get("lost_phone")) if x)

    # ---- the notice to everyone with a sign-in: logging (NIS2), personal data and security vetting
    def notice(self, acc: Account) -> dict:
        """The notice in both languages, and when this account last confirmed it. due is true until the present version is
        confirmed. The number of months is a part of the version, so a new time means a new confirmation."""
        months = self.policy.get("log_retention_months")
        version = f"{consent.VERSION}/{months or '-'}"
        last = acc.notices[-1] if acc.notices else None
        return {"version": version, "due": not last or last["version"] != version, "read_at": last["at"].isoformat() if last else None,
                "text": {lang: consent.notice(lang, self.card_text.get("company") or "SISAL", self._contact(), months) for lang in consent.LANGS}}

    def read_notice(self, acc: Account, version: str, lang: str) -> None:
        """The account's holder has read the notice. Saves the time and the exact text. The pages ask for it before anything
        else, but no rule depends on it: the logging goes on whether or not someone confirms."""
        n = self.notice(acc)
        if version != n["version"]:
            raise ValueError("The text has changed. Read it again")
        acc.notices.append({"at": now(), "version": version, "lang": lang, "text": n["text"][lang]})
        self.log(acc.username, "notice read", version)

    def agreements(self, acc: Account) -> dict:
        """What this person has confirmed and consented to, newest first, with dates and the text they saw. Their own only."""
        own = lambda x: {**{k: x[k] for k in ("gdpr", "ssl", "unticked", "withdrawn", "how", "version", "lang", "text")}, "at": x["at"].isoformat()}
        return {"notices": [{"at": n["at"].isoformat(), "version": n["version"], "lang": n["lang"], "text": n["text"]} for n in reversed(acc.notices)],
                "cards": [{"card_no": c.card_no, "design": c.design, "status": c.status, "answers": [own(x) for x in reversed(c.consents)]}
                          for c in reversed(self.cards_of(acc.person_id)) if c.consents or c.status != "ended"],
                "organisation": self._own_org(acc.person_id)}

    def _own_org(self, person_id: int) -> dict | None:
        """The agreement of the person's organisation, with its text when there is one."""
        cover, a = self.org_cover(person_id), self.org_agreement(self.org_of(person_id))
        return {**cover, "text": a["text"] if a else None} if cover else None

    # ---- the issuer role (guard or helpdesk): cards and everyday access, nothing else
    def is_issuer(self, acc: Account) -> bool:
        """Is this an admin with the narrower issuer role?"""
        return acc.kind == "admin" and acc.admin_role == "issuer"

    def grantable_zones(self, acc: Account, place: str | None = None) -> list[str]:
        """The zones this admin may give access to at a place. Without a place: at any of their sites."""
        if place is None:
            names = {z for s in self.site_names(acc) for z in self.grantable_zones(acc, s)}
            return [z["name"] for z in self.zone_list if z["name"] in names]
        return self.issuer_zones_at(self.site_of(place)) if self.is_issuer(acc) else self.zones_at(place)

    def grantable_places(self, acc: Account) -> list[str]:
        """The places this admin may give access to."""
        return [l["name"] for l in self.place_tree() if self.place_in_scope(acc, l["name"])
                and (not self.is_issuer(acc) or l["name"] != ROOT)]

    def may_decide(self, acc: Account, r: Request) -> bool:
        """May this admin decide on the request? The place decides whose it is, not where the person comes from. Does not
        check if it is their own; decide() does."""
        return self.place_in_scope(acc, r.place) and (not self.is_issuer(acc) or self._zone_of(r) in self.issuer_zones_at(self.site_of(r.place)))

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
        """The latest end of a card the person has, or has on its way. None when no such card is valid any more."""
        ends = [c.valid_to for c in self.cards if c.person_id == person_id and c.kind == "id"
                and c.status in ("ordered", "approved", "produced", "active") and c.valid_to > now()]
        return max(ends) if ends else None

    def order_card(self, person_id: int, admin: Account, reason: str, design: str | None = None, days: int | None = None,
                   note: str | None = None, report_security: bool = False, hold: bool = False, photo_id: int | None = None) -> Card:
        """Issue a first card, or reissue one. A lost or stolen card stops at once;
        a renewed or damaged one keeps working until the new card is handed over.
        photo_id is a new picture from add_photo(). Without it the card gets the stored picture."""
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
        visit = self.open_visit(person_id)
        if p.kind == "guest":
            if not visit:
                raise ValueError("The visit has ended. Register the guest again")
            if (design or "Temporary") != "Temporary":
                raise ValueError("A guest gets a temporary card")
            design, days = "Temporary", 1            # the card ends with the visit, see below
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
        if p.org_id and self.orgs[p.org_id].agreement_ends <= now():
            raise ValueError("The partner agreement has ended. The card would not be valid")
        self.end_expired_cards(person_id)
        if any(c.person_id == person_id and c.kind == "id" and c.status in ("ordered", "approved", "produced") for c in self.cards):
            raise ValueError("A card is already on its way for this person")
        photo = None
        if p.kind != "guest":
            photo = self.photos.get(photo_id) if photo_id else self.stored_photo(person_id)
            if not photo and not photo_id:
                raise ValueError("There is no picture of the person. Take or import one first")
            if not photo or photo.person_id != person_id or photo not in (self.stored_photo(person_id), self.pending_photo(person_id)):
                raise ValueError("That picture can no longer be used. Take a new one")     # nothing has happened to the old card yet
        if reason in ("lost", "stolen"):
            for o in self.cards:
                if o.person_id == person_id and o.kind == "id" and o.status == "active":
                    o.status, o.end_reason = "ended", reason
                    self.log(admin.username, f"card ended ({reason})", o.card_no, site=self._home(o.person_id))
        if visit:
            valid = visit.ends
        elif d.get("max_days"):
            valid = now() + timedelta(days=days)
        else:
            valid = now() + (timedelta(days=365 * d["valid_years"]) if d["valid_years"] else timedelta(days=1))
        if p.org_id and self.orgs[p.org_id].agreement_ends < valid:     # never beyond the partner agreement
            valid = self.orgs[p.org_id].agreement_ends
        c = Card(self.next_id(), self.new_card_no(), person_id, design, "ordered", valid, ordered_by=admin.person_id,
                 note=note, held=hold, visit_id=visit.id if visit else None, photo_id=photo.id if photo else None)
        self.cards.append(c)
        self.log(admin.username, "card ordered" if reason == "new" else f"card reissued ({reason})", c.card_no, site=self._home(c.person_id))
        if hold:
            self.log(admin.username, "card held until an admin approves", c.card_no, site=self._home(c.person_id))
        if report_security:
            rep = {"id": self.next_id(), "card_id": c.id, "card_no": c.card_no, "person_id": person_id, "by": admin.username,
                   "site": p.home_site, "note": note, "held": hold, "at": now(), "status": "open",
                   "closed_by": None, "closed_at": None, "outcome": None}
            self.security_reports.append(rep)
            self.log(admin.username, "security report raised", f"{c.card_no}, report {rep['id']}", site=self._home(c.person_id))
        if not self.needs_second_for_card(person_id) and not hold:
            c.status, c.approved_by = "approved", admin.person_id
            self.log(admin.username, "card approved", f"{c.card_no}, no second approver (policy)", site=self._home(c.person_id))
            self._approve_card_photo(c, admin)
        return c

    def give_access(self, person_id: int, zone: str, place: str, days: int, admin: Account) -> dict:
        """Give access directly from the desk. For an issuer it ends with the card at the latest and, when the
        second-approver setting is on, becomes a request. Returns status 'given' or 'pending', and the number of
        days."""
        if person_id not in self.people:
            raise LookupError("No such person")
        if admin.person_id == person_id:
            raise PermissionError("Nobody can give access to themselves")
        if place not in self.grantable_places(admin) or not self.may_see(admin, person_id):    # also to people from other sites
            raise PermissionError("That place is not at your site")
        if self.blocked_at(person_id, place):
            raise PermissionError("The person is blocked")
        if zone not in self.grantable_zones(admin, place):
            raise PermissionError("An issuer may only give access to public areas and parking" if self.is_issuer(admin)
                                  else "That zone is not used at that site")
        if not 1 <= days <= 365:
            raise ValueError("Access can be given for 1 to 365 days")
        guest = self.people[person_id].kind == "guest"
        ends = self.access_end(person_id, days)
        if guest:                                    # ends with the visit, whoever gives it
            days = min(days, (ends.astimezone(LOCAL).date() - today()).days)
        elif self.is_issuer(admin):                  # access from an issuer never outlasts the card
            until = self.card_until(person_id)
            if not until:
                raise ValueError("Issue a card first. Access from an issuer ends with the card")
            ends = min(ends, until)
            days = max(1, min(days, (until - now()).days))
        if self.is_issuer(admin) and self.policy_for(self.site_of(place))["second_approver_guests" if guest else "second_approver_access"]:
            q = Request(self.next_id(), person_id, f"Access: {zone}", place, f"Given at the desk by {admin.username}",
                        admin.person_id, days=days, ends_with_card=not guest)
            self.requests.append(q)
            self.log(admin.username, "access asked for (second approver)", f"{zone}, {place}, {days} days", site=self.site_of(place))
            return {"status": "pending", "request_id": q.id, "days": days}
        self.rights.append(Right(self.next_id(), person_id, zone, place, ends))
        self.log(admin.username, "access given", f"person {person_id}: {zone}, {place}, {days} days", site=self.site_of(place))
        return {"status": "given", "days": days}

    # ---- guests: a visit, a temporary card and access that end together (guests.sql)
    def last_visit(self, person_id: int) -> Visit | None:
        """The guest's latest visit, also when it has ended."""
        return next((v for v in reversed(self.visits) if v.person_id == person_id), None)

    def open_visit(self, person_id: int) -> Visit | None:
        """The visit going on now: arrived, not checked out, and not past its end."""
        v = self.last_visit(person_id)
        return v if v and v.arrived_at and v.ended_at is None and v.ends > now() else None

    def visit(self, visit_id: int, admin: Account) -> Visit:
        """One visit at a site this admin works with. Raises LookupError."""
        v = next((v for v in self.visits if v.id == visit_id), None)
        if not v or not self.place_in_scope(admin, v.site):
            raise LookupError("No such visit")
        return v

    def visits_for(self, admin: Account) -> list[Visit]:
        """Visits at the admin's sites, newest first."""
        return [v for v in reversed(self.visits) if self.place_in_scope(admin, v.site)]

    def visit_host(self, v: Visit) -> dict:
        """The host's name and phone number, decrypted."""
        k = self.keys.active
        return {"name": k.decrypt_str(v.host_name_enc, f"guest_visit.host_name_enc:{v.ref}"),
                "phone": k.decrypt_str(v.host_phone_enc, f"guest_visit.host_phone_enc:{v.ref}")}

    def visit_contacts(self, v: Visit) -> dict:
        """The guest's phone number and e-mail, and the host's e-mail, decrypted. An address may be missing."""
        k = self.keys.active
        get = lambda f: k.decrypt_str(getattr(v, f + "_enc"), f"guest_visit.{f}_enc:{v.ref}") if getattr(v, f + "_enc") else None
        return {f: get(f) for f in ("guest_phone", "guest_email", "host_email")}

    def visit_plate(self, v: Visit) -> str | None:
        """The number plate, decrypted, or None when the guest needs no parking."""
        return self.keys.active.decrypt_str(v.plate_enc, f"guest_visit.plate_enc:{v.ref}") if v.plate_enc else None

    def _set_plate(self, v: Visit, plate: str | None) -> None:
        """Store a cleaned number plate, encrypted and with its blind index."""
        k = self.keys.active
        v.plate_enc = k.encrypt(plate, f"guest_visit.plate_enc:{v.ref}") if plate else None
        v.plate_bidx = self._plate_index(plate) if plate else None

    def _plate_index(self, plate: str) -> bytes:
        """The blind index of a plate. Spaces and dashes do not matter."""
        return self.keys.active.blind_index(plate.replace(" ", "").replace("-", ""), "guest_visit.plate")

    def visit_status(self, v: Visit) -> str:
        """Before arrival: 'expected', or 'missed' when the last day has passed. After: 'waiting' (someone must
        approve), 'ready' (the card can be printed and handed over), 'on_site' (has been given a card, also if
        it was stopped, and no new one is on its way) or 'overdue'
        (time is up but not checked out). Then 'ended'."""
        if v.ended_at:
            return "ended"
        if not v.arrived_at:
            return "expected" if v.ends > now() else "missed"
        if v.ends <= now():
            return "overdue"
        cards = [c for c in self.cards_of(v.person_id) if c.status != "ended"]
        mine = [c for c in self.cards_of(v.person_id) if c.visit_id == v.id]
        lost = not cards and any(c.handed_over_by is not None for c in mine)        # lost or stolen, and no new card yet
        if lost or any(self.with_guest(c) for c in mine):
            return "on_site"
        return "waiting" if self.guest_requests(v.person_id) or any(c.status == "ordered" for c in cards) else "ready"

    def parking_allowed(self, v: Visit) -> bool:
        """May the guest's car be parked at the site right now?"""
        return bool(v.plate_enc and self.visit_status(v) == "on_site" and v.host_answer != "denied"
                    and not self.blocked_at(v.person_id, v.site) and any(r.zone == PARKING for r in self.rights_of(v.person_id)))

    @staticmethod
    def _zone_of(q: Request) -> str:
        """The zone an access request is about."""
        return q.what.split(":", 1)[-1].strip()

    def guest_requests(self, person_id: int) -> list[Request]:
        """A guest's access that waits for a decision. Empty for anyone who is not a guest."""
        if self.people[person_id].kind != "guest":
            return []
        return [q for q in self.requests if q.person_id == person_id and q.status == "pending"]

    def host_denied(self, person_id: int) -> bool:
        """Has the person visited said that they do not know this guest?"""
        v = self.last_visit(person_id)
        return bool(v and v.host_answer == "denied")

    def needs_second_for_card(self, person_id: int) -> bool:
        """Must someone else approve this person's card? Guests have their own setting, and so can the home site."""
        guest = self.people[person_id].kind == "guest"
        return self.policy_for(self._home(person_id))["second_approver_guests" if guest else "second_approver_cards"]

    def access_end(self, person_id: int, days: int) -> datetime:
        """When access for this many days ends. A guest's access never outlasts the visit."""
        if self.people[person_id].kind != "guest":
            return now() + timedelta(days=days)
        v = self.open_visit(person_id)
        if not v:
            raise PermissionError("The visit has ended")
        return min(day_end(today() + timedelta(days=days - 1)), v.ends)

    def may_register_guests(self, acc: Account, site: str | None = None) -> bool:
        """Every full admin, and issuers when the setting is on at the site. Without a site: at any of theirs."""
        return not self.is_issuer(acc) or (self.policy_for(site)["issuer_guests"] if site else self.policy_any(acc, "issuer_guests"))

    def _add_visit(self, by: Account, site: str, host_name: str, host_phone: str, host_email: str | None,
                   guest_phone: str, guest_email: str | None, first_day: date, last_day: date, zones: list[str],
                   name: str | None, company: str | None, plate: str | None, host_person_id: int | None,
                   guest: Person | None) -> Visit:
        """Check and save a visit, for the desk and for a host. Everything is checked before anything is saved.
        guest is someone who has been here before; without it a new person is created."""
        if site not in self.site_names():
            raise ValueError("Choose a site")
        if guest:
            if self.blocked_at(guest.id, site):
                raise PermissionError("The person is blocked")
            last = self.last_visit(guest.id)
            if last and last.ended_at is None:
                raise ValueError("The guest is already registered. The earlier visit must be ended first")
        name, company = clean_mail_text(name, "The guest's name"), clean_mail_text(company, "The company")
        if not guest and len(name) < 2:
            raise ValueError("Write the guest's name")
        host_name = clean_mail_text(host_name, "The name of the person visited")
        guest_phone, guest_email = clean_phone(guest_phone, "the guest"), clean_email(guest_email, "the guest")
        if len(host_name) < 2:
            raise ValueError("Write who the guest is visiting")
        host_phone, host_email = clean_phone(host_phone, "the person visited"), clean_email(host_email, "the person visited")
        if not 0 <= (first_day - today()).days <= 90:
            raise ValueError("A visit starts today, or at most 90 days from now")
        longest = self.policy_for(site)["guest_max_days"]
        if not 1 <= (last_day - first_day).days + 1 <= longest:
            raise ValueError(f"A visit lasts 1 to {longest} days")
        plate, zones = clean_plate(plate), list(dict.fromkeys(zones))
        if (PARKING in zones) != bool(plate):
            raise ValueError("Parking needs the car's number plate, and a number plate needs parking")

        if not guest:
            guest = self.add_person(name, None, "guest", site)
        guest.home_site = site
        ref, k = str(uuid.uuid4()), self.keys.active
        enc = lambda f, x: k.encrypt(x, f"guest_visit.{f}_enc:{ref}") if x else None
        v = Visit(self.next_id(), ref, guest.id, site, company or None, enc("host_name", host_name), enc("host_phone", host_phone),
                  enc("host_email", host_email), enc("guest_phone", guest_phone), enc("guest_email", guest_email),
                  self.new_ticket_code(), first_day, day_end(last_day), zones, by.person_id, host_person_id)
        self._set_plate(v, plate)
        v.keep_days = next((x.keep_days for x in reversed(self.visits) if x.person_id == guest.id and x.host_person_id == host_person_id
                            and host_person_id is not None), KEEP_DAYS[0])     # a recurring guest stays one, for the same host
        self.visits.append(v)
        return v

    def new_ticket_code(self) -> str:
        """A free ticket code, XXXX-XXXX, without characters that look alike."""
        while True:
            n = "".join(secrets.choice(self._ALPHABET[2:]) for _ in range(8))
            n = f"{n[:4]}-{n[4:]}"
            if not any(v.code == n for v in self.visits):
                return n

    def register_guest(self, admin: Account, site: str, host_name: str, host_phone: str, guest_phone: str, last_day: date,
                       zones: list[str], name: str | None = None, company: str | None = None, host_person_id: int | None = None,
                       person_id: int | None = None, plate: str | None = None,
                       host_email: str | None = None, guest_email: str | None = None) -> tuple[Visit, Card]:
        """At the desk: register a guest who is here now, order their temporary card and give the access, in one step.
        The access is for the whole site. person_id is for a guest who has been here before. Without an e-mail
        address, that person gets no mail."""
        if not self.place_in_scope(admin, site):
            raise PermissionError("That site is not yours")
        if not self.may_register_guests(admin, site):
            raise PermissionError("Issuers cannot register guests here (setting is off)")
        guest = None
        if person_id is not None:
            guest = self.people.get(person_id)
            if not guest or guest.kind != "guest" or not self.in_scope(admin, person_id):
                raise LookupError("No such guest")
        if host_person_id is not None:
            h = self.people.get(host_person_id)
            if not h or h.kind == "guest" or not self.in_scope(admin, host_person_id):
                raise LookupError("No such person to visit")
            if self.blocked_at(h.id, site):
                raise PermissionError("The person to visit is blocked")
            host_name = self.name(host_person_id)
        if any(z not in self.grantable_zones(admin, site) for z in zones):
            raise PermissionError("You cannot give a guest access to that zone")
        v = self._add_visit(admin, site, host_name, host_phone, host_email, guest_phone, guest_email, today(), last_day, zones, name, company, plate, host_person_id, guest)
        self.log(admin.username, "guest registered", f"visit {v.id}, {site}, to {last_day}", site=v.site)
        return v, self._issue_for_visit(v, admin)

    def _issue_for_visit(self, v: Visit, admin: Account) -> Card:
        """The guest is at the desk: order the card and give the access.

        A visit the host pre-registered already has two people behind it, the host who asked and the admin at the desk,
        so it needs no further approval. That does not count when the admin is the host."""
        v.arrived_at = now()
        c = self.order_card(v.person_id, admin, "new")
        two = v.preregistered and admin.person_id != v.host_person_id
        if two and c.status == "ordered":
            c.ordered_by = v.host_person_id
            self.approve_card(c.id, admin)
        for z in v.zones:
            if two:
                self.rights.append(Right(self.next_id(), v.person_id, z, v.site, v.ends))
                self.log(admin.username, "access given", f"person {v.person_id}: {z}, {v.site}, asked for by the host", site=v.site)
            else:
                self.give_access(v.person_id, z, v.site, 365, admin)     # shortened to the visit
        return c

    def guest_arrived(self, visit_id: int, admin: Account, plate: str | None = None) -> Card:
        """A pre-registered guest is at the desk. plate corrects the number plate, for example when they came in
        another car."""
        v = self.visit(visit_id, admin)
        if not self.may_register_guests(admin, v.site):
            raise PermissionError("Issuers cannot register guests here (setting is off)")
        if v.arrived_at or v.ended_at:
            raise LookupError("The guest is not waiting to arrive")
        if self.blocked_at(v.person_id, v.site) or self.blocked_at(v.host_person_id, v.site):
            raise PermissionError("The guest or the person visited is blocked")
        if v.first_day > today():
            raise ValueError(f"The visit starts {v.first_day}")
        if v.ends <= now():
            raise ValueError("The last day of the visit has passed")
        if any(z not in self.grantable_zones(admin, v.site) for z in v.zones):
            raise PermissionError("You cannot give a guest access to that zone")
        plate = clean_plate(plate)
        if plate:
            if PARKING not in v.zones:
                raise ValueError("The visit was registered without parking")
            self._set_plate(v, plate)
        self.log(admin.username, "guest arrived", f"visit {v.id}", site=v.site)
        return self._issue_for_visit(v, admin)

    def end_visit(self, visit_id: int, admin: Account, card_returned: bool) -> Visit:
        """Check a guest out, or remove one who never came. The card and all access stop at once. A card that was handed
        over but not given back counts as lost, so it shows among lost cards."""
        v = self.visit(visit_id, admin)
        if v.ended_at:
            raise LookupError("The visit has already ended")
        had_card = False
        for c in self.cards_of(v.person_id):
            has_it = self.with_guest(c) and (c.status == "active" or c.visit_id == v.id)
            if c.status == "ended" and not has_it:
                continue
            had_card = had_card or has_it
            c.end_reason = "cancelled" if not has_it else "returned" if card_returned else "lost"
            c.status = "ended"
            self.log(admin.username, f"card ended ({c.end_reason})", c.card_no, site=self._home(c.person_id))
        for q in self.guest_requests(v.person_id):
            q.status, q.decided_by = "denied", admin.person_id
        for r in self.rights_of(v.person_id):
            r.valid_to = now()
        v.ended_at, v.ended_by, v.card_returned = now(), admin.person_id, card_returned if had_card else None
        self.log(admin.username, "guest checked out" if v.arrived_at else "expected guest removed", f"visit {v.id}", site=v.site)
        return v

    # ---- guests, for the person who is visited (the host)
    def may_preregister(self, acc: Account, site: str | None = None) -> bool:
        """Employees, when the setting is on at the site that the guest comes to. Without a site: at any site."""
        return self.people[acc.person_id].kind == "employee" and any(self.policy_for(s)["host_preregister"] for s in ([site] if site else self.site_names()))

    def hosted(self, person_id: int) -> list[Visit]:
        """The person's own guests, newest first."""
        return [v for v in reversed(self.visits) if v.host_person_id == person_id]

    def _hosted(self, acc: Account, visit_id: int) -> Visit:
        """One visit to this person. Raises LookupError."""
        v = next((v for v in self.hosted(acc.person_id) if v.id == visit_id), None)
        if not v:
            raise LookupError("No such visit")
        return v

    def preregister_guest(self, host: Account, site: str, host_phone: str, host_email: str, guest_phone: str, guest_email: str, first_day: date, last_day: date,
                          name: str | None = None, company: str | None = None, plate: str | None = None,
                          person_id: int | None = None, keep_days: int | None = None) -> Visit:
        """The host registers a guest before they come. It gives public areas, and parking when there is a number plate.
        No card and no access until the desk has met the guest. person_id is for one of the host's earlier guests."""
        if not self.may_preregister(host, site):
            raise PermissionError("You cannot pre-register guests" + (f" at {site}" if self.may_preregister(host) else ""))
        if keep_days is not None and keep_days not in KEEP_DAYS:
            raise ValueError(f"Choose one of {', '.join(map(str, KEEP_DAYS))} days")
        if not (host_email or "").strip() or not (guest_email or "").strip():
            raise ValueError("Write an e-mail address to the guest and to yourself: the ticket and the notice go there")
        if sum(v.preregistered and v.created_at > now() - timedelta(days=1) for v in self.hosted(host.person_id)) >= 20:
            raise PermissionError("At most 20 guests a day. Ask the desk to register more")
        guest = None
        if person_id is not None:
            if person_id not in {v.person_id for v in self.hosted(host.person_id)}:
                raise LookupError("No such guest")
            guest = self.people[person_id]
        zones = ["Common areas"] + ([PARKING] if clean_plate(plate) else [])
        v = self._add_visit(host, site, self.name(host.person_id), host_phone, host_email, guest_phone, guest_email, first_day, last_day, zones, name, company, plate,
                            host.person_id, guest)
        v.preregistered, v.host_answer = True, "confirmed"
        if keep_days is not None:
            self._keep(v, keep_days)
        self.log(host.username, "guest pre-registered", f"visit {v.id}, {site}, {first_day} to {last_day}", site=v.site)
        return v

    def host_answers(self, host: Account, visit_id: int, known: bool) -> Visit:
        """The host acknowledges the card and how long it lasts, or says that they do not know the guest. A guest the
        host does not know gets no card, and one who already has a card is marked in red at the desk and the card stops at
        once (Pezon 2026-12-23). It is still taken back at check-out. Answered once."""
        v = self._hosted(host, visit_id)
        if v.ended_at or not v.arrived_at or v.host_answer:
            raise ValueError("There is nothing to answer for this visit")
        v.host_answer = "confirmed" if known else "denied"
        self.log(host.username, "guest acknowledged by the host" if known else "guest not known to the host", f"visit {v.id}", site=v.site)
        for c in self.cards:
            if not known and c.visit_id == v.id and c.status == "active":
                c.status, c.end_reason = "ended", "cancelled"
                self.log(host.username, "card ended (the host does not know the guest)", c.card_no, site=v.site)
        return v

    def cancel_visit(self, host: Account, visit_id: int) -> Visit:
        """The host cancels a guest who has not come yet."""
        v = self._hosted(host, visit_id)
        if v.ended_at or v.arrived_at:
            raise ValueError("Only a visit that has not started can be cancelled")
        v.ended_at, v.ended_by = now(), host.person_id
        self.log(host.username, "expected guest cancelled", f"visit {v.id}", site=v.site)
        return v

    # ---- how long a guest's details are kept
    def _keep(self, v: Visit, days: int) -> None:
        """Set the time on every visit this guest has made to this host, so they are deleted by the same rule."""
        for x in self.visits:
            if x.person_id == v.person_id and x.host_person_id == v.host_person_id:
                x.keep_days = days

    def keep_guest(self, host: Account, visit_id: int, days: int) -> Visit:
        """The host marks a recurring guest, so their details are kept longer than the default, or goes back to it.
        It never changes how long a card or access lasts."""
        v = self._hosted(host, visit_id)
        if days not in KEEP_DAYS:
            raise ValueError(f"Choose one of {', '.join(map(str, KEEP_DAYS))} days")
        if v.host_answer == "denied" and days != KEEP_DAYS[0]:
            raise ValueError("You have said that you do not know this guest")
        self._keep(v, days)
        self.log(host.username, "guest details kept", f"visit {v.id}: {days} days after the visit", site=v.site)
        return v

    def delete_at(self, v: Visit) -> datetime | None:
        """When the details of a visit are deleted: keep_days after check-out, or after the last day when the guest
        never came. None while the guest has not been checked out."""
        over = v.ended_at or (None if v.arrived_at else v.ends)
        return over + timedelta(days=v.keep_days) if over else None

    def delete_old_guests(self) -> int:
        """Delete visits whose time is up, and guests with no visit left: name, cards, access and requests. main.py runs
        it every hour. A guest who is blocked, or has an open security report, is kept until that is settled. The logs stay,
        with numbers instead of names. Returns the number of visits deleted."""
        held = {p.id for p in self.people.values() if p.blocked} | {x["person_id"] for x in self.security_reports if x["status"] == "open"}
        old = [v for v in self.visits if v.person_id not in held and (at := self.delete_at(v)) and at <= now()]
        if not old:
            return 0
        ids = {v.id for v in old}
        self.visits = [v for v in self.visits if v.id not in ids]
        gone = {v.person_id for v in old} - {v.person_id for v in self.visits}
        gone = {i for i in gone if self.people[i].kind == "guest"}
        cards = {c.id for c in self.cards if c.visit_id in ids or c.person_id in gone}
        self.cards = [c for c in self.cards if c.id not in cards]
        self.rights = [x for x in self.rights if x.person_id not in gone]
        self.requests = [q for q in self.requests if q.person_id not in gone]
        self.security_reports = [x for x in self.security_reports if x["card_id"] not in cards and x["person_id"] not in gone]
        self.directory_links = [x for x in self.directory_links if x["person_id"] not in gone]
        for i in gone:
            del self.people[i]
        self.log("system", "old guest details deleted", f"{len(old)} visits, {len(gone)} guests", category="system")
        return len(old)

    # ---- guests and vehicles, for other systems (views/verify.py)
    def visits_open(self, client: VerifyClient, site: str | None) -> list[Visit]:
        """Every visit that has not ended, at one site or at all the sites that the system works for."""
        return [v for v in self.visits if not v.ended_at and site in (None, v.site) and (client.sites is None or v.site in client.sites)]

    def find_vehicle(self, client: VerifyClient, plate: str, site: str | None) -> Visit | None:
        """The open visit a car belongs to. One that may park now comes first, then one expected today."""
        plate = clean_plate(plate)
        if not plate:
            raise ValueError("Send a number plate")
        idx = self._plate_index(plate)
        hits = [v for v in self.visits_open(client, site) if v.plate_bidx == idx]
        return max(hits, key=lambda v: (self.parking_allowed(v), self.expected_today(v), v.id), default=None)

    def expected_today(self, v: Visit) -> bool:
        """Pre-registered, not here yet, and today is one of the days."""
        return self.visit_status(v) == "expected" and v.first_day <= today() and not self.blocked_at(v.person_id, v.site)

    # ---- settings view
    def review_emergency(self, sid: int, admin: Account) -> None:
        """Mark an emergency sign-in as reviewed. Not your own."""
        s = next((s for s in self.emergency_sessions if s["id"] == sid), None)
        if not s or s["reviewed_by"]:
            raise LookupError("Nothing to review")
        user = self.account_by_username(s["account"])
        if s["account"] == admin.username or (user and user.person_id == admin.person_id):
            raise PermissionError("You cannot review your own emergency use")
        s["reviewed_by"] = admin.username
        self.log(admin.username, "emergency use reviewed", f"session {sid}")

    def update_policy(self, values: dict, admin: Account) -> None:
        """Change the default security policy, which every site follows unless it has a value of its own (sites.py).
        Values outside the limits raise ValueError and nothing is saved.

        Settings that are left out keep their value, except totp_allowed_for_users: left out means off. A second approver
        that is on stays on until another admin confirms that it is turned off, see ask_off().
        """
        limits = {"user_idle": (5, 60), "user_max": (1, 12), "admin_idle": (5, 30), "admin_max": (1, 4),
                  "offline_default_hours": (1, 168), "offline_high_security_hours": (0, 24), "guest_max_days": (1, 365),
                  "log_retention_months": RETENTION}
        new = dict(self.policy)
        for k, (lo, hi) in limits.items():
            if k in values:
                v = int(values[k])
                if not lo <= v <= hi:
                    raise ValueError(f"{k} must be between {lo} and {hi}")
                new[k] = v
        zones = values.get("issuer_zones")
        if zones is not None:
            shared = self.shared_issuable()
            if any(z not in shared for z in zones):
                raise ValueError("Issuers cannot be allowed to give that zone")
            zones = [z for z in shared if z in zones]
        new["totp_allowed_for_users"] = bool(values.get("totp_allowed_for_users"))
        for k in ("second_approver_cards", "second_approver_access", "issuer_enrolment", "issuer_guests", "second_approver_guests",
                  "host_preregister", "guest_scan", "issuing_schedule", "consent_gdpr", "consent_ssl"):
            if k in values:
                new[k] = bool(values[k])
        if values.get("week_start") is not None:
            if values["week_start"] not in WEEK_STARTS:
                raise ValueError("The week can start on Monday, Saturday or Sunday")
            new["week_start"] = values["week_start"]
        if not self.everywhere(admin):
            raise PermissionError("Only an admin of every site can change the default")
        for k in SECOND:
            if self.policy[k] and not new[k]:
                new[k] = True
                self.ask_off(admin, k, None, False, True)
        old, self.policy = self.policy, new
        if zones is not None and zones != self.issuer_zones:
            self.log(admin.username, "security settings changed", f"issuer_zones: {self.issuer_zones} -> {zones}")
            self.issuer_zones = zones
        self.seclog.shorten(old["log_retention_months"], new["log_retention_months"])
        self.log(admin.username, "security settings changed",
                 ", ".join(f"{k}: {old.get(k)} -> {v}" for k, v in new.items() if old.get(k) != v) or "nothing new")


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
