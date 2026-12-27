"""The quick login screen: a computer at a desk that shows up to six issuers, each with a QR code beside their name.

    Screen      an admin chooses the name, the site and the issuers (Settings > Quick login screens), and connects the computer
                while signed in on it. The computer then has a cookie of its own. Only such a computer shows the names or can
                make codes, so nobody can put up a false screen somewhere else and collect sign-ins with it.
    Code        the QR code is a link to /quick on the host for phones (or the admin site) with a random code. It works once, for one issuer, for the
                browser that asked for it, and for CODE_LIFE. The screen gets new ones every NEW_CODES.
    Phone       the issuer scans, sees which screen it is, and approves with their own passkey. The phone itself is not signed in.
    Sign-in     the screen asks every other second if somebody has approved, and opens. If that person was already signed in there
                and locked, their session goes on.

The code alone opens nothing: the passkey is the proof, as in every other sign-in. What a code of our own cannot prove is that the
phone is near the screen, which the browser's own QR code does (webauthn.ts). Hence the connected computers, the short life, and
the name of the screen on the phone.

QuickRules is mixed into DemoRepo. db/quick_login.sql has the same rules for the database. The codes are kept in memory only."""
from __future__ import annotations

import hashlib
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .sessions import Session

MAX_PEOPLE = 6
NEW_CODES = timedelta(seconds=60)
CODE_LIFE = timedelta(seconds=90)         # longer than NEW_CODES, so a code that is scanned just before the change still works
TO_APPROVE = timedelta(minutes=2)         # from the scan until the passkey
now = lambda: datetime.now(timezone.utc)


def _h(secret: str) -> bytes:
    """What a secret is stored as."""
    return hashlib.sha256(secret.encode()).digest()


@dataclass
class QuickScreen:
    """One screen. accounts is in the order of the grid."""
    id: int
    name: str
    site: str
    accounts: list[int]
    created_by: int                       # person id
    token_hash: bytes | None = None       # of the cookie in the connected computer
    connected_at: datetime | None = None


class QuickRules:
    """Mixed into DemoRepo, whose data it uses."""

    def init_quick(self) -> None:
        """Called by DemoRepo.__init__()."""
        self.quick_screens: list[QuickScreen] = []

    def quick_screens_for(self, admin) -> list[QuickScreen]:
        """The screens at the admin's sites."""
        return sorted((s for s in self.quick_screens if self.place_in_scope(admin, s.site)), key=lambda s: (s.site, s.name))

    def quick_screen(self, screen_id: int, admin) -> QuickScreen:
        """One screen at a site this admin works with. Raises LookupError."""
        s = next((s for s in self.quick_screens_for(admin) if s.id == screen_id), None)
        if not s:
            raise LookupError("No such screen")
        return s

    def may_be_on_screen(self, acc, site: str) -> bool:
        """An issuer's own account that is in use at the site. Never a full admin: their name is not for a public desk."""
        return bool(acc and self.is_issuer(acc) and acc.admin_kind == "personal" and acc.in_use
                    and self.place_in_scope(acc, site) and not self.blocked_at(acc.person_id, site))

    def quick_candidates(self, site: str) -> list:
        """The issuers who can be chosen for a screen at a site."""
        return sorted((a for a in self.accounts.values() if self.may_be_on_screen(a, site)), key=lambda a: self.name(a.person_id))

    def quick_people(self, screen: QuickScreen) -> list:
        """The issuers on a screen who may still use it. Looked up every time, so a right that ends counts at once."""
        return [a for i in screen.accounts if self.may_be_on_screen(a := self.accounts.get(i), screen.site)]

    def save_quick_screen(self, admin, screen_id: int | None, name: str, site: str, usernames: list[str]) -> QuickScreen:
        """Add a screen or change its name and people. It keeps its site. Raises LookupError, PermissionError or ValueError."""
        old = self.quick_screen(screen_id, admin) if screen_id is not None else None
        site, name = old.site if old else site, " ".join(name.split())
        if site not in self.site_names(admin):
            raise PermissionError("You do not work with that site")
        if not 2 <= len(name) <= 40:
            raise ValueError("Give the screen a name of 2 to 40 letters")
        if any(s.site == site and s.name.lower() == name.lower() and s is not old for s in self.quick_screens):
            raise ValueError("The site already has a screen with that name")
        if not 1 <= len(usernames) <= MAX_PEOPLE or len(set(usernames)) != len(usernames):
            raise ValueError(f"Choose 1 to {MAX_PEOPLE} issuers")
        chosen = [self.account_by_username(u) for u in usernames]
        if not all(self.may_be_on_screen(a, site) for a in chosen):
            raise ValueError("Only issuers who work at the site can be on the screen")
        if old:
            old.name, old.accounts, screen = name, [a.id for a in chosen], old
        else:
            screen = QuickScreen(self.next_id(), name, site, [a.id for a in chosen], admin.person_id)
            self.quick_screens.append(screen)
        self.log(admin.username, "quick login screen " + ("changed" if old else "added"),
                 f"screen {screen.id}, {name}: {', '.join(usernames)}", category="admin", site=site)
        return screen

    def connect_quick_screen(self, admin, screen_id: int) -> str:
        """Connect the computer the admin sits at. Returns the token for its cookie. An earlier computer is disconnected."""
        s = self.quick_screen(screen_id, admin)
        token = secrets.token_urlsafe(32)
        s.token_hash, s.connected_at = _h(token), now()
        self.log(admin.username, "quick login screen connected", f"screen {s.id}, {s.name}", category="admin", site=s.site)
        return token

    def disconnect_quick_screen(self, admin, screen_id: int) -> None:
        """The computer shows the ordinary sign-in page again, for example when it is stolen or moved."""
        s = self.quick_screen(screen_id, admin)
        s.token_hash = s.connected_at = None
        self.log(admin.username, "quick login screen disconnected", f"screen {s.id}, {s.name}", category="admin", site=s.site)

    def delete_quick_screen(self, admin, screen_id: int) -> None:
        """Remove a screen, and disconnect its computer."""
        s = self.quick_screen(screen_id, admin)
        self.quick_screens.remove(s)
        self.log(admin.username, "quick login screen deleted", f"screen {s.id}, {s.name}", category="admin", site=s.site)

    def quick_screen_of(self, token: str | None) -> QuickScreen | None:
        """The screen that a computer is connected as, from its cookie."""
        if not token or len(token) > 100:
            return None
        h = _h(token)
        return next((s for s in self.quick_screens if s.token_hash == h), None)


@dataclass
class QuickCode:
    """One QR code on a screen. challenge and challenge_kind are for the passkey, as in Session."""
    screen: QuickScreen
    computer: bytes                       # screen.token_hash when the code was made. Another computer since then ends it
    account_id: int
    session: Session                      # the browser that showed the code, and the only one it can sign in
    ends: datetime = field(default_factory=lambda: now() + CODE_LIFE)
    opened: bool = False
    approved: bool = False
    challenge: bytes | None = None
    challenge_kind: str | None = None
    portal: str = "admin"


class QuickCodes:
    """The codes on the screens right now. In memory, for one process, like the sessions."""

    def __init__(self):
        """No codes."""
        self._codes: dict[bytes, QuickCode] = {}
        self._lock = threading.Lock()

    def add(self, code: QuickCode) -> str:
        """Store a code and return its secret, which is only in the QR code. Forgets the ones that have ended."""
        secret = secrets.token_urlsafe(24)
        with self._lock:
            self._codes = {k: c for k, c in self._codes.items() if c.ends > now()}
            self._codes[_h(secret)] = code
        return secret

    def get(self, secret: str) -> QuickCode | None:
        """The code that was scanned, if it still works."""
        with self._lock:
            c = self._codes.get(_h(secret))
        return c if c and c.ends > now() and c.computer == c.screen.token_hash and not c.approved else None

    def open(self, c: QuickCode) -> None:
        """It was scanned. The first time gives the person a while to approve, also if the screen has changed its codes."""
        if not c.opened:
            c.opened, c.ends = True, now() + TO_APPROVE

    def of(self, s: Session) -> list[QuickCode]:
        """The codes that a browser has shown and that have been scanned."""
        with self._lock:
            return [c for c in self._codes.values() if c.session is s and c.opened and c.ends > now() and c.computer == c.screen.token_hash]

    def drop_all(self) -> None:
        """End every code, after a restore."""
        with self._lock:
            self._codes.clear()

    def take(self, s: Session) -> QuickCode | None:
        """An approved code for this browser. All its codes end, so an approval signs in once."""
        with self._lock:
            mine = [(k, c) for k, c in self._codes.items() if c.session is s]
            hit = next((c for _, c in mine if c.approved and c.ends > now() and c.computer == c.screen.token_hash), None)
            if hit:
                for k, _ in mine:
                    del self._codes[k]
            return hit
