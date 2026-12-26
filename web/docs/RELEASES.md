# Signed releases and tampering alarm

How SISAL is protected against somebody changing its pages or code, and how an admin is told if it happens anyway.

![An admin is warned that a page has been changed](screenshots/171-release-changed.png)

> **Status:** the whole chain works and is tested with the demo. The `release` image, for production, builds and can be signed, but stops at the start until `PgRepo` exists ([README](../README.md#not-done-yet-before-production)). Until then the app reads the signed list from a folder instead of from [the database](../../db/release_integrity.md).

## How it works

```mermaid
flowchart LR
  build["Build computer<br/>image + checksums"] --> sign["Offline computer<br/>private key signs"]
  sign --> start{"Server: signature<br/>and image right?"}
  sign -- "signed list" --> db[("Database")]
  start -- no --> stop["Does not start"]
  start -- yes --> run["Container,<br/>read-only"]
  run -- "every hour: my files = the list?" --> db
  run -- "no" --> alarm["Warning to every admin,<br/>security log, log server"]
```

| Layer | What it does |
|---|---|
| **Signature at the start** | `sisal_release.py start` checks the signature and the image each time SISAL starts. Unsigned, changed, or signed with another key: it does not start |
| **Read-only container** | Nothing in the image can be changed while it runs, not even by root inside the container. No privileges, and not run as root |
| **Checksums** | At the start, every hour, and when the dashboard or the installation check opens, SISAL compares every page and code file with the signed list. Changed, missing and extra files are named |
| **Alarm** | A red warning on every admin page, for issuers too. The panel **Pages and code** on the security dashboard, a failed row in the installation check, and an entry in the [security log](SECURITY_LOG.md) every hour, which goes to the log server at once |

The list can be in the database because it is signed. Someone who changes a page and its checksum together still needs the private key, which is never on the server.

## What it cannot see

- **Someone with root on the server** can replace the tool, the public key or Docker itself, and then the check says what they want. The container and its checks do not protect against that. A check from another machine does, for example Wazuh, or Secure Boot with TPM for the server itself. Neither is part of this.
- **Code changed only in memory.** The checksums are of files. A restart clears it.
- **Python packages and the base image** are not in the hourly check. The signature covers them at every start, and they are read-only.
- **nginx.** Its settings are outside the container. It also has its own copy of the pages in `sisal.conf` today: [let the container serve them](#nginx), or they are not checked.
- **Bad code that was signed.** Look at what you sign.

## Make the key, once

On a computer that is never connected to a network, with OpenSSL 3 and Python:

```bash
python3 sisal_release.py keygen release      # asks for a passphrase
```

`release.key` stays there, with a copy in a safe. `release.pub` goes to the server. The key is only for releases: do not use the ones from `sisal_keys.py`.

If the key is lost, make a new one and replace `release.pub`. If it may have been copied, do so at once. Lists signed with the old key then no longer count, so sign and register a release with the new one.

## Make a release

| Step | Where | Command |
|---|---|---|
| 1. Build | Build computer, in the root of the repository, at a commit you have reviewed | `python3 tools/sisal_release.py build 2026.12.1 out/` |
| 2. Sign | Offline. Move only `release.json` there | `python3 sisal_release.py sign out/ release.key` |
| 3. Install | Server, as root | Copy the folder to `/opt/sisal/2026.12.1`, and point the link `/opt/sisal/current` to it |
| 4. Register | Database, as the owner of the tables | [`add_release()`](../../db/release_integrity.md#register-a-release) |
| 5. Start | Server | `systemctl restart sisal-release` |

Before you type the passphrase, compare the version and the checksum of the image with what the build computer printed. Between steps 4 and 5 the old version is running, so SISAL warns: do them right after each other.

The build does not publish anything. Move the folder with a USB stick or `scp`. **Do not push the image to a public registry.** With a private one later, tools such as cosign can sign there.

**To go back** to an older version, build and sign the old code as a new version. Otherwise SISAL warns that an old release is running, since that is also what an attacker would do to bring back a fixed fault.

## Set up the server

```bash
install -d -m 755 /opt/sisal /etc/sisal
install -m 755 tools/sisal_release.py /opt/sisal/                       # belongs to root, and is not part of the release
install -m 644 release.pub /etc/sisal/release.pub
install -m 644 web/deploy/systemd/sisal-release.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable sisal-release
```

- Nobody but root may write in `/opt/sisal` and `/etc/sisal`, or be a member of the group `docker`: that is the same as being root.
- Turn off `sisal-web.service`, which runs SISAL without a container.
- The container listens on `127.0.0.1:8000`. It sees nginx as the address of Docker's bridge, so set `SISAL_TRUSTED_PROXIES` in `web.env` to that address (`docker network inspect bridge`, often `172.17.0.1`).
- **Backups:** the container is read-only and the `release` image has no folder for them. Mount a folder that user 10001 may write in, and set `SISAL_BACKUP_DIR` to where it is in the container. `start` has no option for that mount yet. The demo image has `/backups`, but started this way it is read-only too, and the backup page says so.
- The files with keys and certificates in `/etc/sisal` are not yet passed into the container. That is decided together with `PgRepo`.

### nginx

In both servers in `sisal.conf`, remove `root` and replace the last two locations, so that the pages come from the container and not from a copy that nobody checks. The app sets the same security headers itself:

```nginx
location ^~ /assets/ { include /etc/nginx/snippets/sisal-proxy.conf; }
location /           { include /etc/nginx/snippets/sisal-proxy.conf; }
```

Tried over plain http with nginx in front of the signed demo. The headers are then sent twice, by nginx and by the app, as they already are for the API.

## Try it with the demo

```bash
python3 tools/sisal_release.py keygen /tmp/release
python3 tools/sisal_release.py build test /tmp/out --target demo
python3 tools/sisal_release.py sign /tmp/out /tmp/release.key
python3 tools/sisal_release.py start /tmp/out /tmp/release.pub           # http://admin.localhost:8000
```

`web/deploy/release-smoke-test.sh` does this with a throwaway key, tries to start changed releases, and tries to write in the container. GitHub runs it on every change.

![A demo started from a signed release](screenshots/170-release-ok.png)

## When the alarm comes

1. Do not sign in with more accounts, and do not enter personal data.
2. Note which files are named, on the security dashboard or in the log. Compare with the log **on the log server**, since the one in SISAL may also have been changed.
3. "An old release is running" or "No release registered" right after an update is most often a forgotten step: finish the update.
4. Otherwise treat it as an incident. Save the disk and the logs before anything is changed, and follow your routine for reporting under NIS2.
5. Set up a new server from a signed release. Do not repair the old one, since you cannot know what else was changed.
6. Change the passwords, keys and certificates that were on the server.

## In the code

| Where | What |
|---|---|
| [`tools/sisal_release.py`](../../tools/sisal_release.py) | Keys, build, signature, check and start |
| [`sisal_web/integrity.py`](../sisal_web/integrity.py) | The checksums and the comparison |
| [`db/release_integrity.sql`](../../db/release_integrity.md) | Releases and results in the database |
| `SISAL_RELEASE_KEY_FILE`, `SISAL_RELEASE_DIR` | Set by `start`. Never in the web pages, so that a hijacked admin account cannot turn the check off |
