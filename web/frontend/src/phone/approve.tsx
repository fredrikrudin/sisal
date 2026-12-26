/** The page that a phone opens when it scans a code on a quick login screen (sisal_web/quick.py). Nobody is signed in here.
 *  Import only what this page needs: it is all that a phone without a client certificate can reach. */

import { useCallback, useEffect, useState } from "react"
import { Check, CircleCheck, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api"
import { CompanyLogo } from "@/lib/branding"
import { approveQuick, passkeyError } from "@/lib/webauthn"
import { ErrorNote } from "@/shared/bits"

/** On the phone: who and where, one button, and a clear end. */
export function QuickPhone() {
  const code = window.location.hash.slice(1)
  const [asked, setAsked] = useState<{ name: string; screen: string; site: string; options: string } | null>(null)
  const [state, setState] = useState<"ask" | "busy" | "done" | "ended">("ask")
  const [error, setError] = useState<string | null>(null)

  const open = useCallback(async () => {
    try { setAsked(await api.post("/api/auth/quick/open", { code })) } catch (e) { setError((e as Error).message); setState("ended") }
  }, [code])
  useEffect(() => { void open() }, [open])
  async function approve() {
    if (!asked) return
    setState("busy")
    setError(null)
    try {
      await approveQuick(code, asked.options)
      setState("done")
    } catch (e) {
      setError(passkeyError(e))
      setState("ask")
      await open()                                   // the passkey needs a new question for the next try
    }
  }
  return (
    <main className="mx-auto flex min-h-svh max-w-md flex-col gap-8 p-6 pt-12">
      <CompanyLogo className="object-contain object-left" />
      {state === "done" ? (
        <div className="grid flex-1 content-center justify-items-center gap-4 text-center" role="status">
          <CircleCheck className="text-success size-24" />
          <h1 className="text-3xl font-semibold">Approved</h1>
          <p className="text-muted-foreground text-lg">{asked?.screen} opens now. You can put your phone away.</p>
        </div>
      ) : state === "ended" ? (
        <div className="grid flex-1 content-center gap-3 text-center">
          <h1 className="text-3xl font-semibold">Scan again</h1>
          <p className="text-muted-foreground text-lg">{error}</p>
        </div>
      ) : asked && (
        <>
          <div className="grid flex-1 content-center gap-3">
            <p className="text-muted-foreground text-lg">Log in as</p>
            <h1 className="text-4xl font-semibold tracking-tight">{asked.name}</h1>
            <p className="text-xl">on the screen <b>{asked.screen}</b>, {asked.site}</p>
            <p className="bg-warning/15 mt-4 rounded-xl p-4">Approve only if you are standing in front of that screen and scanned the code yourself.</p>
          </div>
          <div className="pb-6">
            <ErrorNote message={error} />
            <Button className="h-16 w-full text-xl" onClick={() => void approve()} disabled={state === "busy"}>
              {state === "busy" ? <Loader2 className="size-6 animate-spin" /> : <Check className="size-6" />} Approve
            </Button>
          </div>
        </>
      )}
    </main>
  )
}
