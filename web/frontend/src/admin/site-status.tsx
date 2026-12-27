/** Site servers: which sites have contact, when the doors of a site without contact stop, and the stopped cards that such a site does
 *  not know about. Also the warning about such a card where it is stopped. The rules are in sisal_web/site_offline.py. */

import { useEffect, useState } from "react"
import { BellRing, CalendarOff, Check, CloudOff, LogIn, Plug, TriangleAlert, Unplug } from "lucide-react"
import { Link } from "react-router"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtTime, useApi } from "@/lib/use-api"
import { confirmWithPasskey } from "@/lib/webauthn"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { Field, FormDialog } from "./sites"

/** A stopped card that a site without contact still lets in. */
export type OpenAt = { site: string; card_id: number; card_no: string; why: string; doors: string[]; until: string; told: { by: string; at: string } | null }
type OpenCard = Omit<OpenAt, "site" | "card_id"> & { card_ref: string; card_id: number | null; person: string | null }
type Site = {
  id: number; name: string; node: string | null; status: string; attached: boolean; last_seen: string | null; last_sync: string | null; pending: number
  limits: { hours: number; doors: string[]; stops_at: string; stopped: boolean }[]
  open: OpenCard[]
  stops: { kind: "card" | "person"; ref: string; what: string; reason: string; by: string; at: string }[]
  planned: { until: string; reason: string; by: string } | null
}
type Status = { sites: Site[]; may_let_in: boolean; may_plan: boolean; pretend: Record<string, boolean> }

/** What each state means for whoever looks at the page. */
const MEANS: Record<string, string> = {
  online: "In contact and up to date.",
  "catching up": "Back again, and fetching what it missed.",
  late: "No contact for more than 5 minutes. The doors work as usual.",
  offline: "No contact for more than 15 minutes. The doors go on with what the site has, until their time is up.",
  down: "No contact for more than 4 hours. Call the site.",
  failing: "The site calls, but does not get up to date. Look in the security log.",
  away: "The server was away for more than 30 days. It gets nothing until an admin lets it in.",
  "first sync": "The server is attached and fetches everything for the first time.",
  "not connected": "The site has no server.",
}
const WHY: Record<string, string> = { lost: "lost", stolen: "stolen", blocked: "the person is blocked", "access ended": "the access was taken away", held: "held", replaced: "replaced", deleted: "deleted" }

/** Says that a card was stopped but still opens doors at a site, and lets the admin note that the site has been called. */
export function StillOpen({ items, onChanged }: { items: OpenAt[]; onChanged: () => void }) {
  const [err, setErr] = useState<string | null>(null)
  if (!items.length) return null
  async function told(x: OpenAt) {
    setErr(null)
    try { await api.post("/api/admin/site-status/told", { site: x.site, card_id: x.card_id }); onChanged() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Alert variant="destructive"><CloudOff /><AlertDescription>
      {items.map((x) => (
        <div key={x.site + x.card_no} className="mb-2 last:mb-0">
          <strong className="block">{x.told ? `Card ${x.card_no} is noted as stopped at ${x.site}` : `Card ${x.card_no} can still open doors at ${x.site}`}</strong>
          {x.told ? <span>Noted by {x.told.by}, {fmtTime(x.told.at)}. The site confirms it when it is back.</span> : (
            <>
              <span className="block">{x.site} has no contact, so it does not know that the card is stopped. Doors: {x.doors.join(", ")}. It ends by itself {fmtTime(x.until)} at the latest. Call the site and ask the guard to stop the card there.</span>
              <Button size="sm" variant="outline" className="text-foreground mt-2" onClick={() => void told(x)}><Check /> The guard has stopped it</Button>
            </>
          )}
        </div>
      ))}
      {err && <span className="block">{err}</span>}
    </AlertDescription></Alert>
  )
}

/** On the overview: only something when a site has trouble. */
export function SiteTrouble() {
  const { data } = useApi<Status>("/api/admin/site-status")
  const bad = data?.sites.filter((s) => ["offline", "down", "failing", "away"].includes(s.status) && (!s.planned || s.open.some((x) => !x.told))) ?? []
  if (!bad.length) return null
  return (
    <Alert variant="destructive" className="mb-6"><CloudOff /><AlertDescription>
      {bad.map((s) => {
        const open = s.open.filter((x) => !x.told).length
        return <span key={s.id} className="block"><strong>{s.name}</strong>: {MEANS[s.status]}{open > 0 && ` ${open} stopped ${open === 1 ? "card" : "cards"} can still open doors there.`}</span>
      })}
      <Link to="/admin/site-status" className="mt-1 inline-block underline underline-offset-2">Site servers</Link>
    </AlertDescription></Alert>
  )
}

/** Why a site is without contact, and for how long. Keeps the alarm quiet. */
function OutageDialog({ site, onClose, onDone }: { site: string; onClose: () => void; onDone: () => Promise<unknown> }) {
  const [hours, setHours] = useState("4")
  const [reason, setReason] = useState("")
  const n = Number(hours)
  return (
    <FormDialog title={`Planned outage at ${site}`} label="Save" onClose={onClose} ok={Number.isInteger(n) && n >= 1 && n <= 72 && reason.trim().length >= 5}
      description="SISAL raises no alarm about the site during this time. The doors stop as usual when their time is up, and you are still warned about stopped cards."
      save={async () => { await api.post("/api/settings/site-outage", { site, hours: n, reason }); await onDone() }}>
      <Field id="ohours" label="Hours, 1 to 72" value={hours} onChange={setHours} max={2} />
      <Field id="oreason" label="Reason" value={reason} onChange={setReason} max={200} placeholder="The server is moved to another room" />
    </FormDialog>
  )
}

/** Let a server in that was away for more than 30 days. */
function LetInDialog({ site, onClose, onDone }: { site: string; onClose: () => void; onDone: () => Promise<unknown> }) {
  const { refresh } = useAuth()
  const [reason, setReason] = useState("")
  return (
    <FormDialog title={`Let the server at ${site} in again`} label="Let it in" onClose={onClose} ok={reason.trim().length >= 5}
      description="A server that has been away for long can have been moved, copied or stolen. Make sure that it stands where it should, and that nobody else has used it."
      save={async () => {
        if (!(await refresh()).mfa?.fresh) await confirmWithPasskey()
        await api.post("/api/settings/site-let-in", { site, reason }); await onDone()
      }}>
      <Field id="lreason" label="How do you know?" value={reason} onChange={setReason} max={200} placeholder="Checked on site together with the guard" />
    </FormDialog>
  )
}

/** One site. */
function SiteCard({ s, d, reload }: { s: Site; d: Status; reload: () => Promise<unknown> }) {
  const [dialog, setDialog] = useState<"outage" | "in" | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const pretend = s.node && s.node in d.pretend ? d.pretend[s.node] : null
  async function act(path: string, body: Record<string, unknown>) {
    setErr(null)
    try { await api.post(path, body); await reload() } catch (e) { setErr((e as Error).message) }
  }
  const away = !["online", "catching up", "first sync"].includes(s.status)
  return (
    <Section title={s.name} description={MEANS[s.status] ?? s.status} action={<div className="flex items-center gap-2"><StatusBadge status={s.status} />{s.planned && <StatusBadge status="info" label="Planned" />}</div>}>
      <ErrorNote message={err} />
      {s.attached && <div className="grid gap-5">
        <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="text-muted-foreground">Server</dt><dd className="font-mono">{s.node}</dd>
          <dt className="text-muted-foreground">Last contact</dt><dd>{s.last_seen ? fmtTime(s.last_seen) : "Never"}</dd>
          <dt className="text-muted-foreground">Last up to date</dt><dd>{s.last_sync ? fmtTime(s.last_sync) : "Never"}</dd>
          <dt className="text-muted-foreground">Waiting changes</dt><dd className="tabular-nums">{s.pending}{away && s.pending > 0 && ", sent when the site is back"}</dd>
          {s.planned && <><dt className="text-muted-foreground">Planned outage</dt><dd>Until {fmtTime(s.planned.until)}: {s.planned.reason} ({s.planned.by})</dd></>}
        </dl>
        <StillOpen items={s.open.filter((x) => x.card_id !== null).map((x) => ({ ...x, site: s.name, card_id: x.card_id!, card_no: `${x.card_no}${x.person ? `, ${x.person} (${WHY[x.why] ?? x.why}),` : ""}` }))} onChanged={() => void reload()} />
        {s.open.some((x) => x.card_id === null) && <Alert variant="destructive"><TriangleAlert /><AlertDescription>A card whose holder has been deleted can still open doors there. Call the site.</AlertDescription></Alert>}
        {away && s.limits.length > 0 && <div>
          <h3 className="mb-2 text-sm font-medium">When the doors stop</h3>
          <Table>
            <TableHeader><TableRow><TableHead>Doors</TableHead><TableHead>Limit</TableHead><TableHead className="text-right">Stops</TableHead></TableRow></TableHeader>
            <TableBody>{s.limits.map((l) => (
              <TableRow key={l.hours}><TableCell className="whitespace-normal">{l.doors.join(", ")}</TableCell><TableCell className="tabular-nums">{l.hours} h</TableCell>
                <TableCell className="text-right">{l.stopped ? <StatusBadge status="offline" label="Stopped" /> : fmtTime(l.stops_at)}</TableCell></TableRow>
            ))}</TableBody>
          </Table>
          <p className="text-muted-foreground mt-2 text-xs">A door that has stopped stays locked for every card until the site is back.</p>
        </div>}
        {s.stops.length > 0 && <div>
          <h3 className="mb-2 text-sm font-medium">Stopped by the guards at the site</h3>
          <Table><TableBody>{s.stops.map((x) => (
            <TableRow key={x.ref}><TableCell className="font-medium first-letter:uppercase">{x.what}</TableCell><TableCell className="whitespace-normal">{x.reason}</TableCell>
              <TableCell className="text-muted-foreground text-right">{x.by && `${x.by}, `}{x.at && fmtTime(x.at)}</TableCell></TableRow>
          ))}</TableBody></Table>
          <p className="text-muted-foreground mt-2 text-xs">These count only at {s.name}, until somebody there lifts them. To stop a card or a person everywhere, do it under People.</p>
        </div>}
        <div className="flex flex-wrap gap-2">
          {s.status === "away" && d.may_let_in && <Button size="sm" onClick={() => setDialog("in")}><LogIn /> Let it in again</Button>}
          {d.may_plan && (s.planned ? <Button size="sm" variant="outline" onClick={() => void act("/api/settings/site-outage", { site: s.name, hours: 0 })}><Check /> End the planned outage</Button>
            : <Button size="sm" variant="outline" onClick={() => setDialog("outage")}><CalendarOff /> Plan an outage</Button>)}
          {d.may_plan && pretend !== null && <Button size="sm" variant="ghost" onClick={() => void act("/api/settings/site-plug", { node: s.node, online: !pretend })}>
            {pretend ? <><Unplug /> Demo: pull out the cable</> : <><Plug /> Demo: put the cable back</>}</Button>}
        </div>
      </div>}
      {dialog === "outage" && <OutageDialog site={s.name} onClose={() => setDialog(null)} onDone={reload} />}
      {dialog === "in" && <LetInDialog site={s.name} onClose={() => setDialog(null)} onDone={reload} />}
    </Section>
  )
}

/** The page. Asks again every ten seconds, since the point is to see a site come and go. */
export function SiteStatusPage() {
  const { data, error, reload } = useApi<Status>("/api/admin/site-status")
  useEffect(() => {
    const t = setInterval(() => void reload(), 10_000)
    return () => clearInterval(t)
  }, [reload])
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Site servers" description="Every site decides at its own doors, also without contact, but only for a limited time. Here you see how each one is doing."
        actions={data.may_plan && <Button variant="outline" asChild><Link to="/settings/site-alarm"><BellRing /> Alarm by e-mail</Link></Button>} />
      <ErrorNote message={error} />
      <div className="grid gap-6">{data.sites.map((s) => <SiteCard key={s.id} s={s} d={data} reload={reload} />)}</div>
      {!data.sites.length && <Empty>No sites.</Empty>}
    </>
  )
}
