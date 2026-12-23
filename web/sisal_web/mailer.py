"""E-mail about guests and consent: a ticket to the guest, a notice to the person they visit, and the consent for a card.

    ticket     to the guest: when the host pre-registers them, otherwise when the card is handed over
    notice     to the host: the guest has their card, and how long it lasts
    cancelled  to the guest: the host cancelled a visit they had a ticket for
    consent    to whoever gets a card: the full text, and a link to answer it (send_consent)

Mail is sent after the answer to the browser, so a slow mail server never holds up the desk. Each site can have a mail server
of its own; the others use the default (DemoRepo.smtp_for). A failure is shown on the
visit and never stops it. The ticket helps the desk find the visit. It opens no doors and does not replace the ID check.
"""
from __future__ import annotations

import io
import smtplib
import ssl
from email.message import EmailMessage
from html import escape

from .repo import Card, DemoRepo, Visit, last_day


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
    m["From"], m["To"], m["Subject"] = f'{cfg.get("from_name") or "SISAL"} <{cfg["from_addr"]}>', to, subject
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


def build_consent(r: DemoRepo, c: Card, to: str, url: str) -> EmailMessage:
    """The consent mail: both languages in full, and the link. The answer is given on the page, never by just opening the mail."""
    cfg, company = r.smtp_for(r.people[c.person_id].home_site), r.card_text.get("company") or "SISAL"
    m = EmailMessage()
    m["From"], m["To"] = f'{cfg.get("from_name") or "SISAL"} <{cfg["from_addr"]}>', to
    m["Subject"] = f"Samtycke för ditt kort hos {company} / Consent for your card"
    plain, html = [], []
    for lang, ask in (("sv", "Läs texten och svara här"), ("en", "Read the text and answer here")):
        t = r.consent_text(c, lang)
        plain += [t["title"].upper(), "", f"{ask}: {url}", ""]
        html.append(f'<h2 style="font-size:18px">{escape(t["title"])}</h2><p><a href="{escape(url)}" style="display:inline-block;background:#006D77;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:700">{ask}</a></p>')
        for part in (t["gdpr"], t["ssl"]):
            plain += [part["heading"], "", *(line for p in part["body"] for line in (p, ""))]
            html.append(f'<h3 style="font-size:15px">{escape(part["heading"])}</h3>' + "".join(f"<p>{escape(p)}</p>" for p in part["body"]))
    m.set_content("\n".join(plain))
    m.add_alternative(f'<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.5;color:#11181f;max-width:560px">{"".join(html)}</div>', subtype="html")
    return m


def send_consent(r: DemoRepo, c: Card, to: str | None) -> str:
    """Send the consent for a card. The outcome is returned as from send(), and kept on the page Sent e-mail without the address."""
    site, error = r.people[c.person_id].home_site, None
    try:
        if not r.smtp_for(site).get("host"):
            out = "not_set_up"
        elif not to:
            out = "no_address"
        else:
            m = build_consent(r, c, to, r.new_consent_link(c))
            with connect(r.smtp_for(site), r.smtp_password(site)) as srv:
                srv.send_message(m)
            out = "sent"
    except (OSError, smtplib.SMTPException, NoStartTls, ValueError) as e:
        out, error = "failed", reason(e)
    r.log_mail("consent", out, error, site)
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
