# issuer_role.sql

The issuer role for a guard or helpdesk, and the settings for when a second person must approve.

| | |
|---|---|
| Runs in | Central database, script 17 |
| Needs | [keys_and_certificates](keys_and_certificates.md). **Set `app.actor_id` first**, or the script fails |
| Next | [directory_links](directory_links.md) |
| Changed later by | [sites](sites.md): the settings and the issuer's zones per site |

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
| `set_approval_policy(code, on)` | Changes a setting. Needs `admin/update` everywhere. After [sites](sites.md), turning one off waits for a second admin. |
| `may_give_zone(zone, place, direct)` | May I give this zone here? With `direct`, a zone-limited role counts only if no second person is needed. |
| `limited_access_request` | Access an issuer has asked for, until someone decides. |
| `request_limited_access()`, `decide_limited_access()` | Ask, and decide. The person needs an ID card, and the access ends with it at the latest. The card is looked at again when the request is approved. |
| `id_card_until(person)` | When the person's last ID card ends. Used by the two above. |

It also removes the constraint `card_two_person` from `issued_card`, so that the setting `card_order` decides, and replaces `approve_card()` and the two row rules for writing `access_right`.

**What an issuer cannot do:** create people other than [guests](guests.md), see a personnummer, block anyone, read the log, or handle their own card or access.

## After running it

An issuer cannot be limited until you choose the zones. **Do this before you give the role to anyone**, because a role without zones here is not limited:

```sql
INSERT INTO data_role_zone (role_id, zone_id)
  SELECT r.id, z.id FROM data_role r, zone z WHERE r.code = 'issuer' AND z.name IN ('Common areas', 'Parking');
```

Then give the role per site with `admin_right`, and let a second person confirm it.

## Good to know

- With `card_order` off, the person who ordered a card may approve it. Nobody can ever approve their own card, and a [held card](security_reports.md) still needs another admin.
- The person who approves an issuer's request is saved as `access_right.approved_by`, so `access_log` shows the approver.
- With `limited_access` off, an issuer writes `access_right` directly. Nothing in the database ties that access to the card, so the application must set `valid_to`.
- If your base schema has more mandatory columns in `access_right`, adjust the `INSERT` in `decide_limited_access()`.

## Changed later by

`approve_card()` is replaced again in [security_reports](security_reports.md), which adds held cards, and in [guests](guests.md), which adds guests. The role also gets the right `guest` there, and `photo/update` in [card_photo](card_photo.md).
