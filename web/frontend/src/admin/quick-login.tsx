/** The quick login screen of a connected computer, and the page that the phone opens when it scans a code there.
 *  The same screen is for signing in and for switching user. How it works is described in sisal_web/quick.py. */

import { useCallback, useEffect, useRef, useState } from "react"
import { ArrowLeft, Check, CircleCheck, Fingerprint, KeyRound, Loader2, LockKeyhole, LogOut, MonitorCheck, ScanLine, Smartphone } from "lucide-react"
import { Button } from "@/components/ui/button"
import { api, ApiError, setCsrf } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { CompanyLogo } from "@/lib/branding"
import { cn } from "@/lib/utils"
import { approveQuick } from "@/lib/webauthn"
import { ErrorNote } from "@/shared/bits"
import { LoginPage, passkeyError } from "@/shared/login"

type Person = { id: number; name: string; signed_in: boolean; link: string | null; qr: { size: number; d: string } | null }
type Codes = { screen: string; site: string; people: Person[]; others_count: number; seconds: number; csrf: string }

const POLL = 2000

/** The clock in the corner, so that people see that the screen is alive. */
function Clock() {
  const [t, setT] = useState(() => new Date())
  useEffect(() => { const i = setInterval(() => setT(new Date()), 1000); return () => clearInterval(i) }, [])
  return <time className="text-3xl font-semibold tabular-nums">{t.toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" })}</time>
}

/** One issuer: the QR code, the name, and whether they are signed in on this computer. */
function Tile({ p, scanned }: { p: Person; scanned: boolean }) {
  return (
    <li className={cn("bg-card flex items-center gap-5 rounded-2xl border p-5 shadow-sm transition-shadow", scanned && "border-primary ring-primary/30 ring-4")}>
      <div className="relative grid size-36 shrink-0 place-items-center rounded-xl border bg-white p-2 xl:size-40">
        {p.qr ? (
          <svg role="img" aria-label={`QR code for ${p.name}`} viewBox={`0 0 ${p.qr.size} ${p.qr.size}`} shapeRendering="crispEdges" className="size-full">
            <path fill="#000" d={p.qr.d} />
          </svg>
        ) : <KeyRound className="size-10 text-neutral-300" aria-hidden="true" />}
        {scanned && <span className="bg-primary/90 text-primary-foreground absolute inset-0 grid place-items-center rounded-xl"><Smartphone className="size-14 animate-pulse" /></span>}
      </div>
      <div className="grid min-w-0 gap-3">
        <h2 className="text-2xl leading-tight font-semibold tracking-tight text-balance">{p.name}</h2>
        {scanned ? <p className="text-primary font-medium" role="status">Approve on your phone</p>
          : p.signed_in ? <span className="bg-success/15 text-success inline-flex w-fit items-center gap-1.5 rounded-full px-3 py-1 text-sm font-medium"><LockKeyhole className="size-4" /> Signed in</span>
          : p.qr ? <span className="text-muted-foreground bg-muted inline-flex w-fit rounded-full px-3 py-1 text-sm">Not signed in</span>
          : <p className="text-muted-foreground text-sm">No passkey yet. Use your enrolment code below.</p>}
      </div>
    </li>
  )
}

/** The grid: three columns and two rows on an ordinary screen, two columns on a narrow or upright one. */
export function QuickLogin() {
  const { refresh, tellTabs } = useAuth()
  const [codes, setCodes] = useState<Codes | null>(null)
  const [scanned, setScanned] = useState<number[]>([])
  const [error, setError] = useState<string | null>(null)
  const [other, setOther] = useState(false)
  const busy = useRef(false)

  const load = useCallback(async () => {
    try {
      const c = await api.post<Codes>("/api/auth/quick/codes")
      setCsrf(c.csrf)
      setCodes(c)
      setError(null)
    } catch (e) {
      // 403 and 404: another tab has changed the session, or the computer is not connected any more. /me says what to show
      if (e instanceof ApiError && [403, 404, 409].includes(e.status)) await refresh().catch(() => undefined)
      setError(e instanceof ApiError ? e.message : "No contact with SISAL. Trying again")
    }
  }, [refresh])

  useEffect(() => {
    if (other) return
    let last = 0
    const tick = async () => {
      if (busy.current || document.visibilityState !== "visible") return
      busy.current = true
      try {
        if (Date.now() - last >= 60_000) { last = Date.now(); await load() }
        const r = await api.post<{ stage: string; scanned?: number[] }>("/api/auth/quick/poll")
        setScanned(r.scanned ?? [])
        if (r.stage === "full") { tellTabs(); window.location.replace("/") }
      } catch { last = 0 } finally { busy.current = false }
    }
    void tick()
    const i = setInterval(() => void tick(), POLL)
    return () => clearInterval(i)
  }, [other, load, tellTabs])

  if (other)
    return (
      <div className="relative">
        <Button variant="ghost" className="absolute top-4 left-4 z-10" onClick={() => { setOther(false); void refresh() }}><ArrowLeft /> Quick login</Button>
        <LoginPage portal="admin" />
      </div>
    )
  const locked = codes?.others_count ?? 0
  const everybodyOut = () => void api.post("/api/auth/logout-all").catch(() => undefined).then(() => { tellTabs(); return refresh() }).then(load)
  return (
    <div className="bg-muted/40 flex min-h-svh flex-col gap-8 p-6 lg:px-12 lg:py-9">
      <header className="flex items-start justify-between gap-6">
        <div>
          <CompanyLogo className="mb-3 object-contain object-left" />
          <h1 className="text-4xl font-semibold tracking-tight">{locked ? "Switch user" : "Log in"}</h1>
          <p className="text-muted-foreground mt-1 text-lg">{codes ? `${codes.screen}, ${codes.site}` : " "}</p>
        </div>
        <Clock />
      </header>

      <ol className="flex flex-wrap gap-x-10 gap-y-3 text-lg">
        {[[ScanLine, "Scan the code beside your name with your phone"], [Fingerprint, "Approve with your fingerprint, face or PIN"], [MonitorCheck, "This screen opens"]].map(([Icon, text], i) => {
          const I = Icon as typeof ScanLine
          return <li key={i} className="flex items-center gap-3"><span className="bg-primary text-primary-foreground grid size-9 place-items-center rounded-full"><I className="size-5" /></span>{text as string}</li>
        })}
      </ol>

      <ErrorNote message={error} />
      <ul className="grid flex-1 auto-rows-fr content-center gap-5 sm:grid-cols-2 lg:landscape:grid-cols-3">
        {codes?.people.map((p) => <Tile key={p.id} p={p} scanned={scanned.includes(p.id)} />)}
      </ul>

      <footer className="flex flex-wrap items-center justify-between gap-4">
        <p className="text-muted-foreground max-w-2xl text-sm">{locked ? "Signed in means signed in on this computer, and locked. Scan your code to go on where you were." : "The codes change every minute. Every login is saved in the log."}</p>
        <div className="flex gap-2">
          {locked > 0 && <Button variant="outline" onClick={everybodyOut}><LogOut /> Sign out everyone</Button>}
          <Button variant="outline" onClick={() => setOther(true)}><KeyRound /> Other ways to sign in</Button>
        </div>
      </footer>
    </div>
  )
}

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
