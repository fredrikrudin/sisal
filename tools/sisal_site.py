#!/usr/bin/env python3
"""The program on a site server: attaches it to SISAL, and then keeps the site's own database up to date.

It always calls SISAL and is never called, so the site's firewall needs no opening. Every message is signed with the server's own
key, which is made here and never leaves the server. Every package from SISAL must be signed by a certificate from the root that the
command names. Needs sisal_keys.py and the scripts in SCRIPTS from the same release, and: pip install cryptography "psycopg[binary]"

  sisal_site.py attach https://admin.sisal.example.com west-1 --root <sha256>      once; the wizard in SISAL shows the whole command
  sisal_site.py run                                                                 all the time, as a service (sisal-site.service)
  sisal_site.py sync                                                                one round now
  sisal_site.py status                                                              what this server has

  --dir     folder for the key and the settings        (default /etc/sisal/site)
  --db      the site's own database, for libpq          (default dbname=sisal_site)
  --ca      root certificate for the web address, when the computer does not already trust it
  --cert, --key   client certificate for the web address, when SISAL asks for one

The code is asked for, so that it does not stay in the history of the shell. It can also be in SISAL_ATTACH_CODE.
SISAL_KEY_PASS, when it is set, encrypts the private key. It must then be set for every command.
"""
import argparse, base64, datetime as dt, hashlib, json, os, secrets, ssl, stat, sys, time
import urllib.error, urllib.parse, urllib.request
from pathlib import Path

import psycopg
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import sisal_keys

MESSAGE = b"SISAL-SITE-V1\x00"         # a signature made for something else can never pass as a message
EVERY = 10                             # seconds between the rounds of `run`
UNKNOWN = "00000000-0000-4000-8000-000000000000"      # a door and a card that do not exist, for the test
SCRIPTS = (("site_config", "site_database.sql"), ("site_contact", "site_offline_local.sql"),
           ("staff", "site_admin.sql"), ("visit", "site_visitors.sql"))      # what each script creates, in the order they must run
LOCK = 4713                            # only one program at a time may sync a database
MARK = {"pass": "OK  ", "warn": "NOTE", "fail": "FAIL"}


class Stopped(Exception):
    """Something that somebody must put right. The message says what."""


class Refused(Stopped):
    """SISAL answered, and said no."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A message is for one address. Never carry it to another."""

    def redirect_request(self, *a, **k):
        return None


def number(public: bytes) -> str:
    """The number of this server: the start of the SHA-256 of its public key, as server_number() in site_link.py."""
    t = base64.b32encode(hashlib.sha256(public).digest()[:10]).decode()
    return "-".join(t[i:i + 4] for i in range(0, 16, 4))


def check_address(url: str) -> str:
    """https, or http to this computer for the demo."""
    u = urllib.parse.urlsplit(url)
    local = u.hostname and (u.hostname == "localhost" or u.hostname.endswith(".localhost"))
    if not u.hostname or u.path.strip("/") or u.query or u.username or not (u.scheme == "https" or (u.scheme == "http" and local)):
        raise Stopped("The address must be https://<name>. Plain http works only with the demo on this computer")
    return f"{u.scheme}://{u.netloc}"


class Site:
    """This server: its folder, its key, its database and the way to SISAL."""

    def __init__(self, folder: str, settings: dict | None = None):
        """settings are read from site.json unless they are given."""
        self.dir = Path(folder)
        if settings is None:
            try:
                settings = json.loads((self.dir / "site.json").read_text(encoding="utf-8"))
            except FileNotFoundError:
                raise Stopped(f"This server is not attached: there is no {self.dir / 'site.json'}") from None
        self.s = settings
        self.key = None

    # ---- files
    def write(self, name: str, data: bytes) -> None:
        """Write a file that only this user can read, whole or not at all."""
        part = self.dir / (name + ".part")
        part.unlink(missing_ok=True)
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(part, self.dir / name)

    def load_key(self, make: bool = False) -> None:
        """Read the private key, or make it the first time."""
        path, word = self.dir / "site.key", os.environ.get("SISAL_KEY_PASS")
        if make and not path.exists():
            self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            lock = serialization.BestAvailableEncryption(sisal_keys.passphrase()) if word else serialization.NoEncryption()
            self.write("site.key", ec.generate_private_key(ec.SECP256R1()).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, lock))
        if not path.exists():
            raise Stopped(f"There is no key in {path}")
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise Stopped(f"Others can read {path}. Run chmod 600 on it, and attach again with a new key if somebody may have")
        try:
            self.key = serialization.load_pem_private_key(path.read_bytes(), word.encode() if word else None)
        except (TypeError, ValueError):
            raise Stopped("The private key could not be opened. Is SISAL_KEY_PASS right?") from None

    @property
    def public(self) -> bytes:
        """The public key, which SISAL knows this server by."""
        return self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    # ---- the way to SISAL
    def call(self, what: str, message: dict, **more) -> dict:
        """Send a signed message and return the answer. Raises Refused when SISAL says no, and OSError when it cannot be reached."""
        text = json.dumps({**message, "node": self.s["node"], "at": time.time(), "nonce": secrets.token_hex(12)})
        sig = self.key.sign(MESSAGE + what.encode() + b"\0" + text.encode(), ec.ECDSA(hashes.SHA256()))
        body = json.dumps({"message": text, "signature": base64.b64encode(sig).decode(), **more}).encode()
        handlers, headers = [NoRedirect], {"Content-Type": "application/json", "User-Agent": "sisal-site"}
        central = urllib.parse.urlsplit(self.s["central"])
        base = self.s["central"]
        if self.s["central"].startswith("https:"):
            tls = ssl.create_default_context(cafile=self.s.get("ca"))
            tls.minimum_version = ssl.TLSVersion.TLSv1_3
            if self.s.get("cert"):
                tls.load_cert_chain(self.s["cert"], self.s.get("cert_key"))
            handlers.append(urllib.request.HTTPSHandler(context=tls))
        else:
            handlers.append(urllib.request.ProxyHandler({}))       # the demo on this computer: browsers know admin.localhost, Linux often does not
            headers["Host"], base = central.netloc, f"http://127.0.0.1:{central.port or 80}"
        req = urllib.request.Request(f"{base}/api/site/v1/{what}", body, headers)
        try:
            with urllib.request.build_opener(*handlers).open(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                why = json.load(e)["detail"]
            except Exception:
                why = f"status {e.code}"
            if e.code >= 500 or e.code == 429:                     # not an answer about this server: try again
                raise OSError(f"SISAL could not answer: {why}") from None
            raise Refused(why) from None
        except urllib.error.URLError as e:                         # no answer at all: say to whom, and why
            raise OSError(f"Could not reach SISAL at {self.s['central']}: {e.reason}") from None

    def verified(self, signed: dict) -> dict:
        """The package inside a signed answer. Raises sisal_keys.KeyError_ unless it is from a server that our root vouches for."""
        root = sisal_keys.load_cert(self.dir / "root.crt")
        blocked = self.dir / "blocked.txt"                         # fingerprints of certificates that must no longer be trusted
        try:
            node = json.loads(base64.b64decode(signed["package"]))["node"]
        except Exception:
            raise sisal_keys.KeyError_("Not a signed SISAL package") from None
        return json.loads(sisal_keys.verify_package(root, str(node), json.dumps(signed).encode(), blocked.read_text().split() if blocked.exists() else ()))

    # ---- the database
    def connect(self) -> psycopg.Connection:
        """The site's own database."""
        return psycopg.connect(self.s["db"], autocommit=True, connect_timeout=10)

    def prepare_database(self, con, site_ref: str, name: str) -> None:
        """Create the tables in an empty database, and say which site it is for."""
        if con.info.server_version < 130000:
            raise Stopped("The site database needs PostgreSQL 13 or later")
        if not con.execute("SELECT to_regclass('public.site_config')").fetchone()[0]:
            if con.execute("SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace LIMIT 1").fetchone():
                raise Stopped("The database holds something else. Create an empty one for the site")
        here = Path(__file__).resolve().parent
        for table, name_ in SCRIPTS:                               # also adds what a database from an earlier release lacks
            if con.execute("SELECT to_regclass(%s)", (f"public.{table}",)).fetchone()[0]:
                continue
            script = next((p for p in (here / name_, here.parent / "db" / name_) if p.exists()), None)
            if not script:
                raise Stopped(f"{name_} is missing. It must be in the same folder as this program")
            con.execute(script.read_text(encoding="utf-8"))
        with con.transaction():
            con.execute("INSERT INTO site_config (site_ref) VALUES (%s) ON CONFLICT DO NOTHING", (site_ref,))
            if str(con.execute("SELECT site_ref FROM site_config").fetchone()[0]) != site_ref:
                raise Stopped("The database belongs to another site. Create an empty one")
            con.execute("""INSERT INTO site_link (node, site_name, central) VALUES (%s,%s,%s)
                           ON CONFLICT (one) DO UPDATE SET node = EXCLUDED.node, site_name = EXCLUDED.site_name, central = EXCLUDED.central""",
                        (self.s["node"], name[:60], self.s["central"]))

    def apply(self, con, package: dict) -> None:
        """Save a package whose signature has been checked. The only place where that is done. Everything in it, or nothing."""
        with con.transaction():
            con.execute("SELECT apply_package(%s)", (json.dumps(package),))

    @staticmethod
    def report(con) -> dict:
        """What the site has: versions, counts, a digest of the rows and the seal of the log."""
        return con.execute("SELECT site_report()").fetchone()[0]

    # ---- attaching
    def test_self(self, con, signed: dict) -> dict:
        """Try what a site must do and must refuse. Only facts are sent; SISAL decides what passes."""
        facts = {}
        if con.execute("SELECT version FROM site_config").fetchone()[0] == 0:
            self.apply(con, self.verified(signed))
        # One changed letter, and still JSON, so that it is the signature that stops it
        body = base64.b64decode(signed["package"]).replace(b'"version": 0', b'"version": 7')
        try:
            self.verified({**signed, "package": base64.b64encode(body).decode()})
            facts["forged"] = "accepted"
        except sisal_keys.KeyError_:
            facts["forged"] = "refused"
        facts["doors"] = [con.execute("SELECT check_card(%s,%s)", (UNKNOWN, card)).fetchone()[0] for card in (None, UNKNOWN)]
        return {**facts, **self.report(con), "postgres": con.info.server_version, "key_mode": f"{stat.S_IMODE((self.dir / 'site.key').stat().st_mode):03o}"}

    def attach(self, code: str, root_hash: str) -> dict:
        """Use the code, trust the root that the command names, prepare the database and run the checks."""
        self.load_key(make=True)
        a = self.call("hello", {"code": code}, public=base64.b64encode(self.public).decode())
        root = x509.load_der_x509_certificate(base64.b64decode(a["root"]))
        if not secrets.compare_digest(root.fingerprint(hashes.SHA256()).hex(), root_hash.replace(":", "").strip().lower()):
            raise Stopped("The root certificate is not the one in the command. Do not go on: something between this server and SISAL may be changing the traffic")
        self.write("root.crt", root.public_bytes(serialization.Encoding.PEM))
        package = self.verified(a["package"])                      # signed, so the site in it can be believed
        with self.connect() as con:
            self.prepare_database(con, package["site"], a["site"])
            self.write("site.json", json.dumps(self.s, indent=2).encode())
            return {"site": a["site"], **self.call("report", self.test_self(con, a["package"]))}

    # ---- every day
    def sync(self, con) -> dict:
        """One round: ask for what is new, check and save it, and show SISAL what the site has now. Returns the report."""
        if not con.execute("SELECT pg_try_advisory_lock(%s)", (LOCK,)).fetchone()[0]:
            raise Stopped("Another program is syncing this site")
        try:
            con.execute("UPDATE site_link SET last_try = now(), sync_wanted = NULL")
            for again in (False, True):
                since, term = con.execute("SELECT version, term FROM site_config").fetchone()
                self.apply(con, self.verified(self.call("package", {"since": 0 if again else since, "term": term})))
                r = self.report(con)
                try:
                    self.call("synced", {**r, "stops": con.execute("SELECT local_stops()").fetchone()[0]})
                    break
                except Refused:
                    if again:                                      # everything was sent, and it still does not agree
                        raise
            con.execute("UPDATE site_link SET last_ok = now(), last_error = NULL")
            con.execute("SELECT contact_ok()")
            self.send_visits(con)
            return r
        finally:
            con.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))

    def send_visits(self, con) -> None:
        """Tell SISAL which visitor cards were handed out while it could not be reached (site_visitors.sql). They are marked as sent only
        after the answer. A refusal does not stop the sync: they stay here, and the admin site shows that they wait."""
        try:
            while visits := con.execute("SELECT visits_to_send()").fetchone()[0]:
                self.call("visits", {"visits": visits})
                con.execute("SELECT visits_sent(%s)", (json.dumps(visits),))
        except (Refused, OSError) as e:
            print(f"The visits could not be sent: {e}", file=sys.stderr, flush=True)

    def failed(self, error: Exception, con=None) -> float:
        """After a round that failed: write it down, and say how many seconds to wait: a little longer each time, up to
        two and a half minutes (contact_failed() in site_offline_local.sql). The doors go on with what the site has."""
        text = " ".join(str(error).split())[:300] or type(error).__name__
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {text}", file=sys.stderr, flush=True)
        try:
            if con and not con.closed:
                con.execute("UPDATE site_link SET last_error = %s", (text,))
                return float(con.execute("SELECT contact_failed(%s)", (text,)).fetchone()[0])
        except psycopg.Error:
            pass
        return EVERY

    def run(self) -> None:
        """Sync again and again, until the program is stopped."""
        con, told = None, False
        while True:
            pause = EVERY
            try:
                con = con if con and not con.closed else self.connect()
                self.sync(con)
                if not told:
                    print("In contact with SISAL", flush=True)
                told = True
            except (Stopped, sisal_keys.KeyError_, psycopg.Error, OSError, ValueError, KeyError) as e:
                pause, told = self.failed(e, con), False
            until = time.monotonic() + pause
            while time.monotonic() < until:
                time.sleep(min(1, max(0, until - time.monotonic())))
                try:
                    if con and not con.closed and con.execute("SELECT sync_wanted IS NOT NULL FROM site_link").fetchone()[0]:
                        break
                except psycopg.Error:
                    con.close()


def say(checks: list) -> None:
    """The checks on the screen."""
    for c in checks:
        print(f"  {MARK[c['status']]}  {c['title']}: {c['detail']}" + (f"\n        {c['fix']}" if c["fix"] and c["status"] != "pass" else ""))


def attach(o) -> None:
    """The command `attach`: everything until the first sync has worked."""
    absolute = lambda p: str(Path(p).resolve()) if p else None
    site = Site(o.dir, {"central": check_address(o.central), "node": o.node, "db": o.db, "ca": absolute(o.ca), "cert": absolute(o.cert), "cert_key": absolute(o.key)})
    code = os.environ.get("SISAL_ATTACH_CODE") or input("The code from SISAL: ")
    r = site.attach(code, o.root)
    print(f"\n{r['site']}, server {o.node}\n")
    say(r["checks"])
    if r["state"] != "checked":
        raise Stopped("A check failed. Put it right, and run the same command again")
    print(f"\n  The number of this server:   {number(site.public)}\n\nRead it to the admin who gave you the code, face to face or on the phone. Another admin then approves.\n"
          "Waiting. You can stop here with Ctrl+C: the service goes on by itself.", flush=True)
    try:
        while (state := site.call("state", {})["state"]) in ("checked", "confirmed"):
            time.sleep(3)
    except KeyboardInterrupt:
        return print("\nStopped waiting. The service goes on when it is started")
    if state not in ("approved", "attached"):
        raise Stopped("The server was not approved")
    with site.connect() as con:
        r = site.sync(con)
    print(f"\nAttached. The site has {r['rights']} rights and {r['cards']} cards. The service sisal-site keeps it up to date")


def main() -> None:
    """Read the command line and run one command."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("attach", "run", "sync", "status"):
        q = sub.add_parser(name)
        q.add_argument("--dir", default="/etc/sisal/site")
        if name == "attach":
            q.add_argument("central")
            q.add_argument("node")
            q.add_argument("--root", required=True)
            q.add_argument("--db", default="dbname=sisal_site")
            for x in ("--ca", "--cert", "--key"):
                q.add_argument(x)
    o = p.parse_args()
    if o.command == "attach":
        return attach(o)
    site = Site(o.dir)
    site.load_key()
    if o.command == "run":
        site.run()
    with site.connect() as con:
        if o.command == "sync":
            site.sync(con)
        r = site.report(con)
        last = con.execute("SELECT last_ok, last_error FROM site_link").fetchone()
        print(f"Server {site.s['node']}, number {number(site.public)}\nVersion {r['version']}: {r['rights']} rights and {r['cards']} cards\n"
              f"Last agreed with SISAL: {last[0] or 'never'}{'. Error: ' + last[1] if last[1] else ''}\nLog: {r['seq']} events, {'DAMAGED at ' + str(r['broken']) if r['broken'] else 'whole'}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (Stopped, sisal_keys.KeyError_, psycopg.Error, OSError, ValueError) as e:
        sys.exit(f"\nSTOPPED: {e}")
