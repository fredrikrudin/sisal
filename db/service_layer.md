# service_layer.sql

Digital services next to the physical places: which systems exist, which roles they have, and who holds them.

| | |
|---|---|
| Runs in | Central database, script 3 of 22 |
| Needs | [locations_and_access_points](locations_and_access_points.md) |
| Next | [roles_approval_cost](roles_approval_cost.md) |

## What it creates

| Object | Purpose |
|---|---|
| `service_type` | physical, it_system, cloud, network, ot, function. |
| `service` | A service with an owner and its confidentiality, integrity and availability classes (1 to 4). |
| `service_location` | Where the service applies (`covers`) or where its equipment stands (`hosted_in`). |
| `service_dependency` | Which service depends on which. |
| `service_role` | What a person can be in a service. `external_id` can hold the matching group in the identity platform. |
| `service_access` | Who holds which role, from when to when, approved by whom. |
| `check_service_access()` | Trigger: stops self-approval and grants longer than the role allows. |
| `log_service_access()` | Trigger: writes `access_log`. |
| `current_access` (view) | Everything a person has right now, physical and digital together. |

It also changes two older tables: `approval_rule` can now apply to a service role, and `access_log` holds either a zone with a place, or a service role.

## Rules worth knowing

- **Privileged roles must have a `max_days`**, so admin rights always expire.
- **Nobody approves their own access.** The check compares the approving actor's person with the receiver.
- `current_access` shows direct rights only. Access through groups (added later) is in `door_right`, see [access_groups_and_site_sync](access_groups_and_site_sync.md).

## Depends on names in the base schema

The script drops the constraint `approval_rule_check` by name and replaces it with `approval_rule_target`. If your base schema gives that constraint another name, the script stops and rolls back.

## Changed later by

[roles_approval_cost](roles_approval_cost.md) adds cost, role conflicts and approval steps to these tables.
