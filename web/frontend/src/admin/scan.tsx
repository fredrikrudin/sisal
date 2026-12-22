/** The admin side of a scanned QR code. */

import { useState } from "react"
import { useParams } from "react-router"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader } from "@/shared/bits"
import { CardDialog } from "./cards"

type StaffScan = { card_id: number; active: boolean; reason: string; card_no: string }

/** What each reason from scan_staff() means. Any other value is the reason the card ended. */
const reasons: Record<string, string> = {
  ok: "The card is active.", blocked: "The person is blocked.", expired: "The card has expired.",
  ordered: "The card is ordered but not handed over.", approved: "The card is approved but not printed.",
  produced: "The card is printed but not handed over.",
}

/** Staff followed "Staff: show photo" from a scanned card. scan_card_staff(): the photo and the reason. */
export function StaffScan() {
  const { ref = "" } = useParams()
  const { data, error } = useApi<StaffScan>(`/api/admin/scan/${encodeURIComponent(ref)}`)
  const [open, setOpen] = useState(true)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  return (
    <>
      <PageHeader title={`Card ${data.card_no}`} description="Checked from the QR code. This check is logged." />
      <Alert variant={data.active ? "default" : "destructive"} className="max-w-xl">
        <AlertTitle>{data.active ? "Active" : "Not active"}</AlertTitle>
        <AlertDescription>{reasons[data.reason] ?? `The card has ended: ${data.reason}.`} Compare the photo with the person.</AlertDescription>
      </Alert>
      <Button className="mt-4 w-fit" variant="outline" onClick={() => setOpen(true)}>Show the card and photo</Button>
      <CardDialog cardId={open ? data.card_id : null} onClose={() => setOpen(false)} />
    </>
  )
}
