/** Looking up a card, stopping it or its holder, and lifting a stop. */

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { Ban, Undo2, UserX } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { listenForScans, readCode } from "@/lib/scanner"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { doorAnswer } from "./words"

/** The answer from POST /api/site/card. */
type Found = {
  card_ref: string; card_no: string; valid_from: string | null; valid_to: string | null; mine: boolean
  state: "active" | "card_stopped" | "person_stopped" | "ended" | "not_yet" | "expired" | "visitor" | "visitor_unused"
  used: { event_at: string; result: string; door: string }[]
}
type Stop = { kind: "card" | "person"; ref: string; cards: string; reason: string; made_by: string; blocked_at: string }

/** An answer disappears by itself, as on the Scan page in central. */
const CLEAR_AFTER = 60_000
const STATE: Record<Found["state"], [title: string, text: string]> = {
  active: ["Active", "The card is in use at this site. The doors still decide where it may go."],
  card_stopped: ["Stopped", "The card was stopped at this site. Do not let the person in with it."],
  person_stopped: ["Stopped", "The holder was stopped at this site. Do not let them in."],
  ended: ["Not active", "The card is no longer in use. Do not let the person in with it."],
  not_yet: ["Not active", "The card is not valid yet."],
  expired: ["Not active", "The card has expired."],
  visitor: ["Visitor", "A visitor has this card. It opens common areas only. To stop it, end the visit under Visitor cards."],
  visitor_unused: ["Not active", "A visitor card that nobody should have now. Take it back."],
}

/** Asks for a reason, and does it. do() throws to show an error and keep the dialog open. */
function ReasonDialog({ title, description, label, run, onClose }: {
  title: string; description: string; label: string; run: (reason: string) => Promise<unknown>; onClose: () => void
}) {
  const [reason, setReason] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setError(null)
    try { await run(reason.trim()); onClose() } catch (err) { setError((err as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{description}</DialogDescription></DialogHeader>
        <form id="reason-form" className="grid gap-2" onSubmit={(e) => void submit(e)}>
          <ErrorNote message={error} />
          <Label htmlFor="reason">Reason</Label>
          <Input id="reason" value={reason} maxLength={200} autoFocus autoComplete="off" onChange={(e) => setReason(e.target.value)} />
          <p className="text-muted-foreground text-xs">Central SISAL also sees the reason. Do not write names or health details.</p>
        </form>
        <DialogFooter><Button type="submit" form="reason-form" disabled={busy || reason.trim().length < 5}>{label}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Type a card number or scan the QR code. */
export function CardPage({ admin }: { admin: boolean }) {
  const [text, setText] = useState("")
  const [found, setFound] = useState<Found | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [asking, setAsking] = useState<Stop["kind"] | null>(null)
  const look = useCallback(async (what: string) => {
    setError(null)
    try { setFound(await api.post<Found>("/api/site/card", { text: what })) } catch (e) { setFound(null); setError((e as Error).message) }
  }, [])
  const busy = useRef(false)
  useEffect(() => { busy.current = asking !== null }, [asking])
  useEffect(() => listenForScans((b) => {
    const code = readCode(b.text)
    if (code?.kind !== "card" || busy.current) return false        // not while a stop is being written: it could hit another card
    setText("")
    void look(code.ref)
    return true
  }), [look])
  useEffect(() => {
    if (!found || asking) return
    const t = setTimeout(() => setFound(null), CLEAR_AFTER)
    return () => clearTimeout(t)
  }, [found, asking])

  const ok = found?.state === "active", visitor = found?.state.startsWith("visitor")
  return (
    <>
      <PageHeader title="Check a card" description="Works without contact with central SISAL. Every look-up is logged." />
      <form className="mb-6 flex max-w-xl gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) void look(text.trim()); setText("") }}>
        <Input autoFocus aria-label="Card number or code" placeholder="Scan the card, or type the card number" value={text} maxLength={300} autoComplete="off" spellCheck={false}
          onChange={(e) => setText(e.target.value)} />
        <Button type="submit" variant="secondary">Look up</Button>
      </form>
      <div className="max-w-3xl"><ErrorNote message={error} /></div>
      {found && (
        <section aria-label="Answer" className="grid max-w-3xl gap-4">
          <div role="status" className="rounded-lg px-6 py-5 text-white" style={{ background: ok || found.state === "visitor" ? "#14693c" : "#a81e1e" }}>
            <div className="text-4xl font-bold">{STATE[found.state][0]}</div>
            <div className="mt-1 text-base">{STATE[found.state][1]}</div>
          </div>
          <Section title={`Card ${found.card_no}`} description={found.valid_to ? `Valid to ${fmtDate(found.valid_to)}` : undefined}
            action={visitor ? undefined : found.mine ? <span className="text-muted-foreground text-sm">Your own card</span> : (
              <div className="flex flex-wrap justify-end gap-2">
                {(ok || found.state === "person_stopped") && <Button variant="destructive" onClick={() => setAsking("card")}><Ban /> Stop card</Button>}
                {admin && (ok || found.state === "card_stopped") && <Button variant="outline" onClick={() => setAsking("person")}><UserX /> Stop holder</Button>}
              </div>
            )}>
            <h3 className="mb-2 text-sm font-medium">Last used here</h3>
            {found.used.length ? (
              <ul className="grid gap-1.5 text-sm">{found.used.map((u) => (
                <li key={u.event_at} className="flex items-center gap-3">
                  <span className="text-muted-foreground tabular-nums">{fmtTime(u.event_at)}</span><span className="flex-1">{u.door}</span>
                  <StatusBadge status={u.result === "allow" ? "allow" : "deny"} label={doorAnswer(u.result)} />
                </li>
              ))}</ul>
            ) : <Empty>Not used at any door here.</Empty>}
          </Section>
        </section>
      )}
      {found && asking && (
        <ReasonDialog title={asking === "card" ? `Stop card ${found.card_no}` : `Stop the holder of ${found.card_no}`} label={asking === "card" ? "Stop card" : "Stop holder"}
          description={asking === "card" ? "The card stops at every door at this site at once. An admin can lift it. Other sites are not affected until central decides."
            : "Every card this person has stops at every door at this site at once. If they work here, they can no longer sign in either."}
          run={async (reason) => { await api.post("/api/site/stops", { card: found.card_ref, kind: asking, reason }); await look(found.card_no) }} onClose={() => setAsking(null)} />
      )}
    </>
  )
}

/** Everything stopped at this site. */
export function StopsPage({ admin }: { admin: boolean }) {
  const { data, error, reload } = useApi<Stop[]>("/api/site/stops")
  const [lifting, setLifting] = useState<Stop | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Stopped here" description="Cards and people stopped at this site. What central SISAL has stopped is not on this list, and cannot be lifted here." />
      <Card className="py-0"><Table>
        <TableHeader><TableRow><TableHead>Since</TableHead><TableHead>What</TableHead><TableHead>Card</TableHead><TableHead>Reason</TableHead><TableHead>By</TableHead>{admin && <TableHead />}</TableRow></TableHeader>
        <TableBody>{data.map((s) => (
          <TableRow key={s.kind + s.ref}>
            <TableCell className="text-muted-foreground tabular-nums">{fmtTime(s.blocked_at)}</TableCell>
            <TableCell>{s.kind === "card" ? "Card" : "Person"}</TableCell>
            <TableCell className="font-mono text-xs">{s.cards}</TableCell>
            <TableCell className="min-w-52 whitespace-normal break-words">{s.reason}</TableCell>
            <TableCell className="font-mono text-xs">{s.made_by}</TableCell>
            {admin && <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => setLifting(s)}><Undo2 /> Lift</Button></TableCell>}
          </TableRow>
        ))}</TableBody>
      </Table>{!data.length && <Empty>Nothing is stopped at this site.</Empty>}</Card>
      {!admin && data.length > 0 && <p className="text-muted-foreground mt-3 text-sm">Only an admin can lift a stop.</p>}
      {lifting && (
        <ReasonDialog title={lifting.kind === "card" ? `Lift the stop of card ${lifting.cards}` : `Lift the stop of the holder of ${lifting.cards}`} label="Lift the stop"
          description="The access that central SISAL has given counts again. If central has ended the card, it stays shut."
          run={async (reason) => { await api.post("/api/site/stops/lift", { kind: lifting.kind, ref: lifting.ref, reason }); await reload() }} onClose={() => setLifting(null)} />
      )}
    </>
  )
}
