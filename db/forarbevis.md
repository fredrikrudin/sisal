# forarbevis.sql

Förarbevis (driving permits): which levels a site or company has, who is cleared for them, and the permit card.

| | |
|---|---|
| Runs in | Central database, script 20 of 20 |
| Needs | [security_reports](security_reports.md) |

## What it creates

| Object | Purpose |
|---|---|
| `permit_level` | A level such as "B, counterbalance truck". It belongs to **either** a site or a company. |
| `permit_clearance` | A person is cleared for a level. `source` is `admin:<username>` or `api:<system>`. |
| `issued_card.kind` | `id` for an ID card, `permit` for a förarbevis. |
| `issued_card_level` | The 1 to 5 levels printed on a permit card, in order. |
| `check_card_level()` | Trigger: only a permit card can carry levels. |

## Rules worth knowing

- A förarbevis is **its own card**, next to the ID card. It shows levels where the ID card shows zones.
- The same code cannot be used twice at one owner while both are in use. Set `retired_at` instead of deleting a level.
- A person has at most one live clearance per level. Revoke the old one before adding a new one.
- Give the permit design its own `credential_type_id`. Otherwise, handing over a permit ends the person's ID card, because `hand_over_card()` replaces cards of the same type.

## Known gaps

The web demo follows these rules. The database does not yet:

- **A förarbevis can open doors.** `prepare_site()` in [cards_to_doors](cards_to_doors.md) sends every active card to the sites, whatever its kind. A door then answers `allow` if the holder has a right there. Tested on 2026-12-22. Leave out cards where `kind = 'permit'` before real use.
- `order_card()` cannot set `kind`, so a permit must be marked afterwards by the owner, and nothing stops `kind` from being changed later.
- No function checks the clearance when an issuer orders a permit.
- `permit_clearance` has no row-level security, so all members of `app_admin` can read and change all rows, issuers included.
- `scan_card()` and `card_print_data()` return zones for a permit, not its levels.
- `issued_card_level` has no history.
