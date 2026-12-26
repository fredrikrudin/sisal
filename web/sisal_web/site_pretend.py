"""Demo only: a site server that exists only in memory, so that the wizard can be tried without a computer at the site.

It uses the same signed messages as tools/sisal_site.py and passes through the same rules in site_link.py. The database and the door
answers are made up. The real program with a real PostgreSQL works with the demo too: see web/README.md."""
from __future__ import annotations

import base64
import hashlib
import json

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .site_link import LinkRefused, digest, lines, seal, server_number

MARK = {"pass": "OK  ", "warn": "NOTE", "fail": "FAIL"}


class PretendSite:
    """One pretend server. Calls the repo directly instead of over the network."""

    def __init__(self, repo, node: str):
        """A new server with a key of its own and an empty database."""
        self.repo, self.node, self.key = repo, node, ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.version, self.term, self.rows = 0, 0, []
        self.online, self.stops = True, []         # the network cable, and what the guard there has stopped (local_stops())

    def _send(self, what: str, fn, message: dict, *more):
        """Sign a message and give it to one of the site_ methods of the repo."""
        m = seal(self.key, what, {**message, "node": self.node})
        return fn(m["message"], m["signature"], *more)

    def _save(self, signed: dict) -> dict:
        """What apply_package() does in a real site database."""
        p = json.loads(base64.b64decode(signed["package"]))
        if p["full"]:
            self.rows = lines(p["changes"])
        self.version, self.term = p["version"], p["term"]
        return p

    def _report(self) -> dict:
        """What site_report() gives."""
        return {"version": self.version, "term": self.term, "rights": sum(x[0] == "R" for x in self.rows), "cards": sum(x[0] == "C" for x in self.rows), "digest": digest(self.rows),
                "seq": 2, "hash": hashlib.sha256(self.public).hexdigest(), "broken": None}

    def attach(self, code: str) -> str:
        """As the command `attach`. Returns what it writes on the screen."""
        a, answer = self._send("hello", self.repo.site_hello, {"code": code}, self.public, "127.0.0.1", False)
        p = self._save(answer["package"])
        r = self._send("report", self.repo.site_facts, {**self._report(), "site": p["site"], "postgres": 180001, "forged": "refused", "doors": ["not_genuine", "card_not_valid"], "key_mode": "600"})
        return "\n".join([f"{a['site']}, server {self.node}", "", *(f"  {MARK[c['status']]}  {c['title']}: {c['detail']}" for c in r["checks"]), "", f"  The number of this server:   {server_number(self.public)}", "",
                          "Read it to the admin who gave you the code, face to face or on the phone.", "Another admin then approves. Waiting."])

    def sync(self) -> None:
        """One round of the service. Does nothing until the server is approved."""
        if not any(s["node"] == self.node and s.get("public_key") == self.public for s in self.repo.sites):
            return
        self._save(self._send("package", self.repo.site_package, {"since": self.version, "term": self.term}))
        self._send("synced", self.repo.site_synced, {**self._report(), "stops": self.stops})


def sync_all(sites: dict[int, PretendSite]) -> None:
    """One round for every pretend server."""
    for p in list(sites.values()):
        try:
            if p.online:
                p.sync()
        except (LinkRefused, ValueError):
            pass                                   # stopped in the meantime, or a restore came between


def start_demo(repo, sites: dict) -> None:
    """Give the sites of the sample data a pretend server each. The one at Site South lost contact three hours ago, so that the demo
    shows what happens then: stop a card that opens a door there."""
    for s in [s for s in repo.sites if s["node"] and not s.get("public_key")]:
        p = sites[f"demo-{s['node']}"] = PretendSite(repo, s["node"])
        lost = s["last_sync"] if s["status"] == "late" else None
        s.update(public_key=p.public, version=0, sent=None, confirmed=None, held=[], seal=None, last_seen=None, last_sync=None)
        p.sync()
        if lost:
            p.online = False
            s.update(last_seen=lost, last_sync=lost)
            s["contact"]["packaged_at"] = lost
