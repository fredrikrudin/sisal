/** The holder's consent, in the card dialog: what they answered and when, and three ways to ask them. */

import { useState } from "react"
import { Mail, MonitorCheck, QrCode } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { ErrorNote, Loading } from "@/shared/bits"
import { ConsentBadge, ConsentForm, type ConsentData, type ConsentState } from "@/shared/consent"

/** The part of a card from _card_out() in views/admin.py that is about consent. */
export type CardConsent = {
  consent: ConsentState & { witness: string | null }; consent_missing: string | null
  consent_history: { at: string; gdpr: boolean; ssl: boolean; withdrawn: boolean; how: string; witness: string | null; version: string }[]
}
const HOW: Record<string, string> = { desk: "at the desk", link: "by link", reply: "by e-mail reply", signed_in: "in My SISAL" }
const MAIL: Record<string, string> = { sent: "Sent. The mail has the text and a link to answer.", failed: "The mail could not be sent. See Settings > Sent e-mail.", not_set_up: "E-mail is not set up, so nothing was sent.", no_address: "Write an address." }
type Qr = { size: number; d: string }

export function ConsentBox({ cardId, card, onChanged }: { cardId: number; card: CardConsent; onChanged: () => Promise<unknown> }) {
  const [show, setShow] = useState<"desk" | "qr" | null>(null)
  const { data, error, reload } = useApi<ConsentData & { email: string | null; reply: { sent_at: string; until: string; unclear: number } | null }>(`/api/admin/cards/${cardId}/consent`)
  const [qr, setQr] = useState<Qr | null>(null)
  const [typed, setTyped] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const to = typed ?? data?.email ?? ""                // the guest's address from the visit, until something else is written
  async function run(fn: () => Promise<unknown>) {
    setErr(null); setMsg(null)
    try { await fn() } catch (e) { setErr((e as Error).message) }
  }
  const last = card.consent_history.at(-1)
  return (
    <section className="grid gap-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">Consent: GDPR and säkerhetsskyddslagen</h3>
        <ConsentBadge status={card.consent.status} />
      </div>
      {last && (
        <p className="text-sm">
          Personal data: <b>{last.gdpr ? "yes" : "no"}</b>. Security vetting: <b>{last.ssl ? "yes" : "no"}</b>. {fmtTime(last.at)}, {HOW[last.how]}{last.witness ? `, witness ${last.witness}` : ""}.
          {card.consent_history.length > 1 && <span className="text-muted-foreground"> {card.consent_history.length} answers in all.</span>}
        </p>
      )}
      {card.consent_missing && <p className="text-muted-foreground text-sm">{card.consent_missing}. It is needed before the card is handed over.</p>}
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" onClick={() => setShow("desk")}><MonitorCheck /> Show on this screen</Button>
        <Button variant="outline" size="sm" onClick={() => void run(async () => { setQr((await api.post<{ qr: Qr }>(`/api/admin/cards/${cardId}/consent/link`)).qr); setShow("qr") })}><QrCode /> Answer on their phone</Button>
      </div>
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { setMsg(MAIL[(await api.post<{ status: string }>(`/api/admin/cards/${cardId}/consent/mail`, { to })).status]); await reload() }) }}>
        <Input type="email" className="h-8 max-w-64" aria-label="The holder's e-mail" placeholder="The holder's e-mail" value={to} onChange={(e) => setTyped(e.target.value)} />
        <Button variant="outline" size="sm" type="submit" disabled={!to}><Mail /> Send by e-mail</Button>
      </form>
      {data?.reply && (
        <p className="text-muted-foreground text-sm">Asked by e-mail {fmtTime(data.reply.sent_at)}. They can answer by replying until {fmtTime(data.reply.until)}.
          {data.reply.unclear > 0 && <b className="text-foreground"> A reply came that was not a clear answer, so it does not count. Ask them here instead.</b>}</p>
      )}
      {msg && <p role="status" className="text-sm">{msg}</p>}
      <ErrorNote message={err ?? error} />
      <Dialog open={show === "desk"} onOpenChange={(o) => { if (!o) { setShow(null); void onChanged() } }}>
        <DialogContent className="max-h-[94vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Samtycke / Consent</DialogTitle>
            <DialogDescription>Turn the screen to the card holder. They read, tick and answer themselves. You are saved as the witness.</DialogDescription>
          </DialogHeader>
          {data ? <ConsentForm data={data} onAnswer={async (a) => { await api.post(`/api/admin/cards/${cardId}/consent`, a); await reload() }} /> : <Loading />}
        </DialogContent>
      </Dialog>
      <Dialog open={show === "qr"} onOpenChange={(o) => { if (!o) { setShow(null); setQr(null); void onChanged() } }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Answer on their phone</DialogTitle>
            <DialogDescription>The card holder scans the code, reads the text and answers. Close this when they are done.</DialogDescription>
          </DialogHeader>
          {qr && <svg role="img" aria-label="QR code to the consent page" viewBox={`0 0 ${qr.size} ${qr.size}`} className="mx-auto w-64 bg-white p-2"><path d={qr.d} fill="#000" /></svg>}
        </DialogContent>
      </Dialog>
    </section>
  )
}
