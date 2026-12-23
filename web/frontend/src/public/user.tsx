/** The user view: the card holder's own cards, access, requests and door events. All pages read one overview. */

import { useState } from "react"
import { CalendarClock, CreditCard, DoorOpen, Eye, FileCheck, Hourglass, ShieldAlert } from "lucide-react"
import { Link } from "react-router"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { fmtDate, fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, Stat, StatusBadge, endReason } from "@/shared/bits"
import { GuestsToAnswer } from "./guests"
import { ConsentBadge, ConsentForm, type ConsentData, type ConsentState } from "@/shared/consent"
import { CardPreview, type CardLayout } from "@/shared/id-card"

type UserCard = { id: number; card_no: string; design: string; status: string; valid_to: string; end_reason: string | null; consent: ConsentState }
/** The answer from GET /api/user/overview. */
export type UserOverview = {
  name: string
  cards: UserCard[]
  card_time: { day: string; week: number; time: string; place: string; site: string } | null       // when to come for a card
  rights: { zone: string; place: string; valid_to: string; mfa: boolean }[]
  requests: { id: number; what: string; place: string; status: string; created_at: string }[]
  events: { at: string; door: string; result: string }[]
}

// Band colours of the agreed card design
const BAND: Record<string, string> = { Employee: "#12407F", Contractor: "#A33B00", Visitor: "#3A3F45" }

const useOverview = () => useApi<UserOverview>("/api/user/overview")

/** One card in the list, with its status and what the holder can do with it. */
function IdCard({ card, onReport, onPreview, onConsent }: { card: UserCard; onReport?: () => void; onPreview?: () => void; onConsent?: () => void }) {
  const ended = card.status === "ended"
  return (
    <Card className={`relative overflow-hidden py-0 ${ended ? "opacity-60" : ""}`}>
      <div className="h-2" style={{ background: BAND[card.design] ?? BAND.Employee }} />
      <CardContent className="grid gap-4 p-5">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-muted-foreground text-xs uppercase tracking-wide">{card.design} card</p>
            <p className="font-mono text-lg font-semibold">{card.card_no}</p>
          </div>
          <StatusBadge status={card.status} />
        </div>
        <div className="flex items-end justify-between text-sm">
          <div>
            <p className="text-muted-foreground text-xs">{ended ? "Ended" : "Valid to"}</p>
            <p>{ended ? endReason(card.end_reason) : fmtDate(card.valid_to)}</p>
          </div>
          <div className="flex gap-2">
            {onPreview && card.status !== "ended" && <Button variant="ghost" size="sm" onClick={onPreview}><Eye /> Preview</Button>}
            {onReport && card.status === "active" && (
              <Button variant="outline" size="sm" onClick={onReport}><ShieldAlert /> Report lost</Button>
            )}
          </div>
        </div>
        {onConsent && !ended && (
          <div className="flex items-center justify-between gap-2 border-t pt-3">
            <div className="grid gap-1"><ConsentBadge status={card.consent.status} />{card.consent.at && <span className="text-muted-foreground text-xs">{fmtTime(card.consent.at)}</span>}</div>
            <Button variant={waits(card) ? "default" : "ghost"} size="sm" onClick={onConsent}><FileCheck /> {card.consent.status === "none" ? "Read and answer" : "Read or change"}</Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

/** A new card that cannot be handed over until the holder has answered. */
const waits = (c: UserCard) => c.consent.status === "none" && ["ordered", "approved", "produced"].includes(c.status)

/** On the start page: a card on its way needs an answer about consent. */
function ConsentToAnswer({ cards }: { cards: UserCard[] }) {
  if (!cards.some(waits)) return null
  return (
    <Alert className="mb-6"><FileCheck /><AlertDescription>
      <span>You are getting a new card. Read about your personal data and security vetting, and say whether you consent. <Link className="underline" to="/user/cards">Read and answer</Link></span>
    </AlertDescription></Alert>
  )
}

/** The text and my answer for one of my cards. */
function ConsentDialog({ card, onClose, onSaved }: { card: UserCard | null; onClose: () => void; onSaved: () => Promise<unknown> }) {
  const { data, error, reload } = useApi<ConsentData>(card ? `/api/user/cards/${card.id}/consent` : null)
  return (
    <Dialog open={!!card} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Consent for your card</DialogTitle>
          <DialogDescription>You can come back here and change your answer, or withdraw it, at any time.</DialogDescription>
        </DialogHeader>
        <ErrorNote message={error} />
        {data && data.card_no === card?.card_no ? <ConsentForm data={data} onAnswer={async (a) => { await api.post(`/api/user/cards/${card.id}/consent`, a); await reload(); await onSaved() }} /> : !error && <Loading />}
      </DialogContent>
    </Dialog>
  )
}

/** The start page. */
export function UserHome() {
  const { data, error, loading } = useOverview()
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  const active = data.cards.filter((c) => c.status === "active")
  return (
    <>
      <PageHeader title={`Hello, ${data.name.split(" ")[0]}`} description="Your cards, your access and what is happening with your requests." />
      {data.card_time && (
        <Alert className="mb-6"><CalendarClock /><AlertDescription>
          <span>Your time to get your card is <strong>{new Date(data.card_time.day + "T00:00:00Z").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" })} at {data.card_time.time}</strong> (week {data.card_time.week}), {data.card_time.place}{data.card_time.place === data.card_time.site ? "" : `, ${data.card_time.site}`}. Bring a passport, national ID card or driving licence.</span>
        </AlertDescription></Alert>
      )}
      <ConsentToAnswer cards={data.cards} />
      <GuestsToAnswer />
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <Stat label="Active cards" value={active.length} icon={<CreditCard />} />
        <Stat label="Zones you can enter" value={data.rights.length} icon={<DoorOpen />} />
        <Stat label="Waiting for approval" value={data.requests.filter((r) => r.status === "pending").length}
          icon={<Hourglass />} tone={data.requests.some((r) => r.status === "pending") ? "warn" : undefined} />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Your cards">
          <div className="grid gap-3">{active.map((c) => <IdCard key={c.id} card={c} />)}</div>
          {!active.length && <Empty>No active card.</Empty>}
        </Section>
        <Section title="Recent activity" description="Your last taps at doors.">
          <Table>
            <TableBody>
              {data.events.slice(0, 8).map((e, i) => (
                <TableRow key={i}>
                  <TableCell className="text-muted-foreground w-36">{fmtTime(e.at)}</TableCell>
                  <TableCell>{e.door}</TableCell>
                  <TableCell className="text-right"><StatusBadge status={e.result} label={e.result === "allow" ? "Opened" : "Refused"} /></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Section>
      </div>
    </>
  )
}

/** Own cards: preview, and report one as lost, stolen or damaged. A report ends the card at once. */
export function UserCards() {
  const { data, error, loading, reload } = useOverview()
  const [report, setReport] = useState<UserCard | null>(null)
  const [consent, setConsent] = useState<UserCard | null>(null)
  const [preview, setPreview] = useState<CardLayout | null>(null)
  const [reason, setReason] = useState("lost")
  const [err, setErr] = useState<string | null>(null)
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  async function send() {
    try {
      await api.post("/api/user/cards/report", { card_id: report!.id, reason })
      setReport(null)
      await reload()
    } catch (e) {
      setErr((e as Error).message)
    }
  }
  return (
    <>
      <PageHeader title="Cards" description="Report a lost card at once. It stops working at every door as soon as the sites receive the block." />
      <ErrorNote message={err} />
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {data.cards.map((c) => (
          <IdCard key={c.id} card={c} onReport={() => setReport(c)} onConsent={() => setConsent(c)}
            onPreview={() => void api.get<{ layout: CardLayout }>(`/api/user/cards/${c.id}/preview`).then((r) => setPreview(r.layout), (e) => setErr((e as Error).message))} />
        ))}
      </div>
      <ConsentDialog card={consent} onClose={() => setConsent(null)} onSaved={reload} />
      <Dialog open={!!preview} onOpenChange={(o) => !o && setPreview(null)}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>Your card</DialogTitle>
            <DialogDescription>How your card looks. Cards are printed by security staff, never by yourself.</DialogDescription>
          </DialogHeader>
          {preview && <CardPreview layout={preview} />}
        </DialogContent>
      </Dialog>
      <Dialog open={!!report} onOpenChange={(o) => !o && setReport(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Report card {report?.card_no}</DialogTitle>
            <DialogDescription>The card is ended for good. Contact the service desk for a new one.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label>What happened?</Label>
            <Select value={reason} onValueChange={setReason}>
              <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="lost">Lost</SelectItem>
                <SelectItem value="stolen">Stolen</SelectItem>
                <SelectItem value="damaged">Damaged</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setReport(null)}>Cancel</Button>
            <Button variant="destructive" onClick={() => void send()}>End the card</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** Own access and requests, and the form to ask for more. */
export function UserAccess() {
  const { data, error, loading, reload } = useOverview()
  const catalog = useApi<{ places: string[]; zones_at: Record<string, string[]> }>("/api/user/catalog")
  const [zone, setZone] = useState("")
  const [place, setPlace] = useState("")
  const [reason, setReason] = useState("")
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  async function submit() {
    try {
      await api.post("/api/user/requests", { zone, place, reason })
      setMsg({ ok: true, text: "Sent. Your manager and the zone owner will be asked to approve it." })
      setReason("")
      await reload()
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message })
    }
  }
  return (
    <>
      <PageHeader title="Access" description="Where you can go today, and requests for more." />
      <div className="grid gap-6 lg:grid-cols-5">
        <div className="grid gap-6 lg:col-span-3">
          <Section title="Your access">
            <Table>
              <TableHeader><TableRow><TableHead>Zone</TableHead><TableHead>Within</TableHead><TableHead>Ends</TableHead><TableHead /></TableRow></TableHeader>
              <TableBody>
                {data.rights.map((r, i) => (
                  <TableRow key={i}>
                    <TableCell className="font-medium">{r.zone}</TableCell>
                    <TableCell>{r.place}</TableCell>
                    <TableCell>{fmtDate(r.valid_to)}</TableCell>
                    <TableCell className="text-right">{r.mfa && <StatusBadge status="pending" label="Card + PIN" />}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Section>
          <Section title="Your requests">
            {data.requests.length ? (
              <Table>
                <TableBody>
                  {data.requests.map((r) => (
                    <TableRow key={r.id}>
                      <TableCell>{r.what}</TableCell><TableCell>{r.place}</TableCell>
                      <TableCell className="text-muted-foreground">{fmtDate(r.created_at)}</TableCell>
                      <TableCell className="text-right"><StatusBadge status={r.status} /></TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : <Empty>No requests.</Empty>}
          </Section>
        </div>
        <div className="lg:col-span-2">
        <Section title="Ask for access" description="Approval is needed before anything changes.">
          <div className="grid gap-4">
            {msg && (msg.ok ? <p className="text-success text-sm">{msg.text}</p> : <ErrorNote message={msg.text} />)}
            <div className="grid gap-2">
              <Label>Where</Label>
              <Select value={place} onValueChange={(p) => { setPlace(p); if (!catalog.data?.zones_at[p]?.includes(zone)) setZone("") }}>
                <SelectTrigger className="w-full"><SelectValue placeholder="Choose a place" /></SelectTrigger>
                <SelectContent>{catalog.data?.places.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label>Zone</Label>
              <Select value={zone} onValueChange={setZone} disabled={!place}>
                <SelectTrigger className="w-full"><SelectValue placeholder={place ? "Choose a zone" : "Choose the place first"} /></SelectTrigger>
                <SelectContent>{(catalog.data?.zones_at[place] ?? []).map((z) => <SelectItem key={z} value={z}>{z}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="why">Why do you need it?</Label>
              <Textarea id="why" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} />
            </div>
            <Button disabled={!zone || !place || reason.trim().length < 5} onClick={() => void submit()}>Send request</Button>
          </div>
        </Section>
        </div>
      </div>
    </>
  )
}

/** The latest door events. */
export function UserActivity() {
  const { data, error, loading } = useOverview()
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  return (
    <>
      <PageHeader title="Activity" description="Your own door events. You see only your own." />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Time</TableHead><TableHead>Door</TableHead><TableHead className="text-right">Result</TableHead></TableRow></TableHeader>
          <TableBody>
            {data.events.map((e, i) => (
              <TableRow key={i}>
                <TableCell className="text-muted-foreground">{fmtTime(e.at)}</TableCell>
                <TableCell>{e.door}</TableCell>
                <TableCell className="text-right"><StatusBadge status={e.result} label={e.result === "allow" ? "Opened" : "Refused"} /></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
    </>
  )
}
