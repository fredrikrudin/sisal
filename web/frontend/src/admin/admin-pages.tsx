/** The main admin pages: overview, people, approvals and log. */

import { looksLikePersonnummer, parsePersonnummer } from "@/lib/personnummer"
import { useState } from "react"
import { Ban, Check, CreditCard, Eye, Hourglass, KeyRound, Search, ShieldAlert, Siren, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, Stat, StatusBadge, PERSON_KIND } from "@/shared/bits"
import { VisitFacts, type Visit } from "./visit"
import { CardDialog } from "./cards"
import { DirectoryLinks, type DirectoryDefaults, type DirectoryLink } from "./directory-links"
import { PermitActions } from "./permits"
import { EnrolmentDialog, type PersonAccount } from "./enrolment"
import { IssueActions } from "./issue"
import { useAuth } from "@/lib/auth"

type Dash = {
  pending: number; security_reports: number; blocked: number; active_cards: number; denied_today: number; unreviewed_emergency: number
  recent: { at: string; person: string; door: string; result: string; reason: string }[]
}

/** What needs attention, and the latest door events. Not for issuers. */
export function Dashboard() {
  const { data, error } = useApi<Dash>("/api/admin/dashboard")
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Overview" description="What needs attention right now." />
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Waiting for approval" value={data.pending} icon={<Hourglass />} tone={data.pending ? "warn" : undefined} />
        <Stat label="Open security reports" value={data.security_reports} icon={<ShieldAlert />} tone={data.security_reports ? "warn" : undefined} />
        <Stat label="Active cards" value={data.active_cards} icon={<CreditCard />} />
        <Stat label="Refused taps" value={data.denied_today} icon={<ShieldAlert />} tone={data.denied_today ? "bad" : undefined} />
        <Stat label="Emergency use to review" value={data.unreviewed_emergency} icon={<Siren />} tone={data.unreviewed_emergency ? "bad" : "good"} />
      </div>
      <Section title="Latest door events">
        <Table>
          <TableHeader><TableRow><TableHead>Time</TableHead><TableHead>Person</TableHead><TableHead>Door</TableHead><TableHead>Reason</TableHead><TableHead className="text-right">Result</TableHead></TableRow></TableHeader>
          <TableBody>
            {data.recent.map((e, i) => (
              <TableRow key={i}>
                <TableCell className="text-muted-foreground">{fmtTime(e.at)}</TableCell>
                <TableCell className="font-medium">{e.person}</TableCell>
                <TableCell>{e.door}</TableCell>
                <TableCell className="text-muted-foreground">{e.reason}</TableCell>
                <TableCell className="text-right"><StatusBadge status={e.result} /></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>
    </>
  )
}

type PersonRow = { id: number; name: string; kind: string; home_site: string; blocked: boolean; org: string | null; has_pnr: boolean }
type PersonFull = PersonRow & {
  cards: { id: number; card_no: string; status: string; design: string; kind: "id" | "permit"; valid_to: string; end_reason: string | null }[]
  rights: { zone: string; place: string; valid_to: string }[]
  events?: { at: string; door: string; result: string; reason: string }[]   // not for issuers
  visit: Visit | null                        // guests only: the latest visit
  accounts?: PersonAccount[]
  directory_links?: DirectoryLink[]          // full admins only
  directory_defaults?: DirectoryDefaults
}

/** Everything about one person, in a panel from the side. The server leaves out what an issuer may not see,
 *  so a missing part (events, directory_links) means "not allowed", not "empty". */
function PersonSheet({ id, onClose, onChanged }: { id: number | null; onClose: () => void; onChanged: () => void }) {
  const { data, reload } = useApi<PersonFull>(id ? `/api/admin/people/${id}` : null)
  const [pnrOpen, setPnrOpen] = useState(false)
  const [blockOpen, setBlockOpen] = useState(false)
  const [reason, setReason] = useState("")
  const [pnr, setPnr] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [cardOpen, setCardOpen] = useState<number | null>(null)
  const [enrolFor, setEnrolFor] = useState<PersonAccount | null>(null)
  const { me } = useAuth()
  const issuer = me?.account?.admin_role === "issuer"
  const p = id && data?.id === id ? data : null

  async function readPnr() {
    setErr(null)
    try {
      setPnr((await api.post<{ pnr: string }>(`/api/admin/people/${id}/pnr`, { reason })).pnr)
      setPnrOpen(false)
      setReason("")
    } catch (e) { setErr((e as Error).message) }
  }
  async function block(blocked: boolean) {
    setErr(null)
    try {
      await api.post(`/api/admin/people/${id}/block`, { blocked, reason })
      setBlockOpen(false)
      setReason("")
      await reload()
      onChanged()
    } catch (e) { setErr((e as Error).message) }
  }

  return (
    <Sheet open={id !== null} onOpenChange={(o) => { if (!o) { setPnr(null); onClose() } }}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        {!p ? <Loading /> : (
          <>
            <SheetHeader>
              <SheetTitle className="flex items-center gap-2">{p.name} {p.blocked && <StatusBadge status="blocked" />}</SheetTitle>
              <SheetDescription>{PERSON_KIND[p.kind] ?? p.kind}{p.org ? ` · ${p.org}` : ""} · home site {p.home_site}</SheetDescription>
            </SheetHeader>
            <div className="grid gap-6 px-4 pb-6">
              <ErrorNote message={err} />
              <div className="flex flex-wrap gap-2">
                {p.has_pnr && (
                  pnr ? <Badge variant="secondary" className="font-mono text-sm">{pnr}</Badge>
                      : <Button variant="outline" size="sm" onClick={() => { setErr(null); setPnrOpen(true) }}><Eye /> Show personnummer</Button>
                )}
                {!issuer && (p.blocked
                  ? <Button variant="outline" size="sm" onClick={() => void block(false)}><Check /> Lift block</Button>
                  : <Button variant="destructive" size="sm" onClick={() => { setErr(null); setBlockOpen(true) }}><Ban /> Block</Button>)}
              </div>
              {p.visit && <VisitFacts visit={p.visit} />}
              {!p.blocked && (!p.visit || !["ended", "overdue"].includes(p.visit.status)) && (
                <IssueActions personId={p.id} name={p.name} kind={p.kind} hasActiveCard={p.cards.some((c) => c.kind === "id" && c.status === "active")}
                  cardOnWay={p.cards.some((c) => c.kind === "id" && ["ordered", "approved", "produced"].includes(c.status))}
                  onDone={(cardId) => { void reload(); onChanged(); if (cardId) setCardOpen(cardId) }} />
              )}
              {!p.blocked && p.kind !== "guest" && p.cards.some((c) => c.kind === "id" && c.status !== "ended") && (
                <PermitActions personId={p.id} name={p.name} onDone={(cardId) => { void reload(); if (cardId) setCardOpen(cardId) }} />
              )}
              <div>
                <h3 className="mb-2 text-sm font-medium">Cards</h3>
                <Table><TableBody>
                  {p.cards.map((c) => (
                    <TableRow key={c.id} className="cursor-pointer" onClick={() => setCardOpen(c.id)} title="Preview and print">
                      <TableCell className="font-mono">{c.card_no}</TableCell><TableCell>{c.design}</TableCell>
                      <TableCell>{c.status === "ended" ? c.end_reason : fmtDate(c.valid_to)}</TableCell>
                      <TableCell className="text-right"><StatusBadge status={c.status} /></TableCell>
                    </TableRow>
                  ))}
                </TableBody></Table>
                {!p.cards.length && <Empty>No cards.</Empty>}
              </div>
              {p.directory_links && p.directory_defaults && <DirectoryLinks personId={p.id} links={p.directory_links} defaults={p.directory_defaults} onChanged={() => void reload()} />}
              {p.accounts && <div>
                <h3 className="mb-2 text-sm font-medium">Sign-in accounts</h3>
                <Table><TableBody>
                  {p.accounts.map((a) => (
                    <TableRow key={a.username}>
                      <TableCell className="font-mono">{a.username}</TableCell>
                      <TableCell className="text-muted-foreground">
                        {[a.passkeys ? `${a.passkeys} passkey${a.passkeys > 1 ? "s" : ""}` : null, a.totp ? "app" : null].filter(Boolean).join(", ") || "No second factor"}
                        {a.code_pending && " · code issued"}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button variant="outline" size="sm" onClick={() => setEnrolFor(a)}>
                          <KeyRound /> {a.passkeys || a.totp ? "Replace lost methods" : "Enrolment code"}
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody></Table>
                {!p.accounts.length && <Empty>No sign-in account.</Empty>}
              </div>}
              <div>
                <h3 className="mb-2 text-sm font-medium">Access</h3>
                <Table><TableBody>
                  {p.rights.map((r, i) => (
                    <TableRow key={i}><TableCell className="font-medium">{r.zone}</TableCell><TableCell>{r.place}</TableCell><TableCell className="text-right">{fmtDate(r.valid_to)}</TableCell></TableRow>
                  ))}
                </TableBody></Table>
                {!p.rights.length && <Empty>No access.</Empty>}
              </div>
              {p.events && <div>
                <h3 className="mb-2 text-sm font-medium">Latest events</h3>
                <Table><TableBody>
                  {p.events.slice(0, 10).map((e, i) => (
                    <TableRow key={i}><TableCell className="text-muted-foreground">{fmtTime(e.at)}</TableCell><TableCell>{e.door}</TableCell><TableCell className="text-right"><StatusBadge status={e.result} /></TableCell></TableRow>
                  ))}
                </TableBody></Table>
              </div>}
            </div>
          </>
        )}
        <Dialog open={pnrOpen} onOpenChange={setPnrOpen}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Why do you need the personnummer?</DialogTitle>
              <DialogDescription>Your reason is logged together with your name, and the log can be audited.</DialogDescription>
            </DialogHeader>
            <ErrorNote message={err} />
            <Textarea value={reason} maxLength={200} placeholder="e.g. Identity check when handing over a card" onChange={(e) => setReason(e.target.value)} />
            <DialogFooter><Button disabled={reason.trim().length < 10} onClick={() => void readPnr()}>Show</Button></DialogFooter>
          </DialogContent>
        </Dialog>
        <Dialog open={blockOpen} onOpenChange={setBlockOpen}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Block {p?.name}?</DialogTitle>
              <DialogDescription>Every card stops working, and the person is signed out at once. Blocks are sent to the sites first.</DialogDescription>
            </DialogHeader>
            <ErrorNote message={err} />
            <div className="grid gap-2"><Label htmlFor="br">Reason</Label><Input id="br" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} /></div>
            <DialogFooter><Button variant="destructive" disabled={reason.trim().length < 5} onClick={() => void block(true)}>Block</Button></DialogFooter>
          </DialogContent>
        </Dialog>
        <CardDialog cardId={cardOpen} onClose={() => setCardOpen(null)} onChanged={() => void reload()} />
        {p && <EnrolmentDialog personId={p.id} name={p.name} account={enrolFor} onClose={() => setEnrolFor(null)} onIssued={() => void reload()} />}
      </SheetContent>
    </Sheet>
  )
}

/** Search. Ten or more digits are read as a personnummer and checked before anything is sent. */
export function People() {
  const [q, setQ] = useState("")
  const [query, setQuery] = useState("")
  const [open, setOpen] = useState<number | null>(null)
  const { data, error, reload } = useApi<PersonRow[]>(`/api/admin/people?q=${encodeURIComponent(query)}`)
  const pnr = looksLikePersonnummer(q) ? parsePersonnummer(q) : null      // same rules as the server, for quick feedback
  const pnrError = pnr && !pnr.ok ? pnr.error : null
  return (
    <>
      <PageHeader title="People" description="Search by name, or by the full personnummer (exact match only)." />
      <form className="mb-4 grid max-w-md gap-1.5" onSubmit={(e) => { e.preventDefault(); if (!pnrError) setQuery(pnr?.ok ? pnr.value.formatted : q) }}>
        <div className="flex gap-2">
          <Input placeholder="Name or YYYYMMDD-NNNN" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)}
            aria-invalid={!!pnrError} aria-describedby={pnrError ? "pnr-error" : undefined} />
          <Button type="submit" variant="secondary" disabled={!!pnrError}><Search /> Search</Button>
        </div>
        {pnrError && <p id="pnr-error" role="alert" className="text-destructive text-sm">Not a valid personnummer or samordningsnummer: {pnrError}</p>}
        {pnr?.ok && pnr.value.coordination && <p className="text-muted-foreground text-sm">Samordningsnummer</p>}
      </form>
      <ErrorNote message={error} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Name</TableHead><TableHead>Type</TableHead><TableHead>Company</TableHead><TableHead>Home site</TableHead><TableHead className="text-right">Status</TableHead></TableRow></TableHeader>
          <TableBody>
            {data?.map((p) => (
              <TableRow key={p.id} className="cursor-pointer" onClick={() => setOpen(p.id)}>
                <TableCell className="font-medium">{p.name}</TableCell>
                <TableCell className="capitalize">{p.kind}</TableCell>
                <TableCell>{p.org ?? "–"}</TableCell>
                <TableCell>{p.home_site}</TableCell>
                <TableCell className="text-right"><StatusBadge status={p.blocked ? "blocked" : "active"} /></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {data && !data.length && <Empty>Nobody found.</Empty>}
      </Card>
      <PersonSheet id={open} onClose={() => setOpen(null)} onChanged={() => void reload()} />
    </>
  )
}

type Req = { id: number; person: string; what: string; place: string; reason: string; requested_by: string; cost_center: string | null; status: string; created_at: string; own: boolean }

/** Access requests: waiting and decided. Card orders are approved under Card printing instead. */
export function Approvals() {
  const { data, error, reload } = useApi<Req[]>("/api/admin/requests")
  const [err, setErr] = useState<string | null>(null)
  async function decide(id: number, approve: boolean) {
    setErr(null)
    try {
      await api.post(`/api/admin/requests/${id}`, { approve })
      await reload()
    } catch (e) { setErr((e as Error).message) }
  }
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const pending = data.filter((r) => r.status === "pending")
  const done = data.filter((r) => r.status !== "pending")
  const rows = (list: Req[], actions: boolean) => (
    <Card className="py-0">
      <Table>
        <TableHeader><TableRow><TableHead>Person</TableHead><TableHead>Asks for</TableHead><TableHead>Reason</TableHead><TableHead>Asked by</TableHead><TableHead className="text-right">{actions ? "" : "Status"}</TableHead></TableRow></TableHeader>
        <TableBody>
          {list.map((r) => (
            <TableRow key={r.id}>
              <TableCell className="font-medium">{r.person}<div className="text-muted-foreground text-xs">{fmtDate(r.created_at)}</div></TableCell>
              <TableCell>{r.what}<div className="text-muted-foreground text-xs">{r.place}{r.cost_center ? ` · ${r.cost_center}` : ""}</div></TableCell>
              <TableCell className="max-w-xs whitespace-normal">{r.reason}</TableCell>
              <TableCell>{r.requested_by}</TableCell>
              <TableCell className="text-right">
                {actions ? (
                  r.own ? <span className="text-muted-foreground text-xs">Someone else must decide</span> : (
                    <div className="flex justify-end gap-2">
                      <Button size="sm" variant="outline" onClick={() => void decide(r.id, false)}><X /> Deny</Button>
                      <Button size="sm" onClick={() => void decide(r.id, true)}><Check /> Approve</Button>
                    </div>
                  )
                ) : <StatusBadge status={r.status} />}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {!list.length && <Empty>Nothing here.</Empty>}
    </Card>
  )
  return (
    <>
      <PageHeader title="Approvals" description="Nobody can approve their own request, or one they made for someone else." />
      <ErrorNote message={err} />
      <Tabs defaultValue="pending">
        <TabsList><TabsTrigger value="pending">Waiting ({pending.length})</TabsTrigger><TabsTrigger value="done">Decided</TabsTrigger></TabsList>
        <TabsContent value="pending">{rows(pending, true)}</TabsContent>
        <TabsContent value="done">{rows(done, false)}</TabsContent>
      </Tabs>
    </>
  )
}

type Log = { changes: { at: string; who: string; what: string; detail: string }[]; sensitive_reads: { at: string; by: string; person: string; reason: string }[] }

/** Changes, and readings of personnummer. Not for issuers. */
export function AuditLog() {
  const { data, error } = useApi<Log>("/api/admin/log")
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Log" description="Every change and every reading of sensitive data, with who and when." />
      <Tabs defaultValue="changes">
        <TabsList><TabsTrigger value="changes">Changes</TabsTrigger><TabsTrigger value="reads">Personnummer readings</TabsTrigger></TabsList>
        <TabsContent value="changes">
          <Card className="py-0"><Table>
            <TableHeader><TableRow><TableHead>Time</TableHead><TableHead>Who</TableHead><TableHead>What</TableHead><TableHead>Detail</TableHead></TableRow></TableHeader>
            <TableBody>{data.changes.map((c, i) => (
              <TableRow key={i}><TableCell className="text-muted-foreground">{fmtTime(c.at)}</TableCell><TableCell className="font-mono text-xs">{c.who}</TableCell><TableCell>{c.what}</TableCell><TableCell className="text-muted-foreground">{c.detail}</TableCell></TableRow>
            ))}</TableBody>
          </Table>{!data.changes.length && <Empty>No changes yet.</Empty>}</Card>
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
