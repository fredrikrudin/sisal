# cards_to_doors.sql

Sends the list of valid cards to every site, so doors check **the card** and not only the person.

| | |
|---|---|
| Runs in | Central database, script 13 of 20 |
| Needs | [card_zones](card_zones.md), and the current [site_database](site_database.md) at every site **at the same time** |
| Next | [zone_map](zone_map.md) |

## What it creates

| Object | Purpose |
|---|---|
| `prepare_site(site)` | Replaces the version in [access_groups_and_site_sync](access_groups_and_site_sync.md). It adds one row per valid card. |
| `queue_card()` | Trigger on `issued_card` that starts a sync when a card changes. |

## The package format

Both kinds of row travel in the same package. Card rows use an all-zero door reference:

| | `source` | `door` | `row` |
|---|---|---|---|
| Right | The right or membership | The door | `person`, `from`, `to`, `factors`, `offline` |
| Card | The credential | `00000000-0000-0000-0000-000000000000` | `card: true`, `person`, `from`, `to` |

Times are seconds since 1970. An empty `row` means remove. `apply_package()` in the site database reads exactly this format, so **change both together**.

## When a card change starts a sync

| Change | Kind |
|---|---|
| Active card ended as lost or stolen | `block` (first in the queue) |
| Active card ended for another reason, or shortened | `revoke` |
| Card becomes active | `update` |
| Card expires | none, the site already knows the end date |

Only cards of people who can enter a site are sent to it.

## Known gaps

**Every active card is sent, including a förarbevis.** The rule that a förarbevis opens no doors is therefore not enforced here. See [forarbevis](forarbevis.md#known-gaps).
