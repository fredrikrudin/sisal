# site_database.sql

The database at each site. It lets doors decide locally, also when the connection to central is down.

| | |
|---|---|
| Runs in | **Each site's own database**, never in the central one |
| Needs | Nothing else. PostgreSQL 13 or later |
| Other side | [site_attach](site_attach.md), [cards_to_doors](cards_to_doors.md) and [sync_roles_and_priorities](sync_roles_and_priorities.md) in the central database |

## What it creates

| Object | Purpose |
|---|---|
| `site_config` | One row: which site this is, the primary's term, the version and when central made it. |
| `local_right` | Who may pass which door, with factors and offline limit. |
| `local_card` | Cards that are valid. All others are refused. |
| `local_block`, `local_card_block` | People and cards stopped by the guard here, and by whom (`made_by`). **A sync never removes these.** |
| `site_link` | One row: this server's name, the address it calls, and how the last tries went. Set `sync_wanted` to `now()` to sync at once. |
| `site_event` | The site's own log, chained with hashes. It cannot be updated or deleted. |

| Function | Purpose |
|---|---|
| `check_card(door, card, extra)` | The whole door decision. Always logs. |
| `apply_package(package)` | Applies a package from central. |
| `site_report()` | What the site has, for central to compare: version, number of rights and cards, a digest of the rows, and the last event of the log. No names. |
| `add_event(...)`, `event_hash(...)` | Add to the log chain. |
| `first_broken_event()` | The first faulty event, or empty if the log is intact. |

## First setup

The set-up script from **Settings > Sites > Attach a server** does everything, and `tools/sisal_site.py` then keeps the site up to date. See [SITE_SERVER.md](../web/docs/SITE_SERVER.md). By hand:

```sql
INSERT INTO site_config (site_ref) VALUES ('<public_ref of the site in central>');
```

Then ask central for a full package (`since` 0).

The other scripts for a site run after this one, in this order: [site_offline_local](site_offline_local.md), [site_admin](site_admin.md) and [site_visitors](site_visitors.md). The program adds those that are missing when it attaches a server.

## The door decision

`check_card()` tests in this order and returns the first that fits. **Only `allow` opens the door.** Any other answer, or an error, keeps it locked.

| Result | Meaning |
|---|---|
| `not_genuine` | The reader could not prove that the card is genuine (`card` is empty) |
| `card_blocked` | The guard has stopped this card |
| `card_not_valid` | The card is not in the list from central |
| `card_expired` | Outside the card's dates |
| `blocked` | The guard has stopped this person |
| `no_right` | No right to this door now |
| `data_too_old` | The site has been offline longer than the zone allows |
| `more_factors` | A PIN or biometrics is also needed |
| `allow` | Open |

The card itself counts as one factor. `extra` lists others already proven: 2 for a PIN, 3 for biometrics. These codes are **not** the same as in `open_admin_session()`, where 1 is something you know and 2 something you have.

## Applying a package

**The application must verify the signature first**, with `verify_package()` in [`tools/sisal_keys.py`](../tools/sisal_keys.py). `apply_package()` does not check it. It then refuses a package that is for another site, from an old primary, older than the last one, or that starts from the wrong version. On "wrong starting point", ask again from the version in the message.

## The log chain

Each event's hash includes the previous one, so a changed or removed event breaks the chain. Someone who can rewrite the whole table could also rebuild the chain. That is why the site sends a seal (last number and hash) to central, where `receive_seal()` compares it.

`check_card()` is replaced by [site_offline_local](site_offline_local.md), which adds one more answer, `clock_wrong`. Run that script right after this one.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `protect_event()` | Trigger on `site_event`: refuses updates and deletes |
