"""Visitor cards for a site that cannot reach SISAL, and the review of them afterwards.

SiteVisits is mixed into DemoRepo in front of SiteRules (sites.py). The rules at the site are in db/site_visitors.sql, and db/site_staff.sql has the
central ones for the database.

    Before     an admin adds a few blank cards to a site. They are locked in there, and open nothing
    Offline    staff at the site tie a card to a visitor, and by default a colleague approves. It opens common areas for 12 hours
    After      the site sends each visit when it is back in contact, and an admin who had no part in it says whether it was in order

A visit is what the site says that it did: SISAL could check nothing at the time. That is why each one is reviewed.
"""
from __future__ import annotations

import datetime as dt
import re
import secrets
import uuid

from .site_link import LinkRefused, now

GUEST_ZONE = "Common areas"                # what every pre-registered guest gets, as zone.guest_default in the database
MAX_CARDS = 50                             # blank cards that a site has at a time
CARD_NO = re.compile(r"[0-9A-Z-]{3,20}")
KEEP = dt.timedelta(days=30)               # after the visit, as for other guests
MAX_VISIT = dt.timedelta(hours=12)


class SiteVisits:
    """Mixed into DemoRepo, before SiteRules, whose site_admin_data() it extends. Its data: visitor_cards and site_visits, two lists of dicts."""

    def init_site_visits(self) -> None:
        """Called by DemoRepo.__init__()."""
        self.visitor_cards: list[dict] = []
        self.site_visits: list[dict] = []

    # ---- the blank cards
    def _site_admin(self, admin, site: str) -> None:
        """Only an admin of the site. Issuers use the cards there, but do not decide how many there are, or review."""
        if site not in self.site_names() or not self.place_in_scope(admin, site):
            raise LookupError("No such site")
        if self.is_issuer(admin):
            raise PermissionError("Only an admin can decide about visitor cards at a site")

    def add_visitor_card(self, admin, site: str, card_no: str) -> dict:
        """Add a blank card that is kept at the site. It gets a QR code of its own."""
        self._site_admin(admin, site)
        no = (card_no or "").strip().upper()
        if not CARD_NO.fullmatch(no):
            raise ValueError("A card number has 3 to 20 letters, digits and dashes")
        with self._lock:
            if any(k["card_no"] == no for k in self.visitor_cards) or any(c.card_no.upper() == no for c in self.cards):
                raise ValueError("The card number is in use")
            if sum(k["site"] == site and not k["retired_at"] for k in self.visitor_cards) >= MAX_CARDS:
                raise ValueError(f"A site has at most {MAX_CARDS} visitor cards")
            k = {"ref": str(uuid.uuid4()), "site": site, "card_no": no, "qr_ref": secrets.token_hex(12).upper(), "added_by": admin.username, "added_at": now(), "retired_at": None}
            self.visitor_cards.append(k)
        self.log(admin.username, "visitor card for offline use added", f"{site}, {no}", site=site)
        return k

    def retire_visitor_card(self, admin, ref: str) -> None:
        """A card that is lost or worn out. It stops at the site at the next sync, also if a visitor has it."""
        k = next((k for k in self.visitor_cards if k["ref"] == ref), None)
        if not k:
            raise LookupError("No such card")
        self._site_admin(admin, k["site"])
        if k["retired_at"]:
            raise ValueError("The card has already been retired")
        k["retired_at"] = now()
        self.log(admin.username, "visitor card for offline use retired", f"{k['site']}, {k['card_no']}", site=k["site"])

    def site_admin_data(self, site: str) -> dict:
        """As in SiteRules, with the visitor cards, who may use them, and the doors that every guest may open."""
        p, zone = self.policy_for(site), next((z for z in self.zone_list if z["name"] == GUEST_ZONE and z["min_factors"] == 1), None)
        return {**super().site_admin_data(site), "visitors": {
            "issuers": p["issuer_guests"], "second": p["second_approver_guests"],
            "cards": [{"ref": k["ref"], "card_no": k["card_no"], "qr_ref": k["qr_ref"]} for k in self.visitor_cards if k["site"] == site and not k["retired_at"]],
            "doors": [{"ref": self._ref("door", d["id"]), "offline": d["max_offline_hours"] * 3600} for d in self.doors
                      if zone and d["zone"] == GUEST_ZONE and d["min_factors"] == 1 and self.site_of(d["place"]) == site]}}

    # ---- what a site did
    def take_visits(self, message: str, signature: str) -> dict:
        """The site tells what it did: once when a card was handed out, and once when the visit ended."""
        _, s, m = self._known("visits", message, signature)
        if not s:
            raise LinkRefused("The server has not been approved yet")
        visits = m.get("visits")
        if not isinstance(visits, list) or len(visits) > 20:
            raise ValueError("The visits cannot be read")
        with self._lock:
            for v in [self._read_visit(s, v) for v in visits]:           # all are read before any is saved
                self._save_visit(s, v)
        return {"taken": len(visits)}

    def _read_visit(self, s: dict, x) -> dict:
        """One visit from the message, with every field checked."""
        try:
            time = lambda k: dt.datetime.fromtimestamp(x[k], dt.timezone.utc) if x[k] is not None else None
            text = lambda k: " ".join(x[k].split())[:100]
            v = {"ref": str(uuid.UUID(x["ref"])), "card": str(uuid.UUID(x["card"])), "name": text("name"), "host": text("host"), "made_by": text("made_by"),
                 "approved_by": text("approved_by") if x["approved_by"] else None, "from": time("from"), "to": time("to"), "ended": time("ended"), "returned": x["returned"]}
            ok = v["from"] < v["to"] <= v["from"] + MAX_VISIT and type(v["returned"]) is (bool if v["ended"] else type(None))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            ok = False
        if not ok or not any(k["ref"] == v["card"] and k["site"] == s["name"] for k in self.visitor_cards):
            raise ValueError("A visit cannot be read, or its card is not one of the site's visitor cards")
        return v

    def _save_visit(self, s: dict, v: dict) -> None:
        """Save a new visit, or the end of one. Nothing else in it changes afterwards."""
        old, no = next((x for x in self.site_visits if x["ref"] == v["ref"]), None), next(k["card_no"] for k in self.visitor_cards if k["ref"] == v["card"])
        if not old:
            enc = lambda f: self.keys.active.encrypt(v[f], f"site_visit.{f}_enc:{v['ref']}")
            self.site_visits.append({"ref": v["ref"], "site": s["name"], "card": v["card"], "card_no": no, "name_enc": enc("name"), "host_enc": enc("host"), "key_id": self.keys.active_id,
                                     "made_by": v["made_by"], "approved_by": v["approved_by"], "from": v["from"], "to": v["to"], "ended": v["ended"], "returned": v["returned"],
                                     "received": now(), "reviewed_by": None, "reviewed_at": None, "in_order": None, "note": None})
            self.log(f"site:{s['node']}", "visitor card handed out while offline", f"{s['name']}, {no}, by {v['made_by']}", site=s["name"])
        elif old["site"] != s["name"] or old["card"] != v["card"]:
            raise ValueError("The visit belongs to another site or card")
        elif not old["ended"] and v["ended"]:
            old.update(ended=v["ended"], returned=v["returned"])
        else:
            return
        if v["returned"] is False:
            self.log(f"site:{s['node']}", "visitor card not handed back", f"{s['name']}, {no}", result="failed", site=s["name"])

    # ---- the review
    def offline_visits(self, admin) -> list[dict]:
        """The visits at the admin's sites, those that wait for a review first."""
        blocked = {self.name(p.id).casefold() for p in self.people.values() if p.blocked or p.blocked_sites}
        out = []
        for v in (v for v in self.site_visits if self.place_in_scope(admin, v["site"])):
            read = lambda f: self.keys.get(v["key_id"]).decrypt_str(v[f"{f}_enc"], f"site_visit.{f}_enc:{v['ref']}")
            name = read("name")
            out.append({**{k: v[k] for k in ("ref", "site", "card_no", "made_by", "approved_by", "from", "to", "ended", "returned", "reviewed_by", "reviewed_at", "in_order", "note")},
                        "name": name, "host": read("host"), "same_name_blocked": name.casefold() in blocked, "mine": admin.username in (v["made_by"], v["approved_by"])})
        return sorted(sorted(out, key=lambda v: v["from"], reverse=True), key=lambda v: v["reviewed_at"] is not None)

    def review_visit(self, admin, ref: str, in_order: bool, note: str = "") -> None:
        """An admin of the site looks through a visit. Not somebody who made or approved it."""
        v = next((v for v in self.site_visits if v["ref"] == ref), None)
        if not v:
            raise LookupError("No such visit")
        self._site_admin(admin, v["site"])
        note = " ".join((note or "").split())[:200]
        own = {a.username for a in self.accounts.values() if a.person_id == admin.person_id}
        if own & {v["made_by"], v["approved_by"]}:
            raise PermissionError("Someone else must review a visit that you made or approved")
        if not in_order and len(note) < 5:
            raise ValueError("Say what was not in order")
        with self._lock:
            if v["reviewed_at"]:
                raise ValueError("The visit has already been reviewed")
            v.update(reviewed_by=admin.username, reviewed_at=now(), in_order=in_order, note=note or None)
        self.log(admin.username, "offline visit reviewed", f"{v['site']}, {v['card_no']}: {'in order' if in_order else 'not in order'}", result="ok" if in_order else "failed", site=v["site"])

    def delete_old_site_visits(self) -> int:
        """30 days after the visit. main.py runs it every hour. The log says if nobody had reviewed it."""
        old = [v for v in self.site_visits if (v["ended"] or v["to"]) + KEEP <= now()]
        for v in old:
            self.site_visits.remove(v)
            if not v["reviewed_at"]:
                self.log("system", "offline visit deleted without a review", f"{v['site']}, {v['card_no']}", category="system", result="failed", site=v["site"])
        return len(old)
