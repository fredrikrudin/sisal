/** What the pages know about the scanner. ScannerProvider in scan.tsx fills it in. In a file of its own, because the
 *  dialogs that scan.tsx opens use it too. */

import { createContext, useContext } from "react"
import type { Burst, Code, IdScan } from "@/lib/scanner"

/** n is new for every scan, so an answer is never shown for the wrong card. */
export type Scan = Code & { n: number }
type Scanner = {
  scan: Scan | null
  problem: string | null                                // a scan that could not be used, in words
  submit: (text: string) => void                        // a code that was typed or pasted
  clear: () => void
  setBusy: (busy: boolean) => void                      // a form opened from the answer is open
  intercept: (fn: ((b: Burst) => void) | null) => void  // the scanner test takes every scan itself
  onIdScan: (fn: (doc: IdScan) => void) => () => void   // an identity check is open; returns a function that ends it
}
export const ScannerContext = createContext<Scanner | null>(null)

/** The scanner. Only inside ScannerProvider. */
export function useScanner() {
  const c = useContext(ScannerContext)
  if (!c) throw new Error("useScanner outside ScannerProvider")
  return c
}
