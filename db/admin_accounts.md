# admin_accounts.sql

Separate accounts for administration. After this script, ordinary people have no administrative rights at all.

| | |
|---|---|
| Runs in | Central database, script 10. Run as the owner of the tables |
| Needs | [sync_roles_and_priorities](sync_roles_and_priorities.md). `data_grant` must be **empty** |
| Creates role | `app_admin` (`NOLOGIN`, member of `app_user`) |
| Next | [issued_cards](issued_cards.md) |
| Changed later by | [sites](sites.md): admins of a site can create and pause accounts there. [emergency_account](emergency_account.md): the emergency account and its keys |

## What it creates

| Object | Purpose |
|---|---|
| `admin_account` | `personal`, `service` or `emergency`. Always has a responsible person and an end date. |
| `admin_identity` | The account's sign-in. It can never be the same as someone's ordinary sign-in. |
| `admin_session` | An open session. Only the hash of its token is stored. |
| `admin_right` | A role at a place for an account. **Replaces `data_grant`.** |
| `admin_overview` (view) | Accounts with their roles, places and end dates. |

## How a request gets admin rights

1. The admin portal verifies the sign-in, then calls `open_admin_session(account, method, factors, reason)`. It returns a token.
2. Each transaction sets both values:

   ```sql
   SELECT set_config('app.actor_id', '<actor>', true), set_config('app.admin_session', '<token>', true);
   ```

3. `my_account()` returns the account only if **four things hold**: the database login is a member of `app_admin`, the actor belongs to an active admin account, the session is open, and the owner is not blocked.
4. `my_scopes()` and every row rule build on `my_account()`. Without it, there are no admin rights.

`web/sisal_web/db.py` does steps 1 and 2 for the web app.

| Factor code | Meaning |
|---|---|
| 1 | Something you know |
| 2 | Something you have |
| 3 | Something you are |

## Rules worth knowing

- Personal and emergency accounts need two different factors. Service accounts use a certificate.
- A session lasts 4 hours, or 1 hour for the emergency account, which signs in [in its own way](emergency_account.md). Emergency use needs a reason and is reviewed afterwards with `review_emergency()`.
- Nobody can create an account for themselves, give rights to their own account, or confirm a right they gave or received.
- You can only give roles **below** your own, within your own place.
- A role with `two_person` has no effect until someone else confirms it.
- A right can only be confirmed, shortened or revoked. It is never extended.
- A new account is `pending` until a second person activates it.

## Setting up the first admin

Run as the owner, where `me()` is empty and the self-service checks do not apply. Create the `admin_account`, an `actor` with its `admin_account_id`, and an `admin_right`. Everything after that goes through the functions.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `add_admin_account(...)` | Creates a `pending` account and its actor. Needs `admin/create` everywhere |
| `set_admin_account(id, status)` | Activates, pauses or closes an account. Pausing or closing ends its sessions |
| `end_admin_session()` | Signs out the current session |
| `active_rights(account)` | Rights that count now: in time, not revoked, and confirmed if the role needs it |
| `may_delegate(account, role, place)` | May this account give this role here? |
| `may_give(role, place)` | The same question for the current account |
| `keep_logins_apart()` | Trigger: one sign-in is never used for both a user and an admin account |
| `check_admin_right()` | Trigger on `admin_right`: all the rules above |

## Changed later by

[issuer_role](issuer_role.md) adds the `issuer` role and limits which zones a role may give. [emergency_account](emergency_account.md) replaces `open_admin_session()`, `add_admin_account()`, `set_admin_account()` and `check_admin_right()`.
