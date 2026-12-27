"""The alarm by e-mail about site servers: an option that an admin turns on, and chooses who gets it.

SiteAlarm is mixed into DemoRepo. watch_sites() in site_offline.py says what has happened, this file decides who is told, and
mailer.send_site_alarms() sends it. In the database: db/site_alarm.sql.

    Two lists    One for every site, set by admins of every site, and one more for each site, set by the site's own admins. A site's list
                 is in addition to the first one, so a site's admin can never keep an alarm from those who look after every site.
    Off          at the start, and until somebody has written an address and turned it on. The security log gets everything either way.
    What         "after" says when a lost site is worth a mail: offline (15 minutes) or down (4 hours). A site that does not get up to
                 date, or that waits to be let in, always is. "cards": stopped cards that can still open doors. "back": the site is back,
                 for those who were told that it was lost.
    Again        A mail that could not be sent is tried again after 1, 5, 15 and 60 minutes. Then SISAL gives up, and logs that.

The addresses are encrypted, and are never in a log. The mail never names a person or a card, since mail can be read by others."""
from __future__ import annotations

import datetime as dt
import json

from .site_link import now

AFTER = ("offline", "down")                # when a lost site is worth a mail
MAX_RECIPIENTS = 10
PAUSES = [dt.timedelta(minutes=m) for m in (1, 5, 15, 60)]      # before each new try. As in next_site_alarm() in the database
OFF = {"enabled": False, "recipients_enc": None, "after": "offline", "cards": True, "back": True}
EVERY = ""                                 # the key of the list for every site


class SiteAlarm:
    """Mixed into DemoRepo."""

    def init_site_alarm(self) -> None:
        """Called by DemoRepo.__init__()."""
        self.site_alarm: dict[str, dict] = {}            # site, or EVERY -> settings as in OFF
        self.site_alarm_mail: list[dict] = []            # what waits to be sent, see _queue_alarm()
        self.site_alarm_told: set[tuple[str, str]] = set()     # (list, site) that has been told that the site is lost

    # ---- the setting
    def alarm_settings(self, site: str | None) -> dict:
        """One list with its addresses, for whoever may change it."""
        x = self.site_alarm.get(site or EVERY, OFF)
        return {**{k: x[k] for k in ("enabled", "after", "cards", "back")}, "recipients": self.alarm_recipients(site or EVERY)}

    def alarm_recipients(self, key: str) -> list[str]:
        """The addresses of a list, decrypted."""
        e = self.site_alarm.get(key, OFF)["recipients_enc"]
        return json.loads(self.keys.active.decrypt_str(e, self._alarm_place(key))) if e else []

    @staticmethod
    def _alarm_place(key: str) -> str:
        """Where the addresses are stored, which is part of their encryption."""
        return f"site_alarm.recipients_enc:{key or 'default'}"

    def set_alarm(self, admin, site: str | None, enabled: bool, recipients: list[str], after: str, cards: bool, back: bool) -> None:
        """Save a list. site None: the list for every site."""
        from .repo import clean_email
        self._known_site(site)
        self._own_smtp(admin, site)
        if after not in AFTER:
            raise ValueError("Choose when the alarm is sent")
        to = list({a.casefold(): a for a in (clean_email(x, "a recipient") for x in recipients) if a}.values())
        if len(to) > MAX_RECIPIENTS:
            raise ValueError(f"At most {MAX_RECIPIENTS} addresses. Use a group address for more")
        if enabled and not to:
            raise ValueError("Write at least one address to turn the alarm on")
        key = site or EVERY
        with self._lock:
            was_on = self.site_alarm.get(key, OFF)["enabled"]
            self.site_alarm[key] = {"enabled": enabled, "after": after, "cards": cards, "back": back,
                                    "recipients_enc": self.keys.active.encrypt(json.dumps(to), self._alarm_place(key)) if to else None}
            if not enabled:
                self.site_alarm_mail = [m for m in self.site_alarm_mail if m["list"] != key]
                self.site_alarm_told = {t for t in self.site_alarm_told if t[0] != key}
            elif not was_on:                             # a site that is lost already is news to a new list
                for s in self.sites:
                    if key in (EVERY, s["name"]) and s.get("contact", {}).get("announced", "online") != "online":
                        self._queue_alarm(s, "lost", s["contact"]["announced"], only=key)
        what = [f"after {'15 minutes' if after == 'offline' else '4 hours'}", *(["stopped cards"] if cards else []), *(["back again"] if back else [])]
        self.log(admin.username, "e-mail alarm about sites changed", f"{site or 'every site'}: {'on' if enabled else 'off'}, {len(to)} addresses, {', '.join(what)}", category="admin", site=site)

    # ---- what has happened
    def _queue_alarm(self, s: dict, kind: str, state: str = "", cards: int = 0, until: dt.datetime | None = None, only: str | None = None) -> None:
        """Called by watch_sites(), with the lock held. kind: lost, back or cards. only: just this list."""
        for key in (EVERY, s["name"]) if only is None else (only,):
            x, told = self.site_alarm.get(key, OFF), (key, s["name"])
            if not x["enabled"]:
                continue
            if kind == "lost":
                if state == "offline" and x["after"] == "down":
                    continue
                self.site_alarm_told.add(told)
            elif kind == "back":
                if told not in self.site_alarm_told:
                    continue
                self.site_alarm_told.discard(told)
            if kind != "lost" and not x[kind]:
                continue
            self.site_alarm_mail.append({"id": self.next_id(), "list": key, "site": s["name"], "kind": kind, "state": state, "cards": cards, "until": until,
                                         "last_seen": s["last_seen"], "at": now(), "tries": 0, "next": now()})

    # ---- the mails
    def next_alarm(self) -> tuple[str, list[dict]] | None:
        """The list whose turn it is, and everything that waits for it, so that it becomes one mail. Counts as a try at once, so that a
        mail that makes the sender crash is not tried for ever."""
        with self._lock:
            key = next((m["list"] for m in self.site_alarm_mail if m["next"] <= now()), None)
            if key is None:
                return None
            some = [m for m in self.site_alarm_mail if m["list"] == key]
            for m in some:
                m["tries"] += 1
                m["next"] = now() + PAUSES[min(m["tries"], len(PAUSES)) - 1]
            return key, [dict(m) for m in some]

    def alarm_sent(self, key: str, mails: list[dict], again: bool) -> None:
        """How it went. again: it was not sent, and is worth another try. After the last one it is dropped, and logged."""
        done = {m["id"] for m in mails if not again or m["tries"] > len(PAUSES)}
        with self._lock:
            self.site_alarm_mail = [m for m in self.site_alarm_mail if m["id"] not in done]
        if again and done:
            self.log("system", "an alarm could not be sent by e-mail", f"{key or 'every site'}: {len(done)} messages. See Sent e-mail", category="system", result="failed", site=key or None)
