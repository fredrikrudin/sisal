#!/usr/bin/env python3
"""SISAL keys with certificates instead of an HSM.

Reference code: signs and verifies site packages, and protects data keys.
Private keys are encrypted files. The passphrase is read from SISAL_KEY_PASS or asked for,
and is never stored next to the key. Needs: pip install cryptography

  sisal_keys.py init-ca  ca/                                  once, on an OFFLINE computer
  sisal_keys.py issue    ca/ package-signing central-1 out/   one certificate per purpose and server
  sisal_keys.py sign     out/package-signing_central-1 package.json signed.json
  sisal_keys.py verify   ca/root.crt central-1 signed.json package.json [blocked.txt]
"""
import base64, datetime as dt, getpass, hashlib, hmac, json, os, re, sys
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import NameOID

PURPOSES = ("package-signing", "data-keys")
CONTEXT = b"SISAL-PACKAGE-V1\x00"          # a signature made for something else can never pass as a package
OAEP = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)
now = lambda: dt.datetime.now(dt.timezone.utc)
fingerprint = lambda cert: cert.fingerprint(hashes.SHA256()).hex()


class KeyError_(Exception):
    """Anything wrong with a key, certificate or signature. Treat it as: do not trust."""


def passphrase():
    """From SISAL_KEY_PASS, or asked for. At least 16 characters."""
    p = os.environ.get("SISAL_KEY_PASS") or getpass.getpass("Passphrase for the private key: ")
    if len(p) < 16:
        raise KeyError_("The passphrase must have at least 16 characters")
    return p.encode()


def save(base, key, cert):
    """Write <base>.key (encrypted, mode 0600) and <base>.crt. Fails if the key file already exists."""
    os.makedirs(os.path.dirname(base) or ".", mode=0o700, exist_ok=True)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.BestAvailableEncryption(passphrase()))
    fd = os.open(base + ".key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)    # never overwrites a key
    with os.fdopen(fd, "wb") as f:
        f.write(pem)
    with open(base + ".crt", "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))


def load_key(base):
    """The private key from <base>.key, decrypted with the passphrase."""
    with open(base + ".key", "rb") as f:
        return serialization.load_pem_private_key(f.read(), passphrase())


def load_cert(path):
    """A PEM certificate from a file."""
    with open(path, "rb") as f:
        return x509.load_pem_x509_certificate(f.read())


def build(subject, issuer, public_key, days, ca, extra=()):
    """A certificate builder with the settings every SISAL certificate shares. The caller signs it."""
    name = lambda s: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, s)])
    b = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer)).public_key(public_key)
         .serial_number(x509.random_serial_number()).not_valid_before(now() - dt.timedelta(minutes=5))
         .not_valid_after(now() + dt.timedelta(days=days))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True))
    for e in extra:
        b = b.add_extension(e, critical=False)
    return b


def init_ca(folder, days=3650):
    """Create the root key and certificate. Do this once, on an offline computer."""
    key = ec.generate_private_key(ec.SECP384R1())
    cert = build("SISAL Root", "SISAL Root", key.public_key(), days, True).sign(key, hashes.SHA384())
    save(os.path.join(folder, "root"), key, cert)


def issue(ca_folder, purpose, server, out, days=365):
    """Create a key and certificate for one purpose on one server, signed by the root.

    The purpose and server are written into the certificate as urn:sisal:<purpose>:<server>, and check_cert()
    requires an exact match. Returns the path without file extension.
    """
    if purpose not in PURPOSES or not re.fullmatch(r"[a-z0-9-]{1,30}", server):
        raise KeyError_("Unknown purpose or invalid server name")
    ca_key, ca = load_key(os.path.join(ca_folder, "root")), load_cert(os.path.join(ca_folder, "root.crt"))
    key = ec.generate_private_key(ec.SECP256R1()) if purpose == "package-signing" else rsa.generate_private_key(65537, 3072)
    role = x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:sisal:{purpose}:{server}")])
    cert = build(f"SISAL {purpose} {server}", "SISAL Root", key.public_key(), days, False, [role]).sign(ca_key, hashes.SHA384())
    base = os.path.join(out, f"{purpose}_{server}")
    save(base, key, cert)
    return base


def check_cert(cert, root, purpose, server, blocked=()):
    """Raise KeyError_ unless the certificate is from our root, in date, for this purpose and server, and not
    blocked."""
    try:
        cert.verify_directly_issued_by(root)
    except (InvalidSignature, ValueError, TypeError):
        raise KeyError_("The certificate was not issued by the SISAL root") from None
    if not cert.not_valid_before_utc <= now() <= cert.not_valid_after_utc:
        raise KeyError_("The certificate is not valid today")
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        roles = names.get_values_for_type(x509.UniformResourceIdentifier)
    except x509.ExtensionNotFound:
        roles = []
    if roles != [f"urn:sisal:{purpose}:{server}"]:
        raise KeyError_("The certificate is for another purpose or server")
    if fingerprint(cert) in {b.strip().lower() for b in blocked}:
        raise KeyError_("The certificate is blocked")


# ---------------------------------------------------------------- Site packages
def sign_package(base, package: bytes) -> bytes:
    """Sign a site package. Returns JSON with the certificate, the signature and the package's exact bytes."""
    cert = load_cert(base + ".crt")
    sig = load_key(base).sign(CONTEXT + package, ec.ECDSA(hashes.SHA256()))
    b64 = lambda b: base64.b64encode(b).decode()
    return json.dumps({"cert": b64(cert.public_bytes(serialization.Encoding.DER)), "sig": b64(sig), "package": b64(package)}).encode()


def verify_package(root, primary, signed: bytes, blocked=()) -> bytes:
    """Returns the package only if everything holds. The site then gives exactly these bytes to apply_package()."""
    try:
        m = json.loads(signed)
        cert, sig, package = (base64.b64decode(m[k], validate=True) for k in ("cert", "sig", "package"))
        cert = x509.load_der_x509_certificate(cert)
    except Exception:
        raise KeyError_("Not a signed SISAL package") from None
    check_cert(cert, root, "package-signing", primary, blocked)
    try:
        cert.public_key().verify(sig, CONTEXT + package, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise KeyError_("The package has been changed") from None
    if json.loads(package).get("node") != primary:
        raise KeyError_("The package names another server")
    return package


# --------------------------------------------- Encrypted fields: names, photos, personnummer
class DataKey:
    """One 256-bit secret, stored only wrapped by the data-keys certificate. Keep it in memory, never on disk."""

    def __init__(self, secret):
        """Derive two separate keys from the secret: one for encryption and one for the blind index."""
        sub = lambda label: hmac.new(secret, label, hashlib.sha256).digest()
        self._enc, self._idx = AESGCM(sub(b"SISAL field encryption")), sub(b"SISAL blind index")

    @staticmethod
    def new_wrapped(cert):                       # only the certificate is needed to create one
        """A new random data key, encrypted with the certificate. Store it in crypto_key.wrapped_key."""
        return cert.public_key().encrypt(os.urandom(32), OAEP)

    @classmethod
    def unwrap(cls, base, wrapped):
        """Open a wrapped data key with the private key at <base>.key."""
        return cls(load_key(base).decrypt(wrapped, OAEP))

    def encrypt(self, value: bytes, where: str) -> bytes:   # where = 'person.name_enc:<row UUID>'
        """AES-256-GCM. The result is a 12-byte nonce followed by the ciphertext, bound to `where`."""
        nonce = os.urandom(12)
        return nonce + self._enc.encrypt(nonce, value, where.encode())

    def decrypt(self, blob: bytes, where: str) -> bytes:
        """Fails if the value was changed, or was moved to another row or column than `where`."""
        return self._enc.decrypt(blob[:12], blob[12:], where.encode())

    def blind_index(self, value: str, field: str) -> bytes:
        """A keyed hash for exact search. The field name is included, so equal values in two fields differ."""
        return hmac.new(self._idx, f"{field}\x00{value}".encode(), hashlib.sha256).digest()


def main(a):
    """Run one command. Prints the usage text if the arguments do not fit."""
    if a[:1] == ["init-ca"] and len(a) == 2:
        init_ca(a[1])
    elif a[:1] == ["issue"] and len(a) == 5:
        base = issue(*a[1:])
        print(base + ".crt", fingerprint(load_cert(base + ".crt")))
    elif a[:1] == ["sign"] and len(a) == 4:
        with open(a[2], "rb") as f:
            out = sign_package(a[1], f.read())
        with open(a[3], "wb") as f:
            f.write(out)
    elif a[:1] == ["verify"] and len(a) in (5, 6):
        blocked = open(a[5]).read().split() if len(a) == 6 else ()
        with open(a[3], "rb") as f:
            out = verify_package(load_cert(a[1]), a[2], f.read(), blocked)
        with open(a[4], "wb") as f:
            f.write(out)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (KeyError_, OSError, ValueError) as e:
        sys.exit(f"STOPPED: {e}")
