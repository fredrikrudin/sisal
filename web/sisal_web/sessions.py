"""Server-side sessions. The browser only holds a random token in a __Host- cookie.

- Only the SHA-256 of the token is kept, so a dump of the store cannot be replayed.
- A new token is issued after every step up (password -> MFA -> full), against fixation.
- Idle and absolute limits; admin sessions are shorter.
- Stages: 'mfa' (first factor done), 'enroll' (one-time enrolment code: may only add a factor),
  'full' (MFA done). Only 'full' opens the views.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

now = lambda: datetime.now(timezone.utc)
COOKIE = "__Host-sisal"


def _h(token: str) -> bytes:
    """The hash a token is stored under."""
    return hashlib.sha256(token.encode()).digest()


@dataclass
class Session:
    """One sign-in on one site. The stage decides what it may do."""
    account_id: int | None
    portal: str                        # 'public' | 'admin'
    stage: str                         # 'anon' | 'mfa' | 'enroll' | 'full'
    idle: timedelta
    max_age: timedelta
    created: datetime = field(default_factory=now)
    seen: datetime = field(default_factory=now)
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    factors: set[str] = field(default_factory=set)   # 'know' 'have' 'are'
    method: str | None = None
    challenge: bytes | None = None                   # pending WebAuthn challenge
    challenge_kind: str | None = None
    db_admin_token: str | None = None                # from open_admin_session()
    reason: str | None = None
    enrolment_id: int | None = None                  # stage 'enroll': the code that was used
    verified_at: datetime | None = None              # last time a factor was proven (step-up)

    def fresh(self, minutes: int = 5) -> bool:
        """Was a factor proven in the last few minutes? Needed before sign-in methods are changed (step-up)."""
        return bool(self.verified_at and now() - self.verified_at < timedelta(minutes=minutes))

    def expired(self) -> bool:
        """Past the idle limit or the absolute limit."""
        t = now()
        return t - self.seen > self.idle or t - self.created > self.max_age


class SessionStore:
    """In memory, for one process. With several workers, back this with the database
    (admin_session already exists there) or a TLS-protected Redis."""

    def __init__(self):
        """An empty store. Everyone is signed out when the server restarts."""
        self._s: dict[bytes, Session] = {}
        self._lock = threading.Lock()

    def create(self, s: Session) -> str:
        """Store a session and return its token. The token exists only here and in the cookie."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._s[_h(token)] = s
        return token

    def get(self, token: str | None) -> Session | None:
        """The session for a token, or None if it is unknown or has expired. Counts as activity."""
        if not token or len(token) > 100:
            return None
        with self._lock:
            s = self._s.get(_h(token))
            if s and s.expired():
                del self._s[_h(token)]
                return None
            if s:
                s.seen = now()
            return s

    def peek(self, token: str | None) -> Session | None:
        """As get(), but only looks: it does not count as activity. For the security log."""
        with self._lock:
            s = self._s.get(_h(token)) if token and len(token) <= 100 else None
            return s if s and not s.expired() else None

    def rotate(self, token: str) -> str:
        """Same session, new token; the old token stops working at once."""
        with self._lock:
            s = self._s.pop(_h(token))
            s.csrf = secrets.token_urlsafe(32)
            new = secrets.token_urlsafe(32)
            self._s[_h(new)] = s
            return new

    def drop(self, token: str | None) -> None:
        """Sign out this session."""
        if token:
            with self._lock:
                self._s.pop(_h(token), None)

    def drop_expired(self) -> int:
        """Forget sessions that have expired and that nobody has asked for since. Returns how many."""
        with self._lock:
            gone = [k for k, s in self._s.items() if s.expired()]
            for k in gone:
                del self._s[k]
            return len(gone)

    def drop_account(self, account_id: int) -> int:
        """Sign the account out everywhere. Returns how many sessions ended."""
        with self._lock:
            gone = [k for k, s in self._s.items() if s.account_id == account_id]
            for k in gone:
                del self._s[k]
            return len(gone)

    def drop_all(self) -> int:
        """Sign everybody out, after a restore. Returns how many sessions ended."""
        with self._lock:
            n = len(self._s)
            self._s.clear()
            return n

    def drop_others(self, account_id: int, keep: str | None) -> int:
        """Sign the account out everywhere else, e.g. after a second factor is removed."""
        with self._lock:
            k = _h(keep) if keep else None
            gone = [h for h, s in self._s.items() if s.account_id == account_id and h != k]
            for h in gone:
                del self._s[h]
            return len(gone)

    def sessions_of(self, account_id: int) -> list[Session]:
        """The live sessions of an account."""
        with self._lock:
            return [s for s in self._s.values() if s.account_id == account_id and not s.expired()]
