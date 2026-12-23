# consent.sql

The holder's consent for a card, saved with the card, and who has read the information at their first sign-in (logging, personal data, security vetting).

| | |
|---|---|
| Runs in | Central database, script 22 |
| Needs | [guests](guests.md). **Set `app.actor_id` first**, or the script fails |
| Next | [security_log](security_log.md) |
| Changed later by | [org_agreement](org_agreement.md): the organisation's agreement makes `gdpr` optional, and optional parts are shown without being required |

```bash
PGOPTIONS="-c app.actor_id=1" psql -v ON_ERROR_STOP=1 -d sisal -f consent.sql
```

## What it creates

| Object | Purpose |
|---|---|
| `consent_policy` | One row: which of the two parts must be a yes before a card is handed over. Both from the start. Off: shown, but optional. |
| `consent_text` | Exactly what people saw: version, language and text. The same text is kept once. No personal data. |
| `card_consent` | One row for each answer: card, time, yes or no to each part, how it was given, the witness at the desk, and `by_other`: a sign that somebody else answered by link. |
| `consent_link` | Links in e-mails and QR codes. Only the SHA-256 of the secret, and at most ten for each card. Also the admin who made it and their network address. |
| `system_notice_read` | Who has read the information at the first sign-in, when, and which text. |
| `consent_to_follow_up` | View: cards in use where the holder has withdrawn, or said no to a part. |

## The two parts

| Column | About | Basis |
|---|---|---|
| `gdpr` | Personal data for the card and access | GDPR, articles 6(1)(a) and 7 |
| `ssl` | Register check and special personal investigation | Säkerhetsskyddslagen (2018:585), chapter 3, section 18. SSL here is **not** the encryption |

## Functions

| Function | Who |
|---|---|
| `answer_consent(card, gdpr, ssl, version, lang, body)` | The holder signed in, or an admin at the desk, who becomes the witness |
| `new_consent_link(card, secret_hash, from)`, `log_consent_mail(card, status, error)` | Right to update the card. Never your own |
| `consent_by_link(secret_hash)`, `link_doubt(secret_hash, from)`, `answer_consent_by_link(...)` | `app_scan`, the public page |
| `consent_missing(card)` | `app_admin`. Which required parts are missing |
| `read_system_notice(version, lang, body)` | Anyone signed in |

## Rules worth knowing

- **The trigger `trg_consent` on `issued_card` is the rule.** A card cannot become `active` while a required part is missing, whichever function is used.
- **Answers and texts are never changed.** A new answer is a new row, and the last one counts. Two noes after a yes is a withdrawal.
- **Whoever has a link can answer**, also the admin who made it. `link_doubt()` says `signed_in` when the browser is signed in as another person, and `address` when it has the same network address as the admin. The answer still counts, but is marked in `by_other`. An admin on another network is not seen.
- **A withdrawal does not end the card.** An admin decides, with help of `consent_to_follow_up`.
- `card_consent.how` gets the value `reply` in [consent_reply](consent_reply.md), for answers by e-mail.
- A link works until the card ends, so a guest without a sign-in can also withdraw.
- Cards that were handed over before this script have no answer. They keep working.
- The answers are deleted with the card. For guests that is `delete_old_guests()`.

## Good to know

- The application makes the secret, sends it in the part of the address after `#`, and gives the database only the hash.
- `mail_log` accepts the kind `consent`. The address is not saved.
- [Tested](tests/README.md) on every change.
