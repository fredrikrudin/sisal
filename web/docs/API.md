# The SISAL API

How other systems call SISAL: door systems, barriers, reception tablets, training systems and the servers at the sites. How to connect a system step by step, and what SISAL itself connects to, is in [INTEGRATIONS.md](INTEGRATIONS.md).

> **What works today:** every address here answers, in the demo. **SISAL runs only as a demo with sample data in memory**, so nothing can be connected for real until the web app uses PostgreSQL. Expect small changes before then.

| API | For | Proof | State |
|---|---|---|---|
| [`/api/verify/v1`](#the-api-for-systems) | Door systems, barriers, reception, training systems | A key for each system | Works in the demo |
| [`/api/site/v1`](#site-servers) | The program on a site's own server | A signature on every message | Works with the program `sisal_site.py` |
| [`/api/scan`](#the-public-card-check) | People who scan the QR code on a card | None | Works in the demo |
| [`/api/health`](#health) | Monitoring | None | Works |
| `/api/partner/v1` | Partner companies | | **Does not exist.** Only named in the Kong file |
| All other addresses | SISAL's own pages | Session cookie | Internal, listed in [API_INTERNAL.md](API_INTERNAL.md) |

SISAL serves no OpenAPI page, on purpose: `docs_url` and `openapi_url` are off.

## The API for systems

| | |
|---|---|
| Address | `https://admin.sisal.example.com/api/verify/v1/…`, on the internal network. nginx answers 404 on the public host, except for [yes or no](#is-this-card-active) |
| Key | `Authorization: Bearer svk_…` |
| Client certificate | nginx asks for one on the admin host in production, also from systems. See [Before you connect](INTEGRATIONS.md#before-you-connect) |
| Format | JSON in UTF-8. A `POST` needs `Content-Type: application/json` and a `Content-Length`, and may be at most 4 KB |
| Times | ISO 8601 with time zone, in UTC: `2026-12-27T16:12:19.863403+00:00`. Days are `2026-12-27` |
| Version | `v1` is in the address |

### Keys and rights

An admin with the setup right makes a key under **Setup and settings > API > API keys**, or [invites somebody outside](../README.md#api-keys-and-invitations) who then looks after their own. A key is shown once, and SISAL keeps only its hash.

![API keys, with their rights, sites and last day](screenshots/56-verify-clients.png)

**Every key can ask [is this card active?](#is-this-card-active)** and gets only yes or no. Anyone can [register for such a key](../README.md#registering-without-an-invitation), unless an admin has closed the registration. Some systems call the key an API token.

For anything more, an admin gives the key one or more of these rights:

| Right (scope) | On the page | Gives |
|---|---|---|
| `verify` | Check cards | [Check a card](#check-a-card) |
| `reason` | See the reason | The field `result` in that answer. Needs `verify` |
| `permit_clearance` | Driver permit clearance | [Driver permit clearance](#driver-permit-clearance) |
| `vehicles` | Look up vehicles | [Vehicles](#vehicles), without names |
| `guests` | Read guests | [Guests](#guests), with names and phone numbers, and [vehicles](#vehicles) |

**A key that somebody has made themselves** has the rights and sites that an admin has given that person, and lasts a year. When that access ends, the key still gets yes or no.

**Sites:** a key works for every site, or for one or more. With some, it knows only the doors, guests, vehicles and people of those sites. An admin can change the rights and the sites later. The key stays the same, and the change counts at the next call.

**Last day:** the key works to the end of that day, in Swedish time. The key of somebody outside always has one. After it the answer is 401.

**A new key:** when a key is reissued, the old one works for 0 hours, 24 hours or 7 days more. Rights, sites and last day are the same.

### Is this card active?

`POST /api/verify/v1/active`, with any key. **This address is also on the public host**, `https://sisal.example.com/api/verify/v1/active`, and needs no client certificate there.

| Field | | |
|---|---|---|
| `qr` | One of these two | The 24 characters 0–9 and A–F from the QR code. The code itself is a link: send only the last part |
| `credential` | | The card's reference, a UUID, as read from the chip |

```bash
curl https://sisal.example.com/api/verify/v1/active \
  -H "Authorization: Bearer $SISAL_KEY" -H "Content-Type: application/json" \
  -d '{"qr": "F48EE0624508DE0D314542D0"}'
```

```json
{"active": true}
```

- **There is nothing else in the answer.** A card that has ended, is blocked or does not exist gets the same `{"active": false}`.
- The printed number is not accepted, because it is easy to guess. The code in the QR is random.
- Yes does not say who holds the card, and a QR code can be copied. Compare the picture on the card with the person.
- It is no right to pass. A door must use [check a card](#check-a-card).

### Check a card

`POST /api/verify/v1/card`, with the right `verify`.

| Field | | |
|---|---|---|
| `qr` | One of these two | The 24 characters 0–9 and A–F from the QR code. The code itself is a link, `https://<public host>/scan/<code>`: send only the last part |
| `credential` | | The card's reference, a UUID, as read from the chip |
| `door` | Optional | The number of a door: may this card open it now? |

```bash
curl https://admin.sisal.example.com/api/verify/v1/card \
  -H "Authorization: Bearer $SISAL_KEY" -H "Content-Type: application/json" \
  -d '{"qr": "F48EE0624508DE0D314542D0", "door": 1}'
```

```json
{
  "active": true,
  "card_no": "7K4M-92QX",
  "checked_at": "2026-12-27T16:12:19.863403+00:00",
  "result": "ok",
  "kind": "id",
  "valid_to": "2028-01-31T16:12:19.564815+00:00",
  "site": "Site North",
  "zones": [
    {"mark": "A", "fill": "#F7C600", "ink": "#11181F", "held": true},
    {"mark": "B", "fill": "#7CC8F2", "ink": "#11181F", "held": true},
    {"mark": "–", "fill": "#FFFFFF", "ink": "#6A747D", "held": false},
    {"mark": "–", "fill": "#FFFFFF", "ink": "#6A747D", "held": false},
    {"mark": "E", "fill": "#3B2A80", "ink": "#FFFFFF", "held": true}
  ],
  "door": {"id": 1, "name": "A1 main entrance", "allowed": true, "factors_needed": 1}
}
```

| Field | When | Meaning |
|---|---|---|
| `active` | Always | Is the card good right now? |
| `card_no` | Always | The printed number, or `null` for an unknown card |
| `checked_at` | Always | The time of the answer |
| `result` | With the right `reason` | `ok`, or why not. See below |
| `kind` | Active | `id`, or `permit` for a driver permit |
| `valid_to` | Active | The card ends at this time |
| `site`, `zones` | Active ID card | The zones the person has now at that site: the one the key works for, or the person's home site when it works for several. Always five, A to E in that order; `held` says which. `fill` and `ink` are colours to show |
| `permit` | Active driver permit | `owner`, and `levels` with `code`, `name` and `vehicle` |
| `door` | When you sent `door` | `allowed`, and `factors_needed`: 1 is the card alone, 2 or 3 means that you must also ask for a PIN or biometrics. It is `null` when not allowed |

- **`active` is not a right to pass.** For a door, use only `door.allowed`, and only when `factors_needed` has been met. A driver permit never opens a door.
- **An answer about a card is always 200**, also for one that is ended, blocked or unknown. Without the right `reason` all of them look alike, except that `card_no` is filled in when the card exists.
- There is never a name, picture or personnummer in the answer.
- The printed number is not accepted as input, because it is easy to guess.
- **SISAL cannot see if a card is a copy.** A QR code can be photographed. For a door, the reader must first prove that the chip is genuine, and then send `credential`.

`result` is one of:

| Value | Meaning |
|---|---|
| `ok` | Active |
| `not_handed_over` | Ordered, approved or printed, but not given to the holder |
| `expired` | The end date has passed |
| `blocked` | The person is blocked, everywhere or at all the sites of the key |
| `lost`, `stolen`, `damaged`, `returned`, `replaced`, `cancelled`, `left` | Why the card was ended |
| `clearance` | A driver permit whose clearance has ended |
| `unknown` | No such card |

More can be added. Treat a value you do not know as *not active*.

### Driver permit clearance

`POST /api/verify/v1/permit-clearance`, with the right `permit_clearance`. A training system says that a person has passed a level, or has lost it. It gives nobody a permit: an issuer can then order one.

| Field | | |
|---|---|---|
| `person` | Required | One of `{"entra_object_id": "…"}`, `{"ad_sid": "S-1-5-21-…"}`, or `{"system": "Nordbygg HR", "external_id": "NB-20417"}` |
| `owner` | Required | Whose levels: `site:<name>`, `org:<number>` for a partner company, or `own` |
| `level` | Required | 1 to 3 letters or digits, as under Settings > Driver permits |
| `cleared` | Optional, `true` | `false` takes the clearance away |
| `valid_to` | Optional | `2028-12-31`. The clearance ends **when that day begins** (UTC), so send the day after the last one |

```json
{"person": {"entra_object_id": "6b9f2c1e-8d4a-4e3b-9c5f-1a2b3c4d5e6f"}, "owner": "site:Site North", "level": "B", "valid_to": "2028-12-31"}
```

```json
{"ok": true, "cleared": true, "level": "B", "owner": "site:Site North"}
```

- The person must have been [linked to that account](INTEGRATIONS.md#training-systems) by an admin first. There is no search by name or personnummer.
- **Taking a clearance away ends every permit with that level at once**, the whole card. A new clearance does not start it again.
- A new clearance replaces the one before, so the same call can be sent again.
- `cleared` in the answer repeats what you sent. A `valid_to` in the past is accepted, and then works like taking the clearance away.

### Guests

`GET /api/verify/v1/guests`, with the right `guests`. Everyone who is here or expected. `?site=Site%20North` gives one site; a site that the key does not know gives an empty list.

```json
{
  "checked_at": "2026-12-27T16:11:58.969419+00:00",
  "guests": [
    {
      "ref": "e1187244-f8ad-49ef-b3ef-b63e94afac7b",
      "guest": "Maria Sandell",
      "company": "Exempel AB",
      "site": "Site North",
      "host": {"name": "Anna Lindqvist", "phone": "+46 70 174 06 05"},
      "status": "on_site",
      "first_day": "2026-12-27",
      "last_day": "2026-12-27",
      "vehicle": {"plate": "DEM 01A", "parking_allowed": true}
    }
  ]
}
```

| `status` | Meaning |
|---|---|
| `expected` | Pre-registered, not here yet |
| `missed` | Never came, and the last day has passed |
| `waiting` | At the desk; somebody must approve |
| `ready` | The card can be handed over |
| `on_site` | Has the card |
| `overdue` | The time is up, but not checked out |

`vehicle` is `null` without a car, and `company` can be empty. `ref` stays the same for the whole visit. **The answer is personal data**: show it, and do not save it. SISAL deletes its own copy some time after the visit, and cannot delete yours.

### Vehicles

`POST /api/verify/v1/vehicle`, with the right `vehicles` or `guests`. Does this car belong to a guest? No names in the answer, so it suits a barrier.

```json
{"plate": "dem-01a", "site": "Site North"}
```

```json
{"checked_at": "2026-12-27T16:11:58.989636+00:00", "known": true, "parking_allowed": true, "expected_today": false, "site": "Site North", "last_day": "2026-12-27"}
```

- `plate` is 2 to 15 characters. Spaces, dashes and case do not matter. `site` is optional.
- `parking_allowed`: the guest is here and may park. `expected_today`: pre-registered for today, but not at the desk yet. Whether the barrier opens for them is your choice.
- An unknown car gets the same answer with `false`, and `null` for `site` and `last_day`. **Only guests' cars are known**, not those of employees.

### Errors

An error is `{"detail": "…"}`, in English and meant for people. Decide from the status, never from the text.

| Status | Meaning | Do |
|---|---|---|
| 400 | A value is wrong: an unknown level, site or company, a SID or GUID with the wrong form | Correct it |
| 401 | The key is missing, wrong or revoked, or has ended | Stop, and tell an admin |
| 403 | The key lacks the right, or the client certificate is missing | Stop, and tell an admin |
| 404 | No such door for this key, or nobody is linked to that account | Correct it |
| 413, 415 | Too large, or not JSON | Correct the program |
| 421 | The host name is not one that SISAL knows | Correct the address |
| 422 | A field is missing or has the wrong form. The text names the field, never its value | Correct it |
| 429 | Too many requests. There is no `Retry-After` | Wait up to a minute |
| 5xx, no answer | SISAL cannot answer | Try again a few times, with longer pauses. **Keep the door closed** |

nginx can also answer 400 (a bad certificate), 403 (the wrong network), 404, 429 and 502, with HTML instead of JSON.

### Limits and logging

| Limit | |
|---|---|
| Calls with a key | 600 a minute for each key |
| *Is this card active?* | 60 a minute for all keys of somebody outside together |
| Wrong keys | 30 a minute for each address |
| Everything through nginx | 20 a second for each address, and 40 more at once |

- **In the security log**, as `api:<name of the system>`: changed clearances, refused calls, and reading guests and vehicles (the same call again within five minutes is one entry).
- **Card checks** are kept apart, with the card, the time and the system. The page with the keys shows how many calls each has made, and when it was last used.

## The public card check

`GET /api/scan/<24 characters>` on the public host. It is what the page behind the QR code calls. It needs no key, allows 30 checks a minute for each address, and is made for people: **a system should have a key** and use the API above.

The answer has `active`, `card_no`, `checked_at`, `security_phone`, and for an active card `kind`, `staff_url` and either `site` and `zones` or `permit`. Never why a card is not active.

## Site servers

`/api/site/v1` on the admin host is for `sisal_site.py`, the program on [the server at each site](SITE_SERVER.md). **Use that program and do not write your own**: it also checks the signatures, and fails safely. This is for whoever maintains it. The code is [`site_link.py`](../sisal_web/site_link.py) and [`tools/sisal_site.py`](../../tools/sisal_site.py).

**Every call** is a `POST` of at most 64 KB. The text is signed, not encrypted, so it must go over https:

```json
{"message": "{\"node\": \"west-1\", \"at\": 1798387819.2, \"nonce\": \"0b6c…\", …}", "signature": "MEUCIQ…"}
```

| Part | |
|---|---|
| `message` | JSON **as text**, checked exactly as it was sent. Always has `node` (the name of the server), `at` (seconds since 1970) and `nonce` (new each time) |
| `signature` | Base64 of an ECDSA signature (P-256, SHA-256, DER) of `SISAL-SITE-V1`, a zero byte, the last part of the address (`package`), a zero byte, and the message |

SISAL refuses a message that is more than five minutes old or has been used before. In `hello` it is the code that works once, and the time is used to see if the server's clock is right.

| Address | Also in the message | Answer |
|---|---|---|
| `hello` | `code`, the one-time code. The body also has `public`: the server's public key (DER, base64) | `site`, `root` (the root certificate) and `package`: signed, and without anyone in it |
| `report` | What the server found when it tested itself | `state` and `checks` |
| `state` | | `state`: how far the approval has come |
| `package` | `since` and `term`: the version it has, and from which central server | A signed package |
| `synced` | What `site_report()` in the [site database](../../db/site_database.md) gives, and `stops`: what the guards have stopped | `{"state": "attached"}`, or 400 when it is not what SISAL sent. Then fetch again with `since` 0 |
| `visits` | `visits`: at most 20 visitor cards that were handed out while offline | `{"taken": 2}` |

**A signed package** is `{"cert", "sig", "package"}`, all in base64. `sig` covers `SISAL-PACKAGE-V1`, a zero byte and the package. The certificate must come from the root that the server was given when it was attached, and be made for signing packages. `verify_package()` in [`sisal_keys.py`](../../tools/sisal_keys.py) checks all of that. What is in `changes` is described in [cards_to_doors.md](../../db/cards_to_doors.md#the-package-format).

401 means that SISAL cannot tell which server it is, or that it is not approved. 429 comes after 30 refused calls in a minute from one address.

## Health

`GET /api/health` gives `{"ok": true}` on both hosts. It says only that the program answers, not that the database, the mail or the sites work. Ask with the right host name, or the answer is 421. The [installation check](../README.md#database-e-mail-and-installation-check-settings) in Settings tests the rest.
