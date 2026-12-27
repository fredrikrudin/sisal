"""Database and SMTP settings pages, and the installation check.

The database connection comes from the server's environment (systemd), never from the web: a page that could
point the app at another database would be a way to steal or plant data. The page shows what is configured and
can test it. SMTP is set here; its password is encrypted with the data key and never sent back to a browser.
Every check returns pass, warn or fail with a short fix.
"""
from __future__ import annotations

import os
import smtplib
import socket
import ssl
import stat
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from .config import Settings

PASS, WARN, FAIL, INFO = "pass", "warn", "fail", "info"


def _check(cid: str, area: str, title: str, status: str, detail: str, fix: str = "") -> dict:
    """One row in the installation check. fix is what to do about it, empty when nothing is needed."""
    return {"id": cid, "area": area, "title": title, "status": status, "detail": detail, "fix": fix}


# ------------------------------------------------------------------ files and certificates
def file_state(path: str | None, secret: bool = False) -> dict:
    """Does the file exist, and who can read it? With secret=True, too_open is set if others than the owner can."""
    if not path:
        return {"path": None, "exists": False}
    p = Path(path)
    out = {"path": path, "exists": p.is_file()}
    if out["exists"]:
        mode = stat.S_IMODE(p.stat().st_mode)
        out["mode"] = oct(mode)
        out["too_open"] = bool(secret and mode & 0o077)
        out["readable"] = os.access(p, os.R_OK)
    return out


def cert_expiry(path: str | None) -> datetime | None:
    """When a certificate file (PEM or DER) ends, or None if it is missing or cannot be read."""
    if not path or not Path(path).is_file():
        return None
    try:
        from cryptography import x509
        data = Path(path).read_bytes()
        c = x509.load_pem_x509_certificate(data) if b"BEGIN" in data else x509.load_der_x509_certificate(data)
        return c.not_valid_after_utc
    except Exception:
        return None


def _cert_check(cid: str, area: str, title: str, path: str | None) -> dict | None:
    """Fail when expired, warn under 30 days, else pass. None if there is no certificate to check."""
    exp = cert_expiry(path)
    if not exp:
        return None
    days = (exp - datetime.now(timezone.utc)).days
    if days < 0:
        return _check(cid, area, title, FAIL, f"Expired {exp.date()}", "Renew the certificate now")
    if days < 30:
        return _check(cid, area, title, WARN, f"Expires {exp.date()} ({days} days)", "Renew within the month")
    return _check(cid, area, title, PASS, f"Valid to {exp.date()}")


# ------------------------------------------------------------------ database
def db_config(s: Settings) -> dict:
    """What the Database settings page shows. Paths and states only, never file contents or passwords."""
    return {"in_use": s.mode == "production", "mode": s.mode, "host": s.db_host, "port": s.db_port, "name": s.db_name,
            "user_portal": s.db_user_portal, "user_admin": s.db_user_admin,
            "auth": "client certificate" if s.db_cert_file and s.db_key_file else "password file" if s.db_password_file else "not set",
            "sslmode": "verify-full", "tls_min": "TLSv1.3",
            "ca_file": file_state(s.db_ca_file), "cert_file": file_state(s.db_cert_file),
            "key_file": file_state(s.db_key_file, secret=True), "password_file": file_state(s.db_password_file, secret=True),
            "cert_expires": (lambda e: e.isoformat() if e else None)(cert_expiry(s.db_cert_file))}


def db_test(s: Settings) -> list[dict]:
    """Connects as each of the two logins, then asks the server about this very connection."""
    from .db import conninfo
    out = []
    for label, user, role in (("Customer and user views", s.db_user_portal, "app_user"), ("Admin and settings", s.db_user_admin, "app_admin")):
        try:
            import psycopg
            with psycopg.connect(conninfo(s, user)) as c:
                ssl_row = c.execute("SELECT ssl, version, cipher FROM pg_stat_ssl WHERE pid = pg_backend_pid()").fetchone()
                ver = c.execute("SHOW server_version").fetchone()[0]
                member = c.execute("SELECT pg_has_role(current_user, %s, 'member')", (role,)).fetchone()[0]
                owns = c.execute("SELECT count(*) FROM pg_tables WHERE tableowner = current_user").fetchone()[0]
            ok_tls = bool(ssl_row and ssl_row[0] and ssl_row[1] == "TLSv1.3")
            status = PASS if ok_tls and member and not owns else FAIL
            detail = (f"PostgreSQL {ver}, {ssl_row[1] if ssl_row else 'no TLS'} {ssl_row[2] if ssl_row else ''}, "
                      f"{'member of ' + role if member else 'NOT a member of ' + role}"
                      f"{'' if not owns else f', owns {owns} tables (must own none)'}")
            out.append(_check(f"db-{role}", "Database", f"{label} ({user})", status, detail,
                              "" if status == PASS else "Use TLS 1.3, grant only the app role, and let another role own the tables"))
        except Exception as e:     # never echo the connection string: it may hold a password
            out.append(_check(f"db-{role}", "Database", f"{label} ({user})", FAIL, f"Could not connect: {type(e).__name__}: {_short(e)}",
                              "Check host, certificates and pg_hba (hostssl ... cert)"))
    return out


def _short(e: Exception) -> str:
    """The first line of an error, shortened, for showing on a page."""
    t = str(e).splitlines()[0] if str(e) else ""
    return t.replace("password", "p***")[:200]


# ------------------------------------------------------------------ SMTP
def smtp_public(cfg: dict) -> dict:
    """What a browser may see: never the password, only whether one is set."""
    return {k: v for k, v in cfg.items() if k != "password_enc"} | {"password_set": bool(cfg.get("password_enc"))}


def smtp_test(cfg: dict, password: str | None, to: str | None = None, timeout: float = 8) -> dict:
    """Connects with a verified TLS certificate, signs in, and sends one test mail if asked."""
    if not cfg.get("host"):
        return _check("smtp", "E-mail", "SMTP server", WARN, "Not set up", "Set the server under Settings > E-mail")
    from .mailer import NoStartTls, connect, sender
    steps = ["TLS" if cfg["security"] == "tls" else "STARTTLS"] + (["signed in"] if cfg.get("username") else [])
    try:
        with connect(cfg, password, timeout) as srv:
            if to:
                m = EmailMessage()
                m["From"] = sender(cfg)
                m["To"], m["Subject"] = to, "SISAL test mail"
                m.set_content("This is a test from the SISAL installation check. No action is needed.")
                srv.send_message(m)
                steps.append(f"test mail sent to {to}")
        return _check("smtp", "E-mail", "SMTP server", PASS, f"{cfg['host']}:{cfg['port']}: " + ", ".join(steps))
    except NoStartTls:
        return _check("smtp", "E-mail", "SMTP server", FAIL, "The server does not offer STARTTLS", "Use a server that encrypts")
    except ssl.SSLCertVerificationError as e:
        return _check("smtp", "E-mail", "SMTP server", FAIL, f"Certificate not trusted: {e.verify_message}", "The server needs a valid certificate")
    except smtplib.SMTPAuthenticationError:
        return _check("smtp", "E-mail", "SMTP server", FAIL, "Sign-in refused", "Check the user name and password")
    except (OSError, smtplib.SMTPException, socket.timeout) as e:
        return _check("smtp", "E-mail", "SMTP server", FAIL, f"{type(e).__name__}: {_short(e)}", "Check host, port and firewall")


# ------------------------------------------------------------------ the mailbox for consent by reply
def reply_public(cfg: dict) -> dict:
    """The settings for a browser: never the password, only whether one is set."""
    return smtp_public(cfg)


def reply_test(cfg: dict, password: str | None) -> dict:
    """Connects to the mailbox and counts the mail in it. Reads and deletes nothing."""
    if not cfg.get("host"):
        return _check("consent-mail", "E-mail", "Mailbox for consent", INFO, "Not set up")
    from .replies import MailboxError, count
    try:
        total, ours = count(cfg, password)
    except MailboxError as e:
        return _check("consent-mail", "E-mail", "Mailbox for consent", FAIL, str(e), "Check the server, the user name and the password")
    others = f". {total - ours} other mails, which SISAL leaves alone" if total > ours else ""
    return _check("consent-mail", "E-mail", "Mailbox for consent", WARN if others else PASS, f"{cfg['host']}:{cfg['port']}: signed in, {ours} replies waiting{others}",
                  "Use an address and mailbox for this only" if others else "")


# ------------------------------------------------------------------ backups
def backup_checks(repo, demo: bool) -> list[dict]:
    """The folder, the recovery key, and for each kind whether a good backup exists that is not too old."""
    from .backups import SCOPES, folder_problem
    bad, out, folder = WARN if demo else FAIL, [], repo.backup_dir
    problem = folder_problem(folder)
    same = not problem and folder.stat().st_dev == Path(__file__).stat().st_dev
    out.append(_check("backup-folder", "Backup", "Folder for backups", bad if problem else WARN if same else PASS,
                      problem or f"{folder}" + (", on the same disk as SISAL" if same else ""),
                      "Set SISAL_BACKUP_DIR to a folder that only SISAL can write in" if problem else "Use another disk or server, or copy the files away" if same else ""))
    if not repo.backup["key"]:
        out.append(_check("backup-key", "Backup", "Recovery key", bad, "None, so no backups are made", "Make one under Settings > Backup"))
        return out
    out.append(_check("backup-key", "Backup", "Recovery key", PASS, repo.backup["key"]["key_id"]))
    for scope, title in SCOPES.items():
        newest = next((x["made_at"][:16].replace("T", " ") + " UTC" for x in repo.backup_files() if x["scope"] == scope and not x["problem"]), None)
        error, late, on = repo.backup_errors.get(scope), repo.backup_late(scope), repo.backup["plans"][scope]["on"]
        out.append(_check(f"backup-{scope}", "Backup", title, FAIL if error or late else PASS if on else WARN,
                          (f"The last one failed: {error['error']}. " if error else "Late. " if late else "" if on else "The schedule is off. ") + (f"Newest: {newest}" if newest else "None yet"),
                          "See Settings > Backup" if error or late or not on else ""))
    return out


# ------------------------------------------------------------------ the whole installation
def run_checks(s: Settings, repo, live: bool = False, log_copy=None, guard=None) -> list[dict]:
    """live=True also connects to the database and every SMTP server. log_copy is the Forwarder of the security log, and
    guard the check of pages and code."""
    c: list[dict] = []
    demo = s.mode != "production"
    c.append(_check("mode", "Installation", "Mode", WARN if demo else PASS,
                    "Demo: sample data in memory, nothing is saved, the database is not used" if demo else "Production: PostgreSQL",
                    "Set SISAL_MODE=production when the database is ready" if demo else ""))
    if guard:
        g = guard.check()
        c.append(_check("release", "Installation", "Pages and code match the signed release",
                        PASS if g["status"] == "ok" else (WARN if demo else FAIL) if g["status"] == "not_set_up" else FAIL,
                        f"Version {g['version']}, {g['files']} files checked" if g["status"] == "ok"
                        else "Not a signed release, so a changed page would not be noticed" if g["status"] == "not_set_up" else g["problem"],
                        "" if g["status"] == "ok" else "Build, sign and start with tools/sisal_release.py (docs/RELEASES.md)" if g["status"] == "not_set_up"
                        else "Treat it as an incident (docs/RELEASES.md)"))
    c.append(_check("https", "Network", "HTTPS", PASS if s.scheme == "https" else WARN,
                    f"{s.origin(s.public_host)} and {s.origin(s.admin_host)}",
                    "" if s.scheme == "https" else "Plain http is only for local testing"))
    c.append(_check("hosts", "Network", "Separate admin host", PASS if s.public_host != s.admin_host else FAIL,
                    f"Public {s.public_host}, admin {s.admin_host}"))
    c.append(_check("mtls", "Network", "Client certificate on the admin host", PASS if s.require_admin_client_cert else WARN,
                    "Required" if s.require_admin_client_cert else "Not required",
                    "" if s.require_admin_client_cert else "Set SISAL_REQUIRE_ADMIN_CLIENT_CERT=1 and verify certificates in nginx"))
    if s.phone_host or s.require_admin_client_cert:
        c.append(_check("phones", "Network", "Phones and quick login", INFO,
                        f"Phones reach only the approval page, at {s.origin(s.phone_host)}, without a client certificate" if s.phone_host
                        else "Each phone needs a client certificate to approve a quick login",
                        "Open it only to the internal network" if s.phone_host else "Or set SISAL_PHONE_HOST"))
    odd = [p for p in s.trusted_proxies if p not in ("127.0.0.1", "::1")]
    c.append(_check("proxies", "Network", "Trusted proxies", WARN if odd else PASS,
                    ", ".join(s.trusted_proxies), "Only the nginx address should be trusted" if odd else ""))

    # database files
    d = db_config(s)
    if demo and not s.db_ca_file:
        c.append(_check("db-config", "Database", "Connection settings", INFO, "Not set (not needed in demo mode)"))
    else:
        problems = []
        if not d["ca_file"]["exists"]:
            problems.append("CA file missing")
        if d["auth"] == "not set":
            problems.append("no client certificate or password file")
        for k in ("key_file", "password_file"):
            if d[k].get("too_open"):
                problems.append(f"{k.replace('_', ' ')} can be read by others ({d[k]['mode']})")
        c.append(_check("db-config", "Database", "Connection settings", FAIL if problems else PASS,
                        "; ".join(problems) or f"{s.db_host}:{s.db_port}/{s.db_name}, {d['auth']}, verify-full, TLS 1.3",
                        "Fix the files named, and chmod 600 secret files" if problems else ""))
        x = _cert_check("db-cert", "Database", "Database client certificate", s.db_cert_file)
        if x:
            c.append(x)
        if live:
            c += db_test(s)

    # keys
    if s.data_key_base:
        key, crt = file_state(s.data_key_base + ".key", secret=True), file_state(s.data_key_base + ".crt")
        bad = [n for n, f in (("private key", key), ("certificate", crt)) if not f["exists"]]
        if key.get("too_open"):
            bad.append(f"private key readable by others ({key['mode']})")
        c.append(_check("keys", "Keys", "Data keys", FAIL if bad else PASS, "; ".join(bad) or s.data_key_base,
                        "Run sisal_keys.py, and chmod 600 the key" if bad else ""))
        x = _cert_check("keys-cert", "Keys", "Data-keys certificate", s.data_key_base + ".crt")
        if x:
            c.append(x)
    else:
        c.append(_check("keys", "Keys", "Data keys", WARN if demo else FAIL,
                        "A throwaway demo key made at start" if demo else "SISAL_DATA_KEY_BASE is not set",
                        "Create keys with tools/sisal_keys.py and set SISAL_DATA_KEY_BASE"))

    # what the site servers trust
    signer, fix = repo.packages, "Make one with tools/sisal_keys.py, and set SISAL_PACKAGE_KEY_BASE and SISAL_PACKAGE_ROOT_FILE (docs/SITE_SERVER.md)"
    if not signer:
        c.append(_check("packages", "Keys", "Certificate that signs what the sites get", WARN if demo else FAIL, "None, so no site server can be attached", fix))
    else:
        ends = signer.cert.not_valid_after_utc
        soon = ends - datetime.now(timezone.utc) < timedelta(days=30)
        c.append(_check("packages", "Keys", "Certificate that signs what the sites get", FAIL if not signer.valid else WARN if soon or signer.demo else PASS,
                        f"{signer.node}, valid to {ends:%Y-%m-%d}" + (". Made at the start, for the demo" if signer.demo else ""),
                        fix if not signer.valid or soon or signer.demo else ""))

    # e-mail
    sites = [l["name"] for l in repo.locations if l.get("code")]
    for site in [None, *(x for x in sites if x in repo.site_smtp)]:
        cfg = repo.smtp_for(site)
        if live and cfg.get("host"):
            x = smtp_test(cfg, repo.smtp_password(site))
        elif cfg.get("host"):
            x = _check("smtp", "E-mail", "", INFO, f"{cfg['host']}:{cfg['port']} (not tested)", "Run the live test")
        elif all(x in repo.site_smtp for x in sites):
            x = _check("smtp", "E-mail", "", INFO, "Not set up: every site has its own server")
        else:
            x = _check("smtp", "E-mail", "", WARN, "Not set up: guests get no ticket, and hosts no notice", "Set it under Settings > E-mail")
        c.append(x | {"id": f"smtp:{site}" if site else "smtp", "title": f"SMTP server, {site or 'default'}"})
    on = [k for k, x in repo.site_alarm.items() if x["enabled"]]
    dead = [k for k in on if not repo.smtp.get("host") and k not in repo.site_smtp]
    c.append(_check("site-alarm", "E-mail", "Alarm about sites by e-mail", FAIL if dead else PASS if on else INFO,
                    "On, but e-mail is not set up" if dead else f"On: {', '.join(k or 'every site' for k in sorted(on))}" if on else "Off", "Set the server under Settings > E-mail" if dead else ""))
    if not repo.reply_ready():
        c.append(_check("consent-mail", "E-mail", "Consent by e-mail reply", INFO, "Off"))
    elif live:
        c.append(reply_test(repo.reply_mail, repo.reply_password()))
    else:
        err = repo.reply_status["error"]
        c.append(_check("consent-mail", "E-mail", "Consent by e-mail reply", FAIL if err else PASS, err or "On", "See Settings > Consent by e-mail" if err else ""))

    # people and policy
    admins = [a for a in repo.accounts.values() if a.kind == "admin" and a.status == "active" and a.admin_role == "admin" and a.admin_kind != "emergency"]
    setup = [a for a in admins if a.may_setup and a.passkeys and repo.everywhere(a) and a.in_use]
    c.append(_check("admins", "Admins", "Admins with the setup right for every site", PASS if len(setup) >= 2 else WARN,
                    f"{len(setup)} with a passkey", "" if len(setup) >= 2 else "Have at least two, so nobody is alone with the keys"))
    nokey = [a.username for a in repo.accounts.values() if a.kind == "admin" and a.status == "active" and not a.passkeys]
    c.append(_check("admin-passkeys", "Admins", "Admins without a passkey", WARN if nokey else PASS,
                    ", ".join(nokey) or "None", "Give them an enrolment code, or disable the accounts" if nokey else ""))
    soon = sorted((a.admin_until, a.username) for a in repo.accounts.values() if a.kind == "admin" and a.status == "active"
                  and a.admin_until and a.admin_until <= (datetime.now(timezone.utc) + timedelta(days=30)).date())
    c.append(_check("admin-ends", "Admins", "Admin rights that end within 30 days", WARN if soon else PASS,
                    ", ".join(f"{u} {d}" for d, u in soon) or "None", "Give a new right under Settings > Admin rights" if soon else ""))
    em, detail, fix = repo.emergency_status()
    c.append(_check("emergency-account", "Admins", "Emergency account", em, detail, fix))
    open_em = [x for x in repo.emergency_sessions if not x["reviewed_by"]]
    c.append(_check("emergency", "Admins", "Emergency sign-ins not reviewed", WARN if open_em else PASS, str(len(open_em)),
                    "Review them under Settings > Admin rights" if open_em else ""))
    from .seed import DEMO_GUEST_KEY, DEMO_TRAINING_KEY, DEMO_VERIFY_KEY
    demo_left = any(e.used_at is None for e in repo.enrolments if e.issued_by == "setup") \
        or repo.verify_client(DEMO_VERIFY_KEY) or repo.verify_client(DEMO_TRAINING_KEY) or repo.verify_client(DEMO_GUEST_KEY)
    c.append(_check("demo-secrets", "Installation", "Demo codes and keys", (WARN if demo else FAIL) if demo_left else PASS,
                    "Demo enrolment codes or the demo verification key still work" if demo_left else "None left",
                    "Revoke the demo verification key and let demo codes expire" if demo_left else ""))
    kinds = (("card orders", "second_approver_cards"), ("issuer access", "second_approver_access"), ("guests", "second_approver_guests"))
    off = [n for n, k in kinds if not repo.policy[k]] \
        + [f"{n} at {site}" for site in sites for n, k in kinds if repo.policy[k] and not repo.policy_for(site)[k]]
    c.append(_check("two-person", "Policy", "Second approver", WARN if off else PASS,
                    "Off for " + ", ".join(off) if off else "On for card orders, issuer access and guests",
                    "Turn it on under Settings > Security policy" if off else ""))
    asked = [q for q in repo.off_requests if q["until"] > datetime.now(timezone.utc)]
    if asked:
        c.append(_check("two-person-off", "Policy", "Questions to turn off a second approver", WARN, str(len(asked)), "Answer them under Settings > Security policy"))
    codes = [x for x in sites if repo.policy_for(x)["issuer_enrolment"]]
    if codes:
        c.append(_check("issuer-enrol", "Policy", "Issuers may issue enrolment codes", INFO, f"For user accounts at {', '.join(codes)}"))
    placeholders = [n for k, v, n in (("company", "COMPANY", "company name"), ("lost_phone", "+46 10 000 00 00", "lost-card phone")) if repo.card_text.get(k) == v]
    c.append(_check("card-text", "Cards", "Company details on the card", WARN if placeholders else PASS,
                    "Still the sample " + " and ".join(placeholders) if placeholders else "Set",
                    "Set them under Settings > Company and logo" if placeholders else ""))
    ex = [o["name"] for o in repo.permit_owners() if o.get("example")]
    if ex:
        c.append(_check("permit-levels", "Cards", "Driver permit levels", WARN, "Example levels still in use: " + ", ".join(ex),
                        "Set the real levels under Settings > Driver permits"))
    v, months = repo.seclog.verify(), repo.policy["log_retention_months"]
    c.append(_check("log-chain", "Security log", "The log is whole", PASS if v["ok"] else FAIL,
                    f"{v['checked']} entries checked, kept {months} months" if v["ok"] else f"Entry {v['first_bad']} has been changed or removed",
                    "" if v["ok"] else "Treat it as an incident: compare with the copy on the log server"))
    if not s.log_host:
        c.append(_check("log-copy", "Security log", "Copy on another server", WARN if demo else FAIL,
                        "Not set up, so whoever controls this server could rewrite the log", "Set SISAL_LOG_HOST (docs/SECURITY_LOG.md)"))
    elif log_copy:
        st = log_copy.status()
        c.append(_check("log-copy", "Security log", "Copy on another server", FAIL if st["error"] else PASS,
                        f"{st['server']}, {st['waiting']} waiting" + (f", {st['error']}" if st["error"] else ""),
                        "Check the log server, its certificate and SISAL_LOG_CA_FILE" if st["error"] else ""))
    c += backup_checks(repo, demo)
    reps = sum(x["status"] == "open" for x in repo.security_reports)
    c.append(_check("reports", "Security", "Open security reports", WARN if reps else PASS, str(reps),
                    "Follow them up on the security dashboard" if reps else ""))
    return c
