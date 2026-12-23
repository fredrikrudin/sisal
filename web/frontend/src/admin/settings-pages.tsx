/** Settings pages that share one answer from GET /api/settings: doors, groups, cards and policy. Places and sites are in
 *  sites.tsx, and admin rights in admin-rights.tsx. */

import { useEffect, useState } from "react"
import { Pencil } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { SitePolicy } from "./sites"
import { VerifyClients } from "./verify-clients"

/** site is null for a zone that every site shares. card is its letter on the card. */
export type Zone = { name: string; color: string; min_factors: number; card: string | null; site?: string }
type Door = { id: number; name: string; kind: string; zone: string; place: string; min_factors: number; max_offline_hours: number; status: string }
type Policy = { user_idle: number; user_max: number; admin_idle: number; admin_max: number; offline_default_hours: number; offline_high_security_hours: number; totp_allowed_for_users: boolean
  second_approver_cards: boolean; second_approver_access: boolean; issuer_enrolment: boolean
  issuer_guests: boolean; second_approver_guests: boolean; guest_max_days: number; host_preregister: boolean; guest_scan: boolean; issuing_schedule: boolean; week_start: string; consent_gdpr: boolean; consent_ssl: boolean; log_retention_months: number; issuer_zones: string[] }
/** An admin right. sites is null for every site. may_change and may_confirm only decide which buttons are shown. */
export type Right = { id: number; account: string; person: string | null; role: "admin" | "issuer"; setup: boolean; sites: string[] | null; valid_to: string
  given_by: string; confirmed_by: string | null; status: "waiting" | "active" | "ended"; account_status: string; may_change: boolean; may_confirm: boolean }
/** A question to turn off a second approver. site is null for the default. The may_ flags only decide which buttons are shown. */
type OffRequest = { id: number; key: string; site: string | null; asked_by: string; until: string; may_confirm: boolean; may_drop: boolean }
export type All = {
  locations: { id: number; name: string; parent: number | null; level: number; kind: string; zone: string | null; site: string | null }[]
  zones: Zone[]
  doors: Door[]
  groups: { id: number; name: string; include: string[]; exclude: string[]; doors: number; site: string }[]
  designs: { id: number; name: string; color: string; valid_years: number }[]
  providers: { id: number; name: string; kind: string; use: string; status: string }[]
  admin_rights: Right[]
  place_kinds: string[]
  sites: { id: number; name: string; node: string | null; last_sync: string | null; pending: number; status: string }[]
  emergency_sessions: { id: number; account: string; at: string; reason: string; reviewed_by: string | null }[]
  policy: Policy
  off_requests: OffRequest[]
  every_site: boolean        // may this admin change what is the same everywhere?
  my_sites: string[]
}
/** All pages here read the same answer and pick their part. */
export const useAll = () => useApi<All>("/api/settings")

/** The colour and name of a zone, or "inherits" when the place has none of its own. */
export function ZoneDot({ zones, name }: { zones: Zone[]; name: string | null }) {
  const z = zones.find((x) => x.name === name)
  if (!z) return <span className="text-muted-foreground text-xs">inherits</span>
  return <span className="inline-flex items-center gap-1.5"><svg className="size-2.5" viewBox="0 0 10 10"><circle cx="5" cy="5" r="5" fill={z.color} /></svg>{z.name}</span>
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
            <TableCell className="font-medium">{g.name}<div className="text-muted-foreground text-xs">{g.site}</div></TableCell>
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

/** The number fields of the policy. Keep min and max the same as the limits in update_policy() in repo.py. */
const fields: { key: keyof Policy; label: string; unit: string; min: number; max: number }[] = [
  { key: "user_idle", label: "Customer and user: sign out after inactivity", unit: "min", min: 5, max: 60 },
  { key: "user_max", label: "Customer and user: longest session", unit: "h", min: 1, max: 12 },
  { key: "admin_idle", label: "Admin: sign out after inactivity", unit: "min", min: 5, max: 30 },
  { key: "admin_max", label: "Admin: longest session", unit: "h", min: 1, max: 4 },
  { key: "offline_default_hours", label: "Doors: default offline limit", unit: "h", min: 1, max: 168 },
  { key: "offline_high_security_hours", label: "Doors: high security offline limit", unit: "h", min: 0, max: 24 },
]

/** The policy: the default for every site, or what one site has of its own. */
export function SecurityPolicy() {
  const { data, error, reload } = useAll()
  const [choice, setChoice] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const site = choice ?? (data.every_site ? "" : data.my_sites[0])
  return (
    <>
      <PageHeader title="Security policy" description={site ? "A site follows the default, and can have some settings of its own." : "Limits the server enforces. Values outside the safe range are refused."} />
      <div className="mb-6 flex max-w-sm items-center gap-3">
        <Label htmlFor="psite" className="shrink-0">Applies to</Label>
        <Select value={site || "default"} onValueChange={(v) => setChoice(v === "default" ? "" : v)}>
          <SelectTrigger id="psite" className="w-full"><SelectValue /></SelectTrigger>
          <SelectContent>
            {data.every_site && <SelectItem value="default">Default, every site</SelectItem>}
            {data.my_sites.map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      <OffRequests items={data.off_requests} reload={reload} />
      {site ? <SitePolicy key={site} site={site} onSaved={reload} /> : <DefaultPolicy data={data} reload={reload} />}
    </>
  )
}

/** What a second approver is for, in the questions to turn it off. */
const SECOND: Record<string, string> = { second_approver_cards: "card orders", second_approver_access: "access given by an issuer", second_approver_guests: "guests" }

/** Questions to turn off a second approver. Another admin confirms; until then nothing changes. */
function OffRequests({ items, reload }: { items: OffRequest[]; reload: () => Promise<unknown> }) {
  const [err, setErr] = useState<string | null>(null)
  if (!items.length) return null
  async function answer(id: number, ok: boolean) {
    setErr(null)
    try { await api.post(`/api/settings/off-requests/${id}`, { ok }) } catch (e) { setErr((e as Error).message) }
    await reload()
  }
  return (
    <div className="mb-6"><Section title="Waiting for a second admin" description="The second approver stays on until another admin confirms. The one who asked cannot confirm.">
      <ErrorNote message={err} />
      <ul className="grid gap-3">{items.map((q) => (
        <li key={q.id} className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm">{q.asked_by} wants to turn off the second approver for {SECOND[q.key]}, {q.site ? `at ${q.site}` : "in the default for every site"}.
            <span className="text-muted-foreground"> Can be confirmed until {fmtTime(q.until)}.</span></p>
          <div className="flex gap-2">
            {q.may_drop && <Button size="sm" variant="outline" onClick={() => void answer(q.id, false)}>{q.may_confirm ? "Keep it on" : "Take back"}</Button>}
            {q.may_confirm && <Button size="sm" onClick={() => void answer(q.id, true)}>Turn it off</Button>}
          </div>
        </li>))}</ul>
    </Section></div>
  )
}

/** Session and offline limits, and the switches for second approver, guests, issuers and consent. */
function DefaultPolicy({ data, reload }: { data: All; reload: () => Promise<unknown> }) {
  const [p, setP] = useState<Policy | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  useEffect(() => setP(data.policy), [data])
  if (!p) return <Loading />
  async function save() {
    try {
      const saved = await api.post<Policy>("/api/settings/policy", p)
      const waits = Object.keys(SECOND).some((k) => saved[k as keyof Policy] && !p![k as keyof Policy])
      setMsg({ ok: true, text: "Saved. New limits apply from the next sign-in." + (waits ? " The second approver stays on until another admin confirms, see the top of the page." : "") })
      await reload()
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) }
  }
  return (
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
      <Section title="Second approver" description="When on, another person must approve. Nobody can ever approve their own card or access, whatever is set here. Turning one off takes two admins; turning it on counts at once.">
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
          <div><Button onClick={() => void save()}>Save policy</Button></div>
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
      <Section title="Issuing schedule" description="A timetable for days when many people get their card. An admin sets the hours, and the desk places people in the times. Cards can always be issued without a time.">
        <div className="grid max-w-2xl gap-4">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="isc" className="font-normal">Use the issuing schedule</Label>
            <Switch id="isc" checked={p.issuing_schedule} onCheckedChange={(v) => setP({ ...p, issuing_schedule: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="wst" className="font-normal">The week starts on</Label>
            <Select value={p.week_start} onValueChange={(v) => setP({ ...p, week_start: v })}>
              <SelectTrigger id="wst" className="w-36"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="monday">Monday</SelectItem><SelectItem value="saturday">Saturday</SelectItem><SelectItem value="sunday">Sunday</SelectItem></SelectContent>
            </Select>
          </div>
          <p className="text-muted-foreground text-xs">Week 1 is the first week with at least four days in the new year. From Monday, these are the Swedish week numbers. The same for every site.</p>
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
      <Section title="Consent before a card is handed over" description="Everyone who gets a card is always shown both. On: it must be ticked before the card is handed over. Off: it is shown, but optional. The answer is saved as it was given.">
        <div className="grid max-w-2xl gap-4">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="cgd" className="block font-normal">Personal data (GDPR) must be ticked<span className="text-muted-foreground mt-1 block text-sm">Optional anyway for people whose organisation has accepted its agreement, see Organisation agreements.</span></Label>
            <Switch id="cgd" checked={p.consent_gdpr} onCheckedChange={(v) => setP({ ...p, consent_gdpr: v })} />
          </div>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="css" className="font-normal">Security vetting (säkerhetsskyddslagen) must be ticked</Label>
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
          <fieldset className="grid gap-2">
            <legend className="mb-2 text-sm">Shared zones that issuers may give at their own site</legend>
            <div className="flex flex-wrap gap-4">
              {data.zones.filter((z) => !z.site && z.min_factors < 2).map((z) => (
                <label key={z.name} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" className="accent-primary size-4" checked={p.issuer_zones.includes(z.name)}
                    onChange={(e) => setP({ ...p, issuer_zones: e.target.checked ? [...p.issuer_zones, z.name] : p.issuer_zones.filter((x) => x !== z.name) })} />{z.name}
                </label>
              ))}
            </div>
          </fieldset>
          <div><Button onClick={() => void save()}>Save policy</Button></div>
        </div>
      </Section>
      </div>
  )
}
