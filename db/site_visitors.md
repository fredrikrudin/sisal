# site_visitors.sql

Visitor cards that staff at a site hand out while central cannot be reached. The pages are in [SITE_ADMIN.md](../web/docs/SITE_ADMIN.md#visitor-cards).

| | |
|---|---|
| Runs in | **Each site's own database**, never in the central one |
| Needs | [site_admin](site_admin.md) |
| Other side | [site_staff](site_staff.md#visitor-cards) in the central database |

**This is the only thing at a site that gives access without central**, so it is narrow:

| Limit | How |
|---|---|
| Which cards | Only blank cards that central prepared for this site. A card that central retires stops at the next sync |
| Which doors | Only those that central says every guest may open: common areas, card only, never high security |
| When | Only while `site_connection()` is `offline` or `down`, and with a clock that is right |
| How long | 12 hours from the approval. The offline limit of each door counts as well |
| Who | Central's settings for guests: whether issuers may do it, and whether a second person must approve |
| Afterwards | Everything is sent to central and reviewed there |

```mermaid
stateDiagram-v2
  [*] --> Waiting: register_visit()
  Waiting --> Here: approve_visit(), by somebody else, within an hour
  [*] --> Here: register_visit(), when no second person is needed
  Here --> Ended: end_visit(), or 12 hours
  Waiting --> Ended: end_visit()
```

A waiting card opens nothing.

## What it creates

| Object | Purpose |
|---|---|
| `visitor_card`, `visitor_door`, `visitor_rule` | From central, replaced by every package |
| `visit` | Card, visitor, whom they visit, who handed it out and who approved, the times, and whether central knows |
| `register_visit(by, card, name, host, informed)` | `informed`: staff checked the ID, and the visitor was told how the details are used and agreed |
| `approve_visit(by, visit)` | The second person |
| `end_visit(by, visit, returned)` | Always possible, also when central is back. A card that was not handed back is not used again |
| `visits_to_send()`, `visits_sent(list)` | For the site program: at most five visits at a time, marked as sent only after central has answered |
| `need_visit_staff`, `need_text` | Checks that the functions above share |

## What it replaces

- `check_card()` is renamed `check_ordinary_card()` and called for every other card. A visitor card gets the same kinds of answers. In the door log it has the reference of the visit instead of a person.
- `apply_package()` is renamed `apply_staff()` and wrapped, to take in the three lists.

Visitor cards are never in `local_card` or `local_right`: those must be exactly what central sent, or `site_report()` would not match.

## Names

The site otherwise has no names of people. Here it must: somebody has to know who is in the building. They are **not encrypted** in the site's database, since the site has no data key, so the disk of the server should be. They are deleted here when the visit has ended and central has everything, and at once for a visit that was never approved. No name is in any log.
