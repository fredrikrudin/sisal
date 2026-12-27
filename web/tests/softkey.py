"""A software passkey for tests: makes the same bytes a real authenticator would."""
import base64
import hashlib
import json
import os
import struct

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

b64u = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
unb64u = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class SoftKey:
    """One passkey. uv=False makes one that never verifies the user, which SISAL must refuse. synced=True makes one that
    is copied between devices."""
    def __init__(self, uv: bool = True, synced: bool = False):
        """A new key pair with a random credential ID."""
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(32)
        self.counter = 0
        self.uv = uv
        self.synced = synced

    def _flags(self, attested: bool) -> int:
        """Authenticator flags: user present, user verified, and attested data included."""
        return 0x01 | (0x04 if self.uv else 0) | (0x40 if attested else 0) | (0x18 if self.synced else 0)

    def _cose(self) -> bytes:
        """The public key in COSE form (ES256)."""
        n = self.key.public_key().public_numbers()
        return cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})

    def create(self, options_json: str, origin: str) -> dict:
        """Answer to a registration, as navigator.credentials.create() gives it."""
        o = json.loads(options_json)
        cdj = json.dumps({"type": "webauthn.create", "challenge": o["challenge"], "origin": origin,
                          "crossOrigin": False}).encode()
        auth = (hashlib.sha256(o["rp"]["id"].encode()).digest() + bytes([self._flags(True)]) + struct.pack(">I", 0)
                + bytes(16) + struct.pack(">H", len(self.cred_id)) + self.cred_id + self._cose())
        att = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth})
        return {"id": b64u(self.cred_id), "rawId": b64u(self.cred_id), "type": "public-key",
                "response": {"clientDataJSON": b64u(cdj), "attestationObject": b64u(att)}}

    def get(self, options_json: str, origin: str, rp_id: str | None = None) -> dict:
        """Answer to a sign-in, as navigator.credentials.get() gives it. rp_id can be set to imitate a false site.
        """
        o = json.loads(options_json)
        self.counter += 1
        cdj = json.dumps({"type": "webauthn.get", "challenge": o["challenge"], "origin": origin,
                          "crossOrigin": False}).encode()
        auth = hashlib.sha256((rp_id or o["rpId"]).encode()).digest() + bytes([self._flags(False)]) + struct.pack(">I", self.counter)
        sig = self.key.sign(auth + hashlib.sha256(cdj).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64u(self.cred_id), "rawId": b64u(self.cred_id), "type": "public-key",
                "response": {"clientDataJSON": b64u(cdj), "authenticatorData": b64u(auth),
                             "signature": b64u(sig), "userHandle": None}}
