/** Security dashboard. Which panels exist for a role is decided in sisal_web/secdash.py.
 *  A new panel needs an entry in PANELS there and a case in Body() here. */

import { useEffect, useState } from "react"
import { ArrowDown, ArrowUp, Settings2 } from "lucide-react"
import { Link } from "react-router"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, StatusBadge } from "@/shared/bits"
import { ConsentBadge } from "@/shared/consent"

type Panel = { id: string; title: string; description: string }
type Dash = { role: "issuer" | "admin" | "setup"; shown: string[]; own_choice: boolean; available: Panel[]
  role_defaults: Record<string, string[]> | null; role_panels: Record<string, Panel[]> | null; panels: Record<string, any> }   // eslint-disable-line @typescript-eslint/no-explicit-any
const ROLE = { issuer: "Issuer", admin: "Admin", setup: "Admin with setup right" }

/** What the check of pages and code found (STATUSES in integrity.py). */
const RELEASE: Record<string, string> = { ok: "Matches the release", changed: "Files have been changed", old: "An old release is running",
  no_release: "No release registered", bad_signature: "The release is not signed correctly", not_set_up: "Not set up" }

/** The main number of a panel, coloured when it is not zero. */
function Big({ n, tone }: { n: number; tone?: "warn" | "bad" }) {
  return <div className={`text-3xl font-semibold tabular-nums ${n && tone === "bad" ? "text-destructive" : n && tone === "warn" ? "text-warning" : ""}`}>{n}</div>
}
/** The rows of a panel, or the empty text. */
function List({ items, render, empty = "Nothing here." }: { items: any[]; render: (x: any) => React.ReactNode; empty?: string }) {  // eslint-disable-line @typescript-eslint/no-explicit-any
  if (!items?.length) return <p className="text-muted-foreground text-sm">{empty}</p>
  return <ul className="grid gap-1.5 text-sm">{items.map((x, i) => <li key={i} className="border-b pb-1.5 last:border-0">{render(x)}</li>)}</ul>
}

/** What one panel shows. d is what the p_ function for that panel returned. */
function Body({ id, d }: { id: string; d: any }) {  // eslint-disable-line @typescript-eslint/no-explicit-any
  switch (id) {
    case "reports": return <><Big n={d.count} tone="bad" /><List items={d.items} render={(x) => <><span className="font-medium">{x.person}</span> <span className="font-mono text-xs">{x.card_no}</span>{x.held && <Badge variant="destructive" className="ml-1">Held</Badge>}<div className="text-muted-foreground text-xs">{fmtTime(x.at)}, {x.by}: {x.note}</div></>} />
      <Link to="/admin/reports" className="text-primary mt-2 inline-block text-sm underline-offset-2 hover:underline">All reports</Link></>
    case "my_reports": return <><Big n={d.count} tone="warn" /><p className="text-muted-foreground -mt-1 mb-2 text-xs">still open</p>
      <List items={d.items} empty="You have raised no reports." render={(x) => <><span className="font-medium">{x.person}</span> <StatusBadge status={x.status === "open" ? "pending" : "approved"} label={x.status === "open" ? "Open" : "Closed"} />{x.outcome && <div className="text-muted-foreground text-xs">{x.outcome}</div>}</>} /></>
    case "held": return <><Big n={d.count} tone="warn" /><List items={d.items} render={(x) => <>{x.person} <span className="font-mono text-xs">{x.card_no}</span></>} /></>
    case "lost": return <><Big n={d.count} /><List items={d.items} render={(x) => <>{x.person} <span className="font-mono text-xs">{x.card_no}</span> <span className="text-muted-foreground">{x.reason}</span></>} /></>
    case "consent": return <><Big n={d.count} tone="warn" /><List items={d.items} render={(x) => <>{x.person} <span className="font-mono text-xs">{x.card_no}</span> <ConsentBadge status={x.status} /><div className="text-muted-foreground text-xs">{fmtTime(x.at)}</div></>} /></>
    case "denied": return <><Big n={d.count} tone="warn" /><p className="text-muted-foreground -mt-1 mb-2 text-xs">{d.unknown_cards} with an unknown card</p>
      <List items={d.doors} render={(x) => <div className="flex justify-between"><span>{x.door}</span><span className="tabular-nums">{x.count}</span></div>} />
      {d.reasons?.length > 0 && <p className="text-muted-foreground mt-2 text-xs">{d.reasons.map((r: { reason: string; count: number }) => `${r.reason} (${r.count})`).join(", ")}</p>}</>
    case "blocked": return <><Big n={d.count} /><List items={d.items} render={(x) => x.name} /></>
    case "locked": return <><Big n={d.locked.length} tone="bad" /><p className="text-muted-foreground -mt-1 mb-2 text-xs">locked now</p>
      <List items={[...d.locked.map((x: { username: string; until: string }) => ({ ...x, l: true })), ...d.failing]} empty="No failed sign-ins." render={(x) => x.l ? <><span className="font-mono">{x.username}</span> locked until {fmtTime(x.until)}</> : <><span className="font-mono">{x.username}</span>: {x.failed} failed</>} /></>
    case "log": return <><Big n={d.count} tone="warn" /><p className="text-muted-foreground -mt-1 mb-2 text-xs">{d.failed} failed sign-ins, {d.refused} refused requests</p>
      {!d.whole && <Badge variant="destructive" className="mb-2">The log has been changed</Badge>}
      <List items={d.addresses} render={(x) => <div className="flex justify-between"><span className="font-mono text-xs">{x.ip}</span><span className="tabular-nums">{x.count}</span></div>} />
      <Link to="/admin/log" className="text-primary mt-2 inline-block text-sm underline-offset-2 hover:underline">Security log</Link></>
    case "release": return <><StatusBadge status={d.status === "ok" ? "pass" : d.status === "not_set_up" ? "warn" : "fail"} label={RELEASE[d.status] ?? d.status} />
      <p className="text-muted-foreground mt-2 text-xs">{d.status === "not_set_up" ? "This installation was not started from a signed release, so a changed page would not be noticed."
        : <>{d.version && `Version ${d.version}, ${d.files} files. `}Checked {fmtTime(d.at)}.{d.status === "ok" && d.last_bad && ` Last problem ${fmtTime(d.last_bad)}.`}</>}</p>
      {d.problem && <p className="mt-2 text-sm">{d.problem}. Treat it as an incident.</p>}
      {d.count > 0 && <ul className="mt-2 grid gap-1 text-xs">{(["changed", "missing", "added"] as const).flatMap((k) => (d[k] as string[]).map((f) => <li key={k + f} className="break-all"><span className="text-destructive">{k}</span> <span className="font-mono">{f}</span></li>))}</ul>}</>
    case "factors": return <><Big n={d.count} /><p className="text-muted-foreground -mt-1 mb-2 text-xs">{d.recoveries} replaced after loss</p>
      <List items={d.items} render={(x) => <><span className="font-mono">{x.account}</span>: {x.what}<div className="text-muted-foreground text-xs">{fmtTime(x.at)}, by {x.by}</div></>} /></>
    case "emergency": return <><Big n={d.count} tone="bad" /><List items={d.items} render={(x) => <><span className="font-mono">{x.account}</span><div className="text-muted-foreground text-xs">{fmtTime(x.at)}: {x.reason}</div></>} />
      <Link to="/settings/admins" className="text-primary mt-2 inline-block text-sm underline-offset-2 hover:underline">Review</Link></>
    case "pnr": return <><Big n={d.count} /><List items={d.items} render={(x) => <><span className="font-mono">{x.by}</span><div className="text-muted-foreground text-xs">{fmtTime(x.at)}: {x.reason}</div></>} /></>
    case "keys": return <><Big n={d.active} /><p className="text-muted-foreground -mt-1 mb-2 text-xs">active keys</p>
      <List items={d.unused_30d} empty="All keys used in the last 30 days." render={(x) => <>Not used for 30 days: {x}</>} />
      {d.ends_30d.length > 0 && <List items={d.ends_30d} empty="" render={(x) => <>Ends within 30 days: {x}</>} />}
      {d.invited > 0 && <p className="text-muted-foreground mt-2 text-xs">{d.invited} invitation{d.invited > 1 && "s"} not answered yet</p>}
      {d.asked > 0 && <p className="text-warning mt-2 text-xs">{d.asked} {d.asked > 1 ? "people ask" : "person asks"} for access</p>}
      <Link to="/settings/api/keys" className="text-primary mt-2 inline-block text-sm underline-offset-2 hover:underline">API keys</Link></>
    case "install": return <><div className="mb-2 flex gap-1.5"><StatusBadge status="fail" label={`${d.summary.fail} fail`} /><StatusBadge status="warn" label={`${d.summary.warn} warnings`} /><StatusBadge status="pass" label={`${d.summary.pass} pass`} /></div>
      <List items={d.items} empty="Everything passes." render={(x) => <><StatusBadge status={x.status} label={x.status === "fail" ? "Fail" : "Warn"} /> {x.title}<div className="text-muted-foreground text-xs">{x.detail}</div></>} />
      <Link to="/settings/install" className="text-primary mt-2 inline-block text-sm underline-offset-2 hover:underline">Full check</Link></>
    default: return null
  }
}

/** Turn panels on and off, and change their order. */
function Picker({ all, value, onChange }: { all: Panel[]; value: string[]; onChange: (v: string[]) => void }) {
  const move = (i: number, by: number) => { const v = [...value]; const [x] = v.splice(i, 1); v.splice(i + by, 0, x); onChange(v) }
  return (
    <div className="grid gap-1.5">
      {[...value.map((id) => all.find((p) => p.id === id)!).filter(Boolean), ...all.filter((p) => !value.includes(p.id))].map((p) => {
        const i = value.indexOf(p.id), on = i >= 0
        return (
          <div key={p.id} className="flex items-center gap-2 rounded-md border px-2 py-1.5">
            <input type="checkbox" className="size-4" aria-label={`Show ${p.title}`} checked={on}
              onChange={(e) => onChange(e.target.checked ? [...value, p.id] : value.filter((x) => x !== p.id))} />
            <div className="flex-1"><div className="text-sm font-medium">{p.title}</div><div className="text-muted-foreground text-xs">{p.description}</div></div>
            {on && <>
              <Button variant="ghost" size="icon" aria-label={`Move ${p.title} up`} disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp /></Button>
              <Button variant="ghost" size="icon" aria-label={`Move ${p.title} down`} disabled={i === value.length - 1} onClick={() => move(i, 1)}><ArrowDown /></Button>
            </>}
          </div>
        )
      })}
    </div>
  )
}

/** Panels follow the admin's role on the server; each admin picks and orders their own. */
export function SecurityDashboard() {
  const { data, error, reload } = useApi<Dash>("/api/admin/secdash")
  const [open, setOpen] = useState(false)
  const [mine, setMine] = useState<string[]>([])
  const [role, setRole] = useState("issuer")
  const [roleSel, setRoleSel] = useState<string[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  useEffect(() => { if (data) setMine(data.shown) }, [data])
  useEffect(() => { if (data?.role_defaults) setRoleSel(data.role_defaults[role] ?? []) }, [data, role])
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function saveMine(reset = false) {
    setErr(null)
    try { await api.post("/api/admin/secdash/prefs", { panels: reset ? null : mine }); setOpen(false); await reload() } catch (e) { setErr((e as Error).message) }
  }
  async function saveRole() {
    setErr(null); setMsg(null)
    try { await api.post("/api/admin/secdash/defaults", { role, panels: roleSel }); setMsg(`Saved what ${ROLE[role as keyof typeof ROLE].toLowerCase()}s see by default.`); await reload() }
    catch (e) { setErr((e as Error).message) }
  }
  const roleAllowed = (r: string) => data.role_panels?.[r] ?? []
  return (
    <>
      <PageHeader title="Security dashboard" description={`What needs attention. You see the panels your role allows: ${ROLE[data.role]}.`}
        actions={<Button variant="outline" onClick={() => { setErr(null); setMsg(null); setMine(data.shown); setOpen(true) }}><Settings2 /> Choose panels</Button>} />
      {!data.shown.length && <p className="text-muted-foreground text-sm">No panels chosen.</p>}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {data.shown.map((id) => {
          const p = data.available.find((x) => x.id === id)!
          return (
            <Card key={id} data-panel={id}>
              <CardHeader className="pb-0"><CardTitle className="text-base">{p.title}</CardTitle><CardDescription>{p.description}</CardDescription></CardHeader>
              <CardContent><Body id={id} d={data.panels[id]} /></CardContent>
            </Card>
          )
        })}
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Choose panels</DialogTitle>
            <DialogDescription>Tick what you want to see and put it in order. Only panels your role may see are listed.</DialogDescription>
          </DialogHeader>
          <ErrorNote message={err} />
          <Picker all={data.available} value={mine} onChange={setMine} />
          <DialogFooter className="gap-2">
            {data.own_choice && <Button variant="ghost" onClick={() => void saveMine(true)}>Use the role's default</Button>}
            <Button onClick={() => void saveMine()}>Save my panels</Button>
          </DialogFooter>
          {data.role_defaults && (
            <div className="mt-2 grid gap-3 border-t pt-4">
              <h3 className="text-sm font-semibold">Default for a role</h3>
              <p className="text-muted-foreground text-xs">What people in a role see until they choose their own. A role never gets panels beyond its rights.</p>
              <Select value={role} onValueChange={setRole}>
                <SelectTrigger className="w-full sm:w-72"><SelectValue /></SelectTrigger>
                <SelectContent>{Object.entries(ROLE).map(([k, v]) => <SelectItem key={k} value={k}>{v}</SelectItem>)}</SelectContent>
              </Select>
              <Picker all={roleAllowed(role)} value={roleSel.filter((x) => roleAllowed(role).some((p) => p.id === x))} onChange={setRoleSel} />
              {msg && <p role="status" className="text-muted-foreground text-sm">{msg}</p>}
              <div><Button variant="outline" onClick={() => void saveRole()}>Save default for {ROLE[role as keyof typeof ROLE].toLowerCase()}s</Button></div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
