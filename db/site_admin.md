# site_admin.sql

The rules behind the site's own admin pages: who may sign in there, what they may stop, and a log of what they did. The pages are in [SITE_ADMIN.md](../web/docs/SITE_ADMIN.md).

| | |
|---|---|
| Runs in | **Each site's own database**, never in the central one |
| Needs | [site_database](site_database.md), then [site_offline_local](site_offline_local.md) |
| Other side | [site_staff](site_staff.md) in the central database |

**Nothing here can open a door that central did not allow.** Staff can stop a card or a person, and take back a stop that was made here. The one exception, visitor cards, is in [site_visitors](site_visitors.md).

## What it creates

| Table | Purpose |
|---|---|
| `staff` | Who may sign in, with the role `admin` or `issuer` and an end date. From central, and replaced by every package |
| `local_door`, `local_card_no` | What doors and cards are called. From central. No names of people |
| `staff_passkey` | One passkey each, for this host name only. It goes when the person leaves `staff` |
| `staff_code` | One-time codes to register a passkey: hashed, 30 minutes, five tries |
| `staff_event` | What staff did, chained with hashes as `site_event` is. It cannot be changed or deleted |
| `staff_now` (view) | Those in `staff` whose right has not ended and who are not stopped here |

| Function | Who | Purpose |
|---|---|---|
| `stop_card(by, card, reason)` | Issuer, admin | Counts at the next door. No sync removes it |
| `lift_card_stop(by, card, reason)` | Admin | Only a stop that was made here. What central has ended stays shut |
| `stop_person(by, card, reason)`, `lift_person_stop(by, person, reason)` | Admin | Every card of the holder. The person is pointed out by a card, since the site has no names |
| `ask_sync(by)` | Issuer, admin | Asks the site program to call central now |
| `add_staff_code(by, staff, hash, id_check)` | Admin | A code for a colleague, after an ID check. Never for oneself |
| `add_server_code(username, hash)` | Owner of the database | The first code, or when no admin can sign in |
| `use_staff_code`, `save_passkey`, `use_passkey` | The web server | Sign-in. `use_passkey` is false when the counter of the key went backwards |
| `add_staff_event(who, what, detail)`, `first_broken_staff_event()` | | Write the log, and find the first faulty entry |

Nobody can stop themselves, start their own card again, or make a code for themselves. Someone who is stopped here can no longer sign in here either.

## The role `site_web`

The web server signs in as a member of `site_web`. It can read, and call the functions above, and **nothing else**: it writes to no table, cannot apply a package and cannot make a server code. So a fault in the pages cannot give anybody access. `EXECUTE` is taken from `PUBLIC` for every function in the database.

The script makes the role if it is missing, which needs `CREATEROLE`. Otherwise, let a superuser run `CREATE ROLE site_web NOLOGIN` first. The set-up script for site servers does.

## What it replaces

`apply_package()` is renamed `apply_rights()` and wrapped, so that the lists above come in the same transaction as the rights. A package without `site_admin` changes nothing here, so an older central server locks nobody out.

## Helpers

`need_staff`, `need_reason` (5 to 200 characters), `card_person`, `card_name` and `staff_event_hash`.
