/** The customer view: a partner company sees its agreement, staff, orders and costs. It can ask, never grant. */

import { useState } from "react"
import { Link } from "react-router"
import { CalendarClock, Handshake, Hourglass, UserPlus, Users, Wallet } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { fmtDate, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Section, Stat, StatusBadge } from "@/shared/bits"
import { OrgAgreementView, type OrgAgreement, type OrgStatus } from "@/shared/org-agreement"

type Overview = {
  org: { name: string; agreement_ends: string; max_people: number; zones: string[]; cost_center: string; sites: { name: string; zones: string[] }[] }
  staff: { id: number; name: string; site: string; blocked: boolean; cards: { card_no: string; status: string; valid_to: string }[]; zones: string[] }[]
  orders: { id: number; person: string; what: string; place: string; status: string; created_at: string }[]
  costs: { item: string; qty: number; unit: number; total: number }[]
  agreement: { status: OrgStatus; at: string | null }       // on personal data and security, see CustomerAgreement
}
/** All customer pages read one overview. */
const useOverview = () => useApi<Overview>("/api/customer/overview")
/** An amount in Swedish kronor, without decimals. */
const sek = (n: number) => n.toLocaleString("sv-SE", { style: "currency", currency: "SEK", maximumFractionDigits: 0 })

/** The agreement and the main numbers. */
export function CustomerHome() {
  const { data, error, loading } = useOverview()
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  const days = Math.round((new Date(data.org.agreement_ends).getTime() - Date.now()) / 86400000)
  return (
    <>
      <PageHeader title={data.org.name} description="Your agreement, your people and what they cost." />
      {data.agreement.status !== "accepted" && (
        <Alert className="mb-6"><Handshake /><AlertDescription>
          <span>{data.agreement.status === "old" ? "There is a new text for your agreement on personal data and security." : "Your company has not accepted the agreement on personal data and security."} One yes covers all your people. <Link className="underline" to="/customer/agreement">Read and accept</Link></span>
        </AlertDescription></Alert>
      )}
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Registered people" value={`${data.staff.length} / ${data.org.max_people}`} icon={<Users />} />
        <Stat label="Open orders" value={data.orders.filter((o) => o.status === "pending").length} icon={<Hourglass />} />
        <Stat label="Agreement ends" value={fmtDate(data.org.agreement_ends)} hint={`${days} days left`} icon={<CalendarClock />} tone={days < 60 ? "warn" : undefined} />
        <Stat label="This month" value={sek(data.costs.reduce((s, c) => s + c.total, 0))} hint={data.org.cost_center} icon={<Wallet />} />
      </div>
      <Section title="What the agreement covers" description="Your staff can only be given access at these sites and within these zones. The site's own staff approve every right.">
        <div className="grid gap-3">{data.org.sites.map((s) => (
          <div key={s.name} className="flex flex-wrap items-center gap-2"><span className="w-32 font-medium">{s.name}</span>{s.zones.map((z) => <Badge key={z} variant="secondary">{z}</Badge>)}</div>
        ))}</div>
      </Section>
    </>
  )
}

/** The staff, and the form to register a new person. Registering creates a request that an admin decides on. */
export function CustomerStaff() {
  const { data, error, loading, reload } = useOverview()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState("")
  const [zone, setZone] = useState("")
  const [chosen, setSite] = useState("")
  const [err, setErr] = useState<string | null>(null)
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  const site = data.org.sites.find((s) => s.name === chosen) ?? data.org.sites[0]
  async function register() {
    setErr(null)
    try {
      await api.post("/api/customer/staff", { name, zone, site: site?.name })
      setOpen(false)
      setName("")
      await reload()
    } catch (e) {
      setErr((e as Error).message)
    }
  }
  return (
    <>
      <PageHeader title="Staff" description="People from your company with a SISAL card."
        actions={<Button onClick={() => { setErr(null); setOpen(true) }}><UserPlus /> Register person</Button>} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Name</TableHead><TableHead>Site</TableHead><TableHead>Card</TableHead><TableHead>Zones</TableHead><TableHead className="text-right">Status</TableHead></TableRow></TableHeader>
          <TableBody>
            {data.staff.map((p) => (
              <TableRow key={p.id}>
                <TableCell className="font-medium">{p.name}</TableCell>
                <TableCell>{p.site}</TableCell>
                <TableCell className="font-mono text-sm">{p.cards.map((c) => c.card_no).join(", ") || "None"}</TableCell>
                <TableCell><div className="flex flex-wrap gap-1">{p.zones.map((z) => <Badge key={z} variant="outline">{z}</Badge>)}</div></TableCell>
                <TableCell className="text-right">
                  <StatusBadge status={p.blocked ? "blocked" : p.cards.find((c) => c.status === "active") ? "active" : "pending"}
                    label={p.blocked ? "Blocked" : p.cards.find((c) => c.status === "active") ? "Active" : "Waiting"} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Register a person</DialogTitle>
            <DialogDescription>This sends an order. The person is checked in person when the card is handed over.</DialogDescription>
          </DialogHeader>
          <ErrorNote message={err} />
          <div className="grid gap-4">
            <div className="grid gap-2">
              <Label htmlFor="n">Full name</Label>
              <Input id="n" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />
            </div>
            {data.org.sites.length > 1 && <div className="grid gap-2">
              <Label>Site</Label>
              <Select value={site.name} onValueChange={(v) => { setSite(v); setZone("") }}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>{data.org.sites.map((s) => <SelectItem key={s.name} value={s.name}>{s.name}</SelectItem>)}</SelectContent>
              </Select>
            </div>}
            <div className="grid gap-2">
              <Label>Zone</Label>
              <Select value={zone} onValueChange={setZone}>
                <SelectTrigger className="w-full"><SelectValue placeholder="Choose a zone" /></SelectTrigger>
                <SelectContent>{(site?.zones ?? []).map((z) => <SelectItem key={z} value={z}>{z}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button disabled={name.trim().length < 2 || !zone} onClick={() => void register()}>Send order</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** Requests for the staff and how they went. */
export function CustomerOrders() {
  const { data, error, loading } = useOverview()
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  return (
    <>
      <PageHeader title="Orders" description="Everything you have asked for, and where it stands." />
      <Card className="py-0">
        {data.orders.length ? (
          <Table>
            <TableHeader><TableRow><TableHead>Date</TableHead><TableHead>Person</TableHead><TableHead>Order</TableHead><TableHead className="text-right">Status</TableHead></TableRow></TableHeader>
            <TableBody>
              {data.orders.map((o) => (
                <TableRow key={o.id}>
                  <TableCell className="text-muted-foreground">{fmtDate(o.created_at)}</TableCell>
                  <TableCell className="font-medium">{o.person}</TableCell>
                  <TableCell>{o.what}<div className="text-muted-foreground text-xs">{o.place}</div></TableCell>
                  <TableCell className="text-right"><StatusBadge status={o.status} /></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : <Empty>No orders yet.</Empty>}
      </Card>
    </>
  )
}

/** The monthly costs. */
export function CustomerCosts() {
  const { data, error, loading } = useOverview()
  if (loading && !data) return <Loading />
  if (!data) return <ErrorNote message={error} />
  const total = data.costs.reduce((s, c) => s + c.total, 0)
  return (
    <>
      <PageHeader title="Costs" description={`This month, charged to cost center ${data.org.cost_center}.`} />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Item</TableHead><TableHead className="text-right">Quantity</TableHead><TableHead className="text-right">Price</TableHead><TableHead className="text-right">Total</TableHead></TableRow></TableHeader>
          <TableBody>
            {data.costs.map((c) => (
              <TableRow key={c.item}>
                <TableCell>{c.item}</TableCell>
                <TableCell className="text-right tabular-nums">{c.qty}</TableCell>
                <TableCell className="text-right tabular-nums">{sek(c.unit)}</TableCell>
                <TableCell className="text-right tabular-nums">{sek(c.total)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          <TableFooter>
            <TableRow><TableCell colSpan={3}>Total</TableCell><TableCell className="text-right tabular-nums">{sek(total)}</TableCell></TableRow>
          </TableFooter>
        </Table>
      </Card>
    </>
  )
}

/** The company's agreement on personal data (GDPR) and security (NIS2). One acceptance covers all its people. */
export function CustomerAgreement() {
  const { data, error, reload } = useApi<OrgAgreement>("/api/customer/agreement")
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Data and security" description="Your company's agreement on personal data (GDPR) and security (NIS2). It follows everyone who works for you." />
      <Card className="max-w-3xl p-6"><OrgAgreementView data={data} url="/api/customer/agreement" onChanged={reload} /></Card>
    </>
  )
}
