# roles_approval_cost.sql

Role hierarchy, forbidden role combinations, approval in steps, and what access costs.

| | |
|---|---|
| Runs in | Central database, script 4 of 22 |
| Needs | [service_layer](service_layer.md) |
| Next | [holder_identities](holder_identities.md) |

## What it creates

| Area | Objects |
|---|---|
| Cost | `cost_center`, `service_role.monthly_cost`, `cost_center_id` on employment, assignment, request and grant, view `monthly_cost_per_center` |
| Hierarchy | `role_inclusion`, `effective_roles(role)` |
| Conflicts | `role_conflict`, `conflict_exception`, `conflicts_between(a, b)`, view `current_conflicts` |
| Approval | `approval_step`, `approval_delegate`, `supervisor_of(person)`, extra columns on the approval tables |

## How a request becomes access

1. An `approval_request` is created with status 1 (pending).
2. Each `approval_step` of the rule is decided **in order**, with one row in `approval_decision` (1 approve, 2 deny).
3. The last approval sets status 2 (approved). Any denial sets status 3 at once.
4. Inserting into `service_access` with that `request_id` uses the request up (status 4). It works once.

| Approver kind | Who that is |
|---|---|
| `supervisor` | An employee's manager, or an external's sponsor |
| `service_owner` | The owner of the service |
| `cost_owner` | The owner of the cost center on the request |
| `role` | Anyone who holds `approver_role_id`, directly or through the hierarchy |

A stand-in in `approval_delegate` may decide instead of the first three.

## Triggers that enforce the rules

| Trigger function | On | Stops |
|---|---|---|
| `check_inclusion()` | `role_inclusion` | Roles that include each other in a circle |
| `check_role_conflict()` | `service_access` | Conflicting roles, counting inherited ones. Severity `exception` passes if a valid `conflict_exception` covers the whole period |
| `check_decision()` | `approval_decision` | Wrong step, wrong person, self-approval, and any change to a decision |
| `check_request()` | `service_access` | A role with approval steps granted without an approved request |
| `protect_grant()` | `service_access` | Swapping person or role, or extending the end date |

## Rules worth knowing

- A rule **without** steps skips the step checks. That keeps older one-step rules working.
- Each conflict pair is stored once, with `role_a < role_b`.
- `check_role_conflict()` locks the person's row, so two grants at the same moment cannot slip past each other.
- A new conflict rule does not remove existing access. `current_conflicts` finds those cases.

## Changed later by

[data_access_rights](data_access_rights.md) makes the two views follow the rights of the person asking.
