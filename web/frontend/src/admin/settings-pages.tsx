/** Settings pages that share one answer from GET /api/settings: places, doors, groups, cards, admin rights, sites and policy. */

import { useEffect, useState } from "react"
import { Check, Pencil } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { VerifyClients } from "./verify-clients"

type Zone = { name: string; color: string; min_factors: number }
type Door = { id: number; name: string; kind: string; zone: string; place: string; min_factors: number; max_offline_hours: number; status: string }
type Policy = { user_idle: number; user_max: number; admin_idle: number; admin_max: number; offline_default_hours: number; offline_high_security_hours: number; totp_allowed_for_users: boolean
  second_approver_cards: boolean; second_approver_access: boolean; issuer_enrolment: boolean
  issuer_guests: boolean; second_approver_guests: boolean; guest_max_days: number; host_preregister: boolean; guest_scan: boolean; consent_gdpr: boolean; consent_ssl: boolean; log_retention_months: number }
type All = {
  locations: { id: number; name: string; parent: number | null; level: number; kind: string; zone: string | null }[]
  zones: Zone[]
  doors: Door[]
  groups: { id: number; name: string; include: string[]; exclude: string[]; doors: number }[]
  designs: { id: number; name: string; color: string; valid_years: number }[]
  providers: { id: number; name: string; kind: string; use: string; status: string }[]
  admin_rights: { id: number; account: string; role: string; place: string; valid_to: string; given_by: string; confirmed_by: string | null }[]
  sites: { id: number; name: string; node: string; last_sync: string; pending: number; status: string }[]
  emergency_sessions: { id: number; account: string; at: string; reason: string; reviewed_by: string | null }[]
  policy: Policy
}
/** All pages here read the same answer and pick their part. */
const useAll = () => useApi<All>("/api/settings")

/** The colour and name of a zone, or "inherits" when the place has none of its own. */
function ZoneDot({ zones, name }: { zones: Zone[]; name: string | null }) {
  const z = zones.find((x) => x.name === name)
  if (!z) return <span className="text-muted-foreground text-xs">inherits</span>
  return <span className="inline-flex items-center gap-1.5"><svg className="size-2.5" viewBox="0 0 10 10"><circle cx="5" cy="5" r="5" fill={z.color} /></svg>{z.name}</span>
}

/** Places and the zones they have. View only. */
export function Places() {
  const { data, error } = useAll()
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Places and zones" description="A place says where; a zone says what kind of area. A place without its own zone inherits the one above." />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Section title="Places">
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
        <Section title="Zones">
          <Table><TableBody>
            {data.zones.map((z) => (
              <TableRow key={z.name}>
                <TableCell><ZoneDot zones={data.zones} name={z.name} /></TableCell>
                <TableCell className="text-right">{z.min_factors > 1 ? <Badge variant="secondary">MFA</Badge> : <span className="text-muted-foreground text-xs">card</span>}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        </Section>
      </div>
    </>
  )
}

/** Doors, with how many factors each needs and how long it may work offline. */
export function Doors() {
  const { data, error, reload } = useAll()
  const [edit, setEdit] = useState<Door | null>(null)
  const [factors, setFactors] = useState(1)
  const [offline, setOffline] = useState(24)
  const [err, setErr] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function save() {
    setErr(null)
    try {
      await api.post(`/api/settings/doors/${edit!.id}`, { min_factors: factors, max_offline_hours: offline })
      setEdit(null)
      await reload()
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Doors" description="How many factors each door needs, and how long it may decide on its own while offline." />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Door</TableHead><TableHead>Zone</TableHead><TableHead>Factors</TableHead><TableHead>Offline limit</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>{data.doors.map((d) => (
          <TableRow key={d.id}>
            <TableCell className="font-medium">{d.name}<div className="text-muted-foreground text-xs">{d.kind[0].toUpperCase() + d.kind.slice(1)} · {d.place}</div></TableCell>
            <TableCell><ZoneDot zones={data.zones} name={d.zone} /></TableCell>
            <TableCell>{d.min_factors === 1 ? "Card" : `${d.min_factors} factors`}</TableCell>
            <TableCell className="tabular-nums">{d.max_offline_hours} h</TableCell>
            <TableCell><StatusBadge status={d.status} /></TableCell>
            <TableCell className="text-right">
              <Button variant="ghost" size="icon" aria-label={`Edit ${d.name}`}
                onClick={() => { setErr(null); setFactors(d.min_factors); setOffline(d.max_offline_hours); setEdit(d) }}><Pencil /></Button>
            </TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></Card>
      <Dialog open={!!edit} onOpenChange={(o) => !o && setEdit(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{edit?.name}</DialogTitle><DialogDescription>High security doors always need two factors and at most one hour offline.</DialogDescription></DialogHeader>
          <ErrorNote message={err} />
          <div className="grid grid-cols-2 gap-4">
            <div className="grid gap-2"><Label htmlFor="f">Factors (1–3)</Label><Input id="f" type="number" min={1} max={3} value={factors} onChange={(e) => setFactors(Number(e.target.value))} /></div>
            <div className="grid gap-2"><Label htmlFor="o">Offline limit, hours</Label><Input id="o" type="number" min={0} max={168} value={offline} onChange={(e) => setOffline(Number(e.target.value))} /></div>
          </div>
          <DialogFooter><Button onClick={() => void save()}>Save</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** Access groups. View only. */
export function Groups() {
  const { data, error } = useAll()
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Access groups" description="Many doors in one right. Exclude always wins inside a group, and high security is only reached when a group names it." />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Group</TableHead><TableHead>Includes</TableHead><TableHead>Excludes</TableHead><TableHead className="text-right">Doors</TableHead></TableRow></TableHeader>
        <TableBody>{data.groups.map((g) => (
          <TableRow key={g.id}>
            <TableCell className="font-medium">{g.name}</TableCell>
            <TableCell><div className="flex flex-wrap gap-1">{g.include.map((x) => <Badge key={x} variant="secondary">{x}</Badge>)}</div></TableCell>
            <TableCell><div className="flex flex-wrap gap-1">{g.exclude.map((x) => <Badge key={x} variant="outline" className="text-destructive">{x}</Badge>)}</div></TableCell>
            <TableCell className="text-right tabular-nums">{g.doors}</TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></Card>
    </>
  )
}

/** Card designs and identity providers (view only), and the systems that may verify cards. */
export function CardsAndLogins() {
  const { data, error } = useAll()
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Cards and sign-in" description="Card designs, and the identity providers people can link to." />
      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Card designs">
          <div className="grid gap-3 sm:grid-cols-2">
            {data.designs.map((d) => (
              <div key={d.id} className="overflow-hidden rounded-lg border">
                <svg className="block h-2 w-full" preserveAspectRatio="none" viewBox="0 0 10 1"><rect width="10" height="1" fill={d.color} /></svg>
                <div className="p-3"><p className="font-medium">{d.name}</p><p className="text-muted-foreground text-xs">{d.valid_years ? `Valid ${d.valid_years} years` : "Valid for the visit"}</p></div>
              </div>
            ))}
          </div>
        </Section>
        <Section title="Identity providers" description="Links are made in person, through a stronger identity, from HR, or by a partner. Never by name or email.">
          <Table><TableBody>{data.providers.map((p) => (
            <TableRow key={p.id}><TableCell className="font-medium">{p.name}</TableCell><TableCell className="text-muted-foreground">{p.use}</TableCell><TableCell className="text-right"><StatusBadge status={p.status} /></TableCell></TableRow>
          ))}</TableBody></Table>
        </Section>
        <div className="lg:col-span-2"><VerifyClients /></div>
      </div>
    </>
  )
}

/** Admin rights that wait for a second person, and emergency sign-ins to review. */
export function AdminRights() {
  const { data, error, reload } = useAll()
  const [err, setErr] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function run(path: string) {
    setErr(null)
    try { await api.post(path); await reload() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Admin rights" description="Powerful roles start only when a second person confirms them. Every right ends by itself." />
      <ErrorNote message={err} />
      <div className="grid gap-6">
        <Card className="py-0"><Table>
          <TableHeader><TableRow><TableHead>Account</TableHead><TableHead>Role</TableHead><TableHead>Within</TableHead><TableHead>Ends</TableHead><TableHead>Given by</TableHead><TableHead className="text-right">Confirmed</TableHead></TableRow></TableHeader>
          <TableBody>{data.admin_rights.map((r) => (
            <TableRow key={r.id}>
              <TableCell className="font-mono text-xs">{r.account}</TableCell><TableCell className="font-medium">{r.role}</TableCell>
              <TableCell>{r.place}</TableCell><TableCell>{r.valid_to}</TableCell><TableCell className="font-mono text-xs">{r.given_by}</TableCell>
              <TableCell className="text-right">{r.confirmed_by
                ? <span className="font-mono text-xs">{r.confirmed_by}</span>
                : <Button size="sm" variant="outline" onClick={() => void run(`/api/settings/admin-rights/${r.id}/confirm`)}><Check /> Confirm</Button>}</TableCell>
            </TableRow>
          ))}</TableBody>
        </Table></Card>
        <Section title="Emergency account use" description="Every use must be reviewed by someone other than the user.">
          <Table><TableBody>{data.emergency_sessions.map((s) => (
            <TableRow key={s.id}>
              <TableCell className="text-muted-foreground">{fmtTime(s.at)}</TableCell><TableCell className="font-mono text-xs">{s.account}</TableCell>
              <TableCell className="whitespace-normal">{s.reason}</TableCell>
              <TableCell className="text-right">{s.reviewed_by
                ? <StatusBadge status="ok" label={`Reviewed by ${s.reviewed_by}`} />
                : <Button size="sm" onClick={() => void run(`/api/settings/emergency/${s.id}/review`)}>Mark reviewed</Button>}</TableCell>
            </TableRow>
          ))}</TableBody></Table>
          {!data.emergency_sessions.length && <Empty>No emergency use.</Empty>}
        </Section>
      </div>
    </>
  )
}

/** The site servers and when each last synced. View only. */
export function Sites() {
  const { data, error } = useAll()
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Sites" description="Each site has its own database and keeps working offline for a limited time. Blocks are always sent first." />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Site</TableHead><TableHead>Server</TableHead><TableHead>Last sync</TableHead><TableHead className="text-right">Waiting changes</TableHead><TableHead className="text-right">Status</TableHead></TableRow></TableHeader>
        <TableBody>{data.sites.map((s) => (
          <TableRow key={s.id}>
            <TableCell className="font-medium">{s.name}</TableCell><TableCell className="font-mono text-xs">{s.node}</TableCell>
            <TableCell>{fmtTime(s.last_sync)}</TableCell><TableCell className="text-right tabular-nums">{s.pending}</TableCell>
            <TableCell className="text-right"><StatusBadge status={s.status} /></TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></Card>
    </>
  )
}

/** The number fields of the policy. Keep min and max the same as the limits in update_policy() in repo.py. */
const fields: { key: keyof Policy; label: string; unit: string; min: number; max: number }[] = [
  { key: "user_idle", label: "Customer and user: sign out after inactivity", unit: "min", min: 5, max: 60 },
  { key: "user_max", label: "Customer and user: longest session", unit: "h", min: 1, max: 12 },
  { key: "admin_idle", label: "Admin: sign out after inactivity", unit: "min", min: 5, max: 30 },
  { key: "admin_max", label: "Admin: longest session", unit: "h", min: 1, max: 4 },
  { key: "offline_default_hours", label: "Doors: default offline limit", unit: "h", min: 1, max: 168 },
  { key: "offline_high_security_hours", label: "Doors: high security offline limit", unit: "h", min: 0, max: 24 },
]

/** Session and offline limits, and the switches for second approver and issuer enrolment codes. */
export function SecurityPolicy() {
  const { data, error, reload } = useAll()
  const [p, setP] = useState<Policy | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  useEffect(() => { if (data) setP(data.policy) }, [data])
  if (!data || !p) return error ? <ErrorNote message={error} /> : <Loading />
  async function save() {
    try {
      await api.post("/api/settings/policy", p)
      setMsg({ ok: true, text: "Saved. New limits apply from the next sign-in." })
      await reload()
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) }
  }
  return (
    <>
      <PageHeader title="Security policy" description="Limits the server enforces. Values outside the safe range are refused." />
      <div className="grid gap-6">
      <Section title="Sessions and doors">
        <div className="grid max-w-2xl gap-4">
          {msg && (msg.ok ? <p className="text-success text-sm">{msg.text}</p> : <ErrorNote message={msg.text} />)}
          {fields.map((f) => (
            <div key={f.key} className="flex items-center justify-between gap-4">
              <Label htmlFor={f.key} className="font-normal">{f.label}</Label>
              <div className="flex items-center gap-2">
                <Input id={f.key} type="number" className="w-24" min={f.min} max={f.max} value={p[f.key] as number}
                  onChange={(e) => setP({ ...p, [f.key]: Number(e.target.value) })} />
                <span className="text-muted-foreground w-8 text-sm">{f.unit}</span>
              </div>
            </div>
          ))}
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="totp" className="font-normal">Allow authenticator-app codes for customers and users</Label>
            <Switch id="totp" checked={p.totp_allowed_for_users} onCheckedChange={(v) => setP({ ...p, totp_allowed_for_users: v })} />
          </div>
          <p className="text-muted-foreground text-xs">Admins always sign in with a passkey. That cannot be turned off here.</p>
          <div><Button onClick={() => void save()}>Save policy</Button></div>
        </div>
      </Section>
      <Section title="Second approver" description="When on, another person must approve. Nobody can ever approve their own card or access, whatever is set here.">
        <div className="grid max-w-2xl gap-4">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="sac" className="font-normal">Card orders and reissues need a second person</Label>
            <Switch id="sac" checked={p.second_approver_cards} onCheckedChange={(v) => setP({ ...p, second_approver_cards: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="saa" className="font-normal">Access given by an issuer (public areas, parking) needs a second person</Label>
            <Switch id="saa" checked={p.second_approver_access} onCheckedChange={(v) => setP({ ...p, second_approver_access: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="sag" className="font-normal">A guest's card and access need a second person</Label>
            <Switch id="sag" checked={p.second_approver_guests} onCheckedChange={(v) => setP({ ...p, second_approver_guests: v })} />
          </div>
        </div>
      </Section>
      <Section title="Guests" description="A guest gets a temporary card and access that end with the visit.">
        <div className="grid max-w-2xl gap-4">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="igu" className="font-normal">Issuers may register guests at their own site</Label>
            <Switch id="igu" checked={p.issuer_guests} onCheckedChange={(v) => setP({ ...p, issuer_guests: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="hpr" className="font-normal">Employees may pre-register their own guests</Label>
            <Switch id="hpr" checked={p.host_preregister} onCheckedChange={(v) => setP({ ...p, host_preregister: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="gsc" className="font-normal">Check guests in by scanning their ticket, and out by scanning their card</Label>
            <Switch id="gsc" checked={p.guest_scan} onCheckedChange={(v) => setP({ ...p, guest_scan: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="gmd" className="font-normal">Longest visit</Label>
            <div className="flex items-center gap-2">
              <Input id="gmd" type="number" className="w-24" min={1} max={365} value={p.guest_max_days} onChange={(e) => setP({ ...p, guest_max_days: Number(e.target.value) })} />
              <span className="text-muted-foreground w-8 text-sm">days</span>
            </div>
          </div>
          <div><Button onClick={() => void save()}>Save policy</Button></div>
        </div>
      </Section>
      <Section title="Security log" description="Choose the time from your risk analysis: as long as you may need the log to investigate an incident. 6 to 12 months is common, and longer for sensitive systems. A shorter time deletes nothing extra for the first 30 days.">
        <div className="grid max-w-2xl gap-4">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="lrm" className="font-normal">Keep the security log for</Label>
            <div className="flex items-center gap-2">
              <Input id="lrm" type="number" className="w-24" min={6} max={120} value={p.log_retention_months} onChange={(e) => setP({ ...p, log_retention_months: Number(e.target.value) })} />
              <span className="text-muted-foreground text-sm">months</span>
            </div>
          </div>
          <div><Button onClick={() => void save()}>Save policy</Button></div>
        </div>
      </Section>
      <Section title="Consent before a card is handed over" description="Everyone who gets a card is asked for both. Here you choose which answers must be yes before the card can be handed over.">
        <div className="grid max-w-2xl gap-4">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="cgd" className="font-normal">Personal data (GDPR)</Label>
            <Switch id="cgd" checked={p.consent_gdpr} onCheckedChange={(v) => setP({ ...p, consent_gdpr: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="css" className="font-normal">Security vetting (säkerhetsskyddslagen)</Label>
            <Switch id="css" checked={p.consent_ssl} onCheckedChange={(v) => setP({ ...p, consent_ssl: v })} />
          </div>
          <div><Button onClick={() => void save()}>Save policy</Button></div>
        </div>
      </Section>
      <Section title="Issuers and sign-in" description="Guards and helpdesk can be allowed to check an ID document and hand out an enrolment code, so a user can register or replace their second factor. Never for admin accounts, and only at the issuer's own site.">
        <div className="grid max-w-2xl gap-4">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="ien" className="font-normal">Issuers may issue enrolment codes for users</Label>
            <Switch id="ien" checked={p.issuer_enrolment} onCheckedChange={(v) => setP({ ...p, issuer_enrolment: v })} />
          </div>
          <div><Button onClick={() => void save()}>Save policy</Button></div>
        </div>
      </Section>
      </div>
    </>
  )
}
