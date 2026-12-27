# site_alarm.sql

The alarm by e-mail when a site server is lost. It is an option: off until an admin writes who gets it and turns it on.

| | |
|---|---|
| Runs in | Central database, script 37 |
| Needs | [site_offline](site_offline.md), which notices what has happened, and [guests](guests.md) for the mail servers |
| Same rules in the demo | `web/sisal_web/site_alarm.py`. The mail itself is made in `web/sisal_web/mailer.py` |

## The lists

| Row in `site_alarm` | Set by | Gets |
|---|---|---|
| `location_id` empty | Admins of every site | The alarm about every site |
| One per site | The site's own admins too | The alarm about that site, **in addition** to the first list |

A site's admin can therefore never keep an alarm from those who look after every site.

| Column | Meaning |
|---|---|
| `enabled` | The option. Needs at least one address |
| `recipients_enc` | The addresses, encrypted by the application |
| `lost_after` | When a lost site is worth a mail: `offline` (15 minutes) or `down` (4 hours). `failing` and `away` always are |
| `about_cards` | Stopped cards that can still open doors at a site without contact |
| `about_back` | The site is back, for a list that was told that it was lost |

A list that is turned on hears at once about a site that is lost already.

## From alarm to mail

```mermaid
flowchart LR
  w["watch_sites(),<br/>every minute"] --> l["The security log,<br/>always"]
  w --> q["queue_site_alarm():<br/>the lists that want it"] --> n["next_site_alarm():<br/>one mail per list"] --> m["The application<br/>sends it"] --> s["site_alarm_sent()"]
  s -- "failed: after 1, 5, 15<br/>and 60 minutes" --> n
```

The fifth failure ends it, and the security log says that the alarm could not be sent. `next_site_alarm()` counts the try before the mail is sent, so a crash cannot make it go on for ever.

## What it creates

| Object | Purpose |
|---|---|
| `site_alarm` | The lists |
| `site_alarm_mail` | What has happened, per list. No names, card numbers or addresses. Deleted after 30 days, except the latest about each site |

| Function | Called by | Purpose |
|---|---|---|
| `next_site_alarm()` | `app_sync` | The list whose turn it is, its encrypted addresses, and all that waits for it |
| `site_alarm_sent(alarm, ids, status, error, own_server)` | `app_sync` | How it went. Also a row in `mail_log` |
| `watch_sites(from)` | `app_sync` | Replaces the one in [site_offline](site_offline.md) |
| `queue_site_alarm(...)` | Only from inside | One row for each list that wants to know |

| Trigger | Purpose |
|---|---|
| `site_alarm_switched()` | Turned on: queues what is lost already. Turned off: deletes what waits. Every change is logged |
| `protect_site_alarm()` | A list stays with its site, and only a site can have one |

## Good to know

- The application should try the default mail server first (`smtp_for(NULL)`), and then the site's own. A mail server that stands at a lost site is often lost too.
- The mail names no person and no card, since mail can be read by others.
