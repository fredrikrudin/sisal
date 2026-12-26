/** Settings > Backup: the recovery key, the two schedules, the files, and restore. Server side: backups.py and views/backup.py.
 *  A recovery key is only ever held in the state of an open dialog. */

import { useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { Archive, Download, History, KeyRound, Play, Printer, Save, ShieldCheck, TestTube2 } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { confirmWithPasskey } from "@/lib/webauthn"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"

type Scope = "full" | "settings"
type Plan = { on: boolean; every: string; at: string; weekday: number; keep_days: number; title: string; late: boolean; next: string | null
  error: { at: string; error: string } | null }
type File = { id: string; scope: Scope; kind: string | null; made_at: string | null; by: string | null; keep_until: string | null; key_id: string | null
  problem: string | null; name: string; size: number }
type Restore = { id: number; file: string; scope: Scope; made_at: string; key_id: string; accounts_too: boolean; reason: string; by: string; until: string; mine: boolean }
type Overview = {
  folder: string | null; folder_problem: string | null; key: { key_id: string; by: string; at: string; approved_by: string } | null
  waiting_key: { key_id: string; by: string; until: string; saved: boolean; mine: boolean } | null
  plans: Record<Scope, Plan>; files: File[]; restore: Restore | null
}
/** What a restore would do, or did. The counts are explained in backup_state.py. */
type Summary = { scope: Scope; made_at: string; accounts_too: boolean; kept_stopped: number; guests_left_out: number; people_gone: number; cards_gone: number
  people: number | null; cards: number | null; accounts: number; accounts_back: number; accounts_since: number }

const EVERY: Record<string, string> = { "6h": "Every 6 hours", "12h": "Every 12 hours", day: "Every day", week: "Every week" }
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
const KIND: Record<string, string> = { schedule: "Schedule", manual: "By hand", before_restore: "Before a restore" }
const HAS: Record<Scope, string> = {
  full: "Everything: people, cards, pictures, access, guests, settings, accounts and logs.",
  settings: "All settings, and the admins, users and partners who sign in with SISAL itself. No cards, pictures, access, guests or logs, and no accounts that sign in through an identity provider.",
}
const TITLE: Record<Scope, string> = { full: "Full backup", settings: "Settings and accounts" }
const size = (n: number) => n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} kB` : n < 1e9 ? `${(n / 1e6).toFixed(1)} MB` : `${(n / 1e9).toFixed(1)} GB`
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** Ask for the passkey unless it was used in the last few minutes, and then run fn. The server enforces the same rule. */
export function useFresh() {
  const { refresh } = useAuth()
  return async <T,>(fn: () => Promise<T>) => {
    if (!(await refresh()).mfa?.fresh) await confirmWithPasskey()
    return fn()
  }
}

/** A dialog with one form: shows an error from the server, and stops double clicks. */
function FormDialog({ title, description, children, action, busyText, onSubmit, onClose, disabled, destructive }: {
  title: string; description?: string; children: ReactNode; action: string; busyText?: string; onSubmit: () => Promise<void>; onClose: () => void; disabled?: boolean; destructive?: boolean
}) {
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit() {
    setErr(null); setBusy(true)
    try { await onSubmit() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader><DialogTitle>{title}</DialogTitle>{description && <DialogDescription>{description}</DialogDescription>}</DialogHeader>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); void submit() }}>
          <ErrorNote message={err} />
          {children}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>Close</Button>
            <Button type="submit" variant={destructive ? "destructive" : "default"} disabled={busy || disabled}>{busy ? busyText ?? "Working…" : action}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The field for a recovery key. It is not a password for the browser to remember. */
function KeyField({ value, onChange, keyId }: { value: string; onChange: (v: string) => void; keyId?: string | null }) {
  return (
    <div className="grid gap-2"><Label htmlFor="rk">Recovery key{keyId ? ` ${keyId}` : ""}</Label>
      <Textarea id="rk" rows={2} className="font-mono" value={value} maxLength={100} autoComplete="off" spellCheck={false} placeholder="14 groups of four characters" onChange={(e) => onChange(e.target.value)} /></div>
  )
}

// ------------------------------------------------------------------ the recovery key
/** Shows a new recovery key once, and then asks for it back. */
function NewKeyDialog({ made, onClose, onDone }: { made: { recovery_key: string; key_id: string }; onClose: () => void; onDone: () => Promise<void> }) {
  const [typed, setTyped] = useState(false)
  const [text, setText] = useState("")
  if (!typed) return (
    <FormDialog title="Save the recovery key" description="This is the only time it is shown. SISAL does not keep it, and without it no backup can ever be read."
      action="I have saved it" onSubmit={async () => setTyped(true)} onClose={onClose}>
      <div className="rounded-md border p-4 text-center" id="recovery-key">
        <div className="text-muted-foreground mb-2 text-xs">SISAL recovery key {made.key_id}</div>
        <div className="font-mono text-lg leading-8 font-semibold tracking-wide break-words">{made.recovery_key.replaceAll("-", " ")}</div>
      </div>
      <ul className="text-muted-foreground list-disc pl-5 text-sm">
        <li>Print it, and lock it in two places away from the server.</li>
        <li>Whoever has the key and a backup can read everything in it. Never keep them together.</li>
      </ul>
      <Button type="button" variant="outline" className="w-fit" onClick={() => window.print()}><Printer /> Print</Button>
      {createPortal(<div className="sisal-print sisal-print-plan"><section>
        <h1>SISAL recovery key {made.key_id}</h1>
        <p>Made {fmtDate(new Date().toISOString())}. Lock this paper away from the server and from the backups. Whoever has it and a backup can read everything in it, and without it no backup can be read.</p>
        <p style={{ marginTop: "10mm", font: "700 16pt/2 monospace" }}>{made.recovery_key.replaceAll("-", " ")}</p>
      </section></div>, document.body)}
    </FormDialog>
  )
  return (
    <FormDialog title="Type the recovery key" description="From the paper or the safe, to check that it was saved correctly." action="Confirm" disabled={!text.trim()}
      onSubmit={async () => { await api.post("/api/settings/backup/key/confirm", { recovery_key: text }); await onDone() }} onClose={onClose}>
      <KeyField value={text} onChange={setText} />
    </FormDialog>
  )
}

/** Which key is in use, and a new one that waits for a second admin. */
function KeySection({ d, reload, setError }: { d: Overview; reload: () => Promise<void>; setError: (e: string | null) => void }) {
  const [made, setMade] = useState<{ recovery_key: string; key_id: string } | null>(null)
  const fresh = useFresh()
  const w = d.waiting_key
  async function run(fn: () => Promise<unknown>) { setError(null); try { await fn(); await reload() } catch (e) { setError((e as Error).message) } }
  const make = () => run(async () => setMade(await fresh(() => api.post<{ recovery_key: string; key_id: string }>("/api/settings/backup/key"))))
  return (
    <Section title="Recovery key" description="Backups are encrypted with it. The server can make backups but not read them: that takes this key, which only you have."
      action={<Button variant={d.key || w ? "outline" : "default"} onClick={() => void make()}><KeyRound /> {d.key ? "Replace the key" : "Make a recovery key"}</Button>}>
      {d.key ? <p className="text-sm">In use: <span className="font-mono">{d.key.key_id}</span>, made by {d.key.by} on {fmtDate(d.key.at)} and approved by {d.key.approved_by}.
        <span className="text-muted-foreground"> A new key is only for new backups. Keep the old one as long as there are backups made with it.</span></p>
        : !w && <p className="text-sm">There is none yet, so no backups are made.</p>}
      {w && <Alert className="mt-4"><AlertDescription>
        <p>{w.saved ? <>The new key <span className="font-mono">{w.key_id}</span>, made by {w.by}, waits for another admin until {fmtTime(w.until)}.</> : <>{w.mine ? "You have" : `${w.by} has`} made a key but not confirmed it. {w.mine && "If you did not save it, make a new one."}</>}</p>
        {w.saved && !w.mine && <p>Ask {w.by}, in person or by phone, if they made it. Whoever has the key can read every backup from now on.</p>}
        <div className="mt-2 flex gap-2">
          {w.saved && !w.mine && <Button size="sm" onClick={() => void run(() => fresh(() => api.post("/api/settings/backup/key/approve", { key_id: w.key_id })))}><ShieldCheck /> Approve</Button>}
          <Button size="sm" variant="outline" onClick={() => void run(() => api.post("/api/settings/backup/key/drop"))}>Drop it</Button>
        </div>
      </AlertDescription></Alert>}
      {made && <NewKeyDialog made={made} onClose={() => { setMade(null); void reload() }} onDone={async () => { setMade(null); await reload() }} />}
    </Section>
  )
}

// ------------------------------------------------------------------ the schedules
/** One kind of backup: what it has, when it is made, and a button to make one now. */
function PlanSection({ scope, d, reload }: { scope: Scope; d: Overview; reload: () => Promise<void> }) {
  const p = d.plans[scope]
  const [f, setF] = useState(p)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const ready = !!d.key && !d.folder_problem
  const newest = d.files.find((x) => x.scope === scope && !x.problem)
  async function run(fn: () => Promise<unknown>, text: string) {
    setBusy(true); setMsg(null)
    try { await fn(); setMsg({ ok: true, text }) } catch (e) { setMsg({ ok: false, text: (e as Error).message }) }
    await reload(); setBusy(false)
  }
  const id = (k: string) => `${scope}-${k}`
  return (
    <Section title={p.title} description={HAS[scope]}
      action={<Button variant="outline" disabled={!ready || busy} onClick={() => void run(() => api.post("/api/settings/backup/run", { scope }), "The backup is made and checked.")}><Play /> Back up now</Button>}>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
        {p.error ? <StatusBadge status="fail" label="Failed" /> : p.late ? <StatusBadge status="fail" label="Late" /> : !p.on ? <StatusBadge status="warn" label="Schedule off" /> : newest ? <StatusBadge status="pass" label="Working" /> : <StatusBadge status="info" label="None yet" />}
        <span className="text-muted-foreground">
          {p.error && `${fmtTime(p.error.at)}: ${p.error.error}. `}{newest?.made_at && `Latest ${fmtTime(newest.made_at)}. `}{p.next && ready && `Next ${fmtTime(p.next)}.`}</span>
      </div>
      <div className="grid gap-4">
        <div className="flex items-center gap-2"><Switch id={id("on")} checked={f.on} onCheckedChange={(on) => setF({ ...f, on })} /><Label htmlFor={id("on")}>Back up on a schedule</Label></div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="grid gap-2"><Label>How often</Label>
            <Select value={f.every} onValueChange={(every) => setF({ ...f, every })}><SelectTrigger className="w-full" aria-label={`How often, ${p.title}`}><SelectValue /></SelectTrigger>
              <SelectContent>{Object.entries(EVERY).map(([k, v]) => <SelectItem key={k} value={k}>{v}</SelectItem>)}</SelectContent></Select></div>
          {f.every === "week" && <div className="grid gap-2"><Label>Day</Label>
            <Select value={String(f.weekday)} onValueChange={(v) => setF({ ...f, weekday: Number(v) })}><SelectTrigger className="w-full" aria-label={`Day, ${p.title}`}><SelectValue /></SelectTrigger>
              <SelectContent>{DAYS.map((v, i) => <SelectItem key={v} value={String(i)}>{v}</SelectItem>)}</SelectContent></Select></div>}
          <div className="grid gap-2"><Label htmlFor={id("at")}>{f.every.endsWith("h") ? "Starting at" : "At"}</Label><Input id={id("at")} type="time" value={f.at} onChange={(e) => setF({ ...f, at: e.target.value })} /></div>
          <div className="grid gap-2"><Label htmlFor={id("keep")}>Keep for, days</Label><Input id={id("keep")} type="number" min={7} max={365} value={f.keep_days} onChange={(e) => setF({ ...f, keep_days: Number(e.target.value) })} /></div>
        </div>
        <p className="text-muted-foreground text-xs">Swedish time. A new number of days counts for new backups; the date for the others stands in the signed file. The newest is never deleted.</p>
        <div className="flex items-center gap-3">
          <Button disabled={busy} onClick={() => void run(() => api.post("/api/settings/backup/plan", { scope, on: f.on, every: f.every, at: f.at, weekday: f.weekday, keep_days: f.keep_days }), "Saved.")}><Save /> Save</Button>
          {msg && <p role="status" className={msg.ok ? "text-muted-foreground text-sm" : "text-destructive text-sm"}>{msg.text}</p>}
        </div>
      </div>
    </Section>
  )
}

// ------------------------------------------------------------------ restore
/** What a restore does, in words. */
function Effects({ s }: { s: Summary }) {
  const full = s.scope === "full"
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm">
      {full ? <li>{count(s.people!, "person", "people")} and {count(s.cards!, "card", "cards")} as they were {fmtTime(s.made_at)}.</li>
        : <li>The settings as they were {fmtTime(s.made_at)}. People, cards and access stay as they are now.</li>}
      {full && <li className={s.cards_gone ? "text-destructive font-medium" : ""}>{s.cards_gone ? `${count(s.cards_gone, "card", "cards")} issued since then will stop working.` : "No cards have been issued since then."}</li>}
      {!!s.people_gone && <li className="text-destructive font-medium">{count(s.people_gone, "person", "people")} added since then will be gone.</li>}
      <li>{s.kept_stopped ? `${count(s.kept_stopped, "thing", "things")} stopped since then stay stopped: ended cards, blocks, access or keys.` : "Cards, blocks and keys that are stopped now stay stopped."}</li>
      {!!s.guests_left_out && <li>{count(s.guests_left_out, "guest", "guests")} deleted since then stay deleted.</li>}
      <li>{s.accounts_too ? `Sign-in methods and admin rights go back for ${count(s.accounts_back, "account", "accounts")}.` : s.accounts_back ? `${count(s.accounts_back, "missing account comes", "missing accounts come")} back. The others keep the sign-in methods and rights they have now.` : "Everybody keeps the sign-in methods and admin rights they have now."}
        {!!s.accounts_since && ` ${count(s.accounts_since, "account", "accounts")} that ${s.accounts_since === 1 ? "is" : "are"} not in the backup stay${s.accounts_since === 1 ? "s" : ""}.`}</li>
      <li>The security log and the door log are not turned back.</li>
    </ul>
  )
}

/** Open a backup with the recovery key and show what a restore would do. Changes nothing. */
function TestDialog({ file, onClose }: { file: File; onClose: () => void }) {
  const [text, setText] = useState("")
  const [res, setRes] = useState<Summary | null>(null)
  return (
    <FormDialog title="Test this backup" description={`${TITLE[file.scope]}, ${fmtTime(file.made_at!)}. It is decrypted and read, and nothing is changed.`} action="Test" busyText="Reading…" disabled={!text.trim()}
      onSubmit={async () => { setRes(null); setRes(await api.post<Summary>("/api/settings/backup/test", { file: file.id, recovery_key: text })); setText("") }} onClose={onClose}>
      <KeyField value={text} onChange={setText} keyId={file.key_id} />
      {res && <Alert><AlertDescription><p className="text-foreground font-medium">The key works and the backup is whole. A restore now would give:</p><Effects s={res} /></AlertDescription></Alert>}
    </FormDialog>
  )
}

/** Ask for a restore. Somebody else carries it out. */
function AskDialog({ file, onClose, onDone }: { file: File; onClose: () => void; onDone: () => Promise<void> }) {
  const [reason, setReason] = useState("")
  const [too, setToo] = useState(false)
  const fresh = useFresh()
  return (
    <FormDialog title="Ask for a restore" description={`${TITLE[file.scope]}, ${fmtTime(file.made_at!)}. Another admin with the setup right for every site carries it out, with the recovery key ${file.key_id}.`}
      action="Ask" disabled={reason.trim().length < 10} onClose={onClose}
      onSubmit={async () => { await fresh(() => api.post("/api/settings/backup/restore", { file: file.id, reason, accounts_too: too })); await onDone() }}>
      <div className="grid gap-2"><Label htmlFor="why">Reason</Label><Textarea id="why" rows={2} maxLength={300} value={reason} placeholder="What went wrong, and when" onChange={(e) => setReason(e.target.value)} /></div>
      <div className="flex items-start gap-3"><Switch id="too" checked={too} onCheckedChange={setToo} />
        <div><Label htmlFor="too">Also put back sign-in methods and admin rights</Label>
          <p className="text-muted-foreground mt-1 text-xs">Normally off. When on, a password, passkey or admin right that has been removed since then works again, a stolen one too.</p></div></div>
    </FormDialog>
  )
}

/** The second admin's part. Everybody is signed out at the end, so the result is shown before the page asks for a new sign-in. */
function RunDialog({ q, onClose, onDone }: { q: Restore; onClose: () => void; onDone: () => void }) {
  const [text, setText] = useState("")
  const [res, setRes] = useState<Summary | null>(null)
  const [done, setDone] = useState(false)
  const fresh = useFresh()
  if (done && res) return (
    <FormDialog title="The backup is restored" description="Everybody has been signed out, you too. The state before is saved as a full backup." action="Sign in again" onSubmit={async () => onDone()} onClose={onDone}><Effects s={res} /></FormDialog>
  )
  return (
    <FormDialog title={res ? "Restore now?" : "Carry out the restore"} description={`${TITLE[q.scope]}, ${fmtTime(q.made_at)}. Asked for by ${q.by}: ${q.reason}`} onClose={onClose} disabled={!text.trim()}
      action={res ? "Restore" : "Next"} busyText={res ? "Restoring…" : "Reading…"} destructive={!!res}
      onSubmit={async () => {
        if (!res) return setRes(await api.post<Summary>("/api/settings/backup/test", { file: q.file, recovery_key: text, accounts_too: q.accounts_too }))
        setRes(await fresh(() => api.post<Summary>(`/api/settings/backup/restore/${q.id}/run`, { recovery_key: text })))
        setText(""); setDone(true)
      }}>
      {res ? <><Effects s={res} /><p className="text-sm">A full backup is made first, so that this can be undone. Then everybody is signed out.</p></> : <KeyField value={text} onChange={setText} keyId={q.key_id} />}
    </FormDialog>
  )
}

// ------------------------------------------------------------------ the page
export function BackupPage() {
  const { data: d, error, reload } = useApi<Overview>("/api/settings/backup")
  const { refresh } = useAuth()
  const [err, setErr] = useState<string | null>(null)
  const [test, setTest] = useState<File | null>(null)
  const [ask, setAsk] = useState<File | null>(null)
  const [run, setRun] = useState<Restore | null>(null)
  if (!d) return error ? <ErrorNote message={error} /> : <Loading />
  const q = d.restore
  return (
    <>
      <PageHeader title="Backup" description="Encrypted backups on a schedule, and restore. Making a key and restoring always take two admins." />
      <ErrorNote message={err} />
      <div className="grid gap-6">
        {d.folder_problem && <Alert variant="destructive"><AlertDescription>{d.folder_problem}. No backups can be made until the folder is set up on the server.</AlertDescription></Alert>}
        {q && <Section title="A restore is waiting" description={`${TITLE[q.scope]} from ${fmtTime(q.made_at)}, asked for by ${q.by}. It waits until ${fmtTime(q.until)}.`}>
          <p className="text-sm">{q.reason}</p>
          {q.accounts_too && <p className="text-destructive mt-2 text-sm font-medium">Sign-in methods and admin rights go back too.</p>}
          <div className="mt-4 flex items-center gap-2">
            {q.mine ? <span className="text-muted-foreground text-sm">Another admin must carry it out.</span> : <Button onClick={() => setRun(q)}><History /> Carry out</Button>}
            <Button variant="outline" onClick={() => void api.post(`/api/settings/backup/restore/${q.id}/drop`).then(reload, (e: Error) => setErr(e.message))}>Drop it</Button>
          </div>
        </Section>}
        <KeySection d={d} reload={reload} setError={setErr} />
        <div className="grid items-start gap-6 xl:grid-cols-2">
          {(["full", "settings"] as const).map((s) => <PlanSection key={s + JSON.stringify([d.plans[s].on, d.plans[s].every])} scope={s} d={d} reload={reload} />)}
        </div>
        <Section title="Backups" description={d.folder ? `In ${d.folder} on the server. Keep copies on another server or offline: whoever takes over this one can delete the files.` : undefined}>
          {!d.files.length ? <Empty>No backups yet.</Empty> : <Table>
            <TableHeader><TableRow><TableHead>Made</TableHead><TableHead>Contents</TableHead><TableHead>Why</TableHead><TableHead>Kept until</TableHead><TableHead>Key</TableHead><TableHead className="text-right">Size</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>{d.files.map((x) => (
              <TableRow key={x.name}>
                <TableCell className="font-medium whitespace-nowrap"><Archive className="text-muted-foreground mr-2 inline size-4" />{x.made_at ? fmtTime(x.made_at) : x.name.slice(0, 30)}</TableCell>
                <TableCell>{TITLE[x.scope]}</TableCell>
                {x.problem ? <TableCell colSpan={3} className="whitespace-normal"><StatusBadge status="fail" label="Cannot be used" /> <span className="text-sm">{x.problem}</span></TableCell> : <>
                  <TableCell>{KIND[x.kind!]}{x.by !== "system" && <span className="text-muted-foreground text-xs"> {x.by}</span>}</TableCell>
                  <TableCell>{fmtDate(x.keep_until!)}</TableCell>
                  <TableCell className="font-mono text-xs">{x.key_id}</TableCell></>}
                <TableCell className="text-right tabular-nums">{size(x.size)}</TableCell>
                <TableCell className="text-right whitespace-nowrap">{!x.problem && <>
                  <Button size="sm" variant="ghost" onClick={() => setTest(x)}><TestTube2 /> Test</Button>
                  <Button size="icon" variant="ghost" asChild><a href={`/api/settings/backup/files/${x.id}`} download aria-label="Download" title="Download"><Download /></a></Button>
                  <Button size="sm" variant="outline" disabled={!!q} onClick={() => setAsk(x)}><History /> Restore</Button></>}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>}
        </Section>
      </div>
      {test && <TestDialog file={test} onClose={() => setTest(null)} />}
      {ask && <AskDialog file={ask} onClose={() => setAsk(null)} onDone={async () => { setAsk(null); await reload() }} />}
      {run && <RunDialog q={run} onClose={() => setRun(null)} onDone={() => { setRun(null); void refresh() }} />}
    </>
  )
}
