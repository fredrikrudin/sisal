# directory_links.sql

Links a person to their accounts in Active Directory, Entra ID or another system. **For matching and sync only, never for sign-in.**

| | |
|---|---|
| Runs in | Central database, script 18 of 20 |
| Needs | [issuer_role](issuer_role.md) |
| Same rules in the app | [`web/sisal_web/directory_ids.py`](../web/sisal_web/directory_ids.py) |
| Next | [security_reports](security_reports.md) |

## What it creates

| Object | Purpose |
|---|---|
| `organisation.entra_tenant_id`, `ad_domain` | The normal values for everyone in that organisation. |
| `person_directory_link` | One account in one directory for one person. |

| Kind | Must have | May have |
|---|---|---|
| `ad` | `ad_sid` of a domain account | `ad_guid`, `ad_domain` |
| `entra` | `object_id` | `tenant_id` |
| `other` | `system_name`, `external_id` | |

## Rules worth knowing

- **An empty `tenant_id` or `ad_domain` means "the same as the organisation".** It is looked up each time, so a change on the organisation reaches everyone at once.
- One directory account belongs to one person, and a link cannot be moved. Remove it and add a new one.
- Values are stored in one fixed form, so a search is an exact match. The checks refuse anything else.
- The SID changes when an account moves to another domain. The `objectGUID` does not, so store it if you have it.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `check_directory_link()` | Trigger: a link cannot be moved to another person |

## Known gaps

- **Removing a link leaves no trace in `change_history`.** The history trigger covers insert and update only, although the comment in the script says that both are in the history. The web app logs removals itself.
- **Issuers are not kept out by the database.** The table has no row-level security, so every member of `app_admin`, issuers included, can read all links. The web app blocks it.
