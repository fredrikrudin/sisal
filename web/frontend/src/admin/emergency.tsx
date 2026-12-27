/** Settings > Emergency account ("break the glass"), and the question about it at the first set-up. The rules are in
 *  sisal_web/emergency.py: both keys of a pair are needed to sign in, and a second admin confirms every new pair. */

import { useEffect, useState } from "react"
import { useNavigate } from "react-router"
import { Check, KeyRound, Plus, Siren, TestTube2, Trash2, UserCog, X } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { registerEmergencyKey, testEmergencyKey } from "@/lib/webauthn"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { passkeyError } from "@/shared/login"
import { useFresh } from "./backup"
import { Field, FormDialog } from "./sites"

type Key = { name: string; place: string; last_used: string | null; late: boolean }
type Pair = { id: number; number: number; status: "waiting" | "active"; by: string; at: string; confirmed_by: string | null; until: string | null; may_confirm: boolean; keys: Key[] }
type Overview = {
  account: { username: string; status: "pending" | "active"; person_id: number; person: string; person_blocked: boolean } | null
  mine: boolean; may_change: boolean; max_pairs: number; test_days: number; later: { by: string; at: string } | null; pairs: Pair[]
}
type Candidate = { id: number; name: string; home_site: string }

const RULES = [
  "Each key has its own PIN. Set it before you start, and keep the PIN apart from the key.",
  "Keep the two keys of a pair in different places, away from the server, with different people. Then nobody can use the account alone.",
  "Losing one key makes its pair useless. Register two pairs, so four keys, and the second pair is your spare.",
  "Another admin confirms every new pair before it works.",
]

/** The question at the first set-up. Whoever answers "not now" answers for everyone. */
export function EmergencyStep() {
  const { refresh, logout } = useAuth()
  const navigate = useNavigate()
  const [err, setErr] = useState<string | null>(null)
  async function later() {
    try { await api.post("/api/settings/emergency/later"); await refresh() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <main className="bg-muted/40 flex min-h-svh items-center justify-center p-5">
      <Card className="w-full max-w-xl"><CardContent className="grid gap-4">
        <h1 className="flex items-center gap-2 text-xl font-semibold"><Siren className="size-5" /> Set up an emergency account?</h1>
        <p className="text-sm leading-relaxed">An account to break the glass with, for the day when no admin can sign in. It opens only with a pair of security keys, both together, that you keep somewhere else.</p>
        <ul className="grid list-disc gap-1.5 pl-5 text-sm">{RULES.map((r) => <li key={r}>{r}</li>)}</ul>
        <p className="text-muted-foreground text-sm">You need two security keys (FIDO2) at hand. You can also do it later under Settings &gt; Emergency account.</p>
        <ErrorNote message={err} />
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => void navigate("/settings/emergency")}><KeyRound /> Set it up now</Button>
          <Button variant="outline" onClick={() => void later()}>Not now</Button>
          <Button variant="ghost" onClick={() => void logout()}>Sign out</Button>
        </div>
      </CardContent></Card>
    </main>
  )
}

/** Search for an employee who can be responsible for the account. */
function PersonField({ who, onChange }: { who: Candidate | null; onChange: (p: Candidate | null) => void }) {
  const [text, setText] = useState("")
  const [q, setQ] = useState("")
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 250); return () => clearTimeout(t) }, [text])
  const { data: found } = useApi<Candidate[]>(!who && q.length >= 2 ? `/api/settings/emergency/people?q=${encodeURIComponent(q)}` : null)
  return (
    <div className="grid gap-2">
      <Label htmlFor="ewho">Responsible person</Label>
      <div className="flex gap-2">
        <Input id="ewho" value={who ? `${who.name}, ${who.home_site}` : text} readOnly={!!who} placeholder="Type a name" autoComplete="off" onChange={(e) => setText(e.target.value)} />
        {who && <Button type="button" variant="outline" size="icon" aria-label="Choose someone else" onClick={() => onChange(null)}><X /></Button>}
      </div>
      {!who && found && (found.length
        ? <div className="flex flex-wrap gap-2">{found.slice(0, 6).map((p) => <Button key={p.id} type="button" variant="secondary" size="sm" onClick={() => onChange(p)}>{p.name}</Button>)}</div>
        : <p className="text-muted-foreground text-sm">Nobody found.</p>)}
      <p className="text-muted-foreground text-xs">An employee other than you, preferably not one of the everyday admins: the emergency account cannot give its own responsible person a new sign-in code, and that person cannot confirm keys or review the use.</p>
    </div>
  )
}

/** Register a pair: where the keys will be kept, then the first key, then the second. Nothing is saved until both are done. */
function PairDialog({ first, onClose, onDone }: { first: boolean; onClose: () => void; onDone: (n: number) => void }) {
  const fresh = useFresh()
  const [who, setWho] = useState<Candidate | null>(null)
  const [places, setPlaces] = useState(["", ""])
  const [step, setStep] = useState<0 | 1>(0)                         // which key is next
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const same = places[0].trim().toLowerCase() === places[1].trim().toLowerCase()
  const ok = (!first || !!who) && places.every((p) => p.trim().length >= 3) && !same
  async function go() {
    setErr(null); setBusy(true)
    try {
      const r = await fresh(() => registerEmergencyKey(places[step], step === 1, who?.id))
      if (r.saved) return onDone(r.number!)
      setStep(1)
    } catch (e) {
      setErr((e as Error).name === "InvalidStateError" ? "That key is already registered. Use another one." : passkeyError(e))
    } finally { setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader><DialogTitle>{first ? "Set up the emergency account" : "Register another pair"}</DialogTitle>
          <DialogDescription>{step === 0 ? "Say where each key will be kept. Then insert the first one." : "Key A is ready. Take it out, and insert the other one."}</DialogDescription></DialogHeader>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (ok && !busy) void go() }}>
          <ErrorNote message={err} />
          {step === 0 ? (
            <>
              {first && <PersonField who={who} onChange={setWho} />}
              <Field id="placea" label="Key A will be kept" value={places[0]} max={80} placeholder="Safe in the reception, Site North" onChange={(v) => setPlaces([v, places[1]])} />
              <Field id="placeb" label="Key B will be kept" value={places[1]} max={80} placeholder="Bank box in Solna" onChange={(v) => setPlaces([places[0], v])} />
              {same && places[0].trim() && <p className="text-destructive text-sm">Keep the two keys in different places.</p>}
              <p className="text-muted-foreground text-xs">Every admin of every site can read this. Do not write a PIN or a code to a safe here.</p>
            </>
          ) : (
            <ul className="grid gap-2 text-sm">
              <li className="flex items-center gap-2"><Check className="text-success size-4" /> Key A, {places[0]}</li>
              <li className="flex items-center gap-2"><KeyRound className="size-4" /> Key B, {places[1]}</li>
            </ul>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>Close</Button>
            <Button type="submit" disabled={!ok || busy}><KeyRound /> {busy ? "Touch the key…" : step === 0 ? "Register key A" : "Register key B"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Choose another responsible person. */
function PersonDialog({ onClose, onDone }: { onClose: () => void; onDone: () => Promise<void> }) {
  const fresh = useFresh()
  const [who, setWho] = useState<Candidate | null>(null)
  return (
    <FormDialog title="Change the responsible person" ok={!!who} onClose={onClose}
      save={async () => { await fresh(() => api.post("/api/settings/emergency/person", { person_id: who!.id })); await onDone() }}>
      <PersonField who={who} onChange={setWho} />
    </FormDialog>
  )
}

/** The account, its key pairs, and what is left to do. */
export function EmergencyPage() {
  const { data: d, error, reload } = useApi<Overview>("/api/settings/emergency")
  const { refresh } = useAuth()
  const fresh = useFresh()
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [person, setPerson] = useState(false)
  const [closing, setClosing] = useState(false)
  const [removing, setRemoving] = useState<Pair | null>(null)
  if (!d) return error ? <ErrorNote message={error} /> : <Loading />
  const update = async () => { await reload(); await refresh() }
  async function run(fn: () => Promise<string>) {
    setErr(null); setNote(null)
    try { setNote(await fn()); await update() } catch (e) { setErr(passkeyError(e)) }
  }
  const act = (path: string) => fresh(() => api.post(`/api/settings/emergency${path}`))
  const active = d.pairs.filter((p) => p.status === "active").length
  const a = d.account
  const full = d.pairs.length >= d.max_pairs
  return (
    <>
      <PageHeader title="Emergency account" description="To break the glass with when no admin can sign in. Both security keys of a pair are needed together, and every use is logged and reviewed."
        actions={d.may_change && !d.mine && !full ? <Button onClick={() => { setNote(null); setAdding(true) }}><Plus /> {a ? "Register another pair" : "Set it up"}</Button> : undefined} />
      <ErrorNote message={err} />
      {note && <p role="status" className="text-success mb-4 text-sm">{note}</p>}
      <div className="grid gap-6">
        {!a && <Section title="There is no emergency account" description={d.later ? `${d.later.by} chose to be without one on ${fmtDate(d.later.at)}.` : undefined}>
          <ul className="grid list-disc gap-1.5 pl-5 text-sm">{RULES.map((r) => <li key={r}>{r}</li>)}</ul>
        </Section>}
        {a && <>
          {a.person_blocked && <Alert variant="destructive"><AlertDescription>The account cannot be used, because {a.person} is blocked. Choose another responsible person.</AlertDescription></Alert>}
          {active === 1 && d.pairs.length === 1 && <Alert><AlertDescription>There is only one pair. If one of its keys is lost, the account cannot be used. Register a second pair as a spare.</AlertDescription></Alert>}
          <Section title="The account" description="It works at every site and may change settings. A sign-in lasts at most an hour, and it cannot change its own keys."
            action={<StatusBadge status={a.status === "active" ? "active" : "pending"} label={a.status === "active" ? "Ready to use" : "Waits for a second person"} />}>
            <dl className="grid grid-cols-[auto_1fr] items-center gap-x-6 gap-y-2 text-sm">
              <dt className="text-muted-foreground">User name</dt><dd className="font-mono">{a.username}</dd>
              <dt className="text-muted-foreground">Responsible person</dt><dd>{a.person}</dd>
            </dl>
            {d.may_change && <div className="mt-4 flex flex-wrap gap-2">
              {!d.mine && <Button size="sm" variant="outline" onClick={() => setPerson(true)}><UserCog /> Change person</Button>}
              <Button size="sm" variant="outline" onClick={() => setClosing(true)}><X /> Close the account</Button>
            </div>}
          </Section>
          <Section title="Key pairs" description={`Test every key now and then. SISAL reminds you after ${d.test_days} days.`}
            action={d.may_change && active > 0 ? <Button size="sm" variant="outline" onClick={() => void run(async () => { const k = await testEmergencyKey(); return `Pair ${k.number}, ${k.name.replace("K", "k")} works. Put it back: ${k.place}.` })}><TestTube2 /> Test a key</Button> : undefined}>
            <Table>
              <TableHeader><TableRow><TableHead>Pair</TableHead><TableHead>Kept in</TableHead><TableHead>Last used or tested</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
              <TableBody>{d.pairs.map((p) => (
                <TableRow key={p.id}>
                  <TableCell className="font-medium">{p.number}</TableCell>
                  <TableCell className="whitespace-normal">{p.keys.map((k) => <div key={k.name}><span className="text-muted-foreground">{k.name}:</span> {k.place}</div>)}</TableCell>
                  <TableCell>{p.keys.map((k) => <div key={k.name} className={k.late ? "text-warning" : ""}>{k.last_used ? fmtTime(k.last_used) : "Not yet"}</div>)}</TableCell>
                  <TableCell className="whitespace-normal"><StatusBadge status={p.status === "active" ? "active" : "pending"} label={p.status === "active" ? "In use" : "Waits for a second person"} />
                    <div className="text-muted-foreground mt-1 text-xs">{p.by}{p.confirmed_by ? `, confirmed by ${p.confirmed_by}` : p.until ? `, until ${fmtDate(p.until)}` : ""}</div></TableCell>
                  <TableCell><div className="flex justify-end gap-1">
                    {p.may_confirm && <Button size="sm" onClick={() => void run(async () => { await act(`/pair/${p.id}/confirm`); return `Pair ${p.number} can be used from now on.` })}><Check /> Confirm</Button>}
                    {d.may_change && (p.status === "waiting" || active > 1) && <Button size="icon" variant="ghost" aria-label={`Remove pair ${p.number}`} onClick={() => setRemoving(p)}><Trash2 /></Button>}
                  </div></TableCell>
                </TableRow>
              ))}</TableBody>
            </Table>
            {!d.pairs.length && <Empty>No key pairs.</Empty>}
            {d.pairs.some((p) => p.may_confirm) && <p className="text-muted-foreground mt-3 text-sm">Before you confirm, ask the person who registered the pair, face to face or by phone, if it was them.</p>}
          </Section>
        </>}
      </div>
      {adding && <PairDialog first={!a} onClose={() => { setAdding(false); void update() }} onDone={(n) => { setAdding(false); setNote(`Pair ${n} is registered. It works when another admin has confirmed it on this page.`); void update() }} />}
      {person && <PersonDialog onClose={() => setPerson(false)} onDone={update} />}
      {removing && <FormDialog title={`Remove pair ${removing.number}?`} label="Remove" ok onClose={() => setRemoving(null)} description="Its keys stop working at once, and an open emergency sign-in ends."
        save={async () => { await act(`/pair/${removing.id}/remove`); await update() }}><></></FormDialog>}
      {closing && <FormDialog title="Close the emergency account?" label="Close the account" ok onClose={() => setClosing(false)}
        description="Every key pair stops working at once. If no admin can sign in after that, nobody can help from inside SISAL."
        save={async () => { await act("/close"); await update() }}><></></FormDialog>}
    </>
  )
}
