# site_offline_local.sql

What a site does while it cannot reach central: when to try again, when its doors stop, and what happens if the clock is wrong.

| | |
|---|---|
| Runs in | **Each site's own database**, never in the central one |
| Needs | [site_database](site_database.md) |
| Other side | [site_offline](site_offline.md) in the central database |

## What happens when contact is lost

```mermaid
flowchart LR
  a["Contact lost"] --> b["Doors go on with the<br/>latest signed package"]
  b --> c["The package is older than<br/>the door's offline limit"] --> d["data_too_old:<br/>that door stays locked"]
  a --> e["Tries again after 10, 20, 40, 80,<br/>then every 120 seconds"] --> f["One package with everything<br/>that changed"] --> g["Doors work as usual"]
```

The limit belongs to the zone: 24 hours unless it says otherwise, and 1 hour for high security. It counts from when central **made** the latest package. **This limit is also the longest time that a card stopped by central can go on opening doors at a site without contact.** To stop it at once, a guard stops it at the site.

## What it creates

| Object | Purpose |
|---|---|
| `site_contact` | One row: the latest contact, failed rounds, when to try again, and the clock mark |
| `contact_ok()` | The site program calls this after a round that worked |
| `contact_failed(error)` | After a round that failed. Returns the seconds to wait: 10, 20, 40, 80, then 120, up to a quarter longer by chance so that sites do not all come back at once |
| `site_connection()` | JSON for the site's own page, see below |
| `local_stops()` | The cards and people that the guards have stopped here, sent to central in every round |
| `check_card()` | Replaces the one in [site_database](site_database.md). One more answer: `clock_wrong` |

`site_connection()` gives `state`, `last_ok`, `last_try`, `failures`, `next_try`, `last_error`, `package_made_at`, `version`, `clock_ok` and `limits`. Each limit has `hours`, `doors`, `stops_at` and `stopped`.

| State | Latest contact |
|---|---|
| `never` | None yet |
| `online` | At most 5 minutes ago |
| `late` | At most 15 minutes ago |
| `offline` | At most 4 hours ago |
| `down` | Longer ago |

## The clock

The offline limit is only as good as the clock. If someone turned it back, old rights would stay valid. So the database remembers the latest time it has seen, and when the clock shows more than 6 minutes less than that, every door answers `clock_wrong` and stays locked. The next package from central clears it, since it is signed and says when it was made. If the clock is still wrong then, `apply_package()` refuses the package: set the clock right first.

A clock that is too far **ahead** only makes the package look older, so doors lock too early and never too late.

## Good to know

- Someone who is a superuser in the site's database can change all of this. That is what the hash chain of the log and the seal in central are for.
- A stopped card is checked before the clock, so the guard's own stops always count.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `clock_ok()` | Is the clock at the mark or later? Also moves the mark on |
| `set_clock_mark()` | Trigger on `site_config`: a new package sets the mark |
