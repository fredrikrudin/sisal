# site_attach.sql

Attaches a new site server step by step: a one-time code, checks, the server's own number, and a second admin. It replaces `add_site()`, which took any key.

| | |
|---|---|
| Runs in | Central database, script 34 |
| Needs | [release_integrity](release_integrity.md) and everything before it. Every site needs the [site_database](site_database.md) of the same release |
| Used by | The wizard under **Settings > Sites**, described in [SITE_SERVER.md](../web/docs/SITE_SERVER.md) |

> The web app has the same rules in `sisal_web/site_link.py` and does not use this script yet.

## How it works

```mermaid
stateDiagram-v2
  direction LR
  [*] --> waiting: start_site_attach()
  waiting --> checked: every check passed
  waiting --> failed: a check failed
  failed --> checked: run again
  checked --> confirmed: the number is right
  confirmed --> approved: another admin
  approved --> attached: first sync is right
  attached --> [*]
```

An attach that is not approved can also end as `dropped` or, when its time is up, `expired`. The code lives for one hour. After the checks there are 24 hours for the number, and then 24 for the approval.

**Before the approval a server learns nothing.** It gets a signed test package without anyone in it.

## What it creates

| Object | Purpose |
|---|---|
| `site_attach` | One row for each try: site, name, state, who started and approved, the server's key and address, and the checks. The code is kept only as a hash |
| `site_node.code` | The server's name, for example `west-1` |
| `site_node.confirmed` | The last version that the site has proved it holds |
| `site_node.seen_at`, `synced_at` | The last signed message, and when the site last had exactly what central sent |

Only one attach at a time can be open for a site, or for a name.

## Functions

| Function | Who |
|---|---|
| `start_site_attach(location, code, code_hash)` | `app_admin` with the `sync` right everywhere |
| `confirm_site_attach(id, number)` | The admin who started. Returns false when the number is wrong, and logs it |
| `approve_site_attach(id, priority)` | **Another** admin. Makes the row in `site_node` and queues a full sync |
| `drop_site_attach(id)` | `app_admin`. Before the approval only: after it, use `set_site()` |
| `site_attach_hello(code_hash, code, public_key, address)` | `app_sync`. The server's first call. Ties the code to its key and returns the test package, or `error` |
| `save_site_checks(id, public_key, checks)` | `app_sync`. All ten must be there, each `pass` or `warn` |
| `site_seen(site)` | `app_sync`. Notes a signed message |
| `site_synced(site, report)` | `app_sync`. Compares `site_report()` from the site with what central sent. The first time it is right, the server is attached |

## Good to know

- **The application checks every signature** before it calls these functions, since PostgreSQL has no function for it. It also decides each check from the facts that the server sent.
- **A code that is used by two servers fails the attach**, also when the first one was the right one. Start again.
- **`app_admin` cannot read the server's key**, so the page cannot show the number that the admin should get from the server's own screen.
- **The digest** in `site_digest()` and in `site_report()` must be written the same way. A test compares them.
- `site_synced()` also passes the seal of the site's log to `receive_seal()`. A log that has become shorter stops the sync.
- `add_site()` can now only be called by the owner of the tables.
- Every step is in the security log.

## Helpers

| Name | Purpose |
|---|---|
| `log_attach()` | Writes a step to the security log |
| `expire_attaches()` | Ends those whose time is up |

## Known gaps

- An approved server that never fetches its first package stays `approved`. Retire the site with `set_site()`.
- A site that has had a server cannot get another one here. Changing to a new server is not built.
