/** Driver permit: issuing them, clearing people for levels, and setting the levels. */

import { useEffect, useState } from "react"
import { Car, Plus, Save, ShieldCheck, Trash2 } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import { fmtDate, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader } from "@/shared/bits"
import { VEHICLES, VehicleSymbol } from "@/shared/vehicles"

type Level = { code: string; name: string; description?: string; vehicle?: string; clearance?: { source: string; at: string; valid_to: string | null } | null }
type Owner = { owner: string; name: string; kind: string; levels: Level[]; example: boolean }
type Options = { options: Owner[]; may_clear: boolean; issuer: boolean }

/** Who gave a clearance: 'admin:<username>' or 'api:<system>' as readable text. */
const sourceText = (s: string) => s.startsWith("api:") ? `${s.slice(4)} (system)` : s.startsWith("admin:") ? s.slice(6) : s

/** Driver permit: its own card, from the person's site or company. Issuers can only issue levels the person is cleared for. */
export function PermitActions({ personId, name, onDone }: { personId: number; name: string; onDone: (cardId?: number) => void }) {
  const [open, setOpen] = useState(false)
  const { data: o, reload } = useApi<Options>(open ? `/api/admin/people/${personId}/permit-options` : null)
  const [owner, setOwner] = useState("")
  const [pick, setPick] = useState<string[]>([])
  const [years, setYears] = useState(2)
  const [err, setErr] = useState<string | null>(null)
  const [ended, setEnded] = useState<string | null>(null)      // after a clearance was removed
  useEffect(() => { if (o?.options.length && !o.options.some((x) => x.owner === owner)) setOwner(o.options[0].owner) }, [o, owner])
  const cur = o?.options.find((x) => x.owner === owner)
  const canIssue = (l: Level) => !o?.issuer || !!l.clearance

  async function order() {
    setErr(null)
    try {
      const c = await api.post<{ id: number }>(`/api/admin/people/${personId}/permits`, { owner, levels: pick, years })
      setOpen(false); onDone(c.id)
    } catch (e) { setErr((e as Error).message) }
  }
  async function clear(code: string, cleared: boolean) {
    setErr(null)
    try {
      const { permits_ended: n } = await api.post<{ permits_ended: number }>(`/api/admin/people/${personId}/permit-clearances`, { owner, code, cleared })
      setEnded(n ? `The clearance for ${code} is removed, and the driver permit that showed it has ended. Ask for the card back.` : null)
      await reload()
    }
    catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <div><Button variant="outline" size="sm" onClick={() => { setErr(null); setEnded(null); setPick([]); setYears(2); setOpen(true) }}><Car /> Driver permit</Button></div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Driver permit for {name}</DialogTitle>
            <DialogDescription>A card of its own, next to the ID card. It shows the levels given and opens no doors.
              {o?.issuer && " You can issue the levels the person is cleared for, by an admin or the training system."}</DialogDescription>
          </DialogHeader>
          {!o ? <Loading /> : !o.options.length ? <p className="text-muted-foreground text-sm">The person's site and company have no driver permit levels set up.</p> : (
            <div className="grid gap-4">
              <ErrorNote message={err} />
              {ended && <Alert role="status"><AlertDescription>{ended}</AlertDescription></Alert>}
              <div className="grid gap-2"><Label>Given by</Label>
                <Select value={owner} onValueChange={(v) => { setOwner(v); setPick([]) }}>
                  <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>{o.options.map((x) => <SelectItem key={x.owner} value={x.owner}>{x.name} ({x.kind === "site" ? "site" : "company"})</SelectItem>)}</SelectContent>
                </Select></div>
              {cur?.example && <Alert><AlertDescription>These are example levels. Set the real ones under Settings &gt; Driver permits.</AlertDescription></Alert>}
              <div className="grid gap-1.5">
                <Label>Levels</Label>
                {cur?.levels.map((l) => (
                  <div key={l.code} className="flex items-center gap-3 rounded-md border px-3 py-2">
                    <input type="checkbox" className="size-4" aria-label={`Give ${l.code} ${l.name}`} disabled={!canIssue(l)} checked={pick.includes(l.code)}
                      onChange={(e) => setPick(e.target.checked ? [...pick, l.code] : pick.filter((x) => x !== l.code))} />
                    <span className="w-6 font-mono font-semibold">{l.code}</span>
                    <span className="w-9"><VehicleSymbol vehicle={l.vehicle} width={36} /></span>
                    <span className="flex-1 text-sm">{l.name}
                      {l.clearance ? <span className="text-muted-foreground block text-xs"><ShieldCheck className="mr-1 inline size-3" />Cleared by {sourceText(l.clearance.source)}, {fmtDate(l.clearance.at)}</span>
                        : <span className="text-muted-foreground block text-xs">Not cleared{o.issuer ? ": an admin or the training system must clear it" : ""}</span>}</span>
                    {o.may_clear && (l.clearance
                      ? <Button variant="ghost" size="sm" onClick={() => void clear(l.code, false)}>Remove clearance</Button>
                      : <Button variant="outline" size="sm" onClick={() => void clear(l.code, true)}>Clear</Button>)}
                  </div>
                ))}
              </div>
              <div className="grid max-w-40 gap-2"><Label htmlFor="pyears">Valid (years)</Label>
                <Input id="pyears" type="number" min={1} max={5} value={years} onChange={(e) => setYears(Number(e.target.value))} /></div>
              <p className="text-muted-foreground text-xs">Never longer than the ID card or the clearances. When a clearance is removed or runs out, the permit with that level ends too. At most 5 levels fit on the card.</p>
            </div>
          )}
          <DialogFooter><Button disabled={!pick.length || pick.length > 5 || years < 1 || years > 5} onClick={() => void order()}><Car /> Order driver permit</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** Settings: the levels each site and company gives. */
export function PermitLevelsPage() {
  const { data, error, reload } = useApi<Owner[]>("/api/settings/permits")
  const [owner, setOwner] = useState("")
  const [rows, setRows] = useState<Level[]>([])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const cur = data?.find((x) => x.owner === owner)
  useEffect(() => { if (data && !owner) setOwner(data.find((x) => x.levels.length)?.owner ?? data[0]?.owner ?? "") }, [data, owner])
  useEffect(() => { setRows(cur?.levels.map((l) => ({ ...l })) ?? []); setMsg(null) }, [cur])
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function save() {
    setMsg(null)
    try { await api.post(`/api/settings/permits/${encodeURIComponent(owner)}`, { levels: rows }); setMsg({ ok: true, text: "Saved." }); await reload() }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }) }
  }
  const upd = (i: number, k: keyof Level, v: string) => setRows(rows.map((r, j) => j === i ? { ...r, [k]: k === "code" ? v.toUpperCase() : v } : r))
  return (
    <>
      <PageHeader title="Driver permits" description="The levels each site and company gives, such as truck or loader classes, each with the symbol of a vehicle if you want one. Shown on the driver permit card instead of the access zones." />
      <div className="grid gap-4">
        <div className="grid max-w-md gap-2"><Label>Site or company</Label>
          <Select value={owner} onValueChange={setOwner}>
            <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>{data.map((x) => <SelectItem key={x.owner} value={x.owner}>{x.name} ({x.kind === "site" ? "site" : x.kind === "own" ? "own company" : "partner"}){x.levels.length ? `, ${x.levels.length} levels` : ""}</SelectItem>)}</SelectContent>
          </Select></div>
        {cur?.example && <Alert variant="destructive"><AlertDescription>Example levels, not real ones. Replace them and save.</AlertDescription></Alert>}
        <Card className="gap-2 p-4">
          {rows.map((r, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <Input aria-label="Code" className="w-16 font-mono" maxLength={3} value={r.code} onChange={(e) => upd(i, "code", e.target.value)} />
              <Select value={r.vehicle || "none"} onValueChange={(v) => upd(i, "vehicle", v === "none" ? "" : v)}>
                <SelectTrigger aria-label="Vehicle symbol" className="w-48"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">No symbol</SelectItem>
                  {Object.entries(VEHICLES).map(([k, v]) => <SelectItem key={k} value={k}><VehicleSymbol vehicle={k} width={27} /> {v.label}</SelectItem>)}
                </SelectContent>
              </Select>
              <Input aria-label="Name" className="min-w-48 flex-1" maxLength={40} value={r.name} placeholder="e.g. Motviktstruck" onChange={(e) => upd(i, "name", e.target.value)} />
              <Input aria-label="Description" className="min-w-48 flex-1" maxLength={200} value={r.description ?? ""} placeholder="Description (optional)" onChange={(e) => upd(i, "description", e.target.value)} />
              <Button variant="ghost" size="icon" aria-label={`Remove level ${r.code}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}><Trash2 /></Button>
            </div>
          ))}
          {!rows.length && <p className="text-muted-foreground text-sm">No levels: this site or company gives no driver permits.</p>}
          <div className="flex gap-2 pt-2">
            <Button variant="outline" size="sm" disabled={rows.length >= 12} onClick={() => setRows([...rows, { code: "", name: "" }])}><Plus /> Add level</Button>
            <Button size="sm" onClick={() => void save()}><Save /> Save</Button>
            {cur && !cur.example && cur.levels.length > 0 && <Badge variant="secondary" className="self-center">In use</Badge>}
          </div>
          {msg && <p role="status" className={msg.ok ? "text-muted-foreground text-sm" : "text-destructive text-sm"}>{msg.text}</p>}
        </Card>
        <p className="text-muted-foreground text-sm">A training system can clear people for levels through the API (POST /api/verify/v1/permit-clearance), with a key that has the driver permit scope under Cards and sign-in. Issuers can then issue those levels.</p>
      </div>
    </>
  )
}
