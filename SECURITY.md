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
| **Database** | Written for PostgreSQL, mostly as scripts in [`db/`](db/README.md), and tested there, but the web app is not connected to them yet |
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

## Shared computers and quick login

| Measure | Where |
|---|---|
| Several people can be signed in in one browser, but only one session is open. The others are locked, and each opens only with its owner's own second factor | App |
| When nobody uses the browser, everybody in it is signed out. The longest time counts from each person's sign-in, also while locked | App |
| Scanning the browser's own QR code uses an ordinary passkey on the phone, which also proves over Bluetooth that the phone is near | App |
| A quick login screen shows only issuers, never full admins, and only on a computer that an admin has connected | App, Database |
| Its codes work once, for one person and one browser, for at most 90 seconds, or two minutes after the scan. The code alone opens nothing: the passkey does | App |
| Somebody who is blocked or loses the right disappears from the screen at once | App, Database |

**The codes on a quick login screen do not prove that the phone is near it.** Somebody could send a picture of a code to an issuer and ask them to approve, and would then be signed in as that issuer. The phone shows which screen it is: approve only when you stand in front of it. Neither kind of QR code sign-in has been tested with a real phone yet.

Details: [Switching user, and quick login](web/README.md#switching-user-and-quick-login) and [quick_login](db/quick_login.md).

## Admin work kept apart

| Measure | Where |
|---|---|
| Admin pages have their own host name and their own code. The public site answers "not found" for them | App, Set-up |
| nginx lets in only the internal network, and only devices with a client certificate | Set-up |
| The app refuses admin calls without that certificate when the setting is on, and does not start in production with it off | App |
| One page can be opened to phones without a certificate: the approval of a quick login. It has its own host name, also only on the internal network, where everything else answers "not found" and nobody can sign in | App, Set-up |
| Admin accounts are separate from ordinary ones, and end by themselves | App, Database |
| A new or wider admin right waits for a second person. Nobody gives more than they have | App, Database |
| Issuers, such as guards, can only do desk work at their own site. They see no full personnummer | App |
| An admin of one site sees and changes only what belongs to that site, and may make its settings stricter but not looser | App, Database |
| Turning off a second approver takes two admins | App, Database |
| Emergency accounts must give a reason, and somebody else reviews the use afterwards | App, Database |
| The emergency account opens only with both security keys of a pair, kept in two places. A second admin confirms each pair, and the account cannot change its own keys | App, Database |

**An emergency account that nobody has tested may not work when it is needed.** SISAL reminds the admins after 90 days. It has not been tested with real security keys yet.

Details: [Sites](web/README.md#sites), [Issuer role](web/README.md#issuer-role-guard-or-helpdesk), [Emergency account](web/README.md#emergency-account-break-the-glass), [admin_accounts](db/admin_accounts.md) and [emergency_account](db/emergency_account.md).

## Cards and doors

| Measure | Where |
|---|---|
| A card needs an order, an approval and an ID check at the hand-over. The second approver is a setting, on from the start | App, Database |
| The QR code holds 96 random bits and not the card number, so codes cannot be guessed | App, Database |
| A public scan shows only active or not, the card number and the zones. Never the name, the photo or why a card is stopped | App, Database |
| A lost or stolen card can be stopped at the desk or by its holder. A suspicious order can be held until an admin has looked at it | App, Database |
| The guard at a site can also stop a card or a person there. The admins see it at the next contact | App, Database |
| A card that is stopped while a site has no contact opens doors there until the offline limit at most: 24 hours, or 1 hour for high security. SISAL says where and until when, so that the guard can stop it, and puts it in the log | App, Database |
| A site without contact is noticed within 15 minutes, and an admin can choose to get the alarm by e-mail. After more than 30 days, its server gets nothing until an admin lets it in | App, Database |
| Other systems have a key each, stored as a hash, with only the rights and the sites they need, and a last day. A key can be taken back at once | App, Database |
| Somebody outside can register for a key after confirming their e-mail address, unless an admin has closed that. The key only gets yes or no about a card, with the same no for a card that does not exist, until an admin gives it more | App, Database |
| They sign in with a passkey, and no admin sees their key. Links in mails work once, and the page never tells whether an address has an account | App, Database |
| Each site decides at its own doors, also offline, but only for a set time. Turning back the clock locks the doors. Sensitive zones can ask for more factors | Database |
| Packages to the sites are signed. A changed package, or one from the wrong server, is refused | App, Tool |

A QR code can be photographed. It shows that a card is valid, **not that the right person holds it**, so compare the photo. SISAL cannot tell whether a passport or driving licence is genuine either: the guard must look.

Details: [ID card](web/README.md#id-card-preview-and-printing), [Verification API](web/README.md#card-verification-api) and [site_database](db/site_database.md).

## Site servers

| Measure | Where |
|---|---|
| A new site server needs a one-time code, ten passed checks, its own number read out by somebody at the server, and a second admin. Both admins need a passkey used in the last 5 minutes | App, Database |
| The code works for one server and one hour. If two servers use it, neither gets in | App, Database |
| Before the approval a server gets only an empty test package | App, Database |
| The server makes its own private key, which never leaves it. It signs every message, and an old message cannot be sent again | App, Tool |
| Only the site calls SISAL, never the other way round, so the site opens nothing inwards | App, Tool |
| The set-up script holds no secret, and the page shows its checksum. The Python packages it installs are checked against fixed checksums | App, Tool |
| After each package SISAL compares what the site has with what it sent. The site's log is compared with the last seal | App, Database |
| Sites get references to people and cards, never names, pictures or personnummer. The only names there are those of visitors that the site let in while it was offline, and they go when the visit is over and SISAL has them | App, Database |
| A site's own admin pages need a passkey for that address and a client certificate. SISAL decides who may sign in | App, Database, Set-up |
| Local staff can stop cards and people, and lift only their own stops. They cannot give or extend access. The pages' database login can only read and call functions that check each rule | App, Database |
| What local staff do is in a log at the site, chained so that a change shows | Database |
| While a site is offline it can hand out blank visitor cards that SISAL prepared: common areas only, 12 hours, and two people from the start. Somebody else reviews each visit in SISAL afterwards | App, Database |

**The checks come from the server itself, so they find mistakes and not a hostile server.** What keeps a false server out is the number, so get it from somebody you know, on the phone or face to face, never by e-mail.

Details: [Site servers](web/docs/SITE_SERVER.md), [The admin site of a site](web/docs/SITE_ADMIN.md) and [site_attach](db/site_attach.md).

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

## Tampering with pages and code

| Measure | Where |
|---|---|
| A release is a container signed with a key that is kept offline. The start tool refuses an image that is unsigned, changed or signed with another key | Tool, Set-up |
| Nothing in the container can be changed while it runs | Tool, Set-up |
| Every page and code file is compared with the signed list at the start and every hour. If one differs, every admin sees a red warning and the security log gets an alarm. It needs a signed release and its public key on the server | App, Set-up |
| No role that the app uses can add or change a signed list | Database |

**Somebody with full control of the server can get around this**, so a check from another machine is needed too. Python packages and the base image are checked at each start but not every hour, and pages that nginx serves from its own copy are not checked at all.

Details: [Signed releases](web/docs/RELEASES.md) and [release_integrity](db/release_integrity.md).

## Backup and restore

| Measure | Where |
|---|---|
| Backups are encrypted to a recovery key that is shown once and that the server does not keep. The server can make backups, but not read them | App, Database |
| Each file is signed. A changed or foreign file is refused | App, Database |
| A new recovery key and every restore take two admins, each with a fresh passkey | App |
| A restore on the web page does not start stopped cards again, lift blocks or connect a quick login screen again, and does not turn the security log back | App |
| The full backup of the database is made by a program with a login of its own, never by the web app | Database, Set-up |

**Limits:** if the recovery key is lost, so are the backups. Copies on another server must be arranged separately. A restore of the database from the command line, or a start of a new server from a backup, needs the recovery key but not two admins, and brings back old cards and blocks as they were: check them against the log server first. The signed container has no folder for backups yet. Backups also hold details of people who have been deleted since, until the backup itself is deleted.

Details: [Backup and restore](web/README.md#backup-and-restore) and [backup](db/backup.md).

## How the code is checked

- **Tests** of the security rules in [`web/tests/`](web/tests) and [`db/tests/`](db/tests/README.md). GitHub runs them when those parts change, the database scripts on PostgreSQL 15 and 18. The tests of the database connection need a server with certificates and are run by hand.
- **Fixed versions** of the packages the app uses directly, and of the GitHub Actions. The workflows can only read the repository.
- **The demo container** runs as an ordinary user with a read-only file system, and only your own computer can reach it. Its logins are public, so never open it to a network.

## Not in place yet

1. The web app on the real database. Production mode stops at start until that is built.
2. Sign-in through Entra ID, BankID or Freja.
3. A message to the account holder when a sign-in method is changed. Today it shows only on their own page and in the log.
4. Key change in operation, and an HSM.
5. Signed packages to the sites with data from the real database. Today they come from the demo.
6. A way to replace or remove a site server that has been attached.
7. A log server, and an agreed routine for who reads the log.
8. The backup page, and the separate backup of settings and accounts, for the real database.
9. A release for production. The signed container is tested with the demo.
10. A check of the server from another machine.
11. An independent security test before launch.

More: [what is missing](README.md#what-is-missing), [before production](web/README.md#not-done-yet-before-production) and the [known gaps in the database scripts](db/README.md#known-gaps).

SISAL is built with GDPR, säkerhetsskyddslagen and cybersäkerhetslagen (NIS2) in mind. That is not a certification or legal advice: whoever runs it must make their own assessment.

**Keep this page true:** when a measure is added, changed or connected, update its row in the same pull request.
