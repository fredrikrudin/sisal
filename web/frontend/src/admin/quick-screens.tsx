/** Settings > Quick login screens: who is on each screen, and which computer shows it. The rules are in sisal_web/quick.py. */

import { useState } from "react"
import { ArrowDown, ArrowUp, Monitor, MonitorOff, Pencil, Plus, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { Pick } from "./issue"
import { Field, FormDialog } from "./sites"

type Person = { username: string; name: string; passkey: boolean }
type Screen = { id: number; name: string; site: string; connected_at: string | null; this_computer: boolean; people: Person[] }
type Data = { screens: Screen[]; candidates: Record<string, Person[]>; max: number }

const URL = "/api/settings/quick-screens"

/** The name, the site and up to six issuers, in the order of the grid. */
function ScreenDialog({ data, screen, onClose, onDone }: { data: Data; screen?: Screen; onClose: () => void; onDone: () => void }) {
  const sites = Object.keys(data.candidates)
  const [name, setName] = useState(screen?.name ?? "")
  const [site, setSite] = useState(screen?.site ?? (sites.length === 1 ? sites[0] : ""))
  const [people, setPeople] = useState<string[]>(screen?.people.map((p) => p.username) ?? [])
  const all = data.candidates[site] ?? []
  const named = (u: string) => all.find((p) => p.username === u)?.name ?? u
  const up = (i: number) => setPeople(people.map((u, k) => (k === i - 1 ? people[i] : k === i ? people[i - 1] : u)))
  return (
    <FormDialog title={screen ? "Change the screen" : "Add a screen"} description="The names are shown before anyone has signed in, but only on the computer you connect."
      ok={name.trim().length >= 2 && !!site && people.length > 0} onClose={onClose}
      save={async () => { await api.post(screen ? `${URL}/${screen.id}` : URL, { name, site, people }); onDone() }}>
      <Field id="qname" label="Name" value={name} onChange={setName} max={40} placeholder="Reception" />
      {!screen && sites.length > 1 && <Pick label="Site" value={site} onChange={(v) => { setSite(v); setPeople([]) }} items={sites.map((s) => [s, s])} />}
      {site && (
        <fieldset className="grid gap-2">
          <legend className="mb-2 text-sm font-medium">Issuers, {people.length} of {data.max}</legend>
          {people.map((u, i) => (
            <div key={u} className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="accent-primary size-4" aria-label={named(u)} checked onChange={() => setPeople(people.filter((x) => x !== u))} />
              <span className="flex-1">{named(u)}</span>
              <Button type="button" variant="ghost" size="icon" className="size-7" disabled={!i} aria-label={`Move ${named(u)} up`} onClick={() => up(i)}><ArrowUp /></Button>
              <Button type="button" variant="ghost" size="icon" className="size-7" disabled={i === people.length - 1} aria-label={`Move ${named(u)} down`} onClick={() => up(i + 1)}><ArrowDown /></Button>
            </div>
          ))}
          {all.filter((p) => !people.includes(p.username)).map((p) => (
            <label key={p.username} className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="accent-primary size-4" checked={false} disabled={people.length >= data.max} onChange={() => setPeople([...people, p.username])} />{p.name}
            </label>
          ))}
          {!all.length && <p className="text-muted-foreground text-sm">No issuers work at {site}. Add them under Admin rights.</p>}
        </fieldset>
      )}
    </FormDialog>
  )
}

export function QuickScreens() {
  const { data, error, reload } = useApi<Data>(URL)
  const [edit, setEdit] = useState<Screen | "new" | null>(null)
  const [err, setErr] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function act(s: Screen, what: "connect" | "disconnect" | "delete") {
    setErr(null)
    try { await api.post(`${URL}/${s.id}/${what}`); await reload() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Quick login screens" description="Up to six issuers log in, and switch user, by scanning the code beside their name with their phone."
        actions={<Button onClick={() => setEdit("new")}><Plus /> Add screen</Button>} />
      <ErrorNote message={err} />
      <div className="grid gap-6">
        {data.screens.map((s) => (
          <Section key={s.id} title={s.name} description={s.site}
            action={<div className="flex flex-wrap justify-end gap-2">
              <Button size="sm" variant="outline" onClick={() => setEdit(s)}><Pencil /> Change</Button>
              {s.connected_at && <Button size="sm" variant="outline" onClick={() => void act(s, "disconnect")}><MonitorOff /> Disconnect</Button>}
              <Button size="sm" variant="ghost" aria-label={`Delete ${s.name}`} onClick={() => void act(s, "delete")}><Trash2 /></Button>
            </div>}>
            <div className="grid gap-4">
              <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {s.people.map((p) => (
                  <li key={p.username} className="rounded-md border px-3 py-2 text-sm"><span className="font-medium">{p.name}</span>
                    {!p.passkey && <span className="text-muted-foreground block text-xs">No passkey yet: gets no QR code</span>}</li>
                ))}
              </ul>
              <div className="flex flex-wrap items-center gap-3 text-sm">
                {s.this_computer ? <><StatusBadge status="active" label="This computer" /> Sign out, and the screen is shown.</>
                  : <>
                      {s.connected_at ? <><StatusBadge status="active" label="Connected" /> since {fmtTime(s.connected_at)}</> : <StatusBadge status="pending" label="No computer yet" />}
                      <Button size="sm" onClick={() => void act(s, "connect")}><Monitor /> Use this computer{s.connected_at ? " instead" : ""}</Button>
                    </>}
              </div>
            </div>
          </Section>
        ))}
        {!data.screens.length && <Empty>No screens yet.</Empty>}
        <Section title="Set up a screen">
          <ol className="text-muted-foreground list-decimal space-y-1.5 pl-5 text-sm">
            <li>Add a screen, and choose the issuers.</li>
            <li>Sign in as an admin on the computer at the desk, open this page there, and choose <b>Use this computer</b>.</li>
            <li>Sign out. The computer now shows the screen, also after a restart.</li>
            <li>Each issuer needs a passkey on their phone, and the phone must reach this site. If the site asks computers for a certificate, the phone needs one too.</li>
          </ol>
        </Section>
      </div>
      {edit && <ScreenDialog data={data} screen={edit === "new" ? undefined : edit} onClose={() => setEdit(null)} onDone={() => void reload()} />}
    </>
  )
}
