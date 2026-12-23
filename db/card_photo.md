# card_photo.sql

Pictures taken with a camera or imported at the desk, and the choice between the stored picture and a new one when a card is issued or reissued.

| | |
|---|---|
| Runs in | Central database, script 25 |
| Needs | [guest_scan](guest_scan.md). **Set `app.actor_id` first**, or the script fails |
| Next | [sites](sites.md), which reads the setting `card_order` of the card's site |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f card_photo.sql
```

## What it creates

| Object | Purpose |
|---|---|
| `person_photo.source`, `taken_by` | Camera or import, and who took it |
| `person_photo.replaced_at`, `deleted_at` | When a newer one was approved, and when the image was deleted. The row stays, since old cards refer to it |
| `add_photo(id, ref, person, image, key, source, card)` | Stores a picture the desk has said OK to. Answers `new` (waits) or `approved` |
| `may_review_photo(photo)` | May I approve or reject it? |
| `delete_old_photos()` | Nightly job, for `app_sync` |
| `photo_ready()`, `store_photo()` | Help the others. Not for direct use |

It replaces `review_photo()`, `protect_card()` and `card_print_data()`, and `approve_card()` gets a second parameter. `app_admin` can no longer insert into `person_photo` directly. The issuer role gets the right `photo/update`, because issuers already approve other people's card orders, and a new picture comes with them.

## How to use it

```sql
SELECT add_photo(501, '<uuid>', 4, '\x…', 1::smallint, 'camera');                       -- new: waits for someone else
SELECT order_card(…, p_photo => 501, …);                                                -- with the new picture
SELECT order_card(…, p_photo => (SELECT id FROM person_photo                            -- or with the stored one
                                  WHERE person_id = 4 AND status = 'approved' AND replaced_at IS NULL), …);
SELECT approve_card(77, 501);                                                           -- card and picture in one step
SELECT add_photo(502, '<uuid>', 4, '\x…', 1::smallint, 'import', 77);                   -- another one for card 77
SELECT review_photo(502, true);                                                         -- a picture on its own
```

## Rules worth knowing

- **At most one stored picture and one that waits** per person. Taking another replaces the one that waits, and deletes its image.
- The stored picture is used until the new one is approved.
- **Nobody approves a picture they took**, unless the setting `card_order` is off. Nobody handles their own picture. A picture on a [held card](security_reports.md) needs a full admin.
- `approve_card()` must be told which new picture the approver saw. If it was changed in the meantime, the call fails.
- A card can be ordered with a new picture, and get another until it is printed. It cannot be printed before the picture is approved.
- A rejected picture loses its image at once, and the card goes back to the stored one.
- `delete_old_photos()` deletes the image 30 days after a picture was replaced, or taken but never approved. A picture on a card that has not ended is kept.
- `image_enc` is encrypted for `person_photo.image_enc:<public_ref>`, so the application chooses the `ref` first. The image is never in `change_history`.
- A guest has no picture.

The same rules for the demo are in `web/sisal_web/repo.py`, from `stored_photo()` to `delete_old_photos()`.

## Known gaps

The stored picture of someone who has left has no end date (`delete_after` is `infinity`). Set one when it is decided how long people without a card are kept.
