# Security log (NIS2)

What SISAL logs, how the log is protected, how long it is kept, and what the servers and the network around SISAL must log themselves.

![The security log](screenshots/107-security-log.png)

## The rules

The Swedish Cybersecurity Act ([cybersäkerhetslagen, 2025:1506](https://lagen.nu/2025:1506)) brings NIS2 into Swedish law. The details on logging are in [MCFFS 2026:11](https://www.fra.se/download/18.1c31366219e925a606973/1782394568329/MCFFS-2026-11.pdf), chapter 4, in force since 1 October 2026. Some sectors are partly exempt from it or have rules of their own, so check what applies to your organisation.

| Rule | What it asks for | In SISAL |
|---|---|---|
| 21 § | Log unauthorised access and attempts | Failed sign-ins and refused requests |
| 21 § | In production: access to systems, use of admin rights, changes to security settings and to rights, and access to information that needs extra protection | [What is logged](#what-sisal-logs) |
| 21 §, advice | What happened, which user and system, what was affected, and when | Every entry has these |
| 21 § | Protect the logs against unauthorised access | [Protection](#protection) |
| 21 § | Keep them as long as they are needed to investigate | [Retention](#how-long-it-is-kept) |
| 22 § | Analyse the logs at suitable intervals. Advice: in a central system | **Yours to do.** The log page, the dashboard panel and the copy help |
| 23 § | Correct time that can be traced to UTC(SP) | Entries are in UTC. **The server's clock is yours to set**: [Time](#time) |
| 25 § | Encrypt logs when they are sent | The copy always uses TLS |

Two things that are often said are not in the regulation:

- **It names no number of months.** "6 to 12 months" is common practice. Decide from your own risk analysis.
- **It does not name network traffic in 21 §.** Network logs are still needed to investigate an incident, and 20 § asks for monitoring.

## What SISAL logs

| Kind | Examples |
|---|---|
| Sign-in | Signed in and out, session locked and unlocked when switching user, approved on a quick login screen, each key of the emergency account and the reason, failed sign-in and why, account locked, sign-in methods and enrolment codes |
| Refused | Calls without a sign-in or a right, the wrong portal, cross-site calls, unknown hosts, wrong API keys, too many attempts |
| Change | Cards, pictures for cards, access, blocks, clearances and settings, with the old and new value for the security policy |
| Admin action | Everything else that is changed on the admin site, so that no use of admin rights is missed |
| Look-up | A person, their pictures, a card, guest list, issuing schedule, approval list, security report or the log is opened, a personnummer is shown, an identity check is done, or a system reads guests |
| System | Start and stop, server errors, deleted old entries, problems with the log itself, backups that were made or failed, sites without contact and stopped cards that can still open doors there, pages or code that [do not match the release](RELEASES.md) |

Each entry has a number, the time in UTC, the account or system, the IP address, the portal (public or admin), the result, a short detail and, when it concerns one site, that site. **An admin of a site reads the entries of that site.** Entries without a site, or about several, are only for admins of every site. So are the export and the retention time.

- **Never in the log:** passwords, codes, keys, names, personnummer, search texts and the QR reference of a card. People are written as numbers. An unknown username is not written either, since people sometimes type their password there. **Reasons that admins type are included**, for example for a block, so do not write names in them.
- The same look-up again within 5 minutes is one entry. After 30 refused requests in a minute from one address, the rest of that minute becomes one entry, so an attacker cannot fill the log.
- Scans of the QR code by the public are kept apart (`card_scan`), without an IP address. Door events are in each site's own log.

A backup never turns the log back when it is restored in the running system. Only a new server that starts from a full backup gets the log from it. Recovery keys, tests of a backup and restores are logged too, never with the key.

## Protection

| Threat | Protection |
|---|---|
| Someone in SISAL, also with every right | There is no function to change or delete an entry. Full admins can read the log, and opening it is logged |
| Someone with the web app's database login | It may add entries and read them. The database refuses changes, and `TRUNCATE`, even for the owner of the tables ([security_log.sql](../../db/security_log.md)) |
| An entry is changed, or removed from anywhere in the log | Every entry holds the SHA-256 of itself and the one before. SISAL checks the whole chain every hour and each time the log page opens |
| Someone takes over an admin account and shortens the retention time | A shorter time deletes nothing extra for 30 days |
| **Someone takes over the whole server** | **Only the copy on another server helps.** They could rebuild the chain on the first server |

So set up the copy. Without it, the installation check warns in the demo and fails in production.

### The copy on another server

SISAL sends every entry at once as syslog over TLS (RFC 5425), with the entry as JSON. The certificate of the log server is always checked. While the server cannot be reached, entries wait and are sent later. After a new connection, the last 200 are sent again, because syslog has no receipts. The log server can drop duplicates by `seq`.

Set it in the service environment (`/etc/sisal/web.env`). It is not in the web pages, so that a hijacked admin account cannot turn it off:

| Variable | Meaning |
|---|---|
| `SISAL_LOG_HOST` | The log server, by the name in its certificate |
| `SISAL_LOG_PORT` | 6514 unless you set another |
| `SISAL_LOG_CA_FILE` | The CA that issued its certificate. Empty = the system's own list |
| `SISAL_LOG_CERT_FILE`, `SISAL_LOG_KEY_FILE` | A client certificate, if the log server asks for one |

Any log system that takes syslog over TLS works. With rsyslog (package `rsyslog-gnutls`) on the log server:

```
global(DefaultNetstreamDriver="gtls"
       DefaultNetstreamDriverCAFile="/etc/rsyslog.d/tls/ca.crt"
       DefaultNetstreamDriverCertFile="/etc/rsyslog.d/tls/logserver.crt"
       DefaultNetstreamDriverKeyFile="/etc/rsyslog.d/tls/logserver.key")
module(load="imtcp" StreamDriver.Name="gtls" StreamDriver.Mode="1" StreamDriver.AuthMode="anon")
input(type="imtcp" port="6514" ruleset="sisal")
template(name="entry" type="string" string="%msg%\n")
ruleset(name="sisal") { action(type="omfile" file="/var/log/sisal/security.jsonl" template="entry") }
```

`anon` means that the log server accepts any sender, so let the firewall admit only the SISAL server, or use `x509/name` with client certificates.

The log server protects nothing by itself. **Give it other administrators and other passwords than the SISAL server**, no way in from the SISAL server except port 6514, and storage that cannot be overwritten (WORM or object lock) if you can. Set its own retention time there too.

### Checking a log somewhere else

An admin with the setup right can export the log from the log page. This command checks an export, or the file on the log server, on any computer with Python:

```bash
python -m sisal_web.seclog sisal-log.jsonl      # "The chain is whole", or the first entry that does not fit
```

Compare the last `hash` in SISAL with the same entry on the log server now and then, and always in an incident.

## How long it is kept

**Setup and settings > Security policy > Security log**: 12 months from the start, and 6 to 120 can be chosen. In code it is `policy["log_retention_months"]`, and in the database `log_policy.retention_months`.

![The retention setting](screenshots/108-log-retention.png)

- Older entries are deleted every hour, oldest first, together with the list of personnummer readings. The deletion is logged, and the chain can still be checked.
- The log holds personal data (accounts and IP addresses), so GDPR applies: do not keep it longer than you can explain, and tell people that their use is logged.
- When a guest's details are deleted, the log entries stay until their own time is up. They hold a number, not a name.
- The change history and access log in the database are protected but not deleted by this setting. See [security_log.md](../../db/security_log.md#how-long-the-other-logs-are-kept).

## What must be logged outside SISAL

SISAL sees only the requests that reach it. Send these to the same log server, over TLS:

| Where | What | How |
|---|---|---|
| nginx | Every request, and those that are stopped before SISAL: no client certificate, blocked network, rate limit | [`sisal.conf`](../deploy/nginx/sisal.conf) writes JSON to `/var/log/nginx/sisal.log`, without QR references |
| Servers | Sign-ins (SSH, console), `sudo`, new accounts, service changes | `auditd` and the systemd journal |
| PostgreSQL | Connections and refused connections, changes to roles and tables, sign-ins as the owner or a superuser | [`postgresql.md`](../deploy/postgresql.md#logging) |
| Network | Allowed and blocked connections, VPN sign-ins, changes to firewall rules, alarms from intrusion detection | The firewall, VPN and network equipment |
| Directory | Sign-ins and changes in AD or Entra ID | Their own audit logs |
| Sites | Door controllers and the site servers | Each site's log and [site_database.md](../../db/site_database.md) |

To pass on the files with rsyslog, on each server:

```
global(DefaultNetstreamDriverCAFile="/etc/rsyslog.d/tls/ca.crt")
module(load="imfile")
input(type="imfile" file="/var/log/nginx/sisal.log" tag="nginx-sisal")
*.* action(type="omfwd" target="log1.example.internal" port="6515" protocol="tcp"
           StreamDriver="gtls" StreamDriverMode="1" StreamDriverAuthMode="x509/name"
           StreamDriverPermittedPeers="log1.example.internal"
           queue.type="LinkedList" queue.filename="fwd" queue.saveOnShutdown="on" action.resumeRetryCount="-1")
```

Use another port than SISAL's, so that the two do not end up in the same file.

## Time

Logs from different systems can only be compared when their clocks agree. Use the Swedish Distributed Time Service, which the regulation advises, on every server ([Netnod's guide](https://www.netnod.se/netnod-time/how-to-use-nts)). For chrony, replace the `pool` and `server` lines with:

```
server sth1.nts.netnod.se nts iburst
server sth2.nts.netnod.se nts iburst
```

`chronyc sources` shows whether it works. Closed networks need an internal time source that follows UTC(SP).

## Before you go live

1. Decide the retention time from your risk analysis, and write down why.
2. Set up the log server and `SISAL_LOG_HOST`, and check that the log page says **Working**.
3. Send the logs from nginx, the servers, PostgreSQL and the network there too.
4. Set the clocks.
5. Decide who reads the log, how often, and which events should raise an alarm.
