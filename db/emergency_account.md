# emergency_account.sql

The emergency admin account ("break the glass"), for when no ordinary admin can sign in, and its pairs of security keys. Both keys of a pair are needed to sign in. How to set it up and use it: [web/README.md](../web/README.md#emergency-account-break-the-glass).

| | |
|---|---|
| Runs in | Central database, script 33 |
| Needs | [admin_accounts](admin_accounts.md) and [sites](sites.md). **Set `app.actor_id` first**, or the script fails |
| Same rules in the app | [`web/sisal_web/emergency.py`](../web/sisal_web/emergency.py) |
| Next | – |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f emergency_account.sql
```

**Then choose what the account may do**, as the owner of the tables. It has to be a role that can handle admin accounts and rights. Nobody can choose it from the web, since it gives more than an admin can give:

```sql
UPDATE emergency_policy SET role_id = (SELECT id FROM data_role WHERE code = 'admin');   -- with your own role
```

## How it works

```mermaid
stateDiagram-v2
  direction LR
  [*] --> pending: add_emergency_account(), add_emergency_pair()
  pending --> active: confirm_emergency_pair(), another admin
  active --> active: more pairs, remove_emergency_pair()
  active --> closed: set_admin_account('closed')
  pending --> closed: set_admin_account('closed')
```

## What it creates

| Object | Purpose |
|---|---|
| `emergency_policy` | One row: the role of the account, and who chose "not now" at the first set-up |
| `emergency_pair` | Who registered and who confirmed a pair, and when it was removed |
| `emergency_key` | The two keys of a pair: public key, counter, where the key is kept, last use. **Never a PIN** |

## Functions

All are for `app_admin`.

| Function | Rule |
|---|---|
| `emergency_later()` | "Not now" |
| `add_emergency_account(id, actor, code, owner)` | One account at a time. The owner is somebody else than the caller |
| `add_emergency_pair(...)` | Two keys in different places. At most four pairs. Not by the owner |
| `confirm_emergency_pair(pair, right id)` | Within 7 days, by somebody who is neither the owner nor registered the pair. The first one opens the account and gives it its right |
| `remove_emergency_pair(pair)` | Counts at once and ends open sessions. Not the only pair in use |
| `emergency_key_for(credential)` | For the sign-in page: the public key of a key in use, and which key is the other one |
| `emergency_key_used(credential, count)` | After each use or test. Refuses a count that does not go up, which may mean a copied key |
| `open_emergency_session(account, credential, credential, reason)` | Only for the two keys of one confirmed pair. Lasts an hour |

The first five need a **personal** account that is an admin everywhere. The emergency account itself is refused, so one use cannot leave a way back in.

## Changes to earlier functions

| Function | Change |
|---|---|
| `open_admin_session()` | Refuses the emergency account |
| `add_admin_account()` | Refuses the kind `emergency` |
| `set_admin_account()` | The emergency account needs a confirmed pair to be active, and cannot handle itself |
| `check_admin_right()` | The right of the emergency account comes only from `confirm_emergency_pair()`, and lasts as long as the account |

The last two also have an exception. When no personal admin of every site has a right that still counts (`emergency_alone()`), the emergency account may open an account and confirm a right that it made itself. Otherwise nobody could ever be an admin again.

## Good to know

- The database believes the admin portal that both signatures were right, as it does for every sign-in. It checks for itself that the two keys belong together.
- The end date of the account is 100 years away. Look after it with tests instead: `last_used_at` tells which keys are due.
- A block on the owner stops the account, as for every admin account. Give it another owner before the first one leaves.
- A row in `admin_right` with a role above everyone else can only be made by the owner of the tables. So the emergency account can make new admins, but only with roles below its own.

## Known gaps

- There is no function to change the owner of the account. Until there is, close it and make a new one. The web app has one.
- The web app calls `open_emergency_session()`, but the rest of these tables waits for `PgRepo`.
- [Tested](tests/README.md) on every change.
