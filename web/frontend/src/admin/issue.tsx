/** Cards and access at the desk. */

import { useEffect, useState } from "react"
import { CreditCard, DoorOpen, ScanFace } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import { useApi } from "@/lib/use-api"
import { ErrorNote } from "@/shared/bits"
import { IdentityCheck } from "./identity"
import { PhotoChoice } from "./photo"

type Options = { role: string; zones: string[]; places: string[]; zones_at: Record<string, string[]>; designs: string[]; second_approver_cards: boolean; second_approver_access: boolean; second_approver_guests: boolean }

/** A labelled drop-down. items are pairs of value and text. */
export function Pick({ label, value, onChange, items }: { label: string; value: string; onChange: (v: string) => void; items: [string, string][] }) {
  return (
    <div className="grid gap-2">
      <Label>{label}</Label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger className="w-full"><SelectValue placeholder="Choose" /></SelectTrigger>
        <SelectContent>{items.map(([v, t]) => <SelectItem key={v} value={v}>{t}</SelectItem>)}</SelectContent>
      </Select>
    </div>
  )
}

/** Issue or reissue a card, and give everyday access. Used by issuers (guard, helpdesk) and admins.
 *  After a scan, startCard opens the card form at once, and onBusy tells when a form is open. */
export function IssueActions({ personId, name, hasActiveCard, cardOnWay, kind, onDone, startCard, onBusy, accessOnly }: {
  personId: number; name: string; hasActiveCard: boolean; cardOnWay: boolean; kind: string; onDone: (cardId?: number) => void
  startCard?: boolean; onBusy?: (busy: boolean) => void; accessOnly?: boolean              // a person of another site: their own site handles the card
}) {
  const { data: o } = useApi<Options>(`/api/admin/grant-options?person=${personId}`)
  const [open, setOpen] = useState<"card" | "access" | "who" | null>(null)
  const [reason, setReason] = useState("")
  const [design, setDesign] = useState("")
  const [zone, setZone] = useState("")
  const [place, setPlace] = useState("")
  const [days, setDays] = useState(90)
  const [cardDays, setCardDays] = useState(30)
  const [issuerNote, setNoteText] = useState("")
  const [report, setReport] = useState(false)
  const [hold, setHold] = useState(false)
  const [photoId, setPhotoId] = useState<number | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const issuer = o?.role === "issuer"
  const guest = kind === "guest"
  const second = guest ? o?.second_approver_guests : o?.second_approver_cards
  const secondAccess = guest ? issuer && o?.second_approver_guests : o?.second_approver_access

  function start(what: "card" | "access" | "who") {
    setErr(null); setReason(hasActiveCard ? "" : "new"); setDesign(guest ? "Temporary" : "Standard"); setCardDays(30); setNoteText(""); setReport(false); setHold(false)
    setZone(""); setPlace(""); setDays(90); setOpen(what)
  }
  useEffect(() => { if (startCard && !cardOnWay) start("card") }, [])     // once, when the component appears
  useEffect(() => { onBusy?.(open !== null) }, [open, onBusy])
  async function orderCard() {
    setErr(null)
    try {
      const c = await api.post<{ id: number; card_no: string; status: string }>(`/api/admin/people/${personId}/cards`, { reason, design, days: design === "Temporary" && !guest ? cardDays : undefined,
        note: issuerNote.trim() || undefined, report_security: report, hold, photo_id: photoId ?? undefined })
      setOpen(null)
      setNote(hold ? `Card ${c.card_no} is held until an admin approves it.${report ? " Your security report is sent to the admins." : ""}`
        : c.status === "approved" ? `Card ${c.card_no} is ready to print.${report ? " Your security report is sent to the admins." : ""}`
        : `Card ${c.card_no} is ordered. Someone else must approve it before printing.${report ? " Your security report is sent to the admins." : ""}`)
      onDone(c.id)
    } catch (e) { setErr((e as Error).message) }
  }
  async function giveAccess() {
    setErr(null)
    try {
      const r = await api.post<{ status: string }>(`/api/admin/people/${personId}/access`, { zone, place, days })
      setOpen(null)
      const r2 = r as { status: string; days?: number }
      const d = r2.days ?? days
      const capped = d < days ? ` (shortened to ${d} days: access ends with the ${guest ? "visit" : "card"})` : ""
      setNote(r.status === "pending" ? `${zone} at ${place} for ${d} days waits for a second person under Approvals.${capped}` : `${zone} at ${place} given for ${d} days.${capped}`)
      onDone()
    } catch (e) { setErr((e as Error).message) }
  }

  return (
    <>
      <div className="flex flex-wrap gap-2">
        {!cardOnWay && !accessOnly && <Button variant="outline" size="sm" onClick={() => start("card")}><CreditCard /> {hasActiveCard ? "Reissue card" : "Issue card"}</Button>}
        <Button variant="outline" size="sm" onClick={() => start("access")}><DoorOpen /> Give access</Button>
        {!accessOnly && <Button variant="outline" size="sm" onClick={() => start("who")}><ScanFace /> Check who this is</Button>}
      </div>
      <Dialog open={open === "who"} onOpenChange={(v) => !v && setOpen(null)}>
        <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>Check who this is: {name}</DialogTitle>
            <DialogDescription>Compare the person at the desk with what SISAL holds. This look is logged.</DialogDescription>
          </DialogHeader>
          {open === "who" && <IdentityCheck personId={personId} />}
        </DialogContent>
      </Dialog>
      {note && <p className="text-muted-foreground text-sm">{note}</p>}

      <Dialog open={open === "card"} onOpenChange={(v) => !v && setOpen(null)}>
        <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>{hasActiveCard ? "Reissue a card" : "Issue a card"} for {name}</DialogTitle>
            <DialogDescription>
              {second ? "Someone else must approve the order before it is printed." : "The card is ready to print at once (no second approver)."}
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-4">
            <IdentityCheck personId={personId} />
            <ErrorNote message={err} />
            {!guest && <PhotoChoice personId={personId} name={name} onPick={setPhotoId} />}
            <Pick label="Why" value={reason} onChange={setReason} items={hasActiveCard
              ? [["lost", "Lost: the old card stops now"], ["stolen", "Stolen: the old card stops now"], ["damaged", "Damaged: the old card works until hand-over"], ["renewal", "Renewal: the old card works until hand-over"]]
              : [["new", "First card"]]} />
            <Pick label="Card type" value={design} onChange={setDesign} items={(o?.designs ?? []).filter((d) => !guest || d === "Temporary").map((d) =>
              [d, d === "Standard" ? `Standard card, 2 years (${kind === "external" ? "contractor" : "employee"})` : d === "Temporary" ? (guest ? "Temporary card, ends with the visit" : "Temporary card, 1 to 365 days") : d])} />
            {design === "Temporary" && !guest && (
              <div className="grid gap-2">
                <Label htmlFor="cdays">Card valid for (days)</Label>
                <Input id="cdays" type="number" min={1} max={365} value={cardDays} onChange={(e) => setCardDays(Number(e.target.value))} />
              </div>
            )}
            <div className="grid gap-2">
              <Label htmlFor="inote">Notes {report || hold ? "(required: what happened)" : "(optional)"}</Label>
              <Textarea id="inote" value={issuerNote} maxLength={1000} placeholder="Seen only by staff, never by the person"
                onChange={(e) => setNoteText(e.target.value)} aria-invalid={(report || hold) && issuerNote.trim().length < 10} />
            </div>
            <div className="grid gap-2 rounded-md border p-3">
              <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="accent-destructive mt-0.5 size-4" checked={report} onChange={(e) => setReport(e.target.checked)} />
                <span><span className="font-medium">Report security</span><span className="text-muted-foreground block">Something was suspicious at the desk. Admins get a report to follow up.</span></span></label>
              <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="accent-destructive mt-0.5 size-4" checked={hold} onChange={(e) => setHold(e.target.checked)} />
                <span><span className="font-medium">Hold card until approval</span><span className="text-muted-foreground block">The card cannot be printed or handed over until an admin approves it.</span></span></label>
            </div>
            {(reason === "lost" || reason === "stolen") && (
              <Alert variant="destructive"><AlertDescription>The current card stops working at every door when you continue.</AlertDescription></Alert>
            )}
          </div>
          <DialogFooter><Button disabled={!reason || !design || (!guest && !photoId) || (design === "Temporary" && (cardDays < 1 || cardDays > 365)) || ((report || hold) && issuerNote.trim().length < 10)} onClick={() => void orderCard()}><CreditCard /> {second ? "Order card" : "Issue card"}</Button></DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={open === "access"} onOpenChange={(v) => !v && setOpen(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Give access to {name}</DialogTitle>
            <DialogDescription>
              {issuer ? "As issuer you can give public areas and parking at your site. The access ends with the person's card at the latest." : "Give a zone at a place. Which zones there are depends on the site."}
              {secondAccess ? " Someone else must approve it." : ""}
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-4">
            <ErrorNote message={err} />
            <Pick label="Place" value={place} onChange={(p) => { setPlace(p); if (!o?.zones_at[p]?.includes(zone)) setZone("") }} items={(o?.places ?? []).map((p) => [p, p])} />
            <Pick label={place ? "Zone" : "Zone, choose the place first"} value={zone} onChange={setZone} items={(o?.zones_at[place] ?? []).map((z) => [z, z])} />
            <div className="grid gap-2">
              <Label htmlFor="days">Days (1 to 365)</Label>
              <Input id="days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(Number(e.target.value))} />
            </div>
          </div>
          <DialogFooter><Button disabled={!zone || !place || days < 1 || days > 365} onClick={() => void giveAccess()}><DoorOpen /> {secondAccess ? "Ask for approval" : "Give access"}</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
