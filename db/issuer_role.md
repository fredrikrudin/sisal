# issuer_role.sql

The issuer role for a guard or helpdesk, and the settings for when a second person must approve.

| | |
|---|---|
| Runs in | Central database, script 17 of 20 |
| Needs | [keys_and_certificates](keys_and_certificates.md). **Set `app.actor_id` first**, or the script fails |
| Next | [directory_links](directory_links.md) |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f issuer_role.sql
```

## What it creates

| Object | Purpose |
|---|---|
| Role `issuer` in `data_role` | Reads basic data, handles photos and cards, reads and gives access. Lasts at most 365 days and needs a second person to confirm. |
| `data_role_zone` | The zones a role may give. A role with no rows here is not limited. |
| `approval_policy` | The two settings `card_order` and `limited_access`, both **on** from the start. |
| `needs_second(code)` | Is a second person needed? An unknown code answers yes. |
| `set_approval_policy(code, on)` | Changes a setting. Needs `admin/update` everywhere. |
| `may_give_zone(zone, place, direct)` | May I give this zone here? With `direct`, a zone-limited role counts only if no second person is needed. |
| `limited_access_request` | Access an issuer has asked for, until someone decides. |
| `request_limited_access()`, `decide_limited_access()` | Ask, and decide. |

It also replaces `approve_card()` and the two row rules for writing `access_right`.

**What an issuer cannot do:** create people, see a personnummer, block anyone, read the log, or handle their own card or access.

## After running it

An issuer cannot be limited until you choose the zones. **Do this before you give the role to anyone**, because a role without zones here is not limited:

```sql
INSERT INTO data_role_zone (role_id, zone_id)
  SELECT r.id, z.id FROM data_role r, zone z WHERE r.code = 'issuer' AND z.name IN ('Common areas', 'Parking');
```

Then give the role per site with `admin_right`, and let a second person confirm it.

## Known gaps

- **Turning off `card_order` does not work yet.** `approve_card()` then lets the person who ordered the card approve it, but the constraint `CHECK (approved_by <> ordered_by)` from [issued_cards](issued_cards.md) still refuses it. The safe behaviour wins, and the card stays `ordered`.
- `decide_limited_access()` does not fill in `access_right.approved_by`, so `access_log` has no approver for that access. The approver is in `limited_access_request.decided_by`.
- If your base schema has more mandatory columns in `access_right`, adjust the `INSERT` in that function.
