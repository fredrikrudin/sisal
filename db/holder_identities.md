# holder_identities.sql

Links a person to their sign-in identities (Entra ID, BankID and others) and handles Verifiable Credentials.

| | |
|---|---|
| Runs in | Central database, script 5 of 23 |
| Needs | [roles_approval_cost](roles_approval_cost.md) |
| Next | [id06_data](id06_data.md) |

## What it creates

| Object | Purpose |
|---|---|
| `identity_provider` | A trusted provider: protocol, exact issuer, highest assurance level, and whether it may enrol or sign in. |
| `person_identity` | One person's identity at one provider, with assurance and how it was proven. |
| `vc_type` | A kind of Verifiable Credential, and how long it may last. |
| `vc_trusted_issuer` | Whose credentials SISAL accepts, for which type. |
| `issued_vc` | Credentials SISAL has put in someone's wallet. |
| `vc_presentation` | Proof that a credential was asked for and checked. |

It also replaces `log_change()`. From here on, any column ending in `_enc` or `_bidx`, and `public_data`, stays out of the history. **New tables get this protection only if their secret columns follow that naming.**

## Rules worth knowing

- **One external identity belongs to one person**, and cannot be moved to another.
- The provider's permanent ID is stored as a blind index (`subject_bidx`). `subject_enc` is filled only if the value must be read back.
- An identity cannot have a higher assurance than its provider allows.
- `issuer` is the exact issuer or tenant, never a wildcard.
- A presentation has a one-time `nonce`, expires, and can be completed once. It stores which claims were asked for, **not their values**.
- A revoked `issued_vc` cannot be made valid again.

## Not the same as directory links

`person_identity` is for **sign-in**. `person_directory_link` in [directory_links](directory_links.md) is only for matching and sync.

## Status codes

`vc_presentation.result`: 1 waiting, 2 accepted, 3 rejected.

## Helpers and triggers

| Name | Purpose |
|---|---|
| `check_identity()` | Trigger: provider enabled, assurance within its limit, identity not moved |
| `check_issued_vc()` | Trigger: length limit, and no way back from revoked |
| `check_presentation()` | Trigger: completed once, in time, and from a trusted issuer |
