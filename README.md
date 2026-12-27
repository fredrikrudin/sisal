# SISAL: Secure Identity System Authentication and Logon

SISAL issues ID cards, verifies people, and decides who may enter a place or use a digital service. It covers employees, external staff and trusted partners across several sites. Every decision is logged, and nobody can grant themselves access.

> **Status: prototype.** The design and the database scripts are detailed enough to discuss and prototype, but not ready for production. See [What is missing](#what-is-missing).

| Card | Guests on site now | Security dashboard |
|:---:|:---:|:---:|
| <img src="docs/card-design/card-front-employee.png" alt="Front of an employee card with photo, QR code and zone tiles" width="190"> | <img src="web/docs/screenshots/95-guest-status.png" alt="Guest status page with guests, vehicles and who they visit" width="330"> | <img src="web/docs/screenshots/84-secdash-admin.png" alt="Security dashboard with panels for reports, held cards and denied entries" width="330"> |

All names, numbers and codes in the pictures are made up.

## What it does

The web demo shows all of this with sample data. The real database is not connected yet.

- **ID cards:** order, approve, print and hand over, with an ID check. Standard and temporary cards, and a [driver permit](web/README.md#driver-permits) as a card of its own.
- **Card checks:** anyone can scan the QR code to see if a card is active. Other systems ask through an [API](web/docs/API.md).
- **Guests:** pre-registration by the host, a temporary card that ends with the visit, parking, and e-mail to guest and host. [Read more](web/README.md#guests).
- **USB scanners** (Zebra, Symbol, Honeywell): scan to check or reissue a card, to compare a passport or driving licence used as ID, and, as an option, to check guests in and out. [Read more](web/README.md#scanning-with-a-usb-scanner).
- **Pictures** for the card: taken with a USB camera at the desk, or imported. Reissue with the stored picture or a new one. [Read more](web/README.md#the-picture-on-the-card).
- **The desk:** guards and helpdesk staff issue cards at their own site, compare the person with what SISAL holds, and can report or hold a card.
- **Consent:** the holder answers about personal data and security vetting before getting a card, and can see and withdraw the answers later. Admins choose what must be ticked and what is only shown. As an option, they can answer by replying to an e-mail. [Read more](web/README.md#consent-from-the-card-holder).
- **Organisation agreements:** a company accepts GDPR and NIS2 terms once for all its people, also those added later. [Read more](web/README.md#agreement-for-a-whole-organisation).
- **Several sites:** one installation, where each site has its own admins, approvals, zones and settings, or uses the default. [Read more](web/README.md#sites).
- **Site servers:** a wizard attaches the server at a new site. It makes a filled-in set-up script, tests the server in ten ways, and needs a second admin. [Read more](web/docs/SITE_SERVER.md).
- **Partner companies:** register their staff and order access, but never grant it.
- **Shared computers:** several people signed in at once, switching with their own second factor, and a quick login screen where up to six issuers scan the QR code beside their name. [Read more](web/README.md#switching-user-and-quick-login).
- **Follow-up:** approvals, security reports and a dashboard per role.
- **Security log (NIS2):** sign-ins, refused requests, changes and look-ups, protected against tampering and kept as long as you choose. [Read more](web/docs/SECURITY_LOG.md).
- **Protection against tampering:** a signed, read-only container, and an alarm to every admin if a page or the code has been changed. [Read more](web/docs/RELEASES.md).
- **Emergency account:** offered at set-up, for the day when no admin can sign in. It takes two security keys together, which are kept apart from each other and from the server. [Read more](web/README.md#emergency-account-break-the-glass).
- **Backup and restore:** encrypted backups on a schedule, a full one and a separate one of settings and accounts. The server can make them but not read them, and a restore takes two admins. [Read more](web/README.md#backup-and-restore).

| Card holder | Partner company | Issuer at the desk |
|:---:|:---:|:---:|
| <img src="web/docs/screenshots/02-user-home.png" alt="A card holder's overview with cards and recent activity" width="280"> | <img src="web/docs/screenshots/06-customer-home.png" alt="A partner company's overview with its agreement and costs" width="280"> | <img src="web/docs/screenshots/75-identity-check-reissue.png" alt="An issuer compares the person at the desk with the card on file" width="280"> |

See [web/README.md](web/README.md) for every view, and [the card design](docs/card-design/README.md) for all sides of the card.

## Design principles

- **PostgreSQL holds the facts and an HSM holds the secrets.** Card keys are never stored in the database.
- **Doors decide locally.** Each controller has a signed copy of the rights it needs. A tap never waits for the central database, so access stays fast and keeps working when the network is down.
- **A right means a zone within a place.** Access to a whole site never opens its sensitive rooms by accident.
- **Four things must agree:** the access right, the credential, the security clearance, and any extra approval.
- **Nothing is anonymous or forgotten.** Every change records who made it and when. Rights are revoked, never deleted.
- **No one acts alone on what matters.** Nobody approves their own request. Powerful roles need a second person to confirm them, and every role ends by itself.

Every access decision answers five questions:

| Question | Answered by | Example |
|---|---|---|
| Who is it? | Person and linked identities | Anna, linked to Entra ID and BankID |
| How is it proven? | Credential | NFC card and PIN |
| Is the person trusted? | Clearance and checks | Register check completed |
| What may they do? | Access right or service role | Office zone at Site A |
| Is it allowed right now? | Approval | A guard approves by video |

## Architecture

```mermaid
flowchart TB
  browsers["Browsers"] --> nginx["nginx (TLS 1.3)"] --> web["Web front end<br/>four views"]
  partners["HR, partners,<br/>identity providers"] --> api["APIs"]
  subgraph central["Central"]
    web --> db[("PostgreSQL<br/>facts, row-level security")]
    api --> db
    keys["HSM or sisal_keys.py<br/>secrets"]
  end
  subgraph site["Each site"]
    sitedb[("Site database<br/>and its own log")] --> doors["Door controllers<br/>decide locally"]
  end
  db -- "signed packages, blocks first" --> sitedb
  keys -. "signs" .-> sitedb
  sitedb -- "log seal: count and hash" --> db
```

- **Central** issues cards, manages rights and approvals, and keeps the history. Other systems never write straight to the database. They go through APIs, and each API has its own identity and only the rights it needs.
- **Sites** each have their own database, holding the rights for their own doors. They fetch only the changes, keep working offline for a set time per zone ([what happens then](web/README.md#when-a-site-loses-contact)), and keep their own logs. Central receives only a seal of each site's log, which shows if the log is changed later.
- **The database enforces the rules itself.** Row-level security limits who sees which data, per role and per place. Triggers stop self-approval, rights beyond the allowed length, and changes that should never happen. A bug in an application therefore cannot reveal another site's data.
- **Sensitive fields are encrypted in the application.** Names and personnummer are encrypted with AES-256-GCM, and personnummer can only be searched by exact match, through a blind index. The database server never sees the keys.

## Repository

| Folder | Contents |
|---|---|
| [`docs/`](docs/) | [Design concept](docs/SISAL_design_concept.docx) (the full design, 14 chapters), a [shorter system description](docs/Secure_ID_and_access_system.docx), and [pictures of the ID card design](docs/card-design/README.md) |
| [`db/`](db/README.md) | PostgreSQL scripts (15 or later, [tested](db/tests/README.md) on every change). Each `.sql` has a `.md` with the same name that explains it. `obsolete/` holds a script that `id06_data.sql` replaced; do not run it |
| [`tools/sisal_keys.py`](tools/sisal_keys.py) | Keys with certificates instead of an HSM. It signs and verifies site packages, and protects data keys |
| [`tools/sisal_site.py`](tools/sisal_site.py) | The program on the server at each site. It fetches signed packages and keeps the site database up to date. [Read more](web/docs/SITE_SERVER.md) |
| [`tools/sisal_release.py`](tools/sisal_release.py) | Builds, signs, checks and starts a release. [Read more](web/docs/RELEASES.md) |
| [`web/`](web/) | Web front end with four views: customer, user, admin and setup/settings. React + shadcn/ui, nginx, FastAPI, MFA with passkeys, and TLS 1.3 to the database. [Read more](web/README.md). New to the code? Start with the [code guide](web/docs/CODE_GUIDE.md) |

### API and connections to other systems

[The SISAL API](web/docs/API.md) describes how door systems, barriers, reception tablets and training systems call SISAL. [Connecting SISAL with other systems](web/docs/INTEGRATIONS.md) says how to do it step by step, which mail and log servers SISAL connects to, and what is not built, such as HR and sign-in with Entra ID.

### Security

[SECURITY.md](SECURITY.md) explains how SISAL protects people, cards and access, how far each measure has come, and how to report a vulnerability.

### Security log (NIS2)

SISAL logs sign-ins, refused attempts, changes, use of admin rights and look-ups of personal data. No function can change an entry, a hash chain shows tampering, and an encrypted copy goes to another server at once. You set how long the log is kept. [Security log](web/docs/SECURITY_LOG.md) explains it, with the rules it follows and what the servers and the network must log themselves.

![The security log](web/docs/screenshots/107-security-log.png)

### Database scripts, in order

Run the scripts as the owner of the tables, against PostgreSQL 15 or later. The base schema (person, actor, history columns) is described in the design concept but is not yet a file. [`db/README.md`](db/README.md) explains the order, what the base schema must contain, and the known gaps.

1. `history_and_access_log.sql`: history and access log
2. `locations_and_access_points.sql`: places, doors, zone within place
3. `service_layer.sql`: services, roles, service access
4. `roles_approval_cost.sql`: conflicts, approval steps, cost centers
5. `holder_identities.sql`: linked identities, Verifiable Credentials
6. `id06_data.sql`: ID06 information
7. `data_access_rights.sql`: rights to the data itself (row-level security)
8. `access_groups_and_site_sync.sql`: access groups, labels, blocks, site sync
9. `sync_roles_and_priorities.sql`, then `admin_accounts.sql`, `issued_cards.sql`, `card_zones.sql`, `cards_to_doors.sql`, `zone_map.sql`, `card_scan.sql`, `keys_and_certificates.sql`, `issuer_role.sql`, `directory_links.sql`, `security_reports.sql`, `driver_permit.sql`, `guests.sql`, `consent.sql`, `security_log.sql`, `guest_scan.sql`, `card_photo.sql`, `consent_reply.sql`, `sites.sql`, `issuing_schedule.sql`, `org_agreement.sql`, `quick_login.sql`, `backup.sql`, `release_integrity.sql`, `emergency_account.sql`, `site_attach.sql`, `site_offline.sql`, `site_staff.sql`, `site_alarm.sql`, `api_keys.sql`

`site_database.sql`, `site_offline_local.sql`, `site_admin.sql` and `site_visitors.sql` run in each site's own database, in that order.

## Getting started

Try the web front end in demo mode. It uses in-memory sample data and needs no database:

```bash
cd web
pip install -r requirements-dev.txt
(cd frontend && npm ci && npm run build)
SISAL_SCHEME=http SISAL_PORT=8000 SISAL_SERVE_STATIC=frontend/dist \
  uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000 for the customer and user views, and http://admin.localhost:8000 for admin and settings. The demo logins are listed in [web/README.md](web/README.md).

Or run the same demo in a container: `cd web && docker compose -f compose.demo.yml up --build`.

Run the tests:

```bash
cd web && python -m pytest -q tests
```

## What is missing

- One complete schema file with all the real tables, tested as a whole.
- Final SQL for employment, assignments, clearance, verification and partners. These exist only as diagrams.
- The web front end on the real database (`PgRepo`), and sign-in through Entra ID, BankID or Freja.
- APIs on the real database for issuing, the guard screen, requests, and transport to sites. The program at the site and its signature checks are ready, but get their data from the demo.
- A program between the door controllers and the site database.
- Scheduled jobs for expiry, reminders, the HR comparison, and deletion after the retention time.
- An independent security test before launch.

Some decisions are still open: whether säkerhetsskydd applies, where each part may run, whether to build or buy, which card type and readers to use, and the offline behaviour of each zone. Chapter 14 of the design concept covers these.

## Legal note

SISAL handles personal data, logs and possibly biometrics. Check GDPR, säkerhetsskydd and Cybersäkerhetslagen (NIS2) before using it. The design documents give general information, not legal advice.

## License

Copyright (c) 2026 Fredrik Rudin. All rights reserved. SISAL is proprietary, not open source: you may read it here, but using, copying, changing or distributing it needs written permission from the owner. See [LICENSE](LICENSE).

Third-party material keeps its own licenses, listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
