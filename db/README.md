# SISAL database scripts

PostgreSQL 15 or later. Each `.sql` file has an `.md` file with the same name, which explains what it does, how to use it and what to watch out for.

> **Status: prototype.** The scripts depend on a base schema that is described in the design concept but is not yet a file. Every change is [tested](tests/README.md): all scripts run in the order below on PostgreSQL 15 and 18, on top of a minimal stand-in for it, and then the tests check the rules.

## How it fits together

```mermaid
flowchart LR
  user["Customer and user views"] -- app_user --> central
  admin["Admin and settings views"] -- app_admin --> central
  scan["Public scan page"] -- app_scan --> central
  api["API for other systems"] -- app_api --> central
  central[("Central database<br/>scripts 1 to 39")]
  central -- "app_sync: fetch_package(),<br/>blocks first" --> site[("Site database<br/>site_database.sql")]
  site -- "receive_seal():<br/>count and hash of the log" --> central
  site -- "check_card()" --> doors["Door controllers"]
  localstaff["The site's own admin pages"] -- site_web --> site
```

The life of a card, from [issued_cards](issued_cards.md):

```mermaid
stateDiagram-v2
  direction LR
  [*] --> ordered: order_card()
  ordered --> approved: approve_card(), a second person
  approved --> produced: card_produced()
  produced --> active: hand_over_card(), ID check
  ordered --> ended
  approved --> ended
  produced --> ended
  active --> ended: end_card()
  ended --> [*]: card_destroyed()
```

[card_zones](card_zones.md) decides the letters on the card, and [card_scan](card_scan.md) what the QR code shows:

| Zone letters | Scan of an active card | Scan of any other card |
|:---:|:---:|:---:|
| <img src="../docs/card-design/zone-key-a4.png" alt="What the zone letters A to E mean" width="210"> | <img src="../docs/card-design/scan-active.png" alt="Green page: active" width="170"> | <img src="../docs/card-design/scan-not-active.png" alt="Red page: not active" width="170"> |

## Order

Run them in this order, as the owner of the tables. Each script runs in one transaction, so a failure leaves nothing half done. They are written to run **once**; running one again fails on "already exists".

| # | Script | In short |
|---|---|---|
| 1 | [history_and_access_log](history_and_access_log.md) | Public UUIDs, change history, access log |
| 2 | [locations_and_access_points](locations_and_access_points.md) | Places, doors, zone within a place |
| 3 | [service_layer](service_layer.md) | Digital services and their roles |
| 4 | [roles_approval_cost](roles_approval_cost.md) | Role conflicts, approval in steps, cost |
| 5 | [holder_identities](holder_identities.md) | Sign-in identities, Verifiable Credentials |
| 6 | [id06_data](id06_data.md) | ID06 cards and training, for reference |
| 7 | [data_access_rights](data_access_rights.md) | Who may see which data (row-level security) |
| 8 | [access_groups_and_site_sync](access_groups_and_site_sync.md) | Access groups, blocks, sync to sites |
| 9 | [sync_roles_and_priorities](sync_roles_and_priorities.md) | Primary server, adding sites, what syncs first |
| 10 | [admin_accounts](admin_accounts.md) | Separate admin accounts and rights |
| 11 | [issued_cards](issued_cards.md) | Photos and ID cards, from order to destruction |
| 12 | [card_zones](card_zones.md) | Letters and colours on the card |
| 13 | [cards_to_doors](cards_to_doors.md) | Sends valid cards to the sites |
| 14 | [zone_map](zone_map.md) | Map of letters, zones and doors |
| 15 | [card_scan](card_scan.md) | What the QR code shows |
| 16 | [keys_and_certificates](keys_and_certificates.md) | Register of keys |
| 17 | [issuer_role](issuer_role.md) | Guard or helpdesk role, second approver |
| 18 | [directory_links](directory_links.md) | AD, Entra ID and other accounts |
| 19 | [security_reports](security_reports.md) | Notes, reports and held cards |
| 20 | [driver_permit](driver_permit.md) | Driver permits |
| 21 | [guests](guests.md) | Guests, temporary cards, vehicles, e-mail per site |
| 22 | [consent](consent.md) | Consent saved with the card, notice about logging |
| 23 | [security_log](security_log.md) | The security log (NIS2), protection of all logs, retention time |
| 24 | [guest_scan](guest_scan.md) | Check guests in and out by scan, a setting |
| 25 | [card_photo](card_photo.md) | Pictures from a camera or a file, stored or new at reissue |
| 26 | [consent_reply](consent_reply.md) | Consent by replying to an e-mail, a setting |
| 27 | [sites](sites.md) | Settings, zones, blocks, log, e-mail and admins per site |
| 28 | [issuing_schedule](issuing_schedule.md) | Timetable for larger issuings, and invitations, a setting |
| 29 | [org_agreement](org_agreement.md) | Agreement of a whole organisation (GDPR, NIS2), and consents that are shown but optional |
| 30 | [quick_login](quick_login.md) | Quick login screens: up to six issuers sign in with a QR code beside their name |
| 31 | [backup](backup.md) | When the full backup is made, and how each one went |
| 32 | [release_integrity](release_integrity.md) | Signed releases, and the checks of pages and code against them |
| 33 | [emergency_account](emergency_account.md) | Emergency admin account that takes both keys of a pair |
| 34 | [site_attach](site_attach.md) | Attach a site server: one-time code, checks, its number, a second admin |
| 35 | [site_offline](site_offline.md) | Sites without contact: states, alarms, stopped cards they do not know about, coming back |
| 36 | [site_staff](site_staff.md) | Tells each site who may sign in to its own admin site, and the visitor cards for when it is offline |
| 37 | [site_alarm](site_alarm.md) | Alarm by e-mail when a site is lost: an option, who gets it, and what waits to be sent |
| 38 | [api_keys](api_keys.md) | API keys with access rights and sites, invitations, and the people outside who look after keys |
| 39 | [api_key_accounts](api_key_accounts.md) | People outside register for API keys by themselves, and every key can ask if a card is active |
| – | [site_database](site_database.md) | **Each site's own database**, not the central one: run first |
| – | [site_offline_local](site_offline_local.md) | **Each site's own database**, second: pauses, when doors stop, the clock |
| – | [site_admin](site_admin.md) | **Each site's own database**, third: who may sign in to the site's own admin site, and what they may stop |
| – | [site_visitors](site_visitors.md) | **Each site's own database**, last: visitor cards while central cannot be reached |
| – | [obsolete/external_cards_id06](obsolete/external_cards_id06.md) | Replaced. Do not run |

`issuer_role.sql`, `guests.sql`, `consent.sql`, `security_log.sql`, `card_photo.sql`, `consent_reply.sql`, `sites.sql`, `issuing_schedule.sql`, `backup.sql` and `emergency_account.sql` insert rows that are stamped with who made them, so an actor must be set:

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f issuer_role.sql
```

## What the base schema must provide

This list comes from what the scripts use, and from running them. [tests/base_schema.sql](tests/base_schema.md) is a stand-in with just this, for tests.

| Table | Columns the scripts use |
|---|---|
| `person` | `id`, `public_id` (renamed by script 1), `name_enc`, `pnr_enc`, `pnr_bidx`, `key_id` |
| `actor` | `id`, `kind`, `person_id`, `name` |
| `organisation` | `id` |
| `employment` | `person_id`, `manager_id`, `valid_from`, `valid_to` (dates, empty end = until further notice) |
| `external_assignment` | `person_id`, `sponsor_id`, `status`, `valid_from`, `valid_to` |
| `credential_type` | `id` |
| `credential` | `id`, `public_ref`, `person_id`, `type_id`, `status`, `valid_to`, `alg_id`, `key_id`, `public_data` |
| `zone` | `id` (int), `name` |
| `access_right` | `person_id`, `zone_id`, `valid_from`, `valid_to`, `approved_by`, `revoked_at`, `revoke_reason`, with a primary key named `access_right_pkey` |
| `approval_rule` | `id`, `zone_id`, `action_code`, `approver_role`, with a check named `approval_rule_check` |
| `approval_request` | `id`, `rule_id`, `person_id`, `status`, `valid_to` |
| `approval_decision` | `request_id`, `approver_id`, `decision` |
| `person_check`, `person_clearance` | `person_id` |
| `partner_agreement` | `id` |

These tables only need to exist: `external_type`, `zone_requirement`, `vehicle`, `vehicle_driver`, `vehicle_access`, `clearance_level`, `check_type`, `level_check`, `zone_clearance`, `verification_method`, `verification_rule`, `partner_key`, `partner_trust`, `partner_zone`.

It must also have the trigger function `stamp_row()`, which fills in the common columns below from `app.actor_id`.

## Conventions

**Common columns.** Every editable table has `public_ref`, `created_at`, `created_by`, `updated_at`, `updated_by` and `row_version`. The trigger `trg_stamp` fills them in, and `trg_history` writes [`change_history`](history_and_access_log.md).

| Name ending or value | Meaning |
|---|---|
| `_ref` | A public UUID, safe outside the database |
| `_enc` | Encrypted by the application (AES-256-GCM). Never in the history |
| `_bidx` | Blind index: a keyed hash for exact search. Never in the history |
| `key_id` | Which key in [`crypto_key`](keys_and_certificates.md) was used |
| `valid_from`, `valid_to` | From and including, up to but **not** including |
| `revoked_at` | Empty = still valid. Rows are revoked, not deleted |

**Settings per transaction.** The application sets these with `set_config(..., true)`, so they end with the transaction:

| Setting | Meaning |
|---|---|
| `app.actor_id` | Who is acting. Needed for every change |
| `app.admin_session` | The token from `open_admin_session()`. Needed for admin rights |

`sisal.node` is a server setting that names the central server.

**Database roles.** None of them may own a table, since row-level security does not apply to an owner.

| Role | Used by | Created in |
|---|---|---|
| `app_user` | Customer and user views | [data_access_rights](data_access_rights.md) |
| `app_admin` | Admin and settings views, issuers included. Also has everything `app_user` has | [admin_accounts](admin_accounts.md) |
| `app_sync` | Sync to the sites, nightly jobs | [data_access_rights](data_access_rights.md) |
| `app_scan` | The public scan page | [card_scan](card_scan.md) |
| `app_backup` | The program that makes the encrypted backups. Reads every table | [backup](backup.md) |
| `app_api` | Other systems that ask about guests and vehicles, and what their keys may do | [guests](guests.md), [api_keys](api_keys.md) |
| `site_web` | The admin site of a site. Only in the **site's own** database: reads, and calls functions | [site_admin](site_admin.md) |

## Objects that later scripts replace

Read the **last** version. The first one is no longer in use.

| Object | First in | In use from |
|---|---|---|
| `add_site()` | 9 | 34 site_attach, which closes it for the applications |
| `log_change()` | 1 | 5 holder_identities |
| `log_access()` | 1 | 2 locations_and_access_points |
| `has_access()` | 2 | 8 access_groups_and_site_sync |
| `data_grant` | 7 | 10 admin_accounts, as `admin_right` |
| `my_scopes()`, `may_give()`, `may_delegate()` | 7 | 10 admin_accounts |
| `prepare_site()` | 8 | 13 cards_to_doors |
| `fetch_package()` | 8 | 36 site_staff, which calls the one from 9 sync_roles_and_priorities |
| `next_sync_job()` | 9 | 35 site_offline |
| `site_seen()` | 34 | 35 site_offline |
| `check_card()` at the site | site_database | site_visitors, which calls the one in site_offline_local for ordinary cards |
| `apply_package()` at the site | site_database | site_visitors, which calls the ones before it |
| `order_card()` | 11 | 12 card_zones |
| `approve_card()` | 11 | 17 issuer_role, 19 security_reports, 21 guests, 25 card_photo, 27 sites |
| `end_card()` | 11 | 19 security_reports |
| `review_photo()` | 11 | 25 card_photo |
| `work_ends()` | 11 | 21 guests |
| `protect_card()` | 11 | 21 guests, 25 card_photo |
| `fill_card_zones()` | 12 | 21 guests |
| `card_print_data()` | 12 | 15 card_scan, 25 card_photo |
| `change_api_key()`, `my_key_holder()`, `use_api_key()`, `holder_keys()`, `valid_key_scopes()` | 38 | 39 api_key_accounts |
| Row rules for writing `access_right` | 7 | 17 issuer_role |
| `door_right` | 8 | 27 sites |
| End reasons of `issued_card` | 11 | 20 driver_permit |
| `add_admin_account()`, `set_admin_account()` | 10 | 27 sites |
| `may_give_zone()`, `set_approval_policy()` | 17 | 27 sites |
| `may_guest()`, `add_visit()`, `preregister_guest()`, `parking_allowed()`, `find_vehicle()`, `log_mail()` | 21 | 27 sites |
| `security_event_hash()`, `log_security_event()` | 23 | 27 sites |
| `scan_guest_ticket()`, `visit_to_check_out()` | 24 | 27 sites |
| `may_review_photo()` | 25 | 27 sites |
| `site_rules()`, `save_site_policy()`, `set_site_policy()` | 27 | 28 issuing_schedule |
| `consent_missing()`, `check_consent()`, `consent_to_follow_up` | 22 | 29 org_agreement |
| Row rules for `admin_account`, `admin_right`, `smtp_server`, `mail_log` and `security_event` | 10, 21, 23 | 27 sites |

## Known gaps

The web demo does not use these scripts, so it is not affected. Fix these before the database is used for real.

| Gap | Details |
|---|---|
| Issuers can read and change driver permit clearances | [driver_permit](driver_permit.md#known-gaps) |
| Nothing checks the clearance when an issuer orders a driver permit | [driver_permit](driver_permit.md#known-gaps) |
| A scan of a driver permit shows zones instead of levels | [driver_permit](driver_permit.md#known-gaps) |
| Access an issuer gives without a second approver is not tied to the card | [issuer_role](issuer_role.md#good-to-know) |
| Only the full backup exists for the database, not the separate one of settings and accounts | [backup](backup.md#known-gaps) |
| No application role can manage access groups | [access_groups_and_site_sync](access_groups_and_site_sync.md#known-gaps) |

## Adding or changing a script

1. Give it a header: which database, the PostgreSQL version, and what it runs after.
2. Wrap it in `BEGIN` and `COMMIT`.
3. Add the common columns and both triggers to every new editable table.
4. Start `SECURITY DEFINER` functions with `SET search_path = public, pg_temp`, and take away the right to call them from `PUBLIC`.
5. Turn on row-level security for tables with personal data, and give each role only what it needs.
6. **Write or update the `.md` file with the same name**, and the tables on this page. The tests read the run order from it.
7. Add a test for each new rule in [tests/](tests/README.md), and run them.
