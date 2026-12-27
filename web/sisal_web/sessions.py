"""Server-side sessions. The browser only holds a random token in a __Host- cookie.

- Only the SHA-256 of the token is kept, so a dump of the store cannot be replayed.
- A new token is issued after every step up (password -> MFA -> full), against fixation.
- Idle and absolute limits; admin sessions are shorter.
- Stages: 'mfa' (first factor done), 'enroll' (one-time enrolment code: may only add a factor),
  'full' (MFA done). Only 'full' opens the views.
- Several people can be signed in in the same browser (a group). One session has the cookie. The others are parked: no token
  opens them, and only their owner's second factor brings one back, with a new token. See park() and resume().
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
    account_id: int | str | None       # a uuid as text on a site server
    portal: str                        # 'public' | 'admin' | 'site' (sisal_siteadmin)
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
    first_key: bytes | None = None                   # emergency account: the first key of the pair, proven at verified_at
    new_pair: dict | None = None                     # emergency account: keys being registered, see views/emergency.py
    enrolment_id: int | None = None                  # stage 'enroll': the code that was used
    verified_at: datetime | None = None              # last time a factor was proven (step-up)
    ref: str = field(default_factory=lambda: secrets.token_urlsafe(12))   # names a parked session on the sign-in page. Opens nothing
    group: str | None = None                         # the sessions of one browser, once somebody has switched user
    parked: bool = False                             # signed in, but locked while somebody else uses the browser
    resuming: str | None = None                      # the ref of the parked session that the pending challenge is for

    def fresh(self, minutes: int = 5) -> bool:
        """Was a factor proven in the last few minutes? Needed before sign-in methods are changed (step-up)."""
        return bool(self.verified_at and now() - self.verified_at < timedelta(minutes=minutes))

    def expired(self) -> bool:
        """Past the idle limit or the absolute limit. A parked session is locked, so only the absolute limit counts for it."""
        t = now()
        if self.parked:
            return t - self.created > self.max_age
        return t - self.seen > self.idle or t - self.created > self.max_age


class SessionStore:
    """In memory, for one process. With several workers, back this with the database
    (admin_session already exists there) or a TLS-protected Redis."""

    def __init__(self):
        """An empty store. Everyone is signed out when the server restarts."""
        self._s: dict[bytes, Session] = {}
        self._lock = threading.Lock()

    def _gone(self, s: Session) -> bool:
        """Expired, or parked in a browser that nobody uses any more: when its open session ends, nothing can reach the parked
        ones, so they have ended too. Call it with the lock held."""
        return s.expired() or (s.parked and not any(o.group == s.group and not o.parked and not o.expired() for o in self._s.values()))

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
            gone = [k for k, s in self._s.items() if self._gone(s)]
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
            return [s for s in self._s.values() if s.account_id == account_id and not self._gone(s)]

    # -------------------------------------------------------------- several users in one browser
    def park(self, token: str, instead: Session) -> str | None:
        """Lock a session and put another one in its place in the browser. Returns the token of the new one, or None if the
        session has just ended. The parked session is stored under a token that nobody is given."""
        with self._lock:
            s = self._s.pop(_h(token), None)
            if not s:
                return None
            s.group = instead.group = s.group or secrets.token_urlsafe(16)
            s.parked, s.challenge, s.challenge_kind = True, None, None
            self._s[_h(secrets.token_urlsafe(32))] = s
            new = secrets.token_urlsafe(32)
            self._s[_h(new)] = instead
            return new

    def parked(self, group: str | None) -> list[Session]:
        """The locked sessions in the same browser, oldest sign-in first."""
        if not group:
            return []
        with self._lock:
            return sorted((s for s in self._s.values() if s.parked and s.group == group and not self._gone(s)), key=lambda s: s.created)

    def resume(self, token: str, s: Session) -> str | None:
        """Unlock a parked session and drop the one that has its place. Returns a new token, or None if the session has just
        ended. The caller has checked the second factor. The absolute limit still counts from the first sign-in."""
        with self._lock:
            key = next((k for k, x in self._s.items() if x is s), None)
            if key is None or not s.parked or s.expired():
                return None
            del self._s[key]
            self._s.pop(_h(token), None)
            s.parked, s.seen, s.csrf = False, now(), secrets.token_urlsafe(32)
            new = secrets.token_urlsafe(32)
            self._s[_h(new)] = s
            return new

    def end(self, s: Session) -> None:
        """End one session, parked or not, without its token."""
        with self._lock:
            for k in [k for k, x in self._s.items() if x is s]:
                del self._s[k]
