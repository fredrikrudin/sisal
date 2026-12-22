# card_scan.sql

What someone sees when they scan the QR code on a card, and a log of the scans.

| | |
|---|---|
| Runs in | Central database, script 15 of 20 |
| Needs | [zone_map](zone_map.md) and `card_print_data()` as [card_zones](card_zones.md) wrote it |
| Creates role | `app_scan` (`NOLOGIN`), for the public scan page |
| Next | [keys_and_certificates](keys_and_certificates.md) |

## What it creates

| Object | Purpose |
|---|---|
| `new_qr_ref()` | 96 random bits as 24 hexadecimal characters. |
| `issued_card.qr_ref` | The code in the QR. It cannot be changed. |
| `card_scan` | One row per scan. It holds no IP address or anything else about who scanned. |
| `scan_card(qr)` | For anyone: active or not, card number, and the zones right now. |
| `scan_card_staff(qr)` | For staff with `card/read` for the person: also the reason, photo id and printed zones. |

## Rules worth knowing

- **The code is not the card number.** The number is visible on the card and easy to guess.
- `scan_card()` never returns the name, the photo or the reason. Ended, blocked and unknown cards get the same fields. For an ended or blocked card `card_no` is filled in; for an unknown code it is empty.
- `zones` are the zones **now**. `differs_from_print` is true when they no longer match the card.
- A QR code can be photographed. It shows whether the card is valid, not that the right person holds it, so compare the photo.

## Be careful when changing it

The script edits `card_print_data()` by replacing text in its source. If that function has changed, the script stops with "card_print_data has changed; update it by hand".

## Helpers and triggers

| Name | Purpose |
|---|---|
| `protect_qr()` | Trigger: `qr_ref` cannot be changed |
