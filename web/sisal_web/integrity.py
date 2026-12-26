"""Is this the program that was released? Compares the pages and the code with a signed list of checksums.

A release is made and signed with tools/sisal_release.py. The list (release.json) has the SHA-256 of every file, and is signed
with a key that never comes near the server. main.py checks at the start and every hour, and pages can ask for a check.
docs/RELEASES.md explains the whole chain, and what it cannot see.

This is an alarm, not a lock: someone who controls the whole server can change this file too. The lock is outside the
container: sisal_release.py starts only an image that is signed, and its file system is read-only.

    python -m sisal_web.integrity      prints the checksums of this installation, as JSON
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

log = logging.getLogger("sisal")

CODE = Path(__file__).resolve().parent
KIND = "sisal-release"               # part of what is signed, so that a signature on something else never passes as a release
STATUSES = ("ok", "changed", "old", "no_release", "bad_signature", "not_set_up")
SHOWN = 20                           # file names kept for each problem; the count is always complete


class ReleaseError(Exception):
    """The list, its signature or the key cannot be trusted."""


# ------------------------------------------------------------- the checksums
def folders() -> dict[str, Path]:
    """What is checked: the code, and the pages when this installation has them. nginx may have its own copy of the pages,
    which cannot be seen from here."""
    pages = Path(os.environ.get("SISAL_SERVE_STATIC") or CODE.parent / "frontend" / "dist")
    return {"code": CODE} | ({"pages": pages} if pages.is_dir() else {})


def _sum(p: Path) -> str:
    """The SHA-256 of a file. A link or a file that cannot be read gets a word instead, which never matches a checksum."""
    if p.is_symlink():
        return "link"
    try:
        with p.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return "unreadable"


def checksums(where: dict[str, Path] | None = None) -> dict[str, str]:
    """Every file with its checksum, for example {"pages/index.html": "9f86…"}. Files that do not belong are here too."""
    return {f"{name}/{p.relative_to(root).as_posix()}": _sum(p)
            for name, root in (where or folders()).items() for p in sorted(root.rglob("*")) if p.is_symlink() or not p.is_dir()}


# --------------------------------------------------------------- the release
def open_release(body: bytes, signature: bytes, key: Ed25519PublicKey) -> dict:
    """The content of a signed list. Raises ReleaseError unless the signature is right. Nothing is read before that."""
    try:
        key.verify(signature, body)
    except InvalidSignature:
        raise ReleaseError("The signature is wrong") from None
    r = json.loads(body)
    if r.get("kind") != KIND or not isinstance(r.get("files"), dict) or not r["files"]:
        raise ReleaseError("Signed, but not a list for a release")
    return r


def load_key(path: str) -> Ed25519PublicKey:
    """The public key that releases are signed with."""
    try:
        key = load_pem_public_key(Path(path).read_bytes())
    except (OSError, ValueError) as e:
        raise ReleaseError(f"The release key cannot be read: {type(e).__name__}") from None
    if not isinstance(key, Ed25519PublicKey):
        raise ReleaseError("The release key must be Ed25519")
    return key


def read_folder(path: str) -> list[tuple[bytes, bytes]]:
    """Every *.json in a folder with its signature (*.json.sig), oldest first. A list without a signature gets an empty one,
    which is then refused. Until PgRepo exists this fills the repo, as add_release() in db/release_integrity.sql does."""
    out = []
    for p in Path(path).glob("*.json"):
        sig = p.with_name(p.name + ".sig")
        out.append((p.read_bytes(), sig.read_bytes() if sig.is_file() else b""))

    def created(item):
        """Used only for the order. The signature is checked later, so whatever cannot be read comes last and is found then."""
        try:
            return str(json.loads(item[0])["created"])
        except (ValueError, KeyError, TypeError):
            return "~"
    return sorted(out, key=created)


# ----------------------------------------------------------------- the check
class Guard:
    """Compares the files with the newest release in the repo, and saves how it went."""

    def __init__(self, repo, key_file: str | None, where: dict[str, Path] | None = None):
        """Without a key file nothing can be checked, and the status is not_set_up. where is for tests."""
        self.repo, self.key_file, self.where = repo, key_file, where
        self.last: dict | None = None
        self._lock = threading.Lock()

    @property
    def alarm(self) -> bool:
        """Does the latest check say that something is wrong?"""
        return bool(self.last) and self.last["status"] not in ("ok", "not_set_up")

    def check(self, always_save: bool = False) -> dict:
        """Check now. The result is saved, and an alarm logged, when it differs from the one before. The hourly job saves
        every time, so an alarm is repeated until it is solved."""
        with self._lock:
            before, self.last = self.last, {**self._look(), "at": datetime.now(timezone.utc).isoformat()}
            if self.last["status"] != "not_set_up" and (always_save or not before or before["status"] != self.last["status"]):
                self.repo.save_release_check(self.last)
            return self.last

    def _look(self) -> dict:
        """The comparison itself."""
        r = {"status": "not_set_up", "version": None, "files": 0, "problem": "", "count": 0, "changed": [], "missing": [], "added": []}
        if not self.key_file:
            return r
        if not self.repo.releases:
            return r | {"status": "no_release", "problem": "No signed release is registered"}
        try:
            key = load_key(self.key_file)
            newest = open_release(*self.repo.releases[-1], key)
        except (ReleaseError, ValueError) as e:
            return r | {"status": "bad_signature", "problem": str(e)}
        found, want = checksums(self.where), newest["files"]
        r |= {"version": str(newest.get("version")), "files": len(found)}
        if found == want:
            return r | {"status": "ok"}
        for body, sig in self.repo.releases[:-1]:
            try:
                old = open_release(body, sig, key)
            except (ReleaseError, ValueError):
                continue
            if old["files"] == found:
                return r | {"status": "old", "problem": f"Release {old.get('version')} is running, but {r['version']} is the newest"}
        changed = sorted(f for f in want if f in found and found[f] != want[f])
        missing, added = sorted(set(want) - set(found)), sorted(set(found) - set(want))
        n = {"changed": len(changed), "missing": len(missing), "added": len(added)}
        return r | {"status": "changed", "problem": ", ".join(f"{v} {k}" for k, v in n.items() if v), "count": sum(n.values()),
                    "changed": changed[:SHOWN], "missing": missing[:SHOWN], "added": added[:SHOWN]}


if __name__ == "__main__":
    print(json.dumps(checksums(), indent=1, sort_keys=True))
