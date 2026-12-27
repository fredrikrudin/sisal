# The admin site of a site

A small website on the server at each site. It talks only to the site's own database, so **it works the same when central SISAL cannot be reached**. Local staff can see how the site is doing, check and stop cards, and let in a visitor.

> **What works today:** the site's pages, their sign-in, the database rules and the program that syncs are real, and have been tested together with a real PostgreSQL. Central SISAL still runs as a demo with sample data in memory. Nothing here has been installed at a real site, and the chip of a visitor card cannot be written yet. See [What is not built](#what-is-not-built).

```mermaid
flowchart LR
  central["Central SISAL"] <-- "signed messages,<br/>always from the site" --> program["The site program<br/>tools/sisal_site.py"]
  program --> db[("The site's database")]
  pages["The site's admin pages<br/>sisal_siteadmin"] --> db
  staff["Guard or admin<br/>at the site"] -- "passkey" --> pages
  doors["Doors"] --> db
```

The pages never call central and hold none of its keys. Every rule is checked by the [database](../../db/site_admin.md).

## Who may do what

Central decides who may sign in: the admins and issuers of the whole site. When someone loses the right in central, they lose it here at the next sync, and at the latest on its end date.

| | Issuer | Admin |
|---|:---:|:---:|
| See the contact with central, and ask for a sync | Yes | Yes |
| Look up a card, and stop it at this site | Yes | Yes |
| Hand out, approve and end visitor cards | If central's setting for guests allows it | Yes |
| Stop a person at this site, and lift stops made here | | Yes |
| The door log, the staff log, who may sign in | | Yes |

They **cannot** give or extend access, make ordinary cards, or lift what central has stopped.

## The pages

| In contact | Without contact |
|---|---|
| ![The overview when all is well](screenshots/231-site-online.png) | ![When the doors stop](screenshots/232-site-offline.png) |
| **Check a card** | **Stop it here** |
| ![The answer for a card](screenshots/234-site-card.png) | ![A reason is required](screenshots/235-site-stop-card.png) |
| **What is stopped here** | **Central sees it at the next contact** |
| ![Stopped here](screenshots/236-site-stops.png) | ![Site servers in central](screenshots/243-stop-seen-in-central.png) |
| **The door log** | **What staff did** |
| ![What each door answered](screenshots/240-site-door-log.png) | ![The staff log](screenshots/241-site-staff-log.png) |

A stop counts only at this site. An admin in central decides whether to stop the card everywhere.

## Visitor cards

While central cannot be reached, nobody can order a guest card. Instead, each site can have a few **blank visitor cards** locked in.

1. **Before:** an admin adds the cards in central, under **Offline visits**. They open nothing.
2. **Offline:** staff check the visitor's ID, write the name and who they visit, and hand out a card. If the setting for guests asks for a second approver, a colleague approves first.
3. The card opens **common areas only, for 12 hours**. Each door's offline limit still counts.
4. **When the visitor leaves:** end the visit. A missing card is not handed out again.
5. **Afterwards:** the site tells central, and an admin who had no part in the visit reviews it.

| Hand out a card | A colleague approves |
|---|---|
| ![The form, with the information to the visitor](screenshots/237-site-visitor-form.png) | ![Waits for approval](screenshots/238-site-visitor-approve.png) |
| **The visitor is here** | **The review in central** |
| ![Until when, and whether central knows](screenshots/239-site-visitor-here.png) | ![Offline visits](screenshots/242-offline-visits.png) |

Central could not check the visitor at the time, not even against blocked people. The review shows if someone with the same name is blocked. The visitor's name is deleted at the site when central has the finished visit, and in central after 30 days.

**The information text to the visitor is a draft.** Let a lawyer or the data protection officer approve it, like the [consent text](../README.md#consent-from-the-card-holder).

## Signing in

Only with a passkey with a PIN or biometrics. It is another one than for central, since a passkey belongs to one address. Everyone needs a one-time code first, for 30 minutes:

- **The first one**, or when no admin can sign in: from a command on the server, see below.
- **After that:** an admin at the site checks the ID and issues it under **Who may sign in**.

![Who may sign in](screenshots/233-site-staff.png)

**Register at least two people at each site while everything works.** A visitor card usually needs two.

## Try it

[`demo-site-admin.py`](demo-site-admin.py) starts everything on one computer: the demo of central, the real site program with a real PostgreSQL, and the site's pages. Its header says how. Type `offline` to cut the contact.

## Install it

The set-up script for a [site server](SITE_SERVER.md) prepares the database but does **not** install these pages. By hand, as root, on a site server that is attached. **These steps have not been tried on a real server yet:**

```bash
# A user and a database login that may only read and call the functions
useradd --system --user-group --no-create-home --home-dir /opt/sisal-siteadmin sisal-siteadmin
runuser -u postgres -- createuser sisal-siteadmin
runuser -u postgres -- psql -c 'GRANT site_web TO "sisal-siteadmin"' -c 'GRANT CONNECT ON DATABASE sisal_site TO "sisal-siteadmin"'

# The program, from web/ in the same release, with the built pages
install -d /opt/sisal-siteadmin/frontend
cp -r sisal_web sisal_siteadmin requirements.txt /opt/sisal-siteadmin/
cp -r frontend/dist /opt/sisal-siteadmin/frontend/
python3 -m venv /opt/sisal-siteadmin/venv
/opt/sisal-siteadmin/venv/bin/pip install -r /opt/sisal-siteadmin/requirements.txt

# The address, the service, and nginx in front
echo 'SISAL_SITE_HOST=west.sisal.example.com' > /etc/sisal/siteadmin.env
install -m 644 deploy/systemd/sisal-siteadmin.service /etc/systemd/system/
install -m 644 deploy/nginx/sisal-siteadmin.conf /etc/nginx/conf.d/
install -m 644 deploy/nginx/sisal-headers.conf /etc/nginx/snippets/
systemctl enable --now sisal-siteadmin && systemctl reload nginx

# The first code. Run by the user that owns the database
cd /opt/sisal-siteadmin && runuser -u sisal-site -- venv/bin/python -m sisal_siteadmin.code adm-maja
```

In [`sisal-siteadmin.conf`](../deploy/nginx/sisal-siteadmin.conf), set the name, the certificates and the networks that may reach it. The name must work without contact with central: put it in the site's own DNS. nginx asks for a client certificate, as on the central admin site.

| Setting | Value |
|---|---|
| `SISAL_SITE_HOST` | The name in the browser. **Passkeys belong to it, so choose it once** |
| `SISAL_SITE_DATABASE` | For libpq. `dbname=sisal_site` from the start |
| `SISAL_TRUSTED_PROXIES` | Where nginx calls from. This computer from the start |
| `SISAL_REQUIRE_ADMIN_CLIENT_CERT` | On from the start. It can only be turned off on `localhost`, for the demo |

The program does not start with a database login that has more rights than it needs.

## What is not built

- **Writing the chip** in a visitor card, and in every other card. Today a visitor card is a number, a QR code and a reference.
- **Installing the pages** with the set-up script.
- **Central from the real database.** The rules are in [`db/site_staff.sql`](../../db/site_staff.md) and tested there.
- **The staff log is not copied to central**, so keep it with the server's backups.

## For developers

| Part | File |
|---|---|
| The program | [`sisal_siteadmin/`](../sisal_siteadmin/): `main.py` (checks before every call), `auth.py` (sign-in), `views.py` (the pages' data), `code.py` (the first code), `config.py` |
| Its rules | [`db/site_admin.sql`](../../db/site_admin.md), [`db/site_visitors.sql`](../../db/site_visitors.md) |
| The pages | [`frontend/src/site/`](../frontend/src/site/) |
| Central's part | [`site_visits.py`](../sisal_web/site_visits.py), [`offline-visits.tsx`](../frontend/src/admin/offline-visits.tsx), [`db/site_staff.sql`](../../db/site_staff.md) |
| Tests | [`test_site_admin.py`, `test_site_visitors.py`, `test_site_admin_web.py`](../../db/tests/), [`test_site_visits.py`](../tests/test_site_visits.py) |
| Pictures, and a test of the whole chain in a browser | [`take-site-admin-screenshots.mjs`](take-site-admin-screenshots.mjs) |
