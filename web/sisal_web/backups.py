"""Backups in the admin: the recovery key, the two schedules, the files, and restore.

BackupRules is mixed into DemoRepo. backup_file.py has the file format and the keys, and backup_state.py what is saved and how it
is put back. In production the database is saved by a program of its own, backup_db.py, since the web app's logins can neither
read every row nor replace the tables.

Who may do what. Everything here is for admins of every site with the setup right:

- A new recovery key counts once a second admin has approved it. Whoever has the key can read every backup, personnummer
  included, so one hijacked account must not be able to put its own key in place.
- A restore is asked for by one admin and carried out by another, who gives the recovery key. Nobody restores alone.
- When a file is deleted is decided when it is made, and stands in the signed file. A shorter time later deletes nothing earlier.
- The folder comes from the environment (SISAL_BACKUP_DIR), never from the web. Only files in it can be restored.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import stat
import threading
import uuid
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import backup_file
from .backup_file import BackupError

LOCAL = ZoneInfo("Europe/Stockholm")
SCOPES = {"full": "Full backup", "settings": "Settings and accounts"}
EVERY = {"6h": 6, "12h": 12, "day": 24, "week": 168}      # hours between backups
KEEP_DAYS = (7, 365)
WAIT = timedelta(hours=24)                # how long a restore, or a new key, waits for the other admin
RETRY = timedelta(hours=1)                # after a scheduled backup that failed
PAUSE = timedelta(minutes=1)              # between backups made by hand, so that nobody fills the disk by clicking
FILE = re.compile(r"sisal-(full|settings)-\d{8}T\d{6}Z-([0-9a-f]{16})\.sisalbackup")
log = logging.getLogger("sisal")
now = lambda: datetime.now(timezone.utc)


# ------------------------------------------------------------------ when
def slots(plan: dict, day) -> list[datetime]:
    """The times of a schedule on one local day, in order. plan: every, at ('HH:MM') and weekday (0 = Monday)."""
    if plan["every"] == "week" and day.weekday() != plan["weekday"]:
        return []
    step, first = EVERY[plan["every"]], time.fromisoformat(plan["at"])
    hours = [first.hour] if step >= 24 else sorted((first.hour + n * step) % 24 for n in range(24 // step))
    return [datetime.combine(day, time(h, first.minute), LOCAL).astimezone(timezone.utc) for h in hours]


def last_slot(plan: dict, t: datetime) -> datetime:
    """The latest time at or before t."""
    day = t.astimezone(LOCAL).date()
    return max(s for n in range(9) for s in slots(plan, day - timedelta(days=n)) if s <= t)


def next_slot(plan: dict, t: datetime) -> datetime:
    """The first time after t."""
    day = t.astimezone(LOCAL).date()
    return min(s for n in range(9) for s in slots(plan, day + timedelta(days=n)) if s > t)


def check_plan(plan: dict) -> dict:
    """The schedule, if it is valid. Raises ValueError."""
    if plan["every"] not in EVERY:
        raise ValueError("Choose how often")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", plan["at"]):
        raise ValueError("The time is written HH:MM")
    if plan["weekday"] not in range(7):
        raise ValueError("Choose a day of the week")
    if not KEEP_DAYS[0] <= plan["keep_days"] <= KEEP_DAYS[1]:
        raise ValueError(f"Keep a backup for {KEEP_DAYS[0]} to {KEEP_DAYS[1]} days")
    return {k: plan[k] for k in ("on", "every", "at", "weekday", "keep_days")}


# ------------------------------------------------------------------ files
def write_file(folder: Path, key: backup_file.SealKey, header: dict, fill) -> Path:
    """Make one backup file. fill(writer) writes the content. The name appears only when the file is complete, on the disk and has
    been read back and checked. Raises OSError or BackupError, and leaves nothing half done."""
    path = folder / f"sisal-{header['scope']}-{datetime.fromisoformat(header['made_at']):%Y%m%dT%H%M%SZ}-{header['id']}.sisalbackup"
    part = path.with_suffix(".part")
    try:
        with os.fdopen(os.open(part, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600), "w+b") as f:
            w = backup_file.Writer(f, key, header)
            fill(w)
            w.finish()
            f.flush()
            os.fsync(f.fileno())
            backup_file.verify(f, key.verifier)
        os.rename(part, path)
        fd = os.open(folder, os.O_RDONLY)          # the new name must also survive a power cut
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return path
    finally:
        part.unlink(missing_ok=True)


def new_header(scope: str, kind: str, keep_days: int, by: str) -> dict:
    """The open part of a new file. Nothing personal: anyone who finds the file can read it."""
    t = now().replace(microsecond=0)
    return {"id": secrets.token_hex(8), "scope": scope, "kind": kind, "made_at": t.isoformat(), "by": by,
            "keep_until": (t + timedelta(days=keep_days)).isoformat()}


def find_files(folder: Path, verifiers: dict[str, bytes], seen: dict) -> list[dict]:
    """Every backup in a folder, newest first: the header, name, size and problem (None when the signature is right).
    verifiers: the keys of this installation, by key_id. seen remembers files that were already checked."""
    out = []
    for p in folder.iterdir():
        m = FILE.fullmatch(p.name)
        if not m:
            continue
        try:
            st = p.lstat()
            if not stat.S_ISREG(st.st_mode):       # never follow a link out of the folder
                continue
            mark = (p.name, st.st_size, st.st_mtime_ns, st.st_ino, len(verifiers))
            if mark not in seen:
                with open(p, "rb") as f:
                    seen[mark] = _look(f, m[1], m[2], verifiers)
            out.append({**seen[mark], "name": p.name, "size": st.st_size})
        except OSError as e:
            out.append(_unreadable(m[1], m[2], type(e).__name__) | {"name": p.name, "size": 0})
    for mark in [k for k in seen if k[0] not in {x["name"] for x in out}]:
        del seen[mark]
    return sorted(out, key=lambda x: (x["made_at"] or "", x["name"]), reverse=True)


def _unreadable(scope: str, file_id: str, problem: str) -> dict:
    """A file that cannot be used."""
    return {"id": file_id, "scope": scope, "kind": None, "made_at": None, "by": None, "keep_until": None, "key_id": None, "problem": problem}


def _look(f, scope: str, file_id: str, verifiers: dict[str, bytes]) -> dict:
    """Read and check one file."""
    try:
        h = backup_file.read_header(f)
        if h["key_id"] not in verifiers:
            return _unreadable(scope, file_id, "Made with a key that this installation does not know")
        backup_file.verify(f, verifiers[h["key_id"]])
        if (h["scope"], h["id"]) != (scope, file_id):
            return _unreadable(scope, file_id, "The file has been renamed")
        return {k: h[k] for k in ("id", "scope", "kind", "made_at", "by", "keep_until", "key_id")} | {"problem": None}
    except BackupError as e:
        return _unreadable(scope, file_id, str(e))


def folder_problem(folder: Path | None) -> str | None:
    """Why backups cannot be written there, or None."""
    if not folder:
        return "SISAL_BACKUP_DIR is not set on the server"
    if not folder.is_dir():
        return "The folder does not exist"
    if not os.access(folder, os.W_OK | os.X_OK | os.R_OK):
        return "SISAL may not write in the folder"
    if stat.S_IMODE(folder.stat().st_mode) & 0o022:
        return "Others may write in the folder (chmod 700)"
    return None


def delete_old(folder: Path, files: list[dict]) -> list[str]:
    """Delete the files whose time is up, but never the newest good one of each kind, nor a file that is not ours. Returns their ids."""
    good, gone = [x for x in files if not x["problem"]], []
    for scope in SCOPES:
        for x in [x for x in good if x["scope"] == scope][1:]:
            if datetime.fromisoformat(x["keep_until"]) <= now():
                (folder / x["name"]).unlink(missing_ok=True)
                gone.append(x["id"])
    for p in folder.glob("sisal-*.part"):          # left by a server that stopped in the middle
        if now().timestamp() - p.stat().st_mtime > 86400:
            p.unlink(missing_ok=True)
    return gone


# ------------------------------------------------------------------ the rules
class BackupRules:
    """Mixed into DemoRepo, whose data it uses."""

    def init_backup(self) -> None:
        """Called by DemoRepo.__init__()."""
        plan = {"on": False, "every": "day", "at": "02:00", "weekday": 6, "keep_days": 30, "since": None}
        # key: the recovery key in use, without the key itself. old_keys: to recognise older files
        self.backup: dict = {"key": None, "old_keys": [], "plans": {"full": plan, "settings": {**plan, "at": "02:30", "keep_days": 90}}}
        self.backup_dir: Path | None = None              # set in main.py
        self.backup_key_waiting: dict | None = None      # a new key that the maker must confirm, and then a second admin
        self.backup_request: dict | None = None          # a restore that waits for a second admin
        self.backup_errors: dict[str, dict] = {}         # scope -> when and why the last one failed; gone after one that works
        self._backup_lock, self._backup_seen = threading.Lock(), {}

    def _backup_admin(self, admin) -> None:
        """Only an admin of every site with the setup right."""
        if admin.kind != "admin" or not admin.may_setup or self.is_issuer(admin) or not self.everywhere(admin):
            raise PermissionError("Only an admin of every site with the setup right can handle backups")

    def _still_admin(self, x: dict | None) -> bool:
        """Is this waiting key or restore in time, and is whoever started it still allowed to?"""
        a = x and self.account_by_username(x["by"])
        return bool(a and x["until"] > now() and a.in_use and a.may_setup and self.everywhere(a) and not self.people[a.person_id].blocked)

    # ---- the recovery key
    def new_backup_key(self, admin) -> dict:
        """Make a recovery key. It is in the answer and nowhere else. Nothing changes until it is confirmed and approved."""
        self._backup_admin(admin)
        text = backup_file.new_recovery_key()
        key, ref = backup_file.seal_key(text), str(uuid.uuid4())
        self.backup_key_waiting = {"key_id": key.key_id, "public": key.public, "verifier": key.verifier, "ref": ref,
                                   "signer_enc": self.keys.active.encrypt(key.signer, f"backup_key.signer_enc:{ref}"), "saved": False,
                                   "by": admin.username, "person_id": admin.person_id, "at": now(), "until": now() + WAIT}
        self.log(admin.username, "recovery key made", key.key_id, category="admin")
        return {"recovery_key": text, "key_id": key.key_id}

    def _waiting_key(self) -> dict:
        """The key that waits. Raises LookupError."""
        if not self._still_admin(self.backup_key_waiting):
            self.backup_key_waiting = None
            raise LookupError("No recovery key is waiting")
        return self.backup_key_waiting

    def confirm_backup_key(self, admin, recovery_key: str) -> None:
        """The maker types the key back, which shows that it has been saved."""
        self._backup_admin(admin)
        w = self._waiting_key()
        if w["person_id"] != admin.person_id:
            raise PermissionError("Only the person who made the key can confirm it")
        if backup_file.seal_key(recovery_key).key_id != w["key_id"]:
            raise ValueError("That is another recovery key")
        w["saved"] = True

    def approve_backup_key(self, admin, key_id: str) -> None:
        """A second admin approves, and the key is used from now on. The first key also starts both schedules."""
        self._backup_admin(admin)
        w = self._waiting_key()
        if w["person_id"] == admin.person_id:
            raise PermissionError("Another admin must approve the recovery key")
        if not w["saved"] or w["key_id"] != key_id:
            raise ValueError("The key has not been confirmed by the person who made it")
        old = self.backup["key"]
        if old:
            self.backup["old_keys"].append({"key_id": old["key_id"], "verifier": old["verifier"]})
        else:
            for p in self.backup["plans"].values():
                p.update(on=True, since=now())
        self.backup["key"] = {k: w[k] for k in ("key_id", "public", "verifier", "ref", "signer_enc", "by", "at")} | {"approved_by": admin.username}
        self.backup_key_waiting = None
        self.log(admin.username, "recovery key approved", f"{key_id}, made by {w['by']}", category="admin")

    def drop_backup_key(self, admin) -> None:
        """Say no to a key that waits."""
        self._backup_admin(admin)
        self.log(admin.username, "recovery key dropped", self._waiting_key()["key_id"], category="admin")
        self.backup_key_waiting = None

    # ---- the schedules
    def set_backup_plan(self, admin, scope: str, plan: dict) -> None:
        """Change when backups are made and how long new ones are kept."""
        self._backup_admin(admin)
        if scope not in SCOPES:
            raise LookupError("No such backup")
        old, new = self.backup["plans"][scope], check_plan(plan)
        self.backup["plans"][scope] = {**new, "since": now()}
        self.log(admin.username, "backup schedule changed", f"{scope}: " + (", ".join(f"{k}: {old[k]} -> {v}" for k, v in new.items() if old[k] != v) or "nothing new"),
                 category="admin")

    def backups_due(self) -> list[str]:
        """The kinds whose time has come. A time that passed while the server was off counts too, once."""
        out = []
        for scope, plan in self.backup["plans"].items() if self.backup["key"] and self.backup_dir else ():
            error = self.backup_errors.get(scope)
            if not plan["on"] or (error and now() - error["at"] < RETRY):
                continue
            slot = last_slot(plan, now())
            done = max((datetime.fromisoformat(x["made_at"]) for x in self.backup_files() if x["scope"] == scope and x["kind"] == "schedule" and not x["problem"]), default=None)
            if slot >= plan["since"] and (done is None or done < slot):
                out.append(scope)
        return out

    def backup_late(self, scope: str) -> bool:
        """Is the schedule on, but the newest good backup older than it should be, with some hours to spare?"""
        plan = self.backup["plans"][scope]
        if not plan["on"]:
            return False
        newest = max((datetime.fromisoformat(x["made_at"]) for x in self.backup_files() if x["scope"] == scope and not x["problem"]), default=plan["since"])
        return now() - newest > timedelta(hours=EVERY[plan["every"]] + 3)

    # ---- making and finding
    def _seal_key(self) -> backup_file.SealKey:
        """The key for new files."""
        k = self.backup["key"]
        if not k:
            raise ValueError("Make a recovery key first")
        return backup_file.SealKey(k["public"], self.keys.active.decrypt(k["signer_enc"], f"backup_key.signer_enc:{k['ref']}"))

    def backup_files(self) -> list[dict]:
        """The files in the folder, newest first. An empty list when there is no folder or it cannot be read."""
        known = {k["key_id"]: k["verifier"] for k in [*self.backup["old_keys"], *([self.backup["key"]] if self.backup["key"] else [])]}
        try:
            return find_files(self.backup_dir, known, self._backup_seen) if self.backup_dir else []
        except OSError:
            return []

    def backup_path(self, file_id: str) -> tuple[Path, dict]:
        """A file that is whole and ours, by its id. Raises LookupError."""
        x = next((x for x in self.backup_files() if x["id"] == file_id and not x["problem"]), None)
        if not x:
            raise LookupError("No such backup")
        return self.backup_dir / x["name"], x

    def make_backup(self, scope: str, kind: str = "schedule", admin=None) -> dict:
        """Make a backup now. kind: 'schedule', 'manual' or 'before_restore'. Raises ValueError, also when the disk says no."""
        from .backup_state import dump
        if admin:
            self._backup_admin(admin)
        if scope not in SCOPES:
            raise LookupError("No such backup")
        who = admin.username if admin else "system"
        if not self.backup_dir:
            raise ValueError("No folder for backups is set up on the server (SISAL_BACKUP_DIR)")
        key = self._seal_key()
        if not self._backup_lock.acquire(blocking=kind == "before_restore"):
            raise ValueError("A backup is being made right now")
        try:
            if kind == "manual" and any(x["kind"] == "manual" and x["scope"] == scope and now() - datetime.fromisoformat(x["made_at"]) < PAUSE for x in self.backup_files()):
                raise ValueError("One was made less than a minute ago")
            header = new_header(scope, kind, self.backup["plans"][scope]["keep_days"], who)
            try:
                content = dump(self, scope)
                path = write_file(self.backup_dir, key, header, lambda w: w.write(content))
            except Exception as e:                  # whatever it is, it must show on the page and in the log
                log.exception("The backup failed")
                why = str(e) if isinstance(e, BackupError) else e.strerror or type(e).__name__ if isinstance(e, OSError) else type(e).__name__
                self.backup_errors[scope] = {"at": now(), "error": why}
                self.log(who, "backup failed", f"{scope}: {why}", category="system", result="failed")
                raise ValueError(f"The backup could not be made: {why}") from None
            self.backup_errors.pop(scope, None)
            self.log(who, "backup made", f"{scope}, {header['id']}, {path.stat().st_size} bytes, key {key.key_id}", category="system")
            return next(x for x in self.backup_files() if x["id"] == header["id"])
        finally:
            self._backup_lock.release()

    def delete_old_backups(self) -> int:
        """Every hour: delete the files whose time is up. Returns how many."""
        if not self.backup_dir or not self.backup_dir.is_dir():
            return 0
        gone = delete_old(self.backup_dir, self.backup_files())
        for i in gone:
            self.log("system", "old backup deleted", i, category="system")
        return len(gone)

    # ---- restore
    def _read_backup(self, file_id: str, recovery_key: str) -> tuple[dict, dict]:
        """Decrypt a file. Returns its content and its row in the list."""
        from .backup_state import parse
        path, x = self.backup_path(file_id)
        with open(path, "rb") as f:
            state = parse(b"".join(backup_file.contents(f, recovery_key)))
        if state["scope"] != x["scope"]:
            raise BackupError("The backup is damaged")
        return state, x

    def try_backup(self, admin, file_id: str, recovery_key: str, accounts_too: bool = False) -> dict:
        """Open a backup and say what a restore would do. Changes nothing. Also the way to test that the recovery key works."""
        from .backup_state import plan
        self._backup_admin(admin)
        state, _ = self._read_backup(file_id, recovery_key)
        with self._lock:
            summary = plan(self, state, accounts_too)[1]
        self.log(admin.username, "backup tested", f"{state['scope']}, {file_id}", category="admin")
        return summary

    def waiting_restore(self) -> dict | None:
        """The restore that waits for a second admin, if it still counts."""
        if not self._still_admin(self.backup_request):
            self.backup_request = None
        return self.backup_request

    def ask_restore(self, admin, file_id: str, reason: str, accounts_too: bool) -> dict:
        """Ask for a restore. Another admin carries it out."""
        self._backup_admin(admin)
        if len(reason.strip()) < 10:
            raise ValueError("State a reason of at least 10 characters")
        if self.waiting_restore():
            raise ValueError("Another restore is already waiting")
        _, x = self.backup_path(file_id)
        self.backup_request = {"id": self.next_id(), "file": x["id"], "scope": x["scope"], "made_at": x["made_at"], "key_id": x["key_id"], "accounts_too": accounts_too,
                               "reason": reason.strip(), "by": admin.username, "person_id": admin.person_id, "at": now(), "until": now() + WAIT}
        self.log(admin.username, "restore asked for", f"{x['scope']}, {file_id}" + (", with sign-in methods and admin rights" if accounts_too else ""), category="admin")
        return self.backup_request

    def _restore_request(self, request_id: int) -> dict:
        """The restore that waits. Raises LookupError."""
        q = self.waiting_restore()
        if not q or q["id"] != request_id:
            raise LookupError("No such restore is waiting")
        return q

    def drop_restore(self, admin, request_id: int) -> None:
        """Say no to a restore. The asker can too."""
        self._backup_admin(admin)
        q = self._restore_request(request_id)
        self.backup_request = None
        self.log(admin.username, "restore dropped", f"{q['scope']}, {q['file']}, asked by {q['by']}", category="admin")

    def restore_backup(self, admin, request_id: int, recovery_key: str) -> dict:
        """The second admin carries out the restore. A full backup is made first, so that it can be undone; if that fails,
        nothing happens. The view then signs everybody out."""
        from .backup_state import commit, plan
        self._backup_admin(admin)
        q = self._restore_request(request_id)
        if q["person_id"] == admin.person_id:
            raise PermissionError("Another admin must carry out the restore")
        state, _ = self._read_backup(q["file"], recovery_key)
        before = self.make_backup("full", "before_restore")      # outside the lock, which a scheduled backup may be waiting for
        with self._lock:
            self._restore_request(request_id)       # the same answer twice finds nothing the second time
            new, summary = plan(self, state, q["accounts_too"])
            commit(self, new, state)
            self.backup_request = None
        self.log(admin.username, "backup restored", f"{q['scope']}, {q['file']} from {q['made_at']}, asked by {q['by']}"
                 + (", with sign-in methods and admin rights" if q["accounts_too"] else "") + f"; the state before is {before['id']}", category="admin")
        return summary
