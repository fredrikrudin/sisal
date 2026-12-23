/** The page behind the consent link in the e-mail, or the QR code at the desk. No sign-in.
 *  The secret is after the # in the address, which the browser never sends by itself. */

import { useCallback, useEffect, useState } from "react"
import { useLocation } from "react-router"
import { api } from "@/lib/api"
import { ErrorNote, Loading } from "@/shared/bits"
import { ConsentForm, type ConsentData } from "@/shared/consent"

export function ConsentPage() {
  const link = useLocation().hash.slice(1)
  const [data, setData] = useState<ConsentData | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => api.post<ConsentData>("/api/consent/view", { link }).then(setData, (e) => setErr((e as Error).message)), [link])
  useEffect(() => { void load() }, [load])
  return (
    <main className="mx-auto grid max-w-2xl gap-6 px-5 py-8">
      <h1 className="text-2xl font-semibold">Samtycke för ditt kort <span className="text-muted-foreground block text-base font-normal">Consent for your card</span></h1>
      {err ? <ErrorNote message={err} /> : !data ? <Loading /> :
        <ConsentForm data={data} onAnswer={async (a) => { await api.post("/api/consent/answer", { link, ...a }); await load() }} />}
    </main>
  )
}
