"""What local staff see and do. Every change is a function in db/site_admin.sql, which checks the role and writes the log."""
from __future__ import annotations

import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .auth import Caller, admin_caller, code_hash, db, note, staff_caller
from .code import new_code

router = APIRouter(prefix="/api/site")
QR = re.compile(r"(?:^|/)([0-9A-Fa-f]{24})/?$")       # the link on a card, or only the code in it
PAGE = 200                                            # rows of a log at a time


# ------------------------------------------------------------------ status
@router.get("/status")
def status(request: Request, me: Caller = Depends(staff_caller)):
    """The connection to central, when doors stop without it, and how much the site knows."""
    with db(request) as c:
        r = c.execute("""SELECT site_connection() AS connection, (SELECT site_name FROM site_link) AS site,
                                (SELECT sync_wanted FROM site_link) AS sync_wanted,
                                (SELECT count(*) FROM local_card WHERE clock_timestamp() < valid_to) AS cards,
                                (SELECT count(*) FROM local_door) AS doors,
                                (SELECT count(*) FROM local_card_block) + (SELECT count(*) FROM local_block) AS stops""").fetchone()
        # A long log takes a while to check, so only for those who can do something about it
        r["logs"] = c.execute("""SELECT first_broken_event() AS doors, first_broken_staff_event() AS staff""").fetchone() if me.role == "admin" else None
    wanted, tried = r.pop("sync_wanted"), r["connection"]["last_try"]
    with db(request) as c:
        r["sync_waiting"] = bool(wanted) and c.execute("SELECT %s::timestamptz IS NULL OR %s > %s::timestamptz AS w", (tried, wanted, tried)).fetchone()["w"]
    return r


@router.post("/sync")
def sync(request: Request, me: Caller = Depends(staff_caller)):
    """Ask the site program to call central now. The answer comes on the status page."""
    with db(request) as c:
        c.execute("SELECT ask_sync(%s)", (me.ref,))
    return {"ok": True}


# ------------------------------------------------------------------- cards
class CardIn(BaseModel):
    """A card number, or what a scanner reads from the QR code. In the body, so that it is in no address or access log."""
    text: str = Field(min_length=1, max_length=300)


@router.post("/card")
def card(body: CardIn, request: Request, me: Caller = Depends(staff_caller)):
    """Is this card in use at the site, and where was it used last? Each look-up is logged."""
    text = body.text.strip()
    qr = QR.search(text)
    with db(request) as c:
        r = c.execute("""SELECT n.card_ref, n.card_no, l.person_ref, l.valid_from, l.valid_to,
                                CASE WHEN b.card_ref IS NOT NULL THEN 'card_stopped' WHEN p.person_ref IS NOT NULL THEN 'person_stopped'
                                     WHEN l.card_ref IS NULL THEN 'ended' WHEN clock_timestamp() < l.valid_from THEN 'not_yet'
                                     WHEN clock_timestamp() >= l.valid_to THEN 'expired' ELSE 'active' END AS state
                           FROM local_card_no n LEFT JOIN local_card l USING (card_ref) LEFT JOIN local_card_block b USING (card_ref)
                           LEFT JOIN local_block p ON p.person_ref = l.person_ref
                          WHERE n.qr_ref = %s OR upper(n.card_no) = upper(%s)""", (qr[1].upper() if qr else None, text)).fetchone()
        if not r:
            note(request, me.username, "card looked up", "not in use here")
            raise HTTPException(404, "No such card in use at this site. Do not let the person in with it")
        r["used"] = c.execute("""SELECT e.event_at, e.result, COALESCE(d.name, e.door_ref::text) AS door FROM site_event e LEFT JOIN local_door d USING (door_ref)
                                  WHERE e.card_ref = %s ORDER BY e.seq DESC LIMIT 5""", (r["card_ref"],)).fetchall()
    note(request, me.username, "card looked up", r["card_no"])
    r["mine"] = _own(request, me, r.pop("person_ref"))
    return r


def _own(request: Request, me: Caller, person: UUID | None) -> bool:
    """Is it the caller's own? Then the page offers nothing. The database refuses it as well."""
    with db(request) as c:
        return c.execute("SELECT person_ref = %s AS own FROM staff_now WHERE staff_ref = %s", (person, me.ref)).fetchone()["own"] is True


# ------------------------------------------------------------------- stops
@router.get("/stops")
def stops(request: Request, me: Caller = Depends(staff_caller)):
    """Everything stopped at this site, the newest first. What central stopped is not here."""
    with db(request) as c:
        return c.execute("""SELECT 'card' AS kind, b.card_ref AS ref, COALESCE(n.card_no, '?') AS cards, b.reason, b.made_by, b.blocked_at
                              FROM local_card_block b LEFT JOIN local_card_no n USING (card_ref)
                            UNION ALL
                            SELECT 'person', b.person_ref, COALESCE((SELECT string_agg(n.card_no, ', ' ORDER BY n.card_no) FROM local_card l JOIN local_card_no n USING (card_ref)
                                    WHERE l.person_ref = b.person_ref), 'no card in use'), b.reason, b.made_by, b.blocked_at FROM local_block b
                            ORDER BY blocked_at DESC""").fetchall()


class StopIn(BaseModel):
    """kind person stops every card of the holder at this site."""
    card: UUID
    kind: Literal["card", "person"]
    reason: str = Field(min_length=5, max_length=200)


class LiftIn(BaseModel):
    """ref is the card's or the person's, as in the list."""
    kind: Literal["card", "person"]
    ref: UUID
    reason: str = Field(min_length=5, max_length=200)


@router.post("/stops")
def stop(body: StopIn, request: Request, me: Caller = Depends(staff_caller)):
    """Counts at the next door. A person only by an admin."""
    sql = {"card": "SELECT stop_card(%s, %s, %s)", "person": "SELECT stop_person(%s, %s, %s)"}[body.kind]
    with db(request) as c:
        c.execute(sql, (me.ref, body.card, body.reason))
    return {"ok": True}


@router.post("/stops/lift")
def lift(body: LiftIn, request: Request, me: Caller = Depends(admin_caller)):
    """Take back a stop that was made here. It gives no access that central has not given."""
    sql = {"card": "SELECT lift_card_stop(%s, %s, %s)", "person": "SELECT lift_person_stop(%s, %s, %s)"}[body.kind]
    with db(request) as c:
        c.execute(sql, (me.ref, body.ref, body.reason))
    return {"ok": True}


# -------------------------------------------------------------------- logs
@router.get("/events")
def events(request: Request, before: int | None = None, refused: bool = False, me: Caller = Depends(admin_caller)):
    """What the doors answered, the newest first. refused leaves out everything that opened."""
    if before is None:
        note(request, me.username, "door log opened")
    with db(request) as c:
        return c.execute("""SELECT e.seq, e.event_at, COALESCE(d.name, e.door_ref::text) AS door, d.place, n.card_no, e.result
                              FROM site_event e LEFT JOIN local_door d USING (door_ref) LEFT JOIN local_card_no n USING (card_ref)
                             WHERE (%(b)s::bigint IS NULL OR e.seq < %(b)s) AND NOT (%(r)s AND e.result = 'allow')
                             ORDER BY e.seq DESC LIMIT %(n)s""", {"b": before, "r": refused, "n": PAGE}).fetchall()


@router.get("/log")
def staff_log(request: Request, before: int | None = None, me: Caller = Depends(admin_caller)):
    """What staff did at this site, the newest first."""
    if before is None:
        note(request, me.username, "staff log opened")
    with db(request) as c:
        return c.execute("""SELECT seq, event_at, who, what, detail FROM staff_event WHERE (%(b)s::bigint IS NULL OR seq < %(b)s)
                             ORDER BY seq DESC LIMIT %(n)s""", {"b": before, "n": PAGE}).fetchall()


# ------------------------------------------------------------------- staff
@router.get("/staff")
def staff(request: Request, me: Caller = Depends(admin_caller)):
    """Who may sign in here. Central decides, so nothing on the list can be changed at the site."""
    with db(request) as c:
        return c.execute("""SELECT s.staff_ref, s.username, s.role, s.valid_to, k.last_used, k.staff_ref IS NOT NULL AS passkey,
                                   s.person_ref = (SELECT person_ref FROM staff_now WHERE staff_ref = %s) AS mine
                              FROM staff_now s LEFT JOIN staff_passkey k USING (staff_ref) ORDER BY s.username""", (me.ref,)).fetchall()


class CodeIn(BaseModel):
    """The ID document that was checked, in person."""
    id_check: Literal["passport", "national_id", "driving_licence"]


@router.post("/staff/{ref}/code")
def code(ref: UUID, body: CodeIn, request: Request, me: Caller = Depends(admin_caller)):
    """A one-time code for a passkey here. Shown once; only its hash is stored."""
    new = new_code()
    with db(request) as c:
        c.execute("SELECT add_staff_code(%s, %s, %s, %s)", (me.ref, ref, code_hash(new), body.id_check))
    return {"code": new, "minutes": 30}
