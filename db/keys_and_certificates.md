# keys_and_certificates.sql

A register of the keys and certificates in use. **Private keys are never stored here.**

| | |
|---|---|
| Runs in | Central database, script 16 of 22 |
| Needs | [card_scan](card_scan.md) |
| Data class added | `keys` |
| Works with | [`tools/sisal_keys.py`](../tools/sisal_keys.py), which creates the keys |
| Next | [issuer_role](issuer_role.md) |

## What it creates

| Object | Purpose |
|---|---|
| `crypto_key` | One row per key. Its `id` is the `key_id` stored next to every encrypted value. |
| `protect_key()` | Trigger: a key cannot be changed or taken back into use. |
| `keys_to_renew` (view) | Active keys that end within 60 days. |

| Purpose | Used for |
|---|---|
| `package-signing` | Signing packages to the sites |
| `data-keys` | Wrapping the key that encrypts names, photos and personnummer. Only this kind has a `wrapped_key` |
| `card-ca` | Issuing card certificates |

| Status | Meaning |
|---|---|
| `active` | In use. One per purpose and server |
| `old` | Only for decrypting or verifying older data |
| `blocked` | Not trusted. Final |

## Changing a key

1. Create the new certificate with `sisal_keys.py issue`.
2. Set the current key to `old`.
3. Insert the new key as `active`, in the same transaction.
4. Keep the old one for as long as any row uses its `key_id`.

`cert_sha256` must match `cert_der`, or the insert fails.
