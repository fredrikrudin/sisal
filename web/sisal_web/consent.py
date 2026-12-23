"""The consent text shown to everyone who is issued a card, and the notice to everyone who gets a sign-in, in Swedish and
English.

Two separate parts, each with a yes or no of its own:

    gdpr   personal data for the card and access (GDPR, articles 6(1)(a), 7 and 13)
    ssl    register check and special personal investigation in a security vetting, under the Swedish Protective
           Security Act (säkerhetsskyddslagen, SFS 2018:585), chapter 3, sections 13-18. SSL here is never the encryption.

Whether a part must be ticked before the card is handed over is up to the policy and the organisation's agreement, see
consent_required() in repo.py. Both parts are always shown, and NOTE says which it is.

Section 18 allows those checks only with the person's consent, and says that the consent also covers later checks for as
long as they take part in the security-sensitive activity. The text says so, and that most cards need no check at all.

notice() is what everyone with a sign-in reads before their first page: use is logged (NIS2, cybersäkerhetslagen, SFS
2025:1506), and in short about personal data and security vetting. It is information that the person confirms having read,
not a consent: the logging does not depend on a yes.

THE TEXT IS A DRAFT: a lawyer or the data protection officer must approve it before real use. When it changes, change
VERSION too. Each answer keeps the exact text the person saw, so older answers stay as they were.
"""
from __future__ import annotations

VERSION = "2026-12-23"
LANGS = ("sv", "en")


def text(lang: str, company: str, contact: str, guest: bool, keep_days: int | None = None) -> dict:
    """The whole text for one person: a title, and a heading, paragraphs and the sentence to agree to for each part.

    contact is where to write or call. Guests get a paragraph about the visit, and how many days it is kept."""
    if lang not in LANGS:
        raise ValueError("Choose Swedish or English")
    if lang == "sv":
        visit = [f"Du är gäst. Vi sparar också ditt företag, dina kontaktuppgifter, vem du besöker och ditt registreringsnummer om du parkerar. "
                 f"Uppgifterna raderas {keep_days} dagar efter besöket. Den du besöker kan välja en längre tid om du kommer ofta, högst 365 dagar."] if guest else \
                ["Uppgifterna sparas så länge du har kort eller behörighet hos oss, och därefter så länge lag eller säkerhet kräver det."]
        return {"title": "Samtycke för ditt kort",
                "gdpr": {"heading": "Personuppgifter (GDPR)", "body": [
                    f"{company} är personuppgiftsansvarig. Vi behandlar ditt namn, uppgifter om ditt kort och din behörighet, och när kortet används vid dörrar. "
                    "Har du anställning eller uppdrag hos oss behandlar vi även foto, och personnummer om det är registrerat.",
                    "Vi gör det för att ge ut kortet, styra tillträdet och utreda säkerhetshändelser. Uppgifterna visas bara för behörig personal och för anslutna system som kontrollerar kort.",
                    *visit,
                    "Du kan begära att få se, rätta, flytta eller radera dina uppgifter, eller att behandlingen begränsas. Du kan också klaga hos Integritetsskyddsmyndigheten (imy.se).",
                    f"Samtycket är frivilligt och kan återkallas när som helst, på samma sätt som du lämnade det. Det som redan har gjorts påverkas inte. Kontakt: {contact}."],
                    "agree": "Jag samtycker till att mina personuppgifter behandlas så som beskrivs ovan."},
                "ssl": {"heading": "Säkerhetsprövning (säkerhetsskyddslagen)", "body": [
                    "Den som ska delta i säkerhetskänslig verksamhet ska säkerhetsprövas enligt säkerhetsskyddslagen (2018:585). Är befattningen placerad i säkerhetsklass ingår registerkontroll, "
                    "och i vissa fall en särskild personutredning. De får bara göras om du har samtyckt (3 kap. 18 §).",
                    "Vid registerkontroll hämtas uppgifter från belastningsregistret, misstankeregistret och uppgifter hos Polisen och Säkerhetspolisen. I säkerhetsklass 1 och 2 kan även uppgifter om make, maka eller sambo hämtas.",
                    "Samtycket gäller också senare kontroller och utredningar under den tid du deltar i verksamheten.",
                    "Ditt kort innebär inte i sig att någon kontroll görs. Behövs ingen säkerhetsprövning används samtycket inte.",
                    "Du kan säga nej, eller återkalla samtycket. Då kan kontrollen inte göras, och du kan inte delta i verksamhet som kräver den."],
                    "agree": "Jag samtycker till registerkontroll och särskild personutredning, om min uppgift kräver det."}}
    visit = [f"You are a guest. We also keep your company, your contact details, whom you visit, and your number plate if you park. "
             f"The details are deleted {keep_days} days after the visit. The person you visit can choose a longer time if you come often, at most 365 days."] if guest else \
            ["The data is kept for as long as you have a card or access with us, and after that for as long as the law or security requires."]
    return {"title": "Consent for your card",
            "gdpr": {"heading": "Personal data (GDPR)", "body": [
                f"{company} is the data controller. We process your name, details about your card and your access, and when the card is used at doors. "
                "If you are employed or on an assignment with us, we also process a photo, and your personnummer if it is registered.",
                "We do this to issue the card, control access and investigate security events. Only authorised staff, and connected systems that check cards, see the data.",
                *visit,
                "You can ask to see, correct, move or erase your data, or to restrict how it is used. You can also complain to the Swedish Authority for Privacy Protection (imy.se).",
                f"Consent is voluntary and can be withdrawn at any time, the same way you gave it. What has already been done is not affected. Contact: {contact}."],
                "agree": "I consent to my personal data being processed as described above."},
            "ssl": {"heading": "Security vetting (Swedish Protective Security Act, säkerhetsskyddslagen)", "body": [
                "Anyone who will take part in security-sensitive activity must be security vetted under the Protective Security Act (2018:585). If the position is placed in a security class, "
                "this includes a register check, and in some cases a special personal investigation. They may only be made if you have consented (chapter 3, section 18).",
                "A register check collects data from the criminal records register, the register of suspected offences, and data held by the Police and the Swedish Security Service. In security classes 1 and 2 it can also include data about your spouse or cohabitant.",
                "The consent also covers later checks and investigations for as long as you take part in the activity.",
                "Your card does not in itself mean that any check is made. If no vetting is needed, the consent is not used.",
                "You can say no, or withdraw your consent. The check can then not be made, and you cannot take part in activity that requires it."],
                "agree": "I consent to a register check and a special personal investigation, if my work requires it."}}


# Under the sentence to agree to: must it be ticked? Part of what the person saw, so it is saved with the answer
NOTE = {"sv": {"needed": "Behövs innan kortet lämnas ut.", "optional": "Frivilligt. Kortet lämnas ut även om du inte kryssar i.",
               "covered": "Frivilligt. Din organisation har ett eget avtal om personuppgifter, så kortet lämnas ut även om du inte kryssar i."},
        "en": {"needed": "Needed before the card is handed over.", "optional": "Optional. The card is handed over also if you do not tick this.",
               "covered": "Optional. Your organisation has its own agreement on personal data, so the card is handed over also if you do not tick this."}}


def notice(lang: str, company: str, contact: str, months: int | None) -> dict:
    """What everyone with a sign-in reads before their first page: logging, personal data and security vetting.

    months is the setting log_retention_months. While the security log is not installed it is None, and the text then
    promises neither a time nor an IP address."""
    if lang not in LANGS:
        raise ValueError("Choose Swedish or English")
    if lang == "sv":
        return {"title": "Innan du börjar använda SISAL", "sections": [
                    {"heading": "Din användning loggas (NIS2)", "body": [
                        f"{company} loggar in- och utloggningar, nekad åtkomst, ändringar och läsning av skyddade personuppgifter i SISAL. "
                        + ("Loggen visar tid, konto, IP-adress och resultat." if months else "Loggen visar tid, konto och vad som gjordes."),
                        "Syftet är att upptäcka intrång och utreda incidenter. Verksamheter som omfattas av NIS2 måste logga enligt cybersäkerhetslagen (2025:1506).",
                        f"Säkerhetsloggen sparas i {months} månader." if months else f"{company} bestämmer hur länge loggen sparas, efter vad incidentutredningar kräver."]},
                    {"heading": "Dina personuppgifter (GDPR)", "body": [
                        f"{company} är personuppgiftsansvarig. För ditt konto sparas namn, användarnamn och dina inloggningsmetoder. Lösenord sparas bara som en kontrollsumma som inte kan läsas.",
                        f"Du kan begära att få se, rätta eller radera dina uppgifter. Kontakta {contact}. Du kan också klaga hos Integritetsskyddsmyndigheten (imy.se)."]},
                    {"heading": "Säkerhetsprövning (säkerhetsskyddslagen)", "body": [
                        "Deltar du i säkerhetskänslig verksamhet ska du säkerhetsprövas enligt säkerhetsskyddslagen (2018:585). Registerkontroll och särskild personutredning görs bara om du har samtyckt. "
                        "Det frågar vi om för sig, när du får ett kort."]},
                    {"heading": "Det här är information, inte ett samtycke", "body": ["Under What I have agreed to i menyn ser du allt du har bekräftat eller samtyckt till, med datum."]}],
                "agree": "Jag har läst informationen"}
    return {"title": "Before you start using SISAL", "sections": [
                {"heading": "Your use is logged (NIS2)", "body": [
                    f"{company} logs sign-ins and sign-outs, refused access, changes, and reading of protected personal data in SISAL. "
                    + ("The log shows time, account, IP address and result." if months else "The log shows time, account and what was done."),
                    "The purpose is to detect intrusions and investigate incidents. Organisations covered by NIS2 must keep logs under the Swedish Cybersecurity Act (cybersäkerhetslagen, 2025:1506).",
                    f"The security log is kept for {months} months." if months else f"{company} decides how long the log is kept, by what incident investigations need."]},
                {"heading": "Your personal data (GDPR)", "body": [
                    f"{company} is the data controller. For your account we keep your name, user name and sign-in methods. Passwords are kept only as a checksum that cannot be read.",
                    f"You can ask to see, correct or erase your data. Contact {contact}. You can also complain to the Swedish Authority for Privacy Protection (imy.se)."]},
                {"heading": "Security vetting (Swedish Protective Security Act, säkerhetsskyddslagen)", "body": [
                    "If you take part in security-sensitive activity, you must be security vetted under the Protective Security Act (2018:585). A register check and a special personal investigation are only made if you have consented. "
                    "We ask about that separately, when you get a card."]},
                {"heading": "This is information, not a consent", "body": ["Under What I have agreed to in the menu you see everything you have confirmed or consented to, with dates."]}],
            "agree": "I have read this"}
