# release_integrity.sql

Signed releases with the checksum of every page and code file, and the result of each check against them. SISAL warns its admins when its files are not the ones that were released.

| | |
|---|---|
| Runs in | Central database, script 32 |
| Needs | [security_log](security_log.md) and [sites](sites.md) |
| Same rules in the app | [`web/sisal_web/integrity.py`](../web/sisal_web/integrity.py), which does the comparison |
| Background | [Signed releases](../web/docs/RELEASES.md): the whole chain, and what it cannot see |

```bash
psql -v ON_ERROR_STOP=1 -d sisal -f release_integrity.sql
```

## What it creates

| Object | Purpose |
|---|---|
| `app_release` | The signed lists, byte for byte as they were signed. The one with the highest `id` is the one that should be running. Cannot be changed or removed |
| `release_check` | Each check: time, status, version, and the files that were changed, missing or added. Cannot be changed, and is kept as long as the security log |

| Function | Who |
|---|---|
| `add_release(body, signature)` | **Only the owner of the tables**, when a release is installed |
| `save_release_check(status, version, files, problem, names)` | `app_sync`, `app_admin`. Anything but `ok` also goes to the security log |
| `delete_old_release_checks()` | `app_sync`, every night |

`app_admin` and `app_sync` can read the releases. Reading the checks needs the right `log` `read` everywhere.

| Status | Meaning |
|---|---|
| `ok` | Every file matches the newest release |
| `changed` | Files are changed, missing or added |
| `old` | The files match an older release than the newest |
| `no_release` | Nothing is registered |
| `bad_signature` | The newest list is not signed with the release key |

## Register a release

As the owner of the tables, in the folder of the release:

```bash
psql -v ON_ERROR_STOP=1 -d sisal -v body="$(base64 -w0 release.json)" -v sig="$(base64 -w0 release.json.sig)" <<'SQL'
SELECT add_release(decode(:'body', 'base64'), decode(:'sig', 'base64'));
SQL
```

## Rules worth knowing

- **The database does not check the signature.** PostgreSQL has no function for Ed25519. The app does it at every check, with a public key from a file on the server. So a false list in the database raises an alarm instead of hiding a change.
- **Only forward.** A release that was made before the newest one is refused. To go back, sign the old code as a new version.
- The triggers stop the owner too, but a superuser can turn them off. They still cannot sign.
- `save_release_check()` believes the app. Somebody who controls the app can save `ok`; that is why the alarm also needs an outside check, see [what it cannot see](../web/docs/RELEASES.md#what-it-cannot-see).

Tests: [`tests/test_release_integrity.py`](tests/test_release_integrity.py).

## Known gaps

- The application does not call these functions yet. That comes with `PgRepo`. Until then it reads the list from a folder, and keeps the results in memory.
