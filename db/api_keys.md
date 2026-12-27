# api_keys.sql

Keys for other systems: what each one may do, at which sites and until when. Also how somebody outside is invited, signs up for a key and looks after it.

| | |
|---|---|
| Runs in | The central database, after [site_staff](site_staff.md) |
| The same rules in the demo | `web/sisal_web/api_keys.py` |
| The pages | [API keys](../web/README.md#api-keys-and-invitations) |

```mermaid
flowchart LR
  admin["Admin"] -- "rights, sites, days" --> invite["key_invite<br/>a link that works once"]
  invite -- "passkey" --> holder["key_holder"]
  holder -- "reissues, revokes" --> key["api_key"]
  admin -- "changes, revokes" --> key
  system["Other system"] -- "use_api_key()" --> key
```

## Tables

| Table | Holds |
|---|---|
| `api_key` | Name, hash, `scopes`, `sites` (empty is every site, also new ones), and the last day. After a reissue also the hash of the key before, until `old_until` |
| `api_key_use` | Last use and number of calls. Apart from the key, so that a call does not write history |
| `key_holder` | Somebody outside who looks after keys. Not a person or an account in SISAL. Name and address are encrypted, with a blind index on the address. The company is in plain text |
| `key_holder_passkey` | Their passkeys. No role can read it directly |
| `key_invite` | An invitation to a `key`, or to a new `passkey` for a holder who has lost theirs |

Keys and links are stored **only as SHA-256**, and no role can read even that. Only `api_key` has history. The tables with personal data have none, because that data must be possible to delete.

## Access rights

| Right | Gives |
|---|---|
| `verify` | Check a card |
| `reason` | Also see why a card is not active. Needs `verify` |
| `permit_clearance` | Say who is cleared for driver permit levels |
| `vehicles` | Ask if a car belongs to a guest, without names |
| `guests` | Read guests, with names and phone numbers. Also gives `vehicles` |

`valid_key_scopes()` checks them. A key without any can still ask if a card is active, since [api_key_accounts](api_key_accounts.md).

## Functions for admins (`app_admin`)

All need the setup right (`admin` / `update`) at **every** site of the key, and a key for every site needs it everywhere.

| Function | |
|---|---|
| `add_api_key(name, hash, scopes, sites, valid_to)` | A key without a holder. The last day is optional, and at most 730 days ahead |
| `change_api_key(key, name, scopes, sites, valid_to)` | Counts at the next call. The key of a holder must have a last day |
| `reissue_api_key(key, hash, overlap)` | Only a key without a holder: nobody else sees a holder's key |
| `revoke_api_key(key)` | At once, and for good |
| `invite_to_key(…)`, `renew_key_invite(invite, link_hash)`, `withdraw_key_invite(invite)` | The link lasts 7 days. A new one stops the one before |
| `invite_to_passkey(holder, link_hash)` | The link lasts 24 hours. All older passkeys go when it is used, not before |
| `remove_key_holder(holder)` | Revokes all their keys and deletes their details. Refused when they also have keys or invitations at sites that are not the admin's |

## Functions for the public page (`app_user`)

**The application must check the passkey first**, and send the holder who signed in. For what needs a passkey used in the last five minutes, it must check that too.

| Function | |
|---|---|
| `key_invite_by_link(link_hash)` | What the link offers, if it still works. `known`: the holder who already has this address, and must sign in to accept |
| `sign_up_for_key(…)` | Uses the link: makes the holder, the passkey and the key, or replaces the passkeys |
| `accept_key_invite(holder, link_hash, hash)` | One more key. The invitation must be to the same address |
| `key_holder_by_credential(credential)`, `key_passkey_used(credential, count)` | For the sign-in. The second says false when the counter does not go up: then refuse |
| `holder_keys(holder)` | The holder's own keys, with status and use |
| `holder_reissue_key(…)`, `holder_stop_old_key(…)`, `holder_revoke_key(…)` | Only the holder's own keys |

An invitation stops working when the admin who sent it last is closed or blocked, or loses the setup right at one of its sites. Another admin can send it again.

After a reissue, the old key works for 0, 24 or 168 hours. At most two work at the same time.

## Other functions

| Function | For | |
|---|---|---|
| `use_api_key(hash)` | `app_api` | Rights and sites of a key that works, and counts the call. No row means 401. **The application must then keep the answer to those rights and sites** |
| `delete_old_key_holders()` | `app_sync`, every hour | Deletes invitations that ended 30 days ago, and holders without a working key for 90 days |

Everything is in the security log, without names: a holder is `key-holder:<number>`.

## What it changes

`mail_log.kind` also takes `key_invite` and `key_passkey`.
