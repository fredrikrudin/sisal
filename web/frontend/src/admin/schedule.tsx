/** The issuing schedule: an admin sets the days and hours, and the desk places people in the times by hand. */

import { useEffect, useState } from "react"
import { createPortal } from "react-dom"
import { ArrowLeft, CalendarPlus, Check, Coffee, CreditCard, Mail, Pencil, Plus, Printer, Trash2, Undo2, Utensils, X } from "lucide-react"
import { Link, useNavigate, useParams } from "react-router"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { addDays, dayRows, daysBetween, isFree, isOver, toMinutes, toTime, weekdaysFrom, weekNumber, weekOf, type Break, type Row, type WeekStart } from "@/lib/timetable"
import { useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, StatusBadge } from "@/shared/bits"
import { CardDialog } from "./cards"

type Head = { id: number; name: string; site: string; place: string; days: string[]; opens: string; closes: string; slot_minutes: number; breaks: Break[]; booked: number; done: number }
type List = { schedules: Head[]; sites: string[]; may_plan: boolean; today: string; week_start: WeekStart; slot_choices: number[] }
type CardInfo = { id: number; card_no: string; status: string; design: string }
type InviteState = "none" | "sending" | "sent" | "outdated" | "failed" | "not_set_up"
type Booking = {
  id: number; person_id: number; name: string; blocked: boolean; day: string; start: string; minutes: number; email: string | null
  done: boolean; passed: boolean; invite: InviteState; may_invite: boolean; card: CardInfo | null
}
/** From _full() in views/schedule.py. */
type Plan = Head & { may_plan: boolean; bookings: Booking[]; waiting: { person_id: number; name: string; card: CardInfo }[]; mail_set_up: boolean; today: string; week_start: WeekStart }
type Found = { id: number; name: string; kind: string; blocked: boolean; home_site: string }

const LENGTHS = [5, 10, 15]
const CARD: Record<string, string> = { ordered: "Card ordered", approved: "Ready to print", produced: "Ready to hand over" }
const INVITE: Record<InviteState, string> = { none: "Not invited", sending: "Sending", sent: "Invited", outdated: "Has the old time", failed: "Mail failed", not_set_up: "E-mail not set up" }
const INVITE_TONE: Record<InviteState, string> = { none: "info", sending: "waiting", sent: "sent", outdated: "warn", failed: "failed", not_set_up: "warn" }
const dayName = (d: string, long = false) => new Date(d + "T00:00:00Z").toLocaleDateString("en-GB", { weekday: long ? "long" : "short", day: "numeric", month: "short", timeZone: "UTC" })
const daysText = (d: string[]) => d.length === 1 ? dayName(d[0]) : `${dayName(d[0])} to ${dayName(d[d.length - 1])}, ${d.length} days`
const weeksText = (d: string[], first: WeekStart) => {
  const a = weekNumber(d[0], first), z = weekNumber(d[d.length - 1], first)
  return a === z ? `Week ${a}` : `Weeks ${a} to ${z}`
}
const breakName = (kind: Break["kind"]) => kind === "lunch" ? "Lunch" : "Break"

// ---------------------------------------------------------------- the hours, set by an admin
const WEEKDAY = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

/** Buttons for 5, 10 and 15 minutes. */
function LengthChoice({ value, onChange, label }: { value: number; onChange: (n: number) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="flex gap-1">
      {LENGTHS.map((n) => <Button key={n} type="button" size="sm" variant={n === value ? "default" : "outline"} aria-pressed={n === value} onClick={() => onChange(n)}>{n} min</Button>)}
    </div>
  )
}

/** Make a schedule, or change plan. */
function HoursDialog({ list, plan, onClose, onDone }: { list: Pick<List, "sites" | "today" | "week_start">; plan: Plan | null; onClose: () => void; onDone: (p: Plan) => void }) {
  const [name, setName] = useState(plan?.name ?? "")
  const [site, setSite] = useState(plan?.site ?? list.sites[0] ?? "")
  const [place, setPlace] = useState(plan?.place ?? "")
  const [first, setFirst] = useState(plan?.days[0] ?? list.today)
  const [last, setLast] = useState(plan?.days.at(-1) ?? list.today)
  const [week, setWeek] = useState<number[]>(plan ? [...new Set(plan.days.map((d) => new Date(d + "T00:00:00Z").getUTCDay()))] : [1, 2, 3, 4, 5])
  const [closed, setClosed] = useState<string[]>(plan ? daysBetween(first, last, week).filter((d) => !plan.days.includes(d)) : [])      // e.g. a holiday
  const [opens, setOpens] = useState(plan?.opens ?? "08:00")
  const [closes, setCloses] = useState(plan?.closes ?? "16:00")
  const [breaks, setBreaks] = useState<Break[]>(plan?.breaks ?? [{ kind: "lunch", start: "12:00", end: "13:00" }])
  const [length, setLength] = useState(plan?.slot_minutes ?? 10)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // One chosen day is meant, whatever the weekday
  const range = first === last ? [first] : daysBetween(first, last, week)
  const days = first === last ? range : range.filter((d) => !closed.includes(d))
  const perDay = opens && closes && breaks.every((b) => b.start && b.end) ? dayRows({ opens, closes, breaks }, [], length).filter((r) => r.is === "free").length : 0
  // A week can be chosen by its number: this one and half a year ahead
  const weeks = Array.from({ length: 27 }, (_, n) => addDays(weekOf(list.today, list.week_start), 7 * n))
  const chosenWeek = weeks.find((w) => last === addDays(w, 6) && first === (w < list.today ? list.today : w)) ?? ""
  const change = (i: number, b: Partial<Break>) => setBreaks(breaks.map((x, n) => n === i ? { ...x, ...b } : x))

  async function save() {
    setErr(null); setBusy(true)
    try {
      onDone(await api.post<Plan>(`/api/admin/schedules${plan ? `/${plan.id}` : ""}`, { name, site, place, days, opens, closes, breaks, slot_minutes: length }))
    } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{plan ? "Change the schedule" : "New schedule"}</DialogTitle>
          <DialogDescription>The hours are the same every day. Make one more schedule for another desk, or for a day with other hours.</DialogDescription>
        </DialogHeader>
        <form id="hours" className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (!busy) void save() }}>
          <ErrorNote message={err} />
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2"><Label htmlFor="sn">Name</Label><Input id="sn" value={name} maxLength={60} placeholder="New cards" autoComplete="off" onChange={(e) => setName(e.target.value)} /></div>
            <div className="grid gap-2">
              <Label htmlFor="ssite">Site</Label>
              <Select value={site} onValueChange={setSite} disabled={!!plan}>
                <SelectTrigger id="ssite" className="w-full"><SelectValue placeholder="Choose" /></SelectTrigger>
                <SelectContent>{(plan ? [plan.site] : list.sites).map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          </div>
          <div className="grid gap-2"><Label htmlFor="sp">Where to come, shown in the invitation</Label><Input id="sp" value={place} maxLength={100} placeholder="Reception, Building A1" autoComplete="off" onChange={(e) => setPlace(e.target.value)} /></div>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="grid gap-2">
              <Label htmlFor="sw">Week</Label>
              <Select value={chosenWeek} onValueChange={(w) => { setFirst(w < list.today ? list.today : w); setLast(addDays(w, 6)) }}>
                <SelectTrigger id="sw" className="w-full"><SelectValue placeholder="Other days" /></SelectTrigger>
                <SelectContent>{weeks.map((w) => <SelectItem key={w} value={w}>Week {weekNumber(w, list.week_start)}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="grid gap-2"><Label htmlFor="sf">First day</Label><Input id="sf" type="date" value={first} min={plan ? undefined : list.today} onChange={(e) => { setFirst(e.target.value); if (e.target.value > last) setLast(e.target.value) }} /></div>
            <div className="grid gap-2"><Label htmlFor="sl">Last day</Label><Input id="sl" type="date" value={last} min={first} onChange={(e) => setLast(e.target.value)} /></div>
          </div>
          {first !== last && (
            <fieldset className="flex flex-wrap gap-x-4 gap-y-2">
              <legend className="mb-2 text-sm font-medium">Weekdays</legend>
              {weekdaysFrom(list.week_start).map((n) => (
                <label key={n} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" className="accent-primary size-4" checked={week.includes(n)} onChange={(e) => setWeek(e.target.checked ? [...week, n] : week.filter((x) => x !== n))} />{WEEKDAY[n]}
                </label>
              ))}
            </fieldset>
          )}
          {range.length > 1 && range.length <= 31 && (
            <fieldset className="flex flex-wrap gap-1">
              <legend className="mb-2 text-sm font-medium">Open days. Click a day to close it, for example a holiday</legend>
              {range.map((d) => (
                <Button key={d} type="button" size="sm" variant="outline" aria-pressed={!closed.includes(d)} className={closed.includes(d) ? "text-muted-foreground line-through" : "border-primary"}
                  onClick={() => setClosed(closed.includes(d) ? closed.filter((x) => x !== d) : [...closed, d])}>{dayName(d)}</Button>
              ))}
            </fieldset>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2"><Label htmlFor="so">Opens</Label><Input id="so" type="time" step={300} value={opens} onChange={(e) => setOpens(e.target.value)} /></div>
            <div className="grid gap-2"><Label htmlFor="sc">Closes</Label><Input id="sc" type="time" step={300} value={closes} onChange={(e) => setCloses(e.target.value)} /></div>
          </div>
          <fieldset className="grid gap-2">
            <legend className="mb-2 text-sm font-medium">Breaks and lunch</legend>
            {breaks.map((b, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <Select value={b.kind} onValueChange={(kind) => change(i, { kind: kind as Break["kind"] })}>
                  <SelectTrigger className="w-28" aria-label="Break or lunch"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="break">Break</SelectItem><SelectItem value="lunch">Lunch</SelectItem></SelectContent>
                </Select>
                <Input className="w-32" type="time" step={300} aria-label="Starts" value={b.start} onChange={(e) => change(i, { start: e.target.value })} />
                <span className="text-muted-foreground text-sm">to</span>
                <Input className="w-32" type="time" step={300} aria-label="Ends" value={b.end} onChange={(e) => change(i, { end: e.target.value })} />
                <Button type="button" variant="ghost" size="icon" aria-label="Remove the break" onClick={() => setBreaks(breaks.filter((_, n) => n !== i))}><X /></Button>
              </div>
            ))}
            {breaks.length < 6 && <div><Button type="button" variant="outline" size="sm" onClick={() => setBreaks([...breaks, { kind: "break", start: "09:30", end: "09:45" }])}><Plus /> Add break</Button></div>}
          </fieldset>
          <div className="grid gap-2">
            <span className="text-sm font-medium">Usual time for each person</span>
            <LengthChoice label="Usual time for each person" value={length} onChange={setLength} />
            <p className="text-muted-foreground text-sm">Room for {perDay} people a day, {perDay * days.length} in {days.length} {days.length === 1 ? "day" : "days"}. The desk can choose another time for one person.</p>
          </div>
        </form>
        <DialogFooter><Button type="submit" form="hours" disabled={busy || name.trim().length < 2 || !site || !days.length || !opens || !closes}>{plan ? "Save" : "Make schedule"}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** The list of schedules. */
export function Schedules() {
  const { data, error } = useApi<List>("/api/admin/schedules")
  const [add, setAdd] = useState(false)
  const go = useNavigate()
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Issuing schedule" description="An option for days when many people get their card. A card can always be issued without a time."
        actions={data.may_plan && data.sites.length > 0 && <Button onClick={() => setAdd(true)}><CalendarPlus /> New schedule</Button>} />
      {!data.sites.length && <Alert className="mb-4"><AlertDescription>Schedules are turned off. An admin with the setup right can turn them on under Security policy.</AlertDescription></Alert>}
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Schedule</TableHead><TableHead>Days</TableHead><TableHead>Hours</TableHead><TableHead>Site and place</TableHead><TableHead className="text-right">Booked</TableHead><TableHead className="text-right">Been here</TableHead></TableRow></TableHeader>
          <TableBody>{data.schedules.map((s) => (
            <TableRow key={s.id} className="cursor-pointer" onClick={() => void go(`/admin/schedule/${s.id}`)}>
              <TableCell className="font-medium"><Link to={`/admin/schedule/${s.id}`} className="underline-offset-4 hover:underline" onClick={(e) => e.stopPropagation()}>{s.name}</Link></TableCell>
              <TableCell><div>{daysText(s.days)}</div><div className="text-muted-foreground text-xs">{weeksText(s.days, data.week_start)}</div></TableCell><TableCell className="tabular-nums">{s.opens} to {s.closes}</TableCell>
              <TableCell><div>{s.site}</div>{s.place !== s.site && <div className="text-muted-foreground text-xs">{s.place}</div>}</TableCell>
              <TableCell className="text-right tabular-nums">{s.booked}</TableCell><TableCell className="text-right tabular-nums">{s.done}</TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
        {!data.schedules.length && <Empty>{data.may_plan ? "No schedule yet." : "No schedule yet. An admin sets the days and hours."}</Empty>}
      </Card>
      {add && <HoursDialog list={data} plan={null} onClose={() => setAdd(false)} onDone={(p) => void go(`/admin/schedule/${p.id}`)} />}
    </>
  )
}

// ---------------------------------------------------------------- people, placed by the desk
/** The address, and whether to send the time to it now. */
function InviteFields({ plan, email, setEmail, invite, setInvite, label, off }: { plan: Plan; email: string; setEmail: (v: string) => void; invite: boolean; setInvite: (v: boolean) => void; label: string; off?: string | null }) {
  const why = off ?? (!plan.mail_set_up ? "E-mail is not set up for this site, so no invitation can be sent." : null)
  return (
    <div className="grid gap-2">
      <Label htmlFor="be">E-mail, only for the invitation</Label>
      <Input id="be" type="email" value={email} maxLength={254} placeholder="Optional" autoComplete="off" onChange={(e) => setEmail(e.target.value)} />
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" className="accent-primary size-4" disabled={!!why || !email.trim()} checked={invite && !why && !!email.trim()} onChange={(e) => setInvite(e.target.checked)} />{label}
      </label>
      {why && <p className="text-muted-foreground text-sm">{why}</p>}
    </div>
  )
}

/** Choose who comes at a free time. */
function PlaceDialog({ plan, day, slot, onClose, onDone }: { plan: Plan; day: string; slot: { start: string; minutes: number }; onClose: () => void; onDone: (p: Plan) => void }) {
  const [who, setWho] = useState<{ id: number; name: string } | null>(null)
  const [text, setText] = useState("")
  const [q, setQ] = useState("")
  const [email, setEmail] = useState("")
  const [invite, setInvite] = useState(true)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 250); return () => clearTimeout(t) }, [text])
  const search = !who && q.length >= 2 && !/\d/.test(q)         // digits would be read as a personnummer
  const { data } = useApi<Found[]>(search ? "/api/admin/people/search" : null, { q })
  const hits = search ? (data ?? []).filter((p) => p.kind !== "guest" && !p.blocked && p.home_site === plan.site).slice(0, 6) : []
  const waiting = plan.waiting.filter((w, i, all) => all.findIndex((x) => x.person_id === w.person_id) === i && w.name.toLowerCase().includes(text.trim().toLowerCase()))
  const others = hits.filter((p) => !waiting.some((w) => w.person_id === p.id))

  async function save() {
    setErr(null); setBusy(true)
    try {
      onDone(await api.post<Plan>(`/api/admin/schedules/${plan.id}/bookings`, { person_id: who!.id, day, start: slot.start, minutes: slot.minutes, email: email.trim() || null, invite: invite && plan.mail_set_up && !!email.trim() }))
    } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{dayName(day, true)} at {slot.start}</DialogTitle>
          <DialogDescription>{slot.minutes} minutes. Choose who comes.</DialogDescription>
        </DialogHeader>
        <form id="place" className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (who && !busy) void save() }}>
          <ErrorNote message={err} />
          {who ? (
            <div className="flex items-center justify-between rounded-md border p-3"><span className="font-medium">{who.name}</span><Button type="button" variant="outline" size="sm" onClick={() => setWho(null)}>Choose someone else</Button></div>
          ) : (
            <div className="grid gap-3">
              <div className="grid gap-2"><Label htmlFor="bq">Person</Label><Input id="bq" type="search" value={text} maxLength={100} placeholder="Search by name" autoComplete="off" onChange={(e) => setText(e.target.value)} /></div>
              {waiting.length > 0 && (
                <div className="grid gap-1">
                  <p className="text-muted-foreground text-sm">Card on the way, no time yet</p>
                  <div className="grid max-h-56 gap-1 overflow-y-auto">{waiting.map((w) => (
                    <Button key={w.person_id} type="button" variant="outline" className="justify-between" onClick={() => setWho({ id: w.person_id, name: w.name })}>{w.name}<span className="text-muted-foreground text-xs">{CARD[w.card.status]}</span></Button>
                  ))}</div>
                </div>
              )}
              {others.length > 0 && (
                <div className="grid gap-1">
                  <p className="text-muted-foreground text-sm">Others at {plan.site}</p>
                  {others.map((p) => <Button key={p.id} type="button" variant="outline" className="justify-start" onClick={() => setWho(p)}>{p.name}</Button>)}
                </div>
              )}
              {search && data && !others.length && !waiting.length && <p className="text-muted-foreground text-sm">Nobody at {plan.site} with that name.</p>}
            </div>
          )}
          {who && <InviteFields plan={plan} email={email} setEmail={setEmail} invite={invite} setInvite={setInvite} label="Send an invitation with the time" />}
        </form>
        <DialogFooter><Button type="submit" form="place" disabled={!who || busy}><Check /> Book the time</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** One booked person: move them, change the length, invite, tick off or remove. */
function BookingDialog({ plan, booking: b, onClose, onDone, onCard }: { plan: Plan; booking: Booking; onClose: () => void; onDone: (p: Plan) => void; onCard: (id: number) => void }) {
  const [day, setDay] = useState(b.day)
  const [start, setStart] = useState(b.start)
  const [minutes, setMinutes] = useState(b.minutes)
  const [email, setEmail] = useState(b.email ?? "")
  const [invite, setInvite] = useState(b.invite !== "none")
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const url = `/api/admin/schedules/${plan.id}/bookings/${b.id}`
  const others = plan.bookings.filter((x) => x.day === day && x.id !== b.id)
  // Every five minutes where there is room. The time they have now is offered also when it has begun
  const times = dayRows({ ...plan, breaks: [] }, [], 5).map((r) => r.start)
    .filter((t) => isFree(plan, others, t, minutes) && (!isOver(day, toTime(toMinutes(t) + minutes)) || (day === b.day && t === b.start)))
  const chosen = times.includes(start) ? start : ""
  const moved = day !== b.day || chosen !== b.start || minutes !== b.minutes
  const changed = moved || email.trim() !== (b.email ?? "")
  const told = b.invite === "sent" || b.invite === "outdated"
  const mayAsk = invite && plan.mail_set_up && b.may_invite && !!email.trim() && !(b.passed && !moved)
  const send = mayAsk && (changed || b.invite !== "sent")

  async function act(fn: () => Promise<Plan>) {
    setErr(null); setBusy(true)
    try { onDone(await fn()) } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{b.name}</DialogTitle>
          <DialogDescription>{dayName(b.day, true)} at {b.start}, {b.minutes} minutes. {b.done ? "Has been here." : INVITE[b.invite] + "."}</DialogDescription>
        </DialogHeader>
        <ErrorNote message={err} />
        {b.blocked && <Alert variant="destructive"><AlertDescription>This person is blocked and cannot be given a card.</AlertDescription></Alert>}
        {!b.done && (
          <form id="booking" className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (chosen && (changed || send) && !busy) void act(() => api.post<Plan>(url, { day, start: chosen, minutes, email: email.trim() || null, invite: send })) }}>
            <div className="grid gap-2"><span className="text-sm font-medium">Time needed</span><LengthChoice label="Time needed" value={minutes} onChange={setMinutes} /></div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="grid gap-2">
                <Label htmlFor="bd">Day</Label>
                <Select value={day} onValueChange={setDay}>
                  <SelectTrigger id="bd" className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>{plan.days.filter((d) => d >= plan.today || d === b.day).map((d) => <SelectItem key={d} value={d}>{dayName(d, true)}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              <div className="grid gap-2">
                <Label htmlFor="bt">Time</Label>
                <Select value={chosen} onValueChange={setStart}>
                  <SelectTrigger id="bt" className="w-full"><SelectValue placeholder={times.length ? "Choose" : "No free time"} /></SelectTrigger>
                  <SelectContent>{times.map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}</SelectContent>
                </Select>
              </div>
            </div>
            <InviteFields plan={plan} email={email} setEmail={setEmail} invite={invite} setInvite={setInvite} label={told ? "Send the new time when something changes" : "Send an invitation with the time"}
              off={!b.may_invite ? "Five mails have been sent about this time. Call the person instead." : null} />
          </form>
        )}
        <DialogFooter className="gap-2 sm:justify-between">
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" disabled={busy} onClick={() => void act(() => api.del<Plan>(url))}><Trash2 /> Remove</Button>
            <Button variant="outline" disabled={busy} onClick={() => void act(() => api.post<Plan>(`${url}/done`, { done: !b.done }))}>{b.done ? <><Undo2 /> Not been here</> : <><Check /> Has been here</>}</Button>
            {b.card && <Button variant="outline" onClick={() => onCard(b.card!.id)}><CreditCard /> Card</Button>}
          </div>
          {!b.done && <Button type="submit" form="booking" disabled={!chosen || busy || !(changed || send)}>{send ? <><Mail /> {changed ? "Save and send" : "Send"}</> : "Save"}</Button>}
        </DialogFooter>
        {told && !b.done && !b.passed && <p className="text-muted-foreground text-sm">If you remove the time, or change the address, {b.name.split(" ")[0]} gets a mail that it is cancelled.</p>}
      </DialogContent>
    </Dialog>
  )
}

/** Asks before a schedule with everyone in it is deleted. */
function DeleteDialog({ plan, onClose }: { plan: Plan; onClose: () => void }) {
  const [err, setErr] = useState<string | null>(null)
  const go = useNavigate()
  const told = plan.bookings.filter((b) => !b.done && !b.passed && (b.invite === "sent" || b.invite === "outdated")).length
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete {plan.name}?</DialogTitle>
          <DialogDescription>{plan.bookings.length ? `${plan.bookings.length} booked ${plan.bookings.length === 1 ? "time is" : "times are"} deleted too.` : "Nobody is booked."}{told > 0 && ` ${told} invited ${told === 1 ? "person gets" : "people get"} a mail that the time is cancelled.`} Orders for cards are not affected.</DialogDescription>
        </DialogHeader>
        <ErrorNote message={err} />
        <DialogFooter><Button variant="outline" onClick={onClose}>Keep it</Button>
          <Button variant="destructive" onClick={() => void api.del(`/api/admin/schedules/${plan.id}`).then(() => go("/admin/schedule"), (e: Error) => setErr(e.message))}><Trash2 /> Delete schedule</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** A paper copy for the desk: one page for each day, with booked people and breaks. */
function PrintedPlan({ plan, days, onDone }: { plan: Plan; days: string[]; onDone: () => void }) {
  useEffect(() => {
    window.addEventListener("afterprint", onDone)
    const f = requestAnimationFrame(() => window.print())
    return () => { cancelAnimationFrame(f); window.removeEventListener("afterprint", onDone) }
  }, [onDone])
  return createPortal(
    <div className="sisal-print sisal-print-plan">
      {days.map((d) => (
        <section key={d}>
          <h1>{dayName(d, true)}, week {weekNumber(d, plan.week_start)}</h1>
          <p>{plan.name}. {plan.place}, {plan.site}. Open {plan.opens} to {plan.closes}.</p>
          <table>
            <thead><tr><th>Time</th><th>Person</th><th>Card</th><th>Done</th></tr></thead>
            <tbody>{dayRows(plan, plan.bookings.filter((b) => b.day === d), plan.slot_minutes).filter((r) => r.is !== "free").map((r) => (
              <tr key={r.start}><td>{r.start} to {r.end}</td>{r.is === "booked" ? <><td>{r.booking.name}</td><td>{r.booking.card?.card_no}</td><td>{r.booking.done ? "Yes" : "☐"}</td></> : <td colSpan={3}><em>{breakName(r.is)}</em></td>}</tr>
            ))}</tbody>
          </table>
        </section>
      ))}
    </div>, document.body)
}

/** One schedule: a day in detail, or the week side by side. */
export function SchedulePage() {
  const { id = "" } = useParams()
  const { data, error, reload } = useApi<Plan>(/^\d+$/.test(id) ? `/api/admin/schedules/${id}` : null)
  const [newer, setNewer] = useState<Plan | null>(null)         // the answer to a change is the whole schedule
  const [picked, setPicked] = useState<string | null>(null)
  const [length, setLength] = useState<number | null>(null)
  const [week, setWeek] = useState(false)
  const [slot, setSlot] = useState<{ day: string; start: string } | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [card, setCard] = useState<number | null>(null)
  const [hours, setHours] = useState(false)
  const [remove, setRemove] = useState(false)
  const [paper, setPaper] = useState(false)
  const plan = newer?.id === Number(id) ? newer : data
  const sending = !!plan?.bookings.some((b) => b.invite === "sending")
  useEffect(() => { setNewer(null) }, [data])
  useEffect(() => {                                              // the mail is sent after the answer, so ask again how it went
    if (!sending) return
    const t = setTimeout(() => void reload(), 2000)
    return () => clearTimeout(t)
  }, [sending, plan, reload])
  if (!plan) return error || !/^\d+$/.test(id) ? <><ErrorNote message={error ?? "No such schedule"} /><Button asChild variant="outline"><Link to="/admin/schedule"><ArrowLeft /> All schedules</Link></Button></> : <Loading />

  const day = picked && plan.days.includes(picked) ? picked : plan.days.find((d) => d >= plan.today) ?? plan.days[plan.days.length - 1]
  const minutes = length ?? plan.slot_minutes
  const shown = week ? plan.days.filter((d) => weekOf(d, plan.week_start) === weekOf(day, plan.week_start)) : [day]
  const rowsOf = (d: string) => dayRows(plan, plan.bookings.filter((b) => b.day === d), minutes).filter((r) => r.is !== "free" || !isOver(d, r.end))
  const booking = plan.bookings.find((b) => b.id === open)
  const without = new Set(plan.waiting.map((w) => w.person_id)).size
  const done = (p: Plan) => { setNewer(p); setSlot(null); setOpen(null); setHours(false) }

  return (
    <>
      <Button asChild variant="ghost" size="sm" className="mb-2 -ml-3"><Link to="/admin/schedule"><ArrowLeft /> All schedules</Link></Button>
      <PageHeader title={plan.name} description={`${plan.place === plan.site ? "" : `${plan.place}, `}${plan.site}. Open ${plan.opens} to ${plan.closes}. ${plan.booked} booked, ${plan.done} have been here.`}
        actions={<>
          <Button variant="outline" onClick={() => setPaper(true)}><Printer /> Print</Button>
          {plan.may_plan && <><Button variant="outline" onClick={() => setHours(true)}><Pencil /> Change hours</Button>
            <Button variant="outline" size="icon" aria-label="Delete schedule" onClick={() => setRemove(true)}><Trash2 /></Button></>}
        </>} />
      <ErrorNote message={error} />
      <div className="mb-4 flex flex-wrap items-end justify-between gap-4">
        <div className="grid gap-2">
          {[...new Set(plan.days.map((d) => weekOf(d, plan.week_start)))].map((w) => {
            const days = plan.days.filter((d) => weekOf(d, plan.week_start) === w), all = week && days.includes(day)
            const name = `Week ${weekNumber(w, plan.week_start)}`
            return (
              <div key={w} className="flex flex-wrap gap-1" role="group" aria-label={name}>
                <Button size="sm" className="w-20" variant={all ? "default" : "outline"} aria-pressed={all} title="Show the whole week" onClick={() => { setPicked(days.includes(day) ? day : days[0]); setWeek(!all) }}>{name}</Button>
                {days.map((d) => {
                  const on = !week && d === day
                  return <Button key={d} size="sm" variant={on ? "default" : "outline"} aria-pressed={on} onClick={() => { setPicked(d); setWeek(false) }}>
                    {dayName(d)}<span className="opacity-70 tabular-nums">{plan.bookings.filter((b) => b.day === d).length}</span>
                  </Button>
                })}
              </div>
            )
          })}
        </div>
        <div className="flex items-center gap-2 text-sm"><span>Time for the next person</span><LengthChoice label="Time for the next person" value={minutes} onChange={setLength} /></div>
      </div>
      {without > 0 && <p className="text-muted-foreground mb-3 text-sm">{without} {without === 1 ? "person has" : "people have"} a card on the way and no time yet. Choose a free time to place them.</p>}
      {week ? (
        <div className="grid gap-3 overflow-x-auto pb-2" style={{ gridTemplateColumns: `repeat(${shown.length}, minmax(10rem, 1fr))` }}>
          {shown.map((d) => (
            <section key={d} aria-label={dayName(d, true)} className="grid content-start gap-1">
              <h2 className="py-1 text-sm font-semibold">{dayName(d)}</h2>
              {rowsOf(d).map((r) => <WeekRow key={r.start} row={r} onPlace={() => setSlot({ day: d, start: r.start })} onOpen={setOpen} />)}
            </section>
          ))}
        </div>
      ) : (
        <Card className="py-0">
          <Table>
            <TableHeader><TableRow><TableHead className="sm:w-36">Time</TableHead><TableHead>Person</TableHead><TableHead className={WIDE}>Card</TableHead><TableHead className={WIDE}>Invitation</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>{rowsOf(day).map((r) => <DayRow key={r.start} row={r} onPlace={() => setSlot({ day, start: r.start })} onOpen={setOpen} />)}</TableBody>
          </Table>
          {!rowsOf(day).length && <Empty>This day is over, and nobody was booked.</Empty>}
        </Card>
      )}
      {slot && <PlaceDialog plan={plan} day={slot.day} slot={{ start: slot.start, minutes }} onClose={() => setSlot(null)} onDone={done} />}
      {booking && card === null && <BookingDialog key={booking.id} plan={plan} booking={booking} onClose={() => setOpen(null)} onDone={done} onCard={(c) => { setOpen(null); setCard(c) }} />}
      {hours && <HoursDialog list={{ sites: [plan.site], today: plan.today, week_start: plan.week_start }} plan={plan} onClose={() => setHours(false)} onDone={done} />}
      {remove && <DeleteDialog plan={plan} onClose={() => setRemove(false)} />}
      {paper && <PrintedPlan plan={plan} days={shown} onDone={() => setPaper(false)} />}
      <CardDialog cardId={card} onClose={() => setCard(null)} onChanged={() => void reload()} />
    </>
  )
}

/** Columns that a phone has no room for. They are in the dialog too. */
const WIDE = "max-sm:hidden"

type RowProps = { row: Row<Booking>; onPlace: () => void; onOpen: (id: number) => void }

/** Break or lunch, with its symbol. */
function Pause({ kind }: { kind: Break["kind"] }) {
  return <span className="text-muted-foreground inline-flex items-center gap-1.5">{kind === "lunch" ? <Utensils className="size-3.5" /> : <Coffee className="size-3.5" />}{breakName(kind)}</span>
}

/** A row in the day. */
function DayRow({ row: r, onPlace, onOpen }: RowProps) {
  const time = <TableCell className="tabular-nums">{r.start}<span className="max-sm:hidden"> to {r.end}</span></TableCell>
  if (r.is === "free") return <TableRow>{time}<TableCell className="text-muted-foreground">Free</TableCell><TableCell className={WIDE} colSpan={2} /><TableCell className="text-right"><Button variant="outline" size="sm" aria-label={`Place a person at ${r.start}`} onClick={onPlace}><Plus /> Place person</Button></TableCell></TableRow>
  if (r.is !== "booked") return <TableRow className="bg-muted/50">{time}<TableCell colSpan={2}><Pause kind={r.is} /></TableCell><TableCell className={WIDE} colSpan={2} /></TableRow>
  const b = r.booking
  return (
    <TableRow className={`cursor-pointer ${b.done ? "opacity-60" : ""}`} onClick={() => onOpen(b.id)}>
      {time}
      <TableCell className="font-medium">{b.name}{b.blocked && <span className="ml-2"><StatusBadge status="blocked" /></span>}</TableCell>
      <TableCell className={WIDE}>{b.card ? <><span className="font-mono text-sm">{b.card.card_no}</span><div className="text-muted-foreground text-xs">{CARD[b.card.status]}</div></> : <span className="text-muted-foreground text-sm">{b.done ? "" : "None ordered"}</span>}</TableCell>
      <TableCell className={WIDE}>{b.done ? <StatusBadge status="ok" label="Has been here" /> : b.passed ? <StatusBadge status="warn" label="Time has passed" /> : <StatusBadge status={INVITE_TONE[b.invite]} label={INVITE[b.invite]} />}</TableCell>
      <TableCell className="text-right"><Button variant="ghost" size="sm"><Pencil /> Open</Button></TableCell>
    </TableRow>
  )
}

/** The same in the week, small. */
function WeekRow({ row: r, onPlace, onOpen }: RowProps) {
  const box = "flex min-h-8 items-center gap-2 rounded-md border px-2 text-left text-xs"
  if (r.is === "free") return <button type="button" className={`${box} text-muted-foreground hover:bg-accent border-dashed`} aria-label={`Place a person at ${r.start}`} onClick={onPlace}><span className="tabular-nums">{r.start}</span><Plus className="size-3" /></button>
  if (r.is !== "booked") return <div className={`${box} bg-muted/50`}><span className="tabular-nums">{r.start}</span><Pause kind={r.is} /></div>
  const b = r.booking
  return <button type="button" className={`${box} bg-primary/10 border-primary/30 hover:bg-primary/20 ${b.done ? "opacity-60" : ""}`} onClick={() => onOpen(b.id)}><span className="tabular-nums">{r.start}</span><span className="truncate font-medium">{b.name}</span>{b.done && <Check className="ml-auto size-3 shrink-0" aria-label="Has been here" />}</button>
}
