# org_agreement.sql

The agreement of a whole organisation on personal data (GDPR) and security (NIS2), accepted once for all its people. Also consents that are shown to the card holder but need not be ticked.

| | |
|---|---|
| Runs in | Central database, script 29 |
| Needs | [consent](consent.md), [sites](sites.md) and what they need. |
| Same rules in the app | [`web/sisal_web/orgterms.py`](../web/sisal_web/orgterms.py), and the consent functions in `repo.py` |
| Next | [release_integrity](release_integrity.md) |

```bash
psql -v ON_ERROR_STOP=1 -d sisal -f org_agreement.sql
```

```mermaid
flowchart LR
  org["The organisation accepts<br/>accept_org_agreement()"] --> force{"In force?"}
  card["Card before hand-over<br/>set_card_org()"] --> force
  force -- yes --> opt["gdpr: shown, optional"]
  force -- no --> pol["gdpr: as consent_policy says"]
  vet["ssl: always as consent_policy says"] --> over
  opt --> over["Hand-over"]
  pol --> over
```

## What it creates

| Object | Purpose |
|---|---|
| `org_agreement` | One entry each time an organisation accepts or ends. Both texts, who entered it and how, and the representative: name encrypted, title, and a reference to the signed paper. |
| `org_signer` | Who may sign for a partner in the customer portal. |
| `card_org` | The organisation a card's holder belongs to, and which agreement applied at the hand-over. |
| `card_consent_shown` | The first time the holder was shown or sent the text. |
| `card_consent.unticked` | New column: optional parts that were left without a tick. |

It replaces `consent_missing()`, `check_consent()` and the view `consent_to_follow_up` from [consent](consent.md).

## What must be ticked

| Part | Must be a yes when |
|---|---|
| `gdpr` | `consent_policy.gdpr_required` is on, **and** the holder's organisation has no agreement in force |
| `ssl` (säkerhetsskyddslagen) | `consent_policy.ssl_required` is on. The agreement never changes this |

When nothing must be ticked, the holder must still have been shown the text, or have answered.

## Functions

| Function | Who |
|---|---|
| `accept_org_agreement(org, version, lang, sv, en, ref, name_enc, key_id, title, reference)`, `end_org_agreement(org)` | Admins of every site, for any organisation. Signers of a partner, for their own |
| `set_org_signer(org, person, may)` | Admins of every site |
| `set_card_org(card, org)` | Right to update the card, before the hand-over. Never your own |
| `card_agreement(card)` | The holder and the desk. Status, date and texts, never who signed |
| `consent_required(card)` | Which parts must be a yes |
| `read_consent(card, version, lang, body)`, `read_consent_by_link(...)` | "I have read this", with nothing ticked. Only when nothing must be ticked, and never over an earlier yes or no |
| `note_consent_shown(card, mailed)`, `note_consent_shown_by_link(secret_hash, from)` | The text has been shown or sent. Not counted when the admin who made the link may be the one who opened it |

## Rules worth knowing

- **It is not a consent from the person.** `card_consent` keeps what each person answered. An optional part without a tick is `false` and listed in `unticked`: not a yes, and not a refusal. "I do not consent" is still a refusal, also when the part is optional.
- **It follows the people.** `card_org` points at the organisation, so an agreement that ends stops counting for every card not yet handed over. Cards in use go on.
- **Entries are never changed or deleted.** Accept again to add a new one, for example when the text has changed. The old one counts until then.
- **Guests** belong to no organisation, so `set_card_org()` refuses them.

## What the application must do

- **Call `set_card_org()` for every card order**, and again if the person changes organisation before the hand-over. The base schema decides who belongs where, so the database cannot check it. Without it the holder's own yes is needed.
- Ask for the reference to the signed paper when an admin enters a partner's agreement. The database does not know which organisation is the own company.
- Encrypt the representative's name with the agreement's `ref` as the context, and call `note_consent_shown(card, true)` when a consent mail has been sent.

Tests: [`tests/test_org_agreement.py`](tests/test_org_agreement.py).
