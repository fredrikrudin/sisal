# SISAL ID card design

Pictures of the SISAL card design, exported on 2026-12-22. The card is the
standard ID-1 / CR80 size, 54 × 86 mm, in portrait. Everything shown is
example content: COMPANY, Site North, Anna Exempel, the card number, the
QR code and the [PHONE] and address fields are placeholders to replace.

| Front, employee | Front, contractor | Back |
|:---:|:---:|:---:|
| <img src="card-front-employee.png" alt="Employee card with a blue band" width="230"> | <img src="card-front-contractor.png" alt="Contractor card with an orange band" width="230"> | <img src="card-back.png" alt="Back of the card" width="230"> |
| Blue band, faint photo behind everything, expiry year, QR code, card number and zone tiles | The same front with the orange contractor band | The same for every card: how to check it, how to wear it, what to do if it is lost or found |

| Scan result, active | Scan result, not active | Zone key, A4 |
|:---:|:---:|:---:|
| <img src="scan-active.png" alt="Green page that says the card is active" width="230"> | <img src="scan-not-active.png" alt="Red page that says the card is not active" width="230"> | <img src="zone-key-a4.png" alt="What the zone letters A to E mean" width="230"> |
| The page a QR scan opens for a valid card: status, card number and current zones | The page for a blocked, lost or not yet issued card | What each colour and letter means, for staff |

These are the agreed ID cards. Later cards build on the same layout: the temporary card, the guest card and the driver permit are shown in [web/README.md](../../web/README.md#id-card-preview-and-printing).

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
