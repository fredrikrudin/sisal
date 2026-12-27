/** Sent e-mail: what kind, when and how it went. The server keeps no names, addresses or text here. */

import { CircleCheck, CircleX, MailQuestion } from "lucide-react"
import { Link } from "react-router"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Card } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { fmtTime, useApi } from "@/lib/use-api"
import { Empty, ErrorNote, Loading, PageHeader, Stat, StatusBadge } from "@/shared/bits"

type MailLog = {
  set_up: boolean; week: { sent: number; failed: number; no_address: number; not_set_up: number }
  mails: { id: number; at: string; kind: string; status: string; error: string | null; site: string | null; server: string }[]
}
const KIND: Record<string, string> = { ticket: "Ticket to a guest", notice: "Card issued, to the person visited", cancelled: "Cancelled visit, to a guest", consent: "Consent, to the card holder", invitation: "Invitation to a booked time", invitation_cancelled: "Booked time cancelled", key_invite: "Invitation to an API key", key_passkey: "New passkey for API keys", key_account: "Registration for API keys", key_access: "Access for API keys", reply: "Answer to a reply about consent", site_alarm: "Alarm about a site", test: "Test mail" }
const STATUS: Record<string, string> = { sent: "Sent", failed: "Failed", no_address: "No address", not_set_up: "E-mail not set up" }

export function MailLogPage() {
  const { data, error } = useApi<MailLog>("/api/settings/mail-log")
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Sent e-mail" description="The latest 200. No names, addresses or text are kept here. Sent means that the mail server accepted it." />
      {!data.set_up && <Alert variant="destructive" className="mb-4"><AlertDescription><span>E-mail is not set up, so nothing is sent. <Link className="underline" to="/settings/smtp">Set the server and test it</Link></span></AlertDescription></Alert>}
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <Stat label="Sent, 7 days" value={data.week.sent} icon={<CircleCheck />} />
        <Stat label="Failed, 7 days" value={data.week.failed} icon={<CircleX />} tone={data.week.failed ? "bad" : undefined} />
        <Stat label="Not sent, 7 days" value={data.week.no_address + data.week.not_set_up} hint="No address, or e-mail not set up" icon={<MailQuestion />} />
      </div>
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Time</TableHead><TableHead>E-mail</TableHead><TableHead>Site and server</TableHead><TableHead>Status</TableHead><TableHead>Why not</TableHead></TableRow></TableHeader>
          <TableBody>{data.mails.map((m) => (
            <TableRow key={m.id}>
              <TableCell className="text-muted-foreground">{fmtTime(m.at)}</TableCell><TableCell>{KIND[m.kind] ?? m.kind}</TableCell><TableCell>{m.site ? `${m.site}, ${m.server === "own" ? "own server" : "default"}` : "Default"}</TableCell>
              <TableCell><StatusBadge status={m.status} label={STATUS[m.status]} /></TableCell><TableCell>{m.error}</TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
        {!data.mails.length && <Empty>No e-mail yet.</Empty>}
      </Card>
    </>
  )
}
