"""The emergency admin account ("break the glass"): for when no ordinary admin can sign in.

EmergencyRules is mixed into DemoRepo. The endpoints are in views/emergency.py and the sign-in is in auth.py.

- The account signs in with **both** security keys of a pair, one after the other. Each key is unlocked with its own PIN. One key
  alone opens nothing, so the two keys of a pair are kept in different places, by different people. There is no password and no code.
- One lost key makes its pair useless. A second pair is the spare, and the installation check asks for it.
- A pair counts once a second admin has confirmed it, the first one too. Otherwise a hijacked admin account could make itself a way
  back in. Taking a pair away, or closing the account, counts at once.
- The account belongs to a responsible person, who neither registers nor confirms its keys, and who cannot review its use.
- Every use needs a reason, lasts at most an hour and must be reviewed. The account cannot change its own keys.
- It has no end date: an emergency account that had ended by itself would be found out on the day it is needed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

MAX_PAIRS = 4
WAIT = timedelta(days=7)                  # how long a new pair waits for the second admin
TEST_DAYS = 90                            # a key that nobody has used or tested for this long gets a warning
now = lambda: datetime.now(timezone.utc)


class EmergencyRules:
    """The rules for the emergency account. self is the DemoRepo."""

    def init_emergency(self) -> None:
        """later: who chose "not now" at the first set-up, and when. pairs: what is known about each pair. A confirmed pair has its
        keys in Account.passkeys. One that waits has them here, so that they cannot sign anyone in."""
        self.emergency: dict = {"later": None, "pairs": [], "made": 0}

    # ---- who and what
    def _emergency_admin(self, admin) -> None:
        """Only a personal admin account of every site with the setup right. Never the emergency account itself."""
        if admin.kind != "admin" or admin.admin_kind != "personal" or not admin.may_setup or self.is_issuer(admin) or not self.everywhere(admin):
            raise PermissionError("Only an admin of every site with the setup right, signed in as themselves, can handle the emergency account")

    def emergency_account(self):
        """The account, or None. pending = its first pair waits for the second admin."""
        return next((a for a in self.accounts.values() if a.admin_kind == "emergency" and a.status != "closed"), None)

    def emergency_due(self, acc) -> bool:
        """Should this admin be asked at sign-in whether to set the account up? Until somebody has answered."""
        try:
            self._emergency_admin(acc)
        except PermissionError:
            return False
        return self.emergency["later"] is None and self.emergency_account() is None

    def emergency_pairs(self) -> list[dict]:
        """The pairs that are in use or wait. One that has waited too long, or whose maker is no longer such an admin, goes away."""
        for p in [p for p in self.emergency["pairs"] if p["status"] == "waiting"]:
            maker = self.account_by_username(p["by"])
            if p["at"] + WAIT < now() or not (maker and maker.in_use and maker.may_setup and self.everywhere(maker) and not self.people[maker.person_id].blocked):
                self._drop_waiting(p)
                self.log("system", "emergency key pair dropped", f"pair {p['number']}, nobody confirmed it", category="admin")
        return self.emergency["pairs"]

    def emergency_keys(self, p: dict) -> list:
        """The two passkeys of a pair, wherever they are."""
        a = self.emergency_account()
        return p["waiting_keys"] or [k for k in (a.passkeys if a else []) if k.credential_id in p["keys"]]

    def emergency_partner(self, acc, credential_id: bytes) -> bytes | None:
        """The other key of the same pair, which must also be proven. None if the pair is not in use."""
        p = next((p for p in self.emergency["pairs"] if p["status"] == "active" and credential_id in p["keys"]), None)
        have = {k.credential_id for k in acc.passkeys}
        return next((k for k in p["keys"] if k != credential_id and k in have), None) if p else None

    def _pair(self, pair_id: int) -> dict:
        """A pair by its id. Raises LookupError."""
        p = next((p for p in self.emergency_pairs() if p["id"] == pair_id), None)
        if not p:
            raise LookupError("No such key pair")
        return p

    # ---- setting it up
    def emergency_later(self, admin) -> None:
        """"Not now" at the first set-up. Nobody is asked again, but the installation check goes on warning."""
        self._emergency_admin(admin)
        self.emergency["later"] = {"by": admin.username, "at": now()}
        self.log(admin.username, "emergency account not set up", "chosen at set-up", category="admin")

    def check_new_pair(self, admin, person_id: int | None) -> None:
        """May this admin register a pair now? Asked before the first key is touched, and again when the pair is saved."""
        self._emergency_admin(admin)
        a = self.emergency_account()
        if len(self.emergency_pairs()) >= MAX_PAIRS:
            raise ValueError(f"There can be at most {MAX_PAIRS} pairs. Remove one first")
        if a:
            if a.person_id == admin.person_id:
                raise PermissionError("The responsible person cannot register keys")
            return
        p = self.people.get(person_id)
        if not p:
            raise ValueError("Choose the responsible person")
        if p.id == admin.person_id:
            raise PermissionError("Somebody other than you must be responsible for the account")
        if p.kind != "employee" or p.blocked:
            raise PermissionError("The responsible person must be an employee who is not blocked")

    def add_emergency_pair(self, admin, person_id: int | None, ref: str, keys: list) -> dict:
        """Save two registered keys. They sign nobody in until a second admin has confirmed them. The first pair also makes the
        account, with ref, which the keys already hold as their user handle."""
        from .repo import Account
        with self._lock:
            self.check_new_pair(admin, person_id)
            if len({k.credential_id for k in keys}) != 2:
                raise ValueError("A pair is two different keys")
            if self._same_place(keys[0].place, keys[1].place):
                raise ValueError("Keep the two keys in different places")
            if any(self.account_by_credential(k.credential_id) or self._waits(k.credential_id) for k in keys):
                raise ValueError("One of the keys is already registered")
            a = self.emergency_account()
            if a and a.ref != ref:
                raise ValueError("Start again: the account has changed")
            if not a:
                n = 1 + sum(x.admin_kind == "emergency" for x in self.accounts.values())
                a = Account(self.next_id(), "adm-emergency" + (f"-{n}" if n > 1 else ""), "admin", person_id, self.next_id(), admin_kind="emergency",
                            may_setup=True, status="pending", ref=ref)
                self.accounts[a.id] = a
            self.emergency["made"] += 1
            p = {"id": self.next_id(), "number": self.emergency["made"], "keys": [k.credential_id for k in keys], "waiting_keys": keys, "status": "waiting",
                 "by": admin.username, "person_id": admin.person_id, "at": now(), "confirmed_by": None}
            self.emergency["pairs"].append(p)
        self.log(admin.username, "emergency key pair registered", f"{a.username}, pair {p['number']}, waits for a second admin", category="admin")
        return p

    @staticmethod
    def _same_place(a: str, b: str) -> bool:
        """The same words, whatever the case and spaces."""
        return a.lower().split() == b.lower().split()

    def _waits(self, credential_id: bytes) -> bool:
        """Is the key in a pair that is not confirmed yet?"""
        return any(k.credential_id == credential_id for p in self.emergency["pairs"] for k in p["waiting_keys"])

    def confirm_emergency_pair(self, admin, pair_id: int) -> None:
        """The second admin confirms, and the pair can sign in from now on."""
        with self._lock:
            self._emergency_admin(admin)
            p, a = self._pair(pair_id), self.emergency_account()
            if p["status"] != "waiting":
                raise LookupError("Nothing to confirm")
            if admin.person_id in (p["person_id"], a.person_id):
                raise PermissionError("Neither the one who registered the keys nor the responsible person can confirm them")
            a.passkeys, p["waiting_keys"] = a.passkeys + p["waiting_keys"], []
            p["status"], p["confirmed_by"], a.status = "active", admin.username, "active"
        self.factor_event(a, f"key pair {p['number']} confirmed, registered by {p['by']}", admin.username)

    def _drop_waiting(self, p: dict) -> None:
        """Forget a pair that nobody confirmed. If it was the first, the account goes too."""
        self.emergency["pairs"].remove(p)
        a = self.emergency_account()
        if a and a.status == "pending" and not self.emergency["pairs"]:
            del self.accounts[a.id]

    def remove_emergency_pair(self, admin, pair_id: int) -> None:
        """Take a pair away, for example when one of its keys is lost. Counts at once. The view signs the account out."""
        with self._lock:
            self._emergency_admin(admin)
            p, a = self._pair(pair_id), self.emergency_account()
            if p["status"] == "waiting":
                self._drop_waiting(p)
                self.log(admin.username, "emergency key pair dropped", f"pair {p['number']}", category="admin")
                return
            if sum(x["status"] == "active" for x in self.emergency["pairs"]) == 1:
                raise ValueError("It is the only pair in use. Register another pair first, or close the account")
            a.passkeys = [k for k in a.passkeys if k.credential_id not in p["keys"]]
            self.emergency["pairs"].remove(p)
        self.factor_event(a, f"key pair {p['number']} removed", admin.username)

    def close_emergency(self, admin):
        """Close the account and forget its keys. Returns it, so that the view can sign it out. A new one can be made afterwards."""
        with self._lock:
            self._emergency_admin(admin)
            a = self.emergency_account()
            if not a:
                raise LookupError("There is no emergency account")
            waiting = a.status == "pending"
            self.emergency["pairs"] = []
            if waiting:
                del self.accounts[a.id]
            else:
                a.status, a.passkeys = "closed", []
            self.emergency["later"] = {"by": admin.username, "at": now()}
        self.log(admin.username, "emergency account closed", a.username, category="admin")
        return a

    def set_emergency_person(self, admin, person_id: int) -> None:
        """Give the account another responsible person, for example when the first one has left. While that person is blocked, the
        account cannot be used."""
        with self._lock:
            self._emergency_admin(admin)
            a, p = self.emergency_account(), self.people.get(person_id)
            if not a or not p:
                raise LookupError("No such account or person")
            if admin.person_id in (a.person_id, person_id):
                raise PermissionError("Somebody other than the responsible person must do this")
            if p.kind != "employee" or p.blocked:
                raise PermissionError("The responsible person must be an employee who is not blocked")
            if any(x["person_id"] == person_id for x in self.emergency["pairs"]):
                raise PermissionError("The person has registered keys for the account")
            a.person_id = person_id
        self.log(admin.username, "emergency account, new responsible person", f"{a.username}, person {person_id}", category="admin")

    # ---- using it
    def emergency_used(self, acc, reason: str) -> None:
        """Both keys were right. The use stays on the overview of every such admin until somebody has reviewed it."""
        self.emergency_sessions.append({"id": self.next_id(), "account": acc.username, "at": now(), "reason": reason, "reviewed_by": None})

    def emergency_alone(self, acc) -> bool:
        """Is this the emergency account, with no other admin of every site with the setup right whose right still counts? Then nobody
        could confirm a new admin, and the right that it gives counts at once."""
        return acc.admin_kind == "emergency" and not any(
            a.kind == "admin" and a.admin_kind == "personal" and a.may_setup and a.admin_role == "admin" and self.everywhere(a) and a.in_use
            and not self.people[a.person_id].blocked for a in self.accounts.values())

    def emergency_status(self) -> tuple[str, str, str]:
        """For the installation check: pass, warn or fail, what is the matter, and what to do."""
        a, pairs, where = self.emergency_account(), self.emergency_pairs(), "See Settings > Emergency account"
        a = self.emergency_account()              # reading the pairs may have removed an account that nobody confirmed
        if not a:
            return "warn", "None. If no admin can sign in, nobody can help them", "Set it up under Settings > Emergency account"
        if a.status == "pending":
            return "warn", "Its first key pair waits for a second admin", where
        if self.people[a.person_id].blocked:
            return "fail", "It cannot be used: the responsible person is blocked", "Choose another person under Settings > Emergency account"
        active = [p for p in pairs if p["status"] == "active"]
        if len(active) < 2:
            return "warn", "Only one key pair. If one of its keys is lost, the account cannot be used", "Register a second pair under Settings > Emergency account"
        late = [f"pair {p['number']}" for p in active if any(self.emergency_key_late(k) for k in self.emergency_keys(p))]
        if late:
            return "warn", f"Not tested for {TEST_DAYS} days: {', '.join(late)}", where
        return "pass", f"{len(active)} key pairs, tested within {TEST_DAYS} days", ""

    @staticmethod
    def emergency_key_late(k) -> bool:
        """Has nobody used or tested the key for too long?"""
        return (k.last_used or k.created_at) < now() - timedelta(days=TEST_DAYS)
