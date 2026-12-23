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
import { OrgBadge, type OrgStatus } from "@/shared/org-agreement"

/** The part of a card from _card_out() in views/admin.py that is about consent. */
export type CardConsent = {
  consent: ConsentState & { witness: string | null }; consent_missing: string | null
  consent_required: { gdpr: boolean; ssl: boolean }; consent_shown: string | null
  org_agreement: { name: string; status: OrgStatus; at: string | null } | null       // null for a guest
  consent_history: { at: string; gdpr: boolean; ssl: boolean; unticked: ("gdpr" | "ssl")[]; withdrawn: boolean; how: string; witness: string | null; version: string; by_other: "signed_in" | "address" | null }[]
}
const HOW: Record<string, string> = { desk: "at the desk", link: "by link", reply: "by e-mail reply", signed_in: "in My SISAL" }
/** Why the answer by link may not be the holder's own, from link_doubt() in repo.py. */
const DOUBT: Record<string, string> = {
  address: "This answer came from the same network address as the admin who made the link. The holder may have been on the same network. If not, ask them here.",
  signed_in: "Whoever answered was signed in to My SISAL as someone else than the holder. Ask the holder here.",
}
const MAIL: Record<string, string> = { sent: "Sent. The mail has the text and a link to answer.", failed: "The mail could not be sent. See Settings > Sent e-mail.", not_set_up: "E-mail is not set up, so nothing was sent.", no_address: "Write an address." }
/** One part of an answer in words: a part that was optional and left without a tick is not called a no. */
const said = (a: CardConsent["consent_history"][number], k: "gdpr" | "ssl") => a[k] ? "yes" : a.unticked.includes(k) ? "not ticked (optional)" : "no"
type Qr = { size: number; d: string }

export function ConsentBox({ cardId, card, onChanged }: { cardId: number; card: CardConsent; onChanged: () => Promise<unknown> }) {
  const [show, setShow] = useState<"desk" | "qr" | null>(null)
  const { data, error, reload } = useApi<ConsentData & { email: string | null; reply: { sent_at: string; until: string; unclear: number; other_sender: number } | null }>(`/api/admin/cards/${cardId}/consent`)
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
          Personal data: <b>{said(last, "gdpr")}</b>. Security vetting: <b>{said(last, "ssl")}</b>. {fmtTime(last.at)}, {HOW[last.how]}{last.witness ? `, witness ${last.witness}` : ""}.
          {card.consent_history.length > 1 && <span className="text-muted-foreground"> {card.consent_history.length} answers in all.</span>}
        </p>
      )}
      {last?.by_other && <p className="text-warning text-sm">{DOUBT[last.by_other]}</p>}
      {card.consent_missing && <p className="text-muted-foreground text-sm">{card.consent_missing}. {card.consent_required.gdpr || card.consent_required.ssl ? "It is needed" : "Show it, or send it by e-mail,"} before the card is handed over.</p>}
      {!last && card.consent_shown && <p className="text-muted-foreground text-sm">The text was shown or sent {fmtTime(card.consent_shown)}. No answer.</p>}
      {card.org_agreement && (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">Agreement of {card.org_agreement.name}: <OrgBadge status={card.org_agreement.status} />
          {(card.org_agreement.status === "accepted" || card.org_agreement.status === "old") && <span className="text-muted-foreground">The tick for personal data is optional.</span>}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" onClick={() => { setShow("desk"); if (!card.consent_shown) void run(() => api.post(`/api/admin/cards/${cardId}/consent/shown`)) }}><MonitorCheck /> Show on this screen</Button>
        <Button variant="outline" size="sm" onClick={() => void run(async () => { setQr((await api.post<{ qr: Qr }>(`/api/admin/cards/${cardId}/consent/link`)).qr); setShow("qr") })}><QrCode /> Answer on their phone</Button>
      </div>
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { setMsg(MAIL[(await api.post<{ status: string }>(`/api/admin/cards/${cardId}/consent/mail`, { to })).status]); await reload() }) }}>
        <Input type="email" className="h-8 max-w-64" aria-label="The holder's e-mail" placeholder="The holder's e-mail" value={to} onChange={(e) => setTyped(e.target.value)} />
        <Button variant="outline" size="sm" type="submit" disabled={!to}><Mail /> Send by e-mail</Button>
      </form>
      {data?.reply && (
        <p className="text-muted-foreground text-sm">Asked by e-mail {fmtTime(data.reply.sent_at)}. They can answer by replying until {fmtTime(data.reply.until)}.
          {data.reply.unclear > 0 && <b className="text-foreground"> A reply came that was not a clear answer, so it does not count. Ask them here instead.</b>}
          {data.reply.other_sender > 0 && <b className="text-foreground"> A reply came from another address than the mail was sent to, so it does not count. Ask them here, or send the mail to the address they use.</b>}</p>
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
