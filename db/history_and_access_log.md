# history_and_access_log.sql

Gives every table a public UUID and records every change in a log that the application cannot skip.

| | |
|---|---|
| Runs in | Central database, script 1 of 21 |
| Needs | The base schema and `stamp_row()` (see [README](README.md#what-the-base-schema-must-provide)) |
| Next | [locations_and_access_points](locations_and_access_points.md) |

## What it creates

| Object | Purpose |
|---|---|
| `public_ref` on 26 base tables | A UUID that is safe to show outside the database. Internal numeric ids never leave it. `person.public_id` is renamed to `public_ref`. |
| `change_history` | One row per insert or update: table, row UUID, changed fields, old and new values, who and when. |
| `access_log` | One row when an access right is granted, changed or revoked. |
| `log_change()` | Trigger function that writes `change_history`. |
| `log_access()` | Trigger function that writes `access_log`, on `access_right`. |

## Rules worth knowing

- **Who did it comes from `app.actor_id`.** The application sets it in each transaction. An unknown actor makes the whole change fail, so nothing is anonymous.
- **Encrypted values are never copied to the history.** The history shows that `name_enc` changed, but not its value. The list of secret fields here is fixed; `holder_identities.sql` replaces it with a pattern.
- **Updates that change nothing are not logged.**
- **`DELETE` is not logged.** The design is to revoke or end rows, not delete them. No trigger here covers deletes.
- The logs hold UUIDs, not foreign keys, so a log row survives whatever happens to the row it describes.

## Access

`PUBLIC` has no rights on the two logs. `data_access_rights.sql` later lets `app_user` read them, limited by row rules on the `log` data class.

## Changed later by

| Object | Replaced in |
|---|---|
| `change_history`, `access_log` | [security_log](security_log.md) stops every change and early deletion, also by the owner |
| `log_change()` | [holder_identities](holder_identities.md) |
| `log_access()`, `access_log` | [locations_and_access_points](locations_and_access_points.md) adds the place |
| `access_log` | [service_layer](service_layer.md) and [access_groups_and_site_sync](access_groups_and_site_sync.md) add service roles and groups |

## Example: the history of one row

```sql
SELECT changed_at, operation, changed_fields, old_values, new_values, actor_ref
  FROM change_history WHERE row_ref = '<public_ref of the row>' ORDER BY changed_at;
```
