# sync_roles_and_priorities.sql

Which central server is in charge, how sites are added, and what is synced first.

| | |
|---|---|
| Runs in | Central database, script 9 |
| Needs | [access_groups_and_site_sync](access_groups_and_site_sync.md) |
| Server setting | `sisal.node = 'central-1'` in `postgresql.conf`, different on each central server |
| Next | [admin_accounts](admin_accounts.md) |

## Primary and standby

| Object | Purpose |
|---|---|
| `central_node` | The central servers, their public keys and takeover order. |
| `central_term` | Each change of primary gets a higher term. Sites refuse packages from an older term. |
| `request_primary(node, reason)` / `approve_primary(term)` | One person asks for the change, **another** approves it. |
| `current_term()` | The term in force. |

`fetch_package()` refuses to run on a server that is not primary. The setting `sisal.node` is not replicated, which is how a standby knows that it is a standby.

First setup, as owner (also at the end of the script):

```sql
INSERT INTO central_node VALUES (1,'central-1','\x...',1), (2,'central-2','\x...',2);
INSERT INTO central_term (term, node_id, reason, started_at) VALUES (1, 1, 'first setup', now());
```

## Adding a site

Use [site_attach](site_attach.md): the server is checked, proves its key, and is approved by a second admin. That also queues a full sync.

`add_site(id, place, public_key, priority)` makes a `pending` site without any checks. After script 34 only the owner of the tables can call it. `set_site(id, status, priority, reason)` still pauses, starts and retires a site.

A site can be `pending`, `active`, `paused` or `retired`. Retired is final. Two sites can never overlap, because every door must belong to exactly one site. Actions are recorded in `site_admin_log`.

## What goes first

| Kind | Order | Longest wait | Queued by |
|---|---|---|---|
| `block` | 1 | none | A new `person_block`, a lost or stolen card |
| `revoke` | 2 | 1 minute | A right that is revoked or shortened |
| `full` | 3 | 10 minutes | A site that becomes active |
| `update` | 4 | 15 minutes | `request_sync()`, a new card |

A worker calls `next_sync_job()`, syncs that site, then calls `finish_sync_job(id)`. Each site has at most one waiting job; a more urgent reason raises it. A job not finished within 2 minutes is handed out again. **The worker itself does not exist yet:** today each site asks by itself, every ten seconds ([SITE_SERVER.md](../web/docs/SITE_SERVER.md)).

New rights do not start a sync by themselves. The site gets them the next time it asks.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `sync_kind` | Table with the kinds, order and longest wait shown above |
| `need_sync_right(action)` | Stops anyone without the `sync` right everywhere, and returns who is acting |
| `check_site_node()` | Trigger: no overlap between sites, no move, no return from retired |
| `queue_revocation()`, `queue_block()` | Triggers that queue a sync when a right ends or a person is blocked |

## Changed later by

[admin_accounts](admin_accounts.md) moves `add_site()`, `set_site()`, `request_primary()` and `approve_primary()` from `app_user` to `app_admin`. [site_attach](site_attach.md) then takes `add_site()` away from it.
