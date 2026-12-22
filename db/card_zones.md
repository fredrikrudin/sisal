# card_zones.sql

The letters and colours printed on a card to show which zones the holder may enter.

| | |
|---|---|
| Runs in | Central database, script 12 of 20 |
| Needs | [issued_cards](issued_cards.md). `issued_card` should be empty, because existing cards get no site or letters |
| Next | [cards_to_doors](cards_to_doors.md) |

## What it creates

| Object | Purpose |
|---|---|
| `card_zone` | A printed letter with fill and ink colour. `name` is internal and never printed. |
| `zone.card_zone_id` | Which letter a zone uses. Several zones can share one. |
| `card_design.zone_min_days` | Access shorter than this is not printed (90 days by default). |
| `issued_card.site_id`, `printed_zones` | The site on the card, and exactly which letters were printed. |
| `home_site(person)` | The person's site, if they have exactly one. |
| `zone_letters(person, site, from, until, min_days)` | The letters for zones the person really can open there. |
| `order_card(...)` | Replaces the earlier version and adds `p_site`. |
| `card_print_data(card)` | Everything the printing software needs, for an approved card only. Name and role stay encrypted. |
| `cards_to_reprint()` | Cards whose letters no longer match. |

## Rules worth knowing

- **Letters are always calculated**, never typed in.
- **High security has no letter.** A constraint stops a zone with `explicit_only` from getting one, so the card never reveals such access.
- The letters are information for people. Doors never read them.
- In `cards_to_reprint()`, replace the cards with `shows_too_much` first.
- If a person has several home sites, `p_site` must be given.

## Setup

The five colours of the agreed design are at the end of the script, commented out. Set `app.actor_id`, choose your own names, run them, then set `zone.card_zone_id` for each zone. After [zone_map](zone_map.md) you can use `set_zone_letter()` instead.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `fill_card_zones()` | Trigger on `issued_card`: fills in the site and the letters at order, and refuses to change them later |

## Changed later by

[card_scan](card_scan.md) changes `card_print_data()` so the QR code uses `qr_ref`.
