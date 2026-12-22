# data_access_rights.sql

Decides who may see and change which data, by role and by place, with row-level security (RLS).

| | |
|---|---|
| Runs in | Central database, script 7 of 21. Run as the owner of the tables |
| Needs | [id06_data](id06_data.md), PostgreSQL 15 or later |
| Creates roles | `app_user`, `app_sync` (both `NOLOGIN`) |
| Next | [access_groups_and_site_sync](access_groups_and_site_sync.md) |

## The model

A right is **a role at a place**. The role says what (data class and action), the place says where, and the right covers everything below that place.

| Object | Purpose |
|---|---|
| `data_class` | Kinds of data: basic, access, service, id06, identity, clearance, log. Later scripts add more. |
| `data_role`, `data_role_inclusion`, `data_role_permission` | Roles, their hierarchy, and what each may read, create or update. |
| `data_grant` | Who has which role where. **Replaced by `admin_right`** in [admin_accounts](admin_accounts.md). |
| `person_location` | A person's home site or sites. |
| `sensitive_read_log` | Every reading of a personnummer, with the reason. |

This script seeds the data classes but **no roles**. Create your own, as in table 10 of the design concept. Only the `issuer` role comes ready-made, in [issuer_role](issuer_role.md).

## Functions the row rules are built on

| Function | Answers |
|---|---|
| `me()` | Which person is acting, from `app.actor_id`? |
| `my_scopes(class, action)` | At which places may I do this? |
| `may_at(class, action, place)` | May I do this at this place? |
| `may_everywhere(class, action)` | May I do this in the whole organisation? |
| `may_person(class, action, person)` | May I do this for this person? Follows the home site |
| `may_see_right_at(place)` | May I read access rights that apply here? Includes rights given higher up |
| `may_log(place_ref)` | May I read log rows for this place? |
| `may_give(role, place)` | May I give this role here? |
| `read_personnummer(person, reason)` | Returns the encrypted personnummer and logs the reading |

## Rules worth knowing

- **RLS does not apply to the owner of a table.** Applications must sign in with a login that is only a member of `app_user` or `app_admin`, never as the owner.
- **No matching row rule means no rows**, not an error.
- **There is no `DELETE`** for the application on these tables.
- Personnummer columns are left out of the `SELECT` right on `person`. The only way in is `read_personnummer()`, with a reason of at least 5 characters.
- Basic data (name, home site) is also visible where the person has a valid access right. All sensitive classes follow the home site only.
- The script makes every existing trigger function `SECURITY DEFINER`, so checks see all rows and not just the user's own.
- Columns added to `person` later are **not** readable by `app_user`, because the right is given per column.
- For most other tables the right covers the whole table, so a new column there **is** readable at once.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `effective_data_roles(role)` | The role and everything it includes |
| `is_unplaced(person)` | True if the person has no home site yet |
| `check_data_inclusion()` | Trigger: stops roles that include each other in a circle |
| `check_data_grant()` | Trigger on `data_grant`: no self-service, length limit, second person. Removed together with the table |

## Changed later by

| Object | Replaced in |
|---|---|
| `data_grant`, `active_grants()`, `may_delegate()`, `my_scopes()`, `may_give()` | [admin_accounts](admin_accounts.md) |
| Right to call `read_personnummer()` | [admin_accounts](admin_accounts.md) moves it to `app_admin` |
| Row rules `p_add` and `p_edit` on `access_right` | [issuer_role](issuer_role.md) |
