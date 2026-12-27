"""E-mail about guests and consent: a ticket to the guest, a notice to the person they visit, and the consent for a card.

    ticket     to the guest: when the host pre-registers them, otherwise when the card is handed over
    notice     to the host: the guest has their card, and how long it lasts
    cancelled  to the guest: the host cancelled a visit they had a ticket for
    consent    to whoever gets a card: the full text, and a link to answer it (send_consent). With the option in
               replies.py turned on, it can also be answered by a reply
    invitation            to someone the desk has booked a time for, with a calendar entry (send_invitation, only when asked)
    invitation_cancelled  the time is removed, and so is the calendar entry
    site_alarm a site is lost or back, or a stopped card can still open doors there, to those that an admin chose (site_alarm.py)
    key_invite            to somebody who is invited to look after an API key, with a link to sign up (send_key_invite)
    key_passkey           the same, with a link to a new passkey
    key_account           to somebody who registers for API keys, to confirm the address (send_key_account)
    key_access            what an admin has let their keys do (send_key_access)
    reply      the answer to such a reply: saved, or not understood (send_reply_receipt)

Mail is sent after the answer to the browser, so a slow mail server never holds up the desk. Each site can have a mail server
of its own; the others use the default (DemoRepo.smtp_for). A failure is shown on the
visit and never stops it. The ticket helps the desk find the visit. It opens no doors and does not replace the ID check.
"""
from __future__ import annotations

import io
import re
import smtplib
import ssl
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from html import escape
from urllib.parse import quote

from . import consent, replies
from .api_keys import SCOPES, KeyHolder, KeyInvite
from .repo import Card, DemoRepo, Visit, last_day
from .schedule import LOCAL, Booking, Schedule, week_number
from .site_alarm import EVERY


class NoStartTls(Exception):
    """The server would have received the mail in plain text."""


def connect(cfg: dict, password: str | None, timeout: float = 8) -> smtplib.SMTP:
    """A signed-in connection with a verified certificate, never in plain text. The caller closes it."""
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    if cfg["security"] == "tls":
        srv = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=timeout, context=ctx)
    else:
        srv = smtplib.SMTP(cfg["host"], cfg["port"], timeout=timeout)
    try:
        if cfg["security"] != "tls":
            srv.ehlo()
            if not srv.has_extn("starttls"):
                raise NoStartTls()
            srv.starttls(context=ctx)
            srv.ehlo()
        if cfg.get("username"):
            srv.login(cfg["username"], password or "")
    except BaseException:
        srv.close()
        raise
    return srv


def build(r: DemoRepo, v: Visit, kind: str) -> EmailMessage | None:
    """The mail, or None when there is no address to send it to."""
    c, host, company = r.visit_contacts(v), r.visit_host(v), r.card_text.get("company") or "SISAL"
    guest, plate, first, last = r.name(v.person_id), r.visit_plate(v), v.first_day, last_day(v)
    days = str(first) if first == last else f"{first} to {last}"
    cfg = r.smtp_for(v.site)
    to = c["host_email"] if kind == "notice" else c["guest_email"]
    if not to:
        return None
    rows = [("When", days), ("Where", v.site)]
    if kind == "notice":
        subject, intro = f"Your guest {guest} has been given a card", f"{guest} has been given a temporary card. It works until the end of {last}."
        rows = [("Guest", guest + (f", {v.company}" if v.company else "")), *rows]
        outro = f"Sign in to acknowledge it, or to say that you do not know this guest: {r.scan_base}/user/guests" if v.host_answer is None \
            else "The card and all access stop when the visit ends."
    elif kind == "ticket":
        subject, intro = f"Your visit to {company}, {first}", f"Welcome, {guest}. Show this ticket at the desk when you arrive."
        rows += [("You are visiting", host["name"]), ("Phone to them", host["phone"]), ("Ticket", v.code)]
        outro = "Bring a passport, national ID card or driving licence. You get your card at the desk. This ticket opens no doors."
    else:
        subject, intro, outro = f"Your visit to {company} is cancelled", f"{guest}, your visit has been cancelled.", f"Questions? Call {host['name']}, {host['phone']}."
    if plate and kind != "cancelled":
        rows.append(("Parking for", plate))
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender(cfg), to, subject
    m.set_content("\n".join([intro, "", *(f"{k}: {x}" for k, x in rows), "", outro, ""]))
    table = "".join(f'<tr><td style="padding:4px 16px 4px 0;color:#5b6670">{escape(k)}</td><td style="padding:4px 0;font-weight:600">{escape(x)}</td></tr>' for k, x in rows)
    qr = '<p><img src="cid:ticket" alt="Ticket code" width="160" height="160"></p>' if kind == "ticket" else ""
    m.add_alternative(f'<div style="font-family:Arial,sans-serif;font-size:15px;color:#11181f;max-width:480px;border:1px solid #ccd3d8;border-radius:8px;overflow:hidden">'
                      f'<div style="background:#006D77;color:#fff;padding:14px 20px;font-size:18px;font-weight:700">{escape(company)}</div>'
                      f'<div style="padding:16px 20px"><p>{escape(intro)}</p><table style="border-collapse:collapse">{table}</table>{qr}<p>{escape(outro)}</p></div></div>', subtype="html")
    if kind == "ticket":
        import segno
        png = io.BytesIO()
        segno.make(v.code, error="m", micro=False).save(png, kind="png", scale=8)
        m.get_payload()[1].add_related(png.getvalue(), "image", "png", cid="<ticket>", filename="ticket.png")
    return m


def sender(cfg: dict) -> str:
    """The From field. A name with a comma or another special character is quoted, or it would be read as two addresses."""
    return str(Address(cfg.get("from_name") or "SISAL", addr_spec=cfg["from_addr"]))


def reason(e: Exception) -> str:
    """Why a mail was not sent, in SISAL's own words. The server's answer can hold the address, so it is never used."""
    for kind, text in ((NoStartTls, "The server does not offer STARTTLS"), (ssl.SSLCertVerificationError, "The server's certificate is not trusted"),
                       (smtplib.SMTPAuthenticationError, "Sign-in refused"), (smtplib.SMTPRecipientsRefused, "The server refused the recipient"),
                       (smtplib.SMTPSenderRefused, "The server refused the sender address"), (smtplib.SMTPException, "The server refused the mail"),
                       (TimeoutError, "The server did not answer in time"), (OSError, "Could not connect to the server")):
        if isinstance(e, kind):
            return text
    return "The mail could not be made"


def send(r: DemoRepo, v: Visit, kind: str) -> str:
    """Send one mail about a visit. The outcome is kept on the visit and on the page Sent e-mail: 'sent', 'failed',
    'no_address' or 'not_set_up'."""
    error = None
    try:
        if not r.smtp_for(v.site).get("host"):
            out = "not_set_up"
        elif not (m := build(r, v, kind)):
            out = "no_address"
        else:
            with connect(r.smtp_for(v.site), r.smtp_password(v.site)) as srv:
                srv.send_message(m)
            out = "sent"
    except (OSError, smtplib.SMTPException, NoStartTls, ValueError) as e:    # ssl errors are OSErrors
        out, error = "failed", reason(e)
    v.mails[kind] = out
    r.log_mail(kind, out, error, v.site)
    return out


def build_consent(r: DemoRepo, c: Card, to: str, url: str, ref: str | None = None) -> EmailMessage:
    """The consent mail: both languages in full, and the link. Opening the mail answers nothing. It never says whose card it is.

    With ref it can also be answered by a reply. The first line then marks where the reply ends and this mail begins."""
    cfg, company = r.smtp_for(r.people[c.person_id].home_site), r.card_text.get("company") or "SISAL"
    m = EmailMessage()
    m["From"], m["To"] = sender(cfg), to
    m["Subject"] = f"Samtycke för ditt kort hos {company} / Consent for your card"
    plain, html = [], []
    if ref:
        _answerable(m, r, ref)
        plain, html = [REPLY_ABOVE, ""], [f'<p style="color:#5b6670;font-size:12px">{REPLY_ABOVE}</p>']
    for lang, ask in (("sv", "Läs texten och svara här"), ("en", "Read the text and answer here")):
        t = r.consent_text(c, lang)
        plain += [t["title"].upper(), "", f"{ask}: {url}", ""]
        html.append(f'<h2 style="font-size:18px">{escape(t["title"])}</h2><p><a href="{escape(url)}" style="display:inline-block;background:#006D77;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:700">{ask}</a></p>')
        if ref:
            text, buttons = _how_to_reply(r, lang, ref)
            plain += [*text, ""]
            html.append(buttons)
        for part in (t["gdpr"], t["ssl"]):
            part["body"].append(part["note"])          # must it be ticked before the card is handed over?
            plain += [part["heading"], "", *(line for p in part["body"] for line in (p, ""))]
            html.append(f'<h3 style="font-size:15px">{escape(part["heading"])}</h3>' + "".join(f"<p>{escape(p)}</p>" for p in part["body"]))
    m.set_content("\n".join(plain))
    m.add_alternative(f'<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.5;color:#11181f;max-width:560px">{"".join(html)}</div>', subtype="html")
    return m


def send_consent(r: DemoRepo, c: Card, to: str | None, by=None, ip: str | None = None) -> str:
    """Send the consent for a card. by and ip are the admin who chose the address, see new_consent_link(). The outcome is returned as from send(), and kept on the page Sent e-mail without the address."""
    site, error = r.people[c.person_id].home_site, None
    try:
        if not r.smtp_for(site).get("host"):
            out = "not_set_up"
        elif not to:
            out = "no_address"
        else:
            m = build_consent(r, c, to, r.new_consent_link(c, by, ip), r.new_reply_ref(c, to) if r.reply_ready() else None)
            with connect(r.smtp_for(site), r.smtp_password(site)) as srv:
                srv.send_message(m)
            out = "sent"
            r.note_consent_shown(c)
    except (OSError, smtplib.SMTPException, NoStartTls, ValueError) as e:
        out, error = "failed", reason(e)
    r.log_mail("consent", out, error, site)
    return out


# ---- a consent mail that can be answered by a reply (replies.py)
REPLY_ABOVE = f"{replies.MARKER} Svara ovanför den här raden / Reply above this line {replies.MARKER[::-1]}"
REPLY = {"sv": {"intro": "Du kan också svara på det här mejlet. Skriv bara raden eller raderna du samtycker till. En del du inte nämner räknas som nej.",
                "gdpr": "Personuppgifter", "ssl": "Säkerhetsprövning", "both": "Båda delarna", "no": "Nej, eller återkalla",
                "saved": "Ditt svar är sparat med datum. Du ser det, och kan ändra det, på sidan nedan. Du kan också återkalla ditt samtycke genom att svara på det här mejlet med raden:",
                "unclear": "Vi kunde inte räkna ditt svar. Det var otydligt, för sent, eller så har du redan svarat. Inget samtycke har sparats från det. Svara på sidan nedan."},
         "en": {"intro": "You can also reply to this mail. Write only the line or lines you consent to. A part you do not mention counts as a no.",
                "gdpr": "Personal data", "ssl": "Security vetting", "both": "Both parts", "no": "No, or withdraw",
                "saved": "Your answer is saved with the date. You can see it, and change it, on the page below. You can also withdraw your consent by replying to this mail with the line:",
                "unclear": "We could not count your reply. It was unclear, too late, or you have already answered. No consent has been saved from it. Please answer on the page below."}}


def _answerable(m: EmailMessage, r: DemoRepo, ref: str) -> None:
    """The headers of a mail that can be answered: the reference in a subject of plain letters, and where replies go. The last two ask
    mail programs not to send out-of-office replies."""
    del m["Subject"]
    m["Subject"] = f"Samtycke / Consent SISAL-{ref}"
    m["Reply-To"] = r.reply_mail["address"]
    m["Auto-Submitted"], m["X-Auto-Response-Suppress"] = "auto-generated", "OOF, AutoReply"


def _how_to_reply(r: DemoRepo, lang: str, ref: str) -> tuple[list[str], str]:
    """The sentences to reply with, as text, and as HTML links that open a reply with the sentence already written."""
    t, yes = REPLY[lang], replies.YES[lang]
    choices = [(t["gdpr"], [yes["gdpr"]]), (t["ssl"], [yes["ssl"]]), (t["both"], [yes["gdpr"], yes["ssl"]]), (t["no"], [replies.NO[lang][0]])]
    to = f"mailto:{quote(r.reply_mail['address'], safe='@')}?subject={quote(f'Samtycke / Consent SISAL-{ref}')}&body="
    text = [t["intro"], "", *(f'{name}: "{lines[0]}"' for name, lines in choices if len(lines) == 1)]
    rows = "".join(f'<li style="margin:6px 0"><a href="{escape(to + quote(chr(13) + chr(10)).join(quote(x) for x in lines))}">{escape(name)}</a>: '
                   f'{" + ".join(f"&rdquo;{escape(x)}&rdquo;" for x in lines)}</li>' for name, lines in choices)
    return text, f'<p>{escape(t["intro"])}</p><ul style="padding-left:18px">{rows}</ul>'


def send_reply_receipt(r: DemoRepo, c: Card, to: str, ref: str, understood: bool) -> str:
    """Answer a reply: saved, or not counted, with a link to the page. It does not repeat the answer, so that it holds no
    personal data. The same reference is used, so that a reply to this mail can withdraw the consent."""
    site, error = r.people[c.person_id].home_site, None
    m, cfg, url = EmailMessage(), r.smtp_for(site), r.new_consent_link(c)
    try:
        m["From"], m["To"] = sender(cfg), to
        _answerable(m, r, ref)
        plain, html = [REPLY_ABOVE, ""], [f'<p style="color:#5b6670;font-size:12px">{REPLY_ABOVE}</p>']
        for lang in consent.LANGS:
            say = REPLY[lang]["saved" if understood else "unclear"] + (f' "{replies.NO[lang][1]}"' if understood else "")
            plain += [say, "", url, ""]
            html.append(f'<p>{escape(say)}</p><p><a href="{escape(url)}">{escape(r.consent_text(c, lang)["title"])}</a></p>')
        m.set_content("\n".join(plain))
        m.add_alternative(f'<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.5;color:#11181f;max-width:560px">{"".join(html)}</div>', subtype="html")
        if not cfg.get("host"):
            out = "not_set_up"
        else:
            with connect(cfg, r.smtp_password(site)) as srv:
                srv.send_message(m)
            out = "sent"
    except (OSError, smtplib.SMTPException, NoStartTls, ValueError) as e:
        out, error = "failed", reason(e)
    r.log_mail("reply", out, error, site)
    return out


def guest_consent(r: DemoRepo, person_id: int) -> None:
    """A guest has just been given a card order: send them the consent, if they gave an address."""
    v = r.open_visit(person_id)
    c = next((c for c in reversed(r.cards_of(person_id)) if c.status != "ended"), None)
    if v and c and (to := r.visit_contacts(v)["guest_email"]):
        send_consent(r, c, to)


def card_handed_over(r: DemoRepo, person_id: int) -> None:
    """After a hand-over: tell the host, and give the guest a ticket if they have none. Nothing for anyone but guests."""
    v = r.open_visit(person_id)
    if v:
        send(r, v, "notice")
        if v.mails.get("ticket") != "sent":
            send(r, v, "ticket")


# ---- the invitation to a booked time (schedule.py)
WEEKDAYS = {"sv": ("måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"),
            "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")}
INVITE = {"sv": {"title": "Tid för att få ditt kort", "intro": "Du har fått en tid för att få ditt kort hos {company}.", "when": "När", "where": "Var", "at": "kl.", "week": "vecka",
                 "bring": "Ta med pass, nationellt id-kort eller körkort. Kom gärna några minuter före.", "off_title": "Din tid är avbokad",
                 "off": "Din tid för att få ditt kort hos {company} är avbokad. Du behöver inte komma."},
          "en": {"title": "Your time to get your card", "intro": "You have been given a time to get your card at {company}.", "when": "When", "where": "Where", "at": "at", "week": "week",
                 "bring": "Bring a passport, national ID card or driving licence. Please come a few minutes early.", "off_title": "Your time is cancelled",
                 "off": "Your time to get your card at {company} is cancelled. You do not need to come."}}


def _ics(b: Booking, day, start, minutes: int, place: str, to: str, sender_addr: str, cancel: bool) -> str:
    """The calendar entry (RFC 5545). The same UID with a higher SEQUENCE replaces or removes the earlier entry."""
    text = lambda x: re.sub(r"([\\,;])", r"\\\1", x)
    utc = lambda t: t.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    at = datetime.combine(day, start, LOCAL)
    title = " / ".join(INVITE[lang]["title"] for lang in ("sv", "en"))
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SISAL//Issuing schedule//EN", f"METHOD:{'CANCEL' if cancel else 'REQUEST'}", "BEGIN:VEVENT",
             f"UID:{b.ref}@sisal", f"SEQUENCE:{b.sends}", f"DTSTAMP:{utc(datetime.now(timezone.utc))}", f"DTSTART:{utc(at)}",
             f"DTEND:{utc(at + timedelta(minutes=minutes))}", f"SUMMARY:{text(title)}", f"LOCATION:{text(place)}",
             f"ORGANIZER:mailto:{sender_addr}", f"ATTENDEE;RSVP=FALSE:mailto:{to}", f"STATUS:{'CANCELLED' if cancel else 'CONFIRMED'}", "END:VEVENT", "END:VCALENDAR"]
    out = []
    for line in lines:                                # at most 75 bytes a line; the rest continues after a space
        part = ""
        for ch in line:
            if len((part + ch).encode()) > 74:
                out.append(part)
                part = " "
            part += ch
        out.append(part)
    return "\r\n".join(out) + "\r\n"


def build_invitation(r: DemoRepo, s: Schedule, b: Booking, to: str, at: tuple, cancel: bool = False) -> EmailMessage:
    """The mail in both languages, with a calendar entry. at is as Booking.invited_to. It never says whose card it is."""
    cfg, company, (day, start, minutes, place) = r.smtp_for(s.site), r.card_text.get("company") or "SISAL", at
    where = place if s.site.casefold() in place.casefold() else f"{place}, {s.site}"
    m = EmailMessage()
    m["From"], m["To"] = sender(cfg), to
    m["Subject"] = " / ".join(INVITE[lang]["off_title" if cancel else "title"] for lang in ("sv", "en"))
    plain, html = [], []
    for lang in ("sv", "en"):
        t = INVITE[lang]
        rows = [(t["when"], f"{WEEKDAYS[lang][day.weekday()]} {day} ({t['week']} {week_number(day, r.policy['week_start'])}), {t['at']} {start:%H:%M}"), (t["where"], where)]
        title, intro, outro = t["off_title" if cancel else "title"], t["off" if cancel else "intro"].format(company=company), "" if cancel else t["bring"]
        plain += [title.upper(), "", intro, "", *(f"{k}: {x}" for k, x in rows), "", *([outro, ""] if outro else [])]
        table = "".join(f'<tr><td style="padding:4px 16px 4px 0;color:#5b6670">{escape(k)}</td><td style="padding:4px 0;font-weight:600">{escape(x)}</td></tr>' for k, x in rows)
        html.append(f'<h2 style="font-size:18px">{escape(title)}</h2><p>{escape(intro)}</p><table style="border-collapse:collapse">{table}</table><p>{escape(outro)}</p>')
    m.set_content("\n".join(plain))
    m.add_alternative(f'<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#11181f;max-width:480px">{"".join(html)}</div>', subtype="html")
    m.add_alternative(_ics(b, day, start, minutes, where, to, cfg["from_addr"], cancel), subtype="calendar", params={"method": "CANCEL" if cancel else "REQUEST"})
    return m


def _send_about_time(r: DemoRepo, s: Schedule, b: Booking, at: tuple, cancel: bool) -> str:
    """Send one mail about a time. The outcome is kept on the page Sent e-mail, without the address."""
    error, cfg = None, r.smtp_for(s.site)
    try:
        if not cfg.get("host"):
            out = "not_set_up"
        elif not (to := r.booking_email(b)):
            out = "no_address"
        else:
            m = build_invitation(r, s, b, to, at, cancel)
            with connect(cfg, r.smtp_password(s.site)) as srv:
                srv.send_message(m)
            out = "sent"
    except (OSError, smtplib.SMTPException, NoStartTls, ValueError) as e:
        out, error = "failed", reason(e)
    r.log_mail("invitation_cancelled" if cancel else "invitation", out, error, s.site)
    return out


def send_invitation(r: DemoRepo, s: Schedule, b: Booking) -> None:
    """After start_invitation(). A booking that is removed or gets another address meanwhile gets its cancellation from here,
    since whoever removed it could not know that the mail would arrive."""
    sent, at = replace(b), (b.day, b.start, b.minutes, s.place)
    out = _send_about_time(r, s, sent, at, cancel=False)
    with r._lock:
        kept = s in r.schedules and b in s.bookings and b.email_enc == sent.email_enc
        if kept:
            b.invite = out
            if out == "sent":
                b.invited_to = at
        else:
            sent.invited_to = at
    if not kept and out == "sent":
        cancel_invitation(r, s, sent)


def cancel_invitation(r: DemoRepo, s: Schedule, b: Booking) -> None:
    """Tell the person that the time they were sent is cancelled. b is the booking as it was."""
    if r.must_cancel(b):
        _send_about_time(r, s, replace(b, sends=b.sends + 1), b.invited_to, cancel=True)


# ---- the alarm about site servers (site_alarm.py)
SITE_STATE = {"offline": "No contact for more than 15 minutes", "down": "No contact for more than 4 hours", "failing": "In contact, but it does not get up to date",
              "away": "The server came back after more than 30 days. It gets nothing until an admin lets it in"}


def _alarm_line(m: dict) -> tuple[str, str]:
    """The heading and the text of one message in an alarm."""
    clock = lambda t: t.astimezone(LOCAL).strftime("%Y-%m-%d %H:%M")
    if m["kind"] == "back":
        return f"{m['site']} is back", f"In contact and up to date again, {clock(m['at'])}."
    if m["kind"] == "cards":
        one = m["cards"] == 1
        return f"{m['site']}: stopped card{'' if one else 's'} can still open doors", \
            f"{m['cards']} card{' that has' if one else 's that have'} been stopped can go on opening doors there until {clock(m['until'])} at the latest. Call the site, so that the guard stops {'it' if one else 'them'} there."
    extra = " The doors go on with what the site has, each until its offline limit." if m["state"] != "away" else ""
    return f"{m['site']}: " + ("no contact" if m["state"] in ("offline", "down") else "needs attention"), f"{SITE_STATE[m['state']]}. Last contact {clock(m['last_seen'])}.{extra}"


def build_site_alarm(r: DemoRepo, cfg: dict, to: list[str], mails: list[dict]) -> EmailMessage:
    """One mail about everything that waits for a list. It names no person and no card."""
    items = [_alarm_line(m) for m in mails] or [("Test of the alarm about sites", "This is only a test. Nothing has happened.")]
    url = f"{r.staff_base}/admin/site-status"
    m = EmailMessage()
    m["From"], m["To"] = sender(cfg), ", ".join(to)
    m["Subject"] = f"SISAL: {items[0][0]}" + (f", and {len(items) - 1} more" if len(items) > 1 else "")
    m["Auto-Submitted"], m["X-Auto-Response-Suppress"] = "auto-generated", "OOF, AutoReply"
    m.set_content("\n".join([*(x for head, text in items for x in (head.upper(), text, "")), f"Site servers in SISAL: {url}", ""]))
    m.add_alternative('<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#11181f;max-width:520px">'
                      + "".join(f'<h2 style="font-size:17px;margin:16px 0 4px">{escape(head)}</h2><p style="margin:0">{escape(text)}</p>' for head, text in items)
                      + f'<p><a href="{escape(url)}">Site servers in SISAL</a></p></div>', subtype="html")
    return m


def _send_alarm(r: DemoRepo, key: str, mails: list[dict]) -> str:
    """Send one alarm, or a test when mails is empty. The default server is tried first and then the site's own: a mail server that stands
    at a lost site is often lost too. Returns 'sent', 'failed', 'partly' (some addresses were refused) or 'not_set_up'."""
    to = r.alarm_recipients(key)
    own = [s for s in dict.fromkeys([key, *(m["site"] for m in mails)]) if s in r.site_smtp]
    servers = [(None, r.smtp)] * bool(r.smtp.get("host")) + [(s, r.site_smtp[s]) for s in own]
    out, error = "not_set_up", None
    for site, cfg in servers:
        try:
            with connect(cfg, r.smtp_password(site)) as srv:
                refused = srv.send_message(build_site_alarm(r, cfg, to, mails))
            out, error = ("partly", "The server refused some of the recipients") if refused else ("sent", None)
        except (OSError, smtplib.SMTPException, NoStartTls, ValueError) as e:
            out, error = "failed", reason(e)
        r.log_mail("site_alarm", "failed" if out == "partly" else out, error, site or key or None, own=site is not None)
        if out != "failed":
            break
    if not servers:
        r.log_mail("site_alarm", out, None, key or None, own=False)
    return out


def send_site_alarms(r: DemoRepo) -> None:
    """Every minute, after watch_sites(): send what waits."""
    while due := r.next_alarm():
        r.alarm_sent(*due, again=_send_alarm(r, *due) == "failed")


def try_site_alarm(r: DemoRepo, site: str | None) -> str:
    """A test mail to the saved addresses of a list, the same way as a real alarm."""
    return _send_alarm(r, site or EVERY, [])


# ---- API keys (api_keys.py)
def _letter(cfg: dict, to: str, subject: str, intro: str, rows: list[tuple[str, str]], ask: str, link: str, outro: str) -> EmailMessage:
    """A short mail with one link."""
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender(cfg), to, subject
    m.set_content("\n".join([intro, "", *(f"{k}: {x}" for k, x in rows), "", f"{ask}: {link}", "", outro, ""]))
    table = "".join(f'<tr><td style="padding:4px 16px 4px 0;color:#5b6670">{escape(k)}</td><td style="padding:4px 0;font-weight:600">{escape(x)}</td></tr>' for k, x in rows)
    m.add_alternative(f'<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#11181f;max-width:480px"><p>{escape(intro)}</p><table style="border-collapse:collapse">{table}</table>'
                      f'<p><a href="{escape(link)}" style="display:inline-block;background:#006D77;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:700">{ask}</a></p><p>{escape(outro)}</p></div>', subtype="html")
    return m


def _key_rows(r: DemoRepo, scopes: list[str], sites: list[str] | None) -> list[tuple[str, str]]:
    """What a key may do and where. Every key may ask if a card is active."""
    return [("May", ", ".join(["ask if a card is active, yes or no", *(SCOPES[s] for s in scopes)])), ("Works at", ", ".join(sites) if sites else "every site")]


def _send_letter(r: DemoRepo, site: str | None, kind: str, make) -> str:
    """Send what make(settings) builds. The outcome is on the page Sent e-mail, without the address."""
    error = None
    try:
        if not r.smtp_for(site).get("host"):
            out = "not_set_up"
        else:
            m = make(r.smtp_for(site))
            with connect(r.smtp_for(site), r.smtp_password(site)) as srv:
                srv.send_message(m)
            out = "sent"
    except (OSError, smtplib.SMTPException, NoStartTls, ValueError) as e:
        out, error = "failed", reason(e)
    r.log_mail(kind, out, error, site)
    return out


def send_key_invite(r: DemoRepo, i: KeyInvite, link: str) -> str:
    """An invitation to a key, or a link to a new passkey. The key itself is never in a mail. The outcome is also kept on the invitation."""
    company, until = r.card_text.get("company") or "SISAL", f"The link works once, until {i.expires_at.astimezone(LOCAL):%Y-%m-%d %H:%M}."
    if i.kind == "key":
        text = (f"Your API key at {company}", f"{r.invite_name(i)}, {company} has invited you to sign up for an API key.",
                [("System", i.system), *_key_rows(r, i.scopes, i.sites), ("Lasts", f"{i.days} days from the day you sign up")], "Sign up", link,
                f"{until} You need a device that can keep a passkey. Do not forward this mail: whoever uses the link first gets the key. Afterwards you look after your key at {r.scan_base}/api-keys")
    else:
        text = (f"New passkey for your API keys at {company}", f"{r.invite_name(i)}, here is a link to register a new passkey.", [], "Register a new passkey", link,
                f"{until} Your older passkeys stop working when you use it. Your API keys are not changed. If you did not ask for this, tell {company}.")
    i.mail = _send_letter(r, r._one(i.sites), "key_invite" if i.kind == "key" else "key_passkey", lambda cfg: _letter(cfg, r.invite_email(i), *text))
    return i.mail


def send_key_account(r: DemoRepo, email: str, link: str | None) -> str:
    """To somebody who registers for API keys: the link that confirms the address, or that they already have an account. It repeats nothing
    that was typed on the page, because anyone can type anybody's address there."""
    company = r.card_text.get("company") or "SISAL"
    ignore = "If it was not you, do nothing."
    text = (f"Confirm your address for API keys at {company}", f"Somebody has registered this address for API keys at {company}.", [], "Confirm and choose a passkey", link,
            f"The link works once, for 24 hours. {ignore} The address is then deleted.") if link else \
           (f"You already have an account for API keys at {company}", f"Somebody has registered this address for API keys at {company}, but it already has an account.", [], "Sign in",
            f"{r.scan_base}/api-keys", f"{ignore} If you have lost your passkey, ask {company} for a new link.")
    return _send_letter(r, None, "key_account", lambda cfg: _letter(cfg, email, *text))


def send_key_access(r: DemoRepo, h: KeyHolder) -> str:
    """To a holder: an admin has decided what the keys that they make may do."""
    company = r.card_text.get("company") or "SISAL"
    return _send_letter(r, r._one(h.sites), "key_access", lambda cfg: _letter(
        cfg, r.holder_email(h), f"Your API access at {company}", f"{company} has decided what your API keys may do.",
        _key_rows(r, h.scopes, h.sites) + ([("Until", h.valid_to.isoformat())] if h.valid_to else []), "My API keys", f"{r.scan_base}/api-keys",
        "It counts for every key that you have made yourself, and for new ones."))
