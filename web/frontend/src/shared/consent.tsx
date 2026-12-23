/** The consent for a card: the text, one checkbox for each part, and "I consent". Used on the desk's screen, in My SISAL and
 *  on the page behind the link. The text and the meaning of the answers are in sisal_web/consent.py. */

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { fmtTime } from "@/lib/use-api"
import { ErrorNote, StatusBadge } from "@/shared/bits"

export type ConsentStatus = "none" | "given" | "partly" | "declined" | "withdrawn"
/** The latest answer, from consent_state() in repo.py. */
export type ConsentState = { status: ConsentStatus; gdpr: boolean; ssl: boolean; at: string | null; how: string | null; version: string | null }
type Lang = "sv" | "en"
export type Part = { heading: string; body: string[]; agree: string }
/** What every consent address answers with. */
export type ConsentData = { card_no: string; design: string; state: ConsentState; text: Record<Lang, { title: string; gdpr: Part; ssl: Part }> }
export type ConsentAnswer = { gdpr: boolean; ssl: boolean; lang: Lang }

const LABEL: Record<ConsentStatus, string> = { none: "Consent not answered", given: "Consent given", partly: "Consent to one part", declined: "Consent refused", withdrawn: "Consent withdrawn" }
const TONE: Record<ConsentStatus, string> = { none: "pending", given: "approved", partly: "pending", declined: "denied", withdrawn: "denied" }

/** The status in words and colour. */
export const ConsentBadge = ({ status }: { status: ConsentStatus }) => <StatusBadge status={TONE[status]} label={LABEL[status]} />

const T = {
  sv: { yes: "Jag samtycker", no: "Jag samtycker inte", withdraw: "Återkalla mitt samtycke", card: "Kort", given: "Du samtyckte", partly: "Du samtyckte till en del", declined: "Du tackade nej", withdrawn: "Du återkallade ditt samtycke", hint: "Kryssa i det du samtycker till. Varje del är ett eget val.", saved: "Ditt svar är sparat." },
  en: { yes: "I consent", no: "I do not consent", withdraw: "Withdraw my consent", card: "Card", given: "You consented", partly: "You consented to one part", declined: "You said no", withdrawn: "You withdrew your consent", hint: "Tick what you consent to. Each part is a choice of its own.", saved: "Your answer is saved." },
}

/** Nothing is ticked from the start, because a box ticked in advance is not a consent. onAnswer saves the answer and may throw. */
export function ConsentForm({ data, onAnswer }: { data: ConsentData; onAnswer: (a: ConsentAnswer) => Promise<unknown> }) {
  const [lang, setLang] = useState<Lang>("sv")
  const [ticked, setTicked] = useState({ gdpr: false, ssl: false })
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const x = data.text[lang], t = T[lang], s = data.state
  async function send(a: { gdpr: boolean; ssl: boolean }) {
    setBusy(true); setErr(null); setSaved(false)
    try { await onAnswer({ ...a, lang }); setTicked({ gdpr: false, ssl: false }); setSaved(true) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <div className="grid gap-5" lang={lang}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted-foreground text-sm">{t.card} <span className="text-foreground font-mono font-medium">{data.card_no}</span></p>
        <div className="flex gap-1" role="group" aria-label="Språk / Language">
          {(["sv", "en"] as const).map((l) => <Button key={l} size="sm" variant={l === lang ? "default" : "outline"} aria-pressed={l === lang} onClick={() => setLang(l)}>{l === "sv" ? "Svenska" : "English"}</Button>)}
        </div>
      </div>
      {s.at && s.status !== "none" && <p role="status" className="bg-muted rounded-md px-3 py-2 text-sm">{saved && `${t.saved} `}{t[s.status]}, {fmtTime(s.at)}.</p>}
      {(["gdpr", "ssl"] as const).map((k) => (
        <section key={k} className="grid gap-2 rounded-lg border p-4">
          <h3 className="font-semibold">{x[k].heading}</h3>
          {x[k].body.map((p, i) => <p key={i} className="text-sm leading-relaxed">{p}</p>)}
          <label className="bg-muted/60 mt-1 flex cursor-pointer items-start gap-3 rounded-md p-3 text-sm font-medium">
            <input type="checkbox" className="mt-0.5 size-5 shrink-0" checked={ticked[k]} onChange={(e) => setTicked({ ...ticked, [k]: e.target.checked })} />
            {x[k].agree}
          </label>
        </section>
      ))}
      <ErrorNote message={err} />
      <p className="text-muted-foreground text-sm">{t.hint}</p>
      <div className="flex flex-wrap gap-2">
        <Button size="lg" disabled={busy || !(ticked.gdpr || ticked.ssl)} onClick={() => void send(ticked)}>{t.yes}</Button>
        <Button size="lg" variant="outline" disabled={busy} onClick={() => void send({ gdpr: false, ssl: false })}>{s.gdpr || s.ssl ? t.withdraw : t.no}</Button>
      </div>
    </div>
  )
}
