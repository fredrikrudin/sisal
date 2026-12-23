# guests.sql

Guests and their visits: who they visit, a phone number to that person, a temporary card, parking, and the e-mail settings per site.

| | |
|---|---|
| Runs in | Central database, script 21 |
| Needs | [driver_permit](driver_permit.md). **Set `app.actor_id` first**, or the script fails |
| Data class added | `guest` |
| Next | [consent](consent.md) |
| Role added | `app_api`, for other systems that ask about guests and vehicles |
| Changed later by | [guest_scan](guest_scan.md) and [sites](sites.md): settings, zones, blocks and e-mail server per site |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f guests.sql
```

## What it creates

| Object | Purpose |
|---|---|
| `guest_visit` | One visit: guest, site, host, contact details, days, number plate and ticket code. |
| `guest_visit_zone` | The access asked for. It is given when the card is approved. |
| `guest_policy` | One row: may issuers register guests, may employees pre-register, and the longest visit. |
| `approval_policy` row `guest` | Does a guest's card need a second person? On from the start. |
| `zone.guest_default`, `zone.is_parking` | Which zones a pre-registered guest gets, and which one needs a number plate. |
| `issued_card.visit_id` | Marks a guest's card. Only such a card may lack a photo. |
| `smtp_server` | The default mail server, and one of its own for each site that needs it. |
| `mail_log`, `guest_visit_mail` | Sent e-mail, and whether the ticket and notice of a visit went out. |

## The life of a visit

```
host:  preregister_guest() ─► expected ─► guest_arrived() ─┐
desk:  register_guest() ───────────────────────────────────┴► order_guest_card() ─► approve_card() ─► card_produced()
                                                                 ─► hand_over_card() ─► on_site ─► check_out_guest()
```

`visit_status(visit)` answers `expected`, `missed`, `waiting`, `ready`, `on_site`, `overdue` or `ended`. A guest whose card is lost or stolen is still `on_site` until a new card is ordered or they check out.

| Function | Who |
|---|---|
| `register_guest(...)`, `guest_arrived(visit, plate)`, `order_guest_card(...)`, `check_out_guest(visit, returned)` | Right `guest` at the site. Issuers only while `issuer_guests` is on |
| `preregister_guest(...)`, `answer_visit(visit, known)`, `cancel_visit(visit)` | The host. Only employees can pre-register |
| `keep_guest(visit, days)` | The host, for a recurring guest |
| `delete_old_guests()` | `app_sync`, every night |
| `guests_now(site)`, `find_vehicle(plate_bidx, site)` | `app_api` |
| `smtp_for(site)`, `log_mail(...)` | The application, when it sends mail |

## Rules worth knowing

- **Card and access end with the visit**, at midnight Swedish time after the last day. `limit_guest_access()` shortens anything longer, whoever gives it, and refuses access without a visit going on.
- **Two people.** A guest registered at the desk needs a second person to approve. When the host pre-registered the guest, the host counts as the one who ordered the card, so the desk can approve it alone. If the desk admin *is* the host, someone else must approve.
- The host's acknowledgement is a record. It does not replace the approval. A host who answers that they do not know the guest stops the card from being printed and handed over. A card that was already handed over ends at once as `cancelled`, and the doors get it as an urgent change.
- Parking needs a number plate, and a number plate needs parking.
- At check-out, a card that is not given back is ended as `lost`, which sends it first in the queue to the doors. The same goes for a card that has stopped but is still with the guest (`with_guest()`): one that the nightly job ended as `expired`, or that the host stopped. At check-out it becomes `returned` or `lost`.
- A guest has one open visit at a time. A visit cannot be rewritten or extended: end it and register a new one.
- The ticket code only helps the desk find the visit. It opens nothing.

## How long details are kept

`guest_visit.keep_days` is 30 from the start. The host can choose 30, 60, 90, 180, 270 or 365 for a recurring guest, and the choice follows the guest to their next visit to the same host. It never changes how long a card or access lasts.

`delete_old_guests()` counts from check-out, or from the last day if the guest never came. **Run it every night**, with `app.actor_id` set to a system actor.

| Deleted | Kept |
|---|---|
| The visit, with phone numbers, e-mail and number plate | The `person` row, with an empty `name_enc` |
| The visit's cards, credentials and closed security reports | `change_history` and `access_log`, which hold no names |
| With the last visit: access rows, directory links and home site | A guest who is not checked out, is blocked or has an open security report, until that is settled |

## E-mail

- A site with no row in `smtp_server` uses the default, the row where `location_id` is empty. Set `retired_at` on a site's row to go back to the default.
- A site never uses the default server's password. Changing `host` clears the stored password unless a new one is given in the same `UPDATE`.
- **`mail_log` holds no personal data:** no name, address, text, person or visit. `error` takes only SISAL's own texts, since a server's answer often repeats the address.

## Encryption

The application encrypts these with the place `guest_visit.<column>:<public_ref>`: `host_name_enc`, `host_phone_enc`, `host_email_enc`, `guest_phone_enc`, `guest_email_enc`, `company_enc` and `plate_enc`. That is why the functions take `p_ref` from the application. `plate_bidx` is the blind index of the plate without spaces and dashes.

## After running it

```sql
UPDATE zone SET guest_default = true WHERE name = 'Common areas';
UPDATE zone SET is_parking    = true WHERE name = 'Parking';
```

1. Add a card design for guests in `card_design`, with its own `credential_type_id`.
2. The issuer role gets the right `guest`. Give it to your admin roles too, in `data_role_permission`.
3. Create a login that is a member of `app_api` for the API.

## Replaces

`work_ends()`, `protect_card()`, `fill_card_zones()` and `approve_card()`. Employee and contractor cards follow the same rules as before.

## Good to know

- Call `order_guest_card()` in the same transaction as `register_guest()` or `guest_arrived()`. If no second person is needed, call `approve_card()` there too.
- `register_guest()` creates the `person` with `id`, `name_enc` and `key_id` only. If your base schema requires more columns, such as a personnummer, adjust the `INSERT` in `add_visit()`.

## Known gaps

- `mail_log` is not trimmed. The demo keeps the latest 1,000 rows.
- A site that has had a guest keeps finding them in search until their details are deleted, since `person_location` keeps the row.
