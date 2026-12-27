# Connecting SISAL with other systems

What can be connected to SISAL today, how to do it, and what is not built. Every address and field is in [API.md](API.md).

> **What works today:** the connections marked *Works* run in the demo, and can be tried there. **SISAL itself still runs only as a demo with sample data in memory**, so nothing here is ready for real people or real doors. See [what is missing](../../README.md#what-is-missing).

```mermaid
flowchart LR
  subgraph callers["They call SISAL"]
    doors["Door system,<br/>reception tablet"]
    barrier["Barrier"]
    training["Training system"]
    site["Server at a site"]
  end
  subgraph called["SISAL calls them"]
    smtp["Mail server (SMTP)"]
    imap["Consent mailbox (IMAP)"]
    log["Log server (syslog)"]
    pg[("PostgreSQL")]
  end
  doors & barrier & training -- "key, https" --> sisal["SISAL"]
  site -- "signed messages, https" --> sisal
  sisal -- TLS --> smtp & imap & log
  sisal -. "not used yet" .-> pg
```

| System | Direction | How | State |
|---|---|---|---|
| [Door system, online](#door-systems) | It asks SISAL | `POST /api/verify/v1/card` | Works |
| [Door system, local](#door-systems) | It asks the database at the site | `check_card()` | The database works. **The program between it and the doors is not built** |
| Anyone who only needs [yes or no about a card](API.md#is-this-card-active) | It asks SISAL, also from outside | `POST /api/verify/v1/active` | Works |
| [Reception tablet, partner gate](#reception-and-partner-gates) | It asks SISAL | `POST /api/verify/v1/card`, `GET …/guests` | Works |
| [Barrier, parking](#barriers-and-parking) | It asks SISAL | `POST /api/verify/v1/vehicle` | Works, for guests' cars |
| [Training system](#training-systems) | It tells SISAL | `POST /api/verify/v1/permit-clearance` | Works |
| [Server at a site](SITE_SERVER.md) | It calls SISAL | A wizard and a script | Works |
| [Mail server](#mail-server) | SISAL sends | SMTP over TLS | Works |
| [Consent mailbox](#consent-mailbox) | SISAL reads | IMAP over TLS | Works, but not with Microsoft 365 |
| [Log server](#log-server) | SISAL sends | Syslog over TLS | Works |
| [Active Directory, Entra ID](#active-directory-and-entra-id) | None | An admin types the IDs | **Matching only.** SISAL never contacts them |
| [Partner systems from outside](#from-outside-through-a-gateway) | They ask SISAL | Kong in front | **A draft that does not work yet** |
| HR, sign-in with Entra ID or BankID, ID06, SMS, events | | | [Not built](#what-is-not-built) |

## Before you connect

A system that calls SISAL needs all of these. The first two are checked by nginx, before SISAL sees the call.

| | |
|---|---|
| **The right network** | The API is on the admin host. Add the system's address to `allow` in [`sisal.conf`](../deploy/nginx/sisal.conf) if it is outside the networks there |
| **A client certificate** | nginx asks for one from the SISAL CA on the whole admin host, also for this API. Issue one for each system, and never share one. SISAL has no tool for making them: use your own CA |
| **Trust** | The system must trust the CA behind SISAL's https certificate, and check it. Never turn that check off |
| **TLS 1.3** | nginx accepts nothing older. Ask the supplier of the system whether it can |
| **A key** | See below |

**1. Make a key** under **Setup and settings > API > API keys**. You need the setup right. One key for each system, with a name that you will recognise in the log. If a supplier or a partner runs the system, let them [register](../README.md#registering-without-an-invitation) or [invite them](../README.md#api-keys-and-invitations) instead: they get the key themselves, and you never see it.

![API keys, with their rights, sites and last day](screenshots/56-verify-clients.png)

**2. Give it as little as possible:** only the sites it works at, and only the [rights](API.md#keys-and-rights) it needs.

**3. Store the key** in the system's secret store. It is shown once. Never put it in code, in an address or in a mail.

**4. Try it** with a call that changes nothing, for example an unknown car.

**5. Look afterwards:** the same page shows when the key was last used, and the [security log](SECURITY_LOG.md) shows refused calls.

**Changing a key:** choose **New key**, and how long the old one works beside it: 24 hours or 7 days. Put the new key in the system before then. Whoever was invited does this on their own page, `https://<public host>/api-keys`, and can stop the old key earlier. **If a key has leaked**, let the old one stop at once, or revoke the key.

## Try it in the demo

Start [the demo](../README.md#run-the-demo). These keys work only there:

| Key | Rights |
|---|---|
| `svk_demo-reception-tablet-2026` | Check cards and see why. Site North only |
| `svk_demo-training-system-2026` | Driver permit clearance. Every site |
| `svk_demo-parking-barrier-2026` | Guests' cars, and guests. Every site |

```bash
curl http://admin.localhost:8000/api/verify/v1/vehicle \
  -H "Authorization: Bearer svk_demo-parking-barrier-2026" -H "Content-Type: application/json" \
  -d '{"plate": "dem-01a"}'
```

The codes on the demo's cards are new at every start. Sign in as `anna`, open her card and scan the QR code: the last part of the link is the code for `qr`.

### Example in Python

Only the standard library. The important part is at the end: **every fault means no**.

```python
import json, ssl, urllib.error, urllib.request

SISAL = "https://admin.sisal.example.com"
KEY = open("/run/secrets/sisal-key").read().strip()
tls = ssl.create_default_context(cafile="/etc/door/sisal-ca.crt")       # checks SISAL's certificate
tls.load_cert_chain("/etc/door/client.crt", "/etc/door/client.key")     # shows ours to nginx


def may_open(credential: str, door: int, factors: int) -> bool:
    """May this card open the door now? credential: read from the chip after the reader has proved that it is genuine."""
    req = urllib.request.Request(f"{SISAL}/api/verify/v1/card", json.dumps({"credential": credential, "door": door}).encode(),
                                 {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=3, context=tls) as r:
            d = json.load(r)["door"]
        return d["allowed"] is True and factors >= d["factors_needed"]
    except (OSError, ValueError, KeyError, TypeError) as e:             # no answer, an error or something unexpected
        print(f"SISAL gave no answer: {e}")
        return False
```

## Door systems

| | Online | Local |
|---|---|---|
| Asks | SISAL, over the network | The database on the server at the site |
| Without contact with SISAL | Locked | Works until the [offline limit](SITE_SERVER.md#without-contact) of the door |
| Knows a door by | Its number | Its reference, a UUID |
| State | Works | You must build the program between the doors and the database |

**Choose local for real doors.** Online suits a gate with a guard, or a door where locked is good enough when the network is down.

**Online:** send `credential` and `door` to [`/api/verify/v1/card`](API.md#check-a-card). Open only when `door.allowed` is `true` and as many factors as `factors_needed` have been shown. No page shows the number of a door yet. It is `id` under `doors` in the answer from `/api/settings`: sign in as an admin with the setup right, open **Settings > Doors**, and look under *Network* in the browser's developer tools.

**Local:** [attach a server to the site](SITE_SERVER.md), and let a program on that server call one function for each card:

```sql
SELECT door_ref, name, place FROM local_door;                 -- once, to match the doors
SELECT check_card('<door_ref>', '<credential>', '{2}');       -- {2}: a PIN has been shown. {3}: biometrics. {}: only the card
```

**Only `allow` opens.** The other answers are in [site_database.md](../../db/site_database.md#the-door-decision). Every call is logged at the site. Give the program a database login of its own that may run `check_card()` and nothing more; no script creates that one yet.

For both:

- The reader must prove that the chip is genuine first. Otherwise a copied reference opens the door. Send `NULL` as the card to `check_card()` when that fails.
- Choose readers with OSDP Secure Channel, so that nobody can listen on the cable.
- Emergency exit must never depend on SISAL.
- **SISAL cannot write the chip on a card yet**, and the type of card is not decided.

## Reception and partner gates

1. Read the QR code. It is a link: send only the last 24 characters, as `qr`.
2. Show green for `active`, otherwise red. The QR code can be copied, so a person must compare the picture on the card.
3. Give the right **See the reason** only to a tablet that staff use. Do not show the reason to the person with the card.
4. For a list of guests, use a key with the right **Read guests**. It holds names and phone numbers, so ask again when it is needed, and do not save it.

## Barriers and parking

The camera reads the number plate and calls [`/api/verify/v1/vehicle`](API.md#vehicles). Give the key only the right **Look up vehicles**, which shows no names. Open when `parking_allowed` is `true`. Decide yourself what happens with `expected_today`, a guest who has not been at the desk yet.

Number plates are easy to copy, so do not let a plate alone open the way to anything but parking. Employees' cars are not in the answer.

## Training systems

The system tells SISAL who has passed or lost a [driver permit](../README.md#driver-permits) level.

1. **Link the people first.** SISAL finds a person only through an account that an admin has linked: open the person > **Directory accounts**. This is done by hand, one person at a time. There is no import.
2. **Choose the ID** that both systems have:

   | ID | Where it is found |
   |---|---|
   | `entra_object_id` | Entra admin centre > the user > *Object ID* |
   | `ad_sid` | `(Get-ADUser anna).SID.Value`. It changes if the account moves to another domain |
   | `system` and `external_id` | Any name and number, such as an employee number in the HR system. Exactly as in SISAL |

3. **Set the levels** under Settings > Driver permits. `level` and `owner` in the call must match them. For a partner company, `owner` is `org:` and a number that no page shows yet: it is in the answer from `/api/settings/permits`, under *Network* in the browser's developer tools on that page.
4. **Call** [`/api/verify/v1/permit-clearance`](API.md#driver-permit-clearance) when something changes. A call can be repeated safely.
5. **404** means that nobody is linked to the account. Put it on a list for an admin, and do not try again and again.

**`"cleared": false` ends the person's permit at once.** Test with one person before you let a system send for everybody.

## What SISAL connects to

SISAL always checks the other server's certificate, and never sends anything unencrypted. Open these in the firewall, from the SISAL server only:

| To | Port | Set in |
|---|---|---|
| Mail server | 587 (STARTTLS) or 465 (TLS) | Settings > E-mail |
| Consent mailbox | 993 (TLS) or 143 (STARTTLS) | Settings > Consent by e-mail |
| Log server | 6514 | `SISAL_LOG_HOST` in the service environment |
| PostgreSQL | 5432 | `SISAL_DB_*` in the service environment. Not used until the web app runs on the database |

The passwords for mail are encrypted and never shown again. SISAL calls no web API anywhere: it sends no webhooks and asks no cloud service. Two things need the internet, but not from the server: a [passkey on a phone](../README.md#second-factor-by-qr-code) uses the browser's own service, and the set-up of a site server fetches packages unless you [give it a folder](SITE_SERVER.md#the-set-up-script).

### Mail server

One default server, and a server of its own for each site that wants one. The certificate must be valid for the name you type and come from a CA that the SISAL server trusts. **Test connection** signs in, and **Send** sends a test mail. SISAL signs in with a user name and password, or without. OAuth is not built, so a service that accepts nothing else needs a relay in between. [Which mails are sent](../README.md#e-mail-to-guest-and-host).

### Consent mailbox

Only for the option [consent by replying to an e-mail](../README.md#consent-by-replying-to-an-e-mail-option). It needs a mailbox of its own that accepts a password over IMAP. **Microsoft 365 does not.** SISAL deletes the replies that it has read.

### Log server

Every entry in the security log is sent at once, as JSON in syslog (RFC 5425), to any log system that takes it: rsyslog, or a SIEM. [SECURITY_LOG.md](SECURITY_LOG.md#the-copy-on-another-server) has the settings, and an example for rsyslog.

This is also **the only way for another system to hear what happens in SISAL**. A SIEM can raise an alarm on it, for example when a site loses contact. One entry:

```json
{"seq": 412, "at": "2026-12-27T16:11:58.969419Z", "category": "read", "event": "guests read by a system", "result": "ok",
 "who": "api:Parking barrier (demo)", "ip": "10.0.4.17", "portal": "admin", "detail": "GET /api/verify/v1/guests", "site": "",
 "prev": "9f2c…", "hash": "41ab…"}
```

## Active Directory and Entra ID

SISAL never contacts them. A person can have [the ID of their account](../README.md#directory-accounts-ad-entra-id-other) in SISAL, so that other systems can name the person without a name or personnummer. Nobody can sign in with it, nothing is fetched, and **an account that is closed in AD changes nothing in SISAL**: end the card and the access in SISAL too.

## From outside, through a gateway

The API is for the internal network. For partners, [`kong.yml`](../deploy/kong/kong.yml) is a draft with Kong in front. **It has not been tried, and does not work as it is:**

| What | Why |
|---|---|
| SISAL answers 421, *Unknown host* | Kong calls `127.0.0.1`, and SISAL accepts only its own host names. Kong must send `Host:` with the name of the **public** site. On the admin host SISAL also asks for the client certificate that nginx has checked |
| The partner API gives 404 | `/api/partner/v1` is in the file, but not in SISAL |
| The address of the caller | Kong must be in `SISAL_TRUSTED_PROXIES` and overwrite `X-Real-IP` and `X-Forwarded-For`, or limits and logs get the wrong address |

Before partners use it, let Kong also ask for a client certificate or limit the addresses, and never let it pass on anything but `/api/verify/v1`. A partner's key should have only their sites and no rights beyond checking cards. Until then, an invited partner can sign up for a key and look after it from outside, but from outside use it only for [yes or no about a card](API.md#is-this-card-active).

## What is not built

| System | Today | What is prepared |
|---|---|---|
| **HR** | People are entered by hand, and leavers must be ended by hand | The design: data goes one way, from HR to SISAL, with a comparison every night. **HR must never be able to start a blocked card again** |
| **Sign-in with Entra ID, BankID or Freja** | Password and second factor, or a passkey | The tables in [holder_identities.sql](../../db/holder_identities.md) |
| **Roles to AD or Entra ID groups** | Nothing is sent | `external_id` on a role in [service_layer.sql](../../db/service_layer.md) |
| **Partner companies' own systems** | They use the customer pages | The draft for Kong |
| **ID06** | Nothing is fetched | [id06_data.sql](../../db/id06_data.md), for reference only. It gives no access |
| **Digital wallet** (EUDI, Verifiable Credentials) | Nothing | The tables in [holder_identities.sql](../../db/holder_identities.md) |
| **Events and webhooks** | Only the copy of the security log | |
| **SMS, and alarms by e-mail** | Nothing | |

The [design concept](../../docs/SISAL_design_concept.docx), figure 3, has eight APIs. This is how far they have come:

| In the design | Today |
|---|---|
| People API (HR) | Not built |
| Identity API (Entra ID, BankID) | Not built |
| Partner API | Not built |
| Admin API | Only SISAL's own pages, with [internal addresses](API_INTERNAL.md) |
| Door sync API | Works: [`/api/site/v1`](API.md#site-servers) |
| Decision API | Works in part: [`/api/verify/v1/card`](API.md#check-a-card) with `door`. There is no answer *pending* |
| Role sync API | Not built |
| Event API | Not built. The site keeps its own door log |

## For developers

### A new address for other systems

1. **Rule first,** as a method on `DemoRepo` in `repo.py`. Take the `VerifyClient`, and answer only for `client.sites`. Log a change as `api:<name>`.
2. **Endpoint** in [`views/verify.py`](../sisal_web/views/verify.py) with `Depends(verify_client)`, which checks the key and the limit. Give every field a maximum length.
3. **A right of its own** when the answer holds personal data or the call changes something. It needs a dependency like `guest_client` in `views/verify.py`, and a line in `SCOPES` in [`api_keys.py`](../sisal_web/api_keys.py), in [`shared/api-keys.tsx`](../frontend/src/shared/api-keys.tsx) and in `valid_key_scopes()` in [`db/api_keys.sql`](../../db/api_keys.md).
4. **A line in `READS`** in `security.py` if it shows personal data, so that it is logged.
5. **Never** a name or personnummer as input for finding a person, and no answer that shows whether an unknown person exists.
6. **Tests** in `tests/test_security.py`: without a key, without the right, for another site, and too large.
7. **The database:** the same rule in `db/`, for the role `app_api`.
8. **The docs:** [API.md](API.md), this page, and `python docs/list-api.py` for the [list of addresses](API_INTERNAL.md).

An address under `/api/verify/` needs nothing in nginx. Another prefix must be added to `MACHINES` in `security.py`, and closed on the public host both there and in `sisal.conf`. Within `v1`, only add fields. Removing or changing one needs a `v2`.

### A new system that SISAL calls

- **Copy [`mailer.py`](../sisal_web/mailer.py):** a certificate that is always checked, at least TLS 1.2, a short time limit, and an error in SISAL's own words, since the other server's text can hold personal data.
- **Never let a slow system stop a card.** Do the call after the answer, as a background task or an hourly job in `main.py`.
- **Secrets** are encrypted with the data key and never sent back to the browser. If a wrong address could send data to a stranger, put it in the environment (`config.py`) and not on a page.
- **Send as little as possible:** references and not names.
- **What comes in is only facts.** It may take a right away at once, but giving one must follow the same approval as for everybody else.
- Add it to `run_checks()` in `install.py`, so that the installation check tests it, and to the firewall list above.
- **A new program or service from outside** is also a question of contract and personal data. Ask your data protection officer first.
