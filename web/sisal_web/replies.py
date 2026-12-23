"""Consent by replying to an e-mail: an option, off until an admin turns it on under Settings > Consent by e-mail.

    1. The consent mail (mailer.build_consent) has a reference in its subject, and replies go to an address of their own.
    2. check() reads that mailbox every two minutes, over TLS (IMAP).
    3. handle() decides what one reply means. read_answer() knows the sentences that count.
    4. The answer is saved with the card, like every other answer. The reply is then deleted from the mailbox.

What counts, and what does not:

    - The reference is 100 random bits, and works only from the address the mail was sent to. The sender's address alone
      proves nothing, because it is easy to fake.
    - A yes counts once, and only for a limited number of days. A no counts for as long as the card lives, so that a
      consent can be withdrawn the way it was given.
    - Each part needs its own whole sentence. Anything else in the reply makes it unclear, and an unclear reply is never a
      yes. Automatic replies and the quoted mail never count.

Kept from a reply: the time, yes or no, the language and the text they were asked about. Not its words, its signature or
the address. SMS is not built. It would need its own way in and out, but could use read_answer() and the same references.
"""
from __future__ import annotations

import imaplib
import logging
import re
import ssl
import threading
import unicodedata
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses
from html.parser import HTMLParser

from .repo import DemoRepo, now

log = logging.getLogger("sisal")

REFERENCE = re.compile(r"\bSISAL-([0-9A-HJKMNP-TV-Z]{20})\b", re.I)
MARKER = "##-"                       # everything from this line on is the mail they answered, not their reply
MAX_SIZE, MAX_MAILS = 256 * 1024, 100     # read at most this much of a reply, and this many at a time
HELP_MAILS = 2                       # so many times SISAL answers that a reply was unclear, for each mail sent

# The sentences that count. They say the same as "agree" in consent.py. Change both, and VERSION there.
YES = {"sv": {"gdpr": "Jag samtycker till att mina personuppgifter behandlas",
              "ssl": "Jag samtycker till registerkontroll och särskild personutredning"},
       "en": {"gdpr": "I consent to my personal data being processed",
              "ssl": "I consent to a register check and a special personal investigation"}}
NO = {"sv": ("Jag samtycker inte", "Jag återkallar mitt samtycke"), "en": ("I do not consent", "I withdraw my consent")}


def _plain(line: str) -> str:
    """A line for comparing: without capitals, extra spaces, quotation marks around it or a full stop at the end."""
    return " ".join(unicodedata.normalize("NFC", line).split()).casefold().strip("\"'\u201c\u201d\u00bb\u00ab .!")


SENTENCES = {_plain(s): (lang, part) for lang, parts in YES.items() for part, s in parts.items()} \
    | {_plain(s): (lang, "no") for lang, both in NO.items() for s in both}
_GREETING = re.compile(r"(hej|hejsan|hello|hi)[,!.]*", re.I)
_SIGNATURE = re.compile(r"(--|mvh\b|(med )?vänlig(a)? hälsning|hälsningar\b|((best|kind|warm) )?regards\b|sent from\b|skickat från\b|get outlook\b|hämta outlook\b)", re.I)
_QUOTE = re.compile(r"(>|-{5}|_{5}|\*?(från|from)\s*:)", re.I)
_WROTE = re.compile(r"(den|on|\d{1,2})\b.*\d.*\b(skrev|wrote)\b", re.I)


def read_answer(text: str) -> tuple[str, bool, bool] | None:
    """(language, gdpr, ssl) for a clear reply, else None.

    Only whole sentences from YES or NO count. The other lines before the signature must be empty or a greeting: "I consent
    ... but only until May" is not a clear yes. A part that is not mentioned is a no."""
    lines = [" ".join(x.split()) for x in text.replace("\ufeff", "").replace("\u200b", "").splitlines()]
    for i, x in enumerate(lines):                     # what they answered to, below their own words
        if MARKER in x or _QUOTE.match(x) or _WROTE.match(" ".join(lines[i:i + 2])):
            lines = lines[:i]
            break
    found, i = [], 0
    while i < len(lines):
        x, pair = lines[i], " ".join(lines[i:i + 2])
        if _plain(x) in SENTENCES:
            found.append(SENTENCES[_plain(x)])
        elif _plain(pair) in SENTENCES:               # the mail program broke the line
            found.append(SENTENCES[_plain(pair)])
            i += 1
        elif _SIGNATURE.match(x):
            if re.search("samtyck|consent", " ".join(lines[i:]), re.I):
                return None
            break
        elif x and not _GREETING.fullmatch(x):
            return None
        i += 1
    parts = {part for _, part in found}
    if not parts or ("no" in parts and len(parts) > 1):
        return None
    return found[0][0], "gdpr" in parts, "ssl" in parts


class _Text(HTMLParser):
    """The words of an HTML mail, one block to a line, without what is quoted."""
    BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "hr", "table"}
    HIDDEN = {"style", "script", "head", "title", "blockquote"}

    def __init__(self):
        super().__init__()
        self.out, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in self.HIDDEN
        if tag in self.BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN and self.hidden:
            self.hidden -= 1
        if tag in self.BLOCKS:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(" ".join(data.split("\n")))


def body_text(m: EmailMessage) -> str:
    """What the person wrote, as plain text. Attachments are never opened."""
    part = m.get_body(("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, ValueError):                 # an unknown character set
        return ""
    if part.get_content_type() == "text/html":
        p = _Text()
        p.feed(text)
        text = "".join(p.out)
    return text


def automatic(m: EmailMessage) -> bool:
    """Out of office, a delivery report, a read receipt or a mailing list: nobody has answered."""
    return (str(m.get("Auto-Submitted", "no")).split(";")[0].strip().lower() != "no"
            or m.get_content_type() == "multipart/report"
            or str(m.get("Precedence", "")).strip().lower() in ("bulk", "junk", "list", "auto_reply")
            or str(m.get("Return-Path", "")).strip() == "<>"
            or any(h in m for h in ("X-Autoreply", "X-Autorespond", "List-Id")))


def handle(r: DemoRepo, raw: bytes) -> str | None:
    """Decide and save what one mail means: 'saved', 'unclear', 'automatic', 'other_sender' (the reference is right, but
    the mail was sent to another address) or 'unknown' (a wrong or old reference). None when the subject has no reference: then the mail is not for SISAL, and is left alone."""
    m = message_from_bytes(raw, policy=policy.default)
    ref = REFERENCE.search(str(m.get("Subject", "")))
    if not ref:
        return None
    sender = [a for _, a in getaddresses([str(x) for x in m.get_all("From", [])])]
    found = r.find_reply_ref(ref[1], sender[0]) if len(sender) == 1 else None
    card, entry = found or r.reply_from_other(ref[1]) or (None, None)
    if not card:
        return "unknown"
    if automatic(m):                                  # also a delivery report, which comes from the mail server's address
        r.log("system", "consent reply not counted", f"{card.card_no}: automatic", result="failed", site=r._home(card.person_id))
        return "automatic"
    if not found:
        r.note_other_sender(card, entry)              # no answer goes there: SISAL writes only to the holder's address
        return "other_sender"
    from . import mailer
    answer = read_answer(body_text(m))
    if answer and (new := r.answer_by_reply(card, entry, *answer)) is not None:
        if new:
            mailer.send_reply_receipt(r, card, sender[0], ref[1], understood=True)
        return "saved"
    if r.unclear_reply(card, entry) <= HELP_MAILS:
        mailer.send_reply_receipt(r, card, sender[0], ref[1], understood=False)
    return "unclear"


# ------------------------------------------------------------------ the mailbox
class MailboxError(Exception):
    """Why the mailbox could not be read, in SISAL's own words."""


def connect(cfg: dict, password: str | None, timeout: float = 15) -> imaplib.IMAP4:
    """The inbox, signed in, over TLS with a verified certificate. Raises MailboxError. The caller logs out."""
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    box = None
    try:
        if cfg["security"] == "tls":
            box = imaplib.IMAP4_SSL(cfg["host"], cfg["port"], ssl_context=ctx, timeout=timeout)
        else:
            box = imaplib.IMAP4(cfg["host"], cfg["port"], timeout=timeout)
            if "STARTTLS" not in box.capabilities:
                raise MailboxError("The server does not offer STARTTLS")
            box.starttls(ssl_context=ctx)
        try:
            box.login('"' + re.sub(r'(["\\])', r"\\\1", cfg["username"]) + '"', password or "")     # login() quotes only the password
        except imaplib.IMAP4.error:
            raise MailboxError("Sign-in refused. Microsoft 365 and some others no longer accept a password here")
        if box.select("INBOX")[0] != "OK":
            raise MailboxError("The inbox could not be opened")
        return box
    except BaseException as e:
        if box is not None:
            box.shutdown()
        raise _in_words(e) from e


def _in_words(e: BaseException) -> BaseException:
    """A connection error as a MailboxError. The server's own answer can hold an address, so it is never used."""
    for kind, text in ((ssl.SSLCertVerificationError, "The server's certificate is not trusted"), (TimeoutError, "The server did not answer in time"),
                       (UnicodeEncodeError, "The user name or password has letters outside A to Z, which this connection cannot send"),
                       (OSError, "Could not connect to the server"), (imaplib.IMAP4.error, "The server refused a command")):
        if isinstance(e, kind):
            return MailboxError(text)
    return e


def _with_reference(box: imaplib.IMAP4) -> list[bytes]:
    """The mails that may be replies. Flagged ones are left out: SISAL could not read them, so a person must."""
    ok, found = box.uid("SEARCH", "UNFLAGGED", "HEADER", "Subject", '"SISAL-"')
    if ok != "OK":
        raise MailboxError("The server could not search the inbox")
    return (found[0] or b"").split()


def count(cfg: dict, password: str | None) -> tuple[int, int]:
    """For the test in Settings: how many mails the inbox has, and how many of them may be replies. Changes nothing."""
    box = connect(cfg, password)
    try:
        return len((box.uid("SEARCH", "ALL")[1][0] or b"").split()), len(_with_reference(box))
    except (OSError, imaplib.IMAP4.error) as e:
        raise _in_words(e) from e
    finally:
        box.shutdown()


_one_at_a_time = threading.Lock()


def check(r: DemoRepo) -> dict | None:
    """Read the replies that have come, and delete them. Returns how many of each kind, or None when the option is off.

    The answer is saved before the mail is deleted. If the connection breaks in between, the same mail is read again, and
    changes nothing the second time. Mail without a reference is never touched."""
    with _one_at_a_time:
        cfg = r.reply_mail
        if not r.reply_ready():
            return None
        n, error = {"saved": 0, "unclear": 0, "automatic": 0, "other_sender": 0, "unknown": 0}, None
        try:
            box = connect(cfg, r.reply_password())
            try:
                mailbox = (cfg["host"], cfg["username"], str(box.response("UIDVALIDITY")[1]))
                if mailbox != r.reply_skip[0]:
                    r.reply_skip = (mailbox, set())
                skip = r.reply_skip[1]                 # read before and not for SISAL: must not take the place of real replies
                for uid in [u for u in _with_reference(box) if u not in skip][:MAX_MAILS]:
                    ok, data = box.uid("FETCH", uid, f"(BODY.PEEK[]<0.{MAX_SIZE}>)")
                    raw = next((x[1] for x in data or [] if isinstance(x, tuple)), None)
                    if ok != "OK" or raw is None:
                        continue
                    try:
                        what = handle(r, raw)
                    except Exception as e:            # one strange mail must not stop the others
                        log.error("A reply about consent could not be read: %s", type(e).__name__)
                        box.uid("STORE", uid, "+FLAGS", r"(\Flagged)")
                        error = "A reply could not be read. It is flagged in the mailbox"
                        continue
                    if what is None:
                        skip.add(uid)
                        continue
                    n[what] += 1
                    if box.uid("STORE", uid, "+FLAGS", r"(\Deleted)")[0] != "OK":
                        raise MailboxError("The server does not let SISAL delete mail")
                    if "UIDPLUS" in box.capabilities:
                        box.uid("EXPUNGE", uid)
                    else:
                        box.expunge()
            except (OSError, imaplib.IMAP4.error) as e:
                raise _in_words(e) from e
            finally:
                box.shutdown()
        except MailboxError as e:
            error = str(e)
        if error and error != r.reply_status["error"]:
            r.log("system", "consent mailbox not read", error, category="system", result="failed")
        if n["unknown"]:
            r.log("system", "consent replies not counted", f"{n['unknown']} with a wrong or old reference", result="failed")
        r.reply_status = {"checked_at": now(), "error": error, **{k: r.reply_status[k] + v for k, v in n.items()}}
        return n
