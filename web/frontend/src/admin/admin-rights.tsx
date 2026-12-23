/** Admin rights: who is an admin, at which sites and until when. The rules are in sisal_web/sites.py: a second person confirms
 *  everything new or wider, nobody handles their own right, and nobody gives rights at a site that they do not have. */

import { useEffect, useState } from "react"
import { Check, Pencil, Plus, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { Pick } from "./issue"
import { useAll, type All, type Right } from "./settings-pages"
import { Field, FormDialog } from "./sites"

type Candidate = { id: number; name: string; home_site: string }

/** Give a new right, or change an existing one (right). */
function RightDialog({ data, right, onClose, onDone }: { data: All; right: Right | null; onClose: () => void; onDone: (r: Right) => void }) {
  const [text, setText] = useState("")
  const [q, setQ] = useState("")
  const [who, setWho] = useState<Candidate | null>(null)
  const [username, setUsername] = useState(right?.account ?? "adm-")
  const [role, setRole] = useState<string>(right?.role ?? "admin")
  const [setup, setSetup] = useState(right?.setup ?? false)
  const [every, setEvery] = useState(right ? right.sites === null : false)
  const [sites, setSites] = useState<string[]>(right?.sites ?? (data.my_sites.length === 1 ? data.my_sites : []))
  const [days, setDays] = useState(180)
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 250); return () => clearTimeout(t) }, [text])
  const { data: found } = useApi<Candidate[]>(!right && !who && q.length >= 2 ? `/api/settings/admin-candidates?q=${encodeURIComponent(q)}` : null)
  return (
    <FormDialog title={right ? `Change ${right.account}` : "Give admin rights"} label={right ? "Save" : "Give right"} onClose={onClose}
      description={right ? "Fewer rights count at once. Anything wider or longer waits until a second person confirms it."
        : "The account cannot be used until a second person has confirmed the right. After that, give an enrolment code on the person's page."}
      ok={(!!right || !!who) && username.length >= 6 && (every || sites.length > 0) && days >= 1 && days <= 365}
      save={async () => onDone(await api.post<Right>("/api/settings/admin-rights",
        { username, person_id: who?.id, role, setup: setup && role === "admin", sites: every ? null : sites, days }))}>
      {!right && (
        <div className="grid gap-2">
          <Label htmlFor="rwho">Employee</Label>
          <div className="flex gap-2">
            <Input id="rwho" value={who ? `${who.name}, ${who.home_site}` : text} readOnly={!!who} placeholder="Type a name" autoComplete="off" onChange={(e) => setText(e.target.value)} />
            {who && <Button type="button" variant="outline" size="icon" aria-label="Choose someone else" onClick={() => setWho(null)}><X /></Button>}
          </div>
          {!who && found && (found.length
            ? <div className="flex flex-wrap gap-2">{found.slice(0, 6).map((p) => <Button key={p.id} type="button" variant="secondary" size="sm"
                onClick={() => { setWho(p); if (username === "adm-") setUsername("adm-" + p.name.split(" ")[0].normalize("NFD").toLowerCase().replace(/[^a-z0-9]/g, "")) }}>{p.name}</Button>)}</div>
            : <p className="text-muted-foreground text-sm">Nobody found who can get an admin account from you.</p>)}
        </div>
      )}
      {!right && <Field id="ruser" label="User name" value={username} onChange={(v) => setUsername(v.toLowerCase())} max={34} />}
      <Pick label="Role" value={role} onChange={setRole} items={[["admin", "Admin"], ["issuer", "Issuer (guard or helpdesk)"]]} />
      {role === "admin" && <label className="flex items-center gap-3 text-sm"><Switch checked={setup} onCheckedChange={setSetup} /> May change settings and give admin rights</label>}
      <fieldset className="grid gap-2 rounded-md border p-3">
        <legend className="px-1 text-sm font-medium">Works at</legend>
        {data.every_site && <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="accent-primary size-4" checked={every} onChange={(e) => setEvery(e.target.checked)} />Every site, also new ones</label>}
        {!every && data.my_sites.map((s) => (
          <label key={s} className="flex items-center gap-2 text-sm">
            <input type="checkbox" className="accent-primary size-4" checked={sites.includes(s)}
              onChange={(e) => setSites(e.target.checked ? [...sites, s] : sites.filter((x) => x !== s))} />{s}
          </label>
        ))}
      </fieldset>
      <div className="grid gap-2"><Label htmlFor="rdays">Ends after, days (1 to 365)</Label>
        <Input id="rdays" type="number" min={1} max={365} value={days} onChange={(e) => setDays(Number(e.target.value))} /></div>
    </FormDialog>
  )
}

const STATUS = { active: "active", waiting: "pending", ended: "ended" } as const

/** Every right this admin may see, and emergency sign-ins to review. */
export function AdminRights() {
  const { data, error, reload } = useAll()
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [form, setForm] = useState<{ right: Right | null } | null>(null)
  const [end, setEnd] = useState<Right | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function run(path: string) {
    setErr(null); setNote(null)
    try { await api.post(path); await reload() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Admin rights" description="An admin works with every site, or only with some. A new right starts when a second person confirms it, and every right ends by itself."
        actions={<Button onClick={() => { setNote(null); setForm({ right: null }) }}><Plus /> Give admin rights</Button>} />
      <ErrorNote message={err} />
      {note && <p className="text-success mb-4 text-sm">{note}</p>}
      <div className="grid gap-6">
        <Card className="py-0"><Table>
          <TableHeader><TableRow><TableHead>Account</TableHead><TableHead>Role</TableHead><TableHead>Works at</TableHead><TableHead>Ends</TableHead><TableHead>Given and confirmed by</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>{data.admin_rights.map((r) => (
            <TableRow key={r.id} className={r.status === "ended" ? "opacity-50" : ""}>
              <TableCell><span className="font-medium">{r.person ?? "–"}</span><div className="text-muted-foreground font-mono text-xs">{r.account}</div></TableCell>
              <TableCell>{r.role === "issuer" ? "Issuer" : "Admin"}{r.setup && <div className="text-muted-foreground text-xs">with settings</div>}</TableCell>
              <TableCell className="whitespace-normal">{r.sites ? r.sites.map((s) => <Badge key={s} variant="secondary" className="mr-1">{s}</Badge>) : "Every site"}</TableCell>
              <TableCell>{r.valid_to}</TableCell>
              <TableCell className="font-mono text-xs">{r.given_by}<div>{r.confirmed_by ?? ""}</div></TableCell>
              <TableCell><StatusBadge status={STATUS[r.status]} label={r.status === "waiting" ? "Waits for a second person" : r.status === "ended" ? "Ended" : "In use"} /></TableCell>
              <TableCell>
                <div className="flex justify-end gap-1">
                  {r.may_confirm && <Button size="sm" variant="outline" onClick={() => void run(`/api/settings/admin-rights/${r.id}/confirm`)}><Check /> Confirm</Button>}
                  {r.may_change && r.account_status === "active" && <Button size="icon" variant="ghost" aria-label={`Change ${r.account}`} onClick={() => { setNote(null); setForm({ right: r }) }}><Pencil /></Button>}
                  {r.may_change && <Button size="icon" variant="ghost" aria-label={`End ${r.account}`} onClick={() => setEnd(r)}><X /></Button>}
                </div>
              </TableCell>
            </TableRow>
          ))}</TableBody>
        </Table></Card>
        {data.every_site && <Section title="Emergency account use" description="Every use must be reviewed by someone other than the user.">
          <Table><TableBody>{data.emergency_sessions.map((s) => (
            <TableRow key={s.id}>
              <TableCell className="text-muted-foreground">{fmtTime(s.at)}</TableCell><TableCell className="font-mono text-xs">{s.account}</TableCell>
              <TableCell className="whitespace-normal">{s.reason}</TableCell>
              <TableCell className="text-right">{s.reviewed_by
                ? <StatusBadge status="ok" label={`Reviewed by ${s.reviewed_by}`} />
                : <Button size="sm" onClick={() => void run(`/api/settings/emergency/${s.id}/review`)}>Mark reviewed</Button>}</TableCell>
            </TableRow>
          ))}</TableBody></Table>
          {!data.emergency_sessions.length && <Empty>No emergency use.</Empty>}
        </Section>}
      </div>
      {form && <RightDialog data={data} right={form.right} onClose={() => setForm(null)} onDone={(r) => {
        setNote(r.status === "active" ? `The change for ${r.account} counts now.` : `The right for ${r.account} waits until a second person confirms it.`)
        void reload()
      }} />}
      {end && <FormDialog title={`End the right of ${end.account}?`} label={end.status === "waiting" ? "Take it back" : "End the right"} ok onClose={() => setEnd(null)}
        description={end.status === "waiting" ? "The right has not been confirmed, so only the proposal goes away."
          : "The account is closed and signed out at once, and its passkeys are removed. The person's own card and access stay."}
        save={async () => { await api.post(`/api/settings/admin-rights/${end.id}/end`); await reload() }}><></></FormDialog>}
    </>
  )
}
