"""The agreement of a whole organisation about personal data (GDPR) and security (NIS2), which follows its people.

A representative accepts it once, for the own company or for a partner. From then on it covers everyone who belongs to that
organisation, also people who are added later, and nobody who has left it. It is looked up live, never copied to a person. The
card keeps which agreement applied when it was handed over.

    Who accepts     a partner: its own account in the customer portal, or an admin of every site from a signed paper
                    the own company: an admin of every site with the setup right, for a named representative
    How it ends     either side ends it. Entries are added, never changed
    A new text      the old agreement goes on, and the page asks for the new one
    What it changes a card for someone it covers does not wait for the tick about personal data. The text is still shown, and
                    the answer is saved as it was given (consent_required() in repo.py)
    Guests          belong to no organisation here, so it never covers them

IT IS NOT THE PERSON'S CONSENT. An employer cannot consent under the GDPR for somebody else, so the organisation confirms its own
duties: that it may share the data, and that its people have been told. Each person is still asked for themselves (consent.py), and security
vetting under säkerhetsskyddslagen is always the person's own choice.

THE TEXT IS A DRAFT: a lawyer or the data protection officer must approve it before real use. When it changes, change VERSION.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

VERSION = "2026-12-23"
LANGS = ("sv", "en")
OWN = "own"                               # the own company; a partner is the id of its Org, as text


def text(lang: str, company: str, org: str, own: bool) -> dict:
    """What the representative agrees to: two parts, each with a sentence to tick. own: the company that runs SISAL."""
    if lang not in LANGS:
        raise ValueError("Choose Swedish or English")
    if lang == "sv":
        return {"title": f"Avtal för {org}: personuppgifter och säkerhet", "sections": [
                    {"heading": "Personuppgifter (GDPR)", "body": [
                        f"{org} är personuppgiftsansvarig för uppgifterna om sina medarbetare i SISAL." if own else
                        f"{org} lämnar uppgifter om sina medarbetare till {company}, som behöver dem för kort och tillträde. Var och en är personuppgiftsansvarig för sin egen behandling.",
                        f"{org} har en rättslig grund för detta, lämnar bara uppgifter som behövs och är riktiga, och säger till när någon slutar eller byter uppgift.",
                        f"{org} informerar varje medarbetare innan uppgifterna registreras: vad som sparas, varför, hur länge och vilka rättigheter de har (artikel 13 och 14).",
                        "Avtalet är inte ett samtycke från medarbetaren. Var och en får se texten om personuppgifter och kan svara själv, men kortet väntar inte på svaret. Alla rättigheter finns kvar."]},
                    {"heading": "Säkerhet och loggning (NIS2)", "body": [
                        f"Användningen av kort och SISAL loggas för att upptäcka intrång och utreda incidenter. {org} ser till att medarbetarna vet det.",
                        "Kort och inloggningar är personliga och lånas aldrig ut. Ett förlorat kort anmäls genast.",
                        f"{org} rapporterar misstänkta säkerhetsincidenter som rör kort, inloggningar eller tillträde till {'SISAL-ansvarig' if own else company} utan dröjsmål.",
                        "Verksamheter som omfattas av NIS2 ansvarar enligt cybersäkerhetslagen (2025:1506) också för säkerheten hos sina leverantörer."]},
                    {"heading": "Vilka det gäller", "body": [
                        f"Avtalet gäller alla som tillhör {org} i SISAL, även de som läggs till senare, tills någon av parterna avslutar det. Säkerhetsprövning enligt säkerhetsskyddslagen ingår inte."]}],
                "agree": {"gdpr": f"{org} åtar sig det som står om personuppgifter, och har informerat sina medarbetare.",
                          "nis": f"{org} åtar sig det som står om säkerhet och loggning, och har informerat sina medarbetare.",
                          "sign": f"Jag får ingå avtal för {org}."}}
    return {"title": f"Agreement for {org}: personal data and security", "sections": [
                {"heading": "Personal data (GDPR)", "body": [
                    f"{org} is the data controller for the data about its people in SISAL." if own else
                    f"{org} gives data about its people to {company}, which needs it for cards and access. Each is the data controller for its own processing.",
                    f"{org} has a legal basis for this, gives only data that is needed and correct, and says so when someone leaves or changes work.",
                    f"{org} informs each person before they are registered: what is kept, why, for how long, and their rights (articles 13 and 14).",
                    "The agreement is not a consent from the person. Everyone is shown the text on personal data and can answer for themselves, but the card does not wait for the answer. All their rights remain."]},
                {"heading": "Security and logging (NIS2)", "body": [
                    f"The use of cards and SISAL is logged, to detect intrusions and investigate incidents. {org} makes sure that its people know this.",
                    "Cards and sign-ins are personal and never lent out. A lost card is reported at once.",
                    f"{org} reports suspected security incidents about cards, sign-ins or access to {'the people responsible for SISAL' if own else company} without delay.",
                    "Organisations covered by NIS2 are also responsible for the security of their suppliers under the Swedish Cybersecurity Act (cybersäkerhetslagen, 2025:1506)."]},
                {"heading": "Whom it covers", "body": [
                    f"The agreement covers everyone who belongs to {org} in SISAL, also people added later, until either side ends it. Security vetting under säkerhetsskyddslagen is not part of it."]}],
            "agree": {"gdpr": f"{org} undertakes what is said about personal data, and has informed its people.",
                      "nis": f"{org} undertakes what is said about security and logging, and has informed its people.",
                      "sign": f"I may sign for {org}."}}


class OrgTerms:
    """Mixed into DemoRepo, whose data it uses."""

    def init_org_terms(self) -> None:
        """Called by DemoRepo.__init__()."""
        self.org_agreements: list[dict] = []          # oldest first; the last one of each organisation counts

    def org_refs(self) -> list[str]:
        """The own company and every partner."""
        return [OWN, *(str(i) for i in self.orgs)]

    def org_title(self, ref: str) -> str:
        """The organisation's name. Raises LookupError for one that does not exist."""
        if ref == OWN:
            return self.card_text.get("company") or "Own company"
        if ref not in self.org_refs():
            raise LookupError("No such organisation")
        return self.orgs[int(ref)].name

    def org_of(self, person_id: int) -> str | None:
        """The organisation a person belongs to now. None for a guest."""
        p = self.people[person_id]
        return None if p.kind == "guest" else str(p.org_id) if p.org_id else OWN

    def org_people(self, ref: str) -> int:
        """How many people the agreement covers now."""
        return sum(self.org_of(i) == ref for i in self.people)

    def org_terms(self, ref: str) -> dict:
        """The text for this organisation, in both languages, and its version."""
        name, company = self.org_title(ref), self.org_title(OWN)
        return {"version": VERSION, "text": {lang: text(lang, company, name, ref == OWN) for lang in LANGS}}

    def org_agreement(self, ref: str | None) -> dict | None:
        """The agreement in force, or None when there is none or it has ended."""
        last = next((x for x in reversed(self.org_agreements) if x["org"] == ref), None)
        return last if last and last["what"] == "accepted" else None

    def org_state(self, ref: str) -> dict:
        """For the pages: 'none', 'accepted', 'old' (accepted, but there is a new text) or 'ended', and since when."""
        last = next((x for x in reversed(self.org_agreements) if x["org"] == ref), None)
        status = "none" if not last else "ended" if last["what"] == "ended" else "accepted" if last["version"] == VERSION else "old"
        return {"status": status, "at": last["at"].isoformat() if last else None}

    def org_history(self, ref: str) -> list[dict]:
        """Every entry, newest first, with the representative's name. For the organisation itself and for admins of every site."""
        return [{"id": x["id"], "what": x["what"], "at": x["at"].isoformat(), "version": x["version"], "lang": x["lang"], "text": x["text"], "how": x["how"],
                 "by": x["by"], "name": self.keys.active.decrypt_str(x["name_enc"], f"org_agreement.name_enc:{x['ref']}") if x["name_enc"] else None,
                 "title": x["title"], "reference": x["reference"]} for x in reversed(self.org_agreements) if x["org"] == ref]

    def _may_sign(self, acc, ref: str) -> str:
        """How this account may act for the organisation: 'portal' or 'admin'. Raises PermissionError."""
        if acc.kind == "customer" and str(acc.org_id) == ref:
            return "portal"
        if acc.kind == "admin" and acc.admin_role == "admin" and acc.may_setup and self.everywhere(acc):
            return "admin"
        raise PermissionError("You cannot sign for this organisation")

    def accept_org_terms(self, acc, ref: str, version: str, lang: str, gdpr: bool, nis: bool, may_sign: bool,
                         name: str, title: str, reference: str = "") -> dict:
        """The organisation accepts. name and title are the representative's. An admin who enters it for a partner gives a
        reference to the signed paper."""
        self.org_title(ref)
        how, terms = self._may_sign(acc, ref), self.org_terms(ref)
        name, title, reference = (" ".join((x or "").split()) for x in (name, title, reference))
        if version != terms["version"]:
            raise ValueError("The text has changed. Read it again")
        if not (gdpr and nis and may_sign):
            raise ValueError("Both parts are needed, and the right to sign")
        if len(name) < 2 or len(title) < 2:
            raise ValueError("Give the name and title of the representative")
        if how == "admin" and ref != OWN and len(reference) < 2:
            raise ValueError("Give a reference to the paper that the partner has signed")
        return self._add_entry(acc, ref, "accepted", how, version, lang, terms["text"], name, title, reference)

    def end_org_terms(self, acc, ref: str) -> dict:
        """End the agreement. Cards in use go on. Those not yet handed over wait for the holder's own consent again, if the policy says so."""
        self.org_title(ref)
        how, a = self._may_sign(acc, ref), self.org_agreement(ref)
        if not a:
            raise LookupError("There is no agreement to end")
        return self._add_entry(acc, ref, "ended", how, a["version"], a["lang"], None, "", "", "")

    def _add_entry(self, acc, ref, what, how, version, lang, texts, name, title, reference) -> dict:
        row = str(uuid.uuid4())
        self.org_agreements.append({"id": self.next_id(), "ref": row, "org": ref, "what": what, "at": datetime.now(timezone.utc), "version": version, "lang": lang,
                                    "text": texts, "how": how, "by": acc.username, "title": title, "reference": reference,
                                    "name_enc": self.keys.active.encrypt(name, f"org_agreement.name_enc:{row}") if name else None})
        self.log(acc.username, f"organisation agreement {what}", f"{self.org_title(ref)}, text {version}, {how}")
        return self.org_state(ref)

    def org_cover(self, person_id: int) -> dict | None:
        """The agreement that covers this person now, for the desk and for the person. Never who signed it. None for a guest."""
        ref = self.org_of(person_id)
        return {"name": self.org_title(ref), **self.org_state(ref)} if ref else None
