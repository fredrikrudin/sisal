"""Field encryption, byte-compatible with DataKey in sisal_keys.py.

Ciphertext = 12-byte nonce + AES-256-GCM output. The associated data names the exact
place, 'table.column:<row UUID>', so a value copied to another row or column fails to decrypt.
"""
from __future__ import annotations

import hashlib
import hmac
import os

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

OAEP = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)


class DataKey:
    """Encrypts fields and makes blind indexes with one 256-bit secret. Keep it in memory only."""
    def __init__(self, secret: bytes):
        """Derive two separate keys from the secret: one for encryption and one for the blind index."""
        if len(secret) != 32:
            raise ValueError("A data key is 32 bytes")
        sub = lambda label: hmac.new(secret, label, hashlib.sha256).digest()
        self._enc, self._idx = AESGCM(sub(b"SISAL field encryption")), sub(b"SISAL blind index")

    def encrypt(self, value: str | bytes, where: str) -> bytes:
        """Encrypt a value for one exact place, for example 'person.name_enc:<row UUID>'."""
        data = value.encode() if isinstance(value, str) else value
        nonce = os.urandom(12)
        return nonce + self._enc.encrypt(nonce, data, where.encode())

    def decrypt(self, blob: bytes, where: str) -> bytes:
        """Raises InvalidTag if the value was changed, or belongs to another place than `where`."""
        return self._enc.decrypt(blob[:12], blob[12:], where.encode())

    def decrypt_str(self, blob: bytes, where: str) -> str:
        """As decrypt(), for text."""
        return self.decrypt(blob, where).decode()

    def blind_index(self, value: str, field: str) -> bytes:
        """A keyed hash for exact search. Normalise the value first (see normalise_pnr), or equal values will not
        match."""
        return hmac.new(self._idx, f"{field}\x00{value}".encode(), hashlib.sha256).digest()


def normalise_pnr(value: str) -> str:
    """Personnummer or samordningsnummer in one form (YYYYMMDDNNNN) before blind indexing, so search is exact.
    Validated in full (check digit, real birth date, century from - or +); raises PersonnummerError (a ValueError)."""
    from .personnummer import parse
    return parse(value).digits


class KeyRing:
    """Data keys by key_id. Production unwraps them with the data-keys private key."""

    def __init__(self, keys: dict[int, DataKey], active: int):
        """keys: all keys by key_id. active: the one used for new values."""
        self._keys, self.active_id = keys, active
        self.demo_secret: bytes | None = None      # only in demo mode, where the key must be in the backup. See for_demo()

    def replace(self, keys: dict[int, DataKey], active: int, demo_secret: bytes) -> None:
        """Use the keys of a backup instead, when the demo starts from one."""
        self._keys, self.active_id, self.demo_secret = keys, active, demo_secret

    def get(self, key_id: int) -> DataKey:
        """The key for a stored key_id. Older values may use an older key than the active one."""
        try:
            return self._keys[key_id]
        except KeyError:
            raise LookupError("Unknown data key") from None

    @property
    def active(self) -> DataKey:
        """The key for encrypting new values."""
        return self._keys[self.active_id]

    @classmethod
    def for_demo(cls) -> "KeyRing":
        """A random key made at start. It is lost when the server stops, like all demo data, unless there is a backup."""
        ring, secret = cls({}, 1), os.urandom(32)
        ring.replace({1: DataKey(secret)}, 1, secret)
        return ring

    @classmethod
    def unwrap(cls, base: str, wrapped: dict[int, bytes], active: int, passphrase: bytes) -> "KeyRing":
        """Open the wrapped keys from crypto_key with the private key at <base>.key."""
        with open(base + ".key", "rb") as f:
            private = serialization.load_pem_private_key(f.read(), passphrase)
        return cls({kid: DataKey(private.decrypt(w, OAEP)) for kid, w in wrapped.items()}, active)
