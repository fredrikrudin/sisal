/** Settings: Entra tenant ID and AD domain for the own company and each partner. */

import { useEffect, useState } from "react"
import { Save } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader } from "@/shared/bits"

type Org = { ref: string; name: string; kind: "own" | "partner"; tenant_id: string | null; ad_domain: string | null; people: number }
const GUID = /^\{?[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}\}?$/i
const DOMAIN = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*\.?$/i

/** One organisation with its two fields and a save button. */
function Row({ o, onSaved }: { o: Org; onSaved: (text: string) => void }) {
  const [t, setT] = useState(o.tenant_id ?? "")
  const [d, setD] = useState(o.ad_domain ?? "")
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setT(o.tenant_id ?? ""); setD(o.ad_domain ?? "") }, [o.tenant_id, o.ad_domain])
  const badT = !!t.trim() && !GUID.test(t.trim()), badD = !!d.trim() && !DOMAIN.test(d.trim())
  const changed = t.trim() !== (o.tenant_id ?? "") || d.trim().toLowerCase() !== (o.ad_domain ?? "")
  async function save() {
    setErr(null)
    try {
      await api.post(`/api/settings/directories/${o.ref}`, { tenant_id: t.trim() || null, ad_domain: d.trim() || null })
      onSaved(`${o.name} saved. Its ${o.people} people use the new values unless they have their own.`)
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <TableRow>
      <TableCell className="align-top font-medium">{o.name} {o.kind === "own" ? <Badge variant="secondary">Own company</Badge> : <Badge variant="outline">Partner</Badge>}
        <div className="text-muted-foreground text-xs font-normal">{o.people} people</div></TableCell>
      <TableCell className="align-top"><Input aria-label={`Entra tenant ID for ${o.name}`} className="font-mono" value={t} placeholder="Not set" aria-invalid={badT} onChange={(e) => setT(e.target.value)} />
        {badT && <p className="text-destructive mt-1 text-xs">Must be a GUID</p>}</TableCell>
      <TableCell className="align-top"><Input aria-label={`AD domain for ${o.name}`} value={d} placeholder="Not set" aria-invalid={badD} onChange={(e) => setD(e.target.value)} />
        {badD && <p className="text-destructive mt-1 text-xs">Must be a DNS name, like corp.example.se</p>}
        {err && <p className="text-destructive mt-1 text-xs">{err}</p>}</TableCell>
      <TableCell className="text-right align-top"><Button size="sm" variant="outline" disabled={!changed || badT || badD} onClick={() => void save()}><Save /> Save</Button></TableCell>
    </TableRow>
  )
}

/** Entra ID tenant and AD domain per organisation. People inherit them, live, unless their own link says otherwise. */
export function DirectoriesPage() {
  const { data, error, reload } = useApi<Org[]>("/api/settings/directories")
  const [msg, setMsg] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Directories" description="The Entra ID tenant and the AD domain of the own company and of each partner. Each person's directory accounts use these, unless a person has a value of their own. A change here reaches everyone at once." />
      {msg && <p role="status" className="text-muted-foreground mb-3 text-sm">{msg}</p>}
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Organisation</TableHead><TableHead>Entra ID tenant ID</TableHead><TableHead>AD domain</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>{data.map((o) => <Row key={o.ref} o={o} onSaved={(t) => { setMsg(t); void reload() }} />)}</TableBody>
      </Table></Card>
    </>
  )
}
