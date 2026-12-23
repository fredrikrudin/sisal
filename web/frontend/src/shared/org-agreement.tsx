/** The agreement of a whole organisation about personal data (GDPR) and security (NIS2): the text, the form for the
 *  representative, and its history. Used in the customer portal and under Settings. The rules are in sisal_web/orgterms.py. */

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api } from "@/lib/api"
import { fmtTime } from "@/lib/use-api"
import { ErrorNote, StatusBadge } from "./bits"

export type OrgStatus = "none" | "accepted" | "old" | "ended"
type Lang = "sv" | "en"
export type OrgText = { title: string; sections: { heading: string; body: string[] }[]; agree: { gdpr: string; nis: string; sign: string } }
type Entry = { id: number; what: "accepted" | "ended"; at: string; version: string; lang: Lang; text: Record<Lang, OrgText> | null; how: "portal" | "admin"
  by: string | null; name: string | null; title: string; reference: string }
/** From /api/customer/agreement and /api/settings/org-agreements. ref is "own" or the partner's id. */
export type OrgAgreement = { ref: string; name: string; own: boolean; people: number; status: OrgStatus; at: string | null; version: string; text: Record<Lang, OrgText>; history: Entry[] }

const LABEL: Record<OrgStatus, string> = { none: "Not accepted", accepted: "Accepted", old: "Accepted, new text to read", ended: "Ended" }
const TONE: Record<OrgStatus, string> = { none: "pending", accepted: "approved", old: "pending", ended: "ended" }
export const OrgBadge = ({ status }: { status: OrgStatus }) => <StatusBadge status={TONE[status]} label={LABEL[status]} />

const T = {
  sv: { name: "Företrädarens namn", title: "Titel", reference: "Hänvisning till det undertecknade papperet", accept: "Godkänn avtalet", hint: "Båda delarna behövs." },
  en: { name: "The representative's name", title: "Title", reference: "Reference to the signed paper", accept: "Accept the agreement", hint: "Both parts are needed." },
}
const TICKS = ["gdpr", "nis", "sign"] as const
const CLEAR = { gdpr: false, nis: false, sign: false }

/** The paragraphs of the agreement. */
export const OrgTextBody = ({ text }: { text: OrgText }) => (
  <>{text.sections.map((s) => <section key={s.heading} className="grid gap-1.5"><h3 className="font-semibold">{s.heading}</h3>{s.body.map((p) => <p key={p} className="text-sm leading-relaxed">{p}</p>)}</section>)}</>
)

/** url takes the acceptance, and url + "/end" ends it. paper: an admin enters what a partner has signed on paper. */
export function OrgAgreementView({ data, url, paper, onChanged }: { data: OrgAgreement; url: string; paper?: boolean; onChanged: () => Promise<unknown> }) {
  const [lang, setLang] = useState<Lang>("sv")
  const [ticked, setTicked] = useState(CLEAR)
  const [who, setWho] = useState({ name: "", title: "", reference: "" })
  const [ending, setEnding] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const x = data.text[lang], t = T[lang], inForce = data.status === "accepted" || data.status === "old", last = data.history[0]
  async function run(path: string, body?: unknown) {
    setBusy(true); setErr(null)
    try { await api.post(path, body); setTicked(CLEAR); setWho({ name: "", title: "", reference: "" }); setEnding(false); await onChanged() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const ready = TICKS.every((k) => ticked[k]) && who.name.trim().length > 1 && who.title.trim().length > 1 && (!paper || who.reference.trim().length > 1)
  return (
    <div className="grid gap-5">
      <div className="bg-muted/60 grid gap-2 rounded-lg p-4 text-sm">
        <div className="flex flex-wrap items-center gap-2"><OrgBadge status={data.status} />{last && <span>{fmtTime(last.at)}{last.name && `, ${last.name}, ${last.title}`}{last.reference && `, ${last.reference}`}</span>}</div>
        <p>{inForce ? `It covers all ${data.people} people in ${data.name}, and everyone added later. Their cards do not wait for a tick about personal data.`
          : `When it is accepted it covers all ${data.people} people in ${data.name}, and everyone added later.`} Each person is still shown the text about personal data. Security vetting (säkerhetsskyddslagen) is always each person's own answer.</p>
        {inForce && !ending && <div><Button variant="outline" size="sm" onClick={() => setEnding(true)}>End the agreement</Button></div>}
        {inForce && ending && (
          <div role="group" aria-label="End the agreement" className="grid gap-2">
            <p className="font-medium">Cards in use go on. Cards not yet handed over then wait for each person's own consent, if the security policy asks for it.</p>
            <div className="flex gap-2"><Button size="sm" variant="destructive" disabled={busy} onClick={() => void run(`${url}/end`)}>End it now</Button><Button size="sm" variant="outline" onClick={() => setEnding(false)}>Keep it</Button></div>
          </div>
        )}
      </div>
      <div className="grid gap-4" lang={lang}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">{x.title}</h2>
          <div className="flex gap-1" role="group" aria-label="Språk / Language">
            {(["sv", "en"] as const).map((l) => <Button key={l} size="sm" variant={l === lang ? "default" : "outline"} aria-pressed={l === lang} onClick={() => setLang(l)}>{l === "sv" ? "Svenska" : "English"}</Button>)}
          </div>
        </div>
        <OrgTextBody text={x} />
        {data.status !== "accepted" && (
          <form className="grid gap-3 rounded-lg border p-4" onSubmit={(e) => { e.preventDefault(); void run(url, { version: data.version, lang, gdpr: ticked.gdpr, nis: ticked.nis, may_sign: ticked.sign, ...who }) }}>
            {TICKS.map((k) => (
              <label key={k} className="flex cursor-pointer items-start gap-3 text-sm font-medium">
                <input type="checkbox" className="mt-0.5 size-5 shrink-0" checked={ticked[k]} onChange={(e) => setTicked({ ...ticked, [k]: e.target.checked })} />
                {paper && k === "sign" ? (lang === "sv" ? `Företrädaren får ingå avtal för ${data.name}.` : `The representative may sign for ${data.name}.`) : x.agree[k]}
              </label>
            ))}
            <div className="grid gap-3 sm:grid-cols-2">
              {(["name", "title", ...(paper ? ["reference" as const] : [])] as const).map((k) => (
                <div key={k} className="grid gap-1.5"><Label htmlFor={`org-${k}`}>{t[k]}</Label><Input id={`org-${k}`} maxLength={100} value={who[k]} onChange={(e) => setWho({ ...who, [k]: e.target.value })} /></div>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-3"><Button type="submit" disabled={busy || !ready}>{t.accept}</Button><span className="text-muted-foreground text-sm">{t.hint}</span></div>
          </form>
        )}
      </div>
      <ErrorNote message={err} />
      {data.history.length > 0 && (
        <section className="grid gap-2">
          <h2 className="font-semibold">History</h2>
          <ul className="grid gap-2 text-sm">
            {data.history.map((h) => (
              <li key={h.id} className="grid gap-1 border-b pb-2 last:border-0">
                <span>{fmtTime(h.at)}: <b>{h.what}</b>{h.name && ` by ${h.name}, ${h.title}`}. {h.how === "portal" ? "In the customer portal" : "Entered by an admin"}{h.by && ` (${h.by})`}{h.reference && `. ${h.reference}`}.</span>
                {h.text && <details><summary className="text-primary cursor-pointer">The text that was accepted</summary><div className="mt-2 grid gap-3" lang={h.lang}><OrgTextBody text={h.text[h.lang]} /></div></details>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
