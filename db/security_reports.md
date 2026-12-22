# security_reports.sql

What an issuer can do when something is wrong at the desk: write a note, report it, or hold the card.

| | |
|---|---|
| Runs in | Central database, script 19 of 20 |
| Needs | [directory_links](directory_links.md) |
| Next | [forarbevis](forarbevis.md) |

## What it creates

| Object | Purpose |
|---|---|
| `issued_card.issuer_note` | A note for staff. |
| `issued_card.held`, `held_by` | The card is on hold, and who held it. Needs a note of at least 10 characters. |
| `security_report` | A report about a card order, `open` or `closed`. |
| `check_held_card()` | Trigger: a held card can only be ended, or released by someone else. |

## Rules worth knowing

- The person who raised a report cannot close it. Closing needs an outcome of at least 10 characters.
- Whoever releases a held card must set `held = false` and `approved_by` in the same update as the new status. `approved_by` cannot be the person who held it.
- The hold applies whatever the second-approver setting says.

## Known gaps

The web demo follows all the rules in the script's header. The database does not yet:

- **A held card cannot be released through a function**, and no function sets the hold. `approve_card()` does not clear `held`, so it always fails for a held card. Only the owner can update the row directly.
- **The holder can read the note.** `app_user` may read every column of their own `issued_card` row, including `issuer_note` and `held`. Limit the columns before real use.
- **Issuers can read every report.** `security_report` has no row-level security, so all members of `app_admin` see all rows.
- The trigger checks that another person releases the card, but not that this person is a full admin rather than another issuer.
