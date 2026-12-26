"""The backup file: encrypted, signed, and readable only with the recovery key.

The recovery key is 32 random bytes, shown once as 14 groups of four characters. SISAL never keeps it. Everything else comes
from it:

    recovery key ──┬── encryption key pair   SISAL keeps the public half: it can make backups, but not read them
                   └── signing key pair      SISAL keeps the private half: only it can make a backup that is accepted

So a stolen backup, or the whole backup folder, says nothing. And a forged file is refused, which matters just as much:
whoever could have one restored would decide who is an admin.

The file, in order:

    b"SISALBK1"         8 bytes
    length, header      4 bytes, then JSON that anyone can read: id, times, kind, which key. No personal data
    length, piece ...   AES-256-GCM. The nonce is the number of the piece and whether it is the last one, so pieces cannot be
                        moved, repeated or cut off. The hash of the header is the associated data, so a header cannot be
                        moved to another file
    signature           64 bytes, Ed25519 over the SHA-512 of everything before it

Each file has a key of its own, sealed to the public key with HPKE (RFC 9180) and ML-KEM-768 + X25519. The combination also
holds against somebody who saves the file today and has a quantum computer later.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import zlib
from dataclasses import dataclass
from typing import BinaryIO, Iterator

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, hpke, serialization
from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC, FORMAT = b"SISALBK1", 1
PIECE = 1024 * 1024                       # bytes of (compressed) content in each piece
SIGNATURE = 64
MAX_HEADER = 16 * 1024
CONTEXT = b"SISAL backup v1\x00"          # a signature made for something else can never pass as a backup
SUITE = hpke.Suite(hpke.KEM.MLKEM768_X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.AES_256_GCM)
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"      # Crockford base32, as in the enrolment codes: no I, L, O, U
_RAW = (serialization.Encoding.Raw, serialization.PublicFormat.Raw)

b64 = lambda b: base64.b64encode(b).decode()
unb64 = lambda s: base64.b64decode(s, validate=True)


class BackupError(ValueError):
    """The file, or the recovery key, is not right. The message can be shown to the admin."""


# ------------------------------------------------------------------ keys
@dataclass(frozen=True)
class SealKey:
    """What the server keeps: enough to make backups and to recognise its own, but not to read them."""
    public: bytes                         # ML-KEM-768 public key (1184 bytes) followed by the X25519 one (32)
    signer: bytes                         # the Ed25519 private key. A secret

    @property
    def verifier(self) -> bytes:
        """The public half of the signing key."""
        return Ed25519PrivateKey.from_private_bytes(self.signer).public_key().public_bytes(*_RAW)

    @property
    def key_id(self) -> str:
        """A short name for the key, to see which recovery key a file needs."""
        return key_id(self.public, self.verifier)


def key_id(public: bytes, verifier: bytes) -> str:
    """The name of a key pair: the start of the SHA-256 of both public keys."""
    return hashlib.sha256(public + verifier).hexdigest()[:16].upper()


def _check(secret: bytes) -> bytes:
    """Three bytes that catch a mistyped recovery key."""
    return hashlib.sha256(b"SISAL recovery key\x00" + secret).digest()[:3]


def new_recovery_key() -> str:
    """A new random recovery key, as text: 14 groups of four characters."""
    return format_recovery_key(os.urandom(32))


def format_recovery_key(secret: bytes) -> str:
    """32 bytes and the check as 56 characters in groups of four."""
    n = int.from_bytes(secret + _check(secret), "big")
    text = "".join(ALPHABET[n >> (5 * i) & 31] for i in reversed(range(56)))
    return "-".join(text[i:i + 4] for i in range(0, 56, 4))


def read_recovery_key(text: str) -> bytes:
    """The 32 bytes behind the text. Case, spaces and dashes do not matter, and O, I and L are read as 0 and 1.
    Raises BackupError when it is mistyped."""
    t = "".join(ch for ch in text.upper() if ch.isalnum()).translate(str.maketrans("OIL", "011"))
    if len(t) != 56 or any(ch not in ALPHABET for ch in t):
        raise BackupError("A recovery key has 14 groups of four characters")
    n = 0
    for ch in t:
        n = n << 5 | ALPHABET.index(ch)
    raw = n.to_bytes(35, "big")
    if _check(raw[:32]) != raw[32:]:
        raise BackupError("The recovery key is mistyped")
    return raw[:32]


def _derive(secret: bytes, what: str, length: int) -> bytes:
    """One of the keys that come from the recovery key."""
    return HKDF(hashes.SHA256(), length, None, b"SISAL backup " + what.encode()).derive(secret)


def _opener(secret: bytes) -> tuple[hpke.MLKEM768X25519PrivateKey, bytes]:
    """The private key that opens backups, and its public half."""
    kem = mlkem.MLKEM768PrivateKey.from_seed_bytes(_derive(secret, "ML-KEM-768", 64))
    ec = x25519.X25519PrivateKey.from_private_bytes(_derive(secret, "X25519", 32))
    return hpke.MLKEM768X25519PrivateKey(kem, ec), kem.public_key().public_bytes_raw() + ec.public_key().public_bytes_raw()


def seal_key(recovery_key: str) -> SealKey:
    """What the server may keep of a recovery key."""
    secret = read_recovery_key(recovery_key)
    return SealKey(_opener(secret)[1], _derive(secret, "Ed25519", 32))


def _sealer(public: bytes) -> hpke.MLKEM768X25519PublicKey:
    """The public key that seals the key of a file."""
    return hpke.MLKEM768X25519PublicKey(mlkem.MLKEM768PublicKey.from_public_bytes(public[:1184]),
                                        x25519.X25519PublicKey.from_public_bytes(public[1184:]))


# ------------------------------------------------------------------ writing
def _nonce(number: int, last: bool) -> bytes:
    """12 bytes: the number of the piece, and 1 for the last one. Safe, since every file has a key of its own."""
    return number.to_bytes(11, "big") + bytes([last])


class Writer:
    """Write content to it like a file, and then finish(). Nothing is kept in memory but one piece at a time."""

    def __init__(self, out: BinaryIO, key: SealKey, header: dict):
        """header: what anyone may read. The format, the key's name and the sealed file key are added here."""
        file_key = os.urandom(32)
        self._out, self._key, self._gcm = out, key, AESGCM(file_key)
        self._sha, self._zip, self._left, self._number = hashlib.sha512(), zlib.compressobj(6), bytearray(), 0
        head = json.dumps({**header, "format": FORMAT, "key_id": key.key_id, "sealed": b64(SUITE.encrypt(file_key, _sealer(key.public), CONTEXT))},
                          ensure_ascii=False).encode()
        if len(head) > MAX_HEADER:
            raise BackupError("The header is too large")
        self._aad = hashlib.sha512(head).digest()
        self._put(MAGIC + struct.pack(">I", len(head)) + head)

    def _put(self, data: bytes) -> None:
        """Write, and count it in what is signed."""
        self._sha.update(data)
        self._out.write(data)

    def _piece(self, data: bytes, last: bool) -> None:
        """Encrypt one piece and write it after its length."""
        ct = self._gcm.encrypt(_nonce(self._number, last), data, self._aad)
        self._put(struct.pack(">I", len(ct)) + ct)
        self._number += 1

    def write(self, data: bytes) -> int:
        """Add content."""
        self._left += self._zip.compress(data)
        while len(self._left) > PIECE:            # > and not >=, so that something is always left for the last piece
            self._piece(bytes(self._left[:PIECE]), False)
            del self._left[:PIECE]
        return len(data)

    def finish(self) -> None:
        """Write the last pieces and the signature."""
        self._left += self._zip.flush()
        while len(self._left) > PIECE:
            self._piece(bytes(self._left[:PIECE]), False)
            del self._left[:PIECE]
        self._piece(bytes(self._left), True)
        self._out.write(Ed25519PrivateKey.from_private_bytes(self._key.signer).sign(CONTEXT + self._sha.digest()))


# ------------------------------------------------------------------ reading
def read_header(f: BinaryIO) -> dict:
    """The open part of a file. It is not checked: call verify() before you trust it. Raises BackupError."""
    f.seek(0)
    if f.read(8) != MAGIC:
        raise BackupError("This is not a SISAL backup")
    try:
        size = struct.unpack(">I", f.read(4))[0]
        head = json.loads(f.read(size)) if size <= MAX_HEADER else None
        fmt = head["format"]
        if not all(isinstance(head[k], str) for k in ("key_id", "sealed", "id")):
            raise ValueError
    except (struct.error, ValueError, KeyError, TypeError):
        raise BackupError("The backup is damaged") from None
    if fmt != FORMAT:
        raise BackupError("The backup was made by a newer version of SISAL")
    return head


def verify(f: BinaryIO, verifier: bytes) -> bytes:
    """Check the signature over the whole file. Returns the hash of what was signed, for contents(). Raises BackupError.
    It needs no recovery key, so the server can check its own backups every time."""
    f.seek(0, os.SEEK_END)
    left, sha = f.tell() - SIGNATURE, hashlib.sha512()
    f.seek(0)
    while left > 0:
        data = f.read(min(left, PIECE))
        if not data:
            break
        sha.update(data)
        left -= len(data)
    try:
        Ed25519PublicKey.from_public_bytes(verifier).verify(f.read(SIGNATURE), CONTEXT + sha.digest())
    except InvalidSignature:
        raise BackupError("The backup is damaged, or was not made with this key") from None
    return sha.digest()


def contents(f: BinaryIO, recovery_key: str) -> Iterator[bytes]:
    """Check the whole file, and then give its content in pieces. Raises BackupError.

    The file is read twice, so somebody who can write in the folder could change it in between. The hash is therefore compared
    once more, and the error comes before the last of the content. Use nothing of it until this has ended without one."""
    secret = read_recovery_key(recovery_key)
    head, key = read_header(f), seal_key(recovery_key)
    if head["key_id"] != key.key_id:
        raise BackupError(f"This backup needs another recovery key: {head['key_id']}. You gave {key.key_id}")
    signed = verify(f, key.verifier)
    f.seek(8)
    prefix = f.read(4)
    raw = f.read(struct.unpack(">I", prefix)[0])
    sha, aad = hashlib.sha512(MAGIC + prefix + raw), hashlib.sha512(raw).digest()
    try:
        gcm = AESGCM(SUITE.decrypt(unb64(json.loads(raw)["sealed"]), _opener(secret)[0], CONTEXT))
        unzip, number, last = zlib.decompressobj(), 0, False
        size = f.seek(0, os.SEEK_END) - SIGNATURE
        f.seek(12 + len(raw))
        while not last:
            prefix = f.read(4)
            n = struct.unpack(">I", prefix)[0]
            if n > PIECE + 16:
                raise BackupError("The backup is damaged")
            ct = f.read(n)
            sha.update(prefix + ct)
            last = f.tell() >= size
            data = unzip.decompress(gcm.decrypt(_nonce(number, last), ct, aad))
            if last:
                data += unzip.flush()
                if sha.digest() != signed or not unzip.eof:
                    raise BackupError("The backup was changed while it was read")
            number += 1
            if data:
                yield data
    except (InvalidTag, struct.error, zlib.error, KeyError, ValueError) as e:
        raise e if isinstance(e, BackupError) else BackupError("The backup is damaged") from None
