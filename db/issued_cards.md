# issued_cards.sql

Photos, card designs and the ID cards themselves, from order to destruction.

| | |
|---|---|
| Runs in | Central database, script 11 |
| Needs | [admin_accounts](admin_accounts.md) |
| Data classes added | `photo`, `card` |
| Next | [card_zones](card_zones.md) |

## What it creates

| Object | Purpose |
|---|---|
| `person_photo` | An encrypted photo that someone else has approved, with a GDPR deletion date. |
| `card_design` | A versioned layout. A changed design is a new version. `kind` is `id` for an ID card and `permit` for a [driver permit](driver_permit.md). |
| `issued_card` | One physical card. |
| `cards_ending` (view) | Active cards that end within 60 days. |

## The life of a card

```
ordered ──► approved ──► produced ──► active ──► ended ──► (destroyed_at)
   └────────────┴────────────┴──────────────────►┘
```

| Step | Function | Who |
|---|---|---|
| Approve the photo | `review_photo(photo, ok)` | Not the person in it |
| Order | `order_card(...)` | Right `card/create` |
| Approve | `approve_card(card)` | A second person |
| Print and encode the chip | `card_produced(card, chip_bidx, key_version)` | Right `card/update` |
| Hand over after an ID check | `hand_over_card(card, id_check)` | Right `card/update` |
| Stop or cancel | `end_card(card, reason)` | Right `card/update` |
| Destroy | `card_destroyed(card)` | Right `card/update` |

**The card starts to work only at hand-over.** An older active card of the same credential type then ends as `replaced`.

## Rules worth knowing

- **Nobody handles their own card or photo.** `need_card_right()` checks this in every step, and table constraints check it again.
- **`end_card()` takes only reasons that fit the card.** A card in use: `lost`, `stolen`, `damaged` or `returned`. A card on its way: `cancelled`. The system sets the other reasons itself. A [held card](security_reports.md) can be cancelled only by an admin who may release it.
- A card cannot be rewritten or extended. Issue a new one.
- `issued_card.kind` is always copied from the design. A permit opens no doors.
- The end date is the design's `max_months` or the end of the employment or assignment, whichever comes first. If the work ends earlier, `shorten_cards()` shortens or ends the card at once. A later end date never extends it.
- `valid_to` is what the system uses, and `printed_valid_to` is what the card says.
- The `credential` always follows the card: active only while the card is active.
- `chip_bidx` is a keyed hash of the chip's serial number. The chip key itself stays in the HSM; only its version is stored.

## Checking a card

`card_result(credential_ref)` returns `ok`, or why not: `not_handed_over`, `not_started`, `expired`, `blocked`, `unknown`, or the end reason (`cancelled`, `returned`, `lost`, `stolen`, `damaged`, `replaced`, `left`, and `clearance` for a [driver permit](driver_permit.md)). It does **not** say which doors the card opens.

`end_expired_cards()` is meant for a nightly job. Cards stop working on their end date even if the job does not run. The web demo has the same function in `repo.py`, and runs it every hour.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `work_ends(person, at)` | Last day of the employment or assignment that applies then. `infinity` means no end date; empty means no work |
| `card_end(person, design, from)` | The default end date of a card |
| `protect_card()` | Trigger: checks photo and dates at order, and allows only the steps in the diagram |
| `follow_card()` | Trigger: keeps the `credential` in step with the card |

## Changed later by

| Object | Replaced in |
|---|---|
| `order_card()` | [card_zones](card_zones.md) adds the site |
| `approve_card()` | [issuer_role](issuer_role.md) follows the second-approver setting and removes the constraint `card_two_person`; [security_reports](security_reports.md) adds held cards; [guests](guests.md) adds guests; [card_photo](card_photo.md) adds the picture |
| `work_ends()`, `protect_card()` | [guests](guests.md): a visit counts as work, and a guest's card has no photo. [card_photo](card_photo.md) lets a card be ordered with a new picture |
| `person_photo`, `review_photo()` | [card_photo](card_photo.md): camera or import, and nobody approves a picture they took |
| `issued_card` | [card_zones](card_zones.md), [card_scan](card_scan.md) and [security_reports](security_reports.md) add columns. The last one also limits which columns `app_user` may read |
