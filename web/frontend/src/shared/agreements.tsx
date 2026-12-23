/** What the signed-in person has confirmed and consented to, with dates and the exact text. The same page on both sites. */

import { Link } from "react-router"
import { useAuth } from "@/lib/auth"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "./bits"
import { ConsentBadge, type ConsentStatus, type Part } from "./consent"
import { NoticeBody, type NoticeText } from "./notice"

type Answer = { at: string; gdpr: boolean; ssl: boolean; withdrawn: boolean; how: string; lang: string; text: { gdpr: Part; ssl: Part } }
type Agreements = {
  notices: { at: string; version: string; lang: string; text: NoticeText }[]
  cards: { card_no: string; design: string; status: string; answers: Answer[] }[]
}
const HOW: Record<string, string> = { desk: "at the desk", link: "by link", reply: "by e-mail reply", signed_in: "in My SISAL" }
const status = (a: Answer): ConsentStatus => a.withdrawn ? "withdrawn" : a.gdpr && a.ssl ? "given" : a.gdpr || a.ssl ? "partly" : "declined"

/** Folded away until someone wants to read it. */
const Fold = ({ label, lang, children }: { label: string; lang: string; children: React.ReactNode }) => (
  <details className="text-sm"><summary className="text-primary cursor-pointer">{label}</summary><div className="mt-3 grid gap-3" lang={lang}>{children}</div></details>
)

export function AgreementsPage() {
  const { me } = useAuth()
  const { data, error } = useApi<Agreements>("/api/auth/agreements")
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="What I have agreed to" description="Everything you have confirmed or consented to, with the date and the text you saw." />
      <div className="grid gap-6">
        <Section title="Consent for your cards" description="Personal data (GDPR) and security vetting (säkerhetsskyddslagen). You can withdraw it at any time.">
          {data.cards.length ? (
            <ul className="grid gap-5">
              {data.cards.map((c) => (
                <li key={c.card_no} className="grid gap-3 border-b pb-5 last:border-0 last:pb-0">
                  <div className="flex flex-wrap items-center gap-2"><span className="font-mono font-medium">{c.card_no}</span><span className="text-muted-foreground text-sm">{c.design}</span><StatusBadge status={c.status} /></div>
                  {!c.answers.length && <div><ConsentBadge status="none" /></div>}
                  {c.answers.map((a) => (
                    <div key={a.at} className="grid gap-1.5">
                      <div className="flex flex-wrap items-center gap-2 text-sm"><ConsentBadge status={status(a)} /> <span>{fmtTime(a.at)}, {HOW[a.how]}. Personal data: <b>{a.gdpr ? "yes" : "no"}</b>. Security vetting: <b>{a.ssl ? "yes" : "no"}</b>.</span></div>
                      <Fold label="The text you saw" lang={a.lang}>
                        {[a.text.gdpr, a.text.ssl].map((p) => <section key={p.heading} className="grid gap-1.5"><h3 className="font-semibold">{p.heading}</h3>{p.body.map((x, i) => <p key={i}>{x}</p>)}<p className="font-medium">{p.agree}</p></section>)}
                      </Fold>
                    </div>
                  ))}
                </li>
              ))}
            </ul>
          ) : <Empty>You have no cards.</Empty>}
          <p className="text-muted-foreground mt-4 text-sm">
            {me?.account?.kind === "user" ? <>Answer, change or withdraw under <Link className="underline" to="/user/cards">Cards</Link>.</> : "To answer, change or withdraw, use the link in your e-mail, or ask the desk for a new one."}
          </p>
        </Section>
        <Section title="Information you have read" description="Shown at your first sign-in, and again when it changes. This is information, not a consent.">
          <ul className="grid gap-4">
            {data.notices.map((n) => <li key={n.at} className="grid gap-1.5"><span className="text-sm font-medium">{n.text.title}, {fmtTime(n.at)}</span><Fold label="The text you saw" lang={n.lang}><NoticeBody text={n.text} /></Fold></li>)}
          </ul>
        </Section>
      </div>
    </>
  )
}
