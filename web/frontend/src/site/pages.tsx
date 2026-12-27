/** The overview, the logs, and who may sign in at this site. */

import { useEffect, useState } from "react"
import { Ban, CreditCard, KeyRound, Link2, RefreshCw, WifiOff } from "lucide-react"
import { Link } from "react-router"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, Stat, StatusBadge } from "@/shared/bits"
import { doorAnswer, doorName, hours } from "./words"

/** The answer from GET /api/site/status. connection is site_connection() in db/site_offline_local.sql. */
type Status = {
  site: string | null; cards: number; doors: number; stops: number; sync_waiting: boolean
  logs: { doors: number | null; staff: number | null } | null         // the first damaged entry of each. Admins only
  connection: {
    state: "online" | "late" | "offline" | "down" | "never"
    last_ok: string | null; last_try: string | null; failures: number; next_try: string | null; last_error: string | null
    package_made_at: string | null; clock_ok: boolean
    limits: { hours: number; doors: number; stops_at: string | null; stopped: boolean }[]
  }
}

const STATE: Record<Status["connection"]["state"], [label: string, badge: string, text: string]> = {
  online: ["Connected", "online", "Changes in central SISAL reach this site as usual."],
  late: ["Late", "late", "Central SISAL has not answered for a few minutes. The site keeps trying."],
  offline: ["Offline", "offline", "Central SISAL cannot be reached. The doors go on with what the site already knows, until the times below."],
  down: ["Offline for a long time", "offline", "Central SISAL has not been reached for more than 4 hours. Doors stop at the times below."],
  never: ["Never connected", "offline", "This site has not been in contact with central SISAL yet."],
}

/** Is the site connected, and what happens if it is not? */
export function Overview({ admin }: { admin: boolean }) {
  const { data: s, error, reload } = useApi<Status>("/api/site/status")
  const [problem, setProblem] = useState<string | null>(null)
  const [asked, setAsked] = useState(0)                  // looks left after "Sync now", so that the page does not ask for ever
  useEffect(() => {
    if (!asked) return
    const t = setTimeout(() => { setAsked((n) => n - 1); void reload() }, 2000)
    return () => clearTimeout(t)
  }, [asked, reload])
  if (!s) return error ? <ErrorNote message={error} /> : <Loading />
  const c = s.connection, [label, badge, text] = STATE[c.state]
  const damaged = s.logs && (s.logs.doors ?? s.logs.staff) !== null
  async function sync() {
    setProblem(null)
    try { await api.post("/api/site/sync"); setAsked(8); await reload() } catch (e) { setProblem((e as Error).message) }
  }
  return (
    <>
      <PageHeader title={s.site ?? "This site"} description="This page comes from the site's own server, and works without central SISAL."
        actions={<><Button variant="outline" onClick={() => void reload()}><RefreshCw /> Refresh</Button>
          <Button onClick={() => void sync()} disabled={asked > 0}>{asked > 0 ? (s.sync_waiting ? "Waiting for the site program…" : "Trying…") : "Sync now"}</Button></>} />
      <ErrorNote message={problem ?? error} />
      {!c.clock_ok && (
        <Alert variant="destructive" className="mb-4"><AlertTitle>The clock of this server is wrong</AlertTitle>
          <AlertDescription>It shows an earlier time than before, so every door stays shut. Set the clock right, and then sync.</AlertDescription></Alert>
      )}
      {damaged && (
        <Alert variant="destructive" className="mb-4"><AlertTitle>A log has been changed</AlertTitle>
          <AlertDescription>{s.logs!.doors !== null && `The door log is damaged from entry ${s.logs!.doors}. `}{s.logs!.staff !== null && `The staff log is damaged from entry ${s.logs!.staff}. `}
            Tell whoever is responsible for security, and do not restart the server.</AlertDescription></Alert>
      )}
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Cards in use here" value={s.cards} icon={<CreditCard />} />
        <Stat label="Stopped at this site" value={s.stops} icon={<Ban />} tone={s.stops ? "warn" : undefined} hint="Cards and people" />
        {admin ? <Stat label="Logs" value={damaged ? "Changed" : "Whole"} icon={<Link2 />} tone={damaged ? "bad" : undefined} hint="Both logs checked just now" />
          : <Stat label="Doors" value={s.doors} />}
      </div>
      <div className="mt-6 grid items-start gap-6 lg:grid-cols-2">
        <Section title="Contact with central SISAL" description={text} action={<StatusBadge status={badge} label={label} />}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
            <dt className="text-muted-foreground">Last contact</dt><dd>{c.last_ok ? fmtTime(c.last_ok) : "Never"}</dd>
            <dt className="text-muted-foreground">Latest rights and cards</dt><dd>{c.package_made_at ? fmtTime(c.package_made_at) : "None yet"}</dd>
            {c.failures > 0 && <><dt className="text-muted-foreground">Failed tries</dt><dd>{c.failures}{c.next_try && `, next ${fmtTime(c.next_try)}`}</dd></>}
            {c.last_error && <><dt className="text-muted-foreground">Latest error</dt><dd className="break-words">{c.last_error}</dd></>}
          </dl>
        </Section>
        <Section title="If the site stays offline" description="Each door goes on for as long as its zone allows, counted from the latest rights and cards.">
          {c.limits.length ? (
            <ul className="grid gap-3 text-sm">{c.limits.map((l) => (
              <li key={l.hours} className="flex items-center gap-3">
                <WifiOff className="text-muted-foreground size-4 shrink-0" />
                <span className="flex-1">{l.doors} {l.doors === 1 ? "door" : "doors"} for {hours(l.hours)}</span>
                {l.stopped ? <StatusBadge status="offline" label="Shut now" /> : <span className="text-muted-foreground tabular-nums">Until {fmtTime(l.stops_at!)}</span>}
              </li>
            ))}</ul>
          ) : <Empty>No rights here yet, so no door opens.</Empty>}
        </Section>
      </div>
      <p className="text-muted-foreground mt-6 text-sm">New cards and new access are made in central SISAL. Here you can <Link className="underline" to="/card">check a card and stop it</Link>, and give a visitor <Link className="underline" to="/visitors">a card for a day</Link> while the site is offline.</p>
    </>
  )
}

/** Rows of a log, 200 at a time. */
function usePages(path: string) {
  const [pages, setPages] = useState<number[]>([])        // the `before` number of each older page that was opened
  const last = pages.at(-1)
  return { url: last ? `${path}${path.includes("?") ? "&" : "?"}before=${last}` : path, reset: () => setPages([]),
    buttons: (rows: { seq: number }[]) => (
      <div className="mt-3 flex gap-2">
        {pages.length > 0 && <Button variant="outline" onClick={() => setPages(pages.slice(0, -1))}>Newer</Button>}
        {rows.length === 200 && <Button variant="outline" onClick={() => setPages([...pages, rows.at(-1)!.seq])}>Older</Button>}
      </div>
    ) }
}

type DoorEvent = { seq: number; event_at: string; door: string; place: string | null; card_no: string | null; result: string }

/** What every door answered. */
export function DoorLog() {
  const [refused, setRefused] = useState(false)
  const { url, buttons, reset } = usePages(`/api/site/events?refused=${refused}`)
  const { data, error } = useApi<DoorEvent[]>(url)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Door log" description="What each door at this site answered. Opening this page is logged."
        actions={<div className="flex items-center gap-2"><Switch id="refused" checked={refused} onCheckedChange={(v) => { reset(); setRefused(v) }} /><Label htmlFor="refused" className="font-normal">Only refused</Label></div>} />
      <ErrorNote message={error} />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead className="text-right">No.</TableHead><TableHead>Time</TableHead><TableHead>Door</TableHead><TableHead>Card</TableHead><TableHead>Answer</TableHead></TableRow></TableHeader>
        <TableBody>{data.map((e) => (
          <TableRow key={e.seq}>
            <TableCell className="text-muted-foreground text-right tabular-nums">{e.seq}</TableCell>
            <TableCell className="text-muted-foreground tabular-nums">{new Date(e.event_at).toLocaleString("sv-SE")}</TableCell>
            <TableCell className="whitespace-normal">{doorName(e.door)}{e.place && e.place !== e.door && <span className="text-muted-foreground">, {e.place}</span>}</TableCell>
            <TableCell className="font-mono text-xs">{e.card_no ?? "Unknown"}</TableCell>
            <TableCell><StatusBadge status={e.result === "allow" ? "allow" : "deny"} label={doorAnswer(e.result)} /></TableCell>
          </TableRow>
        ))}</TableBody>
      </Table>{!data.length && <Empty>Nothing yet.</Empty>}</Card>
      {buttons(data)}
    </>
  )
}

/** What staff did at this site. */
export function StaffLog() {
  const { url, buttons } = usePages("/api/site/log")
  const { data, error } = useApi<{ seq: number; event_at: string; who: string; what: string; detail: string }[]>(url)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Staff log" description="Who did what on this server. Nobody can change it from here." />
      <ErrorNote message={error} />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead className="text-right">No.</TableHead><TableHead>Time</TableHead><TableHead>Who</TableHead><TableHead>What</TableHead><TableHead>Detail</TableHead></TableRow></TableHeader>
        <TableBody>{data.map((e) => (
          <TableRow key={e.seq}>
            <TableCell className="text-muted-foreground text-right tabular-nums">{e.seq}</TableCell>
            <TableCell className="text-muted-foreground tabular-nums">{new Date(e.event_at).toLocaleString("sv-SE")}</TableCell>
            <TableCell className="font-mono text-xs">{e.who}</TableCell>
            <TableCell className="first-letter:uppercase">{e.what}</TableCell>
            <TableCell className="text-muted-foreground min-w-72 whitespace-normal break-words">{e.detail}</TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></Card>
      {buttons(data)}
    </>
  )
}

type Staff = { staff_ref: string; username: string; role: "admin" | "issuer"; valid_to: string; last_used: string | null; passkey: boolean; mine: boolean }

/** Who may sign in here, and codes for their passkeys. */
export function StaffPage() {
  const { data, error, reload } = useApi<Staff[]>("/api/site/staff")
  const [chosen, setChosen] = useState<Staff | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Who may sign in" description="Central SISAL decides who is on this list: the admins and issuers of this site. Each needs a passkey of their own for this server." />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Username</TableHead><TableHead>Role</TableHead><TableHead>Right ends</TableHead><TableHead>Passkey here</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>{data.map((s) => (
          <TableRow key={s.staff_ref}>
            <TableCell className="font-mono text-xs">{s.username}</TableCell>
            <TableCell>{s.role === "admin" ? "Admin" : "Issuer"}</TableCell>
            <TableCell className="text-muted-foreground">{fmtDate(s.valid_to)}</TableCell>
            <TableCell>{s.passkey ? <>Registered<span className="text-muted-foreground">{s.last_used ? `, used ${fmtTime(s.last_used)}` : ", not used yet"}</span></> : <StatusBadge status="waiting" label="Not registered" />}</TableCell>
            <TableCell className="text-right">{s.mine ? <span className="text-muted-foreground text-sm">You</span> : <Button size="sm" variant="outline" onClick={() => setChosen(s)}><KeyRound /> Issue code</Button>}</TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></Card>
      <p className="text-muted-foreground mt-3 text-sm">Register the passkeys while everything works. A new one can also be made when the site is offline, but only by an admin who can already sign in.</p>
      {chosen && <CodeDialog staff={chosen} onClose={() => { setChosen(null); void reload() }} />}
    </>
  )
}

/** A one-time code, after an ID check. It is shown once. */
function CodeDialog({ staff, onClose }: { staff: Staff; onClose: () => void }) {
  const [doc, setDoc] = useState("")
  const [code, setCode] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const issue = () => api.post<{ code: string }>(`/api/site/staff/${staff.staff_ref}/code`, { id_check: doc }).then((r) => setCode(r.code), (e) => setError((e as Error).message))
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Code for {staff.username}</DialogTitle>
          <DialogDescription>{code ? "Give it to them in person. It is shown only once." : "Only with the person in front of you, after you have checked their ID."}</DialogDescription></DialogHeader>
        {code ? (
          <div className="grid gap-3">
            <code className="bg-muted rounded-md px-3 py-3 text-center font-mono text-lg tracking-wider select-all">{code}</code>
            <p className="text-muted-foreground text-sm">It works once, for 30 minutes. They open this site, choose "Use your enrolment code", and register a passkey.</p>
            <DialogFooter><Button onClick={onClose}>Done</Button></DialogFooter>
          </div>
        ) : (
          <div className="grid gap-4">
            <ErrorNote message={error} />
            {staff.passkey && <Alert variant="destructive"><AlertDescription>The passkey they have here stops working when they register the new one.</AlertDescription></Alert>}
            <div className="grid gap-2"><Label>ID document you checked</Label>
              <Select value={doc} onValueChange={setDoc}>
                <SelectTrigger className="w-full" aria-label="ID document you checked"><SelectValue placeholder="Choose" /></SelectTrigger>
                <SelectContent><SelectItem value="passport">Passport</SelectItem><SelectItem value="national_id">National ID card</SelectItem><SelectItem value="driving_licence">Driving licence</SelectItem></SelectContent>
              </Select></div>
            <DialogFooter><Button disabled={!doc} onClick={() => void issue()}><KeyRound /> Issue code</Button></DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
