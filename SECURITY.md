# Security in SISAL

This page explains how SISAL protects people, cards and access, and what is not in place yet. It is a summary: each part links to the page or the code with the details.

> **SISAL is a prototype.** Do not use it with real people yet. No independent security test has been done.

## Report a vulnerability

**Do not write about it in a public issue or pull request.** Open the [Security tab](https://github.com/fredrikrudin/sisal/security) and choose **Report a vulnerability**. If the button is not there, ask the owner, [@fredrikrudin](https://github.com/fredrikrudin), for a private way to send it, without any details.

Say which file or page it concerns, how to repeat it, and what somebody could do with it. Use the demo's sample data, never details of real people. Only the latest version on `main` gets fixes. The [license](LICENSE) still decides who may run SISAL.

## How far each part has come

| Mark | Meaning |
|---|---|
| **App** | Works in the web app, which today runs only as a demo with sample data in memory |
| **Database** | Written in the scripts in [`db/`](db/README.md) and tested there, but the web app is not connected to them yet |
| **Set-up** | Files or instructions for the servers. They protect only when somebody has installed them |
| **Tool** | A command-line tool, or code to build on, that no running service uses yet |

## The main ideas

- **Nobody acts alone on what matters.** Nobody approves their own card, access or admin right.
- **Rules are checked on the server**, never only in the browser. The database scripts have the same rules, so that a fault in the app is not enough to get past them.
- **Everyone gets as little as possible:** by role, by site and for a limited time.
- **What is done leaves a trace** that shows if somebody changes it.
- **No is the default.** A door opens only on a clear yes, and the app does not start in production with settings that it knows are unsafe.

## Sign-in

| Measure | Where |
|---|---|
| Two factors for everyone. Users and partner companies: a password with an app code or a passkey, or a passkey alone, which needs a PIN or biometrics | App |
| Admins and issuers sign in with a passkey only, and have no password | App |
| A passkey works only on the site where it was registered, so a false site cannot use it. A key that looks copied is refused | App |
| The first factor, or a replacement for lost ones, needs a one-time code from the desk after an ID check. A password alone can never add one | App |
| Adding or removing a factor needs a new proof within 5 minutes. Removing one signs the account out everywhere else | App |
| Passwords are stored with Argon2id. A new one needs at least 12 characters | App |
| Five wrong tries lock the password and app code for 15 minutes. Tries are also limited per address and per username | App |
| A wrong username and a wrong password get the same answer | App |
| An admin session in the database needs two factors | Database |

Details: [Registering a second factor](web/README.md#registering-a-second-factor-mfa-enrolment) and [`auth.py`](web/sisal_web/auth.py).

## Sessions and web pages

| Measure | Where |
|---|---|
| The cookie holds a random token that scripts cannot read and that is sent only over https and to the same site. The server keeps only its hash | App |
| The token is replaced when the sign-in is completed. Signing out ends the session on the server | App |
| Sessions end after 15 minutes without use, or 10 for admins, and after 8 or 4 hours at most. Emergency accounts get 1 hour | App |
| Calls that change something must come from SISAL's own page and carry the session's own token (CSRF protection) | App |
| A strict content policy: only SISAL's own scripts run, and no other site can show its pages in a frame | App, Set-up |
| Limits on size and number of requests | App, Set-up |
| Error messages do not repeat what was typed or show internal details | App |

Details: [`sessions.py`](web/sisal_web/sessions.py) and [`security.py`](web/sisal_web/security.py).

## Admin work kept apart

| Measure | Where |
|---|---|
| Admin pages have their own host name and their own code. The public site answers "not found" for them | App, Set-up |
| nginx lets in only the internal network, and only devices with a client certificate | Set-up |
| Admin accounts are separate from ordinary ones, and end by themselves | App, Database |
| A new or wider admin right waits for a second person. Nobody gives more than they have | App, Database |
| Issuers, such as guards, can only do desk work at their own site. They see no full personnummer | App |
| An admin of one site sees and changes only what belongs to that site, and may make its settings stricter but not looser | App, Database |
| Turning off a second approver takes two admins | App, Database |
| Emergency accounts must give a reason, and somebody else reviews the use afterwards | App, Database |

Details: [Sites](web/README.md#sites), [Issuer role](web/README.md#issuer-role-guard-or-helpdesk) and [admin_accounts](db/admin_accounts.md).

## Cards and doors

| Measure | Where |
|---|---|
| A card needs an order, an approval and an ID check at the hand-over. The second approver is a setting, on from the start | App, Database |
| The QR code holds 96 random bits and not the card number, so codes cannot be guessed | App, Database |
| A public scan shows only active or not, the card number and the zones. Never the name, the photo or why a card is stopped | App, Database |
| A lost or stolen card can be stopped at the desk or by its holder. A suspicious order can be held until an admin has looked at it | App, Database |
| The guard at a site can also stop a card or a person there. An offline site gets stops from elsewhere when it is connected again | Database |
| Other systems have a key each, stored as a hash, with only the rights they need. A key can be taken back | App |
| Each site decides at its own doors, also offline, but only for a set time. Sensitive zones can ask for more factors | Database |
| Packages to the sites are signed. A changed package, or one from the wrong server, is refused | Tool |

A QR code can be photographed. It shows that a card is valid, **not that the right person holds it**, so compare the photo. SISAL cannot tell whether a passport or driving licence is genuine either: the guard must look.

Details: [ID card](web/README.md#id-card-preview-and-printing), [Verification API](web/README.md#card-verification-api) and [site_database](db/site_database.md).

## Personal data

| Measure | Where |
|---|---|
| Names, personnummer, photos and the secrets of authenticator apps are encrypted with AES-256-GCM. Each value is tied to its place, so it cannot be moved to another person | App |
| A personnummer can only be searched as a whole number, through a keyed hash. Showing one needs a reason and is logged | App, Database |
| Row-level security decides which rows each role may read, by site | Database |
| Pictures and logos are decoded and saved again, which removes place, time and anything hidden in the file. No face recognition | App |
| Guest details are deleted 30 days after the visit, unless the inviter chose longer for a recurring guest or something about the visit is still open | App, Database |
| Holders are asked for consent before the hand-over, and can withdraw it. The texts are drafts | App, Database |

Details: [`crypto.py`](web/sisal_web/crypto.py), [data_access_rights](db/data_access_rights.md) and [Consent](web/README.md#consent-from-the-card-holder).

## Connections, keys and servers

| Measure | Where |
|---|---|
| Browsers connect with TLS 1.3 | Set-up |
| The database is reached only with TLS 1.3, a checked server certificate and a login by client certificate. The code is written and has tests, but is not in use yet | Tool, Set-up |
| The database logins of the app own no tables, so row-level security always applies to them | Set-up |
| E-mail is sent and read only over TLS, with a checked certificate | App |
| Private keys are encrypted files, never in the database. An HSM is the goal | Tool |
| The service runs without extra rights and with a read-only system | Set-up |

Details: [nginx](web/deploy/nginx/sisal.conf), [PostgreSQL](web/deploy/postgresql.md), [service unit](web/deploy/systemd/sisal-web.service) and [keys](db/keys_and_certificates.md).

## Security log

| Measure | Where |
|---|---|
| Sign-ins, refused requests, changes, admin work and look-ups of personal data are logged, without names, personnummer or passwords | App |
| Every entry holds the hash of the one before, so a changed or missing entry shows. The chain is checked every hour | App |
| A copy is sent at once to another server over TLS, when a log server has been set up. It can only be turned off on the server, not from the web pages | App, Set-up |
| The database refuses to change the log, or to delete entries before their time | Database |
| Kept 12 months from the start; 6 to 120 can be chosen. A shorter time waits 30 days, so a hijacked account cannot wipe its traces | App, Database |

**Without the copy on another server, somebody who takes over the whole SISAL server can rewrite the log.** [Security log](web/docs/SECURITY_LOG.md) explains this, the rules in NIS2, and what must be logged outside SISAL.

## How the code is checked

- **Tests** of the security rules in [`web/tests/`](web/tests) and [`db/tests/`](db/tests/README.md). GitHub runs them when those parts change, the database scripts on PostgreSQL 15 and 18. The tests of the database connection need a server with certificates and are run by hand.
- **Fixed versions** of the packages the app uses directly, and of the GitHub Actions. The workflows can only read the repository.
- **The demo container** runs as an ordinary user with a read-only file system, and only your own computer can reach it. Its logins are public, so never open it to a network.

## Not in place yet

1. The web app on the real database. Production mode stops at start until that is built.
2. Sign-in through Entra ID, BankID or Freja.
3. A message to the account holder when a sign-in method is changed. Today it shows only on their own page and in the log.
4. Key change in operation, and an HSM.
5. Signed packages all the way from the central server to the sites.
6. A log server, and an agreed routine for who reads the log.
7. An independent security test before launch.

More: [what is missing](README.md#what-is-missing), [before production](web/README.md#not-done-yet-before-production) and the [known gaps in the database scripts](db/README.md#known-gaps).

SISAL is built with GDPR, säkerhetsskyddslagen and cybersäkerhetslagen (NIS2) in mind. That is not a certification or legal advice: whoever runs it must make their own assessment.

**Keep this page true:** when a measure is added, changed or connected, update its row in the same pull request.
