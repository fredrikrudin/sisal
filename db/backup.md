# backup.sql

When the full backup of the database is made, how long it is kept, and how each one went. The backup itself is made by a program outside the database, [`backup_db.py`](../web/sisal_web/backup_db.py).

| | |
|---|---|
| Runs in | Central database, script 31 |
| Needs | [admin_accounts](admin_accounts.md), [security_log](security_log.md) and [sites](sites.md). **Set `app.actor_id` first**, or the script fails |
| Next | [release_integrity](release_integrity.md) |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f backup.sql
```

## How it works

```mermaid
sequenceDiagram
  participant T as Timer, every 10 minutes
  participant P as backup_db.py (sisal_backup)
  participant D as Database
  participant F as Backup folder
  T->>P: tick
  P->>D: backup_policy, backup_run: is it time?
  P->>D: pg_dump, through a pipe
  P->>F: compressed, encrypted and signed file, read back and checked
  P->>D: log_backup()
```

The server has the public half of the recovery key and a signing key. It can make backups, but **not read them**. The format is described in [web/README.md](../web/README.md#backup-and-restore).

## What it creates

| Object | Purpose |
|---|---|
| `backup_policy` | One row: on or off, how often, at what time (Swedish time) and for how many days |
| `backup_run` | One row for each try: time, id of the file, which recovery key, size, or the error |
| `app_backup` | Role for the backup program. Reads every table |

## Functions

| Function | Who |
|---|---|
| `set_backup_policy(enabled, every, at, weekday, keep_days)` | `app_admin`, admins of every site. `every` is `6h`, `12h`, `day` or `week` |
| `backup_late()` | `app_admin`, admins of every site. True when the latest good backup is more than three hours late |
| `log_backup(file_id, key_id, size, error)` | `app_backup`. Also writes to the security log |

## Set-up

1. **Login.** `pg_dump` must read every row, and the right to pass row-level security cannot come from a role. Without it `pg_dump` stops, and leaves nothing out in silence.

   ```sql
   CREATE ROLE sisal_backup LOGIN BYPASSRLS IN ROLE app_backup;
   ```

   Give it a client certificate of its own, and a line in `pg_hba.conf` as in [postgresql.md](../web/deploy/postgresql.md). This login can read the whole database, so **never give it to the web app**.
2. **User and folder** on the server, for this program only:

   ```bash
   useradd --system sisal-backup
   install -d -m 700 -o sisal-backup /var/backups/sisal /etc/sisal/backup
   ```
3. **Recovery key.** Two people do this together. It is shown once: print it, and lock it in two places away from the server.

   ```bash
   cd /opt/sisal-web && sudo -u sisal-backup .venv/bin/python -m sisal_web.backup_db new-key /etc/sisal/backup/key.json
   ```
4. **Timer.** Copy [`sisal-backup.service` and `sisal-backup.timer`](../web/deploy/systemd), fill in `/etc/sisal/backup.env`, and run `systemctl enable --now sisal-backup.timer`.
5. **A copy somewhere else.** Let another server fetch the files, so that whoever takes over this one cannot delete them all.
6. **Try a restore** now, and then once or twice a year.

The backup does not have the private key at `SISAL_DATA_KEY_BASE`, nor its passphrase. Without them names, personnummer and pictures in a restored database cannot be read. **Keep a copy of both in the safe.**

## Restore

As the owner of the tables, into a new database. The file is checked before anything is written, and it is all or nothing.

```bash
createdb -T template0 sisal_new
cd /opt/sisal-web && .venv/bin/python -m sisal_web.backup_db restore /var/backups/sisal/sisal-full-….sisalbackup sisal_new
```

On a new server, first create the roles (`app_user`, `app_admin`, `app_sync`, `app_scan`, `app_api`, `app_backup` and the logins). A backup of one database does not have them.

> **Old data opens doors.** Cards, blocks and admin rights are as they were when the backup was made. Before anyone uses the database, go through the copy of the security log on the log server from that time on, and end or block again what was stopped since. Disconnect the [quick login screens](quick_login.md) and connect them again, since a computer that was connected then would be connected now. The restore in the web app does this by itself, this one does not.

## Good to know

- `pg_dump` and `pg_restore` must be at least as new as the server.
- A failed try is made again after an hour. `tick` catches up one missed time, not all of them.
- A new recovery key: make a new key file, and copy the old key's id and public signing key into `"old"` in it, so that `check` recognises older files and they are deleted in time.

## Known gaps

- **Only the full backup.** The separate backup of settings and accounts that the web app has needs `PgRepo` first.
- The page Settings > Backup does not show or change this table until `PgRepo` exists.
- [Tested](tests/README.md) on every change, with a real backup and restore on PostgreSQL 15 and 16.
