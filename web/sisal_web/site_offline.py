"""Sites that cannot be reached: how SISAL notices, what it warns about, and how a site catches up.

SiteOffline is mixed into DemoRepo in front of SiteLink (site_link.py), which has the packages and the signed messages. The rules at the
site itself are in db/site_offline_local.sql, and db/site_offline.sql has the central ones for the database.

    The doors    go on with the latest signed package that the site has, but each only for its offline limit: 24 hours unless the door says
                 otherwise, and 1 hour for high security. The site keeps to that by itself.
    A stopped    card can go on opening doors at a site that cannot be reached, since the site cannot know. It never lasts longer than the
    card         offline limit. still_open() works out which cards, which doors and until when, from what the site has proved that it holds.
                 Until then somebody at the site must stop it there, and tell_site() notes that it was done.
    Waiting      Nothing is queued one by one. A site that comes back gets one package with everything as it is now, so
    changes      an old change can never arrive after a newer one.
    Coming back  A site that was away for more than 30 days gets nothing until an admin lets it in: a server can have been moved or stolen.

States: online, late (no contact for 5 minutes), offline (15 minutes), down (4 hours). A site in contact that does not get up to date is
"failing", and "catching up" just after it came back. "away" waits for an admin.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from .site_link import LinkRefused, lines, now

LATE, OFFLINE, DOWN = dt.timedelta(minutes=5), dt.timedelta(minutes=15), dt.timedelta(hours=4)      # as in site_connection() in the database
AWAY = dt.timedelta(days=30)               # after this an admin must let the site in again
PLANNED_HOURS = 72                         # the longest planned outage
MAX_STOPS = 200                            # stops at the site that one message can have. More than a site ever has at once
TROUBLE = ("offline", "down", "failing", "away")     # what raises the alarm
UP = ("online", "catching up")
REF = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def _contact() -> dict:
    """What is kept about the contact with a server, in its row in sites.

    packaged_at  when the latest package was made, whether or not the site said that it arrived. The doors count from it
    maybe        rows of packages that the site may have saved without being able to say so
    back_at      when it came back after an interruption
    announced    the state that the log was last told about
    warned       the cards that the log has a warning about
    told         card -> who noted that it was stopped at the site
    stops        what the guards have stopped at the site
    """
    return {"packaged_at": None, "maybe": [], "back_at": None, "announced": "online", "warned": [], "told": {}, "stops": [], "planned": None, "away": False}


def openings(rows: list[str]) -> dict[tuple[str, str], tuple[float, int]]:
    """Which card opens which door, according to rows from lines(): (card, door) -> (until, offline limit in seconds)."""
    cards, out = {}, {}
    for r in (r.split("|") for r in rows):
        if r[0] == "C":
            cards.setdefault(r[2], []).append((r[1], int(r[4])))
    for r in (r.split("|") for r in rows):
        if r[0] == "R":
            for card, to in cards.get(r[3], ()):
                new, old = (min(to, int(r[5])), int(r[7])), out.get((card, r[2]), (0, 0))
                out[card, r[2]] = (max(new[0], old[0]), max(new[1], old[1]))
    return out


class SiteOffline:
    """Mixed into DemoRepo, before SiteLink, whose methods it extends."""

    def init_site_offline(self) -> None:
        """Called by DemoRepo.__init__()."""
        self._watch_from = now()                         # nobody can be blamed for silence while SISAL itself was down

    def _contact_of(self, s: dict) -> dict:
        """The contact part of a server's row."""
        return s.setdefault("contact", _contact())

    def _server(self, site: str) -> dict:
        """The row of a site with an attached server. Raises LookupError."""
        s = next((s for s in self.sites if s["name"] == site and s.get("public_key")), None)
        if not s:
            raise LookupError("The site has no server")
        return s

    # ---- how it is
    def site_state_now(self, s: dict, since: dt.datetime | None = None) -> str:
        """The state of a server, worked out when it is asked for. since: count silence from here at the earliest."""
        if not s.get("public_key"):
            return s["status"]
        c = self._contact_of(s)
        if c["away"]:
            return "away"
        if not s["last_sync"]:
            return "first sync"
        t = now()
        quiet = t - max(s["last_seen"], since or s["last_seen"])
        if quiet > DOWN:
            return "down"
        if quiet > OFFLINE:
            return "offline"
        if quiet > LATE:
            return "late"
        if t - max(s["last_sync"], since or s["last_sync"]) > LATE:
            return "catching up" if c["back_at"] and t - c["back_at"] <= LATE else "failing"
        return "online"

    def server_view(self, s: dict) -> dict:
        """As in SiteLink, with the state from here."""
        return {**super().server_view(s), "status": self.site_state_now(s)}

    # ---- what a server says
    def approve_attach(self, admin, attach_id: int) -> dict:
        """A new server starts with nothing known about its contact."""
        a = super().approve_attach(admin, attach_id)
        self._server(a["site"])["contact"] = _contact()
        return a

    def site_seen(self, s: dict, message: dict) -> None:
        """Every signed message from the server. Notes when it came back, and stops one that was away for too long."""
        c, last = self._contact_of(s), s["last_seen"]
        super().site_seen(s, message)
        if not last or c["away"]:
            return
        gone = s["last_seen"] - last
        if gone > LATE:
            c["back_at"] = s["last_seen"]
        if gone > AWAY:
            c["away"] = True
            self.log(f"site:{s['node']}", "a site server came back after a long time", f"{s['name']}, {gone.days} days: it gets nothing until an admin lets it in",
                     category="system", result="denied", site=s["name"])

    def build_package(self, s: dict, since, term) -> dict:
        """Nothing for a server that waits to be let in. Otherwise the package, and a note of what the site may have from now on."""
        c = self._contact_of(s)
        if c["away"]:
            raise LinkRefused("The server was away for more than 30 days. An admin must let it in again, in SISAL under Site servers")
        p = super().build_package(s, since, term)
        c["packaged_at"] = now()
        if self._site_rows[s["id"]] != s["held"]:
            c["maybe"] = sorted({*c["maybe"], *self._site_rows[s["id"]]})
        return p

    def site_synced(self, message: str, signature: str) -> dict:
        """The site has what it should have, so nothing is uncertain any more. Also takes in what the guards have stopped there."""
        out = super().site_synced(message, signature)
        m = json.loads(message)                          # its signature was checked above
        s = next(s for s in self.sites if s["node"] == m["node"])
        with self._lock:
            c = self._contact_of(s)
            c.update(maybe=[], warned=[], told={})
            self._take_stops(s, c, m.get("stops"))
        return out

    def _take_stops(self, s: dict, c: dict, stops) -> None:
        """The whole list of what is stopped at the site. SISAL shows it and logs what is new, but does not stop anything itself: the guard
        decides at the site, and an admin decides about the card."""
        if not isinstance(stops, list):
            return
        text = lambda v, n: " ".join(str(v or "").split())[:n]
        new = [{"kind": x["kind"], "ref": x["ref"], "reason": text(x.get("reason"), 200), "by": text(x.get("by"), 60), "at": text(x.get("at"), 40)} for x in stops[:MAX_STOPS]
               if isinstance(x, dict) and x.get("kind") in ("card", "person") and isinstance(x.get("ref"), str) and REF.fullmatch(x["ref"])]
        key = lambda x: (x["kind"], x["ref"])
        before, after = {key(x) for x in c["stops"]}, {key(x) for x in new}
        for what, some in (("stopped at the site", after - before), ("stop at the site lifted", before - after)):
            for kind, ref in sorted(some):
                self.log(f"site:{s['node']}", f"{kind} {what}", f"{s['name']}, {self._stopped_name(kind, ref)}", site=s["name"])
        c["stops"] = new

    def _stopped_name(self, kind: str, ref: str) -> str:
        """A stop for the log: the card's number or the person's, never a name."""
        if kind == "card":
            return next((f"card {c.card_no}" for c in self.cards if c.credential_ref == ref), f"unknown card {ref}")
        return next((f"person {p.id}" for p in self.people.values() if p.ref == ref), f"unknown person {ref}")

    # ---- stopped cards that a site does not know about
    def still_open(self, s: dict) -> list[dict]:
        """Cards that should no longer open a door at the site, but do so until the site is told or its offline limit is reached. Counts
        from the latest package that the site can have, so the time is never too short."""
        if not s.get("public_key") or not s["last_sync"]:
            return []
        c, out = self._contact_of(s), {}
        want = openings(lines(self.site_changes(s["name"])))
        made = max(c["packaged_at"] or s["last_sync"], s["last_sync"]).timestamp()
        doors = {self._ref("door", d["id"]): d["name"] for d in self.doors}
        cards = {k.credential_ref: k for k in self.cards}
        for (ref, door), (to, limit) in openings([*s["held"], *c["maybe"]]).items():
            until = min(to, made + limit)
            if (ref, door) in want or until <= now().timestamp():
                continue
            k = cards.get(ref)
            x = out.setdefault(ref, {"card_ref": ref, "card_id": k and k.id, "card_no": k.card_no if k else "Deleted card", "person_id": k and k.person_id,
                                     "why": self._why(k), "doors": [], "until": until, "told": c["told"].get(ref)})
            x["doors"].append(doors.get(door, "A door that was removed"))
            x["until"] = max(x["until"], until)
        for x in out.values():
            x["doors"], x["until"] = sorted(x["doors"]), dt.datetime.fromtimestamp(x["until"], dt.timezone.utc)
        return sorted(out.values(), key=lambda x: (x["told"] is not None, x["card_no"]))

    def _why(self, k) -> str:
        """Why a card should not open the door any more."""
        if not k:
            return "deleted"
        result = self.card_result(k)
        return result if result != "ok" else "held" if k.held else "access ended"

    def unreached(self, s: dict) -> list[dict]:
        """still_open() at a site that is not in contact. A site in contact is told within seconds, so there it is no news."""
        return [] if self.site_state_now(s) in UP else self.still_open(s)

    def open_elsewhere(self, person_id: int) -> list[dict]:
        """The sites where this person's cards still open doors though they should not. For whoever has just stopped one."""
        return [{"site": s["name"], **{k: x[k] for k in ("card_id", "card_no", "why", "doors", "until", "told")}} for s in self.sites for x in self.unreached(s) if x["person_id"] == person_id]

    def tell_site(self, admin, site: str, card_id: int) -> None:
        """Note that somebody at the site has stopped the card there, after a call. It is the admin's word: the site confirms it when it is back."""
        s = self._server(site)
        if not self.place_in_scope(admin, site) and not self.in_scope(admin, self.card(card_id).person_id):
            raise LookupError("No such site")
        x = next((x for x in self.unreached(s) if x["card_id"] == card_id), None)
        if not x:
            raise LookupError("The card does not open anything there")
        self._contact_of(s)["told"][x["card_ref"]] = {"by": admin.username, "at": now()}
        self.log(admin.username, "noted that a card was stopped at the site", f"{site}, card {x['card_no']}", site=site)

    # ---- what an admin decides
    def let_in(self, admin, site: str, reason: str) -> None:
        """Let a server that was away for more than 30 days fetch packages again."""
        self._link_admin(admin)
        s = self._server(site)
        if not self._contact_of(s)["away"]:
            raise ValueError("The server does not wait to be let in")
        reason = " ".join((reason or "").split())
        if len(reason) < 5:
            raise ValueError("Say briefly how you know that it is the right server")
        self._contact_of(s).update(away=False, back_at=now())
        self.log(admin.username, "site server let in again", f"{site}, {s['node']}: {reason}", category="admin", site=site)

    def plan_outage(self, admin, site: str, hours: int, reason: str = "") -> None:
        """Say that a site will be without contact, for example while its server is moved. It only keeps the alarm about the site quiet.
        The doors, their limits and the warnings about stopped cards are as always. 0 hours ends it."""
        s = self._server(site)
        if self.is_issuer(admin) or not self.place_in_scope(admin, site):
            raise LookupError("No such site")
        if not 0 <= hours <= PLANNED_HOURS:
            raise ValueError(f"A planned outage lasts 1 to {PLANNED_HOURS} hours")
        reason = " ".join((reason or "").split())
        if hours and len(reason) < 5:
            raise ValueError("Say briefly why the site will be without contact")
        self._contact_of(s)["planned"] = {"until": now() + dt.timedelta(hours=hours), "reason": reason[:200], "by": admin.username} if hours else None
        self.log(admin.username, "planned outage" if hours else "planned outage ended", f"{site}, {hours} hours: {reason}" if hours else site, category="admin", site=site)

    def planned(self, s: dict) -> dict | None:
        """The planned outage that goes on now."""
        p = self._contact_of(s)["planned"]
        return p if p and p["until"] > now() else None

    # ---- the watch
    def watch_sites(self) -> None:
        """Every minute: put it in the log, and so on the log server, when a site is lost or comes back, and when a card that was
        stopped can still open doors there. Each thing is said once. Those who chose it also get a mail (site_alarm.py)."""
        for s in [s for s in self.sites if s.get("public_key") and s["last_sync"]]:
            with self._lock:
                c, state = self._contact_of(s), self.site_state_now(s, self._watch_from)
                if state in TROUBLE and state != c["announced"] and not self.planned(s):
                    self.log("system", f"a site is {state}", f"{s['name']}, {s['node']}: last contact {s['last_seen']:%Y-%m-%d %H:%M} UTC", category="system", result="failed", site=s["name"])
                    c["announced"] = state
                    self._queue_alarm(s, "lost", state)
                elif state == "online" and c["announced"] != "online":
                    self.log("system", "a site is back", f"{s['name']}, {s['node']}: it has everything", category="system", site=s["name"])
                    c["announced"] = "online"
                    self._queue_alarm(s, "back")
                new = [x for x in self.unreached(s) if x["card_ref"] not in c["warned"]]
                for x in new:
                    c["warned"].append(x["card_ref"])
                    self.log("system", "a stopped card can still open doors", f"{s['name']} has no contact. Card {x['card_no']}, {len(x['doors'])} doors, until {x['until']:%Y-%m-%d %H:%M} UTC at the latest",
                             category="system", result="failed", site=s["name"])
                if new:
                    self._queue_alarm(s, "cards", cards=len(new), until=max(x["until"] for x in new))

    # ---- for the page
    def site_status(self, admin) -> list[dict]:
        """Every server at the admin's sites, with all that the page shows."""
        out = []
        for s in (s for s in self.sites if self.place_in_scope(admin, s["name"])):
            v = {**self.server_view(s), "last_seen": s.get("last_seen"), "attached": bool(s.get("public_key")), "limits": [], "open": [], "stops": [], "planned": None}
            if s.get("public_key"):
                c = self._contact_of(s)
                made = c["packaged_at"] or s["last_sync"]
                hours = {}
                for d in (d for d in self.doors if self.site_of(d["place"]) == s["name"]):
                    hours.setdefault(d["max_offline_hours"], []).append(d["name"])
                v.update(limits=[{"hours": h, "doors": n, "stops_at": made and made + dt.timedelta(hours=h), "stopped": not made or now() >= made + dt.timedelta(hours=h)} for h, n in sorted(hours.items())],
                         open=[{**x, "person": self.name(x["person_id"]) if x["person_id"] else None} for x in self.unreached(s)], planned=self.planned(s),
                         stops=[{**x, "what": self._stopped_name(x["kind"], x["ref"]), "person_id": self._stop_person(x)} for x in c["stops"]])
            out.append(v)
        return out

    def _stop_person(self, x: dict) -> int | None:
        """The person that a stop at a site is about."""
        if x["kind"] == "person":
            return next((p.id for p in self.people.values() if p.ref == x["ref"]), None)
        return next((c.person_id for c in self.cards if c.credential_ref == x["ref"]), None)
