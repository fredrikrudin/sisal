/** Keys for the card verification API (sisal_web/views/verify.py). */

import { useState } from "react"
import { Ban, Plus } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Section, StatusBadge } from "@/shared/bits"

type Client = { id: number; name: string; scopes: string[]; sites: string[] | null; created_by: string; revoked: boolean; last_used: string | null; checks: number }

/** Systems with a key for POST /api/verify/v1/card: door controllers, reception tablets, partner gates. */
export function VerifyClients() {
  const { data, reload } = useApi<Client[]>("/api/settings/verify-clients")
  const [open, setOpen] = useState(false)
  const [name, setName] = useState("")
  const [reason, setReason] = useState(false)
  const [permits, setPermits] = useState(false)
  const [guests, setGuests] = useState(false)
  const { me } = useAuth()
  const every = !!me?.account?.every_site, mine = me?.account?.sites ?? []
  const [all, setAll] = useState(every)
  const [sites, setSites] = useState<string[]>(mine.length === 1 ? mine : [])
  const [key, setKey] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  async function act(fn: () => Promise<unknown>) {
    setErr(null)
    try { await fn(); await reload() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Section title="Systems that verify cards" description="Each system gets its own key for the card verification API. It learns if a card is active, the card number and zones, never the name or photo. Reading guests is a right of its own."
      action={<Button size="sm" onClick={() => { setName(""); setReason(false); setPermits(false); setGuests(false); setKey(null); setOpen(true) }}><Plus /> Add system</Button>}>
      <ErrorNote message={err} />
      {data?.length ? (
        <Table>
          <TableHeader><TableRow><TableHead>System</TableHead><TableHead>Sites</TableHead><TableHead>Rights</TableHead><TableHead>Checks</TableHead><TableHead>Last used</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>
            {data.map((c) => (
              <TableRow key={c.id} className={c.revoked ? "opacity-50" : ""}>
                <TableCell className="font-medium">{c.name}</TableCell>
                <TableCell>{c.sites?.join(", ") ?? "Every site"}</TableCell>
                <TableCell className="text-sm">{["Verify", c.scopes.includes("reason") && "sees reason", c.scopes.includes("permit_clearance") && "driver permit clearances", c.scopes.includes("guests") && "guests and vehicles"].filter(Boolean).join(", ")}</TableCell>
                <TableCell>{c.checks}</TableCell>
                <TableCell>{c.last_used ? fmtTime(c.last_used) : "Never"}</TableCell>
                <TableCell className="text-right">
                  {c.revoked ? <StatusBadge status="ended" label="Revoked" />
                    : <Button variant="ghost" size="sm" onClick={() => void act(() => api.post(`/api/settings/verify-clients/${c.id}/revoke`))}><Ban /> Revoke</Button>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : <Empty>No systems yet.</Empty>}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{key ? "Copy the key now" : "Add a system"}</DialogTitle>
            <DialogDescription>{key ? "It is shown only once. Store it in the system's secret store, never in code." : "For example a door controller, a reception tablet or a partner's gate."}</DialogDescription>
          </DialogHeader>
          {key ? (
            <>
              <code className="bg-muted rounded-md px-3 py-3 font-mono text-sm break-all select-all">{key}</code>
              <p className="text-muted-foreground text-xs">Send it as <code>Authorization: Bearer …</code> to <code>POST /api/verify/v1/card</code>.</p>
              <DialogFooter><Button onClick={() => setOpen(false)}>Done</Button></DialogFooter>
            </>
          ) : (
            <div className="grid gap-4">
              <ErrorNote message={err} />
              <div className="grid gap-2"><Label htmlFor="vcname">Name</Label><Input id="vcname" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} /></div>
              <fieldset className="grid gap-2">
                <legend className="mb-2 text-sm font-medium">Works at</legend>
                {every && <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="accent-primary size-4" checked={all} onChange={(e) => setAll(e.target.checked)} />Every site, also new ones</label>}
                {!all && mine.map((s) => (
                  <label key={s} className="flex items-center gap-2 text-sm"><input type="checkbox" className="accent-primary size-4" checked={sites.includes(s)}
                    onChange={(e) => setSites(e.target.checked ? [...sites, s] : sites.filter((x) => x !== s))} />{s}</label>
                ))}
              </fieldset>
              <label className="flex items-center gap-3 text-sm"><Switch checked={reason} onCheckedChange={setReason} /> May see why a card is not active (staff systems only)</label>
              <label className="flex items-center gap-3 text-sm"><Switch checked={permits} onCheckedChange={setPermits} /> May clear people for driver permit levels (a training system)</label>
              <label className="flex items-center gap-3 text-sm"><Switch checked={guests} onCheckedChange={setGuests} /> May read guests and their vehicles, with names and phone numbers</label>
              <DialogFooter>
                <Button disabled={name.trim().length < 3 || (!all && !sites.length)} onClick={() => void act(async () => setKey((await api.post<{ key: string }>("/api/settings/verify-clients", { name, reason, permit_clearance: permits, guests, sites: all ? null : sites })).key))}>Create key</Button>
              </DialogFooter>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </Section>
  )
}
