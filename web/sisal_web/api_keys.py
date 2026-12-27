"""API keys: what a key may do and where, and the people outside SISAL who look after keys of their own.

    Key         VerifyClient in repo.py. It has access rights (SCOPES), the sites it works for, and perhaps a last day.
    Invitation  An admin invites somebody by e-mail, and decides the access rights, the sites and how long the key lasts. The
                link works once, for a week. Whoever is invited can change none of it.
    Holder      Who signed up through an invitation: a name, an e-mail address and passkeys. No SISAL account and no person, so
                a holder reaches only the page for their own keys (views/api_keys.py). There they get a new key or stop one.

Only the holder ever sees the key of a holder. An admin can change what it may do, or revoke it, but not get a new one in the
holder's place. A key without a holder is an admin's own, for example for a door system, and there the admin gets the new key.

db/api_keys.sql has the same rules for the database.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

now = lambda: datetime.now(timezone.utc)

# The access rights a key can have, in the order they are shown. The same names are in db/api_keys.sql and frontend/src/shared/api-keys.tsx
SCOPES = {
    "verify": "check cards",
    "reason": "see why a card is not active",
    "permit_clearance": "clear people for driver permit levels",
    "vehicles": "look up vehicles, without names",
    "guests": "read guests and their vehicles, with names and phone numbers",
}
NEEDS = {"reason": "verify"}               # a right that means nothing without another one
INVITE_DAYS = 7                            # how long an invitation can be used
RESET_HOURS = 24                           # how long a link to a new passkey can be used
MAX_DAYS = 730                             # the longest life of an invited key
OVERLAP_HOURS = (0, 24, 168)               # how long the old key may work beside a new one
KEEP_INVITES_DAYS = 30                     # ended invitations are deleted after this
KEEP_HOLDER_DAYS = 90                      # a holder without a working key is deleted after this
LINK_PATH = "/api-keys/sign-up"


@dataclass
class KeyHolder:
    """Somebody outside SISAL who looks after API keys. The name and address are encrypted; read them with holder_name() and
    holder_email()."""
    id: int
    ref: str
    name_enc: bytes
    email_enc: bytes
    email_bidx: bytes
    company: str
    invited_by: str
    passkeys: list = field(default_factory=list)           # repo.Passkey
    created_at: datetime = field(default_factory=now)
    idle_since: datetime | None = None                     # when the last working key ended, see delete_old_key_holders()


@dataclass
class KeyInvite:
    """An invitation, or for an existing holder a link to register a new passkey (kind 'passkey'). Only the hash of the secret in
    the link is kept."""
    id: int
    ref: str
    kind: str                                              # 'key' | 'passkey'
    link_hash: bytes
    name_enc: bytes
    email_enc: bytes
    email_bidx: bytes
    company: str
    system: str                                            # the name of the key
    scopes: list[str]
    sites: list[str] | None
    days: int                                              # how long the key lasts, from the sign-up
    invited_by: str
    expires_at: datetime
    holder_id: int | None = None                           # kind 'passkey'
    created_at: datetime = field(default_factory=now)
    ended_at: datetime | None = None
    outcome: str | None = None                             # 'used' | 'withdrawn'. None = waiting, or the time is up
    mail: str | None = None                                # how the mail went, see mailer.send_key_invite()


def _h(secret: str) -> bytes:
    """The hash that a link is found by."""
    return hashlib.sha256(b"sisal-key-invite:" + secret.encode()).digest()


class ApiKeyRules:
    """Mixed into DemoRepo, whose data it uses."""

    def init_api_keys(self) -> None:
        """Called by DemoRepo.__init__()."""
        self.key_holders: list[KeyHolder] = []
        self.key_invites: list[KeyInvite] = []

    # ---- what a key may do
    def check_key_rights(self, admin, scopes: list[str], sites: list[str] | None) -> tuple[list[str], list[str] | None]:
        """The access rights and sites in a fixed order. An admin of some sites gives them to those sites only."""
        if not scopes or any(s not in SCOPES for s in scopes):
            raise ValueError("Choose at least one access right")
        if any(n in scopes and need not in scopes for n, need in NEEDS.items()):
            raise ValueError("To see why a card is not active, the key must also check cards")
        if not self.covers(admin, sites) or (sites is not None and (not sites or any(s not in self.site_names() for s in sites))):
            raise ValueError("Choose among your own sites")
        return [s for s in SCOPES if s in scopes], None if sites is None else [s for s in self.site_names() if s in sites]

    @staticmethod
    def _key_days(valid_to: date | None) -> date | None:
        """A last day that has not passed."""
        from .repo import today
        if valid_to is not None and not today() <= valid_to <= today() + timedelta(days=MAX_DAYS):
            raise ValueError(f"The last day must be from today and at most {MAX_DAYS} days ahead")
        return valid_to

    @staticmethod
    def _system_name(text: str) -> str:
        """The name of a key. It is in the security log and in mails."""
        from .repo import clean_mail_text
        t = clean_mail_text(text, "The name of the system")
        if not 3 <= len(t) <= 60:
            raise ValueError("The name of the system has 3 to 60 characters")
        return t

    def keys_for(self, acc) -> list:
        """The keys that work only at the admin's sites, the newest first."""
        return sorted((v for v in self.verify_clients if self.covers(acc, v.sites)), key=lambda v: v.created_at, reverse=True)

    def _admin_key(self, admin, key_id: int):
        """A key in use that the admin may change."""
        v = next((v for v in self.verify_clients if v.id == key_id and v.revoked_at is None and self.covers(admin, v.sites)), None)
        if not v:
            raise LookupError("No such key")
        return v

    def add_key(self, admin, name: str, scopes: list[str], sites: list[str] | None, valid_to: date | None) -> tuple:
        """A key for a system that the admins look after. Returns it with the key, which cannot be shown again."""
        with self._lock:
            scopes, sites = self.check_key_rights(admin, scopes, sites)
            return self.add_verify_client(self._system_name(name), scopes, admin.username, sites=sites, valid_to=self._key_days(valid_to))

    def change_key(self, admin, key_id: int, name: str, scopes: list[str], sites: list[str] | None, valid_to: date | None):
        """New access rights, sites, name or last day. They count at the next call. A holder's key always has a last day."""
        with self._lock:
            v = self._admin_key(admin, key_id)
            scopes, sites = self.check_key_rights(admin, scopes, sites)
            name = self._system_name(name) if name != v.name else name
            if valid_to != v.valid_to:
                self._key_days(valid_to)
            if self.holder(v.holder_id) and valid_to is None:
                raise ValueError("A key that somebody outside looks after must have a last day")
            old = self._key_text(v)
            v.name, v.scopes, v.sites, v.valid_to = name, scopes, sites, valid_to
            self.log(admin.username, "API key changed", f"{old} -> {self._key_text(v)}", site=self._one(sites))
            return v

    def _key_text(self, v) -> str:
        """A key in words, for the log."""
        return f"{v.name} ({', '.join(v.scopes)}), {', '.join(v.sites) if v.sites else 'every site'}, {f'to {v.valid_to}' if v.valid_to else 'no end'}"

    def revoke_key(self, admin, key_id: int):
        """Stop a key at once, also an old one that still works beside it. It cannot be turned on again."""
        with self._lock:
            v = self._admin_key(admin, key_id)
            self._stop(v)
            self.log(admin.username, "API key revoked", v.name, site=self._one(v.sites))
            return v

    @staticmethod
    def _stop(v) -> None:
        """Both the key and an old one beside it."""
        v.revoked_at, v.old_hash, v.old_until = now(), None, None

    def reissue_admin_key(self, admin, key_id: int, overlap: int) -> tuple:
        """A new key for a system that an admin looks after. Returns it with the key, which cannot be shown again."""
        with self._lock:
            v = self._admin_key(admin, key_id)
            if self.holder(v.holder_id):
                raise PermissionError("Only the person who looks after this key can get a new one. You can revoke it")
            return v, self._reissue(v, overlap, admin.username)

    def _reissue(self, v, overlap: int, who: str) -> str:
        """Replace the key, with the same rights, sites and last day. The old one works for overlap more hours. One that was already
        on its way out stops now, so that at most two work."""
        if overlap not in OVERLAP_HOURS:
            raise ValueError("Choose how long the old key works")
        if not v.in_use:
            raise ValueError("The key has ended")
        key = "svk_" + secrets.token_urlsafe(32)
        v.old_hash, v.old_until = (v.key_hash, now() + timedelta(hours=overlap)) if overlap else (None, None)
        v.key_hash, v.reissued_at = self._key_hash(key), now()
        self.log(who, "API key reissued", f"{v.name}, the old one " + (f"works for {overlap} hours more" if overlap else "stopped at once"), site=self._one(v.sites))
        return key

    # ---- invitations
    def _box(self, text: str, table: str, column: str, ref: str) -> bytes:
        """Encrypted with the data key, tied to its place."""
        return self.keys.active.encrypt(text, f"{table}.{column}:{ref}")

    def holder(self, holder_id: int | None) -> KeyHolder | None:
        """A holder. None when there is none, or when they have been removed."""
        return next((h for h in self.key_holders if h.id == holder_id), None) if holder_id else None

    def holder_name(self, h: KeyHolder) -> str:
        """The name, decrypted."""
        return self.keys.active.decrypt_str(h.name_enc, f"key_holder.name_enc:{h.ref}")

    def holder_email(self, h: KeyHolder) -> str:
        """The address, decrypted."""
        return self.keys.active.decrypt_str(h.email_enc, f"key_holder.email_enc:{h.ref}")

    def invite_name(self, i: KeyInvite) -> str:
        """Who is invited, decrypted."""
        return self.keys.active.decrypt_str(i.name_enc, f"key_invite.name_enc:{i.ref}")

    def invite_email(self, i: KeyInvite) -> str:
        """The address of the invitation, decrypted."""
        return self.keys.active.decrypt_str(i.email_enc, f"key_invite.email_enc:{i.ref}")

    def _new_link(self, i: KeyInvite, life: timedelta) -> str:
        """A new secret for an invitation. The one before stops working. It is after the #, which a browser never sends, so it stays
        out of server logs."""
        secret = secrets.token_urlsafe(32)
        i.link_hash, i.expires_at = _h(secret), now() + life
        return f"{self.scan_base}{LINK_PATH}#{secret}"

    def _add_invite(self, admin, kind: str, name: str, email: str, company: str, system: str, scopes, sites, days: int, holder_id=None) -> tuple[KeyInvite, str]:
        """Save an invitation. Returns it with its link."""
        ref = str(uuid.uuid4())
        i = KeyInvite(self.next_id(), ref, kind, b"", self._box(name, "key_invite", "name_enc", ref), self._box(email, "key_invite", "email_enc", ref),
                      self.keys.active.blind_index(email.lower(), "key_holder.email"), company, system, scopes, sites, days, admin.username, now(), holder_id)
        link = self._new_link(i, timedelta(days=INVITE_DAYS) if kind == "key" else timedelta(hours=RESET_HOURS))
        self.key_invites.append(i)
        return i, link

    def invite_to_key(self, admin, name: str, email: str, company: str, system: str, scopes: list[str], sites: list[str] | None, days: int) -> tuple[KeyInvite, str]:
        """Invite somebody to sign up for a key. Returns the invitation and its link."""
        from .repo import clean_email, clean_mail_text
        name, company = clean_mail_text(name, "The name"), clean_mail_text(company, "The company")
        if not 2 <= len(name) <= 100 or not 2 <= len(company) <= 100:
            raise ValueError("Write the name and the company, 2 to 100 characters each")
        email, system = clean_email(email, "the person you invite"), self._system_name(system)
        if not email:
            raise ValueError("Write the e-mail address of the person you invite")
        if not 1 <= days <= MAX_DAYS:
            raise ValueError(f"A key lasts 1 to {MAX_DAYS} days")
        with self._lock:
            scopes, sites = self.check_key_rights(admin, scopes, sites)
            i, link = self._add_invite(admin, "key", name, email, company, system, scopes, sites, days)
            self.log(admin.username, "invited to an API key", f"invitation {i.id}: {system} ({', '.join(scopes)}), {', '.join(sites) if sites else 'every site'}, {days} days", site=self._one(sites))
        return i, link

    def invites_for(self, acc) -> list[KeyInvite]:
        """The invitations to the admin's sites, the newest first."""
        return sorted((i for i in self.key_invites if self.covers(acc, i.sites)), key=lambda i: i.created_at, reverse=True)

    def invite_status(self, i: KeyInvite) -> str:
        """waiting, used, withdrawn, expired, or stopped: the admin who sent it could not send it any more, so somebody who leaves
        does not leave a way in. Another admin can send it again."""
        if i.outcome or i.expires_at <= now():
            return i.outcome or "expired"
        a = self.account_by_username(i.invited_by)
        ok = a and a.in_use and a.may_setup and not self.is_issuer(a) and self.covers(a, i.sites) and not self.people[a.person_id].blocked
        return "waiting" if ok else "stopped"

    def _admin_invite(self, admin, invite_id: int) -> KeyInvite:
        """An invitation that has not been used or withdrawn, and that the admin may handle."""
        i = next((i for i in self.key_invites if i.id == invite_id and i.outcome is None and self.covers(admin, i.sites)), None)
        if not i:
            raise LookupError("No such invitation")
        return i

    def renew_invite(self, admin, invite_id: int) -> tuple[KeyInvite, str]:
        """A new link with a new time, also for an invitation whose time was up. The old link stops working."""
        with self._lock:
            i = self._admin_invite(admin, invite_id)
            if i.kind == "passkey" and not self.holder(i.holder_id):
                raise LookupError("No such invitation")
            i.invited_by = admin.username
            link = self._new_link(i, timedelta(days=INVITE_DAYS) if i.kind == "key" else timedelta(hours=RESET_HOURS))
            self.log(admin.username, "invitation to an API key sent again", f"invitation {i.id}: {i.system}", site=self._one(i.sites))
            return i, link

    def withdraw_invite(self, admin, invite_id: int) -> KeyInvite:
        """The link stops working at once."""
        with self._lock:
            i = self._admin_invite(admin, invite_id)
            i.outcome, i.ended_at = "withdrawn", now()
            self.log(admin.username, "invitation to an API key withdrawn", f"invitation {i.id}: {i.system}", site=self._one(i.sites))
            return i

    def invite_by_link(self, secret: str) -> KeyInvite:
        """The invitation behind a link that can still be used."""
        h = _h(secret)
        i = next((i for i in self.key_invites if secrets.compare_digest(i.link_hash, h) and self.invite_status(i) == "waiting"), None)
        if not i or (i.kind == "passkey" and not self.holder(i.holder_id)):
            raise LookupError("This link has been used or withdrawn, or its time is up. Ask for a new one")
        return i

    def invited_holder(self, i: KeyInvite) -> KeyHolder | None:
        """Who already looks after keys with the address in the invitation, or the holder a new passkey is for."""
        return self.holder(i.holder_id) if i.kind == "passkey" else next((h for h in self.key_holders if secrets.compare_digest(h.email_bidx, i.email_bidx)), None)

    # ---- the holder
    def holder_by_credential(self, credential_id: bytes):
        """The holder and passkey for a WebAuthn credential ID, or None."""
        return next(((h, pk) for h in self.key_holders for pk in h.passkeys if pk.credential_id == credential_id), None)

    def who(self, h: KeyHolder) -> str:
        """The holder in the security log. Never the name or the address."""
        return f"key-holder:{h.id}"

    def keys_of(self, h: KeyHolder) -> list:
        """The holder's keys, the newest first."""
        return sorted((v for v in self.verify_clients if v.holder_id == h.id), key=lambda v: v.created_at, reverse=True)

    def sign_up(self, secret: str, passkey) -> tuple[KeyHolder, object | None, str | None]:
        """Use an invitation with a passkey that has just been registered. Returns the holder, and for an invitation to a key also the
        key's row and the key itself. A link to a new passkey replaces every older one."""
        with self._lock:
            i = self.invite_by_link(secret)
            h = self.invited_holder(i)
            if self.holder_by_credential(passkey.credential_id):
                raise ValueError("That passkey is already registered")
            if i.kind == "passkey":
                h.passkeys = [passkey]
                i.outcome, i.ended_at = "used", now()
                self.log(self.who(h), "passkey replaced", f"invitation {i.id}, sent by {i.invited_by}", category="signin", site=self._one(i.sites))
                return h, None, None
            if h:
                raise PermissionError("You already have a passkey here. Sign in with it to accept the invitation")
            ref = str(uuid.uuid4())
            h = KeyHolder(self.next_id(), ref, self._box(self.invite_name(i), "key_holder", "name_enc", ref),
                          self._box(self.invite_email(i), "key_holder", "email_enc", ref), i.email_bidx, i.company, i.invited_by, [passkey])
            self.key_holders.append(h)
            return h, *self._accept(h, i)

    def accept_invite(self, h: KeyHolder, secret: str) -> tuple:
        """A signed-in holder takes one more key. The invitation must have been sent to them."""
        with self._lock:
            i = self.invite_by_link(secret)
            if i.kind != "key" or self.invited_holder(i) is not h:
                raise PermissionError("This invitation is for somebody else")
            return self._accept(h, i)

    def _accept(self, h: KeyHolder, i: KeyInvite) -> tuple:
        """Make the key, exactly as the admin decided."""
        from .repo import today
        v, key = self.add_verify_client(i.system, i.scopes, i.invited_by, sites=i.sites, holder_id=h.id, valid_to=today() + timedelta(days=i.days))
        i.outcome, i.ended_at, h.idle_since = "used", now(), None
        self.log(self.who(h), "signed up for an API key", f"{self._key_text(v)}, invitation {i.id} from {i.invited_by}", site=self._one(i.sites))
        return v, key

    def _own_key(self, h: KeyHolder, key_id: int):
        """One of the holder's keys that has not been revoked."""
        v = next((v for v in self.verify_clients if v.id == key_id and v.holder_id == h.id and v.revoked_at is None), None)
        if not v:
            raise LookupError("No such key")
        return v

    def reissue_own_key(self, h: KeyHolder, key_id: int, overlap: int) -> tuple:
        """The holder gets a new key. Returns it with the key, which cannot be shown again."""
        with self._lock:
            v = self._own_key(h, key_id)
            return v, self._reissue(v, overlap, self.who(h))

    def stop_old_key(self, h: KeyHolder, key_id: int):
        """The new key is in place, so the old one can stop before its time."""
        with self._lock:
            v = self._own_key(h, key_id)
            v.old_hash, v.old_until = None, None
            self.log(self.who(h), "old API key stopped", v.name, site=self._one(v.sites))
            return v

    def revoke_own_key(self, h: KeyHolder, key_id: int):
        """The holder stops a key for good."""
        with self._lock:
            v = self._own_key(h, key_id)
            self._stop(v)
            self.log(self.who(h), "API key revoked", f"{v.name}, by its holder", site=self._one(v.sites))
            return v

    # ---- holders, seen by the admins
    def holders_for(self, acc) -> list[KeyHolder]:
        """The holders of keys that the admin sees."""
        mine = {v.holder_id for v in self.keys_for(acc)}
        return [h for h in self.key_holders if h.id in mine or self.everywhere(acc)]

    def _admin_holder(self, admin, holder_id: int) -> KeyHolder:
        """A holder whose every key the admin may handle. Otherwise an admin of one site could cut off another site's systems."""
        h = self.holder(holder_id)
        if not h or h not in self.holders_for(admin):
            raise LookupError("No such person")
        if any(v.revoked_at is None and not self.covers(admin, v.sites) for v in self.keys_of(h)) \
                or any(self.invited_holder(i) is h and i.outcome is None and not self.covers(admin, i.sites) for i in self.key_invites):
            raise PermissionError("This person also has keys at other sites. An admin of every site can do this")
        return h

    def invite_to_passkey(self, admin, holder_id: int) -> tuple[KeyInvite, str]:
        """For a holder who has lost their passkey: a link to register a new one. The old ones work until it is used."""
        with self._lock:
            h = self._admin_holder(admin, holder_id)
            for i in self.key_invites:                       # only the latest link works
                if i.holder_id == h.id and i.outcome is None:
                    i.outcome, i.ended_at = "withdrawn", now()
            sites = [v.sites for v in self.keys_of(h) if v.revoked_at is None]
            where = None if not sites or None in sites else sorted({s for x in sites for s in x})
            i, link = self._add_invite(admin, "passkey", self.holder_name(h), self.holder_email(h), h.company, "New passkey", [], where, 0, h.id)
            self.log(admin.username, "invited to a new passkey", f"{self.who(h)}, invitation {i.id}", category="signin", site=self._one(where))
            return i, link

    def remove_holder(self, admin, holder_id: int) -> KeyHolder:
        """Revoke every key of a holder, and delete their name, address and passkeys. The keys stay in the list without a person."""
        with self._lock:
            h = self._admin_holder(admin, holder_id)
            mine = [v for v in self.keys_of(h) if v.revoked_at is None]
            for v in mine:
                self._stop(v)
            self._forget(h)
            self.log(admin.username, "API key holder removed", f"{self.who(h)}, {len(mine)} keys revoked", site=self._one(mine[0].sites) if mine else None)
            return h

    def _forget(self, h: KeyHolder) -> None:
        """Delete a holder, with the invitations to the same address."""
        self.key_holders.remove(h)
        self.key_invites = [i for i in self.key_invites if i.holder_id != h.id and i.email_bidx != h.email_bidx]

    def delete_old_key_holders(self) -> int:
        """Every hour: delete invitations that ended long ago, and holders who have had no working key for a while. Returns how many
        holders were deleted."""
        with self._lock:
            limit = now() - timedelta(days=KEEP_INVITES_DAYS)
            self.key_invites = [i for i in self.key_invites if (i.ended_at or i.expires_at) > limit]
            gone = 0
            for h in list(self.key_holders):
                if any(v.in_use for v in self.keys_of(h)) or any(self.invite_status(i) == "waiting" and self.invited_holder(i) is h for i in self.key_invites):
                    h.idle_since = None
                elif h.idle_since is None:
                    h.idle_since = now()
                elif h.idle_since < now() - timedelta(days=KEEP_HOLDER_DAYS):
                    self._forget(h)
                    gone += 1
                    self.log("system", "API key holder deleted", f"{self.who(h)}: no working key for {KEEP_HOLDER_DAYS} days", category="system")
            return gone
