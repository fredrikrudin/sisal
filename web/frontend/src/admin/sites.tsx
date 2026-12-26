/** Several sites in one installation: the choice of site in the header, places and zones, the list of sites, and the settings
 *  that a site can have of its own. The server decides which sites an admin works with (sisal_web/sites.py). */

import { useState, type ReactNode } from "react"
import { Link } from "react-router"
import { MapPin, Plus, Server, Trash2 } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, setSiteHeader } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtTime, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { WAITS, type AttachOverview } from "./attach-server"
import { Pick } from "./issue"
import { useAll, ZoneDot, type All } from "./settings-pages"

const STORED = "sisal-site"
const ALL = "*"

/** The site chosen in the header. It is kept in this browser, and only used while the account works with that site. The choice
 *  goes to the server with every call from the next render on. */
export function useSiteChoice() {
  const { me } = useAuth()
  const [stored, setStored] = useState(() => localStorage.getItem(STORED))
  const sites = me?.account?.sites ?? []
  const site = stored && sites.length > 1 && sites.includes(stored) ? stored : null
  setSiteHeader(site)
  const choose = (s: string | null) => {
    if (s) localStorage.setItem(STORED, s)
    else localStorage.removeItem(STORED)
    setStored(s)
  }
  return { site, sites, choose }
}

/** Which site the lists show. With one site there is nothing to choose, so only its name is shown. */
export function SiteSelector({ site, sites, choose }: ReturnType<typeof useSiteChoice>) {
  if (sites.length < 2) return sites.length ? <Badge variant="outline"><MapPin /> {sites[0]}</Badge> : null
  return (
    <Select value={site ?? ALL} onValueChange={(v) => choose(v === ALL ? null : v)}>
      <SelectTrigger size="sm" className="max-w-52" aria-label="Site"><MapPin /><SelectValue /></SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>All my sites</SelectItem>
        {sites.map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

/** A dialog with a form. save() throws to show an error and keep the dialog open. */
export function FormDialog({ title, description, ok, save, onClose, children, label = "Save" }: {
  title: string; description?: string; ok: boolean; save: () => Promise<unknown>; onClose: () => void; children: ReactNode; label?: string
}) {
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit() {
    setErr(null); setBusy(true)
    try { await save(); onClose() } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto">
        <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{description}</DialogDescription></DialogHeader>
        <form id="form-dialog" className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (ok && !busy) void submit() }}>
          <ErrorNote message={err} />
          {children}
        </form>
        <DialogFooter><Button type="submit" form="form-dialog" disabled={!ok || busy}>{label}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** A text field with its label. */
export function Field({ id, label, value, onChange, max = 60, placeholder }: {
  id: string; label: string; value: string; onChange: (v: string) => void; max?: number; placeholder?: string
}) {
  return (
    <div className="grid gap-2"><Label htmlFor={id}>{label}</Label>
      <Input id={id} value={value} maxLength={max} placeholder={placeholder} autoComplete="off" onChange={(e) => onChange(e.target.value)} /></div>
  )
}

const NONE = "-"
const SHARED = "*"

/** Add a building, a room or another place below a site. */
function PlaceDialog({ data, onClose, onDone }: { data: All; onClose: () => void; onDone: () => void }) {
  const parents = data.locations.filter((l) => l.site)
  const [name, setName] = useState("")
  const [parent, setParent] = useState(parents.length === 1 ? parents[0].name : "")
  const [kind, setKind] = useState("building")
  const [zone, setZone] = useState(NONE)
  const site = parents.find((l) => l.name === parent)?.site
  return (
    <FormDialog title="Add a place" description="A place cannot be moved or renamed later, since that would change access." label="Add place" onClose={onClose}
      ok={name.trim().length >= 2 && !!parent}
      save={async () => { await api.post("/api/settings/places", { name, parent, kind, zone: zone === NONE ? null : zone }); onDone() }}>
      <Field id="pname" label="Name" value={name} onChange={setName} placeholder="Building A2" />
      <Pick label="Lies in" value={parent} onChange={(v) => { setParent(v); setZone(NONE) }} items={parents.map((l) => [l.name, l.name === l.site ? l.name : `${l.name}, ${l.site}`])} />
      <Pick label="Kind" value={kind} onChange={setKind} items={data.place_kinds.map((k) => [k, k[0].toUpperCase() + k.slice(1)])} />
      <Pick label="Zone" value={zone} onChange={setZone} items={[[NONE, "Inherits from the place above"], ...data.zones.filter((z) => !z.site || z.site === site).map((z): [string, string] => [z.name, z.name])]} />
    </FormDialog>
  )
}

/** Add a zone for one site, or a shared one. */
function ZoneDialog({ data, onClose, onDone }: { data: All; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState("")
  const [site, setSite] = useState(data.my_sites.length === 1 && !data.every_site ? data.my_sites[0] : "")
  const [card, setCard] = useState(NONE)
  const [mfa, setMfa] = useState(false)
  const [issuers, setIssuers] = useState(false)
  const letters = [...new Set(data.zones.flatMap((z) => z.card ? [z.card] : []))].sort()
  const own = !!site && site !== SHARED
  return (
    <FormDialog title="Add a zone" description="A zone says what kind of area it is. One that belongs to a site can only be used there." label="Add zone" onClose={onClose}
      ok={name.trim().length >= 2 && !!site}
      save={async () => {
        await api.post("/api/settings/zones", { name, site: own ? site : null, card: card === NONE ? null : card, mfa, issuers: issuers && own && !mfa })
        onDone()
      }}>
      <Field id="zname" label="Name" value={name} onChange={setName} placeholder="Laboratory" />
      <Pick label="Used at" value={site} onChange={setSite} items={[...(data.every_site ? [[SHARED, "Every site"] as [string, string]] : []), ...data.my_sites.map((s): [string, string] => [s, `Only ${s}`])]} />
      <Pick label="Letter on the card" value={card} onChange={setCard} items={[[NONE, "None: never printed"],
        ...letters.map((l): [string, string] => [l, `${l}, as ${data.zones.filter((z) => z.card === l && !z.site).map((z) => z.name).join(", ")}`])]} />
      <label className="flex items-center gap-3 text-sm"><Switch checked={mfa} onCheckedChange={setMfa} /> Doors need two factors</label>
      {own && !mfa && <label className="flex items-center gap-3 text-sm"><Switch checked={issuers} onCheckedChange={setIssuers} /> Issuers at {site} may give it</label>}
    </FormDialog>
  )
}

/** Places and the zones they have, and forms to add more. */
export function Places() {
  const { data, error, reload } = useAll()
  const [add, setAdd] = useState<"place" | "zone" | null>(null)
  const [err, setErr] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function remove(name: string) {
    setErr(null)
    try { await api.post("/api/settings/zones/remove", { name }); await reload() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Places and zones" description="A place says where; a zone says what kind of area. A place without its own zone inherits the one above." />
      <ErrorNote message={err} />
      <div className="grid items-start gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Section title="Places" action={<Button size="sm" onClick={() => setAdd("place")}><Plus /> Add place</Button>}>
            <Table><TableBody>
              {data.locations.map((l) => (
                <TableRow key={l.id}>
                  <TableCell><span style={{ paddingLeft: `${l.level * 1.25}rem` }} className="font-medium">{l.name}</span></TableCell>
                  <TableCell className="text-muted-foreground capitalize">{l.kind}</TableCell>
                  <TableCell className="text-right"><ZoneDot zones={data.zones} name={l.zone} /></TableCell>
                </TableRow>
              ))}
            </TableBody></Table>
            <p className="text-muted-foreground mt-3 text-xs">Places are never moved, since that would silently change access. Close the old one and create a new one.</p>
          </Section>
        </div>
        <Section title="Zones" action={<Button size="sm" onClick={() => setAdd("zone")}><Plus /> Add zone</Button>}>
          <Table><TableBody>
            {data.zones.map((z) => (
              <TableRow key={z.name}>
                <TableCell><ZoneDot zones={data.zones} name={z.name} /><div className="text-muted-foreground text-xs">{z.site ? `Only ${z.site}` : "Every site"}{z.card ? `, letter ${z.card}` : ""}</div></TableCell>
                <TableCell className="text-right">
                  {z.min_factors > 1 ? <Badge variant="secondary">MFA</Badge> : <span className="text-muted-foreground text-xs">card</span>}
                  {z.site && <Button variant="ghost" size="icon" aria-label={`Remove ${z.name}`} onClick={() => void remove(z.name)}><Trash2 /></Button>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        </Section>
      </div>
      {add === "place" && <PlaceDialog data={data} onClose={() => setAdd(null)} onDone={() => void reload()} />}
      {add === "zone" && <ZoneDialog data={data} onClose={() => setAdd(null)} onDone={() => void reload()} />}
    </>
  )
}

/** Add a site. Its name and code are printed on cards and cannot be changed here later. */
function SiteDialog({ onClose, onDone }: { onClose: () => void; onDone: () => Promise<unknown> }) {
  const [name, setName] = useState("")
  const [code, setCode] = useState("")
  return (
    <FormDialog title="Add a site" description="It starts with the default settings and the shared zones. Then add its places, and give it an admin." label="Add site" onClose={onClose}
      ok={name.trim().length >= 2 && /^[a-zA-Z]{3}$/.test(code)} save={async () => { await api.post("/api/settings/sites", { name, code }); await onDone() }}>
      <Field id="sname" label="Name" value={name} onChange={setName} placeholder="Site West" />
      <Field id="scode" label="Code, three letters" value={code} onChange={(v) => setCode(v.toUpperCase())} max={3} placeholder="WST" />
    </FormDialog>
  )
}

/** The site servers and when each last synced. */
export function Sites() {
  const { data, error, reload } = useAll()
  const { refresh } = useAuth()
  const [add, setAdd] = useState(false)
  const { data: servers } = useApi<AttachOverview>(data?.every_site ? "/api/settings/site-servers" : null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Sites" description="Each site has its own database and keeps working offline for a limited time. Site servers shows how each one is doing."
        actions={data.every_site ? <>
          <Button variant="outline" onClick={() => setAdd(true)}><Plus /> Add site</Button>
          <Button asChild><Link to="/settings/sites/attach"><Server /> Attach a server</Link></Button></> : undefined} />
      {!!servers?.open.length && <div className="mb-6"><Section title="Servers on their way in">
        <Table><TableBody>{servers.open.map((a) => (
          <TableRow key={a.id}>
            <TableCell className="font-medium">{a.site}</TableCell><TableCell className="font-mono text-xs">{a.node}</TableCell>
            <TableCell className="text-muted-foreground">Started by {a.by}</TableCell>
            <TableCell><StatusBadge status={a.state === "failed" ? "fail" : "warn"} label={WAITS[a.state]} /></TableCell>
            <TableCell className="text-right"><Button size="sm" variant="outline" asChild><Link to={`/settings/sites/attach/${a.id}`}>Open</Link></Button></TableCell>
          </TableRow>))}</TableBody></Table>
      </Section></div>}
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Site</TableHead><TableHead>Server</TableHead><TableHead>Last sync</TableHead><TableHead className="text-right">Waiting changes</TableHead><TableHead className="text-right">Status</TableHead></TableRow></TableHeader>
        <TableBody>{data.sites.map((s) => (
          <TableRow key={s.id}>
            <TableCell className="font-medium">{s.name}</TableCell><TableCell className="font-mono text-xs">{s.node ?? "None yet"}</TableCell>
            <TableCell>{s.last_sync ? fmtTime(s.last_sync) : "Never"}</TableCell><TableCell className="text-right tabular-nums">{s.pending}</TableCell>
            <TableCell className="text-right"><StatusBadge status={s.status} /></TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></Card>
      {add && <SiteDialog onClose={() => setAdd(false)} onDone={async () => { await reload(); await refresh() }} />}
    </>
  )
}

// ---------------------------------------------------------------- settings of one site
type Value = boolean | number | string[]
type Values = Record<string, Value>
type PolicyOfSite = { site: string; values: Values; defaults: Values; own: string[]; stricter_only: boolean; shared_zones: string[] }

/** The settings a site can have of its own. strict is the stricter value of a switch. Same list as SITE_POLICY in sites.py. */
const SITE_FIELDS: { key: string; label: string; strict?: boolean }[] = [
  { key: "second_approver_cards", label: "Card orders and reissues need a second person", strict: true },
  { key: "second_approver_access", label: "Access given by an issuer needs a second person", strict: true },
  { key: "second_approver_guests", label: "A guest's card and access need a second person", strict: true },
  { key: "issuer_guests", label: "Issuers may register guests", strict: false },
  { key: "host_preregister", label: "Employees may pre-register their own guests", strict: false },
  { key: "guest_scan", label: "Check guests in and out by scanning", strict: false },
  { key: "issuing_schedule", label: "Issuing schedule for days when many get their card", strict: false },
  { key: "issuer_enrolment", label: "Issuers may issue enrolment codes for users", strict: false },
  { key: "guest_max_days", label: "Longest visit, days" },
  { key: "issuer_zones", label: "Shared zones that issuers may give" },
]

/** A value in words. */
const show = (v: Value) => typeof v === "boolean" ? (v ? "on" : "off") : Array.isArray(v) ? v.join(", ") || "none" : String(v)

/** The settings of one site. Each uses the default or has a value of its own, and is saved when it is changed. */
export function SitePolicy({ site, onSaved }: { site: string; onSaved: () => Promise<unknown> }) {
  const { data, error, reload } = useApi<PolicyOfSite>(`/api/settings/site-policy?site=${encodeURIComponent(site)}`)
  const [err, setErr] = useState<string | null>(null)
  const [days, setDays] = useState<string | null>(null)       // while typing
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function set(key: string, value: Value | null) {
    setErr(null)
    try { await api.post("/api/settings/site-policy", { site, [key]: value }) } catch (e) { setErr((e as Error).message) }
    setDays(null)
    await Promise.all([reload(), onSaved()])          // a change that turns off a second approver shows up as a question
  }
  return (
    <Section title={`Settings for ${site}`} description={data.stricter_only
      ? "Every setting follows the default until you choose something else. A site can be stricter than the default, never looser."
      : "Every setting follows the default until you choose something else. You work with every site, so you can also allow more than the default."}>
      <ErrorNote message={err} />
      <Table>
        <TableHeader><TableRow><TableHead>Setting</TableHead><TableHead>At {site}</TableHead><TableHead>Default</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>{SITE_FIELDS.map((f) => {
          const v = data.values[f.key], d = data.defaults[f.key], own = data.own.includes(f.key)
          const locked = data.stricter_only && f.strict !== undefined && d === f.strict      // the default is already the strict one
          return (
            <TableRow key={f.key}>
              <TableCell className="whitespace-normal">{f.label}</TableCell>
              <TableCell>
                {typeof v === "boolean" ? <Switch aria-label={f.label} checked={v} disabled={locked} onCheckedChange={(x) => void set(f.key, x)} />
                  : typeof v === "number" ? (
                    <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (days) void set(f.key, Number(days)) }}>
                      <Input aria-label={f.label} type="number" className="w-20" min={1} max={data.stricter_only ? Number(d) : 365} value={days ?? v} onChange={(e) => setDays(e.target.value)} />
                      {days !== null && <Button size="sm" type="submit">Save</Button>}
                    </form>)
                  : <div className="grid gap-1">{data.shared_zones.map((z) => (
                      <label key={z} className="flex items-center gap-2 text-sm">
                        <input type="checkbox" className="accent-primary size-4" checked={v.includes(z)} disabled={data.stricter_only && !(d as string[]).includes(z)}
                          onChange={(e) => void set(f.key, e.target.checked ? [...v, z] : v.filter((x) => x !== z))} />{z}
                      </label>))}</div>}
              </TableCell>
              <TableCell className="text-muted-foreground whitespace-normal">{show(d)}</TableCell>
              <TableCell className="text-right">{own ? <Button variant="outline" size="sm" onClick={() => void set(f.key, null)}>Use the default</Button>
                : <span className="text-muted-foreground text-xs">Uses the default</span>}</TableCell>
            </TableRow>
          )
        })}</TableBody>
      </Table>
    </Section>
  )
}
