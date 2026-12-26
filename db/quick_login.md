# quick_login.sql

Quick login screens: a computer at a desk that shows up to six issuers, each with a QR code beside their name. An issuer scans their code, approves with the passkey on their phone, and is signed in on the computer. The same screen is used to switch user.

| | |
|---|---|
| Runs in | Central database, script 30 |
| Needs | [org_agreement](org_agreement.md), and [sites](sites.md) for `site_of()` and `blocked_at()` |
| Same rules in the app | [`web/sisal_web/quick.py`](../web/sisal_web/quick.py) |
| Next | [backup](backup.md) |

```bash
psql -v ON_ERROR_STOP=1 -d sisal -f quick_login.sql
```

```mermaid
sequenceDiagram
  participant A as Admin
  participant C as Computer at the desk
  participant D as Database
  participant P as Issuer's phone
  A->>D: save_quick_screen(): name, site, people
  A->>D: connect_quick_screen(), signed in on the computer
  C->>D: quick_screen_people(hash of its token)
  C-->>P: QR code, made by the application
  P->>C: passkey, checked by the application
  C->>D: open_admin_session()
```

## What it creates

| Object | Purpose |
|---|---|
| `quick_screen` | A screen: site, name, and the SHA-256 of the token in the computer that shows it. One computer at a time |
| `quick_screen_person` | Who is on it, and in which of the six places |

| Function | Who |
|---|---|
| `save_quick_screen(id, site, name, accounts)` | Admins with the setup right (`admin` `update`) at the site. An empty `id` adds a screen |
| `connect_quick_screen(id, hash)` | The same. A new computer replaces the earlier one. `NULL` disconnects |
| `end_quick_screen(id)` | The same |
| `quick_screen_people(hash)` | `app_admin`, **without an admin session**, since nobody has signed in yet. Whoever has the token of a connected computer learns the names on that screen and nothing else |

## Rules worth knowing

- **Only issuers.** `may_be_on_screen()` wants a personal account in use, with rights at the site and no wider role. A full admin's name is never shown at a desk.
- **What ends counts at once.** The rule is checked each time the people are read, not only when they are chosen. Someone who is paused, blocked or without a right is no longer shown, and cannot use a code that is already on the screen.
- **The screen signs nobody in.** The passkey does, and `open_admin_session()` has the same rules as always.
- The QR codes are not in the database. They live for 90 seconds, or two minutes after a scan, and stay in the memory of the application.
- Several people can have an open `admin_session` from the same computer. The application locks all but one. Each still ends after 4 hours.

Tests: [`tests/test_quick_login.py`](tests/test_quick_login.py).
