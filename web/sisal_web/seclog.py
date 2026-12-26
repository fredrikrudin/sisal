"""The security log: who did what, from where, when, and whether it was allowed.

It follows MCFFS 2026:11, 4 kap. 21 § (rules for the Swedish Cybersecurity Act, NIS2): sign-ins, refused attempts,
use of admin rights, changes to settings and rights, and look-ups of protected data. docs/SECURITY_LOG.md says what is
logged, and what the servers and the network must log instead.

Three things protect it:
- Nothing here changes or deletes an entry, except prune(), which takes the oldest once the retention time is over.
- Every entry holds the SHA-256 of itself and of the entry before it, so a change or a gap shows in verify().
- Forwarder sends a copy to another server at once, over TLS. The first two only *show* tampering. Someone who controls
  this server could rebuild the whole chain, but not the copy.

Never put a name, personnummer, password, code or key in an entry. People are written as numbers ("person 12").

    python -m sisal_web.seclog export.jsonl      checks an exported log, on any computer
"""
from __future__ import annotations

import calendar
import contextvars
import hashlib
import json
import logging
import socket
import ssl
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

now = lambda: datetime.now(timezone.utc)
log = logging.getLogger("sisal")

CATEGORIES = ("signin", "refused", "change", "admin", "read", "system")
RESULTS = ("ok", "failed", "denied")
RETENTION = (6, 120)                 # months: the limits of the setting log_retention_months
HOLD = timedelta(days=30)            # a shorter retention time deletes nothing earlier than this
START = "0" * 64                     # what the very first entry points back to
FIELDS = ("seq", "at", "category", "event", "result", "who", "ip", "portal", "detail", "site")


# ------------------------------------------------------------- who is asking
@dataclass
class Origin:
    """Where the request being handled comes from. EdgeMiddleware makes one per request, so that repo.log() need not be
    told the address. written counts the entries of this request."""
    ip: str = ""
    portal: str = ""
    who: str = ""
    written: int = 0


origin: contextvars.ContextVar[Origin | None] = contextvars.ContextVar("sisal_origin", default=None)


# ------------------------------------------------------------------- entries
def clean(text: object, limit: int) -> str:
    """One line of plain text: control characters become spaces, so nobody can forge a line or a field separator."""
    return "".join(ch if ch.isprintable() else " " for ch in str(text or ""))[:limit]


@dataclass(frozen=True)
class Entry:
    """One line of the log. at is UTC, as text, exactly as it was hashed."""
    seq: int
    at: str
    category: str
    event: str
    result: str
    who: str
    ip: str
    portal: str
    detail: str
    site: str                         # where it happened. Empty: only admins of every site may read the entry
    prev: str
    hash: str


def digest(prev: str, fields: dict) -> str:
    """The hash of an entry: SHA-256 of the previous hash and the fields, separated by U+001F.
    log_security_event() in db/security_log.sql computes the same."""
    return hashlib.sha256("\x1f".join([prev, *(str(fields[f]) for f in FIELDS)]).encode()).hexdigest()


def check_chain(entries, prev: str, seq: int) -> int | None:
    """The number of the first entry that is changed, missing or out of order, or None when all is well.
    prev and seq belong to the entry before the first one."""
    for e in entries:
        seq += 1
        if e["seq"] != seq or e["prev"] != prev or digest(prev, e) != e["hash"]:
            return seq
        prev = e["hash"]
    return None


def months_before(t: datetime, months: int) -> datetime:
    """The same time of day some calendar months earlier. 31 May minus 3 months is the last of February."""
    y, m = divmod(t.year * 12 + t.month - 1 - months, 12)
    return t.replace(year=y, month=m + 1, day=min(t.day, calendar.monthrange(y, m + 1)[1]))


class SecurityLog:
    """The entries, in memory. PgRepo is to use db/security_log.sql, which keeps the same rules in the database."""

    def __init__(self):
        """An empty log."""
        self._entries: deque[Entry] = deque()
        self._lock = threading.RLock()
        self._last = (0, START)              # number and hash of the newest entry
        self._before = (0, START)            # and of the last one that prune() deleted
        self._hold: tuple[int, datetime] | None = None
        self.added = threading.Event()       # wakes the Forwarder

    def write(self, category: str, event: str, result: str = "ok", who: str = "", detail: str = "", site: str = "") -> Entry:
        """Add an entry. The address and the host (public or admin) come from the request being handled."""
        if category not in CATEGORIES or result not in RESULTS:
            raise ValueError("Unknown category or result")
        o = origin.get() or Origin()
        with self._lock:
            seq, prev = self._last
            f = {"seq": seq + 1, "at": now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "category": category, "event": clean(event, 100),
                 "result": result, "who": clean(who or o.who or "-", 100), "ip": clean(o.ip, 45), "portal": o.portal, "detail": clean(detail, 500), "site": clean(site, 100)}
            e = Entry(**f, prev=prev, hash=digest(prev, f))
            self._entries.append(e)
            self._last = (e.seq, e.hash)
        o.written += 1
        self.added.set()
        return e

    def all(self) -> list[Entry]:
        """Every entry, oldest first."""
        with self._lock:
            return list(self._entries)

    def after(self, seq: int, limit: int = 200) -> list[Entry]:
        """Up to `limit` entries that follow number `seq`, oldest first."""
        with self._lock:
            if not self._entries:
                return []
            i = max(0, seq + 1 - self._entries[0].seq)
            return [self._entries[n] for n in range(i, min(i + limit, len(self._entries)))]

    @property
    def last_seq(self) -> int:
        """The number of the newest entry."""
        return self._last[0]

    # ---- is it whole?
    def verify(self) -> dict:
        """Recompute every hash. first_bad is the first entry that does not fit, or None."""
        with self._lock:
            entries, (seq, prev), last = list(self._entries), self._before, self._last
        bad = check_chain(map(asdict, entries), prev, seq)
        end = (entries[-1].seq, entries[-1].hash) if entries else (seq, prev)
        if bad is None and end != last:
            bad = end[0] + 1                 # entries are gone from the end
        return {"ok": bad is None, "first_bad": bad, "checked": len(entries), "oldest": entries[0].at if entries else None}

    def export(self) -> str:
        """The whole log, one JSON object per line. The first line holds what the chain starts from."""
        with self._lock:
            entries, (seq, prev) = list(self._entries), self._before
        return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [{"after_seq": seq, "after_hash": prev}, *map(asdict, entries)])

    def load(self, text: str) -> None:
        """Fill an empty log from an export, when the server starts from a backup. New entries follow the last one. What does not fit
        is loaded as it is, so that verify() shows it."""
        start, *rows = [json.loads(x) for x in text.splitlines()]
        with self._lock:
            if self._entries:
                raise ValueError("The log is not empty")
            self._entries = deque(Entry(**r) for r in rows)
            self._before = (start["after_seq"], start["after_hash"])
            self._last = (self._entries[-1].seq, self._entries[-1].hash) if rows else self._before

    # ---- retention
    def shorten(self, old: int, new: int) -> None:
        """Call when the retention time changes. A shorter time waits HOLD before it deletes anything, so that someone who
        has taken over an admin account cannot wipe their traces by lowering it."""
        if new < old:
            self._hold = (max(old, self.months_in_use(old)), now() + HOLD)

    def months_in_use(self, months: int) -> int:
        """The retention time that counts now: the setting, or the longer one before it during the wait."""
        return max(months, self._hold[0]) if self._hold and now() < self._hold[1] else months

    def hold(self, months: int) -> dict | None:
        """The longer time still in use, and until when. None when the setting itself counts."""
        return {"months": self._hold[0], "until": self._hold[1].isoformat()} if self.months_in_use(months) > months else None

    def cutoff(self, months: int) -> datetime:
        """Entries older than this are deleted."""
        return months_before(now(), self.months_in_use(months))

    def prune(self, months: int) -> int:
        """Delete the entries whose time is up, oldest first, and log that. Returns how many."""
        limit, n = self.cutoff(months).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), 0
        with self._lock:
            while self._entries and self._entries[0].at < limit:
                e = self._entries.popleft()
                self._before, n = (e.seq, e.hash), n + 1
            if n:
                self.write("system", "old log entries deleted", who="system", detail=f"{n} entries, up to number {self._before[0]}, older than {self.months_in_use(months)} months")
        return n


# -------------------------------------------------- a copy on another server
class Forwarder:
    """Sends every entry to a log server as syslog over TLS (RFC 5424 and 5425). The certificate is always checked.

    Entries wait in the log while the server cannot be reached, so nothing is skipped. Syslog has no receipts: what was
    on its way when a connection broke may be lost. After every new connection the last RESEND entries are therefore sent
    again, and the log server can tell duplicates by seq.
    """
    RESEND = 200

    def __init__(self, seclog: SecurityLog, host: str | None, port: int = 6514, ca_file: str | None = None,
                 cert_file: str | None = None, key_file: str | None = None):
        """Without a host nothing is sent. cert_file and key_file are for log servers that ask for a client certificate."""
        self.log, self.host, self.port = seclog, host, port
        self._files = (ca_file, cert_file, key_file)
        self._sock: ssl.SSLSocket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sent, self.last_ok, self.error = 0, None, None

    def start(self) -> None:
        """Start sending in a thread of its own, so that a slow log server never slows a request."""
        if self.host and not self._thread:
            self._thread = threading.Thread(target=self._run, name="sisal-log-copy", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Send what is left, for at most a few seconds, and close."""
        self._stop.set()
        self.log.added.set()
        if self._thread:
            self._thread.join(5)

    def status(self) -> dict:
        """For the log page and the installation check."""
        return {"set_up": bool(self.host), "server": f"{self.host}:{self.port}" if self.host else None, "waiting": self.log.last_seq - self.sent if self.host else 0,
                "last_ok": self.last_ok.isoformat() if self.last_ok else None, "error": self.error}

    def _connect(self) -> None:
        """Open the connection, and step back so that the latest entries are sent again."""
        ca, cert, key = self._files
        ctx = ssl.create_default_context(cafile=ca)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        if cert:
            ctx.load_cert_chain(cert, key)
        self._sock = ctx.wrap_socket(socket.create_connection((self.host, self.port), timeout=8), server_hostname=self.host)
        self.sent = max(0, self.sent - self.RESEND)

    def _closed(self) -> bool:
        """Has the server hung up? A log server never sends anything, so any data or end of file means yes."""
        self._sock.settimeout(0)
        try:
            self._sock.recv(1)
            return True
        except (ssl.SSLWantReadError, BlockingIOError):
            return False
        finally:
            self._sock.settimeout(8)

    def frame(self, e: Entry) -> bytes:
        """One syslog message with its length in front. Facility 13 is 'log audit'; what went wrong is a warning."""
        pri = 13 * 8 + (6 if e.result == "ok" else 4)
        msg = f"<{pri}>1 {e.at} {socket.gethostname()} sisal - {e.category} - {json.dumps(asdict(e), ensure_ascii=False)}".encode()
        return str(len(msg)).encode() + b" " + msg

    def send_waiting(self) -> None:
        """Send everything that is waiting. Raises OSError when the server cannot be reached."""
        if self._sock is None or self._closed():
            self._drop()
            self._connect()
        while batch := self.log.after(self.sent):
            self._sock.sendall(b"".join(map(self.frame, batch)))
            self.sent, self.last_ok = batch[-1].seq, now()

    def _drop(self) -> None:
        """Close the connection, if there is one."""
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _run(self) -> None:
        """Send as entries come. After an error, wait longer each time, up to a minute."""
        wait = 1
        while True:
            stopping = self._stop.is_set()
            self.log.added.clear()
            try:
                self.send_waiting()
                if self.error:
                    self.error, wait = None, 1
                    self.log.write("system", "log copy works again", who="system")
            except Exception as e:                       # whatever it is, the thread must live on
                self._drop()
                if not self.error:
                    log.error("The security log cannot be copied to %s:%s: %s", self.host, self.port, e)
                    self.error = type(e).__name__
                    self.log.write("system", "log copy failed", "failed", "system", f"{self.host}:{self.port}, {self.error}")
                self.error = type(e).__name__
                if not stopping:
                    self._stop.wait(wait)
                    wait = min(wait * 2, 60)
                    continue
            if stopping:
                return self._drop()
            self.log.added.wait(30)


# ------------------------------------------------------ check an exported log
def check_export(lines) -> tuple[int, int | None]:
    """How many entries a file holds, and the first one that does not fit (or None). The file is an export, or what a log
    server saved: that one has no first line about the start, and may hold the same entry twice."""
    rows = [json.loads(x) for x in lines if x.strip()]
    start = rows.pop(0) if rows and "after_seq" in rows[0] else None
    rows = [r for n, r in enumerate(rows) if r not in rows[max(0, n - 2 * Forwarder.RESEND):n]]
    if start is None and rows:
        start = {"after_seq": rows[0]["seq"] - 1, "after_hash": rows[0]["prev"]}
    return len(rows), check_chain(rows, start["after_hash"], start["after_seq"]) if start else None


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        count, wrong = check_export(f)
    print(f"{count} entries. " + ("The chain is whole." if wrong is None else f"CHANGED OR MISSING from number {wrong}."))
    sys.exit(wrong is not None)
