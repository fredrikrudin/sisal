"""The link to the site servers: attaching a new one, and the signed packages that every site fetches.

SiteLink is mixed into DemoRepo. tools/sisal_site.py is the program on the site server, views/site_link.py has the addresses it
calls, and db/site_attach.sql has the same rules for the database.

The site always calls SISAL, never the other way, so nothing has to be opened in the firewall at the site. A new server goes
through these states:

    waiting     an admin chose the site and the server's name, and got a code that works once, for an hour
    failed      the server used the code, but a check failed. Put it right and run the program again
    checked     every check passed. The admin now types the number that the server shows on its own screen
    confirmed   the number was right. Another admin must approve
    approved    the server may fetch its first package
    attached    the site has exactly what SISAL sent

- **Before the approval the server gets nothing about anyone.** The package it is tested with is signed, but empty.
- The code says only that somebody was given it. Whether it is the right server is decided by the number: it comes from the server's
  own key, SISAL never shows it, and the admin must get it from the person who stands at the server.
- What a site has: version and sent are what SISAL last made for it, and confirmed and held what the site has proved that it has.
- Every message is signed with the server's key. The private key never leaves the server.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import re
import secrets
import uuid

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

PACKAGE = b"SISAL-PACKAGE-V1\x00"          # as CONTEXT in tools/sisal_keys.py
MESSAGE = b"SISAL-SITE-V1\x00"             # as MESSAGE in tools/sisal_site.py
CARD_DOOR = str(uuid.UUID(int=0))         # rows about cards have this instead of a door, as in cards_to_doors.sql
NODE = re.compile(r"[a-z0-9][a-z0-9-]{1,29}")
CODE_LIFE = dt.timedelta(hours=1)          # to use the code
WAIT = dt.timedelta(hours=24)              # from then until another admin has approved
MESSAGE_LIFE = dt.timedelta(minutes=5)     # a signed message is not accepted later than this
LATE = dt.timedelta(minutes=5)             # a site that has not asked for this long is late. It asks every 10 seconds
OPEN = ("waiting", "failed", "checked", "confirmed", "approved")
now = lambda: dt.datetime.now(dt.timezone.utc)
b64 = lambda b: base64.b64encode(b).decode()


class LinkRefused(Exception):
    """The caller could not prove which server it is. Says no more than that."""


# ------------------------------------------------------------------ keys, codes and messages
def groups(raw: bytes) -> str:
    """Ten bytes as four groups of four letters and digits, without 0, 1, 8 and 9."""
    t = base64.b32encode(raw).decode()
    return "-".join(t[i:i + 4] for i in range(0, len(t), 4))


def read_groups(text: str) -> str:
    """What was typed, without spaces and dashes."""
    return re.sub(r"[\s-]", "", text or "").upper()


def server_number(public: bytes) -> str:
    """The number that the server shows on its own screen: the start of the SHA-256 of its public key."""
    return groups(hashlib.sha256(public).digest()[:10])


def seal(key: ec.EllipticCurvePrivateKey, what: str, message: dict) -> dict:
    """Sign a message as the program on the site server does. what is the last part of the address."""
    text = json.dumps({**message, "at": now().timestamp(), "nonce": secrets.token_hex(12)})
    return {"message": text, "signature": b64(key.sign(MESSAGE + what.encode() + b"\0" + text.encode(), ec.ECDSA(hashes.SHA256())))}


def opened(what: str, message: str, signature: str, public: bytes) -> dict:
    """The message, if this key signed it for this address. Raises LinkRefused."""
    try:
        key = serialization.load_der_public_key(public)
        if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
            raise ValueError
        key.verify(base64.b64decode(signature, validate=True), MESSAGE + what.encode() + b"\0" + message.encode(), ec.ECDSA(hashes.SHA256()))
        m = json.loads(message)
        if not isinstance(m, dict) or type(m.get("at")) not in (int, float):
            raise ValueError
        return m
    except (InvalidSignature, ValueError, TypeError):
        raise LinkRefused("The message is not signed by this server") from None


class PackageSigner:
    """Signs packages for the sites, in the format of sign_package() in tools/sisal_keys.py."""

    def __init__(self, node: str, key: ec.EllipticCurvePrivateKey, cert: x509.Certificate, root: x509.Certificate, demo: bool = False):
        """node: the name of this central server, which must be the one in the certificate."""
        self.node, self._key, self.cert, self.root, self.demo = node, key, cert, root, demo

    @classmethod
    def for_demo(cls) -> "PackageSigner":
        """A root and a certificate of its own, made at the start and gone when the server stops."""
        name = lambda s: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, s)])

        def cert(subject, public, days, ca, extra=()):
            b = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name("SISAL Demo Root")).public_key(public)
                 .serial_number(x509.random_serial_number()).not_valid_before(now() - dt.timedelta(minutes=5)).not_valid_after(now() + dt.timedelta(days=days))
                 .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True))
            for e in extra:
                b = b.add_extension(e, critical=False)
            return b.sign(root_key, hashes.SHA256())
        root_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
        role = x509.SubjectAlternativeName([x509.UniformResourceIdentifier("urn:sisal:package-signing:central-1")])
        return cls("central-1", key, cert("SISAL package-signing central-1", key.public_key(), 365, False, [role]), cert("SISAL Demo Root", root_key.public_key(), 365, True), demo=True)

    @classmethod
    def from_files(cls, node: str, base: str, root_file: str, passphrase: bytes) -> "PackageSigner":
        """The key and certificate that `sisal_keys.py issue ca/ package-signing <node>` made, and the root certificate. Raises
        ValueError when they do not belong together, so that SISAL does not start with a key that no site would trust."""
        with open(base + ".key", "rb") as f:
            key = serialization.load_pem_private_key(f.read(), passphrase)
        with open(base + ".crt", "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
        with open(root_file, "rb") as f:
            root = x509.load_pem_x509_certificate(f.read())
        spki = lambda k: k.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        try:
            cert.verify_directly_issued_by(root)
            uris = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.UniformResourceIdentifier)
        except (InvalidSignature, TypeError, ValueError, x509.ExtensionNotFound):
            raise ValueError("The certificate for site packages was not issued by the root certificate") from None
        if uris != [f"urn:sisal:package-signing:{node}"]:
            raise ValueError("The certificate for site packages is for another server or purpose")
        if spki(key.public_key()) != spki(cert.public_key()):
            raise ValueError("The key for site packages does not belong to the certificate")
        return cls(node, key, cert, root)

    @property
    def root_hash(self) -> str:
        """SHA-256 of the root certificate. It goes in the command, so the site knows which root to trust."""
        return self.root.fingerprint(hashes.SHA256()).hex()

    @property
    def valid(self) -> bool:
        """Is the certificate in date?"""
        return self.cert.not_valid_before_utc <= now() <= self.cert.not_valid_after_utc

    def sign(self, package: dict) -> dict:
        """The package as text with the certificate and the signature."""
        body = json.dumps(package).encode()
        return {"cert": b64(self.cert.public_bytes(serialization.Encoding.DER)), "sig": b64(self._key.sign(PACKAGE + body, ec.ECDSA(hashes.SHA256()))), "package": b64(body)}


# ------------------------------------------------------------------ what a site has
def lines(changes: list[dict]) -> list[str]:
    """The rows of a package, one line each. Written the same way in site_digest() in db/site_attach.sql and in site_report() in
    db/site_database.sql, so that the two sides can compare without sending everything back."""
    out = []
    for c in changes:
        r = c["row"]
        if "card" in r:
            out.append(f"C|{c['source']}|{r['person']}|{int(r['from'])}|{int(r['to'])}")
        else:
            out.append(f"R|{c['source']}|{c['door']}|{r['person']}|{int(r['from'])}|{int(r['to'])}|{r['factors']}|{int(r['offline'])}")
    return sorted(out)


def digest(rows: list[str]) -> str:
    """SHA-256 of the lines."""
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


# ------------------------------------------------------------------ the checks
def judge(f: dict, a: dict, sent_term: int) -> list[dict]:
    """Decide the checks from the facts that the server reported. Never trust a word like "passed" from there. a is the attach."""
    out = []

    def check(cid, title, status, detail, fix=""):
        out.append({"id": cid, "title": title, "status": status, "detail": detail, "fix": "" if status == "pass" else fix})
    num = lambda k, default=-1: f[k] if type(f.get(k)) in (int, float) else default
    check("key", "The server has its own key", "pass", "It signed with the private key that belongs to its number")
    check("once", "Only one server has used the code", "fail" if a["other"] else "pass", "Another server used the same code" if a["other"] else "The code is tied to this server",
          "Start again with a new code, and find out who else has seen this one")
    check("connection", "The connection is encrypted", "pass" if a["tls"] else "warn", "TLS 1.3, and the certificate was checked" if a["tls"] else "Plain http, which is only possible on this computer",
          "Use https with a real server")
    drift = a["drift"]
    check("clock", "The clock is right", "pass" if abs(drift) <= 10 else "warn" if abs(drift) <= 60 else "fail",
          "Within a few seconds" if abs(drift) <= 10 else f"{abs(drift):.0f} seconds {'fast' if drift > 0 else 'slow'}", "Turn on time synchronisation (NTP) on the server. Doors and packages depend on the time")
    v = int(num("postgres", 0))
    check("postgres", "PostgreSQL is new enough", "pass" if v >= 130000 else "fail", f"Version {v // 10000}" if v else "No answer", "Use version 13 or later")
    intact = f.get("site") == a["site_ref"] and f.get("broken") is None
    check("database", "The site database is in place", "pass" if intact else "fail",
          "It belongs to this site, and its log is whole" if intact else "The log of the site is damaged" if f.get("site") == a["site_ref"] else "It belongs to another site",
          "Create an empty database for the site and run the program again")
    ok = num("version") == 0 and num("term") == sent_term and num("rights") == 0 and num("cards") == 0
    check("package", "The server accepts signed packages from SISAL", "pass" if ok else "fail", "A signed test package, without any people in it, was checked and saved" if ok else "The test package was not saved",
          "Create an empty database for the site and run the program again")
    refused = f.get("forged") == "refused"
    check("forged", "The server refuses a changed package", "pass" if refused else "fail", "The same package with one letter changed was thrown away" if refused else "A changed package was not refused",
          "Install the program from the release again")
    doors = f.get("doors") == ["not_genuine", "card_not_valid"]
    check("doors", "The doors stay locked for unknown cards", "pass" if doors else "fail", "A false card and an unknown card were both refused" if doors else "An unknown card was not refused",
          "Run site_database.sql from the same release as SISAL")
    mode = f.get("key_mode")
    check("file", "Only the program can read the private key", "pass" if mode == "600" else "fail", f"File mode {mode}" if isinstance(mode, str) and re.fullmatch(r"[0-7]{3}", mode) else "Unknown",
          "chmod 600 on site.key")
    return out


class SiteLink:
    """Mixed into DemoRepo, whose data it uses. Must come after SiteRules."""

    def init_site_link(self) -> None:
        """Called by DemoRepo.__init__()."""
        self.packages: PackageSigner | None = None       # set in main.py
        self.site_attach: list[dict] = []                # new servers on their way in. Gone after a restart: start again
        self.site_term = 1                               # the primary's term (central_term in the database). The demo has one server
        self._site_nonces: dict[str, dt.datetime] = {}   # messages already used
        self._site_rows: dict[int, list[str]] = {}       # what each site was last sent; becomes held in its row once it has proved it

    # ---- names that never change
    def location_ref(self, site: str) -> str:
        """The public reference of a site, as location.public_ref."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sisal:location:{next(l['id'] for l in self.locations if l['name'] == site and l.get('code'))}"))

    @staticmethod
    def _ref(kind: str, i: int) -> str:
        """The public reference of a door or a right."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sisal:{kind}:{i}"))

    # ---- the admin's side
    def _link_admin(self, admin) -> None:
        """Only an admin of every site with the setup right."""
        if admin.kind != "admin" or not admin.may_setup or self.is_issuer(admin) or not self.everywhere(admin):
            raise PermissionError("Only an admin of every site with the setup right can attach a server")

    def _attach(self, attach_id: int) -> dict:
        """One attach that is not finished. Raises LookupError."""
        a = next((a for a in self.site_attach if a["id"] == attach_id), None)
        if not a or a["state"] not in OPEN:
            raise LookupError("There is no such server on its way in")
        return a

    def _expire_attach(self) -> None:
        """End those whose time is up, and those started by someone who is no longer an admin. An approved one waits for its server."""
        for a in self.site_attach:
            if a["state"] not in OPEN or a["state"] == "approved":
                continue
            who = self.account_by_username(a["by"])
            if a["until"] <= now() or not who or not who.in_use or not who.may_setup or not self.everywhere(who) or self.people[who.person_id].blocked:
                a["state"] = "expired"
                self.log("system", "attaching a site server ended", f"{a['site']}, {a['node']}: the time was up or the admin has left", category="system", site=a["site"])

    def attaches(self) -> list[dict]:
        """Every attach since the start, newest first."""
        self._expire_attach()
        return sorted(self.site_attach, key=lambda a: -a["id"])

    def free_sites(self) -> list[str]:
        """The sites that have no server, and none on its way."""
        busy = {a["site"] for a in self.attaches() if a["state"] in OPEN}
        return [s["name"] for s in self.sites if not s["node"] and s["name"] not in busy]

    def start_attach(self, admin, site: str, node: str) -> tuple[dict, str]:
        """Choose the site and name its server. Returns the attach and the code, which is never shown again."""
        self._link_admin(admin)
        with self._lock:
            node = (node or "").strip().lower()
            if not self.packages or not self.packages.valid:
                raise ValueError("SISAL has no valid certificate for signing packages. See Settings > Installation check")
            if site not in self.site_names():
                raise LookupError("No such site")
            if site not in self.free_sites():
                raise ValueError("The site has a server, or one that is being attached")
            if not NODE.fullmatch(node):
                raise ValueError("The server's name is 2 to 30 small letters a to z, digits and dashes, for example west-1")
            if node == self.packages.node or any(s["node"] == node for s in self.sites) or any(a["node"] == node and a["state"] in OPEN for a in self.site_attach):
                raise ValueError("Another server has that name")
            code = groups(secrets.token_bytes(10))
            a = {"id": self.next_id(), "site": site, "site_ref": self.location_ref(site), "node": node, "state": "waiting", "code": self._attach_hash(code), "by": admin.username, "person_id": admin.person_id,
                 "at": now(), "until": now() + CODE_LIFE, "public": None, "address": None, "tls": False, "drift": 0.0, "other": False, "checks": [],
                 "checked_at": None, "approved_by": None, "first": None}
            self.site_attach.append(a)
            self.log(admin.username, "attaching a site server started", f"{site}, {node}", category="admin", site=site)
            return a, code

    @staticmethod
    def _attach_hash(code: str) -> bytes:
        """Hash of a code. It has 80 random bits, so a hash is enough."""
        return hashlib.sha256(b"sisal-attach:" + read_groups(code).encode()).digest()

    def confirm_attach(self, admin, attach_id: int, number: str) -> dict:
        """The admin who started types the number from the server's own screen."""
        self._link_admin(admin)
        self._expire_attach()
        a = self._attach(attach_id)
        if a["person_id"] != admin.person_id:
            raise PermissionError("Only the admin who started can type the number")
        if a["state"] != "checked":
            raise ValueError("The checks must pass first")
        if not secrets.compare_digest(read_groups(server_number(a["public"])).encode(), read_groups(number).encode()):
            self.log(admin.username, "wrong number from a site server", f"{a['site']}, {a['node']}", category="admin", result="denied", site=a["site"])
            raise ValueError("That is not the number of the server that called. Check it once more. If it is still wrong, another server has used the code: stop, and start again")
        a["state"], a["until"] = "confirmed", now() + WAIT
        self.log(admin.username, "site server confirmed by its number", f"{a['site']}, {a['node']}", category="admin", site=a["site"])
        return a

    def approve_attach(self, admin, attach_id: int) -> dict:
        """Another admin approves, and the server may fetch who can open which door."""
        self._link_admin(admin)
        self._expire_attach()
        with self._lock:
            a = self._attach(attach_id)
            if a["state"] != "confirmed":
                raise ValueError("It is not ready to be approved")
            if a["person_id"] == admin.person_id:
                raise PermissionError("Another admin must approve the server")
            a["state"], a["approved_by"] = "approved", admin.username
            next(s for s in self.sites if s["name"] == a["site"]).update(node=a["node"], public_key=a["public"], version=0, sent=None, confirmed=None, held=[], seal=None, last_seen=None, last_sync=None, status="first sync")
            self.log(admin.username, "site server approved", f"{a['site']}, {a['node']}, started by {a['by']}", category="admin", site=a["site"])
            return a

    def drop_attach(self, admin, attach_id: int) -> None:
        """Stop. A server that was approved but has not finished is let go again."""
        self._link_admin(admin)
        with self._lock:
            a = self._attach(attach_id)
            if a["state"] == "approved":
                s = next(s for s in self.sites if s["name"] == a["site"])
                for k in ("public_key", "version", "sent", "confirmed", "held", "seal", "last_seen"):
                    s.pop(k, None)
                s.update(node=None, last_sync=None, status="not connected")
                self._site_rows.pop(s["id"], None)
            a["state"] = "dropped"
            self.log(admin.username, "attaching a site server stopped", f"{a['site']}, {a['node']}", category="admin", site=a["site"])

    def server_view(self, s: dict) -> dict:
        """A row on the page Sites, without the key. For a server that was attached here the status is worked out now."""
        out = {k: s[k] for k in ("id", "name", "node", "last_sync", "pending", "status")}
        if s.get("public_key"):
            want, has = set(lines(self.site_changes(s["name"]))), set(s["held"])
            out["pending"] = len({x.split("|", 3)[1] for x in want ^ has})
            if s["last_sync"]:
                out["status"] = "ok" if now() - s["last_sync"] < LATE else "late"
        return out

    # ---- the server's side
    def site_hello(self, message: str, signature: str, public: bytes, address: str, tls: bool) -> tuple[dict, dict]:
        """The first call, with the code. Ties the code to the server's key. Returns the attach and the answer."""
        m = opened("hello", message, signature, public)
        self._expire_attach()
        with self._lock:
            h = self._attach_hash(str(m.get("code", "")))
            a = next((a for a in self.site_attach if a["state"] in ("waiting", "failed", "checked") and secrets.compare_digest(a["code"], h)), None)
            if not a:
                raise LinkRefused("The code is wrong, or its time is up")
            if a["public"] and a["public"] != public:
                a["other"], a["state"] = True, "failed"
                a["checks"] = [c if c["id"] != "once" else {**c, "status": "fail", "detail": "Another server used the same code", "fix": "Start again with a new code, and find out who else has seen this one"} for c in a["checks"]]
                self.log(f"site:{a['node']}", "another server used the same code", f"{a['site']}, from {address}", category="refused", result="denied", site=a["site"])
                raise LinkRefused("Another server has already used the code. Start again in SISAL")
            if a["node"] != m.get("node"):
                raise LinkRefused(f"The code is for the server {a['node']}")
            if any(s.get("public_key") == public for s in self.sites):
                raise LinkRefused("This server is already attached to a site")
            if not a["public"]:
                self.log(f"site:{a['node']}", "site server used its code", f"{a['site']}, from {address}", category="admin", site=a["site"])
            a.update(public=public, address=address, tls=tls, drift=m["at"] - now().timestamp())
            package = {"site": a["site_ref"], "node": self.packages.node, "term": self.site_term, "full": True, "since": 0, "version": 0, "made_at": now().timestamp(), "changes": []}
            return a, {"site": a["site"], "root": b64(self.packages.root.public_bytes(serialization.Encoding.DER)), "package": self.packages.sign(package)}

    def _known(self, what: str, message: str, signature: str) -> tuple[dict | None, dict | None, dict]:
        """Who sent a signed message: (attach, site, message). Raises LinkRefused, also for a message that is old or already used."""
        try:
            node = json.loads(message).get("node")
        except (ValueError, AttributeError):
            raise LinkRefused("The message cannot be read") from None
        self._expire_attach()
        s = next((s for s in self.sites if s["node"] == node and s.get("public_key")), None)
        a = next((a for a in self.site_attach if a["node"] == node and a["state"] in OPEN and a["public"]), None)
        if not s and not a:
            raise LinkRefused("SISAL does not know this server")
        m = opened(what, message, signature, s["public_key"] if s else a["public"])
        if abs(now().timestamp() - m["at"]) > MESSAGE_LIFE.total_seconds():
            raise LinkRefused("The clock of this server is wrong")
        with self._lock:
            self._site_nonces = {k: t for k, t in self._site_nonces.items() if t > now()}
            nonce = f"{node} {str(m.get('nonce'))[:40]}"
            if nonce in self._site_nonces:
                raise LinkRefused("The message has already been used")
            self._site_nonces[nonce] = now() + 2 * MESSAGE_LIFE
        if s:
            self.site_seen(s, m)
        return a, s, m

    def site_seen(self, s: dict, message: dict) -> None:
        """Every signed message from an approved server passes here, before it is answered. s is its row in sites."""
        s["last_seen"] = now()

    def site_facts(self, message: str, signature: str) -> dict:
        """What the server found when it tested itself. SISAL decides what passes."""
        a, _, m = self._known("report", message, signature)
        if not a or a["state"] not in ("waiting", "failed", "checked"):
            raise LinkRefused("The checks are already done")
        with self._lock:
            a["checks"] = judge(m, a, self.site_term)
            ok = all(c["status"] != "fail" for c in a["checks"])
            a["state"], a["checked_at"] = "checked" if ok else "failed", now()
            if ok:
                a["until"] = now() + WAIT
            self.log(f"site:{a['node']}", "site server checked", f"{a['site']}: " + (", ".join(c["id"] for c in a["checks"] if c["status"] == "fail") + " failed" if not ok else "every check passed"),
                     category="admin", result="ok" if ok else "failed", site=a["site"])
        return {"state": a["state"], "checks": a["checks"]}

    def site_state(self, message: str, signature: str) -> dict:
        """How far it has come, for the program while it waits."""
        a, s, _ = self._known("state", message, signature)
        return {"state": a["state"] if a else "attached"}

    def site_changes(self, site: str) -> list[dict]:
        """Every right and card that the site's doors need now. As prepare_site() in cards_to_doors.sql."""
        out, there = [], set()
        for d in (d for d in self.doors if self.site_of(d["place"]) == site):
            for r in self.rights:
                if r.zone != d["zone"] or r.valid_to <= now() or not (r.place == "Organisation" or self._under(d["place"], r.place)) or self.blocked_at(r.person_id, d["place"]):
                    continue
                there.add(r.person_id)
                out.append({"source": self._ref("right", r.id), "door": self._ref("door", d["id"]), "row": {"person": self.people[r.person_id].ref, "from": 0, "to": r.valid_to.timestamp(),
                            "factors": max(d["min_factors"], r.min_factors), "offline": d["max_offline_hours"] * 3600}})
        for c in self.cards:                              # only of people who can enter this site; a driver permit opens nothing
            if c.person_id in there and c.status == "active" and c.kind == "id" and not c.held and c.valid_to > now():
                out.append({"source": c.credential_ref, "door": CARD_DOOR, "row": {"card": True, "person": self.people[c.person_id].ref, "from": 0, "to": c.valid_to.timestamp()}})
        return out

    def site_package(self, message: str, signature: str) -> dict:
        """A signed package for an approved site. Everything when something is new to it, else an empty one that shows it is up to date.
        The database sends only the difference (fetch_package())."""
        _, s, m = self._known("package", message, signature)
        if not s:
            raise LinkRefused("The server has not been approved yet")
        with self._lock:
            return self.packages.sign(self.build_package(s, m.get("since"), m.get("term")))

    def build_package(self, s: dict, since, term) -> dict:
        """The package for an approved site, before it is signed. since and term: what the site has now. The only place where one is made,
        except the empty one for the test in site_hello()."""
        changes = self.site_changes(s["name"])
        rows = lines(changes)
        if s["sent"] != digest(rows):
            s["version"], s["sent"] = s["version"] + 1, digest(rows)
        full = since != s["version"] or term != self.site_term
        self._site_rows[s["id"]] = rows
        return {"site": self.location_ref(s["name"]), "node": self.packages.node, "term": self.site_term, "full": full, "since": 0 if full else s["version"], "version": s["version"],
                "made_at": now().timestamp(), "changes": changes if full else [], "site_admin": self.site_admin_data(s["name"])}

    def site_synced(self, message: str, signature: str) -> dict:
        """The site says what it has after a package. The first time it is right, the server is attached."""
        a, s, m = self._known("synced", message, signature)
        if not s:
            raise LinkRefused("The server has not been approved yet")
        with self._lock:
            if m.get("version") != s["version"] or m.get("digest") != s["sent"]:
                self.log(f"site:{s['node']}", "a site does not have what it was sent", f"{s['name']}, version {s['version']}", category="system", result="failed", site=s["name"])
                raise ValueError("The site does not have what SISAL sent. Fetch everything again")
            seq, last = m.get("seq"), m.get("hash")
            if type(seq) is not int or not isinstance(last, str) or not re.fullmatch(r"[0-9a-f]{64}|", last) or m.get("broken") is not None or (s["seal"] and (seq < s["seal"][0] or (seq == s["seal"][0] and last != s["seal"][1]))):
                self.log(f"site:{s['node']}", "the log of a site has been changed", f"{s['name']}, {seq if type(seq) is int else 'no'} events", category="system", result="failed", site=s["name"])
                raise ValueError("The log of the site has been shortened or changed. Find out why")
            s.update(seal=[seq, last], confirmed=s["version"], held=self._site_rows.get(s["id"], s["held"]), last_sync=now(), status="ok", pending=0)
            if a and a["state"] == "approved":
                a["state"], a["first"] = "attached", {"at": now(), "rights": sum(x[0] == "R" for x in s["held"]), "cards": sum(x[0] == "C" for x in s["held"]),
                                                      "doors": sum(self.site_of(d["place"]) == s["name"] for d in self.doors)}
                self.log(f"site:{s['node']}", "site server attached", f"{s['name']}, approved by {a['approved_by']}", category="admin", site=s["name"])
        return {"state": "attached"}
