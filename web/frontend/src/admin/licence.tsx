/** Swedish driving licence as ID: scan the code on the back, and the server compares it with the person. */

import { useEffect, useRef, useState } from "react"
import { CircleCheck, CircleX, IdCard } from "lucide-react"
import { api } from "@/lib/api"
import { useScanner } from "./scanner-context"

type Result = "match" | "other" | "invalid" | "none"

const text: Record<Result, string> = {
  match: "The number on the licence is this person's. You must still compare the photo, and check the expiry date and that the licence looks genuine.",
  other: "The number on the licence is NOT this person's. Do not go on before you know why.",
  invalid: "The code does not hold a valid personnummer. Scan again, or compare the number by eye.",
  none: "SISAL holds no personnummer for this person, so there is nothing to compare. Check the name and photo by eye.",
}

/** Waits for a scan while it is on the page. The scanned number is sent to the server and is never shown.
 *  onMatch runs when the number is right. */
export function LicenceCheck({ personId, onMatch }: { personId: number; onMatch?: () => void }) {
  const { onLicence } = useScanner()
  const [result, setResult] = useState<Result | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const matched = useRef(onMatch)
  useEffect(() => { matched.current = onMatch }, [onMatch])
  useEffect(() => {
    let gone = false, latest = 0
    const stop = onLicence((code) => {
      const n = ++latest
      setResult(null); setErr(null)
      api.post<{ result: Result }>(`/api/admin/people/${personId}/licence`, { code }).then(
        (r) => { if (!gone && n === latest) { setResult(r.result); if (r.result === "match") matched.current?.() } },
        (e) => { if (!gone && n === latest) setErr((e as Error).message) })
    })
    return () => { gone = true; stop() }
  }, [personId, onLicence])
  const bad = err || result === "other" || result === "invalid"
  return (
    <div role="status" className={`flex items-start gap-2 rounded-md border p-3 text-sm ${bad ? "border-destructive text-destructive" : result === "match" ? "border-success text-success" : ""}`}>
      {bad ? <CircleX className="mt-0.5 size-4 shrink-0" /> : result === "match" ? <CircleCheck className="mt-0.5 size-4 shrink-0" /> : <IdCard className="mt-0.5 size-4 shrink-0" />}
      <span>{err ?? (result ? text[result] : "Driving licence (körkort) as ID? Scan the square code on the back to compare the number. If it cannot be read, compare the number by eye.")}</span>
    </div>
  )
}
