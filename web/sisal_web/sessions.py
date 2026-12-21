"""Server-side sessions. The browser only holds a random token in a __Host- cookie.

- Only the SHA-256 of the token is kept, so a dump of the store cannot be replayed.
- A new token is issued after every step up (password -> MFA -> full), against fixation.
- Idle and absolute limits; admin sessions are shorter.
- Stages: 'mfa' (first factor done), 'enroll' (admin bootstrap: may only add a passkey),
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
    return hashlib.sha256(token.encode()).digest()


@dataclass
class Session:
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

    def expired(self) -> bool:
        t = now()
        return t - self.seen > self.idle or t - self.created > self.max_age


class SessionStore:
    """In memory, for one process. With several workers, back this with the database
    (admin_session already exists there) or a TLS-protected Redis."""

    def __init__(self):
        self._s: dict[bytes, Session] = {}
        self._lock = threading.Lock()

    def create(self, s: Session) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._s[_h(token)] = s
        return token

    def get(self, token: str | None) -> Session | None:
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

    def rotate(self, token: str) -> str:
        """Same session, new token; the old token stops working at once."""
        with self._lock:
            s = self._s.pop(_h(token))
            s.csrf = secrets.token_urlsafe(32)
            new = secrets.token_urlsafe(32)
            self._s[_h(new)] = s
            return new

    def drop(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._s.pop(_h(token), None)

    def drop_account(self, account_id: int) -> int:
        with self._lock:
            gone = [k for k, s in self._s.items() if s.account_id == account_id]
            for k in gone:
                del self._s[k]
            return len(gone)

    def sessions_of(self, account_id: int) -> list[Session]:
        with self._lock:
            return [s for s in self._s.values() if s.account_id == account_id and not s.expired()]
