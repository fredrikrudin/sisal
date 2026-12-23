"""The issuing schedule on the admin host: admins plan the hours, the desk places people in them and
sends invitations. The rules are in ../schedule.py."""
from datetime import date, time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import mailer
from ..deps import Caller, admin_caller, full_admin_caller
from ..repo import now, today
from ..schedule import BREAKS, MAX_BREAKS, MAX_DAYS, MAX_SENDS, SLOTS

router = APIRouter(prefix="/api/admin/schedules")


def _run(fn):
    """Runs a rule, and turns its errors into HTTP codes."""
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _head(s):
    """A schedule for the list, without people."""
    return {"id": s.id, "name": s.name, "site": s.site, "place": s.place, "days": [d.isoformat() for d in s.days],
            "opens": f"{s.opens:%H:%M}", "closes": f"{s.closes:%H:%M}", "slot_minutes": s.slot_minutes,
            "breaks": [{"kind": b["kind"], "start": f"{b['start']:%H:%M}", "end": f"{b['end']:%H:%M}"} for b in s.breaks],
            "booked": len(s.bookings), "done": sum(b.done_at is not None for b in s.bookings)}


def _card(c):
    """The card a person waits for."""
    return {"id": c.id, "card_no": c.card_no, "status": c.status, "design": c.design}


def _full(r, s, admin):
    """A schedule with the people in it, and the cards of people who have no time yet."""
    def booking(b):
        card = next((c for c in reversed(r.cards_of(b.person_id)) if c.status in ("ordered", "approved", "produced")), None)
        p = r.people[b.person_id]
        return {"id": b.id, "person_id": b.person_id, "name": r.name(b.person_id), "blocked": p.blocked, "day": b.day.isoformat(), "start": f"{b.start:%H:%M}", "minutes": b.minutes,
                "email": r.booking_email(b), "done": b.done_at is not None, "passed": r.booking_starts(b) <= now(),
                "invite": r.invite_state(s, b), "may_invite": b.sends < MAX_SENDS, "card": _card(card) if card else None}
    return {**_head(s), "week_start": r.policy["week_start"], "may_plan": not r.is_issuer(admin),
            "bookings": [booking(b) for b in sorted(s.bookings, key=lambda b: (b.day, b.start))],
            "waiting": [{"person_id": c.person_id, "name": r.name(c.person_id), "card": _card(c)} for c in r.without_time(admin, s)],
            "mail_set_up": bool(r.smtp_for(s.site).get("host")), "today": today().isoformat()}


@router.get("")
def schedules(request: Request, c: Caller = Depends(admin_caller)):
    """The schedules at the admin's sites, and the sites where one can be made."""
    r = request.app.state.repo
    return {"schedules": [_head(s) for s in r.schedules_for(c.account)], "today": today().isoformat(), "week_start": r.policy["week_start"], "slot_choices": SLOTS, "may_plan": not r.is_issuer(c.account),
            "sites": [s for s in r.site_names(c.account) if r.policy_for(s)["issuing_schedule"]]}


class BreakIn(BaseModel):
    """A break or lunch, the same every day."""
    kind: str = Field(max_length=10, description=" or ".join(BREAKS))
    start: time
    end: time


class ScheduleIn(BaseModel):
    """The limits are checked in ScheduleRules.save_schedule(). site counts only for a new schedule."""
    name: str = Field(max_length=100)
    site: str = Field(max_length=60)
    place: str = Field(default="", max_length=200)        # empty = the site
    days: list[date] = Field(max_length=MAX_DAYS)
    opens: time
    closes: time
    breaks: list[BreakIn] = Field(default=[], max_length=MAX_BREAKS)
    slot_minutes: int


@router.post("")
def add_schedule(body: ScheduleIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Make a schedule."""
    r = request.app.state.repo
    return _full(r, _run(lambda: r.save_schedule(c.account, **body.model_dump())), c.account)


@router.get("/{schedule_id}")
def schedule(schedule_id: int, request: Request, c: Caller = Depends(admin_caller)):
    """The timetable with names. The look-up is logged."""
    r = request.app.state.repo
    return _full(r, _run(lambda: r.schedule(schedule_id, c.account)), c.account)


@router.post("/{schedule_id}")
def change_schedule(schedule_id: int, body: ScheduleIn, request: Request, c: Caller = Depends(full_admin_caller)):
    """Change the days, the hours or the place. Refused when a booked time would no longer exist."""
    r = request.app.state.repo
    return _full(r, _run(lambda: r.save_schedule(c.account, schedule_id=schedule_id, **body.model_dump())), c.account)


@router.delete("/{schedule_id}")
def delete_schedule(schedule_id: int, request: Request, tasks: BackgroundTasks, c: Caller = Depends(full_admin_caller)):
    """Delete the schedule. Everyone who has an invitation gets a mail that the time is cancelled."""
    r = request.app.state.repo
    s, told = _run(lambda: r.delete_schedule(c.account, schedule_id))
    for b in told:
        tasks.add_task(mailer.cancel_invitation, r, s, b)
    return {"ok": True, "told": len(told)}


class TimeIn(BaseModel):
    """A time in the timetable, and the address for an invitation. invite sends it at once."""
    day: date
    start: time
    minutes: int | None = None                            # empty = the usual length, or as before
    email: str | None = Field(default=None, max_length=254)
    invite: bool = False


class BookingIn(TimeIn):
    """The person to place there."""
    person_id: int


def _invite(r, tasks, admin, schedule_id, booking_id):
    """Send the invitation after the answer, so that a slow mail server never holds up the desk."""
    s, b = _run(lambda: r.start_invitation(admin, schedule_id, booking_id))
    tasks.add_task(mailer.send_invitation, r, s, b)


@router.post("/{schedule_id}/bookings")
def book(schedule_id: int, body: BookingIn, request: Request, tasks: BackgroundTasks, c: Caller = Depends(admin_caller)):
    """Place a person in a free time."""
    r = request.app.state.repo
    if body.invite and not (body.email or "").strip():
        raise HTTPException(400, "Write an e-mail address first")
    b = _run(lambda: r.book(c.account, schedule_id, body.person_id, body.day, body.start, body.email, body.minutes))
    if body.invite and r.booking_starts(b) > now():       # no invitation to a time that has begun
        _invite(r, tasks, c.account, schedule_id, b.id)
    return _full(r, r.schedule(schedule_id, c.account), c.account)


@router.post("/{schedule_id}/bookings/{booking_id}")
def change_booking(schedule_id: int, booking_id: int, body: TimeIn, request: Request, tasks: BackgroundTasks, c: Caller = Depends(admin_caller)):
    """Move the person, or change the address."""
    r = request.app.state.repo
    if body.invite and not (body.email or "").strip():
        raise HTTPException(400, "Write an e-mail address first")
    s, _, old = _run(lambda: r.change_booking(c.account, schedule_id, booking_id, body.day, body.start, body.email, body.minutes))
    if old:
        tasks.add_task(mailer.cancel_invitation, r, s, old)
    if body.invite:
        _invite(r, tasks, c.account, schedule_id, booking_id)
    return _full(r, s, c.account)


@router.delete("/{schedule_id}/bookings/{booking_id}")
def remove_booking(schedule_id: int, booking_id: int, request: Request, tasks: BackgroundTasks, c: Caller = Depends(admin_caller)):
    """Free the time. The person gets a mail if they had an invitation."""
    r = request.app.state.repo
    s, b = _run(lambda: r.remove_booking(c.account, schedule_id, booking_id))
    tasks.add_task(mailer.cancel_invitation, r, s, b)
    return _full(r, s, c.account)


class DoneIn(BaseModel):
    """False takes the tick back."""
    done: bool


@router.post("/{schedule_id}/bookings/{booking_id}/done")
def tick(schedule_id: int, booking_id: int, body: DoneIn, request: Request, c: Caller = Depends(admin_caller)):
    """Tick off somebody who has been here. A handed-over card does it by itself."""
    r = request.app.state.repo
    _run(lambda: r.tick_booking(c.account, schedule_id, booking_id, body.done))
    return _full(r, r.schedule(schedule_id, c.account), c.account)
