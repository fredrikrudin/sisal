# api_key_accounts.sql

People outside register for API keys by themselves, confirm their e-mail address, and make and revoke their own keys. **Every key can ask if a card is active, and gets only yes or no.** For anything more, an admin gives the person access.

| | |
|---|---|
| Runs in | The central database, after [api_keys](api_keys.md) |
| The same rules in the demo | `web/sisal_web/api_keys.py` |
| The pages | [Registering for a key](../web/README.md#registering-without-an-invitation) |

```mermaid
flowchart LR
  person["Person"] -- "name, address" --> reg["key_registration<br/>24 hours"]
  reg -- "link in the mail, passkey" --> holder["key_holder"]
  holder -- "makes" --> key["api_key, own<br/>yes or no"]
  holder -- "asks for more" --> admin["Admin"]
  admin -- "rights, sites, last day" --> holder
```

## Tables

| Table | Holds |
|---|---|
| `key_policy` | One row: is the registration open? |
| `key_registration` | Who has not confirmed the address yet. Deleted after 24 hours. At most 200 at the same time |
| `key_holder` | Gets the access that their own keys have (`scopes`, `sites`, `valid_to`), and what they have asked for (`wanted`, and `purpose_enc`, encrypted) |
| `api_key` | Gets `own`: made by its holder. It always has the access of the holder |

A key with no rights at all is now allowed (`valid_key_scopes()`), also one from an admin or an invitation.

## Functions

| Function | For | |
|---|---|---|
| `key_registration_open()` | `app_user` | |
| `register_for_keys(…)` | `app_user` | False when the address already has an account. **The application must give the same answer on the page**, and send another mail |
| `key_registration_by_link(link_hash)`, `confirm_key_registration(…)` | `app_user` | The application has checked the passkey |
| `make_own_key(holder, name, hash)` | `app_user` | Lasts 365 days. At most 10 that work. Needs a passkey used in the last five minutes, which the application checks |
| `ask_for_key_access(holder, scopes, purpose_enc)` | `app_user` | Gives nothing by itself |
| `holder_keys(holder)` | `app_user` | As before, and `own` |
| `set_key_access(holder, scopes, sites, valid_to)` | `app_admin` | Counts at the next call. Without scopes, only yes or no is left. An admin of some sites gives only those, and cannot say no for the others |
| `set_key_registration(on)` | `app_admin` | For an admin of every site |
| `change_api_key(…)` | `app_admin` | Now refuses a key that its holder made |
| `use_api_key(hash)` | `app_api` | Now also takes away the rights when the access of the holder has ended |
| `end_old_key_access()`, `delete_old_key_registrations()` | `app_sync`, every hour | |

Revoking, reissuing and removing are the functions in [api_keys](api_keys.md). Anyone with the setup right at a site sees who asks for access. Others see only who has keys or access at their own sites.

## Yes or no about a card

The database has no function of its own for it. The application takes the key with `use_api_key()`, asks for the card as for any other check, and answers only `active`. It must not tell an unknown card from one that has ended.

## What it changes

`mail_log.kind` also takes `key_account` and `key_access`.
