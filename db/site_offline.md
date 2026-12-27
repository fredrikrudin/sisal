# site_offline.sql

Sites that cannot be reached: how central notices, which stopped cards still open doors there, and how a site comes back.

| | |
|---|---|
| Runs in | Central database, script 35 |
| Needs | [site_attach](site_attach.md) |
| Other side | [site_offline_local](site_offline_local.md) in each site's own database |
| Same rules in the demo | `web/sisal_web/site_offline.py` |

## The states

`site_contact_state(site)` works the state out when somebody asks, so it is never old.

| State | Meaning | In the security log |
|---|---|---|
| `online` | Contact within 5 minutes, and up to date | "a site is back" after trouble |
| `late` | No contact for 5 minutes | |
| `offline` | No contact for 15 minutes | Yes, as failed |
| `down` | No contact for 4 hours | Yes, as failed |
| `failing` | The site calls, but does not get up to date | Yes, as failed |
| `catching up` | Came back less than 5 minutes ago | |
| `away` | Was gone for more than 30 days. Paused until an admin lets it in | Yes, as failed |

The other states of `site_node` (`pending`, `paused`, `retired`) and `first sync` are shown as they are.

`watch_sites(from)` is called by the application every minute and says each thing once. `from` is when the application started, so that no site is blamed for silence while central itself was down. `plan_site_outage()` keeps the alarm about the site quiet for up to 72 hours. Warnings about stopped cards always come. [site_alarm](site_alarm.md) replaces it, so that those who chose it also get a mail.

## A stopped card at a site without contact

The site cannot know that the card is stopped, so its doors go on letting it in. **The offline limit of the zone is the longest that this can last**: 24 hours, or 1 hour for high security.

```mermaid
flowchart LR
  a["Card ended or<br/>person blocked"] --> b{"Does the site<br/>have contact?"}
  b -- yes --> c["Told in seconds"]
  b -- no --> d["open_elsewhere(): which doors, until when"] --> e["Call the site.<br/>The guard stops it there"] --> f["tell_site():<br/>noted as done"]
  d --> g["In the log:<br/>a stopped card can still open doors"]
  d --> h["The offline limit is reached:<br/>the doors stop by themselves"]
```

`site_open_cards(site)` compares what the site can have with what it should have now. What it can have is what it has proved, plus everything prepared since, in case it was cut off before it could answer. The time counts from the latest package that was made for it. Both make the answer too careful rather than too kind.

## Waiting changes

Nothing is kept as a list of old changes to replay. A site that comes back gets one package with the difference to how it is **now**, so an old change can never arrive after a newer one. `next_sync_job()` leaves out sites without contact, so a lost site does not stand first in the queue. Its job waits, and is finished when the site is up to date.

## Coming back after a long time

A server that was gone for more than 30 days can have been moved, copied or stolen. `site_seen()` pauses it, so it gets nothing. An admin of every site lets it in with `let_site_in(site, reason)`.

## What it creates

| Object | Purpose |
|---|---|
| New columns of `site_node` | `back_at`, `away`, `announced`, `planned_until`, `planned_reason`, `planned_by` |
| `site_card_warning` | Which stopped cards the log was told about, and who noted that the guard stopped them. Emptied when the site is up to date |
| `site_stop` | What the guards have stopped at each site, as the site last said. Only shown: an admin decides whether to stop it everywhere |

| Function | Called by | Purpose |
|---|---|---|
| `open_elsewhere(person)` | `app_admin` | After stopping a card or blocking a person: where the cards still open doors |
| `tell_site(place, card)` | `app_admin` | Note that the guard has stopped the card there |
| `plan_site_outage(place, hours, reason)` | `app_admin` | A planned outage. 0 hours ends it |
| `let_site_in(site, reason)` | `app_admin`, every site | Let a server in that was away |
| `site_servers()` | `app_admin` | The servers at the admin's sites, without their keys |
| `site_seen(site)` | `app_sync` | Every signed message. Replaces the one in [site_attach](site_attach.md) |
| `save_site_stops(site, stops)` | `app_sync` | The list from `local_stops()` at the site, after `site_synced()` |
| `next_sync_job()` | `app_sync` | Replaces the one in [sync_roles_and_priorities](sync_roles_and_priorities.md) |
| `watch_sites(from)` | `app_sync` | The watch, every minute |

## Helpers and triggers

| Name | Purpose |
|---|---|
| `site_may_have(site)` | Every row that the site can have |
| `site_place(site)` | The place of a site, for the row rules |
| `site_up_to_date()` | Trigger: clears warnings and finishes the waiting job |
| `end_away()` | Trigger: a site that is started or retired is not away any more |

## Good to know

- `site_open_cards()` prepares the site's next package first, so it writes and cannot run in a read-only transaction.
- `site_change` must keep every row since the version that the site has confirmed. Nothing deletes from it today.
