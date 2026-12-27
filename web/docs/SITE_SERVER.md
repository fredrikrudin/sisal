# Site servers

Each site has a server with a small database of its own. The doors ask it, so they work also when the connection to SISAL is down. This page is about attaching such a server, with the wizard or by hand.

> **What works today:** the wizard, the set-up script and the program on the site server are real, and have been run on a real Linux server with PostgreSQL. But SISAL itself still runs as a demo with sample data in memory, so what the site gets is sample data, and an attached server is forgotten when the demo restarts. See [What is not built](#what-is-not-built).

## How they talk

```mermaid
sequenceDiagram
  participant S as Site server
  participant C as SISAL
  participant A as Two admins
  A->>C: choose the site, get the script and a one-time code
  S->>S: makes its own key
  S->>C: code and public key
  C->>S: signed test package, without anyone in it
  S->>C: what it found when it tested itself
  Note over C: ten checks
  S-->>A: "the number of this server", by phone
  A->>C: the number, then the other admin approves
  loop every ten seconds
    S->>C: anything new?
    C->>S: signed package with the changes
    S->>C: digest of what it has now
  end
```

- **The site always calls SISAL**, with https. SISAL never calls the site, so nothing has to be opened inwards.
- **Every message from the site is signed** with a key that is made on the server and never leaves it.
- **Everything from SISAL is signed** with a certificate from your own root. The script has the checksum of that root, so the server knows from the start whom to trust.
- **The site gets references**, never names, pictures or personnummer: which card and right opens which door, and until when.

## Before you start

| You need | Why |
|---|---|
| A Linux server with systemd at the site: Debian, Ubuntu, RHEL, Rocky or AlmaLinux, with Python 3.10 or later | The script installs PostgreSQL if it is missing. Tested on Ubuntu 24.04. **Debian and the RHEL family are not tested yet** |
| A way out from it to the address of the admin site, with https | It is where the site's messages go. In [nginx](../deploy/nginx/sisal.conf) the address of the server must be allowed |
| A client certificate for the server, when nginx asks for one | As on every computer that reaches the admin site. See the options below |
| Python packages from the internet, or from a folder | See `--wheels` below |
| Somebody at the server whose voice or face you know | They read out the number of the server |
| Two admins of every site, with a passkey each | One starts, the other approves |
| In production, a [certificate that signs the packages](#the-certificate-that-signs-the-packages) | The demo makes one by itself |

## With the wizard

**1. Site and name.** Open **Settings > Sites > Attach a server**. The name of the server is in the log and cannot be changed.

![Choose the site and name its server](screenshots/200-attach-choose.png)

**2. Set up the server.** Download the script, copy it to the server and run it. It asks for the code. The code is shown once, works for one server, and ends after an hour.

![The script, its checksum and the one-time code](screenshots/201-attach-script.png)

**3. Checks.** The page goes on by itself when the server calls. SISAL decides each check from the facts that the server sends. If one fails, correct it and run the script again.

| Check | What is tried |
|---|---|
| The server has its own key | The message is signed with it |
| Only one server has used the code | A second one stops both |
| The connection is encrypted | https. Plain http is only possible with the demo on the same computer |
| The clock is right | More than 10 seconds wrong gives a note, more than a minute stops |
| PostgreSQL is new enough | Version 13 or later |
| The site database is in place | It belongs to this site, and its log is whole |
| The server accepts signed packages | A test package without any people in it |
| The server refuses a changed package | The same package with one letter changed |
| The doors stay locked for unknown cards | A false card and an unknown one |
| Only the program can read the private key | The mode of the file |

![Ten checks, and the field for the number of the server](screenshots/202-attach-checks.png)

**4. Right server?** Call the person at the server, or go there, and type the number that they read out. SISAL does not show it on purpose: if somebody else had used the code, their server would have another number.

![A wrong number is refused](screenshots/203-attach-wrong-number.png)

**5. Approval and first sync.** Another admin finds it under **Servers on their way in** and approves within 24 hours. The server then fetches its data, and SISAL compares what it has with what was sent.

| It waits for another admin | Approve |
|---|---|
| ![Servers on their way in](screenshots/204-attach-waiting.png) | ![What the server gets, and the Approve button](screenshots/205-attach-approve.png) |
| **Attached** | **All sites** |
| ![Doors, rights and cards at the site](screenshots/206-attached.png) | ![The new server in the list of sites](screenshots/207-sites.png) |

## The set-up script

```bash
sha256sum sisal-site-east-1.sh          # must be the same as on the page
sudo bash sisal-site-east-1.sh
```

It installs what is missing, makes the user `sisal-site` and the database `sisal_site`, puts the program in `/opt/sisal-site`, attaches the server and starts the service. It can be run again: what is done is kept.

**Nothing in the file is secret**, so it can be copied and mailed. The code is not in it. Never send the code the same way as the file.

| Option | For |
|---|---|
| `--ca FILE` | The root certificate of the address, when the server does not trust it already |
| `--cert FILE --key FILE` | The client certificate, when nginx asks for one |
| `--wheels FOLDER` | A server without internet. Fill the folder on another computer with the same Python version and system: `pip download --require-hashes --only-binary :all: -r tools/site_requirements.txt -d FOLDER` |
| `--yes` | Install system packages without asking |

## On the server afterwards

The staff at the site can follow the server and stop cards on [the site's own admin pages](SITE_ADMIN.md). On the server itself:

```bash
systemctl status sisal-site                # is it running?
journalctl -u sisal-site                   # contact with SISAL, and errors
sudo -u sisal-site /opt/sisal-site/venv/bin/python /opt/sisal-site/sisal_site.py status
```

| Where | What |
|---|---|
| `/opt/sisal-site` | The program. Owned by root, so the service cannot change its own code |
| `/etc/sisal/site/site.key` | The private key. Never copy it. It is not encrypted, so that the service can start by itself: protect the disk |
| `/etc/sisal/site/site.json`, `root.crt` | The address of SISAL, and the root that is trusted |
| `/etc/sisal/site/blocked.txt` | Make this file to stop trusting a certificate for packages: one SHA-256 fingerprint per line |

## Without contact

The doors go on with the latest signed package until their offline limit: 24 hours, or 1 hour for high security. The server tries again after 10, 20, 40, 80 and then every 120 seconds, and fetches everything as it is now when SISAL answers. `status` shows when it last agreed with SISAL, and the latest error.

A card that is stopped in SISAL meanwhile can go on opening doors here until that limit, so an admin calls and asks the guard to stop it at the site. The rules and pictures are in [When a site loses contact](../README.md#when-a-site-loses-contact).

## By hand

For a system that the script does not know. Run as root, from a copy of the repository:

```bash
useradd --system --user-group --no-create-home --home-dir /opt/sisal-site sisal-site
runuser -u postgres -- createuser sisal-site
runuser -u postgres -- createuser --no-login site_web
runuser -u postgres -- createdb --owner sisal-site --encoding UTF8 --template template0 sisal_site
install -d /opt/sisal-site /etc/sisal
install -d -m 700 -o sisal-site -g sisal-site /etc/sisal/site
install -m 644 tools/sisal_site.py tools/sisal_keys.py tools/site_requirements.txt \
  db/site_database.sql db/site_offline_local.sql db/site_admin.sql db/site_visitors.sql /opt/sisal-site/
python3 -m venv /opt/sisal-site/venv
/opt/sisal-site/venv/bin/pip install --require-hashes --only-binary :all: -r /opt/sisal-site/site_requirements.txt
install -m 644 web/deploy/systemd/sisal-site.service /etc/systemd/system/
```

Then run the command under **Without the script** in the wizard, as the user `sisal-site`, and start the service: `systemctl enable --now sisal-site`.

## The certificate that signs the packages

Only for production, once. Make the root on an **offline** computer, as `tools/sisal_keys.py` describes:

```bash
python tools/sisal_keys.py init-ca ca/
python tools/sisal_keys.py issue   ca/ package-signing central-1 out/
```

Move `package-signing_central-1.key`, `.crt` and `ca/root.crt` to the SISAL server. The root's private key stays offline.

| Setting | Value |
|---|---|
| `SISAL_NODE` | The name of this central server, `central-1` from the start. The certificate must be for the same name |
| `SISAL_PACKAGE_KEY_BASE` | `/etc/sisal/keys/package-signing_central-1`, without `.key` |
| `SISAL_PACKAGE_ROOT_FILE` | `/etc/sisal/keys/root.crt` |
| `SISAL_KEY_PASS` | The passphrase of the key. From a systemd credential, not from the file with the other settings |

SISAL does not start if they do not belong together. **Settings > Installation check** shows how long the certificate is valid. A new certificate from the same root needs nothing at the sites.

## What is not built

- **Data from the real database.** The rules are in [`db/site_attach.sql`](../../db/site_attach.md) and tested there, but the web app is not connected to PostgreSQL yet.
- **Replacing or removing** an attached server from the web page.
- **The site's own admin pages** are a program of their own that the script does not install. See [The admin site of a site](SITE_ADMIN.md).
- **The door controllers.** They must call `check_card()` in the [site database](../../db/site_database.md).
- **Updating the program** at the sites from SISAL. Run a new script on the server instead: it replaces the program and keeps the rest.

## For developers

| Part | File |
|---|---|
| Rules, checks and packages | [`site_link.py`](../sisal_web/site_link.py), and [`db/site_attach.sql`](../../db/site_attach.md) for the database |
| Addresses for the wizard and for the site | [`views/site_link.py`](../sisal_web/views/site_link.py) |
| The script | [`site_setup.sh`](../sisal_web/site_setup.sh), filled in by [`site_script.py`](../sisal_web/site_script.py) |
| The program at the site | [`tools/sisal_site.py`](../../tools/sisal_site.py) |
| The wizard | [`attach-server.tsx`](../frontend/src/admin/attach-server.tsx) |
| Tests | [`test_site_link.py`](../tests/test_site_link.py). Set `SISAL_TEST_PG` to run the real program against a PostgreSQL |
| Pictures | [`take-site-server-screenshots.mjs`](take-site-server-screenshots.mjs). With `SISAL_SITE_CMD` it goes through the wizard with a real server |
