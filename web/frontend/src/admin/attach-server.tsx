/** Settings > Sites > Attach a server: a guide in five steps, with checks. Server side: site_link.py and views/site_link.py.
 *  The state is on the server, so the page can be closed and opened again, and the second admin sees the same page. Only the
 *  one-time code is lost: it is in the state of this page and nowhere else. */

import { useEffect, useState, type ReactNode } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { ArrowRight, Check, CheckCircle2, Copy, Download, Loader2, PlayCircle, Server, ShieldCheck, X } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { cn } from "@/lib/utils"
import { ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { useFresh } from "./backup"
import { Pick } from "./issue"
import { Field } from "./sites"

type CheckRow = { id: string; title: string; status: "pass" | "warn" | "fail"; detail: string; fix: string }
type State = "waiting" | "failed" | "checked" | "confirmed" | "approved" | "attached" | "dropped" | "expired"
export type Attach = {
  id: number; site: string; node: string; state: State; by: string; mine: boolean; at: string; until: string; address: string | null
  script: { name: string; sha256: string }; checks: CheckRow[]; checked_at: string | null; approved_by: string | null; doors: number; pretend: boolean
  first: { at: string; rights: number; cards: number; doors: number } | null
}
export type AttachOverview = { free_sites: string[]; ready: boolean; signed_until: string | null; demo: boolean; open: Attach[] }
type Started = Attach & { code: string; command: string }

const PATH = "/api/settings/site-servers"
const NEW = "*"
const STEPS = ["Site and name", "Set up the server", "Checks", "Right server?", "Approval and first sync"]
const STEP: Record<State, number> = { waiting: 1, failed: 2, checked: 3, confirmed: 4, approved: 4, attached: 5, dropped: 0, expired: 0 }
/** What a server on its way in is waiting for, for the page Sites. */
export const WAITS: Record<string, string> = { waiting: "Waits for the server", failed: "A check failed", checked: "Waits for its number", confirmed: "Waits for another admin", approved: "First sync" }

/** The five steps, with the ones that are done ticked. */
function Steps({ at }: { at: number }) {
  return (
    <ol className="mb-6 flex flex-wrap gap-x-6 gap-y-3" aria-label="Steps">
      {STEPS.map((s, i) => (
        <li key={s} aria-current={i === at ? "step" : undefined} className={cn("flex items-center gap-2 text-sm", i === at ? "font-medium" : "text-muted-foreground")}>
          <span className={cn("flex size-6 items-center justify-center rounded-full border text-xs tabular-nums",
            i < at && "border-success/40 bg-success/15 text-success", i === at && "border-primary bg-primary text-primary-foreground")}>
            {i < at ? <Check className="size-3.5" aria-label="Done" /> : i + 1}
          </span>{s}
        </li>
      ))}
    </ol>
  )
}

/** Text to copy, for example a command. */
function CopyText({ id, label, text, className }: { id: string; label: string; text: string; className?: string }) {
  const [done, setDone] = useState(false)
  async function copy() {
    try { await navigator.clipboard.writeText(text); setDone(true); window.setTimeout(() => setDone(false), 2000) } catch { /* the text can be marked by hand */ }
  }
  return (
    <div className="grid gap-2">
      <div className="text-sm font-medium" id={id}>{label}</div>
      <div className="bg-muted/50 flex items-start gap-2 rounded-md border p-3">
        <code aria-labelledby={id} className={cn("min-w-0 flex-1 text-xs leading-5 break-all whitespace-pre-wrap select-all", className)}>{text}</code>
        <Button type="button" size="sm" variant="outline" onClick={() => void copy()} aria-label={`Copy: ${label}`}>{done ? <Check /> : <Copy />} {done ? "Copied" : "Copy"}</Button>
      </div>
    </div>
  )
}

/** The checks, and what to do about the ones that failed. */
function Checks({ rows }: { rows: CheckRow[] }) {
  const word = { pass: "Pass", warn: "Note", fail: "Fail" }
  return (
    <ul className="divide-y rounded-md border">
      {rows.map((c) => (
        <li key={c.id} className="flex items-start justify-between gap-4 px-4 py-2.5">
          <div className="min-w-0"><div className="text-sm font-medium">{c.title}</div>
            <div className="text-muted-foreground text-sm">{c.detail}{c.fix && <span className={c.status === "fail" ? "text-destructive" : ""}>. {c.fix}.</span>}</div></div>
          <StatusBadge status={c.status} label={word[c.status]} />
        </li>
      ))}
    </ul>
  )
}

/** Something that goes on by itself. */
const Waiting = ({ children }: { children: ReactNode }) => (
  <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm"><Loader2 className="size-4 shrink-0 animate-spin" /> {children}</p>
)

/** Step 1: which site, and what its server is called. The site can be added here too. */
function Choose({ d, onStarted }: { d: AttachOverview; onStarted: (a: Started) => void }) {
  const [site, setSite] = useState(d.free_sites.length ? "" : NEW)
  const [name, setName] = useState("")
  const [code, setCode] = useState("")
  const [node, setNode] = useState("")
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const { refresh } = useAuth()
  const fresh = useFresh()
  const add = site === NEW
  const ok = d.ready && /^[a-z0-9][a-z0-9-]{1,29}$/.test(node) && (add ? name.trim().length >= 2 && /^[A-Z]{3}$/.test(code) : !!site)
  async function go() {
    setErr(null); setBusy(true)
    try {
      let chosen = site
      if (add) {                                     // kept if the next call fails, so that it is not added twice
        chosen = (await fresh(() => api.post<{ name: string }>("/api/settings/sites", { name, code }))).name
        d.free_sites.push(chosen); setSite(chosen)
        await refresh()
      }
      onStarted(await fresh(() => api.post<Started>(PATH, { site: chosen, node })))
    } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <Section title="Which site, and what is its server called?" description="A site has one server, with its own database. The doors ask it, so they work also when the connection to SISAL is down.">
      <form className="grid max-w-xl gap-4" onSubmit={(e) => { e.preventDefault(); if (ok && !busy) void go() }}>
        <ErrorNote message={err ?? (d.ready ? null : "SISAL has no valid certificate for signing packages, so no site would trust it. See Installation check.")} />
        <Pick label="Site" value={site} onChange={setSite} items={[...d.free_sites.map((s): [string, string] => [s, s]), [NEW, "A new site…"]]} />
        {add && <div className="grid gap-4 sm:grid-cols-[1fr_10rem]">
          <Field id="sname" label="Name of the site" value={name} onChange={setName} placeholder="Site West" />
          <Field id="scode" label="Code, three letters" value={code} onChange={(v) => setCode(v.toUpperCase())} max={3} placeholder="WST" />
        </div>}
        <div><Field id="node" label="Name of the server" value={node} onChange={(v) => setNode(v.toLowerCase())} max={30} placeholder="west-1" />
          <p className="text-muted-foreground mt-1 text-xs">Small letters, digits and dashes. It is in the log and cannot be changed.</p></div>
        <div className="rounded-md border p-4 text-sm">
          <div className="mb-1 font-medium">Have this ready</div>
          <ul className="text-muted-foreground list-disc space-y-1 pl-5">
            <li>A Linux server at the site, and the right to run a script as root on it. The script installs what is missing.</li>
            <li>A way out from it to this address with https. SISAL never calls the site, so open nothing inwards.</li>
            <li>Somebody at the server whose voice or face you know, and another admin who can approve.</li>
          </ul>
        </div>
        <Button type="submit" className="w-fit" disabled={!ok || busy}>Next <ArrowRight /></Button>
      </form>
    </Section>
  )
}

/** Step 2: the command and the code. In the demo, SISAL can play the server too. */
function RunProgram({ a, started, demo, onScreen }: { a: Attach; started: Started | null; demo: boolean; onScreen: (s: string) => void }) {
  const [err, setErr] = useState<string | null>(null)
  async function pretend() {
    setErr(null)
    try { onScreen((await api.post<{ screen: string }>(`${PATH}/${a.id}/pretend`, { code: started!.code })).screen) } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Section title={`Set up ${a.node}`} description="A script prepares the server, makes its own key and tests itself. Nothing about any person is sent before the approval.">
      <div className="grid gap-5">
        <ErrorNote message={err} />
        <div className="grid gap-2">
          <div className="text-sm font-medium">1. Download the set-up script, and copy it to the server</div>
          <Button asChild className="w-fit"><a href={`${PATH}/${a.id}/script`} download={a.script.name}><Download /> {a.script.name}</a></Button>
          <p className="text-muted-foreground text-xs">It is filled in for {a.site}, and has the program and the database in it. Nothing in it is secret. To see that it was not changed on the way, <code>sha256sum {a.script.name}</code> must give <span className="font-mono break-all">{a.script.sha256}</span></p>
        </div>
        <CopyText id="cmd" label="2. Run it on the server" text={`sudo bash ${a.script.name}`} />
        {started ? <>
          <CopyText id="code" label="3. Type the code when it asks" text={started.code} className="text-lg leading-7 font-semibold tracking-wide" />
          <p className="text-muted-foreground text-xs">The code is shown only now, works for one server, and ends at {fmtTime(a.until)}. Do not send it by e-mail: read it out, or type it yourself.</p>
        </> : <p className="text-sm">{a.mine ? "The code was shown once. If you no longer have it, stop here and start again." : `${a.by} has the command and the code. It ends at ${fmtTime(a.until)}.`}</p>}
        <Waiting>Waiting for the server to call. This page goes on by itself.</Waiting>
        {started && <details className="text-sm"><summary className="cursor-pointer">Without the script</summary><div className="mt-3 grid gap-2">
          <p className="text-muted-foreground">When the server is already prepared by hand, as <code className="text-xs">web/docs/SITE_SERVER.md</code> describes, run this instead:</p>
          <CopyText id="direct" label="Only attach" text={started.command} /></div></details>}
        {demo && started && <Alert><AlertDescription>
          <p>This is the demo. If you have no server to try with, SISAL can play it.</p>
          <Button size="sm" variant="outline" className="mt-2" onClick={() => void pretend()}><PlayCircle /> Pretend to be the server</Button>
        </AlertDescription></Alert>}
      </div>
    </Section>
  )
}

/** The screen of the pretend server. */
const Screen = ({ text, node }: { text: string; node: string }) => (
  <figure className="mb-6">
    <figcaption className="text-muted-foreground mb-2 text-xs">Demo: what somebody at {node} would see on its screen</figcaption>
    <pre className="overflow-x-auto rounded-md bg-zinc-900 p-4 text-xs leading-5 text-zinc-100" id="pretend-screen">{text}</pre>
  </figure>
)

/** Step 4: the number from the server's own screen. */
function Confirm({ a, act }: { a: Attach; act: (fn: () => Promise<unknown>) => Promise<void> }) {
  const [number, setNumber] = useState("")
  if (!a.mine) return <Section title="Is it the right server?"><p className="text-sm">{a.by} must type the number that the server shows.</p></Section>
  return (
    <Section title="Is it the right server?" description="Call the person at the server, or go there. Ask for “the number of this server”, and type it here.">
      <form className="grid max-w-xl gap-4" onSubmit={(e) => { e.preventDefault(); void act(() => api.post(`${PATH}/${a.id}/confirm`, { number })) }}>
        <div className="grid gap-2"><Label htmlFor="number">The number of the server</Label>
          <Input id="number" className="font-mono" value={number} maxLength={40} autoComplete="off" spellCheck={false} placeholder="XXXX-XXXX-XXXX-XXXX" onChange={(e) => setNumber(e.target.value.toUpperCase())} />
          <p className="text-muted-foreground text-xs">SISAL does not show it on purpose. If somebody else has used the code, their server has another number, and this is where it is found out.</p></div>
        <Button type="submit" className="w-fit" disabled={number.replace(/[\s-]/g, "").length !== 16}>Next <ArrowRight /></Button>
      </form>
    </Section>
  )
}

/** Step 5: another admin approves, and then the server fetches its first package. */
function Approve({ a, act }: { a: Attach; act: (fn: () => Promise<unknown>) => Promise<void> }) {
  const fresh = useFresh()
  if (a.state === "approved") return (
    <Section title="First sync" description={`Approved by ${a.approved_by}.`}>
      <Waiting>The server fetches who may open which door. SISAL then compares what the server has with what was sent.</Waiting>
      <p className="text-muted-foreground mt-3 text-sm">If the program was stopped in the meantime, start the service on the server: <code className="text-xs">systemctl enable --now sisal-site</code></p>
    </Section>
  )
  return a.mine ? (
    <Section title="Another admin must approve" description="Somebody else with the setup right for every site opens Sites, and approves the server.">
      <Waiting>The number was right. Waiting for another admin until {fmtTime(a.until)}.</Waiting>
    </Section>
  ) : (
    <Section title={`Approve ${a.node}?`} description={`Started by ${a.by} on ${fmtTime(a.at)}. The number of the server has been checked.`}>
      <p className="mb-4 text-sm">The server gets references to the cards and rights for the {a.doors} {a.doors === 1 ? "door" : "doors"} at {a.site}, and decides at them from then on. It gets no names, pictures or personnummer. Ask {a.by} if you did not expect this.</p>
      <Button onClick={() => void act(() => fresh(() => api.post(`${PATH}/${a.id}/approve`)))}><ShieldCheck /> Approve</Button>
    </Section>
  )
}

/** The end: what the site has now. */
function Done({ a }: { a: Attach }) {
  const f = a.first!
  return (
    <Card><CardContent className="grid gap-4">
      <div className="flex items-center gap-3"><CheckCircle2 className="text-success size-8 shrink-0" /><div>
        <h2 className="text-lg font-semibold">{a.site} is attached</h2>
        <p className="text-muted-foreground text-sm">The server {a.node} has exactly what SISAL sent, {fmtTime(f.at)}.</p></div></div>
      <dl className="grid max-w-xl grid-cols-3 gap-4 text-sm">
        {([["Doors", f.doors], ["Rights", f.rights], ["Cards", f.cards]] as const).map(([k, v]) => <div key={k} className="rounded-md border p-3"><dt className="text-muted-foreground">{k}</dt><dd className="text-2xl font-semibold tabular-nums">{v}</dd></div>)}
      </dl>
      {!f.doors && <p className="text-sm">The site has no doors yet, so there was nothing to send. The server gets them within seconds when they are added.</p>}
      <p className="text-sm">The service on the server keeps asking for what is new. If you did not use the script, start it: <code className="text-xs">systemctl enable --now sisal-site</code></p>
      <Button asChild className="w-fit"><Link to="/settings/sites">To the sites</Link></Button>
    </CardContent></Card>
  )
}

/** The guide. Without an id in the address it starts with a new server. */
export function AttachServerPage() {
  const { id } = useParams()
  const go = useNavigate()
  const { data: d, error } = useApi<AttachOverview>(PATH)
  const { data, error: gone, reload } = useApi<Attach>(id ? `${PATH}/${id}` : null)
  const [started, setStarted] = useState<Started | null>(null)
  const [screen, setScreen] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const a = id && data && String(data.id) === id ? data : id && started && String(started.id) === id ? started : null
  const moving = !!a && ["waiting", "failed", "checked", "confirmed", "approved"].includes(a.state)
  useEffect(() => {
    if (!moving) return
    const t = window.setInterval(() => void reload(), 2000)
    return () => window.clearInterval(t)
  }, [moving, reload])
  if (!d || (id && !a && !gone)) return error ? <ErrorNote message={error} /> : <Loading />
  async function act(fn: () => Promise<unknown>) {
    setErr(null)
    try { await fn() } catch (e) { setErr((e as Error).message) }
    await reload()
  }
  const code = started && String(started.id) === id ? started : null
  const ended = a && (a.state === "dropped" || a.state === "expired")
  return (
    <>
      <PageHeader title="Attach a server" description={a ? `${a.site}, server ${a.node}` : "Connect a new server at a site to SISAL, step by step."}
        actions={moving ? <Button variant="outline" onClick={() => void act(() => api.post(`${PATH}/${id}/drop`))}><X /> Stop</Button> : undefined} />
      {!ended && <Steps at={a ? STEP[a.state] : 0} />}
      <ErrorNote message={err ?? (id && !a ? gone : null)} />
      {!id && <Choose d={d} onStarted={(s) => { setStarted(s); setScreen(null); go(`/settings/sites/attach/${s.id}`) }} />}
      {ended && <Card><CardContent className="grid gap-4"><p className="text-sm">{a.state === "dropped" ? "This was stopped. The server has got nothing about anyone unless it was already approved, and SISAL no longer answers it." : "The time was up, so this has ended. Nothing about anyone was sent."}</p>
        <Button asChild className="w-fit"><Link to="/settings/sites/attach"><Server /> Start again</Link></Button></CardContent></Card>}
      {a && screen && ["failed", "checked"].includes(a.state) && <Screen text={screen} node={a.node} />}
      {a?.state === "waiting" && <RunProgram a={a} started={code} demo={d.demo} onScreen={(s) => { setScreen(s); void reload() }} />}
      {a?.state === "failed" && <Section title="A check failed" description="Put it right on the server, and run the script with the same code again. The checks are then made anew.">
        <Checks rows={[...a.checks].sort((x, y) => Number(y.status === "fail") - Number(x.status === "fail"))} /></Section>}
      {a?.state === "checked" && <Confirm a={a} act={act} />}
      {a && (a.state === "confirmed" || a.state === "approved") && <Approve a={a} act={act} />}
      {a?.state === "attached" && <Done a={a} />}
      {a && ["checked", "confirmed", "approved", "attached"].includes(a.state) && <div className="mt-6">
        <Section title="The checks" description={`SISAL decided these from what the server answered, ${a.checked_at ? fmtTime(a.checked_at) : ""}. It called from ${a.address}.`}><Checks rows={a.checks} /></Section></div>}
      {!id && d.signed_until && <p className="text-muted-foreground mt-4 text-xs">SISAL signs what it sends to the sites with a certificate that is valid until {fmtDate(d.signed_until)}.</p>}
    </>
  )
}
