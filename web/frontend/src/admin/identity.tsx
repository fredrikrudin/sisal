/** The identity check shown before a card or an enrolment code is given out. */

import { Badge } from "@/components/ui/badge"
import { fmtDate, useApi } from "@/lib/use-api"
import { PERSON_KIND } from "@/shared/bits"
import { CardFront, type CardLayout } from "@/shared/id-card"
import type { IdScan } from "@/lib/scanner"
import { ID_DOCUMENTS, IdScanCheck } from "./id-document"

type Identity = {
  photo: string | null
  photo_status: string | null
  old_card: { status: string; end_reason: string | null; card_no: string; layout: CardLayout; handed_over_by: string | null; id_check: string | null } | null
  facts: {
    name: string; pnr_masked: string | null; kind: string; org: string | null; role: string | null; home_site: string; blocked: boolean
    cards: { card_no: string; status: string; valid_to: string; end_reason: string | null }[]
    accounts: { username: string; passkeys: number; app: boolean }[]
    zones: string[]
  }
}

/** One label and value in the list of facts. */
function Fact({ k, v }: { k: string; v: React.ReactNode }) {
  return <><dt className="text-muted-foreground">{k}</dt><dd className="font-medium">{v}</dd></>
}

/** Before a card or an enrolment code: compare the person at the desk with the photo, their latest card
 *  and what SISAL knows. The personnummer is shown masked only. Opening it is logged. onIdRead: see IdScanCheck. */
export function IdentityCheck({ personId, onIdRead }: { personId: number; onIdRead?: (kind: IdScan["kind"] | null) => void }) {
  const { data: d, error } = useApi<Identity>(`/api/admin/people/${personId}/identity`)
  if (error) return <p className="text-destructive text-sm">{error}</p>
  if (!d) return <p className="text-muted-foreground text-sm">Loading identity details…</p>
  const f = d.facts
  return (
    <section aria-label="Check who this is" className="bg-muted/40 grid gap-3 rounded-lg border p-3" data-identity-check>
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Check who this is</h3>
        {f.blocked && <Badge variant="destructive">Blocked</Badge>}
      </div>
      <div className="flex flex-wrap items-start gap-4">
        {d.old_card ? (
          <figure className="grid justify-items-center gap-1">
            <CardFront layout={d.old_card.layout} zoom={0.8} />
            <figcaption className="text-muted-foreground text-xs">
              {d.old_card.status === "active" ? "Current card" : `Last card, ended${d.old_card.end_reason ? ` (${d.old_card.end_reason})` : ""}`}
            </figcaption>
          </figure>
        ) : (
          <figure className="grid justify-items-center gap-1">
            {d.photo
              ? <img src={d.photo} alt={`Photo on file of ${f.name}`} className="h-[130px] w-[98px] rounded object-cover" />
              : <div className="bg-muted text-muted-foreground flex h-[130px] w-[98px] items-center justify-center rounded text-center text-xs">No approved picture</div>}
            <figcaption className="text-muted-foreground text-xs">Photo on file</figcaption>
          </figure>
        )}
        <dl className="grid min-w-52 flex-1 grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
          <Fact k="Name" v={f.name} />
          <Fact k="Personnummer" v={<span className="font-mono">{f.pnr_masked ?? "Not stored"}</span>} />
          <Fact k={f.org ? "Company" : "Title"} v={f.org ?? f.role ?? "–"} />
          <Fact k="Type" v={PERSON_KIND[f.kind] ?? f.kind} />
          <Fact k="Home site" v={f.home_site} />
          {d.old_card && <Fact k="Card number" v={<span className="font-mono">{d.old_card.card_no}</span>} />}
          {d.old_card?.handed_over_by && <Fact k="Handed over by" v={`${d.old_card.handed_over_by}${d.old_card.id_check ? `, after ${(ID_DOCUMENTS[d.old_card.id_check]?.label ?? d.old_card.id_check).replace(/^[A-Z](?=[a-z])/, (x) => x.toLowerCase())}` : ""}`} />}
          <Fact k="Earlier cards" v={f.cards.filter((c) => c.card_no !== d.old_card?.card_no).map((c) => `${c.card_no} (${c.end_reason ?? c.status})`).join(", ") || "None"} />
          <Fact k="Sign-in" v={f.accounts.map((a) => a.username).join(", ") || "No account"} />
          <Fact k="Zones now" v={f.zones.join(", ") || "None"} />
          {d.old_card && <Fact k="Card valid to" v={fmtDate(d.old_card.layout.valid_to)} />}
        </dl>
      </div>
      <p className="text-muted-foreground text-xs">
        Compare the face with the photo, and the name and birth date with their ID document. Ask for something only they know, such as their company or old card number.
        {d.photo_status === "new" && " A new picture of them is waiting for approval."}
      </p>
      <IdScanCheck personId={personId} onRead={onIdRead} />
    </section>
  )
}
