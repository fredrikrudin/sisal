# security_reports.sql

What an issuer can do when something is wrong at the desk: write a note, report it, or hold the card.

| | |
|---|---|
| Runs in | Central database, script 19 |
| Needs | [directory_links](directory_links.md) |
| Next | [driver_permit](driver_permit.md) |

## What it creates

| Object | Purpose |
|---|---|
| `issued_card.issuer_note` | A note for staff. |
| `issued_card.held`, `held_by` | The card is on hold, and who held it. Needs a note of at least 10 characters. |
| `security_report` | A report about a card order, `open` or `closed`. |
| `add_card_note(card, note, report, hold)` | What the person who ordered the card adds to it. Returns the report, if there is one. |
| `card_note(card)` | The note and the hold, for staff. |
| `is_full_admin_for(person)` | Does this admin have card rights for the person through a role other than `issuer`? |
| `check_held_card()` | Trigger: a held card can only be ended, or released by someone else. Who may end it is checked in `end_card()`. |

It also replaces `approve_card()` from [issuer_role](issuer_role.md), so that a held card can be released, and `end_card()` from [issued_cards](issued_cards.md), so that an issuer cannot cancel a held card and order it again without the hold.

## Rules worth knowing

- **Call `add_card_note()` in the same transaction as `order_card()`**, so nobody can approve the card in between. It works only for your own order, once, and while the card is `ordered`.
- **Only a full admin who did not hold the card can release it**, by approving it. This applies whatever the second-approver setting says. `held_by` is kept afterwards.
- **The same admin is needed to cancel a held card** with `end_card()`.
- A report or a hold needs a note of at least 10 characters. Closing a report needs an outcome of at least 10.
- The person who raised a report cannot close it.

## Who sees what

| | Note and hold | Reports |
|---|---|---|
| The holder | Never, not even when the holder is an admin | Never |
| Issuer | Through `card_note()`, at their own site | Only their own |
| Full admin | Through `card_note()`, where they have the right | Reports on people where they have the right |

`app_user` has rights to `issued_card` column by column. **`SELECT *` on that table is therefore refused**, and a column added after this script needs its own `GRANT SELECT (column)`.
