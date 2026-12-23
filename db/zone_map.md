# zone_map.sql

The map between card letters, zones, places and doors, with checks and a safe way to change it.

| | |
|---|---|
| Runs in | Central database, script 14 of 21 |
| Needs | [cards_to_doors](cards_to_doors.md) |
| Data class added | `zones` |
| Next | [card_scan](card_scan.md) |

```
card_zone (A, yellow)  1 ── many  zone (Lobby, Canteen)  1 ── many  location and access_point
```

A letter means the same thing at every site.

## What it creates

| Function | Right needed | Returns |
|---|---|---|
| `zone_map(site)` | `zones/read` at the site | Each area with its letter, colour and number of doors. Only the highest place of each area |
| `door_signs(site)` | `zones/read` at the site | What the sign at each door should show, and whether the door needs MFA |
| `zone_map_problems()` | `zones/read` everywhere | Zones without a letter, unused letters, places without a zone |
| `set_zone_letter(zone, letter, confirm)` | `zones/update` everywhere | Number of wrong cards before and after |
| `wrong_cards()` | internal | Active cards whose letters no longer match |

High-security zones are left out of the map and the signs on purpose.

## Changing a letter

```sql
SELECT * FROM set_zone_letter(7, 'C');          -- trial: shows how many cards become wrong, saves nothing
SELECT * FROM set_zone_letter(7, 'C', true);    -- saves
```

The trial makes the change, counts, and then undoes it inside the function. It raises and catches its own error code, `ZZ001`.

## Rules worth knowing

`protect_card_zone()` refuses to change the letter or colour of a `card_zone` that is printed on a card in use. Create a new letter instead.
