/** My guests: pre-register someone, and acknowledge a card that the desk has issued to a guest of yours. */

import { useState } from "react"
import { Car, Check, UserPlus, UserX, X } from "lucide-react"
import { Link } from "react-router"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtDate, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, StatusBadge } from "@/shared/bits"

type MyVisit = {
  id: number; person_id: number; guest: string; company: string | null; site: string; first_day: string; last_day: string; status: string
  plate: string | null; preregistered: boolean; host_answer: string | null; needs_answer: boolean; guest_phone: string; guest_email: string | null
  ticket: string | null; card_no: string | null; keep_days: number; delete_at: string | null
}
type MyGuests = { visits: MyVisit[]; may_preregister: boolean; sites: string[]; home_site: string; today: string; max_days: Record<string, number>; keep_choices: number[]; phone: string; email: string }

const STATUS: Record<string, string> = { expected: "Expected", missed: "Never came", waiting: "At the desk", ready: "At the desk", on_site: "On site", overdue: "Not checked out", ended: "Ended" }
const TICKET: Record<string, string> = { sent: "Ticket sent", failed: "Ticket could not be sent", not_set_up: "No ticket: e-mail is not set up" }
const days = (v: MyVisit) => v.first_day === v.last_day ? fmtDate(v.first_day) : `${fmtDate(v.first_day)} to ${fmtDate(v.last_day)}`

/** On the start page: guests with a card that wait for an answer. Shows nothing when there are none. */
export function GuestsToAnswer() {
  const { data } = useApi<MyGuests>("/api/user/guests")
  const n = data?.visits.filter((v) => v.needs_answer).length
  if (!n) return null
  return <Alert className="mb-6"><AlertDescription><span>{n === 1 ? "A guest of yours" : `${n} guests of yours`} came to the desk. <Link className="underline" to="/user/guests">See who, and acknowledge it</Link></span></AlertDescription></Alert>
}

/** How long a guest's details are kept after the visit. Longer than the default is for people who come back. */
function KeepSelect({ value, choices, onChange, label, id }: { value: number; choices: number[]; onChange: (d: number) => void; label?: string; id?: string }) {
  return (
    <Select value={String(value)} onValueChange={(d) => onChange(Number(d))}>
      <SelectTrigger id={id} size={label ? "sm" : "default"} className={label ? "" : "w-full"} aria-label={label}><SelectValue /></SelectTrigger>
      <SelectContent>{choices.map((d, i) => <SelectItem key={d} value={String(d)}>{d} days{i === 0 && " (default)"}</SelectItem>)}</SelectContent>
    </Select>
  )
}

/** The pre-registration form. again is an earlier guest. */
function PreregisterDialog({ data, again, onClose, onDone }: { data: MyGuests; again: MyVisit | null; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ name: again?.guest ?? "", company: again?.company ?? "", guest_phone: again?.guest_phone ?? "", guest_email: again?.guest_email ?? "",
    site: data.sites.includes(data.home_site) ? data.home_site : data.sites[0] ?? "", phone: data.phone, email: data.email, first_day: data.today, last_day: data.today, plate: "" })
  const [car, setCar] = useState(false)
  const [keep, setKeep] = useState(again?.keep_days ?? data.keep_choices[0])
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof f, v: string) => setF({ ...f, [k]: v })
  const ok = f.name.trim().length >= 2 && [f.phone, f.guest_phone].every((p) => p.replace(/\D/g, "").length >= 6)
    && [f.email, f.guest_email].every((e) => e.includes("@")) && f.first_day && f.last_day >= f.first_day && (!car || f.plate.trim().length >= 2)
  async function save() {
    setErr(null); setBusy(true)
    try { await api.post("/api/user/guests", { ...f, person_id: again?.person_id, plate: car ? f.plate : null, keep_days: keep }); onDone() }
    catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  const field = (k: keyof typeof f, label: string, type = "text", more: React.ComponentProps<typeof Input> = {}) => (
    <div className="grid gap-2"><Label htmlFor={`p-${k}`}>{label}</Label><Input id={`p-${k}`} type={type} value={f[k]} maxLength={100} autoComplete="off" onChange={(e) => set(k, e.target.value)} {...more} /></div>
  )
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Pre-register a guest</DialogTitle>
          <DialogDescription>The guest gets a ticket by e-mail, and a temporary card at the desk after an ID check.</DialogDescription>
        </DialogHeader>
        <form id="pre-form" className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); if (ok && !busy) void save() }}>
          <div className="empty:hidden sm:col-span-2"><ErrorNote message={err} /></div>
          {field("name", "Guest's name", "text", { readOnly: !!again })}
          {field("company", "Company (optional)")}
          {field("guest_phone", "Guest's phone", "tel", { maxLength: 30 })}
          {field("guest_email", "Guest's e-mail", "email", { maxLength: 254 })}
          {field("phone", "Your phone", "tel", { maxLength: 30 })}
          {field("email", "Your e-mail", "email", { maxLength: 254 })}
          {field("first_day", "First day", "date", { min: data.today, onChange: (e) => setF({ ...f, first_day: e.target.value, last_day: f.last_day < e.target.value ? e.target.value : f.last_day }) })}
          {field("last_day", "Last day", "date", { min: f.first_day })}
          <div className="grid gap-2 sm:col-span-2"><Label>Site</Label>
            <Select value={f.site} onValueChange={(v) => set("site", v)}>
              <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{data.sites.map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}</SelectContent>
            </Select>
            <p className="text-muted-foreground text-xs">A visit there lasts at most {data.max_days[f.site]} days.</p></div>
          <div className="grid gap-2 sm:col-span-2"><Label htmlFor="p-keep">Delete the guest's details after the visit</Label>
            <KeepSelect id="p-keep" value={keep} choices={data.keep_choices} onChange={setKeep} />
            <p className="text-muted-foreground text-xs">Choose longer for a recurring guest. It does not change how long the card works.</p></div>
          <label className="flex items-center gap-3 text-sm sm:col-span-2"><Switch checked={car} onCheckedChange={setCar} /><Car className="size-4" /> The guest comes by car and needs parking</label>
          {car && field("plate", "Number plate", "text", { maxLength: 15, placeholder: "ABC 123", className: "font-mono uppercase" })}
        </form>
        <DialogFooter><Button type="submit" form="pre-form" disabled={!ok || busy}><UserPlus /> Pre-register</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** The page. */
export function UserGuests() {
  const { data, error, reload } = useApi<MyGuests>("/api/user/guests")
  const [form, setForm] = useState<{ again: MyVisit | null } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function act(path: string, body?: unknown) {
    setErr(null)
    try { await api.post(path, body); await reload() } catch (e) { setErr((e as Error).message) }
  }
  const openFor = new Set(data.visits.filter((v) => v.status !== "ended").map((v) => v.person_id))
  return (
    <>
      <PageHeader title="My guests" description="People who visit you."
        actions={data.may_preregister && <Button onClick={() => setForm({ again: null })}><UserPlus /> Pre-register a guest</Button>} />
      <ErrorNote message={err} />
      {data.visits.filter((v) => v.needs_answer).map((v) => (
        <Card key={v.id} className="mb-4 flex-row flex-wrap items-center justify-between gap-4 p-5">
          <div>
            <p className="font-medium">{v.guest}{v.company && `, ${v.company}`} came to visit you at {v.site}</p>
            <p className="text-muted-foreground text-sm">Temporary card {v.card_no}, valid through {fmtDate(v.last_day)}{v.plate && `. Parking for ${v.plate}`}</p>
            <p className="text-muted-foreground text-sm">If you don't know this guest, the card stops at once.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => void act(`/api/user/guests/${v.id}/answer`, { known: true })}><Check /> Acknowledge</Button>
            <Button variant="outline" onClick={() => void act(`/api/user/guests/${v.id}/answer`, { known: false })}><UserX /> I don't know this guest</Button>
          </div>
        </Card>
      ))}
      <Card className="py-0">
        {data.visits.length > 0 && <Table>
          <TableHeader><TableRow><TableHead>Guest</TableHead><TableHead>Site and days</TableHead><TableHead>Parking</TableHead><TableHead>Status</TableHead><TableHead>Details kept after the visit</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>{data.visits.map((v) => (
            <TableRow key={v.id}>
              <TableCell><div className="font-medium">{v.guest}</div><div className="text-muted-foreground text-xs">{v.company}</div></TableCell>
              <TableCell><div>{v.site}</div><div className="text-muted-foreground text-xs">{days(v)}</div></TableCell>
              <TableCell className="font-mono text-sm">{v.plate}</TableCell>
              <TableCell><StatusBadge status={v.status} label={STATUS[v.status]} />
                <div className="text-muted-foreground mt-1 text-xs">{v.host_answer === "denied" ? "You don't know this guest" : v.status === "expected" && v.ticket ? TICKET[v.ticket] : ""}</div></TableCell>
              <TableCell>{v.host_answer === "denied" ? <span className="text-sm">{v.keep_days} days</span>
                : <KeepSelect value={v.keep_days} choices={data.keep_choices} label={`Keep the details of ${v.guest}`} onChange={(d) => void act(`/api/user/guests/${v.id}/keep`, { days: d })} />}
                {v.delete_at && <div className="text-muted-foreground mt-1 text-xs">Will be deleted {fmtDate(v.delete_at)}</div>}</TableCell>
              <TableCell className="text-right">
                {v.status === "expected" && <Button variant="outline" size="sm" onClick={() => void act(`/api/user/guests/${v.id}/cancel`)}><X /> Cancel visit</Button>}
                {data.may_preregister && !openFor.has(v.person_id) && v.host_answer !== "denied" && <Button variant="outline" size="sm" onClick={() => setForm({ again: v })}>Invite again</Button>}
              </TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>}
        {!data.visits.length && <Empty>No guests yet.</Empty>}
      </Card>
      {form && <PreregisterDialog data={data} again={form.again} onClose={() => setForm(null)} onDone={() => { setForm(null); void reload(); setTimeout(() => void reload(), 3000) }} />}
    </>
  )
}
