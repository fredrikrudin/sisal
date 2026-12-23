# consent_reply.sql

The card holder can answer the consent mail by replying to it. **Off** until an admin turns it on. The link in the mail works without it.

| | |
|---|---|
| Runs in | Central database, script 26 |
| Needs | [consent](consent.md) and [guests](guests.md). **Set `app.actor_id` first**, or the script fails |
| Next | [sites](sites.md) |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f consent_reply.sql
```

## How it works

```mermaid
sequenceDiagram
  participant D as Desk (app_admin)
  participant H as Card holder
  participant M as Mailbox
  participant J as Job (app_sync)
  D->>H: Mail with a reference in the subject. new_consent_reply_ref()
  H->>M: Reply: I consent to ...
  J->>M: Reads every two minutes
  J->>J: consent_reply_card(), then answer_consent_by_reply()<br/>or consent_reply_from_other()
  J->>H: Saved, or not understood. log_reply_mail()
  J->>M: Deletes the reply
```

## What it creates

| Object | Purpose |
|---|---|
| `consent_reply_mail` | One row: on or off, the address for replies, its mailbox (IMAP over TLS), and for how many days a yes counts |
| `consent_reply_ref` | One row for each mail that can be answered: hash of the reference, keyed hash of the address, the texts, and whether it is used |

It also adds `reply` to `card_consent.how` and to `mail_log.kind`.

## Functions

| Function | Who |
|---|---|
| `new_consent_reply_ref(card, secret_hash, sender_bidx, version, sv, en)` | `app_admin`, with the right to update the card. Never your own |
| `consent_reply_wait(card)` | `app_admin`. The latest mail that can still be answered with a yes, and how many replies were unclear or came from another address |
| `consent_reply_card(secret_hash, sender_bidx)` | `app_sync`. The card a reply belongs to, or empty |
| `consent_reply_from_other(secret_hash)` | `app_sync`, when the one above is empty. Counts a reply from another address for the desk, and returns the card for the log |
| `answer_consent_by_reply(secret_hash, sender_bidx, gdpr, ssl, lang)` | `app_sync`. `saved`, `same` (that no was already saved) or `not_counted` |
| `unclear_consent_reply(secret_hash, sender_bidx)`, `log_reply_mail(card, status, error)` | `app_sync` |
| `delete_old_reply_refs()` | `app_sync`, every hour. Forgets the references of cards that have ended |

## Rules worth knowing

- **The reference and the address must both be right.** An address alone is easy to fake.
- **A yes counts once**, until `yes_until`, and not if the card has had another answer since (`trg_reply_refs`). A no counts until the card ends, so a consent can be withdrawn the way it was given.
- **No address and no words from a reply are saved.** `sender_bidx` is an HMAC from the application's data key.
- An admin can write the mailbox password but not read it. A new server or user clears it.
- The answer is saved with the text that the mail had, even if the text has changed since.
- The database cannot see whether a reply is clear. That is decided in `read_answer()` in `web/sisal_web/replies.py`.

## Good to know

- SMS is not built. `channel` is there for it: allow `sms` in the check, and let `sender_bidx` be the hash of the phone number.
- [Tested](tests/README.md) on every change.
