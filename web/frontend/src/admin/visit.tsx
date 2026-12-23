/** A guest's visit, shown on the Guests pages, on the person and next to the card. */

import { Car, Mail, Phone } from "lucide-react"
import { StatusBadge } from "@/shared/bits"
import { fmtDate } from "@/lib/use-api"

type VisitState = "expected" | "missed" | "waiting" | "ready" | "on_site" | "overdue" | "ended"

/** From _visit() in views/admin.py. */
export type Visit = {
  id: number; person_id: number; guest: string; company: string | null; site: string; host: { name: string; phone: string }
  host_email: string | null; guest_phone: string; guest_email: string | null; code: string; mails: Record<string, string>
  host_in_sisal: boolean; host_answer: "confirmed" | "denied" | null; preregistered: boolean
  first_day: string; last_day: string; arrived_at: string | null; ended_at: string | null; status: VisitState
  card_returned: boolean | null; delete_at: string | null; registered_by: string; card: { id: number; card_no: string; status: string; with_guest: boolean } | null      // with_guest: must be given back
  vehicle: { plate: string; parking_allowed: boolean } | null; zones: string[]; zones_waiting: string[]
}

const visitText: Record<VisitState, string> = {
  expected: "Expected", missed: "Never came", waiting: "Waiting for approval", ready: "Card to hand over", on_site: "On site",
  overdue: "Not checked out", ended: "Ended",
}

/** The status of a visit in words. */
export function VisitStatus({ status }: { status: VisitState }) {
  return <StatusBadge status={status} label={visitText[status]} />
}

/** A phone number, as a link that starts the call. */
export function PhoneLink({ phone }: { phone: string }) {
  return <a href={`tel:${phone.replace(/[^+\d]/g, "")}`} className="inline-flex items-center gap-1 whitespace-nowrap underline-offset-4 hover:underline"><Phone className="size-3.5" />{phone}</a>
}

/** A number plate with a car. */
export function Plate({ plate }: { plate: string }) {
  return <span className="inline-flex items-center gap-1.5 whitespace-nowrap"><Car className="size-4" /><span className="rounded border px-1.5 font-mono text-sm font-semibold">{plate}</span></span>
}

/** One day, or first and last day. */
export const visitDays = (v: Pick<Visit, "first_day" | "last_day">) => v.first_day === v.last_day ? fmtDate(v.first_day) : `${fmtDate(v.first_day)} to ${fmtDate(v.last_day)}`

/** What the person visited has said about the guest. */
export function HostAnswer({ visit: v }: { visit: Visit }) {
  if (v.host_answer === "denied") return <span className="text-destructive font-medium">Does not know this guest</span>
  return <span className="text-muted-foreground">{v.preregistered ? "Pre-registered the guest" : v.host_answer === "confirmed" ? "Has acknowledged" : v.host_in_sisal ? "Has not acknowledged yet" : "Not in SISAL"}</span>
}

const mailText: Record<string, string> = { sent: "sent", failed: "not sent, see Sent e-mail", no_address: "no address", not_set_up: "e-mail is not set up" }

/** Who the guest visits, how to reach both of them, the car, and until when. */
export function VisitFacts({ visit: v }: { visit: Visit }) {
  return (
    <section aria-label="Visit" className="bg-muted/40 grid gap-2 rounded-lg border p-3 text-sm">
      <div className="flex items-center justify-between gap-2"><h3 className="font-semibold">Visit</h3><VisitStatus status={v.status} /></div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        <dt className="text-muted-foreground">Visiting</dt><dd><span className="font-medium">{v.host.name}</span> · <HostAnswer visit={v} /></dd>
        <dt className="text-muted-foreground">Phone to them</dt><dd className="font-medium"><PhoneLink phone={v.host.phone} /></dd>
        <dt className="text-muted-foreground">Guest</dt><dd className="flex flex-wrap gap-x-3">{v.company && <span>{v.company}</span>}<PhoneLink phone={v.guest_phone} />{v.guest_email && <span className="inline-flex items-center gap-1"><Mail className="size-3.5" />{v.guest_email}</span>}</dd>
        <dt className="text-muted-foreground">Days</dt><dd>{visitDays(v)}, {v.site}</dd>
        {v.vehicle && <><dt className="text-muted-foreground">Parking</dt><dd><Plate plate={v.vehicle.plate} /></dd></>}
        {v.zones_waiting.length > 0 && <><dt className="text-muted-foreground">Access asked for</dt><dd>{v.zones_waiting.join(", ")}</dd></>}
        <dt className="text-muted-foreground">Ticket</dt><dd><span className="font-mono">{v.code}</span>{v.mails.ticket && `, ${mailText[v.mails.ticket]}`}</dd>
        {v.mails.notice && <><dt className="text-muted-foreground">Mail to the host</dt><dd>{mailText[v.mails.notice]}</dd></>}
        {v.delete_at && <><dt className="text-muted-foreground">Details deleted</dt><dd>{fmtDate(v.delete_at)}</dd></>}
      </dl>
    </section>
  )
}
