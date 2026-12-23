# SISAL: Secure Identity System Authenticated Logon

SISAL issues ID cards, verifies people, and decides who may enter a place or use a digital service. It covers employees, external staff and trusted partners across several sites. Every decision is logged, and nobody can grant themselves access.

> **Status: prototype.** The design and the database scripts are detailed enough to discuss and prototype, but not ready for production. See [What is missing](#what-is-missing).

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

```
                 ┌────────────────────── central ──────────────────────┐
 HR, partners ──►│  APIs ──► PostgreSQL (facts, RLS) ◄── web front end │◄── browsers (nginx)
 identity (OIDC) │              │            HSM / sisal_keys.py      │
                 └──────────────┼──────────────────────────────────────┘
                     signed packages, blocks first
                                ▼
                 ┌──────── each site ────────┐
                 │ site database + own log   │──► seal (count + hash) to central
                 │ door controllers decide   │
                 └───────────────────────────┘
```

- **Central** issues cards, manages rights and approvals, and keeps the history. Other systems never write straight to the database. They go through APIs, and each API has its own identity and only the rights it needs.
- **Sites** each have their own database, holding the rights for their own doors. They fetch only the changes, keep working offline for a set time per zone, and keep their own logs. Central receives only a seal of each site's log, which shows if the log is changed later.
- **The database enforces the rules itself.** Row-level security limits who sees which data, per role and per place. Triggers stop self-approval, rights beyond the allowed length, and changes that should never happen. A bug in an application therefore cannot reveal another site's data.
- **Sensitive fields are encrypted in the application.** Names and personnummer are encrypted with AES-256-GCM, and personnummer can only be searched by exact match, through a blind index. The database server never sees the keys.

## Repository

| Folder | Contents |
|---|---|
| [`docs/`](docs/) | [Design concept](docs/SISAL_design_concept.docx) (the full design, 14 chapters) a [shorter system description](docs/Secure_ID_and_access_system.docx), and [pictures of the ID card design](docs/card-design/README.md) |
| [`db/`](db/README.md) | PostgreSQL scripts (15+, tested on 16). Each `.sql` has a `.md` with the same name that explains it. `obsolete/` holds a script that `id06_data.sql` replaced; do not run it |
| [`tools/sisal_keys.py`](tools/sisal_keys.py) | Keys with certificates instead of an HSM. It signs and verifies site packages, and protects data keys |
| [`web/`](web/) | Web front end with four views: customer, user, admin and setup/settings. React + shadcn/ui, nginx, FastAPI, MFA with passkeys, and TLS 1.3 to the database. [Read more](web/README.md). New to the code? Start with the [code guide](web/docs/CODE_GUIDE.md) |

### Security log (NIS2)

SISAL logs sign-ins, refused attempts, changes, use of admin rights and look-ups of personal data. No function can change an entry, a hash chain shows tampering, and an encrypted copy goes to another server at once. You set how long the log is kept. [Security log](web/docs/SECURITY_LOG.md) explains it, with the rules it follows and what the servers and the network must log themselves.

![The security log](web/docs/screenshots/100-security-log.png)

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
9. `sync_roles_and_priorities.sql`, then `admin_accounts.sql`, `issued_cards.sql`, `card_zones.sql`, `cards_to_doors.sql`, `zone_map.sql`, `card_scan.sql`, `keys_and_certificates.sql`, `issuer_role.sql`, `directory_links.sql`, `security_reports.sql`, `driver_permit.sql`, `guests.sql`, `consent.sql`, `security_log.sql`

`site_database.sql` runs in each site's own database.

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
- APIs for issuing, the guard screen, requests, transport to sites and signature checks.
- Scheduled jobs for expiry, reminders, the HR comparison, and deletion after the retention time.
- An independent security test before launch.

Some decisions are still open: whether säkerhetsskydd applies, where each part may run, whether to build or buy, which card type and readers to use, and the offline behaviour of each zone. Chapter 14 of the design concept covers these.

## Legal note

SISAL handles personal data, logs and possibly biometrics. Check GDPR, säkerhetsskydd and Cybersäkerhetslagen (NIS2) before using it. The design documents give general information, not legal advice.

## License

Copyright (c) 2026 Fredrik Rudin. All rights reserved. SISAL is proprietary, not open source: you may read it here, but using, copying, changing or distributing it needs written permission from the owner. See [LICENSE](LICENSE).

Third-party material keeps its own licenses, listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
