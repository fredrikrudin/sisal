# access_groups_and_site_sync.sql

Groups that open many doors at once, blocks, and the sync of rights to each site's own database.

| | |
|---|---|
| Runs in | Central database, script 8 |
| Needs | [data_access_rights](data_access_rights.md) |
| Other side | [site_database](site_database.md), in every site's own database |
| Next | [sync_roles_and_priorities](sync_roles_and_priorities.md) |

## Access groups

| Object | Purpose |
|---|---|
| `zone.explicit_only`, `min_factors`, `max_offline` | High security: must be named, needs more factors, shorter time offline. |
| `label`, `location_label`, `access_point_label` | Free tags, for example "blue parking". |
| `access_group`, `access_group_rule`, `access_group_member` | The group, its include and exclude rules, and its members. |
| `rule_matches()` | Does one rule match one door? |
| `access_group_door` (view) | The doors each group opens. Use it as a preview before changing a rule. |
| `door_right` (view) | **Every valid way through every door**, from direct rights and groups. Everything else reads this. |

Every field that is filled in on a rule must match. Any include opens, and any exclude closes, within that group only. Another right can still open the same door. A zone with `explicit_only` opens only when an include rule names that zone or door.

New doors that match a rule join the group automatically.

## Blocks

`person_block` stops a person everywhere. `door_right` leaves blocked people out. `block_person(person, reason)` adds the block and prepares every enabled site.

## Sync to sites

| Object | Purpose |
|---|---|
| `site_node` | A site with its own database, its public key and its current version. |
| `site_state` | What the site should have right now. |
| `site_change` | What changed in each version. Empty `row_data` means remove. |
| `prepare_site(site)` | Compares the rules with `site_state` and stores only the difference as a new version. |
| `fetch_package(site, since)` | Returns the changes since the version the site has. The application signs the result. |
| `site_log_seal`, `receive_seal()` | Number of events and last hash of the site's log. Raises an error if the log became shorter or changed. |
| `site_log_request` | Request to read a site's log from outside. Needs a reason and a second person. |

The site's log itself never leaves the site.

## Access

`app_sync` may call `fetch_package()`, `receive_seal()` and `has_access()`.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `check_group_member()` | Trigger: nobody approves their own membership, and a membership can only be shortened or revoked |
| `log_group_access()` | Trigger: writes `access_log` when someone joins or leaves a group |

## Known gaps

- `block_person()` is only for the owner. Admins use `set_block()` in [sites](sites.md).
- The access group tables have no grants, so the application cannot read or change groups yet.

## Changed later by

| Object | Replaced in |
|---|---|
| `fetch_package()` | [sync_roles_and_priorities](sync_roles_and_priorities.md) adds the primary's term as a third argument |
| `door_right` | [sites](sites.md) leaves out people who are blocked at the site of the door |
| `prepare_site()` | [cards_to_doors](cards_to_doors.md) also sends cards |
