/** The security log: every entry with who, where, when and how it went, and whether the log itself is in order.
 *  Nothing on this page can change or delete an entry; the server has no call for it. */

import { useState } from "react"
import { Clock, Copy, Download, Link2, Search } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Stat } from "@/shared/bits"

type Entry = { seq: number; at: string; category: string; event: string; result: string; who: string; ip: string; portal: string; detail: string; site: string }
type Log = { changes: Entry[]; more: boolean; sensitive_reads: { at: string; by: string; person: string; reason: string }[] }
type Status = {
  chain: { ok: boolean; first_bad: number | null; checked: number; oldest: string | null }
  months: number; hold: { months: number; until: string } | null; may_export: boolean
  copy: { set_up: boolean; server: string | null; waiting: number; last_ok: string | null; error: string | null }
}
const CATEGORY: Record<string, string> = {
  signin: "Sign-in", refused: "Refused", change: "Change", admin: "Admin action", read: "Look-up", system: "System",
}

/** Three facts about the log itself: whole, how long it is kept, and the copy on another server. */
function State({ s }: { s: Status }) {
  const { chain, copy, hold } = s
  return (
    <div className="mb-6 grid gap-4 sm:grid-cols-3">
      <Stat label="Integrity" value={chain.ok ? "Whole" : "Changed"} icon={<Link2 />} tone={chain.ok ? undefined : "bad"}
        hint={chain.ok ? `${chain.checked} entries checked just now` : `Entry ${chain.first_bad} has been changed or removed`} />
      <Stat label="Kept for" value={`${s.months} months`} icon={<Clock />}
        hint={hold ? `${hold.months} months until ${fmtDate(hold.until)}, because the time was shortened` : chain.oldest ? `Oldest entry ${fmtDate(chain.oldest)}` : undefined} />
      <Stat label="Copy on another server" value={!copy.set_up ? "Not set up" : copy.error ? "Failing" : "Working"} icon={<Copy />} tone={copy.set_up && !copy.error ? undefined : "bad"}
        hint={!copy.set_up ? "Set SISAL_LOG_HOST on the server" : copy.error ? `${copy.server}: ${copy.error}, ${copy.waiting} waiting` : copy.server ?? undefined} />
    </div>
  )
}

export function SecurityLog() {
  const [category, setCategory] = useState("all")
  const [problems, setProblems] = useState(false)
  const [text, setText] = useState("")
  const [q, setQ] = useState("")
  const [pages, setPages] = useState<number[]>([])       // the `before` number of each older page that was opened
  const params = new URLSearchParams()
  if (category !== "all") params.set("category", category)
  if (problems) params.set("problems", "true")
  if (q) params.set("q", q)
  if (pages.length) params.set("before", String(pages[pages.length - 1]))
  const { data, error } = useApi<Log>(`/api/admin/log?${params}`)
  const { data: status } = useApi<Status>("/api/admin/log/status")
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Security log" description="Who did what, from where and when. SISAL cannot change an entry, or delete one before its time."
        actions={status?.may_export ? <Button variant="outline" asChild><a href="/api/admin/log/export" download><Download /> Export</a></Button> : undefined} />
      {status && <State s={status} />}
      {error && <ErrorNote message={error} />}
      <Tabs defaultValue="log">
        <TabsList><TabsTrigger value="log">Log</TabsTrigger><TabsTrigger value="reads">Personnummer readings</TabsTrigger></TabsList>
        <TabsContent value="log">
          <form className="my-3 flex flex-wrap items-center gap-3" onSubmit={(e) => { e.preventDefault(); setPages([]); setQ(text.trim()) }}>
            <Select value={category} onValueChange={(v) => { setPages([]); setCategory(v) }}>
              <SelectTrigger className="w-40" aria-label="Kind of entry"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">Everything</SelectItem>
                {Object.entries(CATEGORY).map(([k, v]) => <SelectItem key={k} value={k}>{v}</SelectItem>)}
              </SelectContent>
            </Select>
            <Input className="w-64" value={text} maxLength={100} onChange={(e) => setText(e.target.value)} placeholder="Account, address, event or detail" aria-label="Search the log" />
            <Button type="submit" variant="outline"><Search /> Search</Button>
            <div className="flex items-center gap-2"><Switch id="problems" checked={problems} onCheckedChange={(v) => { setPages([]); setProblems(v) }} /><Label htmlFor="problems" className="font-normal">Only failed and refused</Label></div>
          </form>
          <Card className="py-0"><Table>
            <TableHeader><TableRow><TableHead className="text-right">No.</TableHead><TableHead>Time</TableHead><TableHead>Kind</TableHead><TableHead>Who</TableHead><TableHead>Address</TableHead><TableHead>Site</TableHead><TableHead>What</TableHead><TableHead>Detail</TableHead></TableRow></TableHeader>
            <TableBody>{data.changes.map((e) => (
              <TableRow key={e.seq}>
                <TableCell className="text-muted-foreground text-right tabular-nums">{e.seq}</TableCell>
                <TableCell className="text-muted-foreground">{new Date(e.at).toLocaleString("sv-SE")}</TableCell>
                <TableCell>{CATEGORY[e.category] ?? e.category}</TableCell>
                <TableCell className="font-mono text-xs">{e.who}</TableCell>
                <TableCell className="font-mono text-xs">{e.ip}</TableCell>
                <TableCell>{e.site || "–"}</TableCell>
                <TableCell className="min-w-52 whitespace-normal">{e.event}{e.result !== "ok" && <Badge variant="destructive" className="ml-2">{e.result === "denied" ? "Refused" : "Failed"}</Badge>}</TableCell>
                <TableCell className="text-muted-foreground min-w-72 whitespace-normal break-words">{e.detail}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>{!data.changes.length && <Empty>Nothing matches.</Empty>}</Card>
          <div className="mt-3 flex gap-2">
            {pages.length > 0 && <Button variant="outline" onClick={() => setPages(pages.slice(0, -1))}>Newer</Button>}
            {data.more && <Button variant="outline" onClick={() => setPages([...pages, data.changes[data.changes.length - 1].seq])}>Older</Button>}
          </div>
        </TabsContent>
        <TabsContent value="reads">
          <Card className="py-0"><Table>
            <TableHeader><TableRow><TableHead>Time</TableHead><TableHead>Who</TableHead><TableHead>Whose</TableHead><TableHead>Reason</TableHead></TableRow></TableHeader>
            <TableBody>{data.sensitive_reads.map((c, i) => (
              <TableRow key={i}><TableCell className="text-muted-foreground">{fmtTime(c.at)}</TableCell><TableCell className="font-mono text-xs">{c.by}</TableCell><TableCell>{c.person}</TableCell><TableCell>{c.reason}</TableCell></TableRow>
            ))}</TableBody>
          </Table>{!data.sensitive_reads.length && <Empty>No readings.</Empty>}</Card>
        </TabsContent>
      </Tabs>
    </>
  )
}
