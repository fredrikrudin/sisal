/** The alarm by e-mail when a site is lost: an option, with one list for every site and one more for each site. Server side: site_alarm.py. */

import { useEffect, useState } from "react"
import { Save, Send } from "lucide-react"
import { Link } from "react-router"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, Section } from "@/shared/bits"

type Alarm = {
  site: string | null; enabled: boolean; recipients: string[]; after: "offline" | "down"; cards: boolean; back: boolean
  every_on: boolean; mail_ready: boolean
}
const URL = "/api/settings/site-alarm"
const TESTED: Record<string, string> = {
  sent: "The test is sent.", partly: "The mail server refused some of the addresses.", not_set_up: "E-mail is not set up, so nothing was sent.",
  failed: "The test could not be sent. See Sent e-mail for why.",
}

/** Which list: every site, or one of the admin's sites. */
export function SiteAlarmPage() {
  const { data: sites, error } = useApi<{ site: string }[]>("/api/settings/smtp/sites")
  const { me } = useAuth()
  const every = !!me?.account?.every_site               // the list about every site is for admins of every site
  const [chosen, setSite] = useState<string | null>(null)
  if (!sites) return error ? <ErrorNote message={error} /> : <Loading />
  const site = chosen ?? (every ? "" : sites[0]?.site ?? "")
  return (
    <>
      <PageHeader title="Site alarm by e-mail" description="A mail when a site server is lost. It is optional. The security log gets every alarm, whether this is on or off." />
      <div className="mb-6 grid max-w-sm gap-2">
        <Label>Alarm about</Label>
        <Select value={site || "every"} onValueChange={(v) => setSite(v === "every" ? "" : v)}>
          <SelectTrigger className="w-full" aria-label="Alarm about"><SelectValue /></SelectTrigger>
          <SelectContent>
            {every && <SelectItem value="every">Every site</SelectItem>}
            {sites.map((s) => <SelectItem key={s.site} value={s.site}>{s.site}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      <AlarmForm key={site} site={site || null} />
    </>
  )
}

/** One list. The switch saves at once, and so does the button with what is written. */
function AlarmForm({ site }: { site: string | null }) {
  const { data, error, reload } = useApi<Alarm>(URL + (site ? `?site=${encodeURIComponent(site)}` : ""))
  const [f, setF] = useState<Alarm | null>(null)
  const [to, setTo] = useState("")
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (data) { setF(data); setTo(data.recipients.join("\n")) } }, [data])
  if (!data || !f) return error ? <ErrorNote message={error} /> : <Loading />
  const cur = f

  async function run(work: () => Promise<{ ok: boolean; text: string }>) {
    setBusy(true); setMsg(null)
    try { setMsg(await work()) } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  const save = (enabled: boolean, text: string) => run(async () => {
    await api.post(URL, { site, enabled, recipients: to.split(/[\s,;]+/).filter(Boolean), after: cur.after, cards: cur.cards, back: cur.back })
    await reload()
    return { ok: true, text }
  })
  const test = () => run(async () => {
    const { status } = await api.post<{ status: string }>(URL + "/test", { site })
    return { ok: status === "sent", text: TESTED[status] ?? status }
  })
  return (
    <div className="grid gap-6">
      {!data.mail_ready && <Alert variant="destructive"><AlertDescription><span>E-mail is not set up, so nothing can be sent. <Link className="underline" to="/settings/smtp">Set the server and test it</Link></span></AlertDescription></Alert>}
      <Section title={site ?? "Every site"}
        description={site ? `Those who look after ${site}. The list about every site is ${data.every_on ? "on, and is told as well" : "off"}.` : "Those who look after all sites. A site can have a list of its own too."}
        action={<label className="flex items-center gap-3 text-sm">Send the alarm <Switch checked={data.enabled} disabled={busy} onCheckedChange={(v) => void save(v, v ? "Turned on." : "Turned off. The addresses are kept.")} /></label>}>
        <div className="grid max-w-2xl gap-5">
          <div className="grid gap-2">
            <Label htmlFor="sa-to">Send to</Label>
            <Textarea id="sa-to" rows={3} value={to} placeholder={"duty@example.se\nguard@example.se"} onChange={(e) => setTo(e.target.value)} />
            <p className="text-muted-foreground text-xs">One address on each line, at most 10. They are stored encrypted, and are never in a log.</p>
          </div>
          <div className="grid max-w-sm gap-2">
            <Label>When a site has had no contact for</Label>
            <Select value={f.after} onValueChange={(v) => setF({ ...f, after: v as Alarm["after"] })}>
              <SelectTrigger className="w-full" aria-label="When a site has had no contact for"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="offline">15 minutes, and again after 4 hours</SelectItem><SelectItem value="down">4 hours</SelectItem></SelectContent>
            </Select>
          </div>
          <Label className="flex items-center gap-3 font-normal"><Switch checked={f.cards} onCheckedChange={(v) => setF({ ...f, cards: v })} /> When a stopped card can still open doors at a site without contact</Label>
          <Label className="flex items-center gap-3 font-normal"><Switch checked={f.back} onCheckedChange={(v) => setF({ ...f, back: v })} /> When a site is back</Label>
        </div>
        <p className="text-muted-foreground mt-4 text-xs">A planned outage sends no mail about the site. The mail names no person and no card.</p>
        {msg && <p role="status" className={msg.ok ? "text-muted-foreground mt-3 text-sm" : "text-destructive mt-3 text-sm"}>{msg.text}</p>}
        <div className="mt-4 flex flex-wrap gap-2">
          <Button disabled={busy} onClick={() => void save(data.enabled, "Saved.")}><Save /> Save</Button>
          <Button variant="outline" disabled={busy || !data.recipients.length || !data.mail_ready} onClick={() => void test()}><Send /> Send a test to the saved addresses</Button>
        </div>
      </Section>
    </div>
  )
}
