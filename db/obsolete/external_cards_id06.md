# external_cards_id06.sql (obsolete)

> **Do not run this script.** [`id06_data.sql`](../id06_data.md) replaced it. It is kept only to show an earlier design.

It let cards issued by others, with ID06 as the first, work as credentials at SISAL doors. The current design stores ID06 information for reference only, and ID06 cards open nothing.

## What it would create

| Object | Purpose |
|---|---|
| `external_card_scheme` | A card scheme, the certificate authority to trust, and how old a status may be. |
| `external_card_slot` | Which key on the card counts as which credential type. |
| `external_card`, `external_card_key` | A registered card and its certificates. |
| `protect_external_card()` | Trigger: a card cannot be moved to another person or company. |
| `external_card_result(cert)` | May this card be used, or why not? |

## If you ever need it again

The idea still holds: check that the card has the private key, that the issuer's status is fresh, and that the employer on the card matches the assignment. Write it as a new script that runs after `driver_permit.sql`, because this one predates row-level security and has no grants or row rules. It must also reach the sites through `prepare_site()`.
