/** Visitor cards while central SISAL cannot be reached: hand out, approve and take back. The rules are in db/site_visitors.sql. */

import { useState, type FormEvent } from "react"
import { Check, LogOut, UserPlus } from "lucide-react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, StatusBadge } from "@/shared/bits"

type Visit = {
  visit_ref: string; card_no: string; name: string | null; host: string | null; made_by: string; made_at: string; approved_by: string | null
  valid_from: string | null; valid_to: string | null; ended_at: string | null; returned: boolean | null; sent: boolean; mine: boolean
}
type Answer = { offline: boolean; allowed: boolean; second: boolean; visits: Visit[]; free: { card_ref: string; card_no: string }[]; doors: string[] }

/** What the visitor is shown before the details are saved. Swedish first, as on the consent form in central. */
const INFORMATION = [
  "Vi sparar ditt namn, vem du besöker och vilka dörrar kortet öppnar, för att veta vem som är i byggnaden. Namnen tas bort senast 30 dagar efter besöket.",
  "We save your name, whom you visit and which doors the card opens, to know who is in the building. The names are deleted at the latest 30 days after the visit.",
]

function state(v: Visit): [badge: string, label: string] {
  if (v.ended_at) return v.returned ? ["ended", "Ended"] : ["deny", "Card missing"]
  if (!v.valid_from) return ["pending", "Waits for approval"]
  return new Date(v.valid_to!) > new Date() ? ["active", "Here"] : ["overdue", "Time is up"]
}

/** The form at the desk. */
function Register({ data, onClose, onDone }: { data: Answer; onClose: () => void; onDone: () => Promise<unknown> }) {
  const [card, setCard] = useState(data.free[0].card_ref)
  const [name, setName] = useState("")
  const [host, setHost] = useState("")
  const [informed, setInformed] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setError(null)
    try { await api.post("/api/site/visits", { card, name, host, informed }); await onDone(); onClose() } catch (err) { setError((err as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Hand out a visitor card</DialogTitle>
          <DialogDescription>The card opens common areas for 12 hours{data.second ? ", once a colleague has approved it" : ""}. Central SISAL reviews the visit afterwards.</DialogDescription></DialogHeader>
        <form id="visit-form" className="grid gap-4" onSubmit={(e) => void submit(e)}>
          <ErrorNote message={error} />
          <div className="grid gap-2"><Label htmlFor="card">Card</Label>
            <Select value={card} onValueChange={setCard}><SelectTrigger id="card" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{data.free.map((f) => <SelectItem key={f.card_ref} value={f.card_ref}>{f.card_no}</SelectItem>)}</SelectContent></Select></div>
          <div className="grid gap-2"><Label htmlFor="name">Visitor's name</Label><Input id="name" value={name} maxLength={60} autoComplete="off" autoFocus onChange={(e) => setName(e.target.value)} /></div>
          <div className="grid gap-2"><Label htmlFor="host">Visits</Label><Input id="host" value={host} maxLength={60} autoComplete="off" placeholder="The person who meets the visitor" onChange={(e) => setHost(e.target.value)} /></div>
          <div className="bg-muted grid gap-2 rounded-md p-3 text-sm">{INFORMATION.map((t, i) => <p key={t} lang={i ? "en" : "sv"}>{t}</p>)}</div>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={informed} onChange={(e) => setInformed(e.target.checked)} />
            I checked the visitor's ID, and they have read the text above and agreed.
          </label>
        </form>
        <DialogFooter><Button type="submit" form="visit-form" disabled={busy || !informed || name.trim().length < 2 || host.trim().length < 2}>{data.second ? "Send for approval" : "Hand out card"}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Every open visit, and those that ended in the last seven days. */
export function VisitorsPage() {
  const { data, error, reload } = useApi<Answer>("/api/site/visits")
  const [form, setForm] = useState(false)
  const [ending, setEnding] = useState<Visit | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const may = data.offline && data.allowed
  async function run(path: string, body?: object) {
    setProblem(null)
    try { await api.post(path, body); setEnding(null); await reload() } catch (e) { setEnding(null); setProblem((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Visitor cards" description="Let a visitor into common areas for up to 12 hours while central SISAL cannot be reached."
        actions={may && data.free.length > 0 && <Button onClick={() => setForm(true)}><UserPlus /> Hand out a card</Button>} />
      <ErrorNote message={problem ?? error} />
      {!data.offline ? (
        <Alert className="mb-4"><AlertTitle>Central SISAL can be reached</AlertTitle><AlertDescription>Register guests there. Cards that are already out go on working for the rest of their 12 hours, and can be taken back here.</AlertDescription></Alert>
      ) : !data.allowed ? (
        <Alert className="mb-4"><AlertDescription>Only an admin can hand out visitor cards at this site, or central SISAL has not prepared any.</AlertDescription></Alert>
      ) : (
        <Alert className="mb-4"><AlertDescription>
          {data.free.length ? `${data.free.length} ${data.free.length === 1 ? "card" : "cards"} ready. ` : "No card is ready. An admin adds them in central SISAL. "}
          {data.doors.length ? `They open: ${data.doors.join(", ")}.` : "No door at this site is open to every guest, so the cards open nothing."}
        </AlertDescription></Alert>
      )}
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Card</TableHead><TableHead>Visitor</TableHead><TableHead>Time</TableHead><TableHead>By</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>{data.visits.map((v) => {
          const [badge, label] = state(v)
          return (
            <TableRow key={v.visit_ref}>
              <TableCell className="font-mono text-xs">{v.card_no}</TableCell>
              <TableCell>{v.name ? <><div className="font-medium">{v.name}</div><div className="text-muted-foreground text-xs">Visits {v.host}</div></> : <span className="text-muted-foreground text-sm">Name deleted here</span>}</TableCell>
              <TableCell className="text-muted-foreground text-sm tabular-nums">{fmtTime(v.valid_from ?? v.made_at)}{v.ended_at ? <div>Ended {fmtTime(v.ended_at)}</div> : v.valid_to && <div>Until {fmtTime(v.valid_to)}</div>}</TableCell>
              <TableCell className="font-mono text-xs"><div>{v.made_by}</div>{v.approved_by && <div>{v.approved_by}</div>}</TableCell>
              <TableCell><StatusBadge status={badge} label={label} />{v.valid_from && <div className="text-muted-foreground mt-1 text-xs">{v.sent ? "Central knows" : "Not sent to central yet"}</div>}</TableCell>
              <TableCell><div className="flex justify-end gap-2">
                {!v.valid_from && !v.ended_at && may && !v.mine && <Button size="sm" onClick={() => void run(`/api/site/visits/${v.visit_ref}/approve`)}><Check /> Approve</Button>}
                {!v.ended_at && <Button size="sm" variant="outline" onClick={() => setEnding(v)}><LogOut /> {v.valid_from ? "End visit" : "Cancel"}</Button>}
              </div></TableCell>
            </TableRow>
          )
        })}</TableBody>
      </Table>{!data.visits.length && <Empty>No visitor cards are out.</Empty>}</Card>
      {form && <Register data={data} onClose={() => setForm(false)} onDone={reload} />}
      {ending && (
        <Dialog open onOpenChange={(o) => !o && setEnding(null)}>
          <DialogContent>
            <DialogHeader><DialogTitle>Do you have card {ending.card_no} back?</DialogTitle><DialogDescription>The card stops at once either way. A missing card is not handed out again.</DialogDescription></DialogHeader>
            <DialogFooter>
              <Button variant="destructive" onClick={() => void run(`/api/site/visits/${ending.visit_ref}/end`, { returned: false })}>No, it is missing</Button>
              <Button onClick={() => void run(`/api/site/visits/${ending.visit_ref}/end`, { returned: true })}>Yes, I have it</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}
