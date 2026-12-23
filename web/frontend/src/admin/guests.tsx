/** Guests: register a visit with a temporary card and access, see who is here, and check out. */

import { useEffect, useState } from "react"
import { CreditCard, LogOut, UserCheck, UserPlus, X } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtDate, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader } from "@/shared/bits"
import { CardDialog } from "./cards"
import { HostAnswer, PhoneLink, Plate, visitDays, VisitFacts, VisitStatus, type Visit } from "./visit"

type GuestList = {
  open: Visit[]; ended: Visit[]; may_register: boolean; today: string
  sites: { name: string; max_days: number; second_approver: boolean; zones: string[] }[]      // where this admin may register, and the rules there
}
type Found = { id: number; name: string; kind: string; blocked: boolean; org: string | null }

/** A day some days after another, as YYYY-MM-DD. */
function addDays(day: string, n: number) {
  const d = new Date(day + "T00:00:00Z")
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

/** The person being visited: type a name, and pick from SISAL when they are there. A name that is not found is kept
 *  as typed, because an issuer cannot find people at other sites. */
function HostPicker({ name, picked, onName, onPick }: { name: string; picked: boolean; onName: (v: string) => void; onPick: (p: Found | null) => void }) {
  const [q, setQ] = useState("")
  useEffect(() => { const t = setTimeout(() => setQ(name.trim()), 250); return () => clearTimeout(t) }, [name])
  // digits would be read as a personnummer or a directory ID, which is not what this field is for
  const search = !picked && q.length >= 2 && !/\d/.test(q)
  const { data } = useApi<Found[]>(search ? "/api/admin/people/search" : null, { q })
  const hits = search ? (data ?? []).filter((p) => p.kind !== "guest" && !p.blocked).slice(0, 5) : []
  return (
    <div className="grid gap-2">
      <Label htmlFor="ghost">Visiting</Label>
      <div className="flex gap-2">
        <Input id="ghost" value={name} readOnly={picked} maxLength={100} placeholder="Name of the person they visit" autoComplete="off" onChange={(e) => onName(e.target.value)} />
        {picked && <Button type="button" variant="outline" size="icon" aria-label="Choose someone else" onClick={() => onPick(null)}><X /></Button>}
      </div>
      {hits.length > 0 && (
        <div className="flex flex-wrap gap-2" aria-label="Found in SISAL">
          {hits.map((p) => <Button key={p.id} type="button" variant="secondary" size="sm" onClick={() => onPick(p)}>{p.name}{p.org ? `, ${p.org}` : ""}</Button>)}
        </div>
      )}
    </div>
  )
}

/** The registration form. again is an earlier visit when the guest has been here before. */
function RegisterDialog({ list, again, onClose, onDone }: { list: GuestList; again: Visit | null; onClose: () => void; onDone: (v: Visit) => void }) {
  const [name, setName] = useState(again?.guest ?? "")
  const [company, setCompany] = useState(again?.company ?? "")
  const [site, setSite] = useState((list.sites.find((s) => s.name === again?.site) ?? list.sites[0])?.name ?? "")
  const rules = list.sites.find((s) => s.name === site)
  const [host, setHost] = useState("")
  const [hostId, setHostId] = useState<number | null>(null)
  const [phone, setPhone] = useState("")
  const [hostEmail, setHostEmail] = useState("")
  const [gPhone, setGPhone] = useState(again?.guest_phone ?? "")
  const [gEmail, setGEmail] = useState(again?.guest_email ?? "")
  const [plate, setPlate] = useState("")
  const [lastDay, setLastDay] = useState(list.today)
  const [zones, setZones] = useState<string[]>(rules?.zones.includes("Common areas") ? ["Common areas"] : [])
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const parking = zones.includes("Parking")
  const digits = (t: string) => t.replace(/\D/g, "").length >= 6
  const ok = name.trim().length >= 2 && digits(gPhone) && (!parking || plate.trim().length >= 2) && host.trim().length >= 2 && digits(phone) && site && lastDay

  /** Another site may have other zones and a shorter longest visit. */
  function chooseSite(name: string) {
    const next = list.sites.find((s) => s.name === name)
    setSite(name)
    setZones(zones.filter((z) => next?.zones.includes(z)))
    if (next && lastDay > addDays(list.today, next.max_days - 1)) setLastDay(addDays(list.today, next.max_days - 1))
  }
  async function register() {
    setErr(null); setBusy(true)
    try {
      onDone(await api.post<Visit>("/api/admin/guests", { name, person_id: again?.person_id, company, site, host_name: host, host_person_id: hostId,
        host_phone: phone, host_email: hostEmail || null, guest_phone: gPhone, guest_email: gEmail || null, last_day: lastDay, zones, plate: parking ? plate : null }))
    } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{again ? `Register ${again.guest} again` : "Register a guest"}</DialogTitle>
          <DialogDescription>
            The guest gets a temporary card. The card and the access stop when the visit ends.
            {rules?.second_approver ? " Someone else must approve before the card is printed." : ""}
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" id="guest-form" onSubmit={(e) => { e.preventDefault(); if (ok && !busy) void register() }}>
          <ErrorNote message={err} />
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2"><Label htmlFor="gname">Guest's name</Label><Input id="gname" value={name} readOnly={!!again} maxLength={100} autoComplete="off" onChange={(e) => setName(e.target.value)} /></div>
            <div className="grid gap-2"><Label htmlFor="gcomp">Company (optional)</Label><Input id="gcomp" value={company} maxLength={100} autoComplete="off" onChange={(e) => setCompany(e.target.value)} /></div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2"><Label htmlFor="ggp">Guest's phone</Label><Input id="ggp" type="tel" value={gPhone} maxLength={30} autoComplete="off" onChange={(e) => setGPhone(e.target.value)} /></div>
            <div className="grid gap-2"><Label htmlFor="gge">Guest's e-mail, for the ticket</Label><Input id="gge" type="email" value={gEmail} maxLength={254} placeholder="Optional" autoComplete="off" onChange={(e) => setGEmail(e.target.value)} /></div>
          </div>
          <div className="grid items-start gap-4 sm:grid-cols-2">
            <HostPicker name={host} picked={hostId !== null} onName={setHost} onPick={(p) => { setHostId(p?.id ?? null); setHost(p?.name ?? "") }} />
            <div className="grid gap-2"><Label htmlFor="gphone">Phone to the person they visit</Label><Input id="gphone" type="tel" value={phone} maxLength={30} placeholder="+46 70 123 45 67" autoComplete="off" onChange={(e) => setPhone(e.target.value)} /></div>
          </div>
          <div className="grid gap-2"><Label htmlFor="ghe">E-mail to the person they visit, for the notice that the card is issued</Label><Input id="ghe" type="email" value={hostEmail} maxLength={254} placeholder="Optional" autoComplete="off" onChange={(e) => setHostEmail(e.target.value)} /></div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label>Site</Label>
              <Select value={site} onValueChange={chooseSite}>
                <SelectTrigger className="w-full"><SelectValue placeholder="Choose" /></SelectTrigger>
                <SelectContent>{list.sites.map((s) => <SelectItem key={s.name} value={s.name}>{s.name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="grid gap-2"><Label htmlFor="gday">Last day of the visit</Label>
              <Input id="gday" type="date" value={lastDay} min={list.today} max={addDays(list.today, (rules?.max_days ?? 1) - 1)} onChange={(e) => setLastDay(e.target.value)} /></div>
          </div>
          <fieldset className="grid gap-2 rounded-md border p-3">
            <legend className="px-1 text-sm font-medium">Access at {site || "the site"}</legend>
            {rules?.zones.map((z) => (
              <label key={z} className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="accent-primary size-4" checked={zones.includes(z)}
                  onChange={(e) => setZones(e.target.checked ? [...zones, z] : zones.filter((x) => x !== z))} />{z}
              </label>
            ))}
            {parking && <div className="grid gap-2 pt-1"><Label htmlFor="gpl">Number plate, printed on the card with a car</Label><Input id="gpl" className="max-w-48 font-mono uppercase" value={plate} maxLength={15} placeholder="ABC 123" autoComplete="off" onChange={(e) => setPlate(e.target.value)} /></div>}
          </fieldset>
        </form>
        <DialogFooter><Button type="submit" form="guest-form" disabled={!ok || busy}><UserPlus /> Register guest</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** A pre-registered guest is at the desk. */
export function ArrivedDialog({ visit: v, onClose, onDone }: { visit: Visit; onClose: () => void; onDone: (v: Visit) => void }) {
  const [plate, setPlate] = useState(v.vehicle?.plate ?? "")
  const [err, setErr] = useState<string | null>(null)
  async function arrived() {
    setErr(null)
    try { onDone(await api.post<Visit>(`/api/admin/guests/${v.id}/arrived`, { plate: v.vehicle ? plate : null })) } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{v.guest} is here</DialogTitle>
          <DialogDescription>The card is ordered and the access is given. You check the ID document when you hand over the card.</DialogDescription>
        </DialogHeader>
        <ErrorNote message={err} />
        <VisitFacts visit={v} />
        {v.vehicle && <div className="grid gap-2"><Label htmlFor="apl">Number plate, change it if they came in another car</Label><Input id="apl" className="max-w-48 font-mono uppercase" value={plate} maxLength={15} onChange={(e) => setPlate(e.target.value)} /></div>}
        <DialogFooter><Button disabled={!!v.vehicle && plate.trim().length < 2} onClick={() => void arrived()}><UserCheck /> Issue card</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Ends a visit. Asks for the card when the guest has one. */
export function CheckOutDialog({ visit: v, onClose, onDone }: { visit: Visit; onClose: () => void; onDone: () => void }) {
  const [err, setErr] = useState<string | null>(null)
  const hasCard = !!v.card?.with_guest               // also a card that expired
  async function end(card_returned: boolean) {
    setErr(null)
    try { await api.post(`/api/admin/guests/${v.id}/check-out`, { card_returned }); onDone() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{v.arrived_at ? "Check out" : "Remove"} {v.guest}{v.arrived_at ? "" : "?"}</DialogTitle>
          <DialogDescription>
            {hasCard ? `Take back card ${v.card?.card_no}. The card and the access stop now, also if the card is missing.` : v.arrived_at ? "The guest has no card in use. The visit and the access end now." : "The guest has not come. The registration is removed from the list."}
          </DialogDescription>
        </DialogHeader>
        <ErrorNote message={err} />
        <DialogFooter className="gap-2">
          {hasCard && <Button variant="outline" onClick={() => void end(false)}>Card not returned</Button>}
          <Button onClick={() => void end(true)}><LogOut /> {hasCard ? "Card returned, check out" : v.arrived_at ? "Check out" : "Remove"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** The Guests page. */
export function Guests() {
  const { data, error, reload } = useApi<GuestList>("/api/admin/guests")
  const [form, setForm] = useState<{ again: Visit | null } | null>(null)
  const [out, setOut] = useState<Visit | null>(null)
  const [card, setCard] = useState<number | null>(null)
  const [here, setHere] = useState<Visit | null>(null)
  const [q, setQ] = useState("")
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const plain = (t: string) => t.toLowerCase().replace(/[\s-]/g, "")
  const open = data.open.filter((v) => [v.guest, v.company ?? "", v.host.name, v.code, v.vehicle?.plate ?? ""].some((t) => plain(t).includes(plain(q))))
  const overdue = data.open.filter((v) => v.status === "overdue").length
  return (
    <>
      <PageHeader title="Guests" description="Who is visiting, who they visit and how to reach that person."
        actions={data.may_register && <Button onClick={() => setForm({ again: null })}><UserPlus /> Register guest</Button>} />
      {!data.may_register && <Alert className="mb-4"><AlertDescription>Only an admin can register guests here. You can still hand over cards and check guests out.</AlertDescription></Alert>}
      {overdue > 0 && <Alert variant="destructive" className="mb-4"><AlertDescription>{overdue === 1 ? "1 guest has" : `${overdue} guests have`} not been checked out. Their cards no longer work.</AlertDescription></Alert>}
      <Input className="mb-4 max-w-sm" type="search" aria-label="Find a guest" placeholder="Name, host, ticket or number plate" value={q} onChange={(e) => setQ(e.target.value)} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Guest</TableHead><TableHead>Visiting</TableHead><TableHead>Site and days</TableHead><TableHead>Access</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>
            {open.map((v) => (
              <TableRow key={v.id}>
                <TableCell><div className="font-medium">{v.guest}</div><div className="text-muted-foreground text-xs">{v.company}</div></TableCell>
                <TableCell><div>{v.host.name}</div><div className="text-xs"><PhoneLink phone={v.host.phone} /></div><div className="text-xs"><HostAnswer visit={v} /></div></TableCell>
                <TableCell><div>{v.site}</div><div className="text-muted-foreground text-xs">{visitDays(v)}</div></TableCell>
                <TableCell className="text-sm">{v.zones.join(", ")}{v.zones_waiting.length > 0 && <div className="text-muted-foreground text-xs">Asked for: {v.zones_waiting.join(", ")}</div>}{v.vehicle && <div className="mt-1"><Plate plate={v.vehicle.plate} /></div>}</TableCell>
                <TableCell><VisitStatus status={v.status} /></TableCell>
                <TableCell><div className="flex justify-end gap-2">
                  {v.card && <Button variant={v.status === "ready" ? "default" : "outline"} size="sm" onClick={() => setCard(v.card!.id)}><CreditCard /> Card</Button>}
                  {v.status === "expected" && data.may_register && v.first_day <= data.today && <Button size="sm" onClick={() => setHere(v)}><UserCheck /> Arrived</Button>}
                  <Button variant="outline" size="sm" onClick={() => setOut(v)}><LogOut /> {v.arrived_at ? "Check out" : "Remove"}</Button>
                </div></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {!open.length && <Empty>{q ? "No guest matches." : "No guests right now."}</Empty>}
      </Card>
      {data.ended.length > 0 && (
        <>
          <h2 className="mt-8 mb-3 text-lg font-semibold">Earlier visits</h2>
          <Card className="py-0">
            <Table>
              <TableHeader><TableRow><TableHead>Guest</TableHead><TableHead>Visited</TableHead><TableHead>Site</TableHead><TableHead>Left</TableHead><TableHead>Card</TableHead><TableHead /></TableRow></TableHeader>
              <TableBody>
                {data.ended.map((v) => (
                  <TableRow key={v.id}>
                    <TableCell><div className="font-medium">{v.guest}</div><div className="text-muted-foreground text-xs">{v.company}</div></TableCell>
                    <TableCell>{v.host.name}</TableCell><TableCell>{v.site}</TableCell><TableCell>{fmtDate(v.ended_at!)}</TableCell>
                    <TableCell>{!v.arrived_at ? "Never came" : v.card_returned === null ? "Never handed over" : v.card_returned ? "Returned" : <span className="text-destructive">Not returned</span>}</TableCell>
                    <TableCell className="text-right">{data.may_register && !data.open.some((x) => x.person_id === v.person_id) && <Button variant="outline" size="sm" onClick={() => setForm({ again: v })}>Register again</Button>}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        </>
      )}
      {form && <RegisterDialog list={data} again={form.again} onClose={() => setForm(null)} onDone={(v) => { setForm(null); void reload(); setCard(v.card?.id ?? null) }} />}
      {here && <ArrivedDialog visit={here} onClose={() => setHere(null)} onDone={(v) => { setHere(null); void reload(); setCard(v.card?.id ?? null) }} />}
      {out && <CheckOutDialog visit={out} onClose={() => setOut(null)} onDone={() => { setOut(null); void reload() }} />}
      <CardDialog cardId={card} onClose={() => setCard(null)} onChanged={() => void reload()} />
    </>
  )
}
