/** Guest status: who is here and who is expected, with their vehicles. Updates itself, so it can stay open at the desk. */

import { useEffect, useState } from "react"
import { AlertTriangle, CalendarClock, Car, IdCard } from "lucide-react"
import { Card } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, Stat, StatusBadge } from "@/shared/bits"
import { HostAnswer, PhoneLink, Plate, visitDays, VisitStatus, type Visit } from "./visit"

const EVERY = 30_000      // ms between updates

/** The status page. It reads the same list as the Guests page, so an issuer sees their own site only. */
export function GuestStatus() {
  const { data, error, reload } = useApi<{ open: Visit[]; sites: string[]; today: string }>("/api/admin/guests")
  const [site, setSite] = useState("all")
  useEffect(() => { const t = setInterval(() => void reload(), EVERY); return () => clearInterval(t) }, [reload])
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const all = data.open.filter((v) => site === "all" || v.site === site)
  const here = all.filter((v) => v.arrived_at)
  const expected = all.filter((v) => v.status === "expected").sort((a, b) => a.first_day.localeCompare(b.first_day))
  const today = expected.filter((v) => v.first_day <= data.today)
  const cars = all.filter((v) => v.vehicle && v.status !== "missed")
  const attention = all.filter((v) => ["overdue", "missed"].includes(v.status) || v.host_answer === "denied")
  const list = (rows: Visit[], empty: string) => (
    <Card className="py-0">
      {rows.length > 0 && <Table>
        <TableHeader><TableRow><TableHead>Guest</TableHead><TableHead>Visiting</TableHead><TableHead>Site and days</TableHead><TableHead>Vehicle</TableHead><TableHead>Status</TableHead></TableRow></TableHeader>
        <TableBody>{rows.map((v) => (
          <TableRow key={v.id}>
            <TableCell><div className="font-medium">{v.guest}</div><div className="text-muted-foreground text-xs">{v.company}</div></TableCell>
            <TableCell><div>{v.host.name}</div><div className="text-xs"><PhoneLink phone={v.host.phone} /></div>{v.host_answer === "denied" && <div className="text-xs"><HostAnswer visit={v} /></div>}</TableCell>
            <TableCell><div>{v.site}</div><div className="text-muted-foreground text-xs">{visitDays(v)}{v.arrived_at && `, came ${fmtTime(v.arrived_at)}`}</div></TableCell>
            <TableCell>{v.vehicle ? <Plate plate={v.vehicle.plate} /> : <span className="text-muted-foreground">None</span>}</TableCell>
            <TableCell><VisitStatus status={v.status} /></TableCell>
          </TableRow>
        ))}</TableBody>
      </Table>}
      {!rows.length && <Empty>{empty}</Empty>}
    </Card>
  )
  return (
    <>
      <PageHeader title="Guest status" description="Guests and vehicles, here now and expected. Updates every 30 seconds."
        actions={data.sites.length > 1 && (
          <Select value={site} onValueChange={setSite}>
            <SelectTrigger className="w-44" aria-label="Site"><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="all">All sites</SelectItem>{data.sites.map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}</SelectContent>
          </Select>)} />
      {error && <ErrorNote message={`Not updated: ${error}`} />}
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="On site" value={here.filter((v) => v.status === "on_site").length} hint={`${here.filter((v) => ["waiting", "ready"].includes(v.status)).length} at the desk`} icon={<IdCard />} />
        <Stat label="Expected today" value={today.length} hint={`${expected.length - today.length} later`} icon={<CalendarClock />} />
        <Stat label="Vehicles that may park now" value={cars.filter((v) => v.vehicle?.parking_allowed).length} icon={<Car />} />
        <Stat label="Need attention" value={attention.length} hint="Not checked out, never came, or not known to the host" icon={<AlertTriangle />} tone={attention.length ? "bad" : undefined} />
      </div>
      <div className="grid gap-6">
        <Section title="Vehicles">
          {cars.length ? <Table>
            <TableHeader><TableRow><TableHead>Number plate</TableHead><TableHead>Parking now</TableHead><TableHead>Guest</TableHead><TableHead>Phone to the guest</TableHead><TableHead>Site and days</TableHead></TableRow></TableHeader>
            <TableBody>{cars.map((v) => (
              <TableRow key={v.id}>
                <TableCell><Plate plate={v.vehicle!.plate} /></TableCell>
                <TableCell>{v.vehicle!.parking_allowed ? <StatusBadge status="allow" label="Allowed" /> : v.status === "expected" ? <StatusBadge status="expected" label="Expected" /> : <StatusBadge status="deny" label="Not allowed" />}</TableCell>
                <TableCell>{v.guest}</TableCell><TableCell><PhoneLink phone={v.guest_phone} /></TableCell>
                <TableCell>{v.site}, {visitDays(v)}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table> : <Empty>No vehicles.</Empty>}
        </Section>
        <div><h2 className="mb-3 text-lg font-semibold">Here now</h2>{list(here, "No guests here.")}</div>
        <div><h2 className="mb-3 text-lg font-semibold">Expected</h2>{list([...expected, ...all.filter((v) => v.status === "missed")], "No guests expected.")}</div>
      </div>
    </>
  )
}
