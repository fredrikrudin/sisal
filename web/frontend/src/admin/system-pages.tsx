/** Settings pages for the installation: database (read only), e-mail, and the installation check. Server side: install.py. */

import { useEffect, useState } from "react"
import { Mail, PlayCircle, Save, Send } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"

/** One row of the installation check, as made by _check() in install.py. */
export type Check = { id: string; area: string; title: string; status: "pass" | "warn" | "fail" | "info"; detail: string; fix: string }
const statusText = { pass: "Pass", warn: "Warning", fail: "Fail", info: "Info" }

export function CheckTable({ checks }: { checks: Check[] }) {
  return (
    <Card className="py-0"><Table>
      <TableHeader><TableRow><TableHead>Area</TableHead><TableHead>Check</TableHead><TableHead>Result</TableHead><TableHead>Details</TableHead></TableRow></TableHeader>
      <TableBody>{checks.map((c) => (
        <TableRow key={c.id + c.title}>
          <TableCell className="text-muted-foreground align-top">{c.area}</TableCell>
          <TableCell className="align-top font-medium">{c.title}</TableCell>
          <TableCell className="align-top"><StatusBadge status={c.status} label={statusText[c.status]} /></TableCell>
          <TableCell className="align-top text-sm whitespace-normal">{c.detail}{c.fix && <div className="text-muted-foreground text-xs">{c.fix}</div>}</TableCell>
        </TableRow>
      ))}</TableBody>
    </Table></Card>
  )
}

type FileState = { path: string | null; exists: boolean; mode?: string; too_open?: boolean }
type Db = { in_use: boolean; mode: string; host: string; port: number; name: string; user_portal: string; user_admin: string; auth: string
  sslmode: string; tls_min: string; ca_file: FileState; cert_file: FileState; key_file: FileState; password_file: FileState; cert_expires: string | null }

/** One file the database connection needs: its path, whether it exists, and its permissions. */
function FileRow({ label, f }: { label: string; f: FileState }) {
  return (
    <TableRow><TableCell className="text-muted-foreground">{label}</TableCell>
      <TableCell className="font-mono text-xs">{f.path ?? "not set"}</TableCell>
      <TableCell className="text-right">{f.path ? <StatusBadge status={!f.exists || f.too_open ? "fail" : "pass"} label={!f.exists ? "Missing" : f.too_open ? `Too open ${f.mode}` : "Found"} /> : null}</TableCell></TableRow>
  )
}

/** Read only: the connection is set in the service environment, so nobody can repoint the app from a browser. */
export function DatabasePage() {
  const { data, error } = useApi<Db>("/api/settings/database")
  const [res, setRes] = useState<Check[] | null>(null)
  const [busy, setBusy] = useState(false)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function test() { setBusy(true); try { setRes(await api.post<Check[]>("/api/settings/database/test")) } finally { setBusy(false) } }
  return (
    <>
      <PageHeader title="Database" description="PostgreSQL connection for the two app logins. Always TLS 1.3 with the server certificate verified (verify-full)." />
      <div className="grid gap-6">
        <Alert variant={data.in_use ? "default" : "destructive"}><AlertDescription>
          {data.in_use ? "In use: this installation stores everything in PostgreSQL."
            : "Not in use: this installation runs in demo mode with sample data in memory. Nothing is saved to a database yet. You can still test the connection below."}
        </AlertDescription></Alert>
        <Section title="Connection" description="Set in the service environment (SISAL_DB_* in systemd), not here. A page that could change it could send the data elsewhere."
          action={<Button onClick={() => void test()} disabled={busy}><PlayCircle /> {busy ? "Testing…" : "Test connection"}</Button>}>
          <Table><TableBody>
            <TableRow><TableCell className="text-muted-foreground">Server</TableCell><TableCell className="font-mono text-xs">{data.host}:{data.port}/{data.name}</TableCell><TableCell /></TableRow>
            <TableRow><TableCell className="text-muted-foreground">Logins</TableCell><TableCell className="font-mono text-xs">{data.user_portal} (app_user), {data.user_admin} (app_admin)</TableCell><TableCell /></TableRow>
            <TableRow><TableCell className="text-muted-foreground">Encryption</TableCell><TableCell>{data.sslmode}, at least {data.tls_min}</TableCell><TableCell /></TableRow>
            <TableRow><TableCell className="text-muted-foreground">Signs in with</TableCell><TableCell>{data.auth}{data.cert_expires && `, certificate valid to ${data.cert_expires.slice(0, 10)}`}</TableCell><TableCell /></TableRow>
            <FileRow label="CA certificate" f={data.ca_file} />
            <FileRow label="Client certificate" f={data.cert_file} />
            <FileRow label="Client key" f={data.key_file} />
            <FileRow label="Password file" f={data.password_file} />
          </TableBody></Table>
        </Section>
        {res && <CheckTable checks={res} />}
      </div>
    </>
  )
}

type Smtp = { host: string | null; port: number; security: "starttls" | "tls"; username: string | null; from_addr: string | null; from_name: string | null; password_set: boolean; uses_default: boolean }

/** Mail servers: the default, and for each site its own or the default. */
export function SmtpPage() {
  const { data: sites, error, reload } = useApi<{ site: string; own: boolean }[]>("/api/settings/smtp/sites")
  const { me } = useAuth()
  const every = !!me?.account?.every_site               // the default server belongs to every site
  const [chosen, setSite] = useState<string | null>(null)
  if (!sites) return error ? <ErrorNote message={error} /> : <Loading />
  const site = chosen ?? (every ? "" : sites[0]?.site ?? "")
  return (
    <>
      <PageHeader title="E-mail (SMTP)" description="Sends tickets to guests, and a notice to the person they visit. Mail always goes over TLS with a verified certificate." />
      <div className="mb-6 grid max-w-sm gap-2">
        <Label>Settings for</Label>
        <Select value={site || "default"} onValueChange={(v) => setSite(v === "default" ? "" : v)}>
          <SelectTrigger className="w-full" aria-label="Settings for"><SelectValue /></SelectTrigger>
          <SelectContent>
            {every && <SelectItem value="default">Default server</SelectItem>}
            {sites.map((s) => <SelectItem key={s.site} value={s.site}>{s.site}: {s.own ? "own server" : "uses the default"}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      <SmtpForm key={site} site={site || null} onChanged={() => void reload()} />
    </>
  )
}

/** One server. The saved password never comes back from the server; an empty field keeps it. */
function SmtpForm({ site, onChanged }: { site: string | null; onChanged: () => void }) {
  const { data, error, reload } = useApi<Smtp>("/api/settings/smtp" + (site ? `?site=${encodeURIComponent(site)}` : ""))
  const [own, setOwn] = useState(false)          // chose a server of its own, but has not saved it yet
  const [f, setF] = useState<Smtp | null>(null)
  const [pw, setPw] = useState("")
  const [to, setTo] = useState("")
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [res, setRes] = useState<Check | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (data) setF(data.uses_default ? { ...data, host: "", username: "", password_set: false } : data) }, [data])
  if (!data || !f) return error ? <ErrorNote message={error} /> : <Loading />
  const cur = f
  const usesDefault = data.uses_default && !own
  async function choose(useDefault: boolean) {
    setMsg(null); setRes(null)
    if (!useDefault) return setOwn(true)
    setOwn(false)
    if (cur && data && !data.uses_default)
      try { await api.post("/api/settings/smtp/use-default", { site }); await reload(); onChanged() } catch (e) { setMsg({ ok: false, text: (e as Error).message }) }
  }
  const set = (k: keyof Smtp, v: string | number) => setF({ ...cur, [k]: v })
  async function save(clear = false) {
    setMsg(null)
    try {
      await api.post("/api/settings/smtp", { ...cur, site, host: cur.host || null, username: cur.username || null, password: pw || null, clear_password: clear })
      setPw(""); setMsg({ ok: true, text: clear ? "Password removed." : "Saved." }); setOwn(false); await reload(); onChanged()
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) }
  }
  async function test(withMail: boolean) {
    setBusy(true); setRes(null)
    try { setRes(await api.post<Check>("/api/settings/smtp/test", { to: withMail ? to : null, site })) }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  return (
    <>
      <div className="grid gap-6">
        {site && <Section title={site} description={usesDefault ? `Mail from ${site} goes through the default server${data.host ? `, ${data.host}` : ", which is not set up"}.` : `Mail from ${site} goes through a server of its own.`}
          action={<label className="flex items-center gap-3 text-sm">Use the default server <Switch checked={usesDefault} onCheckedChange={(v) => void choose(v)} /></label>}>
          {!usesDefault && !data.uses_default && <p className="text-muted-foreground text-sm">Going back to the default deletes this site's own settings and password.</p>}
          {usesDefault && msg && <p role="status" className="text-destructive text-sm">{msg.text}</p>}
        </Section>}
        {!usesDefault && <Section title="Server">
          <div className="grid max-w-2xl gap-4 sm:grid-cols-2">
            <div className="grid gap-2 sm:col-span-2"><Label htmlFor="sh">Server</Label><Input id="sh" value={f.host ?? ""} placeholder="smtp.example.se" onChange={(e) => set("host", e.target.value)} /></div>
            <div className="grid gap-2"><Label htmlFor="sp">Port</Label><Input id="sp" type="number" min={1} max={65535} value={f.port} onChange={(e) => set("port", Number(e.target.value))} /></div>
            <div className="grid gap-2"><Label>Encryption</Label>
              <Select value={f.security} onValueChange={(v) => setF({ ...f, security: v as Smtp["security"], port: v === "tls" ? 465 : 587 })}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="starttls">STARTTLS (port 587)</SelectItem><SelectItem value="tls">TLS from the start (port 465)</SelectItem></SelectContent>
              </Select></div>
            <div className="grid gap-2"><Label htmlFor="su">User name</Label><Input id="su" value={f.username ?? ""} autoComplete="off" onChange={(e) => set("username", e.target.value)} /></div>
            <div className="grid gap-2"><Label htmlFor="spw">Password</Label>
              <Input id="spw" type="password" value={pw} autoComplete="new-password" placeholder={data.password_set ? "Saved. Type to replace" : "Not set"} onChange={(e) => setPw(e.target.value)} />
              {data.password_set && <button className="text-muted-foreground justify-self-start text-xs underline" onClick={() => void save(true)}>Remove the saved password</button>}</div>
            <div className="grid gap-2"><Label htmlFor="sf">Sender address</Label><Input id="sf" type="email" value={f.from_addr ?? ""} placeholder="sisal@example.se" onChange={(e) => set("from_addr", e.target.value)} /></div>
            <div className="grid gap-2"><Label htmlFor="sn">Sender name</Label><Input id="sn" value={f.from_name ?? ""} onChange={(e) => set("from_name", e.target.value)} /></div>
          </div>
          <p className="text-muted-foreground mt-3 text-xs">The password is encrypted with the data key and never shown again, not even to you.</p>
          {msg && <p role="status" className={msg.ok ? "text-muted-foreground mt-2 text-sm" : "text-destructive mt-2 text-sm"}>{msg.text}</p>}
          <div className="mt-4"><Button onClick={() => void save()}><Save /> Save</Button></div>
        </Section>}
        <Section title="Test" description="Connects, checks the certificate, signs in, and can send one test mail.">
          <div className="flex max-w-2xl flex-wrap items-end gap-2">
            <Button variant="outline" disabled={busy || own || !data.host} onClick={() => void test(false)}><PlayCircle /> Test connection</Button>
            <div className="grid flex-1 gap-2"><Label htmlFor="st">Send a test mail to</Label><Input id="st" type="email" value={to} placeholder="you@example.se" onChange={(e) => setTo(e.target.value)} /></div>
            <Button variant="outline" disabled={busy || own || !data.host || !to} onClick={() => void test(true)}><Send /> Send</Button>
          </div>
          {busy && <p className="text-muted-foreground mt-3 text-sm"><Mail className="mr-1 inline size-4" />Testing…</p>}
          {res && <div className="mt-4"><CheckTable checks={[res]} /></div>}
        </Section>
      </div>
    </>
  )
}

/** All checks. The live run also connects to the database and the mail server. */
export function InstallCheckPage() {
  const [live, setLive] = useState(false)
  const { data, error, reload } = useApi<{ checks: Check[]; summary: Record<string, number>; live: boolean }>(`/api/settings/install-check?live=${live}`)
  return (
    <>
      <PageHeader title="Installation check" description="Checks this installation part by part. The live run also connects to the database and the mail server."
        actions={<div className="flex gap-2">
          <Button variant="outline" onClick={() => { if (live) void reload(); else setLive(true) }}><PlayCircle /> Run live check</Button></div>} />
      {!data ? (error ? <ErrorNote message={error} /> : <Loading />) : (
        <div className="grid gap-4">
          <div className="flex flex-wrap gap-2 text-sm">
            <StatusBadge status="pass" label={`${data.summary.pass} pass`} />
            <StatusBadge status="warn" label={`${data.summary.warn} warnings`} />
            <StatusBadge status="fail" label={`${data.summary.fail} fail`} />
            <span className="text-muted-foreground">{data.live ? "Live: connections tested" : "Settings only: no connections made"}</span>
          </div>
          <CheckTable checks={[...data.checks].sort((a, b) => ["fail", "warn", "info", "pass"].indexOf(a.status) - ["fail", "warn", "info", "pass"].indexOf(b.status))} />
        </div>
      )}
    </>
  )
}
