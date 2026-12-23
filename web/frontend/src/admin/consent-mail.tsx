/** Consent by replying to an e-mail: an option with an address and a mailbox of its own. Server side: replies.py. */

import { useEffect, useState } from "react"
import { Inbox, PlayCircle, Save } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, Section } from "@/shared/bits"
import { CheckTable, type Check } from "./system-pages"

type ReplyMail = {
  enabled: boolean; address: string | null; host: string | null; port: number; security: "tls" | "starttls"; username: string | null
  valid_days: number; password_set: boolean
  status: { checked_at: string | null; error: string | null; saved: number; unclear: number; automatic: number; other_sender: number; unknown: number }
}
const URL = "/api/settings/consent-mail"

/** The saved password never comes back from the server; an empty field keeps it. */
export function ConsentMailPage() {
  const { data, error, reload } = useApi<ReplyMail>(URL)
  const [f, setF] = useState<ReplyMail | null>(null)
  const [pw, setPw] = useState("")
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [res, setRes] = useState<Check | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (data) setF(data) }, [data])
  if (!data || !f) return error ? <ErrorNote message={error} /> : <Loading />
  const cur = f, s = data.status
  async function run(fn: () => Promise<unknown>, done?: string) {
    setBusy(true); setMsg(null); setRes(null)
    try { await fn(); if (done) setMsg({ ok: true, text: done }) } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  const save = (enabled: boolean, done: string) => run(async () => {
    await api.post(URL, { ...cur, enabled, address: cur.address || null, host: cur.host || null, username: cur.username || null, password: pw || null })
    setPw(""); await reload()
  }, done)
  return (
    <>
      <PageHeader title="Consent by e-mail" description="An option: card holders can answer the consent mail by replying to it. The link in the mail works as before." />
      <div className="grid gap-6">
        <Section title="Answer by reply" description={data.enabled ? `On. Replies to ${data.address} are read every two minutes.` : "Off. Fill in the mailbox below first."}
          action={<label className="flex items-center gap-3 text-sm">Allow replies <Switch checked={data.enabled} disabled={busy} onCheckedChange={(v) => void save(v, v ? "Turned on." : "Turned off.")} /></label>}>
          <ul className="text-muted-foreground list-disc space-y-1 pl-5 text-sm">
            <li>The mail has no name, card number or other personal data.</li>
            <li>Only a whole sentence such as "I consent to my personal data being processed" counts, one for each part. An unclear or automatic reply is never a yes.</li>
            <li>A reply counts only from the address the mail was sent to, with the reference in its subject.</li>
            <li>SISAL saves the answer and deletes the reply from the mailbox.</li>
          </ul>
          {msg && <p role="status" className={msg.ok ? "text-muted-foreground mt-3 text-sm" : "text-destructive mt-3 text-sm"}>{msg.text}</p>}
        </Section>
        <Section title="Address and mailbox" description="Use a mailbox for this only. SISAL reads it with IMAP, always over TLS.">
          <div className="grid max-w-2xl gap-4 sm:grid-cols-2">
            <div className="grid gap-2"><Label htmlFor="ca">Address for replies</Label><Input id="ca" type="email" value={f.address ?? ""} placeholder="consent@example.se" onChange={(e) => setF({ ...f, address: e.target.value })} /></div>
            <div className="grid gap-2"><Label htmlFor="cd">A yes counts for (days)</Label><Input id="cd" type="number" min={1} max={60} value={f.valid_days} onChange={(e) => setF({ ...f, valid_days: Number(e.target.value) })} /></div>
            <div className="grid gap-2 sm:col-span-2"><Label htmlFor="ch">Incoming mail server (IMAP)</Label><Input id="ch" value={f.host ?? ""} placeholder="imap.example.se" onChange={(e) => setF({ ...f, host: e.target.value })} /></div>
            <div className="grid gap-2"><Label>Encryption</Label>
              <Select value={f.security} onValueChange={(v) => setF({ ...f, security: v as ReplyMail["security"], port: v === "tls" ? 993 : 143 })}>
                <SelectTrigger className="w-full" aria-label="Encryption"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="tls">TLS from the start (port 993)</SelectItem><SelectItem value="starttls">STARTTLS (port 143)</SelectItem></SelectContent>
              </Select></div>
            <div className="grid gap-2"><Label htmlFor="cp">Port</Label><Input id="cp" type="number" min={1} max={65535} value={f.port} onChange={(e) => setF({ ...f, port: Number(e.target.value) })} /></div>
            <div className="grid gap-2"><Label htmlFor="cu">User name</Label><Input id="cu" value={f.username ?? ""} autoComplete="off" onChange={(e) => setF({ ...f, username: e.target.value })} /></div>
            <div className="grid gap-2"><Label htmlFor="cw">Password</Label><Input id="cw" type="password" value={pw} autoComplete="new-password" placeholder={data.password_set ? "Saved. Type to replace" : "Not set"} onChange={(e) => setPw(e.target.value)} /></div>
          </div>
          <p className="text-muted-foreground mt-3 text-xs">The password is encrypted with the data key and never shown again. Microsoft 365 does not accept a password for IMAP, so its mailboxes cannot be used yet.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button disabled={busy} onClick={() => void save(data.enabled, "Saved.")}><Save /> Save</Button>
            <Button variant="outline" disabled={busy || !data.host} onClick={() => void run(async () => setRes(await api.post<Check>(`${URL}/test`)))}><PlayCircle /> Test the saved mailbox</Button>
          </div>
          {res && <div className="mt-4"><CheckTable checks={[res]} /></div>}
        </Section>
        {data.enabled && <Section title="Replies since SISAL started" description={s.checked_at ? `Last read ${fmtTime(s.checked_at)}.` : "Not read yet."}
          action={<Button variant="outline" disabled={busy} onClick={() => void run(async () => { await api.post(`${URL}/check`); await reload() })}><Inbox /> Read now</Button>}>
          {s.error && <Alert variant="destructive" className="mb-3"><AlertDescription>{s.error}</AlertDescription></Alert>}
          <dl className="grid gap-3 text-sm sm:grid-cols-5">
            {([["Saved answers", s.saved], ["Unclear or too late", s.unclear], ["Automatic replies", s.automatic], ["From another address", s.other_sender], ["Wrong or old reference", s.unknown]] as const).map(([k, n]) =>
              <div key={k}><dt className="text-muted-foreground">{k}</dt><dd className="text-xl font-semibold">{n}</dd></div>)}
          </dl>
        </Section>}
      </div>
    </>
  )
}
