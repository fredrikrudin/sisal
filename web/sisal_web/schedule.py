"""The issuing schedule: a timetable for a day or a week when many people get their card. An option: a card can always be issued
without a time.

    Schedule    an admin sets the days, when the desk opens and closes, breaks and lunch, and the usual minutes for each person.
                An issuer cannot change it.
    Booking     the staff at the desk, issuers and admins, place each person by hand in a time of 5, 10 or 15 minutes. Nobody is
                placed automatically, and nobody books their own.
    Invitation  an e-mail with the time and a calendar entry (mailer.send_invitation), only when the desk asks for it.

ScheduleRules is mixed into DemoRepo. db/issuing_schedule.sql has the same rules for the database. A schedule belongs to one
site, and only people whose home site it is can be booked there, since that site handles their cards. Guests are not booked:
their visit already says when they come. Bookings are deleted KEEP_SCHEDULE days after the last day.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("Europe/Stockholm")
SLOTS = (5, 10, 15)                       # minutes for each person; every time starts on a multiple of five
BREAKS = ("break", "lunch")
MAX_DAYS, MAX_BREAKS, MAX_SENDS = 31, 6, 5
AHEAD = 366                               # how many days ahead a schedule can be made
KEEP_SCHEDULE = 30                        # days after the last day until a schedule and its bookings are deleted
WEEK_STARTS = {"monday": 0, "saturday": 5, "sunday": 6}      # what policy["week_start"] can be, as date.weekday()
now = lambda: datetime.now(timezone.utc)


@dataclass
class Booking:
    """One person's time. The e-mail address is encrypted; use DemoRepo.booking_email()."""
    id: int
    ref: str
    person_id: int
    day: date
    start: time                           # local time
    minutes: int                          # 5, 10 or 15
    booked_by: int                        # person id
    email_enc: bytes | None = None
    done_at: datetime | None = None       # got the card, or the desk ticked it off
    invite: str | None = None             # how the last invitation went: 'sending' | 'sent' | 'failed' | 'not_set_up'
    invited_to: tuple | None = None       # (day, start, minutes, place) in the last one that was sent, to see when it is out of date
    sends: int = 0                        # also the number of the version in the calendar entry


@dataclass
class Schedule:
    """The days are open at the same hours. Another desk, or a day with other hours, gets a schedule of its own."""
    id: int
    name: str
    site: str
    place: str                            # where to come; in the invitation
    days: list[date]
    opens: time
    closes: time
    breaks: list[dict]                    # {"kind": 'break' | 'lunch', "start": time, "end": time}, in order
    slot_minutes: int                     # the usual length, which the desk can change for each person
    created_by: int                       # person id
    bookings: list[Booking] = field(default_factory=list)


def minute(t: time) -> int:
    """Minutes since midnight."""
    return t.hour * 60 + t.minute


def fits(v: dict, start: time, minutes: int) -> bool:
    """Is the desk open the whole time, with no break in it? v holds opens, closes and breaks."""
    a, z = minute(start), minute(start) + minutes
    return minute(v["opens"]) <= a and z <= minute(v["closes"]) and not any(a < minute(b["end"]) and minute(b["start"]) < z for b in v["breaks"])


def week_number(day: date, week_start: str = "monday") -> int:
    """The number of the week. Week 1 is the first with at least four days in the new year, so the fourth day of a week decides
    which year it belongs to. From Monday this is the Swedish number (ISO 8601). lib/timetable.ts has the same rule."""
    fourth = day - timedelta(days=(day.weekday() - WEEK_STARTS[week_start]) % 7) + timedelta(days=3)
    return (fourth.timetuple().tm_yday - 1) // 7 + 1


class ScheduleRules:
    """Mixed into DemoRepo, whose data it uses."""

    def init_schedules(self) -> None:
        """Called by DemoRepo.__init__()."""
        self.schedules: list[Schedule] = []

    # ---- the timetable
    def schedules_for(self, admin) -> list[Schedule]:
        """Schedules at the admin's sites where the option is on, by first day."""
        return sorted((s for s in self.schedules if self.place_in_scope(admin, s.site) and self.policy_for(s.site)["issuing_schedule"]),
                      key=lambda s: (s.days[0], s.opens, s.id))

    def schedule(self, schedule_id: int, admin) -> Schedule:
        """One schedule at a site this admin works with. Raises LookupError."""
        s = next((s for s in self.schedules_for(admin) if s.id == schedule_id), None)
        if not s:
            raise LookupError("No such schedule")
        return s

    def _may_plan(self, admin) -> None:
        """The hours are for admins. Issuers place people in them."""
        if self.is_issuer(admin):
            raise PermissionError("Only an admin can set the schedule. You can place people in it")

    def _checked_schedule(self, site: str, name: str, place: str, days: list[date], opens: time, closes: time,
                          breaks: list[dict], slot_minutes: int) -> dict:
        """The values for a schedule, cleaned. Raises ValueError. Links are refused in the texts, since they go in a mail."""
        from .repo import clean_mail_text
        name, place = clean_mail_text(name, "The name"), clean_mail_text(place, "The place")
        if not 2 <= len(name) <= 60 or len(place) > 100:
            raise ValueError("Give the schedule a name of 2 to 60 letters, and a place of at most 100")
        days = sorted(set(days))
        if not 1 <= len(days) <= MAX_DAYS:
            raise ValueError(f"Choose 1 to {MAX_DAYS} days")
        if slot_minutes not in SLOTS:
            raise ValueError("Choose 5, 10 or 15 minutes for each person")
        flat = lambda t: t.replace(second=0, microsecond=0, tzinfo=None)
        opens, closes = flat(opens), flat(closes)
        if opens >= closes:
            raise ValueError("The desk must open before it closes")
        if len(breaks) > MAX_BREAKS:
            raise ValueError(f"At most {MAX_BREAKS} breaks a day")
        breaks = sorted(({"kind": b["kind"], "start": flat(b["start"]), "end": flat(b["end"])} for b in breaks), key=lambda b: b["start"])
        at = opens
        for b in breaks:
            if b["kind"] not in BREAKS:
                raise ValueError("Choose break or lunch")
            if not at <= b["start"] < b["end"] <= closes:
                raise ValueError("Breaks must be within the opening hours, end after they start, and not overlap")
            at = b["end"]
        if any(t.minute % 5 for t in (opens, closes, *(b[k] for b in breaks for k in ("start", "end")))):
            raise ValueError("Use times that end in 0 or 5")
        v = {"name": name, "place": place or site, "days": days, "opens": opens, "closes": closes, "breaks": breaks, "slot_minutes": slot_minutes}
        if not any(fits(v, time(m // 60, m % 60), slot_minutes) for m in range(minute(opens), minute(closes), 5)):
            raise ValueError("There is no room for anyone between the breaks")
        return v

    def save_schedule(self, admin, site: str, schedule_id: int | None = None, **values) -> Schedule:
        """An admin makes a schedule, or changes one. A change is refused when somebody's booked time would no longer exist: move them
        first, so that nobody comes to a desk that is closed. Invitations that a change makes out of date are marked."""
        from .repo import today
        self._may_plan(admin)
        with self._lock:
            old = self.schedule(schedule_id, admin) if schedule_id is not None else None
            site = old.site if old else site
            if site not in self.site_names(admin):
                raise LookupError("No such site")
            if not self.policy_for(site)["issuing_schedule"]:
                raise PermissionError("Schedules are turned off at this site")
            v = self._checked_schedule(site, **values)
            if any(d not in (old.days if old else ()) and not 0 <= (d - today()).days <= AHEAD for d in v["days"]):
                raise ValueError("Choose days from today and at most a year ahead")
            if not old:
                s = Schedule(self.next_id(), site=site, created_by=admin.person_id, **v)
                self.schedules.append(s)
                self.log(admin.username, "issuing schedule made", self._schedule_text(s), site=site)
                return s
            lost = sum(b.day not in v["days"] or not fits(v, b.start, b.minutes) for b in old.bookings)
            if lost:
                raise ValueError(f"{lost} booked {'time does' if lost == 1 else 'times do'} not fit the new hours. Move or remove {'it' if lost == 1 else 'them'} first")
            for k, x in v.items():
                setattr(old, k, x)
            self.log(admin.username, "issuing schedule changed", self._schedule_text(old), site=site)
            return old

    @staticmethod
    def _schedule_text(s: Schedule) -> str:
        """For the log: numbers and hours, not the name, which is free text."""
        return f"schedule {s.id}: {s.days[0]} to {s.days[-1]}, {s.opens:%H:%M} to {s.closes:%H:%M}, {s.slot_minutes} minutes"

    def delete_schedule(self, admin, schedule_id: int) -> tuple[Schedule, list[Booking]]:
        """Delete a schedule and its bookings. Returns it, and those who should be told that their time is cancelled."""
        self._may_plan(admin)
        with self._lock:
            s = self.schedule(schedule_id, admin)
            self.schedules.remove(s)
            self.log(admin.username, "issuing schedule deleted", f"schedule {s.id}, {len(s.bookings)} booked", site=s.site)
            return s, [b for b in s.bookings if self.must_cancel(b)]

    # ---- people in the timetable
    def booking(self, s: Schedule, booking_id: int) -> Booking:
        """One booking in the schedule. Raises LookupError."""
        b = next((b for b in s.bookings if b.id == booking_id), None)
        if not b:
            raise LookupError("No such booking")
        return b

    def booking_email(self, b: Booking) -> str | None:
        """The address for the invitation, decrypted."""
        return self.keys.active.decrypt_str(b.email_enc, f"issuing_booking.email_enc:{b.ref}") if b.email_enc else None

    @staticmethod
    def booking_starts(b: Booking) -> datetime:
        """The time as a moment, in UTC."""
        return datetime.combine(b.day, b.start, LOCAL).astimezone(timezone.utc)

    def _free(self, s: Schedule, day: date, start: time, minutes: int, but: Booking | None = None) -> None:
        """Raises ValueError unless the desk is open then, the time is not over, and nobody else has any part of it."""
        if minutes not in SLOTS:
            raise ValueError("Choose 5, 10 or 15 minutes")
        if start != time(start.hour, start.minute // 5 * 5):
            raise ValueError("Use a time that ends in 0 or 5")
        if day not in s.days or not fits(vars(s), start, minutes):
            raise ValueError("The desk is not open all that time")
        if datetime.combine(day, start, LOCAL) + timedelta(minutes=minutes) <= now():
            raise ValueError("That time has passed")
        a = minute(start)
        if any(b.day == day and b is not but and a < minute(b.start) + b.minutes and minute(b.start) < a + minutes for b in s.bookings):
            raise ValueError("That time is taken")

    def _set_booking_email(self, b: Booking, email: str | None) -> None:
        """Save a cleaned address, encrypted."""
        b.email_enc = self.keys.active.encrypt(email, f"issuing_booking.email_enc:{b.ref}") if email else None

    def book(self, admin, schedule_id: int, person_id: int, day: date, start: time, email: str | None = None,
             minutes: int | None = None) -> Booking:
        """Place a person in a free time, of the usual length unless another is given. One coming time per person, whatever the schedule."""
        from .repo import clean_email
        with self._lock:
            s, p = self.schedule(schedule_id, admin), self.people.get(person_id)
            if not p or not self.in_scope(admin, person_id):
                raise LookupError("No such person")
            if p.home_site != s.site:
                raise ValueError(f"The person belongs to {p.home_site}, which handles their card")
            if p.kind == "guest":
                raise ValueError("A guest gets the card when they arrive. Use Guests")
            if p.blocked:
                raise PermissionError("The person is blocked")
            if (at := self.next_booking(person_id)):
                raise ValueError(f"The person already has a time: {at[1].day} at {at[1].start:%H:%M}")
            email = clean_email(email, "the person")
            minutes = minutes or s.slot_minutes
            self._free(s, day, start, minutes)
            b = Booking(self.next_id(), str(uuid.uuid4()), person_id, day, start, minutes, admin.person_id)
            self._set_booking_email(b, email)
            s.bookings.append(b)
            self.log(admin.username, "time booked for a card", f"person {person_id}, schedule {s.id}, {day} {start:%H:%M}", site=s.site)
            return b

    def change_booking(self, admin, schedule_id: int, booking_id: int, day: date, start: time, email: str | None,
                       minutes: int | None = None) -> tuple[Schedule, Booking, Booking | None]:
        """Move a person to another free time, or change the length or the address. The last value is the booking as it was, when the old
        address has an invitation that must be cancelled."""
        from .repo import clean_email
        with self._lock:
            s = self.schedule(schedule_id, admin)
            b = self.booking(s, booking_id)
            if b.done_at:
                raise ValueError("The person has already been here")
            email = clean_email(email, "the person")
            minutes = minutes or b.minutes
            if (day, start, minutes) != (b.day, b.start, b.minutes):
                self._free(s, day, start, minutes, b)
            old = replace(b)
            other = email != self.booking_email(b)
            b.day, b.start, b.minutes = day, start, minutes
            if other:
                self._set_booking_email(b, email)
                b.invite = b.invited_to = None
            self.log(admin.username, "booked time changed", f"person {b.person_id}, schedule {s.id}, {day} {start:%H:%M}", site=s.site)
            return s, b, old if other and self.must_cancel(old) else None

    def remove_booking(self, admin, schedule_id: int, booking_id: int) -> tuple[Schedule, Booking]:
        """Free the time. Ask must_cancel() whether the person should be told."""
        with self._lock:
            s = self.schedule(schedule_id, admin)
            b = self.booking(s, booking_id)
            s.bookings.remove(b)
            self.log(admin.username, "booked time removed", f"person {b.person_id}, schedule {s.id}", site=s.site)
            return s, b

    def tick_booking(self, admin, schedule_id: int, booking_id: int, done: bool) -> Booking:
        """The desk ticks off somebody who has been here, or takes it back. A handed-over card does it by itself."""
        with self._lock:
            s = self.schedule(schedule_id, admin)
            b = self.booking(s, booking_id)
            b.done_at = (b.done_at or now()) if done else None
            self.log(admin.username, "booked time ticked off" if done else "booked time opened again", f"person {b.person_id}, schedule {s.id}", site=s.site)
            return b

    def _card_received(self, person_id: int) -> None:
        """After a hand-over: tick off the person's time, unless another card of theirs is still on its way."""
        if any(c.status in ("ordered", "approved", "produced") for c in self.cards_of(person_id)):
            return
        for s in self.schedules:
            for b in s.bookings:
                if b.person_id == person_id and not b.done_at:
                    b.done_at = now()

    def next_booking(self, person_id: int) -> tuple[Schedule, Booking] | None:
        """The person's coming time, or the one going on now."""
        hits = [(s, b) for s in self.schedules for b in s.bookings if b.person_id == person_id and not b.done_at
                and self.booking_starts(b) + timedelta(minutes=b.minutes) > now()]
        return min(hits, key=lambda x: self.booking_starts(x[1]), default=None)

    def without_time(self, admin, s: Schedule) -> list:
        """Cards on their way to people at the site who have no time yet: whom the desk may want to place."""
        return [c for c in self.cards if c.status in ("ordered", "approved", "produced") and self.people[c.person_id].kind != "guest"
                and self.people[c.person_id].home_site == s.site and not self.people[c.person_id].blocked and not self.next_booking(c.person_id)]

    # ---- the invitation
    def invite_state(self, s: Schedule, b: Booking) -> str:
        """'none', 'sending', 'sent', 'failed', 'not_set_up', or 'outdated' when the time or place has changed since."""
        if b.invited_to and b.invited_to != (b.day, b.start, b.minutes, s.place) and b.invite == "sent":
            return "outdated"
        return b.invite or "none"

    def must_cancel(self, b: Booking) -> bool:
        """Does the person have an invitation to a time that has not come yet?"""
        return b.invited_to is not None and not b.done_at and datetime.combine(*b.invited_to[:2], LOCAL) > now()

    def start_invitation(self, admin, schedule_id: int, booking_id: int) -> tuple[Schedule, Booking]:
        """Check that an invitation may be sent, and note that it is on its way. mailer.send_invitation() sends it."""
        with self._lock:
            s = self.schedule(schedule_id, admin)
            b = self.booking(s, booking_id)
            if not b.email_enc:
                raise ValueError("Write an e-mail address first")
            if b.done_at or self.booking_starts(b) <= now():
                raise ValueError("The time has passed, or the person has already been here")
            if self.people[b.person_id].blocked:
                raise PermissionError("The person is blocked")
            if b.invite == "sending":
                raise ValueError("The invitation is already on its way")
            if b.sends >= MAX_SENDS:
                raise PermissionError(f"This person has been sent {MAX_SENDS} mails about the time. Call them instead")
            b.invite, b.sends = "sending", b.sends + 1
            self.log(admin.username, "invitation sent", f"person {b.person_id}, schedule {s.id}", site=s.site)
            return s, b

    def delete_old_schedules(self) -> int:
        """Delete schedules and their bookings KEEP_SCHEDULE days after the last day. main.py runs it every hour."""
        from .repo import today
        with self._lock:
            old = [s for s in self.schedules if (today() - s.days[-1]).days > KEEP_SCHEDULE]
            self.schedules = [s for s in self.schedules if s not in old]
        if old:
            self.log("system", "old issuing schedules deleted", f"{len(old)} schedules", category="system")
        return len(old)
