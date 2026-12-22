# SISAL web

This is the web front end for SISAL (Secure Identity System Authenticated Logon). It has four views on two separate sites:

| Site | View | For |
|---|---|---|
| `sisal.example.com` | **User** | Card holders: their cards (report one lost), their access, access requests, their own door log, and their passkeys and authenticator app |
| `sisal.example.com` | **Customer** | Partner companies: the agreement, their staff, orders and costs. They can register people and order access, but **never grant it** |
| `admin.sisal.example.com` | **Admin** | People search (by name or by exact personnummer), person details, showing a personnummer with a logged reason, blocks, approvals and the log |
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

### Or run it in a container

With Docker, nothing else needs to be installed:

```bash
docker compose -f compose.demo.yml up --build
```

The addresses and logins are the same. The container runs as an ordinary user with a read-only file system, and it is only reachable from your own computer. Keep it that way: the logins below are public, so never open the demo to a network or enter real people. This image is only for the demo. It is not the production setup.

GitHub Actions builds the image for every change on `main` and publishes it to `ghcr.io/fredrikrudin/sisal-demo` (amd64). The package is private until someone changes that in its settings on GitHub.

The demo keeps all data in memory, and it starts over each time the server restarts. Every sign-in needs a second factor. Add each TOTP secret below to an authenticator app.

| Account | Site | Password | TOTP secret |
|---|---|---|---|
| `anna` (user) | public | `demo-anna-2026` | `A5ISCDH3YEBPJ7XSJB5OH6Q57RVGF3B6` |
| `partner` (customer, Nordbygg AB) | public | `demo-partner-2026` | `2WDQRKUVREXN74TGXMPPHTDST7VT2KPN` |
| `adm-erik` (admin + settings) | admin | `demo-erik-2026` | `JTHSAX67IQG4M6BBMP6W3X7F3YJPC37O` |
| `adm-lisa` (admin only) | admin | `demo-lisa-2026` | `3OZJ73B4XNVWMNSDC4DN74A3D2BCR6GL` |

Admins use the password and code only once, to register a passkey. After that, the password and code stop working, and the admin signs in with the passkey.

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
python -m pytest -q tests                                        # 37 security and rule tests, with a software passkey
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
deploy/demo-smoke-test.sh  checks a built demo image
Dockerfile, compose.demo.yml  the demo in a container
tests/              pytest, including a software WebAuthn authenticator
```
