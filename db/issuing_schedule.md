# issuing_schedule.sql

A timetable for a day or a week when many people get their card: opening hours, breaks and lunch, a time of 5, 10 or 15 minutes for each person, and invitations by e-mail. An option: a card can always be issued without a time.

| | |
|---|---|
| Runs in | Central database, script 28 |
| Needs | [sites](sites.md). **Set `app.actor_id` first**, or the script fails |
| Same rules in the app | [`web/sisal_web/schedule.py`](../web/sisal_web/schedule.py) |
| Next | [org_agreement](org_agreement.md) |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f issuing_schedule.sql
```

## Who does what

| | Right at the site | Issuer | Admin |
|---|---|:---:|:---:|
| Set days, hours, breaks and the usual length. Delete a schedule | `access` `update` | | yes |
| Place, move, remove and tick off people. Send invitations | `card` `update` | yes | yes |
| Turn the option on or off | `admin` `update` | | with the setup right |

## What it creates

| Object | Purpose |
|---|---|
| `issuing_policy.issuing_schedule` | The setting for every site. `true` from the start |
| `issuing_policy.week_start` | First day of the week: `monday` (from the start), `saturday` or `sunday`. The same for every site |
| `site_policy.issuing_schedule` | A site's own choice. Its admins can only turn it off |
| `issuing_schedule` | One timetable: site, place, days, hours and the usual length. The hours are the same every day |
| `issuing_break` | Breaks and lunch, at most 6 a day |
| `issuing_booking` | One person's time, the encrypted address, and what the last invitation said |

| Function | Who |
|---|---|
| `save_issuing_schedule(…)`, `delete_issuing_schedule(id)` | Admins of the site |
| `book_card_time(…)`, `change_card_time(…)`, `remove_card_time(id)`, `tick_card_time(id, done)` | The desk |
| `start_invitation(id)`, `log_invitation(…)`, `log_cancelled_invitation(…)` | The desk: before and after the application sends a mail |
| `booking_told(booking)` | Must this person be told when the time is removed? |
| `my_card_time()` | `app_user`: the holder's own coming time |
| `week_number(day)` | `app_user`: the number of the week, counted from the chosen first day |
| `delete_old_schedules()` | `app_sync`, every hour or night |

It also replaces `site_rules()`, `save_site_policy()` and `set_site_policy()` from [sites](sites.md), with the new setting, and lets `mail_log` hold the kinds `invitation` and `invitation_cancelled`.

## How to use it

```sql
-- an admin: a week with a break and lunch, usually 10 minutes each
SELECT save_issuing_schedule(NULL, 10, 'New cards', 'Reception', ARRAY['2027-01-11','2027-01-12']::date[], '08:00', '16:00', 10,
  '[{"kind": "break", "starts": "09:30", "ends": "09:45"}, {"kind": "lunch", "starts": "12:00", "ends": "13:00"}]');

-- the desk: person 5 at 08:20, for 15 minutes, without an address
SELECT book_card_time(gen_random_uuid(), 1, 5, '2027-01-11', '08:20', 15);
SELECT change_card_time(1, '2027-01-12', '10:00', 15);       -- another time, same address
```

To send an invitation, call `start_invitation()`, send the mail with the number it returns as the version of the calendar entry, and save the outcome with `log_invitation()`.

## Rules worth knowing

- **Two people never get the same time.** `check_booking()` runs on every write and locks the schedule's row. It also refuses times outside the opening hours, in a break, or in the past.
- **Changed hours never drop anyone.** The change is refused while a booked time does not fit. Move or remove those people first.
- A person has one coming time. Only people whose home is the site can be placed, since [their own site handles their card](sites.md). Guests get their card when they arrive, and a blocked person gets no time.
- **A handed-over card ticks the time off** (`trg_card_time`), unless another card of theirs is still on its way.
- At most 5 invitations per booking. After a move, the four `invited_…` columns show that the person has the old time. A new address starts without an invitation.
- **Tell people before you delete.** Those for whom `booking_told()` is true have an invitation, and their address goes with the booking.
- **Week 1 is the first week with at least four days in the new year.** From Monday that is the Swedish week number (ISO 8601).
- Times are local time in Sweden, in steps of five minutes.

## Personal data

- The address is only for the invitation. The application encrypts it as `issuing_booking.email_enc:<public_ref>`, so `book_card_time()` takes the reference first. `log_change()` never copies it to the history.
- `mail_log` holds no name and no address.
- `delete_old_schedules()` deletes a schedule with its bookings and addresses 30 days after its last day.

Tests: [`tests/test_issuing_schedule.py`](tests/test_issuing_schedule.py).
