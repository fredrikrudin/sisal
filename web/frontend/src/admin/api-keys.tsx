/** The API section: an overview, every key with its access rights and sites, invitations, and the people outside who look after keys.
 *  The rules are in sisal_web/api_keys.py. */

import { useState, type ReactNode } from "react"
import { Link } from "react-router"
import { Ban, Contact, KeyRound, ListChecks, MailPlus, Pencil, Plus, RefreshCw, TriangleAlert } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { type ApiKey, Ends, NewKey, Overlap, RightBoxes, RIGHTS, Rights, Secret, where } from "@/shared/api-keys"
import { Empty, ErrorNote, Loading, PageHeader, Section, Stat, StatusBadge } from "@/shared/bits"

type Key = ApiKey & { created_by: string; holder: { id: number; name: string; company: string } | null }
type Invite = {
  id: number; kind: "key" | "passkey"; name: string; email: string; company: string; system: string; scopes: string[]; sites: string[] | null; days: number
  invited_by: string; created_at: string; expires_at: string; status: "waiting" | "used" | "withdrawn" | "expired" | "stopped"; mail: string | null
}
type Holder = {
  id: number; name: string; email: string; company: string; since: string; invited_by: string | null; last_seen: string; keys: number
  scopes: string[]; sites: string[] | null; valid_to: string | null; wanted: string[]; purpose: string | null
}
type Data = {
  keys: Key[]; invitations: Invite[]; holders: Holder[]; scopes: string[]; every_site: boolean; sites: string[]; max_days: number
  address: string; holder_page: string; registration: boolean; can_mail: boolean
}
type What = { scopes: string[]; sites: string[] | null }

const useKeys = () => useApi<Data>("/api/settings/api-keys")
const DAY = 86_400_000
const soon = (k: Key) => k.status === "active" && !!k.valid_to && new Date(k.valid_to).getTime() < Date.now() + 30 * DAY
const inDays = (n: number) => new Date(Date.now() + n * DAY).toLocaleDateString("sv-SE")

/** Runs a change and loads the page again. Returns true when it worked. */
function useChange(reload: () => Promise<unknown>) {
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function run(fn: () => Promise<unknown>) {
    setErr(null); setBusy(true)
    try { await fn(); await reload(); return true } catch (e) { setErr((e as Error).message); return false } finally { setBusy(false) }
  }
  return { err, busy, run, clear: () => setErr(null) }
}

/** What a key may do and where: the same two questions for a new key, an invitation and a change. */
function RightsForm({ data, value, onChange }: { data: Data; value: What; onChange: (v: What) => void }) {
  const { scopes, sites } = value
  return (
    <>
      <fieldset className="grid gap-2">
        <legend className="mb-2 text-sm font-medium">Access rights</legend>
        <p className="text-muted-foreground text-sm">Every key can ask if a card is active, and gets only yes or no. Tick what it needs besides.</p>
        <RightBoxes all={data.scopes} scopes={scopes} onChange={(x) => onChange({ ...value, scopes: x })} />
      </fieldset>
      <fieldset className="grid gap-2">
        <legend className="mb-2 text-sm font-medium">Works at</legend>
        {data.every_site && <label className="flex items-center gap-3 text-sm"><input type="checkbox" className="accent-primary size-4 shrink-0" checked={sites === null} onChange={(e) => onChange({ ...value, sites: e.target.checked ? null : [] })} />Every site, also new ones</label>}
        {sites !== null && data.sites.map((s) => (
          <label key={s} className="flex items-center gap-3 text-sm"><input type="checkbox" className="accent-primary size-4 shrink-0" checked={sites.includes(s)}
            onChange={(e) => onChange({ ...value, sites: data.sites.filter((x) => x === s ? e.target.checked : sites.includes(x)) })} />{s}</label>
        ))}
      </fieldset>
    </>
  )
}
const chosen = (w: What) => (w.sites === null || w.sites.length > 0)
/** Nothing is chosen from the start, so that nobody gives more than they meant to. With one site there is nothing to choose. */
const nothing = (d: Data): What => ({ scopes: [], sites: d.sites.length === 1 && !d.every_site ? d.sites : [] })

function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: ReactNode }) {
  return <div className="grid content-start gap-2"><Label htmlFor={id}>{label}</Label>{children}{hint && <p className="text-muted-foreground text-xs">{hint}</p>}</div>
}

/** Asks before something that cannot be undone. */
function Confirm({ title, text, action, busy, err, onYes, onClose }: { title: string; text: string; action: string; busy: boolean; err: string | null; onYes: () => void; onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}><DialogContent>
      <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{text}</DialogDescription></DialogHeader>
      <ErrorNote message={err} />
      <DialogFooter><Button variant="outline" onClick={onClose}>Cancel</Button><Button variant="destructive" disabled={busy} onClick={onYes}>{action}</Button></DialogFooter>
    </DialogContent></Dialog>
  )
}

// ------------------------------------------------------------------ overview
/** In short: how many keys, what needs a look, and which rights are given at which site. */
export function ApiOverview() {
  const { data, error, reload } = useKeys()
  const { err, busy, run } = useChange(reload)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const active = data.keys.filter((k) => k.status === "active"), waiting = data.invitations.filter((i) => i.status === "waiting").length
  const idle = (k: Key) => new Date(k.last_used ?? k.created_at).getTime() < Date.now() - 30 * DAY
  const asked = data.holders.filter((h) => h.wanted.length)
  const look = active.filter((k) => soon(k) || idle(k))
  const count = (scope: string, site: string | null) => active.filter((k) => k.scopes.includes(scope) && (site === null ? k.sites === null : k.sites?.includes(site))).length
  const cell = (n: number) => <TableCell className="text-right tabular-nums">{n || <span className="text-muted-foreground">–</span>}</TableCell>
  return (
    <>
      <PageHeader title="API overview" description="Other systems ask SISAL through the API. Each has a key of its own, with access rights and sites." />
      <ErrorNote message={err} />
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <Stat label="Keys in use" value={active.length} hint={`${data.keys.length - active.length} ended`} icon={<KeyRound />} />
        <Stat label="Invitations waiting" value={waiting} icon={<MailPlus />} />
        <Stat label="Key holders" value={data.holders.length} hint="People outside who look after a key" icon={<Contact />} />
      </div>
      <div className="grid gap-6">
        {!!asked.length && <Section title="Asks for access" action={<Button asChild size="sm"><Link to="/settings/api/people">Answer</Link></Button>}>
          <ul className="grid gap-2 text-sm">{asked.map((h) => <li key={h.id}><span className="font-medium">{h.name}, {h.company}</span>: {h.wanted.map((s) => RIGHTS[s]?.label ?? s).join(", ")}</li>)}</ul>
        </Section>}
        {!!look.length && <Section title="Needs a look" action={<Button asChild size="sm" variant="outline"><Link to="/settings/api/keys">All keys</Link></Button>}>
          <ul className="grid gap-2 text-sm">{look.map((k) => <li key={k.id} className="flex items-center gap-2"><TriangleAlert className="text-warning size-4 shrink-0" /><span><span className="font-medium">{k.name}</span>: {soon(k) ? `ends ${fmtDate(k.valid_to!)}` : "not used for 30 days"}</span></li>)}</ul>
        </Section>}
        <Section title="Access rights and sites" description="Every key can ask if a card is active, and gets only yes or no. This is how many can do more, and where. A key for every site is counted only in the first column.">
          <Table>
            <TableHeader><TableRow><TableHead>Access right</TableHead>{data.every_site && <TableHead className="text-right">Every site</TableHead>}{data.sites.map((s) => <TableHead key={s} className="text-right">{s}</TableHead>)}</TableRow></TableHeader>
            <TableBody>{data.scopes.map((s) => (
              <TableRow key={s}><TableCell className="whitespace-normal"><span className="font-medium">{RIGHTS[s]?.label ?? s}</span><div className="text-muted-foreground text-xs">{RIGHTS[s]?.text}</div><code className="text-muted-foreground text-xs">{RIGHTS[s]?.calls}</code></TableCell>
                {data.every_site && cell(count(s, null))}{data.sites.map((x) => <TableCell key={x} className="text-right tabular-nums">{count(s, x) || <span className="text-muted-foreground">–</span>}</TableCell>)}</TableRow>
            ))}</TableBody>
          </Table>
        </Section>
        <Section title="Registration" action={data.every_site && <Button size="sm" variant="outline" disabled={busy} onClick={() => void run(() => api.post("/api/settings/api-keys/registration", { on: !data.registration }))}>{data.registration ? "Close" : "Open"}</Button>}>
          <p className="text-sm">{data.registration ? "Open. Anyone who confirms an e-mail address can make a key, which gets only yes or no until an admin gives more access." : "Closed. Only invitations give a new person a key. Who has registered keeps theirs."}</p>
          {data.registration && !data.can_mail && <p className="text-warning mt-2 text-sm">No default mail server is set up, so nobody can confirm an address. Set one up under Settings &gt; E-mail.</p>}
        </Section>
        <Section title="Addresses">
          <dl className="grid gap-3 text-sm">
            <div><dt className="text-muted-foreground">The API, for systems on the internal network</dt><dd><code className="break-all">{data.address}</code></dd></div>
            <div><dt className="text-muted-foreground">Yes or no about a card, also from outside</dt><dd><code className="break-all">{data.holder_page.replace(/\/api-keys$/, "/api/verify/v1/active")}</code></dd></div>
            <div><dt className="text-muted-foreground">The page where people register and look after their keys</dt><dd><code className="break-all">{data.holder_page}</code></dd></div>
          </dl>
        </Section>
      </div>
    </>
  )
}

// ------------------------------------------------------------------ keys
/** Every key: add one, change what it may do, get a new one, or revoke it. */
export function ApiKeys() {
  const { data, error, reload } = useKeys()
  const [open, setOpen] = useState<{ what: "add" | "change" | "reissue" | "revoke"; k?: Key } | null>(null)
  const { err, busy, run, clear } = useChange(reload)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const show = (what: "add" | "change" | "reissue" | "revoke", k?: Key) => { clear(); setOpen({ what, k }) }
  return (
    <>
      <PageHeader title="API keys" description="Only a hash of each key is kept, so a key can never be shown again."
        actions={<><Button asChild variant="outline"><Link to="/settings/api/invitations"><MailPlus /> Invite someone</Link></Button><Button onClick={() => show("add")}><Plus /> Add key</Button></>} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>System</TableHead><TableHead>Access rights</TableHead><TableHead>Sites</TableHead><TableHead>Last day</TableHead><TableHead>Used</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>{data.keys.map((k) => (
            <TableRow key={k.id} className={k.status === "active" ? "" : "text-muted-foreground"}>
              <TableCell className="whitespace-normal"><div className="flex items-center gap-2 font-medium">{k.name}{k.status !== "active" && <StatusBadge status={k.status} />}</div>
                <div className="text-muted-foreground text-xs">{k.holder ? `${k.holder.name}, ${k.holder.company}` : `Added by ${k.created_by}`}</div></TableCell>
              <TableCell className="max-w-56 whitespace-normal"><Rights scopes={k.scopes} /></TableCell>
              <TableCell className="whitespace-normal">{where(k.sites)}</TableCell>
              <TableCell className={soon(k) ? "text-warning" : ""}><Ends k={k} /></TableCell>
              <TableCell>{k.last_used ? fmtTime(k.last_used) : "Never"}<div className="text-muted-foreground text-xs">{k.calls} calls</div></TableCell>
              <TableCell className="text-right">{k.status !== "revoked" && <div className="flex justify-end">
                {!k.own && <Button variant="ghost" size="icon" title="Change" aria-label={`Change ${k.name}`} onClick={() => show("change", k)}><Pencil /></Button>}
                {!k.holder && k.status === "active" && <Button variant="ghost" size="icon" title="Get a new key" aria-label={`New key for ${k.name}`} onClick={() => show("reissue", k)}><RefreshCw /></Button>}
                <Button variant="ghost" size="icon" title="Revoke" aria-label={`Revoke ${k.name}`} onClick={() => show("revoke", k)}><Ban /></Button>
              </div>}</TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
        {!data.keys.length && <Empty>No keys yet.</Empty>}
      </Card>
      {open?.what === "add" && <KeyDialog data={data} onClose={() => setOpen(null)} reload={reload} />}
      {open?.what === "change" && <KeyDialog data={data} k={open.k} onClose={() => setOpen(null)} reload={reload} />}
      {open?.what === "reissue" && open.k && <ReissueDialog k={open.k} onClose={() => setOpen(null)} reload={reload} />}
      {open?.what === "revoke" && open.k && <Confirm title={`Revoke ${open.k.name}?`} text="The key stops at once and cannot be turned on again. The system must get a new key." action="Revoke the key" busy={busy} err={err}
        onClose={() => setOpen(null)} onYes={() => void run(() => api.post(`/api/settings/api-keys/${open.k!.id}/revoke`)).then((ok) => ok && setOpen(null))} />}
    </>
  )
}

/** Add a key, or change one when k is given. */
function KeyDialog({ data, k, onClose, reload }: { data: Data; k?: Key; onClose: () => void; reload: () => Promise<unknown> }) {
  const [name, setName] = useState(k?.name ?? "")
  const [what, setWhat] = useState<What>(k ? { scopes: k.scopes, sites: k.sites } : nothing(data))
  const [to, setTo] = useState(k ? k.valid_to ?? "" : inDays(365))
  const [key, setKey] = useState<string | null>(null)
  const { err, busy, run } = useChange(reload)
  const body = { name, ...what, valid_to: to || null }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}><DialogContent className="max-h-[92svh] overflow-y-auto">
      <DialogHeader><DialogTitle>{key ? "Copy the key now" : k ? `Change ${k.name}` : "Add a key"}</DialogTitle>
        <DialogDescription>{key ? "It is shown only once." : k ? "Counts at the next call. The key itself stays the same." : "For a system that you look after yourself. To let somebody outside do that, invite them instead."}</DialogDescription></DialogHeader>
      <ErrorNote message={err} />
      {key ? <><NewKey value={key} /><DialogFooter><Button onClick={onClose}>Done</Button></DialogFooter></> : <>
        <div className="grid gap-5">
          <Field id="kname" label="System"><Input id="kname" value={name} maxLength={60} placeholder="Reception tablet, Site North" onChange={(e) => setName(e.target.value)} /></Field>
          <RightsForm data={data} value={what} onChange={setWhat} />
          <Field id="kto" label="Last day" hint={k?.holder ? "A key that somebody outside looks after always has one." : "Empty means that it works until it is revoked."}>
            <Input id="kto" type="date" className="w-44" value={to} min={inDays(0)} max={inDays(data.max_days)} onChange={(e) => setTo(e.target.value)} /></Field>
        </div>
        <DialogFooter><Button disabled={busy || name.trim().length < 3 || !chosen(what)} onClick={() => void run(async () => {
          if (k) await api.post(`/api/settings/api-keys/${k.id}/change`, body)
          else setKey((await api.post<{ key: string }>("/api/settings/api-keys", body)).key)
        }).then((ok) => ok && k && onClose())}>{k ? "Save" : "Create key"}</Button></DialogFooter>
      </>}
    </DialogContent></Dialog>
  )
}

/** A new key for a system without a holder. */
function ReissueDialog({ k, onClose, reload }: { k: Key; onClose: () => void; reload: () => Promise<unknown> }) {
  const [overlap, setOverlap] = useState(24)
  const [key, setKey] = useState<string | null>(null)
  const { err, busy, run } = useChange(reload)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}><DialogContent>
      <DialogHeader><DialogTitle>{key ? "Copy the key now" : `New key for ${k.name}`}</DialogTitle><DialogDescription>{key ? "It is shown only once." : "The new key has the same access rights, sites and last day."}</DialogDescription></DialogHeader>
      <ErrorNote message={err} />
      {key ? <NewKey value={key} /> : <Overlap value={overlap} onChange={setOverlap} />}
      <DialogFooter>{key ? <Button onClick={onClose}>Done</Button> : <Button disabled={busy} onClick={() => void run(async () => setKey((await api.post<{ key: string }>(`/api/settings/api-keys/${k.id}/reissue`, { overlap })).key))}>Get the new key</Button>}</DialogFooter>
    </DialogContent></Dialog>
  )
}

// ------------------------------------------------------------------ invitations
const STATUS: Record<string, string> = { waiting: "Waiting", used: "Signed up", withdrawn: "Withdrawn", expired: "Time is up", stopped: "Sender has left" }

/** After an invitation: it was mailed, or here is the link to hand over. */
function Sent({ i, onClose }: { i: Invite & { link: string | null }; onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}><DialogContent>
      <DialogHeader><DialogTitle>{i.link ? "Give the link to the person yourself" : "Invitation sent"}</DialogTitle>
        <DialogDescription>{i.link ? `${i.mail === "not_set_up" ? "E-mail is not set up" : "The e-mail could not be sent"}, so nothing was sent to ${i.email}. Whoever uses the link first ${i.kind === "key" ? "gets the key" : "gets in"}, so send it in a safe way.` : `${i.name} has a link in the mail to ${i.email}.`} It works once, until {fmtTime(i.expires_at)}.</DialogDescription></DialogHeader>
      {i.link && <Secret text={i.link} label="Copy the link" />}
      <DialogFooter><Button onClick={onClose}>Done</Button></DialogFooter>
    </DialogContent></Dialog>
  )
}

/** Invite somebody, and see what became of each invitation. */
export function ApiInvitations() {
  const { data, error, reload } = useKeys()
  const [open, setOpen] = useState(false)
  const [sent, setSent] = useState<(Invite & { link: string | null }) | null>(null)
  const { err, busy, run } = useChange(reload)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Invitations" description="Invite someone outside to sign up for an API key and look after it. You decide what the key may do, where and for how long."
        actions={<Button onClick={() => setOpen(true)}><MailPlus /> Invite someone</Button>} />
      <ErrorNote message={err} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Person</TableHead><TableHead>For</TableHead><TableHead>Sites</TableHead><TableHead>Sent</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>{data.invitations.map((i) => (
            <TableRow key={i.id}>
              <TableCell className="whitespace-normal"><span className="font-medium">{i.name}</span>, {i.company}<div className="text-muted-foreground text-xs">{i.email}</div></TableCell>
              <TableCell className="max-w-60 whitespace-normal">{i.system}<div className="mt-1"><Rights scopes={i.scopes} /></div></TableCell>
              <TableCell className="whitespace-normal">{where(i.sites)}</TableCell>
              <TableCell>{fmtTime(i.created_at)}<div className="text-muted-foreground text-xs">by {i.invited_by}</div></TableCell>
              <TableCell><StatusBadge status={i.status} label={STATUS[i.status]} />{i.status === "waiting" && <div className="text-muted-foreground mt-1 text-xs">until {fmtTime(i.expires_at)}</div>}</TableCell>
              <TableCell className="text-right">{["waiting", "expired", "stopped"].includes(i.status) && <div className="flex justify-end gap-1">
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(async () => setSent(await api.post(`/api/settings/api-keys/invitations/${i.id}/renew`)))}><RefreshCw /> Send again</Button>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => api.post(`/api/settings/api-keys/invitations/${i.id}/withdraw`))}><Ban /> Withdraw</Button>
              </div>}</TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
        {!data.invitations.length && <Empty>No invitations. They are deleted 30 days after they ended.</Empty>}
      </Card>
      {open && <InviteDialog data={data} reload={reload} onClose={() => setOpen(false)} onSent={(i) => { setOpen(false); setSent(i) }} />}
      {sent && <Sent i={sent} onClose={() => setSent(null)} />}
    </>
  )
}

function InviteDialog({ data, reload, onClose, onSent }: { data: Data; reload: () => Promise<unknown>; onClose: () => void; onSent: (i: Invite & { link: string | null }) => void }) {
  const [f, setF] = useState({ name: "", email: "", company: "", system: "" })
  const [what, setWhat] = useState<What>(nothing(data))
  const [days, setDays] = useState(365)
  const { err, busy, run } = useChange(reload)
  const field = (k: keyof typeof f, label: string, max: number, type = "text") => <Field id={`i${k}`} label={label}><Input id={`i${k}`} type={type} value={f[k]} maxLength={max} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}><DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-xl">
      <DialogHeader><DialogTitle>Invite someone to an API key</DialogTitle><DialogDescription>They get a link that works once, for 7 days. Only they see the key. You can change or revoke it at any time.</DialogDescription></DialogHeader>
      <ErrorNote message={err} />
      <div className="grid gap-5">
        <div className="grid gap-4 sm:grid-cols-2">{field("name", "Name", 100)}{field("company", "Company", 100)}{field("email", "E-mail", 254, "email")}{field("system", "System the key is for", 60)}</div>
        <RightsForm data={data} value={what} onChange={setWhat} />
        <Field id="idays" label="The key lasts, days" hint="Counted from the day they sign up."><Input id="idays" type="number" className="w-28" min={1} max={data.max_days} value={days} onChange={(e) => setDays(Number(e.target.value))} /></Field>
      </div>
      <DialogFooter><Button disabled={busy || !chosen(what) || !f.email || f.name.trim().length < 2 || f.company.trim().length < 2 || f.system.trim().length < 3}
        onClick={() => void run(async () => onSent(await api.post("/api/settings/api-keys/invitations", { ...f, ...what, days })))}>Send invitation</Button></DialogFooter>
    </DialogContent></Dialog>
  )
}

// ------------------------------------------------------------------ holders
/** The people outside who look after keys. */
export function ApiPeople() {
  const { data, error, reload } = useKeys()
  const [sent, setSent] = useState<(Invite & { link: string | null }) | null>(null)
  const [remove, setRemove] = useState<Holder | null>(null)
  const [access, setAccess] = useState<Holder | null>(null)
  const { err, busy, run, clear } = useChange(reload)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Key holders" description="People outside who registered or were invited. They have no SISAL account, and reach only their own keys. They are deleted 90 days after their last key ended." />
      <ErrorNote message={remove ? null : err} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Person</TableHead><TableHead>Keys they make may</TableHead><TableHead className="text-right">Keys</TableHead><TableHead>Signed up</TableHead><TableHead>Last sign-in</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>{data.holders.map((h) => (
            <TableRow key={h.id}>
              <TableCell className="whitespace-normal"><span className="font-medium">{h.name}</span>, {h.company}<div className="text-muted-foreground text-xs">{h.email}</div></TableCell>
              <TableCell className="max-w-64 whitespace-normal"><Rights scopes={h.scopes} />{h.valid_to && <div className="text-muted-foreground mt-1 text-xs">{where(h.sites)}, to {fmtDate(h.valid_to)}</div>}
                {!!h.wanted.length && <div className="text-warning mt-1 text-xs">Asks for: {h.wanted.map((s) => RIGHTS[s]?.label ?? s).join(", ")}</div>}</TableCell><TableCell className="text-right tabular-nums">{h.keys}</TableCell>
              <TableCell>{fmtDate(h.since)}<div className="text-muted-foreground text-xs">{h.invited_by ? `invited by ${h.invited_by}` : "registered"}</div></TableCell><TableCell>{fmtTime(h.last_seen)}</TableCell>
              <TableCell className="text-right"><div className="flex flex-wrap justify-end gap-1">
                <Button size="sm" variant={h.wanted.length ? "default" : "ghost"} aria-label={`Access of ${h.name}`} onClick={() => { clear(); setAccess(h) }}><ListChecks /> {h.wanted.length ? "Answer" : "Access"}</Button>
                <Button size="sm" variant="ghost" disabled={busy} title="When the person has lost their passkey. Call them on a number you know first." onClick={() => void run(async () => setSent(await api.post(`/api/settings/api-keys/holders/${h.id}/passkey`)))}><RefreshCw /> New passkey link</Button>
                <Button size="sm" variant="ghost" onClick={() => { clear(); setRemove(h) }}><Ban /> Remove</Button>
              </div></TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
        {!data.holders.length && <Empty>Nobody has signed up yet.</Empty>}
      </Card>
      {sent && <Sent i={sent} onClose={() => setSent(null)} />}
      {access && <AccessDialog data={data} h={access} reload={reload} onClose={() => setAccess(null)} />}
      {remove && <Confirm title={`Remove ${remove.name}?`} text="Every key they have is revoked at once, and their name, address and passkey are deleted. This cannot be undone." action="Remove and revoke" busy={busy} err={err}
        onClose={() => setRemove(null)} onYes={() => void run(() => api.post(`/api/settings/api-keys/holders/${remove.id}/remove`)).then((ok) => ok && setRemove(null))} />}
    </>
  )
}

/** Decide what the keys may do that a holder makes. Nothing that they asked for is ticked in advance: the admin decides. */
function AccessDialog({ data, h, reload, onClose }: { data: Data; h: Holder; reload: () => Promise<unknown>; onClose: () => void }) {
  const [what, setWhat] = useState<What>(h.scopes.length ? { scopes: h.scopes, sites: h.sites } : nothing(data))
  const [to, setTo] = useState(h.valid_to ?? inDays(365))
  const { err, busy, run } = useChange(reload)
  const save = (body: object) => void run(() => api.post(`/api/settings/api-keys/holders/${h.id}/access`, body)).then((ok) => ok && onClose())
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}><DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-xl">
      <DialogHeader><DialogTitle>Access of {h.name}, {h.company}</DialogTitle><DialogDescription>For every key that they make themselves. It counts at the next call, and they get a mail. A key from an invitation keeps its own access.</DialogDescription></DialogHeader>
      <ErrorNote message={err} />
      <div className="grid gap-5">
        {!!h.wanted.length && <div className="bg-muted rounded-md p-3 text-sm"><p className="font-medium">Asks for: {h.wanted.map((s) => RIGHTS[s]?.label ?? s).join(", ")}</p><p className="mt-1 break-words">{h.purpose}</p>
          <p className="text-muted-foreground mt-2 text-xs">SISAL has checked the e-mail address, but not who the person is. Call the company on a number you already know first.</p></div>}
        <RightsForm data={data} value={what} onChange={setWhat} />
        <Field id="ato" label="Last day of the access" hint="Afterwards the keys only get yes or no."><Input id="ato" type="date" className="w-44" value={to} min={inDays(0)} max={inDays(data.max_days)} onChange={(e) => setTo(e.target.value)} /></Field>
      </div>
      <DialogFooter>
        {(!!h.wanted.length || !!h.scopes.length) && <Button variant="outline" disabled={busy} onClick={() => save({ scopes: [], sites: null })}>Only yes or no</Button>}
        <Button disabled={busy || !what.scopes.length || !chosen(what) || !to} onClick={() => save({ ...what, valid_to: to })}>Give access</Button>
      </DialogFooter>
    </DialogContent></Dialog>
  )
}
