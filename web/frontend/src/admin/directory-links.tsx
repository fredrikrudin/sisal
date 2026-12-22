/** A person's accounts in other directories. Server side: sisal_web/directory_ids.py. */

import { useState } from "react"
import { Link2, Plus, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { ErrorNote } from "@/shared/bits"

/** What the person's organisation has set, which applies where a link has no value of its own. */
export type DirectoryDefaults = { tenant_id: string | null; ad_domain: string | null; from: string }

/** One link. The *_effective values are what applies now, own or inherited. */
export type DirectoryLink = {
  id: number; kind: "ad" | "entra" | "other"; added_by: string; added_at: string
  sid?: string; object_guid?: string | null; domain?: string | null
  tenant_id?: string | null; object_id?: string
  tenant_effective?: string | null; tenant_inherited?: boolean; domain_effective?: string | null; domain_inherited?: boolean
  inherited_from?: string
  system?: string; external_id?: string
}

// Quick feedback only; the server checks and normalises every value (sisal_web/directory_ids.py).
const GUID = /^\{?[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}\}?$/i
const SID = /^S-1-5-21-\d{1,10}-\d{1,10}-\d{1,10}-\d{1,10}$/i
const KIND: Record<DirectoryLink["kind"], string> = { ad: "Active Directory", entra: "Entra ID", other: "Other system" }

type Field = { key: string; label: string; hint: string; required: boolean; ok: (v: string) => boolean }
/** The form fields for each kind of link. */
function fieldsFor(kind: DirectoryLink["kind"], d: DirectoryDefaults): Field[] {
  if (kind === "ad") return [
    { key: "sid", label: "SID (objectSid)", hint: "S-1-5-21-…-RID", required: true, ok: (v) => SID.test(v.trim()) },
    { key: "object_guid", label: "objectGUID (optional)", hint: "Kept when the account moves to another domain", required: false, ok: (v) => !v.trim() || GUID.test(v.trim()) },
    { key: "domain", label: "Domain", hint: d.ad_domain ? `Empty: ${d.ad_domain}, from ${d.from}` : "corp.example.se", required: false, ok: () => true },
  ]
  if (kind === "entra") return [
    { key: "object_id", label: "Object ID", hint: "The user's object ID, a GUID", required: true, ok: (v) => GUID.test(v.trim()) },
    { key: "tenant_id", label: "Tenant ID", hint: d.tenant_id ? `Empty: ${d.tenant_id}, from ${d.from}` : "Not set on the organisation: give it here",
      required: !d.tenant_id, ok: (v) => !v.trim() || GUID.test(v.trim()) },
  ]
  return FIELDS_OTHER
}
const FIELDS_OTHER: Field[] = [
  { key: "system", label: "System", hint: "e.g. HR system, ID06", required: true, ok: (v) => v.trim().length >= 2 },
  { key: "external_id", label: "ID in that system", hint: "Exactly as the system writes it", required: true, ok: (v) => v.trim().length >= 1 },
]

/** A value, with where it comes from when it is inherited. */
function Inherited({ value, own, from }: { value?: string | null; own: boolean; from?: string }) {
  if (!value) return <span className="text-destructive">not set</span>
  return <>{value}{!own && <span className="text-muted-foreground font-sans"> (from {from})</span>}</>
}

/** One link as shown in the list. */
function describe(l: DirectoryLink) {
  if (l.kind === "ad") return <><span className="font-mono">{l.sid}</span>{l.object_guid && <div className="text-muted-foreground font-mono text-xs">GUID {l.object_guid}</div>}
    <div className="text-muted-foreground text-xs">domain <Inherited value={l.domain_effective} own={!l.domain_inherited} from={l.inherited_from} /></div></>
  if (l.kind === "entra") return <><span className="font-mono">{l.object_id}</span>
    <div className="text-muted-foreground font-mono text-xs">tenant <Inherited value={l.tenant_effective} own={!l.tenant_inherited} from={l.inherited_from} /></div></>
  return <><span className="font-medium">{l.system}:</span> <span className="font-mono">{l.external_id}</span></>
}

/** The person's accounts in AD, Entra ID and other systems. For matching and sync only: they never sign anyone in. */
export function DirectoryLinks({ personId, links, defaults, onChanged }: { personId: number; links: DirectoryLink[]; defaults: DirectoryDefaults; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  const [kind, setKind] = useState<DirectoryLink["kind"]>("ad")
  const [vals, setVals] = useState<Record<string, string>>({})
  const [err, setErr] = useState<string | null>(null)
  const fields = fieldsFor(kind, defaults)
  const ready = fields.every((f) => (f.required ? !!vals[f.key]?.trim() : true) && f.ok(vals[f.key] ?? ""))

  async function add() {
    setErr(null)
    try {
      const body: Record<string, string> = { kind }
      for (const f of fields) if (vals[f.key]?.trim()) body[f.key] = vals[f.key].trim()
      await api.post(`/api/admin/people/${personId}/directory-links`, body)
      setOpen(false); setVals({}); onChanged()
    } catch (e) { setErr((e as Error).message) }
  }
  async function remove(id: number) {
    setErr(null)
    try { await api.del(`/api/admin/people/${personId}/directory-links/${id}`); onChanged() } catch (e) { setErr((e as Error).message) }
  }

  return (
    <div>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-medium">Directory accounts</h3>
        <Button variant="outline" size="sm" onClick={() => { setErr(null); setVals({}); setKind("ad"); setOpen(true) }}><Plus /> Add</Button>
      </div>
      {!open && <ErrorNote message={err} />}
      <Table><TableBody>
        {links.map((l) => (
          <TableRow key={l.id}>
            <TableCell className="align-top font-medium whitespace-nowrap"><Link2 className="mr-1 inline size-3.5" />{KIND[l.kind]}</TableCell>
            <TableCell className="text-sm break-all whitespace-normal">{describe(l)}</TableCell>
            <TableCell className="text-right align-top">
              <Button variant="ghost" size="icon" aria-label={`Remove ${KIND[l.kind]} link`} onClick={() => void remove(l.id)}><Trash2 /></Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody></Table>
      {!links.length && <p className="text-muted-foreground text-sm">Not linked to AD, Entra ID or another system.</p>}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Link a directory account</DialogTitle>
            <DialogDescription>For matching and sync. A link never lets anyone sign in to SISAL. One account can belong to one person only.
              Leave the tenant ID or domain empty to use {defaults.from}'s, which follows any later change there.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-4">
            <ErrorNote message={err} />
            <div className="grid gap-2">
              <Label>Directory</Label>
              <Select value={kind} onValueChange={(v) => { setKind(v as DirectoryLink["kind"]); setVals({}) }}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>{(Object.keys(KIND) as DirectoryLink["kind"][]).map((k) => <SelectItem key={k} value={k}>{KIND[k]}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            {fields.map((f) => {
              const v = vals[f.key] ?? ""
              const bad = !!v.trim() && !f.ok(v)
              return (
                <div key={f.key} className="grid gap-1.5">
                  <Label htmlFor={`dl-${f.key}`}>{f.label}</Label>
                  <Input id={`dl-${f.key}`} value={v} maxLength={200} placeholder={f.hint} aria-invalid={bad}
                    className={f.key === "domain" || f.key === "system" ? "" : "font-mono"}
                    onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })} />
                  {bad && <p className="text-destructive text-xs">{f.key === "sid" ? "A domain account SID looks like S-1-5-21-…-1105" : "This must be a GUID, like 0f8fad5b-d9cb-469f-a165-70867728950e"}</p>}
                </div>
              )
            })}
          </div>
          <DialogFooter><Button disabled={!ready} onClick={() => void add()}><Link2 /> Link account</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
