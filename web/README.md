# SISAL web

This is the web front end for SISAL (Secure Identity System Authenticated Logon). It has four views on two separate sites:

| Site | View | For |
|---|---|---|
| `sisal.example.com` | **User** | Card holders: their cards (report one lost), their access, access requests, their own door log, and their passkeys and authenticator app |
| `sisal.example.com` | **Customer** | Partner companies: the agreement, their staff, orders and costs. They can register people and order access, but **never grant it** |
| `admin.sisal.example.com` | **Admin** | People search (by name or by exact personnummer), person details, showing a personnummer with a logged reason, blocks, approvals, **card printing** and the log |
| `admin.sisal.example.com` | **Setup and settings** | Places and zones, doors (factors and offline limit), access groups, card designs, identity providers, admin rights (two-person confirmation), emergency-use review, sites and the security policy |

Stack: **React + shadcn/ui** (Tailwind 4, Vite) → **nginx** → **FastAPI** on Uvicorn → **PostgreSQL** over TLS 1.3 with client certificates. Kong OSS can be added later for partner APIs (see `deploy/kong/kong.yml`).

## Run the demo

```bash
pip install -r requirements-dev.txt
cd frontend && npm ci && npm run build && cd ..
SISAL_SCHEME=http SISAL_PORT=8000 SISAL_SERVE_STATIC=frontend/dist \
  uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000 for the customer and user views, and http://admin.localhost:8000 for admin and settings. Chrome and Firefox resolve `*.localhost` by themselves.

The demo keeps all data in memory, and it starts over each time the server restarts. Every sign-in needs a second factor. Add each TOTP secret below to an authenticator app.

| Account | Site | Password | TOTP secret |
|---|---|---|---|
| `anna` (user) | public | `demo-anna-2026` | `A5ISCDH3YEBPJ7XSJB5OH6Q57RVGF3B6` |
| `partner` (customer, Nordbygg AB) | public | `demo-partner-2026` | `2WDQRKUVREXN74TGXMPPHTDST7VT2KPN` |
| `adm-erik` (admin + settings) | admin | `demo-erik-2026` | `JTHSAX67IQG4M6BBMP6W3X7F3YJPC37O` |
| `adm-lisa` (admin only) | admin | `demo-lisa-2026` | `3OZJ73B4XNVWMNSDC4DN74A3D2BCR6GL` |

Admins use the password and code only once, to register a passkey. After that, the password and code stop working, and the admin signs in with the passkey.

## ID card preview and printing

The card follows the agreed **SISAL ID card** design: portrait CR80 (53.98 × 85.60 mm), Barlow and Barlow Condensed (self-hosted, so the strict CSP stays), and three card types.

| Type | Band | Label under the name | Under the name |
| --- | --- | --- | --- |
| Employee | blue `#12407F` | EMPLOYEE | role |
| Contractor | rust `#A33B00` | CONTRACTOR | company |
| Visitor | grey `#3A3F45` | ESCORT ONLY | Visitor |

- **Front:** the company and site in the band, with the site code (NTH) on the right; a faded ghost photo with guilloche waves in the type's tint as a copy guard; the photo; "Valid to" day and year; the QR code; the name, the role or company, and the label; then "Access zones" with the card number and five fixed tiles.
- **Zone tiles A–E**, always in this order and colour (`card_zone` in `card_zones.sql`): A Common areas (yellow), B Offices (light blue), C Operations (green), D Technical (magenta), E Vehicles (purple). A zone the person does not hold shows a dash. A letter is printed only for zones the person can open at their site for at least 90 days. High security has no letter and is never printed.
- **Back:** how to check the card, how to wear it, the 24-hour number for a lost card, and where to send a found card. The company, check address, phone number and post box are issuer settings (`card_text`); the demo uses placeholders.
- **QR code:** a link to `https://<public host>/scan/<code>`. The code is 96 random bits (`qr_ref`, as `new_qr_ref()` in `card_scan.sql`), not the card number, so cards cannot be guessed. It is drawn as a single SVG path from the server, with no markup to inject.
- **Scan page (no sign-in):** green **Active** with the card number and the zones right now, or red **Not active** with a button to call security. Ended, blocked and unknown cards look the same, and the page never shows the name, the photo or the reason. Checks are rate limited and logged without the IP address.
- **Staff: show photo** opens the same card on the admin host (passkey sign-in), with the photo and the reason. That check is logged.
- **Preview:** admins see the front and back under Card printing and on each person. Users see their own cards under Cards, and cannot print them.
- **Steps, as in `issued_cards.sql`:** ordered → approved → printed → handed over (active). The person who ordered the card, and the person who gets it, cannot approve it. Nobody handles their own card. A blocked person, an order not yet approved, or a missing approved photo stops the print.
- **Print:** the server first logs the print and freezes the layout, so the card says exactly what was recorded and can never be changed afterwards (`printed_enc`). The browser then prints the front and back as two portrait CR80 pages. Card printers such as Zebra, Evolis and HID Fargo take CR80 as the paper size; turn on duplex. A reprint, for example after a printer jam, is allowed until the hand-over and is logged with a count. An active card is never reprinted; issue a new card instead. See [docs/sample-card-print-CR80.pdf](docs/sample-card-print-CR80.pdf).
- **Hand-over** needs an ID check (passport, national ID card or driving licence). It activates the card and ends any older card of the same kind.

| Front, employee | Front, contractor | Back | Scan: active | Scan: not active |
| --- | --- | --- | --- | --- |
| ![](docs/screenshots/30-card-front-employee.png) | ![](docs/screenshots/31-card-front-contractor.png) | ![](docs/screenshots/32-card-back.png) | ![](docs/screenshots/25-scan-active.png) | ![](docs/screenshots/26-scan-not-active.png) |

## Security, in short

**Sign-in and MFA**
- Public site: password (argon2id) plus a TOTP code or a passkey. A passkey alone also works, because a passkey with PIN or fingerprint counts as two factors.
- Admin site: passkey with user verification only. The first sign-in is a one-time bootstrap that can do nothing except register a passkey. In production, `open_admin_session()` in `admin_accounts.sql` opens the admin session in the database, and the database itself refuses fewer than two factors.
- Each site is its own WebAuthn relying party, so an admin passkey only works on the admin host. Phishing-resistant origin checks, single-use challenges, and detection of cloned keys through the signature counter.
- Each TOTP code works only once. The TOTP secrets are stored encrypted.
- An account locks for 15 minutes after 5 failed attempts. Login is rate-limited per IP and per username, in nginx and in the app. A wrong username and a wrong password get the same answer, and take the same time.

**Sessions**
- The session cookie is a random token named `__Host-sisal`, with `HttpOnly`, `Secure`, `SameSite=Strict` and no `Domain`. The server stores only its hash. The token is replaced at every step up, and on logout it is dropped on the server.
- Inactivity limits: 15 minutes on the public site, 10 minutes on the admin site. Absolute limits: 8 hours and 4 hours (1 hour for emergency accounts). Blocking a person signs them out everywhere at once.
- CSRF protection: an `Origin` and `Sec-Fetch-Site` check, a per-session token in a header, and JSON-only requests.

**Separation**
- The admin site gets its own host name, open only to the internal network, with a client certificate checked by nginx. The admin and settings API returns 404 on the public host, and the other way round.
- The admin code is in a separate JavaScript bundle that the public site never serves.
- Admin accounts are separate from ordinary logins, as `admin_accounts.sql` requires. Nobody approves their own request, blocks themselves, confirms a right they gave or received, or reviews their own emergency use.

**Data and database**
- Every database call uses TLS 1.3 with `sslmode=verify-full` and client-certificate login (`deploy/postgresql.md`). The app checks `pg_stat_ssl` when it starts.
- There are two database logins, `app_user` and `app_admin`, and neither owns a table, so row-level security always applies. `app.actor_id` and `app.admin_session` are set per transaction with `SET LOCAL`.
- Names, personnummer and TOTP secrets are encrypted with AES-256-GCM, and the ciphertext is bound to its table, column and row. The format is byte-compatible with `DataKey` in `sisal_keys.py`. Personnummer is searched through a blind index (HMAC). Showing one needs a stated reason, and every reading is logged.
- Strict CSP (`script-src 'self'`), HSTS preload, `frame-ancestors 'none'`, `no-referrer`, `no-store` on API responses, and no public API docs.

## Tests

```bash
python -m pytest -q tests                                        # 46 security, rule, card and scan tests, with a software passkey
SISAL_TEST_PG_DIR=/path/to/certs python -m pytest tests/test_db_tls.py   # 5 TLS tests against real PostgreSQL
```

## Not done yet (before production)

1. **`PgRepo`**: the PostgreSQL version of `repo.py`. The real tables for person, employment, partner and approvals exist only as diagrams (design concept, chapter 14), so the views run on the in-memory `DemoRepo` for now. `SISAL_MODE=production` stops with a clear message until `PgRepo` exists.
2. **Shared session store.** Sessions are kept in memory, so run one worker. For more workers, keep sessions in `admin_session` and a matching user-session table.
3. **Sign-in through Entra ID, BankID or Freja (OIDC)**, linked through `person_identity`.
4. **The data-keys passphrase** from a systemd credential or an HSM, and key rotation through `crypto_key`.
5. **An independent penetration test before launch**, as the design concept recommends.

## Layout

```
sisal_web/          FastAPI app: config, security, sessions, auth (MFA), crypto, db, repo, views/
frontend/           React + shadcn/ui; index.html = public bundle, admin.html = admin bundle
deploy/nginx/       nginx config for both hosts, headers and proxy snippets
deploy/kong/        Kong OSS config, ready for a future partner API
deploy/systemd/     hardened service unit
deploy/postgresql.md TLS and pg_hba setup
tests/              pytest, including a software WebAuthn authenticator
```
