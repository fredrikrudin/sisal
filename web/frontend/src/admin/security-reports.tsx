/** Reports about something suspicious at the desk. */

import { useState } from "react"
import { ShieldAlert } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader } from "@/shared/bits"
import { CardDialog } from "./cards"

type Report = { id: number; card_id: number; card_no: string; person: string; by: string; site: string | null; note: string; held: boolean
  at: string; status: "open" | "closed"; closed_by: string | null; closed_at: string | null; outcome: string | null; card_status: string; card_held: boolean }

/** Raised by issuers at the desk. Full admins follow up; the person never sees a report or a note. */
export function SecurityReports() {
  const { data, error, reload } = useApi<Report[]>("/api/admin/security-reports")
  const [closing, setClosing] = useState<Report | null>(null)
  const [outcome, setOutcome] = useState("")
  const [card, setCard] = useState<number | null>(null)
  const [err, setErr] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  async function close() {
    setErr(null)
    try { await api.post(`/api/admin/security-reports/${closing!.id}/close`, { outcome }); setClosing(null); setOutcome(""); await reload() }
    catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <PageHeader title="Security reports" description="Raised by issuers when something was suspicious at the desk. A held card waits until an admin approves it under Card printing." />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Raised</TableHead><TableHead>Person and card</TableHead><TableHead>Issuer's note</TableHead><TableHead>Status</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>{data.map((x) => (
          <TableRow key={x.id}>
            <TableCell className="align-top whitespace-nowrap">{fmtTime(x.at)}<div className="text-muted-foreground text-xs">{x.by}{x.site ? `, ${x.site}` : ""}</div></TableCell>
            <TableCell className="align-top"><span className="font-medium">{x.person}</span>
              <button className="text-primary block font-mono text-xs underline-offset-2 hover:underline" onClick={() => setCard(x.card_id)}>{x.card_no}</button>
              {x.card_held && <Badge variant="destructive">Card held</Badge>}</TableCell>
            <TableCell className="max-w-md align-top text-sm whitespace-pre-wrap">{x.note}
              {x.outcome && <div className="text-muted-foreground mt-1 text-xs">Closed by {x.closed_by}: {x.outcome}</div>}</TableCell>
            <TableCell className="align-top">{x.status === "open" ? <Badge variant="destructive">Open</Badge> : <Badge variant="secondary">Closed</Badge>}</TableCell>
            <TableCell className="text-right align-top">{x.status === "open" &&
              <Button size="sm" variant="outline" onClick={() => { setErr(null); setOutcome(""); setClosing(x) }}><ShieldAlert /> Close</Button>}</TableCell>
          </TableRow>
        ))}</TableBody>
      </Table>{!data.length && <Empty>No reports.</Empty>}</Card>
      <Dialog open={!!closing} onOpenChange={(o) => !o && setClosing(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Close the report on {closing?.person}</DialogTitle>
            <DialogDescription>Write what was done. Closing does not release a held card: approve it under Card printing.</DialogDescription>
          </DialogHeader>
          <ErrorNote message={err} />
          <div className="grid gap-2"><Label htmlFor="outc">What was done</Label>
            <Textarea id="outc" value={outcome} maxLength={1000} onChange={(e) => setOutcome(e.target.value)} placeholder="e.g. Called the partner, identity confirmed" /></div>
          <DialogFooter><Button disabled={outcome.trim().length < 10} onClick={() => void close()}>Close report</Button></DialogFooter>
        </DialogContent>
      </Dialog>
      <CardDialog cardId={card} onClose={() => setCard(null)} onChanged={() => void reload()} />
    </>
  )
}
