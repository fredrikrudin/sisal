/** Settings > Organisation agreements: which organisations have accepted the agreement on personal data and security, for the
 *  own company and every partner. Only for admins of every site. */

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { fmtDate, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader } from "@/shared/bits"
import { OrgAgreementView, OrgBadge, type OrgAgreement } from "@/shared/org-agreement"

const URL = "/api/settings/org-agreements"

export function OrgAgreementsPage() {
  const { data, error, reload } = useApi<OrgAgreement[]>(URL)
  const [open, setOpen] = useState<string | null>(null)
  const org = data?.find((o) => o.ref === open)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title="Organisation agreements" description="One agreement on personal data (GDPR) and security (NIS2) for a whole organisation. It follows everyone who belongs to it, also people added later." />
      <Card className="py-0">
        <Table>
          <TableHeader><TableRow><TableHead>Organisation</TableHead><TableHead>Agreement</TableHead><TableHead>Since</TableHead><TableHead className="text-right">People covered</TableHead><TableHead><span className="sr-only">Open</span></TableHead></TableRow></TableHeader>
          <TableBody>
            {data.map((o) => (
              <TableRow key={o.ref}>
                <TableCell className="font-medium">{o.name}{o.own && <span className="text-muted-foreground font-normal"> (own company)</span>}</TableCell>
                <TableCell><OrgBadge status={o.status} /></TableCell>
                <TableCell>{o.at ? fmtDate(o.at) : "–"}</TableCell>
                <TableCell className="text-right tabular-nums">{o.status === "accepted" || o.status === "old" ? o.people : `0 of ${o.people}`}</TableCell>
                <TableCell className="text-right"><Button size="sm" variant="outline" aria-label={`Open ${o.name}`} onClick={() => setOpen(o.ref)}>{o.status === "accepted" ? "Open" : "Read and accept"}</Button></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
      <p className="text-muted-foreground mt-4 text-sm">A partner accepts in the customer portal, or signs on paper and you enter it here. Guests belong to no organisation, so they always answer for themselves.</p>
      <Dialog open={!!org} onOpenChange={(o) => { if (!o) setOpen(null) }}>
        <DialogContent className="max-h-[94vh] overflow-y-auto sm:max-w-3xl">
          {org && <>
            <DialogHeader>
              <DialogTitle>{org.name}</DialogTitle>
              <DialogDescription>{org.own ? "Accepted by a named representative of your own company." : "Enter what the partner's representative has signed on paper, or let the partner accept in the customer portal."}</DialogDescription>
            </DialogHeader>
            <OrgAgreementView key={org.ref} data={org} url={`${URL}/${org.ref}`} paper={!org.own} onChanged={reload} />
          </>}
        </DialogContent>
      </Dialog>
    </>
  )
}
