# Tests of the database scripts

They run every script in [db/](../README.md) in the documented order on an empty PostgreSQL, and then check that the database enforces the rules: second approver, consent, agreements of organisations, blocks, sites, guests, the issuing schedule, quick login screens, backups, the emergency account, site servers, doors and the security log. GitHub runs them on every change in `db/` ([database.yml](../../.github/workflows/database.yml)), on PostgreSQL 15 and 18.

```mermaid
flowchart LR
  base["base_schema.sql"] --> scripts["the scripts in db/,<br/>order from db/README.md"] --> world["two sites, seven people,<br/>five admins"]
  world -- "a copy for each test" --> t1["test"] & t2["test"] & t3["test"]
```

## Run them

They need Python 3.12 or later and a PostgreSQL that holds **nothing else**, since the tests sign in as a superuser:

```bash
docker run -d --rm --name sisal-test-db -p 127.0.0.1:5432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:18-alpine
pip install -r db/tests/requirements.txt
PGHOST=127.0.0.1 PGUSER=postgres python -m pytest db/tests
docker stop sisal-test-db
```

They take about a minute. Only databases and roles named `sisal_test_*`, and the roles `app_*` and `site_web` that the scripts make, are created.

## Files

| File | What it has |
|---|---|
| [base_schema.sql](base_schema.md) | A stand-in for the base schema, for tests only |
| [conftest.py](conftest.py) | Runs the scripts, fills in the people and places, and `World`: short ways to act as an admin, an issuer, a user or a job |
| [test_scripts.py](test_scripts.py) | Every script is in the run order and has a document. Functions with the owner's rights are safe to call |
| [test_cards_and_access.py](test_cards_and_access.py) | Cards, access from an issuer, blocks, what the doors answer |
| [test_consent.py](test_consent.py) | Consent by link and by reply, and signs that somebody else answered |
| [test_driver_permits.py](test_driver_permits.py) | Levels on a permit, and that it ends with the clearance |
| [test_guests.py](test_guests.py) | Guests from registration to deletion |
| [test_issuing_schedule.py](test_issuing_schedule.py) | Timetable: who sets the hours and who places people, times that collide, invitations, deletion |
| [test_backup.py](test_backup.py) | Who sets the backup schedule, and a real encrypted backup that is restored into an empty database. The last part is skipped when `pg_dump` is older than the server |
| [test_org_agreement.py](test_org_agreement.py) | The agreement of a whole organisation: who signs, whom it covers, and optional ticks |
| [test_quick_login.py](test_quick_login.py) | Quick login screens: who sets them up, who is shown, and what ends at once |
| [test_sites_and_log.py](test_sites_and_log.py) | What an admin of one site can reach, settings per site, two admins to turn off a second approver, the security log |
| [test_site_attach.py](test_site_attach.py) | A new site server from the code to the first sync: who may do what, a stolen code, a wrong number, and data that is not what central sent |
| [test_site_alarm.py](test_site_alarm.py) | The alarm by e-mail about sites: who sets it, who is told what, once, and tried again |
| [test_site_offline.py](test_site_offline.py) | Sites without contact: states and alarms, stopped cards that still open doors, coming back, and what the site does by itself |
| [test_site_admin.py](test_site_admin.py) | The site's own admin site: who may sign in, stops, codes and passkeys, the staff log, and that its database role can do nothing else |
| [test_site_visitors.py](test_site_visitors.py) | Visitor cards while central is down: which cards, doors and people, the 12 hours, and the review in central |
| [test_site_admin_web.py](test_site_admin_web.py) | The program behind those pages (`web/sisal_siteadmin`), with a real sign-in and a real site database |
| [test_release_integrity.py](test_release_integrity.py) | Who may register a release, and that an alarm reaches the security log |

## Write a test

A test takes `world`, a copy of the databases that no other test sees, and `refused` for what must be stopped:

```python
def test_issuer_cannot_block(world, refused):
    with refused("Only an admin of"):                 # words from the message
        world.admin(ISSUER_1, "SELECT set_block(%s,null,true,'reason')", NORA)
```

- Act through `world.admin()`, `world.run()` or `world.job()`. They sign in with the application's roles, so row rules count. `world.owner()` skips every rule: use it only to set up and to look at the result.
- The web demo has the same rules in Python, with tests in [web/tests](../../web/tests). A rule that is changed in one place is changed and tested in both.

## What they do not cover

- The real base schema, which is not a file yet.
- Two people at the same moment, large amounts of data, and copying to a standby server.
- Whether the web demo and the database agree. They are tested separately.
