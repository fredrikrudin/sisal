/** Test a USB scanner: scan the code on the page, and read which setting is wrong. */

import { useEffect, useState } from "react"
import { Link } from "react-router"
import { Button } from "@/components/ui/button"
import { diagnose, isTestCode, type Burst } from "@/lib/scanner"
import { useApi } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, Section, StatusBadge } from "@/shared/bits"
import { useScanner } from "./scanner-context"

const LEVEL = { pass: ["pass", "Ready to use"], works: ["warn", "Works, but change a setting"], fail: ["fail", "Does not work yet"] } as const

/** Any admin or issuer can use it, because the scanner stands at their desk. */
export function ScannerTest() {
  const { intercept } = useScanner()
  const { data, error } = useApi<{ text: string; qr: { size: number; d: string } }>("/api/admin/scanner-test")
  const [got, setGot] = useState<Burst | null>(null)
  useEffect(() => { intercept(setGot); return () => intercept(null) }, [intercept])
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const d = got && diagnose(data.text, got)
  return (
    <>
      <PageHeader title="Test the scanner" description="Works with any USB scanner in keyboard mode, for example Zebra, Symbol and Honeywell."
        actions={<Button variant="outline" asChild><Link to="/admin/scan">Back to Scan a card</Link></Button>} />
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <Section title="1. Scan this code" description="Hold the scanner about 15 cm from the screen.">
          <svg role="img" aria-label="Test code" className="mx-auto block w-64 bg-white p-4" viewBox={`0 0 ${data.qr.size} ${data.qr.size}`} shapeRendering="crispEdges"><path d={data.qr.d} fill="#000" /></svg>
        </Section>
        <Section title="2. Read the result">
          <div aria-live="polite">
            {!got || !d ? <p className="text-muted-foreground text-sm">Waiting for a scan…</p> : (
              <div className="grid gap-3 text-sm">
                <div><StatusBadge status={LEVEL[d.level][0]} label={LEVEL[d.level][1]} /></div>
                <p className="text-base font-semibold">{d.title}</p>
                {d.todo && <p>{d.todo} Then scan the code again.</p>}
                {d.level !== "pass" && isTestCode(got.text) && (     // never show another code: it can be a personnummer or a passport
                  <dl className="grid gap-1">
                    <dt className="text-muted-foreground">Expected</dt><dd className="font-mono break-all">{data.text}</dd>
                    <dt className="text-muted-foreground">Arrived</dt><dd className="font-mono break-all">{got.text}</dd>
                  </dl>
                )}
              </div>
            )}
          </div>
        </Section>
        <div className="lg:col-span-2">
          <Section title="If nothing happens">
            <ul className="grid list-disc gap-2 pl-5 text-sm">
              <li><b>The scanner beeps, but nothing arrives:</b> it is not in keyboard mode. Choose USB HID Keyboard (Zebra and Symbol) or USB PC Keyboard (Honeywell).</li>
              <li><b>The scanner does not react to the code:</b> it may be a 1D scanner, which cannot read QR codes. Examples are Zebra or Symbol LS2208 and Honeywell Voyager 1470g1D.</li>
              <li>The settings are changed by scanning codes in the maker's manual, or with the maker's program: 123Scan for Zebra and Symbol, EZConfig for Honeywell.</li>
            </ul>
          </Section>
        </div>
      </div>
    </>
  )
}
