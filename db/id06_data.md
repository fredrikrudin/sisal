# id06_data.sql

Stores ID06 cards and training for reference. **Nothing here gives access to anything.**

| | |
|---|---|
| Runs in | Central database, script 6 of 20 |
| Needs | [holder_identities](holder_identities.md) |
| Replaces | [obsolete/external_cards_id06](obsolete/external_cards_id06.md) |
| Next | [data_access_rights](data_access_rights.md) |

## What it creates

| Object | Purpose |
|---|---|
| `id06_card` | A person's ID06 card: employer, encrypted number, end date, last known status. |
| `id06_training` | Completed training. It belongs to the person, so it stays when the card is replaced. |
| `id06_expiring` (view) | Cards and training that have expired or expire within 30 days. |

## Rules worth knowing

- The card number is stored encrypted (`card_no_enc`) and as a blind index (`card_no_bidx`) for exact search.
- A status other than `unknown` needs a `status_checked_at`.
- An empty `verified_at` on training means it was only stated, not checked.
- `delete_after` is the GDPR retention date. The job that deletes the rows does not exist yet.
- `source` says where the data came from: `manual`, `card_read` or `supplier`.

## Access

Row rules come in [data_access_rights](data_access_rights.md), under the data class `id06`. They follow the person's home site.
