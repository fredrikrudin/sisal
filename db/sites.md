# sites.sql

Several sites in one installation: each site can have its own settings, zones, blocks, log and e-mail server, looked after by its own admins.

| | |
|---|---|
| Runs in | Central database, script 27 |
| Needs | [card_photo](card_photo.md). It runs after [consent_reply](consent_reply.md), but does not use it. **Set `app.actor_id` first**, or the script fails |
| Same rules in the app | [`web/sisal_web/sites.py`](../web/sisal_web/sites.py) |
| Next | [issuing_schedule](issuing_schedule.md) |
| Changed later by | [issuing_schedule](issuing_schedule.md): one more setting per site |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f sites.sql
```

Rights were already given per place in [admin_accounts](admin_accounts.md), so cards, access and guests followed the site before. **Existing admins keep the rights they have.** An admin of every site has a right at the top place.

## Who decides

| Question | Decided by |
|---|---|
| Cards, pictures, personnummer, and a block everywhere | Admins of the person's **home site** |
| Access to a place, also for people from other sites | Admins of the **site of the place** |
| Shutting someone out of one site | Admins of that site |
| Access to the whole organisation, shared zones, new sites, default settings | Admins of **every site** |

## What it creates

| Object | Purpose |
|---|---|
| `site_policy` | Settings that differ from the default. Up to two rows per site: `org` may be any value, `site` only stricter |
| `zone.location_id`, `zone.issuers` | A zone of one site (empty = shared), and whether issuers may give it |
| `second_off_request` | A question to turn off a second approver, for everyone or at one site. Another admin answers it within 7 days |
| `person_site_block` | People shut out of one site. `person_block` still stops them everywhere |
| `person_block.by_org` | Set by an admin of every site, who must also lift it |
| `security_event.site` | The site's `public_ref`. Empty = only admins of every site may read the entry |

| Function | Who |
|---|---|
| `site_of(place)`, `site_rules(site)` | `app_user`. The site of a place, and the settings that apply there |
| `set_site_policy(site, values)` | `app_admin` with `admin` `update` at the site. `null` goes back to the default |
| `answer_second_off(id, yes)` | Another admin who could have asked the same. Anyone who could, the asker too, may answer no |
| `add_zone(…)`, `add_place(…)` | `app_admin` with `zones` `create` at the site. A shared zone or a new site needs it everywhere |
| `set_block(person, site, blocked, reason)` | `app_admin` with `access` `update`. Empty `site` = everywhere. Issuers do not have this right |

```sql
SELECT set_site_policy(20, '{"max_days": 14, "issuer_zones": [1]}');     -- the other settings stay as they are
SELECT set_approval_policy('guest', false);                              -- only asks; the setting stays on
SELECT answer_second_off(7, true);                                       -- another admin turns it off
SELECT set_block(6, 20, true, 'Lost temper at the gate');                -- out of site 20; other sites as before
```

## Settings a site can have

`card_order`, `limited_access`, `guest` (is a second person needed?), `issuer_guests`, `host_preregister`, `guest_scan`, `max_days` and `issuer_zones`, and `issuing_schedule` from [issuing_schedule](issuing_schedule.md). Everything else is the same for every site. If the default becomes stricter than a site's own choice, the default wins.

## Rules worth knowing

- **One admin cannot turn off a second approver.** `set_approval_policy()` and `set_site_policy()` save everything else at once, but a value that turns one off waits in `second_off_request`. The question falls if the one who asked is no longer an admin. Turning it on counts at once. With only one admin of every site, it cannot be turned off.
- **Admins of a site** can create, approve and pause personal admin accounts for people whose home is the site, as long as the account works nowhere else. Every right still needs a second person, and nobody gives more than they have (`check_admin_right()`).
- They cannot block someone everywhere whose admin account reaches further than their own.
- A site's own zone works only at places, access and visits of that site. The letter on the card means the same at every site.
- A block at one site removes the person's doors there, and starts a sync at once.
- A blocked person gets no new card (a block everywhere) and no access from an issuer (also a block at that site). Without this, access asked for during a block would start to work the day the block is lifted.
- `log_security_event()` has a new last argument, `p_place`. Entries from before the script have no site, and the chain still checks.
- The default e-mail server and its log are only for admins of every site.

It replaces the functions listed in [README.md](README.md#objects-that-later-scripts-replace). They are copies with the site added, so change them here from now on.

## Tested

On 2026-12-23 it ran after all the scripts before it on PostgreSQL 16, on top of a minimal stand-in for the base schema, `consent_reply.sql` included. 105 checks with two sites, two admins of every site, two admins of one site and an issuer gave the expected answer, and `seclog.py` accepted the hashes from the database.

## Known gaps

- Keys for other systems are not in the database. The application must keep a key within its sites when it calls `guests_now()` and `find_vehicle()`.
- `change_history` has no site, so only admins of every site can read it.
- The setting for enrolment codes from issuers exists only in the application.
