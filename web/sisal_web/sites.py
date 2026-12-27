"""Sites: who may work where, what each site decides for itself, and the admins of each site.

One installation serves several sites. A site is a place with a code, straight below the organisation. SiteRules is the part of
DemoRepo that answers questions about sites; db/sites.sql has the same rules for the database.

    Admins      scope_sites names the sites an admin works with, and None means every site. place_in_scope() and in_scope()
                are the checks that every page and action goes through.
    People      belong to the admins of their home site: cards, pictures, personnummer, blocks. A site they visit sees their
                name and the access they have there, decides on that access, and can shut them out of that site only.
    Settings    SITE_POLICY can differ per site. An admin of one site can only make a rule stricter than the default.
                Nobody turns off the second approver alone: a change that does is an off_request until another admin confirms it.
    Zones       are shared, or belong to one site. The letters on the card mean the same at every site.
    Admins of   may give rights within their own sites only, and a second person confirms every new or wider right.
    a site
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

now = lambda: datetime.now(timezone.utc)
ROOT = "Organisation"                     # the place above every site
NAME = re.compile(r"[^\W_][\w &().,'-]{1,59}")      # sites, places and zones: also part of addresses, so no slash
PLACE_KINDS = ("building", "floor", "room", "area", "outdoor", "parking")
NO_LETTER = "#5B6670"                     # the colour of a zone without a letter on the card

# The settings a site can have of its own, and the stricter of two values
SITE_POLICY = {
    "second_approver_cards": lambda a, b: a or b,
    "second_approver_access": lambda a, b: a or b,
    "second_approver_guests": lambda a, b: a or b,
    "issuer_enrolment": lambda a, b: a and b,
    "issuer_guests": lambda a, b: a and b,
    "host_preregister": lambda a, b: a and b,
    "guest_scan": lambda a, b: a and b,
    "issuing_schedule": lambda a, b: a and b,
    "guest_max_days": min,
    "issuer_zones": lambda a, b: [z for z in a if z in b],
}
SECOND = tuple(k for k in SITE_POLICY if k.startswith("second_approver_"))     # turning one of these off takes two people
OFF_DAYS = 7                              # how long a question to turn one off can be confirmed


def _name(text: str, what: str) -> str:
    """A cleaned name of a site, place or zone. Raises ValueError."""
    t = " ".join((text or "").split())
    if not NAME.fullmatch(t):
        raise ValueError(f"{what}: 2 to 60 letters, digits, spaces and & ( ) . , ' -")
    return t


class SiteRules:
    """Mixed into DemoRepo, whose data it uses."""

    def init_sites(self) -> None:
        """What is kept per site. Called by DemoRepo.__init__()."""
        self.site_policy: dict[str, dict] = {}        # stricter values, set by the site's own admins
        self.site_policy_org: dict[str, dict] = {}    # values set for a site by an admin of every site; may also be looser
        self.off_requests: list[dict] = []            # questions to turn off a second approver, see ask_off()

    # ---- places
    def site_names(self, acc=None) -> list[str]:
        """Every site, or the ones this admin works with."""
        return [l["name"] for l in self.locations if l.get("code") and (acc is None or self.place_in_scope(acc, l["name"]))]

    def site_of(self, place: str | None) -> str | None:
        """The site a place belongs to. None for the organisation and for an unknown place."""
        ids = {l["id"]: l for l in self.locations}
        l = next((l for l in self.locations if l["name"] == place), None)
        while l and not l.get("code"):
            l = ids.get(l["parent"])
        return l["name"] if l else None

    def place_tree(self) -> list[dict]:
        """Every place, each one followed by the places inside it."""
        inside = lambda parent: [x for l in self.locations if l["parent"] == parent for x in (l, *inside(l["id"]))]
        return inside(None)

    def door_site(self, door: str) -> str | None:
        """The site of a door, by the door's name."""
        return next((self.site_of(d["place"]) for d in self.doors if d["name"] == door), None)

    def _home(self, person_id: int | None) -> str | None:
        """The home site, or None for someone who is deleted."""
        p = self.people.get(person_id)
        return p.home_site if p else None

    # ---- who may work where
    def everywhere(self, acc) -> bool:
        """Does this admin work with every site, and so with what is set for the whole organisation?"""
        return acc.scope_sites is None

    def place_in_scope(self, acc, place: str | None) -> bool:
        """May the admin work with this place? Their own sites and everything below them."""
        return acc.scope_sites is None or any(place == s or self._under(place, s) for s in acc.scope_sites)

    def in_scope(self, acc, person_id: int) -> bool:
        """Is this person the admin's to handle? Decided by the person's home site."""
        return self.place_in_scope(acc, self.people[person_id].home_site)

    def access_here(self, acc, place: str) -> bool:
        """Does access to this place count at one of the admin's sites? Access to the whole organisation does."""
        return place == ROOT or self.place_in_scope(acc, place)

    def may_see(self, acc, person_id: int) -> bool:
        """May the admin see that this person exists? Their own people, and for admins (not issuers) also people from other
        sites who have access here or ask for it."""
        if self.in_scope(acc, person_id):
            return True
        return not self.is_issuer(acc) and (
            any(self.access_here(acc, r.place) for r in self.rights_of(person_id))
            or any(q.status == "pending" and self.place_in_scope(acc, q.place) for q in self.requests_of(person_id)))

    def covers(self, acc, sites: list[str] | None) -> bool:
        """Does the admin work with all of these sites? None is every site."""
        return self.everywhere(acc) or (sites is not None and all(self.place_in_scope(acc, s) for s in sites))

    def event_in_scope(self, acc, e) -> bool:
        """Did this door event happen at one of the admin's sites?"""
        return self.everywhere(acc) or self.place_in_scope(acc, self.door_site(e.door))

    def account_in_scope(self, acc, a) -> bool:
        """Is this account the admin's to follow? An admin account by where it works, any other by its holder's home site."""
        return self.covers(acc, a.scope_sites) if a.kind == "admin" else a.person_id in self.people and self.in_scope(acc, a.person_id)

    def outranked(self, acc, person_id: int) -> bool:
        """Has the person an admin account that reaches further than this admin does? Then an admin of a site can neither block
        them everywhere nor issue a code for that account, or a site could take over the whole installation."""
        return any(a.person_id == person_id and a.kind == "admin" and a.status != "closed" and not self.covers(acc, a.scope_sites)
                   for a in self.accounts.values())

    def blocked_at(self, person_id: int, place: str) -> bool:
        """Is the person shut out of this place, everywhere or at its site?"""
        p = self.people[person_id]
        return p.blocked or self.site_of(place) in p.blocked_sites

    def shut_out(self, person_id: int, sites: list[str] | None) -> bool:
        """Is the person blocked at every one of these sites? Never for None, every site: Person.blocked says that."""
        return bool(sites) and all(s in self.people[person_id].blocked_sites for s in sites)

    def site_admin_data(self, site: str) -> dict:
        """What the admin site on the site's own server needs beside the rights: who may sign in there, and what doors and cards are
        called. No names of people. As site_admin_data() in db/site_staff.sql; the other side is sisal_siteadmin/."""
        staff = [a for a in self.accounts.values() if a.kind == "admin" and a.admin_kind == "personal" and a.in_use and self.covers(a, [site])
                 and not self.people[a.person_id].blocked and site not in self.people[a.person_id].blocked_sites]
        until = lambda a: datetime.combine(a.admin_until + timedelta(days=1), datetime.min.time(), timezone.utc) if a.admin_until else now() + timedelta(days=365)
        cards = {x["source"] for x in self.site_changes(site) if x["row"].get("card")}
        return {"staff": [{"ref": a.ref, "person": self.people[a.person_id].ref, "username": a.username, "role": a.admin_role, "to": until(a).timestamp()} for a in staff],
                "doors": [{"ref": self._ref("door", d["id"]), "name": d["name"], "place": d["place"]} for d in self.doors if self.site_of(d["place"]) == site],
                "cards": [{"ref": c.credential_ref, "card_no": c.card_no, "qr_ref": c.qr_ref} for c in self.cards if c.credential_ref in cards]}

    # ---- settings: the default, and what a site has of its own
    def _floor(self, site: str | None) -> dict:
        """What applies at a site before its own admins make it stricter."""
        return {**self.policy, "issuer_zones": self.issuer_zones, **self.site_policy_org.get(site, {})}

    def policy_for(self, site: str | None) -> dict:
        """The settings that apply at a site. None gives the default. If the default becomes stricter than what a site's own
        admin once chose, the default wins."""
        p = self._floor(site)
        for k, v in self.site_policy.get(site, {}).items():
            p[k] = SITE_POLICY[k](p[k], v)
        return p

    def policy_any(self, acc, key: str) -> bool:
        """Is a switch on at any of the admin's sites? For what a page offers; the action checks the site itself."""
        return any(self.policy_for(s)[key] for s in self.site_names(acc))

    def set_site_policy(self, admin, site: str, values: dict) -> dict:
        """Change settings for one site. A value of None goes back to the default. An admin of every site may choose any value;
        an admin of the site only one that is as strict as the default, or stricter. A change that would turn off a second
        approver waits for another admin, see ask_off(). Returns policy_for(site)."""
        if site not in self.site_names() or not self.place_in_scope(admin, site):
            raise LookupError("No such site")
        org = self.everywhere(admin)
        floor, shared, before, new = self._floor(site), self.shared_issuable(), self.policy_for(site), {}
        for k, v in values.items():
            if k not in SITE_POLICY:
                raise ValueError(f"{k} is the same for every site")
            if v is None:
                new[k] = None
                continue
            if k == "guest_max_days":
                if not 1 <= int(v) <= 365:
                    raise ValueError("guest_max_days must be between 1 and 365")
                v = int(v)
            elif k == "issuer_zones":
                if any(z not in shared for z in v):
                    raise ValueError("Issuers cannot be allowed to give that zone")
                v = [z for z in shared if z in v]
            else:
                v = bool(v)
            if not org and SITE_POLICY[k](floor[k], v) != v:
                raise PermissionError("A site can only be stricter than the default. An admin of every site can allow more")
            new[k] = v
        for k in [k for k in new if k in SECOND]:
            self.off_requests = [q for q in self.off_requests if (q["site"], q["key"]) != (site, k)]      # the latest choice counts
            on = floor[k] or bool(new[k]) if not org else self.policy[k] if new[k] is None else new[k]
            if before[k] and not on:
                self.ask_off(admin, k, site, new.pop(k), org)
        self._save_site_policy(site, new, org)
        after = self.policy_for(site)
        if new or not values:
            self.log(admin.username, "security settings changed for a site",
                     f"{site}: " + (", ".join(f"{k}: {before[k]} -> {after[k]}" for k in SITE_POLICY if before[k] != after[k]) or "nothing new"), site=site)
        return after

    def _save_site_policy(self, site: str, values: dict, org: bool) -> None:
        """Save checked values as chosen by an admin of every site (org) or by the site's own admin. None removes a value."""
        layers = self.site_policy_org if org else self.site_policy
        layers[site] = {k: v for k, v in {**layers.get(site, {}), **values}.items() if v is not None}
        if org:                                       # what an admin of every site decides replaces the site's own choice
            self.site_policy[site] = {k: v for k, v in self.site_policy.get(site, {}).items() if k not in values}

    # ---- turning off a second approver takes two people
    def ask_off(self, admin, key: str, site: str | None, value: bool | None, org: bool) -> None:
        """Keep the question until another admin answers it. site None is the default. value is what is saved then: False, or
        None to go back to a default that is off. org: asked by an admin of every site, as in site_policy_org."""
        self.off_requests = [q for q in self.off_requests if (q["site"], q["key"]) != (site, key)]
        self.off_requests.append({"id": self.next_id(), "key": key, "site": site, "value": value, "org": org, "asked_by": admin.username,
                                  "person_id": admin.person_id, "until": now() + timedelta(days=OFF_DAYS)})
        self.log(admin.username, "asked to turn off a second approver", f"{key}, {site or 'every site'}", site=site)

    def _may_answer_off(self, admin, q: dict) -> bool:
        """An admin who could have asked the same."""
        return admin.may_setup and not self.is_issuer(admin) and (self.place_in_scope(admin, q["site"]) if not q["org"] else self.everywhere(admin))

    def off_requests_for(self, admin) -> list[dict]:
        """The questions that concern this admin, without those that are too old or whose asker is no longer an admin."""
        def alive(q):
            a = self.account_by_username(q["asked_by"])
            return q["until"] > now() and a and a.status == "active" and not self.people[a.person_id].blocked
        self.off_requests = [q for q in self.off_requests if alive(q)]
        return [q for q in self.off_requests if self._may_answer_off(admin, q) or (q["site"] and self.place_in_scope(admin, q["site"]))]

    def answer_off(self, admin, request_id: int, ok: bool) -> None:
        """Another admin confirms, and the setting is turned off. Or anyone who may answer, the asker too, drops the question."""
        q = next((q for q in self.off_requests_for(admin) if q["id"] == request_id), None)
        if not q or not self._may_answer_off(admin, q):
            raise LookupError("No such question")
        if ok and admin.person_id == q["person_id"]:
            raise PermissionError("Another admin must confirm that the second approver is turned off")
        self.off_requests.remove(q)
        what = f"{q['key']}, {q['site'] or 'every site'}, asked by {q['asked_by']}"
        if not ok:
            self.log(admin.username, "second approver stays on", what, site=q["site"])
            return
        if q["site"]:
            self._save_site_policy(q["site"], {q["key"]: q["value"]}, q["org"])
        else:
            self.policy = {**self.policy, q["key"]: False}
        self.log(admin.username, "second approver turned off", what, site=q["site"])

    def site_policy_view(self, acc, site: str) -> dict:
        """For the settings page: what applies, what the default is, and which settings the site has of its own."""
        if site not in self.site_names(acc):
            raise LookupError("No such site")
        org = self.everywhere(acc)
        return {"site": site, "values": {k: v for k, v in self.policy_for(site).items() if k in SITE_POLICY},
                "defaults": {k: v for k, v in self._floor(None if org else site).items() if k in SITE_POLICY},
                "own": sorted({*self.site_policy.get(site, {}), *(self.site_policy_org.get(site, {}) if org else ())}), "stricter_only": not org,
                "shared_zones": self.shared_issuable()}

    # ---- zones and places
    def zones_at(self, place: str | None) -> list[str]:
        """The zones that can be used at a place: the shared ones, and the site's own."""
        site = self.site_of(place)
        return [z["name"] for z in self.zone_list if z.get("site") in (None, site)]

    def shared_issuable(self) -> list[str]:
        """The shared zones that a setting may let issuers give. Never one that needs two factors."""
        return [z["name"] for z in self.zone_list if not z.get("site") and z["min_factors"] < 2]

    def issuer_zones_at(self, site: str | None) -> list[str]:
        """What an issuer may give at a site: the setting, and the site's own zones that are marked for it."""
        return self.policy_for(site)["issuer_zones"] + [z["name"] for z in self.zone_list if site and z.get("site") == site and z.get("issuers")]

    def zones_for(self, acc) -> list[dict]:
        """The shared zones, and those of the admin's sites."""
        return [z for z in self.zone_list if not z.get("site") or self.place_in_scope(acc, z["site"])]

    def _free_name(self, name: str, used, what: str) -> str:
        """Names are how access points at places and zones, so each is used once, whatever the site."""
        if name.casefold() in {x["name"].casefold() for x in used}:
            raise ValueError(f"There is already a {what} with that name")
        return name

    def add_zone(self, admin, name: str, site: str | None, card: str | None, mfa: bool, issuers: bool) -> dict:
        """Add a zone for one site, or a shared one. card is the letter it has on the card: several zones may share a letter,
        and a letter means the same at every site."""
        if site is None and not self.everywhere(admin):
            raise PermissionError("Only an admin of every site can add a shared zone")
        if site is not None and site not in self.site_names(admin):
            raise LookupError("No such site")
        tile = next((z for z in self.card_zones if z["letter"] == card), None)
        if card and not tile:
            raise ValueError("Unknown letter")
        if issuers and (mfa or not site):
            raise ValueError("Issuers can only be allowed to give a site's own zone that needs one factor")
        z = {"name": self._free_name(_name(name, "The zone's name"), self.zone_list, "zone"), "color": tile["fill"] if tile else NO_LETTER,
             "min_factors": 2 if mfa else 1, "card": card, "site": site, "issuers": issuers}
        self.zone_list.append(z)
        self.log(admin.username, "zone added", f"{z['name']}, {site or 'every site'}, letter {card or '-'}", site=site)
        return z

    def remove_zone(self, admin, name: str) -> None:
        """Remove a site's own zone that nothing uses."""
        z = next((z for z in self.zone_list if z["name"] == name and z.get("site")), None)
        if not z or not self.place_in_scope(admin, z["site"]):
            raise LookupError("No such zone")
        if any(x["zone"] == name for x in [*self.locations, *self.doors]) or any(r.zone == name and r.valid_to > now() for r in self.rights) \
                or any(q.status == "pending" and self._zone_of(q) == name for q in self.requests) \
                or any(name in v.zones and not v.ended_at for v in self.visits):
            raise ValueError("The zone is in use")
        self.zone_list.remove(z)
        self.log(admin.username, "zone removed", f"{name}, {z['site']}", site=z["site"])

    def add_site(self, admin, name: str, code: str) -> dict:
        """Add a site. It starts with the default settings and the shared zones, and without doors or a server of its own."""
        if not self.everywhere(admin):
            raise PermissionError("Only an admin of every site can add a site")
        name, code = self._free_name(_name(name, "The site's name"), self.locations, "place"), (code or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code) or any(l.get("code") == code for l in self.locations):
            raise ValueError("The code is three letters A to Z that no other site has")
        root = next(l for l in self.locations if l["parent"] is None)
        l = {"id": self.next_id(), "name": name, "code": code, "parent": root["id"], "level": 1, "kind": "site", "zone": "Common areas"}
        self.locations.append(l)
        self.sites.append({"id": self.next_id(), "name": name, "node": None, "last_sync": None, "pending": 0, "status": "not connected"})
        self.log(admin.username, "site added", f"{name} ({code})", site=name)
        return l

    def add_place(self, admin, name: str, parent: str, kind: str, zone: str | None) -> dict:
        """Add a place below a site. Places are never moved or removed, since that would change access without a word."""
        up = next((l for l in self.locations if l["name"] == parent), None)
        if not up or not self.place_in_scope(admin, parent):
            raise LookupError("No such place")
        if up["parent"] is None:
            raise ValueError("Add a site instead, or choose a place at a site")
        if kind not in PLACE_KINDS:
            raise ValueError("Unknown kind of place")
        if zone and zone not in self.zones_at(parent):
            raise ValueError("That zone is not used at this site")
        l = {"id": self.next_id(), "name": self._free_name(_name(name, "The place's name"), self.locations, "place"), "parent": up["id"],
             "level": up["level"] + 1, "kind": kind, "zone": zone or None}
        self.locations.append(l)
        self.log(admin.username, "place added", f"{l['name']}, below {parent}", site=self.site_of(parent))
        return l

    # ---- admin rights (admin_accounts.sql)
    def rights_for(self, acc) -> list[dict]:
        """The admin rights this admin may see: their own, and those within their sites."""
        return [g for g in self.admin_rights if g["account"] == acc.username or self.covers(acc, g["sites"])]

    def _may_manage(self, admin) -> None:
        """Only a full admin with the setup right handles the rights of others."""
        if not admin.may_setup or self.is_issuer(admin):
            raise PermissionError("You have no right to give admin rights")

    def give_admin_right(self, admin, role: str, setup: bool, sites: list[str] | None, days: int,
                         username: str, person_id: int | None = None) -> dict:
        """Give someone an admin account, or change what an existing one may do. person_id is for a new account.

        Nobody handles their own right, and nobody gives more than they have: an admin of a site can only give rights at that
        site, and only change accounts that work nowhere else. Anything new or wider waits until a second person confirms
        it. A right that only becomes narrower counts at once."""
        self._may_manage(admin)
        if role not in ("admin", "issuer"):
            raise ValueError("Choose admin or issuer")
        if role == "issuer" and setup:
            raise ValueError("An issuer cannot have the setup right")
        if not 1 <= days <= 365:
            raise ValueError("An admin right lasts 1 to 365 days")
        if sites is not None:
            if not sites or any(s not in self.site_names() for s in sites):
                raise ValueError("Choose at least one site")
            sites = [s for s in self.site_names() if s in sites]
        if not self.covers(admin, sites):
            raise PermissionError("You can only give rights at your own sites")
        username, ends = username.strip().lower(), (now() + timedelta(days=days)).date()
        if person_id is None:
            a = self.account_by_username(username)
            if not a or a.kind != "admin" or a.status == "closed" or not self.covers(admin, a.scope_sites):
                raise LookupError("No such admin account")
            if a.admin_kind == "emergency":
                raise PermissionError("An emergency account cannot be changed here")
            if a.person_id == admin.person_id:
                raise PermissionError("Nobody can change their own rights")
        else:
            a = self._new_admin_account(admin, username, person_id, role, setup, sites)
        g = {"id": self.next_id(), "account": a.username, "role": role, "setup": setup, "sites": sites, "valid_to": ends.isoformat(),
             "given_by": admin.username, "confirmed_by": None, "status": "waiting"}
        self.admin_rights = [x for x in self.admin_rights if not (x["account"] == a.username and x["status"] == "waiting")]
        self.admin_rights.append(g)
        self.log(admin.username, "admin right given", self._right_text(g), category="admin", site=self._one(sites))
        if a.status == "active" and self._narrower(a, g):
            self._apply_right(a, g)
        elif self.emergency_alone(admin):           # nobody is left who could confirm it
            g["confirmed_by"] = "nobody left"
            self._apply_right(a, g)
            self.log(admin.username, "admin right counts without a second person", f"{self._right_text(g)}. No other admin is left", category="admin")
        return g

    def _new_admin_account(self, admin, username: str, person_id: int, role: str, setup: bool, sites: list[str] | None):
        """An account that cannot be used until a second person has confirmed its right. Signing in then needs a passkey, which
        is registered with an enrolment code after an ID check."""
        from .repo import Account
        p = self.people.get(person_id)
        if not p or not self.in_scope(admin, person_id):
            raise LookupError("No such person")
        if p.id == admin.person_id:
            raise PermissionError("Nobody can give rights to themselves")
        if p.kind != "employee" or p.blocked:
            raise PermissionError("Only an employee who is not blocked can be an admin")
        if any(a.person_id == p.id and a.kind == "admin" and a.admin_kind == "personal" and a.status != "closed" for a in self.accounts.values()):
            raise ValueError("The person already has an admin account. Change that one instead")
        if not re.fullmatch(r"adm-[a-z0-9][a-z0-9-]{1,29}", username):
            raise ValueError("The user name starts with adm- and has 2 to 30 letters a to z, digits or dashes after it")
        if self.account_by_username(username):
            raise ValueError("That user name is taken")
        a = Account(self.next_id(), username, "admin", p.id, self.next_id(), admin_kind="personal", may_setup=setup, admin_role=role,
                    scope_sites=sites, status="pending")
        self.accounts[a.id] = a
        return a

    def _narrower(self, a, g: dict) -> bool:
        """Does the new right give nothing that the account does not have already?"""
        inside = a.scope_sites is None or (g["sites"] is not None and set(g["sites"]) <= set(a.scope_sites))
        return inside and (a.may_setup or not g["setup"]) and (a.admin_role == "admin" or g["role"] == "issuer") \
            and (a.admin_until is None or date.fromisoformat(g["valid_to"]) <= a.admin_until)

    def _apply_right(self, a, g: dict) -> None:
        """The right starts to count, in place of the earlier one. Works at the account's next click."""
        for x in self.admin_rights:
            if x["account"] == a.username and x["status"] == "active":
                x["status"] = "ended"
        g["status"] = "active"
        a.admin_role, a.may_setup, a.scope_sites, a.status = g["role"], g["setup"], g["sites"], "active"
        a.admin_until = date.fromisoformat(g["valid_to"])

    def _right(self, admin, right_id: int) -> tuple:
        """A right that this admin may handle, and its account. Raises LookupError."""
        g = next((g for g in self.admin_rights if g["id"] == right_id and g["status"] != "ended"), None)
        a = self.account_by_username(g["account"]) if g else None
        # An account that works at more sites than the admin does is not theirs to change
        if not a or not self.covers(admin, g["sites"]) or not self.covers(admin, a.scope_sites):
            raise LookupError("No such admin right")
        return g, a

    def confirm_admin_right(self, right_id: int, admin) -> None:
        """The second person confirms an admin right. Not the giver or the receiver."""
        self._may_manage(admin)
        g, a = self._right(admin, right_id)
        if g["status"] != "waiting":
            raise LookupError("Nothing to confirm")
        giver = self.account_by_username(g["given_by"])
        if admin.person_id in (a.person_id, giver.person_id if giver else None):
            raise PermissionError("The person who gives or receives the right cannot confirm it")
        if date.fromisoformat(g["valid_to"]) < now().date():
            raise ValueError("The last day of the right has passed")
        g["confirmed_by"] = admin.username
        self._apply_right(a, g)
        self.log(admin.username, "admin right confirmed", self._right_text(g), category="admin", site=self._one(g["sites"]))

    def end_admin_right(self, right_id: int, admin):
        """Take a right away. If it waits, only the proposal goes. If it is in use, the account is closed and its sign-in
        methods are removed. Returns the closed account, or None. The view signs it out."""
        self._may_manage(admin)
        g, a = self._right(admin, right_id)
        if a.person_id == admin.person_id:
            raise PermissionError("Nobody can change their own rights")
        waiting = g["status"] == "waiting"
        g["status"] = "ended"
        self.log(admin.username, "admin right taken back" if waiting else "admin right ended", self._right_text(g), category="admin", site=self._one(g["sites"]))
        if waiting and a.status != "pending":
            return None
        for x in self.admin_rights:
            if x["account"] == a.username:
                x["status"] = "ended"
        if a.status == "pending":                     # never used: the user name becomes free again
            del self.accounts[a.id]
            return None
        a.status, a.passkeys = "closed", []
        return a

    @staticmethod
    def _one(sites: list[str] | None) -> str | None:
        """For the log: the site, when there is exactly one. Otherwise only admins of every site see the entry."""
        return sites[0] if sites and len(sites) == 1 else None

    @staticmethod
    def _right_text(g: dict) -> str:
        """A right in words, for the log."""
        return f"{g['account']}: {g['role']}{' with setup' if g['setup'] else ''}, {', '.join(g['sites']) if g['sites'] else 'every site'}, to {g['valid_to']}"

    # ---- the security log
    def log_site(self, who: str) -> str | None:
        """The site of an entry that does not say: where the account works or, for an ordinary account, its home site. None, for
        admins of every site, the system and other systems, is seen only by admins of every site."""
        a = self.account_by_username(who)
        if not a:
            return None
        home = self._home(a.person_id)
        if a.kind != "admin":
            return home
        return None if a.scope_sites is None else home if home in a.scope_sites else a.scope_sites[0]

    def log_for(self, acc) -> list[dict]:
        """The security log, oldest first, as far as this admin may read it."""
        return [e for e in self.audit if self.everywhere(acc) or (e["site"] and self.place_in_scope(acc, e["site"]))]

    def site_of_request(self, params: dict) -> str | None:
        """The site of the person, card, visit or schedule in an address like /people/{pid}, for entries written by EdgeMiddleware."""
        find = {"pid": lambda i: self._home(i), "card_id": lambda i: next((self._home(c.person_id) for c in self.cards if c.id == i), None),
                "vid": lambda i: next((v.site for v in self.visits if v.id == i), None),
                "screen_id": lambda i: next((s.site for s in self.quick_screens if s.id == i), None),
                "schedule_id": lambda i: next((s.site for s in self.schedules if s.id == i), None)}
        return next((find[k](int(v)) for k, v in params.items() if k in find and str(v).isdigit()), None)
