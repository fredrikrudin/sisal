/** ID documents at the desk: which one was checked, and a scan that the server compares with the person.
 *  A driving licence has its number in the square code on the back, a passport in the two lines under the photo. */

import { useCallback, useEffect, useRef, useState } from "react"
import { CircleCheck, CircleX, IdCard } from "lucide-react"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import type { IdScan } from "@/lib/scanner"
import { useScanner } from "./scanner-context"

/** The documents that hand_over() and issue_enrolment() in repo.py accept, and what to check by eye. */
export const ID_DOCUMENTS: Record<string, { label: string; byEye: string }> = {
  passport: { label: "Passport", byEye: "Compare the photo, the name and the birth date, and check that the expiry date has not passed." },
  national_id: { label: "National ID card", byEye: "Compare the photo, the name and the birth date, and check that the expiry date has not passed." },
  driving_licence: { label: "Driving licence", byEye: "Compare the photo, the name and the birth date, and check that the expiry date (4b) has not passed." },
}

type Answer = { ok: boolean; text: string }
const LOOK = "You must still compare the photo and check that the"
/** The answers from compare_licence() and compare_passport() in repo.py. */
const answers: Record<IdScan["kind"], Record<string, Answer>> = {
  driving_licence: {
    match: { ok: true, text: `The number on the licence is this person's. ${LOOK} licence looks genuine, and check the expiry date.` },
    other: { ok: false, text: "The number on the licence is NOT this person's. Do not go on before you know why." },
    invalid: { ok: false, text: "The code does not hold a valid personnummer. Scan again, or compare the number by eye." },
    none: { ok: true, text: "SISAL holds no personnummer for this person, so there is nothing to compare. Check the name and photo by eye." },
  },
  passport: {
    match: { ok: true, text: `The personnummer in the passport is this person's, and the expiry date has not passed. ${LOOK} passport looks genuine.` },
    details: { ok: true, text: `The name and birth date in the passport agree with this person, and the expiry date has not passed. It has no Swedish personnummer to compare. ${LOOK} passport looks genuine.` },
    name_only: { ok: true, text: `The name in the passport agrees, and the expiry date has not passed. SISAL has no birth date to compare for this person. ${LOOK} passport looks genuine.` },
    name: { ok: false, text: "The name in the passport is not the one SISAL has. It can be spelled in another way or be a former name. Compare it by eye, and do not go on if you are unsure." },
    other: { ok: false, text: "The personnummer or birth date in the passport is NOT this person's. Do not go on before you know why." },
    expired: { ok: false, text: "The passport has expired. Ask for another ID document." },
    invalid: { ok: false, text: "The passport was not read correctly. Scan the two lines under the photo again, or compare by eye." },
  },
}
const PATH = { driving_licence: "licence", passport: "passport" }

/** Waits for a scan while it is on the page. What was scanned is sent to the server and is never shown.
 *  onRead gets the kind of document when it agrees with the person, and null when it does not. */
export function IdScanCheck({ personId, onRead }: { personId: number; onRead?: (kind: IdScan["kind"] | null) => void }) {
  const { onIdScan } = useScanner()
  const [answer, setAnswer] = useState<Answer | null>(null)
  const read = useRef(onRead)
  useEffect(() => { read.current = onRead }, [onRead])
  useEffect(() => {
    let gone = false, latest = 0
    const stop = onIdScan(({ kind, code }) => {
      const n = ++latest
      const show = (a: Answer, agrees: boolean) => { if (!gone && n === latest) { setAnswer(a); read.current?.(agrees ? kind : null) } }
      setAnswer(null)
      api.post<{ result: string }>(`/api/admin/people/${personId}/${PATH[kind]}`, { code }).then(
        (r) => show(answers[kind][r.result], answers[kind][r.result].ok && r.result !== "none"),
        (e) => show({ ok: false, text: (e as Error).message }, false))
    })
    return () => { gone = true; stop() }
  }, [personId, onIdScan])
  const Icon = !answer ? IdCard : answer.ok ? CircleCheck : CircleX
  return (
    <div role="status" className={`flex items-start gap-2 rounded-md border p-3 text-sm ${!answer ? "" : answer.ok ? "border-success text-success" : "border-destructive text-destructive"}`}>
      <Icon className="mt-0.5 size-4 shrink-0" />
      {answer ? <span>{answer.text}</span> : (
        <span>
          <b>Scan the ID document, or compare it by eye.</b> Passport: the two lines of letters and &lt;&lt;&lt; under the photo, if your scanner reads text.
          Driving licence (körkort): the square code on the back.
        </span>
      )}
    </div>
  )
}

/** The document that was checked. It is saved with the card or the enrolment code; its number is not. */
export function IdDocumentChoice({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <div className="grid gap-2">
      <Label htmlFor="id-document">{label}</Label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id="id-document" className="w-full sm:max-w-xs"><SelectValue placeholder="Choose the ID document" /></SelectTrigger>
        <SelectContent>{Object.entries(ID_DOCUMENTS).map(([k, d]) => <SelectItem key={k} value={k}>{d.label}</SelectItem>)}</SelectContent>
      </Select>
      {value && <p className="text-muted-foreground text-sm">{ID_DOCUMENTS[value].byEye}</p>}
    </div>
  )
}

/** The chosen document. A scan that agrees fills it in, and one that does not takes the choice away. The user still
 *  presses the button, and can always choose by hand. */
export function useIdDocument() {
  const [idCheck, setIdCheck] = useState("")
  const onRead = useCallback((kind: IdScan["kind"] | null) => setIdCheck(kind ?? ""), [])
  return { idCheck, setIdCheck, onRead }
}
