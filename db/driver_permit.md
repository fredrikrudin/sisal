# driver_permit.sql

Driver permits: which levels a site or company has, who is cleared for them, and the permit card.

| | |
|---|---|
| Runs in | Central database, script 20 |
| Needs | [security_reports](security_reports.md) |
| Next | [guests](guests.md) |

## What it creates

| Object | Purpose |
|---|---|
| `permit_level` | A level such as "B, counterbalance truck". It belongs to **either** a site or a company. `vehicle` is the symbol shown with it on the card, or null. |
| `permit_clearance` | A person is cleared for a level. `source` is `admin:<username>` or `api:<system>`. |
| `issued_card_level` | The 1 to 5 levels printed on a permit card, in order. |
| `check_card_level()` | Trigger: only a permit card can carry levels. |
| `follow_clearance()` | Trigger: when a clearance ends, the permits with that level end. When it gets an earlier end date, they are shortened. |
| `limit_permit()` | Trigger: a new permit is never valid longer than the clearances for its levels. |

It also adds the end reason `clearance` to `issued_card`.

## Rules worth knowing

- A driver permit is **its own card**, next to the ID card. It shows levels where the ID card shows zones.
- **It opens no doors.** `issued_card.kind` is copied from the card design and can never be changed, and `prepare_site()` sends only cards of kind `id` to the sites. Set `kind = 'permit'` on the permit design in [issued_cards](issued_cards.md).
- The same code cannot be used twice at one owner while both are in use. Set `retired_at` instead of deleting a level.
- A person has at most one live clearance per level. Revoke the old one before adding a new one, **in the same transaction**: the check runs when the transaction ends, and a person who is without a clearance then loses the permit.
- **A permit ends with the clearance**, the whole permit, because the level is printed on it. This also goes for a permit that an admin issued without a clearance, once one has been given and taken away. A later end date never extends a permit: order a new one.
- Give `order_card()` the earliest end date of the clearances as `p_valid_to`. Otherwise the card shows a later date than the one that counts.
- Give the permit design its own `credential_type_id`. Otherwise, handing over a permit ends the person's ID card, because `hand_over_card()` replaces cards of the same type.

- The names allowed in `vehicle` are the same as in the web app (`VEHICLES` in `web/sisal_web/repo.py` and `web/frontend/src/shared/vehicles.tsx`). A test compares the three lists.

## Known gaps

The web demo follows these rules. The database does not yet:

- No function checks the clearance when an issuer orders a permit.
- `permit_clearance` has no row-level security, so all members of `app_admin` can read and change all rows, issuers included.
- `scan_card()` and `card_print_data()` return zones for a permit, not its levels.
- `issued_card_level` has no history.
