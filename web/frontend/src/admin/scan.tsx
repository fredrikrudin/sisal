/** Scanning at the desk: check a card, reissue it, and check guests in and out.
 *  A USB scanner works on every admin page. On the Scan page the answer is shown on the page; anywhere else it opens
 *  on top, so nothing the user was doing is lost. */

import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { Link, useLocation, useParams } from "react-router"
import { CreditCard, LogOut, ScanLine, UserCheck } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { isPassportPart, listenForScans, readCode, readLicence, readPassport, type Burst, type Code, type IdScan } from "@/lib/scanner"
import { parsePersonnummer } from "@/lib/personnummer"
import { fmtDate, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader } from "@/shared/bits"
import { CardFront } from "@/shared/id-card"
import { CardDialog, type AdminCard } from "./cards"
import { ArrivedDialog, CheckOutDialog } from "./guests"
import { IssueActions } from "./issue"
import { ScannerContext, useScanner, type Scan } from "./scanner-context"
import { VisitFacts, visitDays, type Visit } from "./visit"

const SCAN_PAGE = "/admin/scan"
/** An answer disappears by itself, so that nobody's photo stays on an unattended screen. */
const CLEAR_AFTER = 60_000
const NO_CHECK_OPEN = "That was an ID document. Open the identity check for the person first, then scan it."
const PART = "Only a part of the passport was read. Scan both lines under the photo in one go."
const NOT_A_CODE = "That is not a card or ticket from SISAL, or the scanner is set up wrong."

/** Listens for scans on every page inside it. */
export function ScannerProvider({ children }: { children: ReactNode }) {
  const [scan, setScan] = useState<Scan | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const { pathname } = useLocation()
  const onScanPage = pathname === SCAN_PAGE
  const test = useRef<((b: Burst) => void) | null>(null)
  const idChecks = useRef<((doc: IdScan) => void)[]>([])
  const before = useRef<Element | null>(null)           // where the user was working when the answer opened on top
  const latest = useRef({ ref: "", at: 0, n: 0 })

  const show = useCallback((code: Code) => {
    const l = latest.current
    if (busy) { setProblem("Finish or close this window before you scan the next one."); return }
    const again = l.ref === code.ref && Date.now() - l.at < 1500     // a scanner on a stand reads the same card twice
    latest.current = { ref: code.ref, at: Date.now(), n: again ? l.n : l.n + 1 }
    setProblem(null)
    if (!scan) before.current = document.activeElement
    setScan({ ...code, n: latest.current.n })
  }, [busy, scan])
  const submit = useCallback((text: string) => {
    const code = readCode(text)
    if (code) show(code)
    else { setScan(null); setProblem(NOT_A_CODE) }
  }, [show])
  const clear = useCallback(() => { setScan(null); setProblem(null); setBusy(false) }, [])
  const intercept = useCallback((fn: ((b: Burst) => void) | null) => { test.current = fn }, [])
  const onIdScan = useCallback((fn: (doc: IdScan) => void) => {
    idChecks.current.push(fn)                           // the last one is the form on top
    return () => { idChecks.current = idChecks.current.filter((x) => x !== fn) }
  }, [])

  const handle = useRef<(b: Burst) => boolean>(() => false)
  useEffect(() => { handle.current = (b) => {
    if (test.current) { test.current(b); return true }
    const code = readCode(b.text)
    if (code) { show(code); return true }
    const digits = readLicence(b.text), lines = readPassport(b.text)
    const doc: IdScan | null = lines ? { kind: "passport", code: lines } : digits ? { kind: "driving_licence", code: digits } : null
    const refuse = (why: string) => { setScan(busy ? (s) => s : null); setProblem(why); return true }     // never left in a field
    if (doc && idChecks.current.length) { setProblem(null); idChecks.current.at(-1)!(doc); return true }
    if (lines || (digits && parsePersonnummer(digits).ok)) return refuse(NO_CHECK_OPEN)
    if (isPassportPart(b.text)) return refuse(PART)
    if (onScanPage && !busy && b.end === "Enter" && b.text.length >= 12) { submit(b.text); return true }    // an old answer must not stay
    return false
  } })
  useEffect(() => listenForScans((b) => handle.current(b)), [])      // once: starting over in the middle of a scan would lose its first half
  useEffect(() => {
    if (!scan || busy) return
    const t = setTimeout(clear, CLEAR_AFTER)
    return () => clearTimeout(t)
  }, [scan, busy, clear])
  const bar = !!problem && (busy || !onScanPage)
  useEffect(() => {
    if (!bar) return
    const t = setTimeout(() => setProblem(null), 6000)
    return () => clearTimeout(t)
  }, [bar, problem])

  return (
    <ScannerContext.Provider value={{ scan, problem, submit, clear, setBusy, intercept, onIdScan }}>
      {children}
      <Dialog open={!!scan && !onScanPage} onOpenChange={(o) => !o && clear()}>
        <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl"
          onCloseAutoFocus={() => { if (before.current instanceof HTMLElement) before.current.focus() }}>
          <DialogHeader>
            <DialogTitle>{scan?.kind === "ticket" ? "Scanned ticket" : "Scanned card"}</DialogTitle>
            <DialogDescription>Scan the next one, or close this to go on with what you were doing.</DialogDescription>
          </DialogHeader>
          {scan && !onScanPage && <ScanAnswer key={scan.n} code={scan} />}
        </DialogContent>
      </Dialog>
      {bar && createPortal(        // straight in the body: an open dialog hides the rest of the page from screen readers
        <div role="alert" className="bg-destructive fixed inset-x-0 top-0 z-[100] p-3 text-center text-sm font-medium text-white">{problem}</div>, document.body)}
    </ScannerContext.Provider>
  )
}

/** The Scan page: always ready for the next card. */
export function ScanPage() {
  const { scan, problem, submit, clear } = useScanner()
  const [purpose, setPurpose] = useState<"check" | "reissue">("check")
  const [text, setText] = useState("")
  useEffect(() => clear, [clear])                       // leaving the page takes the answer away
  const choose = (p: typeof purpose) => { setPurpose(p); clear() }
  function send(e: FormEvent) {
    e.preventDefault()
    if (text.trim()) submit(text)
    setText("")
  }
  return (
    <>
      <PageHeader title="Scan a card" description="Scan the QR code on a card. Every check is logged."
        actions={<Button variant="outline" asChild><Link to="/admin/scanner-test">Test the scanner</Link></Button>} />
      <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="What to do with the card">
        <Button variant={purpose === "check" ? "default" : "outline"} aria-pressed={purpose === "check"} onClick={() => choose("check")}><ScanLine /> Check the card</Button>
        <Button variant={purpose === "reissue" ? "default" : "outline"} aria-pressed={purpose === "reissue"} onClick={() => choose("reissue")}><CreditCard /> Reissue the card</Button>
      </div>
      <form className="mb-6 flex max-w-xl gap-2" onSubmit={send}>
        <Input autoFocus aria-label="Code from the card" placeholder="Ready to scan. You can also paste the link from the card" value={text} maxLength={300}
          autoComplete="off" spellCheck={false} onChange={(e) => setText(e.target.value)} />
        <Button type="submit" variant="secondary">Look up</Button>
      </form>
      {problem && !scan && (
        <Alert variant="destructive" className="max-w-xl"><AlertDescription>
          <p>{problem} <Link className="underline" to="/admin/scanner-test">Test the scanner</Link></p>
        </AlertDescription></Alert>
      )}
      {scan && <ScanAnswer key={scan.n} code={scan} reissue={purpose === "reissue"} />}
    </>
  )
}

/** Staff followed "Staff: show photo" from a card they scanned with a phone. */
export function StaffScan() {
  const { ref = "" } = useParams()
  return (
    <>
      <PageHeader title="Scanned card" description="Checked from the QR code. This check is logged." />
      <ScanAnswer key={ref} code={{ kind: "card", ref }} />
    </>
  )
}

/** The answer to one scan. */
function ScanAnswer({ code, reissue }: { code: Code; reissue?: boolean }) {
  return code.kind === "ticket" ? <TicketAnswer code={code.ref} /> : <CardAnswer qr={code.ref} reissue={reissue} />
}

/** The green or red field, in the colours of the public scan page. */
function Verdict({ ok, title, children }: { ok: boolean; title: string; children: ReactNode }) {
  return (
    <div role="status" className="rounded-lg px-6 py-5 text-white" style={{ background: ok ? "#14693c" : "#a81e1e" }}>
      <div className="text-4xl font-bold">{title}</div>
      <div className="mt-1 text-base">{children}</div>
    </div>
  )
}

/** From scan_staff() in repo.py. person_id is empty for a card at another site than the admin's. */
type StaffScan = {
  card_id: number; active: boolean; reason: string; card_no: string; kind: "id" | "permit"; person_id: number | null; check_out: number | null
}
type PersonCards = { id: number; name: string; kind: string; blocked: boolean; cards: { id: number; kind: string; status: string }[]; visit: Visit | null }

/** What each reason from scan_staff() means. Any other value is the reason the card ended. */
const reasons: Record<string, string> = {
  blocked: "The person is blocked.", expired: "The card has expired.",
  ordered: "The card is ordered but not handed over.", approved: "The card is approved but not printed.",
  produced: "The card is printed but not handed over.", clearance: "The person is no longer cleared for a level on it.",
}

/** Is the card active, who does it belong to, and what can be done with it. */
function CardAnswer({ qr, reissue }: { qr: string; reissue?: boolean }) {
  const { setBusy } = useScanner()
  const { data: s, error, reload } = useApi<StaffScan>(`/api/admin/scan/${encodeURIComponent(qr)}`)
  const { data: card, reload: reloadCard } = useApi<AdminCard>(s?.person_id ? `/api/admin/cards/${s.card_id}` : null)
  const { data: p, reload: reloadPerson } = useApi<PersonCards>(s?.person_id ? `/api/admin/people/${s.person_id}` : null)
  const [openCard, setOpenCard] = useState<number | null>(null)
  const [form, setForm] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [left, setLeft] = useState(false)
  useEffect(() => { setBusy(openCard !== null || form || leaving); return () => setBusy(false) }, [openCard, form, leaving, setBusy])

  if (!s) return error ? <Verdict ok={false} title="Not verified">{error}. Do not let the person in with this card.</Verdict> : <Loading />
  const onWay = p?.cards.find((c) => c.kind === "id" && ["ordered", "approved", "produced"].includes(c.status))
  const visitOver = !!p?.visit && ["ended", "overdue"].includes(p.visit.status)
  const mayReissue = !!p && s.kind === "id" && !p.blocked && !visitOver
  const changed = () => { void reloadCard(); void reloadPerson() }
  return (
    <section aria-label="Answer" className="grid max-w-3xl gap-4">
      {left ? <Verdict ok title="Checked out">The card and the access have stopped.</Verdict> : (
        <Verdict ok={s.active} title={s.active ? "Active" : "Not active"}>
          Card {s.card_no}. {!s.active && `${reasons[s.reason] ?? `The card has ended: ${s.reason}.`} `}
          {s.active ? card?.visit ? "Compare the name with the person's ID document." : "Compare the photo with the person." : "It gives no access."}
          {s.kind === "permit" && " A driver permit is valid only together with the ID card."}
        </Verdict>
      )}
      {!s.person_id && <Alert><AlertDescription>The card belongs to another site, so you cannot see whose it is.</AlertDescription></Alert>}
      {card && (
        <div className="flex flex-wrap items-start gap-6">
          <CardFront layout={card.layout} zoom={1.15} />
          <div className="grid min-w-64 flex-1 gap-4">
            <div><div className="text-2xl font-semibold">{card.person}</div><div className="text-muted-foreground text-sm">{card.design}</div></div>
            {!left && s.check_out && p?.visit && (
              <Button size="lg" className="w-fit" onClick={() => setLeaving(true)}><LogOut /> Check out guest</Button>
            )}
            {!left && mayReissue && !onWay && (
              <IssueActions personId={p.id} name={p.name} kind={p.kind} hasActiveCard={p.cards.some((c) => c.kind === "id" && c.status === "active")}
                cardOnWay={false} startCard={reissue} onBusy={setForm} onDone={(id) => { void reload(); changed(); if (id) setOpenCard(id) }} />
            )}
            {mayReissue && onWay && onWay.id !== s.card_id && (
              <div className="grid gap-2 text-sm">A new card is already on its way.
                <Button variant="outline" size="sm" className="w-fit" onClick={() => setOpenCard(onWay.id)}><CreditCard /> Open the new card</Button></div>
            )}
            {reissue && p && !mayReissue && (
              <p className="text-sm">{p.blocked ? "The person is blocked and cannot get a new card." : s.kind === "permit" ? "Scan the ID card to reissue it. This is a driver permit." : "The visit is over, so the guest cannot get a new card."}</p>
            )}
            <Button variant="outline" size="sm" className="w-fit" onClick={() => setOpenCard(s.card_id)}><CreditCard /> Open this card</Button>
          </div>
        </div>
      )}
      {leaving && p?.visit && <CheckOutDialog visit={p.visit} onClose={() => setLeaving(false)} onDone={() => { setLeaving(false); setLeft(true); changed() }} />}
      <CardDialog cardId={openCard} onClose={() => setOpenCard(null)} onChanged={() => { void reload(); changed() }} />
    </section>
  )
}

type TicketScan = { visit: Visit; today: string; may_check_in: boolean }

/** Why a guest cannot be checked in with this ticket now, or what the next step is. */
function ticketText({ visit: v, today, may_check_in }: TicketScan) {
  if (may_check_in) return "Check the ID document when you hand over the card."
  if (v.status === "expected") return v.first_day > today ? `The visit starts ${fmtDate(v.first_day)}.` : "Only an admin can check guests in here."
  return {
    missed: `The visit was ${visitDays(v)} and has passed.`, ended: "The visit has ended.", overdue: "The visit is over, but the guest has not been checked out.",
    waiting: "The guest is checked in. Someone else must approve the card.", ready: "The guest is checked in. The card can be printed and handed over.",
    on_site: "The guest already has a card.",
  }[v.status]
}

/** A guest's ticket: check them in, with the same rules as the button Arrived on the Guests page. */
function TicketAnswer({ code }: { code: string }) {
  const { setBusy } = useScanner()
  const { data: t, error, reload } = useApi<TicketScan>(`/api/admin/scan/ticket/${encodeURIComponent(code)}`)
  const [arriving, setArriving] = useState(false)
  const [openCard, setOpenCard] = useState<number | null>(null)
  useEffect(() => { setBusy(arriving || openCard !== null); return () => setBusy(false) }, [arriving, openCard, setBusy])
  if (!t) return error ? <ErrorNote message={error} /> : <Loading />
  const v = t.visit
  const good = t.may_check_in || ["waiting", "ready", "on_site"].includes(v.status)
  return (
    <section aria-label="Answer" className="grid max-w-3xl gap-4">
      <Verdict ok={good && v.host_answer !== "denied"} title={v.guest}>
        {v.host_answer === "denied" ? `${v.host.name} does not know this guest.` : ticketText(t)}
      </Verdict>
      <VisitFacts visit={v} />
      <div className="flex flex-wrap gap-2">
        {t.may_check_in && <Button size="lg" onClick={() => setArriving(true)}><UserCheck /> Check in</Button>}
        {v.card && <Button variant="outline" onClick={() => setOpenCard(v.card!.id)}><CreditCard /> Open the card</Button>}
      </div>
      {arriving && <ArrivedDialog visit={v} onClose={() => setArriving(false)} onDone={(x) => { setArriving(false); void reload(); setOpenCard(x.card?.id ?? null) }} />}
      <CardDialog cardId={openCard} onClose={() => setOpenCard(null)} onChanged={() => void reload()} />
    </section>
  )
}
