# locations_and_access_points.sql

The tree of places, the doors between them, and access rights that are limited to a place.

| | |
|---|---|
| Runs in | Central database, script 2 of 20 |
| Needs | [history_and_access_log](history_and_access_log.md). `access_right` and `access_log` must be **empty**, because both get a new mandatory column. |
| Next | [service_layer](service_layer.md) |

## What it creates

| Object | Purpose |
|---|---|
| `location_type` | The kinds of place: organisation, site, area, building, floor, room, parking, cabinet. |
| `location` | One place. `parent_id` builds the tree. An empty `zone_id` means the zone is inherited from above. |
| `location_tree` | Every ancestor and descendant pair, with depth 0 for the place itself. Kept by a trigger. |
| `access_point` | A door, gate, turnstile, barrier, airlock or lift, from one place to another. |
| `location_zone` (view) | The zone that applies at each place: the nearest one upwards in the tree. |
| `has_access(person, access_point, at)` | Does the person have a right to pass this door at this time? |
| `access_right.location_id` | A right now means "this zone, within this place". It becomes part of the primary key. |

## Rules worth knowing

- **Site and zone are different things.** An office right at Site A opens every office zone below Site A, but not the server room there, because that is another zone.
- **A place cannot be moved.** Moving it would silently change who can enter. Close it (`status` other than 1) and create a new one.
- **Closing a place closes everything below it**, since `has_access()` requires every ancestor to be active.
- `to_location_id` decides which right is needed. Leaving is not checked.
- `has_access()` says nothing about cards, clearance or approval. Those are separate checks.

## How to add a place and a door

```sql
SET LOCAL app.actor_id = '1';
INSERT INTO location (id, parent_id, type_id, code, name, environment, zone_id)
VALUES (3, 2, 4, 'A1', 'Building A1', 'indoor', NULL);          -- NULL = inherit the zone
INSERT INTO access_point (id, name, kind, from_location_id, to_location_id)
VALUES (1, 'A1 main entrance', 'door', 2, 3);
```

Never write to `location_tree` directly.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `maintain_location_tree()` | Trigger: keeps `location_tree`, and stops a place from being moved |
| `log_access()` | Replaces the first version, so `access_log` also records the place |

## Changed later by

| Object | Replaced in |
|---|---|
| `has_access()` | [access_groups_and_site_sync](access_groups_and_site_sync.md), which also counts groups and blocks |
| `access_log.zone_ref`, `location_ref` | [service_layer](service_layer.md) makes them optional |
