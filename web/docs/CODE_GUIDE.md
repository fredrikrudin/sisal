# Code guide

For someone who opens the SISAL code for the first time. It says where things are, how a request travels through the code, and where to make common changes. What the product does is described in [web/README.md](../README.md), and the database scripts in [db/README.md](../../db/README.md).

## Read in this order

1. [`sisal_web/main.py`](../sisal_web/main.py): how the app is put together.
2. [`sisal_web/security.py`](../sisal_web/security.py) and [`deps.py`](../sisal_web/deps.py): what every request must pass, and who may call what.
3. [`sisal_web/repo.py`](../sisal_web/repo.py): the data and all business rules.
4. One view, for example [`views/user.py`](../sisal_web/views/user.py), next to its page [`public/user.tsx`](../frontend/src/public/user.tsx).
5. [`tests/test_security.py`](../tests/test_security.py): each test's name says which rule it protects.

## Two modes

| Mode | Data | State |
|---|---|---|
| `demo` (default) | `DemoRepo`: sample data in memory, new at every start | Works |
| `production` | PostgreSQL through `db.py` | **Does not start yet.** `create_app()` stops with an error until a PostgreSQL version of `DemoRepo` (called `PgRepo` in the docs) exists |

The scripts in `db/` hold the same rules for the database. The demo never runs them, so **a rule changed in `repo.py` must also be changed in `db/`**, and the other way round.

## How a request travels

```
browser
  │  lib/api.ts adds the CSRF token
nginx                         production only: TLS, client certificate on the admin host, rate limits
  │
security.EdgeMiddleware       known host, right API for the host, same origin, JSON only, size
  │
views/*.py or auth.py         the pydantic model checks the form of the input
  │  Depends(…_caller)        deps.py: signed in, right kind of account and role, CSRF, not blocked
  │
repo.py                       the business rule, the change, and a line in the log
  │
JSON back                     repo errors become HTTP codes in the view
```

`/api/verify/` is for machines. It takes a bearer key instead of a cookie, so origin and CSRF checks do not apply there. In production nginx serves it on the admin host only.

### Who may call what

| Address | Host | Dependency | Who |
|---|---|---|---|
| `/api/auth/…` | both | `current`, `any_full_caller`, `fresh_or_enroll` | Depends on the stage of the session |
| `/api/auth/quick/codes`, `/poll` | admin | the cookie of a connected computer | A quick login screen, before anyone has signed in |
| `/api/auth/quick/open`, `/approve` | phone, or admin without `SISAL_PHONE_HOST` | the code | A phone that scanned a code |
| `/api/user/…` | public | `user_caller` | Card holders, own data only |
| `/api/customer/…` | public | `customer_caller` | Partner companies, own company only |
| `/api/scan/…` | public | none | Anyone with the QR code |
| `/api/consent/…` | public | none | Anyone with a consent link; answers for that card only |
| `/api/admin/…` | admin | `admin_caller` | All admins, issuers included. The repo limits everyone to their own sites |
| `/api/admin/…` (overview, blocks, personnummer, log, reports, clearances, directory links) | admin | `full_admin_caller` | Admins who are not issuers |
| `/api/settings/…` | admin | `settings_caller` | Admins with the setup right |
| `/api/settings/site-servers/…` | admin | `settings_caller`, and the repo asks for every site | Attaching a site server. Starting and approving need a fresh passkey |
| `/api/site/v1/…` | admin | the signature of the message | The program on a site server |
| `/api/branding` | both | none | Anyone: the sign-in page shows the logo |
| `/api/keys/open/…` | public | none, or the link in the mail | Registration, sign-up and sign-in for holders of API keys |
| `/api/keys/…` | public | `holder_caller`, `fresh_holder` | Holders of API keys, own keys only |
| `/api/verify/v1/…` | both | `verify_client` | Systems with a key. `/active` takes every key (`active_client`), and nginx serves it on the public host too. Each other address asks for its own right: `card_client`, `vehicle_client`, `guest_client`, or in the endpoint |

Every address, with what it takes, is in [API_INTERNAL.md](API_INTERNAL.md). The ones for other systems are described in [API.md](API.md).

### Session stages

`anon` → `mfa` (password accepted) → `full` (second factor accepted). An enrolment code gives `enroll` instead, which can only register one sign-in method. Only `full` opens a view. The token is replaced at every step.

**Several users in one browser:** `POST /api/auth/switch` parks the session (`SessionStore.park()`) and puts an `anon` one in its place, in the same `group`. A parked session has no token. `/api/auth/resume/…` gives it a new one after its owner's second factor. Calls that a page makes by itself use `current(request, touch=False)`, so they do not count as activity.

**The emergency account** is the exception: its first security key gives `mfa` with `Session.first_key` set, and the other key of the same pair gives `full`.

Changing sign-in methods also needs a factor proven in the last 5 minutes (`Session.fresh()`).

## Map of the Python code (`web/sisal_web/`)

| File | Contents |
|---|---|
| `main.py` | `create_app()`: settings, shared state, middleware, views, error answers |
| `config.py` | Settings from `SISAL_*`, and `check()`, which refuses weak production settings |
| `security.py` | Edge checks, security headers, CSRF comparison, rate limiter |
| `sessions.py` | Sessions in memory, stored under the hash of the token |
| `deps.py` | The `…_caller` dependencies: who is calling, and may they |
| `auth.py` | Sign-in, second factors, passkeys, enrolment, step-up, switching user |
| `quick.py` | `QuickRules`, part of `DemoRepo`: the quick login screens and who is on them. `QuickCodes`: the QR codes, in memory |
| `emergency.py` | `EmergencyRules`, part of `DemoRepo`: the emergency account, its key pairs, and who confirms them |
| `repo.py` | `DemoRepo`: data model and business rules |
| `sites.py` | `SiteRules`, part of `DemoRepo`: what belongs to which site, settings per site, zones and places, admin rights |
| `site_alarm.py` | `SiteAlarm`, part of `DemoRepo`: the option to get the alarms about sites by e-mail, who gets them, and what waits to be sent. `mailer.py` makes the mail |
| `site_offline.py` | `SiteOffline`, part of `DemoRepo`, in front of `SiteLink`: the state of each site server, the alarms, stopped cards that a site does not know about, and coming back |
| `api_keys.py` | `ApiKeyRules`, part of `DemoRepo`: API keys with their access rights, invitations, and the people outside who look after keys |
| `schedule.py` | `ScheduleRules`, part of `DemoRepo`: the issuing schedule, its bookings and when an invitation may be sent |
| `seed.py` | Sample data and the demo accounts |
| `crypto.py` | Field encryption and blind index, compatible with `tools/sisal_keys.py` |
| `personnummer.py` | Checks personnummer and samordningsnummer |
| `passport.py` | Reads the two machine-readable lines of a passport, and compares names |
| `directory_ids.py` | Checks AD, Entra ID and other directory IDs |
| `branding.py` | Turns an uploaded logo into safe PNGs |
| `photos.py` | Checks a picture for the card and makes the JPEG that is stored |
| `seclog.py` | The security log: entries, hash chain, retention, and the copy to a log server |
| `integrity.py` | Compares pages and code with the signed release |
| `secdash.py` | Panels on the security dashboard, and which role sees which |
| `install.py` | Installation check, and the database and e-mail tests |
| `mailer.py` | The ticket to a guest, the notice to the person they visit, the consent for a card, and the invitation to get a card with its calendar entry |
| `consent.py` | The texts: consent for a card, and what everyone reads at their first sign-in. Change `VERSION` with the text |
| `orgterms.py` | The agreement of a whole organisation on personal data and security: the text, who may sign, and whom it covers |
| `replies.py` | Consent by replying to an e-mail: reads the mailbox, and decides which replies count |
| `backups.py` | `BackupRules`, part of `DemoRepo`: the recovery key, schedules, files, and who may restore |
| `backup_file.py` | The encrypted and signed file, and the keys that come from the recovery key |
| `backup_state.py` | What each kind of backup has, and what a restore leaves as it is |
| `backup_db.py` | Program for backup and restore of PostgreSQL |
| `site_link.py` | `SiteLink`, part of `DemoRepo`: attaching a site server, its checks, and the signed packages. `PackageSigner`: the certificate that signs them |
| `site_script.py`, `site_setup.sh` | Fills in the set-up script for one server |
| `site_visits.py` | `SiteVisits`, part of `DemoRepo`, in front of `SiteRules`: blank visitor cards for a site that is offline, and the review of the visits afterwards |
| `site_pretend.py` | Demo only: plays a site server when there is none |
| `db.py` | PostgreSQL connections (production) |
| `views/` | Endpoints, one file per view |

`tools/sisal_release.py` builds, signs and starts releases ([RELEASES.md](RELEASES.md)). `tools/sisal_site.py` runs on the server at a site ([SITE_SERVER.md](SITE_SERVER.md)). `sisal_siteadmin/` is a program of its own, for the admin pages on that server ([SITE_ADMIN.md](SITE_ADMIN.md)); it uses only `security.py` and `sessions.py` from `sisal_web`. `tools/sisal_keys.py` is a separate command-line tool that signs site packages and creates data keys. Its header shows the commands. The frontend has its own map in [frontend/README.md](../frontend/README.md).

## Conventions

- **Rules live in `repo.py`, never only in a view or a page.** Buttons are hidden for comfort; the server decides.
- **Errors:** the repo raises `LookupError` (does not exist), `PermissionError` (a rule forbids it) or `ValueError` (wrong input). The message is shown to the user, so write it for them. Views turn them into 404, 403 or 400; some older views use 400 for all three.
- **Nobody acts for themselves.** Every approval, hand-over and grant compares `admin.person_id` with the person and with whoever asked.
- **Sites:** every admin function must check that what it shows or changes belongs to the admin's sites. Use `in_scope()` for a person (home site), `place_in_scope()` for a place, and `everywhere()` or `org_settings_caller` for what is shared by the organisation. Read settings with `policy_for(site)`, never `policy` directly, and give `log()` the site.
- **The site an admin has chosen** in the menu bar comes in the header `X-Sisal-Site`, and `deps.py` narrows `Caller.acc` to it. It can never widen the right. `Caller.whole` is the account as it is.
- **Issuers** are admins with a narrower role. A new admin function for full admins uses `full_admin_caller`.
- **Guests** are people of kind `guest`. Their card and access follow the visit: use `open_visit()` and `access_end()`, never a number of days on its own.
- **Consent** is saved on the card with `answer_consent()`, and `consent_missing()` decides whether the card can be handed over. `consent_required()` says which parts must be ticked. An optional part without a tick is saved as `unticked`: never show or count it as a yes, nor as a refusal. Never change an earlier answer. What counts as a yes in an e-mail is decided only in `read_answer()` in `replies.py`: when in doubt, it is not a yes.
- **The organisation's agreement** is looked up live with `org_agreement(org_of(person_id))`. Never copy it to a person, and never let it stand for their consent.
- **Quick login screens:** ask `quick_people()` every time, never the stored list, so that a right that ends counts at once. The code never signs anyone in without `proven_by_passkey()`.
- **The host for phones** has no client certificate, so it has only what is listed in `PHONE_API` in `security.py`, and the same in `deploy/nginx/sisal.conf`. A test fails if any other address answers there. Never add something that needs or gives a session.
- **The emergency account** signs in only through `_emergency_key()` in `auth.py`, with both keys of a pair. A new way to sign in, or to add a sign-in method, must refuse `admin_kind == "emergency"`. When you count the admins who can look after the system, leave it out.
- **Holders of API keys** are not accounts. They have their own cookie and session store (`app.state.key_sessions`), so a holder can never open another view. A new access right goes in `SCOPES` in `api_keys.py`, in `shared/api-keys.tsx`, in `valid_key_scopes()` in `db/api_keys.sql` and in [API.md](API.md#keys-and-rights), and needs a dependency in `views/verify.py`. Never return a key from an admin address when it has a holder. A key that its holder made (`own`) copies the access of the holder: change it only through `set_access()` and `_spread_access()`. `/open/register` must give the same answer whether the address has an account or not, and `/active` nothing but yes or no.
- **Issuing schedule:** admins set the hours (`full_admin_caller`), and issuers place people (`admin_caller`). Whether a time is free is decided by `fits()` and the bookings in `schedule.py`; `lib/timetable.ts` only draws the rows. Whoever has an invitation must be told before their booking is removed: use `must_cancel()`.
- **Pictures** for the card go through `add_photo()`. The one on a card is `card_photo()`, and the person's own is `stored_photo()`. Approving a card needs the id of the picture that was shown, so that nobody approves one they have not seen. Never copy a picture into other data: it must be possible to delete it.
- **E-mail** is sent after the answer, as a background task, through `mailer.send()`. A failed mail never stops the action.
- **Personal data** is encrypted with `keys.active.encrypt(value, "table.column:<row UUID>")`. The place is part of the encryption, so use exactly the same text when decrypting. Never log names, addresses, phone numbers, number plates or personnummer. This also goes for the page Sent e-mail.
- **Log** every change with `repo.log()`, and refusals with `result="denied"`. `EdgeMiddleware` adds the IP address, and logs refused requests, look-ups listed in `READS` and admin changes that the repo did not log. A new page that shows personal data needs a line in `READS` ([SECURITY_LOG.md](SECURITY_LOG.md)). A full personnummer is read only through `read_pnr()`, which needs a reason.
- **Backup:** a new attribute with data on `DemoRepo` goes in one of the groups in `backup_state.py`, and a new dataclass in its `TYPES`. Anything that can be stopped or withdrawn must stay so after a restore: see `_keep_stopped()`. Federated sign-in must set `Account.provider`.
- **Site servers:** a view gets a site's message only through `opened()`, which checks the signature, the time and that it has not been used before. What a site gets is decided in `build_package()`: references only, never a name. A new file for the site goes in `FILES` in `site_script.py` and in the `Dockerfile`. `lines()`, `site_digest()` and `site_report()` must write the rows the same way.
- **Secrets shown once** (enrolment codes, verification keys) are stored only as hashes.
- **Documentation:** a docstring on every module, class and function, and a comment where the reason is not obvious. Every `.sql` file has a `.md` with the same name.

## Common changes

**A new admin function**

1. Write the rule as a method on `DemoRepo`. Raise errors as above, and log the change.
2. Add the endpoint in `views/admin.py` with the right dependency, and a pydantic model with limits on every field. Then run `python docs/list-api.py`, which writes [the list of addresses](API_INTERNAL.md).
3. Add the page or button in `frontend/src/admin/`, and the route in `admin/main.tsx`.
4. Test the rule and who may not use it in `tests/test_security.py`.
5. Make the same change in `db/`, with its `.md` and a test in `db/tests/`.

**A new address for other systems, or a system that SISAL calls:** see [INTEGRATIONS.md](INTEGRATIONS.md#for-developers).

**A new setting in the security policy:** the default in `DemoRepo.__init__`, the limit in `update_policy()`, the field in `PolicyIn` (`views/settings.py`), and the switch or number in `SecurityPolicy` (`admin/settings-pages.tsx`).

**A new dashboard panel:** a `p_…` function and an entry in `PANELS` and `DEFAULTS` in `secdash.py`, and a case in `Body()` in `admin/secdash.tsx`.

**A new environment variable:** the field in `Settings` and the line in `from_env()`. If a wrong value would weaken security, also test it in `check()`.

**A change to the personnummer rules:** both `personnummer.py` and `frontend/src/lib/personnummer.ts`, and a case in `tests/personnummer_vectors.json`, which tests both.

## Scanning at the desk

A USB scanner types like a keyboard. `lib/scanner.ts` listens for fast typing on the whole window, reads the code and takes the text out of the field again. `ScannerProvider` in `admin/scan.tsx` decides what the code is for: an open identity check gets a passport or a driving licence (`admin/id-document.tsx`), everything else gets an answer on the Scan page or in a dialog. A dialog that opens from an answer must call `setBusy(true)`, so that the next scan cannot replace a form someone is filling in.

A passport is two lines, often with Enter after each, so `lib/scanner.ts` waits for the second one. The browser only recognises the lines. `passport.py` reads them, and `compare_passport()` in `repo.py` compares them with the person.

A scan never changes anything by itself. It finds a card or a visit, and the ordinary buttons and rules take over.

## Camera at the desk

`lib/camera.ts` starts and stops the camera, explains errors and calculates the frame. `admin/photo.tsx` has the dialog (`PhotoDialog`), the choice in the card form (`PhotoChoice`) and the comparison for the approver. The still is taken from the video into a canvas in the browser, and only the framed part is sent, after OK. The server checks and encodes it again in `photos.py`. Requests larger than 64 KB are allowed only for the addresses in `PICTURES` in `security.py`, and nginx has the same list.

To try it without a camera, start Chrome with `--use-fake-device-for-media-stream`.

## Tests

From `web/`:

```bash
python -m pytest -q tests                 # rules and security, on demo data
(cd frontend && npm run test:pnr)         # the personnummer rules in the browser code
(cd frontend && npm run test:scanner)     # reading scans, and the scanner test
(cd frontend && npm run test:camera)      # framing the picture, and what is said when a camera fails
(cd frontend && npm run test:timetable)   # free times, breaks and days in the issuing schedule
(cd frontend && npm run lint && npm run build)
```

`test_expiry_and_limits.py` has the rules where two parts meet: cards that expire, blocks at one site, permits that end with a clearance, and limits on guessing.

The database scripts have tests of their own, in [db/tests](../../db/tests/README.md). They need a PostgreSQL. GitHub runs both kinds: `demo-image.yml` for changes in `web/`, and `database.yml` for changes in `db/`.

The five tests in `test_db_tls.py` are skipped unless `SISAL_TEST_PG_DIR` points to certificates for a real PostgreSQL server. The header of that file says how to set it up. `tests/softkey.py` is a passkey in software, so passkey sign-in is tested without hardware.
