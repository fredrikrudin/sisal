# security_log.sql

The security log for NIS2: every sign-in, refused attempt, change, admin action and look-up in one chain that shows tampering. It also protects the older logs and sets how long the log is kept.

| | |
|---|---|
| Runs in | Central database, script 23 |
| Needs | [guests](guests.md). It runs after [consent](consent.md), but does not use it. **Set `app.actor_id` first**, or the script fails |
| Same rules in the app | [`web/sisal_web/seclog.py`](../web/sisal_web/seclog.py) computes the same hashes |
| Background | [Security log (NIS2)](../web/docs/SECURITY_LOG.md): the rules, what is logged, and what must be logged outside SISAL |
| Changed later by | [sites](sites.md): each entry says which site it belongs to, and the site's admins can read it |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f security_log.sql
```

## What it creates

| Object | Purpose |
|---|---|
| `log_policy` | One row: `retention_months`, 12 from the start, 6 to 120. After a shortening also the longer time that still counts, and until when. |
| `security_event` | The log. `seq` has no gaps, and `hash` covers the entry and the hash before it. |
| `security_log_state` | One row with both ends of the chain, so that entries missing from the start or the end also show. |
| `trg_protect`, `trg_no_truncate` | On `security_event`, `change_history`, `access_log`, `sensitive_read_log` and `site_admin_log`: no changes, no `TRUNCATE`, and no `DELETE` before the retention time is over. |

| Function | Who |
|---|---|
| `log_security_event(category, event, result, who, ip, portal, detail)` | Every application role. The only way to add an entry |
| `verify_security_log()` | `app_admin`, `app_sync`. The first entry that was changed or removed; empty = the log is whole |
| `set_log_retention(months)` | `app_admin` with the right `admin` `update` everywhere |
| `delete_old_security_log()` | `app_sync`, every night |

Reading `security_event` needs `app_admin` and the right `log` `read` everywhere. Since [sites](sites.md), the right at one site is enough for the entries of that site.

## Rules worth knowing

- **Log a refusal in a transaction of its own.** Otherwise the entry disappears when the refused transaction is rolled back.
- **Never write a name, a personnummer or a secret** in `event`, `who` or `detail`. The log cannot be corrected afterwards.
- `who` is what the application says. The database does not check it.
- Entries are written one at a time: a transaction that has logged holds a lock until it ends. Log last, and keep the transaction short.
- **A shorter retention time waits 30 days** before it deletes anything extra, so that a hijacked admin account cannot wipe its traces.
- The triggers stop the owner of the tables too, but the owner and a superuser can turn them off and rebuild the chain. Only the copy on another server shows that. See [the copy](../web/docs/SECURITY_LOG.md#the-copy-on-another-server).

The hash is the SHA-256 of these values in UTF-8, separated by the character U+001F: previous hash, `seq`, time (`2026-12-23T08:00:00.000000Z`), category, event, result, who, IP, portal, detail and, since [sites](sites.md), the site. The first entry has 64 zeros as the previous hash.

## Every night

```sql
SELECT set_config('app.actor_id', '1', false);
SELECT delete_old_security_log();      -- how many were deleted
SELECT verify_security_log();          -- anything but empty is an incident
```

## How long the other logs are kept

| Log | Kept |
|---|---|
| `security_event`, `sensitive_read_log` | `retention_months`, then deleted by `delete_old_security_log()` |
| `change_history`, `access_log`, `site_admin_log` | Until you delete them. They say who approved what, which may be needed longer than sign-ins. They hold UUIDs and no names. A `DELETE` works only on rows older than the retention time |
| `card_scan`, `mail_log` | Not protected. They hold nothing about who scanned or who got the mail |

## Tested

On 2026-12-23 it ran after all the scripts before it on PostgreSQL 16, on top of a minimal stand-in for the base schema. Changes and deletions were refused for the owner and the application roles, a changed or missing entry was found at the start, in the middle and at the end, four connections wrote at once without gaps, and `seclog.py` accepted the hashes from the database.

## Known gaps

- The application does not call these functions yet. That comes with `PgRepo`.
- `change_history`, `access_log` and `site_admin_log` have no hash chain, so only the triggers protect them.
