/** About this system, the same page on both sites. Only things that are built belong here: check that before adding a line. */

import { useState } from "react"
import { BadgeCheck, CarFront, Fingerprint, FileCheck, KeyRound, LockKeyhole, ScanLine, Users } from "lucide-react"
import { Card, CardContent } from "@/components/ui/card"
import { PageHeader } from "./bits"
import { LangButtons } from "./notice"

const ICONS = [BadgeCheck, Fingerprint, Users, ScanLine, CarFront, LockKeyhole, FileCheck, KeyRound]
const TEXT = {
  sv: { title: "Om systemet", lead: "SISAL, Secure Identity System Authentication and Logon, håller ihop vem du är, vilket kort du har och vart du får gå.", items: [
    ["Ett kort, från beställning till utlämning", "Kortet beställs, godkänns, skrivs ut och lämnas ut mot legitimation, och varje steg loggas. Det börjar gälla först när du har det i handen."],
    ["Ett lösenord räcker aldrig", "Alla loggar in med två faktorer. Administratörer har inget lösenord alls, bara passkey."],
    ["Ingen godkänner sig själv", "Ingen kan hantera sitt eget kort eller sin egen behörighet, oavsett roll. En andra person kan krävas för kort och behörighet."],
    ["Kontrollera ett kort på en sekund", "Skanna QR-koden: grönt eller rött direkt. Sidan visar aldrig namn eller foto för den som skannar."],
    ["Gäster får ett bra mottagande", "Förregistrering, biljett via e-post, tillfälligt kort och parkering. Uppgifterna raderas av sig själva efter besöket."],
    ["Känsliga uppgifter är krypterade", "Namn och personnummer krypteras var för sig med AES-256. Den som läser ett helt personnummer måste ange varför, och det loggas."],
    ["Du ser vad du har sagt ja till", "Varje samtycke sparas med datum och exakt text, och du kan återkalla det på samma sätt som du lämnade det."],
    ["Du har koll på ditt konto", "Du ser dina egna dörrhändelser och varje ändring av dina inloggningsmetoder, och du kan spärra ett borttappat kort direkt."]] },
  en: { title: "About this system", lead: "SISAL, Secure Identity System Authentication and Logon, keeps together who you are, which card you have and where you may go.", items: [
    ["One card, from order to hand-over", "A card is ordered, approved, printed and handed over against an ID document, and every step is logged. It starts to work only when it is in your hand."],
    ["A password is never enough", "Everyone signs in with two factors. Administrators have no password at all, only passkeys."],
    ["Nobody approves themselves", "Nobody can handle their own card or their own access, whatever their role. A second person can be required for cards and access."],
    ["Check a card in a second", "Scan the QR code: green or red at once. The page never shows the name or photo to whoever scans."],
    ["Guests are well received", "Pre-registration, a ticket by e-mail, a temporary card and parking. Their details delete themselves after the visit."],
    ["Sensitive data is encrypted", "Names and personnummer are encrypted one by one with AES-256. Whoever reads a full personnummer must say why, and it is logged."],
    ["You see what you said yes to", "Every consent is saved with its date and exact text, and you can withdraw it the same way you gave it."],
    ["You keep an eye on your account", "You see your own door events and every change to your sign-in methods, and you can stop a lost card at once."]] },
}

export function AboutPage() {
  const [lang, setLang] = useState<"sv" | "en">("en")
  const t = TEXT[lang]
  return (
    <div lang={lang}>
      <PageHeader title={t.title} description={t.lead} actions={<LangButtons lang={lang} onChange={setLang} />} />
      <div className="grid gap-4 sm:grid-cols-2">
        {t.items.map(([title, body], i) => {
          const Icon = ICONS[i]
          return <Card key={title}><CardContent className="flex gap-4">
            <span className="bg-primary/10 text-primary flex size-10 shrink-0 items-center justify-center rounded-lg [&_svg]:size-5" aria-hidden="true"><Icon /></span>
            <div className="grid content-start gap-1"><h2 className="font-semibold">{title}</h2><p className="text-muted-foreground text-sm leading-relaxed">{body}</p></div>
          </CardContent></Card>
        })}
      </div>
    </div>
  )
}
