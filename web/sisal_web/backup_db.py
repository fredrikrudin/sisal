"""Full backup and restore of the PostgreSQL database. A program of its own, with its own user on the server and in the database:
the web app must not be able to read every row, or to replace the tables.

    python -m sisal_web.backup_db new-key  KEYFILE         once: shows the recovery key, and saves what the program needs
    python -m sisal_web.backup_db tick                     from a timer: makes the backup if its time has come (db/backup.sql)
    python -m sisal_web.backup_db now                      makes one now
    python -m sisal_web.backup_db check    FILE            is it whole, and ours? Needs no recovery key
    python -m sisal_web.backup_db test     FILE            opens it with the recovery key and reads it to the end
    python -m sisal_web.backup_db restore  FILE DATABASE   into an EMPTY database, as the owner of the tables

tick and now read SISAL_DB_*, SISAL_BACKUP_DIR and SISAL_BACKUP_KEY_FILE from the environment. restore connects as psql does
(PGHOST, PGUSER and so on). The recovery key is asked for and never read from the command line, where others could see it.

pg_dump and pg_restore must be at least as new as the server. Their data goes through a pipe, so nothing is ever on the disk
without encryption. The file format is in backup_file.py. Set-up: db/backup.md.
"""
from __future__ import annotations

import getpass
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import backup_file, backups
from .backup_file import BackupError, b64, unb64
from .config import Settings

BLOCK = 256 * 1024


# ------------------------------------------------------------------ the key file
def new_key(path: str) -> str:
    """Make a recovery key and return it. The key file gets the public half and the signing key, and never replaces another file."""
    text = backup_file.new_recovery_key()
    key = backup_file.seal_key(text)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"key_id": key.key_id, "public": b64(key.public), "signer": b64(key.signer), "old": {}}, f)
    return text


def read_key(path: str | None) -> tuple[backup_file.SealKey, dict[str, bytes]]:
    """The key for new files, and the public keys that recognise ours, by key_id. "old" in the key file can hold the public
    signing keys of earlier ones."""
    if not path:
        raise BackupError("SISAL_BACKUP_KEY_FILE is not set")
    if os.stat(path).st_mode & 0o077:
        raise BackupError("Others can read the key file (chmod 600)")
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    key = backup_file.SealKey(unb64(d["public"]), unb64(d["signer"]))
    return key, {key.key_id: key.verifier, **{k: unb64(v) for k, v in d["old"].items()}}


# ------------------------------------------------------------------ backup
def _connect(s: Settings):
    """A connection as the backup login: TLS 1.3 and a verified server, as for the web app."""
    import psycopg
    from .db import conninfo
    return psycopg.connect(conninfo(s, s.db_user_backup), autocommit=True)


def _dump(s: Settings, w: backup_file.Writer) -> None:
    """Send the output of pg_dump into the file. Raises BackupError if pg_dump does not end well, so half a dump is never kept."""
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    from .db import conninfo
    c = conninfo_to_dict(conninfo(s, s.db_user_backup))
    env = {**os.environ, **({"PGPASSWORD": c.pop("password")} if "password" in c else {})}       # not in the list of processes
    c.pop("options")                               # the web app's time limits
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(["pg_dump", "--format=custom", "--compress=0", "--no-password", "--dbname", make_conninfo("", **c)],
                             stdout=subprocess.PIPE, stderr=err, env=env)
        try:
            while data := p.stdout.read(BLOCK):
                w.write(data)
        except BaseException:
            p.kill()
            raise
        finally:
            p.stdout.close()
            p.wait()
        if p.returncode:
            err.seek(0)
            sys.stderr.write(err.read().decode(errors="replace"))
            raise BackupError(f"pg_dump failed ({p.returncode})")


def make(s: Settings, keep_days: int, kind: str) -> dict:
    """Make one backup, and delete those whose time is up. Returns the header, with the size."""
    folder = Path(s.backup_dir) if s.backup_dir else None
    if problem := backups.folder_problem(folder):
        raise BackupError(problem)
    key, known = read_key(s.backup_key_file)
    header = backups.new_header("full", kind, keep_days, "system")
    path = backups.write_file(folder, key, header, lambda w: _dump(s, w))
    backups.delete_old(folder, backups.find_files(folder, known, {}))
    return {**header, "key_id": key.key_id, "size": path.stat().st_size}


def run(s: Settings, only_if_due: bool) -> str:
    """Make a backup and write down how it went. With only_if_due the schedule in the database decides."""
    with _connect(s) as con:
        on, every, at, weekday, keep_days, since = con.execute("SELECT enabled, every, at_time, weekday, keep_days, since FROM backup_policy").fetchone()
        if only_if_due:
            slot = backups.last_slot({"every": every, "at": f"{at:%H:%M}", "weekday": weekday}, backups.now())
            good, failed = con.execute("SELECT max(at) FILTER (WHERE ok), max(at) FILTER (WHERE NOT ok) FROM backup_run").fetchone()
            if not on or slot < since or (good and good >= slot) or (failed and backups.now() - failed < backups.RETRY):
                return "Nothing to do"
    try:
        h = make(s, keep_days, "schedule" if only_if_due else "manual")
    except Exception as e:
        why = str(e) if isinstance(e, BackupError) else type(e).__name__
        with _connect(s) as con:                    # a new connection: the dump may have taken hours
            con.execute("SELECT log_backup(NULL, NULL, NULL, %s)", (why,))
        raise
    with _connect(s) as con:
        con.execute("SELECT log_backup(%s, %s, %s, NULL)", (h["id"], h["key_id"], h["size"]))
    return f"Backup {h['id']} made, {h['size']} bytes, key {h['key_id']}"


# ------------------------------------------------------------------ restore
def restore(path: str, database: str, recovery_key: str) -> None:
    """Put a backup into an empty database, all or nothing. The roles (app_user and the others) must exist."""
    import psycopg
    with psycopg.connect(dbname=database) as con:
        if con.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public'").fetchone()[0]:
            raise BackupError("The database is not empty. Restore into a new one, check it, and then change over")
    with open(path, "rb") as src, tempfile.TemporaryFile() as f:      # a copy of the encrypted file that nobody can change meanwhile
        shutil.copyfileobj(src, f)
        if backup_file.read_header(f)["scope"] != "full":
            raise BackupError("Only a full backup can be put in a database")
        p = subprocess.Popen(["pg_restore", "--single-transaction", "--exit-on-error", "--no-password", "--dbname", database], stdin=subprocess.PIPE)
        try:
            for data in backup_file.contents(f, recovery_key):
                p.stdin.write(data)
            p.stdin.close()
        except BrokenPipeError:                     # pg_restore has stopped, and says why itself
            pass
        except BaseException:
            p.kill()                                # everything is one transaction, so nothing stays
            raise
        finally:
            p.wait()
    if p.returncode:
        raise BackupError("pg_restore stopped. Nothing was restored")


def main(a: list[str]) -> str:
    """Run one command, and return what to say."""
    s = Settings.from_env()
    ask = lambda: getpass.getpass("Recovery key: ")
    if a[:1] == ["new-key"] and len(a) == 2:
        return f"{new_key(a[1])}\n\nThis is the recovery key. It is shown only now, and without it no backup can be read.\nPrint it and lock it in two places away from the server."
    if a in (["tick"], ["now"]):
        return run(s, a == ["tick"])
    if a[:1] in (["check"], ["test"]) and len(a) == 2:
        with open(a[1], "rb") as f:
            if a[0] == "test":
                return f"The key works, and the backup is whole: {sum(map(len, backup_file.contents(f, ask())))} bytes"
            h, known = backup_file.read_header(f), read_key(s.backup_key_file)[1]
            if h["key_id"] not in known:
                raise BackupError(f"Made with another key: {h['key_id']}")
            backup_file.verify(f, known[h["key_id"]])
            return f"The backup is whole. Made {h['made_at']}, needs the recovery key {h['key_id']}"
    if a[:1] == ["restore"] and len(a) == 3:
        restore(a[1], a[2], ask())
        return "Restored. Before anyone uses it: block again what was blocked or ended after the backup, see db/backup.md"
    sys.exit(__doc__)


if __name__ == "__main__":
    try:
        print(main(sys.argv[1:]))
    except Exception as e:                          # one line for the journal, also for an error from the database
        sys.exit(f"STOPPED: {e if isinstance(e, (BackupError, OSError)) else f'{type(e).__name__}: {e}'}".strip())
