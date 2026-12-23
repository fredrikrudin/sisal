/** Card printing: the queue, and the dialog that takes one card from order to hand-over. */

import { useCallback, useState } from "react"
import { Check, Eye, Printer, ShieldAlert, UserCheck } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, StatusBadge } from "@/shared/bits"
import { ConsentBox, type CardConsent } from "./consent"
import { LicenceCheck } from "./licence"
import { CardPicture, PicturesToReview, type Photo } from "./photo"
import { VisitFacts, type Visit } from "./visit"
import { CardPreview, PrintJob, type CardLayout } from "@/shared/id-card"

/** A card from _card_out() in views/admin.py. The may_ values choose the buttons; the server checks again. */
export type AdminCard = {
  id: number; card_no: string; status: string; person: string; person_id: number; design: string; print_count: number
  layout: CardLayout; frozen: boolean; may_print: boolean; print_blockers: string[]; may_approve: boolean; may_hand_over: boolean
  visit: Visit | null                  // guests only
  photo: Photo | null; stored_photo: string | null      // stored_photo only next to a new picture, to compare with
  may_change_photo: boolean
  note: string | null; held: boolean; report: { id: number; status: string } | null
} & CardConsent

const statusText: Record<string, string> = {
  ordered: "Ordered", approved: "Ready to print", produced: "Printed", active: "In use", ended: "Ended",
}

/** Preview, approve, print and hand over one card. Opened from the queue or from a person. */
export function CardDialog({ cardId, onClose, onChanged }: { cardId: number | null; onClose: () => void; onChanged?: () => void }) {
  const { data, reload } = useApi<AdminCard>(cardId ? `/api/admin/cards/${cardId}` : null)
  const [err, setErr] = useState<string | null>(null)
  const [printing, setPrinting] = useState<CardLayout | null>(null)
  const [idCheck, setIdCheck] = useState("")
  const c = data && data.id === cardId ? data : null
  const licenceOk = useCallback(() => setIdCheck("driving_licence"), [])     // the guard still presses Hand over
  const finished = useCallback(() => { setPrinting(null); void reload(); onChanged?.() }, [reload, onChanged])

  async function act(fn: () => Promise<unknown>) {
    setErr(null)
    try { await fn(); await reload(); onChanged?.() } catch (e) { setErr((e as Error).message) }
  }
  async function print() {
    setErr(null)
    try {
      const r = await api.post<{ layout: CardLayout }>(`/api/admin/cards/${cardId}/print`)
      setPrinting(r.layout)        // the server has logged the print and frozen the layout
    } catch (e) { setErr((e as Error).message) }
  }

  return (
    <>
      <Dialog open={cardId !== null} onOpenChange={(o) => { if (!o) { setIdCheck(""); setErr(null); onClose() } }}>
        <DialogContent className="max-h-[94vh] overflow-y-auto sm:max-w-3xl">
          {!c ? <Loading /> : (
            <>
              <DialogHeader>
                <DialogTitle className="flex items-center gap-2">Card {c.card_no} <StatusBadge status={c.status} label={statusText[c.status]} /></DialogTitle>
                <DialogDescription>
                  {c.person} · {c.design}
                  {c.frozen ? ` · printed ${c.print_count} time${c.print_count === 1 ? "" : "s"}, the layout is locked` : " · live preview from today's data"}
                </DialogDescription>
              </DialogHeader>
              <ErrorNote message={err} />
              {(c.held || c.report || c.note) && (
                <Alert variant={c.held || c.report?.status === "open" ? "destructive" : "default"}><ShieldAlert /><AlertDescription>
                  {c.held && <strong className="block">Held: only an admin, not the one who held it, can approve this card.</strong>}
                  {c.report && <span className="block">Security report {c.report.status === "open" ? "open" : "closed"}.</span>}
                  {c.note && <span className="block whitespace-pre-wrap">Issuer's note: {c.note}</span>}
                </AlertDescription></Alert>
              )}
              {c.visit && <VisitFacts visit={c.visit} />}
              <CardPreview layout={c.layout} />
              <CardPicture card={c} onChanged={async () => { await reload(); onChanged?.() }} />
              {c.status !== "ended" && <ConsentBox key={c.id} cardId={c.id} card={c} onChanged={async () => { await reload(); onChanged?.() }} />}
              {!c.may_print && c.status !== "active" && c.status !== "ended" && (
                <Alert><ShieldAlert /><AlertDescription>Cannot print yet: {c.print_blockers.join(". ")}.</AlertDescription></Alert>
              )}
              {c.may_hand_over && (
                <div className="grid gap-2">
                  <LicenceCheck personId={c.person_id} onMatch={licenceOk} />
                  <Label>ID checked at hand-over</Label>
                  <Select value={idCheck} onValueChange={setIdCheck}>
                    <SelectTrigger className="w-full sm:max-w-xs"><SelectValue placeholder="Choose the ID document" /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="passport">Passport</SelectItem>
                      <SelectItem value="national_id">National ID card</SelectItem>
                      <SelectItem value="driving_licence">Driving licence</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              )}
              <DialogFooter className="gap-2">
                {c.may_approve && <Button variant="outline" onClick={() => void act(() => api.post(`/api/admin/cards/${c.id}/approve`, { photo_id: c.photo?.id }))}><Check /> {c.visit?.zones_waiting.length ? "Approve card and access" : c.photo?.may_review ? "Approve order and picture" : "Approve order"}</Button>}
                {c.may_print && <Button variant={c.may_hand_over ? "outline" : "default"} onClick={() => void print()}><Printer /> {c.print_count ? "Print again" : "Print card"}</Button>}
                {c.may_hand_over && (
                  <Button disabled={!idCheck || !!c.consent_missing} onClick={() => void act(() => api.post(`/api/admin/cards/${c.id}/hand-over`, { id_check: idCheck }))}>
                    <UserCheck /> Hand over and activate
                  </Button>
                )}
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
      <PrintJob layout={printing} onDone={finished} />
    </>
  )
}

/** Cards that are ordered, approved or printed, but not yet handed over. */
export function CardQueue() {
  const { data, error, reload } = useApi<AdminCard[]>("/api/admin/cards")
  const [open, setOpen] = useState<number | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Card printing" description="Cards on their way: approve the order, print at card size, then hand over after an ID check. Every print is logged." />
      <PicturesToReview onChanged={() => void reload()} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Card</TableHead><TableHead>Person</TableHead><TableHead>Design</TableHead><TableHead>Status</TableHead><TableHead>Next step</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>
            {data.map((c) => (
              <TableRow key={c.id} className="cursor-pointer" onClick={() => setOpen(c.id)}>
                <TableCell className="font-mono font-medium">{c.card_no}</TableCell>
                <TableCell>{c.person}</TableCell>
                <TableCell>{c.design}</TableCell>
                <TableCell><StatusBadge status={c.status} label={statusText[c.status]} />
                  {c.held && <Badge variant="destructive" className="ml-1.5">Held</Badge>}</TableCell>
                <TableCell className="text-muted-foreground text-sm">
                  {c.held && !c.may_approve ? "Held: an admin must approve" : c.may_approve ? (c.held ? "Release the held card" : "Approve the order") : c.may_print && !c.print_count ? "Print" : c.may_hand_over ? (c.consent_missing ? "Ask the holder for consent" : "Hand over with ID check") : c.print_blockers[0] ?? "Someone else must approve"}
                </TableCell>
                <TableCell className="text-right"><Button variant="ghost" size="sm"><Eye /> Open</Button></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {!data.length && <Empty>No cards waiting.</Empty>}
      </Card>
      <CardDialog cardId={open} onClose={() => setOpen(null)} onChanged={() => void reload()} />
    </>
  )
}
