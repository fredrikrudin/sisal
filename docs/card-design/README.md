# SISAL ID card design

Pictures of the SISAL card design, exported on 2026-12-22. The card is the
standard ID-1 / CR80 size, 54 × 86 mm, in portrait. Everything shown is
example content: COMPANY, Site North, Anna Exempel, the card number, the
QR code and the [PHONE] and address fields are placeholders to replace.

| Picture | What it shows |
|---|---|
| [Front, employee](card-front-employee.png) | Blue band, faint photo behind everything, expiry year, QR code, card number and zone tiles |
| [Front, contractor](card-front-contractor.png) | The same front with the orange contractor band |
| [Back](card-back.png) | The same for every card: how to check it, how to wear it, what to do if it is lost or found |
| [Scan result, active](scan-active.png) | The page a QR scan opens for a valid card: status, card number and current zones |
| [Scan result, not active](scan-not-active.png) | The page for a blocked, lost or not yet issued card |
| [Zone key, A4](zone-key-a4.png) | What each colour and letter means, for staff |

## Zone tiles

| Tile | Colour | Example areas |
|---|---|---|
| A | Yellow | Entrances, corridors, canteen |
| B | Light blue | Offices, meeting rooms |
| C | Green | Work areas, stores |
| D | Magenta | Workshops, electrical rooms |
| E | Violet | Garages, yards, staff parking |

A dash means the card has no access in that zone. High-security zones are
never printed. The tiles come from the person's real access, see
[`db/card_zones.md`](../../db/card_zones.md) and [`db/zone_map.md`](../../db/zone_map.md).
The scan pages are described in [`db/card_scan.md`](../../db/card_scan.md).

## Before printing

- Order cards with a PKI chip, with hologram laminate over the photo, UV print and microtext.
- Test-print, since printer colours differ from the screen, and ask the printer whether it needs bleed.
- Keep a real zone key internal: it explains the cards to anyone who finds one.
