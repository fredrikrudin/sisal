# guest_scan.sql

Check guests in by scanning the ticket they got by e-mail, and out by scanning their card. **Off** until an admin turns it on.

| | |
|---|---|
| Runs in | Central database, script 24 |
| Needs | [guests](guests.md), and [card_scan](card_scan.md). Runs after [security_log](security_log.md) |
| Changed later by | [sites](sites.md): the setting per site |

```bash
psql -v ON_ERROR_STOP=1 -d sisal -f guest_scan.sql
```

## What it creates

| Object | Purpose |
|---|---|
| `guest_policy.guest_scan` | The setting. `false` from the start |
| `scan_guest_ticket(code)` | Finds the visit for a scanned ticket. Raises an error when the setting is off, or the ticket is unknown or from another site |
| `visit_to_check_out(qr)` | Finds the visit to end when a guest's card is scanned, also when the card has expired or the host has stopped it. Empty when there is nothing to end |

Both are for `app_admin`, and need the right `guest` at the site.

## How to use it

```sql
UPDATE guest_policy SET guest_scan = true;              -- as an admin with the setup right

SELECT scan_guest_ticket('7G4K-M9QX');                  -- the visit; then guest_arrived(visit, …) as usual
SELECT visit_to_check_out('1B19D8CF02F004561AEA4A43');  -- the visit; then check_out_guest(visit, true)
```

## Rules worth knowing

- **A scan changes nothing.** It finds the visit. `guest_arrived()` and `check_out_guest()` in [guests](guests.md) do the work, with the same rules for approval, blocks and dates as before.
- An unknown ticket and one from another site give the same error.
- Checking whether a card is valid does not depend on the setting: that is `scan_card_staff()` in [card_scan](card_scan.md).

The same rules for the demo are `scan_ticket()`, `scan_staff()` and `open_or_overdue_visit()` in `web/sisal_web/repo.py`.
