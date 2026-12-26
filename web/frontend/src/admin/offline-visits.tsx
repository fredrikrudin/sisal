/** Visitor cards that a site hands out while it cannot reach SISAL: the review of each visit, and the blank cards at the sites. */

import { useState, type FormEvent } from "react"
import { Check, CreditCard, Flag, Plus } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"

type Visit = {
  ref: string; site: string; card_no: string; name: string; host: string; made_by: string; approved_by: string | null; from: string; to: string; ended: string | null
  returned: boolean | null; reviewed_by: string | null; reviewed_at: string | null; in_order: boolean | null; note: string | null; same_name_blocked: boolean; mine: boolean
}
type Blank = { ref: string; site: string; card_no: string; added_by: string; added_at: string; retired_at: string | null }
type Answer = { visits: Visit[]; cards: Blank[]; sites: string[] }

export function OfflineVisits() {
  const { data, error, reload } = useApi<Answer>("/api/admin/offline-visits")
  const [wrong, setWrong] = useState<Visit | null>(null)
  const [note, setNote] = useState("")
  const [adding, setAdding] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const waiting = data.visits.filter((v) => !v.reviewed_at).length
  const cards = data.cards.filter((c) => !c.retired_at)
  async function run(path: string, body?: object) {
    setProblem(null)
    try { await api.post(`/api/admin/offline-visits${path}`, body); setWrong(null); await reload() } catch (e) { setWrong(null); setProblem((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Offline visits" description="Visitor cards that a site handed out while it could not reach SISAL. SISAL could not check anything then, so look through each visit." />
      <ErrorNote message={problem ?? error} />
      {waiting > 0 && <Alert className="mb-4"><AlertDescription>{waiting === 1 ? "1 visit waits" : `${waiting} visits wait`} for a review. The details are deleted 30 days after the visit.</AlertDescription></Alert>}
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Visitor</TableHead><TableHead>Site and card</TableHead><TableHead>Time</TableHead><TableHead>Handed out by</TableHead><TableHead>Card</TableHead><TableHead>Review</TableHead></TableRow></TableHeader>
        <TableBody>{data.visits.map((v) => (
          <TableRow key={v.ref}>
            <TableCell><div className="font-medium">{v.name}</div><div className="text-muted-foreground text-xs">Visited {v.host}</div>
              {v.same_name_blocked && <div className="text-destructive text-xs">Someone with this name is blocked</div>}</TableCell>
            <TableCell><div>{v.site}</div><div className="font-mono text-xs">{v.card_no}</div></TableCell>
            <TableCell className="text-sm tabular-nums"><div>{fmtTime(v.from)}</div><div className="text-muted-foreground">to {fmtTime(v.ended ?? v.to)}</div></TableCell>
            <TableCell className="font-mono text-xs"><div>{v.made_by}</div><div>{v.approved_by ?? "Nobody approved"}</div></TableCell>
            <TableCell>{v.ended ? <StatusBadge status={v.returned ? "active" : "deny"} label={v.returned ? "Handed back" : "Missing"} /> : <StatusBadge status="pending" label="Still out" />}</TableCell>
            <TableCell className="whitespace-normal">{v.reviewed_at ? (
              <><StatusBadge status={v.in_order ? "active" : "deny"} label={v.in_order ? "In order" : "Not in order"} /><div className="text-muted-foreground mt-1 text-xs">{v.reviewed_by}{v.note && `: ${v.note}`}</div></>
            ) : v.mine ? <span className="text-muted-foreground text-sm">Someone else must review it</span> : (
              <div className="flex gap-2"><Button size="sm" onClick={() => void run(`/${v.ref}/review`, { in_order: true })}><Check /> In order</Button>
                <Button size="sm" variant="outline" onClick={() => { setNote(""); setWrong(v) }}><Flag /> Not in order</Button></div>
            )}</TableCell>
          </TableRow>
        ))}</TableBody>
      </Table>{!data.visits.length && <Empty>No site has handed out a visitor card.</Empty>}</Card>

      <div className="mt-6"><Section title="Cards at the sites" description="Blank visitor cards, locked in at each site. They open nothing until staff there hand them out, and only while the site is offline."
        action={<Button variant="outline" onClick={() => setAdding(true)}><Plus /> Add a card</Button>}>
        {cards.length ? <ul className="divide-y text-sm">{cards.map((c) => (
          <li key={c.ref} className="flex items-center gap-3 py-2"><CreditCard className="text-muted-foreground size-4" /><span className="w-28 font-mono text-xs">{c.card_no}</span><span className="flex-1">{c.site}</span>
            <span className="text-muted-foreground">Added {fmtDate(c.added_at)}</span><Button size="sm" variant="outline" onClick={() => void run(`/cards/${c.ref}/retire`)}>Retire</Button></li>
        ))}</ul> : <Empty>No cards, so no site can hand one out.</Empty>}
      </Section></div>
      {adding && <AddCard sites={data.sites} onClose={() => setAdding(false)} onDone={reload} />}
      {wrong && (
        <Dialog open onOpenChange={(o) => !o && setWrong(null)}>
          <DialogContent>
            <DialogHeader><DialogTitle>What was not in order?</DialogTitle><DialogDescription>The answer goes to the security log as a failed review. Retire the card below if it is missing.</DialogDescription></DialogHeader>
            <div className="grid gap-2"><Label htmlFor="note">Note</Label><Input id="note" autoFocus value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} /></div>
            <DialogFooter><Button disabled={note.trim().length < 5} onClick={() => void run(`/${wrong.ref}/review`, { in_order: false, note })}>Save</Button></DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}

function AddCard({ sites, onClose, onDone }: { sites: string[]; onClose: () => void; onDone: () => Promise<unknown> }) {
  const [site, setSite] = useState(sites[0])
  const [no, setNo] = useState("")
  const [error, setError] = useState<string | null>(null)
  async function submit(e: FormEvent) {
    e.preventDefault()
    try { await api.post("/api/admin/offline-visits/cards", { site, card_no: no }); await onDone(); onClose() } catch (err) { setError((err as Error).message) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Add a visitor card</DialogTitle><DialogDescription>The number that is printed on the card. The site knows about it after the next sync.</DialogDescription></DialogHeader>
        <form id="add-card" className="grid gap-4" onSubmit={(e) => void submit(e)}>
          <ErrorNote message={error} />
          <div className="grid gap-2"><Label htmlFor="site">Site</Label>
            <Select value={site} onValueChange={setSite}><SelectTrigger id="site" className="w-full"><SelectValue /></SelectTrigger><SelectContent>{sites.map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}</SelectContent></Select></div>
          <div className="grid gap-2"><Label htmlFor="no">Card number</Label><Input id="no" autoFocus value={no} maxLength={20} autoComplete="off" onChange={(e) => setNo(e.target.value)} /></div>
        </form>
        <DialogFooter><Button type="submit" form="add-card" disabled={no.trim().length < 3}>Add card</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
